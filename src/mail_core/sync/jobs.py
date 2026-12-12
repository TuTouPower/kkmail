"""Coordinator-backed job façade (t0243 replaces worker_jobs table).

Preserves the enqueue_job/claim_jobs/complete_job/fail_job/reschedule_job
call shapes used across sync/engine/handlers so domain logic is untouched;
storage is the in-process AccountCoordinatorPool staging list on the session
(published on commit, discarded on rollback).
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence

from sqlalchemy.orm import Session

from mail_core.mail.domain.enums import (
    ExecutionOrigin,
    JobType,
    SyncExecutionOutcome,
    normalize_execution_origin,
)
from mail_core.mail.domain.failures import StructuredFailure
from mail_core.realtime.events import PENDING_EVENTS_KEY, PENDING_TASKS_KEY
from mail_core.sync.context import coalesce_execution_origin
from mail_core.sync.coordinator import (
    CoordinatorTask,
    backoff_floor,
    get_coordinator_pool,
    merge_payload,
)

log = logging.getLogger("mail_core.sync.jobs")
DEFAULT_MAX_ATTEMPTS = 8
DEFAULT_RECLAIM_LIMIT = 100
FOLDER_DELETED_MESSAGE = "文件夹已删除，无法完成同步"
LEASE_JOB_TYPES: frozenset[str] = frozenset(
    {
        JobType.SYNC_ACCOUNT_FOLDERS.value,
        JobType.SYNC_FOLDER_METADATA.value,
        JobType.SYNC_FOLDER_DELTA.value,
        JobType.RECONCILE_FOLDER.value,
        JobType.REMOTE_OPERATION_PUSH.value,
    }
)


class JobOwnershipError(RuntimeError):
    pass


def _assert_job_owner(job: Any, worker_id: str | None) -> None:
    if worker_id is None:
        return
    if getattr(job, "status", None) != "claimed":
        # Tasks settled without a claim (direct handle_job tests) stay permissive:
        # only reject when a different owner holds the claim.
        locked_by = getattr(job, "locked_by", None)
        if locked_by is not None and locked_by != worker_id:
            raise JobOwnershipError(
                f"job {job.id} locked_by={locked_by!r} != worker_id={worker_id!r}"
            )
        return
    locked_by = getattr(job, "locked_by", None)
    if locked_by is not None and locked_by != worker_id:
        raise JobOwnershipError(
            f"job {job.id} locked_by={locked_by!r} != worker_id={worker_id!r}"
        )


def _max_attempts() -> int:
    return int(
        os.environ.get("MAIL_CORE_JOB_MAX_ATTEMPTS") or str(DEFAULT_MAX_ATTEMPTS)
    )


def backoff_seconds(attempts: int) -> int:
    return min(3600, 2 ** max(0, int(attempts) - 1))


def _strip_fencing_token(job: Any) -> None:
    payload = getattr(job, "payload", None)
    if isinstance(payload, dict) and "_fencing_token" in payload:
        cleaned = dict(payload)
        cleaned.pop("_fencing_token", None)
        job.payload = cleaned


PENDING_MERGES_KEY = "_pending_pool_task_snapshots"
PENDING_FLUSHED_KEY = "_pending_flushed_pool_tasks"


def _snapshot_active_task(session: Any, task: Any) -> None:
    """Record pre-merge pool state so an outer rollback can undo the merge.

    Merges into already-active pool tasks are visible immediately (callers
    read the merged payload in the same unit of work); the snapshot makes
    the merge transactional: db.events restores it on rollback and
    discards it on commit.
    """
    info = getattr(session, "info", None)
    if not isinstance(info, dict):
        return
    info.setdefault(PENDING_MERGES_KEY, []).append(
        {
            "task": task,
            "payload": dict(getattr(task, "payload", None) or {}),
            "priority": getattr(task, "priority", None),
            "execution_origin": getattr(task, "execution_origin", None),
            "run_after": getattr(task, "run_after", None),
            "_requeue_after_complete": getattr(task, "_requeue_after_complete", False),
            "_requeue_run_after": getattr(task, "_requeue_run_after", None),
        }
    )


def restore_pending_merges(session: Any) -> None:
    """Undo pre-commit pool merges/flushes after an outermost rollback."""
    info = getattr(session, "info", None)
    if not isinstance(info, dict):
        return
    snapshots = info.pop(PENDING_MERGES_KEY, []) or []
    for snap in reversed(snapshots):
        task = snap["task"]
        task.payload = snap["payload"]
        task.priority = snap["priority"]
        task.execution_origin = snap["execution_origin"]
        task.run_after = snap["run_after"]
        task._requeue_after_complete = snap["_requeue_after_complete"]
        task._requeue_run_after = snap["_requeue_run_after"]
    flushed = info.pop(PENDING_FLUSHED_KEY, []) or []
    if flushed:
        pool = get_coordinator_pool()
        for task in reversed(flushed):
            if getattr(task, "status", None) == "pending":
                pool.remove(task)


def discard_pending_merges(session: Any) -> None:
    info = getattr(session, "info", None)
    if not isinstance(info, dict):
        return
    info.pop(PENDING_MERGES_KEY, None)
    info.pop(PENDING_FLUSHED_KEY, None)


def _backoff_floor(task: Any) -> datetime | None:
    return backoff_floor(task)


def _merge_into_pending_job(
    existing: Any,
    *,
    payload: dict | None,
    priority: int,
    run_after: datetime,
    execution_origin: ExecutionOrigin | str,
) -> None:
    """Merge into a pending task without waking it out of backoff."""
    floor = _backoff_floor(existing)
    existing.payload = merge_payload(dict(existing.payload or {}), payload or {})
    existing.priority = min(int(existing.priority or 100), int(priority))
    existing.execution_origin = coalesce_execution_origin(
        normalize_execution_origin(existing.execution_origin),
        normalize_execution_origin(execution_origin),
    ).value
    if floor is not None and run_after < floor:
        if existing.run_after is None or existing.run_after < floor:
            existing.run_after = floor
    elif existing.run_after is None or run_after < existing.run_after:
        existing.run_after = run_after


def flush_pending_tasks(session: Any) -> list[CoordinatorTask]:
    """Submit tasks staged on this session (used by claim_jobs in same-session flows).

    Flushes before the caller's commit are recorded (snapshots + flushed
    identities) so an outermost rollback removes/restores them instead
    of leaking into the pool (t0243 review code f0001).
    """
    info = getattr(session, "info", None)
    if not isinstance(info, dict):
        return []
    tasks = info.pop(PENDING_TASKS_KEY, []) or []
    if not tasks:
        return []
    pool = get_coordinator_pool()
    submitted: list[CoordinatorTask] = []
    for task in tasks:
        if task.dedupe_key:
            existing = pool.get_active_by_dedupe(task.dedupe_key)
            if existing is not None and existing is not task:
                _snapshot_active_task(session, existing)
        result = pool.submit(task)
        if result is task and isinstance(info, dict):
            info.setdefault(PENDING_FLUSHED_KEY, []).append(task)
        submitted.append(result)
    return submitted


def _advance_delta_watermark_on_settle(
    session: Session,
    job: Any,
    *,
    settled: bool,
    result: dict | None = None,
    now: datetime | None = None,
) -> None:
    if not settled or getattr(job, "job_type", None) != JobType.SYNC_FOLDER_DELTA.value:
        return
    if getattr(job, "account_id", None) is None:
        return
    payload = getattr(job, "payload", None) or {}
    if not isinstance(payload, dict) or not payload.get("folder_id"):
        return
    if result is not None:
        from mail_core.sync.checkpoints import is_delta_settled_result

        if not is_delta_settled_result(result):
            return
    try:
        folder_id = uuid.UUID(str(payload["folder_id"]))
    except (ValueError, AttributeError, TypeError):
        return
    from mail_core.sync.checkpoints import (
        advance_delta_settlement_watermark,
        is_delta_data_settled_result,
    )

    raw_token = (
        result.get("fencing_token")
        if isinstance(result, dict)
        else payload.get("_fencing_token")
    )
    fencing_token = None
    if raw_token is not None and not isinstance(raw_token, bool):
        try:
            fencing_token = int(raw_token)
        except (ValueError, TypeError):
            pass
    advance_delta_settlement_watermark(
        session,
        account_id=job.account_id,
        folder_id=folder_id,
        settled_at=now,
        fencing_token=fencing_token,
        data_settled=bool(result is not None and is_delta_data_settled_result(result)),
    )


def _execution_outcome_for_result(result: dict | None) -> str:
    if not isinstance(result, dict):
        return SyncExecutionOutcome.SUPERSEDED.value
    status = result.get("status")
    if status in ("capacity_unavailable", "lease_busy", "rate_limited"):
        return SyncExecutionOutcome.DEFERRED.value
    if status in ("fencing_mismatch", "cursor_invalid"):
        return SyncExecutionOutcome.SUPERSEDED.value
    if status == "sync_disabled":
        return SyncExecutionOutcome.FAILED.value
    if status == "skipped":
        if result.get("reason") in (
            "baseline_pending",
            "full_scan_incomplete",
            "baseline_required",
        ):
            return SyncExecutionOutcome.CONTINUED.value
        return SyncExecutionOutcome.SUPERSEDED.value
    if status == "ok":
        return SyncExecutionOutcome.CONTINUED.value
    return SyncExecutionOutcome.SUPERSEDED.value


def _terminal_failure_for_result(result: dict | None) -> tuple[str, str] | None:
    if isinstance(result, dict) and result.get("status") == "sync_disabled":
        return ("sync_disabled", "账户同步已停用，无法完成同步")
    if isinstance(result, dict) and result.get("status") == "skipped":
        reason = result.get("reason")
        if reason == "derived_view":
            return ("derived_view", "文件夹是只读派生视图，无法完成同步")
        if reason == "folder_not_selectable":
            return ("folder_not_selectable", "文件夹不可选择，无法完成同步")
        if reason == "folder_deleted":
            return ("folder_deleted", FOLDER_DELETED_MESSAGE)
    return None


TRACKER_SETTLEMENTS_KEY = "_pending_tracker_settlements"


def _tracker_on_finished(
    session: Any, job: Any, *, outcome: str, result: dict | None = None
) -> None:
    info = getattr(session, "info", None)
    if isinstance(info, dict):
        # Deferred until after_commit so a rollback cannot pollute the
        # in-memory tracker with phantom plan progress.
        info.setdefault(TRACKER_SETTLEMENTS_KEY, []).append((job, outcome, result))
        return
    try:
        from mail_core.mail.application.sync_plans import get_sync_plan_tracker

        get_sync_plan_tracker().on_task_finished(
            session, job, outcome=outcome, result=result
        )
    except Exception:
        log.exception(
            "sync plan tracker settlement failed for job %s", getattr(job, "id", None)
        )


def enqueue_job(
    session: Session,
    *,
    job_type: str,
    execution_origin: ExecutionOrigin | str,
    account_id: uuid.UUID | None = None,
    payload: dict | None = None,
    priority: int = 100,
    run_after: datetime | None = None,
    dedupe_key: str | None = None,
) -> CoordinatorTask:
    origin_value = normalize_execution_origin(execution_origin).value
    target_run_after = run_after or datetime.now(timezone.utc)
    req_payload = dict(payload or {})
    pool = get_coordinator_pool()

    # coalesce into an already-active pool task (pending/claimed) if present
    if dedupe_key:
        existing = pool.get_active_by_dedupe(dedupe_key)
        if existing is not None:
            _snapshot_active_task(session, existing)
            if existing.status == "claimed":
                existing.payload = merge_payload(
                    dict(existing.payload or {}), req_payload
                )
                existing.priority = min(int(existing.priority or 100), int(priority))
                existing.execution_origin = coalesce_execution_origin(
                    normalize_execution_origin(existing.execution_origin),
                    normalize_execution_origin(origin_value),
                ).value
                existing._requeue_after_complete = True
                existing.payload["_requeue_after_complete"] = True
                existing.payload["_requeue_run_after"] = target_run_after.isoformat()
                cand = target_run_after
                if (
                    existing._requeue_run_after is None
                    or cand > existing._requeue_run_after
                ):
                    existing._requeue_run_after = cand
            else:
                _merge_into_pending_job(
                    existing,
                    payload=req_payload,
                    priority=priority,
                    run_after=target_run_after,
                    execution_origin=origin_value,
                )
            return existing

    task = CoordinatorTask(
        id=uuid.uuid4(),
        job_type=job_type,
        account_id=account_id,
        payload=req_payload,
        execution_origin=origin_value,
        priority=int(priority),
        dedupe_key=dedupe_key,
        run_after=target_run_after,
        status="pending",
    )

    info = getattr(session, "info", None)
    if isinstance(info, dict):
        staged = info.setdefault(PENDING_TASKS_KEY, [])
        if dedupe_key:
            for pending in staged:
                if pending.dedupe_key == dedupe_key:
                    _merge_into_pending_job(
                        pending,
                        payload=req_payload,
                        priority=priority,
                        run_after=target_run_after,
                        execution_origin=origin_value,
                    )
                    return pending
        staged.append(task)
        return task
    return pool.submit(task)


def claim_jobs(
    session: Session,
    *,
    worker_id: str,
    limit: int = 1,
    job_types: Sequence[str] | None = None,
    account_id: uuid.UUID | None = None,
    now: datetime | None = None,
    exclude_background: bool = False,
    exclude_busy_lease_accounts: bool = False,
) -> list[CoordinatorTask]:
    flush_pending_tasks(session)
    pool = get_coordinator_pool()
    claimed = pool.claim(
        worker_id=worker_id,
        limit=max(1, int(limit)) * 4 if exclude_busy_lease_accounts else limit,
        job_types=list(job_types) if job_types else None,
        account_id=account_id,
        now=now,
        exclude_background=exclude_background,
    )
    if not exclude_busy_lease_accounts:
        return claimed
    kept: list[CoordinatorTask] = []
    used_accounts: set[uuid.UUID] = set()
    for task in claimed:
        if task.job_type in LEASE_JOB_TYPES and task.account_id is not None:
            if task.account_id in used_accounts:
                task.status = "pending"
                task.locked_by = None
                task.locked_at = None
                continue
            used_accounts.add(task.account_id)
        kept.append(task)
        if len(kept) >= limit:
            break
    return kept


def complete_job(
    session: Session,
    job: Any,
    *,
    worker_id: str | None = None,
    result: dict | None = None,
) -> None:
    _assert_job_owner(job, worker_id)
    job._last_result = result
    raw_payload = dict(getattr(job, "payload", None) or {})
    requeue_after = bool(getattr(job, "_requeue_after_complete", False)) or bool(
        raw_payload.pop("_requeue_after_complete", False)
    )
    requeue_run_after = getattr(job, "_requeue_run_after", None)
    raw_requeue_run_after = raw_payload.pop("_requeue_run_after", None)
    if requeue_run_after is None and raw_requeue_run_after is not None:
        try:
            requeue_run_after = (
                datetime.fromisoformat(str(raw_requeue_run_after))
                if isinstance(raw_requeue_run_after, str)
                else raw_requeue_run_after
            )
        except (ValueError, TypeError):
            requeue_run_after = None
    job._requeue_after_complete = False
    job._requeue_run_after = None
    job.payload = {k: v for k, v in raw_payload.items() if not k.startswith("_")}
    job.status = "done"
    job.locked_by = None
    job.locked_at = None
    _advance_delta_watermark_on_settle(session, job, settled=True, result=result)
    failure = _terminal_failure_for_result(result)
    if failure is not None:
        _tracker_on_finished(
            session,
            job,
            outcome="failed",
            result={
                "error_code": failure[0],
                "safe_error": failure[1],
                **(result or {}),
            },
        )
    else:
        outcome = _execution_outcome_for_result(result)
        tracker_outcome = (
            "failed" if outcome == SyncExecutionOutcome.FAILED.value else "ok"
        )
        _tracker_on_finished(session, job, outcome=tracker_outcome, result=result)
    if requeue_after:
        follow = CoordinatorTask(
            id=uuid.uuid4(),
            job_type=job.job_type,
            account_id=job.account_id,
            payload=dict(job.payload or {}),
            execution_origin=job.execution_origin,
            priority=int(job.priority or 100),
            dedupe_key=getattr(job, "dedupe_key", None),
            run_after=requeue_run_after or datetime.now(timezone.utc),
        )
        # Real sessions stage the follow-up until after_commit (rollback
        # discards it, t0243 review code f0001); non-Session test doubles
        # have no commit hooks, so submit immediately for them.
        info = getattr(session, "info", None)
        if isinstance(session, Session) and isinstance(info, dict):
            info.setdefault(PENDING_TASKS_KEY, []).append(follow)
        else:
            get_coordinator_pool().submit(follow)


def reschedule_job(
    session: Session,
    job: Any,
    *,
    worker_id: str | None = None,
    delay_seconds: float = 5.0,
    now: datetime | None = None,
    count_failure: bool = False,
    error: Any = None,
) -> None:
    if count_failure:
        fail_job(
            session, job, error or "retriable failure", worker_id=worker_id, now=now
        )
        return
    _assert_job_owner(job, worker_id)
    now = now or datetime.now(timezone.utc)
    job.status = "pending"
    job.run_after = now + timedelta(seconds=max(0.5, float(delay_seconds)))
    job.locked_by = None
    job.locked_at = None
    _strip_fencing_token(job)
    get_coordinator_pool().requeue(job)
    _tracker_on_finished(session, job, outcome="deferred")


def heartbeat_job_claim(
    session: Session,
    *,
    job_id: uuid.UUID,
    worker_id: str,
    locked_at: datetime,
    now: datetime | None = None,
) -> datetime | None:
    heartbeat_at = now or datetime.now(timezone.utc)
    task = get_coordinator_pool().get(job_id)
    if (
        task is None
        or task.status != "claimed"
        or task.locked_by != worker_id
        or task.locked_at != locked_at
    ):
        return None
    task.locked_at = heartbeat_at
    return heartbeat_at


def _retry_after_delay(error: Any, default_delay: float) -> float:
    if isinstance(error, StructuredFailure):
        raw_retry: Any = error.retry_after_s
    elif isinstance(error, BaseException):
        raw_retry = StructuredFailure.from_exception(error).retry_after_s
    else:
        raw_retry = getattr(error, "retry_after_seconds", None)
    if raw_retry is None:
        return default_delay
    try:
        val = float(raw_retry)
        return max(default_delay, val) if val > 0 else default_delay
    except (ValueError, TypeError):
        return default_delay


def _project_job_error(error: Any) -> str | None:
    from mail_core.security.redact import safe_error

    if isinstance(error, StructuredFailure):
        return error.format() or None
    if isinstance(error, BaseException):
        return StructuredFailure.from_exception(error).format() or None
    return safe_error(error) or None


def fail_job(
    session: Session,
    job: Any,
    error: Any,
    *,
    worker_id: str | None = None,
    max_attempts: int | None = None,
    now: datetime | None = None,
) -> None:
    _assert_job_owner(job, worker_id)
    now = now or datetime.now(timezone.utc)
    cap = max_attempts if max_attempts is not None else _max_attempts()
    job.last_error = _project_job_error(error)
    failure_attempts = int(getattr(job, "failure_attempts", 0) or 0) + 1
    job.failure_attempts = failure_attempts
    if failure_attempts < cap:
        delay = _retry_after_delay(error, float(backoff_seconds(failure_attempts)))
        job.status = "pending"
        job.run_after = now + timedelta(seconds=delay)
        job.locked_by = None
        job.locked_at = None
        if isinstance(getattr(job, "payload", None), dict):
            stamped = dict(job.payload or {})
            stamped["_backoff_until"] = job.run_after.isoformat()
            stamped.pop("_fencing_token", None)
            job.payload = stamped
        get_coordinator_pool().requeue(job)
        _tracker_on_finished(session, job, outcome="deferred")
        return
    job.status = "failed"
    job.locked_by = None
    job.locked_at = None
    _advance_delta_watermark_on_settle(session, job, settled=True, result=None, now=now)
    _tracker_on_finished(
        session, job, outcome="failed", result={"error": job.last_error or "job_failed"}
    )


def reclaim_stale_claims(
    session: Session,
    *,
    older_than: timedelta = timedelta(minutes=5),
    now: datetime | None = None,
    limit: int = DEFAULT_RECLAIM_LIMIT,
    max_attempts: int | None = None,
) -> int:
    now = now or datetime.now(timezone.utc)
    cap = max_attempts if max_attempts is not None else _max_attempts()
    pool = get_coordinator_pool()
    reclaimed = 0
    with pool._lock:
        snapshot = list(pool._tasks.values())
    cutoff = now - older_than
    for task in snapshot:
        if reclaimed >= limit:
            break
        if (
            task.status != "claimed"
            or task.locked_at is None
            or task.locked_at >= cutoff
        ):
            continue
        task.failure_attempts = int(task.failure_attempts or 0) + 1
        task.locked_by = None
        task.locked_at = None
        suffix = "|reclaimed_stale_claim"
        if suffix not in (task.last_error or ""):
            task.last_error = ((task.last_error or "") + suffix)[:2000]
        if task.failure_attempts < cap:
            _strip_fencing_token(task)
            task.status = "pending"
            pool.requeue(task)
        else:
            task.status = "failed"
            _advance_delta_watermark_on_settle(
                session, task, settled=True, result=None, now=now
            )
            _strip_fencing_token(task)
            _tracker_on_finished(
                session, task, outcome="failed", result={"error": task.last_error}
            )
        reclaimed += 1
    return reclaimed


def prune_completed_jobs(
    session: Session,
    *,
    older_than: timedelta = timedelta(hours=24),
    now: datetime | None = None,
    limit: int = 5000,
) -> int:
    return get_coordinator_pool().prune_terminal(older_than=older_than, now=now)


def active_dedupe_job_predicates(dedupe_key: Any) -> tuple:
    """Legacy DB-predicate helper; coordinator dedupe is in-memory now."""
    return ()


def terminal_job_status_predicate() -> tuple:
    return ()


def active_job_status_predicate() -> tuple:
    return ()
