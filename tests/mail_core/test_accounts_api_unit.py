"""Account API auth gate (no DB required for 401)."""

import logging

import pytest
from fastapi.testclient import TestClient

from mail_core.api.app import app


def test_accounts_require_auth():
    client = TestClient(app)
    assert client.get("/api/accounts").status_code == 401
    assert client.get("/api/groups").status_code == 401
    assert client.get("/api/settings").status_code == 401


def test_account_create_validation_constraints(api_client):
    from mail_core.api.accounts import _has_basic_email_shape

    assert _has_basic_email_shape("user@localhost")
    assert not _has_basic_email_shape("not-an-email")

    invalid_memory_email = api_client.post(
        "/api/accounts",
        json={"email": "not-an-email", "provider": "memory"},
    )
    assert invalid_memory_email.status_code == 422

    # Invalid provider
    res = api_client.post("/api/accounts", json={"email": "a@ex.com", "provider": "invalid_provider"})
    assert res.status_code == 422

    # display_name too long (> 255)
    res = api_client.post(
        "/api/accounts",
        json={"email": "a@ex.com", "provider": "imap", "display_name": "x" * 256},
    )
    assert res.status_code == 422


def test_account_update_validation_constraints(api_client):
    # display_name too long (> 255)
    res = api_client.patch(
        "/api/accounts/00000000-0000-0000-0000-000000000001",
        json={"display_name": "x" * 256},
    )
    assert res.status_code == 422


def test_group_create_validation_constraints(api_client):
    # color too long (> 32)
    res = api_client.post("/api/groups", json={"name": "Work", "color": "c" * 33})
    assert res.status_code == 422


def test_group_names_are_trimmed_before_length_validation():
    import pytest
    from pydantic import ValidationError

    from mail_core.api.accounts import GroupCreateIn, GroupUpdateIn

    normalized = "x" * 128
    assert GroupCreateIn(name=f" {normalized} ").name == normalized
    assert GroupUpdateIn(name=f" {normalized} ").name == normalized
    with pytest.raises(ValidationError):
        GroupCreateIn(name=f" {normalized}x ")
    with pytest.raises(ValidationError):
        GroupUpdateIn(name="   ")


def test_list_accounts_serializes_slotted_dtos_mock(api_client):
    import uuid
    from unittest.mock import patch
    from mail_core.mail.application.accounts import AccountDTO, AccountPageDTO

    acc_id = str(uuid.uuid4())
    dto = AccountDTO(
        id=acc_id,
        email="user@kkmail.test",
        provider="imap",
        display_name="User Test",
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
        remark="test remark",
        imap_config={"imap_host": "imap.kkmail.test", "imap_port": 993, "use_ssl": True},
    )
    mock_page = AccountPageDTO(accounts=[dto], total=1, limit=200, offset=0, has_more=False)

    with patch("mail_core.api.accounts.list_accounts_app", return_value=mock_page):
        res = api_client.get("/api/accounts")
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["total"] == 1
        assert len(data["accounts"]) == 1
        acc = data["accounts"][0]
        assert acc["id"] == acc_id
        assert acc["email"] == "user@kkmail.test"
        assert acc["provider"] == "imap"
        assert acc["display_name"] == "User Test"
        assert acc["remark"] == "test remark"
        assert acc["imap_config"] == {"imap_host": "imap.kkmail.test", "imap_port": 993, "use_ssl": True}
        assert "credentials" not in acc
        # t076: GET /api/accounts 契约含四个健康字段
        assert acc["credential_state"] == "valid"
        assert acc["connectivity_state"] == "connected"
        assert acc["sync_activity"] == "idle"
        assert acc["last_connectivity_error"] is None


def test_account_dto_exposes_only_supported_imap_connection_fields():
    from types import SimpleNamespace
    import uuid

    from mail_core.mail.application.accounts import _to_account_dto

    account = SimpleNamespace(
        id=uuid.uuid4(),
        email="user@kkmail.test",
        provider="imap",
        display_name=None,
        group_id=None,
        master_order=None,
        group_order=None,
        sync_enabled=True,
        credential_state="valid",
        connectivity_state="connected",
        sync_activity="idle",
        last_connectivity_error=None,
        config={
            "imap_host": "imap.kkmail.test",
            "imap_port": "143",
            "use_ssl": "false",
            "last_sync_error": "internal status",
            "password": "must not be returned",
        },
    )

    dto = _to_account_dto(account, {})
    assert dto.imap_config == {"imap_host": "imap.kkmail.test", "imap_port": 143, "use_ssl": False}
    assert "last_sync_error" not in dto.imap_config
    assert "password" not in dto.imap_config


def test_account_status_is_derived_from_sync_enabled():
    # A234: replaces test_account_status_remains_active_when_sync_is_disabled
    # overall — that test enshrined the hard-coded status="active" bug.
    # New contract: status is derived from the account's real state —
    # "disabled" when sync is disabled, "active" when sync is enabled.
    # t076: Account.sync_status 单列已被三个正交健康列 + config 诊断替换；
    # 旧 "sync_status 携带详细同步状态" 断言整体重写为健康字段投影断言，
    # 禁止把旧预期字符串就地改成新字段。
    from types import SimpleNamespace
    import uuid

    from mail_core.mail.application.accounts import _to_account_dto

    def make_account(
        *,
        sync_enabled,
        credential_state="valid",
        connectivity_state="connected",
        sync_activity="idle",
        last_connectivity_error=None,
    ):
        return SimpleNamespace(
            id=uuid.uuid4(),
            email="derived@kkmail.test",
            provider="imap",
            display_name=None,
            group_id=None,
            master_order=None,
            group_order=None,
            sync_enabled=sync_enabled,
            credential_state=credential_state,
            connectivity_state=connectivity_state,
            sync_activity=sync_activity,
            config={"last_connectivity_error": last_connectivity_error},
        )

    disabled = _to_account_dto(make_account(sync_enabled=False), {})
    assert disabled.status == "disabled"
    assert disabled.sync_enabled is False

    enabled = _to_account_dto(
        make_account(
            sync_enabled=True,
            connectivity_state="degraded",
            last_connectivity_error="redacted: timeout",
        ),
        {},
    )
    assert enabled.status == "active"
    assert enabled.credential_state == "valid"
    assert enabled.connectivity_state == "degraded"
    assert enabled.sync_activity == "idle"
    assert enabled.last_connectivity_error == "redacted: timeout"


def test_create_account_serializes_slotted_dto_mock(api_client):
    import uuid
    from unittest.mock import patch
    from mail_core.mail.application.accounts import AccountDTO

    acc_id = str(uuid.uuid4())
    dto = AccountDTO(
        id=acc_id,
        email="new@kkmail.test",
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

    with patch("mail_core.api.accounts.create_account_app", return_value=dto):
        res = api_client.post("/api/accounts", json={"email": "new@kkmail.test", "provider": "imap", "config": {"imap_host": "imap.kkmail.test"}, "credentials": {"password": "test-password"}})
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["id"] == acc_id
        assert data["email"] == "new@kkmail.test"


@pytest.mark.parametrize(
    ("error", "status_code"),
    [
        (PermissionError("not allowed"), 403),
        (LookupError("missing resource"), 404),
        (ValueError("invalid account configuration"), 400),
    ],
)
def test_create_account_maps_known_errors(api_client, monkeypatch, error, status_code):
    from unittest.mock import Mock

    # "memory" is a test-only provider since A103; this test uses it as a
    # neutral fixture provider, so opt in via the environment switch.
    monkeypatch.setenv("MAIL_CORE_ALLOW_TEST_PROVIDERS", "1")
    monkeypatch.setattr("mail_core.api.accounts.create_account_app", Mock(side_effect=error))
    response = api_client.post(
        "/api/accounts",
        json={"email": "new@kkmail.test", "provider": "memory"},
    )

    assert response.status_code == status_code
    assert response.json()["detail"] == str(error)


def test_create_account_hides_and_safely_logs_unexpected_errors(api_client, monkeypatch, caplog):
    from unittest.mock import Mock

    # See test_create_account_maps_known_errors: test-provider opt-in (A103).
    monkeypatch.setenv("MAIL_CORE_ALLOW_TEST_PROVIDERS", "1")
    monkeypatch.setattr(
        "mail_core.api.accounts.create_account_app",
        Mock(side_effect=RuntimeError("password=private-secret")),
    )
    with caplog.at_level(logging.ERROR, logger="mail_core.api.accounts"):
        response = api_client.post(
            "/api/accounts",
            json={"email": "new@kkmail.test", "provider": "memory"},
        )

    assert response.status_code == 500
    assert response.json() == {"detail": "internal server error"}
    assert "account creation failed" in caplog.text
    # A325: safe_error converges non-provider exceptions to the type name
    # only, so the log line carries "RuntimeError" and no message content
    # (previously this asserted the redacted raw message "password=[REDACTED]").
    assert "account creation failed: RuntimeError" in caplog.text
    assert "private-secret" not in caplog.text


def test_update_account_serializes_slotted_dto_mock(api_client):
    import uuid
    from unittest.mock import patch
    from mail_core.mail.application.accounts import AccountDTO

    acc_id = uuid.uuid4()
    dto = AccountDTO(
        id=str(acc_id),
        email="updated@kkmail.test",
        provider="imap",
        display_name="Updated Account",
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

    with patch("mail_core.api.accounts.update_account_app", return_value=dto):
        res = api_client.patch(f"/api/accounts/{acc_id}", json={"display_name": "Updated Account"})
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["id"] == str(acc_id)
        assert data["display_name"] == "Updated Account"


def test_account_update_passes_explicit_credential_clear_list(api_client, monkeypatch):
    import uuid
    from unittest.mock import Mock

    from mail_core.mail.application.accounts import AccountDTO

    account_id = uuid.uuid4()
    dto = AccountDTO(
        id=str(account_id),
        email="oauth@kkmail.test",
        provider="graph",
        display_name=None,
        group_id=None,
        group_name=None,
        group_color=None,
        status="active",
        credential_state="valid",
        connectivity_state="connected",
        sync_activity="idle",
        last_connectivity_error=None,
        sync_enabled=True,
        account_type="graph",
        remark=None,
    )
    update = Mock(return_value=dto)
    monkeypatch.setattr("mail_core.api.accounts.update_account_app", update)

    response = api_client.patch(
        f"/api/accounts/{account_id}",
        json={"clear_credentials": ["client_secret"]},
    )

    assert response.status_code == 200, response.text
    assert update.call_args.kwargs["clear_credentials"] == ["client_secret"]
