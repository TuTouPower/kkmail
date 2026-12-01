"""t109: host-only Gmail identity migration and versioned backfill state."""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = str(ROOT / "src/mail_core/db/alembic.ini")

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _alembic_config_for(url: str) -> Config:
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", str(ROOT / "src/mail_core/db/alembic"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def test_t109_migration_converts_host_only_gmail_and_disposes_view_state():
    parsed = make_url(os.environ["MAIL_CORE_DATABASE_URL"])
    db_name = f"kkmail_t109mig_{uuid.uuid4().hex[:16]}"
    admin_url = parsed.set(database="postgres").render_as_string(hide_password=False)
    temp_url = parsed.set(database=db_name).render_as_string(hide_password=False)
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    target = create_engine(temp_url, poolclass=NullPool)
    cfg = _alembic_config_for(temp_url)
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
        command.upgrade(cfg, "20261130_0010")

        gmail_id = uuid.uuid4()
        other_id = uuid.uuid4()
        ids = {
            key: uuid.uuid4()
            for key in (
                "g_root",
                "g_all",
                "g_important",
                "g_inbox",
                "o_all",
                "o_inbox",
            )
        }
        messages = {
            key: uuid.uuid4()
            for key in ("view_only", "kept", "other_all", "other_inbox")
        }
        jobs = {
            "g_all": uuid.uuid4(),
            "g_inbox": uuid.uuid4(),
            "o_all": uuid.uuid4(),
            "g_all_done": uuid.uuid4(),
        }
        old_completion = datetime(2026, 10, 1, tzinfo=timezone.utc)
        with target.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO accounts (id, email, provider, config, label_backfill_completed_at) "
                    "VALUES (:id, :email, 'imap', CAST(:cfg AS jsonb), :completed)"
                ),
                [
                    {
                        "id": gmail_id,
                        "email": "workspace-user@corp.example",
                        "cfg": json.dumps({"host": " imap.gmail.com "}),
                        "completed": old_completion,
                    },
                    {
                        "id": other_id,
                        "email": "plain@corp.example",
                        "cfg": json.dumps({"host": "notgmail.example.com"}),
                        "completed": None,
                    },
                ],
            )
            conn.execute(
                text(
                    "INSERT INTO folders (id, account_id, remote_id, name, role, kind, selectable, remote_state) "
                    "VALUES (:id, :aid, :rid, :name, :role, :kind, :selectable, 'active')"
                ),
                [
                    {"id": ids["g_root"], "aid": gmail_id, "rid": "[Gmail]", "name": "[Gmail]", "role": "other", "kind": "container", "selectable": True},
                    {"id": ids["g_all"], "aid": gmail_id, "rid": "[Gmail]/All Mail", "name": "All Mail", "role": "all", "kind": "container", "selectable": True},
                    {"id": ids["g_important"], "aid": gmail_id, "rid": "[Gmail]/Important", "name": "Important", "role": "important", "kind": "container", "selectable": True},
                    {"id": ids["g_inbox"], "aid": gmail_id, "rid": "INBOX", "name": "INBOX", "role": "inbox", "kind": "container", "selectable": True},
                    {"id": ids["o_all"], "aid": other_id, "rid": "custom-all", "name": "Custom All", "role": "all", "kind": "container", "selectable": True},
                    {"id": ids["o_inbox"], "aid": other_id, "rid": "INBOX", "name": "INBOX", "role": "inbox", "kind": "container", "selectable": True},
                ],
            )
            conn.execute(
                text(
                    "INSERT INTO messages (id, account_id, remote_id, subject) "
                    "VALUES (:id, :aid, :rid, :subject)"
                ),
                [
                    {"id": messages["view_only"], "aid": gmail_id, "rid": "m-view-only", "subject": "view only"},
                    {"id": messages["kept"], "aid": gmail_id, "rid": "m-kept", "subject": "kept"},
                    {"id": messages["other_all"], "aid": other_id, "rid": "m-other-all", "subject": "other all"},
                    {"id": messages["other_inbox"], "aid": other_id, "rid": "m-other-inbox", "subject": "other inbox"},
                ],
            )
            conn.execute(
                text(
                    "INSERT INTO message_locations (id, message_id, folder_id, uid) "
                    "VALUES (:id, :mid, :fid, :uid)"
                ),
                [
                    {"id": uuid.uuid4(), "mid": messages["view_only"], "fid": ids["g_all"], "uid": 1},
                    {"id": uuid.uuid4(), "mid": messages["kept"], "fid": ids["g_all"], "uid": 2},
                    {"id": uuid.uuid4(), "mid": messages["kept"], "fid": ids["g_important"], "uid": 2},
                    {"id": uuid.uuid4(), "mid": messages["kept"], "fid": ids["g_inbox"], "uid": 2},
                    {"id": uuid.uuid4(), "mid": messages["other_all"], "fid": ids["o_all"], "uid": 1},
                    {"id": uuid.uuid4(), "mid": messages["other_inbox"], "fid": ids["o_inbox"], "uid": 1},
                ],
            )
            conn.execute(
                text(
                    "INSERT INTO sync_checkpoints (account_id, folder_id, cursor, full_scan_complete) "
                    "VALUES (:aid, :fid, '{}'::jsonb, true)"
                ),
                [
                    {"aid": gmail_id, "fid": ids["g_all"]},
                    {"aid": gmail_id, "fid": ids["g_inbox"]},
                    {"aid": other_id, "fid": ids["o_all"]},
                ],
            )
            conn.execute(
                text(
                    "INSERT INTO folder_stats (folder_id, total_count) VALUES (:fid, 1)"
                ),
                [
                    {"fid": ids["g_all"]},
                    {"fid": ids["g_inbox"]},
                    {"fid": ids["o_all"]},
                ],
            )
            conn.execute(
                text(
                    "INSERT INTO folder_patrol_status (folder_id) VALUES (:fid)"
                ),
                [{"fid": ids["g_all"]}],
            )
            conn.execute(
                text(
                    "INSERT INTO worker_jobs (id, account_id, job_type, execution_origin, payload, status) "
                    "VALUES (:id, :aid, 'sync_folder_delta', 'background', CAST(:payload AS jsonb), :status)"
                ),
                [
                    {"id": jobs["g_all"], "aid": gmail_id, "payload": json.dumps({"folder_id": str(ids["g_all"])}), "status": "pending"},
                    {"id": jobs["g_inbox"], "aid": gmail_id, "payload": json.dumps({"folder_id": str(ids["g_inbox"])}), "status": "pending"},
                    {"id": jobs["o_all"], "aid": other_id, "payload": json.dumps({"folder_id": str(ids["o_all"])}), "status": "pending"},
                    {"id": jobs["g_all_done"], "aid": gmail_id, "payload": json.dumps({"folder_id": str(ids["g_all"])}), "status": "done"},
                ],
            )

        command.upgrade(cfg, "head")

        with target.connect() as conn:
            account_rows = {
                row["id"]: row
                for row in conn.execute(
                    text("SELECT id, label_backfill_completed_at, label_backfill_version FROM accounts")
                ).mappings()
            }
            assert account_rows[gmail_id]["label_backfill_completed_at"] is not None
            assert account_rows[gmail_id]["label_backfill_version"] is None

            folders = {
                row["rid"]: row
                for row in conn.execute(
                    text(
                        "SELECT remote_id AS rid, kind, selectable FROM folders WHERE account_id IN (:g, :o)"
                    ),
                    {"g": gmail_id, "o": other_id},
                ).mappings()
            }
            assert folders["[Gmail]/All Mail"]["kind"] == "view"
            assert folders["[Gmail]/Important"]["kind"] == "view"
            assert folders["[Gmail]"]["selectable"] is False
            assert folders["INBOX"]["kind"] == "container"
            assert folders["custom-all"]["kind"] == "container"

            assert conn.execute(
                text("SELECT 1 FROM sync_checkpoints WHERE folder_id = :fid"),
                {"fid": ids["g_all"]},
            ).first() is None
            assert conn.execute(
                text("SELECT 1 FROM sync_checkpoints WHERE folder_id = :fid"),
                {"fid": ids["g_inbox"]},
            ).first() is not None
            assert conn.execute(
                text("SELECT 1 FROM sync_checkpoints WHERE folder_id = :fid"),
                {"fid": ids["o_all"]},
            ).first() is not None

            assert conn.execute(
                text("SELECT 1 FROM folder_stats WHERE folder_id = :fid"),
                {"fid": ids["g_all"]},
            ).first() is None
            assert conn.execute(
                text("SELECT 1 FROM folder_stats WHERE folder_id = :fid"),
                {"fid": ids["g_inbox"]},
            ).first() is not None
            assert conn.execute(
                text("SELECT 1 FROM folder_stats WHERE folder_id = :fid"),
                {"fid": ids["o_all"]},
            ).first() is not None
            assert conn.execute(
                text("SELECT 1 FROM folder_patrol_status WHERE folder_id = :fid"),
                {"fid": ids["g_all"]},
            ).first() is None

            assert conn.execute(
                text("SELECT 1 FROM worker_jobs WHERE id = :id"), {"id": jobs["g_all"]}
            ).first() is None
            assert conn.execute(
                text("SELECT 1 FROM worker_jobs WHERE id = :id"), {"id": jobs["g_inbox"]}
            ).first() is not None
            assert conn.execute(
                text("SELECT 1 FROM worker_jobs WHERE id = :id"), {"id": jobs["o_all"]}
            ).first() is not None
            assert conn.execute(
                text("SELECT 1 FROM worker_jobs WHERE id = :id"), {"id": jobs["g_all_done"]}
            ).first() is not None

            assert conn.execute(
                text("SELECT 1 FROM messages WHERE id = :id"), {"id": messages["view_only"]}
            ).first() is None
            assert conn.execute(
                text("SELECT 1 FROM messages WHERE id = :id"), {"id": messages["kept"]}
            ).first() is not None
            assert conn.execute(
                text(
                    "SELECT 1 FROM message_locations WHERE message_id = :mid AND folder_id = :fid"
                ),
                {"mid": messages["kept"], "fid": ids["g_inbox"]},
            ).first() is not None
            assert conn.execute(
                text(
                    "SELECT 1 FROM message_locations WHERE message_id = :mid AND folder_id = :fid"
                ),
                {"mid": messages["kept"], "fid": ids["g_all"]},
            ).first() is None
            assert conn.execute(
                text(
                    "SELECT 1 FROM message_locations WHERE message_id = :mid AND folder_id = :fid"
                ),
                {"mid": messages["kept"], "fid": ids["g_important"]},
            ).first() is None
            assert conn.execute(
                text("SELECT 1 FROM message_locations WHERE message_id = :mid AND folder_id = :fid"),
                {"mid": messages["other_all"], "fid": ids["o_all"]},
            ).first() is not None
            assert conn.execute(
                text("SELECT 1 FROM messages WHERE id = :id"), {"id": messages["other_inbox"]}
            ).first() is not None

            columns = {column["name"] for column in inspect(conn).get_columns("accounts")}
            assert "label_backfill_version" in columns

        command.downgrade(cfg, "20261130_0010")
        with target.connect() as conn:
            columns = {column["name"] for column in inspect(conn).get_columns("accounts")}
            assert "label_backfill_version" not in columns
            folders = {
                row["rid"]: row
                for row in conn.execute(
                    text(
                        "SELECT remote_id AS rid, kind, selectable FROM folders WHERE account_id = :g"
                    ),
                    {"g": gmail_id},
                ).mappings()
            }
            assert folders["[Gmail]/All Mail"]["kind"] == "container"
            assert folders["[Gmail]/Important"]["kind"] == "container"
            assert folders["[Gmail]"]["selectable"] is True
    finally:
        target.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        admin.dispose()
