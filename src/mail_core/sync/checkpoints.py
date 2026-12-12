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
    assert_fencing(session, account_id=account_id, fencing_token=fencing_token)
    row = session.get(
        SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id}
    )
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
    session: Session, *, account_id: uuid.UUID, folder_id: uuid.UUID, fencing_token: int
) -> SyncCheckpoint:
    assert_fencing(session, account_id=account_id, fencing_token=fencing_token)
    row = session.get(
        SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id}
    )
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


_DELTA_SETTLED_STATUSES: frozenset[str] = frozenset({"ok", "skipped", "sync_disabled"})


def is_delta_settled_result(result: dict[str, Any] | None) -> bool:
    if not result:
        return False
    if result.get("followup_scheduled"):
        return False
    status = str(result.get("status") or "")
    if status == "ok" and (not result.get("exhausted", False)):
        return False
    return status in _DELTA_SETTLED_STATUSES


def is_delta_data_settled_result(result: dict[str, Any] | None) -> bool:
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
    settled_at = settled_at or datetime.now(timezone.utc)
    if settled_at.tzinfo is None:
        settled_at = settled_at.replace(tzinfo=timezone.utc)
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
    if (
        identity_map is not None
        and hasattr(identity_map, "get")
        and hasattr(session, "expire")
    ):
        from sqlalchemy.orm.util import identity_key

        cached = identity_map.get(identity_key(SyncCheckpoint, (account_id, folder_id)))
        if cached is not None:
            session.expire(cached)
    return moved
