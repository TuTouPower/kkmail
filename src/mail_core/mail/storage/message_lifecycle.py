from __future__ import annotations
from mail_core.realtime.events import emit_event
import uuid
from sqlalchemy import exists, select
from sqlalchemy.orm import Session
from mail_core.mail.domain.enums import OutboxEventType
from mail_core.mail.domain.folder_views import CONTAINER, VIEW
from mail_core.mail.storage.models import Folder, Message, MessageLocation


def remaining_locations(
    session: Session, message_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[tuple[uuid.UUID, str]]]:
    if not message_ids:
        return {}
    rows = session.execute(
        select(MessageLocation.message_id, MessageLocation.folder_id, Folder.kind)
        .join(Folder, Folder.id == MessageLocation.folder_id)
        .where(MessageLocation.message_id.in_(message_ids))
    ).all()
    out: dict[uuid.UUID, list[tuple[uuid.UUID, str]]] = {}
    for message_id, folder_id, kind in rows:
        out.setdefault(message_id, []).append((folder_id, kind))
    return out


def has_physical_location(locations: list[tuple[uuid.UUID, str]]) -> bool:
    return any((kind != VIEW for _folder_id, kind in locations))


def delete_messages_and_emit_removed(
    session: Session, *, account_id: uuid.UUID, messages: list[Message]
) -> set[uuid.UUID]:
    if not messages:
        return set()
    message_ids = [message.id for message in messages]
    locations = list(
        session.scalars(
            select(MessageLocation).where(MessageLocation.message_id.in_(message_ids))
        )
    )
    affected = {location.folder_id for location in locations}
    for location in locations:
        session.delete(location)
    for message in messages:
        emit_event(
            session,
            event_type=OutboxEventType.MESSAGE_REMOVED.value,
            account_id=account_id,
            payload={"message_id": str(message.id), "remote_id": message.remote_id},
        )
        session.delete(message)
    return affected


def delete_message_and_emit_removed(
    session: Session, *, account_id: uuid.UUID, message: Message
) -> set[uuid.UUID]:
    return delete_messages_and_emit_removed(
        session, account_id=account_id, messages=[message]
    )


def cleanup_view_only_messages(
    session: Session, *, account_id: uuid.UUID
) -> tuple[int, set[uuid.UUID]]:
    session.flush()

    def _location_exists(kind: str):
        return exists(
            select(1)
            .select_from(MessageLocation)
            .join(Folder, Folder.id == MessageLocation.folder_id)
            .where(
                MessageLocation.message_id == Message.id,
                Folder.account_id == account_id,
                Folder.kind == kind,
            )
        )

    orphans = list(
        session.scalars(
            select(Message).where(
                Message.account_id == account_id,
                _location_exists(VIEW),
                ~_location_exists(CONTAINER),
            )
        )
    )
    if not orphans:
        return (0, set())
    affected = delete_messages_and_emit_removed(
        session, account_id=account_id, messages=orphans
    )
    return (len(orphans), affected)
