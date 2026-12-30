"""Local drafts, MIME rendering and explicit, non-replayed submission."""
from __future__ import annotations

import base64
import html
import re
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from mail_core.accounts.submission import envelope, recipient_addresses, sender_config, submit_for_account
from mail_core.blobs.archive import _store_blob_locked, blob_root, _resolve_archive_config
from mail_core.blobs.quota import acquire_blob_digest_lock, estimate_encrypted_size, reserve_quota, release_quota_reservation
from mail_core.blobs.store import BlobStore
from mail_core.db.session import get_session_factory
from mail_core.mail.storage.models import Account, MessageBlob, OutgoingFile, OutgoingMessage

MiB = 1024 * 1024
TOKEN = re.compile(r'(?<!\\)(!?)\[([^\]\n]{0,500})\]\(([^)\n]+)\)')


class File(BaseModel):
    id: UUID
    name: str = Field(min_length=1, max_length=255, pattern=r"^[^\x00-\x1f]+$")
    size: int = Field(ge=0, le=10 * MiB)
    inline: bool = False
    data: str | None = Field(default=None, max_length=14 * MiB, repr=False)


class Draft(BaseModel):
    parent: str | None = Field(default=None, max_length=998, pattern=r"^<[^<>\s@]+@[^<>\s@]+>$")
    sender_id: UUID | None = None
    to: str = Field(default="", max_length=8192)
    cc: str = Field(default="", max_length=8192)
    bcc: str = Field(default="", max_length=8192)
    subject: str = Field(default="", max_length=998)
    text: str = Field(default="", max_length=250000)
    files: list[File] = Field(default_factory=list, max_length=100)


def validate_limit(provider: str, size: int):
    limit = 2 if provider == "graph" else 10
    if size > limit * MiB:
        raise ValueError(f"附件和图片合计超过 {limit} MiB")


def _render(text: str, images: dict[str, str]):
    def replace(m):
        image, label, target = m.groups()
        if image and target in images:
            return f'<img alt="{html.escape(label)}" src="cid:{images[target]}">'
        if image and not target.lower().startswith(("http://", "https://")):
            raise ValueError("正文图片缺失，请重新插入")
        try:
            url = urlsplit(target)
            if url.scheme not in {"https", "http"} or not url.hostname or any(c.isspace() for c in target):
                raise ValueError()
        except ValueError:
            raise ValueError("仅支持完整 HTTP 或 HTTPS 链接") from None
        return image + f'<a href="{html.escape(target)}">{html.escape(label or target)}</a>'

    parts = []
    pos = 0
    for m in TOKEN.finditer(text):
        parts.extend((html.escape(text[pos:m.start()]), replace(m)))
        pos = m.end()
    parts.append(html.escape(text[pos:]))
    return ''.join(parts).replace(r'\[', '[').replace('\n', '<br>')


def build_mail(draft: Draft, sender: str, files) -> EmailMessage:
    mail = EmailMessage(policy=policy.SMTP)
    mail['From'] = sender
    if draft.parent:
        mail['In-Reply-To'] = draft.parent
        mail['References'] = draft.parent
    mail['Message-ID'] = make_msgid(domain=sender.rsplit('@', 1)[1])
    mail['Date'] = formatdate(localtime=False)
    for key in ('to', 'cc', 'bcc', 'subject'):
        raw = getattr(draft, key).strip()
        if raw:
            if any(ord(c) < 32 for c in raw):
                raise ValueError("主题或地址含非法字符")
            mail[key] = raw
    recipient_addresses(mail)
    images = {str(fid): make_msgid(domain="kkmail.invalid")[1:-1]
              for fid, _, _, _ in files if f']({fid})' in draft.text}
    rendered = _render(draft.text, images)
    plain = TOKEN.sub(lambda m: m[2] if m[3] in images else f'{m[1]}{m[2]} {m[3]}', draft.text).replace(r'\[', '[')
    mail.set_content(plain)
    mail.add_alternative(rendered, subtype="html")
    body = mail.get_payload()[-1]
    for fid, name, mime, data in files:
        main, sub = mime.split('/', 1)
        if str(fid) in images:
            if main != 'image':
                raise ValueError("内嵌文件必须是图片")
            body.add_related(data, maintype=main, subtype=sub, filename=name,
                             disposition="inline", cid=f'<{images[str(fid)]}>')
        else:
            mail.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return mail


def _linked(session: Session, draft_id: UUID):
    return {f.id: (f, b) for f, b in session.execute(
        select(OutgoingFile, MessageBlob).join(MessageBlob, OutgoingFile.blob_id == MessageBlob.id)
        .where(OutgoingFile.draft_id == draft_id)
    )}


def _collect_uploads(draft: Draft, current, store: BlobStore):
    uploads = []
    for f in draft.files:
        if f.id in current:
            if current[f.id][0].plain_size != f.size:
                raise ValueError("附件大小不一致")
            continue
        if f.data is None:
            raise ValueError("附件不属于本草稿")
        data = base64.b64decode(f.data, validate=True)
        if len(data) != f.size or not data:
            raise ValueError("附件为空或不完整")
        uploads.append((store.hash_plaintext(data), f, data))
    return uploads


def _persist_uploads(session: Session, draft_id: UUID, uploads, current, wanted, store: BlobStore):
    root = blob_root()
    needed = sum(estimate_encrypted_size(len(data)) for digest, _, data in uploads if not store.exists(digest))
    reservation = reserve_quota(session, root=root, needed_bytes=needed, worker_id="compose",
                                hard_limit_bytes=_resolve_archive_config({})[3])
    try:
        for digest, f, data in sorted(uploads, key=lambda item: item[0]):
            acquire_blob_digest_lock(session, digest)
            blob = _store_blob_locked(session, store, data)
            blob.ref_count += 1
            blob.gc_eligible_at = None
            session.add(OutgoingFile(id=f.id, draft_id=draft_id, blob_id=blob.id, plain_size=f.size))
        for fid in current.keys() - wanted:
            session.delete(current[fid][0])
        session.flush()
    finally:
        release_quota_reservation(session, reservation)


def store_files(session: Session, draft_id: UUID, draft: Draft):
    current = _linked(session, draft_id)
    wanted = {f.id for f in draft.files}
    if len(wanted) != len(draft.files):
        raise ValueError("附件重复")
    validate_limit("imap", sum(f.size for f in draft.files))
    if not wanted and not current:
        return
    store = BlobStore(blob_root())
    uploads = _collect_uploads(draft, current, store)
    _persist_uploads(session, draft_id, uploads, current, wanted, store)


def _require_sender(session: Session, row: OutgoingMessage, draft: Draft):
    account = session.get(Account, draft.sender_id) if draft.sender_id else None
    if (not account or account.email != row.content.get("sender") or not account.sync_enabled
            or not sender_config(session, account).get('enabled')):
        raise ValueError("请选择可用发件账号")
    return account


def _load_prepared_files(session: Session, row: OutgoingMessage, draft: Draft, account):
    from mail_core.blobs.access import is_valid_image_magic
    import mimetypes

    linked = _linked(session, row.id)
    validate_limit(account.provider, sum(f.plain_size for f, _ in linked.values()))
    files = []
    for f in draft.files:
        if f.id not in linked or f.size != linked[f.id][0].plain_size:
            raise ValueError("附件不完整")
        data = BlobStore(blob_root()).get(linked[f.id][1].content_sha256)
        mime = mimetypes.guess_type(f.name)[0] or 'application/octet-stream'
        if f.inline and (not is_valid_image_magic(data[:16], mime) or f']({f.id})' not in draft.text):
            raise ValueError("请检查内嵌图片格式与位置")
        if not f.inline and f']({f.id})' in draft.text:
            raise ValueError("附件不能用作内嵌图片")
        files.append((f.id, f.name, mime, data))
    return files


def prepare(session: Session, row: OutgoingMessage):
    draft = Draft.model_validate(row.content)
    account = _require_sender(session, row, draft)
    files = _load_prepared_files(session, row, draft, account)
    mail = build_mail(draft, account.email, files)
    recipients = envelope(account, mail)
    retry_only = row.content.get("retry_only")
    if retry_only and not set(recipients).issubset(retry_only):
        raise ValueError("仅允许重试明确被拒的收件地址")
    return account, mail


def recover_submissions(session):
    # No startup replay, including after restoring an old backup.
    session.execute(update(OutgoingMessage).where(
        OutgoingMessage.state.in_(["waiting", "sending"])
    ).values(state="unknown", revision=OutgoingMessage.revision + 1))


def deliver(draft_id: UUID, revision: int):
    factory = get_session_factory()
    with factory.begin() as session:
        row = session.get(OutgoingMessage, draft_id, with_for_update=True)
        if not row or row.state != "waiting" or row.revision != revision:
            return
        row.state = "sending"
        row.submitted_at = datetime.now(timezone.utc)
    state, rejected = "unknown", []
    try:
        with factory() as session:
            row = session.get(OutgoingMessage, draft_id)
            try:
                account, mail = prepare(session, row)
            except Exception:
                state = "rejected"
                return
            try:
                outcome = submit_for_account(session, account.id, mail)
            except ValueError:
                state = "rejected"
                return
            state, rejected = outcome.state, list(outcome.refused)
    finally:
        with factory.begin() as session:
            row = session.get(OutgoingMessage, draft_id, with_for_update=True)
            if row and row.state == "sending" and row.revision == revision:
                row.state = state
                row.refused = rejected if state == "partial" else []
                row.revision += 1
                row.updated_at = datetime.now(timezone.utc)
