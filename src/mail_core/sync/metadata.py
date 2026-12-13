from __future__ import annotations
from mail_core.realtime.events import emit_event
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from mail_core.mail.domain.enums import ArchiveState, OutboxEventType
from mail_core.mail.storage.folder_stats import recompute_folder_stats
from mail_core.mail.storage.models import (
    Account,
    Folder,
    FolderStats,
    Message,
    MessageLocation,
)
from mail_core.providers.base import MetadataPage, RemoteMessageMeta
from mail_core.search.index import upsert_message_search_batch
from mail_core.sync.checkpoints import commit_checkpoint
from mail_core.sync.leases import assert_fencing

_META_FIELDS = (
    "subject",
    "from_address",
    "from_name",
    "sort_time",
    "is_read",
    "has_attachments",
    "is_flagged",
    "internet_message_id",
    "snippet",
    "size_bytes",
)


@dataclass(frozen=True, slots=True)
class MetadataApplyResult:
    upserted: int
    exhausted: bool
    cursor: dict


@dataclass(frozen=True, slots=True)
class UpsertOutcome:
    message: Message
    created: bool
    changed: bool
    location_created: bool = False
    location_removed: bool = False
    view_membership_changed: bool = False
    read_changed: bool = False


def sync_label_view_memberships(
    session: Session,
    *,
    message_id: uuid.UUID,
    labels: tuple[str, ...],
    label_view_folders: dict[str, uuid.UUID],
    view_locs: dict[tuple[uuid.UUID, uuid.UUID], MessageLocation],
) -> tuple[bool, bool]:
    if not label_view_folders:
        return (False, False)
    present = set(labels)
    desired = {fid for label, fid in label_view_folders.items() if label in present}
    added = removed = False
    for view_fid in set(label_view_folders.values()):
        key = (message_id, view_fid)
        if view_fid in desired:
            if key not in view_locs:
                vloc = MessageLocation(message_id=message_id, folder_id=view_fid)
                session.add(vloc)
                view_locs[key] = vloc
                added = True
        else:
            vloc = view_locs.pop(key, None)
            if vloc is not None:
                session.delete(vloc)
                removed = True
    return (added, removed)


def _dedupe_metas(metas: list[RemoteMessageMeta]) -> list[RemoteMessageMeta]:
    seen: set[str] = set()
    out: list[RemoteMessageMeta] = []
    for meta in metas:
        if meta.remote_id not in seen:
            seen.add(meta.remote_id)
            out.append(meta)
    return out


def upsert_messages(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    metas: list[RemoteMessageMeta],
    label_view_folders: dict[str, uuid.UUID] | None = None,
    pre_fetch_settled_revisions: dict[str, int] | None = None,
) -> list[UpsertOutcome]:
    # Flush caller-pending rows (e.g. a just-seeded location) so existence
    # queries below see them; the in-process lease no longer flushes for us.
    try:
        session.flush()
    except Exception:
        pass
    metas = _dedupe_metas(list(metas))
    if not metas:
        return []
    remote_ids = [m.remote_id for m in metas]
    existing = {
        m.remote_id: m
        for m in session.scalars(
            select(Message).where(
                Message.account_id == account_id, Message.remote_id.in_(remote_ids)
            )
        )
    }
    locs: dict[uuid.UUID, MessageLocation] = {}
    if existing:
        locs = {
            loc.message_id: loc
            for loc in session.scalars(
                select(MessageLocation).where(
                    MessageLocation.folder_id == folder_id,
                    MessageLocation.message_id.in_([m.id for m in existing.values()]),
                )
            )
        }
    now = datetime.now(timezone.utc)
    view_ids = set((label_view_folders or {}).values())
    view_locs: dict[tuple[uuid.UUID, uuid.UUID], MessageLocation] = {}
    if view_ids and existing:
        for loc in session.scalars(
            select(MessageLocation).where(
                MessageLocation.folder_id.in_(view_ids),
                MessageLocation.message_id.in_([m.id for m in existing.values()]),
            )
        ):
            view_locs[loc.message_id, loc.folder_id] = loc
    from mail_core.sync.remote_push import get_unconverged_field_intents

    intents_kwargs: dict = {"now": now}
    if pre_fetch_settled_revisions is not None:
        intents_kwargs["pre_fetch_settled_revisions"] = pre_fetch_settled_revisions
        intents_kwargs["existing_messages"] = existing
    intents = get_unconverged_field_intents(
        session, account_id, remote_ids, **intents_kwargs
    )
    out: list[UpsertOutcome] = []
    for meta in metas:
        msg = existing.get(meta.remote_id)
        created = msg is None
        location_created = False
        if created:
            msg = Message(
                id=uuid.uuid4(),
                account_id=account_id,
                remote_id=meta.remote_id,
                sort_time=meta.sort_time,
                archive_state=ArchiveState.METADATA_SYNCED.value,
            )
            session.add(msg)
            new_loc = MessageLocation(
                message_id=msg.id, folder_id=folder_id, uid=meta.uid
            )
            session.add(new_loc)
            locs[msg.id] = new_loc
            existing[meta.remote_id] = msg
            location_created = True
        else:
            loc = locs.get(msg.id)
            if loc is None:
                loc = MessageLocation(
                    message_id=msg.id, folder_id=folder_id, uid=meta.uid
                )
                session.add(loc)
                locs[msg.id] = loc
                location_created = True
            elif meta.uid is not None and loc.uid != meta.uid:
                loc.uid = meta.uid
        location_removed = view_membership_changed = False
        if meta.labels is not None:
            v_add, v_rem = sync_label_view_memberships(
                session,
                message_id=msg.id,
                labels=meta.labels,
                label_view_folders=label_view_folders or {},
                view_locs=view_locs,
            )
            location_created = location_created or v_add
            location_removed = v_rem
            view_membership_changed = v_add or v_rem
        changed = created or location_created or location_removed
        read_changed = False
        for field in _META_FIELDS:
            if meta.supplied_fields is not None and field not in meta.supplied_fields:
                continue
            value = getattr(meta, field)
            if (
                field in ("sort_time", "is_read", "is_flagged", "has_attachments")
                and value is None
            ):
                continue
            if (
                field in ("is_read", "is_flagged")
                and meta.remote_id in intents
                and (field in intents[meta.remote_id])
            ):
                value = intents[meta.remote_id][field]
            if getattr(msg, field) != value:
                if field == "is_read":
                    read_changed = True
                setattr(msg, field, value)
                changed = True
        if msg.snippet and getattr(msg, "preview_text", None) is None:
            msg.preview_text = " ".join(str(msg.snippet).split())[:180]
        for field in ("to_addresses", "cc_addresses"):
            if meta.supplied_fields is not None and field not in meta.supplied_fields:
                continue
            value = list(getattr(meta, field))
            if list(getattr(msg, field) or []) != value:
                setattr(msg, field, value)
                changed = True
        if changed:
            msg.updated_at = now
        out.append(
            UpsertOutcome(
                message=msg,
                created=created,
                changed=changed,
                location_created=location_created,
                location_removed=location_removed,
                view_membership_changed=view_membership_changed,
                read_changed=read_changed,
            )
        )
    _sync_recipient_aliases(session, account_id=account_id, folder_id=folder_id, metas=metas)
    session.flush()
    return out


def _sync_recipient_aliases(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    metas: list[RemoteMessageMeta],
) -> None:
    get = getattr(session, "get", None)
    if not callable(get):
        return
    folder = get(Folder, folder_id)
    folder_role = folder.role if folder is not None else None
    if (folder_role or "").lower() in ("sent", "drafts"):
        return
    account = get(Account, account_id)
    if account is None:
        return
    from mail_core.mail.domain.recipient_aliases import extract_message_aliases
    from mail_core.mail.storage.account_aliases import upsert_account_aliases

    relevant = {"to_addresses", "cc_addresses", "delivered_to_addresses", "from_address"}
    found: set[str] = set()
    for meta in metas:
        if meta.supplied_fields is not None and not (relevant & meta.supplied_fields):
            continue
        found.update(
            extract_message_aliases(
                primary_email=account.email,
                from_address=meta.from_address,
                to_addresses=meta.to_addresses,
                cc_addresses=meta.cc_addresses,
                delivered_to_addresses=getattr(meta, "delivered_to_addresses", ()),
                folder_role=folder_role,
            )
        )
    if found:
        outcome = upsert_account_aliases(
            session, account_id=account_id, aliases=found, source="metadata"
        )
        if outcome.inserted:
            emit_event(
                session,
                event_type=OutboxEventType.ACCOUNT_UPDATED.value,
                account_id=account_id,
                payload={"aliases_added": outcome.inserted},
            )


def emit_messages_upserted(
    session: Session, account_id: uuid.UUID, folder_id: uuid.UUID, ids: list[uuid.UUID]
) -> None:
    emit_event(
        session,
        event_type=OutboxEventType.MESSAGE_UPSERTED.value,
        account_id=account_id,
        payload={"folder_id": str(folder_id), "message_ids": [str(i) for i in ids]},
    )


def load_label_view_folders(
    session: Session, account_id: uuid.UUID
) -> dict[str, uuid.UUID]:
    from mail_core.mail.domain.folder_views import VIEW, is_important_view
    from mail_core.mail.storage.models import active_folder_clause

    return {
        "\\Important": folder.id
        for folder in session.scalars(
            select(Folder)
            .where(
                Folder.account_id == account_id,
                Folder.kind == VIEW,
                active_folder_clause(),
            )
            .order_by(Folder.id.asc())
        )
        if is_important_view(folder)
    }


def apply_metadata_page(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    fencing_token: int,
    page: MetadataPage,
    label_view_folders: dict[str, uuid.UUID] | None = None,
    pre_fetch_settled_revisions: dict[str, int] | None = None,
) -> MetadataApplyResult:
    assert_fencing(session, account_id=account_id, fencing_token=fencing_token)
    if label_view_folders is None:
        label_view_folders = load_label_view_folders(session, account_id)
    items = _dedupe_metas(list(page.items))
    outcomes = upsert_messages(
        session,
        account_id=account_id,
        folder_id=folder_id,
        metas=items,
        label_view_folders=label_view_folders,
        pre_fetch_settled_revisions=pre_fetch_settled_revisions,
    )
    touched_messages: dict[uuid.UUID, Message] = {}
    message_event_ids: list[uuid.UUID] = []
    folder_stats_dirty = False
    view_folders_changed: set[uuid.UUID] = set()
    for o, meta in zip(outcomes, items):
        if o.location_created or o.location_removed:
            folder_stats_dirty = True
        if o.view_membership_changed:
            view_folders_changed.update((label_view_folders or {}).values())
        if o.changed:
            touched_messages[o.message.id] = o.message
            message_event_ids.append(o.message.id)
    if touched_messages:
        upsert_message_search_batch(session, messages=list(touched_messages.values()))
        folder_stats_dirty = True
    if message_event_ids:
        emit_messages_upserted(
            session, account_id, folder_id, list(dict.fromkeys(message_event_ids))
        )
    affected_folders = (
        {folder_id}
        if folder_stats_dirty or session.get(FolderStats, folder_id) is None
        else set()
    )
    affected_folders.update(view_folders_changed)
    read_changed_ids = [o.message.id for o in outcomes if o.read_changed]
    if read_changed_ids:
        affected_folders.update(
            session.scalars(
                select(MessageLocation.folder_id).where(
                    MessageLocation.message_id.in_(read_changed_ids)
                )
            ).all()
        )
    if affected_folders:
        session.flush()
        for fid in sorted(affected_folders):
            recompute_folder_stats(session, fid)
            emit_event(
                session,
                event_type=OutboxEventType.FOLDER_STATS_UPDATED.value,
                account_id=account_id,
                payload={"folder_id": str(fid)},
            )
    cursor = page.next_cursor or {}
    commit_checkpoint(
        session,
        account_id=account_id,
        folder_id=folder_id,
        fencing_token=fencing_token,
        cursor=cursor,
        uidvalidity=cursor.get("uidvalidity"),
        modseq=cursor.get("modseq"),
        history_id=cursor.get("historyId") or cursor.get("history_id"),
        delta_link=cursor.get("delta_link"),
        full_scan_complete=page.exhausted,
    )
    session.flush()
    return MetadataApplyResult(
        upserted=len(items), exhausted=page.exhausted, cursor=cursor
    )
