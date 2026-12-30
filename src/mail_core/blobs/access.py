from __future__ import annotations
import re
import uuid
from typing import BinaryIO
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from sqlalchemy.orm import Session
from mail_core.blobs.store import BlobStore, InvalidBlobDigest
from mail_core.mail.storage.models import Attachment, MessageBlob

_HEX64 = re.compile("^[0-9a-f]{64}$")


class AttachmentAccessError(LookupError):
    pass


class PathTraversalRejected(ValueError):
    pass


def assert_not_path_param(value: str) -> None:
    if not value or value.strip() != value:
        raise PathTraversalRejected("empty or padded attachment id")
    if any((ch in value for ch in ("/", "\\", "..", "\x00"))):
        raise PathTraversalRejected("path-shaped attachment id rejected")
    if value.startswith(".") or ":" in value:
        raise PathTraversalRejected("path-shaped attachment id rejected")


def parse_attachment_id(raw: str) -> uuid.UUID:
    assert_not_path_param(raw)
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise PathTraversalRejected("attachment id must be a UUID") from exc


def validate_content_digest(digest: str) -> str:
    d = (digest or "").lower().strip()
    if not _HEX64.match(d):
        raise InvalidBlobDigest("content digest must be 64 hex chars")
    return d


@dataclass(frozen=True, slots=True)
class AttachmentPayload:
    attachment_id: uuid.UUID
    message_id: uuid.UUID
    filename: str
    content_type: str | None
    size_bytes: int | None
    content_sha256: str
    is_inline: bool
    open_file: Callable[[], BinaryIO]
    open_stream: Callable[[], Iterator[bytes]]


def resolve_attachment_bytes(
    session: Session, attachment_id: uuid.UUID, *, store: BlobStore
) -> AttachmentPayload:
    att = session.get(Attachment, attachment_id)
    if att is None:
        raise AttachmentAccessError("attachment not found")
    if att.blob_id is None:
        raise AttachmentAccessError("attachment blob not archived yet")
    blob = session.get(MessageBlob, att.blob_id)
    if blob is None:
        raise AttachmentAccessError("blob record missing")
    try:
        digest = validate_content_digest(blob.content_sha256)
    except InvalidBlobDigest as exc:
        raise AttachmentAccessError("attachment blob is unavailable") from exc
    path = store.path_for(digest)
    if not path.is_file():
        raise AttachmentAccessError("attachment blob missing on disk")
    return AttachmentPayload(
        attachment_id=att.id,
        message_id=att.message_id,
        filename=att.filename,
        content_type=att.content_type,
        size_bytes=att.size_bytes,
        content_sha256=digest,
        is_inline=att.is_inline,
        open_file=lambda: store.open_verified(digest),
        open_stream=lambda: store.iter_plaintext_verified(digest),
    )


def is_valid_image_magic(first_chunk: bytes, mime: str | None) -> bool:
    if not first_chunk or not mime:
        return False
    m = mime.strip().lower()
    if m == "image/png":
        return first_chunk.startswith(b"\x89PNG\r\n\x1a\n")
    if m == "image/jpeg":
        return first_chunk.startswith(b"\xff\xd8\xff")
    if m == "image/gif":
        return first_chunk.startswith(b"GIF87a") or first_chunk.startswith(b"GIF89a")
    if m == "image/webp":
        return (
            len(first_chunk) >= 12
            and first_chunk.startswith(b"RIFF")
            and (first_chunk[8:12] == b"WEBP")
        )
    return False
