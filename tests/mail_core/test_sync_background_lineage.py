"""Real-chain coverage for sync execution lineage and account health (t090/t113).

Execution lineage lives on the first-class ``WorkerJob.execution_origin``
column. Plan targets additionally resolve through ``SyncPlan.priority_class``:
a maintenance plan must fail closed to background even if a job was tagged
foreground. Network/handler tests run the real discovery/delta/metadata chain
against PostgreSQL.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import select

import mail_core.sync.delta as delta_mod
import mail_core.sync.engine as engine_mod
from mail_core.db.session import get_session_factory
from mail_core.mail.application.sync_plans import create_sync_plan
from mail_core.mail.domain.enums import ExecutionOrigin, FolderRemoteState, JobStatus, JobType
from mail_core.mail.storage.models import (
    Account,
    AccountGroup,
    Folder,
    SyncCheckpoint,
    SyncExecution,
    SyncPlan,
    SyncTarget,
    WorkerJob,
)
from mail_core.providers.base import RemoteFolder
from mail_core.providers.http import PermanentAuthError, RateLimitedError
from mail_core.providers.stub_memory import MemoryProvider
from mail_core.sync.context import (
    AccountFailureKind,
    FailureDomain,
    account_failure_kind,
    classify_failure,
    resolve_sync_context,
    sync_job_payload,
)
from mail_core.sync.jobs import claim_jobs, complete_job
from mail_core.sync.planner import admit_sync_targets
from mail_core.worker.handlers import handle_job

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)

_NOW = datetime(2026, 11, 9, 12, 0, 0, tzinfo=timezone.utc)
_WORKER = "w-lineage"
_REMOTE_FOLDERS = [
    RemoteFolder("INBOX", "INBOX", "inbox"),
    RemoteFolder("SENT", "SENT", "sent"),
    RemoteFolder("ARCHIVE", "ARCHIVE", "archive"),
]


def _seed_account(Session, *, baselines=True):
    aid = uuid.uuid4()
    folders = {}
    with Session() as session:
        session.add(
            Account(
                id=aid,
                email=f"lin-{aid.hex[:8]}@example.test",
                provider="imap",
                sync_enabled=True,
            )
        )
        for rf in _REMOTE_FOLDERS:
            fid = uuid.uuid4()
            session.add(
                Folder(
                    id=fid,
                    account_id=aid,
                    remote_id=rf.remote_id,
                    name=rf.name,
                    role=rf.role,
                    remote_state=FolderRemoteState.ACTIVE.value,
                )
            )
            session.add(
                SyncCheckpoint(
                    account_id=aid,
                    folder_id=fid,
                    cursor={"modseq": 0},
                    full_scan_complete=baselines,
                )
            )
            folders[rf.role] = fid
        session.commit()
    return aid, folders


def _seed_job(Session, aid, folder_id, job_type, *, origin):
    with Session() as session:
        job = WorkerJob(
            job_type=job_type,
            account_id=aid,
            execution_origin=origin.value,
            payload={"folder_id": str(folder_id)},
            priority=60,
            status=JobStatus.CLAIMED.value,
            locked_by=_WORKER,
            attempts=1,
            dedupe_key=f"test:{aid}:{folder_id}",
        )
        session.add(job)
        session.commit()
        return job.id


def _run(Session, job_id):
    with Session() as session:
        job = session.get(WorkerJob, job_id)
        with patch("mail_core.worker.handlers.get_credential_store", return_value=object()):
            ok = handle_job(session, job, worker_id=_WORKER)
        session.commit()
        return ok


def test_resolve_sync_context_uses_typed_origin_as_single_authority():
    Session = get_session_factory()
    fg_id, maint_id = uuid.uuid4(), uuid.uuid4()
    with Session() as session:
        session.add(
            SyncPlan(
                id=fg_id,
                client_request_id="fg",
                mode="delta",
                trigger="manual",
                priority_class="foreground",
                state="queued",
                intent={"scope": {"kind": "account", "account_id": "x"}},
                created_at=_NOW,
            )
        )
        session.add(
            SyncPlan(
                id=maint_id,
                client_request_id="maint",
                mode="delta",
                trigger="manual",
                priority_class="maintenance",
                state="queued",
                intent={"scope": {"kind": "maintenance_all"}},
                created_at=_NOW,
            )
        )
        session.commit()
        assert resolve_sync_context(
            session, SimpleNamespace(execution_origin="background", payload={"plan_id": str(maint_id)})
        ) == (True, maint_id)
        assert resolve_sync_context(
            session, SimpleNamespace(execution_origin="foreground", payload={"plan_id": str(fg_id)})
        ) == (False, fg_id)
        # A maintenance plan may own a foreground inbox target; the typed
        # origin wins and the plan class is not a traffic override.
        assert resolve_sync_context(
            session, SimpleNamespace(execution_origin="foreground", payload={"plan_id": str(maint_id)})
        ) == (False, maint_id)
        assert resolve_sync_context(
            session, SimpleNamespace(execution_origin="foreground", payload={})
        ) == (False, None)
        assert resolve_sync_context(
            session, SimpleNamespace(execution_origin="background", payload=None)
        ) == (True, None)
        with pytest.raises(ValueError, match="execution_origin"):
            resolve_sync_context(session, SimpleNamespace(payload={}))


def test_sync_job_payload_carries_plan_and_target_without_background_marker():
    plan_id = uuid.uuid4()
    target_id = str(uuid.uuid4())
    payload = sync_job_payload(plan_id=plan_id, target_ids=[target_id], folder_id="f")
    assert payload == {"folder_id": "f", "plan_id": str(plan_id), "target_ids": [target_id]}
    assert "background" not in payload
    assert "request_id" not in payload
    assert sync_job_payload(folder_id="f") == {"folder_id": "f"}


def test_failure_status_classification_is_centralized():
    assert classify_failure(PermanentAuthError("bad credentials")).domain is FailureDomain.AUTH
    assert classify_failure({"failure_code": "auth"}).domain is FailureDomain.AUTH
    assert classify_failure({"status": 401}).domain is FailureDomain.AUTH
    assert classify_failure(RuntimeError("transient")).domain is FailureDomain.UNKNOWN
    assert account_failure_kind(result=PermanentAuthError("bad"), is_background=True) is AccountFailureKind.AUTH
    assert account_failure_kind(result={"status": "auth_failed"}, is_background=False) is AccountFailureKind.AUTH
    assert account_failure_kind(result={"status": "rate_limited"}, is_background=True) is AccountFailureKind.NONE
    assert account_failure_kind(result={"status": "provider_error"}, is_background=True) is AccountFailureKind.NONE
    assert account_failure_kind(result=ConnectionError("reset"), is_background=False) is AccountFailureKind.TRANSPORT
    assert account_failure_kind(result=ConnectionError("reset"), is_background=True) is AccountFailureKind.NONE


def test_maintenance_plan_admits_one_foreground_then_one_background_per_account():
    Session = get_session_factory()
    aid, folders = _seed_account(Session, baselines=True)
    with Session() as session:
        create_sync_plan(
            session,
            client_request_id=f"lin-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "maintenance_account", "account_id": str(aid)},
        )
        session.commit()

    with Session() as session:
        # Foreground wave: only the inbox target, all other targets stay queued.
        assert admit_sync_targets(session, limit=10, allow_background=False) == 1
        session.commit()
        inbox_job = session.scalar(select(WorkerJob))
        assert inbox_job is not None
        assert inbox_job.execution_origin == ExecutionOrigin.FOREGROUND.value
        assert inbox_job.dedupe_key == f"delta:{aid}:{folders['inbox']}"
        assert inbox_job.payload["target_ids"]
        target = session.get(SyncTarget, uuid.UUID(inbox_job.payload["target_ids"][0]))
        assert target is not None and target.priority_class == "foreground"

        # The inbox execution settles and the lane frees; the background wave
        # then admits exactly one background execution for the account.
        from mail_core.sync.execution import settle_job_executions

        settle_job_executions(session, inbox_job, outcome="continued")
        inbox_job.status = JobStatus.DONE.value
        inbox_job.locked_by = None
        checkpoint = session.get(
            SyncCheckpoint, {"account_id": aid, "folder_id": folders["inbox"]}
        )
        checkpoint.last_delta_data_settled_at = target.requested_at
        session.commit()
        assert admit_sync_targets(session, limit=10, allow_background=True) == 1
        session.commit()
        background_jobs = [
            j
            for j in session.scalars(select(WorkerJob)).all()
            if j.execution_origin == ExecutionOrigin.BACKGROUND.value
            and j.status in (JobStatus.PENDING.value, JobStatus.CLAIMED.value)
        ]
        assert len(background_jobs) == 1
        bg_target = session.get(
            SyncTarget, uuid.UUID(background_jobs[0].payload["target_ids"][0])
        )
        assert bg_target is not None and bg_target.priority_class == "background"


def test_plan_driven_discovery_expands_plan_into_account_targets():
    Session = get_session_factory()
    with Session() as session:
        account = Account(
            id=uuid.uuid4(),
            email=f"disc-{uuid.uuid4().hex[:8]}@example.test",
            provider="imap",
            sync_enabled=True,
        )
        session.add(account)
        session.commit()
        aid = account.id
    with Session() as session:
        plan, _ = create_sync_plan(
            session,
            client_request_id=f"disc-{uuid.uuid4().hex}",
            trigger="initialization",
            scope={"kind": "maintenance_account", "account_id": str(aid)},
        )
        session.commit()
        plan_id = plan.id
        plan_targets = list(
            session.scalars(select(SyncTarget).where(SyncTarget.plan_id == plan_id)).all()
        )
        assert len(plan_targets) == 1 and plan_targets[0].kind == "discovery"

    with Session() as session:
        assert admit_sync_targets(session, limit=1, allow_background=False) == 1
        session.commit()
        discovery_job = session.scalar(
            select(WorkerJob).where(WorkerJob.job_type == JobType.SYNC_ACCOUNT_FOLDERS.value)
        )
        assert discovery_job is not None
        assert discovery_job.execution_origin == ExecutionOrigin.FOREGROUND.value

    with Session() as session:
        claimed = claim_jobs(
            session,
            worker_id=_WORKER,
            limit=1,
            job_types=[JobType.SYNC_ACCOUNT_FOLDERS.value],
            account_id=aid,
        )
        assert claimed and claimed[0].id == discovery_job.id
        session.commit()
    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(
            engine_mod, "build_provider", lambda *a, **k: MemoryProvider(folders=list(_REMOTE_FOLDERS))
        )
        assert _run(Session, discovery_job.id) is True
    finally:
        monkeypatch.undo()

    # Plan-driven discovery enqueues no children itself; settlement expands the
    # plan and the planner owns every new target.
    with Session() as session:
        undriven = list(
            session.scalars(
                select(WorkerJob).where(
                    WorkerJob.account_id == aid,
                    WorkerJob.status.in_((JobStatus.PENDING.value, JobStatus.CLAIMED.value)),
                )
            )
        )
        assert undriven == []
        targets = list(
            session.scalars(select(SyncTarget).where(SyncTarget.plan_id == plan_id)).all()
        )
        assert len(targets) == 4
        inbox = [t for t in targets if (t.folder_role or "") == "inbox"]
        assert len(inbox) == 1 and inbox[0].priority_class == "foreground"
        assert all(t.priority_class == "background" for t in targets if t.kind != "discovery" and (t.folder_role or "") != "inbox")


def test_planner_wave_respects_limit_and_parallel_accounts():
    Session = get_session_factory()
    accounts = []
    for _ in range(3):
        aid, _folders = _seed_account(Session, baselines=True)
        accounts.append(aid)
    with Session() as session:
        create_sync_plan(
            session,
            client_request_id=f"wave-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "maintenance_all"},
        )
        session.commit()

    with Session() as session:
        # The budget caps the wave even though three accounts are eligible.
        assert admit_sync_targets(session, limit=2, allow_background=False) == 2
        session.commit()
        jobs = list(
            session.scalars(
                select(WorkerJob).where(
                    WorkerJob.status.in_((JobStatus.PENDING.value, JobStatus.CLAIMED.value))
                )
            ).all()
        )
        assert len(jobs) == 2
        assert len({j.account_id for j in jobs}) == 2
        assert {j.account_id for j in jobs} <= set(accounts)
        assert all(j.execution_origin == ExecutionOrigin.FOREGROUND.value for j in jobs)

    with Session() as session:
        # The third account runs in the next wave; the busy lane is not reused.
        assert admit_sync_targets(session, limit=2, allow_background=False) == 1
        session.commit()
        pending_accounts = {
            j.account_id
            for j in session.scalars(
                select(WorkerJob).where(
                    WorkerJob.status.in_((JobStatus.PENDING.value, JobStatus.CLAIMED.value))
                )
            ).all()
        }
        assert pending_accounts == set(accounts)


def test_planner_admits_foreground_before_background_when_both_are_ready():
    Session = get_session_factory()
    bg_account, bg_folders = _seed_account(Session, baselines=True)
    fg_account, fg_folders = _seed_account(Session, baselines=True)
    with Session() as session:
        maintenance, _ = create_sync_plan(
            session,
            client_request_id=f"mixed-bg-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "maintenance_account", "account_id": str(bg_account)},
        )
        session.commit()
        maintenance_id = maintenance.id
    # Satisfy the maintenance inbox so only background targets remain.
    with Session() as session:
        target = session.scalar(
            select(SyncTarget).where(
                SyncTarget.plan_id == maintenance_id,
                SyncTarget.folder_id == bg_folders["inbox"],
            )
        )
        cp = session.get(
            SyncCheckpoint, {"account_id": bg_account, "folder_id": bg_folders["inbox"]}
        )
        cp.last_delta_data_settled_at = target.requested_at
        session.commit()
    with Session() as session:
        view, _ = create_sync_plan(
            session,
            client_request_id=f"mixed-fg-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "account", "account_id": str(fg_account)},
        )
        session.commit()
        view_id = view.id

    with Session() as session:
        assert admit_sync_targets(session, limit=1, allow_background=True) == 1
        session.commit()
        admitted = session.scalar(
            select(WorkerJob).where(
                WorkerJob.status.in_((JobStatus.PENDING.value, JobStatus.CLAIMED.value))
            )
        )
        assert admitted is not None
        assert admitted.execution_origin == ExecutionOrigin.FOREGROUND.value
        target = session.get(
            SyncTarget, uuid.UUID(admitted.payload["target_ids"][0])
        )
        assert target.plan_id == view_id
        assert target.folder_id == fg_folders["inbox"]


def test_group_view_wave_admits_one_account_per_slot():
    Session = get_session_factory()
    group = AccountGroup(name=f"wave-{uuid.uuid4().hex[:6]}", sort_order=0)
    with Session() as session:
        session.add(group)
        session.flush()
        group_id = group.id
        session.commit()
    accounts = []
    for _ in range(2):
        aid, _folders = _seed_account(Session, baselines=True)
        with Session() as session:
            session.get(Account, aid).group_id = group_id
            session.commit()
        accounts.append(aid)
    with Session() as session:
        create_sync_plan(
            session,
            client_request_id=f"group-wave-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "group", "group_id": str(group_id), "folder_role": "inbox"},
        )
        session.commit()

    for _ in range(2):
        with Session() as session:
            assert admit_sync_targets(session, limit=1, allow_background=False) == 1
            session.commit()
    with Session() as session:
        admitted = {
            job.account_id
            for job in session.scalars(
                select(WorkerJob).where(
                    WorkerJob.status.in_((JobStatus.PENDING.value, JobStatus.CLAIMED.value))
                )
            ).all()
        }
    assert admitted == set(accounts)


class _BrokenDeltaProvider:
    def delta_changes(self, remote_id, cursor):
        raise RuntimeError("sibling provider outage")


class _RateLimitedDeltaProvider:
    def delta_changes(self, remote_id, cursor):
        raise RateLimitedError("slow down", retry_after_seconds=30)


class _RateLimitedMetadataProvider:
    def fetch_metadata_page(self, remote_id, cursor):
        raise RateLimitedError("slow down", retry_after_seconds=30)


def test_background_delta_provider_error_requeues_without_polluting_account():
    Session = get_session_factory()
    aid, folders = _seed_account(Session, baselines=True)
    job_id = _seed_job(
        Session, aid, folders["sent"], JobType.SYNC_FOLDER_DELTA.value, origin=ExecutionOrigin.BACKGROUND
    )
    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(delta_mod, "build_provider", lambda *a, **k: _BrokenDeltaProvider())
        assert _run(Session, job_id) is False
    finally:
        monkeypatch.undo()
    with Session() as session:
        acc = session.get(Account, aid)
        assert acc.credential_state == "valid" and acc.connectivity_state == "connected"
        retried = session.get(WorkerJob, job_id)
        assert retried.status == JobStatus.PENDING.value
        assert retried.failure_attempts == 1


def test_background_delta_rate_limited_does_not_fail_account():
    Session = get_session_factory()
    aid, folders = _seed_account(Session, baselines=True)
    job_id = _seed_job(
        Session, aid, folders["sent"], JobType.SYNC_FOLDER_DELTA.value, origin=ExecutionOrigin.BACKGROUND
    )
    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(delta_mod, "build_provider", lambda *a, **k: _RateLimitedDeltaProvider())
        assert _run(Session, job_id) is True
    finally:
        monkeypatch.undo()
    with Session() as session:
        assert session.get(Account, aid).credential_state == "valid"
        assert session.get(Account, aid).connectivity_state == "connected"


def test_background_metadata_rate_limited_does_not_fail_account():
    Session = get_session_factory()
    aid, folders = _seed_account(Session, baselines=False)
    job_id = _seed_job(
        Session, aid, folders["sent"], JobType.SYNC_FOLDER_METADATA.value, origin=ExecutionOrigin.BACKGROUND
    )
    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(engine_mod, "build_provider", lambda *a, **k: _RateLimitedMetadataProvider())
        assert _run(Session, job_id) is True
    finally:
        monkeypatch.undo()
    with Session() as session:
        assert session.get(Account, aid).credential_state == "valid"
        assert session.get(Account, aid).connectivity_state == "connected"


def test_background_permanent_auth_marks_auth_failed_and_disables():
    Session = get_session_factory()
    aid, folders = _seed_account(Session, baselines=True)
    job_id = _seed_job(
        Session, aid, folders["sent"], JobType.SYNC_FOLDER_DELTA.value, origin=ExecutionOrigin.BACKGROUND
    )

    def _auth_provider(*a, **k):
        raise PermanentAuthError("credentials rejected permanently")

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(delta_mod, "build_provider", _auth_provider)
        assert _run(Session, job_id) is False
    finally:
        monkeypatch.undo()
    with Session() as session:
        acc = session.get(Account, aid)
        assert acc.credential_state == "invalid"
        assert acc.sync_enabled is False


def test_foreground_transport_error_degrades_connectivity():
    Session = get_session_factory()
    aid, folders = _seed_account(Session, baselines=True)
    job_id = _seed_job(
        Session, aid, folders["sent"], JobType.SYNC_FOLDER_DELTA.value, origin=ExecutionOrigin.FOREGROUND
    )

    class _TransportBrokenDeltaProvider:
        def delta_changes(self, remote_id, cursor):
            raise ConnectionError("sibling provider unreachable")

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(delta_mod, "build_provider", lambda *a, **k: _TransportBrokenDeltaProvider())
        assert _run(Session, job_id) is False
    finally:
        monkeypatch.undo()
    with Session() as session:
        acc = session.get(Account, aid)
        assert acc.credential_state == "valid"
        assert acc.connectivity_state == "degraded"
        assert acc.config.get("last_connectivity_error")


def test_background_success_closes_connectivity_breaker():
    Session = get_session_factory()
    aid, _folders = _seed_account(Session, baselines=True)
    with Session() as session:
        acc = session.get(Account, aid)
        acc.connectivity_state = "unreachable"
        acc.config = {**dict(acc.config or {}), "last_connectivity_error": "OSError"}
        job = WorkerJob(
            job_type=JobType.SYNC_ACCOUNT_FOLDERS.value,
            account_id=aid,
            execution_origin=ExecutionOrigin.BACKGROUND.value,
            payload={},
            priority=60,
            status=JobStatus.CLAIMED.value,
            locked_by=_WORKER,
            attempts=1,
            dedupe_key=f"sync:{aid}",
        )
        session.add(job)
        session.commit()
        job_id = job.id
    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(
            engine_mod, "build_provider", lambda *a, **k: MemoryProvider(folders=list(_REMOTE_FOLDERS))
        )
        assert _run(Session, job_id) is True
    finally:
        monkeypatch.undo()
    with Session() as session:
        acc = session.get(Account, aid)
        assert acc.connectivity_state == "connected"
        assert "last_connectivity_error" not in (acc.config or {})


def test_foreground_success_recovers_failed_account():
    Session = get_session_factory()
    aid, _folders = _seed_account(Session, baselines=True)
    with Session() as session:
        acc = session.get(Account, aid)
        acc.connectivity_state = "unreachable"
        job = WorkerJob(
            job_type=JobType.SYNC_ACCOUNT_FOLDERS.value,
            account_id=aid,
            execution_origin=ExecutionOrigin.FOREGROUND.value,
            payload={},
            priority=60,
            status=JobStatus.CLAIMED.value,
            locked_by=_WORKER,
            attempts=1,
            dedupe_key=f"sync:{aid}",
        )
        session.add(job)
        session.commit()
        job_id = job.id
    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(
            engine_mod, "build_provider", lambda *a, **k: MemoryProvider(folders=list(_REMOTE_FOLDERS))
        )
        assert _run(Session, job_id) is True
    finally:
        monkeypatch.undo()
    with Session() as session:
        assert session.get(Account, aid).credential_state == "valid"
        assert session.get(Account, aid).connectivity_state == "connected"
