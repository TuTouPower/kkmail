"""Sync execution settlement over the in-memory tracker (t0243).

Formerly this module settled SyncTarget/SyncPlan rows from worker job
outcomes; settlement now lives in SyncPlanTracker (mail.application.sync_plans)
and these helpers remain as thin compatibility shims for engine/worker callers.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy.orm import Session

from mail_core.mail.domain.enums import JobType, SyncExecutionOutcome
from mail_core.sync.coordinator import get_coordinator_pool

OPEN_TARGET_STATES = ("queued", "running")
TERMINAL_TARGET_STATES = ("satisfied", "failed", "cancelled")
TERMINAL_PLAN_STATES = ("complete", "failed", "cancelled")
DEFAULT_FAILURE_MESSAGE = "同步失败，请稍后重试"
ACCOUNT_DELETED_MESSAGE = "账户已删除，无法完成同步"
FOLDER_DELETED_MESSAGE = "文件夹已删除，无法完成同步"
_PHASE_BY_JOB_TYPE: dict[str, str] = {
    JobType.SYNC_ACCOUNT_FOLDERS.value: "folder_discovery",
    JobType.SYNC_FOLDER_METADATA.value: "metadata",
    JobType.SYNC_FOLDER_DELTA.value: "delta",
    JobType.RECONCILE_FOLDER.value: "reconcile",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def execution_phase_for_job(job: Any) -> str:
    return _PHASE_BY_JOB_TYPE.get(getattr(job, "job_type", ""), "sync")


def find_active_job(session: Session, dedupe_key: str) -> Any | None:
    return get_coordinator_pool().get_active_by_dedupe(dedupe_key)


def _payload_target_ids(job: Any) -> list[uuid.UUID]:
    payload = getattr(job, "payload", None)
    raw = payload.get("target_ids") if isinstance(payload, dict) else None
    if not isinstance(raw, list):
        return []
    out: list[uuid.UUID] = []
    for value in raw:
        try:
            out.append(uuid.UUID(str(value)))
        except (ValueError, TypeError):
            continue
    return sorted(set(out))


def bind_executions_for_job(session: Session, job: Any) -> None:
    from mail_core.mail.application.sync_plans import get_sync_plan_tracker

    tracker = get_sync_plan_tracker()
    phase = execution_phase_for_job(job)
    for tid in _payload_target_ids(job):
        target = tracker.get_target(tid)
        if target is not None and target.state not in TERMINAL_TARGET_STATES:
            target.state = "running"
            target.phase = phase
            target.job_id = getattr(job, "id", None)


def settle_job_executions(
    session: Session,
    job: Any,
    *,
    outcome: str,
    error_code: str | None = None,
    safe_error: str | None = None,
) -> set[uuid.UUID]:
    from mail_core.mail.application.sync_plans import get_sync_plan_tracker

    tracker = get_sync_plan_tracker()
    if outcome == SyncExecutionOutcome.FAILED.value:
        mapped = "failed"
    elif outcome == SyncExecutionOutcome.DEFERRED.value:
        mapped = "deferred"
    else:
        mapped = "ok"
    result: dict[str, Any] = {}
    if error_code:
        result["error_code"] = error_code
    if safe_error:
        result["safe_error"] = safe_error
    if not _payload_target_ids(job):
        # Legacy linkage: settle targets bound to this job id.
        from types import SimpleNamespace

        for tracked in tracker.all_plans():
            for t in tracked.targets:
                if getattr(t, "job_id", None) == getattr(job, "id", None):
                    tracker.on_task_finished(
                        session,
                        SimpleNamespace(payload={"target_ids": [str(t.id)]}),
                        outcome=mapped,
                        result=result,
                    )
    else:
        tracker.on_task_finished(session, job, outcome=mapped, result=result)
    plan_ids: set[uuid.UUID] = set()
    for tid in _payload_target_ids(job):
        target = tracker.get_target(tid)
        if target is not None:
            plan_ids.add(target.plan_id)
    return plan_ids


def fail_open_targets(
    session: Session,
    *,
    account_id: uuid.UUID | None = None,
    folder_id: uuid.UUID | None = None,
    error_code: str,
    safe_error: str,
) -> set[uuid.UUID]:
    from mail_core.mail.application.sync_plans import get_sync_plan_tracker

    plan_ids = get_sync_plan_tracker().fail_open(
        account_id=account_id,
        folder_id=folder_id,
        error_code=error_code,
        safe_error=safe_error,
    )
    for plan_id in plan_ids:
        tracker = get_sync_plan_tracker()
        plan = tracker.get_plan(plan_id)
        if plan is not None:
            tracker.refresh_plan(session, plan)
    return plan_ids


def refresh_plans(session: Session, plan_ids: Iterable[uuid.UUID]) -> None:
    from mail_core.mail.application.sync_plans import get_sync_plan_tracker

    tracker = get_sync_plan_tracker()
    for plan_id in sorted({pid for pid in plan_ids if pid is not None}):
        plan = tracker.get_plan(plan_id)
        if plan is not None:
            tracker.refresh_plan(session, plan)


def converge_stalled_targets(session: Session, *, limit: int = 200) -> int:
    from mail_core.mail.application.sync_plans import get_sync_plan_tracker

    result = get_sync_plan_tracker().evaluate_open(session)
    return sum(result.values()) if isinstance(result, dict) else int(result)
