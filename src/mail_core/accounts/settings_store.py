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
from mail_core.security.credentials import (
    CredentialStore,
    _may_accept_keyword,
    get_credential_store,
)
from mail_core.translation_contract import (
    MAX_TRANSLATION_MAX_CHARS,
    MAX_TRANSLATION_TIMEOUT_S,
    MIN_TRANSLATION_MAX_CHARS,
    MIN_TRANSLATION_TIMEOUT_S,
    PRIVATE_TRANSLATION_ENDPOINT_WRITE_MESSAGE,
    TRANSLATION_API_KEY_CREDENTIAL_REF,
    normalize_translation_endpoint,
    parse_translation_max_chars,
    parse_translation_provider,
    parse_translation_timeout_s,
)

PUBLIC_SETTING_KEYS = frozenset(
    {
        "app_timezone",
        "mail_fetch_timeout_seconds",
        "translation_enabled",
        "translation_engine",
        "translation_provider",
        "translation_allow_private_hosts",
        "translation_endpoint",
        "translation_model",
        "translation_max_chars",
        "translation_timeout_s",
    }
)
TRANSLATION_ENGINE_VALUES = frozenset({"auto", "browser", "server"})
MAX_FETCH_TIMEOUT_SECONDS = 600.0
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
    return any((p in k for p in SECRET_SETTING_PREFIXES))


def get_public_settings(session: Session) -> dict[str, str]:
    rows = session.scalars(select(AppSetting)).all()
    out: dict[str, str] = {}
    for row in rows:
        if _is_secret_key(row.key):
            continue
        if row.key in PUBLIC_SETTING_KEYS:
            out[row.key] = row.value
    out.setdefault("translation_engine", "auto")
    out.setdefault("translation_provider", "openai")
    return out


def get_app_setting(
    session: Session, key: str, default: str | None = None
) -> str | None:
    row = session.get(AppSetting, key)
    if row is None or _is_secret_key(row.key):
        return default
    return row.value


def _parse_fetch_timeout_seconds(value: str | None) -> float | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if (
        not math.isfinite(seconds)
        or seconds <= 0
        or seconds > MAX_FETCH_TIMEOUT_SECONDS
    ):
        return None
    return seconds


def get_fetch_timeout_seconds(session: Session, default: float = 30.0) -> float:
    seconds = _parse_fetch_timeout_seconds(
        get_app_setting(session, "mail_fetch_timeout_seconds")
    )
    return seconds if seconds is not None else default


TRANSLATION_SETTING_KEYS = frozenset(
    {
        "translation_enabled",
        "translation_provider",
        "translation_allow_private_hosts",
        "translation_endpoint",
        "translation_model",
        "translation_max_chars",
        "translation_timeout_s",
    }
)


def get_translation_settings(session: Session) -> dict[str, str]:
    return {
        key: value
        for key, value in get_public_settings(session).items()
        if key in TRANSLATION_SETTING_KEYS
    }


def update_public_settings(session: Session, patch: dict[str, str]) -> dict[str, str]:
    rejected = sorted(
        (k for k in patch if k not in PUBLIC_SETTING_KEYS or _is_secret_key(k))
    )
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
    if "translation_enabled" in patch and patch["translation_enabled"] not in {
        "0",
        "1",
    }:
        raise ValueError("translation_enabled must be '0' or '1'")
    if (
        "translation_engine" in patch
        and patch["translation_engine"] not in TRANSLATION_ENGINE_VALUES
    ):
        raise ValueError("translation_engine must be 'auto', 'browser', or 'server'")
    if (
        "translation_provider" in patch
        and parse_translation_provider(patch["translation_provider"]) is None
    ):
        raise ValueError("translation_provider must be 'openai' or 'google'")
    if "translation_allow_private_hosts" in patch and patch[
        "translation_allow_private_hosts"
    ] not in {"0", "1"}:
        raise ValueError("translation_allow_private_hosts must be '0' or '1'")
    if "translation_endpoint" in patch:
        raw_endpoint = str(patch["translation_endpoint"]).strip()
        if raw_endpoint:
            try:
                normalized = normalize_translation_endpoint(raw_endpoint)
            except NetworkSecurityError as exc:
                raise ValueError(f"翻译服务端点地址无效：{exc}") from exc
            except ValueError as exc:
                raise ValueError(str(exc)) from exc
            if "translation_allow_private_hosts" in patch:
                allow_private = patch["translation_allow_private_hosts"] == "1"
            else:
                stored_allow = get_app_setting(
                    session, "translation_allow_private_hosts"
                )
                from mail_core.config import get_config

                allow_private = (
                    (stored_allow == "1")
                    if stored_allow is not None
                    else bool(get_config().translation_allow_private_hosts)
                )
            base_policy = OutboundSecurityPolicy.from_config()
            policy = OutboundSecurityPolicy(
                allow_private_hosts=bool(
                    base_policy.allow_private_hosts or allow_private
                ),
                allow_cidrs=base_policy.allow_cidrs,
            )
            try:
                validate_http_url(normalized, policy=policy)
            except NetworkSecurityError as exc:
                raise ValueError(PRIVATE_TRANSLATION_ENDPOINT_WRITE_MESSAGE) from exc
            patch = {**patch, "translation_endpoint": normalized}
        else:
            patch = {**patch, "translation_endpoint": ""}
    if "translation_max_chars" in patch:
        chars = parse_translation_max_chars(patch["translation_max_chars"])
        if chars is None:
            raise ValueError(
                f"translation_max_chars must be an integer between {MIN_TRANSLATION_MAX_CHARS} and {MAX_TRANSLATION_MAX_CHARS}"
            )
    if "translation_timeout_s" in patch:
        seconds = parse_translation_timeout_s(patch["translation_timeout_s"])
        if seconds is None:
            raise ValueError(
                f"translation_timeout_s must be finite and between {MIN_TRANSLATION_TIMEOUT_S:g} and {MAX_TRANSLATION_TIMEOUT_S:g} seconds"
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


def is_translation_api_key_configured(
    session: Session, *, credential_store: CredentialStore | None = None
) -> bool:
    store = credential_store or get_credential_store()
    try:
        secret = (
            store.get_secret(TRANSLATION_API_KEY_CREDENTIAL_REF, session=session)
            if _may_accept_keyword(store.get_secret, "session")
            else store.get_secret(TRANSLATION_API_KEY_CREDENTIAL_REF)
        )
    except (KeyError, ValueError, LookupError):
        return False
    return bool(secret and secret.strip())


def update_translation_api_key(
    session: Session,
    *,
    api_key: str | None = None,
    clear: bool = False,
    credential_store: CredentialStore | None = None,
) -> None:
    if clear and api_key is not None and api_key.strip():
        raise ValueError(
            "translation_api_key and clear_translation_api_key cannot both be set"
        )
    store = credential_store or get_credential_store()
    if clear:
        if _may_accept_keyword(store.delete_secret, "session"):
            store.delete_secret(TRANSLATION_API_KEY_CREDENTIAL_REF, session=session)
        else:
            store.delete_secret(TRANSLATION_API_KEY_CREDENTIAL_REF)
        return
    if api_key is None:
        return
    cleaned = str(api_key).strip()
    if not cleaned:
        return
    if any((ord(ch) < 32 or ord(ch) == 127 for ch in cleaned)):
        raise ValueError("translation_api_key contains unsupported control characters")
    if _may_accept_keyword(store.put_secret, "session"):
        store.put_secret(TRANSLATION_API_KEY_CREDENTIAL_REF, cleaned, session=session)
    else:
        store.put_secret(TRANSLATION_API_KEY_CREDENTIAL_REF, cleaned)
