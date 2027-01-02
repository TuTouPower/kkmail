"""ORM metadata: persistent mail, local drafts and sender outcomes.

Transient coordination state (worker jobs, leases, sync plans/targets/runs,
outbox, quota reservations, patrol rows, thread tables, 1:1 side tables) is
gone: coordination lives in the in-process AccountCoordinator, sync plans in
SyncPlanTracker, events in the in-memory bus ring, and per-message/per-folder
state is inlined on its owner table.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from mail_core.db.base import Base
from mail_core.mail.domain.enums import (
    ArchiveState,
    ConnectivityState,
    CredentialState,
    FolderRemoteState,
    SyncActivity,
)


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class AccountGroup(Base):
    __tablename__ = "account_groups"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=_uuid
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    color: Mapped[Optional[str]] = mapped_column(String(32))
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CredentialSecret(Base):
    __tablename__ = "credential_secrets"

    ref: Mapped[str] = mapped_column(String(512), primary_key=True)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False)
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class AuthCredential(Base):
    __tablename__ = "auth_credentials"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default="default")
    login_password_hash: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True
    )
    session_epoch: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        Index("ix_accounts_group_id", "group_id"),
        Index("uq_accounts_email_lower", text("lower(email)"), unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=_uuid
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[Optional[str]] = mapped_column(String(255))
    credential_ref: Mapped[Optional[str]] = mapped_column(String(512))
    group_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("account_groups.id", ondelete="SET NULL")
    )
    master_order: Mapped[Optional[int]] = mapped_column(Integer)
    group_order: Mapped[Optional[int]] = mapped_column(Integer)
    sync_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    credential_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default=text(f"'{CredentialState.VALID.value}'"),
    )
    connectivity_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        server_default=text(f"'{ConnectivityState.CONNECTED.value}'"),
    )
    sync_activity: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text(f"'{SyncActivity.IDLE.value}'")
    )
    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    label_backfill_completed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True)
    )
    label_backfill_version: Mapped[Optional[int]] = mapped_column(Integer)


class AccountAlias(Base):
    """Normalized recipient alias per account (successor of accounts.recipient_addresses)."""

    __tablename__ = "account_aliases"
    __table_args__ = (
        UniqueConstraint(
            "account_id", "alias_email", name="uq_account_aliases_account_email"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=_uuid
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    alias_email: Mapped[str] = mapped_column(String(320), nullable=False)
    source: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'legacy_recipient_addresses'")
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class Folder(Base):
    __tablename__ = "folders"
    __table_args__ = (
        UniqueConstraint("account_id", "remote_id", name="uq_folders_account_remote"),
        CheckConstraint(
            "remote_state IN ('active', 'missing')", name="ck_folders_remote_state"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=_uuid
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    remote_id: Mapped[str] = mapped_column(String(512), nullable=False)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'other'")
    )
    kind: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'container'")
    )
    parent_remote_id: Mapped[Optional[str]] = mapped_column(String(512))
    selectable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    remote_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=FolderRemoteState.ACTIVE.value,
        server_default=text(f"'{FolderRemoteState.ACTIVE.value}'"),
    )
    # Lightweight patrol snapshot inlined from folder_patrol_status (t0243 choice:
    # folders owns it because patrol state is per-folder, not per-checkpoint):
    # {"status": {...}|null, "last_probe_at": iso|null, "last_probe_failures": int}
    last_patrol_status: Mapped[Optional[dict[str, Any]]] = mapped_column(
        JSONB, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


def active_folder_clause() -> Any:
    return Folder.remote_state == FolderRemoteState.ACTIVE.value


def syncable_folder_clauses() -> tuple[Any, ...]:
    return (
        Folder.kind == "container",
        Folder.selectable.is_(True),
        Folder.remote_state == FolderRemoteState.ACTIVE.value,
    )


class MessageBlob(Base):
    __tablename__ = "message_blobs"
    __table_args__ = (
        UniqueConstraint(
            "content_sha256", "key_version", name="uq_message_blobs_hash_key"
        ),
        CheckConstraint(
            "ref_count >= 0", name="ck_message_blobs_ref_count_nonnegative"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=_uuid
    )
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    key_version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    ref_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1")
    )
    gc_eligible_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("account_id", "remote_id", name="uq_messages_account_remote"),
        Index(
            "ix_messages_codes_pending",
            text("code_dirty DESC"),
            text("sort_time DESC NULLS LAST"),
            text("id DESC"),
            postgresql_where=text("has_code IS NULL AND scan_eligible IS TRUE"),
        ),
        Index("ix_messages_codes_time", text("sort_time DESC NULLS LAST"), text("id DESC"),
              postgresql_where=text("has_code IS TRUE")),
        Index("ix_messages_account_sort", "account_id", "sort_time"),
        Index("ix_messages_sort_id", "sort_time", "id"),
        Index("ix_messages_account_internet_id", "account_id", "internet_message_id"),
        CheckConstraint(
            "archive_state IN ("
            + ", ".join((f"'{state.value}'" for state in ArchiveState))
            + ")",
            name="ck_messages_archive_state_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=_uuid
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    remote_id: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    has_code: Mapped[Optional[bool]] = mapped_column(Boolean)
    code_dirty: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    scan_eligible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    internet_message_id: Mapped[Optional[str]] = mapped_column(String(998))
    subject: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    from_address: Mapped[str] = mapped_column(
        String(320), nullable=False, default="", server_default=text("''")
    )
    from_name: Mapped[Optional[str]] = mapped_column(String(255))
    to_addresses: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    cc_addresses: Mapped[list[Any]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    sort_time: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_read: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    is_flagged: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    has_attachments: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    snippet: Mapped[Optional[str]] = mapped_column(Text)
    preview_text: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    intent_revision: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    settled_intent_revision: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    size_bytes: Mapped[Optional[int]] = mapped_column(BigInteger)
    # Inlined 1:1 relations (t0243): raw MIME blob link, per-message remote
    # image allowance, and lightweight archive state formerly in side tables.
    raw_blob_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("message_blobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    remote_images_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    archive_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=ArchiveState.METADATA_SYNCED.value,
        server_default=text(f"'{ArchiveState.METADATA_SYNCED.value}'"),
    )
    archive_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class MessageLocation(Base):
    __tablename__ = "message_locations"
    __table_args__ = (
        UniqueConstraint("message_id", "folder_id", name="uq_message_locations"),
        Index("ix_message_locations_folder_id", "folder_id"),
        Index("ix_message_locations_folder_message", "folder_id", "message_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=_uuid
    )
    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
    )
    folder_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("folders.id", ondelete="CASCADE"), nullable=False
    )
    uid: Mapped[Optional[int]] = mapped_column(BigInteger)


class MessageBody(Base):
    __tablename__ = "message_bodies"
    __table_args__ = (
        Index("ix_message_bodies_link_0", text("(reply_link ->> 0)"), postgresql_using="hash"),
        Index("ix_message_bodies_link_1", text("(reply_link ->> 1)"), postgresql_using="hash"),
        Index("ix_message_bodies_pending", "message_id", postgresql_where=text("reply_link IS NULL")),
    )

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        primary_key=True,
    )
    text_plain: Mapped[Optional[str]] = mapped_column(Text)
    text_html: Mapped[Optional[str]] = mapped_column(Text)
    reply_link: Mapped[Optional[list]] = mapped_column(JSONB)
    parse_error: Mapped[Optional[str]] = mapped_column(Text)
    color_scheme_hint: Mapped[Optional[str]] = mapped_column(String(16))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Attachment(Base):
    __tablename__ = "attachments"
    __table_args__ = (
        Index("ix_attachments_message_id", "message_id"),
        UniqueConstraint("message_id", "part_id", name="uq_attachments_message_part"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=_uuid
    )
    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
    )
    blob_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("message_blobs.id", ondelete="SET NULL")
    )
    part_id: Mapped[Optional[str]] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    content_type: Mapped[Optional[str]] = mapped_column(String(255))
    size_bytes: Mapped[Optional[int]] = mapped_column(BigInteger)
    content_id: Mapped[Optional[str]] = mapped_column(String(255))
    is_inline: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )


class SyncCheckpoint(Base):
    __tablename__ = "sync_checkpoints"

    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        primary_key=True,
    )
    folder_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="CASCADE"),
        primary_key=True,
    )
    cursor: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    uidvalidity: Mapped[Optional[int]] = mapped_column(BigInteger)
    modseq: Mapped[Optional[int]] = mapped_column(BigInteger)
    history_id: Mapped[Optional[str]] = mapped_column(String(128))
    delta_link: Mapped[Optional[str]] = mapped_column(Text)
    full_scan_complete: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    fencing_token: Mapped[int] = mapped_column(
        BigInteger, nullable=False, server_default=text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_delta_settled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True)
    )
    last_reconciled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True)
    )
    last_delta_data_settled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True)
    )


class RemoteOperation(Base):
    __tablename__ = "remote_operations"
    __table_args__ = (
        Index("ix_remote_operations_pending", "account_id", "status", "entity_key"),
        Index("ix_remote_operations_retry", "account_id", "status", "next_attempt_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=_uuid
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    entity_key: Mapped[str] = mapped_column(String(512), nullable=False)
    op_type: Mapped[str] = mapped_column(String(64), nullable=False)
    desired_state: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text("'pending'")
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class FolderStats(Base):
    __tablename__ = "folder_stats"

    folder_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="CASCADE"),
        primary_key=True,
    )
    total_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    unread_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


_MESSAGE_SEARCH_DOCUMENT_SQL = (
    "setweight(to_tsvector('simple', coalesce(subject, '')), 'A') || "
    "setweight(to_tsvector('simple', coalesce(from_text, '') || ' ' || coalesce(to_text, '')), 'B') || "
    "setweight(to_tsvector('simple', coalesce(body_text, '')), 'C')"
)


class MessageSearch(Base):
    __tablename__ = "message_search"
    __table_args__ = (
        Index("ix_message_search_account", "account_id"),
        Index(
            "ix_message_search_subject_trgm",
            "subject",
            postgresql_using="gin",
            postgresql_ops={"subject": "public.gin_trgm_ops"},
        ),
        Index(
            "ix_message_search_from_text_trgm",
            "from_text",
            postgresql_using="gin",
            postgresql_ops={"from_text": "public.gin_trgm_ops"},
        ),
        Index(
            "ix_message_search_to_text_trgm",
            "to_text",
            postgresql_using="gin",
            postgresql_ops={"to_text": "public.gin_trgm_ops"},
        ),
        Index("ix_message_search_document", "document", postgresql_using="gin"),
    )

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        primary_key=True,
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    subject: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    from_text: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    to_text: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    body_text: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("''")
    )
    document: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(_MESSAGE_SEARCH_DOCUMENT_SQL, persisted=True),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SenderRemoteImageAllow(Base):
    __tablename__ = "sender_remote_image_allows"
    __table_args__ = (
        UniqueConstraint(
            "from_address", name="uq_sender_remote_image_allows_from_address"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=_uuid
    )
    from_address: Mapped[str] = mapped_column(String(320), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class OutgoingMessage(Base):
    """Local-only draft. Recipient lists never become account aliases."""
    __tablename__ = "outgoing_messages"
    __table_args__ = (
        Index("ix_outgoing_visible_page", "updated_at", "id",
              postgresql_where=text("state <> 'accepted'")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[dict] = mapped_column(JSONB, nullable=False)
    refused: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class OutgoingFile(Base):
    __tablename__ = "outgoing_files"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    draft_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("outgoing_messages.id", ondelete="CASCADE"), index=True
    )
    blob_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("message_blobs.id"), index=True)
    plain_size: Mapped[int] = mapped_column(Integer, nullable=False)
