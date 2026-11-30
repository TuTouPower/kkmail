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
        translation_api_key_ref="env:KKMAIL_TEST_TRANSLATION_KEY",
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

    monkeypatch.setenv("KKMAIL_TEST_TRANSLATION_KEY", "unit-test-secret")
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
    calls, fake = _capture(monkeypatch, translations=["x"])
    monkeypatch.delenv("KKMAIL_TEST_TRANSLATION_KEY", raising=False)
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
        monkeypatch.setenv("KKMAIL_TEST_TRANSLATION_KEY", "deploy-smoke-key")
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


def test_translation_config_from_settings_overrides_env():
    base = MailCoreConfig(translation_enabled=False)
    overrides = {
        "translation_enabled": "1",
        "translation_endpoint": "https://runtime.example/v1/chat/completions",
        "translation_model": "runtime-model",
        "translation_credential_ref": "env:RUNTIME_KEY",
        "translation_target_lang": "fr",
        "translation_max_chars": "9000",
        "translation_timeout_s": "12.5",
    }
    effective = translation_config_from_settings(base, overrides)
    assert effective.translation_enabled is True
    assert effective.translation_endpoint == "https://runtime.example/v1/chat/completions"
    assert effective.translation_model == "runtime-model"
    assert effective.translation_api_key_ref == "env:RUNTIME_KEY"
    assert effective.translation_max_chars == 9000
    assert effective.translation_timeout_s == 12.5
    assert not hasattr(effective, "translation_target_lang")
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
    monkeypatch.setenv("KKMAIL_TEST_TRANSLATION_KEY", "unit-test-secret")
    monkeypatch.setattr(
        "mail_core.net.dialer.socket.getaddrinfo",
        lambda host, port, *_a: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", int(port)))],
    )
    monkeypatch.setattr(
        "mail_core.net.dialer._default_connector",
        lambda address, _timeout: dialed.append(address),
    )
    service = TranslationService(
        _config(translation_endpoint="https://translate.private.test/v1/chat/completions"),
        credential_store=DictCredentialStore(
            {"env:KKMAIL_TEST_TRANSLATION_KEY": "unit-test-secret"}
        ),
    )
    with pytest.raises(TranslationTargetBlocked) as excinfo:
        service.translate(["hello"])
    assert not isinstance(excinfo.value, TranslationEndpointError)
    assert dialed == []
