"""Event emission helpers: staged per-session, published after commit (t0243)."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from mail_core.mail.domain.enums import OutboxEventType

log = logging.getLogger("mail_core.realtime.events")

SSE_WIRE_EVENTS: frozenset[str] = frozenset((e.value for e in OutboxEventType))
SSE_CORE_CLIENT_EVENTS: tuple[str, ...] = (
    OutboxEventType.ACCOUNT_UPDATED.value,
    OutboxEventType.MESSAGE_UPSERTED.value,
    OutboxEventType.MESSAGE_REMOVED.value,
    OutboxEventType.FOLDER_STATS_UPDATED.value,
    OutboxEventType.SYNC_PROGRESS.value,
    OutboxEventType.SYNC_PLAN_UPDATED.value,
    OutboxEventType.SYNC_COMPLETED.value,
    OutboxEventType.SYNC_ERROR.value,
    OutboxEventType.REMOTE_OPERATION_UPDATED.value,
    OutboxEventType.CLIENT_RESYNC_HINT.value,
)
SSE_ARCHIVE_CLIENT_EVENTS: tuple[str, ...] = (
    OutboxEventType.ARCHIVE_PROGRESS.value,
    OutboxEventType.ARCHIVE_COMPLETED.value,
    OutboxEventType.ARCHIVE_PAUSED_QUOTA.value,
)

PENDING_EVENTS_KEY = "_pending_bus_events"
PENDING_TASKS_KEY = "_pending_coordinator_tasks"


def _event_value(event_type: Any) -> str:
    return (
        event_type.value if isinstance(event_type, OutboxEventType) else str(event_type)
    )


def emit_event(
    session: Any,
    event_type: Any,
    *,
    account_id: uuid.UUID | str | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    """Stage an event on the session; published only after a successful commit.

    Replaces ``session.add(OutboxEvent(...))``. If the transaction rolls back
    (or the session is discarded without commit) the staged event is dropped,
    so subscribers never see phantom events.
    """
    record = {
        "event_type": _event_value(event_type),
        "account_id": str(account_id) if account_id else None,
        "payload": dict(payload or {}),
    }
    info = getattr(session, "info", None)
    if isinstance(info, dict):
        info.setdefault(PENDING_EVENTS_KEY, []).append(record)
    else:
        publish_now(
            record["event_type"],
            account_id=record["account_id"],
            payload=record["payload"],
        )


def publish_now(
    event_type: str,
    *,
    account_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> int:
    from mail_core.realtime.dispatcher import get_dispatcher

    return get_dispatcher().publish(
        event_type, account_id=account_id, payload=payload or {}
    )


def publish_pending_events(session: Any) -> int:
    info = getattr(session, "info", None)
    if not isinstance(info, dict):
        return 0
    records = info.pop(PENDING_EVENTS_KEY, []) or []
    dispatched = 0
    for record in records:
        publish_now(
            record["event_type"],
            account_id=record.get("account_id"),
            payload=record.get("payload") or {},
        )
        dispatched += 1
    return dispatched


def discard_pending_events(session: Any) -> None:
    info = getattr(session, "info", None)
    if isinstance(info, dict):
        info.pop(PENDING_EVENTS_KEY, None)
