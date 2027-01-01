from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from mail_core.mail.storage.models import Message, SenderRemoteImageAllow

_EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$"
)


class InvalidSenderEmailError(ValueError):
    pass


def normalize_sender_email(address: str | None) -> str:
    if not address or not isinstance(address, str):
        raise InvalidSenderEmailError("Sender address is required")
    if any((ord(c) < 32 or ord(c) == 127 for c in address)):
        raise InvalidSenderEmailError(
            "Sender address contains illegal control characters"
        )
    trimmed = address.strip()
    if not trimmed:
        raise InvalidSenderEmailError(
            "Sender address cannot be empty or whitespace only"
        )
    if len(trimmed) > 320:
        raise InvalidSenderEmailError(
            "Sender address exceeds maximum length of 320 characters"
        )
    if "," in trimmed or ";" in trimmed:
        raise InvalidSenderEmailError(
            "Multiple addresses are not supported in sender allowlist"
        )
    if "<" in trimmed or ">" in trimmed:
        raise InvalidSenderEmailError(
            "Sender address must be a raw email, not display text with angle brackets"
        )
    lower = trimmed.lower()
    if lower.count("@") != 1:
        raise InvalidSenderEmailError("Sender address must contain exactly one '@'")
    local_part, _, domain_part = lower.partition("@")
    if not local_part or not domain_part:
        raise InvalidSenderEmailError("Sender address must contain exactly one '@'")
    if local_part.startswith(".") or local_part.endswith(".") or ".." in local_part:
        raise InvalidSenderEmailError(
            "Local part cannot start/end with dot or contain consecutive dots"
        )
    if domain_part.startswith(".") or domain_part.endswith(".") or ".." in domain_part:
        raise InvalidSenderEmailError(
            "Domain part cannot start/end with dot or contain consecutive dots"
        )
    if not _EMAIL_REGEX.match(lower):
        raise InvalidSenderEmailError(f"Invalid email address format: {address!r}")
    return lower


@dataclass(frozen=True)
class RemoteImageAuthorization:
    message_allowed: bool
    sender_allowed: bool

    @property
    def allowed(self) -> bool:
        return self.message_allowed or self.sender_allowed


def remote_image_authorization(
    session: Session, message_id: uuid.UUID, from_address: str | None
) -> RemoteImageAuthorization:
    msg = session.get(Message, message_id)
    message_allowed = bool(msg is not None and msg.remote_images_allowed)
    sender_allowed = False
    if from_address:
        try:
            norm_addr = normalize_sender_email(from_address)
            sender_allowed = (
                session.scalar(
                    select(SenderRemoteImageAllow.id).where(
                        SenderRemoteImageAllow.from_address == norm_addr
                    )
                )
                is not None
            )
        except InvalidSenderEmailError:
            pass
    return RemoteImageAuthorization(
        message_allowed=message_allowed, sender_allowed=sender_allowed
    )


def is_remote_images_allowed(
    session: Session, message_id: uuid.UUID, from_address: str | None
) -> bool:
    return remote_image_authorization(session, message_id, from_address).allowed


def allow_message_remote_images(session: Session, message_id: uuid.UUID) -> bool:
    msg = session.get(Message, message_id)
    if msg is None:
        raise LookupError(f"Message {message_id} not found")
    msg.remote_images_allowed = True
    session.flush()
    return True


def allow_sender_remote_images(
    session: Session, from_address: str
) -> SenderRemoteImageAllow:
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    norm_addr = normalize_sender_email(from_address)
    stmt = (
        pg_insert(SenderRemoteImageAllow)
        .values(from_address=norm_addr)
        .on_conflict_do_nothing(index_elements=["from_address"])
    )
    session.execute(stmt)
    session.flush()
    record = session.scalar(
        select(SenderRemoteImageAllow).where(
            SenderRemoteImageAllow.from_address == norm_addr
        )
    )
    assert record is not None
    return record


def list_allowed_senders(session: Session) -> list[SenderRemoteImageAllow]:
    return list(
        session.scalars(
            select(SenderRemoteImageAllow).order_by(
                SenderRemoteImageAllow.created_at.desc()
            )
        ).all()
    )


def remove_allowed_sender(session: Session, sender_id: uuid.UUID) -> bool:
    record = session.get(SenderRemoteImageAllow, sender_id)
    if record is None:
        return False
    session.delete(record)
    session.flush()
    return True
