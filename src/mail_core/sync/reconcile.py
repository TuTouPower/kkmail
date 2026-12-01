"""Folder reconcile after a complete scan — only then may deletes be applied."""

from __future__ import annotations

import contextlib
import logging
import threading
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from mail_core.security.credentials import CredentialStore, get_credential_store
from mail_core.mail.domain.enums import OutboxEventType
from mail_core.mail.domain.folder_views import CONTAINER, folder_sync_skip_reason
from mail_core.mail.storage.folder_stats import recompute_folder_stats
from mail_core.mail.storage.message_lifecycle import (
    cleanup_view_only_messages,
    delete_messages_and_emit_removed,
    has_physical_location,
    remaining_locations,
)
from mail_core.mail.storage.models import Account, Folder, Message, MessageLocation, OutboxEvent
from mail_core.providers.connection_slots import (
    CAPACITY_ERRORS,
    TrafficClass,
    get_capacity_retry_seconds,
)
from mail_core.providers.factory import build_provider
from mail_core.sync.engine import local_remote_ids_for_folder
from mail_core.sync.leases import FencingMismatch, LeaseBusy, acquire_lease, heartbeat_lease, release_lease
from mail_core.mail.storage.models import SyncCheckpoint

log = logging.getLogger("mail_core.sync.reconcile")
RECONCILE_DELETE_BATCH_SIZE = 200


def _apply_delete_batch(
    session: Session, *, account_id: uuid.UUID, folder_id: uuid.UUID, batch
) -> tuple[int, set[uuid.UUID]]:
    """Apply one batch of delete actions.

    Batched (B5b): the previous loop issued a Message lookup, a location
    lookup, and a remaining-location lookup per action (~600-800 round
    trips per 200-action batch). This prefetches the batch's messages and
    folder locations with two IN queries, deletes the folder locations
    in one flush, then classifies remaining locations with one more IN
    query. A message is deleted (with its MESSAGE_REMOVED event) only when
    no physical container location remains; leftover view locations are
    removed with it. Returns ``(deleted_count, affected_folder_ids)``.
    """
    delete_ids: list[str] = []
    seen: set[str] = set()
    for action in batch:
        if action.kind != "delete" or action.remote_id in seen:
            continue
        seen.add(action.remote_id)
        delete_ids.append(action.remote_id)
    if not delete_ids:
        return 0, set()
    messages: dict[str, Message] = {}
    for msg in session.scalars(
        select(Message).where(
            Message.account_id == account_id, Message.remote_id.in_(delete_ids)
        )
    ).all():
        messages.setdefault(msg.remote_id, msg)
    ordered = [messages[rid] for rid in delete_ids if rid in messages]
    if not ordered:
        return 0, set()
    message_ids = [msg.id for msg in ordered]
    folder_locations = {
        loc.message_id: loc
        for loc in session.scalars(
            select(MessageLocation).where(
                MessageLocation.folder_id == folder_id,
                MessageLocation.message_id.in_(message_ids),
            )
        ).all()
    }
    for loc in folder_locations.values():
        session.delete(loc)
    if folder_locations:
        session.flush()
    remaining = remaining_locations(session, message_ids)
    orphans = [
        msg for msg in ordered if not has_physical_location(remaining.get(msg.id, []))
    ]
    affected_folders = delete_messages_and_emit_removed(
        session, account_id=account_id, messages=orphans
    )
    return len(orphans), affected_folders


@contextlib.contextmanager
def _reconcile_scan_heartbeat(
    session_factory,
    *,
    account_id: uuid.UUID,
    worker_id: str,
    fencing_token: int,
    lease_ttl: timedelta,
):
    """Periodically renew lease during provider.reconcile full scan (A391)."""
    stop_event = threading.Event()
    fencing_lost = threading.Event()
    interval = min(5.0, max(0.2, lease_ttl.total_seconds() / 3))

    def _heartbeat_worker():
        while not stop_event.wait(timeout=interval):
            with session_factory() as s:
                try:
                    heartbeat_lease(
                        s,
                        account_id=account_id,
                        owner_id=worker_id,
                        fencing_token=fencing_token,
                        ttl=lease_ttl,
                    )
                    s.commit()
                except FencingMismatch:
                    s.rollback()
                    fencing_lost.set()
                    log.warning("reconcile scan heartbeat lost fencing for account %s", account_id)
                    break
                except Exception as exc:
                    s.rollback()
                    log.warning("reconcile scan heartbeat failed for account %s: %s", account_id, exc)

    thread = threading.Thread(
        target=_heartbeat_worker,
        name=f"reconcile-heartbeat-{account_id}",
        daemon=True,
    )
    thread.start()
    try:
        yield fencing_lost
    finally:
        stop_event.set()
        thread.join(timeout=2.0)


def reconcile_folder(
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    *,
    worker_id: str,
    store: CredentialStore | None = None,
    lease_ttl: timedelta = timedelta(minutes=10),
    traffic_class: TrafficClass = TrafficClass.FOREGROUND,
) -> dict:
    """Reconcile local vs remote IDs after a complete scan.

    Provider I/O errors release the lease and surface as ``provider_error``
    (no silent empty-delete). Select/SEARCH failures in IMAP raise rather than
    returning an empty action list.
    """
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
            return {"status": "skipped", "reason": "full_scan_incomplete"}
        try:
            lease = acquire_lease(session, account_id=account_id, owner_id=worker_id, ttl=lease_ttl)
        except LeaseBusy:
            return {"status": "lease_busy"}
        session.commit()
        fencing = lease.fencing_token
        remote_folder = folder.remote_id
        local_ids = local_remote_ids_for_folder(session, folder_id)
        account_snapshot = Account(
            id=account.id,
            email=account.email,
            provider=account.provider,
            credential_ref=account.credential_ref,
            config=dict(account.config or {}),
        )

    try:
        provider = build_provider(account_snapshot, store or get_credential_store(), traffic_class=traffic_class)
        with _reconcile_scan_heartbeat(
            Session,
            account_id=account_id,
            worker_id=worker_id,
            fencing_token=fencing,
            lease_ttl=lease_ttl,
        ) as fencing_lost:
            actions = list(provider.reconcile(remote_folder, local_ids))  # network / full scan inside provider
            if fencing_lost.is_set():
                return {"status": "fencing_mismatch", "deleted": 0, "actions": len(actions)}
    except CAPACITY_ERRORS as exc:
        # Budget deferral: the worker reschedules this job without a
        # failure count; reconcile must not surface as provider_error.
        with Session() as session:
            try:
                release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
                session.commit()
            except FencingMismatch:
                session.rollback()
        delay = float(getattr(exc, "retry_after_seconds", None) or get_capacity_retry_seconds())
        return {"status": "capacity_unavailable", "retry_after": delay}
    except Exception as exc:
        from mail_core.mail.domain.failures import StructuredFailure

        failure = StructuredFailure.from_exception(exc)
        err_summary = failure.format()
        log.error("reconcile provider I/O failed for folder %s: %s", folder_id, failure)
        with Session() as session:
            try:
                release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
                session.commit()
            except FencingMismatch:
                session.rollback()
        result = {
            "status": "provider_error",
            "failure_code": failure.domain.value,
            "failure": failure.to_dict(),
            "error": err_summary,
        }
        return result

    deleted = 0
    batch_starts = range(0, max(1, len(actions)), RECONCILE_DELETE_BATCH_SIZE)
    try:
        for start in batch_starts:
            batch = actions[start : start + RECONCILE_DELETE_BATCH_SIZE]
            is_last_batch = start + RECONCILE_DELETE_BATCH_SIZE >= len(actions)
            with Session() as session:
                try:
                    # Renew and lock the lease row in the same short transaction
                    # that applies this batch. A worker that lost the fence cannot
                    # apply deletes after a newer owner takes over.
                    heartbeat_lease(
                        session,
                        account_id=account_id,
                        owner_id=worker_id,
                        fencing_token=fencing,
                        ttl=lease_ttl,
                    )
                except FencingMismatch:
                    session.rollback()
                    return {"status": "fencing_mismatch", "deleted": deleted, "actions": len(actions)}

                batch_deleted, affected_folders = _apply_delete_batch(
                    session, account_id=account_id, folder_id=folder_id, batch=batch
                )
                cleanup_deleted = 0
                if is_last_batch:
                    cleanup_deleted, cleanup_folders = cleanup_view_only_messages(
                        session, account_id=account_id
                    )
                    affected_folders.update(cleanup_folders)
                total_deleted = deleted + batch_deleted + cleanup_deleted
                if batch_deleted or cleanup_deleted or is_last_batch:
                    affected_folders.add(folder_id)
                    for affected_folder_id in sorted(affected_folders):
                        recompute_folder_stats(session, affected_folder_id)
                        session.add(
                            OutboxEvent(
                                event_type=OutboxEventType.FOLDER_STATS_UPDATED.value,
                                account_id=account_id,
                                payload={
                                    "folder_id": str(affected_folder_id),
                                    "reconcile_deleted": total_deleted,
                                },
                            )
                        )
                if is_last_batch:
                    # t113: a metadata sync target is only satisfied after the
                    # baseline AND a completed reconcile. The watermark commits
                    # in the same transaction as the final delete batch.
                    cp_row = session.get(
                        SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id}
                    )
                    if cp_row is not None:
                        cp_row.last_reconciled_at = datetime.now(timezone.utc)
                    release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
                session.commit()
                deleted = total_deleted
    except FencingMismatch:
        return {"status": "fencing_mismatch", "deleted": deleted, "actions": len(actions)}
    except Exception:
        with Session() as session:
            try:
                release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
                session.commit()
            except FencingMismatch:
                session.rollback()
            except Exception:
                session.rollback()
                log.warning("could not release reconcile lease after batch failure for folder %s", folder_id)
        raise
    return {"status": "ok", "deleted": deleted, "actions": len(actions)}
