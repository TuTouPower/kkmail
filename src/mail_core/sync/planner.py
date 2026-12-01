"""Sync plan admission, data-driven target completion and discovery expansion.

The planner is the only place that turns queued targets into worker jobs. It
wakes on every worker tick with the number of free connection slots, so a
large group/all plan expands in waves bounded by the global connection budget
instead of enqueuing one job per folder up front. Within one account it admits
at most one target at a time (the account lane); different accounts run in
parallel. Foreground targets are always considered before background targets.

Target completion is data-driven: a delta target is satisfied by the folder
checkpoint delta watermark, a metadata target by a completed baseline plus a
completed reconcile, a discovery target by a finished folder-discovery
generation. No execution outcome can satisfy a target on its own.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import case, exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from mail_core.mail.domain.enums import (
    ExecutionOrigin,
    JobStatus,
    JobType,
    SyncExecutionOutcome,
    SyncPlanState,
    SyncPriorityClass,
    SyncRunStatus,
    SyncTargetKind,
    SyncTargetState,
)
from mail_core.mail.domain.enums import CredentialState, FolderRemoteState
from mail_core.mail.storage.models import (
    Account,
    Folder,
    SyncCheckpoint,
    SyncExecution,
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

OPEN_EXECUTIONS = (SyncExecutionOutcome.QUEUED.value, SyncExecutionOutcome.RUNNING.value)
TERMINAL_TARGET_STATES = (
    SyncTargetState.SATISFIED.value,
    SyncTargetState.FAILED.value,
    SyncTargetState.CANCELLED.value,
)
ACTIVE_PLAN_STATES = (SyncPlanState.QUEUED.value, SyncPlanState.RUNNING.value)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _checkpoint(session: Session, target: SyncTarget) -> SyncCheckpoint | None:
    if target.account_id is None or target.folder_id is None:
        return None
    return session.get(
        SyncCheckpoint,
        {"account_id": target.account_id, "folder_id": target.folder_id},
        populate_existing=True,
    )


BLOCKER_MESSAGES = {
    "account_deleted": "账户已删除，无法完成同步",
    "account_sync_disabled": "账户同步已停用，无法完成同步",
    "credential_invalid": "账户凭据无效，无法完成同步",
    "folder_deleted": "文件夹已删除，无法完成同步",
}


def target_blocker(session: Session, target: SyncTarget) -> str | None:
    """A terminal condition that no further execution can overcome."""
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
        if target.kind != SyncTargetKind.DISCOVERY.value:
            return "folder_deleted"
        return None
    folder = session.get(Folder, target.folder_id)
    if folder is None:
        return "folder_deleted"
    if folder.remote_state != FolderRemoteState.ACTIVE.value:
        return "folder_deleted"
    return None


def target_criterion_met(session: Session, target: SyncTarget) -> bool:
    """Whether the target's data goal is satisfied by persisted data state."""
    if target.state in TERMINAL_TARGET_STATES:
        return target.state == SyncTargetState.SATISFIED.value
    if target.kind == SyncTargetKind.DISCOVERY.value:
        if target.account_id is None:
            return False
        run_id = session.scalar(
            select(SyncRun.id)
            .where(SyncRun.account_id == target.account_id)
            .where(SyncRun.phase == PHASE_DISCOVERY)
            .where(SyncRun.status == SyncRunStatus.DONE.value)
            .where(SyncRun.finished_at.is_not(None))
            .where(SyncRun.finished_at >= target.requested_at)
            .limit(1)
        )
        return run_id is not None
    cp = _checkpoint(session, target)
    if cp is None:
        return False
    if target.kind == SyncTargetKind.METADATA.value:
        if not bool(cp.full_scan_complete):
            return False
        reconciled = _aware(cp.last_reconciled_at)
        return reconciled is not None and reconciled >= _aware(target.requested_at)
    if target.kind == SyncTargetKind.DELTA.value:
        settled = _aware(cp.last_delta_data_settled_at)
        return settled is not None and settled >= _aware(target.requested_at)
    return False


def next_execution_phase(session: Session, target: SyncTarget) -> str | None:
    """The phase a target needs next, or ``None`` when its data goal is met.

    A delta target whose folder has no completed baseline is first driven by a
    metadata execution; the planner admits the delta itself on a later tick.
    """
    if target.kind == SyncTargetKind.DISCOVERY.value:
        return None if target_criterion_met(session, target) else PHASE_DISCOVERY
    if target.folder_id is None or target.account_id is None:
        return None
    cp = _checkpoint(session, target)
    if target.kind == SyncTargetKind.METADATA.value:
        if cp is None or not bool(cp.full_scan_complete):
            return PHASE_METADATA
        reconciled = _aware(cp.last_reconciled_at)
        if reconciled is None or reconciled < _aware(target.requested_at):
            return PHASE_RECONCILE
        return None
    if target.kind == SyncTargetKind.DELTA.value:
        if cp is None or not bool(cp.full_scan_complete):
            return PHASE_METADATA
        return None if target_criterion_met(session, target) else PHASE_DELTA
    return None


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


def _dedupe_key(phase: str, target: SyncTarget) -> str:
    if phase == PHASE_DISCOVERY:
        return f"sync:{target.account_id}"
    return f"{phase}:{target.account_id}:{target.folder_id}"


def mark_target_satisfied(session: Session, target: SyncTarget, *, now: datetime | None = None) -> uuid.UUID:
    """The single target→satisfied transition, including discovery expansion."""
    target.state = SyncTargetState.SATISFIED.value
    target.finished_at = now or _now()
    target.error_code = None
    target.safe_error = None
    if target.kind == SyncTargetKind.DISCOVERY.value and target.account_id is not None:
        from mail_core.mail.application.sync_plans import add_plan_targets_for_account

        add_plan_targets_for_account(
            session, plan_id=target.plan_id, account_id=target.account_id
        )
    return target.plan_id


def evaluate_open_targets(session: Session, *, limit: int = 500) -> dict[uuid.UUID, int]:
    """Satisfy open targets whose data criterion now holds.

    Returns ``{plan_id: satisfied_count}`` for callers that then refresh plans.
    Discovery targets expand their plan through the same transition, so a
    generation completed by patrol/another plan still grows this plan.
    """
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
            target.state = SyncTargetState.FAILED.value
            target.finished_at = now
            target.error_code = blocker
            target.safe_error = BLOCKER_MESSAGES[blocker]
            satisfied[target.plan_id] = satisfied.get(target.plan_id, 0) + 1
            continue
        if not target_criterion_met(session, target):
            continue
        mark_target_satisfied(session, target, now=now)
        satisfied[target.plan_id] = satisfied.get(target.plan_id, 0) + 1
    if rows:
        session.flush()
    return satisfied


def _busy_account_state(session: Session) -> tuple[set[uuid.UUID], dict[uuid.UUID, set[str]]]:
    """Accounts fully blocked, plus the active job keys that may be merged.

    A pending/claimed job whose dedupe key matches the candidate's next phase
    is not a lane conflict: admitting the target merely coalesces onto that
    real job instead of opening a second connection. Any other active job for
    the account blocks the lane. An open execution without a job cannot merge.
    """
    blocked_accounts: set[uuid.UUID] = set()
    active_job_keys: dict[uuid.UUID, set[str]] = {}
    for account_id, dedupe_key in session.execute(
        select(WorkerJob.account_id, WorkerJob.dedupe_key)
        .where(WorkerJob.status.in_((JobStatus.PENDING.value, JobStatus.CLAIMED.value)))
        .where(WorkerJob.job_type.in_(list(LEASE_JOB_TYPES)))
        .where(WorkerJob.account_id.is_not(None))
        .where(WorkerJob.dedupe_key.is_not(None))
    ).all():
        if isinstance(account_id, uuid.UUID) and dedupe_key:
            active_job_keys.setdefault(account_id, set()).add(str(dedupe_key))
    execution_rows = session.execute(
        select(SyncTarget.account_id, WorkerJob.dedupe_key, SyncExecution.job_id)
        .join(SyncExecution, SyncExecution.target_id == SyncTarget.id)
        .outerjoin(WorkerJob, WorkerJob.id == SyncExecution.job_id)
        .where(SyncExecution.outcome.in_(OPEN_EXECUTIONS))
        .where(SyncTarget.account_id.is_not(None))
    ).all()
    for account_id, dedupe_key, job_id in execution_rows:
        if not isinstance(account_id, uuid.UUID):
            continue
        if job_id is None:
            blocked_accounts.add(account_id)
        elif dedupe_key:
            active_job_keys.setdefault(account_id, set()).add(str(dedupe_key))
    return blocked_accounts, active_job_keys


def admit_sync_targets(
    session: Session,
    *,
    limit: int,
    allow_background: bool = True,
) -> int:
    """Admit up to ``limit`` queued targets as real worker executions.

    One target per account per call (the account lane), foreground before
    background. Execution jobs are deduplicated per account/folder/phase so a
    later admission coalesces onto the same real job instead of creating a
    second one.
    """
    if limit <= 0:
        return 0
    blocked_accounts, active_job_keys = _busy_account_state(session)
    order = (
        case((SyncTarget.priority_class == SyncPriorityClass.FOREGROUND.value, 0), else_=1),
        SyncPlan.created_at.asc(),
        SyncTarget.created_at.asc(),
        SyncTarget.id.asc(),
    )
    stmt = (
        select(SyncTarget, SyncPlan)
        .join(SyncPlan, SyncPlan.id == SyncTarget.plan_id)
        .where(SyncPlan.state.in_(ACTIVE_PLAN_STATES))
        .where(SyncTarget.state == SyncTargetState.QUEUED.value)
        .where(
            ~exists(
                select(SyncExecution.id)
                .where(SyncExecution.target_id == SyncTarget.id)
                .where(SyncExecution.outcome.in_(OPEN_EXECUTIONS))
            )
        )
        .order_by(*order)
        .limit(max(1, int(limit)) * 8)
    )
    rows = list(session.execute(stmt).all())
    if not rows:
        return 0

    admitted = 0
    used_accounts: set[uuid.UUID] = set()
    touched_plans: set[uuid.UUID] = set()
    now = _now()
    for target, plan in rows:
        if admitted >= limit:
            break
        if target.account_id is not None and target.account_id in used_accounts:
            continue
        if not allow_background and target.priority_class != SyncPriorityClass.FOREGROUND.value:
            continue
        if target.account_id is not None and target.account_id in blocked_accounts:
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
        from sqlalchemy import update

        transitioned = session.execute(
            update(SyncTarget)
            .where(SyncTarget.id == target.id, SyncTarget.state == SyncTargetState.QUEUED.value)
            .values(state=SyncTargetState.RUNNING.value)
            .execution_options(synchronize_session=False)
        )
        if int(getattr(transitioned, "rowcount", 0) or 0) == 0:
            # A concurrent convergence already made this target terminal.
            continue
        origin = (
            ExecutionOrigin.FOREGROUND
            if target.priority_class == SyncPriorityClass.FOREGROUND.value
            else ExecutionOrigin.BACKGROUND
        )
        payload = sync_job_payload(
            plan_id=plan.id,
            target_ids=[str(target.id)],
            folder_id=str(target.folder_id) if target.folder_id is not None else None,
        )
        job = enqueue_job(
            session,
            job_type=_PHASE_JOB[phase],
            execution_origin=origin,
            account_id=target.account_id,
            payload=payload,
            priority=_PHASE_PRIORITY.get(
                (target.priority_class, phase),
                _PHASE_PRIORITY[(SyncPriorityClass.FOREGROUND.value, phase)],
            ),
            dedupe_key=_dedupe_key(phase, target),
        )
        try:
            with session.begin_nested():
                session.add(
                    SyncExecution(
                        id=uuid.uuid4(),
                        target_id=target.id,
                        job_id=job.id,
                        phase=phase,
                        outcome=SyncExecutionOutcome.QUEUED.value,
                        detail={},
                        created_at=now,
                    )
                )
                session.flush()
        except IntegrityError:
            # Another admission won the open-execution slot for this target;
            # the job row is deduplicated, so nothing is lost.
            continue
        if target.account_id is not None:
            used_accounts.add(target.account_id)
        admitted += 1
    if admitted or touched_plans:
        session.flush()
    if touched_plans:
        from mail_core.sync.execution import refresh_plans

        refresh_plans(session, touched_plans)
    return admitted


def run_planner_pass(
    session: Session,
    *,
    limit: int,
    allow_background: bool = True,
) -> int:
    """One worker-tick planner pass: converge data-driven targets, then admit."""
    satisfied = evaluate_open_targets(session)
    if satisfied:
        from mail_core.sync.execution import refresh_plans

        refresh_plans(session, satisfied.keys())
    return admit_sync_targets(session, limit=limit, allow_background=allow_background)
