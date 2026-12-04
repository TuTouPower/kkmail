"""Clean-slate Database Migration & Schema Integrity Validation Tests."""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Column, String, inspect, text
from sqlalchemy.exc import IntegrityError

from mail_core.db import baseline
from mail_core.db.baseline import (
    CURRENT_HEAD_REVISION,
    UNIFIED_BASELINE_REVISION,
    SchemaValidationError,
    run_migration,
    stamp_unified_baseline,
    verify_baseline_schema,
)
from mail_core.db.session import get_engine, get_session_factory
from mail_core.mail.storage.models import (
    Account,
    Base,
    BlobQuotaReservation,
    Folder,
    Message,
    MessageArchiveState,
    MessageBlob,
    MessageBlobLink,
)

ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = str(ROOT / "src/mail_core/db/alembic.ini")
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _get_alembic_config() -> Config:
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", str(ROOT / "src/mail_core/db/alembic"))
    cfg.set_main_option("sqlalchemy.url", os.environ["MAIL_CORE_DATABASE_URL"].replace("%", "%%"))
    return cfg


def test_alembic_chain_has_single_head():
    script = ScriptDirectory.from_config(_get_alembic_config())
    assert script.get_heads() == [CURRENT_HEAD_REVISION]
    current = script.get_revision(UNIFIED_BASELINE_REVISION)
    assert current is not None and current.down_revision is None


def _head_tables() -> set[str]:
    import mail_core.mail.storage  # noqa: F401
    from mail_core.db.base import Base as OrmBase

    return set(OrmBase.metadata.tables)


def test_clean_upgrade_head_creates_all_tables_and_seeds():
    cfg = _get_alembic_config()
    engine = get_engine()
    try:
        with engine.connect():
            command.downgrade(cfg, "base")
        assert set(inspect(engine).get_table_names()) <= {"alembic_version"}

        with engine.connect():
            command.upgrade(cfg, "head")
        assert _head_tables() <= set(inspect(engine).get_table_names())

        with engine.connect() as conn:
            pub_state = conn.execute(text("SELECT id, next_seq, pruned_through_seq FROM outbox_publication_state WHERE id = 1")).one()
            assert (pub_state[0], pub_state[1], pub_state[2]) == (1, 1, 0)
    finally:
        with engine.connect():
            command.upgrade(cfg, "head")


def test_revertible_downgrade_base_and_upgrade_head_cycle():
    cfg = _get_alembic_config()
    engine = get_engine()
    Session = get_session_factory()
    try:
        with engine.connect():
            command.downgrade(cfg, "base")
        assert set(inspect(engine).get_table_names()) <= {"alembic_version"}

        with engine.connect():
            command.upgrade(cfg, "head")
        assert _head_tables() <= set(inspect(engine).get_table_names())

        with Session() as session:
            account = Account(email=f"cycle-{uuid.uuid4().hex[:8]}@example.com", provider="imap")
            session.add(account)
            session.commit()
            folder = Folder(account_id=account.id, remote_id="INBOX", name="Inbox", role="inbox")
            session.add(folder)
            session.commit()
            msg = Message(account_id=account.id, remote_id="msg-cycle-01", subject="Test cycle", from_address="sender@example.com", sort_time=datetime.now(timezone.utc))
            session.add(msg)
            session.commit()
            assert session.get(Message, msg.id) is not None
    finally:
        with engine.connect():
            command.upgrade(cfg, "head")


def test_schema_constraints_indexes_and_fts_semantics():
    Session = get_session_factory()
    test_email = f"constraints-{uuid.uuid4().hex[:8]}@example.com"
    with Session() as session:
        acc = Account(email=test_email, provider="imap")
        session.add(acc)
        session.commit()
        acc_id = acc.id

    with Session() as session:
        msg = Message(account_id=acc_id, remote_id="remote-unique-1", subject="Searchable Subject Keyword", from_address="author@example.com", sort_time=datetime.now(timezone.utc))
        session.add(msg)
        session.commit()

        session.add(Message(account_id=acc_id, remote_id="remote-unique-1", subject="Dup", from_address="author@example.com", sort_time=datetime.now(timezone.utc)))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        session.add(Account(email=test_email.upper(), provider="graph"))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        session.add(Message(account_id=uuid.uuid4(), remote_id="ghost-1", subject="Ghost", from_address="a@b.c", sort_time=datetime.now(timezone.utc)))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        blob = MessageBlob(content_sha256=uuid.uuid4().hex * 2, size_bytes=512, storage_path="path/test", ref_count=1)
        session.add(blob)
        session.flush()
        msg_ref = Message(account_id=acc_id, remote_id="msg-blob-ref", subject="Blob Ref", from_address="a@b.c", sort_time=datetime.now(timezone.utc))
        session.add(msg_ref)
        session.flush()
        session.add(MessageBlobLink(message_id=msg_ref.id, blob_id=blob.id))
        session.flush()
        session.delete(blob)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        session.add(MessageBlob(content_sha256=uuid.uuid4().hex * 2, size_bytes=512, storage_path="path/invalid", ref_count=-1))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        session.add(BlobQuotaReservation(worker_id="test-worker", reserved_bytes=0, expires_at=datetime.now(timezone.utc)))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        session.add(MessageArchiveState(message_id=msg.id, state="invalid_state_xyz"))
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        from mail_core.search.index import upsert_message_search

        upsert_message_search(session, message_id=msg.id)
        session.commit()
        engine = get_engine()
        with engine.connect() as conn:
            hit_ids = conn.execute(text("SELECT message_id FROM message_search WHERE document @@ plainto_tsquery('simple', :q)"), {"q": "Searchable"}).scalars().all()
            assert msg.id in hit_ids
            idx_names = {idx["name"] for idx in inspect(engine).get_indexes("messages")}
            assert {"ix_messages_sort_id", "uq_messages_account_remote", "ix_messages_account_internet_id"} <= idx_names


def test_orm_schema_drift_and_negative_detection():
    engine = get_engine()
    assert verify_baseline_schema(engine) == []

    fake_col = Column("unmigrated_test_column_xyz", String(64))
    Account.__table__.append_column(fake_col)
    try:
        with engine.connect() as conn:
            ctx = MigrationContext.configure(conn)
            drift_detected = compare_metadata(ctx, Base.metadata)
            assert any(d[0] == "add_column" and getattr(d[3], "name", None) == "unmigrated_test_column_xyz" for d in drift_detected)
    finally:
        Account.__table__._columns.remove(fake_col)


def test_offline_migration_tool_verifies_and_stamps_live_db():
    engine = get_engine()
    with engine.connect() as conn:
        assert verify_baseline_schema(conn) == []
        stamp_unified_baseline(conn, dry_run=False)
        conn.commit()
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == CURRENT_HEAD_REVISION


def test_offline_tool_refuses_unknown_revision_without_side_effects_on_postgres():
    cfg = _get_alembic_config()
    engine = get_engine()
    db_url = os.environ["MAIL_CORE_DATABASE_URL"]
    with engine.connect():
        command.downgrade(cfg, "base")
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO alembic_version (version_num) VALUES ('20261027_0029')"))
        with pytest.raises(SchemaValidationError, match="(?i)unrecognized"):
            run_migration(db_url)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all() == ["20261027_0029"]
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM alembic_version"))
        with engine.connect():
            command.upgrade(cfg, "head")


def test_check_connection_is_read_only_on_postgres():
    engine = get_engine()
    db_url = os.environ["MAIL_CORE_DATABASE_URL"]
    before = set(inspect(engine).get_table_names())
    with baseline.read_only_connection(db_url) as conn:
        with pytest.raises(Exception, match="(?i)read.only"):
            conn.execute(text("CREATE TABLE _should_never_exist (id INTEGER PRIMARY KEY)"))
    with engine.connect() as conn:
        assert "_should_never_exist" not in set(inspect(conn).get_table_names())
        assert set(inspect(conn).get_table_names()) == before
