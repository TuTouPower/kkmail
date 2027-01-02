"""Shared real-PostgreSQL helpers for verification eligibility concurrency tests."""

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, text, update

from mail_core.db.session import get_engine, get_session_factory
from mail_core.mail.storage.models import Account, Folder, Message, MessageLocation


def now() -> object:
    return datetime.now(timezone.utc)


def account(email_prefix: str, *, sync_enabled: bool = True) -> Account:
    return Account(
        email=f"{email_prefix}-{uuid.uuid4().hex}@example.org",
        provider="imap",
        sync_enabled=sync_enabled,
        config={},
    )


def folder(owner: Account, *, role: str = "inbox") -> Folder:
    return Folder(
        account_id=owner.id,
        remote_id=f"{role}-{uuid.uuid4().hex}",
        name=role,
        role=role,
    )


def message_for_account_id(
    account_id,
    *,
    subject: str = "验证码 123456",
    message_id=None,
) -> Message:
    return Message(
        id=message_id or uuid.uuid4(),
        account_id=account_id,
        remote_id=uuid.uuid4().hex,
        subject=subject,
        from_address="sender@example.org",
        sort_time=now(),
    )


def wait_for_backend_lock(engine, pid: int, timeout: float = 5.0) -> None:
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


def wait_for_key(values: dict, key: str, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if key in values:
            return values[key]
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {key}")


def join_threads(threads, errors, timeout: float = 8.0) -> None:
    for thread in threads:
        thread.join(timeout=timeout)
    assert not any(thread.is_alive() for thread in threads), (
        "transaction did not finish (deadlock or hang)"
    )
    assert not errors, errors


def ordered_pair() -> tuple[uuid.UUID, uuid.UUID]:
    base = uuid.uuid4().int & ~0xFFFF
    return uuid.UUID(int=base | 1), uuid.UUID(int=base | 2)


def scan_eligible(message_id) -> bool:
    with get_session_factory()() as db:
        return bool(db.scalar(select(Message.scan_eligible).where(Message.id == message_id)))


def expected_eligible(message_id) -> bool:
    with get_session_factory()() as db:
        value = db.execute(
            text(
                """
                SELECT a.sync_enabled IS TRUE AND EXISTS (
                    SELECT 1
                    FROM message_locations ml
                    JOIN folders f ON f.id = ml.folder_id
                    WHERE ml.message_id = m.id
                      AND f.account_id = m.account_id
                      AND f.role IN ('inbox', 'archive', 'other', 'junk')
                      AND f.remote_state = 'active'
                )
                FROM messages m
                JOIN accounts a ON a.id = m.account_id
                WHERE m.id = :mid
                """
            ),
            {"mid": message_id},
        ).scalar_one()
        return bool(value)


def rebind_setup(
    prefix: str,
    *,
    account_a_enabled: bool = True,
    account_b_enabled: bool = True,
    target_role: str = "inbox",
    target_state: str = "active",
    target_owner: str = "b",
    other_owner: str = "a",
    other_role: str = "inbox",
    message_account: str = "a",
):
    Session = get_session_factory()
    low_id, high_id = ordered_pair()
    with Session.begin() as db:
        account_a = account(prefix + "-a", sync_enabled=account_a_enabled)
        account_b = account(prefix + "-b", sync_enabled=account_b_enabled)
        db.add_all([account_a, account_b])
        db.flush()
        owners = {"a": account_a.id, "b": account_b.id}
        other = Folder(
            id=low_id,
            account_id=owners[other_owner],
            remote_id=f"other-{uuid.uuid4().hex}",
            name="other",
            role=other_role,
        )
        target = Folder(
            id=high_id,
            account_id=owners[target_owner],
            remote_id=f"target-{uuid.uuid4().hex}",
            name="target",
            role=target_role,
            remote_state=target_state,
        )
        db.add_all([other, target])
        db.flush()
        message = message_for_account_id(
            owners[message_account],
            subject="验证码 111111",
        )
        db.add(message)
        db.flush()
        db.add_all(
            [
                MessageLocation(message_id=message.id, folder_id=other.id),
                MessageLocation(message_id=message.id, folder_id=target.id),
            ]
        )
        db.flush()
        return {
            "account_a": account_a.id,
            "account_b": account_b.id,
            "other": other.id,
            "target": target.id,
            "message": message.id,
        }


def folder_action(folder_id, values):
    def action(db):
        db.execute(update(Folder).where(Folder.id == folder_id).values(**values))

    return action


def run_prelocked_rebind_pair(message_id, new_account_id, second_action) -> None:
    """Hold the message row first, let the competitor block on it, then rebind."""
    Session = get_session_factory()
    engine = get_engine()
    first_ready = threading.Event()
    proceed = threading.Event()
    second_ready = threading.Event()
    pids: dict[str, int] = {}
    errors: list[BaseException] = []

    def first():
        try:
            with Session.begin() as db:
                db.execute(select(Message.id).where(Message.id == message_id).with_for_update())
                first_ready.set()
                assert proceed.wait(timeout=5)
                db.execute(
                    update(Message)
                    .where(Message.id == message_id)
                    .values(account_id=new_account_id)
                )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def second():
        try:
            with Session.begin() as db:
                pids["second"] = db.scalar(select(func.pg_backend_pid()))
                second_ready.set()
                second_action(db)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    first_thread = threading.Thread(target=first, daemon=True)
    first_thread.start()
    assert first_ready.wait(timeout=5), "first transaction did not lock the message row"
    second_thread = threading.Thread(target=second, daemon=True)
    second_thread.start()
    assert second_ready.wait(timeout=5), "second transaction did not start"
    wait_for_backend_lock(engine, pids["second"])
    proceed.set()
    join_threads([first_thread, second_thread], errors)


def run_held_statement_then_second(first_action, second_action) -> None:
    """Commit the first statement's locks only after the second transaction blocks on them."""
    Session = get_session_factory()
    engine = get_engine()
    first_held = threading.Event()
    release = threading.Event()
    second_ready = threading.Event()
    pids: dict[str, int] = {}
    errors: list[BaseException] = []

    def first():
        try:
            with Session.begin() as db:
                first_action(db)
                first_held.set()
                assert release.wait(timeout=5)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def second():
        try:
            with Session.begin() as db:
                pids["second"] = db.scalar(select(func.pg_backend_pid()))
                second_ready.set()
                second_action(db)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    first_thread = threading.Thread(target=first, daemon=True)
    first_thread.start()
    assert first_held.wait(timeout=5), "first transaction did not complete its statement"
    second_thread = threading.Thread(target=second, daemon=True)
    second_thread.start()
    assert second_ready.wait(timeout=5), "second transaction did not start"
    wait_for_backend_lock(engine, pids["second"])
    release.set()
    join_threads([first_thread, second_thread], errors)
