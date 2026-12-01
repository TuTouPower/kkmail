# t076: Account.sync_status 单列已移除；账号级状态断言整体重写为三维健康字段
# (idle→valid+connected, failed→degraded/unreachable, auth_failed→invalid,
#  running→syncing, "不该被误标"→valid)。Folder 级 sync_status 保留不动。

import os
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from mail_core.worker import main as worker_main

pytestmark_db = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


@pytest.mark.parametrize("raw", ["bad", "nan", "inf", "0", "-1"])
def test_positive_float_setting_warns_and_uses_default(monkeypatch, caplog, raw):
    monkeypatch.setenv("MAIL_CORE_WORKER_POLL_S", raw)

    with caplog.at_level("WARNING", logger="mail_core.worker"):
        value = worker_main._positive_float_setting("MAIL_CORE_WORKER_POLL_S", 2.0)

    assert value == 2.0
    assert "invalid numeric environment setting MAIL_CORE_WORKER_POLL_S" in caplog.text
    assert raw in caplog.text


def _stub_run_infrastructure(monkeypatch):
    """Stub the run()-level infrastructure the loop tests do not exercise.

    worker_main.run() now builds a session factory and starts a
    WorkerHeartbeatLoop, a UnifiedClaimHeartbeatLoop, a JobWakeListener
    and the IDLE watcher before entering the tick loop. These tests fake
    _tick/_reclaim_once, so they must also fake those startup seams —
    otherwise run() raises DatabaseConfigError in unit mode (no
    MAIL_CORE_DATABASE_URL) or leaves real background threads behind.
    """

    class _FakeLoop:
        def __init__(self, *_args, **_kwargs):
            pass

        def start(self):
            pass

        def stop(self, timeout=None):
            pass

    monkeypatch.setattr(
        "mail_core.db.session.get_session_factory",
        lambda: (lambda: MagicMock()),
    )
    monkeypatch.setattr(
        "mail_core.worker.heartbeat.WorkerHeartbeatLoop",
        _FakeLoop,
    )
    monkeypatch.setattr(worker_main, "UnifiedClaimHeartbeatLoop", _FakeLoop)
    monkeypatch.setattr(worker_main, "_schedule_periodic_sync_once", lambda: 0)
    monkeypatch.setattr("mail_core.worker.wake.JobWakeListener", _FakeLoop)
    monkeypatch.setattr(
        "mail_core.sync.idle_watcher.get_idle_manager",
        lambda *_args, **_kwargs: _FakeLoop(),
    )


def test_worker_stops_on_flag(monkeypatch):
    ticked = threading.Event()

    def fake_tick(_worker_id, **_kwargs):
        ticked.set()
        return worker_main.TickResult(claimed=0, handled=0)

    _stub_run_infrastructure(monkeypatch)
    monkeypatch.setattr(worker_main, "_reclaim_once", lambda: 0)
    monkeypatch.setattr(worker_main, "_tick", fake_tick)
    t = threading.Thread(target=lambda: worker_main.run(poll_interval_s=0.01), daemon=True)
    t.start()
    try:
        assert ticked.wait(timeout=2)
    finally:
        worker_main.request_stop()
        t.join(timeout=2)
    assert not t.is_alive()


def test_reclaim_once_calls_reclaim_stale_claims():
    with (
        patch("mail_core.db.session.get_session_factory") as gs,
        patch("mail_core.sync.jobs.reclaim_stale_claims", return_value=2) as rc,
    ):
        session = MagicMock()
        session.__enter__ = MagicMock(return_value=session)
        session.__exit__ = MagicMock(return_value=False)
        gs.return_value = MagicMock(return_value=session)
        n = worker_main._reclaim_once()
        assert n == 2
        rc.assert_called_once()
        session.commit.assert_called()


def test_claim_heartbeat_refreshes_all_jobs_in_claimed_batch():
    import uuid

    heartbeat_calls = []
    all_refreshed = threading.Event()
    job_ids = [uuid.uuid4(), uuid.uuid4()]
    claimed_at = datetime(2026, 10, 25, 10, 0, tzinfo=timezone.utc)
    refreshed_at = datetime(2026, 10, 25, 10, 1, tzinfo=timezone.utc)

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def commit(self):
            pass

    def refresh(_session, *, job_id, worker_id, locked_at, now):
        heartbeat_calls.append((job_id, worker_id, locked_at))
        if len(heartbeat_calls) == 2:
            all_refreshed.set()
        return refreshed_at

    tokens = {
        job_id: worker_main.InFlightJob(
            job_id=job_id,
            worker_id="worker-1",
            traffic_class=worker_main.TrafficClass.FOREGROUND,
            locked_at=claimed_at,
        )
        for job_id in job_ids
    }
    with worker_main._in_flight_lock:
        worker_main._in_flight_jobs.update(tokens)

    loop = worker_main.UnifiedClaimHeartbeatLoop(
        lambda: Session(), "worker-1", interval_s=0.01
    )
    try:
        with patch("mail_core.sync.jobs.heartbeat_job_claim", side_effect=refresh):
            loop.start()
            assert all_refreshed.wait(1)
            deadline = threading.Event()
            for _ in range(200):
                with worker_main._in_flight_lock:
                    if all(
                        worker_main._in_flight_jobs[job_id].locked_at == refreshed_at
                        for job_id in job_ids
                    ):
                        break
                deadline.wait(0.01)
    finally:
        loop.stop(timeout=1)
        with worker_main._in_flight_lock:
            for job_id in job_ids:
                worker_main._in_flight_jobs.pop(job_id, None)

    assert not loop._thread.is_alive()
    assert [call[0] for call in heartbeat_calls[: len(job_ids)]] == job_ids
    assert {call[0] for call in heartbeat_calls} == set(job_ids)
    with worker_main._in_flight_lock:
        assert all(
            tokens[job_id].locked_at == refreshed_at for job_id in job_ids
        )


def test_run_reclaims_on_a_separate_time_cadence(monkeypatch):
    _stub_run_infrastructure(monkeypatch)
    clock = iter((0.0, 10.0, 60.0, 61.0))
    monkeypatch.setattr(
        worker_main,
        "time",
        SimpleNamespace(monotonic=lambda: next(clock, 61.0), sleep=lambda _seconds: None),
    )
    monkeypatch.setattr(
        worker_main,
        "get_config",
        lambda: SimpleNamespace(
            worker_poll_s=0.01,
            worker_id="test-worker",
            worker_max_idle_s=10.0,
            worker_heartbeat_s=15.0,
            worker_reclaim_interval_s=60.0,
            schedule_interval_s=3600.0,
        ),
    )
    monkeypatch.setattr("mail_core.blobs.crypto.load_keyring_from_env", lambda: {})
    monkeypatch.setattr(worker_main, "_wait_for_next_poll", lambda _delay: False)
    reclaim = MagicMock()
    monkeypatch.setattr(worker_main, "_reclaim_once", reclaim)
    ticks = 0

    def tick(_worker_id, **_kwargs):
        nonlocal ticks
        ticks += 1
        if ticks == 4:
            worker_main.request_stop()
        return worker_main.TickResult(claimed=1, handled=1)

    monkeypatch.setattr(worker_main, "_tick", tick)
    thread = threading.Thread(target=worker_main.run, kwargs={"poll_interval_s": 0.01}, daemon=True)
    thread.start()
    thread.join(timeout=2)

    assert not thread.is_alive()
    assert ticks == 4
    assert reclaim.call_count == 2


def test_run_uses_base_poll_after_claimed_jobs_fail(monkeypatch):
    # A275: the idle wait seam is _wait_for_next_poll (Event.wait), not
    # time.sleep; this replaces the previous time.sleep-based version of
    # this test while keeping the same assertion (base poll delay is used).
    _stub_run_infrastructure(monkeypatch)
    delays = []

    def stop_after_wait(delay):
        delays.append(delay)
        worker_main.request_stop()
        return True

    monkeypatch.setattr(worker_main, "_wait_for_next_poll", stop_after_wait)
    monkeypatch.setattr(
        worker_main,
        "time",
        SimpleNamespace(monotonic=lambda: 0.0, sleep=lambda _seconds: None),
    )
    monkeypatch.setattr("mail_core.blobs.crypto.load_keyring_from_env", lambda: {})
    monkeypatch.setattr(worker_main, "_reclaim_once", lambda: 0)
    monkeypatch.setattr(
        worker_main,
        "_tick",
        lambda _worker_id, **_kwargs: worker_main.TickResult(claimed=3, handled=0),
    )

    worker_main.run(poll_interval_s=2.0)

    assert delays == [2.0]


@pytestmark_db
def test_tick_reclaims_stale_and_isolates_job_sessions():
    from mail_core.db.session import get_session_factory
    from mail_core.mail.domain.enums import JobStatus, JobType
    from mail_core.mail.storage.models import WorkerJob
    from mail_core.sync.jobs import enqueue_job

    Session = get_session_factory()
    with Session() as session:
        stale = WorkerJob(
            job_type=JobType.OUTBOX_DISPATCH_WAKE.value,
            payload={},
            status=JobStatus.CLAIMED.value,
            locked_by="dead-worker",
            locked_at=datetime.now(timezone.utc) - timedelta(minutes=30),
            attempts=1,
            priority=10,
            run_after=datetime.now(timezone.utc) - timedelta(minutes=30),
            execution_origin="background",
        )
        session.add(stale)
        j1 = enqueue_job(session, job_type=JobType.OUTBOX_DISPATCH_WAKE.value, payload={}, priority=10, execution_origin="background")
        j2 = enqueue_job(session, job_type=JobType.OUTBOX_DISPATCH_WAKE.value, payload={}, priority=10, execution_origin="background")
        session.commit()
        stale_id, id1, id2 = stale.id, j1.id, j2.id

    worker_main._reclaim_once()
    with patch("mail_core.realtime.notify.try_notify_outbox"):
        result = worker_main._tick("test-worker-iso")
    assert result.claimed >= 2
    assert result.handled >= 2

    with Session() as session:
        stale_row = session.get(WorkerJob, stale_id)
        assert stale_row is not None
        # Stale claim must have been reclaimed (PENDING) or re-handled to DONE — never left
        # CLAIMED by the dead worker.
        assert stale_row.status in (JobStatus.PENDING.value, JobStatus.DONE.value)
        if stale_row.status == JobStatus.CLAIMED.value:
            raise AssertionError("stale job still CLAIMED after reclaim tick")
        if stale_row.locked_by == "dead-worker":
            raise AssertionError("stale job still locked by dead-worker")

        for jid in (id1, id2):
            row = session.get(WorkerJob, jid)
            assert row is not None
            # Fresh pending wake jobs must actually be handled to DONE (not a tautology).
            assert row.status == JobStatus.DONE.value, (jid, row.status, row.last_error)
            assert row.locked_by == "test-worker-iso" or row.locked_by is None


@pytestmark_db
def test_sync_failure_recovers_after_retry_without_hiding_other_errors():
    import uuid

    from datetime import datetime, timezone

    from mail_core.db.session import get_session_factory
    from mail_core.mail.domain.enums import JobStatus, JobType
    from mail_core.mail.storage.models import Account, WorkerJob
    from mail_core.sync.jobs import _max_attempts
    from mail_core.worker.handlers import handle_job

    Session = get_session_factory()
    folder_id = uuid.uuid4()
    with Session() as session:
        account = Account(email=f"self-heal-{uuid.uuid4().hex[:10]}@example.test", provider="imap")
        session.add(account)
        session.flush()
        account_id = account.id
        failed_job = WorkerJob(
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            account_id=account_id,
            payload={"folder_id": str(folder_id)},
            status=JobStatus.CLAIMED.value,
            locked_by="worker-failed",
            attempts=1,
            execution_origin="foreground",
        )
        session.add(failed_job)
        session.commit()
        failed_job_id = failed_job.id

    # A retryable, non-terminal failure requeues the job but must not flap the
    # account to "failed" (t056: only auth or terminal failures do that).
    with Session() as session:
        job = session.get(WorkerJob, failed_job_id)
        assert job is not None
        with patch(
            "mail_core.sync.delta.sync_folder_delta",
            side_effect=RuntimeError("temporary provider outage"),
        ):
            assert handle_job(session, job, worker_id="worker-failed") is False
        session.commit()
        account = session.get(Account, account_id)
        assert account is not None
        assert account.credential_state == "valid" and account.connectivity_state == "connected"
        assert "last_sync_error" not in (account.config or {})
        job = session.get(WorkerJob, failed_job_id)
        assert job is not None
        assert job.status == JobStatus.PENDING.value
        assert job.failure_attempts == 1
        # A requeued (still backing off) job keeps the account in-flight;
        # only a terminal outcome resets it to idle (Round 3 f008).
        assert account.sync_activity == "syncing"

    # A terminal failure (cap reached) fails the job terminally.  A plain
    # business exception is neither an auth rejection nor a transport blip,
    # so account health is never polluted; the sanitized error is persisted
    # on the job row itself.
    with Session() as session:
        job = session.get(WorkerJob, failed_job_id)
        assert job is not None
        job.status = JobStatus.CLAIMED.value
        job.locked_by = "worker-terminal"
        job.locked_at = datetime.now(timezone.utc)
        job.failure_attempts = _max_attempts() - 1
        session.commit()
        with patch(
            "mail_core.sync.delta.sync_folder_delta",
            side_effect=RuntimeError("permanent provider outage"),
        ):
            assert handle_job(session, job, worker_id="worker-terminal") is False
        session.commit()
        account = session.get(Account, account_id)
        assert account is not None
        assert account.credential_state == "valid" and account.connectivity_state == "connected"
        assert "last_sync_error" not in (account.config or {})
        job = session.get(WorkerJob, failed_job_id)
        assert job is not None
        assert job.status == JobStatus.FAILED.value
        assert job.last_error is not None

        # With the table-scan self-heal removed, a successful round trip
        # deterministically closes the connectivity breaker even while another
        # job still carries a retryable error.
        pending_error_job = WorkerJob(
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            account_id=account_id,
            payload={"folder_id": str(folder_id)},
            status=JobStatus.PENDING.value,
            attempts=1,
            failure_attempts=1,
            last_error="temporary provider outage",
            execution_origin="foreground",
        )
        successful_job = WorkerJob(
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            account_id=account_id,
            payload={"folder_id": str(folder_id)},
            status=JobStatus.CLAIMED.value,
            locked_by="worker-success",
            attempts=1,
            execution_origin="foreground",
        )
        session.add_all([pending_error_job, successful_job])
        session.commit()
        pending_error_job_id = pending_error_job.id
        successful_job_id = successful_job.id
        acc = session.get(Account, account_id)
        acc.connectivity_state = "degraded"
        acc.config = {**dict(acc.config or {}), "last_connectivity_error": "OSError"}
        session.commit()

    with Session() as session:
        job = session.get(WorkerJob, successful_job_id)
        assert job is not None
        with patch("mail_core.sync.delta.sync_folder_delta", return_value={"status": "ok"}):
            assert handle_job(session, job, worker_id="worker-success") is True
        session.commit()
        account = session.get(Account, account_id)
        assert account is not None
        assert account.credential_state == "valid" and account.connectivity_state == "connected"
        assert "last_sync_error" not in (account.config or {})
        assert "last_connectivity_error" not in (account.config or {})

    # Retrying the outstanding job succeeds and recovers the account status.
    with Session() as session:
        retry = session.get(WorkerJob, pending_error_job_id)
        assert retry is not None
        retry.status = JobStatus.CLAIMED.value
        retry.locked_by = "worker-retry"
        retry.locked_at = datetime.now(timezone.utc)
        session.commit()
        with patch("mail_core.sync.delta.sync_folder_delta", return_value={"status": "ok"}):
            assert handle_job(session, retry, worker_id="worker-retry") is True
        session.commit()
        account = session.get(Account, account_id)
        assert account is not None
        assert account.credential_state == "valid" and account.connectivity_state == "connected"
        assert "last_sync_error" not in (account.config or {})

        account.credential_state = "invalid"
        account.sync_enabled = False
        auth_job = WorkerJob(
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            account_id=account_id,
            payload={"folder_id": str(folder_id)},
            status=JobStatus.CLAIMED.value,
            locked_by="worker-auth",
            attempts=1,
            execution_origin="foreground",
        )
        session.add(auth_job)
        session.commit()
        assert handle_job(session, auth_job, worker_id="worker-auth") is True
        session.commit()
        account = session.get(Account, account_id)
        assert account is not None
        assert account.credential_state == "invalid"


@pytestmark_db
def test_auxiliary_archive_failure_does_not_mark_account_sync_failed():
    import uuid

    from mail_core.db.session import get_session_factory
    from mail_core.mail.domain.enums import JobStatus, JobType
    from mail_core.mail.storage.models import Account, WorkerJob
    from mail_core.worker.handlers import handle_job

    Session = get_session_factory()
    with Session() as session:
        account = Account(email=f"archive-status-{uuid.uuid4().hex[:10]}@example.test", provider="imap")
        session.add(account)
        session.flush()
        job = WorkerJob(
            job_type=JobType.ARCHIVE_MIME_BATCH.value,
            account_id=account.id,
            payload={},
            status=JobStatus.CLAIMED.value,
            locked_by="worker-archive",
            attempts=1,
            execution_origin="background",
        )
        session.add(job)
        session.commit()
        account_id = account.id

        with patch(
            "mail_core.blobs.archive.run_archive_batch",
            side_effect=RuntimeError("archive disk failure"),
        ):
            assert handle_job(session, job, worker_id="worker-archive") is False
        session.commit()
        account = session.get(Account, account_id)
        assert account is not None
        assert account.credential_state == "valid" and account.connectivity_state == "connected"


def test_tick_failed_job_not_counted_as_handled():
    """handle_job False (fail_job path) must not increment handled / skew backoff."""
    import uuid

    from mail_core.mail.storage.models import WorkerJob

    job = WorkerJob(job_type="no_such_type_xyz", payload={}, status="claimed", execution_origin="foreground")
    job.id = uuid.uuid4()
    job.locked_by = "w-fail-count"

    class _S:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, *_a, **_k):
            return job

        def in_transaction(self):
            return True

        def commit(self):
            return None

        def rollback(self):
            return None

    with (
        patch("mail_core.worker.main._reclaim_once", return_value=0),
        patch("mail_core.db.session.get_session_factory", return_value=lambda: _S()),
        patch("mail_core.sync.jobs.claim_jobs", return_value=[job]),
        patch("mail_core.worker.handlers.handle_job", return_value=False),
    ):
        result = worker_main._tick("w-fail-count", limit=1)
    assert result.claimed == 1
    assert result.handled == 0


# (t091: test_handle_job_sanitizes_error_in_connectivity_failure removed — superseded by
# StructuredFailure typed boundary on record_connectivity_failure; covered end-to-end against PG
# in tests/mail_core/test_t091_pg_worker_diagnostics_integration.py.)


def test_evaluate_result_auth_failure_terminates_instead_of_rescheduling():
    import uuid

    from mail_core.worker.handlers import _evaluate_result

    job = SimpleNamespace(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        job_type="sync_folder_delta",
        execution_origin="foreground",
        payload={},
    )
    result = {
        "status": "provider_error",
        "failure_code": "auth",
        "failure": {"domain": "auth", "error_type": "OAuthError", "symbolic_code": "invalid_grant"},
        "error": "OAuthError code=invalid_grant",
    }
    with (
        patch("mail_core.worker.handlers.mark_credential_invalid") as invalid,
        patch("mail_core.worker.handlers.fail_job") as fail,
        patch("mail_core.worker.handlers.reschedule_job") as reschedule,
    ):
        assert _evaluate_result(MagicMock(), job, result, "w-auth") is False

    invalid.assert_called_once()
    fail.assert_called_once()
    assert fail.call_args.kwargs["max_attempts"] == 1
    reschedule.assert_not_called()


def test_invalid_credential_skips_provider_job_before_credential_store():
    import uuid

    from mail_core.mail.domain.enums import JobType
    from mail_core.mail.storage.models import WorkerJob
    from mail_core.worker.handlers import handle_job

    job = WorkerJob(
        id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        job_type=JobType.ARCHIVE_MIME_BATCH.value,
        status="claimed",
        locked_by="w-invalid-cred",
        payload={},
        execution_origin="foreground",
    )
    session = MagicMock()
    session.get.return_value = SimpleNamespace(credential_state="invalid", sync_enabled=False)
    with (
        patch(
            "mail_core.worker.handlers.get_credential_store",
            side_effect=AssertionError("provider path reached for invalid credential"),
        ),
        patch("mail_core.worker.handlers.complete_job") as complete,
    ):
        assert handle_job(session, job, worker_id="w-invalid-cred") is True
    complete.assert_called_once()


def test_handle_job_resolves_credential_store_inside_job_error_boundary():
    import uuid

    from mail_core.mail.domain.enums import JobType
    from mail_core.mail.storage.models import WorkerJob
    from mail_core.worker.handlers import handle_job

    job = WorkerJob(
        account_id=uuid.uuid4(),
        job_type=JobType.REMOTE_OPERATION_PUSH.value,
        status="claimed",
        payload={},
        execution_origin="foreground",
    )
    job.id = uuid.uuid4()
    session = MagicMock()

    with (
        patch("mail_core.worker.handlers.get_credential_store", side_effect=RuntimeError("store unavailable")),
        patch("mail_core.worker.handlers.reschedule_job") as mock_reschedule,
    ):
        assert handle_job(session, job, worker_id="test-worker") is False

    mock_reschedule.assert_called_once()
    assert mock_reschedule.call_args.kwargs["count_failure"] is True


def test_handle_job_skips_credential_store_for_outbox_wake():
    import uuid

    from mail_core.mail.domain.enums import JobType
    from mail_core.mail.storage.models import WorkerJob
    from mail_core.worker.handlers import handle_job

    job = WorkerJob(job_type=JobType.OUTBOX_DISPATCH_WAKE.value, status="claimed", payload={}, execution_origin="background")
    job.id = uuid.uuid4()
    session = MagicMock()

    with (
        patch("mail_core.worker.handlers.get_credential_store", side_effect=AssertionError("not needed")),
        patch("mail_core.realtime.notify.try_notify_outbox"),
        patch("mail_core.worker.handlers.complete_job"),
    ):
        assert handle_job(session, job, worker_id="test-worker") is True


def test_worker_result_log_summary_keeps_only_safe_fields():
    from mail_core.worker.handlers import _result_log_summary

    result = {
        "status": "provider_error",
        "upserted": 4,
        "pages": 2,
        "duration_seconds": 1.25,
        "error": "password=private-secret",
        "email": "person@example.com",
        "payload": {"token": "private-token"},
    }

    assert _result_log_summary(result) == {
        "status": "provider_error",
        "upserted": 4,
        "pages": 2,
        "duration_seconds": 1.25,
    }


def test_evaluate_result_retains_business_payload_for_followup():
    """AC-005: Worker _evaluate_result must retain business payload and strip _followup_* fields."""
    import uuid
    from mail_core.mail.domain.enums import JobType
    from mail_core.mail.storage.models import WorkerJob
    from mail_core.worker.handlers import _evaluate_result

    job = WorkerJob(
        job_type=JobType.SYNC_FOLDER_DELTA.value,
        account_id=uuid.uuid4(),
        status="claimed",
        payload={
            "folder_id": "f-12345",
            "account_id": "acc-999",
            "_followup_needed": True,
            "_followup_run_after": "2026-10-23T10:00:00+00:00",
        },
        priority=5,
        dedupe_key="dedupe-123",
        execution_origin="foreground",
    )
    job.id = uuid.uuid4()

    session = MagicMock()
    with patch("mail_core.worker.handlers.complete_job") as mock_complete:
        ok = _evaluate_result(session, job, {"status": "ok", "has_more": True}, worker_id="test-worker")
        assert ok is True
        mock_complete.assert_called_once_with(
            session,
            job,
            worker_id="test-worker",
            result={"status": "ok", "has_more": True},
        )


def test_complete_job_retains_business_payload_for_atomic_successor():
    """t113: a claimed non-plan wakeup leaves one executable successor with
    the merged business payload and the requested delay."""
    import uuid
    from types import SimpleNamespace

    from mail_core.mail.domain.enums import JobType
    from mail_core.mail.storage.models import WorkerJob
    from mail_core.sync.jobs import complete_job

    run_after = datetime(2026, 10, 23, 10, 0, tzinfo=timezone.utc)
    job = WorkerJob(
        job_type=JobType.OUTBOX_DISPATCH_WAKE.value,
        account_id=uuid.uuid4(),
        status="claimed",
        payload={
            "folder_id": "f-12345",
            "account_id": "acc-999",
            "new_key": "val_new",
            "_requeue_after_complete": True,
            "_requeue_run_after": run_after.isoformat(),
        },
        priority=50,
        dedupe_key="dedupe-123",
        locked_by="test-worker",
        execution_origin="foreground",
    )
    job.id = uuid.uuid4()

    added: list[WorkerJob] = []

    class _Session:
        def __init__(self):
            self.job = job

        def scalar(self, _stmt):
            return self.job

        def refresh(self, _obj):
            return None

        def flush(self):
            return None

        def add(self, obj):
            added.append(obj)

        def execute(self, *_a, **_k):
            return SimpleNamespace(rowcount=0)

        def scalars(self, *_a, **_k):
            return SimpleNamespace(all=lambda: [])

    session = _Session()
    assert complete_job(session, job, worker_id="test-worker") is None  # type: ignore[arg-type]
    successors = [obj for obj in added if isinstance(obj, WorkerJob)]
    assert len(successors) == 1
    successor = successors[0]
    assert successor.status == "pending"
    assert successor.payload == {"folder_id": "f-12345", "account_id": "acc-999", "new_key": "val_new"}
    assert successor.priority == 50
    assert successor.run_after == run_after
    assert "_requeue_after_complete" not in successor.payload
    assert job.status == "done"


def test_worker_heartbeat_loop_runs_independently_and_stops():
    import time
    from mail_core.worker.heartbeat import WorkerHeartbeatLoop

    calls: list[int] = []
    fake_session = MagicMock()

    def fake_factory():
        fake_session.__enter__ = MagicMock(return_value=fake_session)
        fake_session.__exit__ = MagicMock(return_value=False)
        return fake_session

    with patch("mail_core.worker.heartbeat.record_heartbeat") as mock_record:
        loop = WorkerHeartbeatLoop("test-worker-1", fake_factory, interval_s=0.05)
        loop.set_active_jobs(3)
        loop.start()

        time.sleep(0.15)
        loop.set_active_jobs(1)
        time.sleep(0.1)
        loop.stop(timeout=1.0)

        assert mock_record.call_count >= 2
        # Verify active jobs was reported
        jobs_recorded = [call.kwargs.get("active_jobs") for call in mock_record.call_args_list]
        assert 3 in jobs_recorded
        assert loop._thread is None


@pytestmark_db
def test_permanent_oauth_error_invalidates_account_and_terminally_fails_job():
    import uuid

    from mail_core.db.session import get_session_factory
    from mail_core.mail.domain.enums import JobStatus, JobType
    from mail_core.mail.storage.models import Account, WorkerJob
    from mail_core.providers.oauth import OAuthError
    from mail_core.worker.handlers import handle_job

    Session = get_session_factory()
    with Session() as session:
        account = Account(
            email=f"oauth-invalid-{uuid.uuid4().hex[:8]}@example.test",
            provider="graph",
            credential_ref="ref-oauth-invalid",
        )
        session.add(account)
        session.flush()
        job = WorkerJob(
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            account_id=account.id,
            payload={"folder_id": str(uuid.uuid4())},
            status=JobStatus.CLAIMED.value,
            locked_by="w-oauth",
            attempts=1,
            execution_origin="foreground",
        )
        session.add(job)
        session.commit()
        aid, jid = account.id, job.id

    with Session() as session:
        job = session.get(WorkerJob, jid)
        assert job is not None
        with patch(
            "mail_core.sync.delta.sync_folder_delta",
            side_effect=OAuthError(
                "token endpoint HTTP 400: invalid_grant",
                status=400,
                error_code="invalid_grant",
                permanent_auth=True,
            ),
        ):
            assert handle_job(session, job, worker_id="w-oauth") is False
        session.commit()

    with Session() as session:
        account = session.get(Account, aid)
        assert account is not None
        assert account.credential_state == "invalid"
        assert account.sync_enabled is False
        job = session.get(WorkerJob, jid)
        assert job is not None
        assert job.status == JobStatus.FAILED.value
        assert job.failure_attempts == 1
        assert job.last_error is not None and "invalid_grant" in job.last_error


@pytestmark_db
def test_auth_failure_job_completes_and_resets_sync_activity():
    """After credential invalidation the retried job hits the sync-disabled
    early return; handle_job must still reset sync_activity (Round 2 f007)."""

    import uuid

    from mail_core.accounts.health import mark_credential_invalid, set_sync_activity
    from mail_core.db.session import get_session_factory
    from mail_core.mail.domain.enums import JobStatus, JobType
    from mail_core.mail.storage.models import Account, WorkerJob
    from mail_core.worker.handlers import handle_job

    Session = get_session_factory()
    with Session() as session:
        acc = Account(email=f"auth-reset-{uuid.uuid4().hex[:8]}@example.test", provider="imap")
        session.add(acc)
        session.flush()
        aid = acc.id
        job = WorkerJob(
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            account_id=aid,
            payload={"folder_id": str(uuid.uuid4())},
            status=JobStatus.CLAIMED.value,
            locked_by="w-auth",
            attempts=1,
            execution_origin="foreground",
        )
        session.add(job)
        session.flush()
        jid = job.id
        mark_credential_invalid(session, aid)
        set_sync_activity(session, aid, active=True)
        session.commit()

    with Session() as session:
        job = session.get(WorkerJob, jid)
        assert handle_job(session, job, worker_id="w-auth") is True
        session.commit()
        acc = session.get(Account, aid)
        assert acc.credential_state == "invalid"
        assert acc.sync_activity == "idle"
