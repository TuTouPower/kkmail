"""R4 adoption P23 (API wave): A103 / A163 / A201 regression tests."""

from __future__ import annotations

import uuid
from unittest.mock import Mock, patch

import pytest
from pydantic import ValidationError

from mail_core.mail.application.accounts import AccountDTO


def _dto(email: str = "new@kkmail.test") -> AccountDTO:
    return AccountDTO(
        id=str(uuid.uuid4()),
        email=email,
        provider="imap",
        display_name="New Account",
        group_id=None,
        group_name=None,
        group_color=None,
        status="active",
        credential_state="valid",
        connectivity_state="connected",
        sync_activity="idle",
        last_connectivity_error=None,
        sync_enabled=True,
        account_type="imap",
        remark=None,
    )


# --- A201: dead SyncJobOut/SyncAllOut models and unused import are gone ---


def test_no_dead_sync_job_models_or_unused_import():
    from pathlib import Path

    import mail_core.api.accounts as accounts_api
    import mail_core.api.mail as mail_api

    assert not hasattr(accounts_api, "SyncJobOut")
    assert not hasattr(accounts_api, "SyncAllOut")
    mail_source = Path(mail_api.__file__).read_text(encoding="utf-8")
    assert "MessageBodyAlreadyArchived" not in mail_source


# --- A163: plan endpoints must 404 (not 500) when the report is gone ---


class _DummySession:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def commit(self):
        return None

    def rollback(self):
        return None


def test_sync_plan_report_none_is_404(monkeypatch):
    from fastapi import HTTPException

    import mail_core.api.mail as mail_api

    monkeypatch.setattr(mail_api, "get_session_factory", lambda: lambda: _DummySession())
    monkeypatch.setattr(mail_api, "get_sync_plan_report", Mock(return_value=None))
    with pytest.raises(HTTPException) as excinfo:
        mail_api.api_get_sync_plan(uuid.uuid4())
    assert excinfo.value.status_code == 404


def test_sync_intent_conflict_is_409(monkeypatch):
    from fastapi import HTTPException

    import mail_core.api.mail as mail_api

    monkeypatch.setattr(mail_api, "get_session_factory", lambda: lambda: _DummySession())
    monkeypatch.setattr(
        mail_api,
        "create_sync_plan",
        Mock(side_effect=ValueError("client_request_id_conflict")),
    )
    with pytest.raises(HTTPException) as excinfo:
        mail_api.api_create_sync_intent(
            mail_api.SyncIntentIn(client_request_id="dup", scope={"kind": "all"})
        )
    assert excinfo.value.status_code == 409


# --- A103: production API must not create memory/stub test-provider accounts ---


@pytest.mark.parametrize("provider", ["memory", "stub"])
def test_create_account_rejects_test_providers_by_default(api_client, monkeypatch, provider):
    monkeypatch.delenv("MAIL_CORE_ALLOW_TEST_PROVIDERS", raising=False)
    create = Mock(return_value=_dto())
    monkeypatch.setattr("mail_core.api.accounts.create_account_app", create)

    response = api_client.post(
        "/api/accounts",
        json={"email": "new@kkmail.test", "provider": provider},
    )

    assert response.status_code == 422
    create.assert_not_called()


def test_account_create_model_rejects_test_providers_by_default(monkeypatch):
    from mail_core.api.accounts import AccountCreateIn

    monkeypatch.delenv("MAIL_CORE_ALLOW_TEST_PROVIDERS", raising=False)
    with pytest.raises(ValidationError):
        AccountCreateIn(email="new@kkmail.test", provider="memory")
    with pytest.raises(ValidationError):
        AccountCreateIn(email="new@kkmail.test", provider="stub")
    # Production providers remain accepted.
    assert AccountCreateIn(email="a@ex.com", provider="imap").provider == "imap"
    assert AccountCreateIn(email="a@ex.com", provider="graph").provider == "graph"


def test_create_account_allows_test_providers_only_with_env_switch(api_client, monkeypatch):
    monkeypatch.setenv("MAIL_CORE_ALLOW_TEST_PROVIDERS", "1")
    with patch("mail_core.api.accounts.create_account_app", return_value=_dto()):
        response = api_client.post(
            "/api/accounts",
            json={"email": "new@kkmail.test", "provider": "memory"},
        )
    assert response.status_code == 200, response.text
