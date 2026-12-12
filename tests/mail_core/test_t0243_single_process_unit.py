"""t0243 single-process core: schema shape, coordinator ordering, in-memory bus.

These tests encode the new semantics replacing the deleted DB-queue white-box
suite (worker_jobs/outbox/leases/threads). DB-backed migration and SSE
commit/rollback behaviour live in test_t0243_single_process_pg.py.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid

import pytest

EXPECTED_17_TABLES = {
    "account_groups",
    "credential_secrets",
    "app_settings",
    "auth_credentials",
    "accounts",
    "account_aliases",
    "folders",
    "messages",
    "message_locations",
    "message_bodies",
    "message_blobs",
    "attachments",
    "sync_checkpoints",
    "remote_operations",
    "folder_stats",
    "message_search",
    "sender_remote_image_allows",
}


def test_orm_metadata_is_exactly_17_tables_with_inline_columns():
    from mail_core.db.base import Base
    import mail_core.mail.storage.models as models

    assert set(Base.metadata.tables) == EXPECTED_17_TABLES
    assert hasattr(models, "AccountAlias")
    msg_cols = set(models.Message.__table__.columns.keys())
    assert {
        "raw_blob_id",
        "remote_images_allowed",
        "archive_state",
        "archive_error",
    } <= msg_cols
    assert "thread_id" not in msg_cols
    acct_cols = set(models.Account.__table__.columns.keys())
    assert "recipient_addresses" not in acct_cols
    assert "last_patrol_status" in models.Folder.__table__.columns
    assert "is_hot_only" not in models.MessageBody.__table__.columns
    alias_cols = set(models.AccountAlias.__table__.columns.keys())
    assert {
        "account_id",
        "alias_email",
        "source",
        "first_seen_at",
        "last_seen_at",
    } <= alias_cols


def test_search_and_remote_op_indexes_declared_and_no_drift_whitelist():
    from mail_core.db.base import Base
    from mail_core.db.baseline import _BASELINE_ONLY_INDEXES
    import mail_core.mail.storage.models as models

    assert not _BASELINE_ONLY_INDEXES
    search_indexes = {idx.name for idx in models.MessageSearch.__table__.indexes}
    assert "ix_message_search_from_trgm" not in search_indexes
    assert {
        "ix_message_search_account",
        "ix_message_search_document",
        "ix_message_search_subject_trgm",
        "ix_message_search_from_text_trgm",
        "ix_message_search_to_text_trgm",
    } <= search_indexes
    remote_indexes = {idx.name for idx in models.RemoteOperation.__table__.indexes}
    assert {
        "ix_remote_operations_pending",
        "ix_remote_operations_retry",
    } <= remote_indexes
    assert Base.metadata is not None


def test_dead_modules_and_symbols_removed():
    import importlib.util

    for mod in (
        "mail_core.threading.rules",
        "mail_core.system_metrics",
        "mail_core.sync.retention",
        "mail_core.worker.heartbeat",
        "mail_core.worker.healthcheck",
        "mail_core.liveness",
        "mail_core.realtime.listener",
        "mail_core.realtime.notify",
        "mail_core.realtime.outbox",
        "mail_core.realtime.publication",
        "mail_core.worker.wake",
    ):
        try:
            spec = importlib.util.find_spec(mod)
        except (ModuleNotFoundError, ImportError):
            spec = None
        assert spec is None, mod
    from mail_core.blobs import archive as archive_mod
    from mail_core.sync import delta as delta_mod

    assert not hasattr(archive_mod, "ingest_inline_mime")
    assert not hasattr(archive_mod, "MAX_HOT_BODIES")
    assert not hasattr(delta_mod, "_prefetch_inline_mimes")


def test_single_html_text_implementation():
    from mail_core.mail.domain.html_text import html_to_text
    from mail_core.blobs.archive import extract_preview_text

    assert (
        extract_preview_text(None, "<p>Hello <b>World</b></p><script>x</script>", None)
        == "Hello World"
    )
    assert html_to_text("<head><title>t</title></head><p>A&nbsp;B</p>") == "A B"
    import mail_core.mail.application.queries as queries

    assert not hasattr(queries, "_BodyPreviewParser")


def _task(account_id, job_type, origin="foreground", payload=None, priority=50):
    from mail_core.sync.coordinator import CoordinatorTask

    return CoordinatorTask(
        id=uuid.uuid4(),
        job_type=job_type,
        account_id=account_id,
        payload=dict(payload or {}),
        execution_origin=origin,
        priority=priority,
    )


def test_coordinator_priority_order_and_per_account_serial():
    from mail_core.mail.domain.enums import JobType
    from mail_core.sync.coordinator import AccountCoordinatorPool, effective_priority

    acc = uuid.uuid4()
    body = _task(
        acc, JobType.ARCHIVE_MIME_BATCH.value, payload={"message_id": str(uuid.uuid4())}
    )
    push = _task(acc, JobType.REMOTE_OPERATION_PUSH.value)
    fg = _task(acc, JobType.SYNC_FOLDER_DELTA.value)
    bg = _task(acc, JobType.SYNC_FOLDER_DELTA.value, origin="background")
    assert (
        effective_priority(body)
        < effective_priority(push)
        < effective_priority(fg)
        < effective_priority(bg)
    )

    pool = AccountCoordinatorPool()
    try:
        order = []
        lock = threading.Lock()
        active = {"n": 0, "peak": 0}

        def executor(task):
            with lock:
                active["n"] += 1
                active["peak"] = max(active["peak"], active["n"])
                order.append(task.job_type)
            time.sleep(0.02)
            with lock:
                active["n"] -= 1
            task.status = "done"
            return True

        pool.executor = executor
        for t in (bg, fg, push, body):
            pool.submit(t)
        pool.start()
        assert pool.wait_idle(timeout=5)
        assert order == [body.job_type, push.job_type, fg.job_type, bg.job_type]
        assert active["peak"] == 1
    finally:
        pool.stop()


def test_coordinator_slow_account_does_not_block_other_account():
    from mail_core.mail.domain.enums import JobType
    from mail_core.sync.coordinator import AccountCoordinatorPool

    slow_acc, fast_acc = uuid.uuid4(), uuid.uuid4()
    pool = AccountCoordinatorPool()
    try:
        done_fast = threading.Event()

        def executor(task):
            if task.account_id == fast_acc:
                done_fast.set()
            else:
                time.sleep(0.5)
            task.status = "done"
            return True

        pool.executor = executor
        pool.submit(_task(slow_acc, JobType.SYNC_FOLDER_DELTA.value))
        pool.submit(_task(fast_acc, JobType.SYNC_FOLDER_DELTA.value))
        pool.start()
        assert done_fast.wait(timeout=2)
        assert pool.wait_idle(timeout=5)
    finally:
        pool.stop()


def test_bus_publish_ring_replay_and_resync_gap():
    from mail_core.realtime.dispatcher import OutboxDispatcher

    async def run():
        d = OutboxDispatcher(ring_size=5)
        q = d.subscribe()
        seqs = [
            d.publish("message.upserted", account_id="acc-1", payload={"i": i})
            for i in range(8)
        ]
        assert seqs == list(range(1, 9))
        item = await asyncio.wait_for(q.get(), timeout=1)
        assert item["publication_seq"] == 1
        assert item["event"] == "message.upserted"
        assert item["id"].startswith("v2:")
        epoch, head = d.bus_head()
        assert head == 8
        # cursor behind the ring window -> resync signal, not silent loss
        replay = d.fetch_since(after_seq=1, limit=100)
        assert replay is None
        replay_ok = d.fetch_since(after_seq=6, limit=100)
        assert replay_ok is not None and [s for s, *_ in replay_ok] == [7, 8]
        d.unsubscribe(q)

    asyncio.run(run())


# -- SSE endpoint replay branches (t0243 review test f0002) -----------------
# Direct _build_replay coverage against a real OutboxDispatcher bus
# substituted via the module's get_dispatcher seam; the replay logic
# itself is the production code under test.


def _replay_setup(monkeypatch, *, ring_size=1000):
    from mail_core.api import sse as sse_mod
    from mail_core.realtime.dispatcher import OutboxDispatcher

    dispatcher = OutboxDispatcher(ring_size=ring_size)
    monkeypatch.setattr(sse_mod, "get_dispatcher", lambda: dispatcher)
    return dispatcher, sse_mod


def _reasons(plan):
    return [frame[2].get("reason") for frame in plan.frames]


def test_sse_replay_initial_connect_and_malformed_cursors(monkeypatch):
    dispatcher, sse_mod = _replay_setup(monkeypatch)
    epoch, head = dispatcher.bus_head()
    head_cursor = f"v2:{epoch}:{head}"
    plan = sse_mod._build_replay(None, None)
    assert _reasons(plan) == ["initial_connect"]
    assert plan.cursor == head_cursor and plan.cursor_seq == head
    for raw in (
        "not-a-cursor",
        "-1",
        "v2:not-a-uuid:1",
        f"v2:{epoch}:-1",
        f"v2:{epoch}:abc",
        f"v2:{uuid.uuid4()}:0",
    ):
        plan = sse_mod._build_replay(raw, None)
        assert _reasons(plan) == ["epoch_mismatch"], raw
        assert plan.frames[0][1] == "client.resync_hint"
        assert plan.cursor == head_cursor


def test_sse_replay_cursor_ahead_and_normal_replay(monkeypatch):
    dispatcher, sse_mod = _replay_setup(monkeypatch)
    for i in range(3):
        dispatcher.publish("sync.progress", payload={"n": i})
    epoch, head = dispatcher.bus_head()
    ahead = sse_mod._build_replay(f"v2:{epoch}:{head + 5}", None)
    assert _reasons(ahead) == ["cursor_ahead"]
    assert ahead.frames[0][2]["last_seq"] == head + 5
    plan = sse_mod._build_replay(f"v2:{epoch}:1", None)
    assert [f[2] for f in plan.frames] == [{"n": 1}, {"n": 2}]
    assert [f[1] for f in plan.frames] == ["sync.progress", "sync.progress"]
    assert plan.cursor_seq == head
    assert plan.cursor == f"v2:{epoch}:{head}"


def test_sse_replay_retention_gap_when_cursor_pruned(monkeypatch):
    dispatcher, sse_mod = _replay_setup(monkeypatch, ring_size=5)
    for i in range(8):
        dispatcher.publish("sync.progress", payload={"n": i})
    epoch, head = dispatcher.bus_head()
    plan = sse_mod._build_replay(f"v2:{epoch}:1", None)
    assert _reasons(plan) == ["retention_gap"]
    assert plan.frames[0][2]["pruned_through_seq"] == 3
    assert plan.frames[0][2]["last_seq"] == 1
    assert plan.cursor_seq == head


def test_sse_replay_gap_too_large(monkeypatch):
    dispatcher, sse_mod = _replay_setup(monkeypatch)
    for i in range(sse_mod.RESYNC_GAP + 1):
        dispatcher.publish("sync.progress", payload={"n": i})
    epoch, head = dispatcher.bus_head()
    plan = sse_mod._build_replay(f"v2:{epoch}:0", None)
    assert _reasons(plan) == ["gap_too_large"]
    assert plan.frames[0][2]["last_seq"] == 0
    assert plan.cursor_seq == head


def test_sse_replay_truncated_page_emits_resync_hint(monkeypatch):
    dispatcher, sse_mod = _replay_setup(monkeypatch)
    monkeypatch.setattr(sse_mod, "REPLAY_LIMIT", 2)
    for i in range(5):
        dispatcher.publish("sync.progress", payload={"n": i})
    epoch, head = dispatcher.bus_head()
    plan = sse_mod._build_replay(f"v2:{epoch}:0", None)
    assert [f[2].get("n") for f in plan.frames[:2]] == [0, 1]
    assert plan.frames[-1][1] == "client.resync_hint"
    assert plan.frames[-1][2]["reason"] == "replay_truncated"
    assert plan.frames[-1][2]["last_seq"] == 2
    assert plan.cursor_seq == head


def test_sse_replay_account_filter(monkeypatch):
    dispatcher, sse_mod = _replay_setup(monkeypatch)
    acc_a, acc_b = uuid.uuid4(), uuid.uuid4()
    dispatcher.publish("sync.progress", account_id=str(acc_a), payload={"n": "a1"})
    dispatcher.publish("sync.progress", account_id=str(acc_b), payload={"n": "b1"})
    dispatcher.publish("sync.progress", account_id=None, payload={"n": "global"})
    dispatcher.publish("sync.progress", account_id=str(acc_a), payload={"n": "a2"})
    epoch, head = dispatcher.bus_head()
    plan = sse_mod._build_replay(f"v2:{epoch}:0", acc_a)
    assert [f[2]["n"] for f in plan.frames] == ["a1", "global", "a2"]
    plan_all = sse_mod._build_replay(f"v2:{epoch}:0", None)
    assert [f[2]["n"] for f in plan_all.frames] == ["a1", "b1", "global", "a2"]


def test_close_session_streams_cuts_stale_session_keeps_current_and_api_key(
    monkeypatch,
):
    # t0243 review test f0003: password change bumps session_epoch; the
    # in-process dispatcher must immediately close stale session streams
    # (SSE_STREAM_CLOSE sentinel, subscription removed) while current
    # session and api_key (epoch-less) subscribers stay untouched.
    from mail_core.realtime.dispatcher import OutboxDispatcher, SSE_STREAM_CLOSE

    async def scenario():
        dispatcher = OutboxDispatcher()
        stale = dispatcher.subscribe(session_epoch=10)
        stale_acct = dispatcher.subscribe(account_id="acc-1", session_epoch=11)
        current = dispatcher.subscribe(session_epoch=12)
        api_key = dispatcher.subscribe(account_id="acc-2")
        dispatcher.close_session_streams(current_epoch=12)
        assert await asyncio.wait_for(stale.get(), timeout=1) is SSE_STREAM_CLOSE
        assert await asyncio.wait_for(stale_acct.get(), timeout=1) is SSE_STREAM_CLOSE
        assert current.empty()
        assert api_key.empty()
        # Stale subscriptions removed; current + api_key remain subscribed.
        assert dispatcher.has_local_subscribers()
        dispatcher.close_session_streams(current_epoch=13)
        assert await asyncio.wait_for(current.get(), timeout=1) is SSE_STREAM_CLOSE
        assert api_key.empty()
        dispatcher.unsubscribe(stale)
        dispatcher.unsubscribe(current)
        dispatcher.unsubscribe(api_key)

    asyncio.run(scenario())


# -- One-step archive selection branches (t0243 review test f0006) ----------


class _DeltaFakeSession:
    def __init__(self, existing=()):
        self._existing = list(existing)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def scalars(self, _stmt):
        existing = self._existing

        class _Result:
            def all(self):
                return list(existing)

        return _Result()


class _DeltaProviderStub:
    def __init__(self, routes):
        self._routes = routes
        self.calls: list[str] = []

    def fetch_mime(self, remote_id):
        self.calls.append(remote_id)
        value = self._routes[remote_id]
        if isinstance(value, BaseException):
            raise value
        return value


def _delta_page(**sizes):
    from mail_core.providers.base import DeltaChange, DeltaPage, RemoteMessageMeta

    changes = []
    for rid, size in sizes.items():
        meta = RemoteMessageMeta(
            remote_id=rid,
            subject="s",
            from_address="a@b.c",
            from_name=None,
            sort_time=None,
            is_read=None,
            has_attachments=None,
            size_bytes=size,
        )
        changes.append(DeltaChange(kind="upsert", remote_id=rid, meta=meta))
    return DeltaPage(changes=changes, next_cursor=None, exhausted=True)


def _fetch_new(provider, page, existing=()):
    from mail_core.sync.delta import _fetch_new_message_mimes

    return _fetch_new_message_mimes(
        provider, lambda: _DeltaFakeSession(existing), uuid.uuid4(), page
    )


def test_one_step_fetch_skips_oversize_meta():
    from mail_core.sync.delta import INLINE_MIME_MAX_BYTES

    provider = _DeltaProviderStub({"big": b"x" * 10})
    out = _fetch_new(provider, _delta_page(big=INLINE_MIME_MAX_BYTES + 1))
    assert out == {}
    assert provider.calls == []


def test_one_step_fetch_boundary_and_unknown_size():
    from mail_core.sync.delta import INLINE_MIME_MAX_BYTES

    small = b"From: a@b.c\r\n\r\nbody\n"
    provider = _DeltaProviderStub({"exact": small, "unknown": small})
    out = _fetch_new(
        provider,
        _delta_page(exact=INLINE_MIME_MAX_BYTES, unknown=None),
    )
    assert out == {"exact": small, "unknown": small}
    assert provider.calls == ["exact", "unknown"]


def test_one_step_fetch_failure_isolated_and_oversize_raw_discarded():
    from mail_core.sync.delta import INLINE_MIME_MAX_BYTES

    provider = _DeltaProviderStub(
        {
            "boom": RuntimeError("conn reset"),
            "huge-raw": b"x" * (INLINE_MIME_MAX_BYTES + 1),
            "ok": b"raw-ok",
        }
    )
    out = _fetch_new(provider, _delta_page(boom=10, **{"huge-raw": 10}, ok=10))
    assert out == {"ok": b"raw-ok"}


def test_one_step_fetch_skips_existing_messages():
    provider = _DeltaProviderStub({"old": b"raw", "new": b"raw-new"})
    out = _fetch_new(provider, _delta_page(old=10, new=10), existing=["old"])
    assert out == {"new": b"raw-new"}
    assert provider.calls == ["new"]


# -- Coordinator restart-recovery retry (t0243 review code f0002) -----------


def test_coordinator_recovery_scan_failure_warns_and_retries(monkeypatch, caplog):
    import logging

    import mail_core.db.session as session_mod
    from mail_core.mail.domain.enums import JobType
    from mail_core.sync.coordinator import AccountCoordinatorPool

    acc = uuid.uuid4()
    calls = {"n": 0}
    executed: list = []

    class _Result:
        def all(self):
            return [acc]

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def scalars(self, _stmt):
            return _Result()

    def factory():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("db not ready")
        return _FakeSession

    monkeypatch.setattr(session_mod, "get_session_factory", factory)

    def executor(task):
        executed.append(task)
        task.status = "done"
        return True

    pool = AccountCoordinatorPool(executor=executor)
    pool._recovery_retry_delay_s = 0.05
    try:
        with caplog.at_level(logging.WARNING, logger="mail_core.sync.coordinator"):
            pool.start()
        assert "recovery scan failed" in caplog.text
        deadline = time.monotonic() + 5
        while not executed and time.monotonic() < deadline:
            time.sleep(0.02)
        assert executed and executed[0].account_id == acc
        assert executed[0].job_type == JobType.REMOTE_OPERATION_PUSH.value
    finally:
        pool.stop()
