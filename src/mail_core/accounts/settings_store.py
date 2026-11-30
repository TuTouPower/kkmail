"""Non-secret app settings. Passwords/tokens must never be stored or returned here."""

from __future__ import annotations

import math
import zoneinfo
from sqlalchemy import select
from sqlalchemy.orm import Session

from mail_core.mail.storage.models import AppSetting
from mail_core.net.policy import (
    NetworkSecurityError,
    OutboundSecurityPolicy,
    validate_http_url,
)
from mail_core.translation_contract import (
    MAX_TRANSLATION_MAX_CHARS,
    MAX_TRANSLATION_TIMEOUT_S,
    MIN_TRANSLATION_MAX_CHARS,
    MIN_TRANSLATION_TIMEOUT_S,
    parse_translation_max_chars,
    parse_translation_timeout_s,
)

# Keys the SPA may read/write. Unknown or secret keys are rejected on write (raise ValueError);
# omitted on read.
PUBLIC_SETTING_KEYS = frozenset(
    {
        "app_timezone",
        "mail_fetch_timeout_seconds",
        "translation_enabled",
        "translation_endpoint",
        "translation_model",
        "translation_credential_ref",
        "translation_max_chars",
        "translation_timeout_s",
    }
)
MAX_FETCH_TIMEOUT_SECONDS = 600.0

# Never return these even if somehow present in the table.
SECRET_SETTING_PREFIXES = (
    "password",
    "secret",
    "token",
    "api_key",
    "client_secret",
    "refresh",
    "login_password",
)


def _is_secret_key(key: str) -> bool:
    k = key.lower()
    return any(p in k for p in SECRET_SETTING_PREFIXES)


def get_public_settings(session: Session) -> dict[str, str]:
    rows = session.scalars(select(AppSetting)).all()
    out: dict[str, str] = {}
    for row in rows:
        if _is_secret_key(row.key):
            continue
        if row.key in PUBLIC_SETTING_KEYS:
            out[row.key] = row.value
    return out


def get_app_setting(session: Session, key: str, default: str | None = None) -> str | None:
    """Retrieve a single non-secret setting value by key."""
    row = session.get(AppSetting, key)
    if row is None or _is_secret_key(row.key):
        return default
    return row.value


def _parse_fetch_timeout_seconds(value: str | None) -> float | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(seconds) or seconds <= 0 or seconds > MAX_FETCH_TIMEOUT_SECONDS:
        return None
    return seconds


def get_fetch_timeout_seconds(session: Session, default: float = 30.0) -> float:
    """Effective mail fetch timeout in seconds for provider connections."""
    seconds = _parse_fetch_timeout_seconds(get_app_setting(session, "mail_fetch_timeout_seconds"))
    return seconds if seconds is not None else default


TRANSLATION_SETTING_KEYS = frozenset(
    {
        "translation_enabled",
        "translation_endpoint",
        "translation_model",
        "translation_credential_ref",
        "translation_max_chars",
        "translation_timeout_s",
    }
)


def get_translation_settings(session: Session) -> dict[str, str]:
    """Effective translation overrides stored in the app_settings table."""
    return {key: value for key, value in get_public_settings(session).items() if key in TRANSLATION_SETTING_KEYS}


def update_public_settings(session: Session, patch: dict[str, str]) -> dict[str, str]:
    """Apply a patch of public settings. Unknown or secret keys raise ValueError."""
    rejected = sorted(k for k in patch if k not in PUBLIC_SETTING_KEYS or _is_secret_key(k))
    if rejected:
        raise ValueError(f"unsupported setting keys: {', '.join(rejected)}")

    if "mail_fetch_timeout_seconds" in patch:
        if _parse_fetch_timeout_seconds(patch["mail_fetch_timeout_seconds"]) is None:
            raise ValueError(
                "mail_fetch_timeout_seconds must be a positive number, finite, and no greater than 600 seconds"
            )

    if "app_timezone" in patch:
        tz_name = str(patch["app_timezone"]).strip()
        if tz_name:
            try:
                zoneinfo.ZoneInfo(tz_name)
            except Exception:
                raise ValueError(f"invalid IANA timezone: {tz_name}")

    if "translation_enabled" in patch and patch["translation_enabled"] not in {"0", "1"}:
        raise ValueError("translation_enabled must be '0' or '1'")

    if "translation_endpoint" in patch:
        endpoint = str(patch["translation_endpoint"]).strip()
        if endpoint:
            policy = OutboundSecurityPolicy.from_config()
            try:
                validate_http_url(endpoint, policy=policy)
            except NetworkSecurityError as exc:
                raise ValueError(f"invalid translation_endpoint: {exc}") from exc
        patch = {**patch, "translation_endpoint": endpoint}

    if "translation_max_chars" in patch:
        chars = parse_translation_max_chars(patch["translation_max_chars"])
        if chars is None:
            raise ValueError(
                f"translation_max_chars must be an integer between {MIN_TRANSLATION_MAX_CHARS} "
                f"and {MAX_TRANSLATION_MAX_CHARS}"
            )

    if "translation_timeout_s" in patch:
        seconds = parse_translation_timeout_s(patch["translation_timeout_s"])
        if seconds is None:
            raise ValueError(
                "translation_timeout_s must be finite and between "
                f"{MIN_TRANSLATION_TIMEOUT_S:g} and {MAX_TRANSLATION_TIMEOUT_S:g} seconds"
            )

    for key, value in patch.items():
        row = session.get(AppSetting, key)
        if row is None:
            row = AppSetting(key=key, value=str(value))
            session.add(row)
        else:
            row.value = str(value)
    session.flush()
    return get_public_settings(session)
