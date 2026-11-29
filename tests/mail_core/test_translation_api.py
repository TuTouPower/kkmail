"""t103 translation API endpoint tests (DB-backed; skipped without test PG)."""

from __future__ import annotations

import io
import json
import os
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from mail_core.api.app import app
from mail_core.config import MailCoreConfig
from mail_core.db.session import get_session_factory
from mail_core.mail.storage.models import Account, Message
from mail_core.translation import TranslationService
from tests.mail_core.conftest import TEST_API_KEY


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
    config = MailCoreConfig(
        translation_enabled=True,
        translation_endpoint="https://translate.example.test/v1/chat/completions",
        translation_model="test-model",
        translation_api_key_ref="env:KKMAIL_TEST_TRANSLATION_KEY",
    )

    def fake(req, **kwargs):
        content = json.dumps({"translations": translations}, ensure_ascii=False)
        body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False)
        return _Response(body.encode())

    monkeypatch.setenv("KKMAIL_TEST_TRANSLATION_KEY", "api-test-secret")
    monkeypatch.setattr(
        "mail_core.api.mail.TranslationService",
        lambda: TranslationService(config, urlopen_fn=fake),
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
def test_translate_endpoint_rejects_markup(monkeypatch):
    _patch_service(monkeypatch, ["x"])
    message_id = _make_message()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    res = client.post(
        f"/api/mail/messages/{message_id}/translate",
        json={"segments": ["<script>alert(1)</script>"]},
        headers=headers,
    )
    assert res.status_code == 422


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
