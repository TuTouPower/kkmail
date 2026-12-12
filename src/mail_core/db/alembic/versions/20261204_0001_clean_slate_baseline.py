"""Clean-slate mail-core baseline migration."""

from __future__ import annotations
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261204_0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_table(
        "account_groups",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("color", sa.String(32), nullable=True),
        sa.Column(
            "sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
    )
    op.create_table(
        "credential_secrets",
        sa.Column("ref", sa.String(512), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        sa.Column("nonce", sa.LargeBinary(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("ref"),
    )
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(128), nullable=False),
        sa.Column("value", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_table(
        "auth_credentials",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("login_password_hash", sa.String(255), nullable=True),
        sa.Column(
            "session_epoch", sa.Integer(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=True),
        sa.Column("credential_ref", sa.String(512), nullable=True),
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("account_groups.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("master_order", sa.Integer(), nullable=True),
        sa.Column("group_order", sa.Integer(), nullable=True),
        sa.Column(
            "sync_enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "credential_state",
            sa.String(32),
            server_default=sa.text("'valid'"),
            nullable=False,
        ),
        sa.Column(
            "connectivity_state",
            sa.String(32),
            server_default=sa.text("'connected'"),
            nullable=False,
        ),
        sa.Column(
            "sync_activity",
            sa.String(32),
            server_default=sa.text("'idle'"),
            nullable=False,
        ),
        sa.Column(
            "config",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "recipient_addresses",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "label_backfill_completed_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column("label_backfill_version", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email"),
    )
    op.create_index("ix_accounts_group_id", "accounts", ["group_id"])
    op.create_index(
        "uq_accounts_email_lower", "accounts", [sa.text("lower(email)")], unique=True
    )
    op.create_table(
        "account_sync_leases",
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "fencing_token",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("account_id"),
    )
    op.create_table(
        "folders",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("remote_id", sa.String(512), nullable=False),
        sa.Column("name", sa.String(512), nullable=False),
        sa.Column(
            "role", sa.String(32), server_default=sa.text("'other'"), nullable=False
        ),
        sa.Column(
            "kind", sa.String(32), server_default=sa.text("'container'"), nullable=False
        ),
        sa.Column("parent_remote_id", sa.String(512), nullable=True),
        sa.Column(
            "selectable", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "remote_state",
            sa.String(32),
            server_default=sa.text("'active'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "account_id", "remote_id", name="uq_folders_account_remote"
        ),
        sa.CheckConstraint(
            "remote_state IN ('active', 'missing')", name="ck_folders_remote_state"
        ),
    )
    op.create_table(
        "threads",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider_thread_key", sa.String(512), nullable=True),
        sa.Column("subject_norm", sa.String(998), nullable=True),
        sa.Column("sort_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "account_id", "provider_thread_key", name="uq_threads_account_provider_key"
        ),
    )
    op.create_table(
        "messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("remote_id", sa.String(512), nullable=True),
        sa.Column("internet_message_id", sa.String(998), nullable=True),
        sa.Column(
            "thread_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("threads.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("subject", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column(
            "from_address", sa.String(320), server_default=sa.text("''"), nullable=False
        ),
        sa.Column("from_name", sa.String(255), nullable=True),
        sa.Column(
            "to_addresses",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "cc_addresses",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("sort_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_read", sa.Boolean(), nullable=True),
        sa.Column("is_flagged", sa.Boolean(), nullable=True),
        sa.Column("has_attachments", sa.Boolean(), nullable=True),
        sa.Column("snippet", sa.Text(), nullable=True),
        sa.Column(
            "preview_text", sa.Text(), server_default=sa.text("''"), nullable=False
        ),
        sa.Column(
            "intent_revision",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "settled_intent_revision",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "account_id", "remote_id", name="uq_messages_account_remote"
        ),
    )
    op.create_index("ix_messages_account_sort", "messages", ["account_id", "sort_time"])
    op.create_index("ix_messages_sort_id", "messages", ["sort_time", "id"])
    op.create_index(
        "ix_messages_account_internet_id",
        "messages",
        ["account_id", "internet_message_id"],
    )
    op.create_table(
        "message_locations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("uid", sa.BigInteger(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("message_id", "folder_id", name="uq_message_locations"),
    )
    op.create_index(
        "ix_message_locations_folder_id", "message_locations", ["folder_id"]
    )
    op.create_index(
        "ix_message_locations_folder_message",
        "message_locations",
        ["folder_id", "message_id"],
    )
    op.create_table(
        "message_bodies",
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("text_plain", sa.Text(), nullable=True),
        sa.Column("text_html", sa.Text(), nullable=True),
        sa.Column("parse_error", sa.Text(), nullable=True),
        sa.Column(
            "is_hot_only", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("color_scheme_hint", sa.String(16), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("message_id"),
    )
    op.create_table(
        "message_blobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column(
            "key_version", sa.Integer(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("storage_path", sa.String(1024), nullable=False),
        sa.Column(
            "ref_count", sa.Integer(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column("gc_eligible_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "content_sha256", "key_version", name="uq_message_blobs_hash_key"
        ),
        sa.CheckConstraint(
            "ref_count >= 0", name="ck_message_blobs_ref_count_nonnegative"
        ),
    )
    op.create_table(
        "message_blob_links",
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "blob_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("message_blobs.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("message_id"),
    )
    op.create_index("ix_message_blob_links_blob_id", "message_blob_links", ["blob_id"])
    op.create_table(
        "attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "blob_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("message_blobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("part_id", sa.String(64), nullable=True),
        sa.Column("filename", sa.String(512), nullable=False),
        sa.Column("content_type", sa.String(255), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("content_id", sa.String(255), nullable=True),
        sa.Column(
            "is_inline", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "message_id", "part_id", name="uq_attachments_message_part"
        ),
    )
    op.create_index("ix_attachments_message_id", "attachments", ["message_id"])
    op.create_table(
        "thread_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "thread_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("threads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "position", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("thread_id", "message_id", name="uq_thread_messages"),
    )
    op.create_table(
        "sync_checkpoints",
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "cursor",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("uidvalidity", sa.BigInteger(), nullable=True),
        sa.Column("modseq", sa.BigInteger(), nullable=True),
        sa.Column("history_id", sa.String(128), nullable=True),
        sa.Column("delta_link", sa.Text(), nullable=True),
        sa.Column(
            "full_scan_complete",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "fencing_token",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_delta_settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "last_delta_data_settled_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.PrimaryKeyConstraint("account_id", "folder_id"),
    )
    op.create_table(
        "sync_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("phase", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column(
            "stats",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("fencing_token", sa.BigInteger(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_sync_runs_discovery_generation",
        "sync_runs",
        ["account_id", "phase", "status", "finished_at"],
    )
    op.create_table(
        "remote_operations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entity_key", sa.String(512), nullable=False),
        sa.Column("op_type", sa.String(64), nullable=False),
        sa.Column(
            "desired_state",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.String(32), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.Column(
            "attempts", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index(
        "ix_remote_operations_pending",
        "remote_operations",
        ["account_id", "status", "entity_key"],
    )
    op.create_index(
        "ix_remote_operations_retry",
        "remote_operations",
        ["account_id", "status", "next_attempt_at"],
    )
    op.create_table(
        "folder_stats",
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "total_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("unread_count", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("folder_id"),
    )
    op.create_table(
        "folder_patrol_status",
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "last_status", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("last_probe_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "last_probe_failures",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("folder_id"),
    )
    op.create_table(
        "outbox_publication_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("epoch", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "next_seq", sa.BigInteger(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column(
            "pruned_through_seq",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("id = 1", name="ck_outbox_publication_state_singleton"),
        sa.PrimaryKeyConstraint("id", name="pk_outbox_publication_state"),
    )
    op.execute(
        sa.text(
            "INSERT INTO outbox_publication_state (id, epoch, next_seq, pruned_through_seq) VALUES (1, gen_random_uuid(), 1, 0) ON CONFLICT (id) DO NOTHING"
        )
    )
    op.create_table(
        "outbox",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("publication_seq", sa.BigInteger(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_outbox_publication_seq", "outbox", ["publication_seq"], unique=True
    )
    op.create_index(
        "ix_outbox_unassigned",
        "outbox",
        ["id"],
        postgresql_where=sa.text("publication_seq IS NULL"),
    )
    _states = "'metadata_synced', 'archive_pending', 'archive_in_progress', 'archive_paused_quota', 'archive_failed', 'archive_complete'"
    op.create_table(
        "message_archive_state",
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "claim_revision",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "state",
            sa.String(32),
            server_default=sa.text("'metadata_synced'"),
            nullable=False,
        ),
        sa.Column(
            "priority", sa.Integer(), server_default=sa.text("2"), nullable=False
        ),
        sa.Column(
            "retry_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("pause_reason", sa.String(255), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("claimed_by", sa.String(128), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("message_id"),
        sa.CheckConstraint(
            f"state IN ({_states})", name="ck_message_archive_state_state_valid"
        ),
    )
    op.create_index(
        "ix_archive_claim",
        "message_archive_state",
        ["state", "priority"],
        postgresql_where=sa.text("claimed_by IS NULL"),
    )
    op.create_table(
        "worker_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("job_type", sa.String(64), nullable=False),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("dedupe_key", sa.String(128), nullable=True),
        sa.Column("execution_origin", sa.String(32), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.String(32), server_default=sa.text("'pending'"), nullable=False
        ),
        sa.Column(
            "priority", sa.Integer(), server_default=sa.text("100"), nullable=False
        ),
        sa.Column(
            "run_after",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "attempts", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "failure_attempts",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("locked_by", sa.String(128), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "execution_origin IN ('foreground', 'background')",
            name="ck_worker_jobs_execution_origin",
        ),
    )
    op.create_index(
        "ix_worker_jobs_claim", "worker_jobs", ["status", "run_after", "priority"]
    )
    op.create_index(
        "ix_worker_jobs_dedupe_active",
        "worker_jobs",
        ["dedupe_key"],
        unique=True,
        postgresql_where=sa.text(
            "dedupe_key IS NOT NULL AND status IN ('pending', 'claimed')"
        ),
    )
    op.create_index(
        "ix_worker_jobs_terminal_cleanup",
        "worker_jobs",
        ["updated_at"],
        postgresql_where=sa.text("status IN ('done', 'failed')"),
    )
    op.execute(
        "\n        CREATE TABLE message_search (\n            message_id UUID PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,\n            account_id UUID NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,\n            subject TEXT NOT NULL DEFAULT '',\n            from_text TEXT NOT NULL DEFAULT '',\n            to_text TEXT NOT NULL DEFAULT '',\n            body_text TEXT NOT NULL DEFAULT '',\n            document tsvector GENERATED ALWAYS AS (\n                setweight(to_tsvector('simple', coalesce(subject, '')), 'A') ||\n                setweight(to_tsvector('simple', coalesce(from_text, '') || ' ' || coalesce(to_text, '')), 'B') ||\n                setweight(to_tsvector('simple', coalesce(body_text, '')), 'C')\n            ) STORED,\n            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()\n        )\n        "
    )
    op.execute("CREATE INDEX ix_message_search_account ON message_search (account_id)")
    op.execute(
        "CREATE INDEX ix_message_search_document ON message_search USING GIN (document)"
    )
    op.execute(
        "CREATE INDEX ix_message_search_from_trgm ON message_search USING GIN (from_text public.gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX ix_message_search_subject_trgm ON message_search USING GIN (subject public.gin_trgm_ops)"
    )
    op.create_index(
        "ix_message_search_from_text_trgm",
        "message_search",
        ["from_text"],
        postgresql_using="gin",
        postgresql_ops={"from_text": "public.gin_trgm_ops"},
    )
    op.create_index(
        "ix_message_search_to_text_trgm",
        "message_search",
        ["to_text"],
        postgresql_using="gin",
        postgresql_ops={"to_text": "public.gin_trgm_ops"},
    )
    op.create_table(
        "blob_quota_reservations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("worker_id", sa.String(128), nullable=False),
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("reserved_bytes", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "reserved_bytes > 0",
            name="ck_blob_quota_reservations_reserved_bytes_positive",
        ),
    )
    op.create_index(
        "ix_blob_quota_reservations_expires_at",
        "blob_quota_reservations",
        ["expires_at"],
    )
    op.create_table(
        "sync_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("client_request_id", sa.String(64), nullable=False),
        sa.Column("mode", sa.String(32), nullable=False),
        sa.Column("trigger", sa.String(32), nullable=False),
        sa.Column(
            "priority_class",
            sa.String(16),
            server_default=sa.text("'foreground'"),
            nullable=False,
        ),
        sa.Column(
            "state", sa.String(16), server_default=sa.text("'queued'"), nullable=False
        ),
        sa.Column(
            "intent",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("zero_target_reason", sa.String(64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("client_request_id"),
    )
    op.create_index(
        "ix_sync_plans_state_created", "sync_plans", ["state", "created_at"]
    )
    op.create_table(
        "sync_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "plan_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("sync_plans.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("worker_jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("folder_role", sa.String(32), nullable=True),
        sa.Column("target_key", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("phase", sa.String(32), nullable=True),
        sa.Column(
            "priority_class",
            sa.String(16),
            server_default=sa.text("'foreground'"),
            nullable=False,
        ),
        sa.Column(
            "state", sa.String(16), server_default=sa.text("'queued'"), nullable=False
        ),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("safe_error", sa.String(500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", "target_key", name="uq_sync_targets_plan_key"),
    )
    op.create_index("ix_sync_target_plan_state", "sync_targets", ["plan_id", "state"])
    op.create_index(
        "ix_sync_target_account_state", "sync_targets", ["account_id", "state"]
    )
    op.create_index(
        "ix_sync_target_state_created", "sync_targets", ["state", "created_at"]
    )
    op.create_index("ix_sync_target_job_id", "sync_targets", ["job_id"])
    op.create_table(
        "message_remote_image_allows",
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("message_id"),
    )
    op.create_table(
        "sender_remote_image_allows",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("from_address", sa.String(320), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "from_address", name="uq_sender_remote_image_allows_from_address"
        ),
    )
    op.execute(
        sa.text(
            "DELETE FROM app_settings WHERE key IN ('translation_target_lang', 'translation_credential_ref')"
        )
    )


def downgrade() -> None:
    for table in (
        "sender_remote_image_allows",
        "message_remote_image_allows",
        "sync_targets",
        "sync_plans",
        "blob_quota_reservations",
        "message_search",
        "worker_jobs",
        "message_archive_state",
        "outbox",
        "outbox_publication_state",
        "folder_patrol_status",
        "folder_stats",
        "remote_operations",
        "sync_runs",
        "sync_checkpoints",
        "thread_messages",
        "attachments",
        "message_blob_links",
        "message_blobs",
        "message_bodies",
        "message_locations",
        "messages",
        "threads",
        "folders",
        "account_sync_leases",
        "accounts",
        "auth_credentials",
        "app_settings",
        "credential_secrets",
        "account_groups",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table}")
