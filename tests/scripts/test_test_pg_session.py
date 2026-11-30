"""Session ownership, liveness, stale cleanup and legacy resource diagnostics."""

import importlib.util
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
import time

import pytest


ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "scripts" / "test_pg_runtime.py"
spec = importlib.util.spec_from_file_location("test_pg_session_runtime", PATH)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)
RUN_PATH = ROOT / "scripts" / "test_pg_run.py"
run_spec = importlib.util.spec_from_file_location("test_pg_session_run", RUN_PATH)
runner = importlib.util.module_from_spec(run_spec)
run_spec.loader.exec_module(runner)
runner.runtime = runtime


def test_legacy_project_is_reported_and_never_reclaimed(monkeypatch, tmp_path, caplog):
    events = []
    state = _state(datetime.now(timezone.utc).isoformat())
    _isolated_session(monkeypatch, tmp_path, state=state)
    monkeypatch.setattr(runtime, "session_instance_alive", lambda s: True)
    monkeypatch.setattr(runtime, "legacy_resources", lambda: ["legacy1", "legacy2"])
    monkeypatch.setattr(runtime, "docker", lambda *a, **k: events.append(a) or "")

    with caplog.at_level(logging.WARNING, logger="test_pg_runtime"):
        status = runtime.session_status()
        assert runtime.close_session("explicit") is True
    assert status["legacy"]
    assert "not reclaimed" in status["legacy"][0]
    assert "refusing to reclaim unowned legacy" in caplog.text
    projects = [args[args.index("-p") + 1] for args in events if "-p" in args]
    assert projects and runtime.LEGACY_PROJECT not in projects
    assert all(project == runtime.compose_project() for project in projects)


def test_legacy_resources_queries_retired_project(monkeypatch):
    calls = []
    monkeypatch.setattr(runtime, "docker", lambda *args: calls.append(args) or "abc\ndef")
    assert runtime.legacy_resources() == ["abc", "def"]
    assert "label=com.docker.compose.project=kkmail_test" in calls[0]


def test_session_status_without_session_reports_legacy(monkeypatch, tmp_path, capsys):
    _isolated_session(monkeypatch, tmp_path)
    monkeypatch.setattr(runtime, "legacy_resources", lambda: ["legacy1"])
    monkeypatch.setattr(sys, "argv", ["test_pg_run.py", "session-status"])
    assert runner.main() == 0
    output = capsys.readouterr().out
    assert "unowned legacy kkmail_test containers" in output
    assert "not reclaimed" in output


# --- session lifecycle ---------------------------------------------------------------

def _isolated_session(monkeypatch, tmp_path, *, state=None):
    session_dir = tmp_path / "session"
    session_dir.mkdir(exist_ok=True)
    monkeypatch.setattr(runtime, "SESSION_DIR", session_dir)
    monkeypatch.setattr(runtime, "SESSION_FILE", session_dir / "session.json")
    monkeypatch.setattr(runtime, "SESSION_LOCK", session_dir / "session.lock")
    monkeypatch.setattr(runtime, "REAPER_LOG", session_dir / "reaper.log")
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir(exist_ok=True)
    monkeypatch.setattr(runtime, "RUNS", runs_dir)
    monkeypatch.setenv("KKMAIL_TEST_PG_PASSWORD", "pw")
    monkeypatch.setenv("KKMAIL_TEST_SESSION_IDLE_S", "60")
    if state is not None:
        runtime.save_session(state)
    return session_dir


def _state(last_activity, *, reaper_pid=None, runs=None, container_id="pgcid",
           imap_container_id="imapcid", pg_port=22101, imap_port=22102):
    return {
        "session_id": "a" * 32,
        "root": str(runtime.ROOT),
        "project": runtime.compose_project(),
        "container_id": container_id,
        "imap_container_id": imap_container_id,
        "pg_port": pg_port,
        "imap_port": imap_port,
        "system_identifier": "sys",
        "created_at": last_activity,
        "last_activity": last_activity,
        "runs": runs or [],
        "active_runs": {},
        "reaper_pid": reaper_pid,
    }


class _Conn:
    def connect(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def scalar(self, statement):
        return "sys"


def test_reaper_should_close_uses_idle_threshold(monkeypatch, tmp_path):
    _isolated_session(monkeypatch, tmp_path)

    now = datetime.now(timezone.utc)
    recent = _state((now - timedelta(seconds=10)).isoformat())
    stale = _state((now - timedelta(seconds=61)).isoformat())
    assert runtime.reaper_should_close(recent, now=now) is False
    assert runtime.reaper_should_close(stale, now=now) is True


def test_session_status_reports_no_session_without_touching_service(monkeypatch, tmp_path):
    _isolated_session(monkeypatch, tmp_path)
    monkeypatch.setattr(runtime, "instance", lambda: pytest.fail("docker invoked"))
    assert runtime.session_status() is None


def test_session_status_observes_ports_and_degraded_runs(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc).isoformat()
    state = _state(now)
    state["active_runs"] = {"b" * 32: {"started_at": now, "heartbeat_at": now,
                                       "processes": [{"pid": 999999, "start": "missing"}]}}
    _isolated_session(monkeypatch, tmp_path, state=state)
    monkeypatch.setattr(runtime, "session_instance_alive", lambda s: True)
    monkeypatch.setattr(runtime, "legacy_resources", lambda: [])
    monkeypatch.setattr(runtime, "run_activity", lambda info, **kwargs: "unknown")
    status = runtime.session_status()
    assert status["pg_port"] == 22101
    assert status["imap_port"] == 22102
    assert status["run_states"]["b" * 32] == "unknown"
    assert status["degraded"] == ["run " + "b" * 32 + ": unknown"]


def test_close_session_without_state_is_noop(monkeypatch, tmp_path):
    _isolated_session(monkeypatch, tmp_path)
    monkeypatch.setattr(runtime, "docker", lambda *a, **k: pytest.fail("docker invoked"))
    assert runtime.close_session("explicit") is False


def test_close_session_cleans_runs_before_removing_containers(monkeypatch, tmp_path):
    events = []
    state = _state("2026-01-01T00:00:00+00:00", runs=["b" * 32])
    _isolated_session(monkeypatch, tmp_path, state=state)
    runs_dir = tmp_path / "runs"
    (runs_dir / ("b" * 32)).mkdir(parents=True)
    monkeypatch.setattr(runtime, "RUNS", runs_dir)
    monkeypatch.setattr(runtime, "session_instance_alive", lambda s: True)
    monkeypatch.setattr(runtime, "load_record", lambda d: {"state": "running", "container_id": "pgcid"})
    monkeypatch.setattr(runtime, "legacy_resources", lambda: [])
    monkeypatch.setattr(runtime, "cleanup", lambda d: events.append("clean"))
    monkeypatch.setattr(runtime, "docker", lambda *a, **k: events.append(("down", a)) if "down" in a else "")

    assert runtime.close_session("explicit") is True
    assert events[0] == "clean"
    assert events[1][0] == "down"
    assert runtime.compose_project() in events[1][1]
    assert "--volumes" in events[1][1]
    assert not runtime.SESSION_FILE.exists()


def test_close_session_refuses_unverifiable_registered_run(monkeypatch, tmp_path):
    state = _state(datetime.now(timezone.utc).isoformat(), runs=["b" * 32])
    _isolated_session(monkeypatch, tmp_path, state=state)
    runs_dir = tmp_path / "runs"
    (runs_dir / ("b" * 32)).mkdir(parents=True)
    monkeypatch.setattr(runtime, "RUNS", runs_dir)
    monkeypatch.setattr(runtime, "session_instance_alive", lambda s: True)
    monkeypatch.setattr(runtime, "load_record", lambda d: (_ for _ in ()).throw(runtime.SafetyError("boom")))
    monkeypatch.setattr(runtime, "docker", lambda *a, **k: pytest.fail("docker invoked"))

    with pytest.raises(runtime.SafetyError, match="unverifiable"):
        runtime.close_session("explicit")


def test_ensure_session_reuses_active_session_and_refreshes_activity(monkeypatch, tmp_path):
    old = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat()
    state = _state(old, reaper_pid=os.getpid())
    _isolated_session(monkeypatch, tmp_path, state=state)
    monkeypatch.setattr(runtime, "session_instance_alive", lambda s: True)
    monkeypatch.setattr(runtime, "start", lambda: pytest.fail("service restarted"))
    monkeypatch.setattr(runtime, "spawn_reaper", lambda s: None)

    result = runtime.ensure_session()
    assert result["last_activity"] != old
    assert runtime.load_session()["last_activity"] == result["last_activity"]


def test_ensure_session_rebuilds_after_stale_state(monkeypatch, tmp_path):
    state = _state("2026-01-01T00:00:00+00:00", runs=["b" * 32])
    _isolated_session(monkeypatch, tmp_path, state=state)
    events = []
    monkeypatch.setattr(runtime, "session_instance_alive", lambda s: False)
    monkeypatch.setattr(runtime, "_clean_registered_runs", lambda s: events.append("clean"))
    monkeypatch.setattr(runtime, "legacy_resources", lambda: [])
    monkeypatch.setattr(runtime, "docker", lambda *a, **k: events.append("down"))
    monkeypatch.setattr(runtime, "start", lambda: events.append("up"))
    monkeypatch.setattr(runtime, "instance", lambda: ("newcid", 23101))
    monkeypatch.setattr(runtime, "imap_instance", lambda: ("newimap", 23102))
    monkeypatch.setattr(runtime, "engine", lambda u: _Conn())
    monkeypatch.setattr(runtime, "spawn_reaper", lambda s: None)

    result = runtime.ensure_session()
    assert events == ["clean", "down", "up"]
    assert result["container_id"] == "newcid"
    assert result["imap_container_id"] == "newimap"
    assert result["pg_port"] == 23101
    assert result["imap_port"] == 23102
    assert result["runs"] == []
    assert not runtime.load_session()["last_activity"].startswith("2026-01-01")


def test_ensure_session_refuses_to_replace_session_with_active_run(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc).isoformat()
    state = _state(now)
    state["active_runs"] = {"b" * 32: {"started_at": now, "heartbeat_at": now,
                                       "processes": [runtime.process_identity(os.getpid())]}}
    _isolated_session(monkeypatch, tmp_path, state=state)
    monkeypatch.setattr(runtime, "session_instance_alive", lambda s: False)
    monkeypatch.setattr(runtime, "docker", lambda *a, **k: pytest.fail("docker invoked"))

    with pytest.raises(runtime.SafetyError, match="active or unverifiable"):
        runtime.ensure_session()
    assert runtime.load_session() is not None


def test_begin_run_reserves_inside_the_session_and_detects_replacement(monkeypatch, tmp_path):
    state = _state(datetime.now(timezone.utc).isoformat())
    _isolated_session(monkeypatch, tmp_path, state=state)
    monkeypatch.setattr(runtime, "session_instance_alive", lambda s: True)

    assert runtime.begin_run("b" * 32, session_id="other") is None
    assert runtime.begin_run("b" * 32, session_id=state["session_id"]) is not None
    saved = runtime.load_session()
    assert "b" * 32 in saved["active_runs"]
    assert saved["active_runs"]["b" * 32]["processes"][0]["pid"] == os.getpid()


def test_reaper_keeps_session_for_long_live_run_without_age_limit(monkeypatch, tmp_path):
    _isolated_session(monkeypatch, tmp_path)
    now = datetime.now(timezone.utc)
    old = (now - timedelta(hours=10)).isoformat()
    state = _state(old)
    state["active_runs"] = {"a" * 32: {
        "started_at": old,
        "heartbeat_at": old,
        "processes": [runtime.process_identity(os.getpid())],
    }}
    assert runtime.reaper_should_close(state, now=now) is False


def test_wrapper_exit_with_live_pytest_child_keeps_session(monkeypatch, tmp_path):
    _isolated_session(monkeypatch, tmp_path, state=_state(datetime.now(timezone.utc).isoformat()))
    monkeypatch.setattr(runtime, "session_instance_alive", lambda s: True)
    state = runtime.load_session()
    run_id = "a" * 32
    assert runtime.begin_run(run_id, session_id=state["session_id"]) is not None
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert runtime.add_run_process(run_id, child.pid) is True
        saved = runtime.load_session()
        old = (datetime.now(timezone.utc) - timedelta(hours=10)).isoformat()
        saved["last_activity"] = old
        saved["active_runs"][run_id]["started_at"] = old
        saved["active_runs"][run_id]["heartbeat_at"] = old
        saved["active_runs"][run_id]["processes"][0] = {"pid": 999999, "start": "gone"}
        runtime.save_session(saved)
        now = datetime.now(timezone.utc)
        # Fresh heartbeat grace cannot explain this: only the live child does.
        assert runtime.reaper_should_close(saved, now=now) is False
    finally:
        child.kill()
        child.wait()
        runtime.remove_run_process(run_id, child.pid)
    saved = runtime.load_session()
    saved["last_activity"] = old
    assert runtime.reaper_should_close(saved, now=now) is True


def test_begin_run_heartbeat_and_child_registry_persist(monkeypatch, tmp_path):
    _isolated_session(monkeypatch, tmp_path, state=_state(datetime.now(timezone.utc).isoformat()))
    monkeypatch.setattr(runtime, "session_instance_alive", lambda s: True)
    state = runtime.load_session()
    run_id = "a" * 32
    assert runtime.begin_run(run_id, session_id=state["session_id"]) is not None
    started = runtime.load_session()["active_runs"][run_id]
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert runtime.add_run_process(run_id, child.pid) is True
        saved = runtime.load_session()["active_runs"][run_id]
        assert any(process["pid"] == child.pid for process in saved["processes"])
        runtime.remove_run_process(run_id, child.pid)
        saved = runtime.load_session()["active_runs"][run_id]
        assert all(process["pid"] != child.pid for process in saved["processes"])
        time.sleep(0.01)
        assert runtime.heartbeat_run(run_id) is True
        saved = runtime.load_session()
        assert saved["active_runs"][run_id]["heartbeat_at"] != started["heartbeat_at"]
        assert saved["last_activity"] != started["started_at"]
    finally:
        child.kill()
        child.wait()


def test_dead_pid_does_not_block_idle_reclaim(monkeypatch, tmp_path):
    _isolated_session(monkeypatch, tmp_path)
    now = datetime.now(timezone.utc)
    state = _state((now - timedelta(seconds=120)).isoformat())
    state["active_runs"] = {"a" * 32: {
        "started_at": (now - timedelta(hours=5)).isoformat(),
        "heartbeat_at": (now - timedelta(hours=5)).isoformat(),
        "processes": [{"pid": 999999, "start": "gone"}],
    }}
    assert runtime.reaper_should_close(state, now=now) is True


def test_explicit_close_refuses_while_a_run_is_active(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    state = _state(now.isoformat())
    state["active_runs"] = {"a" * 32: {"started_at": now.isoformat(), "heartbeat_at": now.isoformat(),
                                       "processes": [runtime.process_identity(os.getpid())]}}
    _isolated_session(monkeypatch, tmp_path, state=state)
    monkeypatch.setattr(runtime, "docker", lambda *a, **k: pytest.fail("docker invoked"))
    with pytest.raises(runtime.SafetyError, match="active or unverifiable"):
        runtime.close_session("explicit")


def test_explicit_cleanup_refuses_active_run_and_removes_stale_registry(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    state = _state(now.isoformat(), runs=["b" * 32, "c" * 32])
    state["active_runs"] = {"b" * 32: {"started_at": now.isoformat(), "heartbeat_at": now.isoformat(),
                                       "processes": [runtime.process_identity(os.getpid())]}}
    _isolated_session(monkeypatch, tmp_path, state=state)
    runs_dir = tmp_path / "runs"
    for run_id in ("b" * 32, "c" * 32):
        (runs_dir / run_id).mkdir(parents=True)
    monkeypatch.setattr(runtime, "RUNS", runs_dir)
    monkeypatch.setattr(runtime, "cleanup", lambda d: None)

    with pytest.raises(runtime.SafetyError, match="active or unverifiable"):
        runtime.explicit_cleanup("b" * 32)
    runtime.explicit_cleanup("c" * 32)
    saved = runtime.load_session()
    assert saved["runs"] == ["b" * 32]
    assert "c" * 32 not in saved["active_runs"]


def test_spawn_reaper_preserves_concurrent_registry_updates(monkeypatch, tmp_path):
    from types import SimpleNamespace

    state = _state("2026-01-01T00:00:00+00:00")
    _isolated_session(monkeypatch, tmp_path, state=state)
    concurrent = dict(state, runs=["b" * 32])
    runtime.save_session(concurrent)
    monkeypatch.setattr(runtime, "_pid_alive", lambda pid: False)
    monkeypatch.setattr(runtime.subprocess, "Popen", lambda *a, **k: SimpleNamespace(pid=4242))

    runtime.spawn_reaper(state)

    current = runtime.load_session()
    assert current["runs"] == ["b" * 32]
    assert current["reaper_pid"] == 4242


def test_reaper_loop_retries_after_a_failed_cycle(monkeypatch, tmp_path):
    state = _state("2026-01-01T00:00:00+00:00", reaper_pid=os.getpid())
    _isolated_session(monkeypatch, tmp_path, state=state)
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)
    loads = {"n": 0}

    def fake_load():
        loads["n"] += 1
        return state if loads["n"] <= 2 else None

    monkeypatch.setattr(runtime, "load_session", fake_load)
    closes = []

    def fake_close(reason, *, only_if_idle=False):
        closes.append(reason)
        if len(closes) == 1:
            raise RuntimeError("transient docker failure")
        raise SystemExit

    monkeypatch.setattr(runtime, "close_session", fake_close)
    with pytest.raises(SystemExit):
        runtime.reaper_loop()
    assert len(closes) == 2


def test_ensure_session_respawns_dead_reaper_without_reentrant_lock(monkeypatch, tmp_path):
    import contextlib
    from types import SimpleNamespace

    state = _state("2026-01-01T00:00:00+00:00", reaper_pid=4242)
    _isolated_session(monkeypatch, tmp_path, state=state)
    monkeypatch.setattr(runtime, "session_instance_alive", lambda s: True)
    monkeypatch.setattr(runtime, "_pid_alive", lambda pid: False)
    monkeypatch.setattr(runtime.subprocess, "Popen", lambda *a, **k: SimpleNamespace(pid=5252))

    held = {"value": False}

    @contextlib.contextmanager
    def detecting_lock():
        assert not held["value"], "session_lock reentered"
        held["value"] = True
        try:
            yield
        finally:
            held["value"] = False

    monkeypatch.setattr(runtime, "session_lock", detecting_lock)
    result = runtime.ensure_session()
    assert result["reaper_pid"] is None
    assert runtime.load_session()["reaper_pid"] == 5252
