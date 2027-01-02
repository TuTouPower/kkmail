"""Existing-message location writes and refresh serialized with parent updates."""

from __future__ import annotations

import os
import threading

import pytest
from sqlalchemy import delete, func, insert, select, text, update

from mail_core.db.session import get_engine, get_session_factory
from mail_core.mail.storage.models import Account, Folder, Message, MessageLocation

from tests.mail_core.verification_concurrency_support import (
    account,
    expected_eligible,
    folder,
    join_threads,
    message_for_account_id,
    ordered_pair,
    scan_eligible,
    wait_for_backend_lock,
    wait_for_key,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="PG required",
)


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


def test_scan_eligibility_serializes_concurrent_account_and_folder_changes():
    Session = get_session_factory()
    engine = get_engine()

    def setup(prefix: str):
        with Session.begin() as db:
            owner = account(prefix)
            db.add(owner)
            db.flush()
            inbox = folder(owner, role="inbox")
            db.add(inbox)
            db.flush()
            return owner.id, inbox.id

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
        created: list = []

        def insert_message():
            with Session.begin() as worker:
                pids["insert"] = worker.scalar(select(func.pg_backend_pid()))
                message = message_for_account_id(account_id)
                worker.add(message)
                worker.flush()
                created.append(message.id)
                worker.add(MessageLocation(message_id=message.id, folder_id=folder_id))
                worker.flush()

        thread, errors = _thread(insert_message)
        wait_for_backend_lock(engine, wait_for_key(pids, "insert"))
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
            message = message_for_account_id(account_id)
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
    wait_for_backend_lock(engine, wait_for_key(pids, "disable"))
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
                message = message_for_account_id(account_id)
                worker.add(message)
                worker.flush()
                created.append(message.id)
                worker.add(MessageLocation(message_id=message.id, folder_id=folder_id))
                worker.flush()

        thread, errors = _thread(insert_message)
        wait_for_backend_lock(engine, wait_for_key(pids, "insert"))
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
            message = message_for_account_id(account_id)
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
    wait_for_backend_lock(engine, wait_for_key(pids, "folder"))
    release.set()
    first.join(timeout=5)
    second.join(timeout=5)
    assert not first_errors and not second_errors and not first.is_alive() and not second.is_alive()
    assert message_state(created[0]) is False


def _parent_location_setup(
    prefix: str,
    *,
    account_enabled: bool = True,
    folder_role: str = "inbox",
    folder_state: str = "active",
    target_folders: tuple[str, ...] = ("f1", "f2"),
):
    Session = get_session_factory()
    stall_id, target_id = ordered_pair()
    with Session.begin() as db:
        owner_a = account(prefix + "-a", sync_enabled=account_enabled)
        owner_b = account(prefix + "-b", sync_enabled=True)
        db.add_all([owner_a, owner_b])
        db.flush()
        f1 = Folder(
            account_id=owner_a.id,
            remote_id=f"f1-{prefix}",
            name="f1",
            role=folder_role,
            remote_state=folder_state,
        )
        f2 = Folder(
            account_id=owner_b.id,
            remote_id=f"f2-{prefix}",
            name="f2",
            role="inbox",
            remote_state="active",
        )
        f3 = Folder(
            account_id=owner_a.id,
            remote_id=f"f3-{prefix}",
            name="f3",
            role="inbox",
            remote_state="active",
        )
        f4 = Folder(
            account_id=owner_b.id,
            remote_id=f"f4-{prefix}",
            name="f4",
            role="inbox",
            remote_state="active",
        )
        db.add_all([f1, f2, f3, f4])
        db.flush()
        folders = {"f1": f1.id, "f2": f2.id, "f3": f3.id, "f4": f4.id}
        stall = message_for_account_id(owner_a.id, message_id=stall_id)
        target = message_for_account_id(owner_a.id, message_id=target_id)
        db.add_all([stall, target])
        db.flush()
        db.add(MessageLocation(message_id=stall.id, folder_id=folders["f1"]))
        db.add_all(
            [MessageLocation(message_id=target.id, folder_id=folders[key]) for key in target_folders]
        )
        db.flush()
        return {
            "account_a": owner_a.id,
            "stall": stall.id,
            "target": target.id,
            **folders,
        }


def _run_parent_stalled_then_second(
    stall_message_id,
    parent_action,
    writer_action,
    *,
    expect_writer_block: bool,
) -> None:
    Session = get_session_factory()
    engine = get_engine()
    aux = Session()
    try:
        aux.execute(
            select(Message.id)
            .where(Message.id == stall_message_id)
            .with_for_update()
        )
        parent_ready = threading.Event()
        writer_ready = threading.Event()
        pids: dict[str, int] = {}
        errors: list[BaseException] = []

        def run_parent():
            try:
                with Session.begin() as db:
                    pids["parent"] = db.scalar(select(func.pg_backend_pid()))
                    parent_ready.set()
                    parent_action(db)
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        def run_writer():
            try:
                with Session.begin() as db:
                    pids["writer"] = db.scalar(select(func.pg_backend_pid()))
                    writer_ready.set()
                    writer_action(db)
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        parent_thread = threading.Thread(target=run_parent, daemon=True)
        parent_thread.start()
        assert parent_ready.wait(timeout=5)
        wait_for_backend_lock(engine, pids["parent"])

        writer_thread = threading.Thread(target=run_writer, daemon=True)
        writer_thread.start()
        assert writer_ready.wait(timeout=5)
        if expect_writer_block:
            wait_for_backend_lock(engine, pids["writer"])
        else:
            writer_thread.join(timeout=2)
            assert not writer_thread.is_alive(), "writer unexpectedly blocked"

        aux.rollback()
        join_threads([parent_thread, writer_thread], errors)
    finally:
        aux.close()


def test_location_writes_and_refresh_serialize_with_parent_updates():
    cases = (
        (
            "account-disable-delete",
            {"account_enabled": True, "target_folders": ("f1", "f2")},
            "account",
            {"sync_enabled": False},
            ("delete", "f1"),
            False,
        ),
        (
            "account-enable-update",
            {"account_enabled": False, "target_folders": ("f1", "f3")},
            "account",
            {"sync_enabled": True},
            ("update", "f1", "f4"),
            True,
        ),
        (
            "account-disable-insert",
            {"account_enabled": True, "target_folders": ("f2",)},
            "account",
            {"sync_enabled": False},
            ("insert", "f1"),
            False,
        ),
        (
            "account-disable-refresh",
            {"account_enabled": True, "target_folders": ("f1", "f2")},
            "account",
            {"sync_enabled": False},
            ("refresh",),
            False,
        ),
        (
            "account-enable-refresh",
            {"account_enabled": False, "target_folders": ("f1", "f2")},
            "account",
            {"sync_enabled": True},
            ("refresh",),
            True,
        ),
        (
            "folder-trash-delete",
            {
                "account_enabled": True,
                "folder_role": "inbox",
                "target_folders": ("f1", "f2"),
            },
            "folder",
            {"role": "trash"},
            ("delete", "f1"),
            False,
        ),
        (
            "folder-trash-update",
            {
                "account_enabled": True,
                "folder_role": "inbox",
                "target_folders": ("f1", "f2"),
            },
            "folder",
            {"role": "trash"},
            ("update", "f1", "f4"),
            False,
        ),
        (
            "folder-restore-refresh",
            {
                "account_enabled": True,
                "folder_role": "inbox",
                "folder_state": "missing",
                "target_folders": ("f1", "f2"),
            },
            "folder",
            {"remote_state": "active"},
            ("refresh",),
            True,
        ),
    )
    for prefix, setup_kwargs, parent_kind, parent_values, writer_spec, expected in cases:
        for ordering in ("parent-first", "writer-first"):
            ids = _parent_location_setup(f"{prefix}-{ordering}", **setup_kwargs)

            def parent_action(db, kind=parent_kind, values=parent_values, ids=ids):
                if kind == "account":
                    db.execute(
                        update(Account)
                        .where(Account.id == ids["account_a"])
                        .values(**values)
                    )
                else:
                    db.execute(
                        update(Folder).where(Folder.id == ids["f1"]).values(**values)
                    )

            def writer_action(db, spec=writer_spec, ids=ids):
                kind = spec[0]
                if kind == "delete":
                    db.execute(
                        delete(MessageLocation).where(
                            MessageLocation.message_id == ids["target"],
                            MessageLocation.folder_id == ids[spec[1]],
                        )
                    )
                elif kind == "update":
                    db.execute(
                        update(MessageLocation)
                        .where(
                            MessageLocation.message_id == ids["target"],
                            MessageLocation.folder_id == ids[spec[1]],
                        )
                        .values(folder_id=ids[spec[2]])
                    )
                elif kind == "insert":
                    db.execute(
                        insert(MessageLocation).values(
                            message_id=ids["target"], folder_id=ids[spec[1]]
                        )
                    )
                else:
                    db.execute(
                        text("SELECT refresh_message_scan_eligible(:mid)"),
                        {"mid": ids["target"]},
                    )

            if ordering == "parent-first":
                _run_parent_stalled_then_second(
                    ids["stall"],
                    parent_action,
                    writer_action,
                    expect_writer_block=writer_spec[0] != "refresh",
                )
            else:
                from tests.mail_core.verification_concurrency_support import (
                    run_held_statement_then_second,
                )

                run_held_statement_then_second(writer_action, parent_action)

            assert scan_eligible(ids["target"]) is expected, (
                prefix,
                ordering,
                scan_eligible(ids["target"]),
            )
            assert scan_eligible(ids["target"]) is expected_eligible(ids["target"]), (
                prefix,
                ordering,
            )
            assert scan_eligible(ids["stall"]) is expected_eligible(ids["stall"]), (
                prefix,
                ordering,
            )


def test_refresh_while_message_is_locked_does_not_acquire_folder_lock():
    """AFTER location refresh holds the message row and must not wait on a folder row lock."""
    Session = get_session_factory()
    engine = get_engine()
    with Session.begin() as db:
        owner = account("refresh-locked-message")
        db.add(owner)
        db.flush()
        inbox = folder(owner, role="inbox")
        db.add(inbox)
        db.flush()
        message = message_for_account_id(owner.id)
        db.add(message)
        db.flush()
        db.add(MessageLocation(message_id=message.id, folder_id=inbox.id))
        db.flush()
        account_id, folder_id, message_id = owner.id, inbox.id, message.id

    assert scan_eligible(message_id) is True
    refresh_ready = threading.Event()
    refresh_proceed = threading.Event()
    folder_ready = threading.Event()
    pids: dict[str, int] = {}
    errors: list[BaseException] = []

    def refresh_after_message_lock():
        try:
            with Session.begin() as db:
                db.execute(
                    select(Message.id).where(Message.id == message_id).with_for_update()
                )
                refresh_ready.set()
                assert refresh_proceed.wait(timeout=5)
                db.execute(
                    text("SELECT refresh_message_scan_eligible(:mid)"),
                    {"mid": message_id},
                )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def trash_folder():
        try:
            with Session.begin() as db:
                pids["folder"] = db.scalar(select(func.pg_backend_pid()))
                folder_ready.set()
                db.execute(
                    update(Folder).where(Folder.id == folder_id).values(role="trash")
                )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    first = threading.Thread(target=refresh_after_message_lock, daemon=True)
    first.start()
    assert refresh_ready.wait(timeout=5)
    second = threading.Thread(target=trash_folder, daemon=True)
    second.start()
    assert folder_ready.wait(timeout=5)
    wait_for_backend_lock(engine, pids["folder"])
    refresh_proceed.set()
    join_threads([first, second], errors)
    assert scan_eligible(message_id) is False
    assert scan_eligible(message_id) is expected_eligible(message_id)
