"""Sync execution lifecycle and data-driven target/plan settlement (t113).

A ``SyncExecution`` is one explicit attempt to satisfy a target. It is created
when the planner admits a target onto a real worker job, moves to ``running``
when the job is claimed, and ends with one of ``satisfied`` / ``deferred`` /
``continued`` / ``superseded`` / ``failed`` when the job settles.

Target satisfaction is never derived from the execution outcome alone: the
target's data criterion (checkpoint watermark, baseline+reconcile, discovery
generation) is evaluated here and only a met criterion moves a target to
``satisfied``. Plans aggregate their targets and stay running while any
background target is still open.

Lock order: WorkerJob row -> SyncTarget rows (UUID ascending) -> SyncExecution
rows (UUID ascending) -> SyncPlan rows (UUID ascending).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from mail_core.mail.domain.enums import (
    JobType,
    OutboxEventType,
    SyncExecutionOutcome,
    SyncPlanState,
    SyncTargetKind,
    SyncTargetState,
)
from mail_core.mail.storage.models import (
    OutboxEvent,
    SyncExecution,
    SyncPlan,
    SyncTarget,
    WorkerJob,
)

OPEN_EXECUTIONS = (SyncExecutionOutcome.QUEUED.value, SyncExecutionOutcome.RUNNING.value)
OPEN_TARGET_STATES = (SyncTargetState.QUEUED.value, SyncTargetState.RUNNING.value)
TERMINAL_TARGET_STATES = (
    SyncTargetState.SATISFIED.value,
    SyncTargetState.FAILED.value,
    SyncTargetState.CANCELLED.value,
)
TERMINAL_PLAN_STATES = (
    SyncPlanState.COMPLETE.value,
    SyncPlanState.FAILED.value,
    SyncPlanState.CANCELLED.value,
)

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


def execution_phase_for_job(job: WorkerJob) -> str:
    return _PHASE_BY_JOB_TYPE.get(job.job_type, "sync")


def find_active_job(session: Session, dedupe_key: str) -> WorkerJob | None:
    from mail_core.sync.jobs import active_dedupe_job_predicates

    return session.scalar(
        select(WorkerJob).where(*active_dedupe_job_predicates(dedupe_key)).limit(1)
    )


def _payload_target_ids(job: WorkerJob) -> list[uuid.UUID]:
    payload = getattr(job, "payload", None)
    if not isinstance(payload, dict):
        return []
    raw = payload.get("target_ids")
    if not isinstance(raw, list):
        return []
    out: list[uuid.UUID] = []
    for value in raw:
        try:
            out.append(uuid.UUID(str(value)))
        except (ValueError, TypeError):
            continue
    return sorted(set(out))


def bind_executions_for_job(session: Session, job: WorkerJob) -> None:
    """Claim hook: open the execution attempts carried by ``job``."""
    if job.id is None:
        return
    target_ids = _payload_target_ids(job)
    if not target_ids:
        return
    phase = execution_phase_for_job(job)
    targets = {
        target.id: target
        for target in session.scalars(
            select(SyncTarget)
            .where(SyncTarget.id.in_(target_ids))
            .order_by(SyncTarget.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        if hasattr(target, "plan_id") and hasattr(target, "id")
    }
    now = _now()
    touched_plans: set[uuid.UUID] = set()
    for target_id in target_ids:
        target = targets.get(target_id)
        if target is None or target.state in TERMINAL_TARGET_STATES:
            continue
        open_executions = list(
            session.scalars(
                select(SyncExecution)
                .where(SyncExecution.target_id == target.id)
                .where(SyncExecution.outcome.in_(OPEN_EXECUTIONS))
                .order_by(SyncExecution.created_at.desc())
                .with_for_update()
            ).all()
        )
        if open_executions and all(e.job_id != job.id for e in open_executions):
            # The target is already executing under another job; this
            # deduplicated job simply has nothing to bind.
            continue
        open_execution = next((e for e in open_executions if e.job_id == job.id), None)
        if open_execution is None:
            session.add(
                SyncExecution(
                    id=uuid.uuid4(),
                    target_id=target.id,
                    job_id=job.id,
                    phase=phase,
                    outcome=SyncExecutionOutcome.RUNNING.value,
                    detail={},
                    created_at=now,
                )
            )
        else:
            open_execution.outcome = SyncExecutionOutcome.RUNNING.value
            open_execution.phase = phase
        target.state = SyncTargetState.RUNNING.value
        touched_plans.add(target.plan_id)
    if touched_plans:
        session.flush()
        refresh_plans(session, touched_plans)


def settle_job_executions(
    session: Session,
    job: WorkerJob,
    *,
    outcome: str,
    error_code: str | None = None,
    safe_error: str | None = None,
) -> set[uuid.UUID]:
    """Settle every open execution of ``job`` and re-evaluate its targets.

    ``outcome`` is the execution-level classification (``deferred``,
    ``continued``, ``superseded`` or ``failed``). A target whose data
    criterion is met is marked ``satisfied`` even when the execution deferred.
    Lock order: SyncTarget (UUID ascending) -> SyncExecution (UUID ascending)
    -> SyncPlan, consistent with every other settlement path.
    """
    if getattr(job, "id", None) is None or not hasattr(session, "scalars"):
        return set()
    planned = list(
        session.scalars(
            select(SyncExecution)
            .where(SyncExecution.job_id == job.id)
            .where(SyncExecution.outcome.in_(OPEN_EXECUTIONS))
            .order_by(SyncExecution.id)
        ).all()
    )
    planned = [
        execution
        for execution in planned
        if hasattr(execution, "target_id") and hasattr(execution, "outcome")
    ]
    if not planned:
        return set()
    target_ids = sorted({execution.target_id for execution in planned})
    targets = {
        target.id: target
        for target in session.scalars(
            select(SyncTarget)
            .where(SyncTarget.id.in_(target_ids))
            .order_by(SyncTarget.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        if hasattr(target, "plan_id") and hasattr(target, "id")
    }
    executions = list(
        session.scalars(
            select(SyncExecution)
            .where(SyncExecution.job_id == job.id)
            .where(SyncExecution.outcome.in_(OPEN_EXECUTIONS))
            .order_by(SyncExecution.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    executions = [
        execution
        for execution in executions
        if hasattr(execution, "target_id") and hasattr(execution, "outcome")
    ]
    now = _now()
    for execution in executions:
        execution.outcome = outcome
        execution.finished_at = now
        if error_code is not None or safe_error is not None:
            detail = dict(getattr(execution, "detail", None) or {})
            if error_code is not None:
                detail["error_code"] = error_code
            if safe_error is not None:
                detail["safe_error"] = safe_error[:500]
            execution.detail = detail

    from mail_core.sync.planner import mark_target_satisfied, target_blocker, target_criterion_met

    plan_ids: set[uuid.UUID] = set()
    executions_by_target: dict[uuid.UUID, list[SyncExecution]] = {}
    for execution in executions:
        executions_by_target.setdefault(execution.target_id, []).append(execution)
    satisfied_target_ids: set[uuid.UUID] = set()
    for target in targets.values():
        plan_ids.add(target.plan_id)
        if target.state in TERMINAL_TARGET_STATES:
            continue
        blocker = target_blocker(session, target)
        if blocker is not None:
            target.state = SyncTargetState.FAILED.value
            target.finished_at = now
            target.error_code = blocker
            target.safe_error = {
                "account_deleted": ACCOUNT_DELETED_MESSAGE,
                "account_sync_disabled": "账户同步已停用，无法完成同步",
                "credential_invalid": "账户凭据无效，无法完成同步",
                "folder_deleted": FOLDER_DELETED_MESSAGE,
            }[blocker]
            continue
        if target_criterion_met(session, target):
            mark_target_satisfied(session, target, now=now)
            satisfied_target_ids.add(target.id)
            continue
        if outcome == SyncExecutionOutcome.FAILED.value:
            target.state = SyncTargetState.FAILED.value
            target.finished_at = now
            target.error_code = error_code or "sync_failed"
            target.safe_error = (safe_error or DEFAULT_FAILURE_MESSAGE)[:500]
        else:
            # Deferred/continued/superseded: the data goal is still open, so
            # the planner schedules the next execution.
            target.state = SyncTargetState.QUEUED.value
            target.finished_at = None
    for target_id in satisfied_target_ids:
        for execution in executions_by_target.get(target_id, []):
            execution.outcome = SyncExecutionOutcome.SATISFIED.value
    session.flush()
    refresh_plans(session, plan_ids)
    return plan_ids


def fail_open_targets(
    session: Session,
    *,
    account_id: uuid.UUID | None = None,
    folder_id: uuid.UUID | None = None,
    error_code: str,
    safe_error: str,
) -> set[uuid.UUID]:
    """Fail every still-open target for a deleted account/folder."""
    stmt = select(SyncTarget.id).where(SyncTarget.state.in_(OPEN_TARGET_STATES))
    if account_id is not None:
        stmt = stmt.where(SyncTarget.account_id == account_id)
    if folder_id is not None:
        stmt = stmt.where(SyncTarget.folder_id == folder_id)
    planned_ids = list(session.scalars(stmt.order_by(SyncTarget.id)).all())
    if not planned_ids:
        return set()
    targets = {
        target.id: target
        for target in session.scalars(
            select(SyncTarget)
            .where(SyncTarget.id.in_(planned_ids))
            .order_by(SyncTarget.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    }
    now = _now()
    plan_ids: set[uuid.UUID] = set()
    for target_id in planned_ids:
        target = targets.get(target_id)
        if target is None or target.state not in OPEN_TARGET_STATES:
            continue
        executions = list(
            session.scalars(
                select(SyncExecution)
                .where(SyncExecution.target_id == target.id)
                .where(SyncExecution.outcome.in_(OPEN_EXECUTIONS))
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
        )
        for execution in executions:
            execution.outcome = SyncExecutionOutcome.FAILED.value
            execution.finished_at = now
            detail = dict(execution.detail or {})
            detail["error_code"] = error_code
            detail["safe_error"] = safe_error[:500]
            execution.detail = detail
        target.state = SyncTargetState.FAILED.value
        target.error_code = error_code
        target.safe_error = safe_error[:500]
        target.finished_at = now
        plan_ids.add(target.plan_id)
    session.flush()
    refresh_plans(session, plan_ids)
    return plan_ids


def refresh_plans(session: Session, plan_ids: Iterable[uuid.UUID]) -> None:
    """Re-aggregate target state into plan state and emit plan events."""
    ids = sorted({pid for pid in plan_ids if pid is not None})
    if not ids:
        return
    plans = {
        plan.id: plan
        for plan in session.scalars(
            select(SyncPlan).where(SyncPlan.id.in_(ids)).order_by(SyncPlan.id).with_for_update()
        ).all()
    }
    targets_by_plan: dict[uuid.UUID, list[SyncTarget]] = {}
    for target in session.scalars(
        select(SyncTarget).where(SyncTarget.plan_id.in_(ids)).order_by(SyncTarget.id)
    ).all():
        targets_by_plan.setdefault(target.plan_id, []).append(target)
    now = _now()
    for plan_id in ids:
        plan = plans.get(plan_id)
        if plan is None:
            continue
        targets = targets_by_plan.get(plan_id, [])
        if not targets:
            new_state = SyncPlanState.COMPLETE.value
        elif all(t.state == SyncTargetState.SATISFIED.value for t in targets):
            new_state = SyncPlanState.COMPLETE.value
        elif any(t.state in OPEN_TARGET_STATES for t in targets):
            new_state = (
                SyncPlanState.RUNNING.value
                if any(t.state == SyncTargetState.RUNNING.value for t in targets)
                or any(t.state in TERMINAL_TARGET_STATES for t in targets)
                else SyncPlanState.QUEUED.value
            )
        elif any(t.state == SyncTargetState.FAILED.value for t in targets):
            new_state = SyncPlanState.FAILED.value
        elif any(t.state == SyncTargetState.CANCELLED.value for t in targets):
            new_state = SyncPlanState.CANCELLED.value
        else:
            new_state = SyncPlanState.COMPLETE.value
        if plan.state == new_state:
            continue
        plan.state = new_state
        plan.finished_at = now if new_state in TERMINAL_PLAN_STATES else None
        session.add(
            OutboxEvent(
                event_type=OutboxEventType.SYNC_PLAN_UPDATED.value,
                account_id=None,
                payload={"plan_id": str(plan_id), "state": new_state, "mode": plan.mode},
            )
        )
    session.flush()


def converge_stalled_targets(session: Session, *, limit: int = 200) -> int:
    """Converge open targets that can no longer make progress.

    A target waiting for an account lane or a later planning wave is *not*
    stalled: it has no execution yet by design and the planner keeps owning it.
    Only an account/folder blocker (deleted/disabled/invalid credential) turns
    an open target into a terminal failure. Data already landed satisfies it.
    """
    rows = list(
        session.scalars(
            select(SyncTarget)
            .where(SyncTarget.state.in_(OPEN_TARGET_STATES))
            .order_by(SyncTarget.created_at)
            .limit(max(1, int(limit)))
            .with_for_update(skip_locked=True)
        ).all()
    )
    if not rows:
        return 0
    from mail_core.sync.planner import mark_target_satisfied, target_blocker, target_criterion_met

    now = _now()
    plan_ids: set[uuid.UUID] = set()
    converged = 0
    for target in rows:
        blocker = target_blocker(session, target)
        if blocker is None:
            if target_criterion_met(session, target):
                mark_target_satisfied(session, target, now=now)
                plan_ids.add(target.plan_id)
            continue
        target.state = SyncTargetState.FAILED.value
        target.error_code = blocker
        target.safe_error = {
            "account_deleted": ACCOUNT_DELETED_MESSAGE,
            "account_sync_disabled": "账户同步已停用，无法完成同步",
            "credential_invalid": "账户凭据无效，无法完成同步",
            "folder_deleted": FOLDER_DELETED_MESSAGE,
        }[blocker]
        target.finished_at = now
        plan_ids.add(target.plan_id)
        converged += 1
    if plan_ids:
        session.flush()
        refresh_plans(session, plan_ids)
    return converged
