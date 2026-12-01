"""Apply incremental DeltaPage under fencing; drive sync_folder_delta jobs."""

from __future__ import annotations

import logging
import uuid
from contextlib import nullcontext
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from mail_core.security.credentials import CredentialStore, get_credential_store
from mail_core.mail.domain.failures import StructuredFailure
from mail_core.sync.context import sync_job_payload
from mail_core.mail.domain.enums import (
    ExecutionOrigin,
    JobStatus,
    JobType,
    OutboxEventType,
    SyncPhase,
    normalize_execution_origin,
)
from mail_core.mail.domain.folder_views import CONTAINER, folder_sync_skip_reason
from mail_core.mail.storage.models import (
    Account,
    Folder,
    Message,
    MessageLocation,
    OutboxEvent,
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
from mail_core.sync.checkpoints import commit_checkpoint, invalidate_checkpoint_for_rebuild
from mail_core.sync.jobs import enqueue_job
from mail_core.sync.leases import (
    FencingMismatch,
    LeaseBusy,
    acquire_lease,
    assert_fencing,
    heartbeat_lease,
    release_lease,
)
from mail_core.mail.storage.folder_stats import recompute_folder_stats
from mail_core.mail.storage.message_lifecycle import (
    delete_message_and_emit_removed,
    has_physical_location,
    remaining_locations,
)
from mail_core.sync.metadata import (
    load_label_view_folders,
    messages_upserted_event,
    sync_label_view_memberships,
    upsert_messages,
)
from mail_core.search.index import upsert_message_search
from mail_core.threading.rules import assign_thread_for_message
from mail_core.sync.retention import (
    flush_deferred_message_stats,
    refresh_message_stats_if_bulk,
)


def _refresh_message_stats_if_bulk(session: Session, changed_rows: int) -> None:
    """Delegate bulk message-table ANALYZE tracking to sync.retention."""
    refresh_message_stats_if_bulk(session, changed_rows)

log = logging.getLogger("mail_core.sync.delta")


def _flag_patch_values(change: DeltaChange) -> dict[str, object]:
    # A366: a flag patch may carry is_read / is_flagged plus a complete
    # labels snapshot. Arbitrary keys must be dropped here — downstream
    # they are merged into a RemoteMessageMeta via replace(**flags), where
    # an unknown key would raise TypeError and kill the whole delta page.
    flags = {
        name: value
        for name, value in dict(change.flags or {}).items()
        if name in ("is_read", "is_flagged", "labels") and value is not None
    }
    if change.meta is not None:
        if not flags:
            for field_name in ("is_read", "is_flagged"):
                value = getattr(change.meta, field_name)
                if value is not None:
                    flags[field_name] = value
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
) -> tuple[int, list[uuid.UUID]]:
    """Patch flags and complete label snapshots — never upsert stub meta that wipes subject/from."""
    from mail_core.sync.remote_push import get_unconverged_field_intents

    patches: list[tuple[str, dict]] = []
    for change in changes:
        flags = _flag_patch_values(change)
        if flags:
            patches.append((change.remote_id, flags))
    if not patches:
        return 0, []

    remote_ids = list(dict.fromkeys(remote_id for remote_id, _ in patches))
    now = datetime.now(timezone.utc)
    intents = get_unconverged_field_intents(session, account_id, remote_ids, now=now)
    messages = {
        message.remote_id: message
        for message in session.scalars(
            select(Message).where(
                Message.account_id == account_id,
                Message.remote_id.in_(remote_ids),
            )
        )
    }
    label_view_map = label_view_folders or {}
    view_locs: dict[tuple[uuid.UUID, uuid.UUID], MessageLocation] = {}
    if label_view_map and any("labels" in flags for _rid, flags in patches):
        view_ids = set(label_view_map.values())
        message_ids = [message.id for message in messages.values()]
        if message_ids:
            for loc in session.scalars(
                select(MessageLocation).where(
                    MessageLocation.folder_id.in_(view_ids),
                    MessageLocation.message_id.in_(message_ids),
                )
            ):
                view_locs[(loc.message_id, loc.folder_id)] = loc

    touched: list[uuid.UUID] = []
    flagged = 0
    for remote_id, flags in patches:
        msg = messages.get(remote_id)
        if msg is None:
            continue
        changed = False
        labels = flags.get("labels")
        if labels is not None and label_view_map:
            view_added, view_removed = sync_label_view_memberships(
                session,
                message_id=msg.id,
                labels=tuple(labels),
                label_view_folders=label_view_map,
                view_locs=view_locs,
            )
            if view_added or view_removed:
                changed = True
        if "is_read" in flags:
            want = bool(flags["is_read"])
            if remote_id in intents and "is_read" in intents[remote_id]:
                want = bool(intents[remote_id]["is_read"])
            if msg.is_read != want:
                msg.is_read = want
                changed = True
        if "is_flagged" in flags:
            want = bool(flags["is_flagged"])
            if remote_id in intents and "is_flagged" in intents[remote_id]:
                want = bool(intents[remote_id]["is_flagged"])
            if msg.is_flagged != want:
                msg.is_flagged = want
                changed = True
        if changed:
            msg.updated_at = now
            touched.append(msg.id)
            flagged += 1
    if flagged > 0:
        session.flush()
    return flagged, touched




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
) -> DeltaApplyResult:
    assert_fencing(session, account_id=account_id, fencing_token=fencing_token)
    label_view_map: dict[str, uuid.UUID] = {}
    if any(
        (change.kind == "upsert" and change.meta is not None and change.meta.labels is not None)
        or (change.kind == "flag" and "labels" in _flag_patch_values(change))
        for change in page.changes
    ):
        label_view_map = load_label_view_folders(session, account_id)
    upserted = deleted = flagged = 0
    # Coalesce supplied fields in response order; a delete discards earlier patches.
    last_kind = {c.remote_id: c.kind for c in page.changes}
    merged: dict[str, RemoteMessageMeta] = {}
    pending_flags: dict[str, dict] = {}
    meta_fields = {f.name for f in fields(RemoteMessageMeta)} - {"remote_id", "supplied_fields"}
    for change in page.changes:
        rid = change.remote_id
        if change.kind == "delete":
            merged.pop(rid, None)
            pending_flags.pop(rid, None)
        elif change.kind == "flag":
            patch = _flag_patch_values(change)
            pending_flags.setdefault(rid, {}).update(patch)
        elif change.kind == "upsert" and change.meta is not None:
            newer = change.meta
            older = merged.get(rid)
            flags = pending_flags.pop(rid, {})
            if older is not None:
                supplied = older.supplied_fields
                older = replace(older, **flags, supplied_fields=None if supplied is None else supplied | flags.keys())
                supplied = newer.supplied_fields if newer.supplied_fields is not None else meta_fields
                # Unknown parsed values never erase earlier known facts:
                # A172 — for EVERY field, a newer None means "not parsed /
                # not returned", never an explicit clearing, so it must
                # not overwrite the value the earlier change supplied.
                values = {
                    name: getattr(newer, name)
                    for name in supplied
                    if getattr(newer, name) is not None
                }
                newer = replace(
                    older, **values,
                    supplied_fields=None if older.supplied_fields is None or newer.supplied_fields is None
                    else older.supplied_fields | supplied,
                )
            elif flags:
                supplied = newer.supplied_fields if newer.supplied_fields is not None else meta_fields
                missing_flags = {name: value for name, value in flags.items() if name not in supplied or getattr(newer, name) is None}
                newer = replace(newer, **missing_flags, supplied_fields=None if newer.supplied_fields is None else supplied | missing_flags.keys())
            merged[rid] = newer
    upserts = [DeltaChange(kind="upsert", remote_id=rid, meta=meta) for rid, meta in merged.items() if last_kind[rid] != "delete"]
    flag_changes = [DeltaChange(kind="flag", remote_id=rid, flags=flags) for rid, flags in pending_flags.items() if last_kind[rid] != "delete"]
    outcomes = upsert_messages(
        session,
        account_id=account_id,
        folder_id=folder_id,
        metas=[c.meta for c in upserts],
        label_view_folders=label_view_map,
    )
    touched: list[uuid.UUID] = []
    message_event_ids: list[uuid.UUID] = []
    for o, change in zip(outcomes, upserts):
        if o.changed:
            upserted += 1
            touched.append(o.message.id)
            message_event_ids.append(o.message.id)
            upsert_message_search(session, message_id=o.message.id)
        meta = change.meta
        # A repeated upsert can carry headers needed to resolve a newly arrived parent.
        if meta is not None and (
            meta.provider_thread_key
            or meta.in_reply_to
            or meta.references
            or (o.created and meta.internet_message_id)
        ):
            previous_thread_id = o.message.thread_id
            assignment = assign_thread_for_message(
                session,
                message=o.message,
                in_reply_to=meta.in_reply_to,
                references=meta.references,
                provider_thread_key=meta.provider_thread_key,
            )
            if assignment.thread_id != previous_thread_id:
                message_event_ids.append(o.message.id)
    flag_count, flag_touched = _apply_flag_patches(
        session,
        account_id=account_id,
        folder_id=folder_id,
        changes=flag_changes,
        label_view_folders=label_view_map,
    )
    flagged = flag_count
    orphan_removed_folders: set[uuid.UUID] = set()
    label_touched_remote_ids = {
        change.remote_id
        for change in flag_changes
        if _flag_patch_values(change).get("labels") is not None
    }
    if flag_touched and label_touched_remote_ids:
        remaining_after_flag = remaining_locations(session, flag_touched)
        survivors: list[uuid.UUID] = []
        for message_id in flag_touched:
            message = session.get(Message, message_id)
            if (
                message is not None
                and message.remote_id in label_touched_remote_ids
                and not has_physical_location(remaining_after_flag.get(message_id, []))
            ):
                orphan_removed_folders.update(
                    delete_message_and_emit_removed(
                        session, account_id=account_id, message=message
                    )
                )
                deleted += 1
                flagged -= 1
                continue
            survivors.append(message_id)
        flag_touched = survivors
    touched.extend(flag_touched)
    message_event_ids.extend(flag_touched)
    if message_event_ids:
        session.add(messages_upserted_event(account_id, folder_id, list(dict.fromkeys(message_event_ids))))
    view_membership_changed = any(getattr(o, "view_membership_changed", False) for o in outcomes) or any(
        "labels" in flags for flags in pending_flags.values()
    )
    location_removed_count = 0
    removed_folder_ids: set[uuid.UUID] = set(orphan_removed_folders)
    for change in page.changes:
        if change.kind in ("upsert", "flag"):
            continue
        if change.kind == "delete" and last_kind.get(change.remote_id) == "delete":
            # Explicit delete from provider delta only (never inferred from incomplete scan).
            msg = session.scalar(
                select(Message).where(Message.account_id == account_id, Message.remote_id == change.remote_id)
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
            remaining = remaining_locations(session, [msg.id]).get(msg.id, [])
            if not has_physical_location(remaining):
                removed_folder_ids.update(
                    delete_message_and_emit_removed(
                        session, account_id=account_id, message=msg
                    )
                )
                deleted += 1
            elif loc is not None:
                session.add(
                    OutboxEvent(
                        event_type=OutboxEventType.MESSAGE_UPSERTED.value,
                        account_id=account_id,
                        payload={"folder_id": str(folder_id), "message_ids": [str(msg.id)]},
                    )
                )
    dirty_folder_ids = (
        {folder_id}
        if (touched or deleted or location_removed_count > 0 or view_membership_changed)
        else set()
    )
    dirty_folder_ids.update(removed_folder_ids)
    if view_membership_changed:
        dirty_folder_ids.update(label_view_map.values())
    if touched:
        shared_folders = session.scalars(
            select(MessageLocation.folder_id).where(MessageLocation.message_id.in_(touched))
        ).all()
        dirty_folder_ids.update(shared_folders)

    if dirty_folder_ids:
        session.flush()
        for fid in sorted(dirty_folder_ids):
            recompute_folder_stats(session, fid)
            session.add(
                OutboxEvent(
                    event_type=OutboxEventType.FOLDER_STATS_UPDATED.value,
                    account_id=account_id,
                    payload={"folder_id": str(fid)},
                )
            )
    cursor = page.next_cursor or {}
    # Never force full_scan_complete=True here — preserve baseline flag set by metadata sync.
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
    """A147: keep the periodic poll chain alive after a fencing loss.

    The successor delta is normally only enqueued on the success path, so
    a fencing_mismatch exit used to end polling for the folder forever.
    Re-enqueue one delayed delta under the usual dedupe key (coalescing
    into any run the new lease owner already scheduled) and report
    whether it coalesced into a CLAIMED job. The reschedule keeps the
    original job's ``priority`` (t074).
    """
    origin = normalize_execution_origin(execution_origin)
    followup = enqueue_job(
        session,
        job_type=JobType.SYNC_FOLDER_DELTA.value,
        execution_origin=origin,
        account_id=account_id,
        payload=sync_job_payload(plan_id=request_id, folder_id=str(folder_id)),
        priority=priority,
        run_after=datetime.now(timezone.utc) + timedelta(seconds=30),
        dedupe_key=f"delta:{account_id}:{folder_id}",
    )
    return followup.status == JobStatus.CLAIMED.value


def _apply_page_to_session(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    worker_id: str,
    fencing: int,
    lease_ttl: timedelta,
    page: DeltaPage,
    totals: dict[str, int],
) -> DeltaApplyResult:
    """Apply one delta page, emit SYNC_PROGRESS, heartbeat lease, and refresh stats."""
    result = apply_delta_page(
        session,
        account_id=account_id,
        folder_id=folder_id,
        fencing_token=fencing,
        page=page,
    )
    session.add(
        OutboxEvent(
            event_type=OutboxEventType.SYNC_PROGRESS.value,
            account_id=account_id,
            payload={
                "phase": SyncPhase.INCREMENTAL_READY.value,
                "folder_id": str(folder_id),
                "upserted": result.upserted,
                "deleted": result.deleted,
            },
        )
    )
    heartbeat_lease(
        session,
        account_id=account_id,
        owner_id=worker_id,
        fencing_token=fencing,
        ttl=lease_ttl,
    )
    # t094 AC-006: report only this transaction's delta row changes to the
    # shared post-commit stats tracker (cumulative across calls & cooldown).
    _refresh_message_stats_if_bulk(
        session,
        result.upserted + result.deleted,
    )
    return result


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
    """Verify fencing, enqueue followups/archive, refresh stats, and release lease."""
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
    if not exhausted and not plan_driven:
        enqueue_job(
            session,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=origin,
            account_id=account_id,
            payload=sync_job_payload(plan_id=request_id, folder_id=str(folder_id)),
            priority=priority,
            dedupe_key=f"delta:{account_id}:{folder_id}",
        )
    flush_deferred_message_stats(session)
    release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)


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
    """Apply provider delta pages under fencing.

    Heartbeats between pages (default TTL 120s). On ``CursorInvalidError`` the
    checkpoint is cleared and a metadata rebuild is enqueued. Generic provider
    errors release the lease and re-raise after an explicit retry job.

    ``priority`` is the executing job's priority: every delta requeue
    (lease conflict, rate limit, capacity, provider error, fencing loss,
    unexhausted paging) keeps it instead of resetting to the type
    default (t074). Direct callers that omit it keep the historical 60.
    """
    origin = normalize_execution_origin(execution_origin)
    Session = __import__("mail_core.db.session", fromlist=["get_session_factory"]).get_session_factory()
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
        cp = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})
        if cp is None or not cp.full_scan_complete:
            # Delta needs a completed baseline (design §5.3): bind the
            # in-flight initialization scan when one exists; otherwise return
            # an explicit baseline_required — a list-view delta must never
            # implicitly start a heavy full scan.
            from mail_core.sync.execution import find_active_job

            init_job = find_active_job(session, f"metadata:{account_id}:{folder_id}")
            if init_job is not None:
                return {"status": "skipped", "reason": "baseline_pending", "await_initialization": True}
            return {"status": "skipped", "reason": "baseline_required", "baseline_required": True}
        try:
            lease = acquire_lease(session, account_id=account_id, owner_id=worker_id, ttl=lease_ttl)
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
            followup_coalesced = followup.status == JobStatus.CLAIMED.value
            session.commit()
            return {
                "status": "lease_busy",
                "followup_scheduled": True,
                "followup_coalesced": followup_coalesced,
            }
        fencing = lease.fencing_token
        if hasattr(cp, "fencing_token"):
            cp.fencing_token = max(int(getattr(cp, "fencing_token", 0) or 0), int(fencing))
        if job_id is not None and hasattr(session, "scalar"):
            from mail_core.mail.storage.models import WorkerJob

            job_row = session.scalar(
                select(WorkerJob).where(WorkerJob.id == job_id).with_for_update()
            )
            if job_row is not None:
                job_payload = dict(job_row.payload or {})
                job_payload["_fencing_token"] = int(fencing)
                job_row.payload = job_payload
        remote_id = folder.remote_id
        cursor = dict(cp.cursor or {})
        if cp.modseq is not None and "modseq" not in cursor:
            cursor["modseq"] = int(cp.modseq)
        if cp.history_id and "historyId" not in cursor and "history_id" not in cursor:
            cursor["historyId"] = cp.history_id
        if cp.delta_link and "delta_link" not in cursor and "next_link" not in cursor:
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
        session.commit()

    def _release_quiet(session) -> None:
        try:
            release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
        except FencingMismatch:
            session.rollback()

    try:
        provider = build_provider(account_snapshot, store or get_credential_store(), traffic_class=traffic_class)
    except CAPACITY_ERRORS as exc:
        with Session() as session:
            _release_quiet(session)
            session.commit()
        delay = float(getattr(exc, "retry_after_seconds", None) or get_capacity_retry_seconds())
        return {"status": "capacity_unavailable", "retry_after": delay}
    except Exception:
        with Session() as session:
            _release_quiet(session)
            session.commit()
        raise

    totals = {"upserted": 0, "deleted": 0, "flagged": 0}
    exhausted = False
    pages = 0
    finalized = False

    def _handle_fencing_loss(session: Session, *, commit: bool) -> dict:
        session.rollback()
        followup_coalesced = _reschedule_delta_after_fencing_mismatch(
            session,
            account_id=account_id,
            folder_id=folder_id,
            execution_origin=origin,
            priority=priority,
            request_id=request_id,
        )
        if commit:
            session.commit()
        return {
            "status": "fencing_mismatch",
            "followup_scheduled": True,
            "followup_coalesced": followup_coalesced,
            **totals,
        }

    def _rollback_and_release(work_session: Session, *, use_final: bool) -> None:
        work_session.rollback()
        if use_final:
            with Session() as rel_session:
                _release_quiet(rel_session)
                rel_session.commit()
        else:
            _release_quiet(work_session)
            work_session.commit()

    while pages < max_pages:
        try:
            page = provider.delta_changes(remote_id, cursor)  # network
        except CursorInvalidError as exc:
            with Session() as session:
                try:
                    assert_fencing(session, account_id=account_id, fencing_token=fencing)
                    invalidate_checkpoint_for_rebuild(
                        session, account_id=account_id, folder_id=folder_id, fencing_token=fencing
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
                    followup_coalesced = followup.status == JobStatus.CLAIMED.value
                    release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
                    session.commit()
                except FencingMismatch:
                    session.rollback()
                    followup_coalesced = _reschedule_delta_after_fencing_mismatch(
                        session,
                        account_id=account_id,
                        folder_id=folder_id,
                        execution_origin=origin,
                        priority=priority,
                        request_id=request_id,
                    )
                    session.commit()
                    return {
                        "status": "fencing_mismatch",
                        "pages": pages,
                        "followup_scheduled": True,
                        "followup_coalesced": followup_coalesced,
                        **totals,
                    }
            # R04: mirror the engine's metadata branch — report whether the
            # rebuild coalesced into a CLAIMED job, and mark the result
            # await_initialization so settlement transfers this job's
            # request bindings to the rebuild execution chain
            # (_bind_initialization) instead of completing them now. The
            # original request then settles only when the rebuild completes
            # or terminally fails, and a rebuild failure fails the request.
            return {
                "status": "cursor_invalid",
                "followup_scheduled": True,
                "followup_coalesced": followup_coalesced,
                "await_initialization": True,
                "pages": pages,
                **totals,
            }
        except RateLimitedError as exc:
            delay = float(exc.retry_after_seconds or 60)
            delay = max(1.0, min(delay, 86400.0))
            with Session() as session:
                _release_quiet(session)
                enqueue_job(
                    session,
                    job_type=JobType.SYNC_FOLDER_DELTA.value,
                    execution_origin=origin,
                    account_id=account_id,
                    payload=sync_job_payload(plan_id=request_id, folder_id=str(folder_id)),
                    priority=priority,
                    run_after=datetime.now(timezone.utc) + timedelta(seconds=delay),
                    dedupe_key=f"delta:{account_id}:{folder_id}",
                )
                session.commit()
            return {"status": "rate_limited", "retry_after": delay, "pages": pages, **totals}
        except CAPACITY_ERRORS as exc:
            # Budget deferral: delayed followup, no provider_error, no
            # account failure marking (design §7).
            delay = float(getattr(exc, "retry_after_seconds", None) or get_capacity_retry_seconds())
            with Session() as session:
                _release_quiet(session)
                followup = enqueue_job(
                    session,
                    job_type=JobType.SYNC_FOLDER_DELTA.value,
                    execution_origin=origin,
                    account_id=account_id,
                    payload=sync_job_payload(plan_id=request_id, folder_id=str(folder_id)),
                    priority=priority,
                    run_after=datetime.now(timezone.utc) + timedelta(seconds=delay),
                    dedupe_key=f"delta:{account_id}:{folder_id}",
                )
                followup_coalesced = followup.status == JobStatus.CLAIMED.value
                session.commit()
            return {
                "status": "capacity_unavailable",
                "retry_after": delay,
                "followup_scheduled": True,
                "followup_coalesced": followup_coalesced,
                "pages": pages,
                **totals,
            }
        except Exception as exc:
            failure = StructuredFailure.from_exception(exc)
            err_summary = failure.format()
            log.error("delta provider I/O failed for folder %s: %s", folder_id, failure)
            # No private successor: the Worker framework retries this same job
            # row with a counted failure and exponential backoff.
            with Session() as session:
                _release_quiet(session)
                session.commit()
            result = {
                "status": "provider_error",
                "failure_code": failure.domain.value,
                "failure": failure.to_dict(),
                "error": err_summary,
                "pages": pages,
                "fencing_token": fencing,
                **totals,
            }
            return result

        # On the final page, apply_delta_page + archive enqueue + lease release
        # share one transaction (and when called via a worker job, share the
        # handler's final commit with complete_job + connectivity + watermark).
        is_last_iteration = bool(getattr(page, "exhausted", False)) or (pages + 1 >= max_pages)
        use_final_session = is_last_iteration and final_session is not None
        ctx = nullcontext(final_session) if use_final_session else Session()
        with ctx as work_session:
            try:
                result = _apply_page_to_session(
                    work_session,
                    account_id=account_id,
                    folder_id=folder_id,
                    worker_id=worker_id,
                    fencing=fencing,
                    lease_ttl=lease_ttl,
                    page=page,
                    totals=totals,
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
                if not use_final_session:
                    work_session.commit()
            except FencingMismatch:
                return _handle_fencing_loss(work_session, commit=not use_final_session)
            except Exception:
                # A85: uncaught apply errors must not leak the lease until
                # its TTL — release quietly (only while fencing is still
                # ours) and let the error propagate.
                _rollback_and_release(work_session, use_final=use_final_session)
                raise
            totals = next_totals
            cursor = result.cursor
            exhausted = result.exhausted
            pages = next_pages
        if exhausted:
            break

    if not finalized:
        use_final_session = final_session is not None
        ctx = nullcontext(final_session) if use_final_session else Session()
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
                if not use_final_session:
                    work_session.commit()
            except FencingMismatch:
                return _handle_fencing_loss(work_session, commit=not use_final_session)
            except Exception:
                _rollback_and_release(work_session, use_final=use_final_session)
                raise
    # t094: carry the execution fencing token so settlement can reject a
    # superseded run that commits late (monotonic token comparison).
    return {
        "status": "ok",
        "exhausted": exhausted,
        "pages": pages,
        "fencing_token": fencing,
        **totals,
    }
