"""Security and transport layer for the zero-egress remote image proxy."""

from __future__ import annotations

import hashlib
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from html.parser import HTMLParser
from typing import Any, Callable, Iterator

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from mail_core.net.http_client import urlopen_outbound
from mail_core.net.policy import (
    NetworkSecurityError,
    OutboundSecurityPolicy,
    is_safe_ip as _net_is_safe_ip,
    validate_http_url,
)
from mail_core.security.auth import require_secret_key

_REMOTE_IMAGE_SALT = "kkmail/remote-image-proxy/v1"
REMOTE_IMAGE_TOKEN_MAX_AGE_SECONDS = 900
MAX_IMAGE_BYTES = 10 * 1024 * 1024
CONNECT_TIMEOUT_SECONDS = 5.0
TOTAL_CONNECT_TIMEOUT_SECONDS = 15.0
READ_TIMEOUT_SECONDS = 15.0
MAX_REDIRECTS = 3
MAX_URL_LENGTH = 2048
_STANDARD_SCHEME_PORTS: dict[str, int] = {"http": 80, "https": 443}
SUPPORTED_IMAGE_MIMES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
_CSS_URL_RE = re.compile(r"""url\(\s*['"]?([^'")]+)['"]?\s*\)""", re.IGNORECASE)
_BACKGROUND_TAGS = frozenset({"body", "table", "thead", "tbody", "tfoot", "tr", "td", "th"})


class SSRFSecurityError(NetworkSecurityError):
    """Raised when an address or URL violates SSRF safety rules."""


class RemoteImageSizeLimitError(ValueError):
    """Raised when a remote image exceeds the maximum allowed size (10 MiB)."""


class RemoteImageTimeoutError(TimeoutError):
    """Raised when connecting to or reading from upstream times out."""


class UnsupportedImageFormatError(ValueError):
    """Raised when a remote payload is not a verified safe image format."""


class RemoteImageFetchError(RuntimeError):
    """Raised when fetching a remote image encounters a transport or protocol error."""


def is_safe_ip(ip_obj: Any) -> bool:
    return _net_is_safe_ip(ip_obj, allow_cidrs=OutboundSecurityPolicy.from_config().allow_cidrs)


def validate_remote_url(raw_url: str) -> urllib.parse.SplitResult:
    if not raw_url or not isinstance(raw_url, str):
        raise SSRFSecurityError("URL is required")
    trimmed = raw_url.strip()
    if len(trimmed) > MAX_URL_LENGTH:
        raise SSRFSecurityError(f"URL exceeds max length of {MAX_URL_LENGTH}")
    try:
        parts = validate_http_url(trimmed, policy=OutboundSecurityPolicy.from_config())
    except NetworkSecurityError as exc:
        raise SSRFSecurityError(str(exc)) from exc
    expected_port = _STANDARD_SCHEME_PORTS[parts.scheme.lower()]
    if parts.port is not None and parts.port != expected_port:
        raise SSRFSecurityError(f"Non-standard {parts.scheme.upper()} port {parts.port} is not allowed")
    return parts


def detect_safe_image_mime(header: bytes) -> str | None:
    if len(header) < 12:
        return None
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"GIF87a") or header.startswith(b"GIF89a"):
        return "image/gif"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "image/webp"
    return None


def normalize_remote_image_url(raw: str | None) -> str | None:
    if not raw:
        return None
    url = raw.strip()
    if not url:
        return None
    if url.startswith("//"):
        url = "https:" + url
    low = url.lower()
    if not (low.startswith("http://") or low.startswith("https://")) or len(url) > MAX_URL_LENGTH:
        return None
    return url


class _RemoteImageURLParser(HTMLParser):
    def __init__(self, max_urls: int) -> None:
        super().__init__(convert_charrefs=True)
        self.max_urls = max_urls
        self.urls: list[str] = []
        self._seen: set[str] = set()
        self._done = False
        self._in_style = 0

    def _add(self, raw: str | None) -> None:
        if self._done:
            return
        url = normalize_remote_image_url(raw)
        if not url or url in self._seen:
            return
        self._seen.add(url)
        self.urls.append(url)
        if len(self.urls) >= self.max_urls:
            self._done = True

    def _add_css(self, css_text: str) -> None:
        for match in _CSS_URL_RE.finditer(css_text):
            self._add(match.group(1))
            if self._done:
                break

    def _add_srcset(self, srcset: str) -> None:
        for candidate in srcset.split(","):
            parts = candidate.strip().split()
            if parts:
                self._add(parts[0])
                if self._done:
                    break

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._done:
            return
        t = tag.lower()
        if t == "style":
            self._in_style += 1
        for name, value in attrs:
            if not value:
                continue
            attr = name.lower()
            if attr == "style":
                self._add_css(value)
            elif attr == "src" and t in ("img", "input"):
                self._add(value)
            elif attr == "srcset" and t in ("img", "source"):
                self._add_srcset(value)
            elif attr == "background" and t in _BACKGROUND_TAGS:
                self._add(value)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "style" and self._in_style > 0:
            self._in_style -= 1

    def handle_data(self, data: str) -> None:
        if not self._done and self._in_style > 0 and data:
            self._add_css(data)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag.lower() == "style" and self._in_style > 0:
            self._in_style -= 1


def extract_remote_image_urls(html: str | None, max_urls: int = 200) -> list[str]:
    if not html or not isinstance(html, str):
        return []
    parser = _RemoteImageURLParser(max_urls)
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return parser.urls
    return parser.urls


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(require_secret_key(), salt=_REMOTE_IMAGE_SALT, signer_kwargs={"digest_method": hashlib.sha256})


def sign_remote_image_proxy_token(message_id: str | uuid.UUID, target_url: str) -> str:
    return _serializer().dumps({"ver": 1, "purp": "remote-image", "msg_id": str(message_id), "url": target_url.strip()})


def verify_remote_image_proxy_token(
    message_id: str | uuid.UUID,
    target_url: str,
    token: str,
    max_age: int = REMOTE_IMAGE_TOKEN_MAX_AGE_SECONDS,
) -> bool:
    if not token or not token.strip():
        return False
    try:
        data: dict[str, Any] = _serializer().loads(token.strip(), max_age=max_age)
        return (
            data.get("ver") == 1
            and data.get("purp") == "remote-image"
            and data.get("msg_id") == str(message_id)
            and data.get("url") == target_url.strip()
        )
    except (BadSignature, SignatureExpired, Exception):
        return False


def build_remote_image_proxy_url(message_id: str | uuid.UUID, target_url: str) -> str:
    token = sign_remote_image_proxy_token(message_id, target_url)
    return f"/api/mail/messages/{message_id}/remote-images?url={urllib.parse.quote(target_url, safe='')}&token={token}"


def _map_gateway_error(exc: BaseException) -> BaseException:
    if isinstance(exc, NetworkSecurityError):
        return SSRFSecurityError(str(exc))
    if isinstance(exc, TimeoutError):
        return RemoteImageTimeoutError("Remote image request timed out")
    if isinstance(exc, urllib.error.HTTPError):
        return RemoteImageFetchError(f"Upstream HTTP error status={exc.code}")
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, NetworkSecurityError):
            return SSRFSecurityError(str(reason))
        if isinstance(reason, TimeoutError):
            return RemoteImageTimeoutError("Remote image request timed out")
        return RemoteImageFetchError("Upstream request failed")
    if isinstance(exc, OSError):
        return RemoteImageFetchError("Upstream request failed")
    return exc


def fetch_safe_remote_image(
    target_url: str,
    mock_opener: Callable[[str], tuple[str, Iterator[bytes]]] | None = None,
) -> tuple[str, Iterator[bytes]]:
    if mock_opener is not None:
        return mock_opener(target_url)

    validate_remote_url(target_url)
    request = urllib.request.Request(
        target_url,
        headers={
            "Accept": "image/png,image/jpeg,image/gif,image/webp,*/*;q=0.8",
            "User-Agent": "kkmail-image-proxy/1.0",
            "Connection": "close",
        },
        method="GET",
    )
    try:
        response = urlopen_outbound(
            request,
            timeout=READ_TIMEOUT_SECONDS,
            connect_timeout=TOTAL_CONNECT_TIMEOUT_SECONDS,
            per_attempt_timeout=CONNECT_TIMEOUT_SECONDS,
            proxy_mode="direct",
            security_policy=OutboundSecurityPolicy.from_config(),
            max_redirects=MAX_REDIRECTS,
            redirect_validator=validate_remote_url,
        )
    except Exception as exc:
        raise _map_gateway_error(exc) from exc

    try:
        first_chunk = response.read(16384)
    except (TimeoutError, OSError) as exc:
        response.close()
        raise _map_gateway_error(exc) from exc
    except Exception as exc:
        response.close()
        raise RemoteImageFetchError("Upstream response read failed") from exc

    if not first_chunk:
        response.close()
        raise UnsupportedImageFormatError("Empty response body")

    mime = detect_safe_image_mime(first_chunk)
    if not mime or mime not in SUPPORTED_IMAGE_MIMES:
        response.close()
        raise UnsupportedImageFormatError(f"Unsupported or dangerous image format (detected: {mime!r})")

    def _bounded_stream() -> Iterator[bytes]:
        total_bytes = len(first_chunk)
        if total_bytes > MAX_IMAGE_BYTES:
            response.close()
            raise RemoteImageSizeLimitError(f"Image exceeds limit of {MAX_IMAGE_BYTES} bytes")
        yield first_chunk
        try:
            while True:
                chunk = response.read(16384)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_IMAGE_BYTES:
                    raise RemoteImageSizeLimitError(f"Image exceeds limit of {MAX_IMAGE_BYTES} bytes")
                yield chunk
        except TimeoutError as exc:
            raise RemoteImageTimeoutError("Upstream response read timed out") from exc
        except RemoteImageSizeLimitError:
            raise
        except Exception as exc:
            raise RemoteImageFetchError("Upstream response read failed") from exc
        finally:
            response.close()

    return mime, _bounded_stream()
