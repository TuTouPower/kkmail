"""SQLAlchemy ORM models for mail-core (architecture §10)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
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
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from mail_core.db.base import Base
from mail_core.mail.domain.enums import (
    ArchiveState,
    ConnectivityState,
    CredentialState,
    FolderRemoteState,
    SyncActivity,
    normalize_execution_origin,
)


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class AccountGroup(Base):
    """Sidebar account groups (minimal)."""

    __tablename__ = "account_groups"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    color: Mapped[Optional[str]] = mapped_column(String(32))
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CredentialSecret(Base):
    """Provider credentials (OAuth tokens / IMAP passwords), AES-GCM encrypted at rest.

    Key = HKDF(blob key[key_version], info="kkmail/credential-store/v1"); AAD = ref.
    """

    __tablename__ = "credential_secrets"

    ref: Mapped[str] = mapped_column(String(512), primary_key=True)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False)
    nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AppSetting(Base):
    """Non-secret app settings (never store passwords/tokens here)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AuthCredential(Base):
    """System authentication credential store (Plan A)."""

    __tablename__ = "auth_credentials"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default="default")
    login_password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    session_epoch: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        Index("ix_accounts_group_id", "group_id"),
        Index("uq_accounts_email_lower", text("lower(email)"), unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[Optional[str]] = mapped_column(String(255))
    # Opaque reference into OS Keychain / KMS — never store raw secrets here.
    credential_ref: Mapped[Optional[str]] = mapped_column(String(512))
    group_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("account_groups.id", ondelete="SET NULL")
    )
    master_order: Mapped[Optional[int]] = mapped_column(Integer)
    group_order: Mapped[Optional[int]] = mapped_column(Integer)
    sync_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    credential_state: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text(f"'{CredentialState.VALID.value}'")
    )
    connectivity_state: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text(f"'{ConnectivityState.CONNECTED.value}'")
    )
    sync_activity: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default=text(f"'{SyncActivity.IDLE.value}'")
    )
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    recipient_addresses: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    label_backfill_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # Algorithm version of the completed backfill; NULL (and any value other
    # than the runtime constant) means incomplete and eligible for rerun.
    label_backfill_version: Mapped[Optional[int]] = mapped_column(Integer)


class Folder(Base):
    __tablename__ = "folders"
    __table_args__ = (
        UniqueConstraint("account_id", "remote_id", name="uq_folders_account_remote"),
        CheckConstraint("remote_state IN ('active', 'missing')", name="ck_folders_remote_state"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)
    remote_id: Mapped[str] = mapped_column(String(512), nullable=False)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'other'"))
    kind: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'container'"))
    parent_remote_id: Mapped[Optional[str]] = mapped_column(String(512))
    selectable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    remote_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=FolderRemoteState.ACTIVE.value,
        server_default=text(f"'{FolderRemoteState.ACTIVE.value}'"),
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


def active_folder_clause() -> Any:
    """SQL predicate selecting folders observed in latest remote discovery."""
    return Folder.remote_state == FolderRemoteState.ACTIVE.value


def syncable_folder_clauses() -> tuple[Any, ...]:
    """SQL predicates selecting active, protocol-selectable physical containers."""
    return (
        Folder.kind == "container",
        Folder.selectable.is_(True),
        Folder.remote_state == FolderRemoteState.ACTIVE.value,
    )


class Thread(Base):
    __tablename__ = "threads"
    __table_args__ = (UniqueConstraint("account_id", "provider_thread_key", name="uq_threads_account_provider_key"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)
    provider_thread_key: Mapped[Optional[str]] = mapped_column(String(512))
    subject_norm: Mapped[Optional[str]] = mapped_column(String(998))
    sort_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("account_id", "remote_id", name="uq_messages_account_remote"),
        Index("ix_messages_account_sort", "account_id", "sort_time"),
        # Inbox/folder keyset: ORDER BY sort_time DESC, id DESC (queries.list_messages_keyset).
        Index("ix_messages_sort_id", "sort_time", "id"),
        Index("ix_messages_account_internet_id", "account_id", "internet_message_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)
    # Null marks a local retained message whose canonical provider identity is unknown.
    remote_id: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    internet_message_id: Mapped[Optional[str]] = mapped_column(String(998))
    thread_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("threads.id", ondelete="SET NULL"))
    subject: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    from_address: Mapped[str] = mapped_column(String(320), nullable=False, server_default=text("''"))
    from_name: Mapped[Optional[str]] = mapped_column(String(255))
    to_addresses: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    cc_addresses: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    sort_time: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_read: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    is_flagged: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    has_attachments: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True)
    snippet: Mapped[Optional[str]] = mapped_column(Text)
    size_bytes: Mapped[Optional[int]] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MessageLocation(Base):
    __tablename__ = "message_locations"
    __table_args__ = (
        UniqueConstraint("message_id", "folder_id", name="uq_message_locations"),
        Index("ix_message_locations_folder_id", "folder_id"),
        # Supports folder_id IN (...) join into messages for keyset inbox lists.
        Index("ix_message_locations_folder_message", "folder_id", "message_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), nullable=False)
    folder_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("folders.id", ondelete="CASCADE"), nullable=False)
    uid: Mapped[Optional[int]] = mapped_column(BigInteger)


class MessageBody(Base):
    """Parsed text/HTML references — not authoritative (MIME blob is)."""

    __tablename__ = "message_bodies"

    message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True)
    text_plain: Mapped[Optional[str]] = mapped_column(Text)
    text_html: Mapped[Optional[str]] = mapped_column(Text)
    parse_error: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MessageBlob(Base):
    __tablename__ = "message_blobs"
    __table_args__ = (
        UniqueConstraint("content_sha256", "key_version", name="uq_message_blobs_hash_key"),
        # A168: ref_count must never go negative (see migration 0029).
        CheckConstraint("ref_count >= 0", name="ck_message_blobs_ref_count_nonnegative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Relative path under blob root; never expose as user-controlled API path.
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    ref_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    # Set when ref_count hits 0; GC cool-off is measured from this, not created_at.
    gc_eligible_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MessageBlobLink(Base):
    """Binds a message to its authoritative MIME blob once archive_complete."""

    __tablename__ = "message_blob_links"
    __table_args__ = (Index("ix_message_blob_links_blob_id", "blob_id"),)

    message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True)
    blob_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("message_blobs.id", ondelete="RESTRICT"), nullable=False)


class Attachment(Base):
    __tablename__ = "attachments"
    __table_args__ = (
        Index("ix_attachments_message_id", "message_id"),
        UniqueConstraint("message_id", "part_id", name="uq_attachments_message_part"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), nullable=False)
    blob_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("message_blobs.id", ondelete="SET NULL"))
    part_id: Mapped[Optional[str]] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    content_type: Mapped[Optional[str]] = mapped_column(String(255))
    size_bytes: Mapped[Optional[int]] = mapped_column(BigInteger)
    content_id: Mapped[Optional[str]] = mapped_column(String(255))
    is_inline: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))


class ThreadMessage(Base):
    __tablename__ = "thread_messages"
    __table_args__ = (UniqueConstraint("thread_id", "message_id", name="uq_thread_messages"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    thread_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("threads.id", ondelete="CASCADE"), nullable=False)
    message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))


class SyncCheckpoint(Base):
    __tablename__ = "sync_checkpoints"

    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    folder_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("folders.id", ondelete="CASCADE"), primary_key=True)
    cursor: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    uidvalidity: Mapped[Optional[int]] = mapped_column(BigInteger)
    modseq: Mapped[Optional[int]] = mapped_column(BigInteger)
    history_id: Mapped[Optional[str]] = mapped_column(String(128))
    delta_link: Mapped[Optional[str]] = mapped_column(Text)
    full_scan_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    # Last fencing token that successfully committed this checkpoint.
    fencing_token: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # t094: authoritative scheduling watermark for delta execution-chain settlement.
    # NULL means "baseline ready but no delta has completed yet" (first pass due).
    last_delta_settled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # t113: reconcile completion watermark. A metadata sync target is only
    # satisfied once a full baseline scan AND a subsequent reconcile finished.
    last_reconciled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # t113: data-settlement watermark. Unlike the scheduling watermark above,
    # this only moves when a delta execution actually settled its data chain;
    # a terminal scheduling failure must not make a plan target look current.
    last_delta_data_settled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class SyncRun(Base):
    __tablename__ = "sync_runs"
    __table_args__ = (
        Index("ix_sync_runs_discovery_generation", "account_id", "phase", "status", "finished_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)
    folder_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("folders.id", ondelete="SET NULL"))
    phase: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    error: Mapped[Optional[str]] = mapped_column(Text)
    fencing_token: Mapped[Optional[int]] = mapped_column(BigInteger)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class RemoteOperation(Base):
    __tablename__ = "remote_operations"
    __table_args__ = (Index("ix_remote_operations_pending", "account_id", "status", "entity_key"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)
    entity_key: Mapped[str] = mapped_column(String(512), nullable=False)
    op_type: Mapped[str] = mapped_column(String(64), nullable=False)
    desired_state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'pending'"))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    next_attempt_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(128), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class FolderStats(Base):
    __tablename__ = "folder_stats"

    folder_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("folders.id", ondelete="CASCADE"), primary_key=True)
    total_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    unread_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class FolderPatrolStatus(Base):
    """Folder status patrol baseline and probe tracking (adoption A14)."""

    __tablename__ = "folder_patrol_status"

    folder_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )
    last_status: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB, nullable=True)
    last_probe_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_probe_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AccountPatrolState(Base):
    """Account-level patrol runtime state: cooldown + half-open lease (t097).

    Deliberately separate from ``Account.config`` (user-edited settings) and
    from the health columns on ``accounts``: the patrol cooldown and the
    half-open probe lease are runtime facts owned by the patrol alone. The
    lease carries a unique token so settlement is fenced — a result arriving
    after the lease expired and was re-claimed cannot clear or overwrite the
    current holder's state.
    """

    __tablename__ = "account_patrol_state"

    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )
    cooldown_until: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    lease_token: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AccountSyncLease(Base):
    """Account-level sync lease + fencing token (architecture §7.5)."""

    __tablename__ = "account_sync_leases"

    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fencing_token: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))


class OutboxPublicationState(Base):
    """Singleton tracking outbox stream epoch and monotonically increasing publication sequence."""

    __tablename__ = "outbox_publication_state"
    __table_args__ = (CheckConstraint("id = 1", name="ck_outbox_publication_state_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    epoch: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, default=_uuid)
    next_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    # Highest publication_seq deleted by retention (design §9.2). Replay
    # cursors below this watermark can no longer be served completely.
    pruned_through_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default=text("0"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class OutboxEvent(Base):
    """Transactional outbox row (architecture §13.2)."""

    __tablename__ = "outbox"
    __table_args__ = (
        Index("ix_outbox_publication_seq", "publication_seq", unique=True),
        Index("ix_outbox_unassigned", "id", postgresql_where=text("publication_seq IS NULL")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    account_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="SET NULL"))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    publication_seq: Mapped[Optional[int]] = mapped_column(BigInteger)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class MessageArchiveState(Base):
    """Per-message MIME archive state machine (architecture §8.4)."""

    __tablename__ = "message_archive_state"
    __table_args__ = (
        Index("ix_archive_claim", "state", "priority", postgresql_where=text("claimed_by IS NULL")),
        # A168: state must stay within the ArchiveState enum (migration 0029).
        CheckConstraint(
            "state IN (" + ", ".join(f"'{state.value}'" for state in ArchiveState) + ")",
            name="ck_message_archive_state_state_valid",
        ),
    )

    message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True)
    claim_revision: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    state: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'metadata_synced'"))
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("2"))
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    pause_reason: Mapped[Optional[str]] = mapped_column(String(255))
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    claimed_by: Mapped[Optional[str]] = mapped_column(String(128))
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class WorkerJob(Base):
    """PostgreSQL task table — claimed with FOR UPDATE SKIP LOCKED."""

    __tablename__ = "worker_jobs"
    __table_args__ = (
        Index("ix_worker_jobs_claim", "status", "run_after", "priority"),
        Index("ix_worker_jobs_dedupe_active", "dedupe_key", unique=True, postgresql_where=text("dedupe_key IS NOT NULL AND status IN ('pending', 'claimed')")),
        # t094: terminal cleanup / retention scan over completed jobs.
        Index(
            "ix_worker_jobs_terminal_cleanup",
            "updated_at",
            postgresql_where=text("status IN ('done', 'failed')"),
        ),
        CheckConstraint(
            "execution_origin IN ('foreground', 'background')",
            name="ck_worker_jobs_execution_origin",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    account_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"))
    dedupe_key: Mapped[Optional[str]] = mapped_column(String(128))
    execution_origin: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'pending'"))
    priority: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("100"))
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Claim count, including claims reclaimed after worker interruption.
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    failure_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    locked_by: Mapped[Optional[str]] = mapped_column(String(128))
    locked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    @validates("execution_origin")
    def _validate_execution_origin(self, _key: str, value: Any) -> str:
        return normalize_execution_origin(value).value


class MessageSearch(Base):
    """FTS projection — searchable fields are not field-encrypted (architecture §11.2)."""

    __tablename__ = "message_search"
    __table_args__ = (
        Index("ix_message_search_from_text_trgm", "from_text", postgresql_using="gin", postgresql_ops={"from_text": "public.gin_trgm_ops"}),
        Index("ix_message_search_to_text_trgm", "to_text", postgresql_using="gin", postgresql_ops={"to_text": "public.gin_trgm_ops"}),
    )

    message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    from_text: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    to_text: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    body_text: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("''"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BlobQuotaReservation(Base):
    """Temporary reservation of blob disk quota before physical write completes."""

    __tablename__ = "blob_quota_reservations"
    __table_args__ = (
        Index("ix_blob_quota_reservations_expires_at", "expires_at"),
        # A168: a reservation of zero/negative bytes is meaningless (migration 0029).
        CheckConstraint("reserved_bytes > 0", name="ck_blob_quota_reservations_reserved_bytes_positive"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    worker_id: Mapped[str] = mapped_column(String(128), nullable=False)
    message_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("messages.id", ondelete="CASCADE"))
    reserved_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SyncPlan(Base):
    """User-visible synchronization intent: one plan per resolved user action (t113).

    The plan is the single identity the UI observes. It owns every target the
    intent resolves to; scheduling, execution and completion are properties of
    those targets, never of a nested/parent-child request topology.
    """

    __tablename__ = "sync_plans"
    __table_args__ = (Index("ix_sync_plans_state_created", "state", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    client_request_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    trigger: Mapped[str] = mapped_column(String(32), nullable=False)
    # "foreground" for view sync; "maintenance" for settings/initialization
    # (inbox foreground + sibling folders background inside the same plan).
    priority_class: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'foreground'"))
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'queued'"))
    intent: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    zero_target_reason: Mapped[Optional[str]] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class SyncTarget(Base):
    """A data target inside a plan (t113).

    ``kind`` is the completion criterion: ``delta`` is satisfied by the folder
    checkpoint delta watermark, ``metadata`` by a completed baseline plus
    reconcile, ``discovery`` by a completed folder-discovery generation. An
    execution ending never satisfies a target by itself; only the criterion
    data state does.
    """

    __tablename__ = "sync_targets"
    __table_args__ = (
        UniqueConstraint("plan_id", "target_key", name="uq_sync_targets_plan_key"),
        Index("ix_sync_target_plan_state", "plan_id", "state"),
        Index("ix_sync_target_account_state", "account_id", "state"),
        Index("ix_sync_target_state_created", "state", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sync_plans.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="SET NULL")
    )
    folder_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("folders.id", ondelete="SET NULL")
    )
    folder_role: Mapped[Optional[str]] = mapped_column(String(32))
    target_key: Mapped[str] = mapped_column(String(255), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    priority_class: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'foreground'"))
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'queued'"))
    # Data-criterion boundary: a watermark/generation older than this does not
    # satisfy the target, so a stale checkpoint cannot fake completion.
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    error_code: Mapped[Optional[str]] = mapped_column(String(64))
    safe_error: Mapped[Optional[str]] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class SyncExecution(Base):
    """Explicit execution attempt of a target (t113).

    Outcome values are ``queued`` / ``running`` while in flight and
    ``satisfied`` / ``deferred`` / ``continued`` / ``superseded`` / ``failed``
    once the attempt ends. Only the target's data criterion can move it to
    ``satisfied``.
    """

    __tablename__ = "sync_executions"
    __table_args__ = (
        Index("ix_sync_executions_target_created", "target_id", "created_at"),
        Index("ix_sync_executions_job", "job_id"),
        Index("ix_sync_executions_outcome", "outcome"),
        Index(
            "uq_sync_execution_open_target",
            "target_id",
            unique=True,
            postgresql_where=text("outcome IN ('queued', 'running')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    target_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sync_targets.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("worker_jobs.id", ondelete="SET NULL")
    )
    phase: Mapped[str] = mapped_column(String(32), nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'queued'"))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class AccountSyncActivity(Base):
    """Tracks account foreground activity for cold/hot sync scheduling (D10)."""

    __tablename__ = "account_sync_activity"
    __table_args__ = (Index("ix_account_sync_activity_expires", "expires_at"),)

    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    last_foreground_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MessageRemoteImageAllow(Base):
    """Single-message remote images allow record (t066)."""

    __tablename__ = "message_remote_image_allows"

    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SenderRemoteImageAllow(Base):
    """Sender-level remote images allowlist (global scope across accounts, t066)."""

    __tablename__ = "sender_remote_image_allows"
    __table_args__ = (
        UniqueConstraint("from_address", name="uq_sender_remote_image_allows_from_address"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    from_address: Mapped[str] = mapped_column(String(320), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

