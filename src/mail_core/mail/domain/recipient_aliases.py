"""Recipient alias normalization and anti-pollution extraction (pure functions)."""

from __future__ import annotations

import email.utils
from collections.abc import Iterable
from typing import Any

_GMAIL_FAMILY = frozenset({"gmail.com", "googlemail.com"})
_SKIP_ROLES = frozenset({"sent", "drafts"})


_FORBIDDEN_ADDR_CHARS = '<>()[]\\",:;'
_DOMAIN_RESERVED_CHARS = "/?#"


def _normalize_addr_token(raw: str) -> str:
    return raw.strip().strip("<>").strip().strip('"').strip("'").lower()


def _has_forbidden_addr_characters(addr: str) -> bool:
    if any(
        ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch == "\ufffd"
        for ch in addr
    ):
        return True
    return any(ch in addr for ch in _FORBIDDEN_ADDR_CHARS)


def _is_valid_local_part(local: str) -> bool:
    if not local:
        return False
    return not (
        local.startswith(".") or local.endswith(".") or ".." in local
    )


def _is_valid_domain_part(domain: str) -> bool:
    if not domain or "." not in domain:
        return False
    if any(ch in domain for ch in _DOMAIN_RESERVED_CHARS):
        return False
    return not (
        domain.startswith(".") or domain.endswith(".") or ".." in domain
    )


def _clean_addr_spec(raw: str) -> str | None:
    addr = _normalize_addr_token(raw)
    if not addr or len(addr) > 320 or addr.count("@") != 1:
        return None
    if _has_forbidden_addr_characters(addr):
        return None
    local, domain = addr.split("@", 1)
    if not _is_valid_local_part(local) or not _is_valid_domain_part(domain):
        return None
    return addr


def normalize_addr_spec(value: Any) -> str | None:
    """Normalize one address (str, display-name form, or dict) to lowercase addr-spec."""
    if isinstance(value, dict):
        value = value.get("address")
    if not isinstance(value, str) or not value.strip():
        return None
    candidates = [addr for _, addr in email.utils.getaddresses([value]) if addr]
    for cand in candidates:
        cleaned = _clean_addr_spec(cand)
        if cleaned is not None:
            return cleaned
    return _clean_addr_spec(value)


def parse_address_list(values: Iterable[Any] | None) -> list[str]:
    """Flatten header-style values/dicts into normalized deduped addr-specs."""
    out: list[str] = []
    seen: set[str] = set()
    for value in values or ():
        if isinstance(value, dict):
            items = [value]
        elif isinstance(value, str):
            items = [a for _, a in email.utils.getaddresses([value]) if a] or [value]
        else:
            continue
        for item in items:
            cleaned = normalize_addr_spec(item)
            if cleaned is not None and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
    return out


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[1] if "@" in addr else ""


def _local_base(addr: str) -> str:
    local = addr.split("@", 1)[0]
    return local.split("+", 1)[0]


def _is_mass_mail_variant(addr: str, primary: str) -> bool:
    if _domain(primary) in _GMAIL_FAMILY:
        # Gmail-family mutual delivery: only dot/+tag equivalences of the
        # primary local part count; the shared gmail.com domain alone is noise.
        return _domain(addr) in _GMAIL_FAMILY and _local_base(addr).replace(
            ".", ""
        ) == _local_base(primary).replace(".", "")
    # Custom/catch-all domains: same-domain recipients are the owner's aliases.
    return _domain(addr) == _domain(primary)


def extract_message_aliases(
    *,
    primary_email: str | None,
    from_address: str | None,
    to_addresses: Iterable[Any] | None,
    cc_addresses: Iterable[Any] | None,
    delivered_to_addresses: Iterable[Any] | None,
    folder_role: str | None,
) -> list[str]:
    """Unified extraction for baseline and delta paths.

    Envelope headers win; a small To set supplements them (single-send via a
    forwarder). Without envelope, self-sent mail and mass-mail noise are
    filtered. Sent/drafts folders never contribute.
    """
    if (folder_role or "").lower() in _SKIP_ROLES:
        return []
    primary = normalize_addr_spec(primary_email) if primary_email else None

    def _without_primary(items: list[str]) -> list[str]:
        return [a for a in items if a != primary]

    delivered = _without_primary(parse_address_list(delivered_to_addresses))
    to_list = parse_address_list(to_addresses)
    cc_list = parse_address_list(cc_addresses)
    recipient_count = len(to_list) + len(cc_list)
    if delivered:
        out = list(delivered)
        if recipient_count <= 3:
            for addr in _without_primary(to_list):
                if addr not in out:
                    out.append(addr)
        return out
    if primary is not None and normalize_addr_spec(from_address) == primary:
        return []
    everyone = _without_primary(to_list + cc_list)
    if recipient_count <= 3:
        return list(dict.fromkeys(everyone))
    if primary is None:
        return []
    return [a for a in dict.fromkeys(everyone) if _is_mass_mail_variant(a, primary)]


def _collect_profile_direct_addresses(profile: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for field in ("mail", "userPrincipalName"):
        cleaned = normalize_addr_spec(profile.get(field))
        if cleaned is not None:
            found.add(cleaned)
    for entry in profile.get("otherMails") or ():
        cleaned = normalize_addr_spec(entry)
        if cleaned is not None:
            found.add(cleaned)
    return found


def _collect_smtp_proxy_addresses(profile: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for entry in profile.get("proxyAddresses") or ():
        if not isinstance(entry, str) or ":" not in entry:
            continue
        scheme, _, rest = entry.partition(":")
        if scheme.strip().lower() != "smtp":
            continue
        cleaned = normalize_addr_spec(rest)
        if cleaned is not None:
            found.add(cleaned)
    return found


def extract_provider_aliases(profile: Any, primary_email: str | None) -> list[str]:
    """Extract static aliases from a Graph /me profile; missing fields degrade to []."""
    if not isinstance(profile, dict):
        return []
    found = _collect_profile_direct_addresses(profile)
    found.update(_collect_smtp_proxy_addresses(profile))
    primary = normalize_addr_spec(primary_email) if primary_email else None
    if primary is not None:
        found.discard(primary)
    return sorted(found)
