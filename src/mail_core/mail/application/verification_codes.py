"""Read-only verification hints from the beginning of local messages."""
import re
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from mail_core.mail.domain.html_text import html_to_text
from mail_core.mail.domain.recipient_aliases import parse_address_list
from mail_core.mail.storage.models import Account, AccountAlias, Message, MessageBody, Folder, MessageLocation, active_folder_clause

_HINT = re.compile(r"验证码|校验码|动态(?:码|密码)|一次性密码|\b(?:otp|passcode|(?:verification|security|sign[ -]?in|login|one[ -]?time|authentication|confirmation) (?:code|password))\b", re.I)
_NUMBER = re.compile(r"(?<![a-zA-Z0-9+/-])([0-9]{4,8})(?![a-zA-Z0-9/-]|\s*(?:分钟|秒|小时|年|minutes?|hours?|seconds?))", re.I)
_QUOTE = re.compile(r"^\s*(?:>|On .{1,300}wrote:|[- ]*(?:original message|forwarded message|原始邮件|转发邮件)|发件人[:：]|From:|.{1,180}写道[:：])", re.M | re.I)
_EXPIRY = re.compile(r"(?:valid for|expires? in|有效期(?:为)?|有效时间)\s*[:：]?\s*(\d{1,4})\s*(minutes?|seconds?|hours?|分钟|小时|秒)|(\d{1,4})\s*(分钟|小时|秒)(?:内)?(?:有效|后过期)", re.I)


class Verification(BaseModel):
    codes: list[str] = Field(default_factory=list, repr=False)
    expires_at: datetime | None = None
    recipient: str | None = None


def identify(subject, body, received=None):
    text = subject + "\n" + _QUOTE.split(body, maxsplit=1)[0]
    text = re.sub(r"(?<!\d)(?:\d{4}\.\d{1,2}\.\d{1,2}|\d{1,2}\.\d{1,2}\.\d{4})(?!\d)", "date", text)
    result = Verification()
    ends = set()
    for hint in _HINT.finditer(text):
        after = text[hint.end():hint.end()+90]
        before = text[max(0, hint.start()-40):hint.start()]
        for number in _NUMBER.finditer(after):
            gap = after[:number.start()]
            if not re.fullmatch(r'(?:[\s:：,，、。.()【】\[\]或和为是]|is|and|or|\d)*', gap, re.I):
                break
            result.codes.append(number[1])
            ends.add(hint.end() + number.end())
        for number in _NUMBER.finditer(before):
            if re.fullmatch(r'\s*(?:is (?:your|the)|是您的|为您的)?\s*', before[number.end():], re.I):
                result.codes.append(number[1])
                ends.add(hint.end())
    result.codes = list(dict.fromkeys(result.codes))
    expiry = None
    for end in sorted(ends):
        tail = text[end:end+100]
        match = _EXPIRY.search(tail)
        if match and re.fullmatch(r"[\s.,，。;；:：!！]*(?:本验证码|该验证码|此码|this code (?:is )?|it (?:is )?)?", tail[:match.start()], re.I):
            expiry = match
            break
    if result.codes and expiry and received:
        unit = (expiry[2] or expiry[4]).lower()
        factor = 60 if unit.startswith(('min','分钟')) else 3600 if unit.startswith(('hour','小时')) else 1
        result.expires_at = received + timedelta(seconds=int(expiry[1] or expiry[3]) * factor)
    return result


def _sources():
    return select(
        Message.id, Message.subject, Message.sort_time, Message.to_addresses,
        func.substr(Message.snippet, 1, 4096), func.substr(MessageBody.text_plain, 1, 4096),
        func.substr(MessageBody.text_html, 1, 16384),
    ).outerjoin(MessageBody, MessageBody.message_id == Message.id)


def _extract(row):
    uid, subject, received, to, snippet, plain, html = row
    if not plain and html:
        html = re.split(r'<blockquote\b|<[^>]{0,256}gmail_quote', html, maxsplit=1, flags=re.I)[0]
        plain = html_to_text(html, preserve_lines=True)
    result = identify(subject, plain or ('' if html is not None else snippet or ''), received)
    return uid, result


def for_ids(session, ids):
    if not ids:
        return {}
    return dict(_extract(row) for row in session.execute(_sources().where(Message.id.in_(ids))))


def destination(recipients, primary, known):
    matches = set(parse_address_list(recipients)) & known
    return matches.pop() if len(matches) == 1 else primary


def confirmed_alias(session, account_id, recipients):
    primary = session.scalar(select(Account.email).where(Account.id == account_id))
    if not primary:
        return None
    known = set(session.scalars(select(AccountAlias.alias_email).where(
        AccountAlias.account_id == account_id, AccountAlias.source.in_(["provider", "manual"])
    )))
    address = destination(recipients, primary, {a.lower() for a in known} | {primary.lower()})
    return address if address.lower() != primary.lower() else None


def recent(session):
    now = datetime.now(timezone.utc)
    inbox = select(MessageLocation.id).join(Folder, Folder.id == MessageLocation.folder_id).where(
        MessageLocation.message_id == Message.id, Folder.account_id == Message.account_id,
        Folder.role == 'inbox', active_folder_clause(),
    ).exists()
    query = _sources().join(Account, Account.id == Message.account_id).add_columns(Account.id, Account.email).where(
        Account.sync_enabled.is_(True), inbox, Message.sort_time.between(now - timedelta(days=1), now)
    ).order_by(Message.sort_time.desc(), Message.id.desc())
    aliases = {}
    for aid, address in session.execute(select(AccountAlias.account_id, AccountAlias.alias_email).where(
            AccountAlias.source.in_(["provider", "manual"]))):
        aliases.setdefault(aid, set()).add(address.lower())
    records = []
    for row in session.execute(query.execution_options(yield_per=100)):
        uid, result = _extract(row[:-2])
        if result.codes:
            primary = row[-1]
            result.recipient = destination(row[3], primary, aliases.get(row[-2], set()) | {primary.lower()})
            records.append((uid, result))
    return records
