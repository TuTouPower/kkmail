"""Package C (R06/R08): sync-request execution tracking and full-scan lifecycle.

PostgreSQL-backed: these tests drive the real ``handle_job`` / ``complete_job``
/ ``fail_job`` paths so request reports must reach terminal states with
correct counts — the review's repro was a completed WorkerJob whose request
report stayed ``queued`` forever.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import select

from mail_core.db.session import get_session_factory
from mail_core.mail.application.sync_requests import create_sync_request, get_sync_request_report
from mail_core.mail.domain.enums import JobStatus, JobType
from mail_core.mail.storage.models import (
    Account,
    Folder,
    OutboxEvent,
    SyncCheckpoint,
    SyncRequestTarget,
    SyncRequestTargetJob,
    WorkerJob,
)
from mail_core.providers.base import DeltaPage, MetadataPage, RemoteFolder
from mail_core.sync.engine import sync_folder_metadata
from mail_core.sync.jobs import claim_jobs, enqueue_job, fail_job
from mail_core.worker.handlers import handle_job

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)

WORKER = "w-pkg-c"


def _seed_account_folder(*, full_scan_complete: bool = True, cursor: dict | None = None):
    Session = get_session_factory()
    with Session() as session:
        account = Account(
            email=f"pkgc-{uuid.uuid4().hex[:8]}@example.com",
            provider="imap",
            sync_enabled=True,
        )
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


def _create_delta_request(account_id, folder_id, client_id: str | None = None):
    Session = get_session_factory()
    scope = {"account_id": str(account_id)}
    kwargs = {"account_id": account_id}
    if folder_id is not None:
        scope["folder_id"] = str(folder_id)
        kwargs["folder_id"] = folder_id
    with Session() as session:
        req, created = create_sync_request(
            session,
            client_request_id=client_id or f"pkgc-{uuid.uuid4().hex}",
            trigger="manual",
            scope=scope,
            **kwargs,
        )
        session.commit()
        assert created
        return req.id


def _report(request_id):
    Session = get_session_factory()
    with Session() as session:
        return get_sync_request_report(session, request_id)


def _claim_one(
    job_type: str | None = None,
    account_id: uuid.UUID | None = None,
    *,
    now: datetime | None = None,
) -> uuid.UUID:
    Session = get_session_factory()
    with Session() as session:
        jobs = claim_jobs(
            session,
            worker_id=WORKER,
            limit=1,
            job_types=[job_type] if job_type else None,
            account_id=account_id,
            now=now,
        )
        assert jobs, "expected a claimable job"
        job_id = jobs[0].id
        session.commit()
        return job_id


def _run_job(job_id) -> bool:
    Session = get_session_factory()
    with Session() as session:
        job = session.get(WorkerJob, job_id)
        assert job is not None
        with patch("mail_core.worker.handlers.get_credential_store", return_value=object()):
            ok = handle_job(session, job, worker_id=WORKER)
        session.commit()
        return ok


class _DeltaProvider:
    def delta_changes(self, _remote_id, _cursor):
        return DeltaPage(changes=[], next_cursor={"uid_next": 501}, exhausted=True)


def _delta_patches(provider=None):
    return patch("mail_core.sync.delta.build_provider", return_value=provider or _DeltaProvider())


def test_request_reaches_complete_after_real_handle_and_complete_job():
    """R06 repro: job done must move the request report to complete."""
    account_id, folder_id = _seed_account_folder()
    request_id = _create_delta_request(account_id, folder_id)

    report = _report(request_id)
    assert report.state == "queued"
    assert report.queued_count == 1

    job_id = _claim_one(JobType.SYNC_FOLDER_DELTA.value, account_id)
    # Claim marks the bound target running.
    assert _report(request_id).running_count == 1

    with _delta_patches():
        assert _run_job(job_id) is True

    report = _report(request_id)
    assert report.state == "complete"
    assert report.completed_count == 1
    assert report.queued_count == 0
    assert report.finished_at is not None

    Session = get_session_factory()
    with Session() as session:
        events = list(
            session.scalars(
                select(OutboxEvent).where(OutboxEvent.event_type == "sync.request_updated")
            ).all()
        )
        assert any(e.payload.get("request_id") == str(request_id) and e.payload.get("state") == "complete" for e in events)


def test_shared_pending_job_links_two_requests_to_one_real_job():
    account_id, folder_id = _seed_account_folder()
    first = _create_delta_request(account_id, folder_id)
    second = _create_delta_request(account_id, folder_id)

    Session = get_session_factory()
    with Session() as session:
        target_ids = {
            t.id
            for t in session.scalars(
                select(SyncRequestTarget).where(SyncRequestTarget.request_id.in_([first, second]))
            ).all()
        }
        mine = [
            link
            for link in session.scalars(select(SyncRequestTargetJob)).all()
            if link.target_id in target_ids
        ]
        assert len(mine) == 2
        # Both requests link to the same real deduplicated job, never to a
        # pre-allocated generation that may not materialize.
        assert mine[0].job_id == mine[1].job_id
        assert all(link.job_id is not None for link in mine)

    job_id = _claim_one(JobType.SYNC_FOLDER_DELTA.value, account_id)
    with _delta_patches():
        assert _run_job(job_id) is True

    assert _report(first).state == "complete"
    assert _report(second).state == "complete"


def test_claimed_job_request_completes_after_successor_pass():
    account_id, folder_id = _seed_account_folder()
    first = _create_delta_request(account_id, folder_id)
    job_id = _claim_one(JobType.SYNC_FOLDER_DELTA.value, account_id)
    second = _create_delta_request(account_id, folder_id)  # arrives while CLAIMED

    Session = get_session_factory()
    with Session() as session:
        target = session.scalar(
            select(SyncRequestTarget).where(SyncRequestTarget.request_id == second)
        )
        link = session.scalar(
            select(SyncRequestTargetJob).where(SyncRequestTargetJob.target_id == target.id)
        )
        assert link.job_id == job_id
        assert link.needs_successor is True

    with _delta_patches():
        assert _run_job(job_id) is True
    assert _report(first).state == "complete"
    assert _report(second).state in ("queued", "running")

    Session = get_session_factory()
    with Session() as session:
        successor = session.scalar(
            select(WorkerJob)
            .where(WorkerJob.dedupe_key == f"delta:{account_id}:{folder_id}")
            .where(WorkerJob.status == JobStatus.PENDING.value)
        )
        assert successor is not None
        link = session.scalar(
            select(SyncRequestTargetJob)
            .where(SyncRequestTargetJob.target_id == target.id)
            .where(SyncRequestTargetJob.status.in_(["queued", "running"]))
        )
        assert link.job_id == successor.id
        assert link.needs_successor is False
        successor_id = successor.id

    claimed_successor = _claim_one(JobType.SYNC_FOLDER_DELTA.value, account_id)
    assert claimed_successor == successor_id
    with _delta_patches():
        assert _run_job(claimed_successor) is True
    assert _report(second).state == "complete"
    assert _report(second).completed_count == 1


def test_retriable_failure_keeps_target_open_terminal_failure_fails_request():
    account_id, folder_id = _seed_account_folder()
    request_id = _create_delta_request(account_id, folder_id)

    job_id = _claim_one(JobType.SYNC_FOLDER_DELTA.value, account_id)
    Session = get_session_factory()
    with Session() as session:
        job = session.get(WorkerJob, job_id)
        fail_job(session, job, "transient boom", worker_id=WORKER, max_attempts=5)
        session.commit()
    report = _report(request_id)
    assert report.state in ("queued", "running")
    assert report.failed_count == 0

    # fail_job requeues with backoff, so the retry only becomes claimable
    # after the backoff window.
    job_id = _claim_one(
        JobType.SYNC_FOLDER_DELTA.value,
        account_id,
        now=datetime.now(timezone.utc) + timedelta(seconds=5),
    )
    with Session() as session:
        job = session.get(WorkerJob, job_id)
        fail_job(session, job, "final boom", worker_id=WORKER, max_attempts=1)
        session.commit()
    report = _report(request_id)
    assert report.state == "failed"
    assert report.failed_count == 1
    assert report.errors and report.errors[0].code == "job_failed"


def test_delta_without_baseline_fails_with_baseline_required():
    account_id, folder_id = _seed_account_folder(full_scan_complete=False, cursor={})
    # Remove the checkpoint entirely: no baseline and no initialization scan.
    Session = get_session_factory()
    with Session() as session:
        cp = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})
        session.delete(cp)
        session.commit()

    request_id = _create_delta_request(account_id, folder_id)
    job_id = _claim_one(JobType.SYNC_FOLDER_DELTA.value, account_id)
    # No provider is built on this path; handle_job must still settle.
    assert _run_job(job_id) is True

    report = _report(request_id)
    assert report.state == "failed"
    assert report.errors and report.errors[0].code == "baseline_required"


def test_delta_binds_inflight_initialization_scan():
    account_id, folder_id = _seed_account_folder(full_scan_complete=False, cursor={})
    Session = get_session_factory()
    with Session() as session:
        cp = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})
        session.delete(cp)
        session.commit()
        enqueue_job(
            session,
            job_type=JobType.SYNC_FOLDER_METADATA.value,
            account_id=account_id,
            payload={"folder_id": str(folder_id)},
            priority=50,
            dedupe_key=f"metadata:{account_id}:{folder_id}",
            execution_origin="foreground",
        )
        session.commit()

    request_id = _create_delta_request(account_id, folder_id)
    delta_job_id = _claim_one(JobType.SYNC_FOLDER_DELTA.value, account_id)
    assert _run_job(delta_job_id) is True
    # Delta was skipped onto the initialization scan: request still open.
    assert _report(request_id).state in ("queued", "running")
    assert _report(request_id).failed_count == 0

    metadata_job_id = _claim_one(JobType.SYNC_FOLDER_METADATA.value, account_id)

    class _MetaProvider:
        def fetch_metadata_page(self, _remote_id, _cursor):
            return MetadataPage(items=[], next_cursor={"uid_next": 2}, exhausted=True)

    with patch("mail_core.sync.engine.build_provider", return_value=_MetaProvider()):
        assert _run_job(metadata_job_id) is True
    assert _report(request_id).state == "complete"


def test_baseline_metadata_resumes_empty_cursor_and_reconciles_after_exhaustion():
    """Initial baseline scans from an empty cursor and only exhaust triggers reconcile."""
    account_id, folder_id = _seed_account_folder(full_scan_complete=False, cursor={})
    seen: list[dict] = []

    class _Provider:
        def fetch_metadata_page(self, _remote_id, cursor):
            seen.append(dict(cursor))
            return MetadataPage(items=[], next_cursor={"uid_next": 2}, exhausted=True)

    with patch("mail_core.sync.engine.build_provider", return_value=_Provider()):
        result = sync_folder_metadata(
            account_id, folder_id, worker_id=WORKER, store=object(), execution_origin="foreground"
        )
    assert result["exhausted"] is True
    assert seen == [{"uidvalidity": 7}]

    Session = get_session_factory()
    with Session() as session:
        cp = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})
        assert cp is not None and cp.full_scan_complete is True
        reconcile_job = session.scalar(
            select(WorkerJob).where(
                WorkerJob.account_id == account_id,
                WorkerJob.job_type == JobType.RECONCILE_FOLDER.value,
            )
        )
        assert reconcile_job is not None


def test_two_discovery_requests_share_phase_jobs_until_metadata_completes():
    """Two account-scope requests dedupe onto one discovery job; discovery's
    metadata phase binds both targets and neither request completes early."""
    Session = get_session_factory()
    with Session() as session:
        account = Account(
            email=f"pkgc-shared-{uuid.uuid4().hex[:8]}@example.com",
            provider="imap",
            sync_enabled=True,
        )
        session.add(account)
        session.commit()
        account_id = account.id

    first = _create_delta_request(account_id, None)
    second = _create_delta_request(account_id, None)

    class _Provider:
        def list_folder_catalog(self):
            return [RemoteFolder(remote_id="INBOX", name="INBOX", role="inbox", selectable=True)]

        def fetch_metadata_page(self, _remote_id, _cursor):
            return MetadataPage(items=[], next_cursor={"uid_next": 2}, exhausted=True)

    discovery_id = _claim_one(JobType.SYNC_ACCOUNT_FOLDERS.value, account_id)
    with patch("mail_core.sync.engine.build_provider", return_value=_Provider()):
        assert _run_job(discovery_id) is True
    assert _report(first).state in ("queued", "running")
    assert _report(second).state in ("queued", "running")

    Session = get_session_factory()
    with Session() as session:
        metadata_jobs = list(
            session.scalars(
                select(WorkerJob).where(
                    WorkerJob.account_id == account_id,
                    WorkerJob.job_type == JobType.SYNC_FOLDER_METADATA.value,
                )
            ).all()
        )
        assert len(metadata_jobs) == 1
        metadata_job_id = metadata_jobs[0].id
        target_ids = {
            t.id
            for t in session.scalars(
                select(SyncRequestTarget).where(
                    SyncRequestTarget.request_id.in_([first, second])
                )
            ).all()
        }
        linked = {
            link.target_id
            for link in session.scalars(
                select(SyncRequestTargetJob).where(
                    SyncRequestTargetJob.job_id == metadata_job_id,
                    SyncRequestTargetJob.phase == "metadata",
                )
            ).all()
        }
        assert linked == target_ids

    metadata_id = _claim_one(JobType.SYNC_FOLDER_METADATA.value, account_id)
    with patch("mail_core.sync.engine.build_provider", return_value=_Provider()):
        assert _run_job(metadata_id) is True
    assert _report(first).state == "complete"
    assert _report(second).state == "complete"


def test_baseline_metadata_resumes_stored_partial_cursor():
    """A half-scanned checkpoint keeps its cursor instead of restarting from zero."""
    account_id, folder_id = _seed_account_folder(full_scan_complete=False, cursor={"uid_next": 500})
    seen: list[dict] = []

    class _Provider:
        def fetch_metadata_page(self, _remote_id, cursor):
            seen.append(dict(cursor))
            return MetadataPage(items=[], next_cursor={"uid_next": 501}, exhausted=True)

    with patch("mail_core.sync.engine.build_provider", return_value=_Provider()):
        result = sync_folder_metadata(
            account_id, folder_id, worker_id=WORKER, store=object(), execution_origin="foreground"
        )
    assert result["exhausted"] is True
    assert seen[0]["uid_next"] == 500


def test_failed_metadata_folder_gets_no_reconcile():
    account_id, folder_id = _seed_account_folder(full_scan_complete=False, cursor={})

    class _BoomProvider:
        def fetch_metadata_page(self, _remote_id, _cursor):
            raise RuntimeError("provider exploded")

    with patch("mail_core.sync.engine.build_provider", return_value=_BoomProvider()):
        with pytest.raises(RuntimeError):
            sync_folder_metadata(
                account_id, folder_id, worker_id=WORKER, store=object(), execution_origin="foreground"
            )

    Session = get_session_factory()
    with Session() as session:
        reconcile_jobs = list(
            session.scalars(
                select(WorkerJob).where(
                    WorkerJob.account_id == account_id,
                    WorkerJob.job_type == JobType.RECONCILE_FOLDER.value,
                )
            ).all()
        )
        assert reconcile_jobs == []
        cp = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})
        assert cp.full_scan_complete is False


def test_stalled_target_converges_with_readable_message():
    account_id, folder_id = _seed_account_folder()
    request_id = _create_delta_request(account_id, folder_id)

    Session = get_session_factory()
    with Session() as session:
        target = session.scalar(
            select(SyncRequestTarget).where(SyncRequestTarget.request_id == request_id)
        )
        target.created_at = datetime.now(timezone.utc) - timedelta(minutes=31)
        link = session.scalar(
            select(SyncRequestTargetJob).where(SyncRequestTargetJob.target_id == target.id)
        )
        job = session.get(WorkerJob, link.job_id)
        job.status = JobStatus.DONE.value  # work ended without settling: genuinely stalled
        session.commit()

    from mail_core.sync.execution import converge_stalled_targets

    with Session() as session:
        changed = converge_stalled_targets(session, stale_after=timedelta(minutes=30))
        session.commit()
    assert changed >= 1
    report = _report(request_id)
    assert report.state == "failed"
    assert report.errors and report.errors[0].code == "sync_incomplete"
    assert "no longer exists" not in (report.errors[0].safe_message or "").lower()



def test_stalled_reaper_keeps_target_with_live_job():
    """AC-004: a long-running account with a live job must not be failed."""
    account_id, folder_id = _seed_account_folder()
    request_id = _create_delta_request(account_id, folder_id)
    Session = get_session_factory()
    with Session() as session:
        target = session.scalar(
            select(SyncRequestTarget).where(SyncRequestTarget.request_id == request_id)
        )
        target.created_at = datetime.now(timezone.utc) - timedelta(minutes=31)
        session.commit()

    from mail_core.sync.execution import converge_stalled_targets

    with Session() as session:
        changed = converge_stalled_targets(session, stale_after=timedelta(minutes=30))
        session.commit()
    assert changed == 0
    assert _report(request_id).state != "failed"

def test_account_deletion_fails_open_targets():
    account_id, folder_id = _seed_account_folder()
    request_id = _create_delta_request(account_id, folder_id)

    from mail_core.accounts.service import delete_account

    Session = get_session_factory()
    with Session() as session:
        delete_account(session, account_id)
        session.commit()

    report = _report(request_id)
    assert report.state == "failed"
    assert report.errors and report.errors[0].code == "account_deleted"
