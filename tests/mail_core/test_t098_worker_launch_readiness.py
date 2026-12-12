"""t098 updated for t0243: embedded-coordinator launch mode and /ready.

The former liveness-stamp/DB-heartbeat readiness matrix was retired with
mail_core.liveness and worker.heartbeat; /ready now checks DB + schema +
the in-process coordinator pool.
"""

from __future__ import annotations

import os
import threading

import pytest
from fastapi.testclient import TestClient

from mail_core.api.app import _code_schema_head, app
from mail_core.config.loader import load_config, resolve_embedded_worker
from mail_core.readiness import get_readiness_probe


@pytest.fixture(autouse=True)
def _clean_worker_env(monkeypatch):
    for name in ("MAIL_CORE_EMBEDDED_WORKER", "MAIL_CORE_REQUIRE_WORKER_READY"):
        monkeypatch.delenv(name, raising=False)
    get_readiness_probe().invalidate()
    yield
    get_readiness_probe().invalidate()


def test_ac001_resolve_embedded_worker_matrix():
    assert resolve_embedded_worker({}) is True
    assert resolve_embedded_worker({"MAIL_CORE_EMBEDDED_WORKER": "0"}) is False
    assert resolve_embedded_worker({"MAIL_CORE_EMBEDDED_WORKER": "1"}) is True
    assert resolve_embedded_worker({"MAIL_CORE_EMBEDDED_WORKER": "1"}, cli_no_worker=True) is False
    assert resolve_embedded_worker({"MAIL_CORE_EMBEDDED_WORKER": "0"}, cli_no_worker=True) is False
    assert load_config({}).embedded_worker is True
    assert load_config({"MAIL_CORE_EMBEDDED_WORKER": "0"}).embedded_worker is False


def _run_main(monkeypatch, argv, *, env: dict[str, str] | None = None):
    from mail_core.__main__ import main as mail_core_main

    started = threading.Event()
    monkeypatch.setattr("mail_core.worker.main.run", lambda *a, **k: started.set())
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)
    for key, value in (env or {}).items():
        monkeypatch.setenv(key, value)
    mail_core_main(["--skip-migrations", "--host", "127.0.0.1", "--port", "18123", *argv])
    return started


def test_ac001_main_no_worker_publishes_mode_and_starts_no_thread(monkeypatch):
    started = _run_main(monkeypatch, ["--no-worker"])
    assert not started.wait(timeout=0.5), "embedded coordinator thread must not start"
    assert os.environ["MAIL_CORE_EMBEDDED_WORKER"] == "0"


def test_ac001_main_env_zero_starts_no_thread(monkeypatch):
    started = _run_main(monkeypatch, [], env={"MAIL_CORE_EMBEDDED_WORKER": "0"})
    assert not started.wait(timeout=0.5)
    assert os.environ["MAIL_CORE_EMBEDDED_WORKER"] == "0"


def test_ac001_main_default_starts_embedded_thread_and_publishes_mode(monkeypatch):
    started = _run_main(monkeypatch, [])
    assert started.wait(timeout=5), "embedded coordinator thread must start by default"
    assert os.environ["MAIL_CORE_EMBEDDED_WORKER"] == "1"


def _patch_ready(monkeypatch, *, coordinator: bool):
    monkeypatch.setattr("mail_core.mail.storage.health.get_current_schema_revision", lambda: _code_schema_head())
    monkeypatch.setattr("mail_core.readiness.coordinator_active_now", lambda: coordinator)


def test_ready_200_when_coordinator_running(monkeypatch):
    _patch_ready(monkeypatch, coordinator=True)
    res = TestClient(app).get("/ready")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ready"
    assert body["coordinator"] is True
    assert body["schema_revision"] == _code_schema_head()


def test_ready_503_when_coordinator_required_but_stopped(monkeypatch):
    monkeypatch.setenv("MAIL_CORE_REQUIRE_WORKER_READY", "1")
    _patch_ready(monkeypatch, coordinator=False)
    res = TestClient(app).get("/ready")
    assert res.status_code == 503
    body = res.json()
    assert body["status"] == "not_ready"
    assert body["coordinator"] is False
    assert body["reason"] == "coordinator_not_running"
