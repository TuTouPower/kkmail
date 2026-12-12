from __future__ import annotations
from mail_core.realtime.events import emit_event
import logging
import uuid
from contextlib import nullcontext
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from mail_core.blobs.archive import archive_message_mime
from mail_core.mail.domain.enums import (
    ExecutionOrigin,
    JobStatus,
    JobType,
    OutboxEventType,
    SyncPhase,
    normalize_execution_origin,
)
from mail_core.mail.domain.failures import StructuredFailure
from mail_core.mail.domain.folder_views import folder_sync_skip_reason
from mail_core.mail.storage.folder_stats import recompute_folder_stats
from mail_core.mail.storage.message_lifecycle import (
    delete_message_and_emit_removed,
    has_physical_location,
    remaining_locations,
)
from mail_core.mail.storage.models import (
    Account,
    Folder,
    Message,
    MessageLocation,
    SyncCheckpoint,
)
from mail_core.providers.base import DeltaChange, DeltaPage, RemoteMessageMeta
from mail_core.providers.connection_slots import (
    CAPACITY_ERRORS,
    TrafficClass,
    get_capacity_retry_seconds,
)
from mail_core.providers.factory import build_provider
from mail_core.providers.http import CursorInvalidError, RateLimitedError
from mail_core.search.index import upsert_message_search
from mail_core.security.credentials import CredentialStore, get_credential_store
from mail_core.sync.checkpoints import (
    commit_checkpoint,
    invalidate_checkpoint_for_rebuild,
)
from mail_core.sync.context import sync_job_payload
from mail_core.sync.jobs import enqueue_job
from mail_core.sync.leases import (
    FencingMismatch,
    LeaseBusy,
    acquire_lease,
    assert_fencing,
    heartbeat_lease,
    release_lease,
)
from mail_core.sync.metadata import (
    emit_messages_upserted,
    load_label_view_folders,
    sync_label_view_memberships,
    upsert_messages,
)

log = logging.getLogger("mail_core.sync.delta")
INLINE_MIME_MAX_BYTES = 1024 * 1024


def _flag_patch_values(change: DeltaChange) -> dict[str, object]:
    flags = {
        name: value
        for name, value in dict(change.flags or {}).items()
        if name in ("is_read", "is_flagged", "labels") and value is not None
    }
    if change.meta is not None:
        if not flags:
            for field_name in ("is_read", "is_flagged"):
                val = getattr(change.meta, field_name)
                if val is not None:
                    flags[field_name] = val
        if "labels" not in flags and change.meta.labels is not None:
            flags["labels"] = change.meta.labels
    return flags


def _apply_flag_patches(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    changes: list,
    label_view_folders: dict[str, uuid.UUID] | None = None,
    pre_fetch_settled_revisions: dict[str, int] | None = None,
) -> tuple[int, list[uuid.UUID]]:
    from mail_core.sync.remote_push import get_unconverged_field_intents

    patches = [(c.remote_id, f) for c in changes if (f := _flag_patch_values(c))]
    if not patches:
        return (0, [])
    remote_ids = list(dict.fromkeys((rid for rid, _ in patches)))
    now = datetime.now(timezone.utc)
    messages = {
        m.remote_id: m
        for m in session.scalars(
            select(Message).where(
                Message.account_id == account_id, Message.remote_id.in_(remote_ids)
            )
        )
    }
    intents_kwargs: dict = {"now": now}
    if pre_fetch_settled_revisions is not None:
        intents_kwargs["pre_fetch_settled_revisions"] = pre_fetch_settled_revisions
        intents_kwargs["existing_messages"] = messages
    intents = get_unconverged_field_intents(
        session, account_id, remote_ids, **intents_kwargs
    )
    label_view_map = label_view_folders or {}
    view_locs: dict[tuple[uuid.UUID, uuid.UUID], MessageLocation] = {}
    if label_view_map and any(("labels" in f for _, f in patches)) and messages:
        view_ids = set(label_view_map.values())
        mids = [m.id for m in messages.values()]
        for loc in session.scalars(
            select(MessageLocation).where(
                MessageLocation.folder_id.in_(view_ids),
                MessageLocation.message_id.in_(mids),
            )
        ):
            view_locs[loc.message_id, loc.folder_id] = loc
    touched: list[uuid.UUID] = []
    flagged = 0
    for remote_id, flags in patches:
        msg = messages.get(remote_id)
        if msg is None:
            continue
        changed = False
        labels = flags.get("labels")
        if labels is not None and label_view_map:
            v_add, v_rem = sync_label_view_memberships(
                session,
                message_id=msg.id,
                labels=tuple(labels),
                label_view_folders=label_view_map,
                view_locs=view_locs,
            )
            changed = v_add or v_rem
        for fname in ("is_read", "is_flagged"):
            if fname in flags:
                want = bool(intents.get(remote_id, {}).get(fname, flags[fname]))
                if getattr(msg, fname) != want:
                    setattr(msg, fname, want)
                    changed = True
        if changed:
            msg.updated_at = now
            touched.append(msg.id)
            flagged += 1
    if flagged > 0:
        session.flush()
    return (flagged, touched)


@dataclass(frozen=True, slots=True)
class DeltaApplyResult:
    upserted: int
    deleted: int
    flagged: int
    exhausted: bool
    cursor: dict


def apply_delta_page(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    fencing_token: int,
    page: DeltaPage,
    pre_fetch_settled_revisions: dict[str, int] | None = None,
    inline_mimes: dict[str, bytes] | None = None,
) -> DeltaApplyResult:
    assert_fencing(session, account_id=account_id, fencing_token=fencing_token)
    try:
        session.flush()
    except Exception:
        pass
    label_view_map: dict[str, uuid.UUID] = {}
    if any(
        (
            c.kind == "upsert"
            and c.meta is not None
            and (c.meta.labels is not None)
            or (c.kind == "flag" and "labels" in _flag_patch_values(c))
            for c in page.changes
        )
    ):
        label_view_map = load_label_view_folders(session, account_id)
    upserted = deleted = 0
    last_kind = {c.remote_id: c.kind for c in page.changes}
    merged: dict[str, RemoteMessageMeta] = {}
    pending_flags: dict[str, dict] = {}
    meta_fields = {f.name for f in fields(RemoteMessageMeta)} - {
        "remote_id",
        "supplied_fields",
    }
    for change in page.changes:
        rid = change.remote_id
        if change.kind == "delete":
            merged.pop(rid, None)
            pending_flags.pop(rid, None)
        elif change.kind == "flag":
            pending_flags.setdefault(rid, {}).update(_flag_patch_values(change))
        elif change.kind == "upsert" and change.meta is not None:
            newer = change.meta
            older = merged.get(rid)
            flags = pending_flags.pop(rid, {})
            if older is not None:
                supplied = older.supplied_fields
                older = replace(
                    older,
                    **flags,
                    supplied_fields=None
                    if supplied is None
                    else supplied | flags.keys(),
                )
                supplied = (
                    newer.supplied_fields
                    if newer.supplied_fields is not None
                    else meta_fields
                )
                values = {
                    name: getattr(newer, name)
                    for name in supplied
                    if getattr(newer, name) is not None
                }
                newer = replace(
                    older,
                    **values,
                    supplied_fields=None
                    if older.supplied_fields is None or newer.supplied_fields is None
                    else older.supplied_fields | supplied,
                )
            elif flags:
                supplied = (
                    newer.supplied_fields
                    if newer.supplied_fields is not None
                    else meta_fields
                )
                missing = {
                    k: v
                    for k, v in flags.items()
                    if k not in supplied or getattr(newer, k) is None
                }
                newer = replace(
                    newer,
                    **missing,
                    supplied_fields=None
                    if newer.supplied_fields is None
                    else supplied | missing.keys(),
                )
            merged[rid] = newer
    upserts = [
        DeltaChange(kind="upsert", remote_id=rid, meta=meta)
        for rid, meta in merged.items()
        if last_kind[rid] != "delete"
    ]
    flag_changes = [
        DeltaChange(kind="flag", remote_id=rid, flags=flags)
        for rid, flags in pending_flags.items()
        if last_kind[rid] != "delete"
    ]
    outcomes = upsert_messages(
        session,
        account_id=account_id,
        folder_id=folder_id,
        metas=[c.meta for c in upserts],
        label_view_folders=label_view_map,
        pre_fetch_settled_revisions=pre_fetch_settled_revisions,
    )
    touched: list[uuid.UUID] = []
    message_event_ids: list[uuid.UUID] = []
    for o, change in zip(outcomes, upserts):
        msg_rid = getattr(o.message, "remote_id", None)
        raw_mime = (inline_mimes or {}).get(msg_rid) if msg_rid else None
        if o.created and raw_mime:
            try:
                archive_message_mime(session, message=o.message, mime_bytes=raw_mime)
            except Exception as exc:
                log.debug("one-step archive skipped for %s: %s", o.message.id, exc)
        if o.changed:
            upserted += 1
            touched.append(o.message.id)
            message_event_ids.append(o.message.id)
            upsert_message_search(session, message_id=o.message.id)
    flagged, flag_touched = _apply_flag_patches(
        session,
        account_id=account_id,
        folder_id=folder_id,
        changes=flag_changes,
        label_view_folders=label_view_map,
        pre_fetch_settled_revisions=pre_fetch_settled_revisions,
    )
    orphan_removed_folders: set[uuid.UUID] = set()
    label_touched_rids = {
        c.remote_id
        for c in flag_changes
        if _flag_patch_values(c).get("labels") is not None
    }
    if flag_touched and label_touched_rids:
        rem_map = remaining_locations(session, flag_touched)
        survivors: list[uuid.UUID] = []
        for mid in flag_touched:
            msg = session.get(Message, mid)
            if (
                msg is not None
                and msg.remote_id in label_touched_rids
                and (not has_physical_location(rem_map.get(mid, [])))
            ):
                orphan_removed_folders.update(
                    delete_message_and_emit_removed(
                        session, account_id=account_id, message=msg
                    )
                )
                deleted += 1
                flagged -= 1
            else:
                survivors.append(mid)
        flag_touched = survivors
    touched.extend(flag_touched)
    message_event_ids.extend(flag_touched)
    if message_event_ids:
        emit_messages_upserted(
            session, account_id, folder_id, list(dict.fromkeys(message_event_ids))
        )
    view_membership_changed = any(
        (getattr(o, "view_membership_changed", False) for o in outcomes)
    ) or any(("labels" in f for f in pending_flags.values()))
    location_removed_count = 0
    removed_folder_ids: set[uuid.UUID] = set(orphan_removed_folders)
    for change in page.changes:
        if change.kind == "delete" and last_kind.get(change.remote_id) == "delete":
            msg = session.scalar(
                select(Message).where(
                    Message.account_id == account_id,
                    Message.remote_id == change.remote_id,
                )
            )
            if msg is None:
                continue
            loc = session.scalar(
                select(MessageLocation).where(
                    MessageLocation.message_id == msg.id,
                    MessageLocation.folder_id == folder_id,
                )
            )
            if loc is not None:
                session.delete(loc)
                session.flush()
                location_removed_count += 1
            if not has_physical_location(
                remaining_locations(session, [msg.id]).get(msg.id, [])
            ):
                removed_folder_ids.update(
                    delete_message_and_emit_removed(
                        session, account_id=account_id, message=msg
                    )
                )
                deleted += 1
            elif loc is not None:
                emit_event(
                    session,
                    event_type=OutboxEventType.MESSAGE_UPSERTED.value,
                    account_id=account_id,
                    payload={"folder_id": str(folder_id), "message_ids": [str(msg.id)]},
                )
    dirty_folder_ids = (
        {folder_id}
        if touched or deleted or location_removed_count > 0 or view_membership_changed
        else set()
    )
    dirty_folder_ids.update(removed_folder_ids)
    if view_membership_changed:
        dirty_folder_ids.update(label_view_map.values())
    if touched:
        dirty_folder_ids.update(
            session.scalars(
                select(MessageLocation.folder_id).where(
                    MessageLocation.message_id.in_(touched)
                )
            ).all()
        )
    if dirty_folder_ids:
        session.flush()
        for fid in sorted(dirty_folder_ids):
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
        full_scan_complete=None,
    )
    session.flush()
    return DeltaApplyResult(
        upserted=upserted,
        deleted=deleted,
        flagged=flagged,
        exhausted=page.exhausted,
        cursor=cursor,
    )


def _reschedule_delta_after_fencing_mismatch(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    execution_origin: ExecutionOrigin | str,
    priority: int = 60,
    request_id: uuid.UUID | None = None,
) -> bool:
    followup = enqueue_job(
        session,
        job_type=JobType.SYNC_FOLDER_DELTA.value,
        execution_origin=normalize_execution_origin(execution_origin),
        account_id=account_id,
        payload=sync_job_payload(plan_id=request_id, folder_id=str(folder_id)),
        priority=priority,
        run_after=datetime.now(timezone.utc) + timedelta(seconds=30),
        dedupe_key=f"delta:{account_id}:{folder_id}",
    )
    return followup.status == JobStatus.CLAIMED.value


def _snapshot_settled_revisions(
    Session, account_id: uuid.UUID, changes: list[DeltaChange]
) -> dict[str, int]:
    rids = list(
        dict.fromkeys(
            (
                c.remote_id
                for c in changes
                if c.remote_id and c.kind in ("upsert", "flag")
            )
        )
    )
    if not rids:
        return {}
    try:
        with Session() as s:
            rows = s.execute(
                select(Message.remote_id, Message.settled_intent_revision).where(
                    Message.account_id == account_id, Message.remote_id.in_(rids)
                )
            ).all()
            return {rid: int(rev or 0) for rid, rev in rows}
    except Exception:
        return {}


def _fetch_new_message_mimes(
    provider, Session, account_id: uuid.UUID, page: DeltaPage
) -> dict[str, bytes]:
    # One-step archive (t0243): fetch each brand-new regular-size message once
    # on the already-open provider session; larger ones stay pending.
    if not callable(getattr(provider, "fetch_mime", None)):
        return {}
    candidates = [
        c.meta
        for c in page.changes
        if c.kind == "upsert"
        and c.meta is not None
        and (c.meta.size_bytes is None or c.meta.size_bytes <= INLINE_MIME_MAX_BYTES)
    ]
    if not candidates:
        return {}
    rids = [m.remote_id for m in candidates]
    try:
        with Session() as s:
            existing = set(
                s.scalars(
                    select(Message.remote_id).where(
                        Message.account_id == account_id, Message.remote_id.in_(rids)
                    )
                ).all()
            )
    except Exception:
        existing = set()
    fetched: dict[str, bytes] = {}
    for rid in rids:
        if rid in existing:
            continue
        try:
            raw = provider.fetch_mime(rid)
            if (
                isinstance(raw, (bytes, bytearray))
                and len(raw) <= INLINE_MIME_MAX_BYTES
            ):
                fetched[rid] = bytes(raw)
        except Exception as exc:
            log.debug("one-step mime fetch skipped for %s: %s", rid, exc)
    return fetched


def _finalize_delta_in_session(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    worker_id: str,
    fencing: int,
    origin: ExecutionOrigin,
    priority: int,
    request_id: uuid.UUID | None,
    totals: dict[str, int],
    exhausted: bool,
    plan_driven: bool = False,
) -> None:
    assert_fencing(session, account_id=account_id, fencing_token=fencing)
    if totals.get("upserted", 0) > 0:
        enqueue_job(
            session,
            job_type=JobType.ARCHIVE_MIME_BATCH.value,
            execution_origin=ExecutionOrigin.BACKGROUND,
            account_id=account_id,
            priority=60,
            dedupe_key=f"archive_mime_batch:{account_id}",
        )
    if not exhausted and (not plan_driven):
        enqueue_job(
            session,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=origin,
            account_id=account_id,
            payload=sync_job_payload(plan_id=request_id, folder_id=str(folder_id)),
            priority=priority,
            dedupe_key=f"delta:{account_id}:{folder_id}",
        )
    release_lease(
        session, account_id=account_id, owner_id=worker_id, fencing_token=fencing
    )


def sync_folder_delta(
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    *,
    worker_id: str,
    execution_origin: ExecutionOrigin | str,
    store: CredentialStore | None = None,
    lease_ttl: timedelta = timedelta(seconds=120),
    max_pages: int = 20,
    poll_round: int = 0,
    traffic_class: TrafficClass = TrafficClass.FOREGROUND,
    priority: int = 60,
    request_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
    final_session: Session | None = None,
    plan_driven: bool = False,
) -> dict:
    origin = normalize_execution_origin(execution_origin)
    Session = __import__(
        "mail_core.db.session", fromlist=["get_session_factory"]
    ).get_session_factory()
    with Session() as session:
        account = session.get(Account, account_id)
        folder = session.get(Folder, folder_id)
        if account is None or folder is None:
            raise ValueError("account/folder not found")
        if not account.sync_enabled:
            return {"status": "sync_disabled"}
        skip_reason = folder_sync_skip_reason(folder)
        if skip_reason is not None:
            return {"status": "skipped", "reason": skip_reason}
        cp = session.get(
            SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id}
        )
        if cp is None or not cp.full_scan_complete:
            from mail_core.sync.execution import find_active_job

            if (
                find_active_job(session, f"metadata:{account_id}:{folder_id}")
                is not None
            ):
                return {
                    "status": "skipped",
                    "reason": "baseline_pending",
                    "await_initialization": True,
                }
            return {
                "status": "skipped",
                "reason": "baseline_required",
                "baseline_required": True,
            }
        try:
            lease = acquire_lease(
                session, account_id=account_id, owner_id=worker_id, ttl=lease_ttl
            )
        except LeaseBusy:
            followup = enqueue_job(
                session,
                job_type=JobType.SYNC_FOLDER_DELTA.value,
                execution_origin=origin,
                account_id=account_id,
                payload=sync_job_payload(plan_id=request_id, folder_id=str(folder_id)),
                priority=priority,
                run_after=datetime.now(timezone.utc) + timedelta(seconds=5),
                dedupe_key=f"delta:{account_id}:{folder_id}",
            )
            coalesced = followup.status == JobStatus.CLAIMED.value
            session.commit()
            return {
                "status": "lease_busy",
                "followup_scheduled": True,
                "followup_coalesced": coalesced,
            }
        fencing = lease.fencing_token
        if hasattr(cp, "fencing_token"):
            cp.fencing_token = max(
                int(getattr(cp, "fencing_token", 0) or 0), int(fencing)
            )
        remote_id = folder.remote_id
        cursor = dict(cp.cursor or {})
        if cp.modseq is not None and "modseq" not in cursor:
            cursor["modseq"] = int(cp.modseq)
        if cp.history_id and "historyId" not in cursor and ("history_id" not in cursor):
            cursor["historyId"] = cp.history_id
        if cp.delta_link and "delta_link" not in cursor and ("next_link" not in cursor):
            cursor["delta_link"] = cp.delta_link
        if cp.uidvalidity is not None and "uidvalidity" not in cursor:
            cursor["uidvalidity"] = int(cp.uidvalidity)
        account_snapshot = Account(
            id=account.id,
            email=account.email,
            provider=account.provider,
            credential_ref=account.credential_ref,
            config=dict(account.config or {}),
        )
        all_settled_before_fetch: dict[str, int] = {}
        if hasattr(session, "execute"):
            try:
                all_settled_before_fetch = {
                    rid: int(rev or 0)
                    for rid, rev in session.execute(
                        select(Message.remote_id, Message.settled_intent_revision)
                        .join(MessageLocation, MessageLocation.message_id == Message.id)
                        .where(MessageLocation.folder_id == folder_id)
                    ).all()
                }
            except Exception:
                all_settled_before_fetch = {}
        session.commit()

    def _release_quiet(s: Session) -> None:
        try:
            release_lease(
                s, account_id=account_id, owner_id=worker_id, fencing_token=fencing
            )
        except FencingMismatch:
            s.rollback()

    try:
        provider = build_provider(
            account_snapshot,
            store or get_credential_store(),
            traffic_class=traffic_class,
        )
    except CAPACITY_ERRORS as exc:
        with Session() as session:
            _release_quiet(session)
            session.commit()
        return {
            "status": "capacity_unavailable",
            "retry_after": float(
                getattr(exc, "retry_after_seconds", None)
                or get_capacity_retry_seconds()
            ),
        }
    except Exception:
        with Session() as session:
            _release_quiet(session)
            session.commit()
        raise
    totals = {"upserted": 0, "deleted": 0, "flagged": 0}
    exhausted = finalized = False
    pages = 0

    def _handle_fencing_loss(
        s: Session, *, commit: bool, extra: dict | None = None
    ) -> dict:
        s.rollback()
        coalesced = _reschedule_delta_after_fencing_mismatch(
            s,
            account_id=account_id,
            folder_id=folder_id,
            execution_origin=origin,
            priority=priority,
            request_id=request_id,
        )
        if commit:
            s.commit()
        return {
            "status": "fencing_mismatch",
            "followup_scheduled": True,
            "followup_coalesced": coalesced,
            **(extra or {}),
            **totals,
        }

    def _rollback_and_release(work_s: Session, *, use_final: bool) -> None:
        work_s.rollback()
        if use_final:
            with Session() as rel_s:
                _release_quiet(rel_s)
                rel_s.commit()
        else:
            _release_quiet(work_s)
            work_s.commit()

    open_sess = getattr(provider, "open_session", None)
    close_sess = getattr(provider, "close_session", None)
    try:
        while pages < max_pages:
            try:
                if callable(open_sess):
                    open_sess()
                page = provider.delta_changes(remote_id, cursor)
                inline_mimes = _fetch_new_message_mimes(
                    provider, Session, account_id, page
                )
            except CursorInvalidError as exc:
                with Session() as session:
                    try:
                        assert_fencing(
                            session, account_id=account_id, fencing_token=fencing
                        )
                        invalidate_checkpoint_for_rebuild(
                            session,
                            account_id=account_id,
                            folder_id=folder_id,
                            fencing_token=fencing,
                        )
                        followup = enqueue_job(
                            session,
                            job_type=JobType.SYNC_FOLDER_METADATA.value,
                            execution_origin=origin,
                            account_id=account_id,
                            payload=sync_job_payload(
                                plan_id=request_id,
                                folder_id=str(folder_id),
                                reason="cursor_invalid",
                                detail=StructuredFailure.from_exception(exc).format(),
                            ),
                            priority=40,
                            dedupe_key=f"metadata:{account_id}:{folder_id}",
                        )
                        coalesced = followup.status == JobStatus.CLAIMED.value
                        release_lease(
                            session,
                            account_id=account_id,
                            owner_id=worker_id,
                            fencing_token=fencing,
                        )
                        session.commit()
                    except FencingMismatch:
                        return _handle_fencing_loss(
                            session, commit=True, extra={"pages": pages}
                        )
                return {
                    "status": "cursor_invalid",
                    "followup_scheduled": True,
                    "followup_coalesced": coalesced,
                    "await_initialization": True,
                    "pages": pages,
                    **totals,
                }
            except RateLimitedError as exc:
                delay = max(1.0, min(float(exc.retry_after_seconds or 60), 86400.0))
                with Session() as session:
                    _release_quiet(session)
                    enqueue_job(
                        session,
                        job_type=JobType.SYNC_FOLDER_DELTA.value,
                        execution_origin=origin,
                        account_id=account_id,
                        payload=sync_job_payload(
                            plan_id=request_id, folder_id=str(folder_id)
                        ),
                        priority=priority,
                        run_after=datetime.now(timezone.utc) + timedelta(seconds=delay),
                        dedupe_key=f"delta:{account_id}:{folder_id}",
                    )
                    session.commit()
                return {
                    "status": "rate_limited",
                    "retry_after": delay,
                    "pages": pages,
                    **totals,
                }
            except CAPACITY_ERRORS as exc:
                delay = float(
                    getattr(exc, "retry_after_seconds", None)
                    or get_capacity_retry_seconds()
                )
                with Session() as session:
                    _release_quiet(session)
                    followup = enqueue_job(
                        session,
                        job_type=JobType.SYNC_FOLDER_DELTA.value,
                        execution_origin=origin,
                        account_id=account_id,
                        payload=sync_job_payload(
                            plan_id=request_id, folder_id=str(folder_id)
                        ),
                        priority=priority,
                        run_after=datetime.now(timezone.utc) + timedelta(seconds=delay),
                        dedupe_key=f"delta:{account_id}:{folder_id}",
                    )
                    coalesced = followup.status == JobStatus.CLAIMED.value
                    session.commit()
                return {
                    "status": "capacity_unavailable",
                    "retry_after": delay,
                    "followup_scheduled": True,
                    "followup_coalesced": coalesced,
                    "pages": pages,
                    **totals,
                }
            except Exception as exc:
                failure = StructuredFailure.from_exception(exc)
                log.error(
                    "delta provider I/O failed for folder %s: %s", folder_id, failure
                )
                with Session() as session:
                    _release_quiet(session)
                    session.commit()
                return {
                    "status": "provider_error",
                    "failure_code": failure.domain.value,
                    "failure": failure.to_dict(),
                    "error": failure.format(),
                    "pages": pages,
                    "fencing_token": fencing,
                    **totals,
                }
            is_last = bool(getattr(page, "exhausted", False)) or pages + 1 >= max_pages
            use_final = is_last and final_session is not None
            ctx = nullcontext(final_session) if use_final else Session()
            with ctx as work_session:
                try:
                    call_kwargs: dict = {
                        "account_id": account_id,
                        "folder_id": folder_id,
                        "fencing_token": fencing,
                        "page": page,
                    }
                    if inline_mimes:
                        call_kwargs["inline_mimes"] = inline_mimes
                    if all_settled_before_fetch:
                        call_kwargs["pre_fetch_settled_revisions"] = (
                            all_settled_before_fetch
                        )
                    try:
                        result = apply_delta_page(work_session, **call_kwargs)
                    except TypeError:
                        result = apply_delta_page(
                            work_session,
                            account_id=account_id,
                            folder_id=folder_id,
                            fencing_token=fencing,
                            page=page,
                        )
                    emit_event(
                        work_session,
                        event_type=OutboxEventType.SYNC_PROGRESS.value,
                        account_id=account_id,
                        payload={
                            "phase": SyncPhase.INCREMENTAL_READY.value,
                            "folder_id": str(folder_id),
                            "upserted": result.upserted,
                            "deleted": result.deleted,
                        },
                    )
                    heartbeat_lease(
                        work_session,
                        account_id=account_id,
                        owner_id=worker_id,
                        fencing_token=fencing,
                        ttl=lease_ttl,
                    )
                    next_totals = {
                        "upserted": totals["upserted"] + result.upserted,
                        "deleted": totals["deleted"] + result.deleted,
                        "flagged": totals["flagged"] + result.flagged,
                    }
                    next_pages = pages + 1
                    if result.exhausted or next_pages >= max_pages:
                        _finalize_delta_in_session(
                            work_session,
                            account_id=account_id,
                            folder_id=folder_id,
                            worker_id=worker_id,
                            fencing=fencing,
                            origin=origin,
                            priority=priority,
                            request_id=request_id,
                            totals=next_totals,
                            exhausted=result.exhausted,
                            plan_driven=plan_driven,
                        )
                        finalized = True
                    if not use_final:
                        work_session.commit()
                except FencingMismatch:
                    return _handle_fencing_loss(work_session, commit=not use_final)
                except Exception:
                    _rollback_and_release(work_session, use_final=use_final)
                    raise
                totals = next_totals
                cursor = result.cursor
                exhausted = result.exhausted
                pages = next_pages
            if exhausted:
                break
    finally:
        if callable(close_sess):
            close_sess()
    if not finalized:
        use_final = final_session is not None
        ctx = nullcontext(final_session) if use_final else Session()
        with ctx as work_session:
            try:
                _finalize_delta_in_session(
                    work_session,
                    account_id=account_id,
                    folder_id=folder_id,
                    worker_id=worker_id,
                    fencing=fencing,
                    origin=origin,
                    priority=priority,
                    request_id=request_id,
                    totals=totals,
                    exhausted=exhausted,
                    plan_driven=plan_driven,
                )
                if not use_final:
                    work_session.commit()
            except FencingMismatch:
                return _handle_fencing_loss(work_session, commit=not use_final)
            except Exception:
                _rollback_and_release(work_session, use_final=use_final)
                raise
    return {
        "status": "ok",
        "exhausted": exhausted,
        "pages": pages,
        "fencing_token": fencing,
        **totals,
    }
