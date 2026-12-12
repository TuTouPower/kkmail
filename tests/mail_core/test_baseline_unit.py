"""Non-PG unit tests for the clean-slate baseline planner and executor."""

from __future__ import annotations

import inspect as py_inspect
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import Column, Index, Integer, MetaData, String, Table

from mail_core import __main__ as main_module
from mail_core.db import baseline
from mail_core.db.baseline import CURRENT_HEAD_REVISION, UNIFIED_BASELINE_REVISION


def _write_revision(versions: Path, filename: str, revision: str, down: str | None) -> None:
    (versions / filename).write_text(
        f'revision = "{revision}"\ndown_revision = {down!r}\n',
        encoding="utf-8",
    )


def _config_for(tree: Path):
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(tree))
    return cfg


def test_revision_context_matches_shipped_tree():
    ctx = baseline.revision_context()
    assert ctx.known_revisions == frozenset({UNIFIED_BASELINE_REVISION, CURRENT_HEAD_REVISION})
    assert ctx.heads == (CURRENT_HEAD_REVISION,)
    assert UNIFIED_BASELINE_REVISION == "20261204_0001"
    assert CURRENT_HEAD_REVISION == "20261212_0002"


def test_revision_context_sees_extra_revision_in_temp_tree(tmp_path):
    versions = tmp_path / "versions"
    versions.mkdir()
    _write_revision(versions, "20261204_0001_clean_slate_baseline.py", UNIFIED_BASELINE_REVISION, None)
    _write_revision(versions, "20270101_0002_next.py", "20270101_0002", UNIFIED_BASELINE_REVISION)

    ctx = baseline.revision_context(_config_for(tmp_path))
    assert ctx.known_revisions == frozenset({UNIFIED_BASELINE_REVISION, "20270101_0002"})
    assert ctx.heads == ("20270101_0002",)


def test_startup_entry_delegates_to_shared_executor():
    src = py_inspect.getsource(main_module.run_migrations)
    assert "baseline.execute_migration" in src
    assert "create_engine" not in src
    assert "SELECT version_num FROM alembic_version" not in src


def _plan_for(revision: str, *, context: baseline.RevisionContext | None = None):
    ctx = context or baseline.revision_context()
    state = baseline.DatabaseState(version_rows=(revision,), table_names=frozenset())
    return baseline.plan_migration(state, context=ctx)


def test_plan_newer_than_code_for_future_dated_revision():
    plan = _plan_for("20270101_0001")
    assert plan.action is baseline.MigrationAction.NEWER_THAN_CODE
    assert "newer than current build heads" in plan.message


def test_plan_newer_than_code_requires_greater_than_all_heads():
    ctx = baseline.RevisionContext(
        known_revisions=frozenset({"20261204_0001", "20270501_0001"}),
        heads=("20261204_0001", "20270501_0001"),
    )
    plan = _plan_for("20270101_0001", context=ctx)
    assert plan.action is baseline.MigrationAction.UNKNOWN_REVISION


def test_plan_unknown_for_unrecognized_or_pre_clean_slate_revisions():
    for rev in ("20200101_0001", "20261107_0001", "f5f312751c77", "unknown_rev_9999"):
        plan = _plan_for(rev)
        assert plan.action is baseline.MigrationAction.UNKNOWN_REVISION


def test_required_tables_match_clean_slate_orm_metadata():
    head = set(baseline._baseline_metadata().tables)
    assert len(baseline.REQUIRED_TABLES) == 17
    assert baseline.REQUIRED_TABLES == head
    assert "account_aliases" in baseline.REQUIRED_TABLES
    assert {"sync_plans", "sync_targets", "worker_jobs", "outbox"} .isdisjoint(baseline.REQUIRED_TABLES)
    assert {"sync_executions", "account_sync_activity", "account_patrol_state"}.isdisjoint(head)


def test_baseline_diff_filter_ignores_only_registered_raw_sql_objects():
    metadata = MetaData()
    table = Table("message_search", metadata, Column("message_id", Integer, primary_key=True))
    document = Column("document", Integer)
    assert baseline._is_ignored_baseline_diff(("remove_column", None, "message_search", document)) is False
    assert baseline._is_ignored_baseline_diff(("remove_column", None, "message_search", Column("subject", Integer))) is False
    assert baseline._is_ignored_baseline_diff(("remove_index", Index("ix_message_search_document", table.c.message_id))) is False
    assert baseline._is_ignored_baseline_diff(("remove_index", Index("ix_unregistered", table.c.message_id))) is False
    assert baseline._is_ignored_baseline_diff(("add_table", table)) is False


def test_describe_diff_names_table_and_column():
    message = baseline._describe_diff(("add_column", None, "accounts", Column("recipient_addresses", String)))
    assert "accounts" in message and "recipient_addresses" in message
    modify = baseline._describe_diff(("modify_type", None, "accounts", "email", {}, "VARCHAR(64)", "VARCHAR(320)"))
    assert "accounts" in modify and "email" in modify


def test_verify_for_plan_dispatches_by_action(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(baseline, "verify_baseline_schema", lambda conn: calls.append("full") or ["e1"])

    def plan(action: baseline.MigrationAction) -> baseline.MigrationPlan:
        return baseline.MigrationPlan(action=action)

    assert baseline.verify_for_plan(None, plan(baseline.MigrationAction.AT_BASELINE)) == ["e1"]
    assert baseline.verify_for_plan(None, plan(baseline.MigrationAction.EMPTY_DATABASE)) == []
    assert baseline.verify_for_plan(None, plan(baseline.MigrationAction.UNKNOWN_REVISION)) == []
    assert calls == ["full"]


class _ExecutorRig:
    def __init__(self, monkeypatch, state: baseline.DatabaseState, *, context: baseline.RevisionContext | None = None):
        self.events: list[str] = []
        self.upgrades: list[str] = []
        self.upgrade_and_verify: list[str] = []
        self.stamps: list[str] = []
        events = self.events

        @contextmanager
        def fake_read_only(url):
            events.append("check_open")
            try:
                yield object()
            finally:
                events.append("check_closed")

        monkeypatch.setattr(baseline, "read_only_connection", fake_read_only)
        monkeypatch.setattr(baseline, "read_database_state", lambda conn: state)
        if context is not None:
            monkeypatch.setattr(baseline, "revision_context", lambda cfg=None: context)
        monkeypatch.setattr(baseline, "verify_for_plan", lambda conn, plan: [])
        monkeypatch.setattr("alembic.command.upgrade", lambda cfg, rev: (events.append("upgrade"), self.upgrades.append(rev)))
        monkeypatch.setattr(
            baseline,
            "upgrade_head_and_verify",
            lambda url: (events.append("upgrade_head_and_verify"), self.upgrade_and_verify.append(url)),
        )
        monkeypatch.setattr(baseline, "stamp_unified_baseline", lambda conn, **kw: self.stamps.append("stamped"))


def _state(*version_rows: str, tables: frozenset[str] = frozenset()) -> baseline.DatabaseState:
    return baseline.DatabaseState(version_rows=tuple(version_rows), table_names=tables)


def test_executor_empty_database_write_dispatch_depends_on_policy(monkeypatch):
    rig = _ExecutorRig(monkeypatch, _state())
    plan = baseline.execute_migration("postgresql://x", mode=baseline.MigrationMode.WRITE, policy=baseline.STARTUP_POLICY)
    assert plan.action is baseline.MigrationAction.EMPTY_DATABASE
    assert rig.upgrades == ["head"]
    assert rig.events == ["check_open", "check_closed", "upgrade"]

    rig = _ExecutorRig(monkeypatch, _state())
    with pytest.raises(baseline.SchemaValidationError, match="empty"):
        baseline.execute_migration("postgresql://x", mode=baseline.MigrationMode.WRITE, policy=baseline.OFFLINE_POLICY)
    assert rig.upgrades == []


def test_executor_check_modes_never_dispatch_writes(monkeypatch):
    rig = _ExecutorRig(monkeypatch, _state(CURRENT_HEAD_REVISION))
    plan = baseline.execute_migration("postgresql://x", mode=baseline.MigrationMode.CHECK_ONLY, policy=baseline.STARTUP_POLICY)
    assert plan.action is baseline.MigrationAction.AT_BASELINE
    assert rig.events == ["check_open", "check_closed"]
    assert rig.upgrades == [] and rig.upgrade_and_verify == []


def test_executor_refusal_actions_raise_plan_message(monkeypatch):
    rig = _ExecutorRig(monkeypatch, _state("unknown_rev_9999"))
    with pytest.raises(baseline.SchemaValidationError, match="(?i)unrecognized"):
        baseline.execute_migration("postgresql://x", mode=baseline.MigrationMode.WRITE, policy=baseline.STARTUP_POLICY)
    assert rig.events == ["check_open", "check_closed"]


def test_executor_write_dispatch_by_action(monkeypatch):
    rig = _ExecutorRig(monkeypatch, _state(CURRENT_HEAD_REVISION))
    baseline.execute_migration("postgresql://x", mode=baseline.MigrationMode.WRITE, policy=baseline.STARTUP_POLICY)
    assert rig.upgrades == ["head"]
    assert rig.upgrade_and_verify == []

    ctx_multi = baseline.RevisionContext(
        known_revisions=frozenset({UNIFIED_BASELINE_REVISION, "20270101_0002"}),
        heads=("20270101_0002",),
    )
    rig = _ExecutorRig(monkeypatch, _state(UNIFIED_BASELINE_REVISION), context=ctx_multi)
    baseline.execute_migration("postgresql://x", mode=baseline.MigrationMode.WRITE, policy=baseline.OFFLINE_POLICY)
    assert rig.upgrade_and_verify == ["postgresql://x"]
