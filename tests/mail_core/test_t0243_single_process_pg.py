"""t0243 PG acceptance: 30->17 migration data preservation, in-process SSE
commit/rollback semantics, deleted-endpoint 404s.

The one-step archive fetch-count and coordinator ordering behaviours are
covered by test_delta_archive_integration / test_t0243_single_process_unit.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from mail_core.db import baseline
from mail_core.db.session import get_engine, get_session_factory
from tests.mail_core.conftest import TEST_API_KEY

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)

EXPECTED_17 = {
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


def _alembic_cfg():
    cfg = baseline.alembic_config()
    cfg.set_main_option(
        "sqlalchemy.url", os.environ["MAIL_CORE_DATABASE_URL"].replace("%", "%%")
    )
    return cfg


def test_upgrade_from_30_table_snapshot_preserves_business_data():
    from alembic import command

    cfg = _alembic_cfg()
    engine = get_engine()
    acc_id, folder_id, msg_id, blob_id, op_id = (uuid.uuid4() for _ in range(5))
    group_id, att_id, thread_id, job_id = (uuid.uuid4() for _ in range(4))
    secret_ref = f"t243-secret-{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc)
    try:
        with engine.connect():
            command.downgrade(cfg, "20261204_0001")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO accounts (id, email, provider, recipient_addresses, created_at, updated_at) "
                    "VALUES (:id, :email, 'imap', '[\"alias@x.io\", \"second@x.io\"]'::jsonb, :now, :now)"
                ),
                {
                    "id": acc_id,
                    "email": f"t243-{acc_id.hex[:8]}@example.com",
                    "now": now,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO folders (id, account_id, remote_id, name, role, created_at, updated_at) "
                    "VALUES (:id, :acc, 'INBOX', 'INBOX', 'inbox', :now, :now)"
                ),
                {"id": folder_id, "acc": acc_id, "now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO folder_patrol_status (folder_id, last_status, last_probe_at, last_probe_failures, created_at, updated_at) "
                    "VALUES (:fid, '{\"messages\": 3}'::jsonb, :now, 2, :now, :now)"
                ),
                {"fid": folder_id, "now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO message_blobs (id, content_sha256, key_version, size_bytes, storage_path, ref_count, created_at) "
                    "VALUES (:id, :sha, 1, 10, 'aa/bb', 1, :now)"
                ),
                {"id": blob_id, "sha": uuid.uuid4().hex * 2, "now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO messages (id, account_id, remote_id, subject, from_address, created_at, updated_at) "
                    "VALUES (:id, :acc, 'r-1', 'keep me', 'a@b.c', :now, :now)"
                ),
                {"id": msg_id, "acc": acc_id, "now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO message_blob_links (message_id, blob_id) VALUES (:m, :b)"
                ),
                {"m": msg_id, "b": blob_id},
            )
            conn.execute(
                text(
                    "INSERT INTO message_archive_state (message_id, state, last_error, updated_at) "
                    "VALUES (:m, 'archive_pending', 'boom', :now)"
                ),
                {"m": msg_id, "now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO message_remote_image_allows (message_id, created_at) VALUES (:m, :now)"
                ),
                {"m": msg_id, "now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO message_locations (id, message_id, folder_id) VALUES (:id, :m, :f)"
                ),
                {"id": uuid.uuid4(), "m": msg_id, "f": folder_id},
            )
            conn.execute(
                text(
                    "INSERT INTO remote_operations (id, account_id, entity_key, op_type, desired_state, status, created_at, updated_at) "
                    "VALUES (:id, :acc, 'msg:r-1:read', 'mark_read', '{}'::jsonb, 'pending', :now, :now)"
                ),
                {"id": op_id, "acc": acc_id, "now": now},
            )
            # Retained categories must survive untouched (review test
            # f0007): group, body, attachment, credential secret,
            # checkpoint, sender allowlist.
            conn.execute(
                text(
                    "INSERT INTO account_groups (id, name) VALUES (:id, 't243-group')"
                ),
                {"id": group_id},
            )
            conn.execute(
                text("UPDATE accounts SET group_id = :g WHERE id = :a"),
                {"g": group_id, "a": acc_id},
            )
            conn.execute(
                text(
                    "INSERT INTO message_bodies (message_id, text_plain, text_html, parse_error, is_hot_only) "
                    "VALUES (:m, 'plain keep', '<b>html keep</b>', 'decode-warn', false)"
                ),
                {"m": msg_id},
            )
            conn.execute(
                text(
                    "INSERT INTO attachments (id, message_id, blob_id, filename, content_type, size_bytes, content_id, is_inline) "
                    "VALUES (:id, :m, :b, 'a.txt', 'text/plain', 3, 'cid-1', true)"
                ),
                {"id": att_id, "m": msg_id, "b": blob_id},
            )
            conn.execute(
                text(
                    "INSERT INTO credential_secrets (ref, key_version, nonce, ciphertext) "
                    "VALUES (:ref, 1, decode('0001', 'hex'), decode('0203', 'hex'))"
                ),
                {"ref": secret_ref},
            )
            conn.execute(
                text(
                    "INSERT INTO sync_checkpoints (account_id, folder_id, cursor, full_scan_complete, fencing_token) "
                    "VALUES (:a, :f, '{\"modseq\": 7}'::jsonb, true, 3)"
                ),
                {"a": acc_id, "f": folder_id},
            )
            conn.execute(
                text(
                    "INSERT INTO sender_remote_image_allows (id, from_address) VALUES (:id, 'vip@example.com')"
                ),
                {"id": uuid.uuid4()},
            )
            # Deleted-table rows: upgrades drop the tables, downgrade
            # must recreate their structure (data may be discarded).
            conn.execute(
                text(
                    "INSERT INTO threads (id, account_id, provider_thread_key, subject_norm) "
                    "VALUES (:id, :acc, 'thr-1', 'hello')"
                ),
                {"id": thread_id, "acc": acc_id},
            )
            conn.execute(
                text(
                    "INSERT INTO thread_messages (id, thread_id, message_id) VALUES (:id, :t, :m)"
                ),
                {"id": uuid.uuid4(), "t": thread_id, "m": msg_id},
            )
            conn.execute(
                text(
                    "INSERT INTO worker_jobs (id, job_type, account_id, dedupe_key, execution_origin, payload, status, priority) "
                    "VALUES (:id, 'sync_folder_delta', :acc, 'delta:seed', 'foreground', '{}'::jsonb, 'pending', 10)"
                ),
                {"id": job_id, "acc": acc_id},
            )
            conn.execute(
                text(
                    "INSERT INTO outbox (event_type, account_id, payload) VALUES ('sync.progress', :acc, '{\"n\": 9}'::jsonb)"
                ),
                {"acc": acc_id},
            )
        with engine.connect():
            command.upgrade(cfg, "head")

        names = set(inspect(engine).get_table_names()) - {"alembic_version"}
        assert names == EXPECTED_17
        assert baseline.verify_baseline_schema(engine) == []
        with engine.connect() as conn:
            aliases = (
                conn.execute(
                    text(
                        "SELECT alias_email FROM account_aliases WHERE account_id = :a ORDER BY alias_email"
                    ),
                    {"a": acc_id},
                )
                .scalars()
                .all()
            )
            assert aliases == ["alias@x.io", "second@x.io"]
            row = conn.execute(
                text(
                    "SELECT raw_blob_id, remote_images_allowed, archive_state, archive_error "
                    "FROM messages WHERE id = :m"
                ),
                {"m": msg_id},
            ).one()
            assert row[0] == blob_id
            assert row[1] is True
            assert row[2] == "archive_pending"
            assert row[3] == "boom"
            patrol = conn.execute(
                text("SELECT last_patrol_status FROM folders WHERE id = :f"),
                {"f": folder_id},
            ).scalar_one()
            assert patrol["status"] == {"messages": 3}
            assert patrol["last_probe_failures"] == 2
            op_status = conn.execute(
                text("SELECT status FROM remote_operations WHERE id = :o"), {"o": op_id}
            ).scalar_one()
            assert op_status == "pending"
            dup_index = conn.execute(
                text(
                    "SELECT 1 FROM pg_indexes WHERE indexname = 'ix_message_search_from_trgm'"
                )
            ).first()
            assert dup_index is None
            group_name = conn.execute(
                text(
                    "SELECT g.name FROM account_groups g JOIN accounts a ON a.group_id = g.id "
                    "WHERE a.id = :a"
                ),
                {"a": acc_id},
            ).scalar_one()
            assert group_name == "t243-group"
            body_row = conn.execute(
                text(
                    "SELECT text_plain, parse_error FROM message_bodies WHERE message_id = :m"
                ),
                {"m": msg_id},
            ).one()
            assert body_row[0] == "plain keep"
            assert body_row[1] == "decode-warn"
            att_row = conn.execute(
                text("SELECT filename, blob_id FROM attachments WHERE id = :i"),
                {"i": att_id},
            ).one()
            assert att_row[0] == "a.txt"
            assert att_row[1] == blob_id
            secret_count = conn.execute(
                text("SELECT count(*) FROM credential_secrets WHERE ref = :r"),
                {"r": secret_ref},
            ).scalar_one()
            assert secret_count == 1
            cp_row = conn.execute(
                text(
                    "SELECT full_scan_complete, fencing_token FROM sync_checkpoints "
                    "WHERE account_id = :a AND folder_id = :f"
                ),
                {"a": acc_id, "f": folder_id},
            ).one()
            assert cp_row[0] is True
            assert cp_row[1] == 3
            allow_count = conn.execute(
                text(
                    "SELECT count(*) FROM sender_remote_image_allows WHERE from_address = 'vip@example.com'"
                )
            ).scalar_one()
            assert allow_count == 1
        # Downgrade contract: the 14 removed tables and the inlined
        # columns' old homes reappear; retained business rows survive
        # the round trip (data in removed tables may be discarded).
        with engine.connect():
            command.downgrade(cfg, "20261204_0001")
        names30 = set(inspect(engine).get_table_names()) - {"alembic_version"}
        for deleted in (
            "threads",
            "thread_messages",
            "message_blob_links",
            "message_remote_image_allows",
            "message_archive_state",
            "account_sync_leases",
            "blob_quota_reservations",
            "worker_jobs",
            "sync_plans",
            "sync_targets",
            "sync_runs",
            "folder_patrol_status",
            "outbox",
            "outbox_publication_state",
        ):
            assert deleted in names30, deleted
        msg_cols30 = {c["name"] for c in inspect(engine).get_columns("messages")}
        assert "thread_id" in msg_cols30
        assert "raw_blob_id" not in msg_cols30
        assert "archive_state" not in msg_cols30
        folder_cols30 = {c["name"] for c in inspect(engine).get_columns("folders")}
        assert "last_patrol_status" not in folder_cols30
        with engine.connect() as conn:
            body_after = conn.execute(
                text("SELECT text_plain FROM message_bodies WHERE message_id = :m"),
                {"m": msg_id},
            ).scalar_one()
            assert body_after == "plain keep"
    finally:
        with engine.connect():
            command.upgrade(cfg, "head")


def test_sse_publishes_only_after_commit_and_rollback_is_silent():
    from mail_core.realtime.dispatcher import get_dispatcher
    from mail_core.realtime.events import emit_event

    async def scenario():
        dispatcher = get_dispatcher()
        q = dispatcher.subscribe()
        try:
            Session = get_session_factory()
            with Session() as session:
                emit_event(
                    session,
                    "sync.progress",
                    account_id=None,
                    payload={"probe": "rollback"},
                )
                session.flush()
                assert q.empty()
                session.rollback()
            assert q.empty()

            with Session() as session:
                emit_event(
                    session,
                    "sync.progress",
                    account_id=None,
                    payload={"probe": "commit"},
                )
                session.commit()
            item = await asyncio.wait_for(q.get(), timeout=2)
            assert item["event"] == "sync.progress"
            assert item["data"] == {"probe": "commit"}
            epoch, head = dispatcher.bus_head()
            assert item["publication_seq"] == head
            replay = dispatcher.fetch_since(after_seq=head - 1, limit=10)
            assert replay is not None and replay[0][1].payload == {"probe": "commit"}
        finally:
            dispatcher.unsubscribe(q)

    asyncio.run(scenario())


def test_deleted_endpoints_return_404():
    client = TestClient(
        __import__("mail_core.api.app", fromlist=["app"]).app,
        headers={"Authorization": f"Bearer {TEST_API_KEY}"},
    )
    checks = [
        ("POST", "/api/mail/sync/activity", {"json": {"account_ids": []}}),
        ("GET", f"/api/mail/folders/{uuid.uuid4()}/stats", {}),
        ("GET", "/api/system/health", {}),
        ("GET", "/health/metrics", {}),
        ("GET", "/api/mail/sync/plans", {}),
        ("GET", "/api/mail/attachments/by-path/some/path.blob", {}),
    ]
    for method, path, kwargs in checks:
        resp = client.request(method, path, **kwargs)
        # Strict 404 (t0243 review test f0001): the SPA catch-all now
        # answers non-GET unmatched paths with 404 while real
        # method-mismatched routes keep their 405, so no dual acceptance.
        assert resp.status_code == 404, (method, path, resp.status_code)
