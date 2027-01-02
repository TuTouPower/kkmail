"""Concurrent verification-code scan eligibility maintenance."""

from __future__ import annotations

import os
import threading
import time
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select, text, update

from mail_core.db.session import get_engine, get_session_factory
from mail_core.mail.storage.models import Account, Folder, Message, MessageLocation

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="PG required",
)


def _now() -> object:
    return datetime.now(timezone.utc)


def _account(email_prefix: str) -> Account:
    return Account(
        email=f"{email_prefix}-{uuid.uuid4().hex}@example.org",
        provider="imap",
        config={},
    )


def _folder(account: Account, *, role: str = "inbox") -> Folder:
    return Folder(
        account_id=account.id,
        remote_id=f"{role}-{uuid.uuid4().hex}",
        name=role,
        role=role,
    )


def _wait_for_backend_lock(engine, pid: int, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as observer:
        while time.monotonic() < deadline:
            wait_type = observer.execute(
                text("SELECT wait_event_type FROM pg_stat_activity WHERE pid = :pid"),
                {"pid": pid},
            ).scalar_one_or_none()
            if wait_type == "Lock":
                return
            time.sleep(0.02)
    raise AssertionError(f"backend {pid} did not block on a lock")


def _wait_for_key(values: dict, key: str, timeout: float = 5.0) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if key in values:
            return values[key]
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {key}")


def _thread(target) -> tuple[threading.Thread, list[BaseException]]:
    errors: list[BaseException] = []

    def run():
        try:
            target()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, errors


def _message_for_account_id(account_id, *, subject: str = "验证码 123456") -> Message:
    return Message(
        account_id=account_id,
        remote_id=uuid.uuid4().hex,
        subject=subject,
        from_address="sender@example.org",
        sort_time=_now(),
    )


def test_scan_eligibility_serializes_concurrent_account_and_folder_changes():
    Session = get_session_factory()
    engine = get_engine()

    def setup(prefix: str):
        with Session.begin() as db:
            account = _account(prefix)
            db.add(account)
            db.flush()
            folder = _folder(account, role="inbox")
            db.add(folder)
            db.flush()
            return account.id, folder.id

    def message_state(message_id):
        with Session() as db:
            return db.scalar(select(Message.scan_eligible).where(Message.id == message_id))

    # Account disable holds the account row; a concurrent location write must wait and see disabled state.
    account_id, folder_id = setup("concurrent-disable")
    blocker = Session()
    try:
        blocker.execute(update(Account).where(Account.id == account_id).values(sync_enabled=False))
        blocker.flush()
        pids: dict[str, int] = {}
        created: list[uuid.UUID] = []

        def insert_message():
            with Session.begin() as worker:
                pids["insert"] = worker.scalar(select(func.pg_backend_pid()))
                message = _message_for_account_id(account_id)
                worker.add(message)
                worker.flush()
                created.append(message.id)
                worker.add(MessageLocation(message_id=message.id, folder_id=folder_id))
                worker.flush()

        thread, errors = _thread(insert_message)
        _wait_for_backend_lock(engine, _wait_for_key(pids, "insert"))
        blocker.commit()
        thread.join(timeout=5)
        assert not errors and not thread.is_alive()
        assert message_state(created[0]) is False
    finally:
        blocker.close()

    # Location write holds parent locks; a concurrent account disable waits and still invalidates the committed message.
    account_id, folder_id = setup("concurrent-disable-reverse")
    release = threading.Event()
    inserted = threading.Event()
    pids = {}
    created = []

    def hold_insert():
        with Session.begin() as worker:
            pids["insert"] = worker.scalar(select(func.pg_backend_pid()))
            message = _message_for_account_id(account_id)
            worker.add(message)
            worker.flush()
            created.append(message.id)
            worker.add(MessageLocation(message_id=message.id, folder_id=folder_id))
            worker.flush()
            inserted.set()
            assert release.wait(timeout=5)

    def disable_account():
        with Session.begin() as worker:
            pids["disable"] = worker.scalar(select(func.pg_backend_pid()))
            worker.execute(update(Account).where(Account.id == account_id).values(sync_enabled=False))

    first, first_errors = _thread(hold_insert)
    assert inserted.wait(timeout=5)
    second, second_errors = _thread(disable_account)
    _wait_for_backend_lock(engine, _wait_for_key(pids, "disable"))
    release.set()
    first.join(timeout=5)
    second.join(timeout=5)
    assert not first_errors and not second_errors and not first.is_alive() and not second.is_alive()
    assert message_state(created[0]) is False

    # Folder state change holds the folder row; a concurrent location write waits for the new state.
    account_id, folder_id = setup("concurrent-folder")
    blocker = Session()
    try:
        blocker.execute(update(Folder).where(Folder.id == folder_id).values(remote_state="missing"))
        blocker.flush()
        pids = {}
        created = []

        def insert_message():
            with Session.begin() as worker:
                pids["insert"] = worker.scalar(select(func.pg_backend_pid()))
                message = _message_for_account_id(account_id)
                worker.add(message)
                worker.flush()
                created.append(message.id)
                worker.add(MessageLocation(message_id=message.id, folder_id=folder_id))
                worker.flush()

        thread, errors = _thread(insert_message)
        _wait_for_backend_lock(engine, _wait_for_key(pids, "insert"))
        blocker.commit()
        thread.join(timeout=5)
        assert not errors and not thread.is_alive()
        assert message_state(created[0]) is False
    finally:
        blocker.close()

    # Location write holds parent locks; a concurrent folder state change waits and still invalidates the committed message.
    account_id, folder_id = setup("concurrent-folder-reverse")
    release = threading.Event()
    inserted = threading.Event()
    pids = {}
    created = []

    def hold_insert():
        with Session.begin() as worker:
            pids["insert"] = worker.scalar(select(func.pg_backend_pid()))
            message = _message_for_account_id(account_id)
            worker.add(message)
            worker.flush()
            created.append(message.id)
            worker.add(MessageLocation(message_id=message.id, folder_id=folder_id))
            worker.flush()
            inserted.set()
            assert release.wait(timeout=5)

    def hide_folder():
        with Session.begin() as worker:
            pids["folder"] = worker.scalar(select(func.pg_backend_pid()))
            worker.execute(update(Folder).where(Folder.id == folder_id).values(remote_state="missing"))

    first, first_errors = _thread(hold_insert)
    assert inserted.wait(timeout=5)
    second, second_errors = _thread(hide_folder)
    _wait_for_backend_lock(engine, _wait_for_key(pids, "folder"))
    release.set()
    first.join(timeout=5)
    second.join(timeout=5)
    assert not first_errors and not second_errors and not first.is_alive() and not second.is_alive()
    assert message_state(created[0]) is False
