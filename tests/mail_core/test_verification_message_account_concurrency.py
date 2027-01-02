"""Concurrent message account rebind verification eligibility regressions."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import text, update

from mail_core.db.session import get_session_factory
from mail_core.mail.storage.models import Account, Folder, Message, MessageLocation

from tests.mail_core.verification_concurrency_support import (
    account,
    expected_eligible,
    folder,
    folder_action,
    message_for_account_id,
    rebind_setup,
    run_held_statement_then_second,
    run_prelocked_rebind_pair,
    scan_eligible,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="PG required",
)


def test_message_rebind_and_folder_changes_both_orders_converge():
    cases = (
        (
            "role-disable-rebind-first",
            "rebind-first",
            {"target_role": "inbox", "target_owner": "b", "other_role": "inbox"},
            {"role": "trash"},
            False,
        ),
        (
            "role-disable-folder-first",
            "folder-first",
            {"target_role": "inbox", "target_owner": "b", "other_role": "inbox"},
            {"role": "trash"},
            False,
        ),
        (
            "role-enable-rebind-first",
            "rebind-first",
            {"target_role": "trash", "target_owner": "b", "other_role": "trash"},
            {"role": "inbox"},
            True,
        ),
        (
            "role-enable-folder-first",
            "folder-first",
            {"target_role": "trash", "target_owner": "b", "other_role": "trash"},
            {"role": "inbox"},
            True,
        ),
        (
            "state-hide-rebind-first",
            "rebind-first",
            {"target_role": "inbox", "target_owner": "a", "other_role": "trash"},
            {"remote_state": "missing"},
            False,
        ),
        (
            "state-hide-folder-first",
            "folder-first",
            {"target_role": "inbox", "target_owner": "a", "other_role": "trash"},
            {"remote_state": "missing"},
            False,
        ),
        (
            "state-restore-rebind-first",
            "rebind-first",
            {
                "target_role": "inbox",
                "target_state": "missing",
                "target_owner": "b",
                "other_role": "trash",
            },
            {"remote_state": "active"},
            True,
        ),
        (
            "state-restore-folder-first",
            "folder-first",
            {
                "target_role": "inbox",
                "target_state": "missing",
                "target_owner": "b",
                "other_role": "trash",
            },
            {"remote_state": "active"},
            True,
        ),
        (
            "owner-a-to-b-rebind-first",
            "rebind-first",
            {
                "target_role": "inbox",
                "target_owner": "a",
                "other_owner": "a",
                "other_role": "trash",
                "message_account": "a",
            },
            {"account_id": "b"},
            True,
        ),
        (
            "owner-a-to-b-folder-first",
            "folder-first",
            {
                "target_role": "inbox",
                "target_owner": "a",
                "other_owner": "a",
                "other_role": "trash",
                "message_account": "a",
            },
            {"account_id": "b"},
            True,
        ),
        (
            "owner-b-to-a-rebind-first",
            "rebind-first",
            {
                "target_role": "inbox",
                "target_owner": "b",
                "other_owner": "b",
                "other_role": "trash",
                "message_account": "b",
            },
            {"account_id": "a"},
            True,
        ),
        (
            "owner-b-to-a-folder-first",
            "folder-first",
            {
                "target_role": "inbox",
                "target_owner": "b",
                "other_owner": "b",
                "other_role": "trash",
                "message_account": "b",
            },
            {"account_id": "a"},
            True,
        ),
    )
    for prefix, ordering, setup_kwargs, values_template, expected in cases:
        ids = rebind_setup(prefix, **setup_kwargs)
        if "account_id" in values_template:
            folder_values = {
                **values_template,
                "account_id": ids["account_" + values_template["account_id"]],
            }
        else:
            folder_values = values_template
        new_account = (
            ids["account_a"] if prefix.startswith("owner-b-to-a") else ids["account_b"]
        )
        folder_change = folder_action(ids["target"], folder_values)
        if ordering == "rebind-first":
            run_prelocked_rebind_pair(ids["message"], new_account, folder_change)
        else:
            def rebind_action(db, message_id=ids["message"], account_id=new_account):
                db.execute(
                    update(Message)
                    .where(Message.id == message_id)
                    .values(account_id=account_id)
                )

            run_held_statement_then_second(folder_change, rebind_action)
        assert scan_eligible(ids["message"]) is expected, (prefix, scan_eligible(ids["message"]))
        assert scan_eligible(ids["message"]) is expected_eligible(ids["message"]), prefix


def test_message_rebind_and_account_toggles_both_orders_converge():
    cases = (
        ("old-disable-rebind-first", "old", True, False, "rebind-first", True),
        ("old-disable-account-first", "old", True, False, "account-first", True),
        ("old-enable-rebind-first", "old", False, True, "rebind-first", True),
        ("old-enable-account-first", "old", False, True, "account-first", True),
        ("new-disable-rebind-first", "new", True, False, "rebind-first", False),
        ("new-disable-account-first", "new", True, False, "account-first", False),
        ("new-enable-rebind-first", "new", False, True, "rebind-first", True),
        ("new-enable-account-first", "new", False, True, "account-first", True),
    )
    for prefix, target, initial, final, ordering, expected in cases:
        ids = rebind_setup(
            prefix,
            account_a_enabled=initial if target == "old" else True,
            account_b_enabled=initial if target == "new" else True,
            target_owner="b",
            message_account="a",
        )
        target_account = ids["account_a"] if target == "old" else ids["account_b"]

        def toggle_account(db, account_id=target_account, value=final):
            db.execute(
                update(Account).where(Account.id == account_id).values(sync_enabled=value)
            )

        def rebind_action(db, message_id=ids["message"], account_id=ids["account_b"]):
            db.execute(
                update(Message)
                .where(Message.id == message_id)
                .values(account_id=account_id)
            )

        if target == "old" and ordering == "rebind-first":
            run_prelocked_rebind_pair(ids["message"], ids["account_b"], toggle_account)
        elif target == "old":
            run_held_statement_then_second(toggle_account, rebind_action)
        elif ordering == "rebind-first":
            run_held_statement_then_second(rebind_action, toggle_account)
        else:
            run_held_statement_then_second(toggle_account, rebind_action)
        assert scan_eligible(ids["message"]) is expected, (prefix, scan_eligible(ids["message"]))
        assert scan_eligible(ids["message"]) is expected_eligible(ids["message"]), prefix


def test_refresh_during_rebind_uses_latest_account_and_converges():
    cases = (
        ("rebind-first-disabled-new", True, False, "rebind-first"),
        ("refresh-first-disabled-new", True, False, "refresh-first"),
        ("rebind-first-enabled-new-trash", True, True, "rebind-first"),
        ("refresh-first-enabled-new-trash", True, True, "refresh-first"),
    )
    for prefix, account_a_enabled, account_b_enabled, ordering in cases:
        ids = rebind_setup(
            prefix,
            account_a_enabled=account_a_enabled,
            account_b_enabled=account_b_enabled,
            target_role="trash",
            target_owner="b",
            other_owner="a",
            other_role="inbox",
            message_account="a",
        )

        def refresh_action(db, message_id=ids["message"]):
            db.execute(text("SELECT refresh_message_scan_eligible(:mid)"), {"mid": message_id})

        def rebind_action(db, message_id=ids["message"], account_id=ids["account_b"]):
            db.execute(
                update(Message)
                .where(Message.id == message_id)
                .values(account_id=account_id)
            )

        if ordering == "rebind-first":
            run_prelocked_rebind_pair(ids["message"], ids["account_b"], refresh_action)
        else:
            run_held_statement_then_second(refresh_action, rebind_action)
        assert scan_eligible(ids["message"]) is expected_eligible(ids["message"]), prefix
        if prefix.startswith("rebind-first-disabled-new"):
            assert scan_eligible(ids["message"]) is False


def test_concurrent_account_and_folder_updates_serialize_and_converge():
    """A folder update waits for the account lock held by an uncommitted account update."""
    Session = get_session_factory()
    with Session.begin() as db:
        owner = account("ordered-lock")
        db.add(owner)
        db.flush()
        inbox = folder(owner, role="inbox")
        db.add(inbox)
        db.flush()
        first = message_for_account_id(owner.id, subject="验证码 111111")
        second = message_for_account_id(owner.id, subject="验证码 222222")
        db.add_all([first, second])
        db.flush()
        db.add_all(
            [
                MessageLocation(message_id=first.id, folder_id=inbox.id),
                MessageLocation(message_id=second.id, folder_id=inbox.id),
            ]
        )
        db.flush()
        account_id, folder_id = owner.id, inbox.id
        first_id, second_id = first.id, second.id
    assert scan_eligible(first_id) is True
    assert scan_eligible(second_id) is True
    run_held_statement_then_second(
        lambda db: db.execute(
            update(Account).where(Account.id == account_id).values(sync_enabled=False)
        ),
        lambda db: db.execute(
            update(Folder).where(Folder.id == folder_id).values(role="trash")
        ),
    )
    assert scan_eligible(first_id) is False
    assert scan_eligible(second_id) is False
