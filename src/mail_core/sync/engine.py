from __future__ import annotations
from mail_core.realtime.events import emit_event
import logging
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from mail_core.mail.domain.enums import (
    ExecutionOrigin,
    FolderRemoteState,
    JobStatus,
    JobType,
    OutboxEventType,
    SyncPhase,
    normalize_execution_origin,
)
from mail_core.mail.domain.failures import StructuredFailure
from mail_core.mail.domain.folder_views import (
    folder_sync_skip_reason,
    is_gmail_account,
    is_syncable_folder,
)
from mail_core.mail.storage.models import (
    Account,
    Folder,
    Message,
    MessageLocation,
    SyncCheckpoint,
)
from mail_core.providers.connection_slots import (
    CAPACITY_ERRORS,
    TrafficClass,
    get_capacity_retry_seconds,
)
from mail_core.providers.factory import build_provider
from mail_core.providers.http import CursorInvalidError, RateLimitedError
from mail_core.security.credentials import CredentialStore, get_credential_store
from mail_core.sync.checkpoints import invalidate_checkpoint_for_rebuild
from mail_core.sync.context import sync_job_payload
from mail_core.sync.execution import fail_open_targets
from mail_core.sync.folder_rebind import expected_folder_kind, rebind_system_folders
from mail_core.sync.jobs import enqueue_job
from mail_core.sync.leases import (
    FencingMismatch,
    LeaseBusy,
    acquire_lease,
    assert_fencing,
    heartbeat_lease,
    release_lease,
)
from mail_core.sync.metadata import apply_metadata_page

log = logging.getLogger("mail_core.sync.engine")


def _session_factory():
    from mail_core.db.session import get_session_factory

    return get_session_factory()


def _scan_context_payload(
    request_id: uuid.UUID | None, folder_id: uuid.UUID | str | None = None
) -> dict:
    return sync_job_payload(plan_id=request_id, folder_id=folder_id)


def _should_enqueue_discovered_folder(role: str | None, *, background: bool) -> bool:
    return not (background and role == "inbox")


def _apply_folder_attributes(folder: Folder, rf, *, expected_kind: str) -> None:
    folder.remote_id = rf.remote_id
    folder.name = rf.name
    folder.role = rf.role
    folder.parent_remote_id = rf.parent_remote_id
    folder.kind = expected_kind
    folder.selectable = bool(rf.selectable)
    folder.remote_state = FolderRemoteState.ACTIVE.value


def _release_lease_quiet(
    session: Session, *, account_id: uuid.UUID, worker_id: str, fencing_token: int
) -> None:
    try:
        release_lease(
            session,
            account_id=account_id,
            owner_id=worker_id,
            fencing_token=fencing_token,
        )
    except FencingMismatch:
        session.rollback()


@contextmanager
def _lease_release_on_error(
    Session, *, account_id: uuid.UUID, worker_id: str, fencing_token: int
):
    try:
        yield
    except BaseException:
        try:
            with Session() as cleanup:
                _release_lease_quiet(
                    cleanup,
                    account_id=account_id,
                    worker_id=worker_id,
                    fencing_token=fencing_token,
                )
                cleanup.commit()
        except Exception:
            log.warning(
                "failed to release account lease during error cleanup for %s",
                account_id,
                exc_info=True,
            )
        raise


def sync_account_folders(
    account_id: uuid.UUID,
    *,
    worker_id: str,
    execution_origin: ExecutionOrigin | str,
    store: CredentialStore | None = None,
    lease_ttl: timedelta = timedelta(seconds=120),
    request_id: uuid.UUID | None = None,
    traffic_class: TrafficClass = TrafficClass.FOREGROUND,
    plan_driven: bool = False,
) -> dict:
    origin = normalize_execution_origin(execution_origin)
    background = origin is ExecutionOrigin.BACKGROUND
    Session = _session_factory()
    with Session() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise ValueError(f"account {account_id} not found")
        if not account.sync_enabled:
            return {"status": "sync_disabled"}
        try:
            lease = acquire_lease(
                session, account_id=account_id, owner_id=worker_id, ttl=lease_ttl
            )
        except LeaseBusy:
            followup = enqueue_job(
                session,
                job_type=JobType.SYNC_ACCOUNT_FOLDERS.value,
                execution_origin=origin,
                account_id=account_id,
                payload=sync_job_payload(plan_id=request_id),
                priority=60,
                run_after=datetime.now(timezone.utc) + timedelta(seconds=5),
                dedupe_key=f"sync:{account_id}",
            )
            coalesced = followup.status == JobStatus.CLAIMED.value
            session.commit()
            return {
                "status": "lease_busy",
                "followup_scheduled": True,
                "followup_coalesced": coalesced,
            }
        fencing = lease.fencing_token
        is_gmail = is_gmail_account(account)
        account_snapshot = Account(
            id=account.id,
            email=account.email,
            provider=account.provider,
            credential_ref=account.credential_ref,
            config=dict(account.config or {}),
        )
        session.commit()
    try:
        provider = build_provider(
            account_snapshot,
            store or get_credential_store(),
            traffic_class=traffic_class,
        )
        try:
            list_fn = getattr(provider, "list_folder_catalog", None)
            remote_folders = list(
                list_fn() if callable(list_fn) else provider.list_folders()
            )
        except CAPACITY_ERRORS as exc:
            delay = float(
                getattr(exc, "retry_after_seconds", None)
                or get_capacity_retry_seconds()
            )
            with Session() as session:
                followup = enqueue_job(
                    session,
                    job_type=JobType.SYNC_ACCOUNT_FOLDERS.value,
                    execution_origin=origin,
                    account_id=account_id,
                    payload=sync_job_payload(plan_id=request_id),
                    priority=60,
                    run_after=datetime.now(timezone.utc) + timedelta(seconds=delay),
                    dedupe_key=f"sync:{account_id}",
                )
                coalesced = followup.status == JobStatus.CLAIMED.value
                release_lease(
                    session,
                    account_id=account_id,
                    owner_id=worker_id,
                    fencing_token=fencing,
                )
                session.commit()
            return {
                "status": "capacity_unavailable",
                "retry_after": delay,
                "followup_scheduled": True,
                "followup_coalesced": coalesced,
            }
        except RateLimitedError as exc:
            delay = max(1.0, min(float(exc.retry_after_seconds or 60), 86400.0))
            with Session() as session:
                enqueue_job(
                    session,
                    job_type=JobType.SYNC_ACCOUNT_FOLDERS.value,
                    execution_origin=origin,
                    account_id=account_id,
                    payload=sync_job_payload(plan_id=request_id),
                    priority=60,
                    run_after=datetime.now(timezone.utc) + timedelta(seconds=delay),
                    dedupe_key=f"sync:{account_id}",
                )
                release_lease(
                    session,
                    account_id=account_id,
                    owner_id=worker_id,
                    fencing_token=fencing,
                )
                session.commit()
            return {"status": "rate_limited", "retry_after": delay}
    except Exception:
        with Session() as session:
            try:
                release_lease(
                    session,
                    account_id=account_id,
                    owner_id=worker_id,
                    fencing_token=fencing,
                )
                session.commit()
            except Exception:
                session.rollback()
        raise
    with _lease_release_on_error(
        Session, account_id=account_id, worker_id=worker_id, fencing_token=fencing
    ):
        with Session() as session:
            try:
                assert_fencing(session, account_id=account_id, fencing_token=fencing)
            except FencingMismatch:
                return {"status": "fencing_mismatch"}
            upserted = 0
            folder_ids: list[uuid.UUID] = []
            by_remote = {
                f.remote_id: f
                for f in session.scalars(
                    select(Folder).where(Folder.account_id == account_id)
                ).all()
            }
            remote_ids = {rf.remote_id for rf in remote_folders}
            sorted_remote_folders = sorted(
                remote_folders,
                key=lambda rf: 0
                if getattr(rf, "role", None) == "inbox"
                or getattr(rf, "name", "").upper() == "INBOX"
                else 1,
            )
            rebind_by_remote_id = rebind_system_folders(
                session,
                account_id=account_id,
                sorted_remote_folders=sorted_remote_folders,
                by_remote=by_remote,
                remote_ids=remote_ids,
                is_gmail=is_gmail,
                apply_folder_attributes=_apply_folder_attributes,
            )
            upserted += len(rebind_by_remote_id)
            matched_ids: set[uuid.UUID] = set()
            for rf in sorted_remote_folders:
                expected_kind = expected_folder_kind(rf, is_gmail=is_gmail)
                existing = by_remote.get(rf.remote_id)
                if existing is None:
                    existing = Folder(
                        account_id=account_id,
                        remote_id=rf.remote_id,
                        name=rf.name,
                        role=rf.role,
                        kind=expected_kind,
                        parent_remote_id=rf.parent_remote_id,
                        selectable=bool(rf.selectable),
                        remote_state=FolderRemoteState.ACTIVE.value,
                    )
                    session.add(existing)
                    session.flush()
                    by_remote[rf.remote_id] = existing
                    upserted += 1
                elif rf.remote_id not in rebind_by_remote_id:
                    _apply_folder_attributes(existing, rf, expected_kind=expected_kind)
                matched_ids.add(existing.id)
                folder_ids.append(existing.id)
                if (
                    is_syncable_folder(existing)
                    and (not plan_driven)
                    and _should_enqueue_discovered_folder(
                        existing.role, background=background
                    )
                ):
                    cp = session.get(
                        SyncCheckpoint,
                        {"account_id": account_id, "folder_id": existing.id},
                    )
                    if cp is not None and bool(cp.full_scan_complete):
                        enqueue_job(
                            session,
                            job_type=JobType.SYNC_FOLDER_DELTA.value,
                            execution_origin=origin,
                            account_id=account_id,
                            payload=sync_job_payload(
                                plan_id=request_id, folder_id=str(existing.id)
                            ),
                            priority=55 if existing.role == "inbox" else 60,
                            dedupe_key=f"delta:{account_id}:{existing.id}",
                        )
                    else:
                        enqueue_job(
                            session,
                            job_type=JobType.SYNC_FOLDER_METADATA.value,
                            execution_origin=origin,
                            account_id=account_id,
                            payload={
                                "folder_id": str(existing.id),
                                **sync_job_payload(plan_id=request_id),
                            },
                            priority=45 if existing.role == "inbox" else 50,
                            dedupe_key=f"metadata:{account_id}:{existing.id}",
                        )
            for existing in by_remote.values():
                if (
                    existing.id not in matched_ids
                    and existing.remote_state != FolderRemoteState.MISSING.value
                ):
                    existing.remote_state = FolderRemoteState.MISSING.value
                    fail_open_targets(
                        session,
                        folder_id=existing.id,
                        error_code="folder_deleted",
                        safe_error="Folder no longer exists on the server",
                    )
                    emit_event(
                        session,
                        event_type=OutboxEventType.FOLDER_STATS_UPDATED.value,
                        account_id=account_id,
                        payload={"folder_id": str(existing.id), "folder_removed": True},
                    )
            emit_event(
                session,
                event_type=OutboxEventType.SYNC_PROGRESS.value,
                account_id=account_id,
                payload={
                    "phase": SyncPhase.FOLDER_DISCOVERY.value,
                    "folders": len(folder_ids),
                },
            )
            release_lease(
                session,
                account_id=account_id,
                owner_id=worker_id,
                fencing_token=fencing,
            )
            session.commit()
            return {"status": "ok", "folders": len(folder_ids), "upserted": upserted}


def sync_folder_metadata(
    account_id: uuid.UUID,
    folder_id: uuid.UUID,
    *,
    worker_id: str,
    execution_origin: ExecutionOrigin | str,
    store: CredentialStore | None = None,
    lease_ttl: timedelta = timedelta(seconds=120),
    max_pages: int = 10,
    request_id: uuid.UUID | None = None,
    traffic_class: TrafficClass = TrafficClass.FOREGROUND,
    priority: int = 50,
    plan_driven: bool = False,
) -> dict:
    origin = normalize_execution_origin(execution_origin)
    Session = _session_factory()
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
        try:
            lease = acquire_lease(
                session, account_id=account_id, owner_id=worker_id, ttl=lease_ttl
            )
        except LeaseBusy:
            followup = enqueue_job(
                session,
                job_type=JobType.SYNC_FOLDER_METADATA.value,
                execution_origin=origin,
                account_id=account_id,
                payload=_scan_context_payload(request_id, folder_id),
                priority=priority,
                run_after=datetime.now(timezone.utc) + timedelta(seconds=5),
                dedupe_key=f"metadata:{account_id}:{folder_id}",
            )
            coalesced = followup.status == JobStatus.CLAIMED.value
            session.commit()
            return {
                "status": "lease_busy",
                "followup_scheduled": True,
                "followup_coalesced": coalesced,
            }
        fencing = lease.fencing_token
        remote_id = folder.remote_id
        account_snapshot = Account(
            id=account.id,
            email=account.email,
            provider=account.provider,
            credential_ref=account.credential_ref,
            config=dict(account.config or {}),
        )
        cp = session.get(
            SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id}
        )
        cursor = dict(cp.cursor) if cp else {}
        if (
            cp is not None
            and cp.uidvalidity is not None
            and ("uidvalidity" not in cursor)
        ):
            cursor["uidvalidity"] = int(cp.uidvalidity)
        settled_before_fetch: dict[str, int] = {}
        if hasattr(session, "execute"):
            try:
                settled_before_fetch = {
                    rid: int(rev or 0)
                    for rid, rev in session.execute(
                        select(Message.remote_id, Message.settled_intent_revision)
                        .join(MessageLocation, MessageLocation.message_id == Message.id)
                        .where(MessageLocation.folder_id == folder_id)
                    ).all()
                }
            except Exception:
                settled_before_fetch = {}
        session.commit()
    total = pages = 0
    exhausted = False
    open_sess = close_sess = None
    try:
        provider = build_provider(
            account_snapshot,
            store or get_credential_store(),
            traffic_class=traffic_class,
        )
        open_sess = getattr(provider, "open_session", None)
        close_sess = getattr(provider, "close_session", None)
        if callable(open_sess):
            open_sess()
        while pages < max_pages:
            page = provider.fetch_metadata_page(remote_id, cursor)
            with Session() as session:
                try:
                    apply_kwargs: dict = {
                        "account_id": account_id,
                        "folder_id": folder_id,
                        "fencing_token": fencing,
                        "page": page,
                    }
                    if settled_before_fetch:
                        apply_kwargs["pre_fetch_settled_revisions"] = (
                            settled_before_fetch
                        )
                    try:
                        result = apply_metadata_page(session, **apply_kwargs)
                    except TypeError:
                        result = apply_metadata_page(
                            session,
                            account_id=account_id,
                            folder_id=folder_id,
                            fencing_token=fencing,
                            page=page,
                        )
                except FencingMismatch:
                    return {"status": "fencing_mismatch", "upserted": total}
                emit_event(
                    session,
                    event_type=OutboxEventType.SYNC_PROGRESS.value,
                    account_id=account_id,
                    payload={
                        "phase": SyncPhase.METADATA.value,
                        "folder_id": str(folder_id),
                        "upserted": result.upserted,
                        "exhausted": result.exhausted,
                    },
                )
                try:
                    heartbeat_lease(
                        session,
                        account_id=account_id,
                        owner_id=worker_id,
                        fencing_token=fencing,
                        ttl=lease_ttl,
                    )
                except FencingMismatch:
                    session.rollback()
                    return {"status": "fencing_mismatch", "upserted": total}
                session.commit()
                total += result.upserted
                cursor = result.cursor
                exhausted = result.exhausted
            pages += 1
            if exhausted:
                break
    except CursorInvalidError as exc:
        with _lease_release_on_error(
            Session, account_id=account_id, worker_id=worker_id, fencing_token=fencing
        ):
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
                        payload={
                            "folder_id": str(folder_id),
                            "reason": "cursor_invalid",
                            "detail": StructuredFailure.from_exception(exc).format(),
                            **_scan_context_payload(request_id, folder_id),
                        },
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
                    session.rollback()
                    return {"status": "fencing_mismatch", "upserted": total}
        return {
            "status": "cursor_invalid",
            "followup_scheduled": True,
            "followup_coalesced": coalesced,
            "upserted": total,
            "pages": pages,
        }
    except CAPACITY_ERRORS as exc:
        delay = float(
            getattr(exc, "retry_after_seconds", None) or get_capacity_retry_seconds()
        )
        with _lease_release_on_error(
            Session, account_id=account_id, worker_id=worker_id, fencing_token=fencing
        ):
            with Session() as session:
                followup = enqueue_job(
                    session,
                    job_type=JobType.SYNC_FOLDER_METADATA.value,
                    execution_origin=origin,
                    account_id=account_id,
                    payload=_scan_context_payload(request_id, folder_id),
                    priority=priority,
                    run_after=datetime.now(timezone.utc) + timedelta(seconds=delay),
                    dedupe_key=f"metadata:{account_id}:{folder_id}",
                )
                coalesced = followup.status == JobStatus.CLAIMED.value
                _release_lease_quiet(
                    session,
                    account_id=account_id,
                    worker_id=worker_id,
                    fencing_token=fencing,
                )
                session.commit()
        return {
            "status": "capacity_unavailable",
            "retry_after": delay,
            "followup_scheduled": True,
            "followup_coalesced": coalesced,
            "upserted": total,
            "pages": pages,
        }
    except RateLimitedError as exc:
        delay = max(1.0, min(float(exc.retry_after_seconds or 60), 86400.0))
        with _lease_release_on_error(
            Session, account_id=account_id, worker_id=worker_id, fencing_token=fencing
        ):
            with Session() as session:
                enqueue_job(
                    session,
                    job_type=JobType.SYNC_FOLDER_METADATA.value,
                    execution_origin=origin,
                    account_id=account_id,
                    payload=_scan_context_payload(request_id, folder_id),
                    priority=priority,
                    run_after=datetime.now(timezone.utc) + timedelta(seconds=delay),
                    dedupe_key=f"metadata:{account_id}:{folder_id}",
                )
                _release_lease_quiet(
                    session,
                    account_id=account_id,
                    worker_id=worker_id,
                    fencing_token=fencing,
                )
                session.commit()
        return {
            "status": "rate_limited",
            "retry_after": delay,
            "upserted": total,
            "pages": pages,
        }
    except Exception:
        with _lease_release_on_error(
            Session, account_id=account_id, worker_id=worker_id, fencing_token=fencing
        ):
            with Session() as session:
                _release_lease_quiet(
                    session,
                    account_id=account_id,
                    worker_id=worker_id,
                    fencing_token=fencing,
                )
                session.commit()
        raise
    finally:
        if callable(close_sess):
            close_sess()
    with _lease_release_on_error(
        Session, account_id=account_id, worker_id=worker_id, fencing_token=fencing
    ):
        with Session() as session:
            try:
                assert_fencing(session, account_id=account_id, fencing_token=fencing)
            except FencingMismatch:
                return {"status": "fencing_mismatch", "upserted": total}
            if exhausted:
                if not plan_driven:
                    enqueue_job(
                        session,
                        job_type=JobType.RECONCILE_FOLDER.value,
                        execution_origin=origin,
                        account_id=account_id,
                        payload=sync_job_payload(
                            plan_id=request_id, folder_id=str(folder_id)
                        ),
                        priority=80,
                        dedupe_key=f"reconcile:{account_id}:{folder_id}",
                    )
                    enqueue_job(
                        session,
                        job_type=JobType.SYNC_FOLDER_DELTA.value,
                        execution_origin=origin,
                        account_id=account_id,
                        payload=sync_job_payload(
                            plan_id=request_id, folder_id=str(folder_id)
                        ),
                        priority=60,
                        run_after=datetime.now(timezone.utc) + timedelta(seconds=2),
                        dedupe_key=f"delta:{account_id}:{folder_id}",
                    )
                enqueue_job(
                    session,
                    job_type=JobType.ARCHIVE_MIME_BATCH.value,
                    execution_origin=ExecutionOrigin.BACKGROUND,
                    account_id=account_id,
                    priority=40,
                    dedupe_key=f"archive_mime_batch:{account_id}",
                )
                emit_event(
                    session,
                    event_type=OutboxEventType.SYNC_COMPLETED.value,
                    account_id=account_id,
                    payload={"folder_id": str(folder_id), "kind": "metadata"},
                )
            else:
                enqueue_job(
                    session,
                    job_type=JobType.SYNC_FOLDER_METADATA.value,
                    execution_origin=origin,
                    account_id=account_id,
                    payload=_scan_context_payload(request_id, folder_id),
                    priority=priority,
                    dedupe_key=f"metadata:{account_id}:{folder_id}",
                )
            release_lease(
                session,
                account_id=account_id,
                owner_id=worker_id,
                fencing_token=fencing,
            )
            session.commit()
        return {
            "status": "ok",
            "upserted": total,
            "exhausted": exhausted,
            "pages": pages,
        }


def local_remote_ids_for_folder(
    session: Session,
    folder_id: uuid.UUID,
    *,
    batch_size: int = 5000,
    max_ids: int | None = 500000,
) -> list[str]:
    out: list[str] = []
    stmt = (
        select(Message.remote_id)
        .join(MessageLocation, MessageLocation.message_id == Message.id)
        .where(
            MessageLocation.folder_id == folder_id,
            Message.remote_id.is_not(None),
            Message.remote_id != "",
        )
        .order_by(Message.id.asc())
        .execution_options(yield_per=batch_size)
    )
    for (rid,) in session.execute(stmt):
        if isinstance(rid, str) and rid.strip():
            out.append(rid)
            if max_ids is not None and len(out) >= max_ids:
                break
    return out
