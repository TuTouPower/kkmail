"""R04/t113: a cursor-invalid delta must not complete the plan early."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

import mail_core.sync.delta as delta_mod
from mail_core.db.session import get_session_factory
from mail_core.mail.domain.enums import JobStatus, JobType
from mail_core.mail.storage.models import (
    Account,
    Folder,
    SyncCheckpoint,
    SyncPlan,
    SyncTarget,
    WorkerJob,
)
from mail_core.providers.http import CursorInvalidError
from mail_core.sync.delta import sync_folder_delta
from mail_core.sync.jobs import claim_jobs, complete_job, fail_job
from mail_core.sync.planner import admit_sync_targets

pytestmark_db = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


class _InvalidCursorProvider:
    def delta_changes(self, _remote_id, _cursor):
        raise CursorInvalidError("cursor expired")


@pytestmark_db
def test_delta_cursor_invalid_keeps_target_open_until_rebuild_settles(monkeypatch):
    Session = get_session_factory()
    now = datetime.now(timezone.utc)
    with Session() as session:
        account = Account(email=f"r04-{uuid.uuid4().hex}@example.test", provider="imap")
        session.add(account)
        session.flush()
        folder = Folder(account_id=account.id, remote_id="INBOX", name="INBOX", role="inbox")
        session.add(folder)
        session.flush()
        session.add(SyncCheckpoint(account_id=account.id, folder_id=folder.id, full_scan_complete=True, cursor={"uid_next": 2}))
        plan = SyncPlan(
            client_request_id=f"r04-{uuid.uuid4().hex}",
            mode="delta",
            trigger="manual",
            priority_class="foreground",
            state="running",
            intent={"scope": {"kind": "folder", "folder_id": str(folder.id)}},
        )
        session.add(plan)
        session.flush()
        target = SyncTarget(
            plan_id=plan.id,
            account_id=account.id,
            folder_id=folder.id,
            target_key=f"account:{account.id}:folder:{folder.id}:role:inbox",
            kind="delta",
            priority_class="foreground",
            state="running",
            requested_at=now,
        )
        session.add(target)
        session.flush()
        delta_job = WorkerJob(
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            account_id=account.id,
            payload={"folder_id": str(folder.id), "plan_id": str(plan.id), "target_ids": [str(target.id)]},
            status=JobStatus.CLAIMED.value,
            locked_by="delta-worker",
            dedupe_key=f"delta:{account.id}:{folder.id}",
            execution_origin="foreground",
        )
        session.add(delta_job)
        session.flush()
        target.job_id = delta_job.id
        target.phase = "delta"
        session.commit()
        account_id, folder_id = account.id, folder.id
        delta_job_id, plan_id, target_id = delta_job.id, plan.id, target.id

    monkeypatch.setattr(delta_mod, "build_provider", lambda _account, _store=None, **_kwargs: _InvalidCursorProvider())
    result = sync_folder_delta(account_id, folder_id, worker_id="delta-worker", store=object(), execution_origin="foreground")

    assert result["status"] == "cursor_invalid"
    assert result["followup_scheduled"] is True
    assert result["await_initialization"] is True

    with Session() as session:
        job = session.get(WorkerJob, delta_job_id)
        complete_job(session, job, worker_id="delta-worker", result=result)
        session.commit()

    with Session() as session:
        plan = session.get(SyncPlan, plan_id)
        target = session.get(SyncTarget, target_id)
        assert plan is not None and plan.state in ("queued", "running")
        assert target is not None and target.state == "queued"
        assert target.job_id is None

    with Session() as session:
        assert admit_sync_targets(session, limit=1) == 1
        session.commit()

    with Session() as session:
        rebuild = session.scalar(
            select(WorkerJob).where(
                WorkerJob.account_id == account_id,
                WorkerJob.job_type == JobType.SYNC_FOLDER_METADATA.value,
                WorkerJob.status == JobStatus.PENDING.value,
            )
        )
        assert rebuild is not None
        assert str(target_id) in (rebuild.payload or {}).get("target_ids", [])
        rebuild_id = rebuild.id

    with Session() as session:
        claimed = claim_jobs(session, worker_id="meta-worker", limit=1, job_types=[JobType.SYNC_FOLDER_METADATA.value], account_id=account_id)
        assert claimed and claimed[0].id == rebuild_id
        target = session.get(SyncTarget, target_id)
        assert target is not None and target.state == "running" and target.job_id == rebuild_id
        session.commit()

    with Session() as session:
        rebuild = session.get(WorkerJob, rebuild_id)
        fail_job(session, rebuild, "rebuild exploded", worker_id="meta-worker", max_attempts=1)
        session.commit()

    with Session() as session:
        plan = session.get(SyncPlan, plan_id)
        target = session.get(SyncTarget, target_id)
        assert plan is not None and plan.state == "failed"
        assert target is not None and target.state == "failed"
