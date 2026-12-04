"""PostgreSQL schema tests for the clean-slate baseline migration tool."""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import Column, MetaData, String, Table, create_engine, inspect, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from mail_core.db.baseline import (
    CURRENT_HEAD_REVISION,
    REQUIRED_TABLES,
    UNIFIED_BASELINE_REVISION,
    MigrationAction,
    SchemaValidationError,
    plan_migration,
    read_database_state,
    revision_context,
    run_migration,
    stamp_unified_baseline,
    verify_baseline_schema,
)
from migrate_to_unified_baseline import main

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)

EXPECTED_CORE_TABLES: frozenset[str] = frozenset({
    "account_groups",
    "credential_secrets",
    "app_settings",
    "auth_credentials",
    "accounts",
    "account_sync_leases",
    "folders",
    "threads",
    "messages",
    "message_locations",
    "message_bodies",
    "message_blobs",
    "message_blob_links",
    "attachments",
    "thread_messages",
    "sync_checkpoints",
    "sync_runs",
    "remote_operations",
    "folder_stats",
    "folder_patrol_status",
    "outbox_publication_state",
    "outbox",
    "message_archive_state",
    "worker_jobs",
    "message_search",
    "blob_quota_reservations",
    "sync_plans",
    "sync_targets",
    "message_remote_image_allows",
    "sender_remote_image_allows",
})


@pytest.fixture
def pg_engine():
    base = make_url(os.environ["MAIL_CORE_DATABASE_URL"])
    admin = create_engine(base.render_as_string(hide_password=False))
    schema = "test_baseline_" + uuid.uuid4().hex
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    url = base.update_query_dict({"options": f"-csearch_path={schema}"}).render_as_string(hide_password=False)
    engine = create_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def _schema_url(engine) -> str:
    return engine.url.render_as_string(hide_password=False)


def _create_full_schema(engine) -> None:
    import mail_core.mail.storage  # noqa: F401
    from mail_core.db.base import Base

    Base.metadata.create_all(engine)


def test_required_tables_matches_expected_core_30_tables():
    assert len(EXPECTED_CORE_TABLES) == 30
    assert REQUIRED_TABLES == EXPECTED_CORE_TABLES


def test_verify_baseline_schema_succeeds_on_full_schema(pg_engine):
    _create_full_schema(pg_engine)
    with pg_engine.connect() as conn:
        assert verify_baseline_schema(conn) == []


def test_verify_baseline_schema_fails_on_empty_db(pg_engine):
    with pg_engine.connect() as conn:
        errors = verify_baseline_schema(conn)
    assert len(errors) >= 30
    joined = "\n".join(errors)
    assert "accounts" in joined and "messages" in joined


def test_verify_baseline_schema_detects_missing_columns(pg_engine):
    metadata = MetaData()
    for table_name in REQUIRED_TABLES:
        Table(table_name, metadata, Column("id", String(64), primary_key=True))
    metadata.create_all(pg_engine)
    with pg_engine.connect() as conn:
        errors = verify_baseline_schema(conn)
    assert len(errors) > 0
    joined = "\n".join(errors)
    assert "accounts" in joined and "messages" in joined and "remote_id" in joined


def test_run_migration_rejects_empty_database(pg_engine):
    db_url = _schema_url(pg_engine)
    with pytest.raises(SchemaValidationError, match="empty"):
        run_migration(db_url)


def test_stamp_unified_baseline_creates_table_and_sets_revision(pg_engine):
    stamp_unified_baseline(pg_engine, dry_run=False)
    with pg_engine.connect() as conn:
        versions = conn.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        assert versions == [UNIFIED_BASELINE_REVISION]


def test_no_version_full_schema_refused_by_both_entries(pg_engine, monkeypatch):
    db_url = _schema_url(pg_engine)
    _create_full_schema(pg_engine)
    with pytest.raises(SchemaValidationError, match="without alembic_version"):
        run_migration(db_url, dry_run=False)

    from mail_core import __main__ as main_module

    monkeypatch.setenv("MAIL_CORE_DATABASE_URL", db_url)
    with pytest.raises(RuntimeError, match="without alembic_version"):
        main_module.run_migrations()


def test_main_cli_returns_expected_exit_codes(pg_engine):
    db_url = _schema_url(pg_engine)
    with patch.dict("os.environ", {}, clear=True):
        assert main([]) == 2
    assert main(["--database-url", db_url]) == 1
    _create_full_schema(pg_engine)
    assert main(["--database-url", db_url]) == 1
    with pg_engine.begin() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
        conn.execute(text("INSERT INTO alembic_version VALUES (:rev)"), {"rev": CURRENT_HEAD_REVISION})
    assert main(["--database-url", db_url]) == 0


@pytest.mark.parametrize(
    "state, expected_action",
    [
        ("empty", MigrationAction.EMPTY_DATABASE),
        ("no_version_full", MigrationAction.NO_VERSION_WITH_BUSINESS_TABLES),
        ("at_head", MigrationAction.AT_BASELINE),
        ("unknown", MigrationAction.UNKNOWN_REVISION),
        ("multiple", MigrationAction.MULTIPLE_VERSIONS),
    ],
)
def test_plan_migration_two_entries_agree_on_classification(pg_engine, state, expected_action):
    if state == "no_version_full":
        _create_full_schema(pg_engine)
    elif state == "multiple":
        with pg_engine.begin() as conn:
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            conn.execute(text("INSERT INTO alembic_version VALUES ('20261204_0001'), ('20270101_0002')"))
    elif state in ("at_head", "unknown"):
        rev = CURRENT_HEAD_REVISION if state == "at_head" else "unknown_rev_9999"
        with pg_engine.begin() as conn:
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"))
            conn.execute(text("INSERT INTO alembic_version VALUES (:rev)"), {"rev": rev})

    ctx = revision_context()
    with pg_engine.connect() as conn:
        db_state = read_database_state(conn)
    assert plan_migration(db_state, context=ctx).action == expected_action
