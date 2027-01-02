"""Verification-code pending eligibility maintenance and backlog isolation."""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, inspect, select, text

from mail_core.db.baseline import CURRENT_HEAD_REVISION, verify_baseline_schema
from mail_core.db.session import get_engine, get_session_factory
from mail_core.mail.application.verification_codes import (
    _pending_where,
    code_page,
    has_pending,
    index_pending,
)
from mail_core.mail.storage.models import (
    Account,
    Folder,
    Message,
    MessageBody,
    MessageLocation,
    RemoteOperation,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="PG required",
)

ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = str(ROOT / "src/mail_core/db/alembic.ini")


def _now() -> object:
    return datetime.now(timezone.utc)


def _account(email_prefix: str, *, sync_enabled: bool = True) -> Account:
    return Account(
        email=f"{email_prefix}-{uuid.uuid4().hex}@example.org",
        provider="imap",
        config={},
        sync_enabled=sync_enabled,
    )


def _folder(
    account: Account,
    *,
    role: str = "inbox",
    remote_state: str = "active",
    name: str | None = None,
) -> Folder:
    return Folder(
        account_id=account.id,
        remote_id=f"{role}-{uuid.uuid4().hex}",
        name=name or role,
        role=role,
        remote_state=remote_state,
    )


def _message(
    account: Account,
    *,
    subject: str = "普通通知",
    sort_time: datetime | None = None,
    has_code: bool | None = None,
    code_dirty: bool = False,
) -> Message:
    return Message(
        account_id=account.id,
        remote_id=uuid.uuid4().hex,
        subject=subject,
        from_address="sender@example.org",
        sort_time=sort_time or _now(),
        has_code=has_code,
        code_dirty=code_dirty,
    )


def _pending_ids(session) -> set[uuid.UUID]:
    return set(session.scalars(
        select(Message.id).where(Message.scan_eligible.is_(True), Message.has_code.is_(None))
    ).all())


def _indexdef(session) -> str:
    value = session.scalar(text(
        "SELECT indexdef FROM pg_indexes WHERE schemaname = current_schema() "
        "AND indexname = 'ix_messages_codes_pending'"
    ))
    assert value is not None
    return str(value)


def _index_scan_actual_rows(plan, index_name: str = "ix_messages_codes_pending") -> list[int]:
    if isinstance(plan, str):
        plan = json.loads(plan)
    rows: list[int] = []

    def visit(node):
        if isinstance(node, dict):
            if node.get("Index Name") == index_name:
                rows.append(int(node.get("Actual Rows", 0)))
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(plan)
    return rows


def test_ineligible_backlog_does_not_enter_pending_index_or_scan_plan():
    Session = get_session_factory()
    now = _now()
    with Session.begin() as db:
        enabled = _account("enabled")
        disabled = _account("disabled", sync_enabled=False)
        db.add_all([enabled, disabled])
        db.flush()
        inbox = _folder(enabled, role="inbox")
        trash = _folder(enabled, role="trash")
        missing = _folder(enabled, role="inbox", remote_state="missing")
        sent = _folder(enabled, role="sent")
        disabled_inbox = _folder(disabled, role="inbox")
        db.add_all([inbox, trash, missing, sent, disabled_inbox])
        db.flush()

        eligible = _message(enabled, subject="验证码 123456", sort_time=now)
        trashed = _message(enabled, subject="验证码 222222", sort_time=now)
        hidden = [
            _message(disabled, subject="普通通知", sort_time=now)
            for _ in range(300)
        ]
        missing_backlog = [_message(enabled, subject="普通通知", sort_time=now) for _ in range(10)]
        sent_backlog = [_message(enabled, subject="普通通知", sort_time=now) for _ in range(10)]
        unlocated_backlog = [_message(enabled, subject="普通通知", sort_time=now) for _ in range(10)]
        db.add_all([eligible, trashed, *hidden, *missing_backlog, *sent_backlog, *unlocated_backlog])
        db.flush()
        db.add_all([
            MessageLocation(message_id=eligible.id, folder_id=inbox.id),
            MessageLocation(message_id=trashed.id, folder_id=trash.id),
            *[MessageLocation(message_id=message.id, folder_id=disabled_inbox.id) for message in hidden],
            *[MessageLocation(message_id=message.id, folder_id=missing.id) for message in missing_backlog],
            *[MessageLocation(message_id=message.id, folder_id=sent.id) for message in sent_backlog],
            MessageBody(message_id=eligible.id, text_plain="验证码 123456"),
        ])
        eligible_id = eligible.id
        enabled_id = enabled.id
        inbox_id = inbox.id

    with Session.begin() as db:
        assert _pending_ids(db) == {eligible_id}
        assert index_pending(db, batch=500) == 1
        assert not has_pending(db)
        assert index_pending(db, batch=500) == 0
        assert _pending_ids(db) == set()
        assert db.scalar(select(func.count()).select_from(Message).where(Message.has_code.is_(None))) == 331
        assert "scan_eligible" in _indexdef(db)

        newer = Message(
            account_id=enabled_id,
            remote_id=uuid.uuid4().hex,
            subject="验证码 654321",
            from_address="sender@example.org",
            sort_time=now,
        )
        db.add(newer)
        db.flush()
        db.add_all([
            MessageLocation(message_id=newer.id, folder_id=inbox_id),
            MessageBody(message_id=newer.id, text_plain="验证码 654321"),
        ])
        db.flush()
        db.execute(text("ANALYZE messages"))
        db.execute(text("SET LOCAL enable_seqscan = off"))
        compiled = str(
            select(Message.id).where(*_pending_where()).compile(
                dialect=db.get_bind().dialect,
                compile_kwargs={"literal_binds": True},
            )
        )
        plan = db.execute(text("EXPLAIN (ANALYZE, FORMAT JSON) " + compiled)).scalar_one()
        scanned = _index_scan_actual_rows(plan)
        assert scanned and max(scanned) <= 2
        assert has_pending(db)
        assert index_pending(db, batch=500) == 1
        assert not has_pending(db)
        page = code_page(db, 50, None)[0]
        assert set(page) == {eligible_id, newer.id}
        assert page[eligible_id].codes == ["123456"]
        assert page[newer.id].codes == ["654321"]


def test_pending_eligibility_tracks_account_location_folder_and_invalidation_changes():
    Session = get_session_factory()
    with Session.begin() as db:
        account = _account("state")
        disabled = _account("state-disabled", sync_enabled=False)
        db.add_all([account, disabled])
        db.flush()
        inbox = _folder(account, role="inbox")
        other = _folder(account, role="other")
        trash = _folder(account, role="trash")
        archive = _folder(account, role="archive")
        junk = _folder(account, role="junk")
        drafts = _folder(account, role="drafts")
        missing = _folder(account, role="inbox", remote_state="missing")
        disabled_inbox = _folder(disabled, role="inbox")
        db.add_all([inbox, other, trash, archive, junk, drafts, missing, disabled_inbox])
        db.flush()

        eligible = _message(account, subject="验证码 111111")
        trash_only = _message(account, subject="验证码 222222")
        multi = _message(account, subject="验证码 333333")
        missing_only = _message(account, subject="普通通知")
        role_restore = _message(account, subject="验证码 444444")
        hidden = _message(disabled, subject="普通通知")
        db.add_all([eligible, trash_only, multi, missing_only, role_restore, hidden])
        db.flush()
        role_location = MessageLocation(message_id=role_restore.id, folder_id=drafts.id)
        db.add_all([
            MessageLocation(message_id=eligible.id, folder_id=inbox.id),
            MessageLocation(message_id=trash_only.id, folder_id=trash.id),
            MessageLocation(message_id=multi.id, folder_id=inbox.id),
            MessageLocation(message_id=multi.id, folder_id=other.id),
            MessageLocation(message_id=missing_only.id, folder_id=missing.id),
            role_location,
            MessageLocation(message_id=hidden.id, folder_id=disabled_inbox.id),
        ])
        db.flush()
        assert _pending_ids(db) == {eligible.id, multi.id}
        assert role_restore.id not in _pending_ids(db)
        role_location.folder_id = archive.id
        db.flush()
        assert role_restore.id in _pending_ids(db)
        role_location.folder_id = junk.id
        db.flush()
        assert role_restore.id in _pending_ids(db)

        account.sync_enabled = False
        db.flush()
        assert _pending_ids(db) == set()
        account.sync_enabled = True
        db.flush()
        assert _pending_ids(db) == {eligible.id, multi.id, role_restore.id}

        # Reassigning a message to another account recomputes eligibility in the same update.
        eligible.account_id = disabled.id
        db.flush()
        assert eligible.id not in _pending_ids(db)
        eligible.account_id = account.id
        db.flush()
        assert eligible.id in _pending_ids(db)

        # Account enable/disable and location addition/removal are trigger maintained.
        trash_only_location = db.scalar(
            select(MessageLocation).where(MessageLocation.message_id == trash_only.id)
        )
        trash_only_location.folder_id = inbox.id
        db.flush()
        assert trash_only.id in _pending_ids(db)
        db.delete(trash_only_location)
        db.flush()
        assert trash_only.id not in _pending_ids(db)
        db.add(MessageLocation(message_id=trash_only.id, folder_id=inbox.id))
        db.flush()
        assert trash_only.id in _pending_ids(db)

        # Folder remote state and role changes recompute existing pending messages.
        missing.remote_state = "active"
        db.flush()
        assert missing_only.id in _pending_ids(db)
        missing.remote_state = "missing"
        db.flush()
        assert missing_only.id not in _pending_ids(db)
        inbox.role = "trash"
        db.flush()
        assert eligible.id not in _pending_ids(db)
        assert multi.id in _pending_ids(db)  # other is still active and eligible
        inbox.role = "inbox"
        db.flush()
        assert eligible.id in _pending_ids(db)

        # Folder deletion cascades locations and removes eligibility.
        temp_folder = _folder(account, role="archive")
        temp_message = _message(account)
        db.add_all([temp_folder, temp_message])
        db.flush()
        db.add(MessageLocation(message_id=temp_message.id, folder_id=temp_folder.id))
        db.flush()
        assert temp_message.id in _pending_ids(db)
        db.delete(temp_folder)
        db.flush()
        assert temp_message.id not in _pending_ids(db)

        # Content invalidation of a checked message re-enters pending only while eligible.
        checked = _message(account, subject="普通通知", has_code=True)
        checked.is_read = True
        checked.is_flagged = True
        db.add(checked)
        db.flush()
        db.add(MessageLocation(message_id=checked.id, folder_id=inbox.id))
        db.flush()
        assert checked.id not in _pending_ids(db)
        checked.subject = "验证码 888888"
        db.flush()
        db.refresh(checked)
        assert checked.has_code is None and checked.code_dirty is True
        assert checked.id in _pending_ids(db)
        inbox.remote_state = "missing"
        db.flush()
        assert checked.id not in _pending_ids(db)
        inbox.remote_state = "active"
        db.flush()
        assert checked.id in _pending_ids(db)

        # Restored eligibility is picked up by the next background batch and catalog query.
        db.add(MessageBody(message_id=eligible.id, text_plain="验证码 111111"))
        db.flush()
        processed = index_pending(db, batch=50)
        assert processed == 5
        assert eligible.id not in _pending_ids(db)
        assert not has_pending(db)
        page = code_page(db, 50, None)[0]
        assert page[eligible.id].codes == ["111111"]
        assert page[checked.id].codes == ["888888"]
        assert page[trash_only.id].codes == ["222222"]
        assert page[multi.id].codes == ["333333"]
        assert page[role_restore.id].codes == ["444444"]
        assert missing_only.id not in page and hidden.id not in page
        db.refresh(checked)
        assert checked.is_read is True and checked.is_flagged is True
        assert db.scalars(select(RemoteOperation.id)).all() == []

        # Deleting an account cascades its messages and locations without leaving pending rows.
        removable = _account("delete-cascade")
        db.add(removable)
        db.flush()
        removable_inbox = _folder(removable, role="inbox")
        removable_message = _message(removable, subject="验证码 999999")
        db.add_all([removable_inbox, removable_message])
        db.flush()
        removable_location = MessageLocation(message_id=removable_message.id, folder_id=removable_inbox.id)
        db.add(removable_location)
        db.flush()
        assert removable_message.id in _pending_ids(db)
        removable_message_id = removable_message.id
        db.delete(removable)
        db.flush()
        db.expire_all()
        assert db.get(Message, removable_message_id) is None
        assert removable_message_id not in _pending_ids(db)
        assert not has_pending(db)


def test_upgrade_backfills_pending_eligibility_and_downgrade_preserves_data():
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", str(ROOT / "src/mail_core/db/alembic"))
    cfg.set_main_option("sqlalchemy.url", os.environ["MAIL_CORE_DATABASE_URL"].replace("%", "%%"))
    Session = get_session_factory()
    engine = get_engine()
    try:
        with Session.begin() as db:
            enabled = _account("migrate-enabled")
            disabled = _account("migrate-disabled", sync_enabled=False)
            db.add_all([enabled, disabled])
            db.flush()
            inbox = _folder(enabled, role="inbox")
            trash = _folder(enabled, role="trash")
            disabled_inbox = _folder(disabled, role="inbox")
            db.add_all([inbox, trash, disabled_inbox])
            db.flush()
            eligible = _message(enabled, subject="验证码 111111")
            trashed = _message(enabled, subject="验证码 333333")
            hidden = _message(disabled, subject="验证码 444444")
            checked = _message(enabled, subject="普通通知", has_code=True)
            db.add_all([eligible, trashed, hidden, checked])
            db.flush()
            db.add_all([
                MessageLocation(message_id=eligible.id, folder_id=inbox.id),
                MessageLocation(message_id=trashed.id, folder_id=trash.id),
                MessageLocation(message_id=hidden.id, folder_id=disabled_inbox.id),
                MessageLocation(message_id=checked.id, folder_id=inbox.id),
            ])
            db.flush()
            message_ids = {eligible.id, trashed.id, hidden.id, checked.id}
            location_rows = {
                (row.message_id, row.folder_id)
                for row in db.execute(
                    select(MessageLocation.message_id, MessageLocation.folder_id)
                )
            }
            eligible_id = eligible.id
            trashed_id = trashed.id
            hidden_id = hidden.id
            checked_id = checked.id

        command.downgrade(cfg, "20270101_0008")
        with engine.connect() as conn:
            assert "scan_eligible" not in {column["name"] for column in inspect(conn).get_columns("messages")}
            assert "has_code IS NULL" in str(conn.execute(text(
                "SELECT indexdef FROM pg_indexes WHERE schemaname = current_schema() "
                "AND indexname = 'ix_messages_codes_pending'"
            )).scalar_one())
            rows = {
                row.id: (row.has_code, row.code_dirty)
                for row in conn.execute(
                    text("SELECT id, has_code, code_dirty FROM messages WHERE id = ANY(:ids)"),
                    {"ids": list(message_ids)},
                )
            }
            assert rows == {
                eligible_id: (None, False),
                trashed_id: (None, False),
                hidden_id: (None, False),
                checked_id: (True, False),
            }
            assert set(conn.execute(
                text("SELECT message_id, folder_id FROM message_locations WHERE message_id = ANY(:ids)"),
                {"ids": list(message_ids)},
            ).all()) == location_rows
        assert CURRENT_HEAD_REVISION == "20270102_0010"

        command.upgrade(cfg, "head")
        with Session() as db:
            assert set(db.scalars(select(Message.id).where(Message.id.in_(message_ids))).all()) == message_ids
            eligible_rows = dict(db.execute(
                select(Message.id, Message.scan_eligible).where(Message.id.in_(message_ids))
            ).all())
            assert eligible_rows == {
                eligible_id: True,
                checked_id: True,
                trashed_id: False,
                hidden_id: False,
            }
            assert set(db.scalars(select(Message.id).where(
                Message.id.in_(message_ids),
                Message.scan_eligible.is_(True),
                Message.has_code.is_(None),
            )).all()) == {eligible_id}
            assert "scan_eligible" in _indexdef(db)
            page = code_page(db, 50, None)[0]
            assert checked_id in page
            assert index_pending(db, batch=50) == 1
            db.flush()
            eligible_row = db.get(Message, eligible_id)
            assert eligible_row.has_code is True and eligible_row.code_dirty is False
            page = code_page(db, 50, None)[0]
            assert page[eligible_id].codes == ["111111"]
            assert verify_baseline_schema(engine) == []
            revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert revision == CURRENT_HEAD_REVISION
    finally:
        with engine.connect():
            command.upgrade(cfg, "head")


def test_eligibility_lock_order_migration_roundtrip_repairs_stale_rows():
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", str(ROOT / "src/mail_core/db/alembic"))
    cfg.set_main_option("sqlalchemy.url", os.environ["MAIL_CORE_DATABASE_URL"].replace("%", "%%"))
    Session = get_session_factory()
    engine = get_engine()
    try:
        with Session.begin() as db:
            enabled = _account("roundtrip-enabled")
            disabled = _account("roundtrip-disabled", sync_enabled=False)
            db.add_all([enabled, disabled])
            db.flush()
            inbox = _folder(enabled, role="inbox")
            disabled_inbox = _folder(disabled, role="inbox")
            db.add_all([inbox, disabled_inbox])
            db.flush()
            eligible = _message(enabled, subject="验证码 555555")
            hidden = _message(disabled, subject="验证码 666666")
            db.add_all([eligible, hidden])
            db.flush()
            db.add_all([
                MessageLocation(message_id=eligible.id, folder_id=inbox.id),
                MessageLocation(message_id=hidden.id, folder_id=disabled_inbox.id),
            ])
            db.flush()
            message_ids = [eligible.id, hidden.id]
            eligible_id = eligible.id
            hidden_id = hidden.id
            location_rows = {
                (row.message_id, row.folder_id)
                for row in db.execute(
                    select(MessageLocation.message_id, MessageLocation.folder_id)
                    .where(MessageLocation.message_id.in_(message_ids))
                )
            }
            original_codes = {
                row.id: (row.has_code, row.code_dirty)
                for row in db.execute(
                    select(Message.id, Message.has_code, Message.code_dirty)
                    .where(Message.id.in_(message_ids))
                )
            }

        command.downgrade(cfg, "20270102_0009")
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE messages SET scan_eligible = NOT scan_eligible WHERE id = ANY(:ids)"),
                {"ids": message_ids},
            )
            stale = dict(conn.execute(
                text("SELECT id, scan_eligible FROM messages WHERE id = ANY(:ids)"),
                {"ids": message_ids},
            ).all())
            assert stale == {eligible_id: False, hidden_id: True}

        command.upgrade(cfg, "head")
        with Session() as db:
            repaired = dict(db.execute(
                select(Message.id, Message.scan_eligible).where(Message.id.in_(message_ids))
            ).all())
            assert repaired == {eligible_id: True, hidden_id: False}
            assert {
                row.id: (row.has_code, row.code_dirty)
                for row in db.execute(
                    select(Message.id, Message.has_code, Message.code_dirty)
                    .where(Message.id.in_(message_ids))
                )
            } == original_codes
            assert {
                (row.message_id, row.folder_id)
                for row in db.execute(
                    select(MessageLocation.message_id, MessageLocation.folder_id)
                    .where(MessageLocation.message_id.in_(message_ids))
                )
            } == location_rows
            assert verify_baseline_schema(engine) == []
    finally:
        with engine.connect():
            command.upgrade(cfg, "head")
