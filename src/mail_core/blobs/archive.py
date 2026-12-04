"""MIME parser, hot/cold body cache, and bounded cold-blob archive pipeline."""

from __future__ import annotations

import email
import email.errors
import email.utils
from email.policy import default as default_policy
import hashlib
import logging
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select, update

from mail_core.accounts.health import mark_credential_invalid
from mail_core.blobs.quota import (
    QuotaExceededError,
    acquire_blob_digest_lock,
    check_quota,
    estimate_encrypted_size,
    release_quota_reservation,
    reserve_quota,
)
from mail_core.blobs.store import BlobStore
from mail_core.config import get_config
from mail_core.mail.domain.archive import apply_transition
from mail_core.mail.domain.enums import ArchiveState, ExecutionOrigin, JobType, OutboxEventType
from mail_core.mail.domain.failures import FailureDomain, StructuredFailure
from mail_core.mail.storage.models import (
    Account,
    Attachment,
    Message,
    MessageArchiveState,
    MessageBlob,
    MessageBlobLink,
    MessageBody,
    OutboxEvent,
)
from mail_core.providers.connection_slots import CAPACITY_ERRORS, TrafficClass, traffic_class_for_job
from mail_core.providers.factory import build_provider
from mail_core.security.credentials import CredentialStore, get_credential_store
from mail_core.security.redact import safe_error
from mail_core.sync.jobs import enqueue_job
from mail_core.sync.retention import record_message_stats_rows

log = logging.getLogger("mail_core.blobs.archive")

DEFAULT_RECENT_DAYS = 30
DEFAULT_BATCH = 20
MAX_MIME_BYTES = 50 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
MAX_HOT_BODIES = 256
_CHARSET_FALLBACKS = ("utf-8", "gb18030", "big5", "windows-1252", "latin-1")
_BG_COLOR_RE = re.compile(
    r"(?:background(?:-color)?|bgcolor)\s*(?:=|:)\s*['\"]?\s*(#[0-9a-fA-F]{3,6}|rgb\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\)|black|white)",
    re.IGNORECASE,
)


class _AccountGoneError(RuntimeError):
    pass


class _ArchiveConfigError(ValueError):
    pass


class MimeParseError(RuntimeError):
    def __init__(
        self,
        stage: str,
        detail: str,
        *,
        partial_plain: str | None = None,
        partial_html: str | None = None,
        attachments: list[dict[str, Any]] | None = None,
    ):
        super().__init__(f"{stage}: {detail}")
        self.stage = stage
        self.detail = detail
        self.partial_plain = partial_plain
        self.partial_html = partial_html
        self.attachments = attachments or []


@dataclass(frozen=True)
class ArchiveClaim:
    message_id: uuid.UUID
    owner: str
    revision: int
    remote_id_snapshot: str


def blob_root() -> Path:
    return Path(os.environ.get("MAIL_CORE_BLOB_ROOT", "[REDACTED]mail-core-blobs"))


class _PlainTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"head", "script", "style"}:
            self._hidden.append(tag)
        elif not self._hidden:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if self._hidden and self._hidden[-1] == tag:
            self._hidden.pop()
        elif not self._hidden:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


def _html_to_text(html: str) -> str:
    parser = _PlainTextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return ""
    return " ".join("".join(parser.parts).split())


def extract_preview_text(
    plain_text: str | None = None,
    html_text: str | None = None,
    snippet: str | None = None,
) -> str:
    raw = (snippet or "").strip()
    if raw:
        return " ".join(raw.split())[:180]
    if plain_text:
        return " ".join(plain_text[:4096].split())[:180]
    if html_text:
        return _html_to_text(html_text[:8192])[:180]
    return ""


def classify_html_color_scheme(html_text: str | None) -> str | None:
    if not html_text:
        return None
    head_sample = html_text[:8192]
    if re.search(r"color-scheme\s*:\s*only\s+dark|color-scheme\s*:\s*dark\b", head_sample, re.IGNORECASE):
        return "dark"
    match = _BG_COLOR_RE.search(head_sample)
    if not match:
        return None
    token = match.group(1).strip().lower()
    if token == "black":
        return "dark"
    if token == "white":
        return "light"
    rgb: tuple[int, int, int] | None = None
    if token.startswith("#"):
        hx = token[1:]
        if len(hx) == 3:
            rgb = (int(hx[0] * 2, 16), int(hx[1] * 2, 16), int(hx[2] * 2, 16))
        elif len(hx) == 6:
            rgb = (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))
    elif token.startswith("rgb("):
        nums = [int(n) for n in re.findall(r"\d+", token)[:3]]
        if len(nums) == 3:
            rgb = (nums[0], nums[1], nums[2])
    if rgb is None:
        return None
    luminance = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255.0
    return "dark" if luminance < 0.32 else "light"


def _decode_bytes_with_fallbacks(raw_payload: bytes, declared_charset: str | None) -> str:
    candidates: list[str] = []
    if declared_charset:
        candidates.append(str(declared_charset).strip("'\" "))
    candidates.extend(_CHARSET_FALLBACKS)
    for cs in candidates:
        if not cs:
            continue
        try:
            return raw_payload.decode(cs, errors="strict")
        except (LookupError, UnicodeError):
            continue
    return raw_payload.decode("utf-8", errors="replace")


def parse_mime_content(mime_bytes: bytes) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    cfg = get_config()
    if len(mime_bytes) > cfg.max_mime_bytes:
        raise MimeParseError("mime", f"mime_size_exceeded: {len(mime_bytes)} bytes > limit {cfg.max_mime_bytes}")
    attachment_limit = cfg.max_attachment_bytes
    first_error: MimeParseError | None = None

    def _record_error(stage: str, detail: str) -> None:
        nonlocal first_error
        if first_error is None:
            first_error = MimeParseError(stage, detail)

    try:
        msg = email.message_from_bytes(mime_bytes, policy=default_policy)
    except Exception as exc:
        raise MimeParseError("header", f"header_parse_failed: {safe_error(exc)}") from exc

    for defect in getattr(msg, "defects", ()):
        if isinstance(defect, (email.errors.HeaderDefect, email.errors.CharsetError, email.errors.UndecodableBytesDefect)):
            _record_error("header", f"header_defect: {type(defect).__name__}")
    for header_name, header_value in msg.items():
        for defect in getattr(header_value, "defects", ()):
            if isinstance(defect, (email.errors.UndecodableBytesDefect, email.errors.CharsetError)):
                _record_error("header", f"header_defect in {header_name}: {type(defect).__name__}")

    text_plain_parts: list[str] = []
    text_html_parts: list[str] = []
    attachments: list[dict[str, Any]] = []
    part_index = 0

    for part in msg.walk():
        if part.is_multipart():
            continue
        try:
            disposition = part.get_content_disposition()
            filename = part.get_filename()
        except Exception as exc:
            _record_error("attachment", f"attachment_filename_failed: {safe_error(exc)}")
            disposition, filename = None, None

        for hdr_name in ("Content-Disposition", "Content-Type"):
            hdr = part.get(hdr_name)
            for d in getattr(hdr, "defects", ()):
                if isinstance(d, (email.errors.UndecodableBytesDefect, email.errors.CharsetError)):
                    _record_error("attachment", f"attachment_filename_failed: {type(d).__name__}")

        content_id_raw = part.get("Content-ID")
        content_id = content_id_raw.strip("<>") if content_id_raw else None
        content_type = part.get_content_type() or "application/octet-stream"
        is_attachment = disposition == "attachment" or filename is not None
        is_inline_asset = (
            disposition == "inline" and (content_id is not None or not content_type.startswith("text/"))
        ) or (not disposition and not filename and not content_type.startswith("text/"))

        if is_attachment or is_inline_asset:
            part_index += 1
            try:
                raw_probe = part.get_payload()
                if isinstance(raw_probe, str) and len(raw_probe) * 3 // 4 > attachment_limit:
                    _record_error("attachment", f"attachment_size_exceeded: encoded {len(raw_probe)} chars > limit {attachment_limit} bytes")
                    continue
                payload = part.get_payload(decode=True)
                if payload is None:
                    if isinstance(raw_probe, str):
                        payload = raw_probe.encode("utf-8", errors="replace")
                    elif isinstance(raw_probe, bytes):
                        payload = raw_probe
                    else:
                        payload = b""
                if len(payload) > attachment_limit:
                    _record_error("attachment", f"attachment_size_exceeded: {len(payload)} bytes > limit {attachment_limit} bytes")
                    continue
                clean_name = Path(filename).name if filename else ""
                if not clean_name and part.get_param("name"):
                    clean_name = Path(str(part.get_param("name"))).name
                if not clean_name:
                    clean_name = f"inline_{content_id}" if content_id else f"attachment_{part_index}.bin"
                attachments.append(
                    {
                        "part_id": str(part_index),
                        "filename": clean_name[:512],
                        "content_type": content_type[:255],
                        "size_bytes": len(payload),
                        "content_id": content_id[:255] if content_id else None,
                        "is_inline": disposition == "inline" or bool(content_id),
                        "data": payload,
                    }
                )
            except Exception as att_exc:
                _record_error("attachment", f"attachment_part_failed: {safe_error(att_exc)}")
            continue

        for defect in getattr(part, "defects", ()):
            if isinstance(defect, (email.errors.UndecodableBytesDefect, email.errors.CharsetError)):
                _record_error("body", f"body_defect: {type(defect).__name__}")
        content: str | None = None
        try:
            content = part.get_content(errors="strict")
        except Exception as body_exc:
            _record_error("body", f"body_decode_failed: {safe_error(body_exc)}")
            raw_payload = part.get_payload(decode=True)
            if isinstance(raw_payload, bytes):
                content = _decode_bytes_with_fallbacks(raw_payload, part.get_param("charset"))
            elif isinstance(raw_payload, str):
                content = raw_payload
        if content is not None:
            text_val = content if isinstance(content, str) else str(content)
            if content_type == "text/plain":
                text_plain_parts.append(text_val)
            elif content_type == "text/html":
                text_html_parts.append(text_val)

    text_plain = "\n\n".join(text_plain_parts) if text_plain_parts else None
    text_html = "\n".join(text_html_parts) if text_html_parts else None
    if first_error is not None:
        first_error.partial_plain = text_plain
        first_error.partial_html = text_html
        first_error.attachments = attachments
        raise first_error
    return text_plain, text_html, attachments


def _upsert_parsed_body_and_index(
    session: Any,
    *,
    msg_record: Message,
    plain_text: str | None,
    html_text: str | None,
    parse_err: str | None,
    is_hot_only: bool,
    mime_bytes: bytes | None = None,
) -> None:
    now = datetime.now(timezone.utc)
    color_hint = classify_html_color_scheme(html_text)
    body = session.get(MessageBody, msg_record.id)
    if body is None:
        session.add(
            MessageBody(
                message_id=msg_record.id,
                text_plain=plain_text,
                text_html=html_text,
                parse_error=parse_err,
                is_hot_only=is_hot_only,
                color_scheme_hint=color_hint,
                updated_at=now,
            )
        )
    else:
        body.text_plain = plain_text
        body.text_html = html_text
        body.parse_error = parse_err
        body.is_hot_only = is_hot_only
        body.color_scheme_hint = color_hint
        body.updated_at = now

    if mime_bytes and (not msg_record.from_address or not msg_record.subject):
        try:
            raw_em = email.message_from_bytes(mime_bytes, policy=default_policy)
            em_name, em_addr = email.utils.parseaddr(str(raw_em.get("From") or ""))
            if not msg_record.from_address and em_addr:
                msg_record.from_address = em_addr
                msg_record.from_name = em_name or msg_record.from_name
            if not msg_record.subject and raw_em.get("Subject"):
                msg_record.subject = str(raw_em.get("Subject") or "").strip()
        except Exception as exc:
            log.warning("header backfill failed for message %s: %s", msg_record.id, safe_error(exc))

    preview = extract_preview_text(plain_text, html_text, msg_record.snippet)
    if preview and msg_record.preview_text != preview:
        msg_record.preview_text = preview
    session.flush()

    search_text = plain_text or (_html_to_text(html_text) if html_text else "")
    if search_text:
        from mail_core.search.index import upsert_message_search

        upsert_message_search(session, message_id=msg_record.id, body_text=search_text)

    if is_hot_only:
        stale_ids = list(
            session.scalars(
                select(MessageBody.message_id)
                .where(MessageBody.is_hot_only.is_(True))
                .order_by(MessageBody.updated_at.desc())
                .offset(MAX_HOT_BODIES)
                .limit(64)
            ).all()
        )
        if stale_ids:
            session.execute(delete(MessageBody).where(MessageBody.message_id.in_(stale_ids)))


def ingest_inline_mime(session: Any, *, message: Message, mime_bytes: bytes) -> bool:
    """Parse inline first-screen MIME into hot MessageBody + preview_text + search index."""
    if not mime_bytes:
        return False
    try:
        plain_text, html_text, parsed_attachments = parse_mime_content(mime_bytes)
        parse_err = None
    except MimeParseError as parse_exc:
        plain_text = parse_exc.partial_plain
        html_text = parse_exc.partial_html
        parsed_attachments = parse_exc.attachments
        parse_err = str(parse_exc)[:2000]
    except Exception as exc:
        plain_text, html_text, parsed_attachments, parse_err = None, None, [], safe_error(exc)[:2000]
    if parsed_attachments:
        message.has_attachments = True
    _upsert_parsed_body_and_index(
        session,
        msg_record=message,
        plain_text=plain_text,
        html_text=html_text,
        parse_err=parse_err,
        is_hot_only=True,
        mime_bytes=mime_bytes,
    )
    return True


def _revision_of(state: Any) -> int:
    return int(getattr(state, "claim_revision", 0) or 0)


def _is_postgres(session: Any) -> bool:
    try:
        return getattr(getattr(session.get_bind(), "dialect", None), "name", None) == "postgresql"
    except Exception:
        return False


def _lock_archive_rows(session: Any, claim: ArchiveClaim, *, lock_message: bool) -> None:
    if lock_message:
        stmt = select(Message.id).where(Message.id == claim.message_id)
        session.execute(stmt.with_for_update() if _is_postgres(session) else stmt)
    stmt = select(MessageArchiveState.message_id).where(MessageArchiveState.message_id == claim.message_id)
    session.execute(stmt.with_for_update() if _is_postgres(session) else stmt)


def _claim_is_current(session: Any, claim: ArchiveClaim) -> tuple[Message | None, MessageArchiveState | None, bool]:
    msg = session.get(Message, claim.message_id)
    st = session.get(MessageArchiveState, claim.message_id)
    ok = (
        msg is not None
        and st is not None
        and st.state == ArchiveState.ARCHIVE_IN_PROGRESS.value
        and st.claimed_by == claim.owner
        and _revision_of(st) == claim.revision
        and (msg.remote_id or "") == (claim.remote_id_snapshot or "")
    )
    return msg, st, ok


def settle_archive_claim(
    session: Any,
    claim: ArchiveClaim,
    outcome: str,
    *,
    error: BaseException | str | None = None,
    account_id: uuid.UUID | None = None,
) -> bool:
    _lock_archive_rows(session, claim, lock_message=False)
    _msg, st, ok = _claim_is_current(session, claim)
    if not ok or st is None:
        return False
    now = datetime.now(timezone.utc)
    event_type = OutboxEventType.ARCHIVE_PROGRESS.value
    if outcome == "quota":
        apply_transition(st, ArchiveState.ARCHIVE_PAUSED_QUOTA)
        st.pause_reason = "quota"
        event_type = OutboxEventType.ARCHIVE_PAUSED_QUOTA.value
    elif outcome in ("provider_error", "storage_error"):
        st.retry_count = int(st.retry_count or 0) + 1
        if error is not None:
            st.last_error = safe_error(error)[:2000]
        apply_transition(st, ArchiveState.ARCHIVE_FAILED if st.retry_count >= 5 else ArchiveState.ARCHIVE_PENDING)
    elif outcome in ("capacity", "release"):
        apply_transition(st, ArchiveState.ARCHIVE_PENDING)
    else:
        raise ValueError(f"unknown archive settlement outcome: {outcome!r}")
    st.claimed_by = None
    st.claimed_at = None
    st.updated_at = now
    session.add(
        OutboxEvent(
            event_type=event_type,
            account_id=account_id,
            payload={
                "message_id": str(claim.message_id),
                "message_ids": [str(claim.message_id)],
                "state": st.state,
                "has_error": bool(st.last_error),
            },
        )
    )
    return True


def settle_archive_claims(
    session: Any,
    claims: list[ArchiveClaim],
    outcome: str,
    *,
    error: BaseException | str | None = None,
    account_id: uuid.UUID | None = None,
) -> int:
    return sum(
        1 for claim in claims if settle_archive_claim(session, claim, outcome, error=error, account_id=account_id)
    )


def heartbeat_archive_claims(
    session: Any,
    claims: list[ArchiveClaim],
    *,
    now: datetime | None = None,
) -> list[ArchiveClaim]:
    now = now or datetime.now(timezone.utc)
    alive: list[ArchiveClaim] = []
    for claim in claims:
        res = session.execute(
            update(MessageArchiveState)
            .where(
                MessageArchiveState.message_id == claim.message_id,
                MessageArchiveState.claimed_by == claim.owner,
                MessageArchiveState.claim_revision == claim.revision,
                MessageArchiveState.state == ArchiveState.ARCHIVE_IN_PROGRESS.value,
            )
            .values(claimed_at=now, updated_at=now)
        )
        rc = getattr(res, "rowcount", None)
        if not (isinstance(rc, int) and rc != 1):
            alive.append(claim)
    return alive


def claim_archive_batch(
    session: Any,
    *,
    account_id: uuid.UUID | None,
    worker_id: str,
    limit: int,
    recent_days: int,
    target_message_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> list[ArchiveClaim]:
    now = now or datetime.now(timezone.utc)
    stmt = (
        select(MessageArchiveState, Message)
        .join(Message, Message.id == MessageArchiveState.message_id)
        .where(
            MessageArchiveState.state.in_([ArchiveState.METADATA_SYNCED.value, ArchiveState.ARCHIVE_PENDING.value]),
            MessageArchiveState.claimed_by.is_(None),
            MessageArchiveState.retry_count < 5,
            Message.remote_id.is_not(None),
            Message.remote_id != "",
        )
    )
    if account_id is not None:
        stmt = stmt.where(Message.account_id == account_id)
    if target_message_id is not None:
        stmt = stmt.where(Message.id == target_message_id)
    rows = list(
        session.execute(
            stmt.order_by(MessageArchiveState.priority.asc(), Message.sort_time.desc().nulls_last())
            .limit(limit)
            .with_for_update(of=MessageArchiveState, skip_locked=True)
        ).all()
    )
    claimed: list[ArchiveClaim] = []
    for state, msg in rows:
        if state.state == ArchiveState.METADATA_SYNCED.value:
            apply_transition(state, ArchiveState.ARCHIVE_PENDING)
            if state.priority is None or state.priority > 0:
                state.priority = 1 if (msg.sort_time and now - msg.sort_time <= timedelta(days=recent_days)) else 2
        apply_transition(state, ArchiveState.ARCHIVE_IN_PROGRESS)
        state.claim_revision = _revision_of(state) + 1
        state.claimed_by = worker_id
        state.claimed_at = now
        state.updated_at = now
        claimed.append(
            ArchiveClaim(
                message_id=msg.id,
                owner=worker_id,
                revision=int(state.claim_revision),
                remote_id_snapshot=msg.remote_id or "",
            )
        )
    session.flush()
    return claimed


def reclaim_stale_archive_claims(
    session: Any,
    *,
    older_than: timedelta = timedelta(minutes=15),
    now: datetime | None = None,
    limit: int = 100,
) -> int:
    now = now or datetime.now(timezone.utc)
    rows = list(
        session.scalars(
            select(MessageArchiveState)
            .where(
                MessageArchiveState.state == ArchiveState.ARCHIVE_IN_PROGRESS.value,
                MessageArchiveState.claimed_at.is_not(None),
                MessageArchiveState.claimed_at < now - older_than,
            )
            .order_by(MessageArchiveState.claimed_at.asc())
            .with_for_update(skip_locked=True)
            .limit(max(1, int(limit)))
        ).all()
    )
    for st in rows:
        apply_transition(st, ArchiveState.ARCHIVE_PENDING)
        st.claimed_by = None
        st.claimed_at = None
        st.claim_revision = _revision_of(st) + 1
        st.updated_at = now
        suffix = "|reclaimed_stale_archive_claim"
        if suffix not in (st.last_error or ""):
            st.last_error = ((st.last_error or "") + suffix)[:2000]
    if rows:
        session.add(
            OutboxEvent(
                event_type=OutboxEventType.ARCHIVE_PROGRESS.value,
                payload={"message_ids": [str(st.message_id) for st in rows], "state": ArchiveState.ARCHIVE_PENDING.value},
            )
        )
    session.flush()
    return len(rows)


def resume_quota_paused_archives(
    session: Any = None,
    *,
    account_id: uuid.UUID | None = None,
    limit: int | None = None,
) -> int:
    def _do_resume(s: Any) -> int:
        stmt = (
            select(MessageArchiveState)
            .where(MessageArchiveState.state == ArchiveState.ARCHIVE_PAUSED_QUOTA.value)
            .order_by(MessageArchiveState.updated_at.asc())
        )
        if account_id is not None:
            stmt = stmt.join(Message, Message.id == MessageArchiveState.message_id).where(Message.account_id == account_id)
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = list(s.scalars(stmt.with_for_update(skip_locked=True)).all())
        now = datetime.now(timezone.utc)
        for st in rows:
            apply_transition(st, ArchiveState.ARCHIVE_PENDING)
            st.pause_reason = None
            st.claimed_by = None
            st.claimed_at = None
            st.updated_at = now
        if rows:
            mids = [st.message_id for st in rows]
            acc_ids = [account_id] if account_id is not None else list(
                s.scalars(select(Message.account_id).where(Message.id.in_(mids)).distinct()).all()
            )
            for aid in acc_ids:
                enqueue_job(
                    s,
                    job_type=JobType.ARCHIVE_MIME_BATCH.value,
                    execution_origin=ExecutionOrigin.BACKGROUND,
                    account_id=aid,
                    priority=50,
                    dedupe_key=f"archive_mime_batch:{aid}",
                )
            s.add(
                OutboxEvent(
                    event_type=OutboxEventType.ARCHIVE_PROGRESS.value,
                    account_id=account_id,
                    payload={
                        "resumed_from_quota": len(rows),
                        "message_ids": [str(st.message_id) for st in rows],
                        "state": ArchiveState.ARCHIVE_PENDING.value,
                    },
                )
            )
        return len(rows)

    if session is not None:
        count = _do_resume(session)
        session.flush()
        return count
    from mail_core.db.session import get_session_factory

    with get_session_factory()() as s:
        count = _do_resume(s)
        s.commit()
        return count


def maybe_resume_quota_paused_archives(
    session: Any = None,
    *,
    root: Path | None = None,
    account_id: uuid.UUID | None = None,
    limit: int = 100,
    soft_limit_bytes: int | None = None,
    hard_limit_bytes: int | None = None,
) -> int:
    r = root or blob_root()
    soft = soft_limit_bytes if soft_limit_bytes is not None else (
        int(os.environ["MAIL_CORE_BLOB_SOFT_BYTES"]) if os.environ.get("MAIL_CORE_BLOB_SOFT_BYTES") else None
    )
    hard = hard_limit_bytes if hard_limit_bytes is not None else (
        int(os.environ["MAIL_CORE_BLOB_HARD_BYTES"]) if os.environ.get("MAIL_CORE_BLOB_HARD_BYTES") else None
    )
    quota = check_quota(r, soft_limit_bytes=soft, hard_limit_bytes=hard)
    if not quota.soft_exceeded and not quota.hard_exceeded:
        return resume_quota_paused_archives(session, account_id=account_id, limit=limit)
    return 0


def _config_int(value: Any, *, name: str) -> int:
    try:
        return int(value.strip()) if isinstance(value, str) else int(value)
    except (TypeError, ValueError) as exc:
        raise _ArchiveConfigError(f"invalid archive config {name}={value!r}") from exc


def _resolve_archive_config(payload: dict) -> tuple[int, int, int | None, int | None]:
    cfg = get_config()
    limit = max(1, min(200, _config_int(payload.get("batch_size") or cfg.archive_batch_size, name="batch_size")))
    recent_days = _config_int(payload.get("recent_days") or cfg.archive_recent_days, name="recent_days")

    def _bytes(name: str, env_name: str) -> int | None:
        raw = payload.get(name)
        if raw is None:
            raw = os.environ.get(env_name)
        if raw is None or raw == "":
            return None
        return max(0, _config_int(raw, name=name))

    return limit, recent_days, _bytes("soft_limit_bytes", "MAIL_CORE_BLOB_SOFT_BYTES"), _bytes("hard_limit_bytes", "MAIL_CORE_BLOB_HARD_BYTES")


def _hydrate_hot_body_on_quota_pause(
    Session: Any,
    *,
    target_msg_id: uuid.UUID,
    store: CredentialStore | None,
    traffic_class: TrafficClass,
) -> bool:
    """Boundary #8: Fetch and cache purified reading body in MessageBody(is_hot_only=True) without writing cold blobs."""
    with Session() as session:
        msg = session.get(Message, target_msg_id)
        if msg is None or not msg.remote_id or not msg.remote_id.strip():
            return False
        existing_body = session.get(MessageBody, target_msg_id)
        if existing_body is not None and (existing_body.text_html or existing_body.text_plain):
            return True
        acc = session.get(Account, msg.account_id)
        if acc is None:
            return False
        remote_id = msg.remote_id
        snap = Account(
            id=acc.id,
            email=acc.email,
            provider=acc.provider,
            credential_ref=acc.credential_ref,
            config=dict(acc.config or {}),
        )
    provider = None
    try:
        provider = build_provider(snap, store or get_credential_store(), traffic_class=traffic_class)
        if hasattr(provider, "open_session"):
            provider.open_session()
        mime = provider.fetch_mime(remote_id)
    except Exception as exc:
        log.warning("foreground hot-body fallback failed for %s: %s", target_msg_id, safe_error(exc))
        return False
    finally:
        if provider is not None and hasattr(provider, "close_session"):
            try:
                provider.close_session()
            except Exception:
                pass

    with Session() as session:
        msg_row = session.get(Message, target_msg_id)
        if msg_row is None:
            return False
        ingest_inline_mime(session, message=msg_row, mime_bytes=mime)
        session.add(
            OutboxEvent(
                event_type=OutboxEventType.MESSAGE_UPSERTED.value,
                account_id=msg_row.account_id,
                payload={"message_id": str(target_msg_id), "hot_body_ready": True},
            )
        )
        session.commit()
    return True


def run_archive_batch(
    *,
    account_id: uuid.UUID | None,
    worker_id: str,
    store: CredentialStore | None = None,
    payload: dict | None = None,
    traffic_class: TrafficClass | None = None,
) -> dict:
    payload = payload or {}
    if traffic_class is None:
        traffic_class = traffic_class_for_job(JobType.ARCHIVE_MIME_BATCH.value, payload=payload)
    try:
        limit, recent_days, soft_i, hard_i = _resolve_archive_config(payload)
    except _ArchiveConfigError as exc:
        return {"status": "config_error", "error": str(exc)}

    root = blob_root()
    blob_store = BlobStore(root)
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    target_msg_id: uuid.UUID | None = None
    if payload.get("message_id"):
        try:
            target_msg_id = uuid.UUID(str(payload["message_id"]))
        except (ValueError, TypeError):
            pass

    quota = check_quota(root, soft_limit_bytes=soft_i, hard_limit_bytes=hard_i)
    current_used_bytes = quota.used_bytes
    if quota.hard_exceeded or quota.soft_exceeded:
        hot_hydrated = False
        if target_msg_id is not None and traffic_class == TrafficClass.FOREGROUND:
            hot_hydrated = _hydrate_hot_body_on_quota_pause(
                Session, target_msg_id=target_msg_id, store=store, traffic_class=traffic_class
            )
        with Session() as session:
            event_payload: dict[str, Any] = {
                "used_bytes": quota.used_bytes,
                "soft_limit_bytes": soft_i,
                "hard_limit_bytes": hard_i,
                "soft_exceeded": quota.soft_exceeded,
                "hard_exceeded": quota.hard_exceeded,
                "hot_body_ready": hot_hydrated,
            }
            if target_msg_id is not None:
                state = session.get(MessageArchiveState, target_msg_id)
                if state is not None and state.state in (ArchiveState.METADATA_SYNCED.value, ArchiveState.ARCHIVE_PENDING.value):
                    if state.state == ArchiveState.METADATA_SYNCED.value:
                        apply_transition(state, ArchiveState.ARCHIVE_PENDING)
                    apply_transition(state, ArchiveState.ARCHIVE_PAUSED_QUOTA)
                    state.pause_reason = "quota"
                    state.claimed_by = None
                    state.claimed_at = None
                    state.updated_at = datetime.now(timezone.utc)
                event_payload.update(message_id=str(target_msg_id), state=ArchiveState.ARCHIVE_PAUSED_QUOTA.value)
            session.add(
                OutboxEvent(
                    event_type=OutboxEventType.ARCHIVE_PAUSED_QUOTA.value,
                    account_id=account_id,
                    payload=event_payload,
                )
            )
            session.commit()
        return {"status": "paused_quota", "used_bytes": quota.used_bytes, "hot_body_ready": hot_hydrated}

    resume_quota_paused_archives(account_id=account_id, limit=limit)

    with Session() as session:
        raw_claims = claim_archive_batch(
            session,
            account_id=account_id,
            worker_id=worker_id,
            limit=limit,
            recent_days=recent_days,
            target_message_id=target_msg_id,
        )
        claims: list[ArchiveClaim] = []
        account_by_message: dict[uuid.UUID, uuid.UUID] = {}
        for item in raw_claims:
            if isinstance(item, ArchiveClaim):
                claim = item
            else:
                bare_id = item if isinstance(item, uuid.UUID) else uuid.UUID(str(item))
                bare_msg = session.get(Message, bare_id)
                bare_st = session.get(MessageArchiveState, bare_id)
                if bare_msg is None or bare_st is None:
                    continue
                claim = ArchiveClaim(bare_id, worker_id, _revision_of(bare_st), bare_msg.remote_id or "")
            msg = session.get(Message, claim.message_id)
            if msg is None or not msg.remote_id or not msg.remote_id.strip():
                continue
            claims.append(claim)
            account_by_message[claim.message_id] = msg.account_id
        if claims:
            claimed_ids = [c.message_id for c in claims]
            status_payload: dict[str, Any] = {
                "message_ids": [str(mid) for mid in claimed_ids],
                "state": ArchiveState.ARCHIVE_IN_PROGRESS.value,
            }
            if target_msg_id is not None and target_msg_id in claimed_ids:
                status_payload["message_id"] = str(target_msg_id)
            session.add(
                OutboxEvent(event_type=OutboxEventType.ARCHIVE_PROGRESS.value, account_id=account_id, payload=status_payload)
            )
        session.commit()

    completed = failed = 0
    auth_failure: StructuredFailure | None = None
    provider_cache: dict[uuid.UUID, Any] = {}
    done_ids: set[uuid.UUID] = set()

    def _close_providers() -> None:
        for p in provider_cache.values():
            if hasattr(p, "close_session"):
                try:
                    p.close_session()
                except Exception:
                    pass

    def _active_claims() -> list[ArchiveClaim]:
        return [c for c in claims if c.message_id not in done_ids]

    def _heartbeat_active() -> set[uuid.UUID]:
        active = _active_claims()
        if not active:
            return set()
        with Session() as hb_session:
            alive = heartbeat_archive_claims(hb_session, active)
            hb_session.commit()
        return {c.message_id for c in alive}

    def _release_res(res_id: uuid.UUID | None) -> None:
        if res_id is not None:
            with Session() as s_clean:
                release_quota_reservation(s_clean, res_id)
                s_clean.commit()

    def _settle_auth_failure(failure_account_id: uuid.UUID, exc: Exception) -> None:
        nonlocal failed, auth_failure
        auth_failure = StructuredFailure.from_exception(exc)
        affected = [c for c in _active_claims() if account_by_message.get(c.message_id) == failure_account_id]
        with Session() as session:
            mark_credential_invalid(session, failure_account_id)
            failed += settle_archive_claims(session, affected, "provider_error", error=exc, account_id=account_id)
            session.commit()
        done_ids.update(c.message_id for c in affected)
        unaffected = [c for c in _active_claims() if account_by_message.get(c.message_id) != failure_account_id]
        if unaffected:
            with Session() as session:
                settle_archive_claims(session, unaffected, "release", account_id=account_id)
                session.commit()
            done_ids.update(c.message_id for c in unaffected)
        _close_providers()

    for claim in claims:
        mid = claim.message_id
        if mid in done_ids:
            continue
        if mid not in _heartbeat_active():
            done_ids.add(mid)
            continue
        if (soft_i is not None and current_used_bytes >= soft_i) or (hard_i is not None and current_used_bytes >= hard_i):
            with Session() as session:
                settle_archive_claims(session, _active_claims(), "quota", account_id=account_id)
                session.commit()
            _close_providers()
            return {"status": "paused_quota", "completed": completed, "failed": failed, "used_bytes": current_used_bytes}

        msg_account_id = account_by_message.get(mid)
        if msg_account_id is None:
            done_ids.add(mid)
            continue

        if msg_account_id not in provider_cache:
            try:
                with Session() as session:
                    acc = session.get(Account, msg_account_id)
                    if acc is None:
                        raise _AccountGoneError(msg_account_id)
                    snap = Account(
                        id=acc.id,
                        email=acc.email,
                        provider=acc.provider,
                        credential_ref=acc.credential_ref,
                        config=dict(acc.config or {}),
                    )
                p = build_provider(snap, store or get_credential_store(), traffic_class=traffic_class)
                if hasattr(p, "open_session"):
                    try:
                        p.open_session()
                    except Exception:
                        if hasattr(p, "close_session"):
                            try:
                                p.close_session()
                            except Exception:
                                pass
                        raise
                provider_cache[msg_account_id] = p
            except _AccountGoneError:
                affected = [c for c in _active_claims() if account_by_message.get(c.message_id) == msg_account_id]
                with Session() as session:
                    settle_archive_claims(session, affected, "release", account_id=account_id)
                    session.commit()
                done_ids.update(c.message_id for c in affected)
                continue
            except Exception as exc:
                if isinstance(exc, CAPACITY_ERRORS):
                    with Session() as session:
                        applied = settle_archive_claims(session, _active_claims(), "capacity", account_id=account_id)
                        session.commit()
                    _close_providers()
                    return {"status": "capacity_unavailable", "completed": completed, "failed": failed, "deferred": applied, "used_bytes": current_used_bytes}
                if StructuredFailure.from_exception(exc).domain is FailureDomain.AUTH:
                    _settle_auth_failure(msg_account_id, exc)
                    break
                affected = [c for c in _active_claims() if account_by_message.get(c.message_id) == msg_account_id]
                with Session() as session:
                    failed += settle_archive_claims(session, affected, "provider_error", error=exc, account_id=account_id)
                    session.commit()
                done_ids.update(c.message_id for c in affected)
                continue

        try:
            mime = provider_cache[msg_account_id].fetch_mime(claim.remote_id_snapshot)
        except Exception as exc:
            if isinstance(exc, CAPACITY_ERRORS):
                with Session() as session:
                    applied = settle_archive_claims(session, _active_claims(), "capacity", account_id=account_id)
                    session.commit()
                _close_providers()
                return {"status": "capacity_unavailable", "completed": completed, "failed": failed, "deferred": applied, "used_bytes": current_used_bytes}
            if StructuredFailure.from_exception(exc).domain is FailureDomain.AUTH:
                _settle_auth_failure(msg_account_id, exc)
                break
            with Session() as session:
                failed += settle_archive_claims(session, [claim], "provider_error", error=exc, account_id=account_id)
                session.commit()
            done_ids.add(mid)
            continue

        if mid not in _heartbeat_active():
            done_ids.add(mid)
            continue

        try:
            plain_text, html_text, parsed_attachments = parse_mime_content(mime)
            parse_err = None
        except MimeParseError as parse_exc:
            plain_text = parse_exc.partial_plain
            html_text = parse_exc.partial_html
            parsed_attachments = parse_exc.attachments
            parse_err = str(parse_exc)[:2000]
        except Exception as parse_exc:
            plain_text, html_text, parsed_attachments, parse_err = None, None, [], safe_error(parse_exc)[:2000]

        mime_digest = hashlib.sha256(mime).hexdigest()
        att_digests = [hashlib.sha256(att["data"]).hexdigest() for att in parsed_attachments]
        needed_bytes = 0 if blob_store.exists(mime_digest) else estimate_encrypted_size(len(mime))
        res_id = None
        if needed_bytes > 0:
            with Session() as s_res:
                try:
                    res_id = reserve_quota(
                        s_res,
                        root=root,
                        needed_bytes=needed_bytes,
                        worker_id=worker_id,
                        message_id=mid,
                        hard_limit_bytes=hard_i,
                    )
                except QuotaExceededError:
                    res_id = None
                if res_id is None:
                    if target_msg_id == mid and traffic_class == TrafficClass.FOREGROUND:
                        msg_hot = s_res.get(Message, mid)
                        if msg_hot is not None:
                            _upsert_parsed_body_and_index(
                                s_res,
                                msg_record=msg_hot,
                                plain_text=plain_text,
                                html_text=html_text,
                                parse_err=parse_err,
                                is_hot_only=True,
                                mime_bytes=mime,
                            )
                    settle_archive_claims(s_res, _active_claims(), "quota", account_id=account_id)
                    s_res.commit()
                    _close_providers()
                    return {"status": "paused_quota", "completed": completed, "failed": failed, "used_bytes": current_used_bytes}
                s_res.commit()

        publish_outcome = "completed"
        storage_error: Exception | None = None
        with Session() as session:
            try:
                _lock_archive_rows(session, claim, lock_message=True)
                msg_record, st, claim_ok = _claim_is_current(session, claim)
                if not claim_ok or msg_record is None or st is None:
                    session.rollback()
                    _release_res(res_id)
                    done_ids.add(mid)
                    continue
                if res_id is not None:
                    release_quota_reservation(session, res_id)
                for digest in sorted({mime_digest, *att_digests}):
                    acquire_blob_digest_lock(session, digest)

                mime_existed = blob_store.exists(mime_digest)
                write = blob_store.put(mime)
                if not mime_existed:
                    current_used_bytes += write.size_bytes
                blob = session.scalar(
                    select(MessageBlob).where(
                        MessageBlob.content_sha256 == write.content_sha256,
                        MessageBlob.key_version == write.key_version,
                    )
                )
                if blob is None:
                    blob = MessageBlob(
                        content_sha256=write.content_sha256,
                        key_version=write.key_version,
                        size_bytes=write.size_bytes,
                        storage_path=write.storage_path,
                        ref_count=0,
                    )
                    session.add(blob)
                    session.flush()
                if session.get(MessageBlobLink, mid) is None:
                    session.add(MessageBlobLink(message_id=mid, blob_id=blob.id))
                    blob.ref_count = int(blob.ref_count) + 1
                    blob.gc_eligible_at = None

                _upsert_parsed_body_and_index(
                    session,
                    msg_record=msg_record,
                    plain_text=plain_text,
                    html_text=html_text,
                    parse_err=parse_err,
                    is_hot_only=False,
                    mime_bytes=mime,
                )

                if parsed_attachments:
                    msg_record.has_attachments = True
                    existing_atts = {
                        att.part_id: att
                        for att in session.scalars(select(Attachment).where(Attachment.message_id == mid)).all()
                        if att.part_id
                    }
                    for att_info, att_digest in zip(parsed_attachments, att_digests):
                        pid = str(att_info["part_id"])
                        att_data = att_info["data"]
                        att_needed = 0 if blob_store.exists(att_digest) else estimate_encrypted_size(len(att_data))
                        att_res_id = None
                        if att_needed > 0:
                            att_res_id = reserve_quota(
                                session,
                                root=root,
                                needed_bytes=att_needed,
                                worker_id=worker_id,
                                message_id=mid,
                                hard_limit_bytes=hard_i,
                            )
                            if att_res_id is None:
                                raise QuotaExceededError(f"attachment quota exceeded for message {mid}")
                        try:
                            att_existed = blob_store.exists(att_digest)
                            att_write = blob_store.put(att_data)
                            if not att_existed:
                                current_used_bytes += att_write.size_bytes
                            att_blob = session.scalar(
                                select(MessageBlob).where(
                                    MessageBlob.content_sha256 == att_write.content_sha256,
                                    MessageBlob.key_version == att_write.key_version,
                                )
                            )
                            if att_blob is None:
                                att_blob = MessageBlob(
                                    content_sha256=att_write.content_sha256,
                                    key_version=att_write.key_version,
                                    size_bytes=att_write.size_bytes,
                                    storage_path=att_write.storage_path,
                                    ref_count=0,
                                )
                                session.add(att_blob)
                                session.flush()
                            if pid in existing_atts:
                                attachment = existing_atts[pid]
                                if attachment.blob_id != att_blob.id:
                                    old_blob_id = attachment.blob_id
                                    attachment.blob_id = att_blob.id
                                    att_blob.ref_count = int(att_blob.ref_count) + 1
                                    att_blob.gc_eligible_at = None
                                    if old_blob_id is not None:
                                        old_blob = session.get(MessageBlob, old_blob_id)
                                        if old_blob is not None and old_blob.id != att_blob.id:
                                            old_blob.ref_count = max(0, int(old_blob.ref_count) - 1)
                                            if old_blob.ref_count == 0 and old_blob.gc_eligible_at is None:
                                                old_blob.gc_eligible_at = datetime.now(timezone.utc)
                                attachment.filename = att_info["filename"]
                                attachment.content_type = att_info["content_type"]
                                attachment.size_bytes = att_info["size_bytes"]
                                attachment.content_id = att_info["content_id"]
                                attachment.is_inline = att_info["is_inline"]
                            else:
                                session.add(
                                    Attachment(
                                        message_id=mid,
                                        part_id=pid,
                                        blob_id=att_blob.id,
                                        filename=att_info["filename"],
                                        content_type=att_info["content_type"],
                                        size_bytes=att_info["size_bytes"],
                                        content_id=att_info["content_id"],
                                        is_inline=att_info["is_inline"],
                                    )
                                )
                                att_blob.ref_count = int(att_blob.ref_count) + 1
                                att_blob.gc_eligible_at = None
                                existing_atts[pid] = att_blob
                        finally:
                            if att_res_id is not None:
                                release_quota_reservation(session, att_res_id)

                apply_transition(st, ArchiveState.ARCHIVE_COMPLETE)
                st.claimed_by = None
                st.claimed_at = None
                st.last_error = None
                st.pause_reason = None
                st.updated_at = datetime.now(timezone.utc)
                session.add(
                    OutboxEvent(
                        event_type=OutboxEventType.ARCHIVE_PROGRESS.value,
                        account_id=account_id,
                        payload={
                            "message_id": str(mid),
                            "message_ids": [str(mid)],
                            "state": ArchiveState.ARCHIVE_COMPLETE.value,
                            "has_error": False,
                        },
                    )
                )
                record_message_stats_rows(session, 1)
                session.commit()
                completed += 1
            except QuotaExceededError:
                session.rollback()
                publish_outcome = "quota"
            except Exception as store_exc:
                session.rollback()
                publish_outcome = "storage_error"
                storage_error = store_exc

        if publish_outcome == "quota":
            _release_res(res_id)
            with Session() as s_pause:
                if target_msg_id == mid and traffic_class == TrafficClass.FOREGROUND:
                    msg_hot = s_pause.get(Message, mid)
                    if msg_hot is not None:
                        _upsert_parsed_body_and_index(
                            s_pause,
                            msg_record=msg_hot,
                            plain_text=plain_text,
                            html_text=html_text,
                            parse_err=parse_err,
                            is_hot_only=True,
                            mime_bytes=mime,
                        )
                settle_archive_claims(s_pause, _active_claims(), "quota", account_id=account_id)
                s_pause.commit()
            _close_providers()
            return {"status": "paused_quota", "completed": completed, "failed": failed, "used_bytes": current_used_bytes}
        if publish_outcome == "storage_error":
            _release_res(res_id)
            with Session() as s_err:
                failed += settle_archive_claims(s_err, [claim], "storage_error", error=storage_error, account_id=account_id)
                s_err.commit()
        done_ids.add(mid)

    _close_providers()
    if auth_failure is not None:
        return {
            "status": "provider_error",
            "failure_code": auth_failure.domain.value,
            "failure": auth_failure.to_dict(),
            "error": auth_failure.format(),
            "completed": completed,
            "failed": failed,
            "claimed": len(claims),
        }

    if completed or failed > 0:
        with Session() as session:
            session.add(
                OutboxEvent(
                    event_type=OutboxEventType.ARCHIVE_PROGRESS.value,
                    account_id=account_id,
                    payload={"completed": completed, "failed": failed, "message_ids": [str(c.message_id) for c in claims]},
                )
            )
            if not target_msg_id:
                enqueue_job(
                    session,
                    job_type=JobType.ARCHIVE_MIME_BATCH.value,
                    execution_origin=ExecutionOrigin.BACKGROUND,
                    account_id=account_id,
                    payload={
                        "batch_size": limit,
                        "recent_days": recent_days,
                        "soft_limit_bytes": soft_i,
                        "hard_limit_bytes": hard_i,
                    },
                    priority=60,
                    run_after=None if completed else datetime.now(timezone.utc) + timedelta(seconds=30),
                )
            session.commit()

    return {"status": "ok", "completed": completed, "failed": failed, "claimed": len(claims)}
