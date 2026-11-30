#!/usr/bin/env python3
"""Run Full Stack E2E Tests with Real FastAPI, Worker, Dovecot IMAP & PostgreSQL (t017)."""

from __future__ import annotations

import base64
import contextlib
import json
import logging
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if sys.executable != str(ROOT / ".venv/bin/python") and (ROOT / ".venv/bin/python").is_file():
    os.execv(str(ROOT / ".venv/bin/python"), [str(ROOT / ".venv/bin/python"), *sys.argv])

sys.path.insert(0, str(ROOT / "scripts"))
from test_pg_ownership import RunHeartbeat  # noqa: E402
from test_pg_runtime import (  # noqa: E402
    add_run_process,
    begin_run,
    ensure_session,
    heartbeat_run,
    remove_run_process,
    unregister_run,
)

LOG = logging.getLogger("full_stack_e2e")

API_READY_TIMEOUT_SECONDS = 20
API_READY_POLL_SECONDS = 0.3


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _read_log_tail(path: Path, lines: int = 20) -> str:
    """Last `lines` lines of a log file, or a placeholder when unavailable."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "(unavailable)"
    tail = text.splitlines()[-lines:]
    return "\n".join(tail) if tail else "(empty)"


def _report_log_tails(api_log_path: Path, worker_log_path: Path) -> None:
    """Echo api/worker log tails on failure paths (A280)."""
    for label, path in (("API", api_log_path), ("Worker", worker_log_path)):
        LOG.error("%s log tail (%s):\n%s", label, path, _read_log_tail(path))


def _wait_for_api_ready(base_url: str, proc) -> bool:
    """Poll /health until ready, process exit, or the ready deadline."""
    import urllib.request

    deadline = time.monotonic() + API_READY_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(f"{base_url}/health", timeout=1) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(API_READY_POLL_SECONDS)
    return False


def _parse_env_test_value(raw: str) -> str:
    """Parse one .env.test value (subset grammar; see load_env_test)."""
    v = raw.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        return v[1:-1]  # strip exactly one matching pair, never more
    # Unquoted value: a trailing comment starts at the first " #".
    idx = v.find(" #")
    if idx != -1:
        v = v[:idx].rstrip()
    return v


def load_env_test():
    """Load ROOT/.env.test into os.environ without overriding existing keys.

    Subset grammar (deliberately narrower than shell ``source``; A306):
    one ``KEY=VALUE`` per line, optional ``export `` prefix, blank lines
    and ``#`` comment lines are ignored, a value may be wrapped in one
    pair of matching single/double quotes (stripped as a pair only), and
    an unquoted value may carry a trailing `` # comment``. No variable
    expansion, escape processing, or multiline values.
    """
    env_file = ROOT / ".env.test"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[len("export "):].lstrip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), _parse_env_test_value(v))


def run_cmd(cmd: list[str], **kwargs) -> str:
    res = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, **kwargs)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)}\n{res.stderr}")
    return res.stdout.strip()


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    load_env_test()

    pg_password = os.environ.get("KKMAIL_TEST_PG_PASSWORD")
    if not pg_password:
        LOG.error(
            "KKMAIL_TEST_PG_PASSWORD not provided "
            "(check .env.test on the main branch/worktree; untracked .env.test may be missing in git worktrees / "
            "若在 git worktree 上开发，请到主分支获取未被 git 跟踪的 .env.test)"
        )
        sys.exit(2)

    # 1. Own this worktree's session (PG + IMAP containers, dynamic ports)
    e2e_run_id = uuid.uuid4().hex
    while True:
        session = ensure_session()
        if begin_run(e2e_run_id, session_id=session["session_id"]):
            break
        LOG.warning("Test session changed during E2E reservation; retrying")
    heartbeat = RunHeartbeat(e2e_run_id, heartbeat_run)
    heartbeat.start()
    pg_port = int(session["pg_port"])
    imap_port = int(session["imap_port"])
    LOG.info("Dedicated test services ready pg=:%d imap=:%d", pg_port, imap_port)

    # 2. Allocate test database
    run_id = uuid.uuid4().hex[:12]
    db_name = f"kkmail_e2e_{run_id}"
    owner_role = f"kkmail_e2e_owner_{run_id}"
    app_db_password = secrets.token_hex(32)
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import URL

    admin_url_obj = URL.create("postgresql+psycopg", username="postgres", password=pg_password, host="127.0.0.1", port=pg_port, database="postgres")
    app_url_obj = URL.create(
        "postgresql+psycopg",
        username=owner_role,
        password=app_db_password,
        host="127.0.0.1",
        port=pg_port,
        database=db_name,
    )
    admin_db_url = admin_url_obj.render_as_string(hide_password=False)
    app_db_url = app_url_obj.render_as_string(hide_password=False)

    engine = None
    api_proc = None
    worker_proc = None
    api_log = None
    worker_log = None
    blob_dir = None

    try:
        engine = create_engine(admin_db_url, isolation_level="AUTOCOMMIT")

        LOG.info("Creating dedicated test database: %s", db_name)
        with engine.connect() as conn:
            conn.execute(text(f'CREATE ROLE "{owner_role}" LOGIN PASSWORD \'{app_db_password}\''))
            conn.execute(text(f'CREATE DATABASE "{db_name}" OWNER "{owner_role}"'))
            conn.execute(text(f'COMMENT ON DATABASE "{db_name}" IS \'kkmail-e2e-run:{run_id}\''))

        blob_dir = ROOT / ".scratch" / f"e2e_blobs_{run_id}"
        blob_dir.mkdir(parents=True, exist_ok=True)
        logs_dir = ROOT / ".scratch" / "e2e_logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        artifacts_dir = ROOT / ".scratch" / "e2e_artifacts"
        artifacts_dir.mkdir(parents=True, exist_ok=True)

        secret_key = uuid.uuid4().hex * 2
        blob_key = base64.b64encode(os.urandom(32)).decode()
        e2e_password = "E2E_Test_Pass_123!"

        env = os.environ.copy()
        env.update(
            PYTHONPATH=str(ROOT / "src"),
            MAIL_CORE_DATABASE_URL=app_db_url,
            MAIL_CORE_BLOB_ROOT=str(blob_dir),
            MAIL_CORE_SECRET_KEY=secret_key,
            MAIL_CORE_BLOB_KEY_V1=blob_key,
            MAIL_CORE_BLOB_ACTIVE_VERSION="1",
            MAIL_CORE_LOGIN_PASSWORD=e2e_password,
            KKMAIL_AUTH_PASSWORD=e2e_password,
            MAIL_CORE_ALLOW_PRIVATE_HOSTS="1",
            MAIL_CORE_ALLOW_TEST_PROVIDERS="1",
            MAIL_CORE_IMAP_HOST="127.0.0.1",
            MAIL_CORE_IMAP_PORT=str(imap_port),
            KKMAIL_FRONTEND_DIST=str(ROOT / "src/frontend/dist"),
            MAIL_CORE_LOG_LEVEL="INFO",
        )

        api_log_path = logs_dir / f"api_{run_id}.log"
        worker_log_path = logs_dir / f"worker_{run_id}.log"
        api_log = api_log_path.open("w", encoding="utf-8")
        worker_log = worker_log_path.open("w", encoding="utf-8")

        # 3. Alembic upgrade
        LOG.info("Running database migrations...")
        run_cmd([sys.executable, "-m", "alembic", "-c", "src/mail_core/db/alembic.ini", "upgrade", "head"], env=env)

        # 4. Start API server. Port allocation is deferred to just before
        # launch (after migrations): find_free_port releases the socket
        # before uvicorn binds it, so a competing process can claim the
        # port in between (classic TOCTOU, A264). On readiness failure,
        # retry exactly once with a fresh port.
        base_url = None
        ready = False
        for attempt in range(2):
            app_port = find_free_port()
            LOG.info("Starting real FastAPI server on port %d...", app_port)
            api_proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "mail_core.api.app:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(app_port),
                    "--log-level",
                    "info",
                ],
                env=env,
                stdout=api_log,
                stderr=subprocess.STDOUT,
                cwd=ROOT,
            )
            add_run_process(e2e_run_id, api_proc.pid)

            # 5. Start Worker process (once; not restarted on API retry)
            if attempt == 0:
                LOG.info("Starting real Worker process...")
                worker_proc = subprocess.Popen(
                    [sys.executable, "-m", "mail_core.worker.main"],
                    env=env,
                    stdout=worker_log,
                    stderr=subprocess.STDOUT,
                    cwd=ROOT,
                )
                add_run_process(e2e_run_id, worker_proc.pid)

            # 6. Wait for healthcheck
            base_url = f"http://127.0.0.1:{app_port}"
            ready = _wait_for_api_ready(base_url, api_proc)
            if ready:
                break
            if attempt == 0:
                LOG.warning(
                    "API did not become ready on port %d; "
                    "retrying once with a fresh port",
                    app_port,
                )
                api_proc.terminate()
                try:
                    api_proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    api_proc.kill()
                remove_run_process(e2e_run_id, api_proc.pid)
                api_proc = None

        if not ready:
            api_log.flush()
            worker_log.flush()
            _report_log_tails(api_log_path, worker_log_path)
            raise RuntimeError(
                f"API server failed to become ready on {base_url} "
                f"(api log: {api_log_path}; worker log: {worker_log_path})"
            )
        LOG.info("Real FastAPI server ready at %s", base_url)

        # 7. Run Playwright E2E
        LOG.info("Running Playwright Full Stack E2E suite...")
        playwright_cli = ROOT / "src/frontend/node_modules/@playwright/test/cli.js"
        test_env = env.copy()
        test_env.update(
            BASE_URL=base_url,
            E2E_PASSWORD=e2e_password,
            NODE_PATH=str(ROOT / "src/frontend/node_modules"),
        )

        pw_cmd = [
            "node",
            str(playwright_cli),
            "test",
            "tests/e2e/full_stack.spec.ts",
            "-c",
            str(ROOT / "src/frontend/playwright.config.ts"),
        ]
        res = subprocess.run(pw_cmd, cwd=ROOT / "src/frontend", env=test_env)
        if res.returncode != 0:
            LOG.error("Playwright E2E tests failed with code %d", res.returncode)
            api_log.flush()
            worker_log.flush()
            _report_log_tails(api_log_path, worker_log_path)
            sys.exit(res.returncode)
        LOG.info("Playwright Full Stack E2E suite completed successfully.")

    finally:
        # Graceful shutdown
        LOG.info("Tearing down processes and disposable database...")
        for proc, name in [(api_proc, "API"), (worker_proc, "Worker")]:
            if proc and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            if proc is not None:
                remove_run_process(e2e_run_id, proc.pid)

        if api_log is not None:
            api_log.close()
        if worker_log is not None:
            worker_log.close()

        if blob_dir is not None:
            shutil.rmtree(blob_dir, ignore_errors=True)

        if engine is not None:
            try:
                with engine.connect() as conn:
                    conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
                    conn.execute(text(f'DROP ROLE IF EXISTS "{owner_role}"'))
                LOG.info("Cleaned up database %s", db_name)
            finally:
                engine.dispose()

        heartbeat.stop()
        unregister_run(e2e_run_id)


if __name__ == "__main__":
    main()
