"""Single-process 17-table schema convergence (t0243).

30 -> 17 tables: drops threads/thread_messages, message_blob_links,
message_remote_image_allows, message_archive_state, account_sync_leases,
blob_quota_reservations, worker_jobs, sync_plans, sync_targets, sync_runs,
folder_patrol_status, outbox and outbox_publication_state. Inlines
messages.raw_blob_id / remote_images_allowed / archive_state / archive_error
and folders.last_patrol_status, creates account_aliases from
accounts.recipient_addresses, drops the duplicate
ix_message_search_from_trgm index, and drops messages.thread_id.

Downgrade recreates the dropped tables (empty where state was in-process)
and restores column data from the inlined columns.
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261212_0002"
down_revision: Union[str, None] = "20261204_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- account_aliases from accounts.recipient_addresses ---
    op.create_table(
        "account_aliases",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("alias_email", sa.String(320), nullable=False),
        sa.Column(
            "source",
            sa.String(32),
            server_default=sa.text("'legacy_recipient_addresses'"),
            nullable=False,
        ),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "account_id", "alias_email", name="uq_account_aliases_account_email"
        ),
    )
    op.execute(
        """
        INSERT INTO account_aliases (id, account_id, alias_email, source, first_seen_at, last_seen_at)
        SELECT gen_random_uuid(), sub.account_id, sub.alias_email,
               'legacy_recipient_addresses',
               COALESCE(sub.created_at, now()), COALESCE(sub.created_at, now())
        FROM (
            SELECT DISTINCT ON (a.id, lower(trimmed.alias_email))
                a.id AS account_id,
                trimmed.alias_email AS alias_email,
                a.created_at AS created_at
            FROM accounts a
            CROSS JOIN LATERAL jsonb_array_elements(a.recipient_addresses) AS elem
            CROSS JOIN LATERAL (
                SELECT CASE
                    WHEN jsonb_typeof(elem) = 'string' THEN trim(elem #>> '{}')
                    WHEN jsonb_typeof(elem) = 'object' THEN trim(elem ->> 'address')
                    ELSE NULL
                END AS alias_email
            ) trimmed
            WHERE trimmed.alias_email IS NOT NULL AND trimmed.alias_email <> ''
            ORDER BY a.id, lower(trimmed.alias_email), trimmed.alias_email
        ) sub
        ON CONFLICT (account_id, alias_email) DO NOTHING
        """
    )
    op.drop_column("accounts", "recipient_addresses")

    # --- folders.last_patrol_status from folder_patrol_status ---
    op.add_column(
        "folders",
        sa.Column(
            "last_patrol_status", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
    )
    op.execute(
        """
        UPDATE folders f
        SET last_patrol_status = jsonb_build_object(
            'status', fps.last_status,
            'last_probe_at', CASE WHEN fps.last_probe_at IS NULL THEN NULL
                ELSE to_char(fps.last_probe_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') END,
            'last_probe_failures', fps.last_probe_failures
        )
        FROM folder_patrol_status fps
        WHERE fps.folder_id = f.id
        """
    )

    # --- messages inlined 1:1 columns ---
    op.add_column(
        "messages",
        sa.Column("raw_blob_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_messages_raw_blob_id",
        "messages",
        "message_blobs",
        ["raw_blob_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "messages",
        sa.Column(
            "remote_images_allowed",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "messages",
        sa.Column(
            "archive_state",
            sa.String(32),
            server_default=sa.text("'metadata_synced'"),
            nullable=False,
        ),
    )
    op.add_column("messages", sa.Column("archive_error", sa.Text(), nullable=True))
    _archive_states = (
        "'metadata_synced', 'archive_pending', 'archive_in_progress', "
        "'archive_paused_quota', 'archive_failed', 'archive_complete'"
    )
    op.create_check_constraint(
        "ck_messages_archive_state_valid",
        "messages",
        f"archive_state IN ({_archive_states})",
    )
    op.execute(
        """
        UPDATE messages m
        SET raw_blob_id = (SELECT blob_id FROM message_blob_links l WHERE l.message_id = m.id),
            remote_images_allowed = EXISTS (
                SELECT 1 FROM message_remote_image_allows r WHERE r.message_id = m.id
            ),
            archive_state = COALESCE(
                (SELECT state FROM message_archive_state s WHERE s.message_id = m.id),
                'metadata_synced'
            ),
            archive_error = (SELECT last_error FROM message_archive_state s WHERE s.message_id = m.id)
        """
    )

    # --- duplicate trigram index ---
    op.execute("DROP INDEX IF EXISTS ix_message_search_from_trgm")

    # --- threading removal ---
    op.drop_column("messages", "thread_id")
    op.drop_column("message_bodies", "is_hot_only")

    # --- drop 14 transient/coordination tables ---
    for table in (
        "outbox",
        "outbox_publication_state",
        "sync_targets",
        "sync_plans",
        "worker_jobs",
        "sync_runs",
        "account_sync_leases",
        "blob_quota_reservations",
        "folder_patrol_status",
        "thread_messages",
        "threads",
        "message_blob_links",
        "message_archive_state",
        "message_remote_image_allows",
    ):
        op.drop_table(table)


def downgrade() -> None:
    # Recreate side tables and restore inlined data.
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
    op.execute(
        "INSERT INTO message_remote_image_allows (message_id, created_at) "
        "SELECT id, now() FROM messages WHERE remote_images_allowed"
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
    op.execute(
        "INSERT INTO message_archive_state (message_id, claim_revision, state, priority, retry_count, pause_reason, last_error, claimed_by, claimed_at, updated_at) "
        "SELECT id, 0, archive_state, 2, 0, NULL, archive_error, NULL, NULL, now() FROM messages"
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
    op.execute(
        "INSERT INTO message_blob_links (message_id, blob_id) SELECT id, raw_blob_id FROM messages WHERE raw_blob_id IS NOT NULL"
    )
    op.drop_constraint("ck_messages_archive_state_valid", "messages", type_="check")
    op.drop_column("messages", "archive_error")
    op.drop_column("messages", "archive_state")
    op.drop_column("messages", "remote_images_allowed")
    op.drop_constraint("fk_messages_raw_blob_id", "messages", type_="foreignkey")
    op.drop_column("messages", "raw_blob_id")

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
    op.execute(
        """
        INSERT INTO folder_patrol_status (folder_id, last_status, last_probe_at, last_probe_failures, created_at, updated_at)
        SELECT id,
               last_patrol_status -> 'status',
               CASE WHEN last_patrol_status ->> 'last_probe_at' IS NULL THEN NULL
                    ELSE (last_patrol_status ->> 'last_probe_at')::timestamptz END,
               COALESCE((last_patrol_status ->> 'last_probe_failures')::int, 0),
               now(), now()
        FROM folders WHERE last_patrol_status IS NOT NULL
        """
    )
    op.drop_column("folders", "last_patrol_status")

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
    op.add_column(
        "messages",
        sa.Column(
            "thread_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("threads.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "message_bodies",
        sa.Column(
            "is_hot_only", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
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

    # restore duplicate index and recipient_addresses JSONB
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_message_search_from_trgm ON message_search USING GIN (from_text public.gin_trgm_ops)"
    )
    op.add_column(
        "accounts",
        sa.Column(
            "recipient_addresses",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.execute(
        """
        UPDATE accounts a
        SET recipient_addresses = COALESCE(
            (SELECT jsonb_agg(alias_email ORDER BY alias_email) FROM account_aliases al WHERE al.account_id = a.id),
            '[]'::jsonb
        )
        """
    )
    op.drop_table("account_aliases")
