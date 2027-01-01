from __future__ import annotations
from mail_core.realtime.events import emit_event
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from sqlalchemy import Text, cast, func, literal, text, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session
from mail_core.mail.domain.enums import (
    ConnectivityState,
    CredentialState,
    OutboxEventType,
    SyncActivity,
)
from mail_core.mail.domain.failures import StructuredFailure, coerce_structured_failure
from mail_core.mail.storage.models import Account

CONNECTIVITY_FAILURE_THRESHOLD = 5
CONNECTIVITY_WINDOW = timedelta(seconds=300)
UNREACHABLE_RECHECK_INTERVAL = timedelta(minutes=15)
UNREACHABLE_RECHECK_MAX_INTERVAL = timedelta(hours=6)
CFG_FAILURE_TIMESTAMPS = "connectivity_failure_timestamps"
CFG_LAST_CONNECTIVITY_ERROR = "last_connectivity_error"
CFG_LAST_SYNCED_AT = "last_synced_at"
CFG_UNREACHABLE_PROBE_ATTEMPTS = "unreachable_probe_attempts"
CFG_UNREACHABLE_PROBE_NEXT_AT = "unreachable_probe_next_at"
CFG_UNREACHABLE_PROBE_LAST_ERROR = "unreachable_probe_last_error"
CFG_UNREACHABLE_PROBE_CLAIMED_AT = "unreachable_probe_claimed_at"
CFG_UNREACHABLE_PROBE_CLAIM_TOKEN = "unreachable_probe_claim_token"


def _clear_unreachable_probe_state(cfg: dict[str, Any]) -> None:
    for key in (
        CFG_UNREACHABLE_PROBE_ATTEMPTS,
        CFG_UNREACHABLE_PROBE_NEXT_AT,
        CFG_UNREACHABLE_PROBE_LAST_ERROR,
        CFG_UNREACHABLE_PROBE_CLAIMED_AT,
        CFG_UNREACHABLE_PROBE_CLAIM_TOKEN,
    ):
        cfg.pop(key, None)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _config(acc: Account) -> dict[str, Any]:
    return dict(acc.config or {})


def _publish_sync_enabled_change(
    session: Session, account_id: uuid.UUID, *, enabled: bool
) -> None:
    emit_event(
        session,
        event_type=OutboxEventType.ACCOUNT_UPDATED.value,
        account_id=account_id,
        payload={"account_id": str(account_id), "sync_enabled": enabled},
    )


def _publish_connectivity_change(session: Session, acc: Account, previous: str) -> None:
    if previous != acc.connectivity_state:
        emit_event(
            session,
            event_type=OutboxEventType.ACCOUNT_UPDATED.value,
            account_id=acc.id,
            payload={"connectivity_state": acc.connectivity_state},
        )


def _stored_failure_timestamps(cfg: dict[str, Any]) -> list[datetime]:
    raw = cfg.get(CFG_FAILURE_TIMESTAMPS)
    if not isinstance(raw, list):
        return []
    stamps: list[datetime] = []
    for item in raw:
        try:
            stamp = datetime.fromisoformat(str(item))
        except (ValueError, TypeError):
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        stamps.append(stamp)
    return stamps


def _failure_streak(cfg: dict[str, Any], now: datetime) -> list[datetime]:
    stamps = _stored_failure_timestamps(cfg)
    if stamps and now - max(stamps) > CONNECTIVITY_WINDOW:
        return []
    return stamps


def mark_credential_invalid(session: Session, account_id: uuid.UUID) -> Account | None:
    now_iso = _now().isoformat()
    if hasattr(session, "execute") and hasattr(session, "get_bind"):
        bind = session.get_bind()
        if bind is not None and getattr(bind.dialect, "name", None) == "postgresql":
            session.flush()
            stmt = (
                update(Account)
                .where(Account.id == account_id)
                .values(
                    credential_state=CredentialState.INVALID.value,
                    sync_enabled=False,
                    sync_activity=SyncActivity.IDLE.value,
                    config=func.jsonb_set(
                        func.coalesce(Account.config, text("'{}'::jsonb")),
                        literal([CFG_LAST_SYNCED_AT], ARRAY(Text)),
                        func.to_jsonb(cast(now_iso, Text)),
                        True,
                    ),
                )
                .returning(Account)
                .execution_options(populate_existing=True)
            )
            account = session.scalar(stmt)
            if account is not None:
                _publish_sync_enabled_change(session, account_id, enabled=False)
            return account
    acc = session.get(Account, account_id)
    if acc is None:
        return None
    was_enabled = acc.sync_enabled is not False
    acc.credential_state = CredentialState.INVALID.value
    acc.sync_enabled = False
    acc.sync_activity = SyncActivity.IDLE.value
    cfg = _config(acc)
    cfg[CFG_LAST_SYNCED_AT] = now_iso
    acc.config = cfg
    session.flush()
    if was_enabled:
        _publish_sync_enabled_change(session, account_id, enabled=False)
    return acc


def reset_credential(session: Session, account_id: uuid.UUID) -> Account | None:
    acc = session.get(Account, account_id)
    if acc is None:
        return None
    was_disabled = not acc.sync_enabled
    acc.credential_state = CredentialState.VALID.value
    acc.sync_enabled = True
    cfg = _config(acc)
    _clear_unreachable_probe_state(cfg)
    acc.config = cfg
    session.flush()
    if was_disabled:
        _publish_sync_enabled_change(session, account_id, enabled=True)
    return acc


def set_sync_activity(
    session: Session, account_id: uuid.UUID, *, active: bool
) -> Account | None:
    acc = session.get(Account, account_id)
    if acc is None:
        return None
    acc.sync_activity = (
        SyncActivity.SYNCING.value if active else SyncActivity.IDLE.value
    )
    session.flush()
    return acc


def record_connectivity_success(
    session: Session, account_id: uuid.UUID, *, now: datetime | None = None
) -> Account | None:
    acc = session.get(Account, account_id)
    if acc is None:
        return None
    now = now or _now()
    previous = acc.connectivity_state
    acc.connectivity_state = ConnectivityState.CONNECTED.value
    cfg = _config(acc)
    cfg.pop(CFG_FAILURE_TIMESTAMPS, None)
    cfg.pop(CFG_LAST_CONNECTIVITY_ERROR, None)
    cfg.pop("last_sync_error", None)
    _clear_unreachable_probe_state(cfg)
    cfg[CFG_LAST_SYNCED_AT] = now.isoformat()
    acc.config = cfg
    _publish_connectivity_change(session, acc, previous)
    session.flush()
    return acc


def record_connectivity_failure(
    session: Session,
    account_id: uuid.UUID,
    *,
    error: StructuredFailure | BaseException | str,
    now: datetime | None = None,
) -> ConnectivityState | None:
    acc = session.get(Account, account_id)
    if acc is None:
        return None
    now = now or _now()
    previous = acc.connectivity_state
    cfg = _config(acc)
    stamps = _failure_streak(cfg, now)
    stamps.append(now)
    if (
        len(stamps) >= CONNECTIVITY_FAILURE_THRESHOLD
        and now - min(stamps) >= CONNECTIVITY_WINDOW
    ):
        state = ConnectivityState.UNREACHABLE
    else:
        state = ConnectivityState.DEGRADED
    acc.connectivity_state = state.value
    cfg[CFG_FAILURE_TIMESTAMPS] = [stamp.isoformat() for stamp in stamps]
    cfg[CFG_LAST_CONNECTIVITY_ERROR] = coerce_structured_failure(error).format()
    cfg[CFG_LAST_SYNCED_AT] = now.isoformat()
    acc.config = cfg
    _publish_connectivity_change(session, acc, previous)
    session.flush()
    return state


def unreachable_probe_due(cfg: dict[str, Any], *, now: datetime) -> bool:
    raw_next = cfg.get(CFG_UNREACHABLE_PROBE_NEXT_AT)
    if raw_next:
        try:
            next_at = datetime.fromisoformat(str(raw_next))
        except (ValueError, TypeError):
            next_at = None
        if next_at is not None:
            if next_at.tzinfo is None:
                next_at = next_at.replace(tzinfo=timezone.utc)
            return now >= next_at
    stamps = _stored_failure_timestamps(cfg)
    return not stamps or now - max(stamps) >= UNREACHABLE_RECHECK_INTERVAL


def next_unreachable_probe_delay(attempts: int) -> timedelta:
    exponent = max(0, int(attempts) - 1)
    delay_s = UNREACHABLE_RECHECK_INTERVAL.total_seconds() * 2**exponent
    return timedelta(
        seconds=min(delay_s, UNREACHABLE_RECHECK_MAX_INTERVAL.total_seconds())
    )


def health_fields(acc: Account) -> dict[str, Any]:
    cfg = _config(acc)
    return {
        "credential_state": acc.credential_state,
        "connectivity_state": acc.connectivity_state,
        "sync_activity": acc.sync_activity,
        "last_connectivity_error": cfg.get(CFG_LAST_CONNECTIVITY_ERROR),
    }
