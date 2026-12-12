"""Readiness probe over the in-process coordinator (t0243).

/ready reflects DB reachability + schema head + coordinator run state.
No app_settings heartbeat rows and no liveness stamps.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

DEFAULT_TTL_S = 5.0


@dataclass(frozen=True)
class ReadinessSnapshot:
    schema_revision: str | None
    coordinator_active: bool
    # legacy alias fields kept for callers that still read them
    listener_ready: bool = True
    worker_active: bool = False
    worker_lag_seconds: float | None = None


class ReadinessProbe:
    def __init__(self, *, ttl_s: float = DEFAULT_TTL_S) -> None:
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
                return self._snapshot.coordinator_active
            return None

    def cached_coordinator_active(self) -> bool | None:
        return self.cached_worker_active()

    def snapshot(
        self,
        *,
        schema_revision: str | None,
        coordinator_active: bool | None = None,
        listener_ready: bool = True,
        worker_active: bool | None = None,
        worker_lag_seconds: float | None = None,
    ) -> ReadinessSnapshot:
        active = (
            coordinator_active
            if coordinator_active is not None
            else bool(worker_active)
        )
        now = time.monotonic()
        with self._lock:
            fresh = self._snapshot is not None and now - self._cached_at < self.ttl_s
            if fresh:
                assert self._snapshot is not None
                return self._snapshot
            snap = ReadinessSnapshot(
                schema_revision=schema_revision,
                coordinator_active=active,
                listener_ready=listener_ready,
                worker_active=active,
                worker_lag_seconds=worker_lag_seconds,
            )
            self._snapshot = snap
            self._cached_at = now
            return snap


_probe = ReadinessProbe()


def get_readiness_probe() -> ReadinessProbe:
    return _probe


def coordinator_active_now() -> bool:
    try:
        from mail_core.sync.coordinator import get_coordinator_pool

        return bool(get_coordinator_pool().is_running())
    except Exception:
        return False


def read_worker_active_via_core(
    engine: Any, *, stale_after_s: float = 60.0
) -> tuple[bool, float | None]:
    """Legacy name retained; readiness is now the in-process coordinator state."""
    return (coordinator_active_now(), None)
