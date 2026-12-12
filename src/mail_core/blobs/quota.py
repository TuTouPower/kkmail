"""Disk quota control with an in-process atomic reservation counter (t0243).

Replaces the blob_quota_reservations table: reservations live in a locked
in-process dict with TTLs; hard-limit checks combine live directory size
(cached briefly) with the sum of active reservations. GC keeps its separate
double-reference verification.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from mail_core.blobs.crypto import CHUNK_SIZE, HEADER_LEN, TAG_LEN

log = logging.getLogger(__name__)


class QuotaExceededError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class QuotaStatus:
    used_bytes: int
    soft_limit_bytes: int | None
    hard_limit_bytes: int | None
    soft_exceeded: bool
    hard_exceeded: bool


def estimate_encrypted_size(plain_size: int) -> int:
    if plain_size <= 0:
        return HEADER_LEN + 4 + TAG_LEN
    num_chunks = (plain_size + CHUNK_SIZE - 1) // CHUNK_SIZE
    return HEADER_LEN + plain_size + num_chunks * (4 + TAG_LEN)


def dir_size_bytes(root: Path) -> int:
    if not root.exists():
        return 0
    total = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            try:
                total += (Path(dirpath) / name).stat().st_size
            except OSError:
                continue
    return total


_DIR_SIZE_CACHE_TTL_SECONDS = 5.0
_dir_size_cache: dict[str, tuple[float, int]] = {}
_dir_size_cache_lock = threading.Lock()


def dir_size_bytes_cached(
    root: Path, *, ttl_seconds: float = _DIR_SIZE_CACHE_TTL_SECONDS
) -> int:
    key = str(root)
    now_mono = time.monotonic()
    with _dir_size_cache_lock:
        entry = _dir_size_cache.get(key)
        if entry is not None and entry[0] > now_mono:
            return entry[1]
    value = dir_size_bytes(root)
    with _dir_size_cache_lock:
        _dir_size_cache[key] = (now_mono + ttl_seconds, value)
    return value


def _clear_dir_size_cache() -> None:
    with _dir_size_cache_lock:
        _dir_size_cache.clear()


def check_quota(
    root: Path,
    *,
    soft_limit_bytes: int | None = None,
    hard_limit_bytes: int | None = None,
    reserved_bytes: int = 0,
) -> QuotaStatus:
    used = dir_size_bytes(root) + max(0, reserved_bytes)
    return QuotaStatus(
        used_bytes=used,
        soft_limit_bytes=soft_limit_bytes,
        hard_limit_bytes=hard_limit_bytes,
        soft_exceeded=soft_limit_bytes is not None and used >= soft_limit_bytes,
        hard_exceeded=hard_limit_bytes is not None and used >= hard_limit_bytes,
    )


@dataclass
class _Reservation:
    reserved_bytes: int
    expires_at: datetime


_reservations: dict[uuid.UUID, _Reservation] = {}
_reservations_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _prune_expired_locked(now: datetime) -> int:
    expired = [tid for tid, r in _reservations.items() if r.expires_at <= now]
    for tid in expired:
        _reservations.pop(tid, None)
    return len(expired)


def get_active_reserved_bytes(session: Any = None, now: datetime | None = None) -> int:
    now = now or _now()
    with _reservations_lock:
        _prune_expired_locked(now)
        return sum(r.reserved_bytes for r in _reservations.values())


def reserve_quota(
    session: Any = None,
    *,
    root: Path,
    needed_bytes: int,
    worker_id: str,
    message_id: uuid.UUID | None = None,
    hard_limit_bytes: int | None = None,
    ttl_seconds: int = 300,
    now: datetime | None = None,
) -> uuid.UUID | None:
    if needed_bytes <= 0:
        return None
    now = now or _now()
    with _reservations_lock:
        _prune_expired_locked(now)
        if hard_limit_bytes is not None:
            disk_used = dir_size_bytes_cached(root)
            active_reserved = sum(r.reserved_bytes for r in _reservations.values())
            if disk_used + active_reserved + needed_bytes > hard_limit_bytes:
                raise QuotaExceededError(
                    f"hard quota exceeded: used={disk_used} reserved={active_reserved} "
                    f"needed={needed_bytes} hard_limit={hard_limit_bytes}"
                )
        reservation_id = uuid.uuid4()
        _reservations[reservation_id] = _Reservation(
            reserved_bytes=int(needed_bytes),
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
        return reservation_id


def release_quota_reservation(
    session: Any = None, reservation_id: uuid.UUID | None = None
) -> None:
    if reservation_id is None:
        return
    with _reservations_lock:
        _reservations.pop(reservation_id, None)


def prune_expired_quota_reservations(
    session: Any = None, now: datetime | None = None
) -> int:
    now = now or _now()
    with _reservations_lock:
        return _prune_expired_locked(now)


def reset_quota_reservations_for_tests() -> None:
    with _reservations_lock:
        _reservations.clear()
    _clear_dir_size_cache()


def digest_to_lock_id(digest: str) -> int:
    val = int(digest[:16], 16)
    return val - (1 << 64) if val >= 1 << 63 else val


def acquire_blob_digest_lock(session: Any, digest: str) -> None:
    bind = getattr(session, "bind", None) or (
        session.get_bind() if hasattr(session, "get_bind") else None
    )
    if (
        bind is None
        or getattr(getattr(bind, "dialect", None), "name", None) != "postgresql"
    ):
        return
    from sqlalchemy import text

    try:
        session.execute(
            text("SELECT pg_advisory_xact_lock(:id)"), {"id": digest_to_lock_id(digest)}
        )
    except Exception:
        log.exception("failed to acquire PostgreSQL blob digest advisory lock")
        raise
