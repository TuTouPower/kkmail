"""Config loading and environment mapping for mail-core (t058)."""

from __future__ import annotations
import os
from typing import Any, Mapping
from mail_core.config.models import ConfigError, MailCoreConfig
from mail_core import runtime_budget

_BOOL_TRUE = frozenset({"1", "true", "yes", "on"})
_BOOL_FALSE = frozenset({"0", "false", "no", "off"})


def _parse_bool(val: str | None, default: bool) -> bool:
    if val is None or not str(val).strip():
        return default
    cleaned = str(val).strip().lower()
    if cleaned in _BOOL_TRUE:
        return True
    if cleaned in _BOOL_FALSE:
        return False
    return default


def _parse_int(val: str | None, default: int, field_name: str) -> int:
    if val is None or not str(val).strip():
        return default
    try:
        return int(str(val).strip())
    except ValueError:
        raise ConfigError(f"invalid integer value for {field_name}: {val!r}") from None


def _parse_float(val: str | None, default: float, field_name: str) -> float:
    if val is None or not str(val).strip():
        return default
    try:
        return float(str(val).strip())
    except ValueError:
        raise ConfigError(f"invalid float value for {field_name}: {val!r}") from None


def resolve_embedded_worker(
    source: Mapping[str, str] | None = None, *, cli_no_worker: bool = False
) -> bool:
    if cli_no_worker:
        return False
    env = os.environ if source is None else source
    return env.get("MAIL_CORE_EMBEDDED_WORKER") != "0"


def _first_env(source: Mapping[str, str], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = (source.get(key) or "").strip()
        if value:
            return value
    return None


def _load_outbound_network_fields(source: Mapping[str, str]) -> dict[str, Any]:
    no_proxy = _first_env(source, ("MAIL_CORE_NO_PROXY", "NO_PROXY", "no_proxy"))
    return {
        "outbound_proxy": (source.get("MAIL_CORE_OUTBOUND_PROXY") or "").strip()
        or None,
        "no_proxy": no_proxy,
        "standard_http_proxy": _first_env(source, ("HTTP_PROXY", "http_proxy")),
        "standard_https_proxy": _first_env(source, ("HTTPS_PROXY", "https_proxy")),
        "standard_all_proxy": _first_env(source, ("ALL_PROXY", "all_proxy")),
        "proxy_allow_cidrs": (source.get("MAIL_CORE_PROXY_ALLOW_CIDRS") or "").strip(),
        "outbound_connect_timeout_s": _parse_float(
            source.get("MAIL_CORE_CONNECT_TIMEOUT_S"),
            10.0,
            "outbound_connect_timeout_s",
        ),
        "outbound_per_attempt_timeout_s": _parse_float(
            source.get("MAIL_CORE_CONNECT_ATTEMPT_TIMEOUT_S"),
            5.0,
            "outbound_per_attempt_timeout_s",
        ),
        "outbound_circuit_failure_threshold": _parse_int(
            source.get("MAIL_CORE_CIRCUIT_FAILURE_THRESHOLD"),
            2,
            "outbound_circuit_failure_threshold",
        ),
        "outbound_circuit_cooldown_s": _parse_float(
            source.get("MAIL_CORE_CIRCUIT_COOLDOWN_S"),
            30.0,
            "outbound_circuit_cooldown_s",
        ),
    }


def load_config(env: Mapping[str, str] | None = None) -> MailCoreConfig:
    source = os.environ if env is None else env
    raw_tr_endpoint = (source.get("MAIL_CORE_TRANSLATION_ENDPOINT") or "").strip()
    if raw_tr_endpoint:
        from mail_core.net.policy import NetworkSecurityError
        from mail_core.translation_contract import normalize_translation_endpoint

        try:
            raw_tr_endpoint = normalize_translation_endpoint(raw_tr_endpoint)
        except (NetworkSecurityError, ValueError) as exc:
            raise ConfigError(f"invalid translation_endpoint: {exc}") from exc
    config = MailCoreConfig(
        host=source.get("MAIL_CORE_HOST") or "127.0.0.1",
        port=_parse_int(source.get("MAIL_CORE_PORT"), 8000, "port"),
        data_dir=source.get("MAIL_CORE_DATA_DIR") or "",
        public_origin=source.get("MAIL_CORE_PUBLIC_ORIGIN") or "",
        allow_loopback_oauth_origin=_parse_bool(
            source.get("MAIL_CORE_ALLOW_LOOPBACK_OAUTH_ORIGIN"), False
        ),
        allow_private_hosts=_parse_bool(
            source.get("MAIL_CORE_ALLOW_PRIVATE_HOSTS"), False
        ),
        allow_test_providers=_parse_bool(
            source.get("MAIL_CORE_ALLOW_TEST_PROVIDERS"), False
        ),
        forwarded_allow_ips=source.get("MAIL_CORE_FORWARDED_ALLOW_IPS") or None,
        proxy_headers=_parse_bool(source.get("MAIL_CORE_PROXY_HEADERS"), False),
        **_load_outbound_network_fields(source),
        database_url=source.get("MAIL_CORE_DATABASE_URL") or "",
        db_pool_size=_parse_int(
            source.get("MAIL_CORE_DB_POOL_SIZE"),
            runtime_budget.DEFAULT_DB_POOL_SIZE,
            "db_pool_size",
        ),
        db_max_overflow=_parse_int(
            source.get("MAIL_CORE_DB_MAX_OVERFLOW"),
            runtime_budget.DEFAULT_DB_MAX_OVERFLOW,
            "db_max_overflow",
        ),
        db_pool_timeout=_parse_float(
            source.get("MAIL_CORE_DB_POOL_TIMEOUT"), 30.0, "db_pool_timeout"
        ),
        db_pool_recycle=_parse_int(
            source.get("MAIL_CORE_DB_POOL_RECYCLE"), 1800, "db_pool_recycle"
        ),
        total_slots=_parse_int(
            source.get("MAIL_CORE_TOTAL_SLOTS"),
            runtime_budget.DEFAULT_TOTAL_SLOTS,
            "total_slots",
        ),
        background_start_slot=_parse_int(
            source.get("MAIL_CORE_BACKGROUND_START_SLOT"),
            runtime_budget.DEFAULT_BACKGROUND_START_SLOT,
            "background_start_slot",
        ),
        capacity_retry_seconds=_parse_float(
            source.get("MAIL_CORE_CAPACITY_RETRY_SECONDS"),
            5.0,
            "capacity_retry_seconds",
        ),
        max_mime_bytes=_parse_int(
            source.get("MAIL_CORE_MAX_MIME_BYTES"), 50 * 1024 * 1024, "max_mime_bytes"
        ),
        max_attachment_bytes=_parse_int(
            source.get("MAIL_CORE_MAX_ATTACHMENT_BYTES"),
            25 * 1024 * 1024,
            "max_attachment_bytes",
        ),
        archive_recent_days=_parse_int(
            source.get("MAIL_CORE_ARCHIVE_RECENT_DAYS"), 30, "archive_recent_days"
        ),
        archive_batch_size=_parse_int(
            source.get("MAIL_CORE_ARCHIVE_BATCH"), 20, "archive_batch_size"
        ),
        embedded_worker=resolve_embedded_worker(source),
        worker_id=source.get("MAIL_CORE_WORKER_ID") or None,
        worker_poll_s=_parse_float(
            source.get("MAIL_CORE_WORKER_POLL_S"), 2.0, "worker_poll_s"
        ),
        worker_max_idle_s=_parse_float(
            source.get("MAIL_CORE_WORKER_MAX_IDLE_S"), 10.0, "worker_max_idle_s"
        ),
        worker_heartbeat_s=_parse_float(
            source.get("MAIL_CORE_WORKER_HEARTBEAT_S"), 15.0, "worker_heartbeat_s"
        ),
        worker_reclaim_interval_s=_parse_float(
            source.get("MAIL_CORE_RECLAIM_INTERVAL_S")
            or source.get("MAIL_CORE_RECLAIM_STALE_SECONDS"),
            60.0,
            "worker_reclaim_interval_s",
        ),
        inbox_poll_interval_s=_parse_float(
            source.get("MAIL_CORE_INBOX_POLL_INTERVAL_S"),
            1200.0,
            "inbox_poll_interval_s",
        ),
        schedule_interval_s=_parse_float(
            source.get("MAIL_CORE_SCHEDULE_INTERVAL_S"), 60.0, "schedule_interval_s"
        ),
        idle_enabled=_parse_bool(source.get("MAIL_CORE_IDLE_ENABLED"), True),
        idle_quota=_parse_int(
            source.get("MAIL_CORE_IDLE_QUOTA"),
            runtime_budget.DEFAULT_IDLE_QUOTA,
            "idle_quota",
        ),
        idle_max_duration_s=_parse_float(
            source.get("MAIL_CORE_IDLE_MAX_DURATION_S"), 1680.0, "idle_max_duration_s"
        ),
        idle_backoff_base_s=_parse_float(
            source.get("MAIL_CORE_IDLE_BACKOFF_BASE_S"), 5.0, "idle_backoff_base_s"
        ),
        idle_backoff_max_s=_parse_float(
            source.get("MAIL_CORE_IDLE_BACKOFF_MAX_S"), 300.0, "idle_backoff_max_s"
        ),
        idle_hysteresis_s=_parse_float(
            source.get("MAIL_CORE_IDLE_HYSTERESIS_S"), 300.0, "idle_hysteresis_s"
        ),
        folder_patrol_enabled=_parse_bool(
            source.get("MAIL_CORE_FOLDER_PATROL_ENABLED"), True
        ),
        folder_patrol_interval_s=_parse_float(
            source.get("MAIL_CORE_FOLDER_PATROL_INTERVAL_S"),
            1200.0,
            "folder_patrol_interval_s",
        ),
        folder_patrol_max_probes=_parse_int(
            source.get("MAIL_CORE_FOLDER_PATROL_MAX_PROBES"),
            200,
            "folder_patrol_max_probes",
        ),
        folder_patrol_max_unprobed_s=_parse_float(
            source.get("MAIL_CORE_FOLDER_PATROL_MAX_UNPROBED_S"),
            2400.0,
            "folder_patrol_max_unprobed_s",
        ),
        translation_enabled=_parse_bool(
            source.get("MAIL_CORE_TRANSLATION_ENABLED"), False
        ),
        translation_provider=(source.get("MAIL_CORE_TRANSLATION_PROVIDER") or "openai")
        .strip()
        .lower(),
        translation_allow_private_hosts=_parse_bool(
            source.get("MAIL_CORE_TRANSLATION_ALLOW_PRIVATE_HOSTS"), False
        ),
        translation_endpoint=raw_tr_endpoint,
        translation_model=(source.get("MAIL_CORE_TRANSLATION_MODEL") or "").strip(),
        translation_max_chars=_parse_int(
            source.get("MAIL_CORE_TRANSLATION_MAX_CHARS"),
            20000,
            "translation_max_chars",
        ),
        translation_timeout_s=_parse_float(
            source.get("MAIL_CORE_TRANSLATION_TIMEOUT_S"), 30.0, "translation_timeout_s"
        ),
        secret_key=source.get("MAIL_CORE_SECRET_KEY") or "",
        session_max_age=_parse_int(
            source.get("MAIL_CORE_SESSION_MAX_AGE"), 30 * 86400, "session_max_age"
        ),
        cookie_samesite=(source.get("MAIL_CORE_COOKIE_SAMESITE") or "lax")
        .strip()
        .lower(),
        login_max_failures=_parse_int(
            source.get("MAIL_CORE_LOGIN_MAX_FAILURES"), 10, "login_max_failures"
        ),
        login_window_s=_parse_float(
            source.get("MAIL_CORE_LOGIN_WINDOW_S"), 300.0, "login_window_s"
        ),
        sse_max_connections=_parse_int(
            source.get("MAIL_CORE_SSE_MAX_CONNECTIONS"), 128, "sse_max_connections"
        ),
    )
    config.validate()
    return config
