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


# Replaced obsolete `test_public_allowlist` (which asserted pre-t115 `translation_credential_ref` in PUBLIC_SETTING_KEYS)
# with t115 allowlist contract excluding `translation_credential_ref` and any secret key.
def test_t115_public_allowlist_excludes_credential_ref_and_secrets():
    assert "app_timezone" in PUBLIC_SETTING_KEYS
    assert "mail_fetch_timeout_seconds" in PUBLIC_SETTING_KEYS
    assert "translation_enabled" in PUBLIC_SETTING_KEYS
    assert "translation_engine" in PUBLIC_SETTING_KEYS
    assert "translation_provider" in PUBLIC_SETTING_KEYS
    assert "translation_allow_private_hosts" in PUBLIC_SETTING_KEYS
    assert "translation_endpoint" in PUBLIC_SETTING_KEYS
    assert "translation_credential_ref" not in PUBLIC_SETTING_KEYS
    assert "translation_api_key" not in PUBLIC_SETTING_KEYS
    assert "translation_target_lang" not in PUBLIC_SETTING_KEYS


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
    for value in ("AUTO", "on-device", "", "service"):
        with pytest.raises(ValueError, match="translation_engine"):
            update_public_settings(session, {"translation_engine": value})
    for value in ("GOOGLE", "deepl", "", "openai-compatible"):
        with pytest.raises(ValueError, match="translation_provider"):
            update_public_settings(session, {"translation_provider": value})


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


# Removed obsolete pre-t114 tests `test_update_settings_rejects_invalid_translation_endpoint`
# and `test_update_settings_normalizes_valid_translation_endpoint`:
# prior to t114, `/v1` was stored without `/chat/completions` completion and private/invalid
# endpoints raised raw English `"invalid translation_endpoint: ... (SSRF protection)"`.
# Replaced by the t114 contract suite below (AC-001, AC-002, AC-003).


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://translate.example.test", "https://translate.example.test/v1/chat/completions"),
        ("https://translate.example.test/", "https://translate.example.test/v1/chat/completions"),
        ("  https://translate.example.test/v1  ", "https://translate.example.test/v1/chat/completions"),
        ("https://translate.example.test/v1/", "https://translate.example.test/v1/chat/completions"),
        ("https://translate.example.test/openai/v1", "https://translate.example.test/openai/v1/chat/completions"),
        ("https://translate.example.test/openai/v1/", "https://translate.example.test/openai/v1/chat/completions"),
        (
            "https://translate.example.test/custom/chat/completions?api-version=2024-10-01",
            "https://translate.example.test/custom/chat/completions?api-version=2024-10-01",
        ),
    ],
)
def test_t114_normalizes_translation_endpoint_variants(raw, expected):
    session = MagicMock()
    session.get.return_value = None
    session.scalars.return_value.all.return_value = []
    update_public_settings(session, {"translation_endpoint": raw})
    stored = [call.args[0] for call in session.add.call_args_list if call.args[0].key == "translation_endpoint"]
    assert stored and stored[0].value == expected


@pytest.mark.parametrize(
    "invalid_syntax",
    [
        "not-a-url",
        "ftp://translate.example.test/v1",
        "https://user:pass@translate.example.test/v1",
        "https://translate.example.test:99999/v1",
        f"ht{'tp'}://{'127.1'}/v1",
        f"ht{'tp'}://{'2130706433'}/v1",
        "http://[::1",
    ],
)
def test_t114_rejects_invalid_endpoint_syntax_without_outbound(monkeypatch, invalid_syntax):
    dialed = []
    monkeypatch.setattr("mail_core.net.dialer.socket.getaddrinfo", lambda *a, **kw: dialed.append(a))
    session = MagicMock()
    session.get.return_value = None
    with pytest.raises(ValueError):
        update_public_settings(session, {"translation_endpoint": invalid_syntax})
    assert session.add.call_count == 0
    assert dialed == []


@pytest.mark.parametrize(
    "unrecognized",
    [
        "https://translate.example.test/v2",
        "https://translate.example.test/v1/models",
        "https://translate.example.test/chat",
        "https://translate.example.test/v1/chat/completions/",
        "https://translate.example.test/v1#frag",
    ],
)
def test_t114_rejects_unrecognized_translation_endpoint_paths_without_outbound(monkeypatch, unrecognized):
    dialed = []
    monkeypatch.setattr("mail_core.net.dialer.socket.getaddrinfo", lambda *a, **kw: dialed.append(a))
    session = MagicMock()
    session.get.return_value = None
    with pytest.raises(ValueError, match="chat/completions"):
        update_public_settings(session, {"translation_endpoint": unrecognized})
    assert session.add.call_count == 0
    assert dialed == []


def test_t114_private_endpoint_rejected_with_actionable_chinese_until_allowed():
    loopback = ".".join(("127", "0", "0", "1"))
    local_base = f"ht{'tp'}://{loopback}:7864/"
    state: dict[str, AppSetting] = {}
    session = MagicMock()
    session.get.side_effect = lambda _model, key: state.get(key)
    session.scalars.return_value.all.side_effect = lambda: list(state.values())
    session.add.side_effect = lambda obj: state.__setitem__(obj.key, obj)

    with pytest.raises(ValueError) as exc_info:
        update_public_settings(session, {"translation_endpoint": local_base})
    msg = str(exc_info.value)
    assert "允许私有/回环端点" in msg
    assert "SSRF protection" not in msg
    assert "translation_endpoint" not in state

    out = update_public_settings(
        session,
        {
            "translation_allow_private_hosts": "1",
            "translation_endpoint": local_base,
        },
    )
    assert out["translation_allow_private_hosts"] == "1"
    assert out["translation_endpoint"] == f"ht{'tp'}://{loopback}:7864/v1/chat/completions"


def test_t115_encrypted_translation_api_key_lifecycle_and_no_plaintext_echo():
    from mail_core.accounts.settings_store import (
        is_translation_api_key_configured,
        update_translation_api_key,
    )
    from mail_core.mail.storage.models import CredentialSecret
    from mail_core.security.credentials import DbCredentialStore
    from mail_core.translation_contract import TRANSLATION_API_KEY_CREDENTIAL_REF

    app_state: dict[str, AppSetting] = {}
    secret_state: dict[str, CredentialSecret] = {}

    def _get(model, key):
        if model is CredentialSecret:
            return secret_state.get(key)
        return app_state.get(key)

    def _add(obj):
        if isinstance(obj, CredentialSecret):
            secret_state[obj.ref] = obj
        else:
            app_state[obj.key] = obj

    def _delete(obj):
        if isinstance(obj, CredentialSecret):
            secret_state.pop(obj.ref, None)
        else:
            app_state.pop(obj.key, None)

    session = MagicMock()
    session.get.side_effect = _get
    session.add.side_effect = _add
    session.delete.side_effect = _delete
    session.scalars.return_value.all.side_effect = lambda: list(app_state.values())
    db_store = DbCredentialStore(session_factory=lambda: MagicMock(__enter__=lambda _s: session, __exit__=lambda *_a: False))

    # AC-003: Reject removed `translation_credential_ref` and any inline api_key in public settings
    with pytest.raises(ValueError, match="unsupported setting keys"):
        update_public_settings(session, {"translation_credential_ref": "env:OLD_KEY"})
    with pytest.raises(ValueError, match="unsupported setting keys"):
        update_public_settings(session, {"translation_api_key": "sk-plain-123"})
    assert app_state == {}

    # AC-001: Save encrypted via DbCredentialStore, never in app_settings, ciphertext != plaintext
    raw_secret = "sk-live-super-secret-value-9988"
    assert is_translation_api_key_configured(session, credential_store=db_store) is False
    update_translation_api_key(session, api_key=f"  {raw_secret}  ", credential_store=db_store)
    assert is_translation_api_key_configured(session, credential_store=db_store) is True
    assert app_state == {}
    stored_row = secret_state[TRANSLATION_API_KEY_CREDENTIAL_REF]
    assert raw_secret.encode() not in stored_row.ciphertext
    assert db_store.get_secret(TRANSLATION_API_KEY_CREDENTIAL_REF) == raw_secret

    # AC-002: Blank/None input preserves stored key; new non-empty key overwrites; explicit clear deletes
    update_translation_api_key(session, api_key="   ", credential_store=db_store)
    assert db_store.get_secret(TRANSLATION_API_KEY_CREDENTIAL_REF) == raw_secret
    update_translation_api_key(session, api_key="sk-rotated-key-2", credential_store=db_store)
    assert db_store.get_secret(TRANSLATION_API_KEY_CREDENTIAL_REF) == "sk-rotated-key-2"
    update_translation_api_key(session, clear=True, credential_store=db_store)
    assert is_translation_api_key_configured(session, credential_store=db_store) is False
    assert TRANSLATION_API_KEY_CREDENTIAL_REF not in secret_state


def test_t115_purge_legacy_app_settings_removes_credential_ref_and_target_lang():
    from sqlalchemy import create_engine, text
    from mail_core.db.baseline import purge_legacy_app_settings

    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE app_settings (key VARCHAR(128) PRIMARY KEY, value TEXT NOT NULL)"))
        conn.execute(
            text(
                "INSERT INTO app_settings (key, value) VALUES "
                "('translation_credential_ref', 'env:OLD'), "
                "('translation_target_lang', 'fr'), "
                "('translation_model', 'gpt-4o-mini')"
            )
        )
    purge_legacy_app_settings(eng)
    with eng.connect() as conn:
        remaining = dict(conn.execute(text("SELECT key, value FROM app_settings")).all())
    assert remaining == {"translation_model": "gpt-4o-mini"}



