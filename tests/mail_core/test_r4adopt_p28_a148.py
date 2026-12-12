"""A148 updated for t0243: reclaim_stale_claims over in-process coordinator tasks."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from mail_core.mail.domain.enums import JobStatus
from mail_core.sync.coordinator import CoordinatorTask, get_coordinator_pool, reset_coordinator_pool_for_tests
from mail_core.sync.jobs import reclaim_stale_claims

NOW = datetime(2026, 10, 27, 12, 0, 0, tzinfo=timezone.utc)


class _FakeSession:
    info: dict = {}

    def flush(self):
        return None

    def execute(self, *args, **kwargs):
        return type("R", (), {"rowcount": 0})()


def _job(failure_attempts: int) -> CoordinatorTask:
    return CoordinatorTask(
        id=uuid.uuid4(),
        job_type="sync_folder_delta",
        account_id=uuid.uuid4(),
        payload={},
        execution_origin="background",
        priority=60,
        status=JobStatus.CLAIMED.value,
        locked_by="dead",
        locked_at=NOW - timedelta(hours=1),
        last_error=None,
        failure_attempts=failure_attempts,
        attempts=1,
        run_after=NOW - timedelta(hours=1),
    )


def _reclaim():
    return reclaim_stale_claims(_FakeSession(), older_than=timedelta(minutes=5), now=NOW, max_attempts=3)  # type: ignore[arg-type]


def test_reclaim_increments_failure_attempts_and_requeues_below_cap():
    reset_coordinator_pool_for_tests()
    job = _job(failure_attempts=0)
    get_coordinator_pool().submit(job)
    job.status = JobStatus.CLAIMED.value
    assert _reclaim() == 1
    assert job.failure_attempts == 1
    assert job.status == JobStatus.PENDING.value
    assert job.locked_by is None


def test_reclaim_at_cap_settles_terminal_failed():
    reset_coordinator_pool_for_tests()
    job = _job(failure_attempts=2)
    get_coordinator_pool().submit(job)
    job.status = JobStatus.CLAIMED.value
    assert _reclaim() == 1
    assert job.failure_attempts == 3
    assert job.status == JobStatus.FAILED.value
    assert job.locked_by is None and job.locked_at is None
    assert "reclaimed_stale_claim" in (job.last_error or "")


def test_repeated_reclaims_eventually_terminate():
    reset_coordinator_pool_for_tests()
    job = _job(failure_attempts=0)
    get_coordinator_pool().submit(job)
    for _ in range(2):
        job.status = JobStatus.CLAIMED.value
        job.locked_by = "dead"
        job.locked_at = NOW - timedelta(hours=1)
        _reclaim()
        assert job.status == JobStatus.PENDING.value
    job.status = JobStatus.CLAIMED.value
    job.locked_by = "dead"
    job.locked_at = NOW - timedelta(hours=1)
    _reclaim()
    assert job.status == JobStatus.FAILED.value
    assert job.failure_attempts == 3
