"""t094 pure-contract tests: delta settlement classification (retention/ANALYZE
contracts retired in t0243 with sync/retention.py).

No database dependency; runs in the fast unit gate.
"""

from __future__ import annotations

import inspect
from pathlib import Path

from mail_core.sync.checkpoints import is_delta_settled_result
from mail_core.worker.main import schedule_periodic_inbox_sync


def test_delta_settlement_classification():
    assert is_delta_settled_result({"status": "ok", "exhausted": True}) is True
    assert is_delta_settled_result({"status": "ok", "exhausted": False}) is False
    assert is_delta_settled_result({"status": "skipped", "reason": "baseline_required"}) is True
    assert is_delta_settled_result({"status": "sync_disabled"}) is True
    assert is_delta_settled_result({"status": "rate_limited", "retry_after": 5}) is False
    assert is_delta_settled_result({"status": "capacity_unavailable", "followup_scheduled": True}) is False
    assert is_delta_settled_result({"status": "fencing_mismatch", "followup_scheduled": True}) is False
    assert is_delta_settled_result({"status": "cursor_invalid", "await_initialization": True}) is False
    assert is_delta_settled_result({"status": "provider_error"}) is False
    assert is_delta_settled_result({"status": "ok", "exhausted": True, "followup_scheduled": True}) is False
    assert is_delta_settled_result(None) is False


def test_scheduler_source_has_no_worker_jobs_terminal_lookup():
    """The periodic scheduler must not look up terminal job rows; the checkpoint is authoritative."""
    src = inspect.getsource(schedule_periodic_inbox_sync)
    assert "latest_job_finished" not in src
    assert "WorkerJob" not in src
    assert "last_delta_settled_at" in src


def test_migration_backfills_watermark_from_updated_at():
    """Clean-slate baseline defines authoritative delta settlement watermarks on sync_checkpoints."""
    repo_root = Path(__file__).resolve().parents[2]
    migration = repo_root / "src/mail_core/db/alembic/versions/20261204_0001_clean_slate_baseline.py"
    text = migration.read_text(encoding="utf-8")
    assert "last_delta_settled_at" in text
    assert "last_delta_data_settled_at" in text
