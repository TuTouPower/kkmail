"""Clean-slate execution schema shape and migration chain unit tests."""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import mail_core.mail.storage.models as models_mod
from mail_core.mail.storage.models import SyncCheckpoint, SyncTarget, WorkerJob
from mail_core.sync.execution import settle_job_executions

ROOT = Path(__file__).resolve().parents[2]


def test_worker_job_has_no_execution_generation():
    assert "execution_generation" not in WorkerJob.__table__.c


def test_sync_checkpoint_has_no_scan_generation():
    assert "scan_generation" not in SyncCheckpoint.__table__.c


def test_execution_model_folded_onto_sync_target():
    assert not hasattr(models_mod, "SyncExecution")
    assert "requested_generation" not in SyncTarget.__table__.c
    assert "parent_request_id" not in SyncTarget.__table__.c
    assert "phase" in SyncTarget.__table__.c
    job_column = SyncTarget.__table__.c.job_id
    assert job_column.nullable is True
    fk = next(iter(job_column.foreign_keys))
    assert fk.ondelete == "SET NULL"
    plan_fk = next(iter(SyncTarget.__table__.c.plan_id.foreign_keys))
    assert plan_fk.ondelete == "CASCADE"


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
