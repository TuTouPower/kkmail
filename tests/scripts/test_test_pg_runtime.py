"""Safety, ownership and session isolation for the dedicated test services."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


runtime = _load("test_pg_runtime", "test_pg_runtime.py")
runner = _load("test_pg_run", "test_pg_run.py")
runner.runtime = runtime
PATH = ROOT / "scripts" / "test_pg_runtime.py"


# Non-PG / business-URL strings below are rejection fixtures for guard_database();
# this suite never connects to a SQLite database.
@pytest.mark.parametrize("url", [
    "", "sqlite:///kkmail_test_example", "postgresql://u:p@127.0.0.1/business",
    "postgresql://u:p@remote/kkmail_test_" + "a" * 32,
    "postgresql://u:p@127.0.0.1/kkmail_test_" + "a" * 32 + "?dbname=business",
    "postgresql://u:p@127.0.0.1/kkmail_test_" + "a" * 32 + "?host=remote",
])
def test_reject_unsafe_url_before_connecting(url):
    with pytest.raises(runtime.SafetyError):
        runtime.checked_url(url)


def test_accept_exact_owned_database_shape():
    url = runtime.checked_url("postgresql+psycopg://u:p@127.0.0.1:15433/kkmail_test_" + "a" * 32)
    assert url.database == "kkmail_test_" + "a" * 32


def test_direct_pytest_requires_ownership_even_with_safe_name(monkeypatch):
    monkeypatch.setenv("MAIL_CORE_DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1/kkmail_test_" + "a" * 32)
    monkeypatch.delenv("KKMAIL_TEST_RUN_DIR", raising=False)
    with pytest.raises(runtime.SafetyError, match="ownership"):
        runtime.guard_database()


def test_no_password_fails_without_invoking_docker(monkeypatch):
    monkeypatch.delenv("KKMAIL_TEST_PG_PASSWORD", raising=False)
    monkeypatch.setattr(runtime, "docker", lambda *a, **k: pytest.fail("docker invoked"))
    with pytest.raises(runtime.SafetyError, match="KKMAIL_TEST_PG_PASSWORD"):
        runtime.start()


def test_missing_password_error_hints_env_test(monkeypatch):
    monkeypatch.delenv("KKMAIL_TEST_PG_PASSWORD", raising=False)
    with pytest.raises(runtime.SafetyError, match=r"\.env\.test.*(main|worktree)"):
        runtime.password()


@pytest.mark.parametrize("raw_url", [None, "postgresql://user:must-not-appear@127.0.0.1/business"])
def test_direct_pytest_refuses_before_collection_without_leaking_secrets(raw_url, tmp_path):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("MAIL_CORE_", "KKMAIL_TEST_"))}
    env["TMPDIR"] = str(tmp_path)
    if raw_url:
        env["MAIL_CORE_DATABASE_URL"] = raw_url
    result = subprocess.run([sys.executable, "-m", "pytest", "tests/mail_core/test_schema_pg.py", "--collect-only", "-q"],
                            cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "ERROR" in result.stderr
    assert "must-not-appear" not in result.stdout + result.stderr


def test_docker_failure_surfaces_redacted_stderr(monkeypatch):
    from types import SimpleNamespace

    def fake_run(cmd, **kwargs):
        return SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="daemon boom password=hunter2 token: abc123 "
                   "KKMAIL_TEST_PG_PASSWORD=s3cret postgres://u:p4ss@127.0.0.1/db",
        )

    monkeypatch.setattr(runtime.subprocess, "run", fake_run)
    with pytest.raises(runtime.SafetyError) as excinfo:
        runtime.docker("ps")
    message = str(excinfo.value)
    assert "daemon boom" in message
    assert "hunter2" not in message
    assert "abc123" not in message
    assert "s3cret" not in message
    assert "p4ss" not in message


def test_child_does_not_signal_group_after_process_already_exited(monkeypatch):
    killed = []

    class FakeProcess:
        pid = 424242

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0

    monkeypatch.setattr(runner.subprocess, "Popen", lambda *a, **k: FakeProcess())
    monkeypatch.setattr(runner.os, "killpg", lambda pgid, sig: killed.append((pgid, sig)))
    assert runner.child(["true"], {}) == 0
    assert killed == []


# --- per-worktree compose isolation -------------------------------------------------

def test_compose_project_is_stable_and_scoped_to_canonical_root(tmp_path):
    first = runtime.compose_project(tmp_path / "worktree-a")
    second = runtime.compose_project(tmp_path / "worktree-b")
    assert first.startswith("kkmail_test_")
    assert first != second
    assert first != runtime.LEGACY_PROJECT
    assert runtime.compose_project((tmp_path / "worktree-a").resolve()) == first
    command = runtime.compose_command(tmp_path / "worktree-a")
    assert command[:3] == ["compose", "-p", first]
    assert str(runtime.COMPOSE_FILE) in command


def test_compose_declares_os_assigned_loopback_ports():
    text = (ROOT / "config/test_pg_compose.yaml").read_text()
    assert '127.0.0.1::5432' in text
    assert '127.0.0.1::143' in text
    assert "15433" not in text
    assert "1143" not in text


def _fake_instances(monkeypatch, *, pg_port=22101, imap_port=22102, project=None):
    project = project or runtime.compose_project()
    calls = []

    def fake_docker(*args):
        calls.append(args)
        if "ps" in args:
            return args[-1] + "cid"
        service = "postgres" if args[-1] == "postgrescid" else "imap"
        info = {
            "Id": args[-1],
            "Config": {"Labels": {
                "com.docker.compose.project": project,
                ("io.kkmail.test_pg" if service == "postgres" else "io.kkmail.test_imap"): "v1",
            }},
            "NetworkSettings": {"Ports": {
                "5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(pg_port)}],
                "143/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(imap_port)}],
            }},
        }
        return json.dumps([info])

    monkeypatch.setattr(runtime, "docker", fake_docker)
    return calls


def test_instances_read_dynamic_ports_from_container_inspect(monkeypatch):
    _fake_instances(monkeypatch)
    assert runtime.instance() == ("postgrescid", 22101)
    assert runtime.imap_instance() == ("imapcid", 22102)


def test_instance_rejects_container_from_another_worktree(monkeypatch):
    _fake_instances(monkeypatch, project=runtime.LEGACY_PROJECT)
    with pytest.raises(runtime.SafetyError, match="unregistered"):
        runtime.instance()


def test_instance_requires_loopback_binding(monkeypatch):
    calls = _fake_instances(monkeypatch)
    original = runtime.docker
    runtime.docker = lambda *args: original(*args).replace('"127.0.0.1"', '"0.0.0.0"')
    try:
        with pytest.raises(runtime.SafetyError, match="loopback"):
            runtime.instance()
    finally:
        runtime.docker = original


def test_run_environment_propagates_dynamic_ports(tmp_path):
    session = {"pg_port": 22201, "imap_port": 22202, "container_id": "postgrescid"}
    env = runner.run_environment(tmp_path / "run", session)
    assert env["KKMAIL_TEST_PG_PORT"] == "22201"
    assert env["KKMAIL_TEST_PG_CONTAINER"] == "postgrescid"
    assert env["MAIL_CORE_IMAP_PORT"] == "22202"
    assert env["MAIL_CORE_IMAP_HOST"] == "127.0.0.1"


# --- run pipeline --------------------------------------------------------------------

def _stub_run_pipeline(monkeypatch, tmp_path, *, test_code, cleanup_side_effect=None):
    directory = tmp_path / "run"
    record = {"port": 22101, "database": "kkmail_test_" + "a" * 32, "run_id": "a" * 32}
    session = {"session_id": "s", "pg_port": 22101, "imap_port": 22102, "container_id": "pgcid"}
    monkeypatch.setenv("KKMAIL_TEST_PG_PASSWORD", "pw")
    events = []
    monkeypatch.setattr(runtime, "ensure_session", lambda: events.append("ensure") or session)
    monkeypatch.setattr(runtime, "begin_run", lambda rid, **kw: events.append("begin") or session)
    monkeypatch.setattr(runtime, "create_run", lambda rid: events.append("create") or (directory, record))
    monkeypatch.setattr(runtime, "add_run_process",
                        lambda rid, pid: events.append(("add", pid)) or True)
    monkeypatch.setattr(runtime, "remove_run_process",
                        lambda rid, pid: events.append(("remove", pid)))
    monkeypatch.setattr(runtime, "heartbeat_run", lambda rid: True)
    monkeypatch.setattr(runtime, "unregister_run", lambda rid: events.append("unregister"))
    monkeypatch.setattr(runtime, "touch_session", lambda: events.append("touch"))
    monkeypatch.setattr(runtime, "guard_database", lambda: None)

    class FakeHeartbeat:
        def __init__(self, run_id, update):
            events.append("heartbeat-start")

        def start(self):
            pass

        def stop(self):
            events.append("heartbeat-stop")

    monkeypatch.setattr(runtime, "RunHeartbeat", FakeHeartbeat)
    calls = {"n": 0}

    def fake_child(command, env, **kwargs):
        calls["n"] += 1
        pid = 7000 + calls["n"]
        if kwargs.get("on_spawn"):
            kwargs["on_spawn"](pid)
        if kwargs.get("on_exit"):
            kwargs["on_exit"](pid)
        return 0 if calls["n"] == 1 else test_code

    monkeypatch.setattr(runner, "child", fake_child)
    if cleanup_side_effect is not None:
        monkeypatch.setattr(runtime, "cleanup", cleanup_side_effect)
    else:
        monkeypatch.setattr(runtime, "cleanup", lambda d: events.append("cleanup"))
    return directory, events


def test_run_preserves_test_failure_code_when_cleanup_raises(monkeypatch, tmp_path):
    def bad_cleanup(directory):
        raise RuntimeError("cleanup boom")

    _stub_run_pipeline(monkeypatch, tmp_path, test_code=7, cleanup_side_effect=bad_cleanup)
    with pytest.raises(runtime.TestFailure) as excinfo:
        runner.run([])
    assert excinfo.value.code == 7


def test_run_surfaces_cleanup_error_when_tests_passed(monkeypatch, tmp_path):
    def bad_cleanup(directory):
        raise RuntimeError("cleanup boom")

    _stub_run_pipeline(monkeypatch, tmp_path, test_code=0, cleanup_side_effect=bad_cleanup)
    with pytest.raises(RuntimeError, match="cleanup boom"):
        runner.run([])


def test_run_reserves_ownership_before_database_allocation(monkeypatch, tmp_path):
    _, events = _stub_run_pipeline(monkeypatch, tmp_path, test_code=0)
    assert runner.run([]) == 0
    assert events[:4] == ["ensure", "begin", "heartbeat-start", "create"]
    assert ("add", 7001) in events and ("remove", 7001) in events
    assert ("add", 7002) in events and ("remove", 7002) in events
    assert events[-3:] == ["cleanup", "unregister", "touch"]


def _stub_unit_main(monkeypatch, tmp_path, *, child_code):
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    monkeypatch.setattr(runtime, "RUNS", runs_dir)
    monkeypatch.setattr(runtime, "ROOT", tmp_path)
    captured = {}

    def fake_child(command, env, **kwargs):
        directory = Path(env["KKMAIL_TEST_REPORT_DIR"])
        captured["dir"] = directory
        (directory / "coverage.xml").write_text("<coverage/>")
        (directory / "coverage.json").write_text("{}")
        return child_code

    monkeypatch.setattr(runner, "child", fake_child)
    monkeypatch.setattr(sys, "argv", ["test_pg_run.py", "unit"])
    return runs_dir, captured


def test_unit_mode_removes_run_directory_and_keeps_coverage_summary(monkeypatch, tmp_path):
    runs_dir, captured = _stub_unit_main(monkeypatch, tmp_path, child_code=0)
    assert runner.main() == 0
    assert not captured["dir"].exists()
    assert (runs_dir / "unit_coverage.xml").read_text() == "<coverage/>"
    assert (runs_dir / "unit_coverage.json").read_text() == "{}"


def test_unit_mode_removes_run_directory_even_on_failure(monkeypatch, tmp_path):
    runs_dir, captured = _stub_unit_main(monkeypatch, tmp_path, child_code=3)
    assert runner.main() == 3
    assert not captured["dir"].exists()


def test_required_pg_skip_is_failure_report_not_internal_error(tmp_path):
    probe = tmp_path / "test_skip_probe.py"
    probe.write_text("import pytest\ndef test_probe():\n    pytest.skip('PG required')\n")
    env = os.environ.copy()
    env.update(MAIL_CORE_REQUIRE_DB="1", MAIL_CORE_DATABASE_URL="unused", TMPDIR=str(tmp_path))
    driver = """
from types import SimpleNamespace
import sys
import pytest
from tests.mail_core.conftest import pytest_runtest_makereport
raise SystemExit(pytest.main([sys.argv[1], '-q'], plugins=[SimpleNamespace(pytest_runtest_makereport=pytest_runtest_makereport)]))
"""
    result = subprocess.run([sys.executable, "-c", driver, str(probe)], cwd=ROOT,
                            env=env, capture_output=True, text=True)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "database test skipped during required full suite" in result.stdout
    assert "INTERNALERROR" not in result.stdout + result.stderr


# --- pg client wrappers follow the owned dynamic container ---------------------------

def _fake_docker_recording(tmp_path):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    capture = tmp_path / "docker-argv.txt"
    script = fake_bin / "docker"
    script.write_text(
        "#!/bin/sh\n"
        "{\n"
        "  for arg in \"$@\"; do printf '%s\\n' \"$arg\"; done\n"
        "  printf '%s\\n' '---'\n"
        "} >> \"$DOCKER_CAPTURE\"\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return fake_bin, capture


@pytest.mark.parametrize("wrapper,expected", [("pg_dump", "pg_dump"), ("pg_restore", "pg_restore")])
def test_pg_client_wrapper_uses_session_container_and_maps_port(tmp_path, wrapper, expected):
    fake_bin, capture = _fake_docker_recording(tmp_path)
    session_file = tmp_path / "session.json"
    session_file.write_text(json.dumps({"container_id": "owned-container", "pg_port": 23456}))
    env = os.environ.copy()
    env.update(
        PATH=f"{fake_bin}{os.pathsep}{env.get('PATH', '')}",
        DOCKER_CAPTURE=str(capture),
        PYTHON=sys.executable,
        KKMAIL_TEST_SESSION_FILE=str(session_file),
    )
    env.pop("KKMAIL_TEST_PG_CONTAINER", None)
    env.pop("KKMAIL_TEST_PG_PORT", None)
    result = subprocess.run(
        [str(ROOT / "scripts" / "test_pg_client" / wrapper),
         "postgresql://u:p@127.0.0.1:23456/kkmail_test_db"],
        env=env, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    argv = capture.read_text(encoding="utf-8").splitlines()
    assert "owned-container" in argv
    assert expected in argv
    assert "postgresql://u:p@127.0.0.1:5432/kkmail_test_db" in argv


def test_start_recreates_owned_volume_when_password_no_longer_matches(monkeypatch):
    events = []
    monkeypatch.setenv("KKMAIL_TEST_PG_PASSWORD", "pw")
    monkeypatch.setattr(runtime, "docker", lambda *args: events.append(args) or "")
    monkeypatch.setattr(runtime, "instance", lambda: ("pgcid", 22101))
    monkeypatch.setattr(runtime, "imap_instance", lambda: ("imapcid", 22102))
    monkeypatch.setattr(runtime, "_wait_for_imap", lambda port: None)
    calls = {"n": 0}

    def auth(port, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise runtime.SafetyError("auth failed")

    monkeypatch.setattr(runtime, "_wait_for_pg_auth", auth)
    runtime.start()
    downs = [args for args in events if "down" in args]
    assert downs and "--volumes" in downs[0]
    assert calls["n"] == 2
