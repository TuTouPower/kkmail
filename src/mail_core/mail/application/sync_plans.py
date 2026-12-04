"""Sync plan application service: one user intent -> one observable SyncPlan."""

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timezone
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
from mail_core.mail.storage.models import SyncPlan, SyncTarget

TRIGGERS = ("manual", "focus", "navigation", "initialization")
OPEN_PLAN_STATES = (SyncPlanState.QUEUED.value, SyncPlanState.RUNNING.value)

_activity_lock = threading.Lock()
_foreground_activity_until: dict[uuid.UUID, float] = {}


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
    return {"mode": mode, "trigger": trigger, "priority_class": intent_priority_class(scope), "scope": scope}


def _intent_matches(existing: SyncPlan, intent: dict[str, Any]) -> bool:
    return (
        existing.mode == intent["mode"]
        and existing.trigger == intent["trigger"]
        and existing.priority_class == intent["priority_class"]
        and (existing.intent or {}).get("scope") == intent["scope"]
    )


def _upsert_target(session: Session, *, plan: SyncPlan, spec: Any, now: datetime, existing_keys: set[str]) -> bool:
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
    plan = SyncPlan(
        id=uuid.uuid4(),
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
            existing_keys = set(session.scalars(select(SyncTarget.target_key).where(SyncTarget.plan_id == plan.id)).all())
            for spec in targets:
                _upsert_target(session, plan=plan, spec=spec, now=now, existing_keys=existing_keys)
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
    plan = session.get(SyncPlan, plan_id)
    if plan is None or plan.state not in OPEN_PLAN_STATES:
        return 0
    specs = expand_targets_after_discovery(session, plan_intent=plan.intent or {}, account_id=account_id)
    if not specs:
        return 0
    now = datetime.now(timezone.utc)
    existing_keys = set(session.scalars(select(SyncTarget.target_key).where(SyncTarget.plan_id == plan.id)).all())
    added = sum(1 for spec in specs if _upsert_target(session, plan=plan, spec=spec, now=now, existing_keys=existing_keys))
    if added:
        session.flush()
    return added


def _target_out(t: SyncTarget) -> SyncTargetOut:
    return SyncTargetOut(
        id=str(t.id),
        account_id=str(t.account_id) if t.account_id else None,
        folder_id=str(t.folder_id) if t.folder_id else None,
        folder_role=t.folder_role,
        kind=t.kind,
        priority_class=t.priority_class,
        state=t.state,
        error_code=t.error_code,
        safe_message=t.safe_error,
        finished_at=t.finished_at.isoformat() if t.finished_at else None,
    )


def _plan_report(plan: SyncPlan, targets: list[SyncTarget]) -> SyncPlanOut:
    return SyncPlanOut(
        id=str(plan.id),
        client_request_id=plan.client_request_id,
        mode=plan.mode,  # type: ignore[arg-type]
        trigger=plan.trigger,  # type: ignore[arg-type]
        priority_class=plan.priority_class,  # type: ignore[arg-type]
        state=plan.state,  # type: ignore[arg-type]
        intent=dict(plan.intent or {}),
        target_count=len(targets),
        queued_count=sum(1 for t in targets if t.state == SyncTargetState.QUEUED.value),
        running_count=sum(1 for t in targets if t.state == SyncTargetState.RUNNING.value),
        satisfied_count=sum(1 for t in targets if t.state == SyncTargetState.SATISFIED.value),
        failed_count=sum(1 for t in targets if t.state == SyncTargetState.FAILED.value),
        created_at=plan.created_at.isoformat(),
        finished_at=plan.finished_at.isoformat() if plan.finished_at else None,
        zero_target_reason=plan.zero_target_reason,
        targets=[_target_out(t) for t in targets],
        errors=[
            SyncTargetErrorOut(target_id=str(t.id), code=t.error_code or "error", safe_message=t.safe_error)
            for t in targets
            if t.state == SyncTargetState.FAILED.value
        ],
    )


def build_plan_report(session: Session, plan: SyncPlan) -> SyncPlanOut:
    targets = list(
        session.scalars(select(SyncTarget).where(SyncTarget.plan_id == plan.id).order_by(SyncTarget.created_at, SyncTarget.id)).all()
    )
    return _plan_report(plan, targets)


def get_sync_plan_report(session: Session, plan_id: uuid.UUID) -> SyncPlanOut | None:
    plan = session.get(SyncPlan, plan_id)
    return build_plan_report(session, plan) if plan is not None else None


def list_sync_plans(session: Session, *, open_only: bool = True, limit: int = 50) -> list[SyncPlanOut]:
    stmt = select(SyncPlan)
    if open_only:
        stmt = stmt.where(SyncPlan.state.in_(OPEN_PLAN_STATES))
    plans = list(session.scalars(stmt.order_by(SyncPlan.created_at.desc(), SyncPlan.id.desc()).limit(max(1, min(int(limit), 50)))).all())
    if not plans:
        return []
    targets_by_plan: dict[uuid.UUID, list[SyncTarget]] = {}
    for t in session.scalars(select(SyncTarget).where(SyncTarget.plan_id.in_([p.id for p in plans])).order_by(SyncTarget.created_at, SyncTarget.id)).all():
        targets_by_plan.setdefault(t.plan_id, []).append(t)
    return [_plan_report(p, targets_by_plan.get(p.id, [])) for p in plans]


def record_account_activity(_session: Session, account_ids: list[uuid.UUID], ttl_seconds: int = 45) -> None:
    now_mono = time.monotonic()
    expires = now_mono + max(1, int(ttl_seconds))
    with _activity_lock:
        for aid in account_ids:
            _foreground_activity_until[aid] = expires
        stale = [k for k, v in _foreground_activity_until.items() if v <= now_mono]
        for k in stale:
            _foreground_activity_until.pop(k, None)


def is_account_foreground_active(account_id: uuid.UUID) -> bool:
    with _activity_lock:
        return _foreground_activity_until.get(account_id, 0.0) > time.monotonic()
