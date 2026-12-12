from __future__ import annotations
import uuid
from datetime import datetime, timezone
from sqlalchemy import distinct, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from mail_core.mail.domain.folder_views import (
    CONTAINER,
    EXCLUDED_FROM_ALL_VIEW_ROLES,
    VIEW,
    is_important_view,
    is_view_folder,
)
from mail_core.mail.storage.models import (
    Folder,
    FolderStats,
    Message,
    MessageLocation,
    active_folder_clause,
)


def _ensure_stats_row(session: Session, folder_id: uuid.UUID) -> FolderStats:
    stats = session.get(FolderStats, folder_id, with_for_update=True)
    if stats is not None:
        session.flush()
        return stats
    for _ in range(3):
        candidate = FolderStats(folder_id=folder_id)
        try:
            with session.begin_nested():
                session.add(candidate)
                session.flush()
            return candidate
        except IntegrityError:
            stats = session.get(FolderStats, folder_id, with_for_update=True)
            if stats is not None:
                return stats
    raise RuntimeError(
        f"folder_stats row for folder {folder_id} did not materialise after retries"
    )


def _compute_scope_counts(
    session: Session, folder_ids: list[uuid.UUID], *, distinct_messages: bool
) -> tuple[int, int | None]:
    if not folder_ids:
        return (0, 0)
    if distinct_messages:
        total, unread, unknown = session.execute(
            select(
                func.count(distinct(Message.id)),
                func.count(distinct(Message.id)).filter(Message.is_read.is_(False)),
                func.count(distinct(Message.id)).filter(Message.is_read.is_(None)),
            )
            .select_from(MessageLocation)
            .join(Message, Message.id == MessageLocation.message_id)
            .where(MessageLocation.folder_id.in_(folder_ids))
        ).one()
    else:
        total, unread, unknown = session.execute(
            select(
                func.count(),
                func.count().filter(Message.is_read.is_(False)),
                func.count().filter(Message.is_read.is_(None)),
            )
            .select_from(MessageLocation)
            .join(Message, Message.id == MessageLocation.message_id)
            .where(MessageLocation.folder_id == folder_ids[0])
        ).one()
    return (int(total or 0), None if unknown else int(unread or 0))


def _all_view_source_folder_ids(
    session: Session, account_id: uuid.UUID
) -> list[uuid.UUID]:
    return list(
        session.scalars(
            select(Folder.id).where(
                Folder.account_id == account_id,
                Folder.kind == CONTAINER,
                active_folder_clause(),
                Folder.role.notin_(EXCLUDED_FROM_ALL_VIEW_ROLES),
            )
        )
    )


def recompute_folder_stats(
    session: Session, folder_id: uuid.UUID, *, _refresh_views: bool = True
) -> FolderStats:
    stats = _ensure_stats_row(session, folder_id)
    folder = session.get(Folder, folder_id)
    now = datetime.now(timezone.utc)
    if folder is not None and is_view_folder(folder):
        scope_ids = (
            [folder.id]
            if is_important_view(folder)
            else _all_view_source_folder_ids(session, folder.account_id)
        )
        total, unread = _compute_scope_counts(
            session, scope_ids, distinct_messages=not is_important_view(folder)
        )
    else:
        total, unread = _compute_scope_counts(
            session, [folder_id], distinct_messages=False
        )
    stats.total_count = total
    stats.unread_count = unread
    stats.updated_at = now
    if (
        _refresh_views
        and folder is not None
        and (folder.kind == CONTAINER)
        and (folder.role not in EXCLUDED_FROM_ALL_VIEW_ROLES)
    ):
        all_views = list(
            session.scalars(
                select(Folder.id).where(
                    Folder.account_id == folder.account_id,
                    Folder.kind == VIEW,
                    active_folder_clause(),
                )
            )
        )
        for view_id in all_views:
            view_folder = session.get(Folder, view_id)
            if view_folder is not None and (not is_important_view(view_folder)):
                recompute_folder_stats(session, view_id, _refresh_views=False)
    return stats
