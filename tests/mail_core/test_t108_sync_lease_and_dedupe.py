"""t108: exception-safe lease release and the single folder-discovery dedupe key."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

import mail_core.sync.engine as engine_mod
import mail_core.worker.main as worker_main
from mail_core.accounts.service import enqueue_account_sync
from mail_core.db.session import get_session_factory
from mail_core.mail.application.sync_plans import create_sync_plan
from mail_core.sync.planner import admit_sync_targets
from mail_core.mail.domain.enums import FolderRemoteState
from mail_core.mail.storage.models import (
    Account,
    AccountSyncLease,
    Folder,
    Message,
    SyncCheckpoint,
    WorkerJob,
)
from mail_core.providers.base import MetadataPage
from mail_core.sync.leases import acquire_lease, release_lease
from mail_core.sync.remote_push_move import persist_move_remote_state

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _account(session, *, sync_enabled: bool = True) -> Account:
    account = Account(
        id=uuid.uuid4(),
        email=f"t108-key-{uuid.uuid4().hex[:8]}@example.test",
        provider="imap",
        config={},
        sync_enabled=sync_enabled,
        connectivity_state="connected",
        credential_state="valid",
    )
    session.add(account)
    session.flush()
    return account


def _folder(session, account: Account, *, role: str = "inbox", remote_id: str = "INBOX") -> Folder:
    folder = Folder(
        account_id=account.id,
        remote_id=remote_id,
        name=remote_id,
        role=role,
        remote_state=FolderRemoteState.ACTIVE.value,
    )
    session.add(folder)
    session.flush()
    return folder


def _lease_row(session, account_id: uuid.UUID) -> AccountSyncLease | None:
    return session.get(AccountSyncLease, account_id)


def _assert_released(account_id: uuid.UUID) -> None:
    Session = get_session_factory()
    with Session() as session:
        row = _lease_row(session, account_id)
        assert row is not None
        expires = row.lease_expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        assert expires <= datetime.now(timezone.utc)


def test_metadata_final_write_error_releases_lease_in_independent_transaction(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account = _account(session)
        folder = _folder(session, account)
        session.add(
            SyncCheckpoint(
                account_id=account.id,
                folder_id=folder.id,
                full_scan_complete=True,
                cursor={},
            )
        )
        session.commit()
        account_id, folder_id = account.id, folder.id

    class _Provider:
        def fetch_metadata_page(self, _remote_id, _cursor):
            return MetadataPage(items=[], next_cursor={"uid_next": 1}, exhausted=True)

    monkeypatch.setattr(engine_mod, "build_provider", lambda *_a, **_k: _Provider())

    def _boom(*_a, **_k):
        raise RuntimeError("final write exploded")

    monkeypatch.setattr(engine_mod, "enqueue_job", _boom)
    with pytest.raises(RuntimeError, match="final write exploded"):
        engine_mod.sync_folder_metadata(
            account_id, folder_id, worker_id="w-t108-meta", store=object(), execution_origin="foreground"
        )
    _assert_released(account_id)

    # A follow-up execution can claim the account immediately (no TTL wait).
    with Session() as session:
        acquire_lease(session, account_id=account_id, owner_id="w-next")
        session.commit()


def test_discovery_final_write_error_releases_lease(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account = _account(session)
        session.commit()
        account_id = account.id

    class _Provider:
        def list_folder_catalog(self):
            from mail_core.providers.base import RemoteFolder

            return [RemoteFolder(remote_id="INBOX", name="INBOX", role="inbox", selectable=True)]

    monkeypatch.setattr(engine_mod, "build_provider", lambda *_a, **_k: _Provider())

    def _boom(*_a, **_k):
        raise RuntimeError("discovery write exploded")

    monkeypatch.setattr(engine_mod, "enqueue_job", _boom)
    with pytest.raises(RuntimeError, match="discovery write exploded"):
        engine_mod.sync_account_folders(
            account_id, worker_id="w-t108-disc", store=object(), execution_origin="foreground"
        )
    _assert_released(account_id)


def test_cleanup_failure_does_not_mask_original_exception(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account = _account(session)
        folder = _folder(session, account)
        session.add(
            SyncCheckpoint(
                account_id=account.id,
                folder_id=folder.id,
                full_scan_complete=True,
                cursor={},
            )
        )
        session.commit()
        account_id, folder_id = account.id, folder.id

    class _Provider:
        def fetch_metadata_page(self, _remote_id, _cursor):
            return MetadataPage(items=[], next_cursor={"uid_next": 1}, exhausted=True)

    monkeypatch.setattr(engine_mod, "build_provider", lambda *_a, **_k: _Provider())

    def _boom(*_a, **_k):
        raise RuntimeError("original failure")

    monkeypatch.setattr(engine_mod, "enqueue_job", _boom)
    monkeypatch.setattr(
        engine_mod,
        "release_lease",
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("cleanup failed")),
    )
    with pytest.raises(RuntimeError, match="original failure"):
        engine_mod.sync_folder_metadata(
            account_id, folder_id, worker_id="w-t108-mask", store=object(), execution_origin="foreground"
        )


def test_old_lease_owner_does_not_release_a_new_lease():
    Session = get_session_factory()
    with Session() as session:
        account = _account(session)
        session.commit()
        account_id = account.id

    with Session() as session:
        first = acquire_lease(session, account_id=account_id, owner_id="w-old")
        session.commit()
        old_token = first.fencing_token
        lease = _lease_row(session, account_id)
        lease.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()

    with Session() as session:
        second = acquire_lease(session, account_id=account_id, owner_id="w-new")
        session.commit()
        new_token = second.fencing_token
    assert new_token > old_token

    engine_mod._release_lease_after_failed_write(
        Session, account_id=account_id, worker_id="w-old", fencing_token=old_token
    )
    with Session() as session:
        lease = _lease_row(session, account_id)
        assert lease is not None
        assert lease.owner_id == "w-new"
        assert lease.fencing_token == new_token
        expires = lease.lease_expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        assert expires > datetime.now(timezone.utc)


def test_lease_busy_schedules_discovery_followup_without_failure():
    Session = get_session_factory()
    with Session() as session:
        account = _account(session)
        session.commit()
        account_id = account.id
    with Session() as session:
        holder = acquire_lease(session, account_id=account_id, owner_id="w-holder", ttl=timedelta(minutes=5))
        session.commit()
        holder_token = holder.fencing_token

    with Session() as session:
        request_id = uuid.uuid4()
        result = engine_mod.sync_account_folders(
            account_id,
            worker_id="w-busy",
            execution_origin="foreground",
            request_id=request_id,
        )
        session.commit()
    assert result["status"] == "lease_busy"
    assert result["followup_scheduled"] is True

    with Session() as session:
        followup = session.scalar(
            select(WorkerJob).where(
                WorkerJob.account_id == account_id,
                WorkerJob.dedupe_key == f"sync:{account_id}",
                WorkerJob.status == "pending",
            )
        )
        assert followup is not None
        release_lease(session, account_id=account_id, owner_id="w-holder", fencing_token=holder_token)
        session.commit()


def test_four_discovery_entry_points_use_the_unified_key():
    Session = get_session_factory()

    # 1. account initialization / manual account sync helper
    with Session() as session:
        account = _account(session)
        message = Message(account_id=account.id, remote_id="move-1", subject="s", sort_time=datetime.now(timezone.utc))
        session.add(message)
        session.flush()
        folder = _folder(session, account)
        session.commit()
        account_id, message_id = account.id, message.id
    with Session() as session:
        enqueue_account_sync(session, account_id, execution_origin="foreground")
        session.commit()
    with Session() as session:
        job = session.scalar(
            select(WorkerJob).where(
                WorkerJob.account_id == account_id,
                WorkerJob.job_type == "sync_account_folders",
            )
        )
        assert job is not None and job.dedupe_key == f"sync:{account_id}"
        job.status = "done"
        session.commit()

    # 2. user sync plan for an account with no discovered folders resolves a
    # foreground discovery target (account initialization topology).
    with Session() as session:
        discovery_account = _account(session)
        session.commit()
        discovery_account_id = discovery_account.id
    with Session() as session:
        plan, created = create_sync_plan(
            session,
            client_request_id=f"t108-discovery-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "maintenance_account", "account_id": str(discovery_account_id)},
        )
        session.commit()
        assert created is True
        assert plan.state in ("queued", "running")
    with Session() as session:
        assert admit_sync_targets(session, limit=1, allow_background=False) == 1
        session.commit()
    with Session() as session:
        job = session.scalar(
            select(WorkerJob).where(
                WorkerJob.account_id == discovery_account_id,
                WorkerJob.job_type == "sync_account_folders",
                WorkerJob.status == "pending",
            )
        )
        assert job is not None and job.dedupe_key == f"sync:{discovery_account_id}"
        job.status = "done"
        session.commit()

    # 3. remote move fallback when the destination folder is unknown
    with Session() as session:
        persist_move_remote_state(
            session,
            account_id=account_id,
            provider_type="imap",
            op_type="move",
            desired_state={"remote_id": "move-1", "folder_remote_id": "INBOX", "dest_folder_remote_id": "Unknown"},
            remote_state={"remote_id": "move-1-new", "folder_remote_id": "Unknown"},
        )
        session.commit()
    with Session() as session:
        job = session.scalar(
            select(WorkerJob).where(
                WorkerJob.account_id == account_id,
                WorkerJob.job_type == "sync_account_folders",
                WorkerJob.status == "pending",
            )
        )
        assert job is not None and job.dedupe_key == f"sync:{account_id}"
        job.status = "done"
        session.commit()

    # 4. recovery sweep after a successful unreachable probe
    with Session() as session:
        recovery = _account(session)
        token = "t108-claim"
        recovery.connectivity_state = "unreachable"
        recovery.config = {worker_main._CFG_UNREACHABLE_PROBE_CLAIM_TOKEN: token}
        session.commit()
        recovery_id = recovery.id
    with Session() as session:
        worker_main._settle_unreachable_probe_result(
            session,
            account_id=recovery_id,
            probe_exc=None,
            claim_token=token,
            now=datetime.now(timezone.utc),
        )
        session.commit()
    with Session() as session:
        job = session.scalar(
            select(WorkerJob).where(
                WorkerJob.account_id == recovery_id,
                WorkerJob.job_type == "sync_account_folders",
            )
        )
        assert job is not None and job.dedupe_key == f"sync:{recovery_id}"


def test_lease_busy_handler_completes_without_consuming_failure_budget():
    from mail_core.worker.handlers import handle_job

    Session = get_session_factory()
    with Session() as session:
        account = _account(session)
        session.add(
            WorkerJob(
                job_type="sync_account_folders",
                account_id=account.id,
                payload={},
                status="claimed",
                locked_by="w-busy-job",
                locked_at=datetime.now(timezone.utc),
                priority=50,
                dedupe_key=f"sync:{account.id}",
                execution_origin="foreground",
            )
        )
        session.commit()
        account_id = account.id
    with Session() as session:
        original_job_id = session.scalar(
            select(WorkerJob.id).where(
                WorkerJob.account_id == account_id,
                WorkerJob.status == "claimed",
            )
        )
        assert original_job_id is not None
        holder = acquire_lease(
            session, account_id=account_id, owner_id="w-holder", ttl=timedelta(minutes=5)
        )
        session.commit()
        holder_token = holder.fencing_token

    with Session() as session:
        job = session.scalar(
            select(WorkerJob).where(
                WorkerJob.account_id == account_id,
                WorkerJob.status == "claimed",
            )
        )
        assert job is not None
        assert handle_job(session, job, worker_id="w-busy-job") is True
        session.commit()

    with Session() as session:
        job = session.get(WorkerJob, original_job_id)
        assert job is not None
        assert job.status == "done"
        assert job.failure_attempts == 0
        release_lease(session, account_id=account_id, owner_id="w-holder", fencing_token=holder_token)
        session.commit()
