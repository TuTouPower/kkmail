"""Committed data must not be visible to a later test, in any test order."""

from datetime import datetime, timezone
import os

import pytest
from sqlalchemy import func, select, text

from mail_core.sync.coordinator import CoordinatorTask
from mail_core.db.session import get_session_factory
from mail_core.mail.storage.models import Account, AppSetting, AuthCredential, Message

pytestmark = pytest.mark.skipif(not os.environ.get("MAIL_CORE_DATABASE_URL"), reason="PG required")


@pytest.mark.parametrize("iteration", [0, 1])
def test_committed_data_starts_empty(iteration):
    with get_session_factory()() as session:
        for model in (Account, AppSetting, AuthCredential, Message):
            assert session.scalar(select(func.count()).select_from(model)) == 0, model.__name__
        account = Account(email=f"isolation-{iteration}@example.test", provider="memory")
        session.add(account)
        session.flush()
        from mail_core.realtime.events import emit_event
        from mail_core.sync.jobs import enqueue_job

        session.add_all([
            Message(account_id=account.id, remote_id="1", subject="隔离", sort_time=datetime(2026, 1, 1, tzinfo=timezone.utc)),
            AppSetting(key="isolation", value=str(iteration)),
            AuthCredential(id="default"),
        ])
        emit_event(session, "sync.progress", account_id=account.id, payload={})
        enqueue_job(session, job_type="sync_account_folders", account_id=account.id, payload={}, execution_origin="foreground")
        session.commit()
        # Keep A checked out while B observes the commit. Backend PIDs prove
        # the pool cannot quietly return the same physical connection.
        from mail_core.db.session import get_engine
        first_pid = session.connection().scalar(text("SELECT pg_backend_pid()"))
        with get_engine().connect() as connection:
            assert connection.scalar(text("SELECT pg_backend_pid()")) != first_pid
            assert connection.scalar(select(func.count()).select_from(Account)) == 1


@pytest.mark.parametrize("seed", [17, 41])
def test_factory_same_time_pagination_and_duplicate_message_ids(seed):
    from mail_core.blobs.store import BlobStore
    from mail_core.mail.application.queries import list_messages_keyset
    from mail_core.mail.storage.models import FolderStats
    from tests.mail_core.mailbox_factory import build_mailbox, fixture_id, mime_message

    assert mime_message(seed, 0, 0) == mime_message(seed, 0, 0)
    with get_session_factory()() as session:
        data = build_mailbox(session, os.environ["MAIL_CORE_BLOB_ROOT"], seed=seed)
        session.commit()
        assert data["accounts"][0] == fixture_id(seed, "account:0")
        for account, inbox, empty in zip(data["accounts"], data["inboxes"], data["empty_folders"]):
            seen = []
            cursor = None
            while True:
                page = list_messages_keyset(session, folder_ids=[inbox], limit=2, cursor=cursor)
                assert all(message.account_id == account for message in page.items)
                seen.extend(message.id for message in page.items)
                if page.next_cursor is None:
                    break
                cursor = page.next_cursor
            expected = session.scalars(select(Message.id).where(Message.account_id == account)).all()
            assert len(seen) == len(set(seen)) == 5
            assert set(seen) == set(expected)
            assert session.get(FolderStats, inbox).total_count == 5
            assert session.get(FolderStats, empty).total_count == 0
        duplicate_id = f"<fixture-{seed}-0@example.test>"
        assert session.scalar(select(func.count()).select_from(Message).where(Message.internet_message_id == duplicate_id)) == 2
    store = BlobStore(os.environ["MAIL_CORE_BLOB_ROOT"])
    for digest, expected in data["attachments"]:
        assert store.get(digest) == expected


@pytest.mark.parametrize("fail", [False, True])
def test_cleanup_restores_threads_providers_credentials_and_commits(tmp_path, fail, request):
    from contextlib import nullcontext
    from mail_core.realtime.dispatcher import OutboxDispatcher
    from mail_core.sync.coordinator import get_coordinator_pool
    from mail_core.security.credentials import DictCredentialStore, get_credential_store, set_credential_store
    from mail_core.db.session import get_engine
    from mail_core.worker import main as worker
    import threading
    import mail_core.sync.engine as sync_engine
    from tests.mail_core.runtime_isolation import isolated_runtime

    original_provider = sync_engine.build_provider
    test_patch = pytest.MonkeyPatch()
    expected = pytest.raises(AssertionError, match="intentional assertion") if fail else nullcontext()
    with expected:
        with isolated_runtime(test_patch, tmp_path / "nested", request.session):
            sync_engine.build_provider = lambda *_args, **_kwargs: None
            set_credential_store(DictCredentialStore({"leaked": "test-only"}))
            with get_session_factory()() as session:
                session.add(Account(email="nested@example.test", provider="memory"))
                session.commit()
            listener = None
            raw_connection = get_engine().connect()
            raw_pid = raw_connection.scalar(text("SELECT pg_backend_pid()"))
            ticked = threading.Event()
            original_tick = worker._tick

            def observed_tick(*args, **kwargs):
                result = original_tick(*args, **kwargs)
                ticked.set()
                return result

            worker_thread = threading.Thread(target=lambda: worker.run(poll_interval_s=0.05), daemon=True)
            worker_thread.start()
            for _ in range(100):
                if get_coordinator_pool().is_running():
                    break
                threading.Event().wait(0.05)
            assert get_coordinator_pool().is_running()
            if fail:
                raise AssertionError("intentional assertion")
    assert not get_coordinator_pool().is_running()
    assert not worker_thread.is_alive()
    assert raw_connection.closed
    assert sync_engine.build_provider is original_provider
    assert not isinstance(get_credential_store(), DictCredentialStore)
    with get_session_factory()() as session:
        assert session.scalar(select(func.count()).select_from(Account)) == 0
        assert session.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE pid=:pid"), {"pid": raw_pid}) == 0


def test_api_lifespan_stops_coordinator_pool():
    from fastapi.testclient import TestClient

    from mail_core.api.app import app
    from mail_core.sync.coordinator import get_coordinator_pool

    with TestClient(app) as client:
        assert get_coordinator_pool().is_running()
        assert client.get("/health").status_code == 200
    assert not get_coordinator_pool().is_running()


def test_notify_is_committed_and_received():
    # t0243: in-process bus replaces LISTEN/NOTIFY — staged events publish
    # only after commit, never on rollback.
    import asyncio

    from mail_core.realtime.dispatcher import get_dispatcher
    from mail_core.realtime.events import emit_event

    async def scenario():
        dispatcher = get_dispatcher()
        q = dispatcher.subscribe()
        try:
            with get_session_factory()() as writer:
                emit_event(writer, "sync.progress", account_id=None, payload={"notification_probe": True})
                writer.flush()
                assert q.empty()
                writer.commit()
            item = await asyncio.wait_for(q.get(), timeout=2)
            assert item["event"] == "sync.progress"

            with get_session_factory()() as writer:
                emit_event(writer, "sync.progress", account_id=None, payload={"notification_probe": "rollback"})
                writer.rollback()
            assert q.empty()
        finally:
            dispatcher.unsubscribe(q)

    asyncio.run(scenario())
