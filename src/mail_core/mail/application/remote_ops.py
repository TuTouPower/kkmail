from __future__ import annotations
from mail_core.realtime.events import emit_event
import uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy import case, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from mail_core.mail.domain.enums import OutboxEventType, RemoteOperationStatus
from mail_core.mail.domain.failures import StructuredFailure
from mail_core.mail.storage.models import Message, RemoteOperation
from mail_core.security.redact import redact

OUTCOME_UNKNOWN_MARKER = "remote_outcome_unknown"
IDEMPOTENT_REPLAY_OP_TYPES = frozenset(
    {"mark_read", "set_flag", "set_read", "read", "flag", "star", "flagged"}
)


def mark_outcome_unknown(
    session: Session, op: RemoteOperation, error: StructuredFailure | str | None = None
) -> None:
    detail = (
        error.format() if isinstance(error, StructuredFailure) else str(error or "")
    )
    op.status = RemoteOperationStatus.IN_PROGRESS.value
    op.last_error = (
        f"{OUTCOME_UNKNOWN_MARKER}: {detail}".strip()
        if detail
        else OUTCOME_UNKNOWN_MARKER
    )[:2000]
    op.updated_at = datetime.now(timezone.utc)
    session.flush()


def cancel_pending_ops_for_message(
    session: Session, *, account_id: uuid.UUID, remote_id: str
) -> int:
    if not hasattr(session, "execute"):
        return 0
    res = session.execute(
        update(RemoteOperation)
        .where(
            RemoteOperation.account_id == account_id,
            RemoteOperation.entity_key.in_(
                (f"msg:{remote_id}:read", f"msg:{remote_id}:flag")
            ),
            RemoteOperation.status == RemoteOperationStatus.PENDING.value,
        )
        .values(
            status=RemoteOperationStatus.DONE.value,
            next_attempt_at=None,
            last_error="coalesced_into_trash",
            updated_at=datetime.now(timezone.utc),
        )
    )
    rc = getattr(res, "rowcount", 0)
    return rc if isinstance(rc, int) and rc > 0 else 0


def _ensure_operation_owner(
    existing: RemoteOperation, *, account_id: uuid.UUID, entity_key: str, op_type: str
) -> None:
    if (
        existing.account_id != account_id
        or existing.entity_key != entity_key
        or existing.op_type != op_type
    ):
        raise ValueError(
            "cannot coalesce remote operation owned by another account or operation"
        )


def _coalesce_existing(
    session: Session,
    existing: RemoteOperation,
    *,
    account_id: uuid.UUID,
    entity_key: str,
    op_type: str,
    desired_state: dict,
) -> RemoteOperation:
    _ensure_operation_owner(
        existing, account_id=account_id, entity_key=entity_key, op_type=op_type
    )
    now = datetime.now(timezone.utc)
    if existing.status == RemoteOperationStatus.DONE.value:
        existing.created_at = now
    new_desired = dict(desired_state)
    new_desired["revision"] = (
        int((existing.desired_state or {}).get("revision") or 0) + 1
    )
    existing.desired_state = new_desired
    existing.status = RemoteOperationStatus.PENDING.value
    existing.next_attempt_at = None
    existing.updated_at = now
    emit_event(
        session,
        event_type=OutboxEventType.REMOTE_OPERATION_UPDATED.value,
        account_id=account_id,
        payload={
            "operation_id": str(existing.id),
            "status": existing.status,
            "op_type": op_type,
            "revision": new_desired["revision"],
            "upsert": True,
        },
    )
    session.flush()
    return existing


def enqueue_remote_operation(
    session: Session,
    *,
    account_id: uuid.UUID,
    entity_key: str,
    op_type: str,
    desired_state: dict,
    idempotency_key: str | None = None,
) -> RemoteOperation:
    if idempotency_key:
        existing = session.scalar(
            select(RemoteOperation)
            .where(RemoteOperation.account_id == account_id)
            .where(RemoteOperation.idempotency_key == idempotency_key)
            .limit(1)
            .with_for_update()
        )
        if existing is not None:
            return _coalesce_existing(
                session,
                existing,
                account_id=account_id,
                entity_key=entity_key,
                op_type=op_type,
                desired_state=desired_state,
            )
    active_op = session.scalar(
        select(RemoteOperation)
        .where(RemoteOperation.account_id == account_id)
        .where(RemoteOperation.entity_key == entity_key)
        .where(
            RemoteOperation.status.in_(
                [
                    RemoteOperationStatus.PENDING.value,
                    RemoteOperationStatus.IN_PROGRESS.value,
                ]
            )
        )
        .order_by(
            case(
                (RemoteOperation.status == RemoteOperationStatus.PENDING.value, 0),
                else_=1,
            ),
            RemoteOperation.created_at.asc(),
        )
        .limit(1)
        .with_for_update()
    )
    if active_op is not None:
        return _coalesce_existing(
            session,
            active_op,
            account_id=account_id,
            entity_key=entity_key,
            op_type=op_type,
            desired_state=desired_state,
        )
    initial_desired = dict(desired_state)
    initial_desired.setdefault("revision", 1)
    op = RemoteOperation(
        account_id=account_id,
        entity_key=entity_key,
        op_type=op_type,
        desired_state=initial_desired,
        status=RemoteOperationStatus.PENDING.value,
        idempotency_key=idempotency_key,
    )
    if idempotency_key:
        try:
            with session.begin_nested():
                session.add(op)
                session.flush()
        except IntegrityError:
            existing = session.scalar(
                select(RemoteOperation)
                .where(RemoteOperation.idempotency_key == idempotency_key)
                .limit(1)
                .with_for_update()
            )
            if existing is None:
                raise
            return _coalesce_existing(
                session,
                existing,
                account_id=account_id,
                entity_key=entity_key,
                op_type=op_type,
                desired_state=desired_state,
            )
    else:
        session.add(op)
        session.flush()
    emit_event(
        session,
        event_type=OutboxEventType.REMOTE_OPERATION_UPDATED.value,
        account_id=account_id,
        payload={"operation_id": str(op.id), "status": op.status, "op_type": op_type},
    )
    return op


def _settle_message_intent_revision(session: Session, op: RemoteOperation) -> None:
    if not hasattr(session, "get"):
        return
    desired = op.desired_state or {}
    intent_rev = desired.get("intent_revision")
    if not isinstance(intent_rev, int) or intent_rev <= 0:
        return
    msg: Message | None = None
    mid_raw = desired.get("message_id")
    if mid_raw:
        try:
            msg = session.get(Message, uuid.UUID(str(mid_raw)))
        except ValueError:
            msg = None
    if msg is None and desired.get("remote_id") and hasattr(session, "scalar"):
        msg = session.scalar(
            select(Message)
            .where(
                Message.account_id == op.account_id,
                Message.remote_id == str(desired["remote_id"]),
            )
            .limit(1)
        )
    if msg is not None:
        current = int(getattr(msg, "settled_intent_revision", 0) or 0)
        if intent_rev > current:
            msg.settled_intent_revision = intent_rev


def mark_remote_operation(
    session: Session,
    op: RemoteOperation,
    *,
    status: RemoteOperationStatus,
    error: StructuredFailure | BaseException | str | None = None,
    next_attempt_at: datetime | None = None,
    expected_revision: int | None = None,
) -> bool:
    if status == RemoteOperationStatus.DONE and expected_revision is not None:
        current_revision = int((op.desired_state or {}).get("revision") or 0)
        if current_revision != int(expected_revision):
            op.status = RemoteOperationStatus.PENDING.value
            op.updated_at = datetime.now(timezone.utc)
            op.next_attempt_at = None
            emit_event(
                session,
                event_type=OutboxEventType.REMOTE_OPERATION_UPDATED.value,
                account_id=op.account_id,
                payload={
                    "operation_id": str(op.id),
                    "status": op.status,
                    "revision": current_revision,
                },
            )
            session.flush()
            return False
    op.status = status.value
    op.updated_at = datetime.now(timezone.utc)
    op.next_attempt_at = next_attempt_at
    if status in (RemoteOperationStatus.DONE, RemoteOperationStatus.IN_PROGRESS):
        op.last_error = None
    elif error:
        if isinstance(error, StructuredFailure):
            op.last_error = error.format()[:2000]
        elif isinstance(error, BaseException):
            op.last_error = StructuredFailure.from_exception(error).format()[:2000]
        else:
            op.last_error = redact(error[:2000])
    if status == RemoteOperationStatus.IN_PROGRESS:
        op.attempts = int(op.attempts) + 1
    elif status == RemoteOperationStatus.DONE:
        _settle_message_intent_revision(session, op)
    emit_event(
        session,
        event_type=OutboxEventType.REMOTE_OPERATION_UPDATED.value,
        account_id=op.account_id,
        payload={"operation_id": str(op.id), "status": op.status},
    )
    session.flush()
    return True


def reclaim_stale_in_progress(
    session: Session,
    *,
    older_than: timedelta = timedelta(minutes=15),
    limit: int = 100,
    now: datetime | None = None,
) -> int:
    now = now or datetime.now(timezone.utc)
    cutoff = now - older_than
    rows = list(
        session.scalars(
            select(RemoteOperation)
            .where(RemoteOperation.status == RemoteOperationStatus.IN_PROGRESS.value)
            .where(RemoteOperation.op_type.in_(sorted(IDEMPOTENT_REPLAY_OP_TYPES)))
            .where(
                or_(
                    RemoteOperation.last_error.is_(None),
                    ~RemoteOperation.last_error.startswith(OUTCOME_UNKNOWN_MARKER),
                )
            )
            .where(RemoteOperation.updated_at < cutoff)
            .order_by(RemoteOperation.updated_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).all()
    )
    suffix = "|reclaimed_stale_in_progress"
    for op in rows:
        op.status = RemoteOperationStatus.PENDING.value
        op.next_attempt_at = None
        op.updated_at = now
        base_err = (op.last_error or "")[:1800]
        op.last_error = (
            base_err if base_err.endswith(suffix) else (base_err + suffix)[:2000]
        )
        emit_event(
            session,
            event_type=OutboxEventType.REMOTE_OPERATION_UPDATED.value,
            account_id=op.account_id,
            payload={
                "operation_id": str(op.id),
                "status": op.status,
                "reclaimed": True,
            },
        )
    session.flush()
    return len(rows)
