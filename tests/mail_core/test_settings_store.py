"""Public settings never echo secrets."""

from __future__ import annotations

import logging
import uuid
from mail_core.accounts.settings_store import (
    PUBLIC_SETTING_KEYS,
    _is_secret_key,
    get_fetch_timeout_seconds,
    update_public_settings,
)
import pytest
from unittest.mock import MagicMock
from mail_core.mail.storage.models import AppSetting


def test_secret_keys_detected():
    assert _is_secret_key("login_password")
    assert _is_secret_key("openai_api_key")
    assert _is_secret_key("refresh_token")
    assert not _is_secret_key("app_timezone")


def test_public_allowlist():
    assert "app_timezone" in PUBLIC_SETTING_KEYS
    assert "mail_fetch_timeout_seconds" in PUBLIC_SETTING_KEYS
    assert "translation_enabled" in PUBLIC_SETTING_KEYS
    assert "translation_endpoint" in PUBLIC_SETTING_KEYS
    assert "translation_credential_ref" in PUBLIC_SETTING_KEYS
    assert "translation_target_lang" not in PUBLIC_SETTING_KEYS
    assert not _is_secret_key("translation_credential_ref")


def test_translation_settings_validation():
    session = MagicMock()
    for value in ("2", "yes", "-1"):
        with pytest.raises(ValueError, match="translation_enabled"):
            update_public_settings(session, {"translation_enabled": value})
    for value in ("0", "-5", "2000001", "abc"):
        with pytest.raises(ValueError):
            update_public_settings(session, {"translation_max_chars": value})
    for value in ("0", "-1", "601", "abc"):
        with pytest.raises(ValueError):
            update_public_settings(session, {"translation_timeout_s": value})


def test_update_public_settings_rejects_unknown_or_secret():
    session = MagicMock()
    with pytest.raises(ValueError, match="unsupported setting keys"):
        update_public_settings(session, {"unknown_key": "val"})

    with pytest.raises(ValueError, match="unsupported setting keys"):
        update_public_settings(session, {"translation_target_lang": "fr"})

    with pytest.raises(ValueError, match="unsupported setting keys"):
        update_public_settings(session, {"password_reset": "secret"})


def test_update_public_settings_validates_values():
    session = MagicMock()
    # Invalid timeout values
    with pytest.raises(ValueError, match="positive number"):
        update_public_settings(session, {"mail_fetch_timeout_seconds": "not-a-number"})

    with pytest.raises(ValueError, match="positive"):
        update_public_settings(session, {"mail_fetch_timeout_seconds": "-5"})

    for value in ("nan", "inf", "-inf", "600.1", "0"):
        with pytest.raises(ValueError):
            update_public_settings(session, {"mail_fetch_timeout_seconds": value})

    # Invalid timezone
    with pytest.raises(ValueError, match="invalid IANA timezone"):
        update_public_settings(session, {"app_timezone": "Invalid/Timezone_Name"})


def test_get_fetch_timeout_seconds():
    session = MagicMock()
    session.get.return_value = AppSetting(key="mail_fetch_timeout_seconds", value="45.5")
    assert get_fetch_timeout_seconds(session) == 45.5

    session.get.return_value = None
    assert get_fetch_timeout_seconds(session, default=30.0) == 30.0


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "600.1", "0", "-5", "invalid"])
def test_get_fetch_timeout_seconds_rejects_invalid_persisted_values(value):
    session = MagicMock()
    session.get.return_value = AppSetting(key="mail_fetch_timeout_seconds", value=value)
    assert get_fetch_timeout_seconds(session, default=30.0) == 30.0


def test_build_provider_wires_fetch_timeout_from_session():
    from unittest.mock import patch
    from mail_core.mail.storage.models import Account
    from mail_core.providers.factory import build_provider

    session = MagicMock()
    session.get.return_value = AppSetting(key="mail_fetch_timeout_seconds", value="120")

    account = Account(
        email="user@example.com",
        provider="imap",
        credential_ref="cred-1",
        config={"imap_host": "imap.example.com"},
    )
    store = MagicMock()
    store.get_secret.return_value = "secret"

    with patch("mail_core.providers.factory.validate_imap_host"):
        provider = build_provider(account, store, session=session)
    assert provider.timeout == 120.0

    # Default 30.0 when unset
    empty_session = MagicMock()
    empty_session.get.return_value = None
    with patch("mail_core.providers.factory.validate_imap_host"):
        default_provider = build_provider(account, store, session=empty_session)
    assert default_provider.timeout == 30.0

    # Explicit timeout override takes precedence
    with patch("mail_core.providers.factory.validate_imap_host"):
        explicit_provider = build_provider(account, store, timeout=45.0, session=session)
    assert explicit_provider.timeout == 45.0


def test_build_provider_wires_fetch_timeout_to_oauth_providers():
    from mail_core.mail.storage.models import Account
    from mail_core.providers.factory import build_provider

    session = MagicMock()
    session.get.return_value = AppSetting(key="mail_fetch_timeout_seconds", value="75")

    store = MagicMock()
    store.get_secret.return_value = "{}"

    graph_acc = Account(email="m@example.com", provider="graph", credential_ref="oauth:m")
    graph_p = build_provider(graph_acc, store, session=session, token_http=lambda *a, **k: {}, api_http=lambda *a, **k: {})
    assert graph_p.timeout == 75.0

@pytest.mark.parametrize('provider_name', ['imap', 'graph'])
def test_runtime_timeout_uses_persisted_setting_without_injected_session(provider_name, monkeypatch):
    import os
    if not os.environ.get('MAIL_CORE_DATABASE_URL'):
        pytest.skip('PG required')
    from mail_core.db.session import get_session_factory
    from mail_core.mail.storage.models import Account
    from mail_core.providers.factory import build_provider
    from mail_core.security.credentials import DictCredentialStore

    with get_session_factory()() as session:
        update_public_settings(session, {'mail_fetch_timeout_seconds': '75'})
        session.commit()
    monkeypatch.setattr('mail_core.providers.factory.validate_imap_host', lambda _host: None)
    account = Account(email='timeout@example.com', provider=provider_name, credential_ref='test-timeout',
                      config={'imap_host': 'imap.example.com'})
    store = DictCredentialStore({'test-timeout': '{"password":"test-only","client_id":"cid","refresh_token":"rt"}'})
    provider = build_provider(account, store)
    assert provider.timeout == 75.0
    if provider_name == 'graph':
        assert provider.transport.token_client.timeout == 75.0


@pytest.mark.parametrize("lookup_path", ["injected_session", "session_factory"])
def test_build_provider_logs_timeout_lookup_failure_with_account_context(
    lookup_path, caplog
):
    from unittest.mock import patch

    from mail_core.mail.storage.models import Account
    from mail_core.providers.factory import build_provider
    from mail_core.security.credentials import DictCredentialStore

    account_id = uuid.uuid4()
    account = Account(
        id=account_id,
        email="user@example.com",
        provider="imap",
        credential_ref="credential",
        config={"imap_host": "imap.example.test"},
    )
    store = DictCredentialStore({"credential": "secret"})
    session = None
    factory_patch = None
    if lookup_path == "injected_session":
        session = MagicMock()
        session.get.side_effect = RuntimeError("password=top-secret")
    else:
        factory_patch = patch(
            "mail_core.db.session.get_session_factory",
            side_effect=RuntimeError("password=top-secret"),
        )

    caplog.set_level(logging.WARNING, logger="mail_core.providers.factory")
    from mail_core.providers import factory

    # The no-session lookup caches successful reads process-wide; clear it so
    # this case exercises the lookup failure instead of a prior test's value.
    factory._clear_fetch_timeout_cache()
    with patch("mail_core.providers.factory.validate_imap_host"):
        if factory_patch is None:
            provider = build_provider(account, store, session=session)
        else:
            with factory_patch:
                provider = build_provider(account, store)

    assert provider.timeout == 60.0
    assert f"account id={account_id}" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "top-secret" not in caplog.text


@pytest.mark.parametrize(
    "endpoint",
    [
        "file:///etc/passwd",
        "ftp://translate.example.test/v1",
        "https://user:pass@translate.example.test/v1",
        "https://translate.example.test:99999/v1",
        "http://127.0.0.1/v1",
        "http://127.1/v1",
        "http://2130706433/v1",
        "http://[::1",
    ],
)
def test_update_settings_rejects_invalid_translation_endpoint(endpoint):
    session = MagicMock()
    with pytest.raises(ValueError, match="invalid translation_endpoint"):
        update_public_settings(session, {"translation_endpoint": endpoint})


def test_update_settings_normalizes_valid_translation_endpoint():
    session = MagicMock()
    session.get.return_value = None
    session.scalars.return_value.all.return_value = []
    update_public_settings(
        session, {"translation_endpoint": "  https://translate.example.test/v1  "}
    )
    stored = [call.args[0] for call in session.add.call_args_list]
    assert stored and stored[0].value == "https://translate.example.test/v1"
