from __future__ import annotations
import base64
import uuid
from datetime import datetime, timezone
from typing import Any, Sequence
from sqlalchemy import select, text as sql_text
from sqlalchemy.orm import Session
from mail_core.mail.application.queries import InvalidCursor
from mail_core.mail.storage.models import Message, MessageBody, MessageSearch

MAX_SEARCH_QUERY_LENGTH = 256
MAX_RANKED_CANDIDATES = 10001
_MATCH_TEMPLATE = "\n    (\n        {alias}document @@ plainto_tsquery('simple', :q)\n        OR {alias}from_text ILIKE '%' || :like_q || '%' ESCAPE E'\\\\'\n        OR {alias}to_text ILIKE '%' || :like_q || '%' ESCAPE E'\\\\'\n        OR {alias}subject ILIKE '%' || :like_q || '%' ESCAPE E'\\\\'\n        OR {alias}from_text % :q\n        OR {alias}to_text % :q\n    )\n"
_MATCH = _MATCH_TEMPLATE.format(alias="")


def _format_recipient_text(addresses: Sequence[Any] | None) -> str:
    if not addresses:
        return ""
    parts: list[str] = []
    for item in addresses:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, dict):
            if item.get("name"):
                parts.append(str(item["name"]))
            if item.get("address"):
                parts.append(str(item["address"]))
        elif item:
            parts.append(str(item))
    return " ".join(parts)


def _message_recipient_text(msg: object) -> str:
    parts = [
        _format_recipient_text(getattr(msg, "to_addresses", None)),
        _format_recipient_text(getattr(msg, "cc_addresses", None)),
    ]
    return " ".join((p for p in parts if p))


def upsert_message_search(
    session: Session, *, message_id: uuid.UUID, body_text: str | None = None
) -> MessageSearch:
    msg = session.get(Message, message_id)
    if msg is None:
        raise ValueError(f"message {message_id} not found")
    if body_text is None:
        body = session.get(MessageBody, message_id)
        body_text = (body.text_plain if body else None) or msg.snippet or ""
    row = session.get(MessageSearch, message_id)
    if row is None:
        row = MessageSearch(message_id=message_id, account_id=msg.account_id)
        session.add(row)
    row.account_id = msg.account_id
    row.subject = msg.subject or ""
    row.from_text = " ".join((x for x in [msg.from_name, msg.from_address] if x))
    row.to_text = _message_recipient_text(msg)
    row.body_text = body_text or ""
    row.updated_at = datetime.now(timezone.utc)
    session.flush()
    return row


def upsert_message_search_batch(
    session: Session, *, messages: Sequence[Message]
) -> None:
    by_id = {m.id: m for m in messages}
    if not by_id:
        return
    mids = list(by_id)
    bodies = {
        b.message_id: b
        for b in session.scalars(
            select(MessageBody).where(MessageBody.message_id.in_(mids))
        )
    }
    rows = {
        r.message_id: r
        for r in session.scalars(
            select(MessageSearch).where(MessageSearch.message_id.in_(mids))
        )
    }
    for pending in session.new:
        if isinstance(pending, MessageBody) and pending.message_id in by_id:
            bodies[pending.message_id] = pending
        elif isinstance(pending, MessageSearch) and pending.message_id in by_id:
            rows[pending.message_id] = pending
    now = datetime.now(timezone.utc)
    for m in by_id.values():
        body = bodies.get(m.id)
        row = rows.get(m.id)
        if row is None:
            row = MessageSearch(message_id=m.id, account_id=m.account_id)
            rows[m.id] = row
            session.add(row)
        row.account_id = m.account_id
        row.subject = m.subject or ""
        row.from_text = " ".join((x for x in [m.from_name, m.from_address] if x))
        row.to_text = _message_recipient_text(m)
        row.body_text = (body.text_plain if body else None) or m.snippet or ""
        row.updated_at = now
    session.flush()


def _escape_like_literal(query: str) -> str:
    return query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _clamp_search_limit(limit: int) -> int:
    return min(200, max(1, int(limit)))


def _bounded_query(query: str) -> str:
    return query[:MAX_SEARCH_QUERY_LENGTH]


def encode_search_cursor(
    rank: float, sort_time: datetime | None, message_id: uuid.UUID
) -> str:
    ts = sort_time.isoformat() if sort_time is not None else ""
    raw = f"{rank:.9f}|{ts}|{message_id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_search_cursor(token: str) -> tuple[float, datetime | None, uuid.UUID]:
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode()
        rank_s, ts_s, mid_s = raw.split("|", 2)
        if not mid_s.strip():
            raise InvalidCursor("invalid cursor")
        return (
            float(rank_s),
            datetime.fromisoformat(ts_s) if ts_s.strip() else None,
            uuid.UUID(mid_s),
        )
    except InvalidCursor:
        raise
    except Exception as exc:
        raise InvalidCursor("invalid cursor") from exc


def search_match_sql_and_params(
    query: str, *, alias: str = "ms."
) -> tuple[str, dict[str, Any]]:
    bounded = _bounded_query(query)
    return (
        _MATCH_TEMPLATE.format(alias=alias),
        {"q": bounded, "like_q": _escape_like_literal(bounded)},
    )


def _filters(
    query: str,
    account_ids: list[uuid.UUID] | None,
    folder_id: uuid.UUID | None,
    *,
    folder_ids: list[uuid.UUID] | None = None,
    is_read: bool | None = None,
    is_flagged: bool | None = None,
    alias: str = "",
    joined_messages: bool = False,
) -> tuple[str, dict[str, Any]]:
    bounded = _bounded_query(query)
    params: dict[str, Any] = {"q": bounded, "like_q": _escape_like_literal(bounded)}
    filters: list[str] = []
    if account_ids is not None:
        filters.append(f"{alias}account_id = ANY(:account_ids)")
        params["account_ids"] = account_ids
    if folder_ids is not None:
        filters.append(
            f"EXISTS (SELECT 1 FROM message_locations ml WHERE ml.message_id = {alias}message_id AND ml.folder_id = ANY(:folder_ids))"
        )
        params["folder_ids"] = folder_ids
    elif folder_id is not None:
        filters.append(
            f"EXISTS (SELECT 1 FROM message_locations ml WHERE ml.message_id = {alias}message_id AND ml.folder_id = :folder_id)"
        )
        params["folder_id"] = folder_id
    if joined_messages:
        if is_read is not None:
            filters.append("m.is_read = :is_read")
            params["is_read"] = is_read
        if is_flagged is not None:
            filters.append("m.is_flagged = :is_flagged")
            params["is_flagged"] = is_flagged
    return ("AND " + " AND ".join(filters) if filters else "", params)


def search_messages(
    session: Session,
    *,
    account_ids: list[uuid.UUID] | None,
    query: str,
    folder_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[uuid.UUID]:
    """Match document FTS (subject, from_text, to_text, body_text) plus ILIKE/trigram fallbacks on from_text, to_text, and subject."""
    if not query.strip():
        return []
    scope_filter, params = _filters(query, account_ids, folder_id)
    params.update(limit=_clamp_search_limit(limit), offset=max(0, offset))
    rows = session.execute(
        sql_text(
            f"\n            SELECT message_id\n            FROM message_search\n            WHERE {_MATCH}\n            {scope_filter}\n            ORDER BY ts_rank(document, plainto_tsquery('simple', :q)) DESC, updated_at DESC, message_id DESC\n            LIMIT :limit OFFSET :offset\n            "
        ),
        params,
    ).all()
    return [r[0] for r in rows]


def count_messages(
    session: Session,
    *,
    account_ids: list[uuid.UUID] | None,
    query: str,
    folder_id: uuid.UUID | None = None,
) -> int:
    if not query.strip():
        return 0
    scope_filter, params = _filters(query, account_ids, folder_id)
    return int(
        session.execute(
            sql_text(
                f"SELECT count(*) FROM message_search WHERE {_MATCH} {scope_filter}"
            ),
            params,
        ).scalar()
        or 0
    )


def search_messages_with_total(
    session: Session,
    *,
    account_ids: list[uuid.UUID] | None,
    query: str,
    folder_id: uuid.UUID | None = None,
    limit: int = 50,
    offset: int = 0,
    folder_ids: list[uuid.UUID] | None = None,
    is_read: bool | None = None,
    is_flagged: bool | None = None,
    cursor: str | None = None,
    return_extended: bool = False,
    exact_sender: bool = False,
) -> (
    tuple[list[uuid.UUID], int]
    | tuple[list[uuid.UUID], int, int, dict[uuid.UUID, float]]
):
    if not query.strip():
        return ([], 0, 0, {}) if return_extended else ([], 0)
    if folder_ids is not None and (not folder_ids):
        return ([], 0, 0, {}) if return_extended else ([], 0)
    clamped_limit = (
        min(201, max(1, int(limit))) if return_extended else _clamp_search_limit(limit)
    )
    safe_offset = max(0, offset)
    if (
        not return_extended
        and not exact_sender
        and folder_ids is None
        and (is_read is None)
        and (is_flagged is None)
        and (cursor is None)
    ):
        scope_filter, params = _filters(query, account_ids, folder_id)
        params.update(
            limit=clamped_limit, offset=safe_offset, top_k=MAX_RANKED_CANDIDATES
        )
        rows = session.execute(
            sql_text(
                f"\n                WITH ranked AS (\n                    SELECT message_id\n                    FROM message_search\n                    WHERE {_MATCH}\n                    {scope_filter}\n                    ORDER BY ts_rank(document, plainto_tsquery('simple', :q)) DESC, updated_at DESC, message_id DESC\n                    LIMIT :top_k\n                )\n                SELECT message_id, count(*) OVER () AS total_count\n                FROM ranked\n                LIMIT :limit OFFSET :offset\n                "
            ),
            params,
        ).all()
        if not rows:
            total = (
                count_messages(
                    session, account_ids=account_ids, query=query, folder_id=folder_id
                )
                if safe_offset
                else 0
            )
            return ([], total)
        return ([r[0] for r in rows], int(rows[0][1] or 0))
    base_filter, base_params = _filters(
        query,
        account_ids,
        folder_id,
        folder_ids=folder_ids,
        is_read=None,
        is_flagged=is_flagged,
        alias="ms.",
        joined_messages=True,
    )
    match_ms = _MATCH_TEMPLATE.format(alias="ms.")
    if exact_sender:
        match_ms = "lower(m.from_address) = lower(:sender)"
        base_params["sender"] = query.strip()
    base_params.update(
        limit=clamped_limit,
        offset=0 if cursor else safe_offset,
        top_k=MAX_RANKED_CANDIDATES,
    )
    post_filters: list[str] = []
    if is_read is not None:
        post_filters.append("is_read = :is_read")
        base_params["is_read"] = is_read
    if cursor is not None:
        c_rank, c_time, c_id = decode_search_cursor(cursor)
        base_params.update(c_rank=c_rank, c_id=c_id)
        if c_time is None:
            post_filters.append(
                "(rank < :c_rank - 1e-7 OR (ABS(rank - :c_rank) <= 1e-7 AND sort_time IS NULL AND message_id < :c_id))"
            )
        else:
            base_params["c_time"] = c_time
            post_filters.append(
                "(rank < :c_rank - 1e-7 OR (ABS(rank - :c_rank) <= 1e-7 AND (sort_time IS NULL OR sort_time < :c_time OR (sort_time = :c_time AND message_id < :c_id))))"
            )
    post_where = "WHERE " + " AND ".join(post_filters) if post_filters else ""
    rows = session.execute(
        sql_text(
            f"\n            WITH base AS (\n                SELECT ms.message_id,\n                       CAST(ts_rank(ms.document, plainto_tsquery('simple', :q)) AS DOUBLE PRECISION) AS rank,\n                       m.sort_time,\n                       m.is_read\n                FROM message_search ms\n                JOIN messages m ON m.id = ms.message_id\n                WHERE {match_ms}\n                {base_filter}\n                ORDER BY rank DESC, m.sort_time DESC NULLS LAST, ms.message_id DESC\n                LIMIT :top_k\n            ),\n            totals AS (\n                SELECT count(*) AS scope_total,\n                       count(*) FILTER (WHERE is_read IS FALSE OR is_read IS NULL) AS unread_total,\n                       count(*) FILTER (WHERE {('is_read = :is_read' if is_read is not None else 'TRUE')}) AS filtered_total\n                FROM base\n            ),\n            paged AS (\n                SELECT message_id, rank, sort_time, row_number() OVER (ORDER BY rank DESC, sort_time DESC NULLS LAST, message_id DESC) AS ord\n                FROM base\n                {post_where}\n                ORDER BY rank DESC, sort_time DESC NULLS LAST, message_id DESC\n                LIMIT :limit OFFSET :offset\n            )\n            SELECT p.message_id, t.filtered_total, t.unread_total, p.rank\n            FROM totals t\n            LEFT JOIN paged p ON TRUE\n            ORDER BY p.ord ASC NULLS LAST\n            "
        ),
        base_params,
    ).all()
    if not rows:
        return ([], 0, 0, {}) if return_extended else ([], 0)
    filtered_total = int(rows[0][1] or 0)
    unread_total = int(rows[0][2] or 0)
    ids: list[uuid.UUID] = []
    ranks: dict[uuid.UUID, float] = {}
    for mid, _tot, _unr, rnk in rows:
        if mid is not None:
            ids.append(mid)
            ranks[mid] = float(rnk or 0.0)
    if return_extended:
        return (ids, filtered_total, unread_total, ranks)
    return (ids, filtered_total)
