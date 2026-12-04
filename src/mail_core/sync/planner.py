"""Single-account lane admission and data-driven target completion."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import case, select, update
from sqlalchemy.orm import Session

from mail_core.mail.domain.enums import (
    CredentialState,
    ExecutionOrigin,
    FolderRemoteState,
    JobStatus,
    JobType,
    SyncPlanState,
    SyncPriorityClass,
    SyncRunStatus,
    SyncTargetKind,
    SyncTargetState,
)
from mail_core.mail.storage.models import (
    Account,
    Folder,
    SyncCheckpoint,
    SyncPlan,
    SyncRun,
    SyncTarget,
    WorkerJob,
)
from mail_core.sync.context import sync_job_payload
from mail_core.sync.jobs import LEASE_JOB_TYPES, enqueue_job

PHASE_DISCOVERY = "folder_discovery"
PHASE_METADATA = "metadata"
PHASE_DELTA = "delta"
PHASE_RECONCILE = "reconcile"

TERMINAL_TARGET_STATES = (SyncTargetState.SATISFIED.value, SyncTargetState.FAILED.value, SyncTargetState.CANCELLED.value)
ACTIVE_PLAN_STATES = (SyncPlanState.QUEUED.value, SyncPlanState.RUNNING.value)

BLOCKER_MESSAGES = {
    "account_deleted": "账户已删除，无法完成同步",
    "account_sync_disabled": "账户同步已停用，无法完成同步",
    "credential_invalid": "账户凭据无效，无法完成同步",
    "folder_deleted": "文件夹已删除，无法完成同步",
}

_PHASE_JOB: dict[str, str] = {
    PHASE_DISCOVERY: JobType.SYNC_ACCOUNT_FOLDERS.value,
    PHASE_METADATA: JobType.SYNC_FOLDER_METADATA.value,
    PHASE_DELTA: JobType.SYNC_FOLDER_DELTA.value,
    PHASE_RECONCILE: JobType.RECONCILE_FOLDER.value,
}

_PHASE_PRIORITY: dict[tuple[str, str], int] = {
    (SyncPriorityClass.FOREGROUND.value, PHASE_DISCOVERY): 20,
    (SyncPriorityClass.FOREGROUND.value, PHASE_METADATA): 20,
    (SyncPriorityClass.FOREGROUND.value, PHASE_DELTA): 20,
    (SyncPriorityClass.FOREGROUND.value, PHASE_RECONCILE): 25,
    (SyncPriorityClass.BACKGROUND.value, PHASE_DISCOVERY): 60,
    (SyncPriorityClass.BACKGROUND.value, PHASE_METADATA): 50,
    (SyncPriorityClass.BACKGROUND.value, PHASE_DELTA): 60,
    (SyncPriorityClass.BACKGROUND.value, PHASE_RECONCILE): 80,
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _checkpoint(session: Session, target: SyncTarget) -> SyncCheckpoint | None:
    if target.account_id is None or target.folder_id is None:
        return None
    return session.get(SyncCheckpoint, {"account_id": target.account_id, "folder_id": target.folder_id}, populate_existing=True)


def target_blocker(session: Session, target: SyncTarget) -> str | None:
    if target.account_id is None:
        return "account_deleted"
    account = session.get(Account, target.account_id)
    if account is None:
        return "account_deleted"
    if not account.sync_enabled:
        return "account_sync_disabled"
    if account.credential_state == CredentialState.INVALID.value:
        return "credential_invalid"
    if target.folder_id is None:
        return None if target.kind == SyncTargetKind.DISCOVERY.value else "folder_deleted"
    folder = session.get(Folder, target.folder_id)
    if folder is None or folder.remote_state != FolderRemoteState.ACTIVE.value:
        return "folder_deleted"
    return None


def target_criterion_met(session: Session, target: SyncTarget) -> bool:
    if target.state in TERMINAL_TARGET_STATES:
        return target.state == SyncTargetState.SATISFIED.value
    if target.kind == SyncTargetKind.DISCOVERY.value:
        if target.account_id is None:
            return False
        return (
            session.scalar(
                select(SyncRun.id)
                .where(
                    SyncRun.account_id == target.account_id,
                    SyncRun.phase == PHASE_DISCOVERY,
                    SyncRun.status == SyncRunStatus.DONE.value,
                    SyncRun.finished_at.is_not(None),
                    SyncRun.finished_at >= target.requested_at,
                )
                .limit(1)
            )
            is not None
        )
    cp = _checkpoint(session, target)
    if cp is None:
        return False
    if target.kind == SyncTargetKind.METADATA.value:
        reconciled = _aware(cp.last_reconciled_at)
        return bool(cp.full_scan_complete) and reconciled is not None and reconciled >= _aware(target.requested_at)
    if target.kind == SyncTargetKind.DELTA.value:
        settled = _aware(cp.last_delta_data_settled_at)
        return settled is not None and settled >= _aware(target.requested_at)
    return False


def next_execution_phase(session: Session, target: SyncTarget) -> str | None:
    if target.kind == SyncTargetKind.DISCOVERY.value:
        return None if target_criterion_met(session, target) else PHASE_DISCOVERY
    if target.folder_id is None or target.account_id is None:
        return None
    cp = _checkpoint(session, target)
    if target.kind == SyncTargetKind.METADATA.value:
        if cp is None or not bool(cp.full_scan_complete):
            return PHASE_METADATA
        reconciled = _aware(cp.last_reconciled_at)
        return PHASE_RECONCILE if (reconciled is None or reconciled < _aware(target.requested_at)) else None
    if target.kind == SyncTargetKind.DELTA.value:
        if cp is None or not bool(cp.full_scan_complete):
            return PHASE_METADATA
        return None if target_criterion_met(session, target) else PHASE_DELTA
    return None


def _dedupe_key(phase: str, target: SyncTarget) -> str:
    return f"sync:{target.account_id}" if phase == PHASE_DISCOVERY else f"{phase}:{target.account_id}:{target.folder_id}"


def mark_target_satisfied(session: Session, target: SyncTarget, *, now: datetime | None = None) -> uuid.UUID:
    target.state = SyncTargetState.SATISFIED.value
    target.job_id = None
    target.phase = None
    target.finished_at = now or _now()
    target.error_code = None
    target.safe_error = None
    if target.kind == SyncTargetKind.DISCOVERY.value and target.account_id is not None:
        from mail_core.mail.application.sync_plans import add_plan_targets_for_account

        add_plan_targets_for_account(session, plan_id=target.plan_id, account_id=target.account_id)
    return target.plan_id


def evaluate_open_targets(session: Session, *, limit: int = 500) -> dict[uuid.UUID, int]:
    rows = list(
        session.scalars(
            select(SyncTarget)
            .where(SyncTarget.state.in_((SyncTargetState.QUEUED.value, SyncTargetState.RUNNING.value)))
            .order_by(SyncTarget.created_at)
            .limit(max(1, int(limit)))
            .with_for_update(skip_locked=True)
        ).all()
    )
    now = _now()
    satisfied: dict[uuid.UUID, int] = {}
    for target in rows:
        blocker = target_blocker(session, target)
        if blocker is not None:
            target.job_id = None
            target.phase = None
            target.state = SyncTargetState.FAILED.value
            target.finished_at = now
            target.error_code = blocker
            target.safe_error = BLOCKER_MESSAGES[blocker]
            satisfied[target.plan_id] = satisfied.get(target.plan_id, 0) + 1
        elif target_criterion_met(session, target):
            mark_target_satisfied(session, target, now=now)
            satisfied[target.plan_id] = satisfied.get(target.plan_id, 0) + 1
    if rows:
        session.flush()
    return satisfied


def _busy_account_state(session: Session) -> tuple[set[uuid.UUID], dict[uuid.UUID, set[str]]]:
    blocked_accounts: set[uuid.UUID] = set()
    active_job_keys: dict[uuid.UUID, set[str]] = {}
    for account_id, dedupe_key in session.execute(
        select(WorkerJob.account_id, WorkerJob.dedupe_key)
        .where(
            WorkerJob.status.in_((JobStatus.PENDING.value, JobStatus.CLAIMED.value)),
            WorkerJob.job_type.in_(list(LEASE_JOB_TYPES)),
            WorkerJob.account_id.is_not(None),
            WorkerJob.dedupe_key.is_not(None),
        )
    ).all():
        if isinstance(account_id, uuid.UUID) and dedupe_key:
            active_job_keys.setdefault(account_id, set()).add(str(dedupe_key))
    for account_id, dedupe_key, job_id in session.execute(
        select(SyncTarget.account_id, WorkerJob.dedupe_key, SyncTarget.job_id)
        .outerjoin(WorkerJob, WorkerJob.id == SyncTarget.job_id)
        .where(SyncTarget.state == SyncTargetState.RUNNING.value, SyncTarget.account_id.is_not(None))
    ).all():
        if isinstance(account_id, uuid.UUID):
            if job_id is None:
                blocked_accounts.add(account_id)
            elif dedupe_key:
                active_job_keys.setdefault(account_id, set()).add(str(dedupe_key))
    return blocked_accounts, active_job_keys


def admit_sync_targets(session: Session, *, limit: int, allow_background: bool = True) -> int:
    if limit <= 0:
        return 0
    blocked_accounts, active_job_keys = _busy_account_state(session)
    rows = list(
        session.execute(
            select(SyncTarget, SyncPlan)
            .join(SyncPlan, SyncPlan.id == SyncTarget.plan_id)
            .where(
                SyncPlan.state.in_(ACTIVE_PLAN_STATES),
                SyncTarget.state == SyncTargetState.QUEUED.value,
                SyncTarget.job_id.is_(None),
            )
            .order_by(
                case((SyncTarget.priority_class == SyncPriorityClass.FOREGROUND.value, 0), else_=1),
                SyncPlan.created_at.asc(),
                SyncTarget.created_at.asc(),
                SyncTarget.id.asc(),
            )
            .limit(max(1, int(limit)) * 8)
        ).all()
    )
    if not rows:
        return 0

    admitted = 0
    used_accounts: set[uuid.UUID] = set()
    touched_plans: set[uuid.UUID] = set()
    now = _now()
    for target, plan in rows:
        if admitted >= limit:
            break
        if target.account_id is not None and (target.account_id in used_accounts or target.account_id in blocked_accounts):
            continue
        if not allow_background and target.priority_class != SyncPriorityClass.FOREGROUND.value:
            continue
        blocker = target_blocker(session, target)
        if blocker is not None:
            target.state = SyncTargetState.FAILED.value
            target.finished_at = now
            target.error_code = blocker
            target.safe_error = BLOCKER_MESSAGES[blocker]
            touched_plans.add(target.plan_id)
            continue
        if target_criterion_met(session, target):
            mark_target_satisfied(session, target, now=now)
            touched_plans.add(target.plan_id)
            continue
        phase = next_execution_phase(session, target)
        if phase is None:
            if target_criterion_met(session, target):
                mark_target_satisfied(session, target, now=now)
                touched_plans.add(target.plan_id)
            continue
        if target.account_id is not None:
            active = active_job_keys.get(target.account_id)
            if active and _dedupe_key(phase, target) not in active:
                continue
        origin = ExecutionOrigin.FOREGROUND if target.priority_class == SyncPriorityClass.FOREGROUND.value else ExecutionOrigin.BACKGROUND
        job = enqueue_job(
            session,
            job_type=_PHASE_JOB[phase],
            execution_origin=origin,
            account_id=target.account_id,
            payload=sync_job_payload(
                plan_id=plan.id,
                target_ids=[str(target.id)],
                folder_id=str(target.folder_id) if target.folder_id is not None else None,
            ),
            priority=_PHASE_PRIORITY.get((target.priority_class, phase), 20),
            dedupe_key=_dedupe_key(phase, target),
        )
        res = session.execute(
            update(SyncTarget)
            .where(SyncTarget.id == target.id, SyncTarget.state == SyncTargetState.QUEUED.value)
            .values(state=SyncTargetState.RUNNING.value, job_id=job.id, phase=phase)
            .execution_options(synchronize_session="fetch")
        )
        if int(getattr(res, "rowcount", 0) or 0) == 0:
            continue
        if target.account_id is not None:
            used_accounts.add(target.account_id)
        touched_plans.add(target.plan_id)
        admitted += 1

    if admitted or touched_plans:
        session.flush()
    if touched_plans:
        from mail_core.sync.execution import refresh_plans

        refresh_plans(session, touched_plans)
    return admitted


def run_planner_pass(session: Session, *, limit: int, allow_background: bool = True) -> int:
    satisfied = evaluate_open_targets(session)
    if satisfied:
        from mail_core.sync.execution import refresh_plans

        refresh_plans(session, satisfied.keys())
    return admit_sync_targets(session, limit=limit, allow_background=allow_background)
