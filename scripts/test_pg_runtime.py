"""Owned PostgreSQL test runs; no application database or secret is reused."""

from __future__ import annotations

import contextlib
import fcntl
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time
import uuid

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

try:
    from test_pg_ownership import (
        RunHeartbeat,
        blocking_activity,
        parse_timestamp,
        process_identity,
        run_activity,
    )
except ImportError:  # imported as scripts.test_pg_runtime
    from scripts.test_pg_ownership import (
        RunHeartbeat,
        blocking_activity,
        parse_timestamp,
        process_identity,
        run_activity,
    )

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / ".scratch" / "test_runs"
SESSION_DIR = ROOT / ".scratch" / "test_session"
SESSION_FILE = SESSION_DIR / "session.json"
SESSION_LOCK = SESSION_DIR / "session.lock"
REAPER_LOG = SESSION_DIR / "reaper.log"
LOG = logging.getLogger("test_pg_runtime")
DEFAULT_SESSION_IDLE_S = 900
REAPER_POLL_S = 15
LEGACY_PROJECT = "kkmail_test"
COMPOSE_FILE = ROOT / "config/test_pg_compose.yaml"
RUNNER = ROOT / "scripts" / "test_pg_run.py"


def compose_project(root=None):
    """Stable compose project derived from the canonical worktree root."""
    canonical = str(Path(root or ROOT).resolve())
    return "kkmail_test_" + hashlib.sha256(canonical.encode()).hexdigest()[:12]


def compose_command(root=None):
    return ["compose", "-p", compose_project(root), "-f", str(COMPOSE_FILE)]


class SafetyError(RuntimeError):
    """A test target could not be proven safe; no destructive fallback."""


class TestFailure(Exception):
    def __init__(self, code):
        self.code = code


_CREDENTIAL_ASSIGNMENT_RE = re.compile(
    r"(?i)([a-z0-9_]*(?:password|passwd|pwd|token|secret|api[_-]?key)[a-z0-9_]*)(\s*[:=]\s*)\S+"
)
_URL_PASSWORD_RE = re.compile(r"(://[^\s:/@]+:)[^\s@]+(@)")


def _redacted_diagnostic(stderr, *, limit: int = 500) -> str:
    """回显 stderr 诊断尾段，但先脱敏凭据赋值与 URL 密码（A307）。

    旧实现整段丢弃 stderr，docker 故障（守护进程/端口/配置）不可诊断；
    直接回显又可能带出展开的环境变量值，故只对凭据模式做替换后回显尾段。
    """
    text = (stderr or "").strip()
    if not text:
        return ""
    text = _CREDENTIAL_ASSIGNMENT_RE.sub(r"\1\2***", text)
    text = _URL_PASSWORD_RE.sub(r"\1***\2", text)
    return text[-limit:]


def docker(*args):
    try:
        result = subprocess.run(["docker", *args], capture_output=True, text=True)
    except FileNotFoundError:
        # Gate policy (T5): the default gate requires the dedicated test
        # PostgreSQL service. Fail explicitly with the way out instead of
        # an obscure FileNotFoundError deep in the run.
        raise SafetyError(
            "docker executable not found: the default test gate requires the dedicated "
            "PostgreSQL test service. Install/start Docker and re-run, or use the explicit "
            "quick mode 'scripts/run-mail-core-tests.sh unit' (unit does NOT execute the "
            "PostgreSQL suite and is not a full pass)"
        ) from None
    if result.returncode:
        detail = _redacted_diagnostic(result.stderr)
        message = "Docker command failed; check daemon, port and test-only configuration"
        if detail:
            message += f": {detail}"
        raise SafetyError(message)
    return result.stdout.strip()


def password():
    value = os.environ.get("KKMAIL_TEST_PG_PASSWORD", "")
    if not value:
        raise SafetyError(
            "provide operator-supplied KKMAIL_TEST_PG_PASSWORD "
            "(check .env.test on the main branch/worktree; untracked .env.test may be missing in git worktrees / "
            "若在 git worktree 上开发，请到主分支获取未被 git 跟踪的 .env.test)"
        )
    return value


def _container_port(info, container_port):
    bindings = info["NetworkSettings"]["Ports"].get(container_port) or []
    if len(bindings) != 1 or bindings[0]["HostIp"] != "127.0.0.1":
        raise SafetyError(f"test container port {container_port} must bind only to loopback")
    return int(bindings[0]["HostPort"])


def _owned_container(service, label, container_port):
    cid = docker(*compose_command(), "ps", "-q", service)
    if not cid or "\n" in cid:
        raise SafetyError(f"dedicated test {service} container is not running")
    info = json.loads(docker("inspect", cid))[0]
    labels = info["Config"]["Labels"]
    if labels.get(label) != "v1" or labels.get("com.docker.compose.project") != compose_project():
        raise SafetyError(f"unregistered test {service} instance")
    return info["Id"], _container_port(info, container_port)


def instance():
    return _owned_container("postgres", "io.kkmail.test_pg", "5432/tcp")


def imap_instance():
    return _owned_container("imap", "io.kkmail.test_imap", "143/tcp")


def legacy_resources():
    """Containers of the retired global project; never owned by this worktree."""
    output = docker("ps", "-a", "--filter", f"label=com.docker.compose.project={LEGACY_PROJECT}",
                    "--format", "{{.ID}}")
    return [line for line in output.splitlines() if line.strip()]


def admin_url(port):
    return URL.create("postgresql+psycopg", username="postgres", password=password(),
                      host="127.0.0.1", port=port, database="postgres")


def engine(url):
    return create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 5},
                         hide_parameters=True)


def checked_url(raw):
    try:
        url = make_url(raw)
        valid = (url.drivername in ("postgresql", "postgresql+psycopg")
                 and url.host == "127.0.0.1" and not url.query
                 and re.fullmatch(r"kkmail_test_[0-9a-f]{32}", url.database or ""))
    except Exception:
        valid = False
    if not valid:
        raise SafetyError("refusing non-owned test database URL (query overrides are forbidden)")
    return url.set(drivername="postgresql+psycopg")


def write_record(directory, record):
    directory.mkdir(parents=True, exist_ok=True)
    temporary = directory / "ownership.tmp"
    with temporary.open("w") as handle:
        os.chmod(temporary, 0o600)
        json.dump(record, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(directory / "ownership.json")


def load_record(directory):
    directory = Path(directory).resolve()
    if directory.parent != RUNS.resolve() or not re.fullmatch(r"[0-9a-f]{32}", directory.name):
        raise SafetyError("ownership record must belong to this repository test run")
    try:
        record = json.loads((directory / "ownership.json").read_text())
    except (OSError, ValueError):
        raise SafetyError("missing or invalid test run ownership record") from None
    if (record.get("run_id") != directory.name
            or record.get("database") != "kkmail_test_" + directory.name
            or record.get("owner_role") != "kkmail_test_owner_" + directory.name
            or record.get("root") != str(ROOT)
            or record.get("project") != compose_project()):
        raise SafetyError("ownership record identity mismatch")
    return record


def verify_instance(record):
    cid, port = instance()
    if record["container_id"] != cid or record["port"] != port:
        raise SafetyError("test instance ownership mismatch")
    with engine(admin_url(port)).connect() as connection:
        actual = str(connection.scalar(text("SELECT system_identifier FROM pg_control_system()")))
    if actual != record["system_identifier"]:
        raise SafetyError("PostgreSQL cluster identity mismatch")


def guard_database():
    """Called by direct pytest before collection and before every fixture mutation."""
    url = checked_url(os.environ.get("MAIL_CORE_DATABASE_URL", ""))
    directory = os.environ.get("KKMAIL_TEST_RUN_DIR")
    if not directory:
        raise SafetyError("missing test run ownership directory")
    record = load_record(directory)
    if (url.database != record["database"] or url.port != record["port"]
            or url.username != "postgres" or url.password != password()
            or record["state"] != "running"):
        raise SafetyError("database URL does not match active run ownership")
    verify_instance(record)
    with engine(url).connect() as connection:
        marker, owner = connection.execute(text("SELECT shobj_description(oid, 'pg_database'), pg_get_userbyid(datdba) "
                                                "FROM pg_database WHERE datname = current_database()")).one()
    if marker != record["marker"] or owner != record["owner_role"]:
        raise SafetyError("database ownership marker mismatch")
    return record



def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def session_idle_seconds() -> int:
    raw = os.environ.get("KKMAIL_TEST_SESSION_IDLE_S", "")
    try:
        value = int(raw) if raw else DEFAULT_SESSION_IDLE_S
    except ValueError:
        value = DEFAULT_SESSION_IDLE_S
    return max(1, value)


@contextlib.contextmanager
def session_lock():
    """Serialize all session state transitions with an advisory file lock."""
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    with SESSION_LOCK.open("a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def load_session():
    try:
        state = json.loads(SESSION_FILE.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or state.get("root") != str(ROOT):
        return None
    required = ("session_id", "container_id", "imap_container_id", "pg_port", "imap_port")
    if any(not state.get(key) for key in required):
        return None
    if state.get("project") != compose_project():
        return None
    return state


def save_session(state):
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    temporary = SESSION_DIR / "session.tmp"
    with temporary.open("w") as handle:
        os.chmod(temporary, 0o600)
        json.dump(state, handle, indent=2, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(SESSION_FILE)


def _pid_alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def run_states(state, *, now=None):
    """Liveness state for every registered run: active/unknown/grace/stale."""
    now = now or _utc_now()
    return {run_id: run_activity(info, now=now)
            for run_id, info in (state.get("active_runs") or {}).items()}


def blocking_runs(state, *, now=None):
    return {run_id: activity for run_id, activity in run_states(state, now=now).items()
            if blocking_activity(activity)}


def reaper_should_close(state, *, now=None):
    """Idle decision: any live or unverifiable run keeps its session alive.

    Wall-clock run age never closes a session; only a dead run whose heartbeat
    grace elapsed stops blocking idle reclamation.
    """
    now = now or _utc_now()
    if blocking_runs(state, now=now):
        return False
    last = parse_timestamp(state.get("last_activity"))
    if last is None:
        return False
    return (now - last).total_seconds() >= session_idle_seconds()


def session_instance_alive(state):
    try:
        pg_cid, pg_port = instance()
        imap_cid, imap_port = imap_instance()
    except SafetyError:
        return False
    return (pg_cid == state["container_id"] and pg_port == state["pg_port"]
            and imap_cid == state["imap_container_id"] and imap_port == state["imap_port"])


def legacy_diagnostic():
    try:
        resources = legacy_resources()
    except SafetyError as exc:
        return [f"legacy ownership unverifiable: {exc}"]
    if not resources:
        return []
    LOG.warning(
        "refusing to reclaim unowned legacy compose project %s containers: %s",
        LEGACY_PROJECT, ", ".join(resources[:8]),
    )
    return [f"unowned legacy {LEGACY_PROJECT} containers: {len(resources)} (not reclaimed)"]


def session_status():
    state = load_session()
    if state is None:
        return None
    alive = session_instance_alive(state)
    last = parse_timestamp(state.get("last_activity"))
    idle = (_utc_now() - last).total_seconds() if last else 0
    states = run_states(state)
    return {
        "session_id": state["session_id"],
        "project": compose_project(),
        "container_id": state["container_id"],
        "imap_container_id": state["imap_container_id"],
        "pg_port": state["pg_port"],
        "imap_port": state["imap_port"],
        "alive": alive,
        "idle_seconds": max(0, int(idle)),
        "idle_timeout_seconds": session_idle_seconds(),
        "runs": len(state.get("runs", [])),
        "run_states": states,
        "degraded": [f"run {run_id}: {activity}"
                     for run_id, activity in states.items()
                     if activity in ("unknown", "grace")],
        "legacy": legacy_diagnostic(),
        "reaper_pid": state.get("reaper_pid"),
    }


def _clean_registered_runs(state):
    """Clean every run owned by the session; refuse on unverifiable ownership."""
    run_ids = set(state.get("runs", []))
    if session_instance_alive(state) and RUNS.exists():
        # Also adopt interrupted runs whose ids never reached the registry.
        for directory in RUNS.iterdir():
            if not directory.is_dir() or not re.fullmatch(r"[0-9a-f]{32}", directory.name):
                continue
            try:
                record = load_record(directory)
            except SafetyError as exc:
                raise SafetyError(
                    f"refusing session close: unverifiable run {directory.name}: {exc}"
                ) from None
            if record.get("container_id") == state["container_id"] and record.get("state") != "cleaned":
                run_ids.add(directory.name)
    for run_id in sorted(run_ids):
        directory = RUNS / run_id
        if not directory.exists():
            continue
        record = load_record(directory)
        if record.get("state") != "cleaned":
            cleanup(directory)


def close_session(reason, *, only_if_idle=False):
    """Tear a session down: clean its databases first, then remove containers."""
    with session_lock():
        state = load_session()
        if state is None:
            return False
        if only_if_idle and not reaper_should_close(state):
            return False
        blocked = blocking_runs(state)
        if blocked:
            details = ", ".join(f"{run_id}:{activity}" for run_id, activity in sorted(blocked.items()))
            raise SafetyError(f"refusing session close: active or unverifiable test runs remain ({details})")
        _clean_registered_runs(state)
        legacy_diagnostic()
        docker(*compose_command(), "down", "--remove-orphans", "--volumes")
        SESSION_FILE.unlink(missing_ok=True)
        LOG.info("test session closed reason=%s session=%s", reason, state["session_id"][:12])
    reaper_pid = state.get("reaper_pid")
    if reaper_pid and reaper_pid != os.getpid() and _pid_alive(reaper_pid):
        try:
            os.kill(reaper_pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    return True


def spawn_reaper(state):
    if _pid_alive(state.get("reaper_pid")):
        return
    REAPER_LOG.parent.mkdir(parents=True, exist_ok=True)
    with REAPER_LOG.open("ab") as log:
        process = subprocess.Popen(
            [sys.executable, str(RUNNER), "reaper"],
            cwd=ROOT, env=os.environ.copy(), stdin=subprocess.DEVNULL,
            stdout=log, stderr=log, start_new_session=True,
        )
    with session_lock():
        current = load_session()
        if current is None or current.get("session_id") != state["session_id"]:
            # Session changed while the watchdog started; never adopt it.
            try:
                os.kill(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            return
        current["reaper_pid"] = process.pid
        save_session(current)


def reaper_loop():
    """Idle watchdog; survives transient failures, exits on session change."""
    LOG.info("test session reaper started pid=%s", os.getpid())
    while True:
        time.sleep(REAPER_POLL_S)
        try:
            with session_lock():
                state = load_session()
                if state is None or state.get("reaper_pid") != os.getpid():
                    return
            close_session("idle", only_if_idle=True)
        except Exception:
            # A failed cleanup must not permanently strand a live session.
            LOG.exception("reaper cycle failed; retrying")


def ensure_session():
    """Return the active session, creating one lazily when none exists."""
    password()
    with session_lock():
        state = load_session()
        if state is not None and session_instance_alive(state):
            state["last_activity"] = _utc_now().isoformat()
            reaper_alive = _pid_alive(state.get("reaper_pid"))
            if not reaper_alive:
                state["reaper_pid"] = None
            save_session(state)
        else:
            state = None
    if state is not None:
        # spawn_reaper takes session_lock itself; never call it inside the lock.
        if not reaper_alive:
            spawn_reaper(state)
        return state
    with session_lock():
        stale = load_session()
        if stale is not None:
            blocked = blocking_runs(stale)
            if blocked:
                details = ", ".join(f"{run_id}:{activity}" for run_id, activity in sorted(blocked.items()))
                raise SafetyError(
                    "refusing to replace a session with active or unverifiable runs "
                    f"({details}); finish or reap them first"
                )
            # Stale registry: clean what is still reachable, then discard it.
            try:
                _clean_registered_runs(stale)
            except SafetyError:
                # An unreachable container cannot be cleaned; dropping the
                # project volume is still scoped to this worktree's session.
                LOG.warning("stale session cleanup unavailable; replacing owned project volume")
            docker(*compose_command(), "down", "--remove-orphans", "--volumes")
            SESSION_FILE.unlink(missing_ok=True)
        legacy_diagnostic()
        start()
        cid, pg_port = instance()
        imap_cid, imap_port = imap_instance()
        with engine(admin_url(pg_port)).connect() as connection:
            system_id = str(connection.scalar(text("SELECT system_identifier FROM pg_control_system()")))
        state = {
            "session_id": uuid.uuid4().hex,
            "root": str(ROOT),
            "project": compose_project(),
            "container_id": cid,
            "imap_container_id": imap_cid,
            "pg_port": pg_port,
            "imap_port": imap_port,
            "system_identifier": system_id,
            "created_at": _utc_now().isoformat(),
            "last_activity": _utc_now().isoformat(),
            "runs": [],
            "active_runs": {},
            "reaper_pid": None,
        }
        save_session(state)
    spawn_reaper(state)
    return state


def touch_session():
    with session_lock():
        state = load_session()
        if state is None:
            return
        state["last_activity"] = _utc_now().isoformat()
        save_session(state)


def begin_run(run_id, *, session_id=None):
    """Register a run inside the session ownership critical section.

    Returns the session when the run was registered, or None when the session
    was closed/replaced after ``ensure_session``. The caller retries with a
    fresh session; no allocation happens before this reservation.
    """
    with session_lock():
        state = load_session()
        if state is None or not session_instance_alive(state):
            return None
        if session_id is not None and state["session_id"] != session_id:
            return None
        now = _utc_now().isoformat()
        state.setdefault("active_runs", {})[run_id] = {
            "started_at": now,
            "heartbeat_at": now,
            "processes": [process_identity(os.getpid())],
        }
        if run_id not in state["runs"]:
            state["runs"].append(run_id)
        save_session(state)
        return state


def add_run_process(run_id, pid):
    """Track the pytest/migration child so wrapper death cannot hide DB use."""
    identity = process_identity(pid)
    with session_lock():
        state = load_session()
        if state is None:
            return False
        info = (state.get("active_runs") or {}).get(run_id)
        if info is None:
            return False
        processes = info.setdefault("processes", [])
        if not any(item.get("pid") == identity["pid"] for item in processes):
            processes.append(identity)
        save_session(state)
        return True


def remove_run_process(run_id, pid):
    with session_lock():
        state = load_session()
        if state is None:
            return
        info = (state.get("active_runs") or {}).get(run_id)
        if info is None:
            return
        before = len(info.get("processes") or [])
        info["processes"] = [item for item in info.get("processes") or [] if item.get("pid") != pid]
        if len(info["processes"]) != before:
            save_session(state)


def heartbeat_run(run_id):
    """Refresh run heartbeat and session activity; False stops the heartbeat."""
    with session_lock():
        state = load_session()
        info = ((state or {}).get("active_runs") or {}).get(run_id)
        if info is None:
            return False
        now = _utc_now().isoformat()
        info["heartbeat_at"] = now
        state["last_activity"] = now
        save_session(state)
        return True


def unregister_run(run_id):
    with session_lock():
        state = load_session()
        if state is None:
            return
        if state.setdefault("active_runs", {}).pop(run_id, None) is not None:
            save_session(state)


def _wait_for_pg_auth(port, *, timeout=30):
    # Readiness includes password authentication, not just pg_isready.
    deadline = time.monotonic() + timeout
    while True:
        try:
            with engine(admin_url(port)).connect() as connection:
                connection.execute(text("SELECT 1"))
            return
        except OperationalError:
            if time.monotonic() >= deadline:
                raise SafetyError("dedicated test PostgreSQL authentication/readiness timed out") from None
            time.sleep(0.25)


def _wait_for_imap(port, *, timeout=30):
    deadline = time.monotonic() + timeout
    while True:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            if time.monotonic() >= deadline:
                raise SafetyError("dedicated test IMAP readiness timed out") from None
            time.sleep(0.25)


def start():
    password()
    for attempt in (0, 1):
        docker(*compose_command(), "up", "-d", "--wait", "--wait-timeout", "180")
        cid, pg_port = instance()
        imap_cid, imap_port = imap_instance()
        try:
            _wait_for_pg_auth(pg_port)
        except SafetyError:
            if attempt:
                raise
            # Owned test volume may predate an operator password rotation;
            # recreating it is scoped to this worktree and no session is live.
            LOG.warning("test PostgreSQL password mismatch; recreating owned project volume")
            docker(*compose_command(), "down", "--remove-orphans", "--volumes")
            continue
        _wait_for_imap(imap_port)
        LOG.info("dedicated test services ready pg=%s:%s imap=%s:%s",
                 cid[:12], pg_port, imap_cid[:12], imap_port)
        return


def create_run(run_id=None):
    cid, port = instance()
    run_id = run_id or uuid.uuid4().hex
    directory = RUNS / run_id
    with engine(admin_url(port)).connect() as connection:
        system_id = str(connection.scalar(text("SELECT system_identifier FROM pg_control_system()")))
    record = dict(run_id=run_id, root=str(ROOT), project=compose_project(),
                  database="kkmail_test_" + run_id,
                  owner_role="kkmail_test_owner_" + run_id,
                  container_id=cid, port=port, system_identifier=system_id,
                  marker="kkmail-test-run:" + run_id, state="creating",
                  created_at=datetime.now().astimezone().isoformat())
    write_record(directory, record)
    try:
        # CREATE DATABASE assigns ownership atomically, including interruption
        # between creation and COMMENT. The per-run role cannot log in.
        with engine(admin_url(port)).connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.execute(text(f'CREATE ROLE "{record["owner_role"]}" NOLOGIN'))
            connection.execute(text(f'CREATE DATABASE "{record["database"]}" OWNER "{record["owner_role"]}"'))
            connection.execute(text(f'COMMENT ON DATABASE "{record["database"]}" IS \'{record["marker"]}\''))
        record["state"] = "running"
        write_record(directory, record)
    except BaseException:
        cleanup(directory)
        raise
    return directory, record


def cleanup(directory):
    record = load_record(directory)
    verify_instance(record)
    with engine(admin_url(record["port"])).connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        database = connection.execute(text("SELECT shobj_description(oid, 'pg_database'), pg_get_userbyid(datdba) "
                                           "FROM pg_database WHERE datname=:db"), {"db": record["database"]}).first()
        if database:
            marker, owner = database
            if (owner != record["owner_role"] or
                    (marker != record["marker"] and not (record["state"] == "creating" and marker is None))):
                raise SafetyError("refusing cleanup: database ownership marker mismatch")
            connection.execute(text(f'DROP DATABASE "{record["database"]}" WITH (FORCE)'))
        role = connection.execute(text("SELECT rolcanlogin FROM pg_roles WHERE rolname=:role"),
                                  {"role": record["owner_role"]}).first()
        if role:
            if role[0]:
                raise SafetyError("refusing cleanup: test owner role can log in")
            connection.execute(text(f'DROP ROLE "{record["owner_role"]}"'))
    record["state"] = "cleaned"
    write_record(Path(directory), record)
    LOG.info("cleaned run=%s", record["run_id"])


def explicit_cleanup(run_id):
    """Operator cleanup of one exact run; refuses a live/unverifiable owner."""
    directory = RUNS / run_id
    with session_lock():
        state = load_session()
        if state is not None:
            info = (state.get("active_runs") or {}).get(run_id)
            if info is not None:
                activity = run_activity(info)
                if blocking_activity(activity):
                    raise SafetyError(f"refusing cleanup of an active or unverifiable run ({activity})")
        cleanup(directory)
        if state is not None:
            state.setdefault("active_runs", {}).pop(run_id, None)
            state["runs"] = [item for item in state.get("runs", []) if item != run_id]
            save_session(state)
