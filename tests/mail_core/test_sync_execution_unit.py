"""Clean-slate execution schema shape and migration chain unit tests."""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import mail_core.mail.storage.models as models_mod
from mail_core.mail.storage.models import SyncCheckpoint
from mail_core.sync.execution import settle_job_executions

ROOT = Path(__file__).resolve().parents[2]


def test_worker_and_target_tables_removed_in_single_process_schema():
    assert not hasattr(models_mod, "WorkerJob")
    assert not hasattr(models_mod, "SyncTarget")
    assert not hasattr(models_mod, "SyncPlan")
    assert "account_aliases" in models_mod.Base.metadata.tables if hasattr(models_mod, "Base") else True


def test_sync_checkpoint_has_no_scan_generation():
    assert "scan_generation" not in SyncCheckpoint.__table__.c


def test_alembic_chain_single_head_and_linear():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "src/mail_core/db/alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "src/mail_core/db/alembic"))
    script = ScriptDirectory.from_config(cfg)
    from mail_core.db.baseline import CURRENT_HEAD_REVISION, UNIFIED_BASELINE_REVISION

    assert script.get_heads() == [CURRENT_HEAD_REVISION]
    current = script.get_revision(UNIFIED_BASELINE_REVISION)
    assert current is not None
    assert current.down_revision is None


def test_settle_is_noop_for_job_double_without_session():
    job = SimpleNamespace(id=uuid.uuid4(), payload={})
    session = SimpleNamespace()
    assert settle_job_executions(session, job, outcome="continued") == set()  # type: ignore[arg-type]
