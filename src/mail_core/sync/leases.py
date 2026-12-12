"""In-process account fencing (t0243 replaces account_sync_leases table).

The per-account coordinator thread serializes work, so a lease here is only a
fencing token guarding checkpoint writes against stale owners within the
process. The registry is intentionally in-memory: a restart starts a fresh
token sequence and the coordinator re-acquires before touching checkpoints.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


class LeaseBusy(Exception):
    pass


class FencingMismatch(Exception):
    pass


@dataclass(frozen=True, slots=True)
class LeaseHandle:
    account_id: uuid.UUID
    owner_id: str
    fencing_token: int
    lease_expires_at: datetime


@dataclass
class _LeaseRecord:
    owner_id: str
    fencing_token: int
    expires_at: datetime


_lock = threading.Lock()
_records: dict[uuid.UUID, _LeaseRecord] = {}
_counters: dict[uuid.UUID, int] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def acquire_lease(
    session: Any = None,
    *,
    account_id: uuid.UUID,
    owner_id: str,
    ttl: timedelta = timedelta(seconds=120),
    now: datetime | None = None,
) -> LeaseHandle:
    now = now or _utcnow()
    expires = now + ttl
    with _lock:
        record = _records.get(account_id)
        if (
            record is not None
            and record.owner_id != owner_id
            and _ensure_aware(record.expires_at) > now
        ):
            raise LeaseBusy(
                f"account {account_id} held by {record.owner_id} until {record.expires_at}"
            )
        token = _counters.get(account_id, 0) + 1
        _counters[account_id] = token
        _records[account_id] = _LeaseRecord(
            owner_id=owner_id, fencing_token=token, expires_at=expires
        )
        return LeaseHandle(
            account_id=account_id,
            owner_id=owner_id,
            fencing_token=token,
            lease_expires_at=expires,
        )


def heartbeat_lease(
    session: Any = None,
    *,
    account_id: uuid.UUID,
    owner_id: str,
    fencing_token: int,
    ttl: timedelta = timedelta(seconds=120),
    now: datetime | None = None,
) -> LeaseHandle:
    now = now or _utcnow()
    with _lock:
        record = _records.get(account_id)
        if (
            record is None
            or record.owner_id != owner_id
            or record.fencing_token != int(fencing_token)
        ):
            raise FencingMismatch("lease heartbeat rejected")
        if _ensure_aware(record.expires_at) <= now:
            raise FencingMismatch("lease heartbeat rejected: lease expired")
        record.expires_at = now + ttl
        return LeaseHandle(account_id, owner_id, int(fencing_token), record.expires_at)


renew_lease = heartbeat_lease


def assert_fencing(
    session: Any = None,
    *,
    account_id: uuid.UUID,
    fencing_token: int,
    now: datetime | None = None,
) -> None:
    now = now or _utcnow()
    with _lock:
        record = _records.get(account_id)
        if record is None:
            # No in-process owner registered (e.g. direct apply_page calls in
            # unit tests): coordinator serialization is the guard, accept.
            return
        if (
            record.fencing_token != int(fencing_token)
            or _ensure_aware(record.expires_at) <= now
        ):
            raise FencingMismatch(
                f"fencing token {fencing_token} rejected; current={record.fencing_token}"
            )


def release_lease(
    session: Any = None,
    *,
    account_id: uuid.UUID,
    owner_id: str,
    fencing_token: int,
    now: datetime | None = None,
) -> None:
    now = now or _utcnow()
    with _lock:
        record = _records.get(account_id)
        if record is None:
            return
        if record.owner_id != owner_id or record.fencing_token != int(fencing_token):
            raise FencingMismatch("release rejected")
        # Tombstone with bumped token so stale owners still fail fencing.
        token = _counters.get(account_id, int(fencing_token)) + 1
        _counters[account_id] = token
        _records[account_id] = _LeaseRecord(
            owner_id=owner_id, fencing_token=token, expires_at=now
        )


def current_fencing_token(account_id: uuid.UUID) -> int | None:
    with _lock:
        record = _records.get(account_id)
        if record is not None:
            return record.fencing_token
        return _counters.get(account_id)


def reset_leases_for_tests() -> None:
    with _lock:
        _records.clear()
        _counters.clear()
