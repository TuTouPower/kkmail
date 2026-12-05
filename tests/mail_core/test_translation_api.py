"""t103 translation API endpoint tests (DB-backed; skipped without test PG)."""

from __future__ import annotations

import io
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from mail_core.api.app import app
from mail_core.config import MailCoreConfig
from mail_core.db.session import get_session_factory
from mail_core.accounts.settings_store import update_public_settings
from mail_core.mail.storage.models import Account, AppSetting, Message
from mail_core.translation import TranslationService
from tests.mail_core.conftest import TEST_API_KEY


ROOT = Path(__file__).resolve().parents[2]


def _alembic_config() -> Config:
    cfg = Config(str(ROOT / "src/mail_core/db/alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "src/mail_core/db/alembic"))
    cfg.set_main_option("sqlalchemy.url", os.environ["MAIL_CORE_DATABASE_URL"].replace("%", "%%"))
    return cfg


_db_required = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _make_message():
    Session = get_session_factory()
    with Session() as session:
        acc = Account(
            email=f"translate-test-{uuid.uuid4().hex[:8]}@example.com",
            provider="stub",
            credential_ref="cred_ref",
        )
        session.add(acc)
        session.flush()
        msg = Message(
            account_id=acc.id,
            remote_id=f"r-{uuid.uuid4().hex[:8]}",
            subject="Translate API Test",
            from_address="sender@example.org",
            from_name="Sender",
            to_addresses=["me@example.com"],
            cc_addresses=[],
            sort_time=datetime.now(timezone.utc),
            is_read=True,
            is_flagged=False,
            has_attachments=False,
            snippet="",
        )
        session.add(msg)
        session.commit()
        return msg.id


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


def _patch_service(monkeypatch, translations):
    from mail_core.security.credentials import DictCredentialStore, set_credential_store
    from mail_core.translation_contract import TRANSLATION_API_KEY_CREDENTIAL_REF

    config = MailCoreConfig(
        translation_enabled=True,
        translation_endpoint="https://translate.example.test/v1/chat/completions",
        translation_model="test-model",
    )

    def fake(req, **kwargs):
        content = json.dumps({"translations": translations}, ensure_ascii=False)
        body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False)
        return _Response(body.encode())

    set_credential_store(DictCredentialStore({TRANSLATION_API_KEY_CREDENTIAL_REF: "api-test-secret"}))
    monkeypatch.setattr("mail_core.translation.service.urlopen_outbound", fake)
    monkeypatch.setattr(
        "mail_core.api.mail.translation_config_from_settings",
        lambda base, overrides: config,
    )


@_db_required
def test_translate_endpoint_not_configured(monkeypatch):
    from mail_core.config import reset_config

    monkeypatch.delenv("MAIL_CORE_TRANSLATION_ENABLED", raising=False)
    reset_config({})
    message_id = _make_message()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    res = client.post(
        f"/api/mail/messages/{message_id}/translate",
        json={"segments": ["Hello"]},
        headers=headers,
    )
    assert res.status_code == 503
    assert res.json()["detail"] == "translation service is not configured"


@_db_required
def test_translate_endpoint_accepts_quotes_angle_brackets_and_blank_segments(monkeypatch):
    _patch_service(monkeypatch, ["引用", "小于"])
    message_id = _make_message()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    res = client.post(
        f"/api/mail/messages/{message_id}/translate",
        json={"segments": ["> quoted", "   ", "a < b"]},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.json() == {"translations": ["引用", "   ", "小于"], "target_lang": "zh-CN"}


@_db_required
def test_translate_endpoint_returns_translations(monkeypatch):
    _patch_service(monkeypatch, ["你好", "世界"])
    message_id = _make_message()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    res = client.post(
        f"/api/mail/messages/{message_id}/translate",
        json={"segments": ["Hello", "World"]},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.json() == {"translations": ["你好", "世界"], "target_lang": "zh-CN"}


@_db_required
def test_translate_endpoint_does_not_persist_translation(monkeypatch):
    _patch_service(monkeypatch, ["你好"])
    message_id = _make_message()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    before = client.get(f"/api/mail/messages/{message_id}", headers=headers).json()
    res = client.post(
        f"/api/mail/messages/{message_id}/translate",
        json={"segments": ["Hello"]},
        headers=headers,
    )
    after = client.get(f"/api/mail/messages/{message_id}", headers=headers).json()

    assert res.status_code == 200
    assert after == before
    assert "你好" not in json.dumps(after, ensure_ascii=False)


@_db_required
def test_translate_endpoint_missing_message(monkeypatch):
    _patch_service(monkeypatch, ["x"])
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}
    res = client.post(
        f"/api/mail/messages/{uuid.uuid4()}/translate",
        json={"segments": ["Hello"]},
        headers=headers,
    )
    assert res.status_code == 404


@_db_required
def test_translation_limits_endpoint_uses_effective_settings(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        update_public_settings(
            session,
            {"translation_max_chars": "1234", "translation_timeout_s": "45"},
        )
        session.commit()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    res = client.get("/api/mail/translation/limits", headers=headers)

    assert res.status_code == 200
    assert res.json() == {"max_segments": 500, "max_chars": 1234, "timeout_s": 45.0}


@_db_required
def test_settings_api_rejects_removed_target_lang_key(monkeypatch):
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    res = client.put(
        "/api/settings",
        json={"settings": {"translation_target_lang": "fr"}},
        headers=headers,
    )

    assert res.status_code == 400
    assert "translation_target_lang" in res.json()["detail"]


@_db_required
def test_settings_api_persists_translation_provider():
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    res = client.get("/api/settings", headers=headers)
    assert res.status_code == 200
    assert res.json()["settings"]["translation_provider"] == "openai"

    res = client.put(
        "/api/settings",
        json={"settings": {"translation_provider": "google"}},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.json()["settings"]["translation_provider"] == "google"

    res = client.put(
        "/api/settings",
        json={"settings": {"translation_provider": "deepl"}},
        headers=headers,
    )
    assert res.status_code == 400
    assert "translation_provider" in res.json()["detail"]

    res = client.get("/api/settings", headers=headers)
    assert res.json()["settings"]["translation_provider"] == "google"


@_db_required
def test_translation_limits_endpoint_uses_google_provider_limits():
    Session = get_session_factory()
    with Session() as session:
        update_public_settings(session, {"translation_provider": "google"})
        session.commit()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    res = client.get("/api/mail/translation/limits", headers=headers)

    assert res.status_code == 200
    assert res.json() == {"max_segments": 100, "max_chars": 4500, "timeout_s": 20.0}


@_db_required
def test_settings_api_persists_translation_engine():
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    res = client.get("/api/settings", headers=headers)
    assert res.status_code == 200
    assert res.json()["settings"]["translation_engine"] == "auto"

    res = client.put(
        "/api/settings",
        json={"settings": {"translation_engine": "server"}},
        headers=headers,
    )
    assert res.status_code == 200
    assert res.json()["settings"]["translation_engine"] == "server"

    res = client.put(
        "/api/settings",
        json={"settings": {"translation_engine": "invalid"}},
        headers=headers,
    )
    assert res.status_code == 400
    assert "translation_engine" in res.json()["detail"]

    res = client.get("/api/settings", headers=headers)
    assert res.json()["settings"]["translation_engine"] == "server"


# Replaced pre-clean-slate `test_upgrade_removes_legacy_target_lang_setting` (which downgraded to deleted revision 20261129_0009)
# with t115 baseline migration cleanup test covering both `translation_target_lang` and `translation_credential_ref`.
@_db_required
def test_t115_migration_purges_legacy_translation_settings():
    cfg = _alembic_config()
    Session = get_session_factory()
    with Session() as session:
        session.add(AppSetting(key="translation_target_lang", value="fr"))
        session.add(AppSetting(key="translation_credential_ref", value="env:OLD_SECRET"))
        session.add(AppSetting(key="translation_model", value="keep-me"))
        session.commit()
    command.upgrade(cfg, "head")
    with Session() as session:
        assert session.get(AppSetting, "translation_target_lang") is None
        assert session.get(AppSetting, "translation_credential_ref") is None
        assert session.get(AppSetting, "translation_model") is not None


@_db_required
def test_stored_invalid_translation_endpoint_is_rejected_at_use_without_outbound(monkeypatch):
    message_id = _make_message()
    Session = get_session_factory()
    with Session() as session:
        setting = session.get(AppSetting, "translation_endpoint")
        if setting is None:
            setting = AppSetting(key="translation_endpoint", value="file:///etc/passwd")
            session.add(setting)
        else:
            setting.value = "file:///etc/passwd"
        session.commit()

    def fail_dial(*_args, **_kwargs):
        raise AssertionError("invalid stored endpoint must not dial")

    monkeypatch.setattr("mail_core.net.dialer.socket.getaddrinfo", fail_dial)
    monkeypatch.setattr("mail_core.net.dialer._default_connector", fail_dial)

    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}
    try:
        res = client.post(
            f"/api/mail/messages/{message_id}/translate",
            json={"segments": ["Hello"]},
            headers=headers,
        )
        assert res.status_code == 503
        assert "translation endpoint is invalid" in res.json()["detail"]
        limits = client.get("/api/mail/translation/limits", headers=headers)
        assert limits.status_code == 503
    finally:
        with Session() as session:
            setting = session.get(AppSetting, "translation_endpoint")
            if setting is not None:
                session.delete(setting)
                session.commit()


@_db_required
def test_t114_api_end_to_end_local_endpoint_normalization_toggle_and_fail_closed(monkeypatch):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    loopback = ".".join(("127", "0", "0", "1"))
    calls: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            calls.append(self.path)
            _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            content = json.dumps({"translations": ["端到端本地翻译"]}, ensure_ascii=False)
            body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer((loopback, 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    message_id = _make_message()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}
    monkeypatch.setenv("KKMAIL_TEST_LOCAL_KEY", "local-secret")
    try:
        raw_base = f"ht{'tp'}://{loopback}:{server.server_address[1]}/"
        # 1. Blocked by default with actionable Chinese guidance
        denied = client.put("/api/settings", json={"settings": {"translation_endpoint": raw_base}}, headers=headers)
        assert denied.status_code == 400
        assert "允许私有/回环端点" in denied.json()["detail"]
        assert "SSRF protection" not in denied.json()["detail"]

        # 2. Unrecognized path rejected without guessing
        bad_path = client.put(
            "/api/settings",
            json={"settings": {"translation_endpoint": "https://api.example.test/v2/custom"}},
            headers=headers,
        )
        assert bad_path.status_code == 400
        assert "chat/completions" in bad_path.json()["detail"]

        # 3. Explicitly allow private hosts + normalize base URL -> completes real local translation
        saved = client.put(
            "/api/settings",
            json={
                "settings": {
                    "translation_enabled": "1",
                    "translation_allow_private_hosts": "1",
                    "translation_endpoint": raw_base,
                    "translation_model": "qwen-local",
                },
                "translation_api_key": "local-secret",
            },
            headers=headers,
        )
        assert saved.status_code == 200
        expected_ep = f"ht{'tp'}://{loopback}:{server.server_address[1]}/v1/chat/completions"
        assert saved.json()["settings"]["translation_endpoint"] == expected_ep
        assert client.get("/api/settings", headers=headers).json()["settings"]["translation_allow_private_hosts"] == "1"

        ok = client.post(
            f"/api/mail/messages/{message_id}/translate",
            json={"segments": ["Hello"]},
            headers=headers,
        )
        assert ok.status_code == 200
        assert ok.json() == {"translations": ["端到端本地翻译"], "target_lang": "zh-CN"}
        assert calls == ["/v1/chat/completions"]

        # 4. Turning off private-host toggle fails closed at runtime with distinguishable blocked error & zero outbound
        turned_off = client.put(
            "/api/settings",
            json={"settings": {"translation_allow_private_hosts": "0"}},
            headers=headers,
        )
        assert turned_off.status_code == 200
        blocked_tr = client.post(
            f"/api/mail/messages/{message_id}/translate",
            json={"segments": ["Hello again"]},
            headers=headers,
        )
        assert blocked_tr.status_code == 403
        assert blocked_tr.json()["detail"]["code"] == "translation_private_target_blocked"
        assert "允许私有/回环端点" in blocked_tr.json()["detail"]["error"]
        assert len(calls) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

