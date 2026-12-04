"""Transactional outbox read/dispatch helpers (architecture §13)."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from sqlalchemy import delete, or_, select, text
from sqlalchemy.orm import Session
from mail_core.mail.storage.models import OutboxEvent, OutboxPublicationState
from mail_core.sync.retention import PUBLISHED_OUTBOX_PRUNE_BATCH, PUBLISHED_OUTBOX_RETENTION, refresh_table_stats_if_bulk
MAX_PRUNE_BATCH = PUBLISHED_OUTBOX_PRUNE_BATCH
RETENTION_WINDOW = PUBLISHED_OUTBOX_RETENTION

@dataclass(frozen=True, slots=True)
class OutboxItem:
    id: int
    publication_seq: int | None
    event_type: str
    account_id: str | None
    payload: dict[str, Any]
    created_at: datetime

def enter_repeatable_read_if_postgres(session: Any) -> None:
    get_bind = getattr(session, 'get_bind', None)
    connection = getattr(session, 'connection', None)
    if not callable(get_bind) or not callable(connection):
        return
    try:
        bind = get_bind()
    except Exception:
        return
    dialect = getattr(bind, 'dialect', None)
    if getattr(dialect, 'name', None) != 'postgresql':
        return
    connection(execution_options={'isolation_level': 'REPEATABLE READ'})

def publication_head(session: Session) -> tuple[str, int]:
    from mail_core.realtime.publication import get_publication_state
    state = get_publication_state(session)
    return (str(state.epoch), int(state.next_seq - 1))

def pruned_through_seq(session: Session) -> int:
    from mail_core.realtime.publication import get_publication_state
    state = get_publication_state(session)
    return int(state.pruned_through_seq or 0)

def fetch_published_since(session: Session, *, after_seq: int, limit: int=100, account_id: Any=None) -> list[OutboxEvent]:
    stmt = select(OutboxEvent).where(OutboxEvent.publication_seq.is_not(None)).where(OutboxEvent.publication_seq > after_seq).order_by(OutboxEvent.publication_seq.asc()).limit(limit)
    if account_id is not None:
        stmt = stmt.where(or_(OutboxEvent.account_id == account_id, OutboxEvent.account_id.is_(None)))
    return list(session.scalars(stmt).all())

def to_item(row: OutboxEvent) -> OutboxItem:
    return OutboxItem(id=int(row.id), publication_seq=int(row.publication_seq) if row.publication_seq is not None else None, event_type=str(row.event_type), account_id=str(row.account_id) if row.account_id else None, payload=dict(row.payload or {}), created_at=row.created_at)

def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value

def prune_published(session: Session, *, older_than: timedelta=RETENTION_WINDOW, limit: int=MAX_PRUNE_BATCH, now: datetime | None=None) -> int:
    if limit <= 0:
        return 0
    batch = min(int(limit), MAX_PRUNE_BATCH)
    now = now or datetime.now(timezone.utc)
    cutoff = now - older_than
    state = session.scalar(select(OutboxPublicationState).where(OutboxPublicationState.id == 1).with_for_update())
    if state is None:
        from mail_core.realtime.publication import get_publication_state
        state = get_publication_state(session)
    watermark = int(state.pruned_through_seq or 0)
    rows = list(session.scalars(select(OutboxEvent).where(OutboxEvent.publication_seq.is_not(None)).where(OutboxEvent.publication_seq > watermark).order_by(OutboxEvent.publication_seq.asc()).limit(batch)).all())
    prefix: list[OutboxEvent] = []
    for row in rows:
        effective_at = row.published_at if row.published_at is not None else row.created_at
        if effective_at is None or _as_utc(effective_at) >= cutoff:
            break
        prefix.append(row)
    if not prefix:
        return 0
    session.execute(delete(OutboxEvent).where(OutboxEvent.id.in_([r.id for r in prefix])))
    state.pruned_through_seq = int(prefix[-1].publication_seq)
    session.flush()
    if refresh_table_stats_if_bulk(len(prefix), 'outbox'):
        session.execute(text('ANALYZE outbox'))
    return len(prefix)
