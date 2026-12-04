"""Worker job queue claim, deduplication, backoff, and target settlement."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence

from sqlalchemy import delete, exists, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from mail_core.mail.domain.enums import (
    ExecutionOrigin,
    JobStatus,
    JobType,
    SyncExecutionOutcome,
    normalize_execution_origin,
)
from mail_core.mail.domain.failures import StructuredFailure
from mail_core.mail.storage.models import SyncPlan, SyncTarget, WorkerJob
from mail_core.sync.context import coalesce_execution_origin
from mail_core.sync.retention import (
    COMPLETED_JOB_PRUNE_BATCH,
    COMPLETED_JOB_RETENTION,
    refresh_table_stats_if_bulk,
)

DEFAULT_MAX_ATTEMPTS = 8
DEFAULT_RECLAIM_LIMIT = 100
FOLDER_DELETED_MESSAGE = "文件夹已删除，无法完成同步"

LEASE_JOB_TYPES: frozenset[str] = frozenset({
    JobType.SYNC_ACCOUNT_FOLDERS.value,
    JobType.SYNC_FOLDER_METADATA.value,
    JobType.SYNC_FOLDER_DELTA.value,
    JobType.RECONCILE_FOLDER.value,
    JobType.REMOTE_OPERATION_PUSH.value,
})


class JobOwnershipError(RuntimeError):
    pass


def terminal_job_status_predicate():
    return text("worker_jobs.status IN ('done', 'failed')")


def active_job_status_predicate():
    return text("worker_jobs.status IN ('pending', 'claimed')")


def active_dedupe_job_predicates(dedupe_key: Any):
    return (
        WorkerJob.dedupe_key.is_not(None),
        WorkerJob.dedupe_key == dedupe_key,
        active_job_status_predicate(),
    )


def _assert_job_owner(job: WorkerJob, worker_id: str | None) -> None:
    if worker_id is None:
        return
    if job.status != JobStatus.CLAIMED.value:
        raise JobOwnershipError(f"job {job.id} status={job.status!r} expected CLAIMED")
    if job.locked_by != worker_id:
        raise JobOwnershipError(f"job {job.id} locked_by={job.locked_by!r} != worker_id={worker_id!r}")


def _max_attempts() -> int:
    return int(os.environ.get("MAIL_CORE_JOB_MAX_ATTEMPTS") or str(DEFAULT_MAX_ATTEMPTS))


def backoff_seconds(attempts: int) -> int:
    return min(3600, 2 ** max(0, int(attempts) - 1))


def _strip_fencing_token(job: WorkerJob) -> None:
    payload = getattr(job, "payload", None)
    if isinstance(payload, dict) and "_fencing_token" in payload:
        cleaned = dict(payload)
        cleaned.pop("_fencing_token", None)
        job.payload = cleaned


def _advance_delta_watermark_on_settle(
    session: Session,
    job: WorkerJob,
    *,
    settled: bool,
    result: dict | None = None,
    now: datetime | None = None,
) -> None:
    if not settled or getattr(job, "job_type", None) != JobType.SYNC_FOLDER_DELTA.value or getattr(job, "account_id", None) is None:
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
    from mail_core.sync.checkpoints import advance_delta_settlement_watermark, is_delta_data_settled_result

    raw_token = result.get("fencing_token") if isinstance(result, dict) and result.get("fencing_token") is not None else payload.get("_fencing_token")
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


def _merge_coalesced_payload(base_payload: dict[str, Any], incoming_payload: dict[str, Any]) -> dict[str, Any]:
    stale = {"_queue_next", "_followup_needed", "_followup_run_after", "_requeue_after_complete", "_requeue_run_after"}
    merged = {k: v for k, v in base_payload.items() if k not in stale}
    for key, value in incoming_payload.items():
        if key.startswith("_"):
            continue
        if key == "target_ids":
            if isinstance(value, list):
                existing = list(merged.get("target_ids")) if isinstance(merged.get("target_ids"), list) else []
                for tid in value:
                    if tid not in existing:
                        existing.append(tid)
                merged["target_ids"] = existing
        elif not (key == "plan_id" and "plan_id" in merged):
            merged[key] = value
    return merged


def _backoff_floor(job: WorkerJob, payload: dict) -> datetime | None:
    raw = payload.get("_backoff_until")
    if raw:
        try:
            return datetime.fromisoformat(str(raw))
        except (ValueError, TypeError):
            pass
    return job.run_after if int(getattr(job, "failure_attempts", 0) or 0) > 0 else None


def _merge_into_pending_job(
    existing: WorkerJob,
    *,
    payload: dict[str, Any] | None,
    priority: int,
    run_after: datetime,
    execution_origin: ExecutionOrigin | str,
) -> None:
    merged_origin = coalesce_execution_origin(
        normalize_execution_origin(existing.execution_origin),
        normalize_execution_origin(execution_origin),
    ).value
    existing.payload = _merge_coalesced_payload(dict(existing.payload or {}), payload or {})
    existing.priority = min(existing.priority, priority)
    existing.execution_origin = merged_origin
    floor = _backoff_floor(existing, existing.payload)
    if floor is not None and run_after < floor:
        if existing.run_after is None or existing.run_after < floor:
            existing.run_after = floor
    elif existing.run_after is None or run_after < existing.run_after:
        existing.run_after = run_after


def _wake_local_worker() -> None:
    import sys

    worker_mod = sys.modules.get("mail_core.worker.main")
    if worker_mod is not None and callable(getattr(worker_mod, "wake", None)):
        worker_mod.wake()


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
    origin_value = normalize_execution_origin(execution_origin).value
    target_run_after = run_after or datetime.now(timezone.utc)
    req_payload = payload or {}

    for _ in range(10):
        if dedupe_key:
            existing = session.scalar(
                select(WorkerJob).where(*active_dedupe_job_predicates(dedupe_key)).with_for_update().limit(1)
            )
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
                    _wake_local_worker()
                    return existing
                if existing.status == JobStatus.CLAIMED.value:
                    merged_origin = coalesce_execution_origin(
                        normalize_execution_origin(existing.execution_origin),
                        normalize_execution_origin(origin_value),
                    ).value
                    merged_payload = _merge_coalesced_payload(dict(existing.payload or {}), req_payload)
                    existing.execution_origin = merged_origin
                    existing.priority = min(existing.priority, priority)
                    if not merged_payload.get("target_ids"):
                        merged_payload["_requeue_after_complete"] = True
                        prior = merged_payload.get("_requeue_run_after")
                        cand = target_run_after
                        if isinstance(prior, str):
                            try:
                                cand = max(datetime.fromisoformat(prior), cand)
                            except (ValueError, TypeError):
                                pass
                        merged_payload["_requeue_run_after"] = cand.isoformat()
                    existing.payload = merged_payload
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
        if not dedupe_key:
            session.add(job)
            session.flush()
            _wake_local_worker()
            return job
        try:
            with session.begin_nested():
                session.add(job)
                session.flush()
            _wake_local_worker()
            return job
        except IntegrityError as exc:
            if "dedupe_key" in str(exc).lower() or "unique" in str(exc).lower():
                continue
            raise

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
    now = now or datetime.now(timezone.utc)
    stmt = select(WorkerJob).where(WorkerJob.status == JobStatus.PENDING.value, WorkerJob.run_after <= now)
    if job_types:
        stmt = stmt.where(WorkerJob.job_type.in_(list(job_types)))
    if account_id is not None:
        stmt = stmt.where(WorkerJob.account_id == account_id)
    if exclude_background:
        bind = session.get_bind()
        has_mid = WorkerJob.payload.has_key("message_id") if (bind is not None and bind.dialect.name == "postgresql") else func.json_extract(WorkerJob.payload, "$.message_id").is_not(None)
        stmt = stmt.where(or_(WorkerJob.job_type != JobType.ARCHIVE_MIME_BATCH.value, has_mid))
    if exclude_busy_lease_accounts:
        active_lease_accounts = (
            select(WorkerJob.account_id)
            .where(
                WorkerJob.status == JobStatus.CLAIMED.value,
                WorkerJob.job_type.in_(list(LEASE_JOB_TYPES)),
                WorkerJob.account_id.is_not(None),
            )
        )
        stmt = stmt.where(
            or_(
                WorkerJob.job_type.not_in(list(LEASE_JOB_TYPES)),
                WorkerJob.account_id.is_(None),
                WorkerJob.account_id.not_in(active_lease_accounts),
            )
        )

    rows = list(
        session.scalars(
            stmt.order_by(WorkerJob.priority.asc(), WorkerJob.created_at.asc()).with_for_update(skip_locked=True).limit(limit)
        ).all()
    )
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
        return SyncExecutionOutcome.CONTINUED.value
    return SyncExecutionOutcome.SUPERSEDED.value


def _terminal_failure_for_result(result: dict | None) -> tuple[str, str] | None:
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
    _assert_job_owner(job, worker_id)
    locked_job = session.scalar(select(WorkerJob).where(WorkerJob.id == job.id).with_for_update())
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

    _advance_delta_watermark_on_settle(session, locked_job, settled=True, result=result)
    from mail_core.sync.execution import settle_job_executions

    failure = _terminal_failure_for_result(result)
    if failure is not None:
        settle_job_executions(session, locked_job, outcome=SyncExecutionOutcome.FAILED.value, error_code=failure[0], safe_error=failure[1])
        return
    settle_job_executions(session, locked_job, outcome=_execution_outcome_for_result(result))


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
    _assert_job_owner(job, worker_id)
    now = now or datetime.now(timezone.utc)
    if count_failure:
        fail_job(session, job, error or "retriable failure", worker_id=worker_id, now=now)
        return
    job.status = JobStatus.PENDING.value
    job.run_after = now + timedelta(seconds=max(0.5, float(delay_seconds)))
    job.locked_by = None
    job.locked_at = None
    _strip_fencing_token(job)
    session.flush()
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
    heartbeat_at = now or datetime.now(timezone.utc)
    result = session.execute(
        update(WorkerJob)
        .where(
            WorkerJob.id == job_id,
            WorkerJob.status == JobStatus.CLAIMED.value,
            WorkerJob.locked_by == worker_id,
            WorkerJob.locked_at == locked_at,
        )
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
        val = float(raw_retry)
        return max(default_delay, val) if val > 0 else default_delay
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
    _assert_job_owner(job, worker_id)
    now = now or datetime.now(timezone.utc)
    cap = max_attempts if max_attempts is not None else _max_attempts()
    job.last_error = _project_job_error(error)
    failure_attempts = int(job.failure_attempts) + 1 if hasattr(job, "failure_attempts") else int(job.attempts)
    job.failure_attempts = failure_attempts
    from mail_core.sync.execution import settle_job_executions

    if failure_attempts < cap:
        delay = _retry_after_delay(error, backoff_seconds(failure_attempts))
        job.status = JobStatus.PENDING.value
        job.run_after = now + timedelta(seconds=delay)
        job.locked_by = None
        job.locked_at = None
        if isinstance(getattr(job, "payload", None), dict):
            stamped = dict(job.payload or {})
            stamped["_backoff_until"] = job.run_after.isoformat()
            stamped.pop("_fencing_token", None)
            job.payload = stamped
        session.flush()
        settle_job_executions(session, job, outcome=SyncExecutionOutcome.DEFERRED.value)
        return

    job.status = JobStatus.FAILED.value
    job.locked_by = None
    job.locked_at = None
    _advance_delta_watermark_on_settle(session, job, settled=True, result=None, now=now)
    session.flush()
    settle_job_executions(session, job, outcome=SyncExecutionOutcome.FAILED.value, error_code="job_failed", safe_error=job.last_error)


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
    rows = list(
        session.scalars(
            select(WorkerJob)
            .where(WorkerJob.status == JobStatus.CLAIMED.value, WorkerJob.locked_at.is_not(None), WorkerJob.locked_at < now - older_than)
            .order_by(WorkerJob.locked_at.asc())
            .with_for_update(skip_locked=True)
            .limit(max(1, int(limit)))
        ).all()
    )
    requeued: list[WorkerJob] = []
    terminal: list[WorkerJob] = []
    for job in rows:
        failure_attempts = (int(job.failure_attempts or 0) + 1) if hasattr(job, "failure_attempts") else (int(job.attempts) + 1)
        job.failure_attempts = failure_attempts
        job.locked_by = None
        job.locked_at = None
        suffix = "|reclaimed_stale_claim"
        if suffix not in (job.last_error or ""):
            job.last_error = ((job.last_error or "") + suffix)[:2000]
        if failure_attempts < cap:
            job.status = JobStatus.PENDING.value
            _strip_fencing_token(job)
            requeued.append(job)
        else:
            job.status = JobStatus.FAILED.value
            terminal.append(job)
    session.flush()
    if rows:
        from mail_core.sync.execution import settle_job_executions

        for job in requeued:
            settle_job_executions(session, job, outcome=SyncExecutionOutcome.DEFERRED.value)
        for job in terminal:
            settle_job_executions(session, job, outcome=SyncExecutionOutcome.FAILED.value, error_code="job_failed", safe_error=job.last_error)
            _advance_delta_watermark_on_settle(session, job, settled=True, result=None, now=now)
    return len(rows)


def prune_completed_jobs(
    session: Session,
    *,
    older_than: timedelta = COMPLETED_JOB_RETENTION,
    now: datetime | None = None,
    limit: int = COMPLETED_JOB_PRUNE_BATCH,
) -> int:
    if int(limit) <= 0:
        return 0
    now = now or datetime.now(timezone.utc)
    cutoff = now - older_than
    open_target_or_plan = exists(
        select(1)
        .select_from(SyncTarget)
        .join(SyncPlan, SyncPlan.id == SyncTarget.plan_id)
        .where(
            SyncTarget.job_id == WorkerJob.id,
            or_(
                text("sync_targets.state IN ('queued', 'running')"),
                text("sync_plans.state IN ('queued', 'running')"),
            ),
        )
    )
    ids = list(
        session.scalars(
            select(WorkerJob.id)
            .where(terminal_job_status_predicate(), WorkerJob.updated_at < cutoff, ~open_target_or_plan)
            .order_by(WorkerJob.updated_at.asc())
            .limit(min(int(limit), COMPLETED_JOB_PRUNE_BATCH))
        ).all()
    )
    if not ids:
        return 0
    session.execute(delete(WorkerJob).where(WorkerJob.id.in_(ids)))
    session.flush()
    if refresh_table_stats_if_bulk(len(ids), "worker_jobs"):
        session.execute(text("ANALYZE worker_jobs"))
    return len(ids)
