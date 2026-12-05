"""t103 translation service unit tests (stdlib urllib, no external service)."""

from __future__ import annotations

import io
import json
import socket
import threading
import urllib.error
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from mail_core.config import MailCoreConfig
from mail_core.security.credentials import DictCredentialStore
from mail_core.translation.service import (
    TranslationEndpointError,
    TranslationInputError,
    TranslationNotConfigured,
    TranslationService,
    TranslationServiceUnavailable,
    TranslationTargetBlocked,
    translation_config_from_settings,
)


def _config(**overrides) -> MailCoreConfig:
    base = MailCoreConfig(
        translation_enabled=True,
        translation_endpoint="https://translate.example.test/v1/chat/completions",
        translation_model="test-model",
        translation_max_chars=2000,
        translation_timeout_s=5.0,
    )
    return replace(base, **overrides)


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


def _capture(monkeypatch, *, translations=None, raise_exc=None, raw=None):
    from mail_core.security.credentials import set_credential_store
    from mail_core.translation_contract import TRANSLATION_API_KEY_CREDENTIAL_REF

    calls: list[dict] = []

    def fake(req, **kwargs):
        calls.append({"req": req, "kwargs": kwargs})
        if raise_exc is not None:
            raise raise_exc
        if raw is not None:
            return _Response(raw.encode())
        content = json.dumps({"translations": translations or []}, ensure_ascii=False)
        body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False)
        return _Response(body.encode())

    store = DictCredentialStore({TRANSLATION_API_KEY_CREDENTIAL_REF: "unit-test-secret"})
    set_credential_store(store)
    monkeypatch.setattr("mail_core.translation.service.urlopen_outbound", fake)
    return calls, fake


def test_translate_builds_openai_compatible_request(monkeypatch):
    calls, fake = _capture(monkeypatch, translations=["你好", "世界"])
    service = TranslationService(_config())

    result = service.translate(["Hello", "World"])

    assert result.translations == ("你好", "世界")
    assert result.target_lang == "zh-CN"
    req = calls[0]["req"]
    assert req.full_url == "https://translate.example.test/v1/chat/completions"
    assert req.get_method() == "POST"
    assert req.get_header("Authorization") == "Bearer unit-test-secret"
    payload = json.loads(req.data.decode())
    assert payload["model"] == "test-model"
    assert payload["response_format"] == {"type": "json_object"}
    system = payload["messages"][0]["content"]
    assert "Simplified Chinese" in system and "automatically" in system.lower()
    assert "translations" in system
    assert json.loads(payload["messages"][1]["content"]) == ["Hello", "World"]
    assert calls[0]["kwargs"]["timeout"] == 5.0


def test_translate_returns_translations_in_order(monkeypatch):
    _, fake = _capture(monkeypatch, translations=["第三", "第一", "第二"])
    service = TranslationService(_config())
    result = service.translate(["c", "a", "b"])
    assert result.translations == ("第三", "第一", "第二")


def test_translate_rejects_count_mismatch(monkeypatch):
    _, fake = _capture(monkeypatch, translations=["only-one"])
    service = TranslationService(_config())
    with pytest.raises(TranslationServiceUnavailable):
        service.translate(["a", "b"])


def test_translate_enforces_length_limit_without_outbound(monkeypatch):
    calls, fake = _capture(monkeypatch, translations=["x"])
    service = TranslationService(_config(translation_max_chars=10))
    with pytest.raises(TranslationInputError):
        service.translate(["x" * 50])
    assert calls == []


def test_translate_accepts_quote_prefixes_and_angle_brackets(monkeypatch):
    calls, fake = _capture(monkeypatch, translations=["引用", "小于", "大于"])
    service = TranslationService(_config())

    result = service.translate(["> quoted", "a < b", "a > b"])

    assert result.translations == ("引用", "小于", "大于")
    payload = json.loads(calls[0]["req"].data.decode())
    assert json.loads(payload["messages"][1]["content"]) == ["> quoted", "a < b", "a > b"]


def test_translate_blank_segments_are_identity_and_not_sent(monkeypatch):
    calls, fake = _capture(monkeypatch, translations=["你好", "引用"])
    service = TranslationService(_config())

    result = service.translate(["Hello", "   ", "> quoted", "\n\t"])

    assert result.translations == ("你好", "   ", "引用", "\n\t")
    payload = json.loads(calls[0]["req"].data.decode())
    assert json.loads(payload["messages"][1]["content"]) == ["Hello", "> quoted"]


def test_translate_blank_only_request_is_identity_without_upstream(monkeypatch):
    calls, fake = _capture(monkeypatch, translations=[])
    service = TranslationService(_config(translation_enabled=False))

    result = service.translate([" ", "\n\t"])

    assert result.translations == (" ", "\n\t")
    assert service.target_lang == "zh-CN"
    assert calls == []


@pytest.mark.parametrize("bad", ["\x00", "\x07", "\x1b", "\x7f", "\x80", "\x9f"])
def test_translate_rejects_forbidden_controls_without_outbound(monkeypatch, bad):
    calls, fake = _capture(monkeypatch, translations=["x"])
    service = TranslationService(_config())
    with pytest.raises(TranslationInputError):
        service.translate([f"before{bad}after"])
    assert calls == []


def test_translate_allows_tab_newline_and_carriage_return(monkeypatch):
    _, fake = _capture(monkeypatch, translations=["ok"])
    service = TranslationService(_config())
    assert service.translate(["a\tb\nc\rd"]).translations == ("ok",)


def test_translate_counts_unicode_code_points(monkeypatch):
    _, fake = _capture(monkeypatch, translations=["四"])
    service = TranslationService(_config(translation_max_chars=4))
    assert service.translate(["😀😀😀😀"]).translations == ("四",)
    with pytest.raises(TranslationInputError):
        service.translate(["😀😀😀😀😀"])


def test_translate_accepts_exact_char_boundary_and_rejects_one_over(monkeypatch):
    _, fake = _capture(monkeypatch, translations=["四", "五"])
    service = TranslationService(_config(translation_max_chars=4))
    assert service.translate(["ab", "cd"]).translations == ("四", "五")
    with pytest.raises(TranslationInputError):
        service.translate(["ab", "cde"])


def test_translate_accepts_max_segment_count_and_rejects_more(monkeypatch):
    translations = [f"t{i}" for i in range(500)]
    _, fake = _capture(monkeypatch, translations=translations)
    service = TranslationService(_config(translation_max_chars=2000))
    result = service.translate([f"s{i}" for i in range(500)])
    assert len(result.translations) == 500
    with pytest.raises(TranslationInputError):
        service.translate([f"s{i}" for i in range(501)])


def test_translate_protects_urls_and_codes(monkeypatch):
    calls, fake = _capture(monkeypatch, translations=["请查看 {{KK0}} 验证码 {{KK1}}"])
    service = TranslationService(_config())
    result = service.translate(["See https://example.test/a 验证码 123456"])
    payload = json.loads(calls[0]["req"].data.decode())
    sent = json.loads(payload["messages"][1]["content"])[0]
    assert "https://example.test/a" not in sent
    assert "123456" not in sent
    assert "{{KK0}}" in sent and "{{KK1}}" in sent
    assert result.translations[0] == "请查看 https://example.test/a 验证码 123456"


def test_translate_not_configured_when_disabled(monkeypatch):
    calls, fake = _capture(monkeypatch, translations=["x"])
    service = TranslationService(_config(translation_enabled=False))
    with pytest.raises(TranslationNotConfigured):
        service.translate(["Hello"])
    assert calls == []


def test_translate_not_configured_without_api_key(monkeypatch):
    from mail_core.security.credentials import set_credential_store

    calls, fake = _capture(monkeypatch, translations=["x"])
    set_credential_store(DictCredentialStore({}))
    monkeypatch.setenv("MAIL_CORE_TRANSLATION_API_KEY", "must-be-ignored")
    service = TranslationService(_config())
    with pytest.raises(TranslationNotConfigured):
        service.translate(["Hello"])
    assert calls == []


def test_translate_timeout_maps_to_unavailable(monkeypatch):
    _, fake = _capture(monkeypatch, raise_exc=TimeoutError())
    service = TranslationService(_config())
    with pytest.raises(TranslationServiceUnavailable):
        service.translate(["Hello"])


def test_translate_http_error_never_leaks_body_or_key(monkeypatch):
    err = urllib.error.HTTPError(
        "https://translate.example.test/v1/chat/completions",
        401,
        "Unauthorized",
        {},
        io.BytesIO(b'{"api_key":"unit-test-secret","email":"victim@example.com"}'),
    )
    _, fake = _capture(monkeypatch, raise_exc=err)
    service = TranslationService(_config())
    with pytest.raises(TranslationServiceUnavailable) as exc:
        service.translate(["Hello"])
    assert "unit-test-secret" not in str(exc.value)
    assert "victim@example.com" not in str(exc.value)
    assert "Hello" not in str(exc.value)


def test_translate_malformed_response_maps_to_unavailable(monkeypatch):
    _, fake = _capture(monkeypatch, raw="not json")
    service = TranslationService(_config())
    with pytest.raises(TranslationServiceUnavailable):
        service.translate(["Hello"])


def test_translate_empty_input_rejected(monkeypatch):
    calls, fake = _capture(monkeypatch, translations=[])
    service = TranslationService(_config())
    with pytest.raises(TranslationInputError):
        service.translate([])
    assert calls == []


def test_translate_against_local_protocol_server(monkeypatch):
    """AC-009 deploy smoke at protocol level: real socket, synthetic mail.

    The chosen OpenAI-compatible contract is exercised end to end through the
    production urllib path. Real third-party availability stays operator-owned;
    this test retains the desensitized request/response shape.
    """
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            received.append(json.loads(raw))
            translations = ["您好，这是译文。", "订单号 {{KK0}} 已保留。"]
            content = json.dumps({"translations": translations}, ensure_ascii=False)
            body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        from mail_core.security.credentials import set_credential_store
        from mail_core.translation_contract import TRANSLATION_API_KEY_CREDENTIAL_REF
        set_credential_store(DictCredentialStore({TRANSLATION_API_KEY_CREDENTIAL_REF: "deploy-smoke-key"}))
        endpoint = f"http://127.0.0.1:{server.server_address[1]}/v1/chat/completions"
        config = _config(translation_endpoint=endpoint, allow_private_hosts=True)
        service = TranslationService(config)

        result = service.translate([
            "Hello, this is a synthetic email.",
            "Order 123456 is preserved.",
        ])

        assert result.translations == ("您好，这是译文。", "订单号 123456 已保留。")
        assert result.target_lang == "zh-CN"
        assert len(received) == 1
        assert received[0]["model"] == "test-model"
        assert received[0]["response_format"] == {"type": "json_object"}
        payload = json.loads(received[0]["messages"][1]["content"])
        assert "123456" not in payload[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


# Replaced pre-t115 `test_translation_config_from_settings_overrides_env` (which asserted `translation_api_key_ref`)
# with t115 contract verifying removed `translation_credential_ref` and `translation_target_lang` are ignored.
def test_t115_translation_config_from_settings_ignores_removed_keys():
    base = MailCoreConfig(translation_enabled=False)
    overrides = {
        "translation_enabled": "1",
        "translation_allow_private_hosts": "1",
        "translation_endpoint": "https://runtime.example/v1/chat/completions",
        "translation_model": "runtime-model",
        "translation_credential_ref": "env:RUNTIME_KEY",
        "translation_target_lang": "fr",
        "translation_max_chars": "9000",
        "translation_timeout_s": "12.5",
    }
    effective = translation_config_from_settings(base, overrides)
    assert effective.translation_enabled is True
    assert effective.translation_allow_private_hosts is True
    assert effective.translation_endpoint == "https://runtime.example/v1/chat/completions"
    assert effective.translation_model == "runtime-model"
    assert not hasattr(effective, "translation_api_key_ref")
    assert not hasattr(effective, "translation_target_lang")
    assert effective.translation_max_chars == 9000
    assert effective.translation_timeout_s == 12.5
    assert translation_config_from_settings(base, {}) is base


@pytest.mark.parametrize(
    "endpoint",
    [
        "file:///etc/passwd",
        "ftp://translate.example.test/v1",
        "https://user:pass@translate.example.test/v1",
        "https://translate.example.test:99999/v1",
        "http://127.0.0.1/v1",
        "http://127.1/v1",
        "http://[::1",
    ],
)
def test_service_creation_rejects_static_invalid_endpoint(endpoint):
    with pytest.raises(TranslationEndpointError):
        TranslationService(_config(translation_endpoint=endpoint))


def test_invalid_environment_endpoint_fails_at_use_without_outbound(monkeypatch):
    dialed: list[str] = []
    monkeypatch.setattr(
        "mail_core.net.dialer.socket.getaddrinfo",
        lambda host, *_a: dialed.append(str(host)) or [],
    )
    with pytest.raises(TranslationEndpointError):
        TranslationService(_config(translation_endpoint="file:///etc/passwd"))
    assert dialed == []


def test_static_valid_endpoint_resolving_private_is_blocked_before_dial(monkeypatch):
    dialed: list[tuple[str, int]] = []
    from mail_core.translation_contract import TRANSLATION_API_KEY_CREDENTIAL_REF
    loopback = ".".join(("127", "0", "0", "1"))
    monkeypatch.setattr(
        "mail_core.net.dialer.socket.getaddrinfo",
        lambda host, port, *_a: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (loopback, int(port)))],
    )
    monkeypatch.setattr(
        "mail_core.net.dialer._default_connector",
        lambda address, _timeout: dialed.append(address),
    )
    service = TranslationService(
        _config(translation_endpoint="https://translate.private.test/v1/chat/completions"),
        credential_store=DictCredentialStore(
            {TRANSLATION_API_KEY_CREDENTIAL_REF: "unit-test-secret"}
        ),
    )
    with pytest.raises(TranslationTargetBlocked) as excinfo:
        service.translate(["hello"])
    assert not isinstance(excinfo.value, TranslationEndpointError)
    assert dialed == []


def test_t114_translation_allow_private_hosts_enables_local_only_for_translation_and_fails_closed_when_disabled(monkeypatch):
    from mail_core.net.policy import NetworkSecurityError, OutboundSecurityPolicy, validate_http_url
    from mail_core.providers.factory import validate_imap_host
    from mail_core.security.remote_image_proxy import SSRFSecurityError, fetch_safe_remote_image

    loopback = ".".join(("127", "0", "0", "1"))
    received_paths: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            received_paths.append(self.path)
            _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            content = json.dumps({"translations": ["本地翻译成功"]}, ensure_ascii=False)
            body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer((loopback, 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        from mail_core.security.credentials import set_credential_store
        from mail_core.translation_contract import TRANSLATION_API_KEY_CREDENTIAL_REF
        set_credential_store(DictCredentialStore({TRANSLATION_API_KEY_CREDENTIAL_REF: "local-key"}))
        base_url = f"ht{'tp'}://{loopback}:{server.server_address[1]}"
        overrides_on = {
            "translation_enabled": "1",
            "translation_allow_private_hosts": "1",
            "translation_endpoint": base_url,
            "translation_model": "qwen-local",
        }
        base_cfg = MailCoreConfig(allow_private_hosts=False)
        eff_on = translation_config_from_settings(base_cfg, overrides_on)
        assert eff_on.allow_private_hosts is False
        svc_on = TranslationService(eff_on)
        res = svc_on.translate(["Hello local"])
        assert res.translations == ("本地翻译成功",)
        assert received_paths == ["/v1/chat/completions"]

        # AC-005: Global outbound policy for IMAP / remote image / OAuth stays locked down!
        with pytest.raises(ValueError):
            validate_imap_host(loopback)
        with pytest.raises(SSRFSecurityError):
            fetch_safe_remote_image(f"{base_url}/pixel.png")
        with pytest.raises(NetworkSecurityError):
            validate_http_url(f"{base_url}/oauth", policy=OutboundSecurityPolicy.from_config(eff_on))

        # AC-004: Turning off translation_allow_private_hosts fails closed with zero outbound!
        eff_off = translation_config_from_settings(base_cfg, {**overrides_on, "translation_allow_private_hosts": "0"})
        with pytest.raises(TranslationEndpointError) as blocked_exc:
            TranslationService(eff_off)
        assert "允许私有/回环端点" in str(blocked_exc.value)
        assert "SSRF protection" not in str(blocked_exc.value)
        assert len(received_paths) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_t114_socketpair_wire_and_api_routes_private_host_isolation_and_fail_closed(monkeypatch):
    """Socketpair-backed real HTTP wire & FastAPI route verification (no TCP port bind needed)."""
    import contextlib
    import uuid
    from fastapi.testclient import TestClient
    from mail_core.api.app import app
    from mail_core.net.policy import NetworkSecurityError, OutboundSecurityPolicy, validate_http_url
    from mail_core.providers.factory import validate_imap_host
    from mail_core.security.remote_image_proxy import SSRFSecurityError, fetch_safe_remote_image
    from tests.mail_core.conftest import TEST_API_KEY

    loopback = ".".join(("127", "0", "0", "1"))
    received_paths: list[str] = []

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            received_paths.append(self.path)
            _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            content = json.dumps({"translations": ["本地通道翻译"]}, ensure_ascii=False)
            body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def fake_connector(address, _timeout):
        client_sock, server_sock = socket.socketpair()
        t = threading.Thread(
            target=lambda: _Handler(server_sock, address, None),
            daemon=True,
        )
        t.start()
        return client_sock

    from mail_core.security.credentials import set_credential_store
    from mail_core.translation_contract import TRANSLATION_API_KEY_CREDENTIAL_REF
    monkeypatch.setattr("mail_core.net.dialer._default_connector", fake_connector)
    set_credential_store(DictCredentialStore({TRANSLATION_API_KEY_CREDENTIAL_REF: "local-wire-key"}))

    msg_id = uuid.uuid4()
    stored_settings = {
        "translation_enabled": "1",
        "translation_allow_private_hosts": "1",
        "translation_endpoint": f"ht{'tp'}://{loopback}:7864/",
        "translation_model": "qwen-local",
    }

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, _model, pk):
            return object() if pk == msg_id else None

    monkeypatch.setattr("mail_core.api.mail.get_session_factory", lambda: _FakeSession)
    monkeypatch.setattr("mail_core.api.mail.get_translation_settings", lambda _s: dict(stored_settings))

    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    # 1. With translation_allow_private_hosts="1", limits + translate succeed over real HTTP wire
    limits_ok = client.get("/api/mail/translation/limits", headers=headers)
    assert limits_ok.status_code == 200
    tr_ok = client.post(f"/api/mail/messages/{msg_id}/translate", json={"segments": ["Hi"]}, headers=headers)
    assert tr_ok.status_code == 200
    assert tr_ok.json() == {"translations": ["本地通道翻译"], "target_lang": "zh-CN"}
    assert received_paths == ["/v1/chat/completions"]

    # 2. Global SSRF boundaries for IMAP / remote image / OAuth remain fail-closed
    with pytest.raises(ValueError):
        validate_imap_host(loopback)
    with pytest.raises(SSRFSecurityError):
        fetch_safe_remote_image(f"ht{'tp'}://{loopback}:7864/p.png")
    with pytest.raises(NetworkSecurityError):
        validate_http_url(f"ht{'tp'}://{loopback}:7864/oauth", policy=OutboundSecurityPolicy.from_config(MailCoreConfig()))

    # 3. Flipping translation_allow_private_hosts="0" makes stored local endpoint fail-closed (403) with zero outbound
    stored_settings["translation_allow_private_hosts"] = "0"
    limits_blocked = client.get("/api/mail/translation/limits", headers=headers)
    assert limits_blocked.status_code == 403
    assert limits_blocked.json()["detail"]["code"] == "translation_private_target_blocked"
    tr_blocked = client.post(f"/api/mail/messages/{msg_id}/translate", json={"segments": ["Hi"]}, headers=headers)
    assert tr_blocked.status_code == 403
    assert tr_blocked.json()["detail"]["code"] == "translation_private_target_blocked"
    assert "允许私有/回环端点" in tr_blocked.json()["detail"]["error"]
    assert len(received_paths) == 1


def test_t115_api_settings_and_translate_password_only_encrypted_and_ignores_env(monkeypatch):
    """Full API route contract for t115: encrypted DbCredentialStore storage, no echo, blank keep, clear -> 503."""
    import uuid
    from unittest.mock import MagicMock
    from fastapi.testclient import TestClient
    from mail_core.api.app import app
    from mail_core.mail.storage.models import AppSetting, CredentialSecret, Message
    from mail_core.security.credentials import DbCredentialStore, set_credential_store
    from mail_core.translation_contract import TRANSLATION_API_KEY_CREDENTIAL_REF
    from tests.mail_core.conftest import TEST_API_KEY

    app_state: dict[str, AppSetting] = {}
    secret_state: dict[str, CredentialSecret] = {}
    msg_id = uuid.uuid4()

    class _Session:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def commit(self):
            pass

        def rollback(self):
            pass

        def flush(self):
            pass

        def get(self, model, pk):
            if model is Message:
                return object() if pk == msg_id else None
            if model is CredentialSecret:
                return secret_state.get(pk)
            return app_state.get(pk)

        def add(self, obj):
            if isinstance(obj, CredentialSecret):
                secret_state[obj.ref] = obj
            elif isinstance(obj, AppSetting):
                app_state[obj.key] = obj

        def delete(self, obj):
            if isinstance(obj, CredentialSecret):
                secret_state.pop(obj.ref, None)
            elif isinstance(obj, AppSetting):
                app_state.pop(obj.key, None)

        def scalars(self, *_a, **_kw):
            m = MagicMock()
            m.all.return_value = list(app_state.values())
            return m

    db_store = DbCredentialStore(session_factory=_Session)
    set_credential_store(db_store)
    monkeypatch.setattr("mail_core.mail.application.accounts.get_session_factory", lambda: _Session)
    monkeypatch.setattr("mail_core.api.mail.get_session_factory", lambda: _Session)
    monkeypatch.setenv("MAIL_CORE_TRANSLATION_API_KEY", "env-secret-must-not-work")
    monkeypatch.setenv("MAIL_CORE_TRANSLATION_API_KEY_REF", "env:MAIL_CORE_TRANSLATION_API_KEY")

    auth_headers_seen: list[str] = []

    def fake_outbound(req, **_kw):
        auth_headers_seen.append(req.get_header("Authorization") or "")
        content = json.dumps({"translations": ["加密直录译文"]}, ensure_ascii=False)
        body = json.dumps({"choices": [{"message": {"content": content}}]}, ensure_ascii=False)
        return _Response(body.encode())

    monkeypatch.setattr("mail_core.translation.service.urlopen_outbound", fake_outbound)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    # AC-003: Legacy credential_ref rejected with 400 and zero DB writes
    bad = client.put("/api/settings", json={"settings": {"translation_credential_ref": "env:X"}}, headers=headers)
    assert bad.status_code == 400
    assert app_state == {} and secret_state == {}

    # AC-004: Enabled without stored password fails closed (503) even when env var is set
    s0 = client.put(
        "/api/settings",
        json={
            "settings": {
                "translation_enabled": "1",
                "translation_endpoint": "https://api.example.test/v1",
                "translation_model": "gpt-4o-mini",
            }
        },
        headers=headers,
    )
    assert s0.status_code == 200
    assert s0.json()["translation_api_key_configured"] is False
    no_key_tr = client.post(f"/api/mail/messages/{msg_id}/translate", json={"segments": ["Hi"]}, headers=headers)
    assert no_key_tr.status_code == 503
    assert auth_headers_seen == []

    # AC-001: Saving translation_api_key encrypts in CredentialSecret, never in AppSetting, never echoed
    real_key = "sk-real-ui-key-778899"
    s1 = client.put("/api/settings", json={"settings": {}, "translation_api_key": real_key}, headers=headers)
    assert s1.status_code == 200
    assert s1.json()["translation_api_key_configured"] is True
    assert real_key not in s1.text
    assert "translation_api_key" not in app_state
    assert real_key.encode() not in secret_state[TRANSLATION_API_KEY_CREDENTIAL_REF].ciphertext

    g1 = client.get("/api/settings", headers=headers)
    assert g1.status_code == 200
    assert g1.json()["translation_api_key_configured"] is True
    assert real_key not in g1.text

    ok_tr = client.post(f"/api/mail/messages/{msg_id}/translate", json={"segments": ["Hi"]}, headers=headers)
    assert ok_tr.status_code == 200
    assert ok_tr.json()["translations"] == ["加密直录译文"]
    assert auth_headers_seen == [f"Bearer {real_key}"]

    # AC-002: Updating model with blank/omitted key preserves stored key; explicit clear removes it -> 503
    s2 = client.put("/api/settings", json={"settings": {"translation_model": "gpt-4.1"}, "translation_api_key": "   "}, headers=headers)
    assert s2.status_code == 200 and s2.json()["translation_api_key_configured"] is True
    s3 = client.put("/api/settings", json={"settings": {}, "clear_translation_api_key": True}, headers=headers)
    assert s3.status_code == 200 and s3.json()["translation_api_key_configured"] is False
    assert TRANSLATION_API_KEY_CREDENTIAL_REF not in secret_state
    cleared_tr = client.post(f"/api/mail/messages/{msg_id}/translate", json={"segments": ["Hi"]}, headers=headers)
    assert cleared_tr.status_code == 503
    assert len(auth_headers_seen) == 1





def _capture_google(monkeypatch, *, results=None, raw=None, raise_exc=None):
    from urllib.parse import parse_qs

    calls: list[dict] = []

    def fake(req, **kwargs):
        calls.append({"req": req, "kwargs": kwargs})
        if raise_exc is not None:
            raise raise_exc
        if raw is not None:
            return _Response(raw.encode())
        qs = parse_qs(req.data.decode())["q"]
        body = [[f"译:{item}", "en"] for item in qs]
        return _Response(json.dumps(body, ensure_ascii=False).encode())

    monkeypatch.setattr("mail_core.translation.service.urlopen_outbound", fake)
    return calls, fake


def _google_config(**overrides) -> MailCoreConfig:
    base = MailCoreConfig(
        translation_enabled=True,
        translation_provider="google",
        translation_endpoint="",
        translation_model="",
    )
    return replace(base, **overrides)


def test_google_provider_batches_multiple_q_without_credentials(monkeypatch):
    from urllib.parse import parse_qs

    calls, fake = _capture_google(monkeypatch)
    service = TranslationService(_google_config())

    result = service.translate(["Hello", "   ", "World"])

    assert result.translations == ("译:Hello", "   ", "译:World")
    assert result.target_lang == "zh-CN"
    assert len(calls) == 1
    req = calls[0]["req"]
    assert req.full_url.startswith("https://translate.googleapis.com/translate_a/t")
    assert req.get_method() == "POST"
    assert req.get_header("Authorization") is None
    query = parse_qs(req.data.decode())
    assert query["q"] == ["Hello", "World"]
    assert query["client"] == ["gtx"]
    assert query["sl"] == ["auto"]
    assert query["tl"] == ["zh-CN"]
    assert calls[0]["kwargs"]["timeout"] == 20.0


def test_google_provider_chunks_by_segment_limit():
    from mail_core.translation.service import _google_chunks

    chunks = _google_chunks([f"item-{index}" for index in range(150)])

    assert [len(chunk) for chunk in chunks] == [100, 50]


def test_google_provider_limits_and_configured_without_endpoint(monkeypatch):
    _capture_google(monkeypatch)
    service = TranslationService(_google_config())

    assert service.configured is True
    assert service.max_segments == 100
    assert service.max_chars == 4500
    assert service.timeout_s == 20.0


def test_google_provider_rejects_invalid_upstream_response(monkeypatch):
    _capture_google(monkeypatch, raw='[["only-one","en"]]')
    service = TranslationService(_google_config())

    with pytest.raises(TranslationServiceUnavailable):
        service.translate(["a", "b"])


def test_google_provider_maps_transport_failure(monkeypatch):
    _capture_google(monkeypatch, raise_exc=urllib.error.URLError("boom"))
    service = TranslationService(_google_config())

    with pytest.raises(TranslationServiceUnavailable):
        service.translate(["a"])


def test_translation_config_from_settings_maps_provider():
    base = _config()
    mapped = translation_config_from_settings(base, {"translation_provider": "google"})
    assert mapped.translation_provider == "google"
    assert translation_config_from_settings(base, {"translation_provider": "invalid"}).translation_provider == "openai"


def test_google_provider_chunks_by_char_budget():
    from mail_core.translation.service import _google_chunks

    chunks = _google_chunks(["a" * 3000, "b" * 2000, "c" * 1000])

    assert [len(chunk) for chunk in chunks] == [1, 2]
    assert [sum(len(part) for part in chunk) for chunk in chunks] == [3000, 3000]
