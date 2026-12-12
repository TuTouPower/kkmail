from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from mail_core.db.session import get_session_factory
from mail_core.mail.application.queries import MessageDetail, get_message_detail
from mail_core.mail.domain.archive import transition_archive_state
from mail_core.mail.domain.enums import ArchiveState, ExecutionOrigin, JobType
from mail_core.mail.storage.models import Message
from mail_core.sync.jobs import enqueue_job


class MessageHasNoProviderRemoteId(ValueError):
    pass


class MessageArchiveStateUnavailable(ValueError):
    pass


class MessageBodyAlreadyArchived(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SyncBodyResult:
    message_id: UUID
    job_id: UUID | None
    status: str


def get_message_detail_with_archive_status(
    session: Session, message_id: UUID
) -> tuple[MessageDetail, bool | None] | None:
    detail = get_message_detail(session, message_id)
    if detail is None:
        return None
    msg = session.get(Message, message_id)
    if msg is None:
        return None
    return (
        detail,
        True if msg.archive_state == ArchiveState.ARCHIVE_COMPLETE.value else False,
    )


def _archive_state_value(message: Message) -> ArchiveState:
    raw = message.archive_state
    if raw is None:
        raw = ArchiveState.METADATA_SYNCED.value
    try:
        return ArchiveState(raw)
    except ValueError as exc:
        raise MessageArchiveStateUnavailable(
            f"message archive state is unavailable: unknown state {raw!r}"
        ) from exc


def sync_message_body(message_id: UUID) -> SyncBodyResult | None:
    Session = get_session_factory()
    with Session() as session:
        message = session.get(Message, message_id, with_for_update=True)
        if message is None:
            return None
        if not message.remote_id or not message.remote_id.strip():
            raise MessageHasNoProviderRemoteId(
                "message has no verified provider remote id"
            )
        state_value = _archive_state_value(message)
        if state_value is ArchiveState.ARCHIVE_COMPLETE:
            return SyncBodyResult(message_id=message_id, job_id=None, status="complete")
        from mail_core.blobs.archive import is_archive_in_progress

        if state_value is ArchiveState.ARCHIVE_IN_PROGRESS or is_archive_in_progress(
            message_id
        ):
            return SyncBodyResult(
                message_id=message_id, job_id=None, status="in_progress"
            )
        message.archive_state = transition_archive_state(
            message.archive_state, ArchiveState.ARCHIVE_PENDING
        )
        message.archive_error = None
        message.updated_at = datetime.now(timezone.utc)
        job = enqueue_job(
            session,
            job_type=JobType.ARCHIVE_MIME_BATCH.value,
            execution_origin=ExecutionOrigin.FOREGROUND,
            account_id=message.account_id,
            payload={"message_id": str(message_id), "batch_size": 1},
            priority=10,
            dedupe_key=f"archive_msg:{message_id}",
        )
        session.commit()
        return SyncBodyResult(message_id=message_id, job_id=job.id, status="queued")
