import os
import shutil
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from mail_core.blobs import quota
from mail_core.blobs.storage_overview import overview


def _forbidden_filesystem_access(name: str):
    def fail(*_args, **_kwargs):
        raise AssertionError(f"storage overview touched filesystem via {name}")

    return fail


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_duplicates_and_locations_and_read_only(tmp_path, monkeypatch):
    from mail_core.db.session import get_session_factory
    from mail_core.mail.storage.models import (
        Account, Message, MessageBlob, Attachment, MessageLocation, Folder, OutgoingFile, OutgoingMessage,
    )
    from sqlalchemy import event

    archive = tmp_path / "blobs"
    archive.mkdir()
    sentinel = archive / "keep.bin"
    sentinel.write_bytes(b"x" * 64)
    quota.reset_quota_reservations_for_tests()
    reservation = quota.reserve_quota(
        root=archive,
        needed_bytes=100,
        worker_id="storage-overview-test",
        hard_limit_bytes=10_000,
    )
    assert reservation is not None
    used_before = quota.dir_size_bytes(archive)
    reserved_before = quota.get_active_reserved_bytes()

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
        with monkeypatch.context() as mp:
            for name in ("walk", "scandir", "listdir"):
                mp.setattr(os, name, _forbidden_filesystem_access(f"os.{name}"))
            mp.setattr(os, "statvfs", _forbidden_filesystem_access("os.statvfs"))
            mp.setattr(shutil, "disk_usage", _forbidden_filesystem_access("shutil.disk_usage"))
            result = overview(db)
            again = overview(db)
        payload = result.model_dump()
        assert "disk" not in payload
        assert set(payload) == {"logical", "unique", "saved", "drafts", "outbox", "accounts"}
        assert set(again.model_dump()) == set(payload)
        assert result.logical == 1000 and result.unique == 400 and result.saved == 600
        assert result.drafts == result.outbox == 100
        rows = {item.email:item for item in result.accounts}
        assert rows[a.email].total == 800 and rows[a.email].attachments == 200
        assert rows[b.email].total == rows[b.email].attachments == 0
        assert again.logical == result.logical and again.unique == result.unique
        assert len(statements) == 2 and all(sql.strip().lower().startswith(('with','select')) for sql in statements)
        assert not db.new and not db.dirty and not db.deleted
        assert quota.get_active_reserved_bytes() == reserved_before
        assert quota.dir_size_bytes(archive) == used_before
        assert sentinel.read_bytes() == b"x" * 64
        assert list(archive.iterdir()) == [sentinel]
        with pytest.raises(quota.QuotaExceededError):
            quota.reserve_quota(
                root=archive,
                needed_bytes=10_000,
                worker_id="storage-overview-test",
                hard_limit_bytes=10_000,
            )
    quota.release_quota_reservation(None, reservation)


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_storage_api_does_not_probe_disk_on_open_or_refresh(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from mail_core.api.app import app
    from tests.mail_core.conftest import TEST_API_KEY

    monkeypatch.setenv("MAIL_CORE_BLOB_ROOT", str(tmp_path / "missing-blob-root"))
    client = TestClient(app, headers={"Authorization": f"Bearer {TEST_API_KEY}"})
    with monkeypatch.context() as mp:
        for name in ("walk", "scandir", "listdir"):
            mp.setattr(os, name, _forbidden_filesystem_access(f"os.{name}"))
        mp.setattr(os, "statvfs", _forbidden_filesystem_access("os.statvfs"))
        mp.setattr(shutil, "disk_usage", _forbidden_filesystem_access("shutil.disk_usage"))
        for _ in range(2):
            response = client.get("/api/settings/storage")
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "no-store"
            body = response.json()
            assert "disk" not in body
            assert set(body) == {"logical", "unique", "saved", "drafts", "outbox", "accounts"}
