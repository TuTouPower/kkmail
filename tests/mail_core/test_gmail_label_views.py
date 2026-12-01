"""Gmail label ingestion and derived view projections (t086)."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from mail_core.db.session import get_session_factory
from mail_core.mail.application.queries import list_folder_stats_for_account, unified_inbox
from mail_core.mail.domain.enums import FolderRemoteState
from mail_core.mail.domain.folder_views import CONTAINER, VIEW
from mail_core.mail.storage.models import Account, Folder, Message, MessageLocation
from mail_core.providers.base import MetadataPage, RemoteMessageMeta
from mail_core.sync import acquire_lease, apply_metadata_page

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _meta(remote_id: str, uid: int, labels: tuple[str, ...], is_read: bool) -> RemoteMessageMeta:
    return RemoteMessageMeta(
        remote_id=remote_id,
        subject=f"subject-{uid}",
        from_address="sender@example.test",
        from_name="Sender",
        sort_time=datetime.now(timezone.utc),
        is_read=is_read,
        has_attachments=False,
        uid=uid,
        labels=labels,
    )


def test_label_membership_becomes_location_and_views_return_real_counts():
    Session = get_session_factory()
    with Session() as session:
        account = Account(email=f"labels-{uuid.uuid4().hex[:8]}@gmail.com", provider="imap")
        session.add(account)
        session.flush()
        inbox = Folder(
            account_id=account.id,
            remote_id="INBOX",
            name="INBOX",
            role="inbox",
            kind=CONTAINER,
            remote_state=FolderRemoteState.ACTIVE.value,
        )
        important = Folder(
            account_id=account.id,
            remote_id="[Gmail]/Important",
            name="重要邮件",
            role="important",
            kind=VIEW,
            remote_state=FolderRemoteState.ACTIVE.value,
        )
        all_mail = Folder(
            account_id=account.id,
            remote_id="[Gmail]/All Mail",
            name="所有邮件",
            role="all",
            kind=VIEW,
            remote_state=FolderRemoteState.ACTIVE.value,
        )
        session.add_all([inbox, important, all_mail])
        session.flush()
        lease = acquire_lease(session, account_id=account.id, owner_id="w-t086", ttl=timedelta(minutes=5))
        page = MetadataPage(
            items=[
                _meta("uid-1", 1, ("\\Important",), False),
                _meta("uid-2", 2, (), True),
            ],
            next_cursor=None,
            exhausted=True,
        )
        apply_metadata_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=page,
            label_view_folders={"\\Important": important.id},
        )
        session.flush()

        assert len(session.scalars(select(Message)).all()) == 2
        locations = list(session.scalars(select(MessageLocation)).all())
        assert len(locations) == 3
        important_locations = [loc for loc in locations if loc.folder_id == important.id]
        assert len(important_locations) == 1

        stats = {item["role"]: item for item in list_folder_stats_for_account(session, account.id)}
        assert stats["important"]["total_count"] == 1
        assert stats["important"]["unread_count"] == 1
        assert stats["all"]["total_count"] == 2
        assert stats["all"]["unread_count"] == 1

        important_page = unified_inbox(session, folder_id=important.id, limit=50)
        assert [item.subject for item in important_page.items] == ["subject-1"]
        all_page = unified_inbox(session, folder_id=all_mail.id, limit=50)
        assert sorted(item.subject for item in all_page.items) == ["subject-1", "subject-2"]


def test_view_labels_only_migrate_for_gmail_accounts_and_are_idempotent():
    """t092: 0004 迁移依赖已被 0007 移除的 folders.sync_status 列；在隔离的 0004 临时库验证幂等性。"""
    import importlib
    import os
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from sqlalchemy.pool import NullPool

    migration = importlib.import_module(
        "mail_core.db.alembic.versions.20261123_0004_gmail_label_views"
    )
    root = Path(__file__).resolve().parents[2]
    parsed = make_url(os.environ["MAIL_CORE_DATABASE_URL"])
    db_name = f"kkmail_mig0004_{uuid.uuid4().hex[:16]}"
    admin_url = parsed.set(database="postgres").render_as_string(hide_password=False)
    temp_url = parsed.set(database=db_name).render_as_string(hide_password=False)
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    target = create_engine(temp_url, poolclass=NullPool)
    cfg = Config(str(root / "src/mail_core/db/alembic.ini"))
    cfg.set_main_option("script_location", str(root / "src/mail_core/db/alembic"))
    cfg.set_main_option("sqlalchemy.url", temp_url.replace("%", "%%"))

    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
        command.upgrade(cfg, "20261123_0004")

        gmail_id = uuid.uuid4()
        other_id = uuid.uuid4()
        gmail_folder_id = uuid.uuid4()
        other_folder_id = uuid.uuid4()
        with target.begin() as conn:
            conn.execute(
                text("INSERT INTO accounts (id, email, provider) VALUES (:id, :email, 'imap')"),
                [
                    {"id": gmail_id, "email": f"mig-gmail-{uuid.uuid4().hex[:8]}@gmail.com"},
                    {"id": other_id, "email": f"mig-other-{uuid.uuid4().hex[:8]}@example.com"},
                ],
            )
            conn.execute(
                text(
                    "INSERT INTO folders (id, account_id, remote_id, name, role, kind, sync_status) "
                    "VALUES (:id, :aid, :rid, :name, :role, :kind, :status)"
                ),
                [
                    {
                        "id": gmail_folder_id,
                        "aid": gmail_id,
                        "rid": "[Gmail]/All Mail",
                        "name": "All Mail",
                        "role": "all",
                        "kind": CONTAINER,
                        "status": "paused",
                    },
                    {
                        "id": other_folder_id,
                        "aid": other_id,
                        "rid": "custom-all",
                        "name": "All",
                        "role": "all",
                        "kind": CONTAINER,
                        "status": "paused",
                    },
                ],
            )
            conn.execute(migration.view_update_statement("view", "idle"))
            conn.execute(migration.view_update_statement("view", "idle"))

            gmail_row = (
                conn.execute(
                    text("SELECT kind, sync_status FROM folders WHERE id = :id"),
                    {"id": gmail_folder_id},
                )
                .mappings()
                .one()
            )
            other_row = (
                conn.execute(
                    text("SELECT kind, sync_status FROM folders WHERE id = :id"),
                    {"id": other_folder_id},
                )
                .mappings()
                .one()
            )
            assert gmail_row["kind"] == VIEW
            assert gmail_row["sync_status"] == "idle"
            assert other_row["kind"] == CONTAINER
            assert other_row["sync_status"] == "paused"
            assert conn.execute(text("SELECT count(*) FROM messages")).scalar_one() == 0
    finally:
        target.dispose()
        with admin.connect() as conn:
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :db AND pid <> pg_backend_pid()"
                ),
                {"db": db_name},
            )
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))
        admin.dispose()


def test_label_mapping_is_derived_from_db_when_not_supplied():
    Session = get_session_factory()
    with Session() as session:
        account = Account(email=f"derive-{uuid.uuid4().hex[:8]}@gmail.com", provider="imap")
        session.add(account)
        session.flush()
        inbox = Folder(
            account_id=account.id,
            remote_id="INBOX",
            name="INBOX",
            role="inbox",
            kind=CONTAINER,
        )
        important = Folder(
            account_id=account.id,
            remote_id="[Gmail]/Important",
            name="Important",
            role="important",
            kind=VIEW,
        )
        session.add_all([inbox, important])
        session.flush()
        lease = acquire_lease(session, account_id=account.id, owner_id="w-derive", ttl=timedelta(minutes=5))
        apply_metadata_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=MetadataPage(items=[_meta("derived-1", 1, ("\\Important",), False)], next_cursor=None, exhausted=True),
        )
        assert any(
            loc.folder_id == important.id for loc in session.scalars(select(MessageLocation)).all()
        )


def test_empty_view_reports_real_zero_counts():
    Session = get_session_factory()
    with Session() as session:
        account = Account(email=f"empty-{uuid.uuid4().hex[:8]}@gmail.com", provider="imap")
        session.add(account)
        session.flush()
        all_mail = Folder(
            account_id=account.id,
            remote_id="[Gmail]/All Mail",
            name="All Mail",
            role="all",
            kind=VIEW,
            remote_state=FolderRemoteState.ACTIVE.value,
        )
        session.add(all_mail)
        session.flush()
        stats = {item["role"]: item for item in list_folder_stats_for_account(session, account.id)}
        assert stats["all"]["total_count"] == 0
        assert stats["all"]["unread_count"] == 0


def _seed_important_projection(session, *, email: str):
    account = Account(email=email, provider="imap")
    session.add(account)
    session.flush()
    inbox = Folder(
        account_id=account.id,
        remote_id="INBOX",
        name="INBOX",
        role="inbox",
        kind=CONTAINER,
        remote_state=FolderRemoteState.ACTIVE.value,
    )
    important = Folder(
        account_id=account.id,
        remote_id="[Gmail]/Important",
        name="Important",
        role="important",
        kind=VIEW,
        remote_state=FolderRemoteState.ACTIVE.value,
    )
    session.add_all([inbox, important])
    session.flush()
    return account, inbox, important


def test_label_snapshot_tri_state_replaces_and_clears_view_membership():
    from mail_core.mail.storage.models import OutboxEvent

    Session = get_session_factory()
    with Session() as session:
        account, inbox, important = _seed_important_projection(
            session, email=f"tri-{uuid.uuid4().hex[:8]}@gmail.com"
        )
        lease = acquire_lease(session, account_id=account.id, owner_id="w-tri", ttl=timedelta(minutes=5))
        mapping = {"\\Important": important.id}
        remote_id = "tri-1"

        def apply(labels):
            apply_metadata_page(
                session,
                account_id=account.id,
                folder_id=inbox.id,
                fencing_token=lease.fencing_token,
                page=MetadataPage(
                    items=[_meta(remote_id, 1, labels, False)],
                    next_cursor=None,
                    exhausted=True,
                ),
                label_view_folders=mapping,
            )
            session.flush()

        from sqlalchemy import func

        apply(("\\Important",))
        assert session.scalar(
            select(MessageLocation.id).where(MessageLocation.folder_id == important.id)
        ) is not None
        assert {
            item["role"]: item for item in list_folder_stats_for_account(session, account.id)
        }["important"]["total_count"] == 1

        apply(None)
        assert session.scalar(
            select(MessageLocation.id).where(MessageLocation.folder_id == important.id)
        ) is not None

        before_clear = int(session.scalar(select(func.max(OutboxEvent.id))) or 0)
        apply(())
        assert session.scalar(
            select(MessageLocation.id).where(MessageLocation.folder_id == important.id)
        ) is None
        assert session.scalar(select(Message.id).where(Message.remote_id == remote_id)) is not None
        assert {
            item["role"]: item for item in list_folder_stats_for_account(session, account.id)
        }["important"]["total_count"] == 0
        assert session.scalar(
            select(OutboxEvent.id).where(
                OutboxEvent.id > before_clear,
                OutboxEvent.event_type == "folder.stats_updated",
                OutboxEvent.payload["folder_id"].astext == str(important.id),
            )
        ) is not None

        apply(("\\Important",))
        assert session.scalar(
            select(MessageLocation.id).where(MessageLocation.folder_id == important.id)
        ) is not None


def test_delta_old_uid_label_snapshot_updates_view_and_notifications():
    from mail_core.mail.storage.models import OutboxEvent
    from mail_core.providers.base import DeltaChange, DeltaPage
    from mail_core.sync import apply_delta_page

    Session = get_session_factory()
    with Session() as session:
        account, inbox, important = _seed_important_projection(
            session, email=f"delta-tri-{uuid.uuid4().hex[:8]}@gmail.com"
        )
        lease = acquire_lease(session, account_id=account.id, owner_id="w-dtri", ttl=timedelta(minutes=5))
        apply_metadata_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=MetadataPage(
                items=[_meta("delta-tri-1", 1, ("\\Important",), False)],
                next_cursor=None,
                exhausted=True,
            ),
            label_view_folders={"\\Important": important.id},
        )

        from sqlalchemy import func

        message_id = session.scalar(
            select(Message.id).where(Message.remote_id == "delta-tri-1")
        )
        before_clear = int(session.scalar(select(func.max(OutboxEvent.id))) or 0)
        apply_delta_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=DeltaPage(
                changes=[
                    DeltaChange(
                        kind="flag",
                        remote_id="delta-tri-1",
                        flags={"is_read": True, "labels": ()},
                    )
                ],
                next_cursor={"modseq": 2},
                exhausted=True,
            ),
        )
        session.flush()
        assert session.scalar(
            select(MessageLocation.id).where(MessageLocation.folder_id == important.id)
        ) is None
        assert {
            item["role"]: item for item in list_folder_stats_for_account(session, account.id)
        }["important"]["total_count"] == 0
        removal_events = list(
            session.scalars(select(OutboxEvent).where(OutboxEvent.id > before_clear))
        )
        assert any(
            event.event_type == "message.upserted"
            and str(message_id) in event.payload.get("message_ids", [])
            for event in removal_events
        )
        assert any(
            event.event_type == "folder.stats_updated"
            and event.payload.get("folder_id") == str(important.id)
            for event in removal_events
        )

        apply_delta_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=DeltaPage(
                changes=[
                    DeltaChange(
                        kind="upsert",
                        remote_id="delta-tri-1",
                        meta=_meta("delta-tri-1", 1, ("\\Important",), True),
                    )
                ],
                next_cursor={"modseq": 3},
                exhausted=True,
            ),
        )
        session.flush()
        assert session.scalar(
            select(MessageLocation.id).where(MessageLocation.folder_id == important.id)
        ) is not None

        apply_delta_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=DeltaPage(
                changes=[
                    DeltaChange(
                        kind="flag",
                        remote_id="delta-tri-1",
                        flags={"is_read": False},
                    )
                ],
                next_cursor={"modseq": 4},
                exhausted=True,
            ),
        )
        session.flush()
        assert session.scalar(
            select(MessageLocation.id).where(MessageLocation.folder_id == important.id)
        ) is not None


def test_old_uid_imap_fetch_stub_drives_label_membership_removal():
    from mail_core.providers.base import DeltaPage
    from mail_core.providers.imap import ImapProvider, format_imap_remote_id
    from mail_core.sync import apply_delta_page

    class _Client:
        def capability(self):
            return "OK", [b"IMAP4rev1 X-GM-EXT-1"]

        def uid(self, command, _uid_spec, fields):
            assert command == "FETCH"
            assert "X-GM-LABELS" in fields
            return "OK", [b"1 (UID 1 FLAGS (\\\\Seen) X-GM-LABELS ())"]

    Session = get_session_factory()
    with Session() as session:
        account, inbox, important = _seed_important_projection(
            session, email=f"proto-{uuid.uuid4().hex[:8]}@gmail.com"
        )
        remote_id = format_imap_remote_id("INBOX", 9, 1)
        lease = acquire_lease(session, account_id=account.id, owner_id="w-proto", ttl=timedelta(minutes=5))
        apply_metadata_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=MetadataPage(
                items=[_meta(remote_id, 1, ("\\Important",), False)],
                next_cursor=None,
                exhausted=True,
            ),
            label_view_folders={"\\Important": important.id},
        )
        provider = ImapProvider(host="h", port=993, username="u", password="p")
        changes = provider._fetch_flags_for_uids(_Client(), "INBOX", 9, [1])
        assert changes[0].flags["labels"] == ()
        apply_delta_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=DeltaPage(changes=changes, next_cursor={"modseq": 2}, exhausted=True),
        )
        session.flush()
        assert session.scalar(
            select(MessageLocation.id).where(MessageLocation.folder_id == important.id)
        ) is None


def test_metadata_protocol_stub_tri_state_preserves_clears_and_adds_membership():
    from mail_core.providers.imap import (
        _parse_gm_labels,
        _parse_message_meta_from_fetch,
        format_imap_remote_id,
    )

    Session = get_session_factory()
    with Session() as session:
        account, inbox, important = _seed_important_projection(
            session, email=f"meta-proto-{uuid.uuid4().hex[:8]}@gmail.com"
        )
        remote_id = format_imap_remote_id("INBOX", 9, 1)
        lease = acquire_lease(session, account_id=account.id, owner_id="w-meta-proto", ttl=timedelta(minutes=5))
        mapping = {"\\Important": important.id}
        apply_metadata_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=MetadataPage(
                items=[_meta(remote_id, 1, ("\\Important",), False)],
                next_cursor=None,
                exhausted=True,
            ),
            label_view_folders=mapping,
        )

        def apply_raw(raw_meta: bytes):
            meta_s = raw_meta.decode("utf-8", errors="replace")
            labels = _parse_gm_labels(meta_s)
            parsed = _parse_message_meta_from_fetch(
                (raw_meta, b"From: user@example.test\r\nSubject: protocol\r\n\r\n"),
                1,
                "INBOX",
                9,
                labels,
            )
            apply_metadata_page(
                session,
                account_id=account.id,
                folder_id=inbox.id,
                fencing_token=lease.fencing_token,
                page=MetadataPage(items=[parsed], next_cursor=None, exhausted=True),
                label_view_folders=mapping,
            )
            session.flush()

        # Missing X-GM-LABELS is "not supplied": existing membership survives.
        apply_raw(b"1 (UID 1 FLAGS ())")
        assert session.scalar(
            select(MessageLocation.id).where(MessageLocation.folder_id == important.id)
        ) is not None

        # A complete snapshot without \Important replaces (clears) membership.
        apply_raw(b"1 (UID 1 FLAGS () X-GM-LABELS (\\Inbox))")
        assert session.scalar(
            select(MessageLocation.id).where(MessageLocation.folder_id == important.id)
        ) is None

        # A complete snapshot containing \Important adds it back.
        apply_raw(b"1 (UID 1 FLAGS () X-GM-LABELS (\\Important))")
        assert session.scalar(
            select(MessageLocation.id).where(MessageLocation.folder_id == important.id)
        ) is not None


def test_label_removal_on_view_only_legacy_message_deletes_the_message():
    from mail_core.mail.storage.models import Message, OutboxEvent
    from mail_core.providers.base import DeltaChange, DeltaPage
    from mail_core.sync import apply_delta_page

    Session = get_session_factory()
    with Session() as session:
        account, inbox, important = _seed_important_projection(
            session, email=f"legacy-view-{uuid.uuid4().hex[:8]}@gmail.com"
        )
        message = Message(
            account_id=account.id,
            remote_id="legacy-view-only",
            subject="Legacy view only",
            from_address="sender@example.test",
        )
        session.add(message)
        session.flush()
        session.add(MessageLocation(message_id=message.id, folder_id=important.id))
        lease = acquire_lease(session, account_id=account.id, owner_id="w-legacy", ttl=timedelta(minutes=5))
        apply_delta_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=DeltaPage(
                changes=[
                    DeltaChange(
                        kind="flag",
                        remote_id="legacy-view-only",
                        flags={"labels": ()},
                    )
                ],
                next_cursor={"modseq": 2},
                exhausted=True,
            ),
        )
        session.flush()
        assert session.get(Message, message.id) is None
        assert session.scalar(
            select(OutboxEvent.id).where(
                OutboxEvent.event_type == "message.removed",
                OutboxEvent.payload["message_id"].astext == str(message.id),
            )
        ) is not None
        assert unified_inbox(session, folder_id=important.id).items == []
