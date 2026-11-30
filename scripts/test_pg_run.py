"""One owned test invocation: reserve ownership, migrate, run pytest, clean up."""

from __future__ import annotations

import base64
import contextlib
import logging
import os
import signal
import subprocess
import sys
import time
import uuid

try:
    import test_pg_runtime as runtime
except ImportError:  # imported as scripts.test_pg_run
    import scripts.test_pg_runtime as runtime

LOG = logging.getLogger("test_pg_runtime")


@contextlib.contextmanager
def stage(name):
    begun = time.monotonic()
    status = "failed"
    try:
        yield
        status = "passed"
    finally:
        LOG.info("stage=%s status=%s seconds=%.3f", name, status, time.monotonic() - begun)


def child(command, env, *, on_spawn=None, on_exit=None):
    process = subprocess.Popen(command, cwd=runtime.ROOT, env=env, start_new_session=True)
    if on_spawn is not None:
        on_spawn(process.pid)
    try:
        return process.wait()
    finally:
        if on_exit is not None:
            on_exit(process.pid)
        # Also stop descendants spawned by tests before dropping their database.
        # 仅当子进程本体仍在运行时才向其进程组发信号：wait 已返回退出后
        # pgid 可能被系统回收给无关进程组，无条件 killpg 有误伤时序窗（A363）。
        # 子进程仍在运行则其 pgid 仍归它所有（组长未退出，pgid 不会被回收）。
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            deadline = time.monotonic() + 10
            while process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def run_environment(directory, session=None):
    env = {key: value for key, value in os.environ.items() if not key.startswith("MAIL_CORE_")}
    pg_client_dir = str(runtime.ROOT / "scripts" / "test_pg_client")
    path = os.environ.get("PATH", "")
    env.update(PYTHONPATH=str(runtime.ROOT / "src"),
               PATH=f"{pg_client_dir}:{path}",
               KKMAIL_TEST_REPORT_DIR=str(directory),
               KKMAIL_TEST_SESSION_FILE=str(runtime.SESSION_FILE),
               COVERAGE_FILE=str(directory / ".coverage"),
               MAIL_CORE_IMAP_HOST="127.0.0.1",
               MAIL_CORE_BLOB_ROOT=str(directory / "blobs"), MAIL_CORE_BACKUP_DIR=str(directory / "backups"),
               MAIL_CORE_DATA_DIR=str(directory / "data"), TMPDIR=str(directory / "tmp"))
    if session:
        env.update(KKMAIL_TEST_PG_PORT=str(session["pg_port"]),
                   KKMAIL_TEST_PG_CONTAINER=str(session["container_id"]),
                   MAIL_CORE_IMAP_PORT=str(session["imap_port"]))
    for subdir in ("blobs", "backups", "data", "tmp"):
        (directory / subdir).mkdir(parents=True)
    for key in ("MAIL_CORE_BLOB_KEY_V1", "MAIL_CORE_BACKUP_KEY"):
        env[key] = base64.b64encode(os.urandom(32)).decode()
    env.update(MAIL_CORE_BLOB_ACTIVE_VERSION="1", MAIL_CORE_SECRET_KEY=os.urandom(32).hex())
    return env


def run(args):
    directory = None
    run_id = uuid.uuid4().hex
    session = None
    heartbeat = None
    outcome_error = None
    try:
        with stage("allocate"):
            # Gate policy (T5): a default run must have the test PostgreSQL
            # service. Reserve ownership before creating the database; if the
            # session was closed in between, retry against a fresh session.
            while True:
                ensured = runtime.ensure_session()
                session = runtime.begin_run(run_id, session_id=ensured["session_id"])
                if session is not None:
                    break
                LOG.info("test session changed during run reservation; retrying")
            heartbeat = runtime.RunHeartbeat(run_id, runtime.heartbeat_run)
            heartbeat.start()
            directory, record = runtime.create_run(run_id)
            env = run_environment(directory, session)
            env.update(MAIL_CORE_DATABASE_URL=runtime.admin_url(record["port"]).set(database=record["database"]).render_as_string(hide_password=False),
                       KKMAIL_TEST_RUN_DIR=str(directory), MAIL_CORE_REQUIRE_DB="1", KKMAIL_TEST_MODE="full")
            # Guard before Alembic, as well as in direct pytest.
            old_env = os.environ.copy()
            try:
                os.environ.update(env)
                runtime.guard_database()
            finally:
                os.environ.clear()
                os.environ.update(old_env)
        with stage("migrate"):
            code = child([sys.executable, "-m", "alembic", "-c", "src/mail_core/db/alembic.ini", "upgrade", "head"],
                         env,
                         on_spawn=lambda pid: runtime.add_run_process(run_id, pid),
                         on_exit=lambda pid: runtime.remove_run_process(run_id, pid))
            if code:
                raise runtime.TestFailure(code)
        with stage("tests"):
            code = child([sys.executable, "-m", "pytest", "tests", "-q", "--tb=short",
                          "-ra", "--cov=mail_core", "--cov-branch", "--cov-report=term:skip-covered",
                          "--cov-report=xml:" + str(directory / "coverage.xml"),
                          "--cov-report=json:" + str(directory / "coverage.json"),
                          "--basetemp", str(directory / "tmp" / "pytest"),
                          "--junitxml", str(directory / "junit.xml"), *args], env,
                         on_spawn=lambda pid: runtime.add_run_process(run_id, pid),
                         on_exit=lambda pid: runtime.remove_run_process(run_id, pid))
            if code:
                raise runtime.TestFailure(code)
        return 0
    except BaseException as exc:
        # 先记下在途结果，finally 的 cleanup 失败不得将其掩盖（A134）
        outcome_error = exc
        raise
    finally:
        if heartbeat is not None:
            heartbeat.stop()
        if directory:
            with stage("cleanup"):
                try:
                    runtime.cleanup(directory)
                except Exception:
                    if outcome_error is not None:
                        LOG.exception("cleanup failed; preserving the original run outcome")
                    else:
                        raise
        runtime.unregister_run(run_id)
        # Any invocation counts as test activity, including a failed run.
        runtime.touch_session()


def main():
    import argparse
    import json
    import shutil

    parser = argparse.ArgumentParser(description="Owned test runs; no application database is reused.")
    parser.add_argument("action", choices=("run", "cleanup", "unit", "session-status", "session-end", "reaper"))
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    def interrupted(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    try:
        if args.action == "session-status":
            status = runtime.session_status()
            if status is None:
                legacy = runtime.legacy_diagnostic()
                if legacy:
                    print(json.dumps({"session_id": None, "alive": False, "legacy": legacy},
                                     indent=2, sort_keys=True))
                else:
                    print("no active test session")
            else:
                print(json.dumps(status, indent=2, sort_keys=True))
        elif args.action == "session-end":
            if not runtime.close_session("explicit"):
                LOG.info("no active test session")
        elif args.action == "reaper":
            runtime.reaper_loop()
        elif args.action == "cleanup":
            if len(args.arguments) != 1:
                raise runtime.SafetyError("cleanup requires one exact run UUID")
            runtime.explicit_cleanup(args.arguments[0])
        elif args.action == "unit":
            directory = runtime.RUNS / ("unit_" + uuid.uuid4().hex)
            env = run_environment(directory)
            env["KKMAIL_TEST_MODE"] = "unit"
            env.pop("KKMAIL_TEST_PG_PASSWORD", None)
            env.pop("KKMAIL_TEST_RUN_DIR", None)
            LOG.warning("quick mode: PostgreSQL suite NOT executed")
            try:
                return child([sys.executable, "-m", "pytest", "tests", "-q", "-ra",
                              "--cov=mail_core", "--cov-branch", "--cov-report=term:skip-covered",
                              "--cov-report=xml:" + str(directory / "coverage.xml"),
                              "--cov-report=json:" + str(directory / "coverage.json"), "--basetemp",
                              str(directory / "tmp" / "pytest"), *args.arguments], env)
            finally:
                # unit 运行目录不累积（A265）：coverage 汇总先抢救到固定位置
                # （每次覆盖，只留最近一次），其余产物随目录一并删除。
                for name, fixed in (("coverage.xml", "unit_coverage.xml"),
                                    ("coverage.json", "unit_coverage.json")):
                    try:
                        shutil.copyfile(directory / name, runtime.RUNS / fixed)
                    except OSError:
                        pass
                shutil.rmtree(directory, ignore_errors=True)
        else:
            return run(args.arguments)
        return 0
    except runtime.TestFailure as exc:
        return exc.code
    except KeyboardInterrupt:
        LOG.error("test run interrupted")
        return 130
    except runtime.SafetyError as exc:
        LOG.error("%s", exc)
        return 2
    except Exception as exc:
        # Connection and SQL exceptions may contain credentials: report type only.
        LOG.error("test runtime failed (%s); inspect dedicated test service", type(exc).__name__)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
