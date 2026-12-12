from __future__ import annotations
from mail_core.realtime.events import emit_event
import uuid
from dataclasses import dataclass
from types import SimpleNamespace
from sqlalchemy import or_, select, text as sql_text
from sqlalchemy.orm import Session
from mail_core.mail.application.queries import (
    expand_view_folder_ids,
    view_scope_folder_ids,
)
from mail_core.mail.application.remote_ops import (
    cancel_pending_ops_for_message,
    enqueue_remote_operation,
)
from mail_core.mail.domain.enums import ExecutionOrigin, JobType, OutboxEventType
from mail_core.mail.domain.folder_views import is_syncable_folder, is_view_folder
from mail_core.mail.storage.folder_stats import recompute_folder_stats
from mail_core.mail.storage.models import (
    Account,
    AccountGroup,
    Folder,
    Message,
    MessageLocation,
    active_folder_clause,
    syncable_folder_clauses,
)
from mail_core.search.index import search_match_sql_and_params
from mail_core.sync.jobs import enqueue_job

MARK_ALL_READ_BATCH_SIZE = 500
_PRIMARY_LOCATION_ROLE_PRIORITY = {
    "inbox": 0,
    "archive": 1,
    "sent": 2,
    "drafts": 3,
    "junk": 4,
    "trash": 5,
    "all": 6,
    "other": 7,
}


@dataclass(frozen=True, slots=True)
class MutationResult:
    message_id: uuid.UUID
    account_id: uuid.UUID
    operation_id: uuid.UUID | None
    is_read: bool | None = None
    is_flagged: bool | None = None


@dataclass(frozen=True, slots=True)
class MarkAllReadBatchResult:
    count: int
    last_message_id: uuid.UUID | None


class UnaddressableMessageError(ValueError):
    pass


def _primary_location_sort_key(
    folder_role: str, folder_id: uuid.UUID, *, syncable: bool = True
) -> tuple[int, int, str]:
    return (
        0 if syncable else 1,
        _PRIMARY_LOCATION_ROLE_PRIORITY.get(
            folder_role, len(_PRIMARY_LOCATION_ROLE_PRIORITY)
        ),
        str(folder_id),
    )


def _resolve_primary_syncable_location(
    session: Session, message_id: uuid.UUID
) -> tuple[Folder | None, MessageLocation | None, bool]:
    rows = session.execute(
        select(MessageLocation, Folder)
        .join(Folder, MessageLocation.folder_id == Folder.id)
        .where(MessageLocation.message_id == message_id)
    ).all()
    if not rows:
        return (None, None, False)
    syncable_rows = [
        (loc, folder) for loc, folder in rows if is_syncable_folder(folder)
    ]
    if not syncable_rows:
        return (None, None, True)
    loc, folder = min(
        syncable_rows,
        key=lambda r: _primary_location_sort_key(r[1].role, r[1].id, syncable=True),
    )
    return (folder, loc, True)


def _primary_location(
    session: Session, message_id: uuid.UUID
) -> tuple[Folder | None, MessageLocation | None]:
    folder, loc, _ = _resolve_primary_syncable_location(session, message_id)
    return (folder, loc)


def _resolve_writeback_folder_remote(
    folder: Folder | None, *, has_locations: bool
) -> str | None:
    return (
        folder.remote_id if folder is not None else None if has_locations else "INBOX"
    )


def _resolve_batch_writeback_folder_remote(
    folders: list[tuple[uuid.UUID, str, str, bool]],
) -> str | None:
    syncable = [row for row in folders if row[3]]
    if not syncable:
        return _resolve_writeback_folder_remote(None, has_locations=bool(folders))
    return min(
        syncable, key=lambda r: _primary_location_sort_key(r[2], r[0], syncable=True)
    )[1]


def _all_location_folder_ids(
    session: Session, message_id: uuid.UUID
) -> list[uuid.UUID]:
    return list(
        session.scalars(
            select(MessageLocation.folder_id)
            .where(MessageLocation.message_id == message_id)
            .distinct()
        ).all()
    )


def _recompute_stats_for_folders(
    session: Session, *, account_id: uuid.UUID, folder_ids: list[uuid.UUID]
) -> None:
    for fid in folder_ids:
        recompute_folder_stats(session, fid)
        emit_event(
            session,
            event_type=OutboxEventType.FOLDER_STATS_UPDATED.value,
            account_id=account_id,
            payload={"folder_id": str(fid)},
        )


def _wake_push(session: Session, account_id: uuid.UUID) -> None:
    enqueue_job(
        session,
        job_type=JobType.REMOTE_OPERATION_PUSH.value,
        execution_origin=ExecutionOrigin.FOREGROUND,
        account_id=account_id,
        payload={},
        priority=40,
        dedupe_key=f"remote-op-push:{account_id}",
    )


def _has_provider_remote_id(msg: Message) -> bool:
    return isinstance(msg.remote_id, str) and bool(msg.remote_id.strip())


def _bump_intent_revision(msg: Message) -> int:
    next_rev = int(getattr(msg, "intent_revision", 0) or 0) + 1
    msg.intent_revision = next_rev
    return next_rev


def set_message_read(
    session: Session, message_id: uuid.UUID, *, is_read: bool = True
) -> MutationResult:
    msg = session.get(Message, message_id)
    if msg is None:
        raise LookupError("message not found")
    msg.is_read = is_read
    intent_rev = _bump_intent_revision(msg)
    folder_ids = _all_location_folder_ids(session, message_id)
    folder, _loc, has_locations = _resolve_primary_syncable_location(
        session, message_id
    )
    target_folder_remote = _resolve_writeback_folder_remote(
        folder, has_locations=has_locations
    )
    operation_id = None
    if _has_provider_remote_id(msg) and target_folder_remote is not None:
        op = enqueue_remote_operation(
            session,
            account_id=msg.account_id,
            entity_key=f"msg:{msg.remote_id}:read",
            op_type="mark_read",
            desired_state={
                "remote_id": msg.remote_id,
                "folder_remote_id": target_folder_remote,
                "is_read": is_read,
                "message_id": str(msg.id),
                "intent_revision": intent_rev,
            },
            idempotency_key=f"{msg.id}:read:{int(is_read)}",
        )
        operation_id = op.id
    emit_event(
        session,
        event_type=OutboxEventType.MESSAGE_UPSERTED.value,
        account_id=msg.account_id,
        payload={"message_id": str(msg.id), "is_read": is_read},
    )
    _recompute_stats_for_folders(
        session, account_id=msg.account_id, folder_ids=folder_ids
    )
    if operation_id is not None:
        _wake_push(session, msg.account_id)
    session.flush()
    return MutationResult(
        message_id=msg.id,
        account_id=msg.account_id,
        operation_id=operation_id,
        is_read=is_read,
    )


def set_message_flagged(
    session: Session, message_id: uuid.UUID, *, is_flagged: bool = True
) -> MutationResult:
    msg = session.get(Message, message_id)
    if msg is None:
        raise LookupError("message not found")
    msg.is_flagged = is_flagged
    intent_rev = _bump_intent_revision(msg)
    folder, _loc, has_locations = _resolve_primary_syncable_location(
        session, message_id
    )
    target_folder_remote = _resolve_writeback_folder_remote(
        folder, has_locations=has_locations
    )
    operation_id = None
    if _has_provider_remote_id(msg) and target_folder_remote is not None:
        op = enqueue_remote_operation(
            session,
            account_id=msg.account_id,
            entity_key=f"msg:{msg.remote_id}:flag",
            op_type="set_flag",
            desired_state={
                "remote_id": msg.remote_id,
                "folder_remote_id": target_folder_remote,
                "is_flagged": is_flagged,
                "message_id": str(msg.id),
                "intent_revision": intent_rev,
            },
            idempotency_key=f"{msg.id}:flag:{int(is_flagged)}",
        )
        operation_id = op.id
    emit_event(
        session,
        event_type=OutboxEventType.MESSAGE_UPSERTED.value,
        account_id=msg.account_id,
        payload={"message_id": str(msg.id), "is_flagged": is_flagged},
    )
    if operation_id is not None:
        _wake_push(session, msg.account_id)
    session.flush()
    return MutationResult(
        message_id=msg.id,
        account_id=msg.account_id,
        operation_id=operation_id,
        is_flagged=is_flagged,
    )


def _resolve_imap_trash_folder(session: Session, account_id: uuid.UUID) -> str:
    folders = list(
        session.scalars(
            select(Folder).where(
                Folder.account_id == account_id,
                Folder.role == "trash",
                *syncable_folder_clauses(),
            )
        ).all()
    )
    if len(folders) == 1 and folders[0].remote_id and folders[0].remote_id.strip():
        return folders[0].remote_id
    if not folders:
        raise UnaddressableMessageError("no selectable trash folder found for account")
    raise UnaddressableMessageError(
        "multiple ambiguous trash folders found for account"
    )


def trash_message(session: Session, message_id: uuid.UUID) -> MutationResult:
    msg = session.get(Message, message_id)
    if msg is None:
        raise LookupError("message not found")
    if not _has_provider_remote_id(msg):
        raise UnaddressableMessageError("message has no verified provider remote id")
    account = session.get(Account, msg.account_id)
    folder_ids = _all_location_folder_ids(session, message_id)
    folder, _loc, has_locations = _resolve_primary_syncable_location(
        session, message_id
    )
    target_folder_remote = _resolve_writeback_folder_remote(
        folder, has_locations=has_locations
    )
    cancel_pending_ops_for_message(
        session, account_id=msg.account_id, remote_id=msg.remote_id
    )
    operation_id = None
    if target_folder_remote is not None:
        desired: dict[str, object] = {
            "remote_id": msg.remote_id,
            "folder_remote_id": target_folder_remote,
        }
        if account and account.provider == "imap":
            desired["trash_folder_remote_id"] = _resolve_imap_trash_folder(
                session, msg.account_id
            )
        op = enqueue_remote_operation(
            session,
            account_id=msg.account_id,
            entity_key=f"msg:{msg.remote_id}:trash",
            op_type="trash",
            desired_state=desired,
            idempotency_key=f"{msg.id}:trash",
        )
        operation_id = op.id
    account_id = msg.account_id
    emit_event(
        session,
        event_type=OutboxEventType.MESSAGE_REMOVED.value,
        account_id=account_id,
        payload={"message_id": str(message_id)},
    )
    for loc in list(
        session.scalars(
            select(MessageLocation).where(MessageLocation.message_id == message_id)
        ).all()
    ):
        session.delete(loc)
    session.delete(msg)
    session.flush()
    _recompute_stats_for_folders(session, account_id=account_id, folder_ids=folder_ids)
    if operation_id is not None:
        _wake_push(session, account_id)
    session.flush()
    return MutationResult(
        message_id=message_id, account_id=account_id, operation_id=operation_id
    )


def _mark_all_read_query(
    session: Session,
    *,
    account_id: uuid.UUID | None,
    folder_role: str | None,
    folder_id: uuid.UUID | None,
    is_flagged: bool | None,
    query: str | None,
    group_id: uuid.UUID | None,
    account_ids: list[uuid.UUID] | None,
    after_message_id: uuid.UUID | None,
    limit: int,
):
    if (
        group_id is not None
        and account_ids is None
        and (session.get(AccountGroup, group_id) is None)
    ):
        raise LookupError("group not found")
    unread_pred = or_(Message.is_read.is_(False), Message.is_read.is_(None))
    if folder_id is not None:
        folder = session.get(Folder, folder_id)
        if folder is None:
            raise LookupError(f"folder {folder_id} not found")
        if account_id is not None and folder.account_id != account_id:
            raise LookupError(
                f"folder {folder_id} does not belong to specified account"
            )
        if group_id is not None:
            account = session.get(Account, folder.account_id)
            if account is None or account.group_id != group_id:
                raise LookupError("folder does not belong to specified group")
        if is_view_folder(folder):
            scope_fids = view_scope_folder_ids(session, folder)
            if not scope_fids:
                return None
            stmt = (
                select(Message)
                .join(MessageLocation, MessageLocation.message_id == Message.id)
                .where(MessageLocation.folder_id.in_(scope_fids), unread_pred)
            )
        else:
            stmt = (
                select(Message)
                .join(MessageLocation, MessageLocation.message_id == Message.id)
                .where(MessageLocation.folder_id == folder_id, unread_pred)
            )
    else:
        role = folder_role or "inbox"
        if role in ("all", "important"):
            f_stmt = select(Folder.id).where(
                Folder.role == role, active_folder_clause()
            )
            if account_id is not None:
                f_stmt = f_stmt.where(Folder.account_id == account_id)
            elif account_ids is not None:
                f_stmt = f_stmt.where(Folder.account_id.in_(account_ids))
            scope_fids = expand_view_folder_ids(
                session, list(session.scalars(f_stmt).all())
            )
            if not scope_fids:
                return None
            stmt = (
                select(Message)
                .join(MessageLocation, MessageLocation.message_id == Message.id)
                .where(MessageLocation.folder_id.in_(scope_fids), unread_pred)
            )
        else:
            stmt = (
                select(Message)
                .join(MessageLocation, MessageLocation.message_id == Message.id)
                .join(Folder, MessageLocation.folder_id == Folder.id)
                .where(Folder.role == role, active_folder_clause(), unread_pred)
            )
    if account_id is not None:
        stmt = stmt.where(Message.account_id == account_id)
    if account_ids is not None:
        stmt = stmt.where(Message.account_id.in_(account_ids))
    elif group_id is not None:
        stmt = stmt.where(
            Message.account_id.in_(
                select(Account.id).where(Account.group_id == group_id)
            )
        )
    if is_flagged is not None:
        stmt = stmt.where(Message.is_flagged == is_flagged)
    if query is not None and query.strip():
        match_sql, match_params = search_match_sql_and_params(
            query.strip(), alias="ms."
        )
        stmt = stmt.where(
            sql_text(
                f"EXISTS (SELECT 1 FROM message_search ms WHERE ms.message_id = messages.id AND {match_sql})"
            ).bindparams(**match_params)
        )
    if after_message_id is not None:
        stmt = stmt.where(Message.id > after_message_id)
    return stmt.distinct().order_by(Message.id).limit(limit)


def mark_all_messages_read(
    session: Session,
    *,
    account_id: uuid.UUID | None = None,
    folder_role: str | None = "inbox",
    folder_id: uuid.UUID | None = None,
    is_flagged: bool | None = None,
    query: str | None = None,
    group_id: uuid.UUID | None = None,
    account_ids: list[uuid.UUID] | None = None,
    after_message_id: uuid.UUID | None = None,
    limit: int = MARK_ALL_READ_BATCH_SIZE,
) -> MarkAllReadBatchResult:
    limit = min(max(limit, 1), MARK_ALL_READ_BATCH_SIZE)
    stmt = _mark_all_read_query(
        session,
        account_id=account_id,
        folder_role=folder_role,
        folder_id=folder_id,
        is_flagged=is_flagged,
        query=query,
        group_id=group_id,
        account_ids=account_ids,
        after_message_id=after_message_id,
        limit=limit,
    )
    if stmt is None:
        return MarkAllReadBatchResult(count=0, last_message_id=None)
    messages = list(session.scalars(stmt).all())
    if not messages:
        return MarkAllReadBatchResult(count=0, last_message_id=None)
    loc_rows = session.execute(
        select(
            MessageLocation.message_id,
            MessageLocation.folder_id,
            Folder.remote_id,
            Folder.role,
            Folder.kind,
            Folder.selectable,
            Folder.remote_state,
        )
        .join(Folder, MessageLocation.folder_id == Folder.id)
        .where(MessageLocation.message_id.in_([m.id for m in messages]))
    ).all()
    msg_folders: dict[uuid.UUID, list[tuple[uuid.UUID, str, str, bool]]] = {}
    for mid, fid, f_remote_id, role, kind, selectable, remote_state in loc_rows:
        syncable = is_syncable_folder(
            SimpleNamespace(kind=kind, selectable=selectable, remote_state=remote_state)
        )
        msg_folders.setdefault(mid, []).append(
            (fid, f_remote_id or "INBOX", role, syncable)
        )
    affected_accounts: set[uuid.UUID] = set()
    remote_operation_accounts: set[uuid.UUID] = set()
    affected_folders_by_account: dict[uuid.UUID, set[uuid.UUID]] = {}
    for msg in messages:
        msg.is_read = True
        intent_rev = _bump_intent_revision(msg)
        affected_accounts.add(msg.account_id)
        folders = msg_folders.get(msg.id, [])
        affected_folders_by_account.setdefault(msg.account_id, set()).update(
            (fid for fid, *_ in folders)
        )
        primary_folder_remote = _resolve_batch_writeback_folder_remote(folders)
        if _has_provider_remote_id(msg) and primary_folder_remote is not None:
            enqueue_remote_operation(
                session,
                account_id=msg.account_id,
                entity_key=f"msg:{msg.remote_id}:read",
                op_type="mark_read",
                desired_state={
                    "remote_id": msg.remote_id,
                    "folder_remote_id": primary_folder_remote,
                    "is_read": True,
                    "message_id": str(msg.id),
                    "intent_revision": intent_rev,
                },
                idempotency_key=f"{msg.id}:read:1",
            )
            remote_operation_accounts.add(msg.account_id)
        emit_event(
            session,
            event_type=OutboxEventType.MESSAGE_UPSERTED.value,
            account_id=msg.account_id,
            payload={"message_id": str(msg.id), "is_read": True},
        )
    for acc_id in affected_accounts:
        _recompute_stats_for_folders(
            session,
            account_id=acc_id,
            folder_ids=list(affected_folders_by_account.get(acc_id, set())),
        )
    for acc_id in remote_operation_accounts:
        _wake_push(session, acc_id)
    session.flush()
    return MarkAllReadBatchResult(count=len(messages), last_message_id=messages[-1].id)
