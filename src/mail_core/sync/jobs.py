"""Worker job claim via SELECT … FOR UPDATE SKIP LOCKED (architecture §7.4–7.5)."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence

from sqlalchemy import delete, exists, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from mail_core.mail.domain.enums import (
    ExecutionOrigin,
    JobStatus,
    JobType,
    normalize_execution_origin,
)
from mail_core.mail.domain.failures import StructuredFailure
from mail_core.mail.storage.models import (
    SyncExecution,
    SyncPlan,
    SyncTarget,
    WorkerJob,
)
from mail_core.sync.context import coalesce_execution_origin
from mail_core.sync.retention import (
    COMPLETED_JOB_RETENTION,
    COMPLETED_JOB_PRUNE_BATCH,
    refresh_table_stats_if_bulk,
)


def _advance_delta_watermark_on_settle(
    session: Session,
    job: WorkerJob,
    *,
    settled: bool,
    result: dict | None = None,
    now: datetime | None = None,
) -> None:
    """t094: advance the authoritative delta watermark in the settling transaction.

    Called from ``complete_job`` (with the job result) and ``fail_job`` (terminal
    failure) so the watermark and terminal job state commit atomically. Only a
    genuine delta execution-chain settlement advances it; deferrals, handoffs
    and superseded runs are filtered by ``is_delta_settled_result``. Monotonic
    advancement stops a superseded execution that commits late from moving the
    watermark backwards.
    """
    if getattr(job, "job_type", None) != JobType.SYNC_FOLDER_DELTA.value:
        return
    if getattr(job, "account_id", None) is None:
        return
    payload = getattr(job, "payload", None) or {}
    if not isinstance(payload, dict):
        return
    folder_raw = payload.get("folder_id")
    if not folder_raw:
        return
    if settled:
        if result is not None:
            from mail_core.sync.checkpoints import is_delta_settled_result

            if not is_delta_settled_result(result):
                return
    else:
        return
    try:
        folder_id = uuid.UUID(str(folder_raw))
    except (ValueError, AttributeError, TypeError):
        return
    from mail_core.sync.checkpoints import advance_delta_settlement_watermark

    # t094: capture the execution's fencing token from the delta result or
    # persisted job payload; the monotonic token comparison in the watermark
    # helper rejects a superseded execution that settles late.
    raw_token = None
    if isinstance(result, dict) and result.get("fencing_token") is not None:
        raw_token = result["fencing_token"]
    elif payload.get("_fencing_token") is not None:
        raw_token = payload["_fencing_token"]
    fencing_token = None
    if raw_token is not None and not isinstance(raw_token, bool):
        try:
            fencing_token = int(raw_token)
        except (ValueError, TypeError):
            fencing_token = None
    from mail_core.sync.checkpoints import is_delta_data_settled_result

    data_settled = bool(settled and result is not None and is_delta_data_settled_result(result))
    advance_delta_settlement_watermark(
        session,
        account_id=job.account_id,
        folder_id=folder_id,
        settled_at=now,
        fencing_token=fencing_token,
        data_settled=data_settled,
    )


def _strip_fencing_token(job: WorkerJob) -> None:
    """Clear any per-attempt fencing token when returning a job to PENDING."""
    payload = getattr(job, "payload", None)
    if isinstance(payload, dict) and "_fencing_token" in payload:
        cleaned = dict(payload)
        cleaned.pop("_fencing_token", None)
        job.payload = cleaned

DEFAULT_MAX_ATTEMPTS = 8
DEFAULT_RECLAIM_LIMIT = 100
FOLDER_DELETED_MESSAGE = "文件夹已删除，无法完成同步"


def terminal_job_status_predicate():
    """Literal status predicate matching partial index ix_worker_jobs_terminal_cleanup."""
    return text("worker_jobs.status IN ('done', 'failed')")


def active_job_status_predicate():
    """Literal status predicate matching partial index ix_worker_jobs_dedupe_active."""
    return text("worker_jobs.status IN ('pending', 'claimed')")


def active_dedupe_job_predicates(dedupe_key: Any):
    """Predicates matching partial index ix_worker_jobs_dedupe_active under generic plans."""
    return (
        WorkerJob.dedupe_key.is_not(None),
        WorkerJob.dedupe_key == dedupe_key,
        active_job_status_predicate(),
    )

LEASE_JOB_TYPES: frozenset[str] = frozenset({
    JobType.SYNC_ACCOUNT_FOLDERS.value,
    JobType.SYNC_FOLDER_METADATA.value,
    JobType.SYNC_FOLDER_DELTA.value,
    JobType.RECONCILE_FOLDER.value,
    JobType.REMOTE_OPERATION_PUSH.value,
})


class JobOwnershipError(RuntimeError):
    """complete_job/fail_job called without owning the CLAIMED row."""


def _assert_job_owner(job: WorkerJob, worker_id: str | None) -> None:
    if worker_id is None:
        return
    if job.status != JobStatus.CLAIMED.value:
        raise JobOwnershipError(
            f"job {job.id} status={job.status!r} expected CLAIMED"
        )
    if job.locked_by != worker_id:
        raise JobOwnershipError(
            f"job {job.id} locked_by={job.locked_by!r} != worker_id={worker_id!r}"
        )


def _max_attempts() -> int:
    return int(os.environ.get("MAIL_CORE_JOB_MAX_ATTEMPTS") or str(DEFAULT_MAX_ATTEMPTS))


def backoff_seconds(attempts: int) -> int:
    """Exponential backoff after a failed attempt (attempts is post-increment)."""
    # attempts=1 → 1s, 2 → 2s, 3 → 4s … capped at 1h
    exp = max(0, int(attempts) - 1)
    return min(3600, 2**exp)


def _merge_coalesced_payload(
    base_payload: dict[str, Any],
    incoming_payload: dict[str, Any],
    *,
    existing_origin: ExecutionOrigin,
    incoming_origin: ExecutionOrigin,
    merged_origin: ExecutionOrigin,
) -> dict[str, Any]:
    """Merge non-internal keys on dedupe coalescing.

    ``target_ids`` is a union: a deduplicated execution job legitimately serves
    every plan target that coalesced onto it, and each target settles
    independently. ``plan_id`` keeps its first value (it is diagnostic only;
    the typed execution origin is authoritative for traffic classification).
    """
    stale_internal = {
        "_queue_next",
        "_followup_needed",
        "_followup_run_after",
        "_requeue_after_complete",
        "_requeue_run_after",
    }
    merged = {k: v for k, v in base_payload.items() if k not in stale_internal}
    for key, value in incoming_payload.items():
        if key.startswith("_"):
            continue
        if key == "target_ids":
            if not isinstance(value, list):
                continue
            existing = merged.get("target_ids")
            merged_ids = list(existing) if isinstance(existing, list) else []
            for target_id in value:
                if target_id not in merged_ids:
                    merged_ids.append(target_id)
            merged["target_ids"] = merged_ids
            continue
        if key == "plan_id" and "plan_id" in merged:
            continue
        merged[key] = value
    return merged


def _backoff_floor(job: WorkerJob, payload: dict) -> datetime | None:
    """Earliest time a backoff job may run again, if it is in backoff (A347).

    ``fail_job`` stamps ``_backoff_until`` into the payload when it
    requeues with backoff. Rows requeued before the stamp existed are
    recognised by ``failure_attempts > 0`` with a future ``run_after``.
    """
    raw = payload.get("_backoff_until")
    if raw:
        try:
            return datetime.fromisoformat(str(raw))
        except (ValueError, TypeError):
            pass
    if int(getattr(job, "failure_attempts", 0) or 0) > 0:
        return job.run_after
    return None


def _merge_into_pending_job(
    job: WorkerJob,
    *,
    payload: dict,
    priority: int,
    run_after: datetime,
    execution_origin: ExecutionOrigin | str,
) -> None:
    existing_origin = normalize_execution_origin(job.execution_origin)
    incoming_origin = normalize_execution_origin(execution_origin)
    merged_origin = coalesce_execution_origin(existing_origin, incoming_origin)
    job.payload = _merge_coalesced_payload(
        dict(job.payload or {}),
        payload,
        existing_origin=existing_origin,
        incoming_origin=incoming_origin,
        merged_origin=merged_origin,
    )
    job.priority = min(job.priority, priority)
    job.execution_origin = merged_origin.value
    floor = _backoff_floor(job, job.payload)
    if floor is not None and run_after < floor:
        # A dedupe merge must not wake a job out of its backoff window:
        # payload/priority merge above still applies, timing does not.
        if job.run_after is None or job.run_after < floor:
            job.run_after = floor
        return
    if job.run_after is None or run_after < job.run_after:
        job.run_after = run_after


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
) -> WorkerJob:
    """Enqueue a job with mandatory typed ``execution_origin``."""
    origin_value = normalize_execution_origin(execution_origin).value
    now_utc = datetime.now(timezone.utc)
    target_run_after = run_after or now_utc
    req_payload = payload or {}

    attempts = 0
    while attempts < 10:
        attempts += 1
        if dedupe_key:
            stmt = (
                select(WorkerJob)
                .where(*active_dedupe_job_predicates(dedupe_key))
                .with_for_update()
                .limit(1)
            )
            existing = session.scalar(stmt)
            if existing is not None:
                session.refresh(existing)
                if existing.status == JobStatus.PENDING.value:
                    _merge_into_pending_job(
                        existing,
                        payload=req_payload,
                        priority=priority,
                        run_after=target_run_after,
                        execution_origin=origin_value,
                    )
                    session.flush()
                    return existing
                elif existing.status == JobStatus.CLAIMED.value:
                    # A target admitted while its deduplicated job is already
                    # claimed joins the job's payload. Settlement re-evaluates
                    # its data criterion and the planner schedules another pass
                    # when the running execution did not cover it.
                    existing_origin = normalize_execution_origin(existing.execution_origin)
                    incoming_origin = normalize_execution_origin(origin_value)
                    merged_origin = coalesce_execution_origin(existing_origin, incoming_origin)
                    existing.payload = _merge_coalesced_payload(
                        dict(existing.payload or {}),
                        req_payload,
                        existing_origin=existing_origin,
                        incoming_origin=incoming_origin,
                        merged_origin=merged_origin,
                    )
                    existing.execution_origin = merged_origin.value
                    existing.priority = min(existing.priority, priority)
                    if not existing.payload.get("target_ids"):
                        # Non-plan deduplicated wakeup: the claimed run may not
                        # cover this enqueue, so completion must leave one
                        # executable successor (plan targets use the planner).
                        # Keep the later requested delay so a lease-busy
                        # followup is not woken early by the successor.
                        marked = dict(existing.payload)
                        marked["_requeue_after_complete"] = True
                        prior = marked.get("_requeue_run_after")
                        candidate = target_run_after
                        if isinstance(prior, str):
                            try:
                                prior_dt = datetime.fromisoformat(prior)
                                candidate = max(prior_dt, candidate)
                            except (ValueError, TypeError):
                                pass
                        marked["_requeue_run_after"] = candidate.isoformat()
                        existing.payload = marked
                    session.flush()
                    return existing

        job = WorkerJob(
            job_type=job_type,
            account_id=account_id,
            execution_origin=origin_value,
            payload=dict(req_payload),
            priority=priority,
            run_after=target_run_after,
            status=JobStatus.PENDING.value,
            dedupe_key=dedupe_key,
        )
        if dedupe_key:
            try:
                with session.begin_nested():
                    session.add(job)
                    session.flush()
                return job
            except IntegrityError as exc:
                err_text = str(exc).lower()
                if "dedupe_key" in err_text or "unique" in err_text:
                    continue
                raise
        else:
            session.add(job)
            session.flush()
            return job

    raise RuntimeError(f"failed to enqueue job with dedupe_key {dedupe_key!r} after retries")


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
) -> list[WorkerJob]:
    """Claim up to `limit` pending jobs. Must be called inside a short transaction."""
    from sqlalchemy import func, or_

    now = now or datetime.now(timezone.utc)
    stmt = (
        select(WorkerJob)
        .where(WorkerJob.status == JobStatus.PENDING.value)
        .where(WorkerJob.run_after <= now)
    )
    if job_types:
        stmt = stmt.where(WorkerJob.job_type.in_(list(job_types)))
    if account_id is not None:
        stmt = stmt.where(WorkerJob.account_id == account_id)

    if exclude_background:
        bind = session.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            has_mid = WorkerJob.payload.has_key("message_id")
        else:
            has_mid = func.json_extract(WorkerJob.payload, "$.message_id").is_not(None)
        stmt = stmt.where(
            or_(
                WorkerJob.job_type != JobType.ARCHIVE_MIME_BATCH.value,
                has_mid,
            )
        )

    if exclude_busy_lease_accounts:
        active_lease_accounts = (
            select(WorkerJob.account_id)
            .where(WorkerJob.status == JobStatus.CLAIMED.value)
            .where(WorkerJob.job_type.in_(list(LEASE_JOB_TYPES)))
            .where(WorkerJob.account_id.is_not(None))
        )
        stmt = stmt.where(
            or_(
                WorkerJob.job_type.not_in(list(LEASE_JOB_TYPES)),
                WorkerJob.account_id.is_(None),
                WorkerJob.account_id.not_in(active_lease_accounts),
            )
        )

    stmt = (
        stmt.order_by(WorkerJob.priority.asc(), WorkerJob.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(limit)
    )
    rows = list(session.scalars(stmt).all())
    claimed_rows: list[WorkerJob] = []
    seen_lease_accounts: set[uuid.UUID] = set()

    for job in rows:
        if exclude_busy_lease_accounts and job.job_type in LEASE_JOB_TYPES and job.account_id is not None:
            if job.account_id in seen_lease_accounts:
                continue
            seen_lease_accounts.add(job.account_id)
        job.status = JobStatus.CLAIMED.value
        job.locked_by = worker_id
        job.locked_at = now
        job.attempts = int(job.attempts) + 1
        claimed_rows.append(job)

    session.flush()
    if claimed_rows:
        # Target executions observing these jobs become running.
        from mail_core.sync.execution import bind_executions_for_job

        for job in claimed_rows:
            bind_executions_for_job(session, job)
    return claimed_rows


def _parse_run_after(raw: object) -> datetime:
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw)
        except (ValueError, TypeError):
            pass
    return datetime.now(timezone.utc)


def _execution_outcome_for_result(result: dict | None) -> str:
    """Classify a successful handler completion into an execution outcome."""
    from mail_core.mail.domain.enums import SyncExecutionOutcome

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
        if result.get("reason") in ("baseline_pending", "full_scan_incomplete", "baseline_required"):
            return SyncExecutionOutcome.CONTINUED.value
        return SyncExecutionOutcome.SUPERSEDED.value
    if status == "ok":
        if result.get("followup_scheduled"):
            return SyncExecutionOutcome.CONTINUED.value
        if "exhausted" in result and not result.get("exhausted"):
            return SyncExecutionOutcome.CONTINUED.value
        return SyncExecutionOutcome.CONTINUED.value
    return SyncExecutionOutcome.SUPERSEDED.value


def _terminal_failure_for_result(result: dict | None) -> tuple[str, str] | None:
    """Terminal account/folder conditions that cannot progress by retrying."""
    if isinstance(result, dict) and result.get("status") == "sync_disabled":
        return "sync_disabled", "账户同步已停用，无法完成同步"
    if isinstance(result, dict) and result.get("status") == "skipped":
        reason = result.get("reason")
        if reason == "derived_view":
            return "derived_view", "文件夹是只读派生视图，无法完成同步"
        if reason == "folder_not_selectable":
            return "folder_not_selectable", "文件夹不可选择，无法完成同步"
        if reason == "folder_deleted":
            return "folder_deleted", FOLDER_DELETED_MESSAGE
    return None


def complete_job(
    session: Session,
    job: WorkerJob,
    *,
    worker_id: str | None = None,
    result: dict | None = None,
) -> None:
    """Mark the execution done, then settle its targets and plan.

    A successful handler run never satisfies a target on its own: the
    watermark/baseline/generation criterion decides, and a target whose data
    goal is still open returns to the planner for another execution.
    """
    from mail_core.mail.domain.enums import SyncExecutionOutcome

    _assert_job_owner(job, worker_id)

    locked_job = session.scalar(
        select(WorkerJob).where(WorkerJob.id == job.id).with_for_update()
    )
    if locked_job is None:
        return
    session.refresh(locked_job)
    _assert_job_owner(locked_job, worker_id)

    raw_payload = dict(locked_job.payload or {})
    requeue_after_complete = bool(raw_payload.pop("_requeue_after_complete", False))
    raw_requeue_run_after = raw_payload.pop("_requeue_run_after", None)
    payload = {k: v for k, v in raw_payload.items() if not k.startswith("_")}
    locked_job.status = JobStatus.DONE.value
    locked_job.locked_by = None
    locked_job.locked_at = None
    locked_job.payload = payload
    session.flush()
    if requeue_after_complete:
        session.add(
            WorkerJob(
                job_type=locked_job.job_type,
                account_id=locked_job.account_id,
                execution_origin=locked_job.execution_origin,
                payload=dict(payload),
                priority=locked_job.priority,
                run_after=_parse_run_after(raw_requeue_run_after),
                status=JobStatus.PENDING.value,
                dedupe_key=locked_job.dedupe_key,
            )
        )
        session.flush()

    # The delta watermark and the job's terminal state commit in the same
    # transaction; target settlement below reads the advanced watermark.
    _advance_delta_watermark_on_settle(session, locked_job, settled=True, result=result)

    from mail_core.sync.execution import settle_job_executions

    failure = _terminal_failure_for_result(result)
    if failure is not None:
        settle_job_executions(
            session,
            locked_job,
            outcome=SyncExecutionOutcome.FAILED.value,
            error_code=failure[0],
            safe_error=failure[1],
        )
        return
    settle_job_executions(
        session,
        locked_job,
        outcome=_execution_outcome_for_result(result),
    )


def reschedule_job(
    session: Session,
    job: WorkerJob,
    *,
    worker_id: str | None = None,
    delay_seconds: float = 5.0,
    now: datetime | None = None,
    count_failure: bool = False,
    error: StructuredFailure | BaseException | str | None = None,
) -> None:
    """Requeue a job on the same row (framework-owned retry).

    * ``count_failure=False`` (default): a control deferral (capacity) that
      must not count as a failure — ``failure_attempts``/``last_error`` stay
      untouched and the delay is the caller-supplied one.
    * ``count_failure=True``: a retriable execution failure — the same job id
      is kept, ``failure_attempts`` is incremented, ``last_error`` is set, an
      exponential-backoff window is stamped, and the terminal failure cap is
      honoured via ``fail_job``.

    A control deferral closes the current execution attempt as ``deferred``
    while the target stays open; the planner admits the next attempt.
    """

    _assert_job_owner(job, worker_id)
    now = now or datetime.now(timezone.utc)

    if count_failure:
        # Delegate to the framework's single retry implementation: it owns
        # failure counting, exponential backoff, the retry_after hint, the
        # terminal cap and binding settlement.  No duplicate logic here.
        fail_job(session, job, error or "retriable failure", worker_id=worker_id, now=now)
        return

    delay = max(0.5, float(delay_seconds))
    job.status = JobStatus.PENDING.value
    job.run_after = now + timedelta(seconds=delay)
    job.locked_by = None
    job.locked_at = None
    _strip_fencing_token(job)
    session.flush()
    from mail_core.mail.domain.enums import SyncExecutionOutcome
    from mail_core.sync.execution import settle_job_executions

    settle_job_executions(session, job, outcome=SyncExecutionOutcome.DEFERRED.value)


def heartbeat_job_claim(
    session: Session,
    *,
    job_id: uuid.UUID,
    worker_id: str,
    locked_at: datetime,
    now: datetime | None = None,
) -> datetime | None:
    """Refresh locked_at only while the original claim still belongs to this worker."""
    heartbeat_at = now or datetime.now(timezone.utc)
    result = session.execute(
        update(WorkerJob)
        .where(WorkerJob.id == job_id)
        .where(WorkerJob.status == JobStatus.CLAIMED.value)
        .where(WorkerJob.locked_by == worker_id)
        .where(WorkerJob.locked_at == locked_at)
        .values(locked_at=heartbeat_at)
    )
    return heartbeat_at if result.rowcount == 1 else None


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
        retry_after = float(raw_retry)
        return max(default_delay, retry_after) if retry_after > 0 else default_delay
    except (ValueError, TypeError):
        return default_delay


def _project_job_error(error: StructuredFailure | BaseException | str | None) -> str | None:
    from mail_core.security.redact import safe_error

    if isinstance(error, StructuredFailure):
        return error.format() or None
    if isinstance(error, BaseException):
        return StructuredFailure.from_exception(error).format() or None
    return safe_error(error) or None


def fail_job(
    session: Session,
    job: WorkerJob,
    error: StructuredFailure | BaseException | str | None,
    *,
    worker_id: str | None = None,
    max_attempts: int | None = None,
    now: datetime | None = None,
) -> None:
    """Count a failed execution and requeue with backoff until the failure cap."""
    _assert_job_owner(job, worker_id)
    now = now or datetime.now(timezone.utc)
    cap = max_attempts if max_attempts is not None else _max_attempts()

    job.last_error = _project_job_error(error)
    if hasattr(job, "failure_attempts"):
        failure_attempts = int(job.failure_attempts) + 1
    else:  # Compatibility for minimal job test doubles without the mapped field.
        failure_attempts = int(job.attempts)
    job.failure_attempts = failure_attempts
    if failure_attempts < cap:
        delay = _retry_after_delay(error, backoff_seconds(failure_attempts))
        job.status = JobStatus.PENDING.value
        job.run_after = now + timedelta(seconds=delay)
        job.locked_by = None
        job.locked_at = None
        # Stamp the backoff window so a dedupe merge in enqueue_job
        # cannot pull run_after earlier and defeat the backoff (A347).
        if isinstance(getattr(job, "payload", None), dict):
            stamped = dict(job.payload or {})
            stamped["_backoff_until"] = job.run_after.isoformat()
            stamped.pop("_fencing_token", None)
            job.payload = stamped
        session.flush()
        # Retriable failure: the attempt is deferred; the target stays open
        # and the planner admits the next execution.
        from mail_core.mail.domain.enums import SyncExecutionOutcome
        from mail_core.sync.execution import settle_job_executions

        settle_job_executions(session, job, outcome=SyncExecutionOutcome.DEFERRED.value)
        return
    else:
        job.status = JobStatus.FAILED.value
        job.locked_by = None
        job.locked_at = None
        # t094: terminal failure is a delta execution-chain settlement (retry
        # exhausted); advance the watermark in this same commit so a failed
        # folder is still due on the next interval rather than stuck or spun.
        _advance_delta_watermark_on_settle(session, job, settled=True, result=None, now=now)
    session.flush()
    # Terminal failure: bound targets fail with a stable code + sanitized text.
    from mail_core.mail.domain.enums import SyncExecutionOutcome
    from mail_core.sync.execution import settle_job_executions

    settle_job_executions(
        session,
        job,
        outcome=SyncExecutionOutcome.FAILED.value,
        error_code="job_failed",
        safe_error=job.last_error,
    )


def reclaim_stale_claims(
    session: Session,
    *,
    older_than: timedelta = timedelta(minutes=5),
    now: datetime | None = None,
    limit: int = DEFAULT_RECLAIM_LIMIT,
    max_attempts: int | None = None,
) -> int:
    """Requeue claims whose ``locked_at`` heartbeat is older than ``older_than``.

    Every reclaim counts as a failure (``failure_attempts``): a job whose
    worker keeps dying mid-claim is a crash loop, not a fresh job each
    time. Once the count reaches the cap the job follows ``fail_job``'s
    terminal path (FAILED + bindings settled as failed) instead of being
    reclaimed forever (A148).
    """
    now = now or datetime.now(timezone.utc)
    cutoff = now - older_than
    cap = max_attempts if max_attempts is not None else _max_attempts()
    stmt = (
        select(WorkerJob)
        .where(WorkerJob.status == JobStatus.CLAIMED.value)
        .where(WorkerJob.locked_at.is_not(None))
        .where(WorkerJob.locked_at < cutoff)
        .order_by(WorkerJob.locked_at.asc())
        .with_for_update(skip_locked=True)
        .limit(max(1, int(limit)))
    )
    rows = list(session.scalars(stmt).all())
    requeued: list[WorkerJob] = []
    terminal: list[WorkerJob] = []
    for job in rows:
        if hasattr(job, "failure_attempts"):
            failure_attempts = int(job.failure_attempts or 0) + 1
        else:  # Compatibility for minimal job test doubles (see fail_job).
            failure_attempts = int(job.attempts) + 1
        job.failure_attempts = failure_attempts
        job.locked_by = None
        job.locked_at = None
        suffix = "|reclaimed_stale_claim"
        prev = job.last_error or ""
        if suffix not in prev:
            job.last_error = (prev + suffix)[:2000]
        if failure_attempts < cap:
            job.status = JobStatus.PENDING.value
            _strip_fencing_token(job)
            requeued.append(job)
        else:
            job.status = JobStatus.FAILED.value
            terminal.append(job)
    session.flush()
    if rows:
        from mail_core.mail.domain.enums import SyncExecutionOutcome
        from mail_core.sync.execution import settle_job_executions

        # Reclaim closes the interrupted attempt; the planner schedules a new
        # one. Terminal reclaims settle exactly like fail_job's cap path.
        for job in requeued:
            settle_job_executions(session, job, outcome=SyncExecutionOutcome.DEFERRED.value)
        for job in terminal:
            settle_job_executions(
                session,
                job,
                outcome=SyncExecutionOutcome.FAILED.value,
                error_code="job_failed",
                safe_error=job.last_error,
            )
            # t094: a crash-loop job hitting the attempt cap is a terminal
            # delta settlement too; advance the watermark in this same commit.
            _advance_delta_watermark_on_settle(
                session, job, settled=True, result=None, now=now
            )
    return len(rows)


def prune_completed_jobs(
    session: Session,
    *,
    older_than: timedelta = COMPLETED_JOB_RETENTION,
    now: datetime | None = None,
    limit: int = COMPLETED_JOB_PRUNE_BATCH,
) -> int:
    """Delete terminal jobs past the retention window (t094 AC-003/007).

    A terminal job whose sync-request target OR parent sync-request is still
    open is excluded via correlated ``NOT EXISTS``: a failed target in a
    multi-target request still needs its links/state protected while sibling
    targets remain open. Only jobs whose links belong exclusively to already-
    settled targets and settled parent requests are reclaimable.
    """
    if int(limit) <= 0:
        return 0
    effective_limit = min(int(limit), COMPLETED_JOB_PRUNE_BATCH)
    now = now or datetime.now(timezone.utc)
    cutoff = now - older_than
    open_target_link = exists(
        select(1)
        .select_from(SyncExecution)
        .join(SyncTarget, SyncTarget.id == SyncExecution.target_id)
        .where(SyncExecution.job_id == WorkerJob.id)
        .where(text("sync_targets.state IN ('queued', 'running')"))
    )
    open_plan_link = exists(
        select(1)
        .select_from(SyncExecution)
        .join(SyncTarget, SyncTarget.id == SyncExecution.target_id)
        .join(SyncPlan, SyncPlan.id == SyncTarget.plan_id)
        .where(SyncExecution.job_id == WorkerJob.id)
        .where(text("sync_plans.state IN ('queued', 'running')"))
    )
    ids = list(
        session.scalars(
            select(WorkerJob.id)
            .where(terminal_job_status_predicate())
            .where(WorkerJob.updated_at < cutoff)
            .where(~open_target_link)
            .where(~open_plan_link)
            .order_by(WorkerJob.updated_at.asc())
            .limit(effective_limit)
        ).all()
    )
    if not ids:
        return 0
    session.execute(delete(WorkerJob).where(WorkerJob.id.in_(ids)))
    session.flush()
    if refresh_table_stats_if_bulk(len(ids), "worker_jobs"):
        session.execute(text("ANALYZE worker_jobs"))
    return len(ids)
