from __future__ import annotations
import uuid
from dataclasses import dataclass
from sqlalchemy import select, case, func
from sqlalchemy.orm import Session
from mail_core.mail.application.queries import (
    MessageListItem,
    expand_view_folder_ids,
    messages_by_ids,
    view_scope_folder_ids,
)
from mail_core.mail.domain.folder_views import is_view_folder
from mail_core.mail.storage.models import Folder, MessageSearch, active_folder_clause
from mail_core.search.index import (
    encode_search_cursor,
    search_messages as _search_messages,
    search_messages_with_total as _search_messages_with_total,
)

MAX_SEARCH_OFFSET = 10000
MAX_SEARCH_LIMIT = 200


@dataclass(frozen=True, slots=True)
class SearchPage:
    query: str
    items: list[MessageListItem]
    total: int
    offset: int
    next_offset: int | None
    next_cursor: str | None = None
    unread_total: int = 0


def _validate_search_pagination(*, limit: int, offset: int) -> None:
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or (not 1 <= limit <= MAX_SEARCH_LIMIT)
    ):
        raise ValueError(f"limit must be between 1 and {MAX_SEARCH_LIMIT}")
    if (
        isinstance(offset, bool)
        or not isinstance(offset, int)
        or (not 0 <= offset <= MAX_SEARCH_OFFSET)
    ):
        raise ValueError(f"offset must be between 0 and {MAX_SEARCH_OFFSET}")


def _resolve_search_folder_ids(
    session: Session,
    *,
    account_ids: list[uuid.UUID] | None,
    folder_id: uuid.UUID | None,
    folder_role: str | None,
) -> list[uuid.UUID] | None:
    if folder_id is not None and hasattr(session, "get"):
        folder = session.get(Folder, folder_id)
        if folder is None:
            raise LookupError(f"folder {folder_id} not found")
        if account_ids is not None and folder.account_id not in account_ids:
            raise LookupError(
                f"folder {folder_id} does not belong to specified account"
            )
        return (
            view_scope_folder_ids(session, folder)
            if is_view_folder(folder)
            else [folder.id]
        )
    if folder_role and hasattr(session, "scalars"):
        stmt = select(Folder.id).where(
            Folder.role == folder_role, active_folder_clause()
        )
        if account_ids is not None:
            stmt = stmt.where(Folder.account_id.in_(account_ids))
        return expand_view_folder_ids(session, list(session.scalars(stmt).all()))
    return None


def search_message_ids(
    session: Session,
    *,
    query: str,
    account_ids: list[uuid.UUID] | None = None,
    folder_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[uuid.UUID]:
    _validate_search_pagination(limit=limit, offset=offset)
    return _search_messages(
        session,
        account_ids=account_ids,
        query=query,
        folder_id=folder_id,
        limit=limit,
        offset=offset,
    )


def search_messages_page(
    session: Session,
    *,
    query: str,
    account_ids: list[uuid.UUID] | None = None,
    folder_id: uuid.UUID | None = None,
    folder_role: str | None = None,
    is_read: bool | None = None,
    is_flagged: bool | None = None,
    cursor: str | None = None,
    exact_sender: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> SearchPage:
    _validate_search_pagination(limit=limit, offset=offset)
    resolved_folder_ids = _resolve_search_folder_ids(
        session, account_ids=account_ids, folder_id=folder_id, folder_role=folder_role
    )
    extra_kwargs: dict = {}
    if hasattr(session, "execute"):
        extra_kwargs["return_extended"] = True
    if exact_sender:
        extra_kwargs["exact_sender"] = True
    if resolved_folder_ids is not None:
        extra_kwargs["folder_ids"] = resolved_folder_ids
    if is_read is not None:
        extra_kwargs["is_read"] = is_read
    if is_flagged is not None:
        extra_kwargs["is_flagged"] = is_flagged
    if cursor is not None:
        extra_kwargs["cursor"] = cursor
    raw = _search_messages_with_total(
        session,
        account_ids=account_ids,
        query=query,
        folder_id=folder_id,
        limit=min(MAX_SEARCH_LIMIT, limit + 1)
        if not hasattr(session, "execute") and limit > MAX_SEARCH_LIMIT
        else limit + 1,
        offset=offset,
        **extra_kwargs,
    )
    if len(raw) == 4:
        ids, total, unread_total, ranks = raw
    else:
        ids, total = raw
        unread_total, ranks = (0, {})
    has_more = len(ids) > limit
    ids = ids[:limit]
    items = messages_by_ids(session, ids)
    next_offset = (
        offset + limit if has_more and offset + limit <= MAX_SEARCH_OFFSET else None
    )
    next_cursor = None
    if has_more and items:
        last = items[-1]
        next_cursor = encode_search_cursor(
            ranks.get(last.id, 0.0), last.sort_time, last.id
        )
    return SearchPage(
        query=query,
        items=items,
        total=total,
        offset=offset,
        next_offset=next_offset,
        next_cursor=next_cursor,
        unread_total=unread_total,
    )


def match_contexts(session, ids, query):
    if not ids:
        return {}
    options = []
    for label, field in (("主题", MessageSearch.subject), ("发件人", MessageSearch.from_text),
                         ("收件人", MessageSearch.to_text), ("正文", MessageSearch.body_text)):
        pos = func.strpos(func.lower(field), func.lower(query))
        excerpt = func.substr(field, func.greatest(1, pos - 12), 60 + len(query))
        options.append((pos > 0, func.concat(label, " · ", excerpt)))
    rows = session.execute(select(MessageSearch.message_id, case(*options))
                           .where(MessageSearch.message_id.in_(ids)))
    return {uid: value for uid, value in rows if value}
