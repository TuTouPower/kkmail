"""Reconcile remote operations whose batch outcome was unknown (t108).

A batch exception can leave a move/trash row IN_PROGRESS with
``remote_outcome_unknown``: the remote side effect may or may not have landed.
Blind replay is unsafe, but leaving the row forever is not convergence either.

This consumer runs under the account push lease, after a grace window in which
the normal inbound sync can observe a successful move (new remote identity or
source location removed) and after which unchanged local state is evidence the
operation did not land. It resolves each row against local authoritative sync
state — never by re-dispatching the original move blindly:

- target already reflected locally (new remote_id / target location / source
  location gone, or the message itself is gone) -> DONE;
- local source state is unchanged after the grace window -> PENDING retry.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from mail_core.mail.application.remote_ops import mark_remote_operation
from mail_core.mail.domain.enums import RemoteOperationStatus
from mail_core.mail.storage.models import Folder, Message, MessageLocation, RemoteOperation
from mail_core.providers.remote_writeback import OP_TRASH, normalize_op_type

#: How long an unknown outcome waits for inbound sync before local state is
#: treated as settled evidence. Mirrors the stale-claim window.
UNKNOWN_RECONCILE_AFTER = timedelta(minutes=15)

_RECONCILE_OP_TYPES = ("move", "trash")


def _resolve_local_outcome(
    session: Session,
    *,
    account_id: uuid.UUID,
    op: RemoteOperation,
) -> RemoteOperationStatus | None:
    desired = dict(op.desired_state or {})
    source_remote_id = str(desired.get("remote_id") or "").strip()
    if not source_remote_id:
        return RemoteOperationStatus.FAILED
    op_type = normalize_op_type(op.op_type)
    message = session.scalar(
        select(Message).where(
            Message.account_id == account_id,
            Message.remote_id == source_remote_id,
        )
    )
    if message is None:
        # The remote identity is authoritative and no longer resolves locally:
        # either the inbound sync already applied the new identity, or a
        # local-first trash deleted the row. There is no local row to diverge
        # from the remote.
        return RemoteOperationStatus.DONE

    target_remote_folder = (
        str(desired.get("dest_folder_remote_id") or "").strip()
        if op_type != OP_TRASH
        else str(desired.get("trash_folder_remote_id") or "Trash").strip()
    )
    target_folder = session.scalar(
        select(Folder).where(
            Folder.account_id == account_id,
            Folder.remote_id == target_remote_folder,
        )
    )
    if target_folder is not None and session.scalar(
        select(MessageLocation.id).where(
            MessageLocation.message_id == message.id,
            MessageLocation.folder_id == target_folder.id,
        )
    ) is not None:
        return RemoteOperationStatus.DONE

    source_remote_folder = str(desired.get("folder_remote_id") or "").strip()
    source_folder = session.scalar(
        select(Folder).where(
            Folder.account_id == account_id,
            Folder.remote_id == source_remote_folder,
        )
    )
    if source_folder is not None and session.scalar(
        select(MessageLocation.id).where(
            MessageLocation.message_id == message.id,
            MessageLocation.folder_id == source_folder.id,
        )
    ) is None:
        return RemoteOperationStatus.DONE

    # Inbound sync had a full grace window to reflect a landed move; unchanged
    # local state means the operation did not land and is safe to retry.
    return RemoteOperationStatus.PENDING


def reconcile_unknown_remote_operations(
    session: Session,
    *,
    account_id: uuid.UUID,
    now: datetime | None = None,
    older_than: timedelta = UNKNOWN_RECONCILE_AFTER,
) -> int:
    """Resolve stale IN_PROGRESS move/trash rows; returns the number changed."""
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
            mark_remote_operation(session, op, status=RemoteOperationStatus.DONE, next_attempt_at=None)
        elif outcome is RemoteOperationStatus.PENDING:
            mark_remote_operation(session, op, status=RemoteOperationStatus.PENDING, next_attempt_at=None)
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
