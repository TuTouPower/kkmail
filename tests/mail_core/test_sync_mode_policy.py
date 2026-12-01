"""Sync entry-point policy: every user sync is delta; new accounts build a baseline."""

from __future__ import annotations

import os
import uuid
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from mail_core.api.app import app
from mail_core.db.session import get_session_factory
from mail_core.mail.domain.enums import FolderRemoteState, JobType
from mail_core.mail.storage.models import Account, Folder, SyncCheckpoint, SyncPlan, SyncTarget, WorkerJob
from tests.mail_core.conftest import TEST_API_KEY

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _seed_account_with_inbox() -> tuple[uuid.UUID, uuid.UUID]:
    Session = get_session_factory()
    with Session() as session:
        acc = Account(
            id=uuid.uuid4(),
            email=f"mode-policy-{uuid.uuid4().hex[:6]}@example.com",
            provider="stub",
            credential_ref=f"ref-{uuid.uuid4().hex[:6]}",
            sync_enabled=True,
        )
        session.add(acc)
        session.flush()

        folder = Folder(
            id=uuid.uuid4(),
            account_id=acc.id,
            remote_id="remote-inbox",
            name="Inbox",
            role="inbox",
            remote_state=FolderRemoteState.ACTIVE.value,
        )
        session.add(folder)
        session.flush()

        cp = SyncCheckpoint(
            account_id=acc.id,
            folder_id=folder.id,
            full_scan_complete=True,
            cursor={"modseq": 10},
        )
        session.add(cp)
        session.commit()
        return acc.id, folder.id


def _post_intent(client: TestClient, scope: dict) -> dict:
    response = client.post(
        "/api/mail/sync/intents",
        json={
            "client_request_id": uuid.uuid4().hex,
            "trigger": "manual",
            "scope": scope,
        },
    )
    assert response.status_code == 202, response.text
    return response.json()


def test_sync_all_entry_creates_one_delta_maintenance_plan():
    acc_id, folder_id = _seed_account_with_inbox()
    Session = get_session_factory()
    with Session() as session:
        sent = Folder(
            account_id=acc_id,
            remote_id="Sent",
            name="Sent",
            role="sent",
            remote_state=FolderRemoteState.ACTIVE.value,
        )
        session.add(sent)
        session.flush()
        session.add(
            SyncCheckpoint(
                account_id=acc_id, folder_id=sent.id, full_scan_complete=True
            )
        )
        session.commit()
        sent_id = sent.id
    client = TestClient(app, headers={"Authorization": f"Bearer {TEST_API_KEY}"})

    data = _post_intent(client, {"kind": "maintenance_all"})
    assert data["mode"] == "delta"
    assert data["priority_class"] == "maintenance"
    assert data["target_count"] >= 3
    assert data["state"] in ("queued", "running", "complete")

    with Session() as session:
        plan = session.get(SyncPlan, uuid.UUID(data["id"]))
        assert plan is not None
        assert plan.mode == "delta"
        targets = list(
            session.scalars(select(SyncTarget).where(SyncTarget.plan_id == plan.id)).all()
        )
        by_folder = {t.folder_id: t for t in targets}
        assert by_folder[folder_id].priority_class == "foreground"
        assert by_folder[sent_id].priority_class == "background"
        discovery = [t for t in targets if t.kind == "discovery"]
        assert len(discovery) == 1
        assert discovery[0].priority_class == "background"


def test_single_account_view_entry_creates_foreground_plan():
    acc_id, _folder_id = _seed_account_with_inbox()
    client = TestClient(app, headers={"Authorization": f"Bearer {TEST_API_KEY}"})

    data = _post_intent(client, {"kind": "account", "account_id": str(acc_id)})
    assert data["mode"] == "delta"
    assert data["priority_class"] == "foreground"
    assert data["intent"]["scope"] == {"kind": "account", "account_id": str(acc_id)}


def test_new_account_without_checkpoint_builds_metadata_baseline():
    Session = get_session_factory()
    with Session() as session:
        acc = Account(
            id=uuid.uuid4(),
            email=f"new-acc-{uuid.uuid4().hex[:6]}@example.com",
            provider="stub",
            credential_ref=f"ref-{uuid.uuid4().hex[:6]}",
            sync_enabled=True,
        )
        session.add(acc)
        session.flush()

        folder = Folder(
            id=uuid.uuid4(),
            account_id=acc.id,
            remote_id="remote-new-inbox",
            name="Inbox",
            role="inbox",
            remote_state=FolderRemoteState.ACTIVE.value,
        )
        session.add(folder)
        session.commit()
        new_acc_id = acc.id

    from mail_core.providers.base import RemoteFolder
    from mail_core.sync.engine import sync_account_folders

    rf = RemoteFolder(remote_id="remote-new-inbox", name="Inbox", role="inbox", selectable=True)
    mock_provider = MagicMock()
    mock_provider.list_folders.return_value = [rf]
    mock_provider.list_folder_catalog.return_value = [rf]
    with patch("mail_core.sync.engine.build_provider", return_value=mock_provider):
        sync_account_folders(new_acc_id, worker_id="test-worker", execution_origin="foreground")

    with Session() as session:
        meta_job = session.scalar(
            select(WorkerJob).where(
                WorkerJob.account_id == new_acc_id,
                WorkerJob.job_type == JobType.SYNC_FOLDER_METADATA.value,
            )
        )
        assert meta_job is not None, "New account without baseline must enqueue SYNC_FOLDER_METADATA"
        delta_job = session.scalar(
            select(WorkerJob).where(
                WorkerJob.account_id == new_acc_id,
                WorkerJob.job_type == JobType.SYNC_FOLDER_DELTA.value,
            )
        )
        assert delta_job is None, "New account without baseline must NOT enqueue SYNC_FOLDER_DELTA"


def test_unknown_scope_and_legacy_endpoints_are_gone():
    client = TestClient(app, headers={"Authorization": f"Bearer {TEST_API_KEY}"})
    assert client.post("/api/accounts/sync-all").status_code in (404, 405)
    assert client.post(f"/api/accounts/{uuid.uuid4()}/sync").status_code in (404, 405)


def test_sync_intent_requires_csrf_for_cookie_sessions():
    from tests.mail_core.conftest import TEST_LOGIN_PASSWORD

    client = TestClient(app)
    login = client.post("/api/auth/login", json={"password": TEST_LOGIN_PASSWORD})
    assert login.status_code == 200
    missing = client.post(
        "/api/mail/sync/intents",
        json={"client_request_id": "csrf", "trigger": "manual", "scope": {"kind": "all"}},
    )
    assert missing.status_code == 403
    assert missing.json()["detail"]["csrf_error"] is True
