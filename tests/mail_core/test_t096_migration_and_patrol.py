"""t096 PostgreSQL integration tests: startup migration lock release, patrol zero-write short-circuit, isolated liveness."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from mail_core import __main__ as main_module
from mail_core.mail.domain.enums import FolderRemoteState
from mail_core.mail.storage.models import Account, Folder, FolderPatrolStatus
from mail_core.providers.base import FolderStatus
from mail_core.sync.patrol import (
    PATROL_COOLDOWN_S,
    PatrolConfig,
    _is_account_in_cooldown,
    reset_patrol_cooldowns,
    schedule_folder_status_patrol,
)

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


@pytest.fixture(autouse=True)
def _clean_patrol_cooldowns():
    reset_patrol_cooldowns()
    yield
    reset_patrol_cooldowns()


def test_ac001_run_migrations_closes_check_connection_before_upgrade(monkeypatch):
    parsed = make_url(os.environ["MAIL_CORE_DATABASE_URL"])
    db_name = f"kkmail_t096_lock_{uuid.uuid4().hex[:16]}"
    admin_url = parsed.set(database="postgres").render_as_string(hide_password=False)
    temp_url = parsed.set(database=db_name).render_as_string(hide_password=False)
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))

        monkeypatch.setenv("MAIL_CORE_DATABASE_URL", temp_url)
        idle_during_upgrade: list[int] = []
        orig_upgrade = command.upgrade

        def _spy_upgrade(cfg, rev):
            with admin.connect() as probe:
                count = probe.execute(
                    text("SELECT count(*) FROM pg_stat_activity WHERE datname = :db AND state = 'idle in transaction'"),
                    {"db": db_name},
                ).scalar_one()
                idle_during_upgrade.append(int(count))
            return orig_upgrade(cfg, rev)

        monkeypatch.setattr("alembic.command.upgrade", _spy_upgrade)
        main_module.run_migrations()
        assert idle_during_upgrade == [0]
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        admin.dispose()


def test_ac003_patrol_short_circuit_zero_patrol_writes_and_clears_cooldown_on_recovery():
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc = Account(
            id=uuid.uuid4(),
            email=f"t096patrol-{uuid.uuid4().hex[:6]}@example.com",
            provider="stub",
            credential_ref=f"ref-{uuid.uuid4().hex[:6]}",
            sync_enabled=True,
        )
        session.add(acc)
        session.flush()
        folder_ids: list[uuid.UUID] = []
        for role in ("sent", "trash", "archive"):
            folder = Folder(
                id=uuid.uuid4(),
                account_id=acc.id,
                remote_id=f"remote-{role}-{uuid.uuid4().hex[:6]}",
                name=role,
                role=role,
                remote_state=FolderRemoteState.ACTIVE.value,
            )
            session.add(folder)
            folder_ids.append(folder.id)
        session.commit()
        acc_id = acc.id

    class _Provider:
        def __init__(self, fail: bool):
            self.fail = fail
            self.probed: list[str] = []

        def probe_folder_status(self, remote_id: str):
            self.probed.append(remote_id)
            if self.fail:
                raise ConnectionError("network unreachable")
            return FolderStatus(messages=1, uidnext=2, unseen=0, highestmodseq=1)

    now = datetime.now(timezone.utc)
    failing = _Provider(fail=True)
    with Session() as session:
        res = schedule_folder_status_patrol(
            session,
            config=PatrolConfig(enabled=True, interval_s=0.0, max_probes=200, max_unprobed_s=0.0),
            provider_factory=lambda _a: failing,
            now=now,
        )
        session.commit()
        assert len(failing.probed) == 1
        assert res.failed == 1

    with Session() as session:
        fps_rows = list(session.scalars(select(FolderPatrolStatus).where(FolderPatrolStatus.folder_id.in_(folder_ids))).all())
        assert len(fps_rows) == 1
        acc_obj = session.get(Account, acc_id)
        assert "patrol_cooldown_until" not in (acc_obj.config or {})
        assert _is_account_in_cooldown(acc_id, now) is True

    healthy = _Provider(fail=False)
    recovery_now = now + timedelta(seconds=PATROL_COOLDOWN_S + 5)
    with Session() as session:
        res2 = schedule_folder_status_patrol(
            session,
            config=PatrolConfig(enabled=True, interval_s=0.0, max_probes=200, max_unprobed_s=0.0),
            provider_factory=lambda _a: healthy,
            now=recovery_now,
        )
        session.commit()
        assert res2.probed == 3
        assert res2.failed == 0
        acc_obj = session.get(Account, acc_id)
        assert "patrol_cooldown_until" not in (acc_obj.config or {})
        assert _is_account_in_cooldown(acc_id, recovery_now) is False


def test_ac005_isolated_runtime_does_not_touch_shared_tmp_liveness(tmp_path):
    from mail_core.liveness import DEFAULT_STAMP_PATH, stamp_path

    env_val = os.environ.get("MAIL_CORE_LIVENESS_STAMP")
    assert env_val is not None
    assert env_val != DEFAULT_STAMP_PATH
    assert str(stamp_path()) == env_val
