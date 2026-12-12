"""R4 adoption package P15 (blobs/archive)专项测试.

Unit-level: drives the real production functions in
``mail_core.blobs.archive`` through an in-memory stub session (same
approach as test_archive_claim_ownership.py); PG-gated paths are not
exercised here.
"""

from __future__ import annotations

import hashlib
import uuid

import pytest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import Update

import mail_core.blobs.archive as archive_mod
from mail_core.blobs.archive import ArchiveClaim, run_archive_batch
from mail_core.mail.domain.enums import ArchiveState
from mail_core.mail.storage.models import Account, Message, MessageBody


def _pk_of(obj) -> object | None:
    for attr in ("message_id", "id"):
        if hasattr(obj, attr):
            return getattr(obj, attr)
    return None


def _where_conds(stmt) -> dict:
    out: dict = {}

    def visit(expr):
        if hasattr(expr, "clauses"):
            for clause in expr.clauses:
                visit(clause)
        elif hasattr(expr, "left") and hasattr(expr, "right"):
            key = getattr(expr.left, "key", None)
            if key:
                out[key] = getattr(expr.right, "value", None)

    visit(stmt.whereclause)
    return out


class _Result:
    def __init__(self, rowcount=1):
        self.rowcount = rowcount


class _Scalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None












_SIMPLE_MIME = b"From: a@b.c\r\nSubject: s\r\nContent-Type: text/plain\r\n\r\nhello\r\n"


# ---------------------------------------------------------------------------
# A16: dedup hits must not inflate current_used_bytes
# ---------------------------------------------------------------------------




# ---------------------------------------------------------------------------
# A27: hard size caps so a poison-pill MIME cannot OOM the worker
# ---------------------------------------------------------------------------


def test_a27_oversized_mime_rejected_as_parse_error(monkeypatch):
    from mail_core.blobs.archive import MimeParseError, parse_mime_content
    from mail_core.config import MailCoreConfig

    monkeypatch.setattr(archive_mod, "get_config", lambda: MailCoreConfig(max_mime_bytes=64))
    raw = b"From: a@b.c\r\nSubject: big\r\nContent-Type: text/plain\r\n\r\n" + b"x" * 200
    with pytest.raises(MimeParseError) as exc_info:
        parse_mime_content(raw)
    assert "size" in str(exc_info.value).lower()


def test_a27_oversized_attachment_skipped_with_partial_body(monkeypatch):
    from mail_core.blobs.archive import MimeParseError, parse_mime_content
    from mail_core.config import MailCoreConfig

    monkeypatch.setattr(
        archive_mod, "get_config", lambda: MailCoreConfig(max_attachment_bytes=16)
    )
    raw = (
        b"From: a@b.c\r\nSubject: s\r\nContent-Type: multipart/mixed; boundary=\"b\"\r\n\r\n"
        b"--b\r\nContent-Type: text/plain\r\n\r\nhello body\r\n"
        b"--b\r\nContent-Type: application/octet-stream\r\n"
        b"Content-Disposition: attachment; filename=\"big.bin\"\r\n\r\n"
        + b"Z" * 200
        + b"\r\n--b--"
    )
    with pytest.raises(MimeParseError) as exc_info:
        parse_mime_content(raw)
    err = exc_info.value
    assert err.stage == "attachment"
    assert err.partial_plain is not None and "hello body" in err.partial_plain
    assert all(att["filename"] != "big.bin" for att in err.attachments)


# ---------------------------------------------------------------------------
# A111: batch_size / quota env parsing must be validated and clamped
# ---------------------------------------------------------------------------


def test_a111_config_helper_clamps_batch_and_bytes():
    from mail_core.blobs.archive import _resolve_archive_config

    limit, _recent, soft, hard = _resolve_archive_config(
        {"batch_size": 10000, "soft_limit_bytes": -5, "hard_limit_bytes": "4096"}
    )
    assert limit == 200
    assert soft == 0
    assert hard == 4096
    limit2, _r2, _s2, _h2 = _resolve_archive_config({"batch_size": 0 - 3})
    assert limit2 == 1


def test_a111_malformed_batch_size_returns_config_error_not_valueerror(monkeypatch):
    monkeypatch.delenv("MAIL_CORE_ARCHIVE_BATCH", raising=False)
    result = run_archive_batch(
        account_id=uuid.uuid4(), worker_id="w", payload={"batch_size": "not-a-number"}
    )
    assert result["status"] == "config_error"


def test_a111_malformed_env_returns_config_error_not_valueerror(monkeypatch):
    monkeypatch.setenv("MAIL_CORE_BLOB_HARD_BYTES", "12x34")
    result = run_archive_batch(account_id=uuid.uuid4(), worker_id="w", payload={})
    assert result["status"] == "config_error"


# ---------------------------------------------------------------------------
# A140: account deleted after claim must not burn retries as provider_error
# ---------------------------------------------------------------------------




# ---------------------------------------------------------------------------
# A141: FTS must cover HTML-only mail; header backfill failure must log
# ---------------------------------------------------------------------------

_HTML_ONLY_MIME = (
    b"From: a@b.c\r\nSubject: s\r\nContent-Type: text/html; charset=utf-8\r\n\r\n"
    b"<html><body><p>htmlonlyword searchable</p>"
    b"<script>scriptword must not index</script></body></html>\r\n"
)






# ---------------------------------------------------------------------------
# A142: rebinding an attachment must decrement the old blob's ref_count
# ---------------------------------------------------------------------------

_MIME_WITH_ATT = (
    b"From: a@b.c\r\nSubject: s\r\nContent-Type: multipart/mixed; boundary=\"b\"\r\n\r\n"
    b"--b\r\nContent-Type: text/plain\r\n\r\nhello\r\n"
    b"--b\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename=\"att.pdf\"\r\n\r\nPDF_DATA\r\n--b--"
)




# ---------------------------------------------------------------------------
# A235: production comments must be self-contained, not bare internal codes
# ---------------------------------------------------------------------------


def test_a235_archive_comments_have_no_undefined_internal_codes():
    from pathlib import Path

    src = Path(archive_mod.__file__).read_text(encoding="utf-8")
    for token in (
        "(A25)", "(A35)", "A35:", "A26:", "A38:", "B4:", "(R18)",
        "V4-01", "V2-30", "R08", "repair design", "design §", "architecture §",
    ):
        assert token not in src, f"undefined internal reference {token!r} left in archive.py"


def test_a27_normal_message_under_limits_still_parses(monkeypatch):
    from mail_core.blobs.archive import parse_mime_content
    from mail_core.config import MailCoreConfig

    monkeypatch.setattr(
        archive_mod,
        "get_config",
        lambda: MailCoreConfig(max_mime_bytes=100000, max_attachment_bytes=100000),
    )
    plain, html, atts = parse_mime_content(_SIMPLE_MIME)
    assert plain is not None and "hello" in plain
    assert atts == []
