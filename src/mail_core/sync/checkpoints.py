"""Checkpoint commits gated by fencing token (architecture §7.2 / §7.5)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from mail_core.mail.storage.models import SyncCheckpoint
from mail_core.sync.leases import assert_fencing


def commit_checkpoint(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    fencing_token: int,
    cursor: dict[str, Any],
    uidvalidity: int | None = None,
    modseq: int | None = None,
    history_id: str | None = None,
    delta_link: str | None = None,
    full_scan_complete: bool | None = None,
) -> SyncCheckpoint:
    """Write cursor only if the caller's fencing_token still owns the lease."""
    assert_fencing(session, account_id=account_id, fencing_token=fencing_token)
    row = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})
    if row is None:
        row = SyncCheckpoint(account_id=account_id, folder_id=folder_id)
        session.add(row)
    row.cursor = cursor
    if uidvalidity is not None:
        row.uidvalidity = uidvalidity
    if modseq is not None:
        row.modseq = modseq
    if history_id is not None:
        row.history_id = history_id
    if delta_link is not None:
        row.delta_link = delta_link
    if full_scan_complete is not None:
        row.full_scan_complete = full_scan_complete
    row.fencing_token = fencing_token
    row.updated_at = datetime.now(timezone.utc)
    session.flush()
    return row


def invalidate_checkpoint_for_rebuild(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    fencing_token: int,
) -> SyncCheckpoint:
    """Clear cursor tokens after UIDVALIDITY / historyId / delta invalidation.

    Forces a controlled metadata rebuild; never silent-delete (architecture §7.3).
    """
    assert_fencing(session, account_id=account_id, fencing_token=fencing_token)
    row = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})
    if row is None:
        row = SyncCheckpoint(account_id=account_id, folder_id=folder_id)
        session.add(row)
    row.cursor = {}
    row.uidvalidity = None
    row.modseq = None
    row.history_id = None
    row.delta_link = None
    row.full_scan_complete = False
    row.fencing_token = fencing_token
    row.updated_at = datetime.now(timezone.utc)
    session.flush()
    return row


# t094: result statuses that represent a completed delta execution-chain
# settlement (the chain has ended, not merely deferred). These advance the
# authoritative scheduling watermark. Deferrals (rate_limited,
# capacity_unavailable, lease_busy), handoffs (cursor_invalid ->
# metadata rebuild), stale executions (fencing_mismatch) and in-flight
# continuations (a followup_scheduled delta that has not exhausted the chain)
# are deliberately excluded: advancing on them would suppress a due re-pull.
_DELTA_SETTLED_STATUSES: frozenset[str] = frozenset({"ok", "skipped", "sync_disabled"})


def is_delta_settled_result(result: dict[str, Any] | None) -> bool:
    """Whether a delta result ends the execution chain (advances the watermark).

    ``ok`` only settles when the page chain is exhausted; an ``ok`` with a
    scheduled followup is a continuation, not a settlement.
    """
    if not result:
        return False
    if result.get("followup_scheduled"):
        return False
    status = str(result.get("status") or "")
    if status == "ok" and not result.get("exhausted", False):
        return False
    return status in _DELTA_SETTLED_STATUSES


def is_delta_data_settled_result(result: dict[str, Any] | None) -> bool:
    """Whether a delta result actually landed data for the target criterion.

    The scheduling watermark treats ``skipped``/``sync_disabled`` as a settled
    chain so a folder is not retried immediately. Those results carry no data,
    so the data watermark must only move on a genuine exhausted ``ok`` run.
    """
    if not result:
        return False
    if result.get("followup_scheduled"):
        return False
    return result.get("status") == "ok" and bool(result.get("exhausted"))


def advance_delta_settlement_watermark(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    settled_at: datetime | None = None,
    fencing_token: int | None = None,
    data_settled: bool = False,
) -> bool:
    """Monotonically advance ``SyncCheckpoint.last_delta_settled_at``.

    Called from the same transaction that settles the delta job, so the
    watermark and the job's terminal status commit atomically. Executes a
    single atomic conditional SQL ``UPDATE`` so concurrent transactions or
    stale ORM snapshots in ``session.identity_map`` can never regress the
    watermark or let an older fencing token overwrite a newer execution. Any
    cached ``SyncCheckpoint`` instance in ``session`` is expired afterward so
    callers never read stale values.

    Returns True when the watermark moved.
    """
    settled_at = settled_at or datetime.now(timezone.utc)
    if settled_at.tzinfo is None:
        settled_at = settled_at.replace(tzinfo=timezone.utc)

    # Flush pending ORM changes (e.g. a newly bumped fencing_token in the
    # caller's transaction) before evaluating the conditional SQL predicate.
    if hasattr(session, "flush"):
        session.flush()

    conditions = [
        SyncCheckpoint.account_id == account_id,
        SyncCheckpoint.folder_id == folder_id,
        or_(
            SyncCheckpoint.last_delta_settled_at.is_(None),
            SyncCheckpoint.last_delta_settled_at < settled_at,
        ),
    ]
    values: dict[str, Any] = {"last_delta_settled_at": settled_at}
    if data_settled:
        values["last_delta_data_settled_at"] = settled_at
    if fencing_token is not None:
        tok = int(fencing_token)
        conditions.append(SyncCheckpoint.fencing_token.is_not(None))
        conditions.append(SyncCheckpoint.fencing_token <= tok)
        values["fencing_token"] = tok

    stmt = (
        update(SyncCheckpoint)
        .where(*conditions)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    result = session.execute(stmt)
    moved = int(getattr(result, "rowcount", 0) or 0) > 0

    identity_map = getattr(session, "identity_map", None)
    if identity_map is not None and hasattr(identity_map, "get") and hasattr(session, "expire"):
        from sqlalchemy.orm.util import identity_key

        cached = identity_map.get(identity_key(SyncCheckpoint, (account_id, folder_id)))
        if cached is not None:
            session.expire(cached)

    return moved

