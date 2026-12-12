"""Medium-finding hardening: GC dry_run, IMAP repr, dispatcher drop, URLError, archive reclaim."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from tests.mail_core.outbound_fixtures import patch_gateway

from mail_core.blobs.gc import run_gc_blobs
from mail_core.providers.http import ProviderHttpError
from mail_core.providers.imap import ImapProvider
from mail_core.providers.oauth import urllib_json_request
from mail_core.realtime.dispatcher import OutboxDispatcher, SSE_STREAM_CLOSE

pytestmark_db = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def test_imap_provider_repr_redacts_password():
    p = ImapProvider(
        host="imap.example.com", port=993, username="u", password="s3cret-pass"
    )
    r = repr(p)
    assert "s3cret-pass" not in r
    assert "password=***" in r
    assert "imap.example.com" in r


def test_urllib_json_request_wraps_urlerror(monkeypatch):
    import urllib.error
    import urllib.request

    def boom(*_a, **_k):
        raise urllib.error.URLError("timed out")

    patch_gateway(monkeypatch, boom)
    with pytest.raises(ProviderHttpError) as ei:
        urllib_json_request("GET", "https://example.invalid/x")
    assert ei.value.status is None
    assert "timed out" in str(ei.value)


@pytestmark_db
def test_gc_dry_run_reports_would_delete_not_deleted(tmp_path, monkeypatch):
    from sqlalchemy import select

    from mail_core.db.session import get_session_factory
    from mail_core.mail.storage import MessageBlob

    monkeypatch.setenv("MAIL_CORE_BLOB_ROOT", str(tmp_path))
    Session = get_session_factory()
    digest = "b" * 64
    rel = f"bb/bb/{digest}.blob"
    (tmp_path / "bb" / "bb").mkdir(parents=True)
    (tmp_path / rel).write_bytes(b"x")
    with Session() as session:
        session.add(
            MessageBlob(
                content_sha256=digest,
                key_version=1,
                size_bytes=1,
                storage_path=rel,
                ref_count=0,
                gc_eligible_at=datetime.now(timezone.utc) - timedelta(hours=48),
            )
        )
        session.commit()

    out = run_gc_blobs(cool_off_hours=24.0, dry_run=True)
    assert out["dry_run"] is True
    assert out["deleted"] == 0
    assert out["would_delete"] >= 1
    assert out["unlinked"] == 0

    with Session() as session:
        assert (
            session.scalar(
                select(MessageBlob).where(MessageBlob.content_sha256 == digest)
            )
            is not None
        )
        assert (tmp_path / rel).exists()


def test_dispatch_queue_full_does_not_mark_and_sends_resync_hint():
    """Slow SSE consumer (t0243 bus): a full queue yields a resync hint and
    isolation, while the event remains in the ring for replay-based resync."""
    dispatcher = OutboxDispatcher()

    async def _setup_and_publish():
        q = dispatcher.subscribe()
        for i in range(256):
            q.put_nowait(
                {
                    "id": i,
                    "event": "pad",
                    "data": {},
                    "account_id": None,
                    "created_at": "",
                }
            )
        seq = dispatcher.publish("sync.progress", account_id=None, payload={"n": 1})
        queued = []
        while not q.empty():
            queued.append(q.get_nowait())
        return seq, queued

    seq, queued = asyncio.run(_setup_and_publish())
    hints = [
        ev
        for ev in queued
        if isinstance(ev, dict) and ev.get("event") == "client.resync_hint"
    ]
    assert hints and hints[0]["data"]["reason"] == "sse_queue_full"
    # Isolation closes the stream after the hint (baseline assertion
    # dropped during the t0243 migration; restored here).
    assert queued[-1] is SSE_STREAM_CLOSE
    assert dispatcher.fetch_since(after_seq=seq - 1) is not None
    replay = dispatcher.fetch_since(after_seq=seq - 1)
    assert replay and replay[0][1].payload == {"n": 1}
