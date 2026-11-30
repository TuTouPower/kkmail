"""Unit and integration tests for mail_core.net policy, proxies, OAuth, and image proxy (t089)."""

from __future__ import annotations

import inspect
import os
import socket
import threading
import time
import urllib.request
import uuid

import pytest

from mail_core.accounts.connection import validate_connection
from mail_core.accounts.service import create_account, update_account
from mail_core.config import ConfigError, MailCoreConfig, load_config, reset_config, set_config
from mail_core.mail.storage.models import Account
from mail_core.net import (
    EndpointBulkhead,
    EndpointCircuitOpenError,
    NetworkSecurityError,
    OutboundSecurityPolicy,
    ProxyParseError,
    ProxyTunnelError,
    dial_stream,
    matches_no_proxy,
    parse_numeric_ipv4_literal,
    parse_proxy_url,
    resolve_outbound_proxy,
    validate_http_url,
    urlopen_outbound,
)
from mail_core.providers.factory import build_provider
from mail_core.providers.graph import GraphProvider
from mail_core.providers.host_security import (
    MICROSOFT_DOMAINS,
    MICROSOFT_IMAP_HOSTS,
    reject_microsoft_imap,
)
from mail_core.providers.http import ProviderHttpError
from mail_core.providers.imap import ImapProvider
from mail_core.providers.oauth import default_urllib_token_post, urllib_json_request
from mail_core.security.credentials import DictCredentialStore
from mail_core.security.remote_image_proxy import (
    SSRFSecurityError,
    fetch_safe_remote_image,
)
from tests.mail_core.outbound_fixtures import (
    LoopbackHttpConnectProxy,
    LoopbackHttpsServer,
    LoopbackSocks5Proxy,
    VALID_1X1_PNG,
    client_ssl_context,
    write_self_signed_cert,
)


def test_proxy_url_parsing_and_credential_redaction():
    cfg = parse_proxy_url("http://alice:s3cret%21@proxy.internal:7890")
    assert cfg.scheme == "http"
    assert cfg.host == "proxy.internal"
    assert cfg.port == 7890
    assert cfg.username == "alice"
    assert cfg.password == "s3cret!"
    assert cfg.safe_key() == "http://proxy.internal:7890"
    assert "s3cret" not in repr(cfg)
    assert "alice" not in str(cfg)

    socks = parse_proxy_url("socks5h://[::1]:1080")
    assert socks.scheme == "socks5h"
    assert socks.host == "::1"
    assert socks.port == 1080
    assert socks.safe_key() == "socks5h://[::1]:1080"

    for bad in ("", "ftp://proxy:21", "http://bad host:8080", "http://proxy:99999", "http://proxy/path"):
        with pytest.raises(ProxyParseError):
            parse_proxy_url(bad)


def test_no_proxy_matching_and_precedence():
    assert matches_no_proxy("imap.163.com", 993, "163.com,10.0.0.0/8") is True
    assert matches_no_proxy("imap.gmail.com", 993, ".163.com,imap.qq.com:143") is False
    assert matches_no_proxy("imap.qq.com", 993, "imap.qq.com:143") is False
    assert matches_no_proxy("imap.qq.com", 143, "imap.qq.com:143") is True
    assert matches_no_proxy("10.2.3.4", 993, "10.0.0.0/8") is True
    assert matches_no_proxy("anything.test", 993, "*") is True

    env = {
        "HTTPS_PROXY": "http://127.0.0.1:7890",
        "https_proxy": "http://127.0.0.1:7899",
        "HTTP_PROXY": "http://127.0.0.1:7891",
        "ALL_PROXY": "socks5h://127.0.0.1:1080",
        "NO_PROXY": "imap.163.com",
    }
    resolved_env = resolve_outbound_proxy("imap.gmail.com", 993, env=env)
    assert resolved_env is not None and resolved_env.port == 7890
    resolved_lower = resolve_outbound_proxy("imap.gmail.com", 993, env={"https_proxy": "http://127.0.0.1:7899"})
    assert resolved_lower is not None and resolved_lower.port == 7899
    assert resolve_outbound_proxy("imap.163.com", 993, env=env) is None
    resolved_explicit = resolve_outbound_proxy(
        "imap.gmail.com", 993, explicit_proxy="socks5h://127.0.0.1:1081", env=env
    )
    assert resolved_explicit is not None and resolved_explicit.scheme == "socks5h"
    assert resolve_outbound_proxy("imap.gmail.com", 993, proxy_mode="direct", env=env) is None


def test_account_and_central_config_validation_and_graph_wiring():
    with pytest.raises(ConfigError, match="outbound_proxy"):
        load_config({"MAIL_CORE_OUTBOUND_PROXY": "socks4://127.0.0.1:1080"})
    cfg = load_config(
        {
            "MAIL_CORE_OUTBOUND_PROXY": "http://proxy.internal:7890",
            "MAIL_CORE_CONNECT_TIMEOUT_S": "7.5",
            "MAIL_CORE_CIRCUIT_COOLDOWN_S": "15",
        }
    )
    assert cfg.outbound_proxy == "http://proxy.internal:7890"
    assert cfg.outbound_connect_timeout_s == 7.5
    assert cfg.outbound_circuit_cooldown_s == 15.0

    validate_connection(
        "user@gmail.com",
        "imap",
        {"imap_host": "imap.gmail.com", "outbound_proxy": "socks5h://127.0.0.1:1080", "proxy_mode": "auto"},
        {"password": "pw"},
    )
    with pytest.raises(ValueError, match="outbound_proxy"):
        validate_connection(
            "user@gmail.com",
            "imap",
            {"imap_host": "imap.gmail.com", "outbound_proxy": "bad://x"},
            {"password": "pw"},
        )
    with pytest.raises(ValueError, match="proxy_mode"):
        validate_connection(
            "user@gmail.com",
            "imap",
            {"imap_host": "imap.gmail.com", "proxy_mode": "tor"},
            {"password": "pw"},
        )

    store = DictCredentialStore(
        {
            "ref-imap": {"password": "pw"},
            "ref-graph": {"client_id": "cid", "refresh_token": "rt"},
        }
    )
    imap_acc = Account(
        email="user@gmail.com",
        provider="imap",
        credential_ref="ref-imap",
        config={"imap_host": "imap.gmail.com", "outbound_proxy": "http://127.0.0.1:7890", "proxy_mode": "auto"},
    )
    imap_provider = build_provider(imap_acc, store)
    assert isinstance(imap_provider, ImapProvider)
    assert imap_provider.outbound_proxy == "http://127.0.0.1:7890"
    assert "secretpass" not in repr(
        ImapProvider(
            host="imap.gmail.com",
            port=993,
            username="u",
            password="p",
            outbound_proxy="http://u:secretpass@127.0.0.1:7890",
        )
    )

    graph_acc = Account(
        email="user@outlook.com",
        provider="graph",
        credential_ref="ref-graph",
        config={"outbound_proxy": "https://127.0.0.1:7443", "proxy_mode": "direct"},
    )
    graph_provider = build_provider(graph_acc, store)
    assert isinstance(graph_provider, GraphProvider)
    token_client = getattr(graph_provider.transport, "token_client")
    assert token_client.outbound_proxy == "https://127.0.0.1:7443"
    assert token_client.proxy_mode == "direct"


@pytest.mark.skipif(not os.environ.get("MAIL_CORE_DATABASE_URL"), reason="MAIL_CORE_DATABASE_URL not set")
def test_update_account_clears_blank_proxy_mode_and_outbound_proxy_pg():
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc = create_account(
            session,
            email=f"proxy-clear-{uuid.uuid4().hex[:8]}@gmail.com",
            provider="imap",
            config={
                "imap_host": "imap.gmail.com",
                "outbound_proxy": "http://127.0.0.1:7890",
                "proxy_mode": "direct",
            },
            credentials={"password": "pw"},
        )
        updated = update_account(
            session,
            acc.id,
            config_patch={"proxy_mode": "", "outbound_proxy": "   "},
        )
        assert "proxy_mode" not in (updated.config or {})
        assert "outbound_proxy" not in (updated.config or {})
        session.rollback()


def test_microsoft_imap_blacklist_frozen_and_complete():
    assert isinstance(MICROSOFT_DOMAINS, frozenset)
    assert isinstance(MICROSOFT_IMAP_HOSTS, frozenset)
    for domain in ("outlook.com", "outlook.de", "hotmail.com", "live.com", "live.fr", "live.de", "msn.com"):
        with pytest.raises(ValueError, match="Microsoft IMAP"):
            reject_microsoft_imap(f"user@{domain}", {"imap_host": "imap.custom.test"})
    for host in ("outlook.office365.com", "imap-mail.outlook.com", "imap.outlook.com", "imap.hotmail.com", "outlook.office.com"):
        with pytest.raises(ValueError, match="Microsoft IMAP"):
            reject_microsoft_imap("user@custom.test", {"imap_host": host})


def test_direct_pin_ip_prevents_dns_rebinding_toctou_and_blocks_mixed_ips():
    policy = OutboundSecurityPolicy(allow_private_hosts=False)

    attempted_dials: list[tuple[str, int]] = []
    with pytest.raises(NetworkSecurityError, match="private or loopback"):
        dial_stream(
            "imap.rebind.test",
            993,
            security_policy=policy,
            bulkhead=None,
            resolver=lambda *_a: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 993)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 993)),
            ],
            connector=lambda addr, _t: attempted_dials.append(addr),
        )
    assert attempted_dials == []

    calls: dict[str, Any] = {"resolve": 0, "dialed": []}

    class _DummySock:
        def settimeout(self, t):
            self.t = t

        def close(self):
            pass

    def rebinding_resolver(*_a):
        calls["resolve"] += 1
        if calls["resolve"] == 1:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 993))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 993))]

    sock = dial_stream(
        "imap.rebind.test",
        993,
        security_policy=policy,
        bulkhead=None,
        resolver=rebinding_resolver,
        connector=lambda addr, _t: (calls["dialed"].append(addr), _DummySock())[1],
    )
    assert isinstance(sock, _DummySock)
    assert calls["resolve"] == 1
    assert calls["dialed"] == [("93.184.216.34", 993)]

    proxy_cfg = parse_proxy_url("http://127.0.0.1:7890")
    for private_target in ("127.0.0.1", "169.254.169.254", "::1", "localhost", "db.local"):
        with pytest.raises(NetworkSecurityError, match="SSRF protection"):
            dial_stream(
                private_target,
                993,
                proxy=proxy_cfg,
                security_policy=policy,
                bulkhead=None,
                connector=lambda addr, _t: attempted_dials.append(addr),
            )
    assert attempted_dials == []


def test_remote_image_proxy_direct_http_https_and_ssrf_with_proxy_env(tmp_path: Any, monkeypatch: pytest.MonkeyPatch):
    cert, key = write_self_signed_cert(tmp_path, ["img.example.test"], prefix="img")
    client_ctx = client_ssl_context([cert])

    with LoopbackHttpsServer(cert, key) as https_img_srv, LoopbackHttpsServer(None, None) as http_img_srv:
        with LoopbackHttpConnectProxy("127.0.0.1", https_img_srv.port) as http_proxy, LoopbackSocks5Proxy(
            "127.0.0.1", https_img_srv.port
        ) as socks_proxy:
            monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{http_proxy.port}")
            monkeypatch.setenv("MAIL_CORE_OUTBOUND_PROXY", f"socks5h://127.0.0.1:{socks_proxy.port}")

            real_getaddrinfo = socket.getaddrinfo

            def fake_getaddrinfo(host, port, *args, **kwargs):
                if str(host) == "img.example.test":
                    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", int(port)))]
                return real_getaddrinfo(host, port, *args, **kwargs)

            # 1. Non-allowlisted loopback resolution must still raise SSRFSecurityError.
            monkeypatch.setattr("mail_core.net.dialer.socket.getaddrinfo", fake_getaddrinfo)
            with pytest.raises(SSRFSecurityError, match="SSRF protection"):
                fetch_safe_remote_image("https://img.example.test/pixel.png")

            # 2. When loopback CIDR is explicitly allowlisted, fetch_safe_remote_image
            # runs the direct-only gateway -> Pin-IP dial -> TLS(SNI) and sends ZERO
            # requests to any proxy.
            monkeypatch.setenv("MAIL_CORE_PROXY_ALLOW_CIDRS", "127.0.0.1/32")
            reset_config()
            monkeypatch.setattr("mail_core.net.dialer.ssl.create_default_context", lambda: client_ctx)
            real_create = socket.create_connection

            def redirect_standard_port(address: tuple[str, int], timeout: float) -> socket.socket:
                host, port = address
                if port == 443:
                    return real_create((host, https_img_srv.port), timeout=timeout)
                if port == 80:
                    return real_create((host, http_img_srv.port), timeout=timeout)
                raise AssertionError(f"unexpected port {port}")

            monkeypatch.setattr("mail_core.net.dialer._default_connector", redirect_standard_port)

            ctype_tls, chunks_tls = fetch_safe_remote_image("https://img.example.test/pixel.png")
            assert ctype_tls == "image/png"
            assert b"".join(chunks_tls) == VALID_1X1_PNG
            assert https_img_srv.sni_seen == ["img.example.test"]

            ctype_plain, chunks_plain = fetch_safe_remote_image("http://img.example.test/pixel.png")
            assert ctype_plain == "image/png"
            assert b"".join(chunks_plain) == VALID_1X1_PNG
            assert http_proxy.requests == []
            assert socks_proxy.connects == []


def test_oauth_urllib_honors_http_https_socks5h_no_proxy_and_errors(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
):
    target_cert, target_key = write_self_signed_cert(tmp_path, ["graph.test"], prefix="graph")
    proxy_cert, proxy_key = write_self_signed_cert(tmp_path, ["proxy.local"], prefix="proxy")
    combined_ctx = client_ssl_context([target_cert, proxy_cert])
    monkeypatch.setattr("ssl.create_default_context", lambda *a, **kw: combined_ctx)

    real_getaddrinfo = socket.getaddrinfo
    monkeypatch.setattr(
        "mail_core.net.dialer.socket.getaddrinfo",
        lambda host, port, *a: (
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", int(port)))]
            if str(host) in ("proxy.local", "graph.test")
            else real_getaddrinfo(host, port, *a)
        ),
    )

    with LoopbackHttpsServer(target_cert, target_key) as https_srv:
        url = f"https://graph.test:{https_srv.port}/v1.0/me"

        with LoopbackHttpConnectProxy("127.0.0.1", https_srv.port) as http_proxy:
            monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{http_proxy.port}")
            reset_config()
            assert urllib_json_request("GET", url, timeout=5.0)["ok"] is True
            assert http_proxy.requests == [f"graph.test:{https_srv.port}"]

        with LoopbackHttpConnectProxy(
            "127.0.0.1", https_srv.port, tls_cert_key=(proxy_cert, proxy_key)
        ) as https_proxy:
            monkeypatch.setenv("HTTPS_PROXY", f"https://proxy.local:{https_proxy.port}")
            reset_config()
            assert urllib_json_request("GET", url, timeout=5.0)["ok"] is True
            assert https_proxy.requests == [f"graph.test:{https_srv.port}"]

        with LoopbackSocks5Proxy("127.0.0.1", https_srv.port) as socks_proxy:
            monkeypatch.setenv("HTTPS_PROXY", f"socks5h://127.0.0.1:{socks_proxy.port}")
            reset_config()
            token_data = default_urllib_token_post("POST", url, {"grant_type": "refresh_token"}, timeout=5.0)
            assert token_data["access_token"] == "tok-123"
            assert socks_proxy.connects == [(0x03, "graph.test", https_srv.port)]

            # SSRF through proxy (127.0.0.1 target) maps cleanly to ProviderHttpError (no bare ValueError leak).
            with pytest.raises(ProviderHttpError, match="security policy"):
                default_urllib_token_post("POST", f"https://127.0.0.1:{https_srv.port}/token", {"grant_type": "refresh_token"})

            # Circuit-open in proxy path fast-fails with EndpointCircuitOpenError (no AmbiguousOutcomeError / 3x retry).
            from mail_core.net import default_bulkhead

            bh = default_bulkhead()
            key = (f"socks5h://127.0.0.1:{socks_proxy.port}", "graph.test", https_srv.port)
            bh.record_transport_failure(key)
            bh.record_transport_failure(key)
            sleeps: list[float] = []
            with pytest.raises(EndpointCircuitOpenError):
                urllib_json_request("POST", url, {"x": 1}, timeout=5.0, _sleep_fn=sleeps.append)
            assert sleeps == []
            bh.reset()

            # MAIL_CORE_NO_PROXY bypasses proxy and connects direct.
            monkeypatch.setenv("MAIL_CORE_NO_PROXY", "graph.test")
            monkeypatch.setenv("MAIL_CORE_ALLOW_PRIVATE_HOSTS", "1")
            reset_config()
            assert urllib_json_request("GET", url, timeout=5.0)["ok"] is True
            assert len(socks_proxy.connects) == 1


def test_urlopen_outbound_default_ports_and_host_header_through_proxies(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
):
    """HTTPS URLs without explicit :port must tunnel to 443 (never HTTP default 80) and omit :443 in Host."""
    from mail_core.net import default_bulkhead
    from mail_core.net.http_client import _DialedHTTPConnection, _DialedHTTPSConnection

    https_conn = _DialedHTTPSConnection("graph.test")
    assert https_conn.port == 443
    assert https_conn.default_port == 443
    tls_conn_via_base = _DialedHTTPConnection("graph.test", use_tls=True)
    assert tls_conn_via_base.port == 443
    assert tls_conn_via_base.default_port == 443
    ipv6_https_conn = _DialedHTTPSConnection("[2001:db8::1]")
    assert ipv6_https_conn.host == "2001:db8::1"
    assert ipv6_https_conn.port == 443
    assert ipv6_https_conn.default_port == 443
    explicit_https_conn = _DialedHTTPSConnection("graph.test:8443")
    assert explicit_https_conn.port == 8443
    plain_conn = _DialedHTTPConnection("plain.test")
    assert plain_conn.port == 80
    assert plain_conn.default_port == 80

    target_cert, target_key = write_self_signed_cert(tmp_path, ["graph.test"], prefix="graph-default")
    client_ctx = client_ssl_context([target_cert])
    monkeypatch.setattr("ssl.create_default_context", lambda *a, **kw: client_ctx)

    real_getaddrinfo = socket.getaddrinfo
    monkeypatch.setattr(
        "mail_core.net.dialer.socket.getaddrinfo",
        lambda host, port, *a: (
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", int(port)))]
            if str(host) in ("graph.test", "plain.test")
            else real_getaddrinfo(host, port, *a)
        ),
    )

    default_bulkhead().reset()
    try:
        with LoopbackHttpsServer(target_cert, target_key) as https_srv, LoopbackHttpsServer(
            None, None
        ) as http_srv:
            # Port 80 routes to plaintext HTTP server; port 443 routes to TLS server.
            # If HTTPS mistakenly dialed port 80, TLS handshake fails with WRONG_VERSION_NUMBER.
            with LoopbackHttpConnectProxy(
                "127.0.0.1",
                http_srv.port,
                port_map={
                    80: ("127.0.0.1", http_srv.port),
                    443: ("127.0.0.1", https_srv.port),
                },
            ) as http_proxy:
                monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{http_proxy.port}")
                monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{http_proxy.port}")
                reset_config()

                https_data = urllib_json_request(
                    "GET", "https://graph.test/v1.0/me", timeout=5.0
                )
                assert https_data["ok"] is True
                token_data = default_urllib_token_post(
                    "POST",
                    "https://graph.test/oauth2/v2.0/token",
                    {"grant_type": "refresh_token"},
                    timeout=5.0,
                )
                assert token_data["access_token"] == "tok-123"
                plain_data = urllib_json_request(
                    "GET", "http://plain.test/health", timeout=5.0
                )
                assert plain_data["ok"] is True

                assert http_proxy.requests == [
                    "graph.test:443",
                    "graph.test:443",
                    "plain.test:80",
                ]
                assert https_srv.sni_seen == ["graph.test", "graph.test"]
                assert https_srv.host_headers == ["graph.test", "graph.test"]
                assert http_srv.host_headers == ["plain.test"]

            with LoopbackSocks5Proxy("127.0.0.1", https_srv.port) as socks_proxy:
                monkeypatch.setenv("HTTPS_PROXY", f"socks5h://127.0.0.1:{socks_proxy.port}")
                reset_config()
                https_via_socks = urllib_json_request(
                    "GET", "https://graph.test/v1.0/me", timeout=5.0
                )
                assert https_via_socks["ok"] is True
                assert socks_proxy.connects == [(0x03, "graph.test", 443)]
    finally:
        default_bulkhead().reset()


def test_resolve_proxy_port_type_hints_resolve_cleanly():
    import typing
    from urllib.parse import SplitResult

    from mail_core.net import proxy

    hints = typing.get_type_hints(proxy._resolve_proxy_port)
    assert hints["parts"] is SplitResult
    assert hints["return"] is int


def test_api_create_account_normalizes_blank_proxy_config(monkeypatch):
    from fastapi.testclient import TestClient

    from mail_core.api.app import app
    from mail_core.mail.application.accounts import AccountDTO
    from tests.mail_core.conftest import TEST_API_KEY

    captured: dict = {}

    def _fake_create_account_app(**kwargs):
        captured.update(kwargs)
        return AccountDTO(
            id=str(uuid.uuid4()),
            email=kwargs["email"],
            provider=kwargs["provider"],
            display_name=kwargs.get("display_name"),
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

    monkeypatch.setattr("mail_core.api.accounts.create_account_app", _fake_create_account_app)
    client = TestClient(app, headers={"Authorization": f"Bearer {TEST_API_KEY}"})
    resp = client.post(
        "/api/accounts",
        json={
            "email": f"norm-api-{uuid.uuid4().hex[:8]}@gmail.com",
            "provider": "imap",
            "config": {"imap_host": "imap.gmail.com", "proxy_mode": "", "outbound_proxy": "   "},
            "credentials": {"password": "pw"},
        },
    )
    assert resp.status_code == 200, resp.text
    assert captured["config"] == {"imap_host": "imap.gmail.com"}


@pytest.mark.skipif(not os.environ.get("MAIL_CORE_DATABASE_URL"), reason="MAIL_CORE_DATABASE_URL not set")
def test_create_and_oauth_flows_normalize_blank_proxy_config_pg():
    import time

    from fastapi.testclient import TestClient

    from mail_core.accounts.oauth_flow import (
        consume_oauth_flow_for_create,
        consume_oauth_flow_for_reauthorize,
        session_binding_key,
    )
    from mail_core.api.app import app
    from mail_core.db.session import get_session_factory
    from mail_core.mail.storage.models import AuthCredential
    from mail_core.security.auth import AuthPrincipal, get_session_epoch
    from mail_core.security.credentials import get_credential_store, save_json_secret
    from tests.mail_core.conftest import TEST_API_KEY

    client = TestClient(app, headers={"Authorization": f"Bearer {TEST_API_KEY}"})
    Session = get_session_factory()
    store = get_credential_store()
    principal = AuthPrincipal(via="api_key", api_key_digest="t089-test-digest")
    skey = session_binding_key(principal)

    with Session() as seed_sess:
        if seed_sess.get(AuthCredential, "default") is None:
            seed_sess.add(AuthCredential(id="default", login_password_hash="x", session_epoch=1))
            seed_sess.commit()
    epoch = get_session_epoch()

    with Session() as session:
        acc_created = create_account(
            session,
            email=f"norm-svc-{uuid.uuid4().hex[:8]}@gmail.com",
            provider="imap",
            config={"imap_host": "imap.gmail.com", "proxy_mode": "", "outbound_proxy": "   "},
            credentials={"password": "pw"},
        )
        assert "proxy_mode" not in (acc_created.config or {})
        assert "outbound_proxy" not in (acc_created.config or {})

        create_fid = f"flow-create-{uuid.uuid4().hex}"
        create_email = f"norm-oauth-{uuid.uuid4().hex[:8]}@outlook.com"
        save_json_secret(
            store,
            f"oauth_flow:{create_fid}",
            {
                "status": "authorized",
                "consumed": False,
                "intent": "create",
                "session_key": skey,
                "session_epoch": epoch,
                "provider": "microsoft",
                "account_provider": "graph",
                "client_type": "public",
                "tenant": "consumers",
                "microsoft_user_id": "ms-uid-1",
                "expires_at": time.time() + 300,
                "verified_email": create_email,
                "staged_credentials": {"client_id": "cid", "refresh_token": "rtok"},
            },
            session=session,
        )
        _, create_cfg, _ = consume_oauth_flow_for_create(
            session,
            flow_id=create_fid,
            principal=principal,
            provider="graph",
            config={"proxy_mode": "", "outbound_proxy": "   "},
        )
        assert "proxy_mode" not in create_cfg
        assert "outbound_proxy" not in create_cfg

        acc_graph = create_account(
            session,
            email=f"norm-reauth-{uuid.uuid4().hex[:8]}@outlook.com",
            provider="graph",
            config={
                "provider_profile": "microsoft",
                "microsoft_user_id": "ms-uid-2",
                "outbound_proxy": "http://127.0.0.1:7890",
                "proxy_mode": "direct",
            },
            credentials={"client_id": "cid", "refresh_token": "rtok-old"},
        )
        reauth_fid = f"flow-reauth-{uuid.uuid4().hex}"
        save_json_secret(
            store,
            f"oauth_flow:{reauth_fid}",
            {
                "status": "authorized",
                "consumed": False,
                "intent": "reauthorize",
                "session_key": skey,
                "session_epoch": epoch,
                "account_id": str(acc_graph.id),
                "provider": "microsoft",
                "account_provider": "graph",
                "client_type": "public",
                "tenant": "consumers",
                "microsoft_user_id": "ms-uid-2",
                "expires_at": time.time() + 300,
                "verified_email": acc_graph.email,
                "staged_credentials": {"client_id": "cid", "refresh_token": "rtok-new"},
            },
            session=session,
        )
        reauth_cfg = consume_oauth_flow_for_reauthorize(
            session,
            account=acc_graph,
            flow_id=reauth_fid,
            principal=principal,
            config_patch={"proxy_mode": "", "outbound_proxy": "   "},
        )
        assert "proxy_mode" not in reauth_cfg
        assert "outbound_proxy" not in reauth_cfg
        assert "proxy_mode" not in (acc_graph.config or {})
        assert "outbound_proxy" not in (acc_graph.config or {})
        session.rollback()

    api_email = f"norm-pg-api-{uuid.uuid4().hex[:8]}@gmail.com"
    resp = client.post(
        "/api/accounts",
        json={
            "email": api_email,
            "provider": "imap",
            "config": {"imap_host": "imap.gmail.com", "proxy_mode": "", "outbound_proxy": "   "},
            "credentials": {"password": "pw"},
        },
    )
    assert resp.status_code == 200, resp.text
    with Session() as session:
        persisted = session.get(Account, uuid.UUID(resp.json()["id"]))
        assert persisted is not None
        assert "proxy_mode" not in (persisted.config or {})
        assert "outbound_proxy" not in (persisted.config or {})


def test_gateway_rejects_non_http_schemes_and_private_direct_targets(monkeypatch):
    dialed: list[tuple[str, int]] = []
    monkeypatch.setattr(
        "mail_core.net.dialer._default_connector",
        lambda address, _timeout: dialed.append(address),
    )
    monkeypatch.setattr(
        "mail_core.net.dialer.socket.getaddrinfo",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("DNS must not run")),
    )

    for url in ("file:///etc/hosts", "ftp://example.com/secret", "gopher://example.com/"):
        with pytest.raises(NetworkSecurityError, match="scheme"):
            urlopen_outbound(urllib.request.Request(url))

    for url in ("http://127.0.0.1:9/", "http://[::1]:9/", "http://2130706433/", "http://0x7f000001/"):
        with pytest.raises(NetworkSecurityError):
            urlopen_outbound(urllib.request.Request(url))

    with pytest.raises(NetworkSecurityError, match="userinfo"):
        urlopen_outbound(urllib.request.Request("https://user:pass@example.com/"))
    assert dialed == []


@pytest.mark.parametrize(
    "host",
    ["127.1", "2130706433", "0x7f000001", "017700000001", "127.0.0.1."],
)
def test_non_canonical_numeric_ipv4_rejected_for_direct_and_proxy(host: str):
    direct_resolved: list[str] = []
    with pytest.raises(NetworkSecurityError, match="non-canonical numeric IPv4"):
        dial_stream(
            host,
            443,
            security_policy=OutboundSecurityPolicy(allow_private_hosts=True),
            resolver=lambda *_a: direct_resolved.append("resolved") or [],
            bulkhead=None,
        )
    assert direct_resolved == []

    for scheme in ("http", "socks5", "socks5h"):
        with pytest.raises(NetworkSecurityError, match="non-canonical numeric IPv4"):
            dial_stream(
                host,
                443,
                proxy=parse_proxy_url(f"{scheme}://127.0.0.1:9"),
                security_policy=OutboundSecurityPolicy(allow_private_hosts=True),
                connector=lambda *_a: (_ for _ in ()).throw(AssertionError("must not dial")),
                bulkhead=None,
            )


def test_numeric_ipv4_literal_normalization():
    assert str(parse_numeric_ipv4_literal("127.1")) == "127.0.0.1"
    assert str(parse_numeric_ipv4_literal("2130706433")) == "127.0.0.1"
    assert str(parse_numeric_ipv4_literal("0x7f000001")) == "127.0.0.1"
    assert str(parse_numeric_ipv4_literal("017700000001")) == "127.0.0.1"
    assert str(parse_numeric_ipv4_literal("127.0.0.1")) == "127.0.0.1"
    assert parse_numeric_ipv4_literal("example.com") is None


@pytest.mark.parametrize("scheme", ["http", "https", "socks5h"])
def test_remote_resolution_proxy_fails_closed_when_local_validation_required(scheme: str):
    with pytest.raises(NetworkSecurityError, match="requires locally validated addresses"):
        dial_stream(
            "imap.example.test",
            993,
            proxy=parse_proxy_url(f"{scheme}://127.0.0.1:9"),
            security_policy=OutboundSecurityPolicy(require_local_address_validation=True),
            connector=lambda *_a: (_ for _ in ()).throw(AssertionError("must not dial")),
            bulkhead=None,
        )


def test_socks5_local_resolution_still_satisfies_local_validation_policy():
    dialed: list[tuple[tuple[str, int], float]] = []

    class _SocksSock:
        def __init__(self) -> None:
            self.buffer = b""
            self.sent = bytearray()

        def settimeout(self, _timeout):
            return None

        def sendall(self, payload: bytes):
            self.sent.extend(payload)

        def recv(self, size: int) -> bytes:
            if not self.buffer:
                if self.sent == b"\x05\x01\x00":
                    self.buffer = b"\x05\x00"
                elif len(self.sent) > 3 and self.sent.startswith(b"\x05\x01\x00"):
                    self.buffer = b"\x05\x00\x00\x01\x7f\x00\x00\x01\x00\x50"
                else:
                    raise AssertionError(f"unexpected socks state {self.sent!r}")
            chunk, self.buffer = self.buffer[:size], self.buffer[size:]
            return chunk

        def close(self):
            return None

    def connector(address: tuple[str, int], timeout: float):
        dialed.append((address, timeout))
        if address[0] == "127.0.0.1":
            return _SocksSock()
        raise AssertionError(f"unexpected dial {address}")

    sock = dial_stream(
        "imap.example.test",
        993,
        proxy=parse_proxy_url("socks5://127.0.0.1:9"),
        security_policy=OutboundSecurityPolicy(
            require_local_address_validation=True,
            allow_private_hosts=True,
        ),
        resolver=lambda *_a: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 993))],
        connector=connector,
        bulkhead=None,
    )
    assert isinstance(sock, _SocksSock)
    assert dialed[0][0] == ("127.0.0.1", 9)


def test_programmatic_outbound_config_drives_dial_budget(monkeypatch):
    from tests.mail_core.outbound_fixtures import SilentAcceptServer

    set_config(
        MailCoreConfig(
            outbound_connect_timeout_s=0.2,
            outbound_per_attempt_timeout_s=0.1,
            allow_private_hosts=True,
        )
    )
    with SilentAcceptServer() as server:
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            dial_stream("127.0.0.1", server.port, tls=True, io_timeout=60.0, bulkhead=None)
        assert time.monotonic() - started < 2.0


def test_programmatic_per_attempt_timeout_bounds_each_ip_attempt():
    set_config(
        MailCoreConfig(
            outbound_connect_timeout_s=5.0,
            outbound_per_attempt_timeout_s=0.75,
            allow_private_hosts=False,
        )
    )
    attempted: list[tuple[str, float]] = []

    def connector(address: tuple[str, int], timeout: float):
        attempted.append((address[0], timeout))
        raise OSError("refused")

    with pytest.raises(OSError):
        dial_stream(
            "imap.example.test",
            993,
            resolver=lambda *_a: [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 993)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 993)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("9.9.9.9", 993)),
            ],
            connector=connector,
            bulkhead=None,
        )
    assert attempted == [("8.8.8.8", 0.75), ("1.1.1.1", 0.75), ("9.9.9.9", 0.75)]


def test_net_modules_do_not_read_os_environ_directly():
    import mail_core.net.dialer as dialer
    import mail_core.net.http_client as http_client
    import mail_core.net.imap_client as imap_client
    import mail_core.net.policy as policy
    import mail_core.net.proxy as proxy
    import mail_core.net.tunnel as tunnel

    for module in (policy, proxy, dialer, http_client, imap_client, tunnel):
        source = inspect.getsource(module)
        assert "os.environ" not in source, module.__name__
        assert "import os\n" not in source, module.__name__


def test_proxy_precedence_and_no_proxy_from_programmatic_config():
    set_config(
        load_config(
            {
                "MAIL_CORE_OUTBOUND_PROXY": "http://core-proxy.test:7890",
                "HTTPS_PROXY": "http://https-proxy.test:7891",
                "HTTP_PROXY": "http://http-proxy.test:7892",
                "MAIL_CORE_NO_PROXY": "imap.no-proxy.test",
            }
        )
    )
    resolved = resolve_outbound_proxy("imap.example.test", 993)
    assert resolved is not None and resolved.host == "core-proxy.test"
    assert resolve_outbound_proxy("imap.no-proxy.test", 993) is None

    explicit = resolve_outbound_proxy(
        "imap.example.test",
        993,
        explicit_proxy="socks5h://account-proxy.test:1080",
    )
    assert explicit is not None and explicit.host == "account-proxy.test"
    assert (
        resolve_outbound_proxy(
            "imap.example.test",
            993,
            explicit_proxy="socks5h://account-proxy.test:1080",
            explicit_no_proxy="imap.example.test",
        )
        is None
    )
    assert (
        resolve_outbound_proxy(
            "imap.example.test",
            993,
            explicit_proxy="socks5h://account-proxy.test:1080",
            proxy_mode="direct",
        )
        is None
    )

    set_config(load_config({"HTTPS_PROXY": "http://https-proxy.test:7891", "HTTP_PROXY": "http://http-proxy.test:7892"}))
    https_resolved = resolve_outbound_proxy("imap.example.test", 993)
    assert https_resolved is not None and https_resolved.host == "https-proxy.test"
    http_resolved = resolve_outbound_proxy("plain.example.test", 80, protocol="http")
    assert http_resolved is not None and http_resolved.host == "http-proxy.test"


def test_proxy_allow_cidrs_config_feeds_policy():
    set_config(load_config({"MAIL_CORE_PROXY_ALLOW_CIDRS": "10.0.0.0/8,127.0.0.1/32"}))
    policy = OutboundSecurityPolicy.from_config()
    assert policy.validate_resolved_ips(["10.1.2.3"], host="internal.test") == ["10.1.2.3"]
    assert policy.validate_resolved_ips(["127.0.0.1"], host="internal.test") == ["127.0.0.1"]
    with pytest.raises(NetworkSecurityError, match="SSRF protection"):
        policy.validate_resolved_ips(["192.168.1.5"], host="internal.test")


def test_redirect_hops_are_revalidated_and_cross_origin_authorization_is_stripped(monkeypatch):
    real_getaddrinfo = socket.getaddrinfo
    public_ips = {
        "same.test": "93.184.216.40",
        "origin.test": "93.184.216.41",
        "target.test": "93.184.216.42",
    }

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if str(host) in public_ips:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (public_ips[str(host)], int(port)))]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr("mail_core.net.dialer.socket.getaddrinfo", fake_getaddrinfo)

    with LoopbackHttpsServer(None, None, redirect_map={"/same-start": "/same-final"}) as same_srv:
        with LoopbackHttpsServer(
            None,
            None,
            redirect_map={"/go": None},
        ) as redirect_srv:
            with LoopbackHttpsServer(None, None) as target_srv:
                routes = {
                    (public_ips["same.test"], same_srv.port): same_srv.port,
                    (public_ips["origin.test"], redirect_srv.port): redirect_srv.port,
                    (public_ips["target.test"], target_srv.port): target_srv.port,
                }

                def route_connector(address: tuple[str, int], timeout: float):
                    actual_port = routes.get(address)
                    if actual_port is None:
                        raise AssertionError(f"unexpected dial {address}")
                    return socket.create_connection(("127.0.0.1", actual_port), timeout=timeout)

                monkeypatch.setattr("mail_core.net.dialer._default_connector", route_connector)

                same_request = urllib.request.Request(
                    f"http://same.test:{same_srv.port}/same-start",
                    headers={"Authorization": "Bearer secret-token"},
                )
                with urlopen_outbound(same_request) as resp:
                    assert resp.status == 200
                assert same_srv.requests == ["/same-start", "/same-final"]
                assert same_srv.auth_headers == ["Bearer secret-token", "Bearer secret-token"]

                redirect_srv.redirect_map["/go"] = f"http://target.test:{target_srv.port}/final"
                cross_request = urllib.request.Request(
                    f"http://origin.test:{redirect_srv.port}/go",
                    headers={"Authorization": "Bearer secret-token"},
                )
                with urlopen_outbound(cross_request) as resp:
                    assert resp.status == 200
                assert target_srv.requests == ["/final"]
                assert target_srv.auth_headers == [None]


@pytest.mark.parametrize(
    "location, match",
    [
        ("file:///etc/passwd", "scheme"),
        ("http://127.0.0.1:9/secret", "private or loopback"),
        ("http://origin.test:99999/secret", "port"),
    ],
)
def test_redirect_to_illegal_target_does_not_reach_final_connection(
    location: str, match: str, monkeypatch: pytest.MonkeyPatch
):
    dialed: list[tuple[str, int]] = []
    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if str(host) == "origin.test":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.50", int(port)))]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr("mail_core.net.dialer.socket.getaddrinfo", fake_getaddrinfo)

    import http.server

    class _RedirectHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _RedirectHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        def connector(address: tuple[str, int], timeout: float):
            dialed.append(address)
            if address[0] == "93.184.216.50":
                return socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=timeout)
            return socket.create_connection(address, timeout=timeout)

        monkeypatch.setattr("mail_core.net.dialer._default_connector", connector)
        with pytest.raises(NetworkSecurityError, match=match):
            urlopen_outbound(
                urllib.request.Request(f"http://origin.test:{server.server_address[1]}/go"),
            )
        assert dialed == [("93.184.216.50", server.server_address[1])]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_https_to_http_redirect_downgrade_is_rejected(tmp_path, monkeypatch):
    cert, key = write_self_signed_cert(tmp_path, ["secure.test"], prefix="downgrade")
    ctx = client_ssl_context([cert])
    monkeypatch.setattr("mail_core.net.dialer.ssl.create_default_context", lambda: ctx)
    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if str(host) == "secure.test":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.60", int(port)))]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr("mail_core.net.dialer.socket.getaddrinfo", fake_getaddrinfo)

    with LoopbackHttpsServer(None, None) as target_srv:
        with LoopbackHttpsServer(
            cert,
            key,
            redirect_map={"/go": f"http://secure.test:{target_srv.port}/final"},
        ) as secure_srv:
            dialed: list[tuple[str, int]] = []

            def connector(address: tuple[str, int], timeout: float):
                dialed.append(address)
                if address == ("93.184.216.60", secure_srv.port):
                    return socket.create_connection(("127.0.0.1", secure_srv.port), timeout=timeout)
                return socket.create_connection(address, timeout=timeout)

            monkeypatch.setattr("mail_core.net.dialer._default_connector", connector)
            with pytest.raises(NetworkSecurityError, match="downgrade"):
                urlopen_outbound(
                    urllib.request.Request(f"https://secure.test:{secure_srv.port}/go"),
                    ssl_context=ctx,
                )
            assert target_srv.requests == []
            assert dialed == [("93.184.216.60", secure_srv.port)]


def test_all_http_call_sites_use_the_unified_gateway():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "src" / "mail_core"
    direct_calls: list[str] = []
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "urlopen(" in text and "urlopen_outbound(" not in text:
            direct_calls.append(str(path.relative_to(root)))
        for line in text.splitlines():
            if "urlopen(" in line and "urlopen_outbound(" not in line and not line.lstrip().startswith("#"):
                direct_calls.append(f"{path.relative_to(root)}: {line.strip()}")
    assert direct_calls == []

    for relative in (
        "providers/oauth.py",
        "translation/service.py",
        "security/remote_image_proxy.py",
    ):
        assert "urlopen_outbound" in (root / relative).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("env", "explicit_proxy", "explicit_no_proxy", "proxy_mode", "protocol", "expected"),
    [
        (
            {
                "MAIL_CORE_OUTBOUND_PROXY": "http://core.test:7890",
                "HTTPS_PROXY": "http://https.test:7891",
            },
            "socks5h://account.test:1080",
            None,
            None,
            "https",
            "account.test",
        ),
        (
            {
                "MAIL_CORE_OUTBOUND_PROXY": "http://core.test:7890",
                "HTTPS_PROXY": "http://https.test:7891",
            },
            None,
            None,
            None,
            "https",
            "core.test",
        ),
        (
            {
                "HTTPS_PROXY": "http://https.test:7891",
                "HTTP_PROXY": "http://http.test:7892",
            },
            None,
            None,
            None,
            "https",
            "https.test",
        ),
        (
            {
                "HTTPS_PROXY": "http://https.test:7891",
                "HTTP_PROXY": "http://http.test:7892",
            },
            None,
            None,
            None,
            "http",
            "http.test",
        ),
        (
            {"MAIL_CORE_NO_PROXY": "imap.example.test", "HTTPS_PROXY": "http://https.test:7891"},
            None,
            None,
            None,
            "https",
            None,
        ),
        (
            {"HTTPS_PROXY": "http://https.test:7891"},
            "socks5h://account.test:1080",
            "imap.example.test",
            None,
            "https",
            None,
        ),
        (
            {"HTTPS_PROXY": "http://https.test:7891"},
            "socks5h://account.test:1080",
            None,
            "direct",
            "https",
            None,
        ),
    ],
)
def test_proxy_precedence_matrix(
    env, explicit_proxy, explicit_no_proxy, proxy_mode, protocol, expected
):
    set_config(load_config(env))
    resolved = resolve_outbound_proxy(
        "imap.example.test",
        993,
        explicit_proxy=explicit_proxy,
        explicit_no_proxy=explicit_no_proxy,
        proxy_mode=proxy_mode,
        protocol=protocol,
    )
    assert (resolved.host if resolved is not None else None) == expected


def test_redirect_re_resolves_proxy_and_no_proxy_per_hop(monkeypatch):
    real_getaddrinfo = socket.getaddrinfo
    public_ips = {
        "origin.test": "93.184.216.70",
        "target.test": "93.184.216.71",
    }

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if str(host) in public_ips:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (public_ips[str(host)], int(port)))]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr("mail_core.net.dialer.socket.getaddrinfo", fake_getaddrinfo)

    with LoopbackHttpsServer(None, None) as target_srv:
        with LoopbackHttpsServer(
            None,
            None,
            redirect_map={"/go": f"http://target.test:{target_srv.port}/final"},
        ) as origin_srv:
            with LoopbackHttpConnectProxy("127.0.0.1", origin_srv.port) as proxy:
                def connector(address: tuple[str, int], timeout: float):
                    if address == ("93.184.216.71", target_srv.port):
                        return socket.create_connection(
                            ("127.0.0.1", target_srv.port), timeout=timeout
                        )
                    return socket.create_connection(address, timeout=timeout)

                monkeypatch.setattr("mail_core.net.dialer._default_connector", connector)
                with urlopen_outbound(
                    urllib.request.Request(f"http://origin.test:{origin_srv.port}/go"),
                    explicit_proxy=f"http://127.0.0.1:{proxy.port}",
                    explicit_no_proxy="target.test",
                ) as resp:
                    assert resp.status == 200
                assert proxy.requests == [f"origin.test:{origin_srv.port}"]
                assert target_srv.requests == ["/final"]
