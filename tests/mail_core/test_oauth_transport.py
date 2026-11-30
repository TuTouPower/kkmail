"""OAuth refresh + Bearer transport (mocked token endpoint)."""

from __future__ import annotations

import json
import time

import pytest

from mail_core.mail.domain.failures import FailureDomain, StructuredFailure
from mail_core.mail.storage.models import Account
from mail_core.providers.factory import build_provider
from mail_core.providers.graph import GraphNotConfiguredError, GraphProvider
from mail_core.providers.http import AmbiguousOutcomeError, ProviderHttpError
from mail_core.security.credentials import DictCredentialStore
from mail_core.providers.oauth import (
    PERMANENT_OAUTH_ERROR_CODES,
    BearerTransport,
    OAuthError,
    OAuthTokenClient,
)


def test_refresh_token_grant_persists_access_token():
    store = DictCredentialStore(
        {
            "oauth:graph": json.dumps(
                {
                    "refresh_token": "rt-1",
                    "client_id": "cid",
                    "client_secret": "sec",
                    "token_uri": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
                }
            )
        }
    )
    calls = []

    def token_post(method, url, form, headers):
        calls.append((method, url, dict(form)))
        assert form["grant_type"] == "refresh_token"
        assert form["refresh_token"] == "rt-1"
        return {"access_token": "at-1", "expires_in": 3600, "token_type": "Bearer"}

    client = OAuthTokenClient(
        credential_ref="oauth:graph",
        store=store,
        provider="graph",
        http_post=token_post,
    )
    assert client.get_access_token() == "at-1"
    assert len(calls) == 1
    # Second call uses cache
    assert client.get_access_token() == "at-1"
    assert len(calls) == 1
    saved = json.loads(store.get_secret("oauth:graph"))
    assert saved["access_token"] == "at-1"
    assert saved["expires_at"] > time.time()


def test_bearer_transport_attaches_header_and_retries_401():
    store = DictCredentialStore(
        {
            "oauth:g": json.dumps(
                {
                    "refresh_token": "rt",
                    "client_id": "c",
                    "client_secret": "s",
                    "token_uri": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
                    "access_token": "stale",
                    "expires_at": time.time() + 9999,
                }
            )
        }
    )
    tokens = {"n": 0}

    def token_post(method, url, form, headers):
        tokens["n"] += 1
        return {"access_token": f"fresh-{tokens['n']}", "expires_in": 3600}

    client = OAuthTokenClient(credential_ref="oauth:g", store=store, provider="graph", http_post=token_post)
    seen = []

    def api(method, url, params, headers):
        seen.append(headers.get("Authorization"))
        if headers.get("Authorization") == "Bearer stale":
            raise ProviderHttpError("unauthorized", status=401)
        return {
            "@odata.deltaLink": "https://graph/delta?token=9",
            "value": [],
        }

    transport = BearerTransport(token_client=client, inner=api, base_url="https://graph.microsoft.com")
    p = GraphProvider(credential_ref="oauth:g", transport=transport)
    page = p.delta_changes("inbox", {})
    assert page.exhausted
    assert seen[0] == "Bearer stale"
    assert seen[1].startswith("Bearer fresh-")
    assert tokens["n"] == 1


@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
def test_bearer_transport_does_not_replay_writes_after_401(method):
    store = DictCredentialStore(
        {
            "oauth:g": json.dumps(
                {
                    "refresh_token": "rt",
                    "client_id": "c",
                    "client_secret": "s",
                    "token_uri": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
                    "access_token": "stale",
                    "expires_at": time.time() + 9999,
                }
            )
        }
    )
    refreshes = []

    def token_post(_method, _url, _form, _headers):
        refreshes.append(True)
        return {"access_token": "fresh", "expires_in": 3600}

    client = OAuthTokenClient(credential_ref="oauth:g", store=store, provider="graph", http_post=token_post)
    requests = []

    def api(request_method, _url, _params, headers):
        requests.append((request_method, headers["Authorization"]))
        raise ProviderHttpError("unauthorized", status=401)

    transport = BearerTransport(token_client=client, inner=api, base_url="https://graph.microsoft.com")

    with pytest.raises(AmbiguousOutcomeError, match=f"{method} outcome ambiguous") as exc_info:
        transport(method, "/me/messages/m1", {"isRead": True})

    assert exc_info.value.status is None
    assert requests == [(method, "Bearer stale")]
    assert len(refreshes) == 1


def test_oauth_factory_rejects_missing_graph_credential_ref():
    account = Account(email="m@outlook.com", provider="graph", credential_ref="")

    with pytest.raises(GraphNotConfiguredError, match="missing credential_ref"):
        build_provider(account, DictCredentialStore(), timeout=5.0)


def test_factory_wires_graph_oauth():
    store = DictCredentialStore(
        {
            "oauth:graph": json.dumps(
                {
                    "refresh_token": "rt",
                    "client_id": "c",
                    "client_secret": "s",
                    "token_uri": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
                }
            )
        }
    )

    def token_post(method, url, form, headers):
        return {"access_token": "gtok", "expires_in": 3600}

    def api(method, url, params, headers):
        assert "Bearer gtok" in headers["Authorization"]
        return {"@odata.deltaLink": "https://graph/delta?x=1", "value": []}

    acc = Account(email="a@outlook.com", provider="graph", credential_ref="oauth:graph")
    provider = build_provider(acc, store, token_http=token_post, api_http=api)
    page = provider.delta_changes("inbox", {})
    assert page.exhausted and page.next_cursor["delta_link"].endswith("x=1")


def test_oauth_error_on_token_failure():
    store = DictCredentialStore(
        {"oauth:x": json.dumps({"refresh_token": "rt", "client_id": "c", "token_uri": "https://t"})}
    )

    def token_post(method, url, form, headers):
        return {"error": "invalid_grant", "error_description": "revoked"}

    client = OAuthTokenClient(credential_ref="oauth:x", store=store, provider="graph", http_post=token_post)
    with pytest.raises(OAuthError):
        client.get_access_token()


_AC_PERMANENT_OAUTH_CODES = (
    "invalid_grant",
    "invalid_client",
    "unauthorized_client",
    "interaction_required",
    "consent_required",
)


def test_permanent_oauth_code_table_matches_the_contract():
    assert PERMANENT_OAUTH_ERROR_CODES == frozenset(_AC_PERMANENT_OAUTH_CODES)


def _client_with_response(store_value: dict, response: dict) -> OAuthTokenClient:
    return OAuthTokenClient(
        credential_ref="oauth:x",
        store=DictCredentialStore({"oauth:x": json.dumps(store_value)}),
        provider="graph",
        http_post=lambda *_args: response,
    )


def test_oauth_permanent_error_text_is_code_only_and_never_echoes_response_fields():
    client = _client_with_response(
        {"refresh_token": "rt", "client_id": "c"},
        {
            "error": "invalid_grant\nInjected-Header: value",
            "error_description": "provider detail\r" + "x" * 500 + " refresh_token=rt-secret",
        },
    )

    with pytest.raises(OAuthError) as error:
        client.get_access_token()

    message = str(error.value)
    assert message == "token endpoint error: invalid_grant"
    assert "\n" not in message and "\r" not in message
    assert "Injected-Header" not in message
    assert "provider detail" not in message
    assert "rt-secret" not in message
    failure = StructuredFailure.from_exception(error.value)
    assert failure.domain is FailureDomain.AUTH
    assert failure.symbolic_code == "invalid_grant"


@pytest.mark.parametrize("code", _AC_PERMANENT_OAUTH_CODES)
def test_oauth_http_400_permanent_rejections_are_auth(code):
    def http_post(*_args):
        raise ProviderHttpError(
            "raw body refresh_token=rt-secret client_secret=sec-secret",
            status=400,
            body=json.dumps(
                {
                    "error": code,
                    "error_description": "refresh_token=rt-secret client_secret=sec-secret",
                }
            ),
        )

    client = OAuthTokenClient(
        credential_ref="oauth:x",
        store=DictCredentialStore(
            {"oauth:x": json.dumps({"refresh_token": "rt", "client_id": "c"})}
        ),
        provider="graph",
        http_post=http_post,
    )
    with pytest.raises(OAuthError) as error:
        client.get_access_token()

    failure = StructuredFailure.from_exception(error.value)
    assert failure.domain is FailureDomain.AUTH
    assert failure.http_status == 400
    assert failure.symbolic_code == code
    from mail_core.sync.context import AccountFailureKind, account_failure_kind

    assert (
        account_failure_kind(result=error.value, is_background=True)
        is AccountFailureKind.AUTH
    )
    text = str(error.value)
    assert "rt-secret" not in text and "sec-secret" not in text


@pytest.mark.parametrize("code", _AC_PERMANENT_OAUTH_CODES)
def test_oauth_200_error_body_permanent_rejections_are_auth(code):
    client = _client_with_response(
        {"refresh_token": "rt", "client_id": "c"},
        {"error": code, "error_description": "refresh_token=rt-secret"},
    )
    with pytest.raises(OAuthError) as error:
        client.get_access_token()

    failure = StructuredFailure.from_exception(error.value)
    assert failure.domain is FailureDomain.AUTH
    assert failure.symbolic_code == code
    assert "rt-secret" not in str(error.value)


def test_oauth_non_permanent_errors_stay_retryable():
    transient = _client_with_response(
        {"refresh_token": "rt", "client_id": "c"},
        {"error": "temporarily_unavailable"},
    )
    with pytest.raises(OAuthError) as transient_error:
        transient.get_access_token()
    assert StructuredFailure.from_exception(transient_error.value).domain is FailureDomain.UNKNOWN

    def invalid_request(*_args):
        raise ProviderHttpError(
            "bad request", status=400, body=json.dumps({"error": "invalid_request"})
        )

    malformed = OAuthTokenClient(
        credential_ref="oauth:x",
        store=DictCredentialStore(
            {"oauth:x": json.dumps({"refresh_token": "rt", "client_id": "c"})}
        ),
        provider="graph",
        http_post=invalid_request,
    )
    with pytest.raises(OAuthError) as malformed_error:
        malformed.get_access_token()
    assert StructuredFailure.from_exception(malformed_error.value).domain is FailureDomain.UNKNOWN


def test_oauth_rate_limit_and_server_errors_keep_their_retry_domains():
    def rate_limited(*_args):
        raise ProviderHttpError("slow", status=429, body=b"{}")

    def server_error(*_args):
        raise ProviderHttpError("down", status=503, body=b"{}")

    for http_post, expected in ((rate_limited, FailureDomain.CONTROL), (server_error, FailureDomain.TRANSPORT)):
        client = OAuthTokenClient(
            credential_ref="oauth:x",
            store=DictCredentialStore(
                {"oauth:x": json.dumps({"refresh_token": "rt", "client_id": "c"})}
            ),
            provider="graph",
            http_post=http_post,
        )
        with pytest.raises(OAuthError) as error:
            client.get_access_token()
        assert StructuredFailure.from_exception(error.value).domain is expected


def test_keyring_store_has_no_silent_memory_fallback(monkeypatch):
    import builtins

    from mail_core.security.credentials import KeyringCredentialStore

    real_import = builtins.__import__

    def no_keyring(name, *a, **kw):
        if name == "keyring":
            raise ImportError("no keyring")
        return real_import(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_keyring)
    store = KeyringCredentialStore()
    with pytest.raises(RuntimeError, match="keyring"):
        store.put_secret("keyring:test/user", '{"a":1}')


def test_env_store_is_read_only(monkeypatch):
    from mail_core.security.credentials import EnvCredentialStore, ReadOnlyCredentialRef

    monkeypatch.setenv("KK_TEST_SECRET", "s3cret")
    store = EnvCredentialStore()
    assert store.get_secret("env:KK_TEST_SECRET") == "s3cret"
    with pytest.raises(ReadOnlyCredentialRef):
        store.put_secret("env:KK_TEST_SECRET", "other")
    assert store.get_secret("env:KK_TEST_SECRET") == "s3cret"


def test_bearer_transport_blocks_cross_origin():
    store = DictCredentialStore(
        {
            "oauth:g": json.dumps(
                {
                    "refresh_token": "rt",
                    "client_id": "c",
                    "client_secret": "s",
                    "token_uri": "https://login.microsoftonline.com/common/oauth2/v2.0/token",
                    "access_token": "valid",
                    "expires_at": time.time() + 9999,
                }
            )
        }
    )
    client = OAuthTokenClient(credential_ref="oauth:g", store=store, provider="graph")
    transport = BearerTransport(token_client=client, inner=lambda *a, **k: {}, base_url="https://graph.microsoft.com")
    with pytest.raises(OAuthError, match="cross-origin Bearer request denied"):
        transport("GET", "https://attacker.com/steal")

