"""In-process per-account serial coordinators (t0243).

Replaces the DB worker_jobs queue + account_sync_leases: each account gets one
dedicated thread draining a priority queue, so same-account work is strictly
serial while different accounts proceed in parallel. Priority order:
on-demand body fetch -> remote-operation writeback -> foreground sync ->
background sync/patrol -> maintenance (gc/backup).
"""

from __future__ import annotations

import heapq
import itertools
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from mail_core.mail.domain.enums import (
    ExecutionOrigin,
    JobType,
    normalize_execution_origin,
)

log = logging.getLogger("mail_core.sync.coordinator")


def effective_priority(task: "CoordinatorTask") -> int:
    payload = task.payload if isinstance(task.payload, dict) else {}
    if task.job_type == JobType.ARCHIVE_MIME_BATCH.value and payload.get("message_id"):
        return 0
    if task.job_type == JobType.REMOTE_OPERATION_PUSH.value:
        return 1
    if task.job_type in (JobType.GC_BLOBS.value, JobType.BACKUP_RUN.value):
        return 5
    try:
        origin = normalize_execution_origin(task.execution_origin)
    except (ValueError, TypeError):
        origin = ExecutionOrigin.BACKGROUND
    return 2 if origin is ExecutionOrigin.FOREGROUND else 3


@dataclass
class CoordinatorTask:
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    job_type: str = ""
    account_id: uuid.UUID | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    execution_origin: str = ExecutionOrigin.BACKGROUND.value
    priority: int = 100
    dedupe_key: str | None = None
    run_after: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    status: str = "pending"  # pending | claimed | done | failed
    attempts: int = 0
    failure_attempts: int = 0
    last_error: str | None = None
    locked_by: str | None = None
    locked_at: datetime | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    # internal flags (not part of the former worker_jobs row contract)
    _seq: int = field(default=0, repr=False)
    _requeue_after_complete: bool = field(default=False, repr=False)
    _requeue_run_after: datetime | None = field(default=None, repr=False)
    _last_result: dict[str, Any] | None = field(default=None, repr=False)

    def sort_key(self) -> tuple[int, int, float, int]:
        return (
            effective_priority(self),
            int(self.priority or 100),
            self.run_after.timestamp() if self.run_after else 0.0,
            self._seq,
        )


def backoff_floor(task: "CoordinatorTask") -> datetime | None:
    payload = task.payload if isinstance(task.payload, dict) else {}
    raw = payload.get("_backoff_until")
    if raw:
        try:
            return datetime.fromisoformat(str(raw))
        except (ValueError, TypeError):
            pass
    return (
        task.run_after if int(getattr(task, "failure_attempts", 0) or 0) > 0 else None
    )


def merge_payload(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    # Preserve the backoff marker across merges so the floor survives;
    # other internal "_" keys from the base are dropped (baseline parity).
    merged = {
        k: v for k, v in base.items() if not k.startswith("_") or k == "_backoff_until"
    }
    for key, value in incoming.items():
        if key.startswith("_"):
            continue
        if key == "target_ids" and isinstance(value, list):
            existing = list(merged.get("target_ids") or [])
            for tid in value:
                if tid not in existing:
                    existing.append(tid)
            merged["target_ids"] = existing
        elif key == "plan_id" and "plan_id" in merged:
            continue
        else:
            merged[key] = value
    return merged


Executor = Callable[["CoordinatorTask"], bool]


def _default_executor(task: CoordinatorTask) -> bool:
    from mail_core.db.session import get_session_factory
    from mail_core.worker.handlers import handle_job

    worker_id = f"coordinator:{task.account_id or 'general'}"
    task.locked_by = worker_id
    Session = get_session_factory()
    with Session() as session:
        try:
            ok = handle_job(session, task, worker_id=worker_id)
            if session.in_transaction():
                session.commit()
            return ok
        except Exception:
            try:
                session.rollback()
            except Exception:
                pass
            raise


class AccountCoordinatorPool:
    """Registry of pending/running tasks plus one thread per account."""

    def __init__(self, executor: Executor | None = None) -> None:
        self.executor: Executor = executor or _default_executor
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._tasks: dict[uuid.UUID, CoordinatorTask] = {}
        self._seq_counter = itertools.count(1)
        self._threads: dict[uuid.UUID | None, threading.Thread] = {}
        self._running = False
        self._stop = threading.Event()
        self._idle = threading.Condition(self._lock)
        self._recovery_retry_delay_s = 5.0

    # -- registry ---------------------------------------------------------
    def submit(self, task: CoordinatorTask, *, delay_s: float = 0.0) -> CoordinatorTask:
        if delay_s > 0:
            task.run_after = datetime.now(timezone.utc) + timedelta(seconds=delay_s)
        with self._cond:
            if task.dedupe_key:
                existing = self._find_active_locked(task.dedupe_key)
                if existing is not None:
                    self._merge_into_locked(existing, task)
                    return existing
            task._seq = next(self._seq_counter)
            if task.status not in ("claimed",):
                task.status = "pending"
            self._tasks[task.id] = task
            self._ensure_thread_locked(task.account_id)
            self._cond.notify_all()
            return task

    def _find_active_locked(self, dedupe_key: str) -> CoordinatorTask | None:
        for task in self._tasks.values():
            if task.dedupe_key == dedupe_key and task.status in ("pending", "claimed"):
                return task
        return None

    def get_active_by_dedupe(self, dedupe_key: str) -> CoordinatorTask | None:
        with self._lock:
            return self._find_active_locked(dedupe_key)

    def get(self, task_id: uuid.UUID) -> CoordinatorTask | None:
        with self._lock:
            return self._tasks.get(task_id)

    def _merge_into_locked(
        self, existing: CoordinatorTask, incoming: CoordinatorTask
    ) -> None:
        floor = backoff_floor(existing)
        existing.payload = merge_payload(
            dict(existing.payload or {}), dict(incoming.payload or {})
        )
        existing.priority = min(
            int(existing.priority or 100), int(incoming.priority or 100)
        )
        left = normalize_execution_origin(existing.execution_origin)
        right = normalize_execution_origin(incoming.execution_origin)
        existing.execution_origin = (
            ExecutionOrigin.FOREGROUND.value
            if ExecutionOrigin.FOREGROUND in (left, right)
            else ExecutionOrigin.BACKGROUND.value
        )
        if existing.status == "claimed":
            existing._requeue_after_complete = True
            existing.payload["_requeue_after_complete"] = True
            if incoming.run_after is not None:
                existing.payload["_requeue_run_after"] = incoming.run_after.isoformat()
            cand = incoming.run_after or datetime.now(timezone.utc)
            if (
                existing._requeue_run_after is None
                or cand > existing._requeue_run_after
            ):
                existing._requeue_run_after = cand
        elif floor is not None and incoming.run_after and incoming.run_after < floor:
            # Merging must never wake a task that is backing off (baseline
            # _merge_into_pending_job semantics): payload/priority merge
            # proceeds, run_after stays at or beyond the backoff floor.
            if existing.run_after is None or existing.run_after < floor:
                existing.run_after = floor
        elif incoming.run_after and (
            existing.run_after is None or incoming.run_after < existing.run_after
        ):
            existing.run_after = incoming.run_after

    def requeue(self, task: CoordinatorTask) -> None:
        task_id = getattr(task, "id", None)
        if task_id is None:
            return
        with self._cond:
            task.status = "pending"
            task.locked_by = None
            task.locked_at = None
            self._tasks[task_id] = task
            self._ensure_thread_locked(getattr(task, "account_id", None))
            self._cond.notify_all()

    def remove(self, task: CoordinatorTask) -> None:
        with self._cond:
            self._tasks.pop(task.id, None)
            self._idle.notify_all()

    def prune_terminal(
        self, *, older_than: timedelta, now: datetime | None = None
    ) -> int:
        now = now or datetime.now(timezone.utc)
        cutoff = now - older_than
        with self._idle:
            doomed = [
                tid
                for tid, t in self._tasks.items()
                if t.status in ("done", "failed") and t.created_at < cutoff
            ]
            for tid in doomed:
                self._tasks.pop(tid, None)
            return len(doomed)

    def snapshot(self, *, status: str | None = None) -> list[CoordinatorTask]:
        with self._lock:
            tasks = list(self._tasks.values())
        if status is not None:
            tasks = [t for t in tasks if t.status == status]
        return sorted(tasks, key=lambda t: (t.created_at, t._seq))

    def pending_count(self) -> int:
        with self._lock:
            return sum(1 for t in self._tasks.values() if t.status == "pending")

    def has_active(self, *, account_id: uuid.UUID | None = None) -> bool:
        with self._lock:
            return any(
                t.status in ("pending", "claimed")
                and (account_id is None or t.account_id == account_id)
                for t in self._tasks.values()
            )

    # -- claiming ----------------------------------------------------------
    def _due_locked(
        self,
        *,
        account_id: uuid.UUID | None = None,
        job_types: set[str] | None = None,
        exclude_background: bool = False,
        now: datetime,
        only_account: bool = False,
    ) -> list[CoordinatorTask]:
        due = []
        for task in self._tasks.values():
            if task.status != "pending":
                continue
            run_after = task.run_after
            if run_after is not None:
                if run_after.tzinfo is None:
                    run_after = run_after.replace(tzinfo=timezone.utc)
                if run_after > now:
                    continue
            if (
                only_account or account_id is not None
            ) and task.account_id != account_id:
                continue
            if job_types and task.job_type not in job_types:
                continue
            if exclude_background:
                payload = task.payload if isinstance(task.payload, dict) else {}
                if (
                    task.job_type == JobType.ARCHIVE_MIME_BATCH.value
                    and not payload.get("message_id")
                ):
                    continue
            due.append(task)
        due.sort(key=lambda t: t.sort_key())
        return due

    def claim(
        self,
        *,
        worker_id: str,
        limit: int = 1,
        job_types: list[str] | None = None,
        account_id: uuid.UUID | None = None,
        now: datetime | None = None,
        exclude_background: bool = False,
    ) -> list[CoordinatorTask]:
        now = now or datetime.now(timezone.utc)
        with self._cond:
            due = self._due_locked(
                account_id=account_id,
                job_types=set(job_types) if job_types else None,
                exclude_background=exclude_background,
                now=now,
                only_account=account_id is not None,
            )
            claimed: list[CoordinatorTask] = []
            for task in due:
                if len(claimed) >= limit:
                    break
                task.status = "claimed"
                task.locked_by = worker_id
                task.locked_at = now
                task.attempts += 1
                claimed.append(task)
            if claimed:
                self._idle.notify_all()
                for task in claimed:
                    self._bind_tracker(task)
            return claimed

    def claim_for_account(
        self, account_id: uuid.UUID | None, now: datetime
    ) -> CoordinatorTask | None:
        with self._cond:
            # per-account thread: only its own account (general thread: account-less)
            due = [t for t in self._due_locked(now=now) if t.account_id == account_id]
            if not due:
                return None
            task = due[0]
            task.status = "claimed"
            task.locked_by = f"coordinator:{account_id or 'general'}"
            task.locked_at = now
            task.attempts += 1
            self._bind_tracker(task)
            return task

    @staticmethod
    def _bind_tracker(task: CoordinatorTask) -> None:
        try:
            from mail_core.mail.application.sync_plans import get_sync_plan_tracker

            get_sync_plan_tracker().bind_task(task)
        except Exception:
            pass

    # -- threads ------------------------------------------------------------
    def _ensure_thread_locked(self, account_id: uuid.UUID | None) -> None:
        if not self._running:
            return
        thread = self._threads.get(account_id)
        if thread is not None and thread.is_alive():
            return
        thread = threading.Thread(
            target=self._account_loop,
            args=(account_id,),
            name=f"acct-coordinator-{str(account_id)[:8] if account_id else 'general'}",
            daemon=True,
        )
        self._threads[account_id] = thread
        thread.start()

    def start(self) -> None:
        with self._cond:
            if self._running:
                return
            self._running = True
            self._stop.clear()
            for account_id in list({t.account_id for t in self._tasks.values()}):
                self._ensure_thread_locked(account_id)
            self._cond.notify_all()
        if not self._recover_pending_remote_operations():
            retry = threading.Thread(
                target=self._recover_retry_once,
                name="acct-coordinator-recovery-retry",
                daemon=True,
            )
            retry.start()

    def _recover_retry_once(self) -> None:
        if self._stop.wait(timeout=self._recovery_retry_delay_s):
            return
        if self._stop.is_set() or not self._running:
            return
        self._recover_pending_remote_operations()

    def _recover_pending_remote_operations(self) -> bool:
        # Durable writeback survives restart: re-enqueue a push per account
        # with pending/in-progress remote_operations (t0243 AC-0004).
        try:
            from sqlalchemy import select

            from mail_core.db.session import get_session_factory
            from mail_core.mail.storage.models import RemoteOperation

            Session = get_session_factory()
            with Session() as session:
                account_ids = list(
                    session.scalars(
                        select(RemoteOperation.account_id)
                        .where(RemoteOperation.status.in_(["pending", "in_progress"]))
                        .distinct()
                    ).all()
                )
            for aid in account_ids:
                self.submit(
                    CoordinatorTask(
                        job_type=JobType.REMOTE_OPERATION_PUSH.value,
                        account_id=aid,
                        payload={},
                        execution_origin=ExecutionOrigin.FOREGROUND.value,
                        priority=40,
                        dedupe_key=f"remote-op-push:{aid}",
                    )
                )
            if account_ids:
                log.info(
                    "recovered remote-operation push for %d account(s) after restart",
                    len(account_ids),
                )
            return True
        except Exception:
            log.warning(
                "remote-operation recovery scan failed; "
                "pending writebacks stay queued until the retry succeeds",
                exc_info=True,
            )
            return False

    def is_running(self) -> bool:
        return self._running

    def stop(self, timeout: float = 5.0) -> None:
        with self._idle:
            self._stop.set()
            self._running = False
            threads = list(self._threads.values())
            self._threads.clear()
            self._cond.notify_all()
        for thread in threads:
            if thread is not threading.current_thread():
                thread.join(timeout=timeout)

    def _account_loop(self, account_id: uuid.UUID | None) -> None:
        while not self._stop.is_set():
            task = self.claim_for_account(account_id, datetime.now(timezone.utc))
            if task is None:
                with self._cond:
                    self._cond.wait(timeout=0.25)
                continue
            self.execute(task)

    def execute(self, task: CoordinatorTask) -> bool:
        ok = False
        try:
            ok = bool(self.executor(task))
        except Exception:
            log.exception("coordinator task %s (%s) failed", task.id, task.job_type)
            ok = False
            if task.status == "claimed":
                # executor contract: handlers settle tasks themselves; an
                # exception escaping leaves the task claimed -> requeue once.
                task.status = "pending"
                task.locked_by = None
                task.locked_at = None
                task.run_after = datetime.now(timezone.utc) + timedelta(seconds=5)
        finally:
            requeue = bool(task._requeue_after_complete and task.status == "done")
            if requeue:
                task._requeue_after_complete = False
                follow = CoordinatorTask(
                    id=uuid.uuid4(),
                    job_type=task.job_type,
                    account_id=task.account_id,
                    payload={
                        k: v
                        for k, v in dict(task.payload or {}).items()
                        if not k.startswith("_")
                    },
                    execution_origin=task.execution_origin,
                    priority=task.priority,
                    dedupe_key=task.dedupe_key,
                    run_after=task._requeue_run_after or datetime.now(timezone.utc),
                )
                task._requeue_run_after = None
                with self._idle:
                    self._tasks.pop(task.id, None)
                self.submit(follow)
            elif task.status in ("done", "failed"):
                with self._idle:
                    self._tasks.pop(task.id, None)
                    self._idle.notify_all()
            else:
                with self._idle:
                    self._idle.notify_all()
        return ok

    def wait_idle(
        self, timeout: float = 10.0, *, account_id: uuid.UUID | None = None
    ) -> bool:
        deadline = time.monotonic() + timeout
        with self._idle:
            while True:
                if not self.has_active(account_id=account_id):
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._idle.wait(timeout=min(0.25, remaining))

    def run_due_sync(
        self, *, worker_id: str, limit: int | None = None, now: datetime | None = None
    ) -> tuple[int, int]:
        """Claim due tasks and execute them in the calling thread (test/_tick path)."""
        claimed = self.claim(
            worker_id=worker_id,
            limit=limit or 100,
            now=now,
        )
        handled = 0
        for task in claimed:
            if self.execute(task):
                handled += 1
        return (len(claimed), handled)

    def reset_for_tests(self) -> None:
        self.stop(timeout=2.0)
        with self._idle:
            self._tasks.clear()
            self._threads.clear()
        self._stop.clear()


_pool: AccountCoordinatorPool | None = None
_pool_lock = threading.Lock()


def get_coordinator_pool() -> AccountCoordinatorPool:
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                _pool = AccountCoordinatorPool()
    return _pool


def reset_coordinator_pool_for_tests() -> None:
    global _pool
    with _pool_lock:
        old = _pool
        _pool = None
    if old is not None:
        old.reset_for_tests()
