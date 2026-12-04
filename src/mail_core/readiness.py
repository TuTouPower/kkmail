"""Readiness probe with a single Core-Connection read path and short TTL cache (t095)."""
from __future__ import annotations
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from sqlalchemy import text
from mail_core.config.loader import resolve_embedded_worker
from mail_core.liveness import read_liveness_stamp, stamp_path, stamp_required
DEFAULT_TTL_S = 5.0

@dataclass(frozen=True)
class ReadinessSnapshot:
    schema_revision: str | None
    listener_ready: bool
    worker_active: bool
    worker_lag_seconds: float | None

class ReadinessProbe:

    def __init__(self, *, ttl_s: float=DEFAULT_TTL_S) -> None:
        self.ttl_s = max(0.0, ttl_s)
        self._lock = threading.Lock()
        self._cached_at: float = 0.0
        self._snapshot: ReadinessSnapshot | None = None

    def invalidate(self) -> None:
        with self._lock:
            self._cached_at = 0.0
            self._snapshot = None

    def cached_worker_active(self) -> bool | None:
        with self._lock:
            if self._snapshot is None:
                return None
            if time.monotonic() - self._cached_at < self.ttl_s:
                return self._snapshot.worker_active
            return None

    def snapshot(self, *, schema_revision: str | None, listener_ready: bool, worker_active: bool, worker_lag_seconds: float | None=None) -> ReadinessSnapshot:
        now = time.monotonic()
        with self._lock:
            fresh = self._snapshot is not None and now - self._cached_at < self.ttl_s
            if fresh:
                assert self._snapshot is not None
                return self._snapshot
            snap = ReadinessSnapshot(schema_revision=schema_revision, listener_ready=listener_ready, worker_active=worker_active, worker_lag_seconds=worker_lag_seconds)
            self._snapshot = snap
            self._cached_at = now
            return snap
_probe = ReadinessProbe()

def get_readiness_probe() -> ReadinessProbe:
    return _probe

def read_worker_active_via_core(engine: Any, *, stale_after_s: float=60.0) -> tuple[bool, float | None]:
    from mail_core.worker.heartbeat import HEARTBEAT_PREFIX, _parse_heartbeat_row
    now_dt = datetime.now(timezone.utc)
    with engine.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
        rows = conn.execute(text('SELECT value FROM app_settings WHERE key LIKE :prefix'), {'prefix': f'{HEARTBEAT_PREFIX}%'}).scalars().all()
    active = False
    min_lag: float | None = None
    for value in rows:
        parsed = _parse_heartbeat_row(value)
        if parsed is None:
            continue
        _data, updated_at = parsed
        lag = max(0.0, (now_dt - updated_at).total_seconds())
        if lag <= stale_after_s:
            active = True
            if min_lag is None or lag < min_lag:
                min_lag = lag
    if stamp_required(embedded_worker=resolve_embedded_worker()):
        path = stamp_path()
        stamp = read_liveness_stamp()
        if not isinstance(stamp, dict):
            active = False
        else:
            try:
                age = time.time() - path.stat().st_mtime
                if age > stale_after_s:
                    active = False
            except OSError:
                active = False
    return (active, min_lag)
