"""Account health state machine.

Account health is modelled as three orthogonal states, stored directly on
``accounts``:

* ``credential_state``  — whether the stored credential can authenticate.
* ``connectivity_state`` — transport reachability, driven by a circuit breaker.
* ``sync_activity``      — whether a sync job is currently executing.

This module is the single authority for writing those states.  Transport
failures (network blips, proxy drops, timeouts) never touch the credential
state; only a confirmed provider authentication rejection invalidates it.
"""

from __future__ import annotations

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
from mail_core.mail.storage.models import Account, OutboxEvent

CONNECTIVITY_FAILURE_THRESHOLD = 5
CONNECTIVITY_WINDOW = timedelta(seconds=300)
UNREACHABLE_RECHECK_INTERVAL = timedelta(minutes=15)
#: Latest re-probe bound: exponential recheck delay never exceeds this, so an
#: unreachable account is always re-probed within a verifiable finite window.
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
    """Drop half-open probe scheduling/diagnostics from a health config snapshot."""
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


def _publish_connectivity_change(
    session: Session, acc: Account, previous: str
) -> None:
    """Broadcast a real transition so every client invalidates cached health."""

    if previous != acc.connectivity_state:
        session.add(
            OutboxEvent(
                event_type=OutboxEventType.ACCOUNT_UPDATED.value,
                account_id=acc.id,
                payload={"connectivity_state": acc.connectivity_state},
            )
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
    """Consecutive failures: a gap larger than the window starts a new streak."""

    stamps = _stored_failure_timestamps(cfg)
    if stamps and now - max(stamps) > CONNECTIVITY_WINDOW:
        return []
    return stamps


def mark_credential_invalid(session: Session, account_id: uuid.UUID) -> Account | None:
    """A confirmed authentication rejection: invalidate credential and stop sync."""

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
            return session.scalar(stmt)

    acc = session.get(Account, account_id)
    if acc is None:
        return None
    acc.credential_state = CredentialState.INVALID.value
    acc.sync_enabled = False
    acc.sync_activity = SyncActivity.IDLE.value
    cfg = _config(acc)
    cfg[CFG_LAST_SYNCED_AT] = now_iso
    acc.config = cfg
    session.flush()
    return acc


def reset_credential(session: Session, account_id: uuid.UUID) -> Account | None:
    """After a successful re-authorization: restore credential and re-enable sync."""

    acc = session.get(Account, account_id)
    if acc is None:
        return None
    acc.credential_state = CredentialState.VALID.value
    acc.sync_enabled = True
    cfg = _config(acc)
    _clear_unreachable_probe_state(cfg)
    acc.config = cfg
    session.flush()
    return acc


def set_sync_activity(session: Session, account_id: uuid.UUID, *, active: bool) -> Account | None:
    acc = session.get(Account, account_id)
    if acc is None:
        return None
    acc.sync_activity = SyncActivity.SYNCING.value if active else SyncActivity.IDLE.value
    session.flush()
    return acc


def record_connectivity_success(
    session: Session, account_id: uuid.UUID, *, now: datetime | None = None
) -> Account | None:
    """Any successful provider round-trip deterministically closes the breaker."""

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
    """Advance the breaker on a transport failure; return the resulting state.

    ``degraded`` after a single failure. ``unreachable`` once a streak has
    ``CONNECTIVITY_FAILURE_THRESHOLD`` failures with no adjacent gap larger
    than ``CONNECTIVITY_WINDOW`` and a first-failure-to-now span at least that
    window. A gap larger than the window starts a fresh streak, so intermittent
    failures days apart never escalate.
    """

    acc = session.get(Account, account_id)
    if acc is None:
        return None
    now = now or _now()
    previous = acc.connectivity_state
    cfg = _config(acc)

    stamps = _failure_streak(cfg, now)
    stamps.append(now)
    if len(stamps) >= CONNECTIVITY_FAILURE_THRESHOLD and now - min(stamps) >= CONNECTIVITY_WINDOW:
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
    """Whether an UNREACHABLE account is due for its bounded half-open probe.

    An explicit ``unreachable_probe_next_at`` (set by transport/control/unknown
    settlements) is authoritative; legacy accounts without it fall back to the
    last failure timestamp and the base recheck interval.
    """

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
    return not stamps or (now - max(stamps)) >= UNREACHABLE_RECHECK_INTERVAL


def next_unreachable_probe_delay(attempts: int) -> timedelta:
    """Exponential recheck delay capped at ``UNREACHABLE_RECHECK_MAX_INTERVAL``."""

    exponent = max(0, int(attempts) - 1)
    delay_s = UNREACHABLE_RECHECK_INTERVAL.total_seconds() * (2**exponent)
    return timedelta(seconds=min(delay_s, UNREACHABLE_RECHECK_MAX_INTERVAL.total_seconds()))


def health_fields(acc: Account) -> dict[str, Any]:
    """Structured health projection for API DTOs."""

    cfg = _config(acc)
    return {
        "credential_state": acc.credential_state,
        "connectivity_state": acc.connectivity_state,
        "sync_activity": acc.sync_activity,
        "last_connectivity_error": cfg.get(CFG_LAST_CONNECTIVITY_ERROR),
    }
