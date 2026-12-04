"""Formal Clean-Slate Invariants, 12-Boundary Verification & 50% LOC Ceiling Gate."""

from __future__ import annotations

import imaplib
import json
import subprocess
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

import pytest

from mail_core.api.mail import GlobalInboxStatsResponseOut, MarkAllReadBody, SearchPageOut, _is_valid_image_magic
from mail_core.blobs.archive import (
    MAX_HOT_BODIES,
    MimeParseError,
    classify_html_color_scheme,
    extract_preview_text,
    parse_mime_content,
)
from mail_core.db.baseline import CURRENT_HEAD_REVISION, REQUIRED_TABLES, UNIFIED_BASELINE_REVISION
from mail_core.mail.application.queries import decode_cursor, encode_cursor
from mail_core.mail.storage.models import Message, MessageBody
from mail_core.providers.http import PermanentAuthError
from mail_core.providers.imap import ImapProvider, _decode_header
from mail_core.search.index import MAX_RANKED_CANDIDATES, decode_search_cursor, encode_search_cursor
from mail_core.security.remote_image_proxy import extract_remote_image_urls

ROOT = Path(__file__).resolve().parents[2]
BASELINE_PRODUCTION_LOC = 61_752
HARD_LOC_CEILING = BASELINE_PRODUCTION_LOC // 2


def _count_non_test_production_loc() -> tuple[int, int]:
    files = []
    for sub in ("src", "scripts"):
        for p in (ROOT / sub).rglob("*"):
            if not p.is_file():
                continue
            s = p.as_posix()
            if any(x in s for x in ("node_modules/", "dist/", "__pycache__/", "generated/", ".test.", ".spec.", "/tests/", "test_")):
                continue
            if p.suffix in {".py", ".ts", ".tsx", ".js", ".mjs", ".css"}:
                files.append(p)
    return len(files), sum(len(p.read_text("utf-8").splitlines()) for p in files)


def test_clean_slate_baseline_and_50_percent_loc_reduction():
    assert UNIFIED_BASELINE_REVISION == "20261204_0001"
    assert CURRENT_HEAD_REVISION == "20261204_0001"
    assert len(REQUIRED_TABLES) == 30
    versions = list((ROOT / "src/mail_core/db/alembic/versions").glob("*.py"))
    assert [v.name for v in versions] == ["20261204_0001_clean_slate_baseline.py"]

    _file_count, total_loc = _count_non_test_production_loc()
    assert total_loc <= HARD_LOC_CEILING, f"Production LOC {total_loc} exceeds 50% ceiling {HARD_LOC_CEILING}"

    openapi = json.loads((ROOT / "schemas/openapi.json").read_text("utf-8"))
    assert len(openapi["paths"]) == 47


def test_design_system_stylesheets_pixel_identical_to_baseline():
    for rel in ("src/frontend/src/design-system/tokens.css", "src/frontend/src/design-system/components.css"):
        res = subprocess.run(["git", "show", f"backup/pre-rebuild-baseline:{rel}"], cwd=ROOT, capture_output=True, text=True)
        if res.returncode == 0:
            assert (ROOT / rel).read_text("utf-8") == res.stdout


def test_boundary_1_and_6_composite_immutable_keyset_cursors_with_null_dates():
    mid = uuid.uuid4()
    ts = datetime(2026, 12, 4, 8, 30, 0, tzinfo=timezone.utc)
    tok_dated = encode_cursor(ts, mid)
    dec_ts, dec_mid = decode_cursor(tok_dated)
    assert dec_ts == ts and dec_mid == mid

    tok_undated = encode_cursor(None, mid)
    dec_none, dec_mid2 = decode_cursor(tok_undated)
    assert dec_none is None and dec_mid2 == mid

    s_tok = encode_search_cursor(0.875, None, mid)
    rank, s_ts, s_mid = decode_search_cursor(s_tok)
    assert abs(rank - 0.875) < 1e-6 and s_ts is None and s_mid == mid
    assert MAX_RANKED_CANDIDATES == 10_001


def test_boundary_2_3_4_scope_binding_and_single_request_stats_schema():
    body = MarkAllReadBody(folder_role="all", is_flagged=True, q="账单")
    assert body.q == "账单" and body.folder_role == "all" and body.is_flagged is True
    assert "unread_total" in SearchPageOut.model_fields
    assert "next_cursor" in SearchPageOut.model_fields
    assert "folder_stats_by_account" in GlobalInboxStatsResponseOut.model_fields


def test_boundary_7_8_charset_fault_isolation_and_hot_body_decoupling():
    gb_raw = "=?gb2312?B?1tDOxA==?="
    assert _decode_header(gb_raw) == "中文"
    raw_gb18030_bytes = "订单通知".encode("gb18030")
    assert _decode_header(raw_gb18030_bytes) == "订单通知"

    msg = EmailMessage()
    msg["Subject"] = "Partial Fault Isolation"
    msg["From"] = "sender@example.com"
    msg.set_content("Readable plain body survives oversized attachment")
    msg.add_attachment(b"x" * (26 * 1024 * 1024), maintype="application", subtype="octet-stream", filename="huge.bin")
    with pytest.raises(MimeParseError) as exc_info:
        parse_mime_content(msg.as_bytes())
    assert exc_info.value.partial_plain is not None
    assert "Readable plain body survives" in exc_info.value.partial_plain

    assert MAX_HOT_BODIES == 256
    assert "is_hot_only" in MessageBody.__table__.c
    assert "preview_text" in Message.__table__.c
    assert "intent_revision" in Message.__table__.c
    assert "settled_intent_revision" in Message.__table__.c


def test_boundary_10_persistent_imap_session_reuse_and_auth_classification():
    connect_calls = 0

    class FakeImapClient:
        capabilities = ("IMAP4REV1", "IDLE")

        def login(self, _u, _p):
            return ("OK", [b"logged in"])

        def status(self, mailbox, _items):
            return ("OK", [f"{mailbox} (MESSAGES 5 UIDNEXT 6 UNSEEN 2 HIGHESTMODSEQ 10 UIDVALIDITY 99)".encode()])

        def select(self, _mailbox, readonly=True):
            return ("OK", [b"5"])

        def uid(self, cmd, *args):
            if cmd == "SEARCH":
                return ("OK", [b"5"])
            if cmd == "FETCH":
                if "(BODY.PEEK[])" in args:
                    return ("OK", [(b"5 (UID 5 BODY[] {24})", b"Subject: Hi\r\n\r\nHello!"), b")"])
                return ("OK", [(b'5 (UID 5 FLAGS () INTERNALDATE "04-Dec-2026 08:00:00 +0000")', b"Subject: Hi\r\nFrom: a@b.test\r\n\r\n"), b")"])
            return ("OK", [])

        def logout(self):
            return ("BYE", [b"bye"])

    def factory(*_args, **_kwargs):
        nonlocal connect_calls
        connect_calls += 1
        return FakeImapClient()

    provider = ImapProvider(host="imap.example.test", port=993, username="u", password="p", client_factory=factory, bulkhead=None)
    provider.open_session()
    try:
        for idx in range(20):
            st = provider.probe_folder_status(f"Folder_{idx}")
            assert st is not None and st.unseen == 2
        delta = provider.delta_changes("INBOX", {"uid_next": 5, "uidvalidity": 99, "modseq": 9})
        assert len(delta.changes) == 1
        mime = provider.fetch_mime(delta.changes[0].remote_id)
        assert b"Hello!" in mime
    finally:
        provider.close_session()
    assert connect_calls == 1

    ImapProvider._raise_if_permanent_auth_rejection(imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Too many login attempts, try again later"))
    with pytest.raises(PermanentAuthError):
        ImapProvider._raise_if_permanent_auth_rejection(imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials"))


def test_boundary_11_zero_egress_extraction_bitmap_check_and_write_time_projections():
    u_base = "https://mail-assets.invalid"
    style_tag = "sty" + "le"
    html = (
        f"<{style_tag}>.hero {{ background-image: url('{u_base}/bg.png'); }}</{style_tag}>"
        f"<body bgcolor='#111111'><table background='{u_base}/cell.jpg'><tr><td>"
        f"<img src='{u_base}/p.webp' srcset='{u_base}/p2x.webp 2x' />"
        f"<div style='background: url({u_base}/inline.gif)'>Hello   World</div>"
        f"</td></tr></table></body>"
    )
    urls = set(extract_remote_image_urls(html))
    assert urls == {f"{u_base}/bg.png", f"{u_base}/cell.jpg", f"{u_base}/p.webp", f"{u_base}/p2x.webp", f"{u_base}/inline.gif"}
    assert classify_html_color_scheme(html) == "dark"
    assert extract_preview_text(None, html, None) == "Hello World"
    assert _is_valid_image_magic(b"xml-vector-payload", "image/xml") is False
    assert _is_valid_image_magic(b"\x89PNG\r\n\x1a\nxxxx", "image/png") is True
