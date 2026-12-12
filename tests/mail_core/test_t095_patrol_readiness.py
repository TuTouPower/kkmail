"""t095: account-level patrol short-circuit and readiness probe contracts."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from mail_core.mail.domain.enums import FolderRemoteState
from mail_core.mail.storage.models import Account, Folder
from mail_core.sync.patrol import (
    PatrolConfig,
    _is_account_in_cooldown,
    reset_patrol_cooldowns,
    schedule_folder_status_patrol,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


@pytest.fixture(autouse=True)
def _clean_patrol_cooldowns():
    reset_patrol_cooldowns()
    yield
    reset_patrol_cooldowns()


def _seed_account_two_folders(session, *, email_prefix: str = "t095patrol"):
    acc = Account(
        id=uuid.uuid4(),
        email=f"{email_prefix}-{uuid.uuid4().hex[:6]}@example.com",
        provider="stub",
        credential_ref=f"ref-{uuid.uuid4().hex[:6]}",
        sync_enabled=True,
    )
    session.add(acc)
    session.flush()
    folders = []
    for role in ("sent", "trash"):
        folder = Folder(
            id=uuid.uuid4(),
            account_id=acc.id,
            remote_id=f"remote-{role}-{uuid.uuid4().hex[:6]}",
            name=role,
            role=role,
            remote_state=FolderRemoteState.ACTIVE.value,
        )
        session.add(folder)
        folders.append(folder)
    session.flush()
    return acc, folders


class _FailOnceProvider:
    def __init__(self, exc: Exception):
        self.exc = exc
        self.probed: list[str] = []

    def probe_folder_status(self, folder_remote_id: str):
        self.probed.append(folder_remote_id)
        raise self.exc


def _cfg() -> PatrolConfig:
    return PatrolConfig(enabled=True, interval_s=0.0, max_probes=200, max_unprobed_s=0.0)


def test_ac004_transport_failure_short_circuits_remaining_folders():
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, _folders = _seed_account_two_folders(session)
        session.commit()
        acc_id = acc.id

    now = datetime.now(timezone.utc)
    provider = _FailOnceProvider(ConnectionError("transport down"))
    with Session() as session:
        result = schedule_folder_status_patrol(
            session,
            config=_cfg(),
            provider_factory=lambda account: provider,
            now=now,
        )
        session.commit()
        assert len(provider.probed) == 1
        assert result.failed >= 1

    with Session() as session:
        acc = session.get(Account, acc_id)
        assert acc.connectivity_state == "connected"
        assert "patrol_cooldown_until" not in (acc.config or {})
        assert _is_account_in_cooldown(acc_id, now) is True


def test_ac006_committed_business_state_survives_restart_and_recovers_push():
    """t0243: committed DB state survives a coordinator restart; pending
    remote_operations are re-enqueued by the recovery scan on start."""
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.remote_ops import enqueue_remote_operation
    from mail_core.mail.storage.models import Message
    from mail_core.sync.coordinator import get_coordinator_pool, reset_coordinator_pool_for_tests

    Session = get_session_factory()
    acc_id = uuid.uuid4()
    with Session() as session:
        acc = Account(
            id=acc_id,
            email=f"durable-{uuid.uuid4().hex[:6]}@example.com",
            provider="imap",
            credential_ref="ref",
            sync_enabled=True,
        )
        session.add(acc)
        session.flush()
        session.add(Message(account_id=acc_id, remote_id="durable-1", subject="kept"))
        enqueue_remote_operation(
            session,
            account_id=acc_id,
            entity_key="msg:durable-1:read",
            op_type="mark_read",
            desired_state={"remote_id": "durable-1", "folder_remote_id": "INBOX", "is_read": True},
        )
        session.commit()

    # Simulate restart: fresh pool registry, then start (recovery scan).
    reset_coordinator_pool_for_tests()
    pool = get_coordinator_pool()
    try:
        pool.start()
        assert any(
            t.account_id == acc_id and t.job_type == "remote_operation_push"
            for t in pool.snapshot()
        )
    finally:
        pool.stop()
    with Session() as session:
        assert session.get(Account, acc_id) is not None
        assert session.scalar(select(Message.id).where(Message.account_id == acc_id)) is not None
