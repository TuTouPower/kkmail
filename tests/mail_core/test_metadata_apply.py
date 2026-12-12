from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, select, func

from mail_core.db.session import get_session_factory
from mail_core.mail.storage import Account, Folder, FolderStats, Message
from mail_core.providers.base import MetadataPage, RemoteMessageMeta
from mail_core.sync import acquire_lease, apply_metadata_page

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def test_apply_metadata_page_writes_messages_stats_outbox_checkpoint():
    Session = get_session_factory()
    with Session() as session:
        acc = Account(email=f"meta-{uuid.uuid4().hex[:8]}@example.com", provider="imap")
        session.add(acc)
        session.flush()
        folder = Folder(account_id=acc.id, remote_id="INBOX", name="INBOX", role="inbox")
        session.add(folder)
        session.flush()
        lease = acquire_lease(session, account_id=acc.id, owner_id="w1", ttl=timedelta(minutes=5))
        page = MetadataPage(
            items=[
                RemoteMessageMeta(
                    remote_id="101",
                    subject="Hello",
                    from_address="a@b.c",
                    from_name="A",
                    sort_time=datetime.now(timezone.utc),
                    is_read=False,
                    has_attachments=False,
                    uid=101,
                ),
                RemoteMessageMeta(
                    remote_id="102",
                    subject="World",
                    from_address="c@d.e",
                    from_name=None,
                    sort_time=datetime.now(timezone.utc),
                    is_read=True,
                    has_attachments=True,
                    uid=102,
                ),
            ],
            next_cursor={"uid_next": 103, "uidvalidity": 9},
            exhausted=True,
        )
        result = apply_metadata_page(
            session,
            account_id=acc.id,
            folder_id=folder.id,
            fencing_token=lease.fencing_token,
            page=page,
        )
        session.commit()
        assert result.upserted == 2
        assert result.exhausted
        msgs = session.scalars(select(Message).where(Message.account_id == acc.id)).all()
        assert len(msgs) == 2
        assert all(m.archive_state == "metadata_synced" for m in msgs)
        stats = session.get(FolderStats, folder.id)
        assert stats.total_count == 2
        assert stats.unread_count == 1
        from mail_core.realtime.dispatcher import get_dispatcher

        _rows = get_dispatcher().fetch_since(after_seq=0, limit=1000) or []
        events = [item for _seq, item in _rows if item.account_id == str(acc.id)]
        # One batched upsert event per page (not per message) + one stats event.
        assert [e.event_type for e in events] == ["message.upserted", "folder.stats_updated"]
        assert sorted(events[0].payload["message_ids"]) == sorted(str(m.id) for m in msgs)

        # Re-applying an unchanged page writes no message updates and no upsert event.
        before = {m.id: m.updated_at for m in msgs}
        again = apply_metadata_page(
            session,
            account_id=acc.id,
            folder_id=folder.id,
            fencing_token=lease.fencing_token,
            page=page,
        )
        session.commit()
        assert again.upserted == 2
        for m in session.scalars(select(Message).where(Message.account_id == acc.id)):
            assert m.updated_at == before[m.id]
        from mail_core.realtime.dispatcher import get_dispatcher as _gd_count

        n_upsert = len([
            1
            for _seq, _item in (_gd_count().fetch_since(after_seq=0, limit=10000) or [])
            if _item.account_id == str(acc.id) and _item.event_type == "message.upserted"
        ])
        assert n_upsert == 1


def test_upsert_messages_and_search_index_batch_page_work():
    from mail_core.mail.storage import MessageBody, MessageSearch
    from mail_core.search.index import upsert_message_search_batch
    from mail_core.sync.metadata import upsert_messages

    Session = get_session_factory()
    with Session() as session:
        account = Account(email=f"meta-batch-{uuid.uuid4().hex[:8]}@example.com", provider="imap")
        session.add(account)
        session.flush()
        folder = Folder(account_id=account.id, remote_id="INBOX", name="INBOX", role="inbox")
        session.add(folder)
        session.flush()
        now = datetime.now(timezone.utc)
        metas = [
            RemoteMessageMeta(
                remote_id=f"batch-{index}",
                subject=f"Subject {index}",
                from_address=f"sender{index}@example.com",
                from_name=None,
                sort_time=now,
                is_read=False,
                has_attachments=False,
                snippet=f"snippet {index}",
            )
            for index in range(5)
        ]

        flush_count = 0

        def count_flush(_session, _flush_context, _instances):
            nonlocal flush_count
            flush_count += 1

        event.listen(session, "before_flush", count_flush)
        try:
            outcomes = upsert_messages(
                session, account_id=account.id, folder_id=folder.id, metas=metas
            )
        finally:
            event.remove(session, "before_flush", count_flush)
        assert flush_count == 1

        session.add(
            MessageBody(message_id=outcomes[0].message.id, text_plain="full archived body")
        )
        session.flush()

        select_counts = {"message_bodies": 0, "message_search": 0}

        def count_index_select(_conn, _cursor, statement, _params, _context, _many):
            normalized = statement.lstrip().lower()
            if not normalized.startswith("select"):
                return
            for table in select_counts:
                if f"from {table}" in normalized:
                    select_counts[table] += 1

        engine = session.get_bind()
        event.listen(engine, "before_cursor_execute", count_index_select)
        try:
            upsert_message_search_batch(
                session, messages=[outcome.message for outcome in outcomes]
            )
        finally:
            event.remove(engine, "before_cursor_execute", count_index_select)

        assert select_counts == {"message_bodies": 1, "message_search": 1}
        indexed = {
            row.message_id: row
            for row in session.scalars(
                select(MessageSearch).where(
                    MessageSearch.message_id.in_([o.message.id for o in outcomes])
                )
            )
        }
        assert len(indexed) == len(metas)
        assert indexed[outcomes[0].message.id].body_text == "full archived body"
        assert indexed[outcomes[1].message.id].body_text == "snippet 1"
        session.commit()




def test_unknown_provider_time_does_not_erase_known_received_time():
    Session = get_session_factory()
    known_time = datetime(2026, 10, 20, 12, 30, tzinfo=timezone.utc)
    with Session() as session:
        account = Account(email=f"meta-time-{uuid.uuid4().hex[:8]}@example.com", provider="imap")
        session.add(account)
        session.flush()
        folder = Folder(account_id=account.id, remote_id="INBOX", name="INBOX", role="inbox")
        session.add(folder)
        session.flush()
        lease = acquire_lease(session, account_id=account.id, owner_id="w-time", ttl=timedelta(minutes=5))
        initial_page = MetadataPage(
            items=[
                RemoteMessageMeta("known", "Known", "a@b.c", None, known_time, False, False),
                RemoteMessageMeta("unknown", "Unknown", "c@d.e", None, None, False, False),
            ],
            next_cursor={},
            exhausted=True,
        )
        apply_metadata_page(
            session,
            account_id=account.id,
            folder_id=folder.id,
            fencing_token=lease.fencing_token,
            page=initial_page,
        )
        session.commit()
        account_id, folder_id = account.id, folder.id

    with Session() as session:
        lease = acquire_lease(session, account_id=account_id, owner_id="w-time", ttl=timedelta(minutes=5))
        page = MetadataPage(
            items=[RemoteMessageMeta("known", "Known", "a@b.c", None, None, False, False)],
            next_cursor={},
            exhausted=True,
        )
        apply_metadata_page(
            session,
            account_id=account_id,
            folder_id=folder_id,
            fencing_token=lease.fencing_token,
            page=page,
        )
        session.commit()
        rows = {
            message.remote_id: message.sort_time
            for message in session.scalars(select(Message).where(Message.account_id == account_id))
        }

    assert rows["known"] == known_time
    assert rows["unknown"] is None


def test_metadata_apply_preserves_fts_body_and_skips_outbox_on_replay():
    """Snippet must not overwrite MessageBody-backed FTS; replay must not flood outbox."""
    from mail_core.mail.storage.models import MessageBody, MessageSearch, SyncCheckpoint
    from mail_core.search.index import upsert_message_search

    Session = get_session_factory()
    with Session() as session:
        acc = Account(email=f"fts-{uuid.uuid4().hex[:8]}@example.com", provider="imap")
        session.add(acc)
        session.flush()
        folder = Folder(account_id=acc.id, remote_id="INBOX", name="INBOX", role="inbox")
        session.add(folder)
        session.flush()
        lease = acquire_lease(session, account_id=acc.id, owner_id="w1", ttl=timedelta(minutes=5))
        page = MetadataPage(
            items=[
                RemoteMessageMeta(
                    remote_id="201",
                    subject="Hello",
                    from_address="a@b.c",
                    from_name="A",
                    sort_time=datetime.now(timezone.utc),
                    is_read=False,
                    has_attachments=False,
                    snippet="short-snippet",
                    uid=201,
                ),
            ],
            next_cursor={"uid_next": 202, "uidvalidity": 1},
            exhausted=False,
        )
        apply_metadata_page(
            session,
            account_id=acc.id,
            folder_id=folder.id,
            fencing_token=lease.fencing_token,
            page=page,
        )
        session.flush()
        msg = session.scalar(select(Message).where(Message.account_id == acc.id))
        session.add(MessageBody(message_id=msg.id, text_plain="full archived body text here"))
        session.flush()
        upsert_message_search(session, message_id=msg.id)  # index full body
        session.commit()
        mid = msg.id
        account_id = acc.id
        folder_id = folder.id

    with Session() as session:
        lease = acquire_lease(session, account_id=account_id, owner_id="w1", ttl=timedelta(minutes=5))
        # Subject change triggers search upsert — must keep body_text from MessageBody
        page2 = MetadataPage(
            items=[
                RemoteMessageMeta(
                    remote_id="201",
                    subject="Hello again",
                    from_address="a@b.c",
                    from_name="A",
                    sort_time=datetime.now(timezone.utc),
                    is_read=False,
                    has_attachments=False,
                    snippet="short-snippet",
                    uid=201,
                ),
            ],
            next_cursor={"uid_next": 202, "uidvalidity": 1},
            exhausted=True,
        )
        apply_metadata_page(
            session,
            account_id=account_id,
            folder_id=folder_id,
            fencing_token=lease.fencing_token,
            page=page2,
        )
        session.commit()
        row = session.get(MessageSearch, mid)
        assert row is not None
        assert "full archived body" in (row.body_text or "")
        assert "short-snippet" not in (row.body_text or "") or "full archived" in row.body_text

        # Identical replay: no new bus events for this account
        from mail_core.realtime.dispatcher import get_dispatcher as _gd

        def _acc_event_count() -> int:
            return len([
                1
                for _seq, _item in (_gd().fetch_since(after_seq=0, limit=10000) or [])
                if _item.account_id == str(account_id)
            ])

        before = _acc_event_count()
        apply_metadata_page(
            session,
            account_id=account_id,
            folder_id=folder_id,
            fencing_token=lease.fencing_token,
            page=page2,
        )
        session.commit()
        after = _acc_event_count()
        assert after == before


def test_metadata_apply_preserves_unknown_attachment_state_and_updates_explicit_values():
    """Unknown provider attachment state must preserve the locally parsed MIME result."""
    Session = get_session_factory()
    now = datetime(2026, 10, 23, 0, 0, tzinfo=timezone.utc)
    with Session() as session:
        acc = Account(email=f"attachments-{uuid.uuid4().hex[:8]}@example.com", provider="imap")
        session.add(acc)
        session.flush()
        folder = Folder(account_id=acc.id, remote_id="INBOX", name="INBOX", role="inbox")
        session.add(folder)
        session.flush()
        existing = [
            Message(
                account_id=acc.id,
                remote_id=remote_id,
                subject=remote_id,
                from_address="sender@example.com",
                sort_time=now,
                has_attachments=has_attachments,
            )
            for remote_id, has_attachments in (
                ("unknown-true", True),
                ("unknown-false", False),
                ("explicit-false", True),
                ("explicit-true", False),
            )
        ]
        session.add_all(existing)
        session.flush()
        lease = acquire_lease(session, account_id=acc.id, owner_id="metadata-test", ttl=timedelta(minutes=5))
        page = MetadataPage(
            items=[
                RemoteMessageMeta(
                    remote_id="unknown-true",
                    subject="unknown-true",
                    from_address="sender@example.com",
                    from_name=None,
                    sort_time=now,
                    is_read=False,
                    has_attachments=None,
                ),
                RemoteMessageMeta(
                    remote_id="unknown-false",
                    subject="unknown-false",
                    from_address="sender@example.com",
                    from_name=None,
                    sort_time=now,
                    is_read=False,
                    has_attachments=None,
                ),
                RemoteMessageMeta(
                    remote_id="explicit-false",
                    subject="explicit-false",
                    from_address="sender@example.com",
                    from_name=None,
                    sort_time=now,
                    is_read=False,
                    has_attachments=False,
                ),
                RemoteMessageMeta(
                    remote_id="explicit-true",
                    subject="explicit-true",
                    from_address="sender@example.com",
                    from_name=None,
                    sort_time=now,
                    is_read=False,
                    has_attachments=True,
                ),
            ],
            next_cursor=None,
            exhausted=True,
        )

        apply_metadata_page(
            session,
            account_id=acc.id,
            folder_id=folder.id,
            fencing_token=lease.fencing_token,
            page=page,
        )
        session.commit()

        actual = {
            message.remote_id: message.has_attachments
            for message in session.scalars(select(Message).where(Message.account_id == acc.id))
        }
        assert actual == {
            "unknown-true": True,
            "unknown-false": False,
            "explicit-false": False,
            "explicit-true": True,
        }


def test_delta_apply_preserves_full_scan_complete_and_indexes():
    from mail_core.providers.base import DeltaChange, DeltaPage
    from mail_core.mail.storage.models import MessageSearch, SyncCheckpoint
    from mail_core.sync.delta import apply_delta_page
    from mail_core.sync.checkpoints import commit_checkpoint

    Session = get_session_factory()
    with Session() as session:
        acc = Account(email=f"delta-{uuid.uuid4().hex[:8]}@example.com", provider="imap")
        session.add(acc)
        session.flush()
        folder = Folder(account_id=acc.id, remote_id="INBOX", name="INBOX", role="inbox")
        session.add(folder)
        session.flush()
        lease = acquire_lease(session, account_id=acc.id, owner_id="w1", ttl=timedelta(minutes=5))
        commit_checkpoint(
            session,
            account_id=acc.id,
            folder_id=folder.id,
            fencing_token=lease.fencing_token,
            cursor={"uid_next": 1},
            full_scan_complete=False,  # incomplete baseline
        )
        page = DeltaPage(
            changes=[
                DeltaChange(
                    kind="upsert",
                    remote_id="301",
                    meta=RemoteMessageMeta(
                        remote_id="301",
                        subject="D",
                        from_address="a@b.c",
                        from_name=None,
                        sort_time=datetime.now(timezone.utc),
                        is_read=True,
                        has_attachments=False,
                        internet_message_id="<m301@x>",
                        uid=301,
                    ),
                )
            ],
            next_cursor={"uid_next": 302},
            exhausted=True,
        )
        apply_delta_page(
            session,
            account_id=acc.id,
            folder_id=folder.id,
            fencing_token=lease.fencing_token,
            page=page,
        )
        session.commit()
        cp = session.get(SyncCheckpoint, {"account_id": acc.id, "folder_id": folder.id})
        assert cp.full_scan_complete is False  # must NOT force True
        msg = session.scalar(select(Message).where(Message.account_id == acc.id))
        assert session.get(MessageSearch, msg.id) is not None


def test_apply_metadata_page_empty_folder_initializes_zero_folder_stats():
    """AC-004: apply_metadata_page with 0 items on new folder must initialize FolderStats(0, 0)."""
    Session = get_session_factory()
    with Session() as session:
        acc = Account(email=f"meta-empty-{uuid.uuid4().hex[:8]}@example.com", provider="imap")
        session.add(acc)
        session.flush()
        folder = Folder(account_id=acc.id, remote_id="EMPTY", name="EMPTY", role="other")
        session.add(folder)
        session.flush()
        lease = acquire_lease(session, account_id=acc.id, owner_id="w1", ttl=timedelta(minutes=5))
        page = MetadataPage(items=[], next_cursor={"uid_validity": 1}, exhausted=True)

        # Precondition: no FolderStats row
        assert session.get(FolderStats, folder.id) is None

        apply_metadata_page(
            session,
            account_id=acc.id,
            folder_id=folder.id,
            fencing_token=lease.fencing_token,
            page=page,
        )
        session.commit()

        stats = session.get(FolderStats, folder.id)
        assert stats is not None
        assert stats.total_count == 0
        assert stats.unread_count == 0
