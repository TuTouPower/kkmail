"""In-memory sync plan tracking (t0243 replaces sync_plans/sync_targets tables).

The HTTP contract is unchanged: POST /api/mail/sync/intents creates a plan,
GET /api/mail/sync/plans/{id} reports it. Underneath, SyncPlanTracker holds
plans/targets in process memory and submits per-target tasks to the
AccountCoordinator; target completion is still decided by checkpoint data
watermarks, exactly as the former DB planner did.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from mail_core.mail.application.sync_scope import (
    canonical_scope,
    expand_targets_after_discovery,
    intent_priority_class,
    resolve_intent_targets,
)
from mail_core.mail.domain.enums import (
    ExecutionOrigin,
    JobType,
    OutboxEventType,
    SyncPlanState,
    SyncPriorityClass,
    SyncTargetKind,
    SyncTargetState,
)

TRIGGERS = ("manual", "focus", "navigation", "initialization")
OPEN_PLAN_STATES = (SyncPlanState.QUEUED.value, SyncPlanState.RUNNING.value)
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
BLOCKER_MESSAGES = {
    "account_deleted": "账户已删除，无法完成同步",
    "account_sync_disabled": "账户同步已停用，无法完成同步",
    "credential_invalid": "账户凭据无效，无法完成同步",
    "folder_deleted": "文件夹已删除，无法完成同步",
}
PHASE_DISCOVERY = "folder_discovery"
PHASE_METADATA = "metadata"
PHASE_DELTA = "delta"
PHASE_RECONCILE = "reconcile"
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


@dataclass
class TrackedTarget:
    id: uuid.UUID
    plan_id: uuid.UUID
    account_id: uuid.UUID | None
    folder_id: uuid.UUID | None
    folder_role: str | None
    kind: str
    priority_class: str
    target_key: str
    state: str = SyncTargetState.QUEUED.value
    phase: str | None = None
    error_code: str | None = None
    safe_error: str | None = None
    requested_at: datetime = field(default_factory=_now)
    created_at: datetime = field(default_factory=_now)
    finished_at: datetime | None = None
    discovery_satisfied: bool = False
    job_id: uuid.UUID | None = None


@dataclass
class TrackedPlan:
    id: uuid.UUID
    client_request_id: str
    mode: str
    trigger: str
    priority_class: str
    intent: dict[str, Any]
    state: str
    zero_target_reason: str | None = None
    created_at: datetime = field(default_factory=_now)
    finished_at: datetime | None = None
    targets: list[TrackedTarget] = field(default_factory=list)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _emit_plan_updated(session: Any, plan: TrackedPlan) -> None:
    from mail_core.realtime.events import emit_event

    emit_event(
        session,
        OutboxEventType.SYNC_PLAN_UPDATED.value,
        account_id=None,
        payload={"plan_id": str(plan.id), "state": plan.state, "mode": plan.mode},
    )


class SyncPlanTracker:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._plans: dict[uuid.UUID, TrackedPlan] = {}
        self._by_request: dict[str, uuid.UUID] = {}
        self._targets: dict[uuid.UUID, TrackedTarget] = {}

    def reset(self) -> None:
        with self._lock:
            self._plans.clear()
            self._by_request.clear()
            self._targets.clear()

    def get_plan(self, plan_id: uuid.UUID) -> TrackedPlan | None:
        with self._lock:
            return self._plans.get(plan_id)

    def get_target(self, target_id: uuid.UUID) -> TrackedTarget | None:
        with self._lock:
            return self._targets.get(target_id)

    def all_plans(self) -> list[TrackedPlan]:
        with self._lock:
            return sorted(self._plans.values(), key=lambda p: (p.created_at, p.id))

    # -- creation -----------------------------------------------------------
    def create(
        self,
        session: Session,
        *,
        client_request_id: str,
        trigger: str,
        scope: dict[str, Any],
        mode: str = "delta",
        admit: bool = True,
    ) -> tuple[TrackedPlan, bool]:
        if not 1 <= len(client_request_id) <= 64:
            raise ValueError("client_request_id must be between 1 and 64 characters")
        if trigger not in TRIGGERS:
            raise ValueError("unsupported sync trigger")
        canonical = canonical_scope(scope)
        intent = {
            "mode": mode,
            "trigger": trigger,
            "priority_class": intent_priority_class(canonical),
            "scope": canonical,
        }
        with self._lock:
            existing_id = self._by_request.get(client_request_id)
            if existing_id is not None:
                existing = self._plans[existing_id]
                if self._intent_matches(existing, intent):
                    return (existing, False)
                raise ValueError("client_request_id_conflict")
        targets, zero_reason = resolve_intent_targets(session, canonical)
        now = _now()
        plan = TrackedPlan(
            id=uuid.uuid4(),
            client_request_id=client_request_id,
            mode=mode,
            trigger=trigger,
            priority_class=intent["priority_class"],
            intent=intent,
            state=SyncPlanState.COMPLETE.value
            if not targets
            else SyncPlanState.QUEUED.value,
            zero_target_reason=zero_reason,
            created_at=now,
            finished_at=now if not targets else None,
        )
        with self._lock:
            # re-check under lock for concurrent same-request creation
            raced = self._by_request.get(client_request_id)
            if raced is not None:
                existing = self._plans[raced]
                if self._intent_matches(existing, intent):
                    return (existing, False)
                raise ValueError("client_request_id_conflict")
            self._plans[plan.id] = plan
            self._by_request[client_request_id] = plan.id
            for spec in targets:
                self._add_target_locked(plan, spec, now)
        if targets and admit:
            self.admit_plan(session, plan.id)
        return (plan, True)

    @staticmethod
    def _intent_matches(existing: TrackedPlan, intent: dict[str, Any]) -> bool:
        return (
            existing.mode == intent["mode"]
            and existing.trigger == intent["trigger"]
            and existing.priority_class == intent["priority_class"]
            and (existing.intent or {}).get("scope") == intent["scope"]
        )

    def _add_target_locked(
        self, plan: TrackedPlan, spec: Any, now: datetime
    ) -> TrackedTarget | None:
        if any(t.target_key == spec.target_key for t in plan.targets):
            return None
        target = TrackedTarget(
            id=uuid.uuid4(),
            plan_id=plan.id,
            account_id=spec.account_id,
            folder_id=spec.folder_id,
            folder_role=spec.folder_role,
            kind=spec.kind,
            priority_class=spec.priority_class,
            target_key=spec.target_key,
            requested_at=now,
            created_at=now,
        )
        plan.targets.append(target)
        self._targets[target.id] = target
        return target

    def add_targets_for_account(
        self, session: Session, *, plan_id: uuid.UUID, account_id: uuid.UUID
    ) -> int:
        with self._lock:
            plan = self._plans.get(plan_id)
            if plan is None or plan.state not in OPEN_PLAN_STATES:
                return 0
            intent = dict(plan.intent or {})
        specs = expand_targets_after_discovery(
            session, plan_intent=intent, account_id=account_id
        )
        now = _now()
        added = 0
        with self._lock:
            for spec in specs:
                if self._add_target_locked(plan, spec, now) is not None:
                    added += 1
        return added

    # -- criteria (former planner semantics over checkpoint watermarks) -----
    @staticmethod
    def _checkpoint(session: Session, target: TrackedTarget) -> Any | None:
        if target.account_id is None or target.folder_id is None:
            return None
        from mail_core.mail.storage.models import SyncCheckpoint

        return session.get(
            SyncCheckpoint,
            {"account_id": target.account_id, "folder_id": target.folder_id},
            populate_existing=True,
        )

    def target_blocker(self, session: Session, target: TrackedTarget) -> str | None:
        from mail_core.mail.domain.enums import (
            CredentialState,
            FolderRemoteState,
        )
        from mail_core.mail.storage.models import Account, Folder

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
            return (
                None
                if target.kind == SyncTargetKind.DISCOVERY.value
                else "folder_deleted"
            )
        folder = session.get(Folder, target.folder_id)
        if folder is None or folder.remote_state != FolderRemoteState.ACTIVE.value:
            return "folder_deleted"
        return None

    def target_criterion_met(self, session: Session, target: TrackedTarget) -> bool:
        if target.state in TERMINAL_TARGET_STATES:
            return target.state == SyncTargetState.SATISFIED.value
        if target.kind == SyncTargetKind.DISCOVERY.value:
            # Discovery has no SyncRun table anymore: satisfied when the
            # tracker recorded a successful discovery phase for this target.
            return bool(getattr(target, "discovery_satisfied", False))
        cp = self._checkpoint(session, target)
        if cp is None:
            return False
        if target.kind == SyncTargetKind.METADATA.value:
            reconciled = _aware(cp.last_reconciled_at)
            return (
                bool(cp.full_scan_complete)
                and reconciled is not None
                and reconciled >= _aware(target.requested_at)
            )
        if target.kind == SyncTargetKind.DELTA.value:
            settled = _aware(cp.last_delta_data_settled_at)
            return settled is not None and settled >= _aware(target.requested_at)
        return False

    def next_execution_phase(
        self, session: Session, target: TrackedTarget
    ) -> str | None:
        if target.kind == SyncTargetKind.DISCOVERY.value:
            return (
                None if self.target_criterion_met(session, target) else PHASE_DISCOVERY
            )
        if target.folder_id is None or target.account_id is None:
            return None
        cp = self._checkpoint(session, target)
        if target.kind == SyncTargetKind.METADATA.value:
            if cp is None or not bool(cp.full_scan_complete):
                return PHASE_METADATA
            reconciled = _aware(cp.last_reconciled_at)
            return (
                PHASE_RECONCILE
                if reconciled is None or reconciled < _aware(target.requested_at)
                else None
            )
        if target.kind == SyncTargetKind.DELTA.value:
            if cp is None or not bool(cp.full_scan_complete):
                return PHASE_METADATA
            return None if self.target_criterion_met(session, target) else PHASE_DELTA
        return None

    # -- admission / settlement ----------------------------------------------
    @staticmethod
    def _dedupe_key(phase: str, target: TrackedTarget) -> str:
        return (
            f"sync:{target.account_id}"
            if phase == PHASE_DISCOVERY
            else f"{phase}:{target.account_id}:{target.folder_id}"
        )

    def admit_target(self, session: Session, target: TrackedTarget) -> bool:
        """Evaluate one target and submit its next phase task when needed."""
        from mail_core.sync.context import sync_job_payload
        from mail_core.sync.jobs import enqueue_job

        if target.state in TERMINAL_TARGET_STATES:
            return False
        blocker = self.target_blocker(session, target)
        if blocker is not None:
            self._fail_target(target, blocker, BLOCKER_MESSAGES[blocker])
            return False
        if self.target_criterion_met(session, target):
            self._satisfy_target(session, target)
            return False
        phase = self.next_execution_phase(session, target)
        if phase is None:
            return False
        with self._lock:
            plan = self._plans.get(target.plan_id)
        if plan is None:
            return False
        origin = (
            ExecutionOrigin.FOREGROUND
            if target.priority_class == SyncPriorityClass.FOREGROUND.value
            else ExecutionOrigin.BACKGROUND
        )
        task = enqueue_job(
            session,
            job_type=_PHASE_JOB[phase],
            execution_origin=origin,
            account_id=target.account_id,
            payload=sync_job_payload(
                plan_id=plan.id,
                target_ids=[str(target.id)],
                folder_id=str(target.folder_id)
                if target.folder_id is not None
                else None,
            ),
            priority=_PHASE_PRIORITY.get((target.priority_class, phase), 20),
            dedupe_key=self._dedupe_key(phase, target),
        )
        target.phase = phase
        # Plan/target become "running" only when a coordinator claims the
        # task (bind_executions_for_job), matching the former planner wave.
        target.job_id = getattr(task, "id", None)
        return True

    def bind_task(self, task: Any) -> None:
        payload = getattr(task, "payload", None)
        if not isinstance(payload, dict):
            return
        raw_ids = payload.get("target_ids")
        if not isinstance(raw_ids, list):
            return
        from mail_core.sync.execution import execution_phase_for_job

        phase = execution_phase_for_job(task)
        with self._lock:
            for raw in raw_ids:
                try:
                    tid = uuid.UUID(str(raw))
                except (ValueError, TypeError):
                    continue
                target = self._targets.get(tid)
                if target is not None and target.state not in TERMINAL_TARGET_STATES:
                    target.state = SyncTargetState.RUNNING.value
                    target.phase = phase
                    target.job_id = getattr(task, "id", None)
            plan_ids = {
                self._targets[uuid.UUID(str(r))].plan_id
                for r in raw_ids
                if str(r) in {str(t.id) for t in self._targets.values()}
            }
        for plan_id in plan_ids:
            with self._lock:
                plan = self._plans.get(plan_id)
            if plan is not None:
                # refresh without a DB session for event emission: plan state
                # derivation only needs target states; emit via dispatcher directly.
                targets = list(plan.targets)
                if not targets or all(
                    t.state == SyncTargetState.SATISFIED.value for t in targets
                ):
                    new_state = SyncPlanState.COMPLETE.value
                elif any(
                    t.state == SyncTargetState.RUNNING.value
                    or t.state in TERMINAL_TARGET_STATES
                    for t in targets
                ):
                    new_state = SyncPlanState.RUNNING.value
                elif any(
                    t.state
                    in (SyncTargetState.QUEUED.value, SyncTargetState.RUNNING.value)
                    for t in targets
                ):
                    new_state = (
                        SyncPlanState.QUEUED.value
                        if not any(
                            t.state == SyncTargetState.RUNNING.value for t in targets
                        )
                        else SyncPlanState.RUNNING.value
                    )
                else:
                    new_state = SyncPlanState.COMPLETE.value
                if plan.state != new_state:
                    plan.state = new_state
                    plan.finished_at = (
                        _now() if new_state in TERMINAL_PLAN_STATES else None
                    )
                    from mail_core.realtime.events import publish_now

                    publish_now(
                        OutboxEventType.SYNC_PLAN_UPDATED.value,
                        account_id=None,
                        payload={
                            "plan_id": str(plan.id),
                            "state": plan.state,
                            "mode": plan.mode,
                        },
                    )

    def admit_plan(self, session: Session, plan_id: uuid.UUID) -> int:
        with self._lock:
            plan = self._plans.get(plan_id)
            if plan is None or plan.state in TERMINAL_PLAN_STATES:
                return 0
            targets = list(plan.targets)
        admitted = 0
        for target in targets:
            if self.admit_target(session, target):
                admitted += 1
        self.refresh_plan(session, plan)
        return admitted

    def _fail_target(self, target: TrackedTarget, code: str, message: str) -> None:
        target.job_id = None
        target.state = SyncTargetState.FAILED.value
        target.phase = None
        target.error_code = code
        target.safe_error = message[:500]
        target.finished_at = _now()

    def _satisfy_target(self, session: Session, target: TrackedTarget) -> None:
        target.job_id = None
        target.state = SyncTargetState.SATISFIED.value
        target.phase = None
        target.finished_at = _now()
        target.error_code = None
        target.safe_error = None
        if (
            target.kind == SyncTargetKind.DISCOVERY.value
            and target.account_id is not None
        ):
            # Expanded targets are admitted immediately (the planner wave
            # still owns re-admission of pre-existing queued targets).
            with self._lock:
                _before = (
                    {t.id for t in self._plans[target.plan_id].targets}
                    if target.plan_id in self._plans
                    else set()
                )
            self.add_targets_for_account(
                session, plan_id=target.plan_id, account_id=target.account_id
            )
            with self._lock:
                _plan = self._plans.get(target.plan_id)
                _new_targets = (
                    [t for t in _plan.targets if t.id not in _before] if _plan else []
                )
            for _new in _new_targets:
                self.admit_target(session, _new)

    def on_task_finished(
        self,
        session: Session,
        task: Any,
        *,
        outcome: str,
        result: dict[str, Any] | None = None,
    ) -> None:
        payload = getattr(task, "payload", None)
        if not isinstance(payload, dict):
            return
        raw_ids = payload.get("target_ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            return
        plan_ids: set[uuid.UUID] = set()
        for raw in raw_ids:
            try:
                tid = uuid.UUID(str(raw))
            except (ValueError, TypeError):
                continue
            with self._lock:
                target = self._targets.get(tid)
            if target is None or target.state in TERMINAL_TARGET_STATES:
                continue
            plan_ids.add(target.plan_id)
            blocker = self.target_blocker(session, target)
            if blocker is not None:
                self._fail_target(target, blocker, BLOCKER_MESSAGES[blocker])
                continue
            if outcome == "ok" and target.kind == SyncTargetKind.DISCOVERY.value:
                target.discovery_satisfied = True
            if self.target_criterion_met(session, target):
                self._satisfy_target(session, target)
                continue
            if outcome == "failed":
                code = "sync_failed"
                message = "同步失败，请稍后重试"
                if isinstance(result, dict):
                    code = str(result.get("error_code") or code)
                    message = str(
                        result.get("safe_error") or result.get("error") or message
                    )
                self._fail_target(target, code, message)
                continue
            # Settlement leaves the target queued; the planner wave (or the
            # rescheduled job itself, for deferred outcomes) owns re-admission.
            target.state = SyncTargetState.QUEUED.value
            target.phase = None
            target.job_id = None
        for plan_id in plan_ids:
            with self._lock:
                plan = self._plans.get(plan_id)
            if plan is not None:
                self.refresh_plan(session, plan)

    def fail_open(
        self,
        *,
        account_id: uuid.UUID | None = None,
        folder_id: uuid.UUID | None = None,
        error_code: str,
        safe_error: str,
    ) -> set[uuid.UUID]:
        plan_ids: set[uuid.UUID] = set()
        with self._lock:
            for target in self._targets.values():
                if target.state in TERMINAL_TARGET_STATES:
                    continue
                if account_id is not None and target.account_id != account_id:
                    continue
                if folder_id is not None and target.folder_id != folder_id:
                    continue
                self._fail_target(target, error_code, safe_error)
                plan_ids.add(target.plan_id)
        return plan_ids

    def refresh_plan(self, session: Any, plan: TrackedPlan) -> None:
        with self._lock:
            targets = list(plan.targets)
            if not targets or all(
                t.state == SyncTargetState.SATISFIED.value for t in targets
            ):
                new_state = SyncPlanState.COMPLETE.value
            elif any(
                t.state in (SyncTargetState.QUEUED.value, SyncTargetState.RUNNING.value)
                for t in targets
            ):
                new_state = (
                    SyncPlanState.RUNNING.value
                    if any(
                        t.state == SyncTargetState.RUNNING.value
                        or t.state in TERMINAL_TARGET_STATES
                        for t in targets
                    )
                    else SyncPlanState.QUEUED.value
                )
            elif any(t.state == SyncTargetState.FAILED.value for t in targets):
                new_state = SyncPlanState.FAILED.value
            elif any(t.state == SyncTargetState.CANCELLED.value for t in targets):
                new_state = SyncPlanState.CANCELLED.value
            else:
                new_state = SyncPlanState.COMPLETE.value
            if plan.state == new_state:
                return
            plan.state = new_state
            plan.finished_at = _now() if new_state in TERMINAL_PLAN_STATES else None
        _emit_plan_updated(session, plan)

    def evaluate_open(self, session: Session) -> dict[uuid.UUID, int]:
        """Converge open targets whose watermarks already satisfy them (or blockers)."""
        converged: dict[uuid.UUID, int] = {}
        with self._lock:
            plans = list(self._plans.values())
        for plan in plans:
            if plan.state in TERMINAL_PLAN_STATES:
                continue
            before = {t.id: t.state for t in plan.targets}
            for target in list(plan.targets):
                if target.state in TERMINAL_TARGET_STATES:
                    continue
                blocker = self.target_blocker(session, target)
                if blocker is not None:
                    self._fail_target(target, blocker, BLOCKER_MESSAGES[blocker])
                elif self.target_criterion_met(session, target):
                    self._satisfy_target(session, target)
            changed = sum(1 for t in plan.targets if t.state != before.get(t.id))
            if changed:
                converged[plan.id] = changed
                self.refresh_plan(session, plan)
        return converged

    # -- reporting ------------------------------------------------------------
    @staticmethod
    def _target_out(t: TrackedTarget) -> SyncTargetOut:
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

    def report(self, plan: TrackedPlan) -> SyncPlanOut:
        with self._lock:
            targets = sorted(plan.targets, key=lambda t: (t.created_at, t.id))
            snapshot = TrackedPlan(
                id=plan.id,
                client_request_id=plan.client_request_id,
                mode=plan.mode,
                trigger=plan.trigger,
                priority_class=plan.priority_class,
                intent=dict(plan.intent or {}),
                state=plan.state,
                zero_target_reason=plan.zero_target_reason,
                created_at=plan.created_at,
                finished_at=plan.finished_at,
                targets=list(targets),
            )
        return SyncPlanOut(
            id=str(snapshot.id),
            client_request_id=snapshot.client_request_id,
            mode=snapshot.mode,  # type: ignore[arg-type]
            trigger=snapshot.trigger,  # type: ignore[arg-type]
            priority_class=snapshot.priority_class,  # type: ignore[arg-type]
            state=snapshot.state,  # type: ignore[arg-type]
            intent=dict(snapshot.intent or {}),
            target_count=len(targets),
            queued_count=sum(
                1 for t in targets if t.state == SyncTargetState.QUEUED.value
            ),
            running_count=sum(
                1 for t in targets if t.state == SyncTargetState.RUNNING.value
            ),
            satisfied_count=sum(
                1 for t in targets if t.state == SyncTargetState.SATISFIED.value
            ),
            failed_count=sum(
                1 for t in targets if t.state == SyncTargetState.FAILED.value
            ),
            created_at=snapshot.created_at.isoformat(),
            finished_at=snapshot.finished_at.isoformat()
            if snapshot.finished_at
            else None,
            zero_target_reason=snapshot.zero_target_reason,
            targets=[self._target_out(t) for t in targets],
            errors=[
                SyncTargetErrorOut(
                    target_id=str(t.id),
                    code=t.error_code or "error",
                    safe_message=t.safe_error,
                )
                for t in targets
                if t.state == SyncTargetState.FAILED.value
            ],
        )


_tracker = SyncPlanTracker()


def get_sync_plan_tracker() -> SyncPlanTracker:
    return _tracker


def reset_sync_plan_tracker_for_tests() -> None:
    _tracker.reset()


def create_sync_plan(
    session: Session,
    *,
    client_request_id: str,
    trigger: str,
    scope: dict[str, Any],
    mode: str = "delta",
    initial_admission_limit: int = 0,
) -> tuple[TrackedPlan, bool]:
    plan, created = _tracker.create(
        session,
        client_request_id=client_request_id,
        trigger=trigger,
        scope=scope,
        mode=mode,
        admit=False,
    )
    if created and plan.targets and initial_admission_limit > 0:
        from mail_core.sync.planner import admit_sync_targets

        admit_sync_targets(
            session, limit=initial_admission_limit, allow_background=False
        )
    return plan, created


def build_plan_report(session: Session, plan: TrackedPlan) -> SyncPlanOut:
    return _tracker.report(plan)


def get_sync_plan_report(session: Session, plan_id: uuid.UUID) -> SyncPlanOut | None:
    plan = _tracker.get_plan(plan_id)
    return _tracker.report(plan) if plan is not None else None


def list_sync_plans(
    session: Session, *, open_only: bool = True, limit: int = 50
) -> list[SyncPlanOut]:
    plans = _tracker.all_plans()
    if open_only:
        plans = [p for p in plans if p.state in OPEN_PLAN_STATES]
    plans = sorted(plans, key=lambda p: (p.created_at, p.id), reverse=True)
    return [_tracker.report(p) for p in plans[: max(1, min(int(limit), 50))]]
