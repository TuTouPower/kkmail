"""Sync planner wave admission over the in-memory tracker (t0243).

Preserves the former DB planner's wave semantics for callers/tests:
foreground targets first, at most ``limit`` admissions, at most one target
per account per wave, and background targets skipped when not allowed.
Submission itself goes through SyncPlanTracker.admit_target.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from mail_core.mail.application.sync_plans import get_sync_plan_tracker
from mail_core.mail.domain.enums import SyncPriorityClass

PHASE_DISCOVERY = "folder_discovery"
PHASE_METADATA = "metadata"
PHASE_DELTA = "delta"
PHASE_RECONCILE = "reconcile"
TERMINAL_TARGET_STATES = ("satisfied", "failed", "cancelled")
ACTIVE_PLAN_STATES = ("queued", "running")
BLOCKER_MESSAGES = {
    "account_deleted": "账户已删除，无法完成同步",
    "account_sync_disabled": "账户同步已停用，无法完成同步",
    "credential_invalid": "账户凭据无效，无法完成同步",
    "folder_deleted": "文件夹已删除，无法完成同步",
}


def target_blocker(session: Session, target) -> str | None:
    return get_sync_plan_tracker().target_blocker(session, target)


def target_criterion_met(session: Session, target) -> bool:
    return get_sync_plan_tracker().target_criterion_met(session, target)


def next_execution_phase(session: Session, target) -> str | None:
    return get_sync_plan_tracker().next_execution_phase(session, target)


def admit_sync_targets(
    session: Session, *, limit: int, allow_background: bool = True
) -> int:
    if limit <= 0:
        return 0
    tracker = get_sync_plan_tracker()
    from mail_core.sync.coordinator import get_coordinator_pool

    pool = get_coordinator_pool()
    candidates: list[tuple[int, object, object]] = []
    for plan in tracker.all_plans():
        if plan.state not in ACTIVE_PLAN_STATES:
            continue
        for target in list(plan.targets):
            rank = (
                0 if target.priority_class == SyncPriorityClass.FOREGROUND.value else 1
            )
            candidates.append((rank, plan, target))
    candidates.sort(
        key=lambda item: (item[0], item[1].created_at, item[2].created_at, item[2].id)  # type: ignore[attr-defined]
    )
    admitted = 0
    used_accounts: set[uuid.UUID] = set()
    touched_plans: set[uuid.UUID] = set()
    for _rank, plan, target in candidates:
        if admitted >= limit:
            break
        if target.state in TERMINAL_TARGET_STATES or target.state == "running":
            continue
        if (
            not allow_background
            and target.priority_class != SyncPriorityClass.FOREGROUND.value
        ):
            continue
        if target.account_id is not None and target.account_id in used_accounts:
            continue
        # admit_target/enqueue_job coalesces into an active dedupe task when
        # one exists (merging target_ids); merges do not consume wave budget.
        _phase = next_execution_phase(session, target)  # type: ignore[arg-type]
        _merged = False
        if _phase is not None and target.account_id is not None:
            _dedupe = tracker._dedupe_key(_phase, target)  # noqa: SLF001
            _active = pool.get_active_by_dedupe(_dedupe)
            _merged = (
                _active is not None and getattr(target, "job_id", None) == _active.id
            )
        if tracker.admit_target(session, target):  # type: ignore[arg-type]
            touched_plans.add(plan.id)  # type: ignore[attr-defined]
            if _merged:
                continue
            admitted += 1
            if target.account_id is not None:  # type: ignore[attr-defined]
                used_accounts.add(target.account_id)  # type: ignore[attr-defined]
        elif target.state in TERMINAL_TARGET_STATES:  # type: ignore[attr-defined]
            touched_plans.add(plan.id)  # type: ignore[attr-defined]
    for plan_id in touched_plans:
        tracked = tracker.get_plan(plan_id)
        if tracked is not None:
            tracker.refresh_plan(session, tracked)
    return admitted


def evaluate_open_targets(session: Session, *, limit: int = 500) -> dict:
    tracker = get_sync_plan_tracker()
    return tracker.evaluate_open(session)


def run_planner_pass(
    session: Session, *, limit: int, allow_background: bool = True
) -> int:
    tracker = get_sync_plan_tracker()
    tracker.evaluate_open(session)
    return admit_sync_targets(session, limit=limit, allow_background=allow_background)
