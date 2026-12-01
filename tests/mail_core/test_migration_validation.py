"""Database Migration & Schema Integrity Validation Tests (adoption A17).

Verifies single unified Alembic baseline migration, clean empty database
upgrade, reversible downgrade base to upgrade head cycles, relational
constraints/indexes/FTS, zero ORM schema drift, and offline baseline stamp tool
against real PostgreSQL.

The 0030 narrow-legacy fixtures are derived from the historical 0001 baseline
(``alembic upgrade 20261107_0001``, minus ``folder_patrol_status``), so they
carry the real legacy ``accounts.sync_status`` column rather than the current
head's three health columns. The full compare_metadata check runs after the
incremental upgrade to head. The assertions cover the conversion logic --
table creation, patrol data migration, stamping, idempotency, concurrent
serialization, rollback -- not a second hand-written schema; each fixture
guards its historical shape so the tests cannot silently pass vacuously.
"""

from __future__ import annotations

import json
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
from sqlalchemy import Column, Integer, String, create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool
from sqlalchemy.exc import IntegrityError

from mail_core.db.session import get_engine, get_session_factory
from mail_core.mail.domain.enums import ArchiveState
from mail_core.mail.storage.models import (
    Account,
    AccountGroup,
    Attachment,
    Base,
    BlobQuotaReservation,
    Folder,
    FolderPatrolStatus,
    Message,
    MessageArchiveState,
    MessageBlob,
    MessageBlobLink,
    MessageBody,
    MessageLocation,
    MessageRemoteImageAllow,
    OutboxEvent,
    SenderRemoteImageAllow,
    WorkerJob,
)

ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = str(ROOT / "src/mail_core/db/alembic.ini")
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from mail_core.db import baseline
from mail_core.db.baseline import (
    CURRENT_HEAD_REVISION,
    REQUIRED_TABLES,
    UNIFIED_BASELINE_REVISION,
    SchemaValidationError,
    migrate_patrol_status_data,
    run_migration,
    stamp_unified_baseline,
    verify_baseline_schema,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _get_alembic_config() -> Config:
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", str(ROOT / "src/mail_core/db/alembic"))
    safe_url = os.environ["MAIL_CORE_DATABASE_URL"].replace("%", "%%")
    cfg.set_main_option("sqlalchemy.url", safe_url)
    return cfg


# --- AC-001: Single unified baseline migration without forks ----------------------


def test_alembic_chain_has_single_head():
    """Adoption A17: the migration tree has exactly one head (baseline plus
    incremental revisions form a linear chain, never a fork)."""

    script = ScriptDirectory.from_config(_get_alembic_config())
    assert script.get_heads() == [CURRENT_HEAD_REVISION]

    current = script.get_revision(UNIFIED_BASELINE_REVISION)
    assert current is not None
    assert current.down_revision is None

    visited = []
    while current is not None:
        visited.append(current.revision)
        down = current.down_revision
        if down is None:
            break
        assert isinstance(down, str), f"Fork at {current.revision}"
        current = script.get_revision(down)

    assert len(visited) == 1
    assert visited == [UNIFIED_BASELINE_REVISION]


# --- AC-002: Empty database upgrade & reversible downgrade cycle -------------------


def _head_tables() -> set[str]:
    import mail_core.mail.storage  # noqa: F401 - populate Base.metadata
    from mail_core.db.base import Base

    return set(Base.metadata.tables)


def test_clean_upgrade_head_creates_all_tables_and_seeds():
    """Empty database upgrade head creates all tables and initialized seeds."""
    cfg = _get_alembic_config()
    engine = get_engine()

    try:
        with engine.connect() as conn:
            command.downgrade(cfg, "base")

        table_names = set(inspect(engine).get_table_names())
        assert table_names <= {"alembic_version"}

        with engine.connect() as conn:
            command.upgrade(cfg, "head")

        table_names_after = set(inspect(engine).get_table_names())
        assert _head_tables() <= table_names_after

        # Verify publication state singleton was seeded
        with engine.connect() as conn:
            pub_state = conn.execute(
                text("SELECT id, next_seq, pruned_through_seq FROM outbox_publication_state WHERE id = 1")
            ).one()
            assert pub_state[0] == 1
            assert pub_state[1] == 1
            assert pub_state[2] == 0
    finally:
        with engine.connect() as conn:
            command.upgrade(cfg, "head")


def test_revertible_downgrade_base_and_upgrade_head_cycle():
    """Verifies reversible downgrade base and upgrade head cycle against real PostgreSQL."""
    cfg = _get_alembic_config()
    engine = get_engine()
    Session = get_session_factory()

    try:
        # 1. Downgrade to base
        with engine.connect() as conn:
            command.downgrade(cfg, "base")

        tables_at_base = set(inspect(engine).get_table_names())
        assert tables_at_base <= {"alembic_version"}

        # 2. Upgrade back to head
        with engine.connect() as conn:
            command.upgrade(cfg, "head")

        tables_at_head = set(inspect(engine).get_table_names())
        assert _head_tables() <= tables_at_head

        # 3. Insert and verify data
        with Session() as session:
            account = Account(
                email=f"cycle-{uuid.uuid4().hex[:8]}@example.com",
                provider="imap",
            )
            session.add(account)
            session.commit()
            acc_id = account.id

            folder = Folder(
                account_id=acc_id,
                remote_id="INBOX",
                name="Inbox",
                role="inbox",
            )
            session.add(folder)
            session.commit()

            msg = Message(
                account_id=acc_id,
                remote_id="msg-cycle-01",
                subject="Test cycle",
                from_address="sender@example.com",
                sort_time=datetime.now(timezone.utc),
            )
            session.add(msg)
            session.commit()

            assert session.get(Message, msg.id) is not None
    finally:
        # Guarantee database stays at head
        with engine.connect() as conn:
            command.upgrade(cfg, "head")


# --- AC-003: Relational Constraints, Indexes, CHECK constraints & FTS -------------


def test_schema_constraints_indexes_and_fts_semantics():
    """Verifies relational integrity, CHECK constraints, indexes, keyset order and FTS."""
    Session = get_session_factory()
    test_email = f"constraints-{uuid.uuid4().hex[:8]}@example.com"
    with Session() as session:
        acc = Account(email=test_email, provider="imap")
        session.add(acc)
        session.commit()
        acc_id = acc.id

    with Session() as session:
        msg = Message(
            account_id=acc_id,
            remote_id="remote-unique-1",
            subject="Searchable Subject Keyword",
            from_address="author@example.com",
            sort_time=datetime.now(timezone.utc),
        )
        session.add(msg)
        session.commit()

        # 1. Unique constraint: duplicate (account_id, remote_id) must be rejected
        dup_msg = Message(
            account_id=acc_id,
            remote_id="remote-unique-1",
            subject="Duplicate Remote ID",
            from_address="author@example.com",
            sort_time=datetime.now(timezone.utc),
        )
        session.add(dup_msg)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # 2. Case-insensitive email unique index on accounts
        dup_acc = Account(email=test_email.upper(), provider="graph")
        session.add(dup_acc)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # 3. Foreign Key: invalid account_id must be rejected
        ghost_msg = Message(
            account_id=uuid.uuid4(),
            remote_id="ghost-1",
            subject="Ghost",
            from_address="a@b.c",
            sort_time=datetime.now(timezone.utc),
        )
        session.add(ghost_msg)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # 4. MessageBlob foreign key RESTRICT: cannot delete blob referenced by links
        blob = MessageBlob(
            content_sha256=uuid.uuid4().hex * 2,
            size_bytes=512,
            storage_path="path/test",
            ref_count=1,
        )
        session.add(blob)
        session.flush()

        msg_ref = Message(
            account_id=acc_id,
            remote_id="msg-blob-ref",
            subject="Blob Ref",
            from_address="a@b.c",
            sort_time=datetime.now(timezone.utc),
        )
        session.add(msg_ref)
        session.flush()

        link = MessageBlobLink(message_id=msg_ref.id, blob_id=blob.id)
        session.add(link)
        session.flush()

        session.delete(blob)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # 5. CHECK constraint: blob ref_count >= 0
        invalid_blob = MessageBlob(
            content_sha256=uuid.uuid4().hex * 2,
            size_bytes=512,
            storage_path="path/invalid",
            ref_count=-1,
        )
        session.add(invalid_blob)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # 6. CHECK constraint: blob quota reserved_bytes > 0
        invalid_res = BlobQuotaReservation(
            worker_id="test-worker",
            reserved_bytes=0,
            expires_at=datetime.now(timezone.utc),
        )
        session.add(invalid_res)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # 7. CHECK constraint: archive state valid enum value
        invalid_state = MessageArchiveState(
            message_id=msg.id,
            state="invalid_state_xyz",
        )
        session.add(invalid_state)
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

        # 8. Keyset order and FTS trigram index availability
        from mail_core.search.index import upsert_message_search

        upsert_message_search(session, message_id=msg.id)
        session.commit()
        engine = get_engine()
        with engine.connect() as conn:
            res = conn.execute(text("SELECT count(*) FROM message_search")).scalar()
            assert res is not None and res >= 1
            hit_ids = conn.execute(
                text(
                    "SELECT message_id FROM message_search "
                    "WHERE document @@ plainto_tsquery('simple', :q)"
                ),
                {"q": "Searchable"},
            ).scalars().all()
            assert msg.id in hit_ids

            # Verify keyset indexes exist
            indexes = inspect(engine).get_indexes("messages")
            idx_names = {idx["name"] for idx in indexes}
            assert "ix_messages_sort_id" in idx_names
            assert "uq_messages_account_remote" in idx_names
            assert "ix_messages_account_internet_id" in idx_names


# --- AC-004: ORM Schema Drift & Negative Detection ---------------------------------


def test_orm_schema_drift_and_negative_detection():
    """Asserts zero drift between SQLAlchemy models and PostgreSQL database catalog."""
    engine = get_engine()

    # 1. Explicit catalog assertions for PostgreSQL-specific generated column and GIN indexes
    search_cols = {c["name"] for c in inspect(engine).get_columns("message_search")}
    assert "document" in search_cols, "Expected PostgreSQL tsvector document column in message_search"

    search_idx = {i["name"] for i in inspect(engine).get_indexes("message_search")}
    assert "ix_message_search_account" in search_idx
    assert "ix_message_search_document" in search_idx
    # t094: the historical duplicate ``ix_message_search_from_trgm`` was dropped
    # (it was equivalent to ``from_text_trgm`` and doubled trigram write cost).
    # The canonical ORM-declared index must be the sole from_text GIN index.
    assert "ix_message_search_from_text_trgm" in search_idx
    assert "ix_message_search_from_trgm" not in search_idx
    assert "ix_message_search_subject_trgm" in search_idx

    rem_idx = {i["name"] for i in inspect(engine).get_indexes("remote_operations")}
    assert "ix_remote_operations_retry" in rem_idx

    registered_pg_objects = {
        "document",
        "ix_message_search_account",
        "ix_message_search_document",
        "ix_message_search_from_text_trgm",
        "ix_message_search_subject_trgm",
        "ix_remote_operations_retry",
    }

    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn)
        diffs = compare_metadata(ctx, Base.metadata)

        real_diffs = []
        for d in diffs:
            # Check if this diff corresponds to one of our explicitly registered PG DDL objects
            obj_name = None
            if d[0] == "remove_index":
                obj_name = getattr(d[1], "name", None)
            elif d[0] == "remove_column":
                col = d[3]
                obj_name = getattr(col, "name", None)
            if obj_name in registered_pg_objects:
                continue
            real_diffs.append(d)
        assert real_diffs == [], f"Schema drift detected between Base.metadata and database: {real_diffs}"

    # Negative test: artificially introduce an unmigrated column to in-memory metadata
    fake_col = Column("unmigrated_test_column_xyz", String(64))
    Account.__table__.append_column(fake_col)
    try:
        with engine.connect() as conn:
            ctx = MigrationContext.configure(conn)
            drift_detected = compare_metadata(ctx, Base.metadata)
            assert len(drift_detected) >= 1
            assert any(
                d[0] == "add_column" and getattr(d[3], "name", None) == "unmigrated_test_column_xyz"
                for d in drift_detected
            ), f"Expected drift for unmigrated column, got {drift_detected}"
    finally:
        Account.__table__._columns.remove(fake_col)


# --- AC-005: Live Database Verification with Offline Tool --------------------------


def test_offline_migration_tool_verifies_and_stamps_live_db():
    """Verify that migrate_to_unified_baseline tool accepts the live database."""
    engine = get_engine()
    with engine.connect() as conn:
        errors = verify_baseline_schema(conn)
        assert errors == []

        stamp_unified_baseline(conn, dry_run=False)
        conn.commit()

        cur_rev = conn.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalar_one()
        assert cur_rev == CURRENT_HEAD_REVISION


def test_offline_tool_refuses_legacy_schema_without_side_effects_on_postgres():
    """A legacy/incomplete PostgreSQL schema is rejected before any write.

    Adoption A17 keeps the explicit-refusal decision: the offline tool has no
    general legacy upgrade path. Reducing a real PostgreSQL database to an
    incomplete legacy schema must be refused without leaving a
    folder_patrol_status table, rewriting sync_checkpoints.cursor, or changing
    alembic_version.
    """
    cfg = _get_alembic_config()
    engine = get_engine()
    db_url = os.environ["MAIL_CORE_DATABASE_URL"]
    legacy_cursor = json.dumps(
        {"last_status": "idle", "last_probe_failures": 7, "delta_token": "keep-me"}
    )
    folder_id = uuid.uuid4()

    with engine.connect() as conn:
        command.downgrade(cfg, "base")

    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO alembic_version (version_num) VALUES ('20261027_0029')")
            )
            conn.execute(text("CREATE TABLE folders (id UUID PRIMARY KEY)"))
            conn.execute(
                text(
                    "CREATE TABLE sync_checkpoints ("
                    "folder_id UUID PRIMARY KEY, cursor JSONB NOT NULL)"
                )
            )
            conn.execute(
                text("INSERT INTO folders (id) VALUES (:fid)"),
                {"fid": folder_id},
            )
            conn.execute(
                text(
                    "INSERT INTO sync_checkpoints (folder_id, cursor) "
                    "VALUES (:fid, CAST(:cur AS jsonb))"
                ),
                {"fid": folder_id, "cur": legacy_cursor},
            )

        with pytest.raises(SchemaValidationError, match="not supported") as excinfo:
            run_migration(db_url)
        assert "Restore the pre-upgrade sealed backup" in str(excinfo.value)

        with engine.connect() as conn:
            assert "folder_patrol_status" not in set(inspect(conn).get_table_names())
            cursor = conn.execute(
                text("SELECT cursor FROM sync_checkpoints WHERE folder_id = :fid"),
                {"fid": folder_id},
            ).scalar_one()
            assert cursor == json.loads(legacy_cursor)
            assert conn.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().all() == ["20261027_0029"]
    finally:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE IF EXISTS sync_checkpoints"))
            conn.execute(text("DROP TABLE IF EXISTS folders"))
            conn.execute(text("DELETE FROM alembic_version"))
        with engine.connect() as conn:
            command.upgrade(cfg, "head")


def test_stamp_unified_baseline_executes_real_insert_on_postgres():
    """Exercise the real stamp insert without publishing a false revision."""
    engine = get_engine()
    assert baseline.get_current_alembic_version(engine) == CURRENT_HEAD_REVISION

    # Both writes use one transaction. Closing the connection rolls them back
    # even when the stamp or an assertion fails, preserving the shared head.
    with engine.connect() as conn:
        conn.execute(text("DELETE FROM alembic_version"))
        stamp_unified_baseline(conn, dry_run=False)
        versions = conn.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalars().all()
        assert versions == [UNIFIED_BASELINE_REVISION]

    assert baseline.get_current_alembic_version(engine) == CURRENT_HEAD_REVISION


def test_patrol_status_migration_executes_on_real_postgres():
    """The patrol data migration runs against a real JSONB PostgreSQL column.

    The unit suite only asserts the emitted SQL strings; here the INSERT ...
    ON CONFLICT and cursor-minus-ARRAY statements actually execute, and the
    migrated row and cleaned cursor are read back from the database. No legacy
    schema upgrade is performed.
    """
    engine = get_engine()
    Session = get_session_factory()
    with Session() as session:
        account = Account(
            email=f"patrol-{uuid.uuid4().hex[:8]}@example.com",
            provider="imap",
        )
        session.add(account)
        session.commit()
        account_id = account.id
        folder = Folder(
            account_id=account_id,
            remote_id="INBOX",
            name="Inbox",
            role="inbox",
        )
        session.add(folder)
        session.commit()
        folder_id = folder.id

    cursor_value = {
        "last_status": {"folder_path": "/Inbox", "uidvalidity": 12345},
        "last_probe_at": 1700000000,
        "last_probe_failures": 3,
        "delta_token": "token-xyz",
    }
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO sync_checkpoints (account_id, folder_id, cursor) "
                "VALUES (:acc, :folder, CAST(:cur AS jsonb))"
            ),
            {"acc": account_id, "folder": folder_id, "cur": json.dumps(cursor_value)},
        )

    with engine.connect() as conn:
        migrate_patrol_status_data(conn, dry_run=False)
        conn.commit()

    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT last_status, last_probe_at, last_probe_failures "
                "FROM folder_patrol_status WHERE folder_id = :folder"
            ),
            {"folder": folder_id},
        ).one()
        assert row[0] == {"folder_path": "/Inbox", "uidvalidity": 12345}
        assert row[1] is not None
        assert row[2] == 3
        remaining = conn.execute(
            text("SELECT cursor FROM sync_checkpoints WHERE folder_id = :folder"),
            {"folder": folder_id},
        ).scalar_one()
        assert remaining == {"delta_token": "token-xyz"}


# --- AC-006: Narrow legacy conversion guarantees on real PostgreSQL ------------

def _pg_build_0030_shape(cfg, engine) -> tuple[uuid.UUID, uuid.UUID]:
    """Build a faithful 0030 legacy shape from the historical 0001 baseline.

    A legacy database is the 0001 baseline DDL (``accounts.sync_status``,
    none of the three health columns) minus ``folder_patrol_status``, stamped
    with the historical revision. Deriving it from ``upgrade head`` would
    forge the new schema and make every conversion test vacuous. The
    assertions here cover the conversion logic -- table creation, patrol data
    migration, stamping, idempotency, concurrent serialization and rollback
    -- not the schema text.
    """
    command.upgrade(cfg, UNIFIED_BASELINE_REVISION)
    account_id = uuid.uuid4()
    folder_id = uuid.uuid4()
    cursor_value = {
        "last_status": {"folder_path": "/Inbox", "uidvalidity": 12345},
        "last_probe_at": 1700000000,
        "last_probe_failures": 3,
        "delta_token": "token-xyz",
    }
    with engine.begin() as conn:
        # Guard: the fixture must faithfully represent the historical 0001
        # shape, never the current head (three health columns).
        account_columns = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'accounts' AND table_schema = current_schema()"
                )
            )
        }
        assert "sync_status" in account_columns
        assert not {"credential_state", "connectivity_state", "sync_activity"} & account_columns
        conn.execute(text("DROP TABLE folder_patrol_status"))
        conn.execute(text("UPDATE alembic_version SET version_num = '20261031_0030'"))
        conn.execute(
            text("INSERT INTO accounts (id, email, provider) VALUES (:acc, 'legacy@example.com', 'imap')"),
            {"acc": account_id},
        )
        conn.execute(
            text(
                "INSERT INTO folders (id, account_id, remote_id, name) "
                "VALUES (:folder, :acc, 'INBOX', 'Inbox')"
            ),
            {"folder": folder_id, "acc": account_id},
        )
        conn.execute(
            text(
                "INSERT INTO sync_checkpoints (account_id, folder_id, cursor) "
                "VALUES (:acc, :folder, CAST(:cur AS jsonb))"
            ),
            {"acc": account_id, "folder": folder_id, "cur": json.dumps(cursor_value)},
        )
    return account_id, folder_id


def _pg_restore_head(cfg, engine) -> None:
    """Reset the shared test database to the unified baseline.

    A synthetic 0030 shape is an out-of-tree state: its alembic_version is a
    historical revision the shipped tree cannot resolve and it is missing
    folder_patrol_status, so Alembic cannot downgrade it (command.downgrade
    raises "Can't locate revision identified by '20261031_0030'"). Drop the
    ORM tables -- names derived from Base.metadata, never a hand-written
    list -- clear the synthetic version, and let upgrade head rebuild the
    single baseline truth.
    """
    names = ", ".join(
        sorted(
            set(Base.metadata.tables)
            | {
                "sync_request_target_jobs",
                "sync_request_targets",
                "sync_requests",
            }
        )
    )
    with engine.begin() as conn:
        conn.execute(text(f"DROP TABLE IF EXISTS {names} CASCADE"))
        conn.execute(text("DELETE FROM alembic_version"))
    command.upgrade(cfg, "head")


def test_narrow_conversion_failure_rolls_back_on_postgres(monkeypatch):
    """A mid-conversion failure on PostgreSQL rolls back DDL, data, and revision."""
    cfg = _get_alembic_config()
    engine = get_engine()
    db_url = os.environ["MAIL_CORE_DATABASE_URL"]

    with engine.connect() as conn:
        command.downgrade(cfg, "base")

    try:
        account_id, folder_id = _pg_build_0030_shape(cfg, engine)

        real_migrate = baseline.migrate_patrol_status_data

        def _boom(bind, *, dry_run: bool = False):
            real_migrate(bind, dry_run=dry_run)
            raise RuntimeError("injected mid-conversion failure")

        monkeypatch.setattr(baseline, "migrate_patrol_status_data", _boom)
        with pytest.raises(RuntimeError, match="injected mid-conversion failure"):
            baseline.apply_narrow_legacy_conversion(db_url)

        with engine.connect() as conn:
            assert "folder_patrol_status" not in set(inspect(conn).get_table_names())
            cursor = conn.execute(
                text("SELECT cursor FROM sync_checkpoints WHERE folder_id = :folder"),
                {"folder": folder_id},
            ).scalar_one()
            assert cursor == {
                "last_status": {"folder_path": "/Inbox", "uidvalidity": 12345},
                "last_probe_at": 1700000000,
                "last_probe_failures": 3,
                "delta_token": "token-xyz",
            }
            assert conn.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().all() == ["20261031_0030"]
    finally:
        monkeypatch.undo()
        _pg_restore_head(cfg, engine)


def test_check_connection_is_read_only_on_postgres():
    """The check connection refuses writes on PostgreSQL without modifying the database."""
    engine = get_engine()
    db_url = os.environ["MAIL_CORE_DATABASE_URL"]
    before = set(inspect(engine).get_table_names())

    with baseline.read_only_connection(db_url) as conn:
        with pytest.raises(Exception, match="(?i)read.only"):
            conn.execute(text("CREATE TABLE _should_never_exist (id INTEGER PRIMARY KEY)"))

    with engine.connect() as conn:
        assert "_should_never_exist" not in set(inspect(conn).get_table_names())
        assert set(inspect(conn).get_table_names()) == before


def test_concurrent_narrow_conversion_is_serialized_on_postgres():
    """Two concurrent converters serialize: one converts, the other becomes a no-op."""
    import threading

    cfg = _get_alembic_config()
    engine = get_engine()
    db_url = os.environ["MAIL_CORE_DATABASE_URL"]

    with engine.connect() as conn:
        command.downgrade(cfg, "base")

    try:
        _account_id, folder_id = _pg_build_0030_shape(cfg, engine)

        outcomes: list = []

        def _worker() -> None:
            try:
                outcomes.append(baseline.apply_narrow_legacy_conversion(db_url))
            except Exception as exc:  # pragma: no cover - serialized path must not fail
                outcomes.append(exc)

        threads = [threading.Thread(target=_worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=120)

        assert sorted(str(outcome) for outcome in outcomes) == [
            "already-at-baseline",
            "converted",
        ]

        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().all() == [UNIFIED_BASELINE_REVISION]
            rows = conn.execute(
                text(
                    "SELECT folder_id, last_status, last_probe_failures "
                    "FROM folder_patrol_status"
                )
            ).all()
            assert len(rows) == 1
            assert rows[0][0] == folder_id
            assert rows[0][1] == {"folder_path": "/Inbox", "uidvalidity": 12345}
            assert rows[0][2] == 3
            remaining = conn.execute(
                text("SELECT cursor FROM sync_checkpoints WHERE folder_id = :folder"),
                {"folder": folder_id},
            ).scalar_one()
            assert remaining == {"delta_token": "token-xyz"}
    finally:
        _pg_restore_head(cfg, engine)


# --- p084: orphan-link cleanup executed by 20261122_0003 --------------------------------

def _alembic_config_for(url: str) -> Config:
    """Alembic Config pinned to an arbitrary database URL (temp DB safe)."""
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", str(ROOT / "src/mail_core/db/alembic"))
    # ConfigParser interprets '%'; psycopg URL encoding produces '%XX' escapes.
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def test_orphan_links_are_settled_by_20261122_0003():
    """Upgrade from 0002 with a job_id=NULL link must clear it and fail the target.

    The generic clean-upgrade test only ever migrates an empty database, so a
    regression in the data-repair SQL of 20261122_0003 would go unnoticed.
    """
    import importlib.util

    migration_path = (
        ROOT / "src/mail_core/db/alembic/versions/20261122_0003_real_job_links.py"
    )
    spec = importlib.util.spec_from_file_location("t082_migration", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    parsed = make_url(os.environ["MAIL_CORE_DATABASE_URL"])
    db_name = f"kkmail_mig_tmp_{uuid.uuid4().hex[:16]}"
    admin_url = parsed.set(database="postgres").render_as_string(hide_password=False)
    temp_url = parsed.set(database=db_name).render_as_string(hide_password=False)
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    target = create_engine(temp_url, poolclass=NullPool)
    cfg = _alembic_config_for(temp_url)
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))

        # 0002 still has nullable job_id and the execution_generation column.
        command.upgrade(cfg, "20261112_0002")
        request_id = uuid.uuid4()
        target_id = uuid.uuid4()
        with target.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO sync_requests (id, client_request_id, mode, trigger, state) "
                    "VALUES (:id, :cid, 'delta', 'manual', 'queued')"
                ),
                {"id": request_id, "cid": f"mig-orphan-{request_id.hex}"},
            )
            conn.execute(
                text(
                    "INSERT INTO sync_request_targets "
                    "(id, request_id, target_key, requested_generation, state) "
                    "VALUES (:id, :rid, :key, :gen, 'queued')"
                ),
                {"id": target_id, "rid": request_id, "key": "orphan-target", "gen": uuid.uuid4()},
            )
            conn.execute(
                text(
                    "INSERT INTO sync_request_target_jobs "
                    "(id, target_id, execution_generation, job_id, status) "
                    "VALUES (:id, :tid, :gen, NULL, 'queued')"
                ),
                {"id": uuid.uuid4(), "tid": target_id, "gen": uuid.uuid4()},
            )
        # Guard against a vacuous pass: the orphan must exist before upgrade.
        with target.connect() as conn:
            assert conn.execute(
                text("SELECT count(*) FROM sync_request_target_jobs WHERE target_id = :tid AND job_id IS NULL"),
                {"tid": target_id},
            ).scalar_one() == 1

        command.upgrade(cfg, "20261122_0003")

        with target.connect() as conn:
            assert conn.execute(
                text("SELECT count(*) FROM sync_request_target_jobs WHERE target_id = :tid"),
                {"tid": target_id},
            ).scalar_one() == 0
            state, code, safe, finished = conn.execute(
                text(
                    "SELECT state, error_code, safe_error, finished_at "
                    "FROM sync_request_targets WHERE id = :tid"
                ),
                {"tid": target_id},
            ).one()
            assert (state, code, safe) == ("failed", "sync_incomplete", migration.STALLED_MESSAGE)
            assert finished is not None
            assert conn.execute(
                text("SELECT state FROM sync_requests WHERE id = :rid"), {"rid": request_id}
            ).scalar_one() == "failed"
    finally:
        target.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        admin.dispose()


# --- t108: full-scan generation removal and discovery-key unification ---------------

def test_0012_disposes_full_scan_state_and_unifies_discovery_keys():
    """0012 drops the dead generation columns, converts historical full requests,
    strips full/scan payload keys (including a coalesced successor) and merges
    legacy ``sync-folders:`` jobs into ``sync:`` while keeping a CLAIMED survivor.

    Downgrade restores both columns with usable values and does not lose the
    request/target/checkpoint rows.
    """
    parsed = make_url(os.environ["MAIL_CORE_DATABASE_URL"])
    db_name = f"kkmail_mig_tmp_{uuid.uuid4().hex[:16]}"
    admin_url = parsed.set(database="postgres").render_as_string(hide_password=False)
    temp_url = parsed.set(database=db_name).render_as_string(hide_password=False)
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    target = create_engine(temp_url, poolclass=NullPool)
    cfg = _alembic_config_for(temp_url)
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
        command.upgrade(cfg, "20261130_0011")

        account_id = uuid.uuid4()
        folder_id = uuid.uuid4()
        request_id = uuid.uuid4()
        target_id = uuid.uuid4()
        legacy_job_id = uuid.uuid4()
        claimed_job_id = uuid.uuid4()
        with target.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO accounts (id, email, provider) VALUES (:id, :email, 'imap')"
                ),
                {"id": account_id, "email": f"t108-{account_id.hex}@example.test"},
            )
            conn.execute(
                text(
                    "INSERT INTO folders (id, account_id, remote_id, name, role) "
                    "VALUES (:id, :aid, 'INBOX', 'INBOX', 'inbox')"
                ),
                {"id": folder_id, "aid": account_id},
            )
            conn.execute(
                text(
                    "INSERT INTO sync_checkpoints "
                    "(account_id, folder_id, cursor, uidvalidity, full_scan_complete, scan_generation) "
                    "VALUES (:aid, :fid, '{\"uid_next\": 42}'::jsonb, 7, true, :gen)"
                ),
                {"aid": account_id, "fid": folder_id, "gen": uuid.uuid4()},
            )
            conn.execute(
                text(
                    "INSERT INTO sync_requests (id, client_request_id, mode, trigger, state) "
                    "VALUES (:id, :cid, 'full', 'manual', 'queued')"
                ),
                {"id": request_id, "cid": f"t108-full-{request_id.hex}"},
            )
            conn.execute(
                text(
                    "INSERT INTO sync_request_targets "
                    "(id, request_id, account_id, folder_id, target_key, requested_generation, state) "
                    "VALUES (:id, :rid, :aid, :fid, :key, :gen, 'queued')"
                ),
                {
                    "id": target_id,
                    "rid": request_id,
                    "aid": account_id,
                    "fid": folder_id,
                    "key": f"account:{account_id}:folder:all:role:all",
                    "gen": uuid.uuid4(),
                },
            )
            conn.execute(
                text(
                    "INSERT INTO worker_jobs "
                    "(id, job_type, account_id, dedupe_key, execution_origin, payload, status, priority) "
                    "VALUES (:id, 'sync_account_folders', :aid, :key, 'background', CAST(:payload AS jsonb), 'pending', 50)"
                ),
                {
                    "id": legacy_job_id,
                    "aid": account_id,
                    "key": f"sync-folders:{account_id}",
                    "payload": json.dumps(
                        {
                            "request_id": str(request_id),
                            "full": True,
                            "scan_generation": str(uuid.uuid4()),
                            "_queue_next": {
                                "payload": {
                                    "request_id": str(request_id),
                                    "full": True,
                                    "scan_generation": str(uuid.uuid4()),
                                }
                            },
                        }
                    ),
                },
            )
            conn.execute(
                text(
                    "INSERT INTO worker_jobs "
                    "(id, job_type, account_id, dedupe_key, execution_origin, payload, status, priority) "
                    "VALUES (:id, 'sync_account_folders', :aid, :key, 'foreground', '{}'::jsonb, 'claimed', 20)"
                ),
                {"id": claimed_job_id, "aid": account_id, "key": f"sync:{account_id}"},
            )
            conn.execute(
                text(
                    "INSERT INTO sync_request_target_jobs (id, target_id, job_id, status) "
                    "VALUES (:id, :tid, :jid, 'queued')"
                ),
                {"id": uuid.uuid4(), "tid": target_id, "jid": legacy_job_id},
            )

        command.upgrade(cfg, "20261201_0012")

        with target.connect() as conn:
            assert conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns "
                    "WHERE table_name = 'sync_request_targets' AND column_name = 'requested_generation'"
                )
            ).scalar_one() == 0
            assert conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns "
                    "WHERE table_name = 'sync_checkpoints' AND column_name = 'scan_generation'"
                )
            ).scalar_one() == 0
            assert conn.execute(
                text("SELECT mode FROM sync_requests WHERE id = :id"), {"id": request_id}
            ).scalar_one() == "delta"
            cursor, uidvalidity, complete = conn.execute(
                text(
                    "SELECT cursor, uidvalidity, full_scan_complete "
                    "FROM sync_checkpoints WHERE account_id = :aid AND folder_id = :fid"
                ),
                {"aid": account_id, "fid": folder_id},
            ).one()
            assert cursor == {"uid_next": 42}
            assert uidvalidity == 7
            assert complete is True
            jobs = conn.execute(
                text(
                    "SELECT id, dedupe_key, payload FROM worker_jobs "
                    "WHERE account_id = :aid AND status IN ('pending', 'claimed')"
                ),
                {"aid": account_id},
            ).all()
            assert len(jobs) == 1
            survivor_id, survivor_key, survivor_payload = jobs[0]
            assert survivor_id == claimed_job_id
            assert survivor_key == f"sync:{account_id}"
            link_job = conn.execute(
                text("SELECT job_id FROM sync_request_target_jobs WHERE target_id = :tid"),
                {"tid": target_id},
            ).scalar_one()
            assert link_job == claimed_job_id
            # The legacy row's payload is gone with the merged row; the survivor
            # payload is checked for generation keys below.
            assert "full" not in survivor_payload
            assert "scan_generation" not in survivor_payload

            payload = conn.execute(
                text("SELECT payload FROM worker_jobs WHERE id = :id"), {"id": legacy_job_id}
            ).scalar_one_or_none()
            assert payload is None

        # A payload that survives the merge is cleaned in both places.
        with target.begin() as conn:
            conn.execute(
                text(
                    "UPDATE worker_jobs SET payload = CAST(:payload AS jsonb) WHERE id = :id"
                ),
                {
                    "id": claimed_job_id,
                    "payload": json.dumps(
                        {
                            "full": True,
                            "scan_generation": str(uuid.uuid4()),
                            "_queue_next": {
                                "payload": {
                                    "full": True,
                                    "scan_generation": str(uuid.uuid4()),
                                }
                            },
                        }
                    ),
                },
            )
        command.downgrade(cfg, "20261130_0011")
        command.upgrade(cfg, "20261201_0012")
        with target.connect() as conn:
            payload = conn.execute(
                text("SELECT payload FROM worker_jobs WHERE id = :id"), {"id": claimed_job_id}
            ).scalar_one()
            assert "full" not in payload
            assert "scan_generation" not in payload
            assert "full" not in (payload.get("_queue_next") or {}).get("payload", {})
            assert "scan_generation" not in (payload.get("_queue_next") or {}).get("payload", {})

        command.downgrade(cfg, "20261130_0011")
        with target.connect() as conn:
            assert conn.execute(
                text(
                    "SELECT count(*) FROM information_schema.columns "
                    "WHERE table_name = 'sync_request_targets' AND column_name = 'requested_generation'"
                )
            ).scalar_one() == 1
            generation = conn.execute(
                text("SELECT requested_generation FROM sync_request_targets WHERE id = :id"),
                {"id": target_id},
            ).scalar_one()
            assert generation is not None
            assert conn.execute(
                text(
                    "SELECT count(*) FROM sync_checkpoints "
                    "WHERE account_id = :aid AND folder_id = :fid AND scan_generation IS NULL"
                ),
                {"aid": account_id, "fid": folder_id},
            ).scalar_one() == 1
            assert conn.execute(
                text("SELECT count(*) FROM sync_requests WHERE id = :id"), {"id": request_id}
            ).scalar_one() == 1
    finally:
        target.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        admin.dispose()
