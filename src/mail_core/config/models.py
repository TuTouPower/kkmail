"""Data models for centralized mail-core configuration (t058)."""

from __future__ import annotations

from dataclasses import dataclass, field
import math

from mail_core import runtime_budget
from mail_core.translation_contract import (
    parse_translation_max_chars,
    parse_translation_timeout_s,
)


class ConfigError(ValueError):
    """Raised when configuration validation fails."""


@dataclass(frozen=True)
class MailCoreConfig:
    # Network & Server
    host: str = "127.0.0.1"
    port: int = 8000
    sidecar: bool = False
    data_dir: str = ""
    public_origin: str = ""
    allow_loopback_oauth_origin: bool = False
    allow_private_hosts: bool = False
    allow_test_providers: bool = False
    forwarded_allow_ips: str | None = None
    proxy_headers: bool = False
    outbound_proxy: str | None = None
    no_proxy: str | None = None
    standard_http_proxy: str | None = None
    standard_https_proxy: str | None = None
    standard_all_proxy: str | None = None
    proxy_allow_cidrs: str = ""
    outbound_connect_timeout_s: float = 10.0
    outbound_per_attempt_timeout_s: float = 5.0
    outbound_circuit_failure_threshold: int = 2
    outbound_circuit_cooldown_s: float = 30.0

    # Database & Pool (t095: derived from the single runtime budget)
    database_url: str = ""
    db_pool_size: int = runtime_budget.DEFAULT_DB_POOL_SIZE
    db_max_overflow: int = runtime_budget.DEFAULT_DB_MAX_OVERFLOW
    db_pool_timeout: float = 30.0
    db_pool_recycle: int = 1800

    # Provider Connection Slots (single runtime budget)
    total_slots: int = runtime_budget.DEFAULT_TOTAL_SLOTS
    background_start_slot: int = runtime_budget.DEFAULT_BACKGROUND_START_SLOT
    capacity_retry_seconds: float = 5.0

    # Mail & Storage Limits
    max_mime_bytes: int = 50 * 1024 * 1024
    max_attachment_bytes: int = 25 * 1024 * 1024
    archive_recent_days: int = 30
    archive_batch_size: int = 20

    # Worker & Scheduling
    embedded_worker: bool = True
    worker_id: str | None = None
    worker_poll_s: float = 2.0
    worker_max_idle_s: float = 10.0
    worker_heartbeat_s: float = 15.0
    worker_reclaim_interval_s: float = 60.0
    inbox_poll_interval_s: float = 1200.0
    schedule_interval_s: float = 60.0

    # IDLE inbox watcher (t061). The quota is an independent budget for
    # long-lived IDLE connections only; it never consumes the
    # connection_slots task budget above.
    idle_enabled: bool = True
    idle_quota: int = runtime_budget.DEFAULT_IDLE_QUOTA
    idle_max_duration_s: float = 1680.0
    idle_backoff_base_s: float = 5.0
    idle_backoff_max_s: float = 300.0
    idle_hysteresis_s: float = 300.0

    # All-folder STATUS patrol (t061)
    folder_patrol_enabled: bool = True
    folder_patrol_interval_s: float = 1200.0
    folder_patrol_max_probes: int = 200
    folder_patrol_max_unprobed_s: float = 2400.0

    # Email body translation (t103). Off by default; deployment opts in with
    # an endpoint and a credential ref. The API key is never stored in config.
    translation_enabled: bool = False
    translation_endpoint: str = ""
    translation_model: str = ""
    translation_api_key_ref: str = "env:MAIL_CORE_TRANSLATION_API_KEY"
    translation_max_chars: int = 20000
    translation_timeout_s: float = 30.0

    # Security & Rate Limiting
    secret_key: str = ""
    session_max_age: int = 30 * 86400
    cookie_samesite: str = "lax"
    login_max_failures: int = 10
    login_window_s: float = 300.0
    sse_max_connections: int = 128

    def _validate_outbound_settings(self) -> None:
        if self.outbound_proxy:
            from mail_core.net.proxy import ProxyParseError, parse_proxy_url

            try:
                parse_proxy_url(self.outbound_proxy)
            except ProxyParseError as exc:
                raise ConfigError(f"invalid outbound_proxy: {exc}") from exc

        for name, val in (
            ("outbound_connect_timeout_s", self.outbound_connect_timeout_s),
            ("outbound_per_attempt_timeout_s", self.outbound_per_attempt_timeout_s),
        ):
            if not math.isfinite(val) or val <= 0:
                raise ConfigError(f"invalid {name}: {val} (must be finite > 0)")

        if self.outbound_circuit_failure_threshold < 1:
            raise ConfigError(
                f"invalid outbound_circuit_failure_threshold: {self.outbound_circuit_failure_threshold} (must be >= 1)"
            )

        if not math.isfinite(self.outbound_circuit_cooldown_s) or self.outbound_circuit_cooldown_s < 0:
            raise ConfigError(
                f"invalid outbound_circuit_cooldown_s: {self.outbound_circuit_cooldown_s} (must be finite >= 0)"
            )

    def validate(self) -> None:
        """Validate numeric ranges and logical constraints."""
        if not (0 <= self.port <= 65535):
            raise ConfigError(f"invalid port: {self.port} (must be between 0 and 65535)")
        if self.port == 0 and not self.sidecar:
            raise ConfigError(
                "invalid port: 0 is reserved for the desktop sidecar (enable KKMAIL_SIDECAR); "
                "set MAIL_CORE_PORT to 1..65535 for a fixed port"
            )

        if self.total_slots <= 0:
            raise ConfigError(f"invalid total_slots: {self.total_slots} (must be > 0)")

        if not (0 <= self.background_start_slot < self.total_slots):
            raise ConfigError(
                f"invalid background_start_slot: {self.background_start_slot} (must be >= 0 and < total_slots {self.total_slots})"
            )

        if not math.isfinite(self.capacity_retry_seconds) or self.capacity_retry_seconds <= 0:
            raise ConfigError(f"invalid capacity_retry_seconds: {self.capacity_retry_seconds} (must be finite > 0)")

        if self.max_mime_bytes <= 0:
            raise ConfigError(f"invalid max_mime_bytes: {self.max_mime_bytes} (must be > 0)")

        if self.max_attachment_bytes <= 0:
            raise ConfigError(f"invalid max_attachment_bytes: {self.max_attachment_bytes} (must be > 0)")

        if self.db_pool_size <= 0:
            raise ConfigError(f"invalid db_pool_size: {self.db_pool_size} (must be > 0)")

        if self.db_max_overflow < 0:
            raise ConfigError(f"invalid db_max_overflow: {self.db_max_overflow} (must be >= 0)")

        if not math.isfinite(self.db_pool_timeout) or self.db_pool_timeout <= 0:
            raise ConfigError(f"invalid db_pool_timeout: {self.db_pool_timeout} (must be finite > 0)")

        if not math.isfinite(self.worker_poll_s) or self.worker_poll_s <= 0:
            raise ConfigError(f"invalid worker_poll_s: {self.worker_poll_s} (must be finite > 0)")

        if not math.isfinite(self.inbox_poll_interval_s) or self.inbox_poll_interval_s <= 0:
            raise ConfigError(f"invalid inbox_poll_interval_s: {self.inbox_poll_interval_s} (must be finite > 0)")

        if not math.isfinite(self.schedule_interval_s) or self.schedule_interval_s <= 0:
            raise ConfigError(f"invalid schedule_interval_s: {self.schedule_interval_s} (must be finite > 0)")

        if self.idle_quota <= 0:
            raise ConfigError(f"invalid idle_quota: {self.idle_quota} (must be > 0)")

        if not math.isfinite(self.idle_max_duration_s) or self.idle_max_duration_s <= 0:
            raise ConfigError(f"invalid idle_max_duration_s: {self.idle_max_duration_s} (must be finite > 0)")

        if not math.isfinite(self.idle_backoff_base_s) or self.idle_backoff_base_s <= 0:
            raise ConfigError(f"invalid idle_backoff_base_s: {self.idle_backoff_base_s} (must be finite > 0)")

        if not math.isfinite(self.idle_backoff_max_s) or self.idle_backoff_max_s < self.idle_backoff_base_s:
            raise ConfigError(
                f"invalid idle_backoff_max_s: {self.idle_backoff_max_s} (must be finite and >= idle_backoff_base_s)"
            )

        if not math.isfinite(self.idle_hysteresis_s) or self.idle_hysteresis_s < 0:
            raise ConfigError(f"invalid idle_hysteresis_s: {self.idle_hysteresis_s} (must be finite >= 0)")

        if not math.isfinite(self.folder_patrol_interval_s) or self.folder_patrol_interval_s <= 0:
            raise ConfigError(
                f"invalid folder_patrol_interval_s: {self.folder_patrol_interval_s} (must be finite > 0)"
            )

        if self.folder_patrol_max_probes <= 0:
            raise ConfigError(f"invalid folder_patrol_max_probes: {self.folder_patrol_max_probes} (must be > 0)")

        if (
            not math.isfinite(self.folder_patrol_max_unprobed_s)
            or self.folder_patrol_max_unprobed_s < self.folder_patrol_interval_s
        ):
            raise ConfigError(
                f"invalid folder_patrol_max_unprobed_s: {self.folder_patrol_max_unprobed_s} "
                "(must be finite and >= folder_patrol_interval_s)"
            )

        if parse_translation_max_chars(self.translation_max_chars) is None:
            raise ConfigError(
                "invalid translation_max_chars: "
                f"{self.translation_max_chars} (must be an integer between 1 and 2000000)"
            )

        if parse_translation_timeout_s(self.translation_timeout_s) is None:
            raise ConfigError(
                "invalid translation_timeout_s: "
                f"{self.translation_timeout_s} (must be finite and between 1 and 600 seconds)"
            )

        if self.translation_enabled:
            if not self.translation_endpoint.strip():
                raise ConfigError("translation_enabled requires MAIL_CORE_TRANSLATION_ENDPOINT")
            if not self.translation_model.strip():
                raise ConfigError("translation_enabled requires MAIL_CORE_TRANSLATION_MODEL")
            if not self.translation_api_key_ref.strip():
                raise ConfigError("translation_enabled requires MAIL_CORE_TRANSLATION_API_KEY_REF")
            self._validate_translation_endpoint()

        self._validate_outbound_settings()

    def _validate_translation_endpoint(self) -> None:
        from mail_core.net.policy import (
            NetworkSecurityError,
            OutboundSecurityPolicy,
            parse_allowed_cidrs,
            validate_http_url,
        )

        policy = OutboundSecurityPolicy(
            allow_private_hosts=self.allow_private_hosts,
            allow_cidrs=parse_allowed_cidrs(self.proxy_allow_cidrs),
        )
        try:
            validate_http_url(self.translation_endpoint, policy=policy)
        except NetworkSecurityError as exc:
            raise ConfigError(f"invalid translation_endpoint: {exc}") from exc
