"""t108: per-item remote push settlement, unknown outcomes and safe reconciliation."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

import mail_core.sync.remote_push as remote_push_mod
from mail_core.db.session import get_session_factory
from mail_core.mail.application.remote_ops import (
    OUTCOME_UNKNOWN_MARKER,
    reclaim_stale_in_progress,
)
from mail_core.mail.storage.models import (
    Account,
    Folder,
    Message,
    MessageLocation,
    RemoteOperation,
    WorkerJob,
)
from mail_core.providers.base import RemoteOperationResult
from mail_core.net.bulkhead import EndpointCircuitOpenError

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _seed_account(session) -> uuid.UUID:
    account = Account(
        id=uuid.uuid4(),
        email=f"t108-push-{uuid.uuid4().hex[:8]}@example.test",
        provider="imap",
        config={},
        sync_enabled=True,
    )
    session.add(account)
    session.flush()
    return account.id


def _seed_ops(account_id: uuid.UUID, count: int) -> list[uuid.UUID]:
    """First 100 flag ops, next 100 move ops, final 50 flag ops."""
    Session = get_session_factory()
    now = datetime.now(timezone.utc)
    with Session() as session:
        ops = []
        for index in range(count):
            if 100 <= index < 200:
                op = RemoteOperation(
                    account_id=account_id,
                    entity_key=f"msg:move-{index}:move",
                    op_type="move",
                    desired_state={
                        "remote_id": f"push-{index}",
                        "folder_remote_id": "INBOX",
                        "dest_folder_remote_id": "Archive",
                    },
                    status="pending",
                    created_at=now + timedelta(seconds=index),
                )
            else:
                op = RemoteOperation(
                    account_id=account_id,
                    entity_key=f"msg:push-{index}:read",
                    op_type="mark_read",
                    desired_state={"remote_id": f"push-{index}", "is_read": True},
                    status="pending",
                    created_at=now + timedelta(seconds=index),
                )
            session.add(op)
            ops.append(op)
        session.commit()
        return [op.id for op in ops]


def _seed_move_messages(account_id: uuid.UUID, indexes: range) -> tuple[dict[int, uuid.UUID], uuid.UUID]:
    Session = get_session_factory()
    now = datetime.now(timezone.utc)
    with Session() as session:
        inbox = Folder(account_id=account_id, remote_id="INBOX", name="INBOX", role="inbox")
        archive = Folder(account_id=account_id, remote_id="Archive", name="Archive", role="archive")
        session.add_all([inbox, archive])
        session.flush()
        ids: dict[int, uuid.UUID] = {}
        for index in indexes:
            message = Message(
                account_id=account_id,
                remote_id=f"push-{index}",
                subject=f"Move {index}",
                sort_time=now,
            )
            session.add(message)
            session.flush()
            session.add(MessageLocation(message_id=message.id, folder_id=inbox.id, uid=index))
            ids[index] = message.id
        session.commit()
        return ids, archive.id


def _status_by_id(op_ids: list[uuid.UUID]) -> dict[uuid.UUID, RemoteOperation]:
    Session = get_session_factory()
    with Session() as session:
        return {
            op.id: op
            for op in session.scalars(
                select(RemoteOperation).where(RemoteOperation.id.in_(op_ids))
            ).all()
        }


class _PartialChunkProvider:
    def __init__(self):
        self.calls: list[list[uuid.UUID]] = []

    def apply_remote_operations(self, chunk):
        self.calls.append([item.op_id for item in chunk])
        if len(self.calls) == 1:
            return [
                (
                    item.op_id,
                    RemoteOperationResult(
                        success=True,
                        remote_state=(
                            {
                                "remote_id": f"push-{item.desired_state['remote_id'].split('-')[-1]}-new",
                                "folder_remote_id": "Archive",
                                "uid": 9,
                            }
                            if item.op_type == "move"
                            else {"is_read": True}
                        ),
                    ),
                )
                for item in chunk
            ]
        if len(self.calls) == 2:
            def _yield_then_raise():
                for item in chunk[:10]:
                    assert item.op_type == "move"
                    yield item.op_id, RemoteOperationResult(
                        success=True,
                        remote_state={
                            "remote_id": f"push-{item.desired_state['remote_id'].split('-')[-1]}-new",
                            "folder_remote_id": "Archive",
                            "uid": 9,
                        },
                    )
                raise RuntimeError("provider batch exploded")

            return _yield_then_raise()
        return [(item.op_id, RemoteOperationResult(success=True, remote_state={"is_read": True})) for item in chunk]


def test_partial_chunks_settle_definitive_results_and_mark_unknown_and_unexecuted(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account_id = _seed_account(session)
        session.commit()
    message_ids, archive_id = _seed_move_messages(account_id, range(100, 110))
    op_ids = _seed_ops(account_id, 250)
    provider = _PartialChunkProvider()
    monkeypatch.setattr(remote_push_mod, "build_provider", lambda *_a, **_k: provider)

    result = remote_push_mod.push_remote_operations(
        account_id, worker_id="w-t108-partial", execution_origin="foreground"
    )

    assert result["status"] == "ok"
    assert result["pushed"] == 110, result
    assert result["failed"] == 0, result
    assert provider.calls == [op_ids[:100], op_ids[100:200]]

    rows = _status_by_id(op_ids)
    for op_id in op_ids[:110]:
        assert rows[op_id].status == "done", (op_id, rows[op_id].status)
    for op_id in op_ids[110:200]:
        assert rows[op_id].status == "in_progress"
        assert rows[op_id].last_error and OUTCOME_UNKNOWN_MARKER in rows[op_id].last_error
    for op_id in op_ids[200:]:
        assert rows[op_id].status == "pending"
        assert rows[op_id].next_attempt_at is not None
        assert rows[op_id].next_attempt_at > datetime.now(timezone.utc)

    with Session() as session:
        for index, message_id in message_ids.items():
            message = session.get(Message, message_id)
            assert message is not None and message.remote_id == f"push-{index}-new"
            assert session.scalar(
                select(MessageLocation.id).where(
                    MessageLocation.message_id == message_id,
                    MessageLocation.folder_id == archive_id,
                )
            ) is not None

    # The unknown move rows are not replayed on the next push; only the
    # unexecuted tail becomes work again.
    with Session() as session:
        for op_id in op_ids[110:200]:
            row = session.get(RemoteOperation, op_id)
            row.updated_at = datetime.now(timezone.utc) - timedelta(hours=1)
            row.next_attempt_at = None
        for op_id in op_ids[200:]:
            row = session.get(RemoteOperation, op_id)
            row.next_attempt_at = None
        session.commit()
    provider.calls.clear()
    remote_push_mod.push_remote_operations(
        account_id, worker_id="w-t108-partial-2", execution_origin="foreground"
    )
    replayed = {op_id for call in provider.calls for op_id in call}
    assert replayed == set(op_ids[200:])
    assert not (replayed & set(op_ids[110:200]))


def test_capacity_error_keeps_successful_chunk_done_and_defers_only_unexecuted(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account_id = _seed_account(session)
        session.commit()
    op_ids = _seed_ops(account_id, 250)

    class _CapacityProvider:
        def __init__(self):
            self.calls = 0

        def apply_remote_operations(self, chunk):
            self.calls += 1
            if self.calls == 1:
                return [(item.op_id, RemoteOperationResult(success=True, remote_state={"is_read": True})) for item in chunk]
            raise EndpointCircuitOpenError(
                "capacity", endpoint=("direct", "imap.example.test", 993), retry_after_s=30.0
            )

    provider = _CapacityProvider()
    monkeypatch.setattr(remote_push_mod, "build_provider", lambda *_a, **_k: provider)
    result = remote_push_mod.push_remote_operations(
        account_id, worker_id="w-t108-capacity", execution_origin="foreground"
    )

    assert result["status"] == "capacity_unavailable"
    assert result["pushed"] == 100, result
    rows = _status_by_id(op_ids)
    for op_id in op_ids[:100]:
        assert rows[op_id].status == "done"
    # A capacity failure is a pre-dispatch control failure: the chunk never
    # executed and is deferred with the untouched tail.
    for op_id in op_ids[100:]:
        assert rows[op_id].status == "pending"
        assert rows[op_id].next_attempt_at is not None
        assert rows[op_id].next_attempt_at > datetime.now(timezone.utc) + timedelta(seconds=20)
        assert rows[op_id].attempts == 0


def test_old_executor_cannot_clear_a_new_claim(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account_id = _seed_account(session)
        session.commit()
    op_ids = _seed_ops(account_id, 3)
    raced_id = op_ids[0]

    class _RacingProvider:
        def apply_remote_operations(self, chunk):
            with Session() as race:
                row = race.get(RemoteOperation, raced_id)
                row.status = "in_progress"
                row.attempts = int(row.attempts or 0) + 1
                row.updated_at = datetime.now(timezone.utc) + timedelta(seconds=5)
                race.commit()
            return [
                (
                    item.op_id,
                    RemoteOperationResult(success=True, remote_state={"is_read": True}),
                )
                for item in chunk
            ]

    monkeypatch.setattr(remote_push_mod, "build_provider", lambda *_a, **_k: _RacingProvider())
    result = remote_push_mod.push_remote_operations(
        account_id, worker_id="w-t108-old", execution_origin="foreground"
    )

    assert result["pushed"] == 2, result
    rows = _status_by_id(op_ids)
    assert rows[raced_id].status == "in_progress"
    assert rows[raced_id].last_error is None


def test_reclaim_never_replays_unknown_move_or_trash():
    Session = get_session_factory()
    with Session() as session:
        account_id = _seed_account(session)
        session.commit()
    op_ids = _seed_ops(account_id, 4)
    with Session() as session:
        move = session.get(RemoteOperation, op_ids[0])
        move.op_type = "move"
        move.desired_state = {"remote_id": "m", "folder_remote_id": "INBOX", "dest_folder_remote_id": "Archive"}
        mark_unknown = session.get(RemoteOperation, op_ids[2])
        mark_unknown.last_error = f"{OUTCOME_UNKNOWN_MARKER}: batch exploded"
        trash = session.get(RemoteOperation, op_ids[3])
        trash.op_type = "trash"
        trash.desired_state = {
            "remote_id": "t",
            "folder_remote_id": "INBOX",
            "trash_folder_remote_id": "Trash",
        }
        for row in (
            session.get(RemoteOperation, op_ids[1]),
            move,
            mark_unknown,
            trash,
        ):
            row.status = "in_progress"
            row.updated_at = datetime.now(timezone.utc) - timedelta(hours=1)
        session.commit()

    with Session() as session:
        reclaimed = reclaim_stale_in_progress(session, older_than=timedelta(minutes=15))
        session.commit()
    assert reclaimed == 1
    rows = _status_by_id(op_ids)
    assert rows[op_ids[1]].status == "pending"
    for op_id in (op_ids[0], op_ids[2], op_ids[3]):
        assert rows[op_id].status == "in_progress"


def _seed_move_state(account_id: uuid.UUID, *, remote_id: str, target_reflected: bool) -> uuid.UUID:
    Session = get_session_factory()
    now = datetime.now(timezone.utc)
    with Session() as session:
        inbox = Folder(account_id=account_id, remote_id="INBOX", name="INBOX", role="inbox")
        archive = Folder(account_id=account_id, remote_id="Archive", name="Archive", role="archive")
        session.add_all([inbox, archive])
        session.flush()
        message = Message(account_id=account_id, remote_id=remote_id, subject="Reconcile", sort_time=now)
        session.add(message)
        session.flush()
        if target_reflected:
            session.add(MessageLocation(message_id=message.id, folder_id=archive.id, uid=7))
        else:
            session.add(MessageLocation(message_id=message.id, folder_id=inbox.id, uid=1))
        session.commit()
        return message.id


def _seed_unknown_move(account_id: uuid.UUID, *, source_remote_id: str, age: timedelta) -> uuid.UUID:
    Session = get_session_factory()
    with Session() as session:
        op = RemoteOperation(
            account_id=account_id,
            entity_key=f"msg:{source_remote_id}:move",
            op_type="move",
            desired_state={
                "remote_id": source_remote_id,
                "folder_remote_id": "INBOX",
                "dest_folder_remote_id": "Archive",
            },
            status="in_progress",
            last_error=f"{OUTCOME_UNKNOWN_MARKER}: batch exploded",
            updated_at=datetime.now(timezone.utc) - age,
        )
        session.add(op)
        session.commit()
        return op.id


class _ReconcileProvider:
    def __init__(self):
        self.calls: list[list[uuid.UUID]] = []

    def apply_remote_operations(self, chunk):
        self.calls.append([item.op_id for item in chunk])
        return [
            (
                item.op_id,
                RemoteOperationResult(
                    success=True,
                    remote_state={
                        "remote_id": "recon-new",
                        "folder_remote_id": "Archive",
                        "uid": 9,
                    },
                ),
            )
            for item in chunk
        ]


def test_unknown_move_unchanged_after_grace_is_retried_once(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account_id = _seed_account(session)
        session.commit()
    message_id = _seed_move_state(account_id, remote_id="recon-1", target_reflected=False)
    op_id = _seed_unknown_move(account_id, source_remote_id="recon-1", age=timedelta(minutes=16))
    provider = _ReconcileProvider()
    monkeypatch.setattr(remote_push_mod, "build_provider", lambda *_a, **_k: provider)

    result = remote_push_mod.push_remote_operations(
        account_id, worker_id="w-t108-reconcile", execution_origin="foreground"
    )
    assert result["pushed"] == 1, result
    assert provider.calls == [[op_id]]
    with Session() as session:
        op = session.get(RemoteOperation, op_id)
        assert op is not None and op.status == "done"
        assert op.last_error is None
        assert session.get(Message, message_id).remote_id == "recon-new"


def test_unknown_move_already_reflected_is_settled_without_replay(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account_id = _seed_account(session)
        session.commit()
    _seed_move_state(account_id, remote_id="recon-1", target_reflected=True)
    op_id = _seed_unknown_move(account_id, source_remote_id="recon-1", age=timedelta(minutes=16))
    provider = _ReconcileProvider()
    monkeypatch.setattr(remote_push_mod, "build_provider", lambda *_a, **_k: provider)

    result = remote_push_mod.push_remote_operations(
        account_id, worker_id="w-t108-reconciled", execution_origin="foreground"
    )
    assert result["pushed"] == 0, result
    assert provider.calls == []
    with Session() as session:
        op = session.get(RemoteOperation, op_id)
        assert op is not None and op.status == "done"


def test_fresh_unknown_move_waits_for_grace_and_schedules_reconcile(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account_id = _seed_account(session)
        session.commit()
    _seed_move_state(account_id, remote_id="recon-1", target_reflected=False)
    op_id = _seed_unknown_move(account_id, source_remote_id="recon-1", age=timedelta(minutes=1))
    provider = _ReconcileProvider()
    monkeypatch.setattr(remote_push_mod, "build_provider", lambda *_a, **_k: provider)

    remote_push_mod.push_remote_operations(
        account_id, worker_id="w-t108-fresh", execution_origin="foreground"
    )
    with Session() as session:
        op = session.get(RemoteOperation, op_id)
        assert op is not None and op.status == "in_progress"
        followup = session.scalar(
            select(WorkerJob).where(
                WorkerJob.account_id == account_id,
                WorkerJob.dedupe_key == f"remote-op-push:{account_id}",
                WorkerJob.status == "pending",
            )
        )
        assert followup is not None
        assert followup.run_after > datetime.now(timezone.utc)


def test_provider_build_failure_returns_claimed_ops_to_pending(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account_id = _seed_account(session)
        session.commit()
    op_ids = _seed_ops(account_id, 2)

    def _boom(*_a, **_k):
        raise ValueError("provider config invalid")

    monkeypatch.setattr(remote_push_mod, "build_provider", _boom)
    with pytest.raises(ValueError, match="provider config invalid"):
        remote_push_mod.push_remote_operations(
            account_id, worker_id="w-t108-build", execution_origin="foreground"
        )

    rows = _status_by_id(op_ids)
    for op_id in op_ids:
        assert rows[op_id].status == "pending"
        assert rows[op_id].attempts == 0
        assert rows[op_id].next_attempt_at is not None


def test_unknown_move_with_source_location_gone_settles_done(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account_id = _seed_account(session)
        session.commit()
    message_id = _seed_move_state(account_id, remote_id="recon-1", target_reflected=True)
    with Session() as session:
        message = session.get(Message, message_id)
        assert message is not None
        session.query(MessageLocation).filter(
            MessageLocation.message_id == message_id
        ).delete()
        other = Folder(account_id=account_id, remote_id="Other", name="Other", role="other")
        session.add(other)
        session.flush()
        session.add(MessageLocation(message_id=message_id, folder_id=other.id, uid=2))
        session.commit()
    op_id = _seed_unknown_move(account_id, source_remote_id="recon-1", age=timedelta(minutes=16))
    provider = _ReconcileProvider()
    monkeypatch.setattr(remote_push_mod, "build_provider", lambda *_a, **_k: provider)

    result = remote_push_mod.push_remote_operations(
        account_id, worker_id="w-t108-source-gone", execution_origin="foreground"
    )
    assert result["pushed"] == 0, result
    assert provider.calls == []
    with Session() as session:
        op = session.get(RemoteOperation, op_id)
        assert op is not None and op.status == "done"


def test_unknown_move_without_source_identity_fails(monkeypatch):
    Session = get_session_factory()
    with Session() as session:
        account_id = _seed_account(session)
        session.commit()
    with Session() as session:
        op = RemoteOperation(
            account_id=account_id,
            entity_key="msg:missing:move",
            op_type="move",
            desired_state={"folder_remote_id": "INBOX", "dest_folder_remote_id": "Archive"},
            status="in_progress",
            last_error=f"{OUTCOME_UNKNOWN_MARKER}: batch exploded",
            updated_at=datetime.now(timezone.utc) - timedelta(minutes=16),
        )
        session.add(op)
        session.commit()
        op_id = op.id
    provider = _ReconcileProvider()
    monkeypatch.setattr(remote_push_mod, "build_provider", lambda *_a, **_k: provider)

    remote_push_mod.push_remote_operations(
        account_id, worker_id="w-t108-no-source", execution_origin="foreground"
    )
    assert provider.calls == []
    with Session() as session:
        op = session.get(RemoteOperation, op_id)
        assert op is not None and op.status == "failed"
        assert "no source identity" in (op.last_error or "")
