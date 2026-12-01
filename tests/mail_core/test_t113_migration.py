"""t113 migration: old request/target/link rows become plan/target/execution rows."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _alembic_config(url: str):
    from alembic.config import Config

    cfg = Config(str(__import__("pathlib").Path("src/mail_core/db/alembic.ini")))
    cfg.set_main_option("script_location", str(__import__("pathlib").Path("src/mail_core/db/alembic")))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def test_old_sync_rows_fold_into_plans_and_downgrade_restores_tables():
    from alembic import command

    parsed = make_url(os.environ["MAIL_CORE_DATABASE_URL"])
    db_name = f"kkmail_t113_mig_{uuid.uuid4().hex[:12]}"
    admin_url = parsed.set(database="postgres").render_as_string(hide_password=False)
    temp_url = parsed.set(database=db_name).render_as_string(hide_password=False)
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    target = create_engine(temp_url, poolclass=NullPool)
    cfg = _alembic_config(temp_url)
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
        command.upgrade(cfg, "20261201_0012")

        account_id = uuid.uuid4()
        folder_id = uuid.uuid4()
        parent_id = uuid.uuid4()
        child_id = uuid.uuid4()
        parent_target_id = uuid.uuid4()
        child_target_id = uuid.uuid4()
        closed_target_id = uuid.uuid4()
        job_id = uuid.uuid4()
        empty_request_id = uuid.uuid4()
        deleted_target_id = uuid.uuid4()
        duplicate_target_id = uuid.uuid4()
        queued_target_id = uuid.uuid4()
        with target.begin() as conn:
            conn.execute(
                text("INSERT INTO accounts (id, email, provider) VALUES (:id, :email, 'imap')"),
                {"id": account_id, "email": f"mig-{account_id.hex}@example.test"},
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
                    "INSERT INTO worker_jobs (id, job_type, account_id, execution_origin, status, payload) "
                    "VALUES (:id, 'sync_folder_delta', :aid, 'background', 'done', '{}'::jsonb)"
                ),
                {"id": job_id, "aid": account_id},
            )
            # Parent request: inbox foreground target (complete).
            conn.execute(
                text(
                    "INSERT INTO sync_requests (id, client_request_id, mode, trigger, state, scope) "
                    "VALUES (:id, :client, 'delta', 'manual', 'running', :scope)"
                ),
                {
                    "id": parent_id,
                    "client": f"parent-{uuid.uuid4().hex}",
                    "scope": '{"account_id":"%s"}' % account_id,
                },
            )
            # Background child request folded into the parent plan.
            conn.execute(
                text(
                    "INSERT INTO sync_requests (id, client_request_id, mode, trigger, state, scope) "
                    "VALUES (:id, :client, 'delta', 'manual', 'queued', :scope)"
                ),
                {
                    "id": child_id,
                    "client": f"bg_{parent_id.hex}",
                    "scope": '{"background":true,"parent_request_id":"%s"}' % parent_id,
                },
            )
            conn.execute(
                text(
                    "INSERT INTO sync_request_targets "
                    "(id, request_id, account_id, folder_id, target_key, state, finished_at) "
                    "VALUES (:id, :rid, :aid, :fid, :key, 'complete', now())"
                ),
                {
                    "id": parent_target_id,
                    "rid": parent_id,
                    "aid": account_id,
                    "fid": folder_id,
                    "key": f"inbox:{folder_id}",
                },
            )
            conn.execute(
                text(
                    "INSERT INTO sync_request_targets "
                    "(id, request_id, account_id, folder_id, target_key, state) "
                    "VALUES (:id, :rid, :aid, :fid, :key, 'running')"
                ),
                {
                    "id": child_target_id,
                    "rid": child_id,
                    "aid": account_id,
                    "fid": folder_id,
                    "key": f"all:{folder_id}",
                },
            )
            conn.execute(
                text(
                    "INSERT INTO sync_request_targets "
                    "(id, request_id, account_id, folder_id, target_key, state, error_code, safe_error, finished_at) "
                    "VALUES (:id, :rid, :aid, :fid, :key, 'failed', 'job_failed', 'boom', now())"
                ),
                {
                    "id": closed_target_id,
                    "rid": parent_id,
                    "aid": account_id,
                    "fid": folder_id,
                    "key": f"failed:{folder_id}",
                },
            )
            conn.execute(
                text(
                    "INSERT INTO sync_request_target_jobs "
                    "(id, target_id, job_id, needs_successor, phase, status, created_at) "
                    "VALUES (:id, :tid, :jid, false, 'folder_discovery', 'running', now())"
                ),
                {"id": uuid.uuid4(), "tid": child_target_id, "jid": job_id},
            )
            # A duplicate key folded from the child must not break the plan-key
            # uniqueness on upgrade.
            conn.execute(
                text(
                    "INSERT INTO sync_request_targets "
                    "(id, request_id, account_id, folder_id, target_key, state) "
                    "VALUES (:id, :rid, :aid, :fid, :key, 'running')"
                ),
                {
                    "id": duplicate_target_id,
                    "rid": child_id,
                    "aid": account_id,
                    "fid": folder_id,
                    "key": f"inbox:{folder_id}",
                },
            )
            # A target whose folder was deleted (FK SET NULL) must migrate to an
            # explicit terminal failure, not a dangling open target.
            conn.execute(
                text(
                    "INSERT INTO sync_request_targets "
                    "(id, request_id, account_id, folder_id, target_key, state) "
                    "VALUES (:id, :rid, :aid, NULL, :key, 'queued')"
                ),
                {
                    "id": deleted_target_id,
                    "rid": parent_id,
                    "aid": account_id,
                    "key": f"deleted-folder:{uuid.uuid4()}",
                },
            )
            # A still-open target with a live folder must stay executable.
            conn.execute(
                text(
                    "INSERT INTO sync_request_targets "
                    "(id, request_id, account_id, folder_id, target_key, state) "
                    "VALUES (:id, :rid, :aid, :fid, :key, 'queued')"
                ),
                {
                    "id": queued_target_id,
                    "rid": parent_id,
                    "aid": account_id,
                    "fid": folder_id,
                    "key": f"queued:{folder_id}",
                },
            )
            # An old request with no targets settled immediately.
            conn.execute(
                text(
                    "INSERT INTO sync_requests (id, client_request_id, mode, trigger, state, scope) "
                    "VALUES (:id, :client, 'delta', 'manual', 'queued', '{}'::jsonb)"
                ),
                {"id": empty_request_id, "client": f"empty-{uuid.uuid4().hex}"},
            )

        command.upgrade(cfg, "head")

        with target.connect() as conn:
            plans = conn.execute(
                text("SELECT id, priority_class, state, intent FROM sync_plans ORDER BY created_at")
            ).all()
            assert len(plans) == 2
            plan_id, priority_class, plan_state, intent = next(
                row for row in plans if row[0] == parent_id
            )
            assert priority_class == "maintenance"
            assert intent["scope"]["kind"] == "maintenance_account"
            assert plan_state in ("running", "queued")
            empty_plan = next(row for row in plans if row[0] == empty_request_id)
            assert empty_plan[2] == "complete"

            targets = conn.execute(
                text(
                    "SELECT id, priority_class, kind, state FROM sync_targets "
                    "WHERE plan_id = :pid ORDER BY target_key"
                ),
                {"pid": parent_id},
            ).all()
            by_id = {row[0]: row for row in targets}
            assert len(by_id) == 5
            assert by_id[queued_target_id][3] == "queued"
            assert duplicate_target_id not in by_id
            assert by_id[parent_target_id][1] == "foreground"
            assert by_id[parent_target_id][2] == "delta"
            assert by_id[parent_target_id][3] == "satisfied"
            assert by_id[child_target_id][1] == "background"
            assert by_id[child_target_id][2] == "discovery"
            assert by_id[child_target_id][3] == "running"
            assert by_id[closed_target_id][3] == "failed"
            deleted = conn.execute(
                text("SELECT state, error_code FROM sync_targets WHERE id = :id"),
                {"id": deleted_target_id},
            ).one()
            assert deleted == ("failed", "folder_deleted")

            execution = conn.execute(
                text("SELECT target_id, outcome, phase FROM sync_executions")
            ).all()
            assert execution == [(child_target_id, "running", "folder_discovery")]

            old_tables = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public'"
                    )
                )
            }
            assert "sync_requests" not in old_tables
            assert "sync_request_targets" not in old_tables
            assert "sync_request_target_jobs" not in old_tables
            assert "sync_plans" in old_tables

        # Re-running the upgrade to head is a no-op on the stamped database.
        command.upgrade(cfg, "head")

        from sqlalchemy.orm import sessionmaker

        from mail_core.mail.application.sync_plans import get_sync_plan_report

        OrmSession = sessionmaker(bind=target)
        with OrmSession() as session:
            report = get_sync_plan_report(session, plan_id)
            assert report is not None
            assert report.priority_class == "maintenance"
            assert report.target_count == 5
            assert any(error.code == "folder_deleted" for error in report.errors)
            empty_report = get_sync_plan_report(session, empty_request_id)
            assert empty_report is not None and empty_report.state == "complete"
            from mail_core.mail.application.sync_plans import list_sync_plans

            listed = list_sync_plans(session)
            assert [p.id for p in listed] == [str(plan_id)]
            assert listed[0].target_count == 5

        # A real re-run: downgrade to 0012 then execute 0013 again.
        command.downgrade(cfg, "20261201_0012")
        command.upgrade(cfg, "head")
        OrmSession = sessionmaker(bind=target)
        with OrmSession() as session:
            rerun_report = get_sync_plan_report(session, plan_id)
            assert rerun_report is not None and rerun_report.target_count == 5
            priorities = {t.id: t.priority_class for t in rerun_report.targets}
            assert priorities[str(parent_target_id)] == "foreground"
            assert priorities[str(child_target_id)] == "background"
            assert priorities[str(deleted_target_id)] == "background"
            from mail_core.sync.planner import admit_sync_targets

            assert admit_sync_targets(session, limit=8, allow_background=True) >= 1
            session.commit()
        with target.connect() as conn:
            assert conn.execute(
                text("SELECT count(*) FROM sync_targets WHERE plan_id = :pid"),
                {"pid": parent_id},
            ).scalar_one() == 5
            assert conn.execute(
                text("SELECT count(*) FROM sync_plans"),
            ).scalar_one() == 2

        command.downgrade(cfg, "20261201_0012")
        with target.connect() as conn:
            restored = conn.execute(
                text("SELECT id, state FROM sync_requests WHERE id = :id"), {"id": parent_id}
            ).all()
            assert restored == [(parent_id, "running")]
            assert conn.execute(text("SELECT count(*) FROM sync_request_targets")).scalar_one() == 5
            assert conn.execute(text("SELECT count(*) FROM sync_request_target_jobs")).scalar_one() >= 1
    finally:
        target.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))


def test_0013_failure_rolls_back_new_tables_and_keeps_legacy_rows():
    """A mid-migration failure must leave 0012 intact (transactional DDL)."""
    import importlib.util

    from alembic import command
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    parsed = make_url(os.environ["MAIL_CORE_DATABASE_URL"])
    db_name = f"kkmail_t113_fail_{uuid.uuid4().hex[:12]}"
    admin_url = parsed.set(database="postgres").render_as_string(hide_password=False)
    temp_url = parsed.set(database=db_name).render_as_string(hide_password=False)
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    target = create_engine(temp_url, poolclass=NullPool)
    cfg = _alembic_config(temp_url)
    migration_path = (
        __import__("pathlib").Path("src/mail_core/db/alembic/versions")
        / "20261201_0013_sync_plan_target_execution.py"
    )
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
        command.upgrade(cfg, "20261201_0012")
        account_id = uuid.uuid4()
        with target.begin() as conn:
            conn.execute(
                text("INSERT INTO accounts (id, email, provider) VALUES (:id, 'x@example.test', 'imap')"),
                {"id": account_id},
            )
            conn.execute(
                text(
                    "INSERT INTO sync_requests (id, client_request_id, mode, trigger, state, scope) "
                    "VALUES (:id, 'fail-1', 'delta', 'manual', 'queued', '{}'::jsonb)"
                ),
                {"id": uuid.uuid4()},
            )

        spec = importlib.util.spec_from_file_location("t113_migration_fail", migration_path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        with pytest.raises(RuntimeError, match="injected 0013 failure"):
            with target.begin() as conn:
                ctx = MigrationContext.configure(conn)
                with Operations.context(ctx):
                    migration.upgrade()
                    raise RuntimeError("injected 0013 failure")

        with target.connect() as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public'"
                    )
                )
            }
            assert "sync_plans" not in tables
            assert "sync_targets" not in tables
            assert "sync_executions" not in tables
            assert "sync_requests" in tables
            assert conn.execute(text("SELECT count(*) FROM sync_requests")).scalar_one() == 1
            assert conn.execute(
                text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'sync_checkpoints' AND column_name = 'last_reconciled_at'")
            ).scalar_one() == 0
    finally:
        target.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
