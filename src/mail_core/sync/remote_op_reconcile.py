from __future__ import annotations
import uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from mail_core.mail.application.remote_ops import mark_remote_operation
from mail_core.mail.domain.enums import RemoteOperationStatus
from mail_core.mail.storage.models import (
    Folder,
    Message,
    MessageLocation,
    RemoteOperation,
)
from mail_core.providers.remote_writeback import OP_TRASH, normalize_op_type

UNKNOWN_RECONCILE_AFTER = timedelta(minutes=15)
_RECONCILE_OP_TYPES = ("move", "trash")


def _resolve_local_outcome(
    session: Session, *, account_id: uuid.UUID, op: RemoteOperation
) -> RemoteOperationStatus | None:
    desired = dict(op.desired_state or {})
    source_remote_id = str(desired.get("remote_id") or "").strip()
    if not source_remote_id:
        return RemoteOperationStatus.FAILED
    op_type = normalize_op_type(op.op_type)
    message = session.scalar(
        select(Message).where(
            Message.account_id == account_id, Message.remote_id == source_remote_id
        )
    )
    if message is None:
        return RemoteOperationStatus.DONE
    target_remote_folder = (
        str(desired.get("dest_folder_remote_id") or "").strip()
        if op_type != OP_TRASH
        else str(desired.get("trash_folder_remote_id") or "Trash").strip()
    )
    target_folder = session.scalar(
        select(Folder).where(
            Folder.account_id == account_id, Folder.remote_id == target_remote_folder
        )
    )
    if (
        target_folder is not None
        and session.scalar(
            select(MessageLocation.id).where(
                MessageLocation.message_id == message.id,
                MessageLocation.folder_id == target_folder.id,
            )
        )
        is not None
    ):
        return RemoteOperationStatus.DONE
    source_remote_folder = str(desired.get("folder_remote_id") or "").strip()
    source_folder = session.scalar(
        select(Folder).where(
            Folder.account_id == account_id, Folder.remote_id == source_remote_folder
        )
    )
    if (
        source_folder is not None
        and session.scalar(
            select(MessageLocation.id).where(
                MessageLocation.message_id == message.id,
                MessageLocation.folder_id == source_folder.id,
            )
        )
        is None
    ):
        return RemoteOperationStatus.DONE
    return RemoteOperationStatus.PENDING


def reconcile_unknown_remote_operations(
    session: Session,
    *,
    account_id: uuid.UUID,
    now: datetime | None = None,
    older_than: timedelta = UNKNOWN_RECONCILE_AFTER,
) -> int:
    cutoff = (now or datetime.now(timezone.utc)) - older_than
    rows = list(
        session.scalars(
            select(RemoteOperation)
            .where(RemoteOperation.account_id == account_id)
            .where(RemoteOperation.status == RemoteOperationStatus.IN_PROGRESS.value)
            .where(RemoteOperation.op_type.in_(_RECONCILE_OP_TYPES))
            .where(RemoteOperation.updated_at < cutoff)
            .order_by(RemoteOperation.updated_at.asc())
            .with_for_update(skip_locked=True)
        ).all()
    )
    if not rows:
        return 0
    for op in rows:
        outcome = _resolve_local_outcome(session, account_id=account_id, op=op)
        if outcome is RemoteOperationStatus.DONE:
            mark_remote_operation(
                session, op, status=RemoteOperationStatus.DONE, next_attempt_at=None
            )
        elif outcome is RemoteOperationStatus.PENDING:
            mark_remote_operation(
                session, op, status=RemoteOperationStatus.PENDING, next_attempt_at=None
            )
            op.last_error = None
        elif outcome is RemoteOperationStatus.FAILED:
            mark_remote_operation(
                session,
                op,
                status=RemoteOperationStatus.FAILED,
                error="remote operation has no source identity",
            )
    session.flush()
    return len(rows)
