from __future__ import annotations
import contextlib
import logging
import os
import threading
from enum import StrEnum
from typing import Any, Callable, Iterator, Protocol

log = logging.getLogger("mail_core.providers.connection_slots")
from mail_core.config import get_config

_SLOT_BASE_KEY = 1263337472


def get_total_slots() -> int:
    return get_config().total_slots


def get_background_start_slot() -> int:
    return get_config().background_start_slot


def get_capacity_retry_seconds() -> float:
    return get_config().capacity_retry_seconds


class TrafficClass(StrEnum):
    FOREGROUND = "foreground"
    BACKGROUND = "background"


def _coerce_traffic_class(value: Any) -> TrafficClass:
    if isinstance(value, TrafficClass):
        return value
    if isinstance(value, bool):
        return TrafficClass.BACKGROUND if value else TrafficClass.FOREGROUND
    text = str(value or "").strip().lower()
    if text in ("background", "bg", "archive"):
        return TrafficClass.BACKGROUND
    return TrafficClass.FOREGROUND


def candidate_slots(traffic_class: TrafficClass) -> range:
    cfg = get_config()
    if traffic_class is TrafficClass.BACKGROUND:
        return range(cfg.background_start_slot, cfg.total_slots)
    return range(0, cfg.total_slots)


def traffic_class_for_job(
    job_type: Any,
    *,
    message_id: Any = None,
    payload: dict | None = None,
    execution_origin: Any = None,
) -> TrafficClass:
    mid = message_id
    if mid is None and payload:
        mid = payload.get("message_id")
    if str(job_type or "") == "archive_mime_batch" and (not mid):
        return TrafficClass.BACKGROUND
    if mid is None and str(execution_origin or "").strip().lower() == "background":
        return TrafficClass.BACKGROUND
    return TrafficClass.FOREGROUND


class ProviderCapacityUnavailable(RuntimeError):
    @property
    def retry_after_seconds(self) -> float:
        return get_config().capacity_retry_seconds


class ProviderControlError(RuntimeError):
    @property
    def retry_after_seconds(self) -> float:
        return get_config().capacity_retry_seconds


from mail_core.net.bulkhead import EndpointCircuitOpenError

CAPACITY_ERRORS: tuple[type[BaseException], ...] = (
    ProviderCapacityUnavailable,
    ProviderControlError,
    EndpointCircuitOpenError,
)


def is_capacity_error(exc: BaseException | None) -> bool:
    return isinstance(exc, CAPACITY_ERRORS)


class _SlotBackend(Protocol):
    def try_lock(self, slot: int) -> bool: ...
    def release(self, slot: int) -> None: ...


class ConnectionPermit:
    def __init__(
        self, *, slot: int, traffic_class: TrafficClass, backend: _SlotBackend
    ) -> None:
        self.slot = slot
        self.traffic_class = traffic_class
        self._backend = backend
        self._released = False
        self._lock = threading.Lock()

    def release(self) -> None:
        with self._lock:
            if self._released:
                return
            self._released = True
        try:
            self._backend.release(self.slot)
        except Exception as exc:
            log.warning("failed to release provider permit slot %s: %s", self.slot, exc)

    @property
    def released(self) -> bool:
        return self._released

    def __enter__(self) -> "ConnectionPermit":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.release()


class _PsycopgSlotBackend:
    def __init__(self, dsn: str) -> None:
        import psycopg
        from mail_core.security.redact import safe_error

        try:
            self._conn = psycopg.connect(dsn, autocommit=True)
        except Exception as exc:
            raise ProviderControlError(
                f"slot control connection failed: {safe_error(exc)}"
            ) from exc

    def try_lock(self, slot: int) -> bool:
        from mail_core.security.redact import safe_error

        try:
            with self._conn.cursor() as cur:
                cur.execute("SELECT pg_try_advisory_lock(%s)", (_SLOT_BASE_KEY + slot,))
                row = cur.fetchone()
            return bool(row and row[0])
        except Exception as exc:
            raise ProviderControlError(
                f"slot control lock failed for slot {slot}: {safe_error(exc)}"
            ) from exc

    def release(self, slot: int) -> None:
        try:
            with self._conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", (_SLOT_BASE_KEY + slot,))
        except Exception:
            pass
        finally:
            try:
                self._conn.close()
            except Exception:
                pass


class _InMemorySlotState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.held: dict[int, TrafficClass] = {}
        self.current = 0
        self.peak = 0
        self.current_background = 0
        self.peak_background = 0

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {
                "held_slots": sorted(self.held),
                "current": self.current,
                "peak": self.peak,
                "current_background": self.current_background,
                "peak_background": self.peak_background,
            }

    def reset(self) -> None:
        with self.lock:
            self.held.clear()
            self.current = 0
            self.peak = 0
            self.current_background = 0
            self.peak_background = 0


_IN_MEMORY_STATE = _InMemorySlotState()


class _InMemorySlotBackend:
    def __init__(self, state: _InMemorySlotState, traffic_class: TrafficClass) -> None:
        self._state = state
        self._traffic_class = traffic_class
        self._slot: int | None = None

    def try_lock(self, slot: int) -> bool:
        with self._state.lock:
            if slot in self._state.held:
                return False
            self._state.held[slot] = self._traffic_class
            self._slot = slot
            self._state.current += 1
            self._state.peak = max(self._state.peak, self._state.current)
            if self._traffic_class is TrafficClass.BACKGROUND:
                self._state.current_background += 1
                self._state.peak_background = max(
                    self._state.peak_background, self._state.current_background
                )
            return True

    def release(self, slot: int) -> None:
        with self._state.lock:
            if self._state.held.pop(slot, None) is not None:
                self._state.current -= 1
                if self._traffic_class is TrafficClass.BACKGROUND:
                    self._state.current_background -= 1
            self._slot = None


class PermitFactory(Protocol):
    def acquire(self, traffic_class: TrafficClass | str | bool) -> ConnectionPermit: ...


def _acquire_with_backend(
    make_backend: Callable[[TrafficClass], _SlotBackend], traffic_class: TrafficClass
) -> ConnectionPermit:
    backend = make_backend(traffic_class)
    try:
        for slot in candidate_slots(traffic_class):
            if backend.try_lock(slot):
                return ConnectionPermit(
                    slot=slot, traffic_class=traffic_class, backend=backend
                )
    except BaseException:
        try:
            backend.release(-1)
        except Exception:
            pass
        raise
    try:
        backend.release(-1)
    except Exception:
        pass
    scope = "background" if traffic_class is TrafficClass.BACKGROUND else "global"
    raise ProviderCapacityUnavailable(
        f"all {scope} provider connection permits are in use"
    )


class DedicatedSlotPermitFactory:
    def __init__(self, dsn: str | None = None) -> None:
        self._dsn = dsn

    def _resolve_dsn(self) -> str:
        if self._dsn:
            return self._dsn
        raw = (os.environ.get("MAIL_CORE_DATABASE_URL") or "").strip()
        if not raw:
            raise ProviderControlError(
                "MAIL_CORE_DATABASE_URL is required for slot control"
            )
        from sqlalchemy.engine.url import make_url

        url = make_url(raw)
        if url.drivername.startswith("postgresql"):
            url = url.set(drivername="postgresql")
        return url.render_as_string(hide_password=False)

    def acquire(self, traffic_class: TrafficClass | str | bool) -> ConnectionPermit:
        tc = _coerce_traffic_class(traffic_class)
        dsn = self._resolve_dsn()
        return _acquire_with_backend(lambda _tc: _PsycopgSlotBackend(dsn), tc)


class InMemoryPermitFactory:
    def __init__(self, state: _InMemorySlotState | None = None) -> None:
        self._state = state or _IN_MEMORY_STATE

    def acquire(self, traffic_class: TrafficClass | str | bool) -> ConnectionPermit:
        tc = _coerce_traffic_class(traffic_class)
        return _acquire_with_backend(
            lambda klass: _InMemorySlotBackend(self._state, klass), tc
        )

    def snapshot(self) -> dict[str, Any]:
        return self._state.snapshot()

    def reset(self) -> None:
        self._state.reset()


def default_permit_factory() -> PermitFactory:
    if (os.environ.get("MAIL_CORE_DATABASE_URL") or "").strip():
        return DedicatedSlotPermitFactory()
    return InMemoryPermitFactory()


def acquire_permit(
    permit_factory: PermitFactory | None, traffic_class: TrafficClass | str | bool
) -> ConnectionPermit | None:
    if permit_factory is None:
        return None
    return permit_factory.acquire(_coerce_traffic_class(traffic_class))


@contextlib.contextmanager
def permit_scope(
    permit_factory: PermitFactory | None, traffic_class: TrafficClass | str | bool
) -> Iterator[ConnectionPermit | None]:
    permit = acquire_permit(permit_factory, traffic_class)
    if permit is None:
        yield None
        return
    try:
        yield permit
    finally:
        permit.release()


@contextlib.contextmanager
def provider_connection_permit(
    *,
    traffic_class: TrafficClass | str | None = None,
    permit_factory: PermitFactory | None = None,
) -> Iterator[int]:
    tc = (
        TrafficClass.FOREGROUND
        if traffic_class is None
        else _coerce_traffic_class(traffic_class)
    )
    factory = permit_factory or default_permit_factory()
    permit = factory.acquire(tc)
    try:
        yield permit.slot
    finally:
        permit.release()
