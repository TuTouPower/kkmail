"""R07: unified lock order — Targets before Bindings at every entry point.

The settlement path used to lock Binding rows before Targets while
``fail_open_targets`` (account/folder deletion) locked Targets before
Bindings; the inverted orders deadlocked on real PostgreSQL (40P01).
Both paths — and the claim/reclaim/patrol helpers — now take planning
reads first, then lock the FULL Target set of every affected request
(UUID ascending), and only then lock Binding rows.

Runs against the real PostgreSQL schema created by ``alembic upgrade head``:
locking selects carry a real ``FOR UPDATE`` clause. The pinned invariant:
in each entry point's statement stream, the first Target entity select
precedes the first Binding entity select. Entity selects render every
mapped column and are captured via before_cursor_execute; planning reads
(selecting single columns) never match.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, select

from mail_core.db.session import get_session_factory
from mail_core.mail.storage.models import (
    Account,
    SyncRequest,
    SyncRequestTarget,
    SyncRequestTargetJob,
    WorkerJob,
)
from mail_core.sync.execution import fail_open_targets, settle_job_links
from mail_core.sync.jobs import complete_job

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)

_NOW = datetime(2026, 10, 26, 12, 0, 0, tzinfo=timezone.utc)


class _Capture:
    def __init__(self, engine):
        self.engine = engine
        self.statements: list[str] = []

    def __enter__(self):
        event.listen(self.engine, "before_cursor_execute", self._record)
        return self

    def __exit__(self, *exc):
        event.remove(self.engine, "before_cursor_execute", self._record)
        return False

    def _record(self, _conn, _cursor, statement, _params, _context, _many):
        self.statements.append(" ".join(str(statement).lower().split()))


def _first_entity_select(statements: list[str], table: str) -> int | None:
    prefix = f"select {table}.id, {table}."
    for i, s in enumerate(statements):
        if s.startswith(prefix):
            return i
    return None


def _first_link_statement(statements: list[str]) -> int | None:
    for i, s in enumerate(statements):
        if "sync_request_target_jobs" not in s:
            continue
        if s.startswith("update") or (s.startswith("select") and "for update" in s):
            return i
    return None


def _seed(Session):
    account_id = uuid.uuid4()
    request_id = uuid.uuid4()
    generation = uuid.uuid4()
    job_id = uuid.uuid4()
    target_id = uuid.uuid4()
    with Session() as session:
        session.add(
            WorkerJob(
                id=job_id,
                job_type="sync_folder_delta", payload={}, status="claimed",
                run_after=_NOW, created_at=_NOW, updated_at=_NOW,
                execution_origin="foreground",
            )
        )
        session.commit()
    with Session() as session:
        session.add(
            Account(
                id=account_id,
                email=f"r07-{account_id.hex}@example.test",
                provider="imap",
                sync_enabled=True,
            )
        )
        session.add(
            SyncRequest(
                id=request_id, client_request_id=f"r07-{uuid.uuid4().hex}",
                mode="delta", trigger="manual", state="running", scope={},
                created_at=_NOW,
            )
        )
        session.add(
            SyncRequestTarget(
                id=target_id, request_id=request_id, account_id=account_id,
                target_key=f"folder:{target_id}", state="running", created_at=_NOW,
            )
        )
        session.add(
            SyncRequestTargetJob(
                id=uuid.uuid4(), target_id=target_id,
                job_id=job_id, phase="sync",
                status="running", created_at=_NOW,
            )
        )
        session.commit()
    return account_id, job_id


def _assert_targets_before_bindings(statements: list[str]) -> None:
    target_idx = _first_entity_select(statements, "sync_request_targets")
    link_idx = _first_link_statement(statements)
    assert target_idx is not None, f"no Target entity select in {statements}"
    assert link_idx is not None, f"no link statement in {statements}"
    assert target_idx < link_idx, (
        "Target lock must precede any link read or mutation:\n" + "\n".join(statements)
    )


def test_settle_locks_targets_before_bindings():
    Session = get_session_factory()
    engine = Session.kw["bind"]
    _account_id, job_id = _seed(Session)
    with _Capture(engine) as cap, Session() as session:
        job = session.get(WorkerJob, job_id)
        assert job is not None
        cap.statements.clear()
        settle_job_links(session, job, outcome="complete")
        session.commit()
    _assert_targets_before_bindings(cap.statements)


def test_fail_open_targets_locks_targets_before_bindings():
    Session = get_session_factory()
    engine = Session.kw["bind"]
    account_id, _job_id = _seed(Session)
    with _Capture(engine) as cap, Session() as session:
        fail_open_targets(
            session,
            account_id=account_id,
            error_code="account_deleted",
            safe_error="Account was deleted before the sync completed",
        )
        session.commit()
    _assert_targets_before_bindings(cap.statements)


def _seed_waiting_link(Session):
    account_id, job_id = _seed(Session)
    extra_target_id = uuid.uuid4()
    with Session() as session:
        target = session.scalar(
            select(SyncRequestTarget).where(SyncRequestTarget.account_id == account_id)
        )
        assert target is not None
        session.add(
            SyncRequestTarget(
                id=extra_target_id,
                request_id=target.request_id,
                account_id=account_id,
                target_key=f"folder:{extra_target_id}",
                state="queued",
                created_at=_NOW,
            )
        )
        link = session.scalar(
            select(SyncRequestTargetJob).where(SyncRequestTargetJob.target_id == target.id)
        )
        assert link is not None
        link.needs_successor = True
        link.status = "queued"
        link.finished_at = None
        target_id = target.id
        session.commit()
    return account_id, job_id, target_id, extra_target_id


def test_complete_job_locks_waiting_only_target_before_first_link_update(monkeypatch):
    """A waiting-only target must be locked before migrate_waiting_links UPDATE."""
    import mail_core.sync.execution as execution_mod

    Session = get_session_factory()
    engine = Session.kw["bind"]
    _account_id, job_id, target_id, extra_target_id = _seed_waiting_link(Session)
    locked_sets: list[set[uuid.UUID]] = []
    original_lock = execution_mod.lock_request_target_sets

    def _lock(session, request_ids):
        result = original_lock(session, request_ids)
        locked_sets.append(set(result))
        return result

    monkeypatch.setattr(execution_mod, "lock_request_target_sets", _lock)

    with _Capture(engine) as cap, Session() as session:
        job = session.get(WorkerJob, job_id)
        assert job is not None
        cap.statements.clear()
        successor = complete_job(session, job, worker_id=None)
        assert successor is not None
        session.commit()

    _assert_targets_before_bindings(cap.statements)
    assert any(
        {target_id, extra_target_id} <= locked for locked in locked_sets
    ), "complete_job must lock every target of the affected request"


def test_reset_links_for_job_locks_targets_before_bindings():
    from mail_core.sync.execution import reset_links_for_job

    Session = get_session_factory()
    engine = Session.kw["bind"]
    _account_id, job_id = _seed(Session)

    with _Capture(engine) as cap, Session() as session:
        job = session.get(WorkerJob, job_id)
        assert job is not None
        cap.statements.clear()
        reset_links_for_job(session, job)
        session.commit()

    _assert_targets_before_bindings(cap.statements)


def test_converge_stalled_targets_locks_targets_before_bindings():
    from mail_core.sync.execution import converge_stalled_targets

    Session = get_session_factory()
    engine = Session.kw["bind"]
    account_id, job_id = _seed(Session)
    with Session() as session:
        job = session.get(WorkerJob, job_id)
        assert job is not None
        job.status = "done"
        session.commit()

    with _Capture(engine) as cap, Session() as session:
        cap.statements.clear()
        converge_stalled_targets(session, stale_after=timedelta(seconds=-1))
        session.commit()

    _assert_targets_before_bindings(cap.statements)


def test_fail_open_and_complete_job_compete_without_deadlock(monkeypatch):
    """Two transactions closing a target and completing its job must not deadlock."""
    import threading

    import mail_core.sync.execution as execution_mod
    from mail_core.sync.execution import fail_open_targets, lock_request_target_sets

    Session = get_session_factory()
    account_id, job_id, target_id, _extra_target_id = _seed_waiting_link(Session)
    target_locked = threading.Event()
    complete_started = threading.Event()
    errors: list[BaseException] = []
    successor_holder: list[uuid.UUID] = []
    original_lock = execution_mod.lock_job_targets

    def _lock_and_signal(session, job):
        target_locked.set()
        return original_lock(session, job)

    monkeypatch.setattr(execution_mod, "lock_job_targets", _lock_and_signal)

    def _complete_job():
        try:
            with Session() as session:
                complete_started.set()
                job = session.get(WorkerJob, job_id)
                assert job is not None
                successor = complete_job(session, job, worker_id=None)
                assert successor is not None
                successor_holder.append(successor.id)
                session.commit()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    with Session() as blocking:
        target = blocking.get(SyncRequestTarget, target_id)
        assert target is not None
        lock_request_target_sets(blocking, [target.request_id])
        thread = threading.Thread(target=_complete_job)
        thread.start()
        # The completing transaction has read its waiting link and is now
        # blocked on the target lock this transaction holds.
        assert target_locked.wait(timeout=10)
        fail_open_targets(
            blocking,
            account_id=account_id,
            error_code="account_deleted",
            safe_error="Account was deleted before the sync completed",
        )
        blocking.commit()
    thread.join(timeout=30)
    assert not thread.is_alive()
    assert not errors
    assert successor_holder

    with Session() as session:
        target = session.get(SyncRequestTarget, target_id)
        assert target is not None and target.state == "failed"
