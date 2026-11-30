"""Unified mandatory HTTP(S) outbound gateway over the shared dialer."""

from __future__ import annotations

import http.client
import socket
import ssl
import urllib.error
import urllib.request
from typing import Any, Callable, Mapping
from urllib.parse import urljoin, urlsplit

from mail_core.net.bulkhead import EndpointBulkhead, EndpointCircuitOpenError
from mail_core.net.dialer import DEFAULT_IO_TIMEOUT_S, dial_stream
from mail_core.net.policy import (
    NetworkSecurityError,
    OutboundSecurityPolicy,
    validate_http_url,
)
from mail_core.net.proxy import ProxyConfig, resolve_outbound_proxy, validate_proxy_mode

_RedirectValidator = Callable[[str], Any]


class _DialedHTTPConnection(http.client.HTTPConnection):
    default_port = http.client.HTTPConnection.default_port

    def __init__(
        self,
        host: str,
        port: int | None = None,
        timeout: float | None = DEFAULT_IO_TIMEOUT_S,
        *,
        proxy_options: Mapping[str, Any] | None = None,
        connect_timeout: float | None = None,
        per_attempt_timeout: float | None = None,
        security_policy: OutboundSecurityPolicy | None = None,
        bulkhead: EndpointBulkhead | None = ...,  # type: ignore[assignment]
        ssl_context: ssl.SSLContext | None = None,
        use_tls: bool | None = None,
    ) -> None:
        resolved_timeout = (
            DEFAULT_IO_TIMEOUT_S
            if timeout is socket._GLOBAL_DEFAULT_TIMEOUT
            else timeout
        )
        effective_tls = (
            type(self).default_port == http.client.HTTPSConnection.default_port
            if use_tls is None
            else bool(use_tls)
        )
        # HTTPConnection.__init__ derives self.port and HTTPConnection.putrequest()
        # Host-header omission from self.default_port, so align it before super().
        self.default_port = (
            http.client.HTTPSConnection.default_port
            if effective_tls
            else http.client.HTTPConnection.default_port
        )
        super().__init__(host, port=port, timeout=resolved_timeout)
        self._proxy_options = dict(proxy_options or {})
        self._connect_timeout = None if connect_timeout is None else float(connect_timeout)
        self._per_attempt_timeout = (
            None if per_attempt_timeout is None else float(per_attempt_timeout)
        )
        self._security_policy = security_policy
        self._bulkhead = bulkhead
        self._ssl_context = ssl_context
        self._use_tls = effective_tls

    def _resolve_proxy(self, target_port: int) -> ProxyConfig | None:
        return resolve_outbound_proxy(
            self.host,
            target_port,
            protocol="https" if self._use_tls else "http",
            **self._proxy_options,
        )

    def connect(self) -> None:
        target_port = int(self.port or self.default_port)
        proxy = self._resolve_proxy(target_port)
        self.sock = dial_stream(
            self.host,
            target_port,
            tls=self._use_tls,
            ssl_context=self._ssl_context,
            proxy=proxy,
            security_policy=self._security_policy,
            connect_timeout=self._connect_timeout,
            per_attempt_timeout=self._per_attempt_timeout,
            io_timeout=self.timeout,
            bulkhead=self._bulkhead,
        )


class _DialedHTTPSConnection(_DialedHTTPConnection):
    """TLS-enabled dialed connection matching stdlib HTTPSConnection.default_port (443)."""

    default_port = http.client.HTTPSConnection.default_port


class _DialedHTTPHandler(urllib.request.HTTPHandler):
    def __init__(self, *, opener_kwargs: dict[str, Any]) -> None:
        super().__init__()
        self._opener_kwargs = opener_kwargs

    def http_open(self, req: urllib.request.Request) -> Any:
        def _factory(host: str, **kwargs: Any) -> _DialedHTTPConnection:
            return _DialedHTTPConnection(
                host,
                timeout=kwargs.get("timeout", DEFAULT_IO_TIMEOUT_S),
                use_tls=False,
                **self._opener_kwargs,
            )

        return self.do_open(_factory, req)


class _DialedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(
        self,
        *,
        opener_kwargs: dict[str, Any],
        context: ssl.SSLContext | None = None,
    ) -> None:
        super().__init__(context=context)
        self._opener_kwargs = opener_kwargs
        self._ssl_context = context

    def https_open(self, req: urllib.request.Request) -> Any:
        def _factory(host: str, **kwargs: Any) -> _DialedHTTPSConnection:
            return _DialedHTTPSConnection(
                host,
                timeout=kwargs.get("timeout", DEFAULT_IO_TIMEOUT_S),
                ssl_context=self._ssl_context,
                **self._opener_kwargs,
            )

        return self.do_open(_factory, req)


def _origin(parts: Any) -> tuple[str, str, int]:
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port or (443 if scheme == "https" else 80)
    return scheme, host, int(port)


def _remove_header(req: urllib.request.Request, header: str) -> None:
    target = header.lower()
    for container in (req.headers, req.unredirected_hdrs):
        for key in [name for name in container if name.lower() == target]:
            del container[key]


class _SecurityRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every redirect hop and strip credentials on cross-origin moves."""

    def __init__(
        self,
        *,
        security_policy: OutboundSecurityPolicy,
        max_redirects: int,
        redirect_validator: _RedirectValidator | None = None,
    ) -> None:
        self.max_redirections = max(1, int(max_redirects))
        self.max_repeats = self.max_redirections
        self._security_policy = security_policy
        self._redirect_validator = redirect_validator

    def http_error_302(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
    ) -> Any:
        location = headers.get("Location") or headers.get("URI")
        if location:
            absolute = urljoin(req.full_url, location)
            new_parts = validate_http_url(absolute, policy=self._security_policy)
            if urlsplit(req.full_url).scheme.lower() == "https" and new_parts.scheme.lower() == "http":
                raise NetworkSecurityError("redirect from https to http downgrade is not allowed")
            if self._redirect_validator is not None:
                self._redirect_validator(absolute)
        return super().http_error_302(req, fp, code, msg, headers)

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        absolute = urljoin(req.full_url, newurl)
        old_parts = urlsplit(req.full_url)
        new_parts = validate_http_url(absolute, policy=self._security_policy)
        if old_parts.scheme.lower() == "https" and new_parts.scheme.lower() == "http":
            raise NetworkSecurityError("redirect from https to http downgrade is not allowed")
        if self._redirect_validator is not None:
            self._redirect_validator(absolute)
        redirected = super().redirect_request(req, fp, code, msg, headers, absolute)
        if redirected is not None and _origin(old_parts) != _origin(new_parts):
            _remove_header(redirected, "Authorization")
        return redirected


def urlopen_outbound(
    req: urllib.request.Request,
    *,
    timeout: float = DEFAULT_IO_TIMEOUT_S,
    connect_timeout: float | None = None,
    per_attempt_timeout: float | None = None,
    explicit_proxy: str | None = None,
    explicit_no_proxy: str | None = None,
    proxy_mode: str | None = None,
    security_policy: OutboundSecurityPolicy | None = None,
    bulkhead: EndpointBulkhead | None = ...,  # type: ignore[assignment]
    ssl_context: ssl.SSLContext | None = None,
    max_redirects: int = 10,
    redirect_validator: _RedirectValidator | None = None,
) -> Any:
    """Open an HTTP(S) request through the mandatory outbound policy gateway.

    Only http/https URLs are accepted. Every redirect hop is revalidated and
    proxied/direct dialing is re-resolved before the next connection. There is
    no stdlib ``urlopen`` fallback.
    """
    validate_proxy_mode(proxy_mode)
    policy = security_policy or OutboundSecurityPolicy.from_config()
    validate_http_url(req.full_url, policy=policy)
    if redirect_validator is not None:
        redirect_validator(req.full_url)

    proxy_options = {
        "explicit_proxy": explicit_proxy,
        "explicit_no_proxy": explicit_no_proxy,
        "proxy_mode": proxy_mode,
    }
    # Empty ProxyHandler disables urllib's implicit env/system proxy resolution so
    # all proxying / NO_PROXY suppression runs purely through dial_stream.
    opener_kwargs: dict[str, Any] = {
        "proxy_options": proxy_options,
        "connect_timeout": connect_timeout,
        "per_attempt_timeout": per_attempt_timeout,
        "security_policy": policy,
        "bulkhead": bulkhead,
    }
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _SecurityRedirectHandler(
            security_policy=policy,
            max_redirects=max_redirects,
            redirect_validator=redirect_validator,
        ),
        _DialedHTTPHandler(opener_kwargs=opener_kwargs),
        _DialedHTTPSHandler(opener_kwargs=opener_kwargs, context=ssl_context),
    )
    try:
        return opener.open(req, timeout=timeout)
    except EndpointCircuitOpenError:
        raise
    except NetworkSecurityError:
        raise
    except urllib.error.URLError:
        raise
    except OSError as exc:
        raise urllib.error.URLError(exc) from exc
