"""Real handle/complete/fail paths settle plan targets by data state (folded onto SyncTarget)."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from mail_core.sync.coordinator import CoordinatorTask, get_coordinator_pool
from mail_core.db.session import get_session_factory
from mail_core.mail.application.sync_plans import TrackedPlan, TrackedTarget, create_sync_plan, get_sync_plan_report, get_sync_plan_tracker
from mail_core.mail.domain.enums import JobStatus, JobType
from mail_core.mail.storage.models import Account, Folder, SyncCheckpoint
from mail_core.providers.base import DeltaPage
from mail_core.sync.jobs import claim_jobs, fail_job
from mail_core.worker.handlers import handle_job

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)

WORKER = "w-t113"


def _seed_account_folder(*, full_scan_complete: bool = True, cursor: dict | None = None):
    Session = get_session_factory()
    with Session() as session:
        account = Account(email=f"t113-{uuid.uuid4().hex[:8]}@example.com", provider="imap", sync_enabled=True)
        session.add(account)
        session.flush()
        folder = Folder(account_id=account.id, remote_id="INBOX", name="INBOX", role="inbox")
        session.add(folder)
        session.flush()
        session.add(
            SyncCheckpoint(
                account_id=account.id,
                folder_id=folder.id,
                cursor=cursor if cursor is not None else {"uid_next": 500},
                uidvalidity=7,
                full_scan_complete=full_scan_complete,
            )
        )
        session.commit()
        return account.id, folder.id


def _create_folder_plan(account_id, folder_id):
    Session = get_session_factory()
    with Session() as session:
        plan, created = create_sync_plan(
            session,
            client_request_id=f"t113-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "folder", "folder_id": str(folder_id)},
        )
        from mail_core.sync.planner import admit_sync_targets

        admit_sync_targets(session, limit=1)
        session.commit()
        assert created
        return plan.id


def _report(plan_id):
    Session = get_session_factory()
    with Session() as session:
        return get_sync_plan_report(session, plan_id)


def _claim_one(job_type: str, account_id: uuid.UUID) -> uuid.UUID:
    Session = get_session_factory()
    with Session() as session:
        jobs = claim_jobs(session, worker_id=WORKER, limit=1, job_types=[job_type], account_id=account_id)
        assert jobs
        job_id = jobs[0].id
        session.commit()
        return job_id


def _run_job(job_id) -> bool:
    Session = get_session_factory()
    with Session() as session:
        job = get_coordinator_pool().get(job_id)
        assert job is not None
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr("mail_core.worker.handlers.get_credential_store", lambda: object())
            ok = handle_job(session, job, worker_id=WORKER)
        session.commit()
        return ok


class _DeltaProvider:
    def delta_changes(self, _remote_id, _cursor):
        return DeltaPage(changes=[], next_cursor={"uid_next": 501}, exhausted=True)


class _PageProvider:
    def fetch_metadata_page(self, _remote_id, _cursor):
        from mail_core.providers.base import MetadataPage

        return MetadataPage(items=[], next_cursor={"uid_next": 502}, exhausted=True)


def test_plan_completes_only_after_delta_watermark_lands():
    account_id, folder_id = _seed_account_folder()
    plan_id = _create_folder_plan(account_id, folder_id)
    assert _report(plan_id).state == "queued"

    job_id = _claim_one(JobType.SYNC_FOLDER_DELTA.value, account_id)
    running = _report(plan_id)
    assert running.state == "running"
    assert running.running_count == 1

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("mail_core.sync.delta.build_provider", lambda *a, **k: _DeltaProvider())
        assert _run_job(job_id) is True

    report = _report(plan_id)
    assert report.state == "complete"
    assert report.satisfied_count == 1
    assert report.finished_at is not None

    _tracker = get_sync_plan_tracker()
    _plan = _tracker.get_plan(plan_id)
    target = _plan.targets[0] if _plan and _plan.targets else None
    assert target is not None and target.state == "satisfied" and target.job_id is None
    from mail_core.realtime.dispatcher import get_dispatcher

    _rows = get_dispatcher().fetch_since(after_seq=0, limit=1000) or []
    assert any(
        item.event_type == "sync.plan_updated" and item.payload.get("plan_id") == str(plan_id) and item.payload.get("state") == "complete"
        for _seq, item in _rows
    )


def test_shared_deduplicated_job_serves_two_plans():
    account_id, folder_id = _seed_account_folder()
    first = _create_folder_plan(account_id, folder_id)
    second = _create_folder_plan(account_id, folder_id)

    Session = get_session_factory()
    with Session() as session:
        jobs = list([t for t in get_coordinator_pool().snapshot() if t.job_type == JobType.SYNC_FOLDER_DELTA.value])
        assert len(jobs) == 1
        target_ids = set(jobs[0].payload.get("target_ids") or [])
        _tracker = get_sync_plan_tracker()
        targets = [t for pid in (first, second) for t in _tracker.get_plan(pid).targets]
        assert {str(t.id) for t in targets} == target_ids

    job_id = _claim_one(JobType.SYNC_FOLDER_DELTA.value, account_id)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("mail_core.sync.delta.build_provider", lambda *a, **k: _DeltaProvider())
        assert _run_job(job_id) is True

    assert _report(first).state == "complete"
    assert _report(second).state == "complete"


def test_terminal_failure_fails_plan_with_readable_message():
    account_id, folder_id = _seed_account_folder()
    plan_id = _create_folder_plan(account_id, folder_id)
    job_id = _claim_one(JobType.SYNC_FOLDER_DELTA.value, account_id)

    Session = get_session_factory()
    with Session() as session:
        job = get_coordinator_pool().get(job_id)
        fail_job(session, job, "provider exploded", worker_id=WORKER, max_attempts=1)
        session.commit()

    report = _report(plan_id)
    assert report.state == "failed"
    assert report.failed_count == 1
    assert report.errors
    assert all(error.safe_message for error in report.errors)
    assert all("no longer exists" not in (error.safe_message or "").lower() for error in report.errors)


def test_transient_failure_defers_and_planner_reschedules():
    account_id, folder_id = _seed_account_folder()
    plan_id = _create_folder_plan(account_id, folder_id)
    job_id = _claim_one(JobType.SYNC_FOLDER_DELTA.value, account_id)

    Session = get_session_factory()
    with Session() as session:
        job = get_coordinator_pool().get(job_id)
        fail_job(session, job, "transient provider error", worker_id=WORKER, max_attempts=5)
        session.commit()

    report = _report(plan_id)
    assert report.state in ("queued", "running")
    assert report.failed_count == 0
    _plan = get_sync_plan_tracker().get_plan(plan_id)
    target = _plan.targets[0] if _plan and _plan.targets else None
    assert target is not None and target.state == "queued" and target.job_id is None

    with Session() as session:
        due = datetime.now(timezone.utc) + timedelta(seconds=5)
        claimed = claim_jobs(session, worker_id=WORKER, limit=1, job_types=[JobType.SYNC_FOLDER_DELTA.value], account_id=account_id, now=due)
        assert claimed and claimed[0].id == job_id
        session.commit()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("mail_core.sync.delta.build_provider", lambda *a, **k: _DeltaProvider())
        assert _run_job(job_id) is True
    assert _report(plan_id).state == "complete"


def test_metadata_target_requires_baseline_and_reconcile():
    account_id, folder_id = _seed_account_folder(full_scan_complete=False)
    plan_id = _create_folder_plan(account_id, folder_id)
    assert _report(plan_id).targets[0].kind == "metadata"

    job_id = _claim_one(JobType.SYNC_FOLDER_METADATA.value, account_id)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("mail_core.sync.engine.build_provider", lambda *a, **k: _PageProvider())
        assert _run_job(job_id) is True

    report = _report(plan_id)
    assert report.state in ("queued", "running")
    assert report.satisfied_count == 0

    Session = get_session_factory()
    with Session() as session:
        cp = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})
        assert cp is not None and cp.full_scan_complete is True
        cp.last_reconciled_at = datetime.now(timezone.utc)
        session.commit()

    from mail_core.sync.execution import refresh_plans
    from mail_core.sync.planner import evaluate_open_targets

    with Session() as session:
        satisfied = evaluate_open_targets(session)
        assert sum(satisfied.values()) >= 1
        refresh_plans(session, satisfied.keys())
        session.commit()
    assert _report(plan_id).state == "complete"


def _seed_outcome_case(account_id, folder_id, tag: str):
    Session = get_session_factory()
    now = datetime.now(timezone.utc)
    with Session() as session:
        _tracker = get_sync_plan_tracker()
        plan = TrackedPlan(
            id=uuid.uuid4(),
            client_request_id=f"outcome-{tag}-{uuid.uuid4().hex}",
            mode="delta",
            trigger="manual",
            priority_class="foreground",
            state="running",
            intent={},
            created_at=now,
        )
        target = TrackedTarget(
            id=uuid.uuid4(),
            plan_id=plan.id,
            account_id=account_id,
            folder_id=folder_id,
            folder_role="inbox",
            target_key=f"outcome:{tag}:{folder_id}",
            kind="delta",
            priority_class="foreground",
            state="running",
            requested_at=now,
            created_at=now,
        )
        plan.targets.append(target)
        _tracker._plans[plan.id] = plan
        _tracker._by_request[plan.client_request_id] = plan.id
        _tracker._targets[target.id] = target
        job = CoordinatorTask(
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            account_id=account_id,
            execution_origin="foreground",
            status=JobStatus.CLAIMED.value,
            locked_by=WORKER,
            payload={"folder_id": str(folder_id), "target_ids": [str(target.id)]},
            dedupe_key=f"outcome:{tag}:{folder_id}",
        )
        session.flush()
        target.job_id = job.id
        target.phase = "delta"
        get_coordinator_pool().submit(job)
        session.commit()
        return plan.id, target.id, job.id


def test_execution_outcomes_never_fake_satisfaction():
    from mail_core.sync.execution import settle_job_executions
    from mail_core.sync.planner import evaluate_open_targets

    account_id, folder_id = _seed_account_folder()
    for tag, outcome in (("deferred", "deferred"), ("continued", "continued"), ("superseded", "superseded"), ("failed", "failed")):
        plan_id, target_id, job_id = _seed_outcome_case(account_id, folder_id, tag)
        Session = get_session_factory()
        with Session() as session:
            job = get_coordinator_pool().get(job_id)
            settle_job_executions(session, job, outcome=outcome)
            session.commit()
        with Session() as session:
            _tracker = get_sync_plan_tracker()
            target = _tracker.get_target(target_id)
            plan = _tracker.get_plan(plan_id)
            assert target.job_id is None
            if outcome == "failed":
                assert target.state == "failed" and plan.state == "failed"
            else:
                assert target.state == "queued" and plan.state in ("queued", "running")

    plan_id, target_id, job_id = _seed_outcome_case(account_id, folder_id, "satisfied")
    Session = get_session_factory()
    with Session() as session:
        target = get_sync_plan_tracker().get_target(target_id)
        cp = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})
        cp.last_delta_data_settled_at = target.requested_at + timedelta(seconds=1)
        session.commit()
    with Session() as session:
        job = get_coordinator_pool().get(job_id)
        settle_job_executions(session, job, outcome="continued")
        session.commit()
    with Session() as session:
        assert get_sync_plan_tracker().get_target(target_id).state == "satisfied"
        assert get_sync_plan_tracker().get_plan(plan_id).state == "complete"
        evaluate_open_targets(session)


def test_converge_only_fails_blocked_targets_and_account_deletion_settles_plan():
    from mail_core.accounts.service import delete_account
    from mail_core.sync.execution import converge_stalled_targets

    account_id, folder_id = _seed_account_folder()
    Session = get_session_factory()
    now = datetime.now(timezone.utc)
    with Session() as session:
        _tracker = get_sync_plan_tracker()
        plan = TrackedPlan(
            id=uuid.uuid4(),
            client_request_id=f"converge-{uuid.uuid4().hex}",
            mode="delta",
            trigger="manual",
            priority_class="foreground",
            state="queued",
            intent={},
            created_at=now,
        )
        targets = []
        for index in range(2):
            target = TrackedTarget(
                id=uuid.uuid4(),
                plan_id=plan.id,
                account_id=account_id,
                folder_id=folder_id,
                folder_role="inbox",
                target_key=f"converge:{index}",
                kind="delta",
                priority_class="foreground",
                state="queued",
                requested_at=now,
                created_at=now,
            )
            plan.targets.append(target)
            _tracker._targets[target.id] = target
            targets.append(target)
        _tracker._plans[plan.id] = plan
        _tracker._by_request[plan.client_request_id] = plan.id
        session.commit()
        plan_id, target_ids = plan.id, [t.id for t in targets]

    with Session() as session:
        assert converge_stalled_targets(session) == 0
        session.commit()
    with Session() as session:
        _tracker = get_sync_plan_tracker()
        assert all(_tracker.get_target(tid).state == "queued" for tid in target_ids)
        assert _tracker.get_plan(plan_id).state == "queued"

    with Session() as session:
        session.get(Account, account_id).sync_enabled = False
        session.commit()
    with Session() as session:
        assert converge_stalled_targets(session) >= 2
        session.commit()
    with Session() as session:
        _tracker = get_sync_plan_tracker()
        assert all(_tracker.get_target(tid).state == "failed" for tid in target_ids)
        assert _tracker.get_plan(plan_id).state == "failed"

    account2, folder2 = _seed_account_folder()
    with Session() as session:
        _tracker = get_sync_plan_tracker()
        plan = TrackedPlan(
            id=uuid.uuid4(),
            client_request_id=f"del-{uuid.uuid4().hex}",
            mode="delta",
            trigger="manual",
            priority_class="foreground",
            state="running",
            intent={},
            created_at=now,
        )
        target = TrackedTarget(
            id=uuid.uuid4(),
            plan_id=plan.id,
            account_id=account2,
            folder_id=folder2,
            folder_role="inbox",
            target_key="del:target",
            kind="delta",
            priority_class="foreground",
            state="running",
            requested_at=now,
            created_at=now,
        )
        plan.targets.append(target)
        _tracker._plans[plan.id] = plan
        _tracker._by_request[plan.client_request_id] = plan.id
        _tracker._targets[target.id] = target
        session.commit()
        plan_id, target_id = plan.id, target.id
    with Session() as session:
        delete_account(session, account2)
        session.commit()
    with Session() as session:
        _tracker = get_sync_plan_tracker()
        target = _tracker.get_target(target_id)
        assert target.state == "failed" and target.error_code == "account_deleted"
        assert _tracker.get_plan(plan_id).state == "failed"




def test_admission_blocker_and_criterion_paths_converge_plan_in_same_transaction():
    account_id, folder_id = _seed_account_folder()
    Session = get_session_factory()
    with Session() as session:
        session.get(Account, account_id).credential_state = "invalid"
        session.commit()
    with Session() as session:
        plan, _ = create_sync_plan(
            session,
            client_request_id=f"admit-block-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "folder", "folder_id": str(folder_id)},
            initial_admission_limit=8,
        )
        session.commit()
        assert plan.state == "failed" and plan.finished_at is not None
    with Session() as session:
        _plan = get_sync_plan_tracker().get_plan(plan.id)
        target = _plan.targets[0] if _plan and _plan.targets else None
        assert target is not None and target.state == "failed" and target.error_code == "credential_invalid"

    account_id, folder_id = _seed_account_folder()
    with Session() as session:
        cp = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})
        cp.last_delta_data_settled_at = datetime.now(timezone.utc) + timedelta(hours=1)
        session.commit()
    with Session() as session:
        plan, _ = create_sync_plan(
            session,
            client_request_id=f"admit-met-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "folder", "folder_id": str(folder_id)},
            initial_admission_limit=8,
        )
        session.commit()
        assert plan.state == "complete"
    with Session() as session:
        _plan = get_sync_plan_tracker().get_plan(plan.id)
        target = _plan.targets[0] if _plan and _plan.targets else None
        assert target is not None and target.state == "satisfied"
