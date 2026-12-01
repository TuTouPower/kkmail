"""Sync plan application service: intent in, observable plan out (t113).

One user action becomes exactly one ``SyncPlan``. The plan owns ``SyncTarget``
rows resolved by :mod:`mail_core.mail.application.sync_scope`; a planner pass
later admits those targets as executions. There is no parent/child request
topology and no background child request.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from mail_core.mail.application.sync_scope import (
    canonical_scope,
    expand_targets_after_discovery,
    intent_priority_class,
    resolve_intent_targets,
)
from mail_core.mail.domain.enums import SyncPlanState, SyncTargetState
from mail_core.mail.storage.models import (
    AccountSyncActivity,
    SyncPlan,
    SyncTarget,
)

TRIGGERS = ("manual", "focus", "navigation", "initialization")
OPEN_PLAN_STATES = (SyncPlanState.QUEUED.value, SyncPlanState.RUNNING.value)


class SyncTargetErrorOut(BaseModel):
    target_id: str
    code: str
    safe_message: str | None = None


class SyncTargetOut(BaseModel):
    id: str
    account_id: str | None
    folder_id: str | None
    folder_role: str | None
    kind: str
    priority_class: str
    state: str
    error_code: str | None = None
    safe_message: str | None = None
    finished_at: str | None = None


class SyncPlanOut(BaseModel):
    id: str
    client_request_id: str
    mode: Literal["delta"]
    trigger: Literal["manual", "focus", "navigation", "initialization"]
    priority_class: Literal["foreground", "maintenance"]
    state: Literal["queued", "running", "complete", "failed", "cancelled"]
    intent: dict[str, Any]
    target_count: int
    queued_count: int
    running_count: int
    satisfied_count: int
    failed_count: int
    created_at: str
    finished_at: str | None = None
    zero_target_reason: str | None = None
    targets: list[SyncTargetOut] = Field(default_factory=list)
    errors: list[SyncTargetErrorOut] = Field(default_factory=list)


def _intent(*, scope: dict[str, Any], trigger: str, mode: str) -> dict[str, Any]:
    return {
        "mode": mode,
        "trigger": trigger,
        "priority_class": intent_priority_class(scope),
        "scope": scope,
    }


def _intent_matches(existing: SyncPlan, intent: dict[str, Any]) -> bool:
    return (
        existing.mode == intent["mode"]
        and existing.trigger == intent["trigger"]
        and existing.priority_class == intent["priority_class"]
        and (existing.intent or {}).get("scope") == intent["scope"]
    )


def _upsert_target(
    session: Session,
    *,
    plan: SyncPlan,
    spec,
    now: datetime,
    existing_keys: set[str],
) -> bool:
    if spec.target_key in existing_keys:
        return False
    existing_keys.add(spec.target_key)
    session.add(
        SyncTarget(
            id=uuid.uuid4(),
            plan_id=plan.id,
            account_id=spec.account_id,
            folder_id=spec.folder_id,
            folder_role=spec.folder_role,
            target_key=spec.target_key,
            kind=spec.kind,
            priority_class=spec.priority_class,
            state=SyncTargetState.QUEUED.value,
            requested_at=now,
            created_at=now,
        )
    )
    return True


def create_sync_plan(
    session: Session,
    *,
    client_request_id: str,
    trigger: str,
    scope: dict[str, Any],
    mode: str = "delta",
    initial_admission_limit: int = 0,
) -> tuple[SyncPlan, bool]:
    """Create (or idempotently return) a plan and admit its first wave.

    The same ``client_request_id`` with the same intent returns the existing
    plan; the same id with a different intent is a conflict. A concurrent
    insert is resolved by savepoint rollback and a re-read, never a 500.
    """
    if not 1 <= len(client_request_id) <= 64:
        raise ValueError("client_request_id must be between 1 and 64 characters")
    if trigger not in TRIGGERS:
        raise ValueError("unsupported sync trigger")
    canonical = canonical_scope(scope)
    intent = _intent(scope=canonical, trigger=trigger, mode=mode)

    existing = session.scalar(select(SyncPlan).where(SyncPlan.client_request_id == client_request_id))
    if existing is not None:
        if _intent_matches(existing, intent):
            return existing, False
        raise ValueError("client_request_id_conflict")

    targets, zero_reason = resolve_intent_targets(session, canonical)
    now = datetime.now(timezone.utc)
    plan_id = uuid.uuid4()
    plan = SyncPlan(
        id=plan_id,
        client_request_id=client_request_id,
        mode=mode,
        trigger=trigger,
        priority_class=intent["priority_class"],
        state=SyncPlanState.COMPLETE.value if not targets else SyncPlanState.QUEUED.value,
        intent=intent,
        zero_target_reason=zero_reason,
        created_at=now,
        finished_at=now if not targets else None,
    )
    try:
        with session.begin_nested():
            session.add(plan)
            session.flush()
            existing_keys = set(
                session.scalars(
                    select(SyncTarget.target_key).where(SyncTarget.plan_id == plan.id)
                ).all()
            )
            for spec in targets:
                _upsert_target(
                    session, plan=plan, spec=spec, now=now, existing_keys=existing_keys
                )
            session.flush()
    except IntegrityError:
        existing = session.scalar(select(SyncPlan).where(SyncPlan.client_request_id == client_request_id))
        if existing is None:
            raise
        if _intent_matches(existing, intent):
            return existing, False
        raise ValueError("client_request_id_conflict") from None

    if targets and initial_admission_limit > 0:
        from mail_core.sync.planner import admit_sync_targets

        admit_sync_targets(session, limit=initial_admission_limit, allow_background=False)
    return plan, True


def add_plan_targets_for_account(session: Session, *, plan_id: uuid.UUID, account_id: uuid.UUID) -> int:
    """Add the targets an active plan gains for an account after discovery."""
    plan = session.get(SyncPlan, plan_id)
    if plan is None or plan.state not in OPEN_PLAN_STATES:
        return 0
    specs = expand_targets_after_discovery(session, plan_intent=plan.intent or {}, account_id=account_id)
    if not specs:
        return 0
    now = datetime.now(timezone.utc)
    existing_keys = set(
        session.scalars(select(SyncTarget.target_key).where(SyncTarget.plan_id == plan.id)).all()
    )
    added = 0
    for spec in specs:
        if _upsert_target(
            session, plan=plan, spec=spec, now=now, existing_keys=existing_keys
        ):
            added += 1
    if added:
        session.flush()
    return added


def _target_out(target: SyncTarget) -> SyncTargetOut:
    return SyncTargetOut(
        id=str(target.id),
        account_id=str(target.account_id) if target.account_id else None,
        folder_id=str(target.folder_id) if target.folder_id else None,
        folder_role=target.folder_role,
        kind=target.kind,
        priority_class=target.priority_class,
        state=target.state,
        error_code=target.error_code,
        safe_message=target.safe_error,
        finished_at=target.finished_at.isoformat() if target.finished_at else None,
    )


def build_plan_report(session: Session, plan: SyncPlan) -> SyncPlanOut:
    targets = list(
        session.scalars(
            select(SyncTarget)
            .where(SyncTarget.plan_id == plan.id)
            .order_by(SyncTarget.created_at, SyncTarget.id)
        ).all()
    )
    return _plan_report(plan, targets)


def _plan_report(plan: SyncPlan, targets: list[SyncTarget]) -> SyncPlanOut:
    queued = sum(1 for t in targets if t.state == SyncTargetState.QUEUED.value)
    running = sum(1 for t in targets if t.state == SyncTargetState.RUNNING.value)
    satisfied = sum(1 for t in targets if t.state == SyncTargetState.SATISFIED.value)
    failed = sum(1 for t in targets if t.state == SyncTargetState.FAILED.value)
    errors = [
        SyncTargetErrorOut(
            target_id=str(t.id),
            code=t.error_code or "error",
            safe_message=t.safe_error,
        )
        for t in targets
        if t.state == SyncTargetState.FAILED.value
    ]
    return SyncPlanOut(
        id=str(plan.id),
        client_request_id=plan.client_request_id,
        mode=plan.mode,  # type: ignore[arg-type]
        trigger=plan.trigger,  # type: ignore[arg-type]
        priority_class=plan.priority_class,  # type: ignore[arg-type]
        state=plan.state,  # type: ignore[arg-type]
        intent=dict(plan.intent or {}),
        target_count=len(targets),
        queued_count=queued,
        running_count=running,
        satisfied_count=satisfied,
        failed_count=failed,
        created_at=plan.created_at.isoformat(),
        finished_at=plan.finished_at.isoformat() if plan.finished_at else None,
        zero_target_reason=plan.zero_target_reason,
        targets=[_target_out(t) for t in targets],
        errors=errors,
    )


def get_sync_plan_report(session: Session, plan_id: uuid.UUID) -> SyncPlanOut | None:
    plan = session.get(SyncPlan, plan_id)
    if plan is None:
        return None
    return build_plan_report(session, plan)


def list_sync_plans(
    session: Session,
    *,
    open_only: bool = True,
    limit: int = 50,
) -> list[SyncPlanOut]:
    stmt = select(SyncPlan)
    if open_only:
        stmt = stmt.where(SyncPlan.state.in_(OPEN_PLAN_STATES))
    capped = max(1, min(int(limit), 50))
    plans = list(
        session.scalars(
            stmt.order_by(SyncPlan.created_at.desc(), SyncPlan.id.desc()).limit(capped)
        ).all()
    )
    if not plans:
        return []
    targets_by_plan: dict[uuid.UUID, list[SyncTarget]] = {}
    for target in session.scalars(
        select(SyncTarget)
        .where(SyncTarget.plan_id.in_([plan.id for plan in plans]))
        .order_by(SyncTarget.created_at, SyncTarget.id)
    ).all():
        targets_by_plan.setdefault(target.plan_id, []).append(target)
    return [
        _plan_report(plan, targets_by_plan.get(plan.id, [])) for plan in plans
    ]


def record_account_activity(session: Session, account_ids: list[uuid.UUID], ttl_seconds: int = 45) -> None:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=ttl_seconds)
    for aid in account_ids:
        act = session.get(AccountSyncActivity, aid)
        if act is None:
            act = AccountSyncActivity(account_id=aid, last_foreground_at=now, expires_at=expires)
            session.add(act)
        else:
            act.last_foreground_at = now
            act.expires_at = expires
    session.flush()


__all__ = [
    "SyncPlanOut",
    "SyncTargetErrorOut",
    "SyncTargetOut",
    "add_plan_targets_for_account",
    "build_plan_report",
    "create_sync_plan",
    "get_sync_plan_report",
    "list_sync_plans",
    "record_account_activity",
]
