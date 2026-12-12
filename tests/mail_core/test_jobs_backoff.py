"""fail_job backoff + reclaim limit over CoordinatorTask (t0243, no Postgres)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from mail_core.mail.domain.enums import JobStatus
from mail_core.sync.coordinator import CoordinatorTask, reset_coordinator_pool_for_tests
from mail_core.sync.jobs import (
    _merge_into_pending_job,
    backoff_seconds,
    fail_job,
    heartbeat_job_claim,
)


class _FakeSession:
    info: dict = {}

    def flush(self):
        return None

    def execute(self, *args, **kwargs):
        return type("R", (), {"rowcount": 0})()


def _task(**overrides) -> CoordinatorTask:
    base = dict(
        id=uuid.uuid4(),
        job_type="sync_folder_delta",
        account_id=uuid.uuid4(),
        payload={"folder_id": str(uuid.uuid4())},
        execution_origin="foreground",
        priority=60,
        status=JobStatus.CLAIMED.value,
        locked_by="w1",
        locked_at=datetime.now(timezone.utc),
        run_after=datetime.now(timezone.utc),
    )
    base.update(overrides)
    return CoordinatorTask(**base)


def test_backoff_seconds_grows_and_caps():
    assert backoff_seconds(1) == 1
    assert backoff_seconds(2) == 2
    assert backoff_seconds(3) == 4
    assert backoff_seconds(20) == 3600


def test_fail_job_requeues_until_max_attempts():
    reset_coordinator_pool_for_tests()
    job = _task(attempts=0, failure_attempts=1)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    fail_job(_FakeSession(), job, "boom", max_attempts=5, now=now)  # type: ignore[arg-type]
    assert job.status == JobStatus.PENDING.value
    assert job.locked_by is None
    assert job.run_after == now + timedelta(seconds=2)
    assert job.last_error == "boom"


def test_fail_job_permanent_when_attempts_exhausted():
    job = _task(attempts=8, failure_attempts=7)
    fail_job(_FakeSession(), job, "x" * 5000, max_attempts=8)  # type: ignore[arg-type]
    assert job.status == JobStatus.FAILED.value
    assert job.locked_by is None
    assert job.locked_at is None
    # _project_job_error truncates at exactly 500 chars (baseline parity);
    # a looser bound would let an over-aggressive truncation stay green.
    assert job.last_error is not None and len(job.last_error) == 500


NOW = datetime(2026, 10, 27, 12, 0, 0, tzinfo=timezone.utc)


def test_merge_does_not_wake_backoff_marked_job():
    future = NOW + timedelta(seconds=60)
    job = _task(
        status="pending",
        run_after=future,
        payload={"_backoff_until": future.isoformat(), "folder_id": "f1"},
        failure_attempts=2,
        priority=100,
    )
    _merge_into_pending_job(
        job,
        payload={"request_id": "r2"},
        priority=20,
        run_after=NOW,
        execution_origin="foreground",
    )
    assert job.run_after == future
    assert job.payload["request_id"] == "r2"
    assert job.payload["_backoff_until"] == future.isoformat()
    assert job.priority == 20


def test_merge_does_not_wake_legacy_backoff_job_without_marker():
    future = NOW + timedelta(seconds=60)
    job = _task(status="pending", run_after=future, payload={}, failure_attempts=1)
    _merge_into_pending_job(
        job, payload={}, priority=100, run_after=NOW, execution_origin="foreground"
    )
    assert job.run_after == future


def test_merge_still_wakes_non_backoff_job():
    future = NOW + timedelta(seconds=60)
    job = _task(status="pending", run_after=future, payload={}, failure_attempts=0)
    _merge_into_pending_job(
        job, payload={}, priority=100, run_after=NOW, execution_origin="foreground"
    )
    assert job.run_after == NOW


def test_fail_job_marks_backoff_until_and_merge_cannot_pull_earlier():
    job = _task(attempts=1, failure_attempts=0)
    fail_job(_FakeSession(), job, "boom", max_attempts=5, now=NOW)  # type: ignore[arg-type]
    assert job.status == JobStatus.PENDING.value
    assert job.payload["_backoff_until"] == job.run_after.isoformat()
    _merge_into_pending_job(
        job, payload={}, priority=100, run_after=NOW, execution_origin="foreground"
    )
    assert job.run_after == NOW + timedelta(seconds=1)


def test_pool_submit_merge_does_not_wake_backoff_job():
    reset_coordinator_pool_for_tests()
    from mail_core.sync.coordinator import get_coordinator_pool

    future = NOW + timedelta(seconds=60)
    existing = _task(
        status="pending",
        run_after=future,
        payload={"_backoff_until": future.isoformat(), "folder_id": "f1"},
        failure_attempts=2,
        dedupe_key="delta:backoff-test",
    )
    pool = get_coordinator_pool()
    pool.submit(existing)
    incoming = _task(
        status="pending",
        run_after=NOW,
        payload={"request_id": "r9"},
        dedupe_key="delta:backoff-test",
    )
    merged = pool.submit(incoming)
    assert merged is existing
    assert existing.run_after == future
    assert existing.payload["request_id"] == "r9"
    assert existing.payload["_backoff_until"] == future.isoformat()


def test_claim_count_does_not_exhaust_failure_retry_budget():
    reset_coordinator_pool_for_tests()
    job = _task(attempts=25, failure_attempts=0)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    fail_job(_FakeSession(), job, "boom", max_attempts=3, now=now)  # type: ignore[arg-type]
    assert job.status == JobStatus.PENDING.value
    assert job.attempts == 25
    assert job.failure_attempts == 1
    assert job.run_after == now + timedelta(seconds=1)


def test_failure_cap_counts_real_failures():
    job = _task(attempts=25, failure_attempts=2)
    fail_job(_FakeSession(), job, "boom", max_attempts=3)  # type: ignore[arg-type]
    assert job.status == JobStatus.FAILED.value
    assert job.failure_attempts == 3


def test_heartbeat_job_claim_uses_owner_and_lock_timestamp_cas():
    reset_coordinator_pool_for_tests()
    from mail_core.sync.coordinator import get_coordinator_pool

    job = _task(status="pending", locked_by=None, locked_at=None)
    pool = get_coordinator_pool()
    pool.submit(job)
    claimed = pool.claim(worker_id="worker-1", limit=1)
    assert claimed and claimed[0].id == job.id
    locked_at = job.locked_at
    assert locked_at is not None
    heartbeat_at = locked_at + timedelta(seconds=30)
    assert (
        heartbeat_job_claim(
            _FakeSession(),
            job_id=job.id,
            worker_id="worker-1",
            locked_at=locked_at,
            now=heartbeat_at,
        )
        == heartbeat_at
    )
    assert job.locked_at == heartbeat_at
    # wrong owner / stale locked_at are rejected (CAS miss)
    assert (
        heartbeat_job_claim(
            _FakeSession(),
            job_id=job.id,
            worker_id="other",
            locked_at=heartbeat_at,
            now=heartbeat_at,
        )
        is None
    )
    assert (
        heartbeat_job_claim(
            _FakeSession(),
            job_id=job.id,
            worker_id="worker-1",
            locked_at=locked_at,
            now=heartbeat_at,
        )
        is None
    )
