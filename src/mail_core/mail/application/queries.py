from __future__ import annotations
import base64
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from pydantic import BaseModel
from sqlalchemy import String, and_, case, cast, distinct, func, or_, select
from sqlalchemy.orm import Session
from mail_core.mail.domain.enums import (
    ConnectivityState,
    CredentialState,
    FolderRemoteState,
)
from mail_core.mail.domain.folder_views import (
    CONTAINER,
    EXCLUDED_FROM_ALL_VIEW_ROLES,
    is_important_view,
    is_view_folder,
)
from mail_core.mail.domain.html_text import html_to_text
from mail_core.mail.storage.models import (
    Account,
    AccountGroup,
    Attachment,
    Folder,
    FolderStats,
    Message,
    MessageBody,
    MessageLocation,
    active_folder_clause,
)

_BODY_PREVIEW_SOURCE_CHARS = 4096
_PART_ID_TRAILING_NUMBER = re.compile("(\\d+)$")


@dataclass(frozen=True, slots=True)
class MessageFolderLocation:
    folder_id: uuid.UUID
    role: str


@dataclass(frozen=True, slots=True)
class MessageListItem:
    id: uuid.UUID
    account_id: uuid.UUID
    subject: str
    from_address: str
    from_name: str | None
    sort_time: datetime | None
    is_read: bool | None
    is_flagged: bool | None
    has_attachments: bool | None
    snippet: str | None
    folder_id: uuid.UUID | None
    locations: list[MessageFolderLocation]
    body_preview: str = ""


@dataclass(frozen=True, slots=True)
class MessagePage:
    items: list[MessageListItem]
    next_cursor: str | None


class InvalidCursor(ValueError):
    pass


def encode_cursor(sort_time: datetime | None, message_id: uuid.UUID) -> str:
    timestamp = sort_time.isoformat() if sort_time is not None else ""
    return (
        base64.urlsafe_b64encode(f"{timestamp}|{message_id}".encode())
        .decode()
        .rstrip("=")
    )


def decode_cursor(token: str) -> tuple[datetime | None, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
        st, mid = raw.split("|", 1)
        if not mid.strip():
            raise InvalidCursor("invalid cursor")
        return (datetime.fromisoformat(st) if st.strip() else None, uuid.UUID(mid))
    except InvalidCursor:
        raise
    except Exception as exc:
        raise InvalidCursor("invalid cursor") from exc


def _list_item(
    m: Message,
    folder_id: Any,
    body_preview: str = "",
    locations: list[MessageFolderLocation] | None = None,
) -> MessageListItem:
    return MessageListItem(
        id=m.id,
        account_id=m.account_id,
        subject=m.subject,
        from_address=m.from_address,
        from_name=m.from_name,
        sort_time=m.sort_time,
        is_read=m.is_read,
        is_flagged=m.is_flagged,
        has_attachments=m.has_attachments,
        snippet=m.snippet,
        folder_id=uuid.UUID(str(folder_id)) if folder_id else None,
        locations=locations or [],
        body_preview=body_preview,
    )


def _folder_locations_by_message_ids(
    session: Session, message_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[MessageFolderLocation]]:
    locations: dict[uuid.UUID, list[MessageFolderLocation]] = {
        mid: [] for mid in message_ids
    }
    if not message_ids:
        return locations
    rows = session.execute(
        select(MessageLocation.message_id, Folder.id, Folder.role)
        .join(Message, Message.id == MessageLocation.message_id)
        .join(
            Folder,
            and_(
                Folder.id == MessageLocation.folder_id,
                Folder.account_id == Message.account_id,
            ),
        )
        .where(MessageLocation.message_id.in_(message_ids), active_folder_clause())
        .order_by(MessageLocation.message_id, Folder.id)
    ).all()
    for mid, fid, role in rows:
        locations[mid].append(MessageFolderLocation(folder_id=fid, role=role))
    return locations


def _body_previews(session: Session, messages: list[Message]) -> dict[uuid.UUID, str]:
    previews: dict[uuid.UUID, str] = {}
    fallback_ids: list[uuid.UUID] = []
    for m in messages:
        if m.snippet:
            continue
        materialized = getattr(m, "preview_text", None)
        if materialized:
            previews[m.id] = materialized
        else:
            fallback_ids.append(m.id)
    if not fallback_ids:
        return previews
    rows = session.execute(
        select(
            MessageBody.message_id,
            func.substr(MessageBody.text_plain, 1, _BODY_PREVIEW_SOURCE_CHARS),
            func.substr(MessageBody.text_html, 1, _BODY_PREVIEW_SOURCE_CHARS),
        ).where(MessageBody.message_id.in_(fallback_ids))
    ).all()
    for mid, plain, html in rows:
        text = plain or ""
        if not text and html:
            text = html_to_text(html)
        previews[mid] = " ".join(text.split())[:180]
    return previews


def messages_by_ids(session: Session, ids: list[uuid.UUID]) -> list[MessageListItem]:
    if not ids:
        return []
    unique_ids = list(dict.fromkeys(ids))
    rows = session.execute(
        select(Message, MessageLocation.folder_id)
        .outerjoin(MessageLocation, MessageLocation.message_id == Message.id)
        .where(Message.id.in_(unique_ids))
    ).all()
    msgs: dict[uuid.UUID, Message] = {}
    for m, _fid in rows:
        msgs.setdefault(m.id, m)
    previews = _body_previews(session, list(msgs.values()))
    locations = _folder_locations_by_message_ids(session, unique_ids)
    out: list[MessageListItem] = []
    for mid in ids:
        m = msgs.get(mid)
        if m is None:
            continue
        locs = locations.get(mid, [])
        primary_fid = locs[0].folder_id if locs else None
        out.append(_list_item(m, primary_fid, previews.get(mid, ""), locs))
    return out


def get_folder_stats(session: Session, folder_id: uuid.UUID) -> FolderStats | None:
    return session.get(FolderStats, folder_id)


def view_scope_folder_ids(session: Session, folder: Folder) -> list[uuid.UUID]:
    if is_important_view(folder):
        return [folder.id]
    return list(
        session.scalars(
            select(Folder.id).where(
                Folder.account_id == folder.account_id,
                Folder.kind == CONTAINER,
                active_folder_clause(),
                Folder.role.notin_(EXCLUDED_FROM_ALL_VIEW_ROLES),
            )
        )
    )


def expand_view_folder_ids(
    session: Session, folder_ids: list[uuid.UUID]
) -> list[uuid.UUID]:
    expanded: list[uuid.UUID] = []
    for fid in folder_ids:
        folder = session.get(Folder, fid)
        expanded.extend(
            view_scope_folder_ids(session, folder)
            if folder is not None and is_view_folder(folder)
            else [fid]
        )
    return list(dict.fromkeys(expanded))


def view_stats(session: Session, folder: Folder) -> tuple[int, int | None]:
    folder_ids = view_scope_folder_ids(session, folder)
    if not folder_ids:
        return (0, 0)
    total, unread, unknown = session.execute(
        select(
            func.count(distinct(MessageLocation.message_id)),
            func.count(distinct(MessageLocation.message_id)).filter(
                Message.is_read.is_(False)
            ),
            func.count(distinct(MessageLocation.message_id)).filter(
                Message.is_read.is_(None)
            ),
        )
        .select_from(MessageLocation)
        .join(Message, Message.id == MessageLocation.message_id)
        .where(MessageLocation.folder_id.in_(folder_ids))
    ).one()
    return (int(total or 0), None if unknown else int(unread or 0))


def _serialize_folder_stats_row(
    session: Session, folder: Folder, stats: FolderStats | None
) -> dict[str, Any]:
    if is_view_folder(folder):
        if stats is not None:
            total_count, unread_count = (stats.total_count, stats.unread_count)
        else:
            total_count, unread_count = view_stats(session, folder)
    elif not folder.selectable:
        total_count, unread_count = (None, None)
    else:
        total_count = stats.total_count if stats else None
        unread_count = stats.unread_count if stats else None
    return {
        "folder_id": str(folder.id),
        "remote_id": folder.remote_id,
        "name": folder.name,
        "role": folder.role,
        "kind": folder.kind,
        "selectable": bool(folder.selectable),
        "parent_remote_id": folder.parent_remote_id,
        "total_count": total_count,
        "unread_count": unread_count,
    }


def list_folder_stats_for_account(
    session: Session, account_id: uuid.UUID
) -> list[dict[str, Any]]:
    rows = session.execute(
        select(Folder, FolderStats)
        .outerjoin(FolderStats, FolderStats.folder_id == Folder.id)
        .where(Folder.account_id == account_id, active_folder_clause())
        .order_by(Folder.name.asc())
    ).all()
    return [
        _serialize_folder_stats_row(session, folder, stats) for folder, stats in rows
    ]


def list_folder_stats_by_accounts(
    session: Session, account_ids: list[uuid.UUID] | None = None
) -> dict[str, list[dict[str, Any]]]:
    stmt = (
        select(Folder, FolderStats)
        .outerjoin(FolderStats, FolderStats.folder_id == Folder.id)
        .where(active_folder_clause())
        .order_by(Folder.account_id.asc(), Folder.name.asc())
    )
    if account_ids is not None:
        if not account_ids:
            return {}
        stmt = stmt.where(Folder.account_id.in_(account_ids))
    grouped: dict[str, list[dict[str, Any]]] = {
        str(aid): [] for aid in account_ids or []
    }
    for folder, stats in session.execute(stmt).all():
        grouped.setdefault(str(folder.account_id), []).append(
            _serialize_folder_stats_row(session, folder, stats)
        )
    return grouped


def list_messages_keyset(
    session: Session,
    *,
    folder_ids: list[uuid.UUID],
    preferred_folder_id: uuid.UUID | None = None,
    limit: int = 50,
    cursor: str | None = None,
    is_read: bool | None = None,
    is_flagged: bool | None = None,
    sort_order: str = "desc",
) -> MessagePage:
    if sort_order not in ("asc", "desc"):
        raise ValueError(f"Invalid sort_order: {sort_order}, must be 'asc' or 'desc'")
    limit = min(200, max(1, int(limit)))
    cursor_pair = decode_cursor(cursor) if cursor else None
    if not folder_ids:
        return MessagePage(items=[], next_cursor=None)
    folder_id_text = cast(MessageLocation.folder_id, String)
    selected_folder_id = func.min(folder_id_text)
    if preferred_folder_id is not None:
        selected_folder_id = func.coalesce(
            func.min(
                case(
                    (MessageLocation.folder_id == preferred_folder_id, folder_id_text),
                    else_=None,
                )
            ),
            selected_folder_id,
        )
    stmt = (
        select(Message, selected_folder_id.label("folder_id"))
        .join(MessageLocation, MessageLocation.message_id == Message.id)
        .where(MessageLocation.folder_id.in_(folder_ids))
        .group_by(Message.id)
    )
    if is_read is not None:
        stmt = stmt.where(Message.is_read == is_read)
    if is_flagged is not None:
        stmt = stmt.where(Message.is_flagged == is_flagged)
    if cursor_pair is not None:
        c_time, c_id = cursor_pair
        if c_time is None:
            stmt = stmt.where(
                and_(
                    Message.sort_time.is_(None),
                    Message.id > c_id if sort_order == "asc" else Message.id < c_id,
                )
            )
        elif sort_order == "asc":
            stmt = stmt.where(
                or_(
                    Message.sort_time.is_(None),
                    Message.sort_time > c_time,
                    and_(Message.sort_time == c_time, Message.id > c_id),
                )
            )
        else:
            stmt = stmt.where(
                or_(
                    Message.sort_time.is_(None),
                    Message.sort_time < c_time,
                    and_(Message.sort_time == c_time, Message.id < c_id),
                )
            )
    order_cols = (
        (Message.sort_time.asc().nulls_last(), Message.id.asc())
        if sort_order == "asc"
        else (Message.sort_time.desc().nulls_last(), Message.id.desc())
    )
    rows = list(session.execute(stmt.order_by(*order_cols).limit(limit + 1)).all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    previews = _body_previews(session, [m for m, _ in rows])
    locations = _folder_locations_by_message_ids(session, [m.id for m, _ in rows])
    items = [
        _list_item(m, fid, previews.get(m.id, ""), locations.get(m.id, []))
        for m, fid in rows
    ]
    next_cursor = (
        encode_cursor(items[-1].sort_time, items[-1].id) if has_more and items else None
    )
    return MessagePage(items=items, next_cursor=next_cursor)


def unified_inbox(
    session: Session,
    *,
    account_ids: list[uuid.UUID] | None = None,
    folder_id: uuid.UUID | None = None,
    limit: int = 50,
    cursor: str | None = None,
    is_read: bool | None = None,
    is_flagged: bool | None = None,
    folder_role: str = "inbox",
    sort_order: str = "desc",
) -> MessagePage:
    if folder_id is not None:
        folder = session.get(Folder, folder_id)
        if folder is None:
            raise LookupError(f"folder {folder_id} not found")
        if account_ids is not None and folder.account_id not in account_ids:
            raise LookupError(
                f"folder {folder_id} does not belong to specified account"
            )
        folder_ids = (
            view_scope_folder_ids(session, folder)
            if is_view_folder(folder)
            else [folder.id]
        )
    else:
        stmt = select(Folder.id).where(
            Folder.role == folder_role, active_folder_clause()
        )
        if account_ids is not None:
            stmt = stmt.where(Folder.account_id.in_(account_ids))
        folder_ids = expand_view_folder_ids(session, list(session.scalars(stmt).all()))
    return list_messages_keyset(
        session,
        folder_ids=folder_ids,
        preferred_folder_id=folder_id,
        limit=limit,
        cursor=cursor,
        is_read=is_read,
        is_flagged=is_flagged,
        sort_order=sort_order,
    )


def select_display_body(
    text_html: str | None, text_plain: str | None
) -> tuple[str, str]:
    if text_html:
        return (text_html, "html")
    if text_plain:
        return (text_plain, "text")
    return ("", "empty")


@dataclass(frozen=True, slots=True)
class AttachmentItem:
    id: uuid.UUID
    filename: str
    content_type: str | None
    size_bytes: int | None
    is_inline: bool
    content_id: str | None = None


@dataclass(frozen=True, slots=True)
class MessageDetail:
    id: uuid.UUID
    account_id: uuid.UUID
    subject: str
    from_address: str
    from_name: str | None
    to_addresses: list[Any]
    cc_addresses: list[Any]
    sort_time: datetime | None
    is_read: bool | None
    is_flagged: bool | None
    has_attachments: bool | None
    snippet: str | None
    body_text: str | None
    body_html: str | None
    body: str
    body_type: str
    parse_error: str | None
    attachments: list[AttachmentItem]
    color_scheme_hint: str | None = None


def _attachment_part_order_key(att: Attachment) -> tuple[int, int, str]:
    match = _PART_ID_TRAILING_NUMBER.search(att.part_id or "")
    return (
        (0, int(match.group(1)), att.filename or "")
        if match
        else (1, 0, att.filename or "")
    )


def get_message_detail(session: Session, message_id: uuid.UUID) -> MessageDetail | None:
    msg = session.get(Message, message_id)
    if msg is None:
        return None
    body = session.get(MessageBody, message_id)
    text_html = body.text_html if body else None
    text_plain = body.text_plain if body else None
    display_body, body_type = select_display_body(text_html, text_plain)
    atts = sorted(
        session.scalars(
            select(Attachment).where(Attachment.message_id == message_id)
        ).all(),
        key=_attachment_part_order_key,
    )
    return MessageDetail(
        id=msg.id,
        account_id=msg.account_id,
        subject=msg.subject,
        from_address=msg.from_address,
        from_name=msg.from_name,
        to_addresses=list(msg.to_addresses or []),
        cc_addresses=list(msg.cc_addresses or []),
        sort_time=msg.sort_time,
        is_read=msg.is_read,
        is_flagged=msg.is_flagged,
        has_attachments=msg.has_attachments,
        snippet=msg.snippet,
        body_text=text_plain,
        body_html=text_html,
        body=display_body,
        body_type=body_type,
        parse_error=body.parse_error if body else None,
        color_scheme_hint=getattr(body, "color_scheme_hint", None) if body else None,
        attachments=[
            AttachmentItem(
                id=a.id,
                filename=a.filename,
                content_type=a.content_type,
                size_bytes=a.size_bytes,
                is_inline=a.is_inline,
                content_id=a.content_id,
            )
            for a in atts
        ],
    )


def account_emails_by_id(
    session: Session, account_ids: list[uuid.UUID]
) -> dict[uuid.UUID, str]:
    if not account_ids:
        return {}
    return {
        rid: email
        for rid, email in session.execute(
            select(Account.id, Account.email).where(Account.id.in_(account_ids))
        ).all()
    }


class AccountInboxStatsOut(BaseModel):
    account_id: uuid.UUID
    unread_count: int | None
    total_count: int | None
    fault_exempt: bool = False


class GlobalStatsOut(BaseModel):
    total_unread: int | None
    total_count: int | None = None
    accounts: list[AccountInboxStatsOut]


def _query_inbox_stats(
    session: Session, *, folder_role: str, group_id: uuid.UUID | None
) -> GlobalStatsOut:
    join_clauses = [
        Folder.account_id == Account.id,
        Folder.role == folder_role,
        Folder.remote_state == FolderRemoteState.ACTIVE.value,
    ]
    if folder_role not in ("all", "important"):
        join_clauses.append(Folder.selectable.is_(True))
    folder_join_cond = and_(*join_clauses)
    stmt = (
        select(
            Account.id.label("account_id"),
            func.count(Folder.id).label("folder_count"),
            func.count(FolderStats.folder_id).label("stats_count"),
            func.sum(FolderStats.unread_count).label("unread_count"),
            func.sum(FolderStats.total_count).label("total_count"),
            func.count(FolderStats.unread_count).label("known_unread_count"),
            Account.credential_state.label("credential_state"),
            Account.connectivity_state.label("connectivity_state"),
        )
        .select_from(Account)
        .outerjoin(Folder, folder_join_cond)
        .outerjoin(FolderStats, FolderStats.folder_id == Folder.id)
        .group_by(Account.id, Account.credential_state, Account.connectivity_state)
        .where(Account.sync_enabled.is_(True))
        .order_by(Account.id.asc())
    )
    if group_id is not None:
        stmt = stmt.where(Account.group_id == group_id)
    accounts: list[AccountInboxStatsOut] = []
    active_accounts: list[AccountInboxStatsOut] = []
    for row in session.execute(stmt).all():
        v = row._mapping
        fc, sc, kuc = (v["folder_count"], v["stats_count"], v["known_unread_count"])
        unread = int(v["unread_count"]) if fc > 0 and fc == kuc else None
        total = int(v["total_count"]) if fc > 0 and fc == sc else None
        cred = str(v["credential_state"] or CredentialState.VALID.value)
        conn = str(v["connectivity_state"] or ConnectivityState.CONNECTED.value)
        exempt = fc == 0 and (
            cred == CredentialState.INVALID.value
            or conn == ConnectivityState.UNREACHABLE.value
        )
        acc_out = AccountInboxStatsOut(
            account_id=v["account_id"],
            unread_count=unread,
            total_count=total,
            fault_exempt=exempt,
        )
        accounts.append(acc_out)
        if not exempt:
            active_accounts.append(acc_out)
    total_unread = (
        None
        if any((a.unread_count is None for a in active_accounts))
        else sum((a.unread_count or 0 for a in active_accounts))
    )
    total_count = (
        None
        if any((a.total_count is None for a in active_accounts))
        else sum((a.total_count or 0 for a in active_accounts))
    )
    return GlobalStatsOut(
        total_unread=total_unread, total_count=total_count, accounts=accounts
    )


def query_global_inbox_stats(
    session: Session, *, folder_role: str = "inbox"
) -> GlobalStatsOut:
    return _query_inbox_stats(session, folder_role=folder_role, group_id=None)


def query_group_inbox_stats(
    session: Session, group_id: uuid.UUID, *, folder_role: str = "inbox"
) -> GlobalStatsOut:
    if session.get(AccountGroup, group_id) is None:
        raise LookupError("group not found")
    return _query_inbox_stats(session, folder_role=folder_role, group_id=group_id)
