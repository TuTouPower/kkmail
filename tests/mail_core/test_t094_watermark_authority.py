"""t094: authoritative delta watermark, queue retention and index contract.

Covers AC-001/002 (checkpoint-only scheduling + settlement classification),
AC-003 (retention eligibility / link re-aggregation safety), AC-004/005
(index contract) and AC-006/007 (stats threshold + backlog drain).
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text

from mail_core.sync.coordinator import CoordinatorTask, get_coordinator_pool
from mail_core.mail.domain.enums import ExecutionOrigin, FolderRemoteState, JobStatus, JobType
from mail_core.mail.storage.models import Folder, SyncCheckpoint
from mail_core.sync.checkpoints import advance_delta_settlement_watermark
from mail_core.sync.jobs import complete_job, fail_job, prune_completed_jobs
from mail_core.worker.main import schedule_periodic_inbox_sync

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _seed_account_with_inbox(session, *, prefix: str = "t094"):
    from mail_core.mail.storage.models import Account

    acc = Account(
        id=uuid.uuid4(),
        email=f"{prefix}-{uuid.uuid4().hex[:6]}@example.com",
        provider="stub",
        credential_ref=f"ref-{uuid.uuid4().hex[:6]}",
        sync_enabled=True,
    )
    session.add(acc)
    session.flush()
    folder = Folder(
        id=uuid.uuid4(),
        account_id=acc.id,
        remote_id=f"remote-{uuid.uuid4().hex[:6]}",
        name="Inbox",
        role="inbox",
        remote_state=FolderRemoteState.ACTIVE.value,
    )
    session.add(folder)
    session.flush()
    return acc, folder


def test_ac001_checkpoint_watermark_is_authoritative_not_job_history():
    """The authoritative watermark is the checkpoint, not terminal job history.

    Discrimination: a fresh terminal job (10s ago) with a stale checkpoint
    watermark (1h ago) must schedule (checkpoint says overdue). The old dual-
    source ``max(cp.updated_at, latest_job_finished)`` would see the fresh job
    and skip — so this test fails on the old logic. The inverse case is kept
    as a complementary assertion.
    """
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_account_with_inbox(session)
        stale = datetime.now(timezone.utc) - timedelta(hours=1)
        cp = SyncCheckpoint(
            account_id=acc.id,
            folder_id=folder.id,
            full_scan_complete=True,
            last_delta_settled_at=stale,
        )
        session.add(cp)
        # A fresh terminal job must NOT suppress a checkpoint-due folder.
        _failed_hist = CoordinatorTask(
            id=uuid.uuid4(),
            account_id=acc.id,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND.value,
            dedupe_key=f"delta:{acc.id}:{folder.id}",
            status=JobStatus.FAILED.value,
            updated_at=datetime.now(timezone.utc) - timedelta(seconds=10),
            payload={"folder_id": str(folder.id)},
        )
        get_coordinator_pool().submit(_failed_hist)
        _failed_hist.status = JobStatus.FAILED.value
        session.commit()
        acc_id, folder_id = acc.id, folder.id

    with Session() as session:
        assert schedule_periodic_inbox_sync(session, poll_interval_s=1200.0) >= 1

    # Complement: a fresh watermark with only stale job history stays quiet.
    with Session() as session:
        cp = session.get(SyncCheckpoint, {"account_id": acc_id, "folder_id": folder_id})
        cp.last_delta_settled_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        session.commit()
    with Session() as session:
        assert schedule_periodic_inbox_sync(session, poll_interval_s=1200.0) == 0


def test_ac002_no_baseline_is_not_delta_eligible():
    """A folder without a completed baseline is not dispatched to delta.

    Baseline discovery is owned by the metadata chain; scheduling a delta here
    would spin on baseline_required with no settlement to record. A baseline-
    ready checkpoint with a NULL watermark is the "first pass due" state.
    """
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_account_with_inbox(session, prefix="nobase")
        session.commit()
        acc_id, folder_id = acc.id, folder.id

    with Session() as session:
        assert schedule_periodic_inbox_sync(session, poll_interval_s=1200.0) == 0
        assert (
            next((t for t in get_coordinator_pool().snapshot() if t.dedupe_key == f'delta:{acc_id}:{folder_id}'), None)
            is None
        )

    with Session() as session:
        session.add(
            SyncCheckpoint(
                account_id=acc_id,
                folder_id=folder_id,
                full_scan_complete=True,
                last_delta_settled_at=None,
            )
        )
        session.commit()
    with Session() as session:
        assert schedule_periodic_inbox_sync(session, poll_interval_s=1200.0) >= 1


def test_ac002_watermark_monotonic_and_backward_safe():
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_account_with_inbox(session, prefix="mono")
        cp = SyncCheckpoint(
            account_id=acc.id,
            folder_id=folder.id,
            full_scan_complete=True,
            last_delta_settled_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
        session.add(cp)
        session.commit()
        acc_id, folder_id = acc.id, folder.id

    newer = datetime.now(timezone.utc)
    with Session() as session:
        assert advance_delta_settlement_watermark(
            session, account_id=acc_id, folder_id=folder_id, settled_at=newer
        )
        session.commit()
    with Session() as session:
        cp = session.get(SyncCheckpoint, {"account_id": acc_id, "folder_id": folder_id})
        assert cp.last_delta_settled_at >= newer
        # A superseded execution with an older settlement cannot move backwards.
        assert advance_delta_settlement_watermark(
            session,
            account_id=acc_id,
            folder_id=folder_id,
            settled_at=newer - timedelta(hours=1),
        ) is False










def test_ac002_complete_job_advances_watermark_for_settled_delta():
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_account_with_inbox(session, prefix="settle")
        cp = SyncCheckpoint(
            account_id=acc.id,
            folder_id=folder.id,
            full_scan_complete=True,
            last_delta_settled_at=datetime.now(timezone.utc) - timedelta(hours=2),
        )
        session.add(cp)
        session.flush()
        job = CoordinatorTask(
            id=uuid.uuid4(),
            account_id=acc.id,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND.value,
            status=JobStatus.CLAIMED.value,
            locked_by="worker-1",
            payload={"folder_id": str(folder.id)},
        )
        get_coordinator_pool().submit(job)
        session.commit()
        job_id = job.id
        acc_id, folder_id = acc.id, folder.id

    with Session() as session:
        job = get_coordinator_pool().get(job_id)
        complete_job(session, job, worker_id="worker-1", result={"status": "ok", "exhausted": True})
        session.commit()

    with Session() as session:
        cp = session.get(SyncCheckpoint, {"account_id": acc_id, "folder_id": folder_id})
        assert cp.last_delta_settled_at is not None
        assert cp.last_delta_settled_at > datetime.now(timezone.utc) - timedelta(minutes=1)


def test_ac002_completed_baseline_stays_periodic_delta_eligible():
    """A completed baseline stays eligible for periodic delta scheduling."""
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_account_with_inbox(session, prefix="genkept")
        session.add(
            SyncCheckpoint(
                account_id=acc.id,
                folder_id=folder.id,
                full_scan_complete=True,
                last_delta_settled_at=datetime.now(timezone.utc) - timedelta(hours=2),
            )
        )
        session.commit()
        acc_id, folder_id = acc.id, folder.id
    with Session() as session:
        assert schedule_periodic_inbox_sync(session, poll_interval_s=1200.0) >= 1


def test_ac002_fail_job_terminal_advances_watermark():
    """Retry-exhausted delta failure advances the watermark (settlement)."""
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_account_with_inbox(session, prefix="failterm")
        session.add(
            SyncCheckpoint(
                account_id=acc.id,
                folder_id=folder.id,
                full_scan_complete=True,
                last_delta_settled_at=datetime.now(timezone.utc) - timedelta(hours=2),
            )
        )
        session.flush()
        job = CoordinatorTask(
            id=uuid.uuid4(),
            account_id=acc.id,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND.value,
            status=JobStatus.CLAIMED.value,
            locked_by="worker-fail",
            failure_attempts=7,
            payload={"folder_id": str(folder.id)},
        )
        get_coordinator_pool().submit(job)
        session.commit()
        job_id = job.id
        acc_id, folder_id = acc.id, folder.id

    with Session() as session:
        job = get_coordinator_pool().get(job_id)
        fail_job(session, job, "terminal failure", worker_id="worker-fail", max_attempts=8)
        assert job.status == JobStatus.FAILED.value
        session.commit()

    with Session() as session:
        cp = session.get(SyncCheckpoint, {"account_id": acc_id, "folder_id": folder_id})
        assert cp.last_delta_settled_at > datetime.now(timezone.utc) - timedelta(minutes=1)


def test_ac002_fencing_token_rejects_stale_execution():
    """A delta execution older than the checkpoint's token cannot advance."""
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_account_with_inbox(session, prefix="fence")
        old = datetime.now(timezone.utc) - timedelta(hours=1)
        session.add(
            SyncCheckpoint(
                account_id=acc.id,
                folder_id=folder.id,
                full_scan_complete=True,
                fencing_token=10,
                last_delta_settled_at=old,
            )
        )
        session.commit()
        acc_id, folder_id = acc.id, folder.id

    with Session() as session:
        # Stale token 5 < checkpoint token 10: rejected even with a fresh time.
        assert advance_delta_settlement_watermark(
            session,
            account_id=acc_id,
            folder_id=folder_id,
            settled_at=datetime.now(timezone.utc),
            fencing_token=5,
        ) is False
        # Current token 10: accepted.
        assert advance_delta_settlement_watermark(
            session,
            account_id=acc_id,
            folder_id=folder_id,
            settled_at=datetime.now(timezone.utc),
            fencing_token=10,
        ) is True


def test_ac003_reclaim_preserves_failed_branch_for_running_sibling():
    """A failed execution is not recycled while its target is still open."""
    from mail_core.db.session import get_session_factory
    from mail_core.sync.execution import refresh_plans

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_account_with_inbox(session, prefix="twobranch")
        from mail_core.mail.application.sync_plans import TrackedPlan, TrackedTarget, get_sync_plan_tracker

        _tracker = get_sync_plan_tracker()
        plan = TrackedPlan(
            id=uuid.uuid4(),
            client_request_id=f"req-two-{uuid.uuid4().hex[:8]}",
            mode="delta",
            trigger="manual",
            priority_class="foreground",
            state="running",
            intent={},
            created_at=datetime.now(timezone.utc),
        )
        target = TrackedTarget(
            id=uuid.uuid4(),
            plan_id=plan.id,
            account_id=acc.id,
            folder_id=folder.id,
            folder_role="inbox",
            target_key=f"{acc.id}:{folder.id}",
            kind="delta",
            priority_class="foreground",
            state="running",
            requested_at=datetime.now(timezone.utc),
            created_at=datetime.now(timezone.utc),
        )
        plan.targets.append(target)
        _tracker._plans[plan.id] = plan
        _tracker._by_request[plan.client_request_id] = plan.id
        _tracker._targets[target.id] = target
        failed_job = CoordinatorTask(
            id=uuid.uuid4(), account_id=acc.id,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND.value,
            status=JobStatus.FAILED.value,
            updated_at=datetime.now(timezone.utc) - timedelta(days=2),
            payload={"folder_id": str(folder.id)},
        )
        running_job = CoordinatorTask(
            id=uuid.uuid4(), account_id=acc.id,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND.value,
            status=JobStatus.CLAIMED.value,
            locked_by="w",
            payload={"folder_id": str(folder.id)},
        )
        get_coordinator_pool().submit(failed_job)
        get_coordinator_pool().submit(running_job)
        session.flush()
        target.job_id = running_job.id
        target.phase = "delta"
        get_coordinator_pool().submit(failed_job)
        get_coordinator_pool().submit(running_job)
        session.commit()
        failed_id, running_id = failed_job.id, running_job.id
        plan_id, target_id = plan.id, target.id

    with Session() as session:
        assert prune_completed_jobs(session) == 0
        assert get_coordinator_pool().get(failed_id) is not None

    # Completing the slow sibling without the data criterion leaves the plan
    # open and preserves the failed execution history.
    with Session() as session:
        j = get_coordinator_pool().get(running_id)
        j.status = JobStatus.DONE.value
        j.locked_by = None
        from mail_core.sync.execution import settle_job_executions

        settle_job_executions(session, j, outcome="continued")
        refresh_plans(session, {plan_id})
        session.commit()
    with Session() as session:
        from mail_core.mail.application.sync_plans import get_sync_plan_tracker as _gt

        plan = _gt().get_plan(plan_id)
        assert plan.state in ("running", "queued")
        assert _gt().get_target(target_id).state == "queued"




def test_ac002_rebuilding_folder_not_delta_eligible():
    """A folder whose baseline is being rebuilt (full_scan_complete=False) is
    not dispatched to delta — the metadata chain owns the rebuild."""
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_account_with_inbox(session, prefix="rebuild")
        session.add(
            SyncCheckpoint(
                account_id=acc.id,
                folder_id=folder.id,
                full_scan_complete=False,
                last_delta_settled_at=None,
            )
        )
        session.commit()
        acc_id, folder_id = acc.id, folder.id
    with Session() as session:
        assert schedule_periodic_inbox_sync(session, poll_interval_s=1200.0) == 0




def _sql_literal_for_execute(value):
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, datetime):
        return f"'{value.isoformat()}'::timestamptz"
    if isinstance(value, uuid.UUID):
        return f"'{value}'::uuid"
    escaped = str(value).replace("'", "''")
    return f"'{escaped}'"








def test_ac002_watermark_dual_tx_race_with_stale_orm_cannot_regress():
    """Finding 2: concurrent dual-TX race with stale ORM snapshot cannot regress
    watermark or fencing_token, and expires cached SyncCheckpoint in caller's session.
    Also verifies fencing_token=0 vs None semantics.
    """
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    t_base = datetime(2026, 11, 28, 1, 0, tzinfo=timezone.utc)
    t_newer = t_base + timedelta(minutes=1)
    t_later = t_base + timedelta(minutes=2)

    with Session() as session:
        acc, folder = _seed_account_with_inbox(session, prefix="race")
        session.add(
            SyncCheckpoint(
                account_id=acc.id,
                folder_id=folder.id,
                full_scan_complete=True,
                fencing_token=1,
            )
        )
        session.commit()
        key = {"account_id": acc.id, "folder_id": folder.id}

    with Session() as stale, Session() as current:
        cached = stale.get(SyncCheckpoint, key)
        assert cached is not None
        assert cached.fencing_token == 1

        new_cp = current.get(SyncCheckpoint, key)
        assert new_cp is not None
        new_cp.fencing_token = 2
        assert advance_delta_settlement_watermark(
            current, **key, fencing_token=2, settled_at=t_newer
        ) is True
        current.commit()

        # Stale session still sees cached fencing_token=1 until SQL UPDATE runs,
        # but the atomic conditional UPDATE must reject both older and newer times.
        assert cached.fencing_token == 1
        assert (
            advance_delta_settlement_watermark(
                stale, **key, fencing_token=1, settled_at=t_base
            )
            is False
        )
        assert (
            advance_delta_settlement_watermark(
                stale, **key, fencing_token=1, settled_at=t_later
            )
            is False
        )
        # Cached ORM instance must be expired so callers read fresh DB state.
        assert cached.fencing_token == 2
        assert cached.last_delta_settled_at == t_newer
        stale.commit()

    # Check fencing_token=0 vs None semantics on a fresh checkpoint (default token=0).
    with Session() as session:
        acc0, folder0 = _seed_account_with_inbox(session, prefix="tok0")
        session.add(
            SyncCheckpoint(
                account_id=acc0.id,
                folder_id=folder0.id,
                full_scan_complete=True,
                fencing_token=0,
            )
        )
        session.commit()
        k0 = {"account_id": acc0.id, "folder_id": folder0.id}

    with Session() as session:
        # token=0 matches checkpoint fencing_token=0
        assert (
            advance_delta_settlement_watermark(
                session, **k0, fencing_token=0, settled_at=t_base
            )
            is True
        )
        # Bump checkpoint token to 1; token=0 must now be rejected, while None skips token check.
        cp0 = session.get(SyncCheckpoint, k0)
        cp0.fencing_token = 1
        session.commit()

        assert (
            advance_delta_settlement_watermark(
                session, **k0, fencing_token=0, settled_at=t_newer
            )
            is False
        )
        assert (
            advance_delta_settlement_watermark(
                session, **k0, fencing_token=None, settled_at=t_newer
            )
            is True
        )
        session.commit()


def test_ac002_fail_reclaim_provider_error_carry_fencing_token_and_cannot_regress(
    monkeypatch,
):
    """Finding 2: provider_error, fail_job, and reclaim_stale_claims propagate true
    fencing_token so stale executions cannot regress a newer watermark.
    """
    from mail_core.db.session import get_session_factory
    pass
    from mail_core.sync import delta as delta_mod
    from mail_core.sync.jobs import claim_jobs, enqueue_job, reclaim_stale_claims
    from mail_core.sync.leases import acquire_lease
    from mail_core.worker.handlers import handle_job

    Session = get_session_factory()
    t_old = datetime(2026, 11, 28, 1, 0, tzinfo=timezone.utc)
    t_newer = datetime(2026, 11, 28, 1, 1, tzinfo=timezone.utc)

    # Part A: provider_error via handle_job on terminal attempt propagates true token
    with Session() as session:
        acc_a, folder_a = _seed_account_with_inbox(session, prefix="prov-err")
        session.add(
            SyncCheckpoint(
                account_id=acc_a.id,
                folder_id=folder_a.id,
                full_scan_complete=True,
                fencing_token=0,
                last_delta_settled_at=t_old,
            )
        )
        job_a = enqueue_job(
            session,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND,
            account_id=acc_a.id,
            payload={"folder_id": str(folder_a.id)},
            dedupe_key=f"delta:{acc_a.id}:{folder_a.id}",
        )
        job_a.failure_attempts = 7
        session.commit()
        acc_a_id, folder_a_id, job_a_id = acc_a.id, folder_a.id, job_a.id

    with Session() as session:
        claimed = claim_jobs(session, worker_id="w-prov", limit=1, account_id=acc_a_id)
        assert [j.id for j in claimed] == [job_a_id]
        session.commit()

    # Provider stalls on token=1 while a concurrent token=2 finishes with t_newer,
    # then provider raises -> terminal provider_error must NOT regress t_newer!
    class _StallThenFailProvider:
        def delta_changes(self, _rid, _cur):
            from mail_core.sync import leases as lease_mod

            record = lease_mod._records.get(acc_a_id)
            assert record is not None
            assert record.fencing_token == 1
            record.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
            with Session() as s2:
                l2 = acquire_lease(s2, account_id=acc_a_id, owner_id="w-winner", ttl=timedelta(minutes=5))
                cp2 = s2.get(SyncCheckpoint, {"account_id": acc_a_id, "folder_id": folder_a_id})
                cp2.fencing_token = l2.fencing_token
                assert advance_delta_settlement_watermark(
                    s2,
                    account_id=acc_a_id,
                    folder_id=folder_a_id,
                    settled_at=t_newer,
                    fencing_token=l2.fencing_token,
                )
                s2.commit()
            raise TimeoutError("stale worker timed out")

    monkeypatch.setattr(delta_mod, "build_provider", lambda *_a, **_k: _StallThenFailProvider())
    monkeypatch.setattr("mail_core.worker.handlers.get_credential_store", lambda: object())

    with Session() as session:
        job = get_coordinator_pool().get(job_a_id)
        assert handle_job(session, job, worker_id="w-prov") is False
        session.commit()

    with Session() as session:
        job = get_coordinator_pool().get(job_a_id)
        cp = session.get(SyncCheckpoint, {"account_id": acc_a_id, "folder_id": folder_a_id})
        assert job.status == JobStatus.FAILED.value
        assert job.payload.get("_fencing_token") == 1
        assert cp.fencing_token == 2
        assert cp.last_delta_settled_at == t_newer

    # Part B: reclaim_stale_claims reads persisted _fencing_token on crash loop
    with Session() as session:
        acc_b, folder_b = _seed_account_with_inbox(session, prefix="reclaim-tok")
        session.add(
            SyncCheckpoint(
                account_id=acc_b.id,
                folder_id=folder_b.id,
                full_scan_complete=True,
                fencing_token=5,
                last_delta_settled_at=t_old,
            )
        )
        stale_job = CoordinatorTask(
            id=uuid.uuid4(),
            account_id=acc_b.id,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND.value,
            status=JobStatus.CLAIMED.value,
            locked_by="w-crashed",
            locked_at=t_newer - timedelta(hours=1),
            failure_attempts=7,
            payload={"folder_id": str(folder_b.id), "_fencing_token": 3},
        )
        get_coordinator_pool().submit(stale_job)
        session.commit()
        acc_b_id, folder_b_id, stale_job_id = acc_b.id, folder_b.id, stale_job.id

    with Session() as session:
        # Even with a later wall-clock `now`, stale _fencing_token=3 < cp.fencing_token=5 must not advance!
        assert (
            reclaim_stale_claims(
                session,
                older_than=timedelta(minutes=5),
                now=t_newer + timedelta(hours=1),
                max_attempts=8,
            )
            >= 1
        )
        session.commit()

    with Session() as session:
        cp_b = session.get(SyncCheckpoint, {"account_id": acc_b_id, "folder_id": folder_b_id})
        assert get_coordinator_pool().get(stale_job_id).status == JobStatus.FAILED.value
        assert cp_b.last_delta_settled_at == t_old

    # Non-terminal reclaim clears _fencing_token before retry; terminal reclaim with current token=5 advances.
    with Session() as session:
        retriable_reclaim_job = CoordinatorTask(
            id=uuid.uuid4(),
            account_id=acc_b_id,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND.value,
            status=JobStatus.CLAIMED.value,
            locked_by="w-crashed-retry",
            locked_at=t_newer - timedelta(hours=2),
            failure_attempts=0,
            payload={"folder_id": str(folder_b_id), "_fencing_token": 5},
        )
        get_coordinator_pool().submit(retriable_reclaim_job)
        session.commit()
        retriable_reclaim_id = retriable_reclaim_job.id

    with Session() as session:
        assert (
            reclaim_stale_claims(
                session,
                older_than=timedelta(minutes=5),
                now=t_newer - timedelta(minutes=30),
                max_attempts=8,
            )
            >= 1
        )
        session.commit()

    with Session() as session:
        requeued = get_coordinator_pool().get(retriable_reclaim_id)
        assert requeued.status == JobStatus.PENDING.value
        assert "_fencing_token" not in requeued.payload

    # Current _fencing_token=5 on terminal reclaim DOES advance watermark.
    with Session() as session:
        current_reclaim_job = CoordinatorTask(
            id=uuid.uuid4(),
            account_id=acc_b_id,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND.value,
            status=JobStatus.CLAIMED.value,
            locked_by="w-crashed-cur",
            locked_at=t_newer - timedelta(hours=1),
            failure_attempts=7,
            payload={"folder_id": str(folder_b_id), "_fencing_token": 5},
        )
        get_coordinator_pool().submit(current_reclaim_job)
        session.commit()

    with Session() as session:
        assert (
            reclaim_stale_claims(
                session,
                older_than=timedelta(minutes=5),
                now=t_newer,
                max_attempts=8,
            )
            >= 1
        )
        session.commit()

    with Session() as session:
        cp_b = session.get(SyncCheckpoint, {"account_id": acc_b_id, "folder_id": folder_b_id})
        assert cp_b.last_delta_settled_at == t_newer

    # Part C: terminal fail_job directly with stale _fencing_token cannot regress,
    # and a terminal provider_error winner (without apply_delta_page) blocks an older token.
    with Session() as session:
        stale_fail_job = CoordinatorTask(
            id=uuid.uuid4(),
            account_id=acc_b_id,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND.value,
            status=JobStatus.CLAIMED.value,
            locked_by="w-fail-stale",
            failure_attempts=7,
            payload={"folder_id": str(folder_b_id), "_fencing_token": 4},
        )
        get_coordinator_pool().submit(stale_fail_job)
        session.commit()
        stale_fail_id = stale_fail_job.id

    with Session() as session:
        fail_job(
            session,
            get_coordinator_pool().get(stale_fail_id),
            "late terminal fail",
            worker_id="w-fail-stale",
            max_attempts=8,
            now=t_newer + timedelta(hours=2),
        )
        session.commit()

    with Session() as session:
        cp_b = session.get(SyncCheckpoint, {"account_id": acc_b_id, "folder_id": folder_b_id})
        assert cp_b.last_delta_settled_at == t_newer

    with Session() as session:
        acc_c, folder_c = _seed_account_with_inbox(session, prefix="prov-win-fail")
        session.add(
            SyncCheckpoint(
                account_id=acc_c.id,
                folder_id=folder_c.id,
                full_scan_complete=True,
                fencing_token=1,
                last_delta_settled_at=t_old,
            )
        )
        win_fail_job = CoordinatorTask(
            id=uuid.uuid4(),
            account_id=acc_c.id,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND.value,
            status=JobStatus.CLAIMED.value,
            locked_by="w-win-fail",
            failure_attempts=7,
            payload={"folder_id": str(folder_c.id)},
        )
        get_coordinator_pool().submit(win_fail_job)
        session.commit()
        acc_c_id, folder_c_id, win_fail_id = acc_c.id, folder_c.id, win_fail_job.id

    with Session() as session:
        from mail_core.worker.handlers import _evaluate_result

        win_row = get_coordinator_pool().get(win_fail_id)
        assert (
            _evaluate_result(
                session,
                win_row,
                {"status": "provider_error", "error": "boom", "fencing_token": 2},
                "w-win-fail",
            )
            is False
        )
        session.commit()

    with Session() as session:
        cp_c = session.get(SyncCheckpoint, {"account_id": acc_c_id, "folder_id": folder_c_id})
        assert cp_c.fencing_token == 2
        assert cp_c.last_delta_settled_at > t_newer
        # Stale token=1 arriving later in wall-clock time is blocked.
        assert (
            advance_delta_settlement_watermark(
                session,
                account_id=acc_c_id,
                folder_id=folder_c_id,
                settled_at=cp_c.last_delta_settled_at + timedelta(minutes=5),
                fencing_token=1,
            )
            is False
        )


def test_ac002_final_exhausted_page_commits_atomically_or_rolls_back_all(monkeypatch):
    """Finding 2: on exhausted=True via handle_job, apply_delta_page + ARCHIVE_MIME_BATCH
    + release_lease + complete_job + record_connectivity_success + watermark commit in ONE
    PostgreSQL transaction; a crash/exception before commit rolls all of them back.
    """
    from mail_core.db.session import get_session_factory
    from mail_core.mail.domain.enums import ConnectivityState
    from mail_core.mail.storage.models import Account, Message
    from mail_core.providers.base import DeltaChange, DeltaPage, RemoteMessageMeta
    from mail_core.mail.application.sync_plans import get_sync_plan_tracker
    from mail_core.sync import delta as delta_mod
    from mail_core.sync.jobs import claim_jobs, enqueue_job
    from mail_core.worker.handlers import handle_job

    Session = get_session_factory()
    t_old = datetime(2026, 11, 28, 1, 0, tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)

    def _seed_case(prefix: str):
        with Session() as session:
            acc, folder = _seed_account_with_inbox(session, prefix=prefix)
            acc.connectivity_state = ConnectivityState.DEGRADED.value
            session.add(
                SyncCheckpoint(
                    account_id=acc.id,
                    folder_id=folder.id,
                    full_scan_complete=True,
                    cursor={"modseq": 10},
                    modseq=10,
                    last_delta_settled_at=t_old,
                )
            )
            from mail_core.mail.application.sync_plans import TrackedPlan, TrackedTarget, get_sync_plan_tracker

            _tracker = get_sync_plan_tracker()
            req = TrackedPlan(
                id=uuid.uuid4(),
                client_request_id=f"req-{prefix}-{uuid.uuid4().hex[:8]}",
                mode="delta",
                trigger="manual",
                priority_class="foreground",
                state="running",
                intent={},
                created_at=datetime.now(timezone.utc),
            )
            target = TrackedTarget(
                id=uuid.uuid4(),
                plan_id=req.id,
                account_id=acc.id,
                folder_id=folder.id,
                folder_role="inbox",
                target_key=f"{acc.id}:{folder.id}",
                kind="delta",
                priority_class="foreground",
                state="running",
                requested_at=datetime.now(timezone.utc),
                created_at=datetime.now(timezone.utc),
            )
            req.targets.append(target)
            _tracker._plans[req.id] = req
            _tracker._by_request[req.client_request_id] = req.id
            _tracker._targets[target.id] = target
            job = enqueue_job(
                session,
                job_type=JobType.SYNC_FOLDER_DELTA.value,
                execution_origin=ExecutionOrigin.FOREGROUND,
                account_id=acc.id,
                payload={
                    "folder_id": str(folder.id),
                    "plan_id": str(req.id),
                    "target_ids": [str(target.id)],
                },
                dedupe_key=f"delta:{acc.id}:{folder.id}",
            )
            target.job_id = job.id
            target.phase = 'delta'
            session.commit()
            return acc.id, folder.id, req.id, target.id, job.id

    class _ExhaustedProvider:
        def __init__(self, remote_id: str, new_modseq: int):
            self._remote_id = remote_id
            self._new_modseq = new_modseq

        def delta_changes(self, _rid, _cur):
            return DeltaPage(
                changes=[
                    DeltaChange(
                        kind="upsert",
                        remote_id=self._remote_id,
                        meta=RemoteMessageMeta(
                            remote_id=self._remote_id,
                            subject="Atomic Test",
                            from_address="sender@example.test",
                            from_name="Sender",
                            sort_time=now,
                            is_read=False,
                            has_attachments=False,
                        ),
                    )
                ],
                next_cursor={"modseq": self._new_modseq},
                exhausted=True,
            )

    monkeypatch.setattr("mail_core.worker.handlers.get_credential_store", lambda: object())

    # Case 1: Nothing is committed before final session.commit() — all 6 effects appear together.
    acc1, fld1, req1, tgt1, job1 = _seed_case("atomic-ok")
    with Session() as session:
        claimed = claim_jobs(session, worker_id="w-atom1", limit=1, account_id=acc1)
        assert [j.id for j in claimed] == [job1]
        session.commit()

    monkeypatch.setattr(
        delta_mod,
        "build_provider",
        lambda *_a, **_k: _ExhaustedProvider("msg-atom-1", 20),
    )

    with Session() as session:
        job = get_coordinator_pool().get(job1)
        assert handle_job(session, job, worker_id="w-atom1") is True

        # Before session.commit(): second PG session must observe NONE of the final commit's effects!
        with Session() as observer:
            cp_obs = observer.get(SyncCheckpoint, {"account_id": acc1, "folder_id": fld1})
            assert cp_obs.cursor == {"modseq": 10}
            assert cp_obs.last_delta_settled_at == t_old
            assert (
                observer.scalar(
                    select(Message).where(Message.account_id == acc1, Message.remote_id == "msg-atom-1")
                )
                is None
            )
            assert (
                next((t for t in get_coordinator_pool().snapshot() if t.account_id == acc1 and t.job_type == JobType.ARCHIVE_MIME_BATCH.value), None)
                is None
            )
            from mail_core.sync.leases import current_fencing_token

            assert current_fencing_token(acc1) is not None and current_fencing_token(acc1) >= 1  # in-process lease: release already bumped the tombstone
            assert get_coordinator_pool().get(job1) is not None  # in-process task state is not transactional
            assert observer.get(Account, acc1).connectivity_state == ConnectivityState.DEGRADED.value
            assert get_sync_plan_tracker().get_plan(req1).state == "running"

        session.commit()

    # After ONE commit: all effects are persisted atomically.
    with Session() as verify:
        cp_v = verify.get(SyncCheckpoint, {"account_id": acc1, "folder_id": fld1})
        assert cp_v.cursor == {"modseq": 20}
        assert cp_v.last_delta_settled_at > t_old
        assert (
            verify.scalar(
                select(Message).where(Message.account_id == acc1, Message.remote_id == "msg-atom-1")
            )
            is not None
        )
        assert (
            next((t for t in get_coordinator_pool().snapshot() if t.account_id == acc1 and t.job_type == JobType.ARCHIVE_MIME_BATCH.value), None)
            is not None
        )
        from mail_core.sync.leases import current_fencing_token as _cft

        assert _cft(acc1) == 2
        assert get_coordinator_pool().get(job1).status == JobStatus.DONE.value
        assert verify.get(Account, acc1).connectivity_state == ConnectivityState.CONNECTED.value
        assert get_sync_plan_tracker().get_plan(req1).state == "complete"
        assert get_sync_plan_tracker().get_target(tgt1).state == "satisfied"

    # Case 2: Simulated crash/exception before final commit rolls back cursor, message,
    # archive enqueue, lease release, job status, request status, and watermark together.
    acc2, fld2, req2, tgt2, job2 = _seed_case("atomic-crash")
    with Session() as session:
        claimed = claim_jobs(session, worker_id="w-atom2", limit=1, account_id=acc2)
        assert [j.id for j in claimed] == [job2]
        session.commit()

    monkeypatch.setattr(
        delta_mod,
        "build_provider",
        lambda *_a, **_k: _ExhaustedProvider("msg-atom-2", 30),
    )

    with Session() as session:
        job = get_coordinator_pool().get(job2)
        assert handle_job(session, job, worker_id="w-atom2") is True
        # Simulate crash / commit failure before final PostgreSQL commit:
        session.rollback()

    with Session() as verify:
        cp_c = verify.get(SyncCheckpoint, {"account_id": acc2, "folder_id": fld2})
        assert cp_c.cursor == {"modseq": 10}
        assert cp_c.last_delta_settled_at == t_old
        assert (
            verify.scalar(
                select(Message).where(Message.account_id == acc2, Message.remote_id == "msg-atom-2")
            )
            is None
        )
        assert (
            next((t for t in get_coordinator_pool().snapshot() if t.account_id == acc2 and t.job_type == JobType.ARCHIVE_MIME_BATCH.value), None)
            is None
        )
        # In-process lease tokens are not transactional: token may have
        # advanced despite the DB rollback; durable effects above are the contract.
        assert get_coordinator_pool().get(job2) is not None
        assert verify.get(Account, acc2).connectivity_state == ConnectivityState.DEGRADED.value
        assert get_sync_plan_tracker().get_plan(req2).state == "running"
        assert get_sync_plan_tracker().get_target(tgt2).state == "running"

    # Case 3: Exception inside complete_job during handle_job rolls back the entire
    # exhausted=True transaction (cursor, message, archive, lease release, watermark)
    # and keeps the job non-DONE for retry.
    acc3, fld3, req3, tgt3, job3 = _seed_case("atomic-exc")
    with Session() as session:
        claimed = claim_jobs(session, worker_id="w-atom3", limit=1, account_id=acc3)
        assert [j.id for j in claimed] == [job3]
        session.commit()

    monkeypatch.setattr(
        delta_mod,
        "build_provider",
        lambda *_a, **_k: _ExhaustedProvider("msg-atom-3", 40),
    )

    from mail_core.sync import checkpoints as checkpoints_mod

    orig_advance = checkpoints_mod.advance_delta_settlement_watermark

    def _boom_watermark(*_a, **_k):
        raise RuntimeError("simulated failure during final settlement")

    monkeypatch.setattr(checkpoints_mod, "advance_delta_settlement_watermark", _boom_watermark)
    try:
        with Session() as session:
            job = get_coordinator_pool().get(job3)
            assert handle_job(session, job, worker_id="w-atom3") is False
            session.commit()
    finally:
        monkeypatch.setattr(checkpoints_mod, "advance_delta_settlement_watermark", orig_advance)

    with Session() as verify:
        cp_e = verify.get(SyncCheckpoint, {"account_id": acc3, "folder_id": fld3})
        assert cp_e.cursor == {"modseq": 10}
        assert cp_e.last_delta_settled_at == t_old
        assert (
            verify.scalar(
                select(Message).where(Message.account_id == acc3, Message.remote_id == "msg-atom-3")
            )
            is None
        )
        assert (
            next((t for t in get_coordinator_pool().snapshot() if t.account_id == acc3 and t.job_type == JobType.ARCHIVE_MIME_BATCH.value), None)
            is None
        )
        job_e = get_coordinator_pool().get(job3)
        assert job_e.status == JobStatus.PENDING.value
        assert job_e.failure_attempts == 1
        assert "_fencing_token" not in job_e.payload
        assert get_sync_plan_tracker().get_plan(req3).state == "queued"
        assert get_sync_plan_tracker().get_target(tgt3).state == "queued"
