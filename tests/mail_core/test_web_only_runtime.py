"""Web-only runtime contract (t0242): no desktop sidecar mode remains.

The former sidecar-detection suite endorsed the Electron handshake
(``KKMAIL_SIDECAR`` + port 0). That semantics is removed wholesale; the
tests below pin the replacement contract instead: port 0 is always
invalid, legacy sidecar env vars are ignored, and OAuth metadata is
always the web runtime. The unrelated migration-refusal regression from
the old file is carried over unchanged.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from mail_core import __main__ as main_module
from mail_core.accounts.oauth_flow import get_oauth_metadata
from mail_core.config import ConfigError, load_config, reset_config


@pytest.fixture(autouse=True)
def _clean_config():
    reset_config()
    yield
    reset_config()


def test_port_zero_rejected_even_with_legacy_sidecar_env():
    with pytest.raises(ConfigError, match="invalid port: 0"):
        load_config({"MAIL_CORE_PORT": "0", "KKMAIL_SIDECAR": "1"})


def test_port_zero_rejected_without_sidecar_env():
    with pytest.raises(ConfigError, match="invalid port: 0"):
        load_config({"MAIL_CORE_PORT": "0"})


def test_oauth_metadata_always_web_without_origin(monkeypatch):
    monkeypatch.setenv("KKMAIL_SIDECAR", "1")
    monkeypatch.setenv("MAIL_CORE_PORT", "29654")
    monkeypatch.delenv("MAIL_CORE_PUBLIC_ORIGIN", raising=False)
    meta = get_oauth_metadata("microsoft")
    assert meta["runtime_mode"] == "web"
    assert meta["default_client_type"] == "confidential"
    assert meta["redirect_uri"] is None
    assert meta["origin_configured"] is False


def test_oauth_metadata_web_with_trusted_origin(monkeypatch):
    monkeypatch.setenv("KKMAIL_SIDECAR", "1")
    monkeypatch.setenv("MAIL_CORE_PUBLIC_ORIGIN", "https://mail.example.test")
    meta = get_oauth_metadata("microsoft")
    assert meta["runtime_mode"] == "web"
    assert meta["redirect_uri"] == (
        "https://mail.example.test/api/accounts/oauth/callback/microsoft"
    )
    assert meta["origin_configured"] is True


def test_main_port_zero_is_argparse_error(monkeypatch):
    monkeypatch.setenv("KKMAIL_SIDECAR", "1")
    monkeypatch.delenv("MAIL_CORE_PORT", raising=False)
    with pytest.raises(SystemExit) as excinfo:
        main_module.main(["--port", "0", "--skip-migrations", "--no-worker"])
    assert excinfo.value.code == 2


def test_run_migrations_refuses_multiple_alembic_version_rows(monkeypatch):
    class FakeResult:
        def scalars(self):
            return self

        def all(self):
            return ["20261107_0001", "20261108_0002"]

    class FakeConn:
        def execute(self, statement):
            return FakeResult()

        def rollback(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class FakeEngine:
        def connect(self):
            return FakeConn()

        def dispose(self):
            pass

    monkeypatch.setattr(
        "mail_core.db.baseline.create_engine", lambda url: FakeEngine()
    )
    monkeypatch.setattr(
        "mail_core.db.baseline.inspect",
        lambda conn: SimpleNamespace(get_table_names=lambda: ["alembic_version"]),
    )
    monkeypatch.setattr(
        "mail_core.db.session.database_url", lambda: "postgresql://unused-for-test"
    )
    with pytest.raises(RuntimeError, match="alembic_version"):
        main_module.run_migrations()
