"""Requires MAIL_CORE_DATABASE_URL pointing at Postgres (CI / local compose)."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import inspect, select, text

from mail_core.sync.coordinator import CoordinatorTask
from mail_core.db.session import get_engine, get_session_factory
from mail_core.mail.storage import Account

REQUIRED = [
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
]


pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def test_all_tables_exist():
    engine = get_engine()
    names = set(inspect(engine).get_table_names())
    missing = [t for t in REQUIRED if t not in names]
    assert missing == [], missing


def test_message_received_time_column_is_nullable():
    columns = {column["name"]: column for column in inspect(get_engine()).get_columns("messages")}

    assert columns["sort_time"]["nullable"] is True


def test_insert_account_alias_and_inlined_message_archive_state():
    from mail_core.mail.application.sync_plans import SyncPlanTracker
    from mail_core.mail.storage import AccountAlias, Message

    Session = get_session_factory()
    with Session() as session:
        acc = Account(email=f"t-{uuid.uuid4().hex[:8]}@example.com", provider="imap")
        session.add(acc)
        session.flush()
        session.add(AccountAlias(account_id=acc.id, alias_email="alias@example.com", source="legacy"))
        msg = Message(
            account_id=acc.id,
            remote_id="r1",
            subject="hi",
            from_address="a@b.c",
            sort_time=datetime.now(timezone.utc),
            archive_state="metadata_synced",
            remote_images_allowed=True,
        )
        session.add(msg)
        session.commit()
        aliases = session.scalars(select(AccountAlias).where(AccountAlias.account_id == acc.id)).all()
        assert len(aliases) == 1
        assert aliases[0].alias_email == "alias@example.com"
        reloaded = session.get(Message, msg.id)
        assert reloaded.archive_state == "metadata_synced"
        assert reloaded.remote_images_allowed is True
        assert reloaded.raw_blob_id is None

    # Invalid execution origin is rejected at enqueue time (coordinator contract).
    from mail_core.sync.jobs import enqueue_job

    with Session() as session:
        with pytest.raises(ValueError):
            enqueue_job(session, job_type="sync_account_folders", execution_origin="invalid", payload={})
