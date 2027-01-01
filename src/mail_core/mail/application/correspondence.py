"""Derive replies and conversation membership from local messages only."""
import base64
import re
from collections import Counter, defaultdict
from email import policy
from email.parser import BytesHeaderParser
from mail_core.blobs.crypto import BlobCryptoError
from uuid import uuid4

from sqlalchemy import literal_column, select, update

from mail_core.blobs.archive import blob_root, _html_to_text, parse_mime_content
from mail_core.config import get_config
from mail_core.blobs.store import BlobStore
from mail_core.mail.domain.reply_links import relation
from mail_core.mail.application.outgoing import Draft, File, MiB
from mail_core.mail.application.queries import get_message_detail
from mail_core.mail.domain.recipient_aliases import parse_address_list
from mail_core.mail.storage.models import Attachment, Account, AccountAlias, Message, MessageBlob, MessageBody

_ID = re.compile(r'<[^<>\s@]+@[^<>\s@]+>')


def quoted_text(plain, rich):
    value = plain or _html_to_text(rich or "")
    value = re.sub(r'(?:https?://[^\s/]+)?/api/mail/(?:messages|attachments)/\S+', '[本地资源]', value, flags=re.I)
    return '\n'.join('> ' + line.replace('[', r'\[') for line in value.splitlines())


def targets(msg, reply, own, everyone):
    seen = set(own) if everyone else set()

    def take(values):
        result = []
        for addr in parse_address_list(values):
            if addr not in seen:
                result.append(addr)
                seen.add(addr)
        return result

    direct = take(reply or [msg.from_address])
    if not everyone:
        return direct, []
    direct.extend(take(msg.to_addresses))
    return direct, take(msg.cc_addresses)


def _raw_header(digest):
    if not digest:
        return None
    header = bytearray()
    try:
        for chunk in BlobStore(blob_root()).iter_plaintext(digest):
            header.extend(chunk)
            if b'\r\n\r\n' in header or b'\n\n' in header:
                return bytes(header)
            if len(header) >= 262144:
                break
    except (OSError, ValueError, RuntimeError, BlobCryptoError):
        pass
    return None


def headers(row, digest):
    raw = _raw_header(digest)
    if raw:
        try:
            parsed = BytesHeaderParser(policy=policy.default).parsebytes(raw)
            reply = parse_address_list(parsed.get_all('Reply-To', []))
            delivered = parse_address_list(
                val for key in ('Delivered-To', 'X-Original-To', 'Envelope-To', 'X-Forwarded-To')
                for val in parsed.get_all(key, [])
            )
            return relation(raw, row.internet_message_id)[0], reply, delivered, False
        except (ValueError, IndexError, TypeError, UnicodeError):
            pass
    return relation(b'', row.internet_message_id)[0], [], [], True


def chain(links, focus):
    counts = Counter(key for key, _ in links.values() if key)
    unique = {key: uid for uid, (key, _) in links.items() if key and counts[key] == 1}
    edges = defaultdict(set)
    for uid, (key, parent) in links.items():
        if key in unique and parent in unique:
            edges[uid].add(unique[parent])
            edges[unique[parent]].add(uid)
    pending = [focus]
    seen = set()
    while pending:
        uid = pending.pop()
        if uid not in seen:
            seen.add(uid)
            pending.extend(edges[uid] - seen)
    return seen


def indexed_members(rows, focus):
    links = {}
    uncertain = set()
    for uid, fallback, link, raw_id in rows:
        if not link and raw_id:
            uncertain.add(fallback)
            continue
        links[uid] = link or relation(b'', fallback)
    return chain({uid: edge for uid, edge in links.items() if edge[0] not in uncertain}, focus)


def _related_members(session, focus):
    projection = select(
        Message.id, Message.internet_message_id, MessageBody.reply_link, Message.raw_blob_id
    ).where(Message.account_id == focus.account_id)
    outer = projection.outerjoin(MessageBody, MessageBody.message_id == Message.id)
    linked = projection.join(MessageBody, MessageBody.message_id == Message.id)
    own = MessageBody.reply_link.op("->>")(literal_column("0"))
    parent = MessageBody.reply_link.op("->>")(literal_column("1"))
    first = session.execute(outer.where(Message.id == focus.id)).one()
    key = (first.reply_link or relation(b"", first.internet_message_id))[0]
    frontier = {key} if key else set()
    visited = set()
    rows = {}
    while keys := frontier - visited:
        visited.update(keys)
        candidates = defaultdict(list)
        for row in session.execute(linked.where(own.in_(keys))):
            candidates[row.reply_link[0]].append(row)
        # Pending raw headers also prevent treating an identifier as unique.
        for row in session.execute(outer.where(
            Message.internet_message_id.in_(keys), MessageBody.reply_link.is_(None)
        )):
            candidates[row.internet_message_id].append(row)
        confirmed = set()
        frontier = set()
        for identifier, matches in candidates.items():
            if len(matches) != 1:
                continue
            row = matches[0]
            if not row.reply_link and row.raw_blob_id:
                continue
            rows[row.id] = row
            confirmed.add(identifier)
            if row.reply_link and row.reply_link[1]:
                frontier.add(row.reply_link[1])
        if confirmed:
            children = linked.with_only_columns(own).where(parent.in_(confirmed))
            frontier.update(child for child in session.scalars(children) if child)
    return indexed_members(rows.values(), focus.id)


def conversation(session, focus):
    pending = select(Message.id, Message.internet_message_id, MessageBlob.content_sha256).join(
        MessageBody, MessageBody.message_id == Message.id
    ).join(MessageBlob, MessageBlob.id == Message.raw_blob_id).where(
        Message.account_id == focus.account_id, MessageBody.reply_link.is_(None)
    ).order_by((Message.id == focus.id).desc(), Message.sort_time.desc()).limit(32).with_for_update(of=MessageBody, skip_locked=True)
    for uid, fallback, digest in session.execute(pending):
        raw = _raw_header(digest)
        link = relation(raw, fallback) if raw else [None, None]
        session.execute(update(MessageBody).where(
            MessageBody.message_id == uid, MessageBody.reply_link.is_(None)
        ).values(reply_link=link))
    members = _related_members(session, focus)
    query = select(Message, MessageBody).outerjoin(
        MessageBody, MessageBody.message_id == Message.id
    ).where(Message.account_id == focus.account_id, Message.id.in_(members)).order_by(
        Message.sort_time.asc().nulls_last(), Message.id
    )
    return [dict(id=m.id, sender=m.from_address, date=m.sort_time, subject=m.subject,
                 text=(body.text_plain or _html_to_text(body.text_html or "")) if body else m.preview_text)
            for m, body in session.execute(query)]


def _explicit_parts(msg, raw_digest, store, missing):
    explicit = set()
    if any(a.is_inline and a.content_id for a in msg.attachments):
        # Older archives treated all Content-ID parts as inline.
        try:
            if not raw_digest:
                raise ValueError()
            raw = bytearray()
            limit = get_config().max_mime_bytes
            for chunk in store.iter_plaintext_verified(raw_digest):
                raw.extend(chunk)
                if len(raw) > limit:
                    raise ValueError()
            _, _, parts = parse_mime_content(bytes(raw))
            explicit = {part["part_id"] for part in parts if not part["is_inline"]}
        except (BlobCryptoError, OSError, RuntimeError, ValueError):
            missing.append("无法核实内嵌文件的附件声明")
    return explicit


def _forward_files(session, msg, account, raw_digest=None):
    files, missing = [], []
    budget = (2 if account.provider == 'graph' else 10) * MiB
    if msg.has_attachments and not msg.attachments:
        missing.append("附件信息尚未同步")
    if msg.parse_error:
        missing.append("原信解析不完整，可能有未归档附件")
    rows = session.execute(select(Attachment, MessageBlob.content_sha256).outerjoin(
        MessageBlob, MessageBlob.id == Attachment.blob_id
    ).where(Attachment.message_id == msg.id).order_by(Attachment.part_id))
    store = BlobStore(blob_root())
    explicit = _explicit_parts(msg, raw_digest, store, missing)
    for att, digest in rows:
        if att.is_inline and att.part_id not in explicit:
            continue
        try:
            if not digest or len(files) >= 100 or (att.size_bytes or 0) > budget:
                raise ValueError()
            data = bytearray()
            for chunk in store.iter_plaintext_verified(digest):
                data.extend(chunk)
                if len(data) > budget:
                    raise ValueError()
            if not data:
                raise ValueError()
            files.append(File(id=uuid4(), name=att.filename or "attachment", size=len(data),
                              data=base64.b64encode(data).decode("ascii")))
            budget -= len(data)
        except (BlobCryptoError, OSError, LookupError, RuntimeError, ValueError):
            missing.append(att.filename or "未知附件")
    return files, missing


def derive(session, row, action):
    msg = get_message_detail(session, row.id)
    account = session.get(Account, row.account_id)
    blob = session.get(MessageBlob, row.raw_blob_id) if row.raw_blob_id else None
    mid, reply, delivered, unreadable = headers(row, blob.content_sha256 if blob else None)
    aliases = session.scalars(select(AccountAlias).where(AccountAlias.account_id == account.id)).all()
    own = {addr.lower() for addr in session.scalars(select(Account.email))}
    own.update(session.scalars(select(AccountAlias.alias_email).where(AccountAlias.source.in_(["provider", "manual"]))))
    forward = action == "forward"
    to, cc = ([], []) if forward else targets(msg, reply, own, action == "all")
    files, missing = _forward_files(session, msg, account, blob.content_sha256 if blob else None) if forward else ([], [])
    visible = set(parse_address_list(msg.to_addresses + msg.cc_addresses))
    primary = account.email.lower()
    alias = any(a.alias_email in visible for a in aliases) or any(a != primary for a in delivered)
    prefix = "Fwd: " if forward else "Re: "
    original = quoted_text(msg.body_text, msg.body_html)
    draft = Draft(sender_id=account.id, to=", ".join(to), cc=", ".join(cc), files=files,
                  subject=(msg.subject if msg.subject.lower().startswith(prefix.lower()) else prefix + msg.subject)[:998],
                  text=f"\n\n{msg.from_address} 写道：\n{original}"[:250000],
                  parent=None if forward else mid)
    return dict(draft=draft, missing=missing, sender=account.email,
                unreadable=unreadable and not forward, warn_identity=not forward and (alias or primary not in visible),
                changed_target=not forward and bool(reply) and reply != [msg.from_address.lower()])
