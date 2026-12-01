"""Unified outbound network security policy and SSRF primitives."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import TYPE_CHECKING, Sequence
from urllib.parse import SplitResult, urlsplit

if TYPE_CHECKING:
    from mail_core.config import MailCoreConfig

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


class NetworkSecurityError(ValueError):
    """Raised when an outbound target or resolved peer violates SSRF policy."""


# Extra reserved or special-purpose networks explicitly blocked for SSRF defense
# alongside CPython's ``is_global`` and semantic address-property checks.
_EXTRA_BLOCKED_NETWORKS: tuple[IPNetwork, ...] = (
    ipaddress.ip_network("100.64.0.0/10"),      # CGNAT
    ipaddress.ip_network("198.18.0.0/15"),      # Benchmark tests
    ipaddress.ip_network("192.0.0.0/24"),       # IETF Protocol Assignments
    ipaddress.ip_network("192.0.2.0/24"),       # TEST-NET-1
    ipaddress.ip_network("198.51.100.0/24"),    # TEST-NET-2
    ipaddress.ip_network("203.0.113.0/24"),     # TEST-NET-3
    ipaddress.ip_network("169.254.169.254/32"), # Cloud metadata IP
)


def _config() -> MailCoreConfig:
    from mail_core.config import get_config

    return get_config()


def private_hosts_allowed() -> bool:
    """Return True when local/private targets are explicitly permitted."""
    return bool(_config().allow_private_hosts)


def parse_allowed_cidrs(raw: str | None) -> tuple[IPNetwork, ...]:
    """Parse comma-separated CIDR allowlist entries, skipping blanks/invalid items."""
    text = (raw or "").strip()
    if not text:
        return ()
    cidrs: list[IPNetwork] = []
    for item in text.split(","):
        candidate = item.strip()
        if not candidate:
            continue
        try:
            cidrs.append(ipaddress.ip_network(candidate, strict=False))
        except ValueError:
            pass
    return tuple(cidrs)


def allowed_cidrs_from_config() -> tuple[IPNetwork, ...]:
    """Load operator-approved CIDR exceptions from configuration."""
    return parse_allowed_cidrs(_config().proxy_allow_cidrs)


def _unwrap_ip_and_check_cidrs(
    address: str | IPAddress,
    allow_cidrs: Sequence[IPNetwork],
) -> tuple[IPAddress, bool]:
    ip_obj = ipaddress.ip_address(address) if isinstance(address, str) else address
    if any(ip_obj.version == cidr.version and ip_obj in cidr for cidr in allow_cidrs):
        return ip_obj, True
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped:
        mapped = ip_obj.ipv4_mapped
        if any(mapped.version == cidr.version and mapped in cidr for cidr in allow_cidrs):
            return mapped, True
        return mapped, False
    return ip_obj, False


def is_restricted_ip(
    address: str | IPAddress,
    *,
    allow_cidrs: Sequence[IPNetwork] = (),
) -> bool:
    """Return True when ``address`` is non-public/loopback/reserved and not allowlisted."""
    ip_obj, allowlisted = _unwrap_ip_and_check_cidrs(address, allow_cidrs)
    if allowlisted:
        return False

    # CPython keeps some special blocks (e.g., multicast / deprecated IPv6
    # site-local fec0::/10) with ``is_global == True``, so combine checks.
    is_special = (
        not ip_obj.is_global
        or ip_obj.is_multicast
        or getattr(ip_obj, "is_site_local", False)
        or ip_obj.is_loopback
        or ip_obj.is_private
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )
    if is_special:
        return True
    return any(ip_obj.version == net.version and ip_obj in net for net in _EXTRA_BLOCKED_NETWORKS)


def is_safe_ip(
    address: str | IPAddress,
    *,
    allow_cidrs: Sequence[IPNetwork] = (),
) -> bool:
    """Return True when ``address`` is safe to connect directly."""
    return not is_restricted_ip(address, allow_cidrs=allow_cidrs)


def is_loopback_host(host: str) -> bool:
    """Return True for ``localhost`` or loopback IP literals."""
    normalized = host.strip().lower().strip("[]").rstrip(".")
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def is_syntactic_private_host(
    host: str,
    *,
    allow_cidrs: Sequence[IPNetwork] = (),
) -> bool:
    """Syntactic private/local check for host strings without performing DNS."""
    normalized = host.strip().lower().strip("[]").rstrip(".")
    if not normalized:
        return True
    if (
        normalized in ("localhost", "localhost.localdomain")
        or normalized.endswith(".local")
        or normalized.endswith(".localhost")
    ):
        return True
    try:
        return is_restricted_ip(normalized, allow_cidrs=allow_cidrs)
    except ValueError:
        return False


def _parse_ipv4_number(part: str) -> int | None:
    lowered = part.lower()
    if lowered.startswith("0x"):
        digits, base = lowered[2:], 16
    elif len(part) > 1 and part.startswith("0"):
        digits, base = part[1:], 8
    else:
        digits, base = part, 10
    if not digits:
        return 0
    try:
        value = int(digits, base)
    except ValueError:
        return None
    return value if value >= 0 else None


def parse_numeric_ipv4_literal(host: str) -> ipaddress.IPv4Address | None:
    """Parse inet_aton-style numeric IPv4 notation into one canonical address.

    System resolvers accept decimal/hex/octal integers and 1-4 dotted parts
    (``2130706433``, ``0x7f000001``, ``017700000001``, ``127.1``). Both direct
    dialing and proxy target validation must reason about the canonical address
    instead of trusting the raw spelling.
    """
    cleaned = host.strip().strip("[]").rstrip(".")
    if not cleaned:
        return None
    parts = cleaned.split(".")
    if len(parts) > 4:
        return None
    numbers = [_parse_ipv4_number(part) for part in parts]
    if any(number is None for number in numbers):
        return None
    values = [number for number in numbers if number is not None]
    if len(values) == 1:
        value = values[0]
        if value > 0xFFFFFFFF:
            return None
        return ipaddress.IPv4Address(value)
    if any(number > 255 for number in values[:-1]):
        return None
    last_limit = 256 ** (5 - len(values))
    if values[-1] >= last_limit:
        return None
    value = 0
    for number in values[:-1]:
        value = (value << 8) | number
    value = (value << (8 * (5 - len(values)))) | values[-1]
    if value > 0xFFFFFFFF:
        return None
    return ipaddress.IPv4Address(value)


def reject_non_canonical_numeric_ipv4(host: str) -> None:
    """Reject host spellings that only resolve because of legacy IPv4 notation."""
    cleaned = host.strip().strip("[]")
    parsed = parse_numeric_ipv4_literal(cleaned)
    if parsed is not None and cleaned != str(parsed):
        raise NetworkSecurityError(
            f"non-canonical numeric IPv4 literal {host!r} is not allowed; use {parsed}"
        )


def validate_hostname_syntax(host: str) -> str:
    """Validate host has no whitespace, control characters, or path delimiters."""
    if not isinstance(host, str):
        raise NetworkSecurityError("target host must be a string")
    cleaned = host.strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1].strip()
    if not cleaned:
        raise NetworkSecurityError("target host is empty")
    if any(ch.isspace() or ord(ch) < 32 or ch in ("/", "\\", "@") for ch in cleaned):
        raise NetworkSecurityError(f"target host contains invalid characters: {host!r}")
    reject_non_canonical_numeric_ipv4(cleaned)
    return cleaned


def _parse_url_parts(url: str) -> SplitResult:
    """Validate URL is a non-empty string and split it into components."""
    if not isinstance(url, str):
        raise NetworkSecurityError("URL must be a string")
    trimmed = url.strip()
    if not trimmed:
        raise NetworkSecurityError("URL is empty")
    try:
        return urlsplit(trimmed)
    except ValueError as exc:
        raise NetworkSecurityError(f"invalid URL: {exc}") from exc


def _validate_url_scheme_and_auth(parts: SplitResult) -> None:
    """Ensure the URL uses http/https and carries no userinfo credentials."""
    if parts.scheme.lower() not in ("http", "https"):
        raise NetworkSecurityError(
            f"Unsupported URL scheme {parts.scheme!r}; only http and https are allowed"
        )
    if parts.username is not None or parts.password is not None:
        raise NetworkSecurityError("URL userinfo credentials are not allowed")


def _validate_url_host_and_port(parts: SplitResult) -> str:
    """Validate URL host syntax and optional TCP port range, returning cleaned host."""
    host = parts.hostname or ""
    if not host:
        raise NetworkSecurityError("URL host is missing")
    try:
        port = parts.port
    except ValueError as exc:
        raise NetworkSecurityError(f"invalid URL port: {exc}") from exc
    if port is not None and not 1 <= port <= 65535:
        raise NetworkSecurityError(f"URL port out of range: {port}")
    return validate_hostname_syntax(host)


def _enforce_public_host_syntax(
    host: str,
    cleaned: str,
    *,
    policy: OutboundSecurityPolicy | None,
    reject_private_syntax: bool,
) -> None:
    """Reject syntactically private/loopback targets when required by policy."""
    if not reject_private_syntax:
        return
    active_policy = policy or OutboundSecurityPolicy.from_config()
    if active_policy.allow_private_hosts:
        return
    if is_syntactic_private_host(cleaned, allow_cidrs=active_policy.allow_cidrs):
        raise NetworkSecurityError(
            f"target host {host!r} is a private or loopback address (SSRF protection)"
        )


def validate_http_url(
    url: str,
    *,
    policy: OutboundSecurityPolicy | None = None,
    reject_private_syntax: bool = True,
) -> SplitResult:
    """Statically validate an absolute HTTP(S) URL without DNS resolution.

    Rejects non-HTTP schemes, userinfo, missing/invalid hosts, illegal ports and
    (by default) syntactically private/loopback targets. Address-level policy is
    enforced again at dial time; this function never opens a socket.
    """
    parts = _parse_url_parts(url)
    _validate_url_scheme_and_auth(parts)
    cleaned = _validate_url_host_and_port(parts)
    _enforce_public_host_syntax(
        parts.hostname or "",
        cleaned,
        policy=policy,
        reject_private_syntax=reject_private_syntax,
    )
    return parts


@dataclass(frozen=True, slots=True)
class OutboundSecurityPolicy:
    """Immutable outbound target validation policy shared by direct & proxy paths."""

    allow_private_hosts: bool = False
    allow_cidrs: tuple[IPNetwork, ...] = ()
    require_local_address_validation: bool = False

    @classmethod
    def from_config(
        cls,
        config: MailCoreConfig | None = None,
        *,
        require_local_address_validation: bool = False,
    ) -> OutboundSecurityPolicy:
        active = config or _config()
        return cls(
            allow_private_hosts=bool(active.allow_private_hosts),
            allow_cidrs=parse_allowed_cidrs(active.proxy_allow_cidrs),
            require_local_address_validation=require_local_address_validation,
        )

    def validate_resolved_ips(self, ips: Sequence[str], *, host: str) -> list[str]:
        """Validate every resolved IP before dialing any socket (prevents mixed-DNS SSRF)."""
        if not ips:
            raise NetworkSecurityError(f"no IP addresses resolved for host {host!r}")
        deduped: list[str] = []
        seen: set[str] = set()
        for ip_str in ips:
            try:
                ip_obj = ipaddress.ip_address(ip_str)
            except ValueError as exc:
                raise NetworkSecurityError(f"invalid resolved IP {ip_str!r} for host {host!r}") from exc
            if not self.allow_private_hosts and is_restricted_ip(ip_obj, allow_cidrs=self.allow_cidrs):
                raise NetworkSecurityError(
                    f"target host {host!r} resolved to private or loopback address: {ip_str} (SSRF protection)"
                )
            if ip_str not in seen:
                seen.add(ip_str)
                deduped.append(ip_str)
        return deduped

    def validate_target_for_proxy(self, host: str) -> str:
        """Validate target hostname for proxy CONNECT/SOCKS5h without local DNS lookup.

        Trusted private/loopback *proxy* endpoints remain allowed; only private/loopback
        *target* hosts are blocked unless ``allow_private_hosts`` is enabled.
        """
        cleaned = validate_hostname_syntax(host)
        if not self.allow_private_hosts and is_syntactic_private_host(
            cleaned, allow_cidrs=self.allow_cidrs
        ):
            raise NetworkSecurityError(
                f"proxy target host {host!r} is a private or loopback address (SSRF protection)"
            )
        return cleaned
