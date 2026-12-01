"""Unify Gmail identity boundaries and version label-backfill completion.

Accounts configured with ``config["host"]`` pointing at Gmail were treated as
non-Gmail by 0004/0007 (they only inspected ``imap_host`` and matched the
``gmail`` substring). Their aggregate labels were synced as physical
containers, producing duplicate message rows and stale locations.

This revision:
- adds ``accounts.label_backfill_version``; a completion timestamp without
  the current runtime algorithm version is incomplete and reruns by default
  (the historical timestamp is intentionally preserved);
- converts aggregate folders of the affected accounts to ``kind='view'`` and
  restores their ``[Gmail]`` namespace node as a non-selectable container;
- explicitly disposes state that must not survive a view conversion:
  checkpoints and patrol rows are deleted, queued/claimed sync jobs for these
  folders are removed, folder stats are dropped (views derive counts), and
  their materialized locations are removed. Messages left without any other
  location are deleted. Physical containers keep their checkpoints, queues,
  locations and stats untouched.
- freezes 0004/0007; runtime and this revision share the exact host/domain
  boundary in ``mail_core.mail.domain.folder_views``.

Downgrade restores the folder shape for the host-only accounts this revision
converted and drops the version column. Removed checkpoints/queues/locations
cannot be reconstructed; they are recreated by the next sync.

Revises: 20261130_0010
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from mail_core.mail.domain.folder_views import (
    GMAIL_EMAIL_DOMAINS,
    GMAIL_IMAP_HOSTS,
    GMAIL_VIEW_REMOTE_IDS,
)

revision = "20261130_0011"
down_revision = "20261130_0010"
branch_labels = None
depends_on = None

_VIEW_ROLES = ("all", "important")

_NEW_GMAIL_PREDICATE = """
    rtrim(lower(split_part(btrim(a.email, ' '), '@', 2)), '.') IN :gmail_domains
    OR rtrim(
        lower(
            btrim(
                coalesce(
                    nullif(btrim(coalesce(a.config ->> 'imap_host', ''), ' '), ''),
                    a.config ->> 'host',
                    ''
                ),
                ' '
            )
        ),
        '.'
    ) IN :gmail_hosts
"""

_OLD_GMAIL_PREDICATE = """
    lower(a.email) LIKE '%@gmail.com'
    OR lower(a.email) LIKE '%@googlemail.com'
    OR lower(COALESCE(a.config ->> 'imap_host', '')) LIKE '%gmail%'
"""


def _host_only_gmail_account_ids(conn: sa.Connection) -> list:
    """Accounts the frozen 0004/0007 predicate missed.

    Their Gmail identity comes solely from ``config["host"]``; email-domain or
    ``imap_host`` Gmail accounts were already handled by 0007 and must keep
    their existing view/membership state untouched.
    """
    return list(
        conn.execute(
            sa.text(
                f"""
                SELECT a.id
                  FROM accounts a
                 WHERE ({_NEW_GMAIL_PREDICATE})
                   AND NOT ({_OLD_GMAIL_PREDICATE})
                """
            ).bindparams(
                sa.bindparam("gmail_domains", value=list(GMAIL_EMAIL_DOMAINS), expanding=True),
                sa.bindparam("gmail_hosts", value=list(GMAIL_IMAP_HOSTS), expanding=True),
            )
        ).scalars()
    )


def _converted_view_folder_ids(conn: sa.Connection, account_ids: list) -> list:
    if not account_ids:
        return []
    return list(
        conn.execute(
            sa.text(
                """
                SELECT f.id
                  FROM folders f
                 WHERE f.account_id IN :account_ids
                   AND f.kind = 'container'
                   AND (
                       f.role IN :view_roles
                       OR f.remote_id IN :view_remote_ids
                   )
                """
            ).bindparams(
                sa.bindparam("account_ids", value=account_ids, expanding=True),
                sa.bindparam("view_roles", value=list(_VIEW_ROLES), expanding=True),
                sa.bindparam("view_remote_ids", value=list(GMAIL_VIEW_REMOTE_IDS), expanding=True),
            )
        ).scalars()
    )


def _dispose_view_folder_state(conn: sa.Connection, folder_ids: list) -> None:
    if not folder_ids:
        return

    def _execute(stmt: str) -> None:
        conn.execute(
            sa.text(stmt).bindparams(
                sa.bindparam("folder_ids", value=folder_ids, expanding=True)
            )
        )

    # Messages that only existed through the wrongly-synced aggregate folder
    # are duplicate copies; remove their locations first, then the now-empty
    # messages. Messages with a surviving location in any other folder remain.
    orphan_message_ids = list(
        conn.execute(
            sa.text(
                """
                SELECT DISTINCT ml.message_id
                  FROM message_locations ml
                 WHERE ml.folder_id IN :folder_ids
                   AND NOT EXISTS (
                       SELECT 1
                         FROM message_locations other
                        WHERE other.message_id = ml.message_id
                          AND other.folder_id NOT IN :other_folder_ids
                   )
                """
            ).bindparams(
                sa.bindparam("folder_ids", value=folder_ids, expanding=True),
                sa.bindparam("other_folder_ids", value=folder_ids, expanding=True),
            )
        ).scalars()
    )
    _execute("DELETE FROM message_locations WHERE folder_id IN :folder_ids")
    if orphan_message_ids:
        conn.execute(
            sa.text("DELETE FROM messages WHERE id IN :message_ids").bindparams(
                sa.bindparam("message_ids", value=orphan_message_ids, expanding=True)
            )
        )

    _execute("DELETE FROM sync_checkpoints WHERE folder_id IN :folder_ids")
    _execute("DELETE FROM folder_patrol_status WHERE folder_id IN :folder_ids")
    _execute("DELETE FROM folder_stats WHERE folder_id IN :folder_ids")
    # Only transient queue rows are removed; history stays for audit.
    job_folder_ids = [str(folder_id) for folder_id in folder_ids]
    conn.execute(
        sa.text(
            """
            DELETE FROM worker_jobs
             WHERE status IN ('pending', 'claimed')
               AND payload ->> 'folder_id' IN :job_folder_ids
            """
        ).bindparams(
            sa.bindparam("job_folder_ids", value=job_folder_ids, expanding=True)
        )
    )


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column("label_backfill_version", sa.Integer(), nullable=True),
    )
    conn = op.get_bind()
    account_ids = _host_only_gmail_account_ids(conn)
    if not account_ids:
        return

    view_folder_ids = _converted_view_folder_ids(conn, account_ids)
    if view_folder_ids:
        conn.execute(
            sa.text(
                """
                UPDATE folders f
                   SET kind = 'view',
                       selectable = true,
                       remote_state = 'active'
                 WHERE f.id IN :folder_ids
                """
            ).bindparams(
                sa.bindparam("folder_ids", value=view_folder_ids, expanding=True)
            )
        )

    # ``[Gmail]`` is a namespace node, never a sync unit, for every account
    # that now matches the exact Gmail host/domain boundary.
    conn.execute(
        sa.text(
            """
            UPDATE folders
               SET selectable = false,
                   remote_state = 'active'
             WHERE account_id IN :account_ids
               AND remote_id = '[Gmail]'
            """
        ).bindparams(
            sa.bindparam("account_ids", value=account_ids, expanding=True)
        )
    )

    _dispose_view_folder_state(conn, view_folder_ids)


def downgrade() -> None:
    conn = op.get_bind()
    # Restore only accounts whose Gmail identity was missed by 0004/0007:
    # exact host from ``host`` while ``imap_host`` is empty/non-Gmail.
    host_only_account_ids = list(
        conn.execute(
            sa.text(
                f"""
                SELECT a.id
                  FROM accounts a
                 WHERE ({_NEW_GMAIL_PREDICATE})
                   AND NOT ({_OLD_GMAIL_PREDICATE})
                """
            ).bindparams(
                sa.bindparam("gmail_domains", value=list(GMAIL_EMAIL_DOMAINS), expanding=True),
                sa.bindparam("gmail_hosts", value=list(GMAIL_IMAP_HOSTS), expanding=True),
            )
        ).scalars()
    )
    if host_only_account_ids:
        conn.execute(
            sa.text(
                """
                UPDATE folders
                   SET kind = 'container',
                       selectable = true,
                       remote_state = 'active'
                 WHERE account_id IN :account_ids
                   AND kind = 'view'
                   AND (
                       role IN :view_roles
                       OR remote_id IN :view_remote_ids
                   )
                """
            ).bindparams(
                sa.bindparam("account_ids", value=host_only_account_ids, expanding=True),
                sa.bindparam("view_roles", value=list(_VIEW_ROLES), expanding=True),
                sa.bindparam("view_remote_ids", value=list(GMAIL_VIEW_REMOTE_IDS), expanding=True),
            )
        )
        conn.execute(
            sa.text(
                """
                UPDATE folders
                   SET selectable = true
                 WHERE account_id IN :account_ids
                   AND remote_id = '[Gmail]'
                """
            ).bindparams(
                sa.bindparam("account_ids", value=host_only_account_ids, expanding=True)
            )
        )
    op.drop_column("accounts", "label_backfill_version")
