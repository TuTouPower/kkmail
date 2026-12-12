import pytest
from fastapi.testclient import TestClient

from mail_core.api.app import _code_schema_head, app
from mail_core.__main__ import main as mail_core_main


def test_health_reports_schema_head():
    res = TestClient(app).get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["service"] == "mail-core"
    assert body["schema_head"] == _code_schema_head()
    assert body["schema_head"]


def test_health_never_returns_instance_token(monkeypatch):
    # A386 semantic change (user decision, option B): the instance token
    # is delivered to the sidecar only through the private startup
    # channel (spawn environment); /health must never echo it in an HTTP
    # response header, where any local network peer could read it. This
    # replaces the previous test that asserted the header echo.
    token = "instance-token-for-health-test"
    client = TestClient(app)
    monkeypatch.setenv("KKMAIL_INSTANCE_TOKEN", token)

    res = client.get("/health")
    assert res.status_code == 200
    assert "X-Instance-Token" not in res.headers
    assert token not in res.text

    monkeypatch.delenv("KKMAIL_INSTANCE_TOKEN")
    res_without_token = client.get("/health")
    assert res_without_token.status_code == 200
    assert "X-Instance-Token" not in res_without_token.headers


def test_instance_token_is_not_accepted_as_a_command_line_argument(capsys):
    with pytest.raises(SystemExit) as error:
        mail_core_main(["--instance-token", "visible-in-process-list"])

    assert error.value.code == 2
    assert (
        "unrecognized arguments: --instance-token visible-in-process-list" in capsys.readouterr().err
    )


def test_ready_without_db_returns_503(monkeypatch):
    """When DB is unreachable, /ready must be 503 (not a false ready)."""
    from sqlalchemy.exc import OperationalError

    class Boom:
        def connect(self):
            raise OperationalError("SELECT 1", {}, Exception("db down"))

    monkeypatch.setattr("mail_core.db.session.get_engine", lambda url=None: Boom())
    res = TestClient(app).get("/ready")
    assert res.status_code == 503
    body = res.json()
    assert body["status"] == "not_ready"
    assert body["reason"] == "database: OperationalError"
    assert "db down" not in res.text  # no driver detail leak


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar(self):
        return self._value


def _engine_with_revision(rev):
    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        # t095: /ready reads via AUTOCOMMIT Core connection.
        def execution_options(self, **_kwargs):
            return self

        def execute(self, *_a, **_k):
            return _Result(rev)

    class Engine:
        def connect(self):
            return Conn()

    return Engine()


class _Listener:
    def __init__(self, alive, listen_ready=None):
        self.is_alive = alive
        # /ready requires a successful LISTEN, not merely a reconnecting thread.
        self.listen_ready = alive if listen_ready is None else listen_ready


def _patch_ready(monkeypatch, *, rev, coordinator: bool = True):
    monkeypatch.setattr("mail_core.mail.storage.health.get_current_schema_revision", lambda: rev)
    monkeypatch.setattr("mail_core.readiness.coordinator_active_now", lambda: coordinator)
    from mail_core.readiness import get_readiness_probe
    get_readiness_probe().invalidate()


def test_ready_ok_when_db_at_head_and_coordinator_running(monkeypatch):
    _patch_ready(monkeypatch, rev=_code_schema_head(), coordinator=True)
    res = TestClient(app).get("/ready")
    assert res.status_code == 200
    assert res.json()["status"] == "ready"
    assert res.json()["coordinator"] is True
    assert res.json()["schema_revision"] == _code_schema_head()


def test_ready_503_when_schema_behind(monkeypatch):
    _patch_ready(monkeypatch, rev="old", coordinator=True)
    res = TestClient(app).get("/ready")
    assert res.status_code == 503
    assert res.json()["reason"] == "schema_out_of_date"


def test_ready_503_when_coordinator_required_but_stopped(monkeypatch):
    monkeypatch.setenv("MAIL_CORE_REQUIRE_WORKER_READY", "1")
    _patch_ready(monkeypatch, rev=_code_schema_head(), coordinator=False)
    res = TestClient(app).get("/ready")
    assert res.status_code == 503
    assert res.json()["reason"] == "coordinator_not_running"


def test_ready_200_when_coordinator_stopped_but_not_required(monkeypatch):
    _patch_ready(monkeypatch, rev=_code_schema_head(), coordinator=False)
    res = TestClient(app).get("/ready")
    assert res.status_code == 200
    assert res.json()["coordinator"] is False
