import os
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from mail_core.blobs.storage_overview import disk_info, overview


def test_unavailable_disk_is_unknown_without_creating_root(tmp_path):
    path = tmp_path / "missing"
    assert disk_info(path) is None
    assert not path.exists()


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_duplicates_and_locations_and_read_only(tmp_path):
    from mail_core.db.session import get_session_factory
    from mail_core.mail.storage.models import (
        Account, Message, MessageBlob, Attachment, MessageLocation, Folder, OutgoingFile, OutgoingMessage,
    )
    from sqlalchemy import event
    with get_session_factory()() as db:
        a = Account(email="used@example.org", provider="imap")
        b = Account(email="empty@example.org", provider="imap")
        raw = MessageBlob(content_sha256='1'*64, storage_path='raw', size_bytes=300, ref_count=2)
        part = MessageBlob(content_sha256='2'*64, storage_path='part', size_bytes=100, ref_count=4)
        db.add_all([a,b,raw,part])
        db.flush()
        for n in range(2):
            m = Message(account_id=a.id, remote_id=str(n), raw_blob_id=raw.id)
            db.add(m)
            db.flush()
            db.add(Attachment(message_id=m.id, filename='file', blob_id=part.id))
            for role in ('inbox','archive'):
                folder = Folder(account_id=a.id, name=role, role=role, remote_id=role+str(n))
                db.add(folder)
                db.flush()
                db.add(MessageLocation(folder_id=folder.id, message_id=m.id))
        for state in ('draft','waiting'):
            uid = uuid4()
            db.add(OutgoingMessage(id=uid,state=state,revision=1,content={},updated_at=datetime.now(timezone.utc)))
            db.flush()
            db.add(OutgoingFile(id=uuid4(),draft_id=uid,blob_id=part.id,plain_size=40))
        db.flush()
        statements = []
        event.listen(db.connection(), "before_cursor_execute", lambda conn, cursor, sql, *args: statements.append(sql))
        result = overview(db, tmp_path)
        assert result.disk.total > 0 and result.disk.free >= 0 and result.disk.used > 0
        assert result.logical == 1000 and result.unique == 400 and result.saved == 600
        assert result.drafts == result.outbox == 100
        rows = {item.email:item for item in result.accounts}
        assert rows[a.email].total == 800 and rows[a.email].attachments == 200
        assert rows[b.email].total == rows[b.email].attachments == 0
        assert overview(db, tmp_path).logical == result.logical
        assert len(statements) == 2 and all(sql.strip().lower().startswith(('with','select')) for sql in statements)
        assert not db.new and not db.dirty and not db.deleted
        assert not list(tmp_path.iterdir())
