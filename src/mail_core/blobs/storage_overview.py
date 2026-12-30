"""Read-only disk and referenced encrypted content counts."""
from pathlib import Path
import shutil

from pydantic import BaseModel
from sqlalchemy import text


class DiskUsage(BaseModel):
    total: int
    used: int
    free: int


class AccountUsage(BaseModel):
    email: str
    total: int
    attachments: int


class StorageOverview(BaseModel):
    disk: DiskUsage | None
    logical: int
    unique: int
    saved: int
    drafts: int
    outbox: int
    accounts: list[AccountUsage]


def disk_info(root: Path):
    try:
        usage = shutil.disk_usage(root)
    except OSError:
        return None
    return DiskUsage(total=usage.total, used=usage.used, free=usage.free)


# A single statement gives every total the same snapshot. Folder membership
# never participates. One encrypted content path is shared across references.
_USAGE = text("""
    WITH refs AS (
        SELECT account_id, raw_blob_id AS blob_id, 'raw' AS kind
        FROM messages WHERE raw_blob_id IS NOT NULL
        UNION ALL
        SELECT m.account_id, a.blob_id, 'attachment'
        FROM attachments a JOIN messages m ON m.id = a.message_id
        WHERE a.blob_id IS NOT NULL
        UNION ALL
        SELECT NULL, f.blob_id, CASE WHEN o.state = 'draft' THEN 'draft' ELSE 'outbox' END
        FROM outgoing_files f JOIN outgoing_messages o ON o.id = f.draft_id
    ), sizes AS (
        SELECT r.account_id, r.kind, b.content_sha256, b.size_bytes
        FROM refs r JOIN message_blobs b ON b.id = r.blob_id
    ), totals AS (
        SELECT COALESCE(SUM(size_bytes), 0) AS logical,
               COALESCE(SUM(size_bytes) FILTER (WHERE kind = 'draft'), 0) AS drafts,
               COALESCE(SUM(size_bytes) FILTER (WHERE kind = 'outbox'), 0) AS outbox
        FROM sizes
    ), content AS (
        SELECT COALESCE(SUM(bytes), 0) AS stored
        FROM (SELECT MAX(size_bytes) AS bytes FROM sizes GROUP BY content_sha256) AS files
    ), mail AS (
        SELECT a.email, COALESCE(SUM(s.size_bytes), 0) AS total,
               COALESCE(SUM(s.size_bytes) FILTER (WHERE kind = 'attachment'), 0) AS attachments
        FROM accounts a LEFT JOIN sizes s ON s.account_id = a.id GROUP BY a.id
    )
    SELECT * FROM totals CROSS JOIN content LEFT JOIN mail ON TRUE
    ORDER BY total DESC, email
""")


def overview(session, root: Path):
    rows = session.execute(_USAGE).all()
    counts = rows[0]
    return StorageOverview(
        disk=disk_info(root), logical=counts.logical, unique=counts.stored,
        saved=counts.logical - counts.stored, drafts=counts.drafts, outbox=counts.outbox,
        accounts=[AccountUsage(email=r.email, total=r.total, attachments=r.attachments)
                  for r in rows if r.email is not None],
    )
