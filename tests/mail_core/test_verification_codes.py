import os
from datetime import datetime, timedelta, timezone

import pytest

from mail_core.mail.application.verification_codes import identify, code_page


@pytest.mark.parametrize("text, expected", [
    ("您的登录验证码是 001234，5 分钟内有效", ["001234"]),
    ("Your verification code is 002345", ["002345"]),
    ("654321 is your security code", ["654321"]),
    ("验证码：123456 或 112233", ["123456", "112233"]),
    ("OTP: 654321\nOn Friday, Sam wrote:\nOTP: 453321", ["654321"]),
    ("订单号 123456 电话 13812345678 日期 2026-10-10", []),
    ("请勿回复\n> 验证码 123456", []),
    ("验证码通知\n订单号 123456", []),
    ("verification code expires in 10 minutes", []),
    ("验证码：2026-12-30", []),
    ("验证码：12345678901", []),
])
def test_local_codes(text, expected):
    assert identify("", text).codes == expected


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_directory_keeps_candidates_separate_across_accounts():
    from mail_core.mail.storage.models import Account, Message, MessageLocation, Folder, MessageBody
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.verification_codes import for_ids
    now = datetime.now(timezone.utc)
    with get_session_factory()() as db:
        accounts = []
        messages = []
        for index in range(2):
            a = Account(email=f"code-{index}@example.org", provider="imap")
            db.add(a)
            db.flush()
            accounts.append(a)
            f = Folder(account_id=a.id, remote_id="INBOX", name="INBOX", role="inbox")
            db.add(f)
            db.flush()
            m = Message(account_id=a.id, remote_id="one", from_address="one@example.org",
                        subject="验证码", is_read=False, sort_time=now - timedelta(minutes=index),
                        to_addresses=[a.email])
            db.add(m)
            db.flush()
            messages.append(m)
            db.add(MessageLocation(message_id=m.id, folder_id=f.id))
            db.flush()
            assert not for_ids(db,[m.id])[m.id].codes
            db.add(MessageBody(message_id=m.id, text_plain="001234，5分钟内有效"))
            db.flush()
        assert for_ids(db,[m.id])[m.id].codes == ["001234"]
        from mail_core.mail.application.verification_codes import index_pending
        assert code_page(db, 50, None)[0] == {}
        assert index_pending(db)
        results = list(code_page(db, 50, None)[0].items())
        assert [uid for uid, _ in results] == [m.id for m in messages]
        assert results[0][1].expires_at == now + timedelta(minutes=5)
        assert [v.recipient for _,v in results] == [a.email for a in accounts]
        assert not any(m.is_read for m in messages)
        accounts[0].sync_enabled = False
        db.delete(f)
        db.flush()
        assert list(code_page(db, 50, None)[0].items()) == []


def test_quoted_html_and_ambiguous_periods():
    from mail_core.mail.application.verification_codes import _extract
    now = datetime.now(timezone.utc)
    _, result = _extract((1, "Re: verification code", now, [], "OTP 123456", None,
                          "<p>hello</p><blockquote>OTP 123456</blockquote>"))
    assert result.codes == []
    assert identify("", "OTP: 345678\nYour subscription is valid for 5 hours", now).expires_at is None


def test_confirmed_alias_requires_unique_visible_match():
    from mail_core.mail.application.verification_codes import destination
    known = {"alias@example.org", "user@example.org"}
    assert destination(["alias@example.org"], "user@example.org", known) == "alias@example.org"
    assert destination(["other@example.org"], "user@example.org", known) == "user@example.org"
    assert destination(list(known), "user@example.org", known) == "user@example.org"


def test_dates_quoted_html_and_repeated_code_expiry():
    from mail_core.mail.application.verification_codes import _extract
    now = datetime.now(timezone.utc)
    for text in ("2026.12.30", "12.30.2026", "2026/12/30", "2026年12月30日"):
        assert not identify("验证码", text).codes
    _, result = _extract((1, "Re: update", now, [], None, None,
                          "<p>收到</p><div>From: A</div><p>OTP: 123456</p>"))
    assert not result.codes
    result = identify("OTP 001234", "OTP 001234. Valid for 5 minutes.", now)
    assert result.codes == ["001234"] and result.expires_at == now + timedelta(minutes=5)


@pytest.mark.skipif(not os.environ.get("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_reader_alias_only_from_one_trusted_recipient_on_same_account():
    from uuid import uuid4
    from mail_core.db.session import get_session_factory
    from mail_core.mail.storage.models import Account, AccountAlias
    from mail_core.mail.application.verification_codes import confirmed_alias

    with get_session_factory().begin() as session:
        account = Account(email=f"{uuid4()}@example.org", provider="imap", config={})
        session.add(account)
        session.flush()
        for source in ("manual", "provider", "metadata"):
            session.add(AccountAlias(account_id=account.id, alias_email=f"{source}@example.org", source=source))
        session.flush()
        assert confirmed_alias(session, account.id, ["manual@example.org"]) == "manual@example.org"
        assert confirmed_alias(session, account.id, ["metadata@example.org"]) is None
        assert confirmed_alias(session, account.id, ["manual@example.org", "provider@example.org"]) is None
        assert confirmed_alias(session, account.id, [account.email, "provider@example.org"]) is None
        assert confirmed_alias(session, uuid4(), ["manual@example.org"]) is None


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_historical_folder_pages_updates_and_mixed_locations():
    from uuid import uuid4
    from sqlalchemy import select
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.verification_codes import code_page, index_pending, has_pending
    from mail_core.mail.storage.models import Account, Folder, Message, MessageBody, MessageLocation, RemoteOperation

    when = datetime.now(timezone.utc) - timedelta(days=30)
    with get_session_factory().begin() as db:
        account = Account(email=f"{uuid4()}@example.org", provider="imap", config={})
        db.add(account)
        db.flush()
        folders = {role: Folder(account_id=account.id, remote_id=role, name=role, role=role)
                   for role in ("inbox", "archive", "junk", "other", "drafts", "sent", "trash")}
        db.add_all(folders.values())
        db.flush()
        messages = {}
        for role, folder in folders.items():
            m = Message(account_id=account.id, remote_id=role, subject="notice", sort_time=when,
                        from_address="same@example.org", is_read=False)
            db.add(m)
            db.flush()
            db.add(MessageLocation(message_id=m.id, folder_id=folder.id))
            db.add(MessageBody(message_id=m.id, text_plain="验证码 001234，5 分钟内有效"))
            messages[role] = m.id
        extra = MessageLocation(message_id=messages["trash"], folder_id=folders["archive"].id)
        db.add_all([extra, MessageLocation(message_id=messages["inbox"], folder_id=folders["junk"].id)])
        db.flush()
        assert code_page(db, 50, None)[0] == {}
        assert has_pending(db)
        assert all(value is None for value in db.scalars(select(Message.has_code).where(Message.account_id == account.id)))
        assert index_pending(db, batch=2) == 2
        assert has_pending(db)
        while index_pending(db, batch=2):
            pass
        assert not has_pending(db)
        expected = {messages[r] for r in ("inbox","archive","junk","other","trash")}
        cursor = None
        seen = []
        while True:
            hints, cursor, pending = code_page(db, 2, cursor)
            assert not pending
            for hint in hints.values():
                assert hint.codes == ["001234"] and hint.expires_at == when + timedelta(minutes=5)
            seen.extend(hints)
            if cursor is None:
                break
        assert seen == sorted(expected, reverse=True)
        db.delete(extra)
        db.flush()
        assert set(code_page(db, 50, None)[0]) == expected - {messages["trash"]}
        db.add(MessageLocation(message_id=messages["trash"], folder_id=folders["archive"].id))
        body = db.get(MessageBody, messages["junk"])
        body.text_plain = "ordinary"
        db.flush()
        assert set(code_page(db, 50, None)[0]) == expected - {messages["junk"]}
        assert has_pending(db)
        assert index_pending(db)
        assert messages["junk"] not in code_page(db, 50, None)[0]
        body.text_plain = "验证码 000123"
        db.flush()
        assert messages["junk"] not in code_page(db, 50, None)[0]
        assert index_pending(db)
        assert code_page(db, 50, None)[0][messages["junk"]].codes == ["000123"]
        account.sync_enabled = False
        db.flush()
        assert not code_page(db, 50, None)[0]
        account.sync_enabled = True
        db.flush()
        assert set(code_page(db, 50, None)[0]) == expected
        assert not any(db.scalars(select(Message.is_read).where(Message.account_id == account.id)))
        assert not db.scalar(select(RemoteOperation.id).where(RemoteOperation.account_id == account.id))


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_background_index_priority_eligibility_and_restart_progress():
    from uuid import uuid4
    from sqlalchemy import select
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.verification_codes import code_page, index_pending, has_pending
    from mail_core.mail.storage.models import Account, Folder, Message, MessageBody, MessageLocation

    now = datetime.now(timezone.utc)
    with get_session_factory().begin() as db:
        account = Account(email=f"{uuid4()}@example.org", provider="imap", config={})
        disabled = Account(email=f"{uuid4()}@example.org", provider="imap", config={}, sync_enabled=False)
        db.add_all([account, disabled])
        db.flush()
        inbox = Folder(account_id=account.id, remote_id="INBOX", name="INBOX", role="inbox")
        other = Folder(account_id=account.id, remote_id="Other", name="Other", role="other")
        trash = Folder(account_id=account.id, remote_id="Trash", name="Trash", role="trash")
        disabled_inbox = Folder(account_id=disabled.id, remote_id="INBOX", name="INBOX", role="inbox")
        db.add_all([inbox, other, trash, disabled_inbox])
        db.flush()
        backlog = Message(account_id=account.id, remote_id="backlog", subject="验证码 111111",
                          sort_time=now - timedelta(days=2), from_address="a@example.org")
        archived = Message(account_id=account.id, remote_id="archived", subject="验证码 333333",
                           sort_time=now - timedelta(days=3), from_address="a@example.org")
        trashed = Message(account_id=account.id, remote_id="trashed", subject="验证码 444444",
                          sort_time=now, from_address="a@example.org")
        hidden = Message(account_id=disabled.id, remote_id="hidden", subject="验证码 555555",
                         sort_time=now, from_address="a@example.org")
        db.add_all([backlog, archived, trashed, hidden])
        db.flush()
        backlog_id = backlog.id
        db.add_all([
            MessageLocation(message_id=backlog.id, folder_id=inbox.id),
            MessageLocation(message_id=archived.id, folder_id=other.id),
            MessageLocation(message_id=trashed.id, folder_id=trash.id),
            MessageLocation(message_id=hidden.id, folder_id=disabled_inbox.id),
        ])
        db.add_all([
            MessageBody(message_id=m.id, text_plain=m.subject) for m in (backlog, archived, trashed, hidden)
        ])
        db.flush()
        # Only eligible enabled-account messages consume batches.
        assert index_pending(db, batch=10) == 2
        db.expire_all()
        assert db.get(Message, hidden.id).has_code is None
        assert db.get(Message, trashed.id).has_code is None
        assert db.get(Message, backlog.id).has_code is True
        assert db.get(Message, archived.id).has_code is True
        assert not has_pending(db)

        # New mail arrives and outranks older unchecked history.
        newer = Message(account_id=account.id, remote_id="newer", subject="验证码 666666",
                        sort_time=now, from_address="a@example.org")
        db.add(newer)
        db.flush()
        db.add_all([
            MessageLocation(message_id=newer.id, folder_id=inbox.id),
            MessageBody(message_id=newer.id, text_plain="验证码 666666"),
        ])
        older = Message(account_id=account.id, remote_id="older", subject="验证码 777777",
                        sort_time=now - timedelta(days=5), from_address="a@example.org")
        db.add(older)
        db.flush()
        db.add_all([
            MessageLocation(message_id=older.id, folder_id=inbox.id),
            MessageBody(message_id=older.id, text_plain="验证码 777777"),
        ])
        db.flush()
        assert index_pending(db, batch=1) == 1
        db.expire_all()
        assert db.get(Message, newer.id).has_code is True
        assert db.get(Message, older.id).has_code is None

        # Changing a previously checked message re-prioritizes it ahead of new backlog.
        changed = db.get(Message, backlog.id)
        body = db.query(MessageBody).filter(MessageBody.message_id == backlog.id).one()
        body.text_plain = "验证码 888888"
        db.flush()
        db.expire_all()
        changed = db.get(Message, backlog.id)
        assert changed.has_code is None and changed.code_dirty is True
        assert index_pending(db, batch=1) == 1
        db.expire_all()
        assert db.get(Message, backlog.id).has_code is True
        assert db.get(Message, older.id).has_code is None

        # A later session resumes remaining progress from persistent state.
        assert has_pending(db)
        assert index_pending(db, batch=1) == 1
        db.flush()
        assert not has_pending(db)
        records = code_page(db, 50, None)[0]
        assert records[backlog.id].codes == ["111111", "888888"]
        assert records[newer.id].codes == ["666666"]
        assert records[older.id].codes == ["777777"]

    with get_session_factory().begin() as fresh:
        assert not has_pending(fresh)
        assert index_pending(fresh) == 0
        assert fresh.scalar(select(Message.code_dirty).where(Message.id == backlog_id)) is False


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_invalidation_covers_metadata_body_changes_and_removal():
    from uuid import uuid4
    from sqlalchemy import select
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.verification_codes import code_page, index_pending, has_pending
    from mail_core.mail.storage.models import Account, Folder, Message, MessageBody, MessageLocation

    now = datetime.now(timezone.utc)
    with get_session_factory().begin() as db:
        account = Account(email=f"{uuid4()}@example.org", provider="imap", config={})
        db.add(account)
        db.flush()
        inbox = Folder(account_id=account.id, remote_id="INBOX", name="INBOX", role="inbox")
        db.add(inbox)
        db.flush()
        m = Message(account_id=account.id, remote_id="one", subject="验证码 123456",
                    sort_time=now, from_address="a@example.org")
        db.add(m)
        db.flush()
        db.add(MessageLocation(message_id=m.id, folder_id=inbox.id))
        db.flush()
        assert index_pending(db)
        assert code_page(db, 50, None)[0][m.id].codes == ["123456"]

        m.subject = "普通通知"
        db.flush()
        db.refresh(m)
        assert m.has_code is None and m.code_dirty is True
        assert has_pending(db)
        assert m.id not in code_page(db, 50, None)[0]
        assert index_pending(db)
        db.refresh(m)
        assert m.id not in code_page(db, 50, None)[0]

        m.subject = "验证码"
        body = MessageBody(message_id=m.id, text_plain="old")
        db.add(body)
        db.flush()
        db.refresh(m)
        assert m.has_code is None and m.code_dirty is True
        assert index_pending(db)
        db.refresh(m)
        assert m.id not in code_page(db, 50, None)[0]
        assert not has_pending(db)

        body.text_plain = "您的验证码 001234"
        db.flush()
        db.refresh(m)
        assert m.has_code is None and m.code_dirty is True
        assert index_pending(db)
        assert code_page(db, 50, None)[0][m.id].codes == ["001234"]

        db.delete(body)
        db.flush()
        db.refresh(m)
        assert m.has_code is None and m.code_dirty is True
        assert index_pending(db)
        assert m.id not in code_page(db, 50, None)[0]

        db.delete(m)
        db.flush()
        assert code_page(db, 50, None)[0] == {}
        assert db.scalars(select(MessageBody.message_id).where(MessageBody.message_id == m.id)).all() == []


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_snippet_change_invalidates_previous_code():
    from uuid import uuid4
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.verification_codes import code_page, index_pending
    from mail_core.mail.storage.models import Account, Folder, Message, MessageLocation

    now = datetime.now(timezone.utc)
    with get_session_factory().begin() as db:
        account = Account(email=f"{uuid4()}@example.org", provider="imap", config={})
        db.add(account)
        db.flush()
        inbox = Folder(account_id=account.id, remote_id="INBOX", name="INBOX", role="inbox")
        db.add(inbox)
        db.flush()
        m = Message(account_id=account.id, remote_id="snippet", subject="通知",
                    snippet="验证码 654321", sort_time=now, from_address="a@example.org")
        db.add(m)
        db.flush()
        db.add(MessageLocation(message_id=m.id, folder_id=inbox.id))
        db.flush()
        assert index_pending(db)
        assert code_page(db, 50, None)[0][m.id].codes == ["654321"]
        m.snippet = "验证码 111111"
        db.flush()
        db.refresh(m)
        assert m.has_code is None and m.code_dirty is True
        assert index_pending(db)
        assert code_page(db, 50, None)[0][m.id].codes == ["111111"]


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_background_worker_loop_resumes_and_keeps_codes_out_of_logs(monkeypatch, caplog):
    import threading
    import time
    from uuid import uuid4
    from sqlalchemy import select, text
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.verification_codes import code_page
    from mail_core.mail.storage.models import Account, Folder, Message, MessageBody, MessageLocation
    from mail_core.worker import main as worker_main

    monkeypatch.setattr(worker_main, "_stop_event", threading.Event())
    now = datetime.now(timezone.utc)
    with get_session_factory().begin() as db:
        account = Account(email=f"{uuid4()}@example.org", provider="imap", config={})
        db.add(account)
        db.flush()
        inbox = Folder(account_id=account.id, remote_id="INBOX", name="INBOX", role="inbox")
        db.add(inbox)
        db.flush()
        ids = []
        for index in range(2):
            m = Message(account_id=account.id, remote_id=f"m{index}",
                        subject=f"验证码 {100000 + index}", sort_time=now - timedelta(minutes=index),
                        from_address="a@example.org")
            db.add(m)
            db.flush()
            ids.append(m.id)
            db.add(MessageLocation(message_id=m.id, folder_id=inbox.id))
            db.add(MessageBody(message_id=m.id, text_plain=m.subject))
        account_id = account.id
        folder_id = inbox.id
        db.flush()

    def wait_checked(expected):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with get_session_factory()() as db:
                checked = db.scalars(select(Message.has_code).where(Message.id.in_(expected))).all()
            if all(value is not None for value in checked):
                return
            time.sleep(0.05)
        raise AssertionError("background worker did not index messages")

    stop = threading.Event()
    thread = threading.Thread(target=worker_main._verification_index_loop, args=(stop,), daemon=True)
    with caplog.at_level("DEBUG"):
        thread.start()
        try:
            wait_checked(ids)
        finally:
            stop.set()
            thread.join(timeout=3)
        assert not thread.is_alive()

        with get_session_factory().begin() as db:
            late = Message(account_id=account_id, remote_id="late", subject="验证码 999999",
                           sort_time=now, from_address="a@example.org")
            db.add(late)
            db.flush()
            db.add(MessageLocation(message_id=late.id, folder_id=folder_id))
            db.add(MessageBody(message_id=late.id, text_plain="验证码 999999"))
            db.flush()
            late_id = late.id
            assert db.get(Message, late_id).has_code is None
        stop2 = threading.Event()
        thread2 = threading.Thread(target=worker_main._verification_index_loop, args=(stop2,), daemon=True)
        thread2.start()
        try:
            wait_checked([late_id])
        finally:
            stop2.set()
            thread2.join(timeout=3)
        assert not thread2.is_alive()

    with get_session_factory()() as db:
        records = code_page(db, 50, None)[0]
        assert set(records) == set(ids) | {late_id}
        assert records[late_id].codes == ["999999"]
        db_columns = set(db.scalars(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'messages'"
        )).all())
        assert {name for name in db_columns if "code" in name} == {"has_code", "code_dirty"}
        assert db.scalars(text(
            "SELECT table_name || '.' || column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() "
            "AND (column_name ILIKE '%verification%' OR column_name ILIKE '%verify%')"
        )).all() == []
    assert "100000" not in caplog.text
    assert "100001" not in caplog.text
    assert "999999" not in caplog.text
    assert {c.name for c in Message.__table__.columns if "code" in c.name} == {"has_code", "code_dirty"}


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_delete_account_emits_removal_event():
    from uuid import uuid4
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.accounts import delete_account_app
    from mail_core.mail.storage.models import Account
    from mail_core.realtime.dispatcher import get_dispatcher

    with get_session_factory().begin() as db:
        account = Account(email=f"{uuid4()}@example.org", provider="imap", config={})
        db.add(account)
        db.flush()
        account_id = account.id

    dispatcher = get_dispatcher()
    _, head = dispatcher.bus_head()
    delete_account_app(account_id)
    events = dispatcher.fetch_since(after_seq=head, limit=100) or []
    matching = [
        item for _, item in events
        if item.event_type == "account.updated" and item.account_id == str(account_id)
    ]
    assert matching
    assert matching[-1].payload == {"account_id": str(account_id), "deleted": True}
    with get_session_factory()() as db:
        assert db.get(Account, account_id) is None


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_verification_code_account_filter_pagination_and_invalid_query(api_client):
    from uuid import uuid4
    from sqlalchemy import update
    from mail_core.db.session import get_session_factory
    from mail_core.mail.storage.models import Account, Folder, Message, MessageBody, MessageLocation

    now = datetime.now(timezone.utc)
    with get_session_factory().begin() as db:
        accounts = [
            Account(email=f"{uuid4()}@example.org", provider="imap", config={})
            for _ in range(2)
        ]
        db.add_all(accounts)
        db.flush()
        expected = {account.id: [] for account in accounts}
        inboxes = {
            account.id: Folder(account_id=account.id, remote_id="INBOX", name="INBOX", role="inbox")
            for account in accounts
        }
        db.add_all(inboxes.values())
        db.flush()
        for index in range(4):
            account = accounts[index % 2]
            message = Message(
                account_id=account.id,
                remote_id=f"code-{index}",
                subject=f"验证码 {200000 + index}",
                sort_time=now - timedelta(minutes=index + 1),
                from_address="sender@example.org",
            )
            db.add(message)
            db.flush()
            db.add(MessageLocation(message_id=message.id, folder_id=inboxes[account.id].id))
            db.add(MessageBody(message_id=message.id, text_plain=message.subject))
            db.flush()
            db.execute(
                update(Message).where(Message.id == message.id).values(has_code=True, code_dirty=False)
            )
            expected[account.id].append(message.id)
        account_ids = [account.id for account in accounts]

    def walk(account_id):
        cursor = None
        seen = []
        while True:
            response = api_client.get(
                "/api/mail/verification-codes",
                params={"account_id": str(account_id), "limit": 1, **({"cursor": cursor} if cursor else {})},
            )
            assert response.status_code == 200, response.text
            body = response.json()
            seen.extend(item["id"] for item in body["items"])
            cursor = body["next_cursor"]
            if cursor is None:
                return seen

    with get_session_factory()() as db:
        direct, _, _ = code_page(db, 50, None, account_id=account_ids[0])
        assert set(direct) == set(expected[account_ids[0]])
    assert walk(account_ids[0]) == [str(value) for value in expected[account_ids[0]]]
    assert walk(account_ids[1]) == [str(value) for value in expected[account_ids[1]]]
    assert api_client.get(
        "/api/mail/verification-codes", params={"account_id": str(account_ids[0])}
    ).json()["items"][0]["account_id"] == str(account_ids[0])
    assert api_client.get(
        "/api/mail/verification-codes", params={"account_id": str(uuid4())}
    ).json()["items"] == []
    invalid = api_client.get(
        "/api/mail/verification-codes", params={"account_id": "not-a-uuid"}
    )
    assert invalid.status_code == 422
    ordinary = api_client.get("/api/mail/verification-codes", params={"limit": 50}).json()
    assert {item["account_id"] for item in ordinary["items"]} == {str(value) for value in account_ids}

    with get_session_factory().begin() as db:
        db.get(Account, account_ids[0]).sync_enabled = False
    assert api_client.get(
        "/api/mail/verification-codes", params={"account_id": str(account_ids[0])}
    ).json()["items"] == []
    remaining = api_client.get("/api/mail/verification-codes", params={"limit": 50}).json()
    assert {item["account_id"] for item in remaining["items"]} == {str(account_ids[1])}
