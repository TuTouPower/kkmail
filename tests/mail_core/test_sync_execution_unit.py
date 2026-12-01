"""t113 unit coverage: execution schema shape and migration chain."""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

from mail_core.mail.storage.models import SyncCheckpoint, SyncExecution, SyncTarget, WorkerJob
from mail_core.sync.execution import settle_job_executions

ROOT = Path(__file__).resolve().parents[2]


def test_worker_job_has_no_execution_generation():
    assert "execution_generation" not in WorkerJob.__table__.c


def test_sync_checkpoint_has_no_scan_generation():
    assert "scan_generation" not in SyncCheckpoint.__table__.c


def test_execution_model_links_real_jobs_and_plans():
    assert "requested_generation" not in SyncTarget.__table__.c
    assert "needs_successor" not in SyncExecution.__table__.c
    assert "parent_request_id" not in SyncTarget.__table__.c
    job_column = SyncExecution.__table__.c.job_id
    assert job_column.nullable is True
    fk = next(iter(job_column.foreign_keys))
    assert fk.ondelete == "SET NULL"
    target_fk = next(iter(SyncExecution.__table__.c.target_id.foreign_keys))
    assert target_fk.ondelete == "CASCADE"


def test_alembic_chain_single_head_and_linear():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(ROOT / "src/mail_core/db/alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "src/mail_core/db/alembic"))
    script = ScriptDirectory.from_config(cfg)
    from mail_core.db.baseline import CURRENT_HEAD_REVISION

    assert script.get_heads() == [CURRENT_HEAD_REVISION]
    current = script.get_revision("20261107_0001")
    assert current is not None
    assert current.down_revision is None


def test_settle_is_noop_for_job_double_without_session():
    job = SimpleNamespace(id=uuid.uuid4(), payload={})
    session = SimpleNamespace()  # no scalars: settlement must not explode
    assert settle_job_executions(session, job, outcome="continued") == set()  # type: ignore[arg-type]
