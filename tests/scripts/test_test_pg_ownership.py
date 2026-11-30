"""Process identity and heartbeat liveness rules for owned test runs."""

import importlib.util
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "scripts" / "test_pg_ownership.py"
spec = importlib.util.spec_from_file_location("test_pg_ownership", PATH)
ownership = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ownership)


def _now():
    return datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc)


def test_identity_state_detects_pid_reuse_by_start_marker(monkeypatch):
    monkeypatch.setattr(ownership, "pid_alive", lambda pid: True)
    monkeypatch.setattr(ownership, "process_start_marker", lambda pid: "new-start")
    assert ownership.identity_state({"pid": 42, "start": "old-start"}) == "dead"


def test_identity_state_alive_requires_matching_marker(monkeypatch):
    monkeypatch.setattr(ownership, "pid_alive", lambda pid: True)
    monkeypatch.setattr(ownership, "process_start_marker", lambda pid: "same")
    assert ownership.identity_state({"pid": 42, "start": "same"}) == "alive"
    assert ownership.identity_state({"pid": 42, "start": ""}) == "unknown"
    monkeypatch.setattr(ownership, "process_start_marker", lambda pid: None)
    assert ownership.identity_state({"pid": 42, "start": "same"}) == "unknown"


def test_identity_state_dead_when_process_missing(monkeypatch):
    monkeypatch.setattr(ownership, "pid_alive", lambda pid: False)
    assert ownership.identity_state({"pid": 42, "start": "same"}) == "dead"
    assert ownership.identity_state({"pid": 0, "start": "same"}) == "unknown"


def test_run_activity_prefers_any_live_child_over_heartbeat(monkeypatch):
    now = _now()
    info = {
        "heartbeat_at": (now - timedelta(hours=3)).isoformat(),
        "processes": [{"pid": 1, "start": "wrapper"}, {"pid": 2, "start": "pytest"}],
    }

    def check(identity):
        return "dead" if identity["pid"] == 1 else "alive"

    assert ownership.run_activity(info, now=now, check=check) == "active"


def test_run_activity_retains_when_identity_unverifiable():
    now = _now()
    info = {"heartbeat_at": (now - timedelta(hours=3)).isoformat(),
            "processes": [{"pid": 1, "start": "wrapper"}]}
    assert ownership.run_activity(info, now=now, check=lambda identity: "unknown") == "unknown"


def test_run_activity_grace_then_stale_after_heartbeat(monkeypatch):
    monkeypatch.setenv("KKMAIL_TEST_HEARTBEAT_GRACE_S", "60")
    now = _now()
    dead = lambda identity: "dead"
    fresh = {"heartbeat_at": (now - timedelta(seconds=30)).isoformat(),
             "processes": [{"pid": 1, "start": "wrapper"}]}
    expired = {"heartbeat_at": (now - timedelta(seconds=61)).isoformat(),
               "processes": [{"pid": 1, "start": "wrapper"}]}
    assert ownership.run_activity(fresh, now=now, check=dead) == "grace"
    assert ownership.run_activity(expired, now=now, check=dead) == "stale"


def test_run_activity_ignores_wall_clock_age_when_identity_lives():
    now = _now()
    info = {
        "started_at": (now - timedelta(hours=12)).isoformat(),
        "heartbeat_at": (now - timedelta(hours=12)).isoformat(),
        "processes": [{"pid": 1, "start": "wrapper"}],
    }
    assert ownership.run_activity(info, now=now, check=lambda identity: "alive") == "active"


def test_run_activity_without_identity_is_unknown():
    now = _now()
    assert ownership.run_activity({"heartbeat_at": now.isoformat()}, now=now) == "unknown"


def test_heartbeat_thread_updates_periodically_until_unregistered():
    import threading

    calls = []
    done = threading.Event()

    def update(run_id):
        calls.append(run_id)
        if len(calls) >= 3:
            done.set()
            return False
        return True

    beat = ownership.RunHeartbeat("a" * 32, update, interval=0.01)
    beat.start()
    assert done.wait(2)
    beat.stop()
    assert len(calls) >= 3  # multiple periods, not a single update
    assert all(run_id == "a" * 32 for run_id in calls)


def test_process_identity_works_for_current_process():
    identity = ownership.process_identity(os.getpid())
    assert identity["pid"] == os.getpid()
    assert identity["start"]
    assert ownership.identity_state(identity) == "alive"


def test_process_identity_is_stable_across_timezone_and_locale(monkeypatch):
    pid = os.getpid()
    monkeypatch.setenv("TZ", "UTC")
    monkeypatch.setenv("LC_ALL", "C")
    first = ownership.process_identity(pid)
    monkeypatch.setenv("TZ", "Asia/Shanghai")
    monkeypatch.setenv("LC_ALL", "zh_CN.UTF-8")
    second = ownership.process_identity(pid)
    assert second == first
    assert ownership.identity_state(second) == "alive"
