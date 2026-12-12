"""In-process SSE fan-out with a bounded replay ring (t0243).

Replaces the DB outbox publication pipeline: events are published to this
dispatcher only after the originating transaction commits (see
mail_core.db.events), appended to a per-process ring buffer, and fanned out
to async subscriber queues. A reconnecting client whose cursor fell out of
the ring gets a resync signal from the SSE layer instead of silent loss.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

log = logging.getLogger("mail_core.realtime.dispatcher")
Subscriber = Callable[[dict[str, Any]], None]
SSE_STREAM_CLOSE = object()

DEFAULT_RING_SIZE = 1000


@dataclass
class RingItem:
    seq: int
    event_type: str
    account_id: str | None
    payload: dict[str, Any]
    created_at: str | None


class OutboxDispatcher:
    def __init__(self, *, ring_size: int = DEFAULT_RING_SIZE) -> None:
        self._subs = defaultdict(list)
        self._lock = threading.Lock()
        self._dispatch_lock = threading.Lock()
        self._last_dispatched_seq = 0
        self._baseline_established = False
        self._last_fanout_targets = 0
        self._unacked_cross_loop = {}
        self._unacked_queues = {}
        self._stop = False
        self._epoch = str(uuid.uuid4())
        self._ring = deque(maxlen=max(1, int(ring_size)))
        self._next_seq = 1
        self._ring_size = max(1, int(ring_size))

    # -- in-process bus -----------------------------------------------------
    def bus_head(self) -> tuple[str, int]:
        with self._lock:
            return (self._epoch, self._next_seq - 1)

    def pruned_through_seq(self) -> int:
        with self._lock:
            if not self._ring:
                return 0
            return max(0, self._ring[0].seq - 1)

    def publish(
        self,
        event_type: str,
        *,
        account_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> int:
        with self._lock:
            seq = self._next_seq
            self._next_seq += 1
            created_at = datetime.now(timezone.utc).isoformat()
            self._ring.append(
                RingItem(
                    seq=seq,
                    event_type=event_type,
                    account_id=str(account_id) if account_id else None,
                    payload=dict(payload or {}),
                    created_at=created_at,
                )
            )
            epoch = self._epoch
        event = {
            "id": f"v2:{epoch}:{seq}",
            "publication_seq": seq,
            "event": event_type,
            "account_id": str(account_id) if account_id else None,
            "data": dict(payload or {}),
            "created_at": created_at,
        }
        self._fanout(event)
        self._last_dispatched_seq = seq
        return seq

    def fetch_since(
        self,
        *,
        after_seq: int,
        limit: int = 100,
        account_id: str | None = None,
    ) -> list[tuple[int, RingItem]] | None:
        """Return items after ``after_seq`` or None when the cursor fell out of the ring."""
        with self._lock:
            if self._ring and after_seq < self._ring[0].seq - 1:
                return None
            out: list[tuple[int, RingItem]] = []
            for item in self._ring:
                if item.seq <= after_seq:
                    continue
                if (
                    account_id
                    and item.account_id
                    and item.account_id != str(account_id)
                ):
                    continue
                out.append((item.seq, item))
                if len(out) >= limit:
                    break
            return out

    def dispatch_once(self, *, require_subscribers: bool = False) -> int:
        """Legacy no-op: publication now happens synchronously at commit time."""
        return 0

    @property
    def unacked_cross_loop_deliveries(self) -> int:
        with self._lock:
            return sum(self._unacked_cross_loop.values())

    def _note_cross_loop_scheduled(self, q: asyncio.Queue) -> None:
        with self._lock:
            key = id(q)
            self._unacked_cross_loop[key] = self._unacked_cross_loop.get(key, 0) + 1
            self._unacked_queues[key] = q

    def _ack_cross_loop(self, q: asyncio.Queue) -> None:
        with self._lock:
            key = id(q)
            pending = self._unacked_cross_loop.get(key, 0)
            if pending <= 1:
                self._unacked_cross_loop.pop(key, None)
                self._unacked_queues.pop(key, None)
            else:
                self._unacked_cross_loop[key] = pending - 1

    def _report_unacked_loss(self, q: asyncio.Queue, *, reason: str) -> int:
        with self._lock:
            key = id(q)
            lost = self._unacked_cross_loop.pop(key, 0)
            self._unacked_queues.pop(key, None)
        if lost:
            log.warning(
                "lost %d cross-loop SSE deliveries to queue %s that were never acknowledged (%s); "
                "that subscriber must resync",
                lost,
                key,
                reason,
            )
        return lost

    def subscribe(
        self, *, account_id: str | None = None, session_epoch: int | None = None
    ) -> asyncio.Queue:
        key = account_id or "*"
        q: asyncio.Queue = asyncio.Queue(maxsize=256)
        if session_epoch is not None:
            setattr(q, "_mail_core_session_epoch", session_epoch)
        loop = asyncio.get_running_loop()
        with self._lock:
            self._subs[key].append((loop, q))
        return q

    def _set_subs_locked(self, key: str, entries: list) -> None:
        if entries:
            self._subs[key] = entries
        else:
            self._subs.pop(key, None)

    def unsubscribe(self, q: asyncio.Queue, *, account_id: str | None = None) -> None:
        key = account_id or "*"
        with self._lock:
            self._set_subs_locked(
                key, [(lp, qq) for lp, qq in self._subs.get(key, []) if qq is not q]
            )

    def _isolate(self, q: asyncio.Queue, *, signal_stream: bool = True) -> None:
        log.warning("isolating slow consumer queue %s", id(q))
        with self._lock:
            if getattr(q, "_mail_core_isolated", False):
                return
            setattr(q, "_mail_core_isolated", True)
            for key in list(self._subs.keys()):
                self._set_subs_locked(
                    key, [(lp, qq) for lp, qq in self._subs[key] if qq is not q]
                )
        if not signal_stream:
            return
        try:
            q.put_nowait(SSE_STREAM_CLOSE)
        except asyncio.QueueFull:
            resync_hint = None
            while not q.empty():
                try:
                    item = q.get_nowait()
                    if (
                        isinstance(item, dict)
                        and item.get("event") == "client.resync_hint"
                    ):
                        resync_hint = item
                except asyncio.QueueEmpty:
                    break
            if resync_hint is not None:
                resync_hint["_mail_core_close_after_delivery"] = True
                q.put_nowait(resync_hint)
            else:
                q.put_nowait(SSE_STREAM_CLOSE)

    def has_local_subscribers(self) -> bool:
        with self._lock:
            return any(bool(v) for v in self._subs.values())

    @staticmethod
    def _put(q: asyncio.Queue, event: dict[str, Any]) -> bool:
        if getattr(q, "_mail_core_isolated", False):
            return False
        try:
            q.put_nowait(event)
            return True
        except asyncio.QueueFull:
            log.warning("sse queue full; dropping event id=%s", event.get("id"))
            dropped_event_id = None
            captured_dropped_event = False
            while not q.empty():
                try:
                    item = q.get_nowait()
                    if not captured_dropped_event and isinstance(item, dict):
                        dropped_event_id = item.get("id")
                        captured_dropped_event = True
                except asyncio.QueueEmpty:
                    break
            hint = {
                "id": event.get("id"),
                "event": "client.resync_hint",
                "account_id": event.get("account_id"),
                "data": {
                    "reason": "sse_queue_full",
                    "dropped_event_id": dropped_event_id,
                },
                "created_at": event.get("created_at"),
            }
            try:
                q.put_nowait(hint)
            except asyncio.QueueFull:
                log.warning(
                    "sse queue full; could not deliver resync hint id=%s",
                    event.get("id"),
                )
            return False

    def _fanout_one(
        self, loop: asyncio.AbstractEventLoop, q: asyncio.Queue, event: dict[str, Any]
    ) -> bool:
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            ok = self._put(q, event)
            if not ok:
                self._isolate(q)
            return ok

        def _run() -> None:
            self._ack_cross_loop(q)
            try:
                if not self._put(q, event):
                    self._isolate(q)
            except Exception:
                log.exception("failed to fan out SSE event id=%s", event.get("id"))
                self._isolate(q)

        self._note_cross_loop_scheduled(q)
        try:
            loop.call_soon_threadsafe(_run)
        except RuntimeError:
            self._ack_cross_loop(q)
            self._report_unacked_loss(q, reason="subscriber loop closed")
            self._isolate(q, signal_stream=False)
            return False
        return True

    def _fanout(self, event: dict[str, Any]) -> bool:
        account_id = event.get("account_id")
        with self._lock:
            if account_id:
                targets = list(self._subs.get("*", []))
                targets.extend(self._subs.get(str(account_id), []))
            else:
                seen_q_ids = set()
                targets = []
                for sub_list in self._subs.values():
                    for loop, q in sub_list:
                        if id(q) not in seen_q_ids:
                            seen_q_ids.add(id(q))
                            targets.append((loop, q))
        self._last_fanout_targets = len(targets)
        if not targets:
            return False
        ok = True
        for loop, q in targets:
            if not self._fanout_one(loop, q, event):
                ok = False
        return ok

    def close_session_streams(self, *, current_epoch: int | None = None) -> None:
        with self._lock:
            targets: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []
            target_ids: set[int] = set()
            seen: set[int] = set()
            for subscriptions in self._subs.values():
                for loop, queue in subscriptions:
                    queue_id = id(queue)
                    queue_epoch = getattr(queue, "_mail_core_session_epoch", None)
                    if (
                        queue_id not in seen
                        and queue_epoch is not None
                        and (current_epoch is None or queue_epoch != current_epoch)
                    ):
                        seen.add(queue_id)
                        target_ids.add(queue_id)
                        targets.append((loop, queue))
            for key, subscriptions in list(self._subs.items()):
                self._set_subs_locked(
                    key,
                    [
                        (loop, queue)
                        for loop, queue in subscriptions
                        if id(queue) not in target_ids
                    ],
                )
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None
        for loop, queue in targets:

            def close_queue(subscriber=queue) -> None:
                setattr(subscriber, "_mail_core_isolated", True)
                while True:
                    try:
                        subscriber.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                try:
                    subscriber.put_nowait(SSE_STREAM_CLOSE)
                except asyncio.QueueFull:
                    log.error(
                        "could not enqueue SSE close sentinel after session revocation"
                    )

            if loop is running_loop:
                close_queue()
                continue
            try:
                loop.call_soon_threadsafe(close_queue)
            except RuntimeError:
                self._report_unacked_loss(
                    queue, reason="subscriber loop closed during session revocation"
                )
                continue

    def request_stop(self) -> None:
        self._stop = True


_dispatcher: OutboxDispatcher | None = None
_dispatcher_lock = threading.Lock()


def get_dispatcher() -> OutboxDispatcher:
    global _dispatcher
    if _dispatcher is None:
        with _dispatcher_lock:
            if _dispatcher is None:
                _dispatcher = OutboxDispatcher()
    return _dispatcher
