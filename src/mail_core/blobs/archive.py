"""MIME parsing and one-step streaming archive (t0243).

Regular new mail is archived inline during delta sync: fetch_mime -> encrypt
to BlobStore -> parse/store body+attachments+search, all on the coordinator
thread for that account, setting Message.archive_state='archive_complete'.
Large/quota-blocked/failed messages stay in metadata_synced/archive_pending
and are completed by run_archive_batch (sync-body or background retry).
Parse failures keep the raw blob and expose MessageBody.parse_error.
"""

from __future__ import annotations

import email
import email.errors
import email.utils
import hashlib
import logging
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.policy import default as default_policy
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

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
from mail_core.mail.domain.archive import transition_archive_state
from mail_core.mail.domain.enums import (
    ArchiveState,
    ExecutionOrigin,
    JobType,
    OutboxEventType,
)
from mail_core.mail.domain.failures import FailureDomain, StructuredFailure
from mail_core.mail.domain.html_text import html_to_text
from mail_core.mail.storage.models import (
    Account,
    Attachment,
    Message,
    MessageBlob,
    MessageBody,
)
from mail_core.providers.connection_slots import (
    CAPACITY_ERRORS,
    TrafficClass,
    traffic_class_for_job,
)
from mail_core.providers.factory import build_provider
from mail_core.realtime.events import emit_event
from mail_core.security.credentials import CredentialStore, get_credential_store
from mail_core.security.redact import safe_error
from mail_core.sync.jobs import enqueue_job

log = logging.getLogger("mail_core.blobs.archive")
DEFAULT_RECENT_DAYS = 30
DEFAULT_BATCH = 20
MAX_MIME_BYTES = 50 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
_CHARSET_FALLBACKS = ("utf-8", "gb18030", "big5", "windows-1252", "latin-1")
_BG_COLOR_RE = re.compile(
    r"(?:background(?:-color)?|bgcolor)\s*(?:=|:)\s*['\"]?\s*(#[0-9a-fA-F]{3,6}|rgb\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\)|black|white)",
    re.IGNORECASE,
)
# In-progress markers owned by the coordinator (message_id -> account_id).
_in_progress: set[uuid.UUID] = set()
_in_progress_lock = __import__("threading").Lock()


def is_archive_in_progress(message_id: uuid.UUID) -> bool:
    with _in_progress_lock:
        return message_id in _in_progress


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


def blob_root() -> Path:
    return Path(os.environ.get("MAIL_CORE_BLOB_ROOT", "[REDACTED]mail-core-blobs"))


def _html_to_text(html: str) -> str:
    return html_to_text(html)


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
    if re.search(
        r"color-scheme\s*:\s*only\s+dark|color-scheme\s*:\s*dark\b",
        head_sample,
        re.IGNORECASE,
    ):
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
        if len(token) == 4:
            rgb = (int(token[1] * 2, 16), int(token[2] * 2, 16), int(token[3] * 2, 16))
        elif len(token) == 7:
            rgb = (int(token[1:3], 16), int(token[3:5], 16), int(token[5:7], 16))
    elif token.startswith("rgb("):
        nums = [int(n) for n in re.findall(r"\d+", token)[:3]]
        if len(nums) == 3:
            rgb = (nums[0], nums[1], nums[2])
    if rgb is None:
        return None
    luminance = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255.0
    return "dark" if luminance < 0.32 else "light"


def _decode_bytes_with_fallbacks(
    raw_payload: bytes, declared_charset: str | None
) -> str:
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


def parse_mime_content(
    mime_bytes: bytes,
) -> tuple[str | None, str | None, list[dict[str, Any]]]:
    cfg = get_config()
    if len(mime_bytes) > cfg.max_mime_bytes:
        raise MimeParseError(
            "mime",
            f"mime_size_exceeded: {len(mime_bytes)} bytes > limit {cfg.max_mime_bytes}",
        )
    attachment_limit = cfg.max_attachment_bytes
    first_error: MimeParseError | None = None

    def _record_error(stage: str, detail: str) -> None:
        nonlocal first_error
        if first_error is None:
            first_error = MimeParseError(stage, detail)

    try:
        msg = email.message_from_bytes(mime_bytes, policy=default_policy)
    except Exception as exc:
        raise MimeParseError(
            "header", f"header_parse_failed: {safe_error(exc)}"
        ) from exc
    for defect in getattr(msg, "defects", ()):
        if isinstance(
            defect,
            (
                email.errors.HeaderDefect,
                email.errors.CharsetError,
                email.errors.UndecodableBytesDefect,
            ),
        ):
            _record_error("header", f"header_defect: {type(defect).__name__}")
    for header_name, header_value in msg.items():
        for defect in getattr(header_value, "defects", ()):
            if isinstance(
                defect, (email.errors.UndecodableBytesDefect, email.errors.CharsetError)
            ):
                _record_error(
                    "header", f"header_defect in {header_name}: {type(defect).__name__}"
                )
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
            _record_error(
                "attachment", f"attachment_filename_failed: {safe_error(exc)}"
            )
            disposition, filename = (None, None)
        for hdr_name in ("Content-Disposition", "Content-Type"):
            hdr = part.get(hdr_name)
            for d in getattr(hdr, "defects", ()):
                if isinstance(
                    d, (email.errors.UndecodableBytesDefect, email.errors.CharsetError)
                ):
                    _record_error(
                        "attachment", f"attachment_filename_failed: {type(d).__name__}"
                    )
        content_id_raw = part.get("Content-ID")
        content_id = content_id_raw.strip("<>") if content_id_raw else None
        content_type = part.get_content_type() or "application/octet-stream"
        is_attachment = disposition == "attachment" or filename is not None
        is_inline_asset = (
            disposition == "inline"
            and (content_id is not None or not content_type.startswith("text/"))
        ) or (
            not disposition
            and (not filename)
            and (not content_type.startswith("text/"))
        )
        if is_attachment or is_inline_asset:
            part_index += 1
            try:
                raw_probe = part.get_payload()
                if (
                    isinstance(raw_probe, str)
                    and len(raw_probe) * 3 // 4 > attachment_limit
                ):
                    _record_error(
                        "attachment",
                        f"attachment_size_exceeded: encoded {len(raw_probe)} chars > limit {attachment_limit} bytes",
                    )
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
                    _record_error(
                        "attachment",
                        f"attachment_size_exceeded: {len(payload)} bytes > limit {attachment_limit} bytes",
                    )
                    continue
                clean_name = Path(filename).name if filename else ""
                if not clean_name and part.get_param("name"):
                    clean_name = Path(str(part.get_param("name"))).name
                if not clean_name:
                    clean_name = (
                        f"inline_{content_id}"
                        if content_id
                        else f"attachment_{part_index}.bin"
                    )
                attachments.append(
                    {
                        "part_id": str(part_index),
                        "filename": clean_name[:512],
                        "content_type": content_type[:255],
                        "size_bytes": len(payload),
                        "content_id": content_id[:255] if content_id else None,
                        "is_inline": disposition == "inline" or (disposition != "attachment" and bool(content_id)),
                        "data": payload,
                    }
                )
            except Exception as att_exc:
                _record_error(
                    "attachment", f"attachment_part_failed: {safe_error(att_exc)}"
                )
            continue
        for defect in getattr(part, "defects", ()):
            if isinstance(
                defect, (email.errors.UndecodableBytesDefect, email.errors.CharsetError)
            ):
                _record_error("body", f"body_defect: {type(defect).__name__}")
        content: str | None = None
        try:
            content = part.get_content(errors="strict")
        except Exception as body_exc:
            _record_error("body", f"body_decode_failed: {safe_error(body_exc)}")
            raw_payload = part.get_payload(decode=True)
            if isinstance(raw_payload, bytes):
                content = _decode_bytes_with_fallbacks(
                    raw_payload, part.get_param("charset")
                )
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
    return (text_plain, text_html, attachments)


def _upsert_parsed_body_and_index(
    session: Any,
    *,
    msg_record: Message,
    plain_text: str | None,
    html_text: str | None,
    parse_err: str | None,
    mime_bytes: bytes | None = None,
) -> None:
    now = datetime.now(timezone.utc)
    from mail_core.mail.domain.reply_links import relation
    link = relation(mime_bytes, msg_record.internet_message_id) if mime_bytes else None
    color_hint = classify_html_color_scheme(html_text)
    body = session.get(MessageBody, msg_record.id)
    if body is None:
        session.add(
            MessageBody(
                message_id=msg_record.id,
                reply_link=link,
                text_plain=plain_text,
                text_html=html_text,
                parse_error=parse_err,
                color_scheme_hint=color_hint,
                updated_at=now,
            )
        )
    else:
        body.reply_link = link
        body.text_plain = plain_text
        body.text_html = html_text
        body.parse_error = parse_err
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
            log.warning(
                "header backfill failed for message %s: %s",
                msg_record.id,
                safe_error(exc),
            )
    preview = extract_preview_text(plain_text, html_text, msg_record.snippet)
    if preview and msg_record.preview_text != preview:
        msg_record.preview_text = preview
    session.flush()
    search_text = plain_text or (_html_to_text(html_text) if html_text else "")
    if search_text:
        from mail_core.search.index import upsert_message_search

        upsert_message_search(session, message_id=msg_record.id, body_text=search_text)


def _safe_parse_mime(mime_bytes: bytes):
    try:
        p, h, a = parse_mime_content(mime_bytes)
        return (p, h, a, None)
    except MimeParseError as exc:
        return (exc.partial_plain, exc.partial_html, exc.attachments, str(exc)[:2000])
    except Exception as exc:
        return (None, None, [], safe_error(exc)[:2000])


def _decrement_blob_ref(session: Session, blob_id: uuid.UUID | None) -> None:
    if blob_id is None:
        return
    blob = session.get(MessageBlob, blob_id)
    if blob is None:
        return
    blob.ref_count = max(0, int(blob.ref_count or 0) - 1)
    if blob.ref_count == 0 and blob.gc_eligible_at is None:
        blob.gc_eligible_at = datetime.now(timezone.utc)


def _store_blob_locked(session: Session, store: BlobStore, data: bytes) -> MessageBlob:
    write = store.put(data)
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
    return blob


def archive_message_mime(
    session: Session,
    *,
    message: Message,
    mime_bytes: bytes,
    store: BlobStore | None = None,
    hard_limit_bytes: int | None = None,
    root: Path | None = None,
) -> bool:
    """One-step archive of already-fetched MIME into blobs+body+attachments+search.

    Returns True when the message reached archive_complete. On quota block the
    parsed body is still stored (readable) and the message is parked in
    archive_paused_quota for later completion; the raw blob is not written.
    """
    if not mime_bytes:
        return False
    root = root or blob_root()
    blob_store = store or BlobStore(root)
    plain_text, html_text, parsed_attachments, parse_err = _safe_parse_mime(mime_bytes)
    if parse_err:
        log.warning("archive parse error message_id=%s %s", message.id, parse_err)
    mime_digest = hashlib.sha256(mime_bytes).hexdigest()
    needed = (
        0
        if blob_store.exists(mime_digest)
        else estimate_encrypted_size(len(mime_bytes))
    )
    att_digests = [
        hashlib.sha256(att["data"]).hexdigest() for att in parsed_attachments
    ]
    for att, digest in zip(parsed_attachments, att_digests):
        if not blob_store.exists(digest):
            needed += estimate_encrypted_size(len(att["data"]))
    reservation_id = None
    if needed > 0:
        try:
            reservation_id = reserve_quota(
                session,
                root=root,
                needed_bytes=needed,
                worker_id="inline-archive",
                message_id=message.id,
                hard_limit_bytes=hard_limit_bytes,
            )
        except QuotaExceededError:
            reservation_id = None
            _upsert_parsed_body_and_index(
                session,
                msg_record=message,
                plain_text=plain_text,
                html_text=html_text,
                parse_err=parse_err,
                mime_bytes=mime_bytes,
            )
            message.has_attachments = (
                bool(parsed_attachments) or message.has_attachments
            )
            message.archive_state = transition_archive_state(
                message.archive_state, ArchiveState.ARCHIVE_PAUSED_QUOTA
            )
            message.archive_error = "quota exceeded"
            session.flush()
            return False
    try:
        for digest in sorted({mime_digest, *att_digests}):
            acquire_blob_digest_lock(session, digest)
        mime_blob = _store_blob_locked(session, blob_store, mime_bytes)
        if message.raw_blob_id != mime_blob.id:
            _decrement_blob_ref(session, message.raw_blob_id)
            message.raw_blob_id = mime_blob.id
            mime_blob.ref_count = int(mime_blob.ref_count or 0) + 1
            mime_blob.gc_eligible_at = None
        _upsert_parsed_body_and_index(
            session,
            msg_record=message,
            plain_text=plain_text,
            html_text=html_text,
            parse_err=parse_err,
            mime_bytes=mime_bytes,
        )
        if parsed_attachments:
            message.has_attachments = True
            existing_atts = {
                att.part_id: att
                for att in session.scalars(
                    select(Attachment).where(Attachment.message_id == message.id)
                ).all()
                if att.part_id
            }
            for att_info, att_digest in zip(parsed_attachments, att_digests):
                pid = str(att_info["part_id"])
                att_blob = _store_blob_locked(session, blob_store, att_info["data"])
                if pid in existing_atts:
                    attachment = existing_atts[pid]
                    if attachment.blob_id != att_blob.id:
                        _decrement_blob_ref(session, attachment.blob_id)
                        attachment.blob_id = att_blob.id
                        att_blob.ref_count = int(att_blob.ref_count or 0) + 1
                        att_blob.gc_eligible_at = None
                    attachment.filename = att_info["filename"]
                    attachment.content_type = att_info["content_type"]
                    attachment.size_bytes = att_info["size_bytes"]
                    attachment.content_id = att_info["content_id"]
                    attachment.is_inline = att_info["is_inline"]
                else:
                    att_row = Attachment(
                        message_id=message.id,
                        part_id=pid,
                        blob_id=att_blob.id,
                        filename=att_info["filename"],
                        content_type=att_info["content_type"],
                        size_bytes=att_info["size_bytes"],
                        content_id=att_info["content_id"],
                        is_inline=att_info["is_inline"],
                    )
                    session.add(att_row)
                    existing_atts[pid] = att_row
                    att_blob.ref_count = int(att_blob.ref_count or 0) + 1
                    att_blob.gc_eligible_at = None
        message.archive_state = transition_archive_state(
            message.archive_state, ArchiveState.ARCHIVE_COMPLETE
        )
        message.archive_error = None
        emit_event(
            session,
            OutboxEventType.ARCHIVE_PROGRESS.value,
            account_id=message.account_id,
            payload={
                "message_id": str(message.id),
                "message_ids": [str(message.id)],
                "state": ArchiveState.ARCHIVE_COMPLETE.value,
                "has_error": False,
            },
        )
        session.flush()
        return True
    finally:
        if reservation_id is not None:
            release_quota_reservation(session, reservation_id)


@dataclass(frozen=True)
class ArchiveClaim:
    """Legacy claim shape retained for test compatibility; unused by the coordinator."""

    message_id: uuid.UUID
    owner: str
    revision: int
    remote_id_snapshot: str


def resume_quota_paused_archives(
    session: Session | None = None,
    *,
    account_id: uuid.UUID | None = None,
    limit: int | None = None,
) -> int:
    def _do_resume(s: Session) -> int:
        stmt = select(Message).where(
            Message.archive_state == ArchiveState.ARCHIVE_PAUSED_QUOTA.value
        )
        if account_id is not None:
            stmt = stmt.where(Message.account_id == account_id)
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = list(s.scalars(stmt).all())
        affected_accounts: set[uuid.UUID] = set()
        for msg in rows:
            msg.archive_state = transition_archive_state(
                msg.archive_state, ArchiveState.ARCHIVE_PENDING
            )
            msg.archive_error = None
            affected_accounts.add(msg.account_id)
        for aid in affected_accounts:
            enqueue_job(
                s,
                job_type=JobType.ARCHIVE_MIME_BATCH.value,
                execution_origin=ExecutionOrigin.BACKGROUND,
                account_id=aid,
                priority=50,
                dedupe_key=f"archive_mime_batch:{aid}",
            )
        if rows:
            emit_event(
                s,
                OutboxEventType.ARCHIVE_PROGRESS.value,
                account_id=account_id,
                payload={
                    "resumed_from_quota": len(rows),
                    "message_ids": [str(m.id) for m in rows],
                    "state": ArchiveState.ARCHIVE_PENDING.value,
                },
            )
        s.flush()
        return len(rows)

    if session is not None:
        return _do_resume(session)
    from mail_core.db.session import get_session_factory

    with get_session_factory()() as s:
        count = _do_resume(s)
        s.commit()
        return count


def maybe_resume_quota_paused_archives(
    session: Session | None = None,
    *,
    root: Path | None = None,
    account_id: uuid.UUID | None = None,
    limit: int = 100,
    soft_limit_bytes: int | None = None,
    hard_limit_bytes: int | None = None,
) -> int:
    r = root or blob_root()
    soft = (
        soft_limit_bytes
        if soft_limit_bytes is not None
        else int(os.environ["MAIL_CORE_BLOB_SOFT_BYTES"])
        if os.environ.get("MAIL_CORE_BLOB_SOFT_BYTES")
        else None
    )
    hard = (
        hard_limit_bytes
        if hard_limit_bytes is not None
        else int(os.environ["MAIL_CORE_BLOB_HARD_BYTES"])
        if os.environ.get("MAIL_CORE_BLOB_HARD_BYTES")
        else None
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
    limit = max(
        1,
        min(
            200,
            _config_int(
                payload.get("batch_size") or cfg.archive_batch_size, name="batch_size"
            ),
        ),
    )
    recent_days = _config_int(
        payload.get("recent_days") or cfg.archive_recent_days, name="recent_days"
    )

    def _bytes(name: str, env_name: str) -> int | None:
        raw = payload.get(name)
        if raw is None:
            raw = os.environ.get(env_name)
        if raw is None or raw == "":
            return None
        return max(0, _config_int(raw, name=name))

    return (
        limit,
        recent_days,
        _bytes("soft_limit_bytes", "MAIL_CORE_BLOB_SOFT_BYTES"),
        _bytes("hard_limit_bytes", "MAIL_CORE_BLOB_HARD_BYTES"),
    )


def _hydrate_body_on_quota_pause(
    Session: Any,
    *,
    target_msg_id: uuid.UUID,
    store: CredentialStore | None,
    traffic_class: TrafficClass,
) -> bool:
    with Session() as session:
        msg = session.get(Message, target_msg_id)
        if msg is None or not msg.remote_id or not msg.remote_id.strip():
            return False
        existing_body = session.get(MessageBody, target_msg_id)
        if existing_body is not None and (
            existing_body.text_html or existing_body.text_plain
        ):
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
        provider = build_provider(
            snap, store or get_credential_store(), traffic_class=traffic_class
        )
        if hasattr(provider, "open_session"):
            provider.open_session()
        mime = provider.fetch_mime(remote_id)
    except Exception as exc:
        log.warning(
            "foreground body fallback failed for %s: %s", target_msg_id, safe_error(exc)
        )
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
        plain_text, html_text, _atts, parse_err = _safe_parse_mime(mime)
        _upsert_parsed_body_and_index(
            session,
            msg_record=msg_row,
            plain_text=plain_text,
            html_text=html_text,
            parse_err=parse_err,
            mime_bytes=mime,
        )
        if msg_row.archive_state == ArchiveState.METADATA_SYNCED.value:
            msg_row.archive_state = transition_archive_state(
                msg_row.archive_state, ArchiveState.ARCHIVE_PENDING
            )
        if msg_row.archive_state == ArchiveState.ARCHIVE_PENDING.value:
            msg_row.archive_state = transition_archive_state(
                msg_row.archive_state, ArchiveState.ARCHIVE_PAUSED_QUOTA
            )
        msg_row.archive_error = "quota exceeded"
        emit_event(
            session,
            OutboxEventType.MESSAGE_UPSERTED.value,
            account_id=msg_row.account_id,
            payload={"message_id": str(target_msg_id), "hot_body_ready": True},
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
        traffic_class = traffic_class_for_job(
            JobType.ARCHIVE_MIME_BATCH.value, payload=payload
        )
    try:
        limit, _recent_days, soft_i, hard_i = _resolve_archive_config(payload)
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
    if quota.hard_exceeded or quota.soft_exceeded:
        hot_hydrated = False
        if target_msg_id is not None and traffic_class == TrafficClass.FOREGROUND:
            hot_hydrated = _hydrate_body_on_quota_pause(
                Session,
                target_msg_id=target_msg_id,
                store=store,
                traffic_class=traffic_class,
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
                msg = session.get(Message, target_msg_id)
                if msg is not None and msg.archive_state in (
                    ArchiveState.METADATA_SYNCED.value,
                    ArchiveState.ARCHIVE_PENDING.value,
                ):
                    if msg.archive_state == ArchiveState.METADATA_SYNCED.value:
                        msg.archive_state = transition_archive_state(
                            msg.archive_state, ArchiveState.ARCHIVE_PENDING
                        )
                    msg.archive_state = transition_archive_state(
                        msg.archive_state, ArchiveState.ARCHIVE_PAUSED_QUOTA
                    )
                    msg.archive_error = "quota exceeded"
                event_payload.update(
                    message_id=str(target_msg_id),
                    state=ArchiveState.ARCHIVE_PAUSED_QUOTA.value,
                )
            emit_event(
                session,
                OutboxEventType.ARCHIVE_PAUSED_QUOTA.value,
                account_id=account_id,
                payload=event_payload,
            )
            session.commit()
        return {
            "status": "paused_quota",
            "used_bytes": quota.used_bytes,
            "hot_body_ready": hot_hydrated,
        }
    resume_quota_paused_archives(account_id=account_id, limit=limit)

    with Session() as session:
        stmt = (
            select(Message)
            .where(
                Message.archive_state.in_(
                    [
                        ArchiveState.METADATA_SYNCED.value,
                        ArchiveState.ARCHIVE_PENDING.value,
                    ]
                ),
                Message.remote_id.is_not(None),
                Message.remote_id != "",
            )
            .order_by(Message.sort_time.desc().nulls_last())
            .limit(limit)
        )
        if account_id is not None:
            stmt = stmt.where(Message.account_id == account_id)
        if target_msg_id is not None:
            stmt = stmt.where(Message.id == target_msg_id)
        candidates = list(session.scalars(stmt).all())
        cand_snapshot = [(m.id, m.account_id, m.remote_id or "") for m in candidates]

    completed = failed = 0
    auth_failure: StructuredFailure | None = None
    provider_cache: dict[uuid.UUID, Any] = {}

    def _close_providers() -> None:
        for p in provider_cache.values():
            if hasattr(p, "close_session"):
                try:
                    p.close_session()
                except Exception:
                    pass

    for mid, msg_account_id, remote_id in cand_snapshot:
        with _in_progress_lock:
            _in_progress.add(mid)
        try:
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
                    p = build_provider(
                        snap,
                        store or get_credential_store(),
                        traffic_class=traffic_class,
                    )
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
                    continue
                except Exception as exc:
                    if isinstance(exc, CAPACITY_ERRORS):
                        _close_providers()
                        return {
                            "status": "capacity_unavailable",
                            "completed": completed,
                            "failed": failed,
                            "used_bytes": quota.used_bytes,
                        }
                    failed += 1
                    with Session() as session:
                        _msg = session.get(Message, mid)
                        if _msg is not None:
                            if _msg.archive_state == ArchiveState.METADATA_SYNCED.value:
                                _msg.archive_state = transition_archive_state(
                                    _msg.archive_state, ArchiveState.ARCHIVE_PENDING
                                )
                            _msg.archive_error = safe_error(exc)[:2000]
                            session.commit()
                    if (
                        StructuredFailure.from_exception(exc).domain
                        is FailureDomain.AUTH
                    ):
                        with Session() as session:
                            mark_credential_invalid(session, msg_account_id)
                            session.commit()
                        auth_failure = StructuredFailure.from_exception(exc)
                        break
                    continue
            try:
                mime = provider_cache[msg_account_id].fetch_mime(remote_id)
            except Exception as exc:
                if isinstance(exc, CAPACITY_ERRORS):
                    _close_providers()
                    return {
                        "status": "capacity_unavailable",
                        "completed": completed,
                        "failed": failed,
                        "used_bytes": quota.used_bytes,
                    }
                with Session() as session:
                    msg = session.get(Message, mid)
                    if msg is not None:
                        msg.archive_error = safe_error(exc)[:2000]
                        if (
                            StructuredFailure.from_exception(exc).domain
                            is FailureDomain.AUTH
                        ):
                            msg.archive_state = ArchiveState.ARCHIVE_FAILED.value
                        session.commit()
                failed += 1
                if StructuredFailure.from_exception(exc).domain is FailureDomain.AUTH:
                    auth_failure = StructuredFailure.from_exception(exc)
                    with Session() as session:
                        mark_credential_invalid(session, msg_account_id)
                        session.commit()
                    break
                continue
            with Session() as session:
                msg = session.get(Message, mid)
                if msg is None or (msg.remote_id or "") != remote_id:
                    continue
                try:
                    ok = archive_message_mime(
                        session,
                        message=msg,
                        mime_bytes=mime,
                        store=blob_store,
                        hard_limit_bytes=hard_i,
                        root=root,
                    )
                except QuotaExceededError:
                    msg.archive_state = ArchiveState.ARCHIVE_PAUSED_QUOTA.value
                    msg.archive_error = "quota exceeded"
                    session.commit()
                    _close_providers()
                    return {
                        "status": "paused_quota",
                        "completed": completed,
                        "failed": failed,
                        "used_bytes": quota.used_bytes,
                    }
                except Exception as store_exc:
                    session.rollback()
                    with Session() as err_session:
                        err_msg = err_session.get(Message, mid)
                        if err_msg is not None:
                            err_msg.archive_error = safe_error(store_exc)[:2000]
                            err_msg.archive_state = ArchiveState.ARCHIVE_PENDING.value
                            err_session.commit()
                    failed += 1
                    continue
                if ok:
                    completed += 1
                else:
                    # quota-paused inside archive_message_mime
                    session.commit()
                    _close_providers()
                    return {
                        "status": "paused_quota",
                        "completed": completed,
                        "failed": failed,
                        "used_bytes": quota.used_bytes,
                    }
                session.commit()
        finally:
            with _in_progress_lock:
                _in_progress.discard(mid)
    _close_providers()
    if auth_failure is not None:
        return {
            "status": "provider_error",
            "failure_code": auth_failure.domain.value,
            "failure": auth_failure.to_dict(),
            "error": auth_failure.format(),
            "completed": completed,
            "failed": failed,
            "claimed": len(cand_snapshot),
        }
    if (completed or failed > 0) and not target_msg_id:
        with Session() as session:
            emit_event(
                session,
                OutboxEventType.ARCHIVE_PROGRESS.value,
                account_id=account_id,
                payload={
                    "completed": completed,
                    "failed": failed,
                    "message_ids": [str(c[0]) for c in cand_snapshot],
                },
            )
            if completed:
                enqueue_job(
                    session,
                    job_type=JobType.ARCHIVE_MIME_BATCH.value,
                    execution_origin=ExecutionOrigin.BACKGROUND,
                    account_id=account_id,
                    payload={
                        "batch_size": limit,
                        "recent_days": _recent_days,
                        "soft_limit_bytes": soft_i,
                        "hard_limit_bytes": hard_i,
                    },
                    priority=60,
                    run_after=None
                    if completed
                    else datetime.now(timezone.utc) + timedelta(seconds=30),
                )
            session.commit()
    return {
        "status": "ok",
        "completed": completed,
        "failed": failed,
        "claimed": len(cand_snapshot),
    }
