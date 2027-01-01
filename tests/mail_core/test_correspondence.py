import os
import pytest
import uuid
from types import SimpleNamespace

from mail_core.mail.application.correspondence import chain, targets, quoted_text
from mail_core.mail.application.outgoing import Draft, build_mail


def test_reply_addresses_and_original_reference():
    msg = SimpleNamespace(from_address="original@example.org",
                          to_addresses=["me@example.org", "ALIAS@example.org", "a@example.org"],
                          cc_addresses=["A@example.org", "b@example.org"])
    own = {"me@example.org", "alias@example.org"}
    assert targets(msg, ["reply@example.org"], own, True) == (
        ["reply@example.org", "a@example.org"], ["b@example.org"])
    assert targets(msg, [], own, False) == (["original@example.org"], [])
    draft = Draft(to="a@example.org", text="Hi", parent="<a@example.org>")
    mail = build_mail(draft, "me@example.org", [])
    assert mail["In-Reply-To"] == mail["References"] == "<a@example.org>"
    assert build_mail(Draft(to=draft.to), "me@example.org", []).get("References") is None


def test_ambiguous_missing_and_cyclic_headers():
    links = {1: ("a", "b"), 2: ("b", "a"), 3: ("c", "b"), 4: ("d", "missing")}
    assert chain(links, 1) == {1,2,3}
    assert chain(links, 4) == {4}
    assert chain({1: ("a", None), 2: ("a", None), 3: ("b", "a")}, 3) == {3}


def test_private_urls_do_not_leave_the_instance():
    result = quoted_text("plain https://host/api/mail/messages/abc/remote-images?token=123", None)
    assert 'token=' not in result and 'plain' in result


@pytest.mark.skipif(not os.environ.get("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_local_conversation_and_reply_draft():
    import base64
    from datetime import datetime, timezone
    from email.message import EmailMessage
    from mail_core.mail.storage.models import Account, Message
    from mail_core.blobs.archive import archive_message_mime
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.correspondence import conversation, derive

    with get_session_factory().begin() as db:
        a = Account(email="local@example.org", provider="imap", config={})
        b = Account(email="other@example.org", provider="imap", config={})
        db.add_all([a, b])
        db.flush()
        def write(account, number, parent=None):
            mid = f"<m{number}@example.org>"
            m = Message(account_id=account.id, remote_id=str(uuid.uuid4()), subject="same",
                        internet_message_id=mid, from_address="origin@example.org",
                        to_addresses=["alias@example.org"], sort_time=datetime(2026,1,number,tzinfo=timezone.utc))
            db.add(m)
            db.flush()
            source = EmailMessage()
            source["Message-ID"] = mid
            source["Reply-To"] = "reply@example.org"
            source["To"] = "alias@example.org"
            if parent:
                source["In-Reply-To"] = parent
            source.set_content("test body")
            source.add_attachment(b"proof", maintype="text", subtype="plain", filename="proof.txt")
            archive_message_mime(db, message=m, mime_bytes=source.as_bytes())
            db.flush()
            return m
        first = write(a,1)
        second = write(a,2,first.internet_message_id)
        write(a,3)
        write(b,4,first.internet_message_id)
        assert [r["id"] for r in conversation(db, first)] == [first.id, second.id]
        reply = derive(db, first, 'reply')
        assert reply["warn_identity"] and reply["changed_target"]
        assert reply["draft"].to == "reply@example.org"
        assert not reply["draft"].files
        assert reply["draft"].parent == first.internet_message_id
        fwd = derive(db, first, "forward")
        assert not fwd["missing"] and not fwd["draft"].to
        assert base64.b64decode(fwd["draft"].files[0].data) == b"proof"


def test_quoted_instructions_are_literal():
    raw = "![图](cid:part1) [说明](./file)"
    mail = build_mail(Draft(to="a@example.org", text=quoted_text(raw,None)), "me@example.org", [])
    for mode in ('plain','html'):
        assert raw in mail.get_body((mode,)).get_content()


def test_duplicate_headers_never_use_fallback():
    from mail_core.mail.domain.reply_links import relation
    raw = b'Message-ID: <a@x>\nMessage-ID: <b@x>\nIn-Reply-To: <p@x>\n\n'
    assert relation(raw, '<a@x>') == [None, None]
    assert relation(b'References: <a@x>\nReferences: <b@x>\n\n', '<c@x>') == ['<c@x>', None]


def test_partial_missing_and_corrupt_files(monkeypatch):
    from mail_core.mail.application import correspondence as c
    from mail_core.blobs.crypto import BlobCryptoError
    def read(self, digest):
        if digest == 'bad':
            raise BlobCryptoError()
        yield b'x'
    monkeypatch.setattr(c.BlobStore, 'iter_plaintext_verified', read)
    att = lambda name: SimpleNamespace(filename=name, size_bytes=1, is_inline=False)
    rows = [(att('broken'),'bad')] + [(att(str(i)), 'good') for i in range(101)]
    msg = SimpleNamespace(id=uuid.uuid4(), has_attachments=True, parse_error='attachment_size_exceeded', attachments=[])
    files, missing = c._forward_files(SimpleNamespace(execute=lambda query: rows), msg, SimpleNamespace(provider='imap'))
    assert len(files) == 100 and 'broken' in missing and '100' in missing and len(missing) >= 3


def test_index_migrations_preserve_mail_schema_and_reply_dependencies():
    from mail_core.db import baseline
    from alembic.script import ScriptDirectory
    scripts = ScriptDirectory.from_config(baseline.alembic_config())
    assert scripts.get_heads() == [baseline.CURRENT_HEAD_REVISION]
    revisions = [r.revision for r in scripts.walk_revisions()]
    assert scripts.get_revision("20270101_0005").down_revision == "20261230_0004"
    assert scripts.get_revision("20261230_0004").down_revision == "20261230_0003"
    assert scripts.get_revision("20270101_0006").down_revision == "20270101_0005"
    assert revisions[-1] == baseline.UNIFIED_BASELINE_REVISION
    tables = baseline._baseline_metadata().tables
    assert set(tables) == baseline.REQUIRED_TABLES
    assert len(tables) == 19
    assert {"account_aliases", "outgoing_messages", "outgoing_files"} <= set(tables)
    assert set(tables).isdisjoint({"worker_jobs", "outbox", "sync_plans", "sync_targets",
                                  "sync_executions", "account_sync_activity", "account_patrol_state", "folder_patrol_status"})
    assert "reply_link" in tables["message_bodies"].c
    assert {"ix_message_bodies_link_0", "ix_message_bodies_link_1", "ix_message_bodies_pending"} <= {
        index.name for index in tables["message_bodies"].indexes
    }


@pytest.mark.skipif(not os.environ.get("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_legacy_content_id_attachment_and_conversation_backfill():
    from email.message import EmailMessage
    from mail_core.mail.storage.models import Account, Message, Attachment, MessageBody
    from mail_core.blobs.archive import archive_message_mime
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.correspondence import conversation, derive
    from sqlalchemy import select

    with get_session_factory().begin() as db:
        a = Account(email="legacy@example.org", provider="imap", config={})
        db.add(a)
        db.flush()
        m = Message(account_id=a.id, remote_id=str(uuid.uuid4()), subject="legacy",
                    internet_message_id="<legacy@example.org>", from_address="origin@example.org")
        db.add(m)
        db.flush()
        source = EmailMessage()
        source["Message-ID"] = m.internet_message_id
        source.set_content("test")
        source.add_attachment(b"attached", maintype="text", subtype="plain", filename="proof.txt", cid="<proof>")
        archive_message_mime(db, message=m, mime_bytes=source.as_bytes())
        db.flush()
        att = db.scalar(select(Attachment).where(Attachment.message_id == m.id))
        assert not att.is_inline
        att.is_inline = True
        body = db.get(MessageBody, m.id)
        assert body.reply_link == [m.internet_message_id, None]
        from sqlalchemy import null
        body.reply_link = null()
        db.flush()
        assert derive(db, m, "forward")["draft"].files[0].name == "proof.txt"
        assert conversation(db, m)[0]["id"] == m.id
        db.refresh(body)
        assert body.reply_link == [m.internet_message_id, None]


def test_pending_headers_can_only_block_ambiguous_links():
    from mail_core.mail.application.correspondence import indexed_members
    rows = [(1, '<a@x>', None, 'pending'), (2, '<b@x>', ['<b@x>', '<a@x>'], 'ready')]
    assert indexed_members(rows, 2) == {2}
    rows.append((3, '<a@x>', ['<a@x>', None], 'ready'))
    assert indexed_members(rows, 2) == {2}
    assert indexed_members(rows[1:], 2) == {2,3}


@pytest.mark.skipif(not os.environ.get("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_conversation_does_not_load_unrelated_headers():
    from mail_core.mail.storage.models import Account, Message, MessageBody
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.correspondence import conversation
    from sqlalchemy import event

    with get_session_factory().begin() as db:
        account = Account(email=f"{uuid.uuid4()}@example.org", provider="imap", config={})
        db.add(account)
        db.flush()
        messages = [Message(account_id=account.id, remote_id=str(i), internet_message_id=f"<{i}@x>",
                            subject="same", from_address="origin@example.org") for i in range(250)]
        db.add_all(messages)
        db.flush()
        db.add_all(MessageBody(message_id=m.id, reply_link=[m.internet_message_id, "<0@x>" if i == 1 else None])
                   for i, m in enumerate(messages))
        db.flush()
        counts = []

        def capture(conn, cursor, statement, parameters, context, many):
            if statement.lstrip().upper().startswith("SELECT"):
                counts.append(cursor.rowcount)

        conn = db.connection()
        event.listen(conn, "after_cursor_execute", capture)
        try:
            assert {row["id"] for row in conversation(db, messages[1])} == {m.id for m in messages[:2]}
        finally:
            event.remove(conn, "after_cursor_execute", capture)
        assert sum(counts) < 20


@pytest.mark.skipif(not os.environ.get("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_conversation_lookup_plan_and_unresolved_parent_fanout():
    from sqlalchemy import event, text
    from mail_core.mail.storage.models import Account, Message, MessageBody
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.correspondence import conversation

    def nodes(plan):
        yield plan
        for child in plan.get("Plans", []):
            yield from nodes(child)

    with get_session_factory().begin() as db:
        a = Account(email=f"{uuid.uuid4()}@example.org", provider="imap", config={})
        db.add(a)
        db.flush()

        def add(key, parent=None):
            m = Message(account_id=a.id, remote_id=str(uuid.uuid4()), internet_message_id=key,
                        subject="same", from_address="sender@example.org")
            db.add(m)
            db.flush()
            db.add(MessageBody(message_id=m.id, reply_link=[key, parent]))
            db.flush()
            return m

        root = add("<root@x>")
        focus = add("<focus@x>", "<root@x>")
        missing = add("<missing@x>", "<absent@x>")
        duplicate = add("<duplicate@x>", "<ambiguous@x>")
        add("<ambiguous@x>")
        add("<ambiguous@x>")
        conn = db.connection()

        def measure():
            conn.exec_driver_sql("ANALYZE messages")
            conn.exec_driver_sql("ANALYZE message_bodies")
            statements = []

            def capture(conn, cursor, statement, parameters, context, many):
                if statement.lstrip().upper().startswith("SELECT"):
                    statements.append((statement, parameters, cursor.rowcount))

            event.listen(conn, "after_cursor_execute", capture)
            try:
                for message, expected in [(focus, {root.id, focus.id}), (missing, {missing.id}),
                                          (duplicate, {duplicate.id})]:
                    assert {r["id"] for r in conversation(db, message)} == expected
            finally:
                event.remove(conn, "after_cursor_execute", capture)
            assert max(n for _, _, n in statements) < 10
            scans = []
            for sql, params, _ in statements:
                plan = conn.exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, params).scalar()[0]["Plan"]
                for node in nodes(plan):
                    if node.get("Relation Name") in {"messages", "message_bodies"}:
                        scans.append((node["Actual Rows"] + node.get("Rows Removed by Filter", 0)) * node["Actual Loops"])
            return max(scans)

        initial = measure()
        db.execute(text("""
            WITH inserted AS (
                INSERT INTO messages (id, account_id, remote_id, internet_message_id, subject, from_address)
                SELECT gen_random_uuid(), :aid, i::text, '<other' || i || '@x>', 'same', 'sender@example.org'
                FROM generate_series(1, 3000) AS i RETURNING id, remote_id, internet_message_id
            )
            INSERT INTO message_bodies (message_id, reply_link)
            SELECT id, jsonb_build_array(internet_message_id, CASE WHEN remote_id::int % 2 = 0
                THEN '<absent@x>' ELSE '<ambiguous@x>' END) FROM inserted
        """), {"aid": a.id})
        assert measure() <= initial + 32
