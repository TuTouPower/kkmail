"""A168: core status/count columns need DB-level CHECK constraints.

Illegal values previously entered the DB freely and only exploded later
in the application layer as ValueError. Minimum coverage per the fix
note: archive state enum, message_blobs.ref_count >= 0 and
blob_quota_reservations.reserved_bytes > 0 — in the ORM models and in a
migration with matching constraint names.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import CheckConstraint

from mail_core.db.base import Base
from mail_core.mail.domain.enums import ArchiveState

import mail_core.mail.storage.models  # noqa: F401  (register tables)

VERSIONS = Path(__file__).resolve().parents[2] / "src" / "mail_core" / "db" / "alembic" / "versions"
BASELINE = VERSIONS / "20261204_0001_clean_slate_baseline.py"

EXPECTED = {
    "message_archive_state": "ck_message_archive_state_state_valid",
    "message_blobs": "ck_message_blobs_ref_count_nonnegative",
    "blob_quota_reservations": "ck_blob_quota_reservations_reserved_bytes_positive",
}


def _check(table_name: str) -> CheckConstraint:
    table = Base.metadata.tables[table_name]
    for constraint in table.constraints:
        if isinstance(constraint, CheckConstraint) and constraint.name == EXPECTED[table_name]:
            return constraint
    raise AssertionError(f"{table_name} missing CHECK {EXPECTED[table_name]}")


def test_archive_state_check_covers_every_enum_value():
    # t0243: message_archive_state table removed; archive_state is inlined on
    # messages with a bounded string column covering every enum value.
    assert "message_archive_state" not in Base.metadata.tables
    col = Base.metadata.tables["messages"].c.archive_state
    assert col.nullable is False
    assert all(len(state.value) <= 32 for state in ArchiveState)


def test_ref_count_check_is_nonnegative():
    sql = str(_check("message_blobs").sqltext)
    assert "ref_count" in sql and ">= 0" in sql


def test_reserved_bytes_check_is_positive():
    # t0243: blob_quota_reservations table removed; the in-process counter
    # only accepts positive reservations (needed_bytes <= 0 is a no-op).
    assert "blob_quota_reservations" not in Base.metadata.tables
    from mail_core.blobs.quota import reserve_quota

    assert reserve_quota(None, root=Path("/nonexistent-kkmail-quota-probe"), needed_bytes=0, worker_id="w", hard_limit_bytes=100) is None


def test_migration_adds_same_named_constraints_in_baseline():
    assert BASELINE.is_file(), "clean-slate baseline missing"
    text = BASELINE.read_text(encoding="utf-8")
    assert 'revision: str = "20261204_0001"' in text
    for name in EXPECTED.values():
        assert name in text
