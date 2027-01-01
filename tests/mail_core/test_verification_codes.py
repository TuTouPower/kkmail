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
    from mail_core.mail.application.verification_codes import code_page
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
        first, _, pending = code_page(db, 2, None, batch=2)
        assert pending and len(first) <= 2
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
        body.text_plain = "验证码 000123"
        db.flush()
        assert code_page(db, 50, None)[0][messages["junk"]].codes == ["000123"]
        account.sync_enabled = False
        db.flush()
        assert not code_page(db, 50, None)[0]
        account.sync_enabled = True
        db.flush()
        assert set(code_page(db, 50, None)[0]) == expected
        assert not any(db.scalars(select(Message.is_read).where(Message.account_id == account.id)))
        assert not db.scalar(select(RemoteOperation.id).where(RemoteOperation.account_id == account.id))
