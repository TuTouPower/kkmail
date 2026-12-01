"""Remove the unreachable full-scan generation state machine and unify discovery keys.

Production HTTP/application entry points only ever create delta requests;
``mode="full"`` and its root/scan generation columns had no reachable creator
yet kept a parallel state machine. This revision disposes of it:

- historical ``sync_requests.mode='full'`` rows become ``delta`` (they keep
  their targets/links and continue through the normal discovery/baseline path);
- active and queued job payloads lose the ``full`` / ``scan_generation`` keys
  (including a coalesced successor payload under ``_queue_next``); a
  partially-scanned checkpoint simply resumes from its stored cursor;
- existing checkpoints keep ``cursor`` / ``full_scan_complete``; only the
  generation stamp is dropped, so an unfinished baseline continues and a
  cursor-invalid rebuild still clears the checkpoint through the normal path;
- legacy ``sync-folders:{account_id}`` discovery jobs are merged into the
  single ``sync:{account_id}`` dedupe key (links moved to the survivor; the
  survivor keeps a CLAIMED row when one exists).

Downgrade restores both generation columns and is data-safe:
``sync_request_targets.requested_generation`` is regenerated for every row and
``sync_checkpoints.scan_generation`` becomes NULL, which the previous runtime
accepts (it only compares generations it explicitly passes). The removed job
payload keys and the ``mode='full'`` spelling are not reconstructed; a
downgraded installation simply creates fresh full requests and rescans through
its own runtime, so no persisted row is lost.

Revises: 20261130_0011
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects import postgresql


revision = "20261201_0012"
down_revision = "20261130_0011"
branch_labels = None
depends_on = None


def _strip_full_scan_payload_keys(conn: sa.Connection) -> None:
    conn.execute(
        text(
            """
            UPDATE worker_jobs
               SET payload = payload - 'full' - 'scan_generation'
             WHERE payload ? 'full' OR payload ? 'scan_generation'
            """
        )
    )
    conn.execute(
        text(
            """
            UPDATE worker_jobs
               SET payload = jsonb_set(
                       payload,
                       '{_queue_next,payload}',
                       (payload #> '{_queue_next,payload}') - 'full' - 'scan_generation',
                       false
                   )
             WHERE (payload #> '{_queue_next,payload}') ? 'full'
                OR (payload #> '{_queue_next,payload}') ? 'scan_generation'
            """
        )
    )


def _merge_legacy_discovery_keys(conn: sa.Connection) -> None:
    rows = list(
        conn.execute(
            text(
                """
                SELECT id, account_id, dedupe_key, status, created_at
                  FROM worker_jobs
                 WHERE status IN ('pending', 'claimed')
                   AND job_type = 'sync_account_folders'
                   AND dedupe_key IS NOT NULL
                   AND (dedupe_key LIKE 'sync:%' OR dedupe_key LIKE 'sync-folders:%')
                 ORDER BY account_id, created_at, id
                """
            )
        ).mappings()
    )
    by_account: dict[object, list[dict]] = {}
    for row in rows:
        by_account.setdefault(row["account_id"], []).append(dict(row))

    for account_id, jobs in by_account.items():
        legacy = [job for job in jobs if str(job["dedupe_key"]).startswith("sync-folders:")]
        if not legacy:
            continue
        # Prefer a CLAIMED survivor (never delete an in-flight row), then an
        # already-unified key, then the oldest execution.
        jobs.sort(
            key=lambda job: (
                0 if job["status"] == "claimed" else 1,
                0 if str(job["dedupe_key"]).startswith("sync:") else 1,
                job["created_at"],
                str(job["id"]),
            )
        )
        survivor = jobs[0]
        for job in jobs[1:]:
            conn.execute(
                text(
                    """
                    UPDATE sync_request_target_jobs AS link
                       SET job_id = :survivor,
                           needs_successor = (
                               CASE WHEN :survivor_status = 'claimed' THEN true
                                    ELSE link.needs_successor END
                           )
                     WHERE link.job_id = :old
                       AND NOT EXISTS (
                           SELECT 1
                             FROM sync_request_target_jobs AS existing
                            WHERE existing.target_id = link.target_id
                              AND existing.job_id = :survivor
                       )
                    """
                ),
                {
                    "survivor": survivor["id"],
                    "survivor_status": survivor["status"],
                    "old": job["id"],
                },
            )
            conn.execute(
                text("DELETE FROM sync_request_target_jobs WHERE job_id = :old"),
                {"old": job["id"]},
            )
            conn.execute(
                text("DELETE FROM worker_jobs WHERE id = :old"),
                {"old": job["id"]},
            )
        conn.execute(
            text("UPDATE worker_jobs SET dedupe_key = :key WHERE id = :survivor"),
            {"key": f"sync:{account_id}", "survivor": survivor["id"]},
        )


def upgrade() -> None:
    conn = op.get_bind()
    _strip_full_scan_payload_keys(conn)
    _merge_legacy_discovery_keys(conn)
    conn.execute(text("UPDATE sync_requests SET mode = 'delta' WHERE mode = 'full'"))
    op.drop_column("sync_request_targets", "requested_generation")
    op.drop_column("sync_checkpoints", "scan_generation")


def downgrade() -> None:
    op.add_column(
        "sync_checkpoints",
        sa.Column("scan_generation", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        "sync_request_targets",
        sa.Column(
            "requested_generation",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
    )
    op.alter_column("sync_request_targets", "requested_generation", server_default=None)
