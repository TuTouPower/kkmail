"""Data-driven sync target and plan settlement (folded directly onto SyncTarget)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from mail_core.mail.domain.enums import (
    JobType,
    OutboxEventType,
    SyncExecutionOutcome,
    SyncPlanState,
    SyncTargetState,
)
from mail_core.mail.storage.models import OutboxEvent, SyncPlan, SyncTarget, WorkerJob

OPEN_TARGET_STATES = (SyncTargetState.QUEUED.value, SyncTargetState.RUNNING.value)
TERMINAL_TARGET_STATES = (SyncTargetState.SATISFIED.value, SyncTargetState.FAILED.value, SyncTargetState.CANCELLED.value)
TERMINAL_PLAN_STATES = (SyncPlanState.COMPLETE.value, SyncPlanState.FAILED.value, SyncPlanState.CANCELLED.value)

DEFAULT_FAILURE_MESSAGE = "同步失败，请稍后重试"
ACCOUNT_DELETED_MESSAGE = "账户已删除，无法完成同步"
FOLDER_DELETED_MESSAGE = "文件夹已删除，无法完成同步"

_BLOCKER_MESSAGES = {
    "account_deleted": ACCOUNT_DELETED_MESSAGE,
    "account_sync_disabled": "账户同步已停用，无法完成同步",
    "credential_invalid": "账户凭据无效，无法完成同步",
    "folder_deleted": FOLDER_DELETED_MESSAGE,
}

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

    return session.scalar(select(WorkerJob).where(*active_dedupe_job_predicates(dedupe_key)).limit(1))


def _payload_target_ids(job: WorkerJob) -> list[uuid.UUID]:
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


def bind_executions_for_job(session: Session, job: WorkerJob) -> None:
    if job.id is None:
        return
    target_ids = _payload_target_ids(job)
    if not target_ids:
        return
    phase = execution_phase_for_job(job)
    targets = list(
        session.scalars(
            select(SyncTarget)
            .where(SyncTarget.id.in_(target_ids))
            .order_by(SyncTarget.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    )
    touched_plans: set[uuid.UUID] = set()
    for target in targets:
        if not hasattr(target, "plan_id") or target.state in TERMINAL_TARGET_STATES:
            continue
        if target.job_id is not None and target.job_id != job.id and target.state == SyncTargetState.RUNNING.value:
            continue
        target.job_id = job.id
        target.phase = phase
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
    if getattr(job, "id", None) is None or not hasattr(session, "scalars"):
        return set()
    payload_ids = _payload_target_ids(job)
    conds = [SyncTarget.job_id == job.id]
    if payload_ids:
        conds.append(SyncTarget.id.in_(payload_ids))
    targets = [
        t
        for t in session.scalars(
            select(SyncTarget)
            .where(or_(*conds), SyncTarget.state.in_(OPEN_TARGET_STATES))
            .order_by(SyncTarget.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        if hasattr(t, "plan_id") and hasattr(t, "id")
    ]
    if not targets:
        return set()

    from mail_core.sync.planner import mark_target_satisfied, target_blocker, target_criterion_met

    now = _now()
    plan_ids: set[uuid.UUID] = set()
    for target in targets:
        if target.job_id is not None and target.job_id != job.id:
            continue
        plan_ids.add(target.plan_id)
        target.job_id = None
        target.phase = None
        blocker = target_blocker(session, target)
        if blocker is not None:
            target.state = SyncTargetState.FAILED.value
            target.finished_at = now
            target.error_code = blocker
            target.safe_error = _BLOCKER_MESSAGES[blocker]
            continue
        if target_criterion_met(session, target):
            mark_target_satisfied(session, target, now=now)
            continue
        if outcome == SyncExecutionOutcome.FAILED.value:
            target.state = SyncTargetState.FAILED.value
            target.finished_at = now
            target.error_code = error_code or "sync_failed"
            target.safe_error = (safe_error or DEFAULT_FAILURE_MESSAGE)[:500]
        else:
            target.state = SyncTargetState.QUEUED.value
            target.finished_at = None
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
    stmt = select(SyncTarget).where(SyncTarget.state.in_(OPEN_TARGET_STATES))
    if account_id is not None:
        stmt = stmt.where(SyncTarget.account_id == account_id)
    if folder_id is not None:
        stmt = stmt.where(SyncTarget.folder_id == folder_id)
    targets = list(
        session.scalars(stmt.order_by(SyncTarget.id).with_for_update().execution_options(populate_existing=True)).all()
    )
    if not targets:
        return set()
    now = _now()
    plan_ids: set[uuid.UUID] = set()
    for target in targets:
        target.job_id = None
        target.phase = None
        target.state = SyncTargetState.FAILED.value
        target.error_code = error_code
        target.safe_error = safe_error[:500]
        target.finished_at = now
        plan_ids.add(target.plan_id)
    session.flush()
    refresh_plans(session, plan_ids)
    return plan_ids


def refresh_plans(session: Session, plan_ids: Iterable[uuid.UUID]) -> None:
    ids = sorted({pid for pid in plan_ids if pid is not None})
    if not ids:
        return
    plans = {
        p.id: p
        for p in session.scalars(select(SyncPlan).where(SyncPlan.id.in_(ids)).order_by(SyncPlan.id).with_for_update()).all()
    }
    targets_by_plan: dict[uuid.UUID, list[SyncTarget]] = {}
    for t in session.scalars(select(SyncTarget).where(SyncTarget.plan_id.in_(ids)).order_by(SyncTarget.id)).all():
        targets_by_plan.setdefault(t.plan_id, []).append(t)
    now = _now()
    for plan_id in ids:
        plan = plans.get(plan_id)
        if plan is None:
            continue
        targets = targets_by_plan.get(plan_id, [])
        if not targets or all(t.state == SyncTargetState.SATISFIED.value for t in targets):
            new_state = SyncPlanState.COMPLETE.value
        elif any(t.state in OPEN_TARGET_STATES for t in targets):
            new_state = (
                SyncPlanState.RUNNING.value
                if any(t.state == SyncTargetState.RUNNING.value or t.state in TERMINAL_TARGET_STATES for t in targets)
                else SyncPlanState.QUEUED.value
            )
        elif any(t.state == SyncTargetState.FAILED.value for t in targets):
            new_state = SyncPlanState.FAILED.value
        elif any(t.state == SyncTargetState.CANCELLED.value for t in targets):
            new_state = SyncPlanState.CANCELLED.value
        else:
            new_state = SyncPlanState.COMPLETE.value
        if plan.state != new_state:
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
                target.job_id = None
                target.phase = None
                mark_target_satisfied(session, target, now=now)
                plan_ids.add(target.plan_id)
            continue
        target.job_id = None
        target.phase = None
        target.state = SyncTargetState.FAILED.value
        target.error_code = blocker
        target.safe_error = _BLOCKER_MESSAGES[blocker]
        target.finished_at = now
        plan_ids.add(target.plan_id)
        converged += 1
    if plan_ids:
        session.flush()
        refresh_plans(session, plan_ids)
    return converged
