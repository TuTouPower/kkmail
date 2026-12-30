"""t099 PostgreSQL integration tests: unified migration executor.

Covers the executor contract against real PostgreSQL:

- AC-001: an empty database is initialized to head through ``--migrate-only``.
- AC-002: the backend PIDs that served the read-only check are gone from
  ``pg_stat_activity`` when the first write entry is reached — observed
  from an independent connection against a dedicated database.
- AC-003: ``--check-migrations`` and the executor dry-run perform zero writes
  on a database at the current baseline.

Retired (t0242): the former 0030 legacy-shape tests (offline-tool upgrade,
legacy narrow conversion release/rollback, drifted-legacy refusal) are
deleted wholesale. They endorsed production APIs that no longer exist
(``apply_narrow_legacy_conversion`` / ``verify_upgraded_schema``) and a
fixture column (``accounts.sync_status``) absent from the clean-slate
baseline, so they failed deterministically on the pre-t0242 baseline;
the executor now refuses unknown revisions instead of converting them.
The AC-003 zero-write test is retained with its fixture insert aligned
to the current schema (assertion unchanged).
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from mail_core import __main__ as main_module
from mail_core.db import baseline

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)



@pytest.fixture
def pg_db():
    """Yield a factory creating dedicated databases; drop them at teardown.

    A dedicated database per case keeps ``pg_stat_activity`` observations
    attributable to this test alone: every backend on the database belongs
    to the fixture or the code under test.
    """
    parsed = make_url(os.environ["MAIL_CORE_DATABASE_URL"])
    admin_url = parsed.set(database="postgres").render_as_string(hide_password=False)
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    created: list[str] = []

    def _new() -> str:
        db_name = f"kkmail_t099_{uuid.uuid4().hex[:16]}"
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
        created.append(db_name)
        return parsed.set(database=db_name).render_as_string(hide_password=False)

    try:
        yield _new
    finally:
        with admin.connect() as conn:
            for db_name in created:
                conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        admin.dispose()


def _as_json_text(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return value


def _snapshot(db_url: str) -> dict:
    """Schema + version + representative business data, normalized to text."""
    engine = create_engine(db_url, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            insp = inspect(conn)
            tables = sorted(insp.get_table_names())
            columns = {
                table: sorted(
                    (col["name"], str(col["type"])) for col in insp.get_columns(table)
                )
                for table in tables
            }
            revs: list[str] = []
            if "alembic_version" in tables:
                revs = sorted(
                    row[0] for row in conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
                )
            cursors: list[tuple] = []
            if "sync_checkpoints" in tables:
                cursors = sorted(
                    (str(row[0]), _as_json_text(row[1]))
                    for row in conn.execute(text("SELECT folder_id, cursor FROM sync_checkpoints")).fetchall()
                )
            patrol: list[tuple] = []
            if "folder_patrol_status" in tables:
                try:
                    cols = {c["name"] for c in insp.get_columns("folder_patrol_status")}
                    if {"folder_id", "last_status", "last_probe_failures"} <= cols:
                        patrol = [
                            (str(row[0]), _as_json_text(row[1]), row[2])
                            for row in conn.execute(
                                text(
                                    "SELECT folder_id, last_status, last_probe_failures "
                                    "FROM folder_patrol_status ORDER BY folder_id"
                                )
                            ).fetchall()
                        ]
                    else:
                        patrol = [("<unreadable>",)]
                except Exception:
                    patrol = [("<unreadable>",)]
            accounts: list[str] = []
            if "accounts" in tables:
                accounts = sorted(
                    row[0] for row in conn.execute(text("SELECT email FROM accounts")).fetchall()
                )
            return {
                "tables": tables,
                "columns": columns,
                "revs": revs,
                "patrol": patrol,
                "cursors": cursors,
                "accounts": accounts,
            }
    finally:
        engine.dispose()


def _record_check_pids(monkeypatch) -> list[int]:
    """Spy on the executor's state read to capture the check connection PID."""
    pids: list[int] = []
    real_read_state = baseline.read_database_state

    def _spy(conn):
        pids.append(int(conn.execute(text("SELECT pg_backend_pid()")).scalar_one()))
        return real_read_state(conn)

    monkeypatch.setattr(baseline, "read_database_state", _spy)
    return pids


def _assert_pids_gone(admin_url: str, db_name: str, pids: list[int]) -> None:
    """From an independent connection, assert the check backends have exited.

    Polls briefly: backend teardown is prompt once the pool is disposed,
    but ``pg_stat_activity`` is a snapshot, not a subscription.
    """
    observer = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        deadline = time.monotonic() + 10.0
        remaining: list[int] = []
        while True:
            with observer.connect() as conn:
                remaining = [
                    int(row[0])
                    for row in conn.execute(
                        text(
                            "SELECT pid FROM pg_stat_activity "
                            "WHERE datname = :db AND pid = ANY(:pids)"
                        ),
                        {"db": db_name, "pids": pids},
                    ).fetchall()
                ]
            if not remaining or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        assert remaining == [], f"check backends still present at write entry: {remaining}"
    finally:
        observer.dispose()


def test_ac002_check_connection_released_before_empty_upgrade(pg_db, monkeypatch):
    """AC-002: entering the empty-database write upgrade, every transaction
    that took part in the read-only check has ended and its physical
    connection is closed (its backend PID no longer exists)."""
    db_url = pg_db()
    db_name = make_url(db_url).database
    admin_url = make_url(os.environ["MAIL_CORE_DATABASE_URL"]).set(
        database="postgres"
    ).render_as_string(hide_password=False)
    check_pids = _record_check_pids(monkeypatch)
    monkeypatch.setenv("MAIL_CORE_DATABASE_URL", db_url)

    orig_upgrade = command.upgrade
    observed: list[bool] = []

    def _spy_upgrade(cfg, rev):
        _assert_pids_gone(admin_url, db_name, check_pids)
        observed.append(True)
        return orig_upgrade(cfg, rev)

    monkeypatch.setattr("alembic.command.upgrade", _spy_upgrade)
    main_module.run_migrations()

    assert observed == [True]
    assert check_pids, "the check phase must have used a real backend"
    assert _snapshot(db_url)["revs"] == [baseline.CURRENT_HEAD_REVISION]


def test_ac001_migrate_only_initializes_empty_database(pg_db, monkeypatch):
    """AC-001: --migrate-only initializes an empty database to current head."""
    db_url = pg_db()
    monkeypatch.setenv("MAIL_CORE_DATABASE_URL", db_url)

    assert main_module.main(["--migrate-only"]) == 0

    state = _snapshot(db_url)
    assert state["revs"] == [baseline.CURRENT_HEAD_REVISION]
    assert set(baseline._baseline_metadata().tables) <= set(state["tables"])


def test_ac003_check_only_on_upgradeable_database_writes_nothing(pg_db, monkeypatch):
    """AC-003: on a database at the current baseline, --check-migrations
    and the executor dry-run execute the check only — schema, version and
    business data are byte-identical afterwards."""
    db_url = pg_db()
    cfg = baseline.alembic_config()
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    command.upgrade(cfg, baseline.UNIFIED_BASELINE_REVISION)
    engine = create_engine(db_url, poolclass=NullPool)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO accounts (id, email, provider, sync_enabled) "
                    "VALUES (:id, 'older@example.test', 'imap', true)"
                ),
                {"id": uuid.uuid4()},
            )
    finally:
        engine.dispose()

    before = _snapshot(db_url)
    assert before["revs"] == [baseline.UNIFIED_BASELINE_REVISION]
    monkeypatch.setenv("MAIL_CORE_DATABASE_URL", db_url)

    assert main_module.main(["--check-migrations"]) == 0
    assert _snapshot(db_url) == before

    baseline.run_migration(db_url, dry_run=True)
    assert _snapshot(db_url) == before


def test_outgoing_upgrade_and_safe_downgrade(pg_db):
    db_url = pg_db()
    cfg = baseline.alembic_config()
    cfg.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    prev = "20261212_0002"
    command.upgrade(cfg, prev)
    engine = create_engine(db_url, poolclass=NullPool)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO app_settings(key,value) VALUES ('app_timezone','Asia/Shanghai')"))
    command.upgrade(cfg, "head")
    assert not baseline.verify_baseline_schema(engine)
    command.downgrade(cfg, prev)
    assert "outgoing_messages" not in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")
    with engine.begin() as conn:
        assert conn.scalar(text("SELECT value FROM app_settings WHERE key='app_timezone'")) == 'Asia/Shanghai'
        conn.execute(text("""INSERT INTO outgoing_messages(id,revision,state,content,refused,updated_at)
            VALUES (gen_random_uuid(),1,'draft','{}','[]',now())"""))
    with pytest.raises(RuntimeError, match="preserve outgoing"):
        command.downgrade(cfg, prev)
    with engine.connect() as conn:
        assert conn.scalar(text('SELECT count(*) FROM outgoing_messages')) == 1
    engine.dispose()
