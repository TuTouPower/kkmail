"""Sync engine: folder discovery + metadata pages wired for the Worker.

Network I/O runs outside DB transactions; checkpoint/message writes are short
fencing-gated transactions (architecture §7.6).
"""

from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from mail_core.security.credentials import CredentialStore, get_credential_store
from mail_core.sync.context import sync_request_payload
from mail_core.mail.domain.enums import (
    ExecutionOrigin,
    FolderRemoteState,
    JobStatus,
    JobType,
    OutboxEventType,
    SyncPhase,
    SyncRunStatus,
    normalize_execution_origin,
)
from mail_core.mail.domain.folder_views import (
    folder_sync_skip_reason,
    is_gmail_account,
    is_syncable_folder,
)
from mail_core.sync.folder_rebind import (
    expected_folder_kind,
    rebind_system_folders,
)
from mail_core.mail.storage.models import Account, Folder, Message, MessageLocation, OutboxEvent, SyncCheckpoint, SyncRun
from mail_core.providers.connection_slots import (
    CAPACITY_ERRORS,
    TrafficClass,
    get_capacity_retry_seconds,
)
from mail_core.providers.factory import build_provider
from mail_core.providers.http import CursorInvalidError, RateLimitedError
from mail_core.mail.domain.failures import StructuredFailure
from mail_core.sync.checkpoints import invalidate_checkpoint_for_rebuild
from mail_core.sync.execution import (
    OPEN_LINK_STATES,
    TERMINAL_TARGET_STATES,
    bind_target,
    fail_open_targets,
    find_active_job,
)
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
from mail_core.sync.retention import record_message_stats_rows

log = logging.getLogger("mail_core.sync.engine")


def _session_factory():
    from mail_core.db.session import get_session_factory

    return get_session_factory()


def _scan_context_payload(request_id: uuid.UUID | None, folder_id: uuid.UUID | str | None = None) -> dict:
    """Request/target correlation carried by phase jobs."""
    return sync_request_payload(request_id, folder_id=str(folder_id) if folder_id is not None else None)


def _should_enqueue_discovered_folder(role: str | None, *, background: bool) -> bool:
    return not (background and role == "inbox")


def _request_targets(session: Session, request_id: uuid.UUID | None, account_id: uuid.UUID):
    """Sync-request targets of ``request_id`` belonging to this account."""
    if request_id is None:
        return []
    from mail_core.mail.storage.models import SyncRequestTarget

    return list(
        session.scalars(
            select(SyncRequestTarget).where(
                SyncRequestTarget.request_id == request_id,
                SyncRequestTarget.account_id == account_id,
            )
        ).all()
    )


def _sharing_targets(
    session: Session,
    *,
    source_dedupe_key: str | None,
    account_id: uuid.UUID,
):
    """Targets linked to the executing job that depend on the new phase.

    A deduplicated job's payload carries a single ``request_id``, but every
    request deduped onto that job holds a link to the same real job row. Phase
    jobs created during execution are dependencies of all of those requests.
    """
    if source_dedupe_key is None:
        return []
    job = find_active_job(session, source_dedupe_key)
    if job is None:
        return []
    from mail_core.mail.storage.models import SyncRequest, SyncRequestTarget, SyncRequestTargetJob

    target_ids = list(
        session.scalars(
            select(SyncRequestTargetJob.target_id).where(
                SyncRequestTargetJob.job_id == job.id,
                SyncRequestTargetJob.status.in_(OPEN_LINK_STATES),
            )
        ).all()
    )
    if not target_ids:
        return []
    return list(
        session.scalars(
            select(SyncRequestTarget)
            .join(SyncRequest, SyncRequest.id == SyncRequestTarget.request_id)
            .where(
                SyncRequestTarget.id.in_(sorted(set(target_ids))),
                SyncRequestTarget.account_id == account_id,
                SyncRequestTarget.state.notin_(TERMINAL_TARGET_STATES),
                SyncRequest.state.notin_(TERMINAL_TARGET_STATES),
            )
        ).all()
    )


def _bind_phase_jobs(
    session: Session,
    *,
    request_id: uuid.UUID | None,
    account_id: uuid.UUID,
    phase: str,
    folder_id: uuid.UUID,
    job,
    source_dedupe_key: str | None = None,
) -> None:
    """Bind targets to a phase job created during execution.

    Binds the payload request's targets plus the targets of every other
    request sharing the executing job (see :func:`_sharing_targets`).
    """
    targets = _request_targets(session, request_id, account_id)
    seen = {t.id for t in targets}
    for target in _sharing_targets(session, source_dedupe_key=source_dedupe_key, account_id=account_id):
        if target.id not in seen:
            seen.add(target.id)
            targets.append(target)
    if not targets:
        return
    for target in targets:
        bind_target(
            session,
            target=target,
            job=job,
            phase=phase,
            folder_id=folder_id,
            status="queued",
        )


def _apply_folder_attributes(
    folder: Folder,
    rf,
    *,
    expected_kind: str,
) -> None:
    folder.remote_id = rf.remote_id
    folder.name = rf.name
    folder.role = rf.role
    folder.parent_remote_id = rf.parent_remote_id
    folder.kind = expected_kind
    folder.selectable = bool(rf.selectable)
    folder.remote_state = FolderRemoteState.ACTIVE.value


def sync_account_folders(
    account_id: uuid.UUID,
    *,
    worker_id: str,
    execution_origin: ExecutionOrigin | str,
    store: CredentialStore | None = None,
    lease_ttl: timedelta = timedelta(seconds=120),
    request_id: uuid.UUID | None = None,
    traffic_class: TrafficClass = TrafficClass.FOREGROUND,
) -> dict:
    """Discover remote folders, upsert local Folder rows, enqueue metadata jobs.

    ``lease_ttl`` defaults to 120s to cover folder-list RTT; callers that hold the
    lease across multi-page metadata/delta loops must also call ``heartbeat_lease``.
    """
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
            lease = acquire_lease(session, account_id=account_id, owner_id=worker_id, ttl=lease_ttl)
        except LeaseBusy:
            # A concurrent holder owns the account. Schedule a followup instead
            # of reporting a failure: lease contention is not a failed attempt.
            followup = enqueue_job(
                session,
                job_type=JobType.SYNC_ACCOUNT_FOLDERS.value,
                execution_origin=origin,
                account_id=account_id,
                payload=sync_request_payload(request_id),
                priority=60,
                run_after=datetime.now(timezone.utc) + timedelta(seconds=5),
                dedupe_key=f"sync:{account_id}",
            )
            followup_coalesced = followup.status == JobStatus.CLAIMED.value
            session.commit()
            return {
                "status": "lease_busy",
                "followup_scheduled": True,
                "followup_coalesced": followup_coalesced,
            }
        session.commit()
        fencing = lease.fencing_token
        # Detach config for network I/O
        account_snapshot = Account(
            id=account.id,
            email=account.email,
            provider=account.provider,
            credential_ref=account.credential_ref,
            config=dict(account.config or {}),
        )

    try:
        provider = build_provider(account_snapshot, store or get_credential_store(), traffic_class=traffic_class)
        try:
            list_catalog = getattr(provider, "list_folder_catalog", None)
            list_remote_folders = list_catalog if callable(list_catalog) else provider.list_folders
            remote_folders = list(list_remote_folders())  # network
        except CAPACITY_ERRORS as exc:
            # Budget deferral: delayed followup, no failure marking.
            delay = float(getattr(exc, "retry_after_seconds", None) or get_capacity_retry_seconds())
            with Session() as session:
                followup = enqueue_job(
                    session,
                    job_type=JobType.SYNC_ACCOUNT_FOLDERS.value,
                    execution_origin=origin,
                    account_id=account_id,
                    payload=sync_request_payload(request_id),
                    priority=60,
                    run_after=datetime.now(timezone.utc) + timedelta(seconds=delay),
                    dedupe_key=f"sync:{account_id}",
                )
                followup_coalesced = followup.status == JobStatus.CLAIMED.value
                release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
                session.commit()
            return {
                "status": "capacity_unavailable",
                "retry_after": delay,
                "followup_scheduled": True,
                "followup_coalesced": followup_coalesced,
            }
        except RateLimitedError as exc:
            delay = float(exc.retry_after_seconds or 60)
            delay = max(1.0, min(delay, 86400.0))
            with Session() as session:
                enqueue_job(
                    session,
                    job_type=JobType.SYNC_ACCOUNT_FOLDERS.value,
                    execution_origin=origin,
                    account_id=account_id,
                    payload=sync_request_payload(request_id),
                    priority=60,
                    run_after=datetime.now(timezone.utc) + timedelta(seconds=delay),
                    dedupe_key=f"sync:{account_id}",
                )
                release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
                session.commit()
            return {"status": "rate_limited", "retry_after": delay}
    except Exception as exc:
        with Session() as session:
            try:
                release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
                session.commit()
            except FencingMismatch:
                session.rollback()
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

            run = SyncRun(
                account_id=account_id,
                phase=SyncPhase.FOLDER_DISCOVERY.value,
                status=SyncRunStatus.RUNNING.value,
                fencing_token=fencing,
            )
            session.add(run)
            upserted = 0
            folder_ids: list[uuid.UUID] = []
            by_remote = {
                f.remote_id: f
                for f in session.scalars(select(Folder).where(Folder.account_id == account_id)).all()
            }
            remote_ids = {rf.remote_id for rf in remote_folders}
            is_gmail = is_gmail_account(account)

            # A21: Sort folders so inbox is processed and enqueued first
            sorted_remote_folders = sorted(
                remote_folders,
                key=lambda rf: 0 if (getattr(rf, "role", None) == "inbox" or getattr(rf, "name", "").upper() == "INBOX") else 1,
            )

            # Match vanished system folders 1-to-1 to localized replacements before creating new rows.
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
                # A321: virtual folders are identified ONLY by role or the
                # exact remote_id set. A name-substring heuristic would pause
                # user labels such as "[Gmail]/重要客户" forever.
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
                if is_syncable_folder(existing):
                    if not _should_enqueue_discovered_folder(existing.role, background=background):
                        continue
                    cp = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": existing.id})
                    baseline_ready = cp is not None and bool(cp.full_scan_complete)
                    if baseline_ready:
                        delta_job = enqueue_job(
                            session,
                            job_type=JobType.SYNC_FOLDER_DELTA.value,
                            execution_origin=origin,
                            account_id=account_id,
                            payload=sync_request_payload(request_id, folder_id=str(existing.id)),
                            # t074: within one account the inbox delta sorts
                            # strictly ahead of sibling folders (55 < 60).
                            # Priority numbers are the only guarantee — all
                            # child jobs of this transaction share created_at.
                            priority=55 if existing.role == "inbox" else 60,
                            dedupe_key=f"delta:{account_id}:{existing.id}",
                        )
                        if request_id is not None:
                            _bind_phase_jobs(
                                session,
                                request_id=request_id,
                                account_id=account_id,
                                phase="delta",
                                folder_id=existing.id,
                                job=delta_job,
                                source_dedupe_key=f"sync:{account_id}",
                            )
                    else:
                        metadata_job = enqueue_job(
                            session,
                            job_type=JobType.SYNC_FOLDER_METADATA.value,
                            execution_origin=origin,
                            account_id=account_id,
                            payload={"folder_id": str(existing.id), **sync_request_payload(request_id)},
                            # t074: inbox baseline first within the account
                            # (45 < 50), same rationale as the delta above.
                            priority=45 if existing.role == "inbox" else 50,
                            dedupe_key=f"metadata:{account_id}:{existing.id}",
                        )
                        if request_id is not None:
                            _bind_phase_jobs(
                                session,
                                request_id=request_id,
                                account_id=account_id,
                                phase="metadata",
                                folder_id=existing.id,
                                job=metadata_job,
                                source_dedupe_key=f"sync:{account_id}",
                            )

            # Converge all vanished folders (both container and view) uniformly.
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
                    session.add(
                        OutboxEvent(
                            event_type=OutboxEventType.FOLDER_STATS_UPDATED.value,
                            account_id=account_id,
                            payload={"folder_id": str(existing.id)},
                        )
                    )
            session.add(
                OutboxEvent(
                    event_type=OutboxEventType.SYNC_PROGRESS.value,
                    account_id=account_id,
                    payload={"phase": SyncPhase.FOLDER_DISCOVERY.value, "folders": len(folder_ids)},
                )
            )
            run.status = SyncRunStatus.DONE.value
            run.finished_at = datetime.now(timezone.utc)
            run.stats = {"folders": len(folder_ids), "upserted": upserted}
            release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
            session.commit()
            return {"status": "ok", "folders": len(folder_ids), "upserted": upserted}


def _release_lease_quiet(
    session,
    *,
    account_id: uuid.UUID,
    worker_id: str,
    fencing_token: int,
) -> None:
    try:
        release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing_token)
    except FencingMismatch:
        session.rollback()


def _release_lease_after_failed_write(
    Session,
    *,
    account_id: uuid.UUID,
    worker_id: str,
    fencing_token: int,
) -> None:
    """Release the account lease in its own transaction after a failed write.

    A failure in the final write block leaves the lease held until its TTL;
    releasing it immediately lets the next execution pick the account up. The
    cleanup never masks the original exception, and a lease already stolen by a
    newer owner is left untouched (``FencingMismatch`` during release).
    """
    try:
        with Session() as cleanup:
            _release_lease_quiet(
                cleanup,
                account_id=account_id,
                worker_id=worker_id,
                fencing_token=fencing_token,
            )
            cleanup.commit()
    except Exception:  # noqa: BLE001 - cleanup must not hide the original error
        log.warning("failed to release account lease during error cleanup for %s", account_id, exc_info=True)


@contextmanager
def _lease_release_on_error(
    Session,
    *,
    account_id: uuid.UUID,
    worker_id: str,
    fencing_token: int,
):
    try:
        yield
    except BaseException:
        _release_lease_after_failed_write(
            Session,
            account_id=account_id,
            worker_id=worker_id,
            fencing_token=fencing_token,
        )
        raise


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
) -> dict:
    """Pull metadata pages until exhausted or max_pages; enqueue reconcile when done.

    Heartbeats the account lease between pages so long folders do not expire the
    120s default TTL mid-loop (architecture §7.5). Provider I/O exceptions always
    release the lease before propagating.

    ``priority`` is the executing job's priority: metadata requeues
    (lease conflict, rate limit, capacity, unexhausted paging) keep it
    instead of resetting to the type default (t074). The cursor-invalid
    rebuild below keeps its explicit 40 regardless. Direct callers that
    omit it keep the historical 50.
    """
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
            lease = acquire_lease(session, account_id=account_id, owner_id=worker_id, ttl=lease_ttl)
        except LeaseBusy:
            # Re-queue later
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
            followup_coalesced = followup.status == JobStatus.CLAIMED.value
            session.commit()
            return {
                "status": "lease_busy",
                "followup_scheduled": True,
                "followup_coalesced": followup_coalesced,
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
        cp = session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})
        cursor = dict(cp.cursor) if cp else {}
        if cp is not None and cp.uidvalidity is not None and "uidvalidity" not in cursor:
            cursor["uidvalidity"] = int(cp.uidvalidity)
        session.commit()

    total = 0
    exhausted = False
    pages = 0
    try:
        provider = build_provider(account_snapshot, store or get_credential_store(), traffic_class=traffic_class)
        while pages < max_pages:
            page = provider.fetch_metadata_page(remote_id, cursor)  # network
            with Session() as session:
                try:
                    result = apply_metadata_page(
                        session,
                        account_id=account_id,
                        folder_id=folder_id,
                        fencing_token=fencing,
                        page=page,
                    )
                except FencingMismatch:
                    return {"status": "fencing_mismatch", "upserted": total}
                session.add(
                    OutboxEvent(
                        event_type=OutboxEventType.SYNC_PROGRESS.value,
                        account_id=account_id,
                        payload={
                            "phase": SyncPhase.METADATA.value,
                            "folder_id": str(folder_id),
                            "upserted": result.upserted,
                            "exhausted": result.exhausted,
                        },
                    )
                )
                # Heartbeat after each page commit so long scans keep the lease.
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
                record_message_stats_rows(session, result.upserted)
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
                    assert_fencing(session, account_id=account_id, fencing_token=fencing)
                    invalidate_checkpoint_for_rebuild(
                        session, account_id=account_id, folder_id=folder_id, fencing_token=fencing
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
                    followup_coalesced = followup.status == JobStatus.CLAIMED.value
                    release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
                    session.commit()
                except FencingMismatch:
                    session.rollback()
                    return {"status": "fencing_mismatch", "upserted": total}
        return {
            "status": "cursor_invalid",
            "followup_scheduled": True,
            "followup_coalesced": followup_coalesced,
            "upserted": total,
            "pages": pages,
        }
    except CAPACITY_ERRORS as exc:
        delay = float(getattr(exc, "retry_after_seconds", None) or get_capacity_retry_seconds())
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
                followup_coalesced = followup.status == JobStatus.CLAIMED.value
                _release_lease_quiet(session, account_id=account_id, worker_id=worker_id, fencing_token=fencing)
                session.commit()
        return {
            "status": "capacity_unavailable",
            "retry_after": delay,
            "followup_scheduled": True,
            "followup_coalesced": followup_coalesced,
            "upserted": total,
            "pages": pages,
        }
    except RateLimitedError as exc:
        delay = float(exc.retry_after_seconds or 60)
        delay = max(1.0, min(delay, 86400.0))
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
                _release_lease_quiet(session, account_id=account_id, worker_id=worker_id, fencing_token=fencing)
                session.commit()
        return {"status": "rate_limited", "retry_after": delay, "upserted": total, "pages": pages}
    except Exception:
        with _lease_release_on_error(
            Session, account_id=account_id, worker_id=worker_id, fencing_token=fencing
        ):
            with Session() as session:
                _release_lease_quiet(session, account_id=account_id, worker_id=worker_id, fencing_token=fencing)
                session.commit()
        raise

    with _lease_release_on_error(
        Session, account_id=account_id, worker_id=worker_id, fencing_token=fencing
    ):
        with Session() as session:
            try:
                assert_fencing(session, account_id=account_id, fencing_token=fencing)
            except FencingMismatch:
                return {"status": "fencing_mismatch", "upserted": total}
            if exhausted:
                # Reconcile is queued only now — after this folder's metadata
                # fully succeeded (full_scan_complete was set by the last page
                # commit). Timeout/capacity/rate-limit/parse failures never
                # reach this block, so they can never trigger deletion
                # reconcile (design §5.3).
                enqueue_job(
                    session,
                    job_type=JobType.RECONCILE_FOLDER.value,
                    execution_origin=origin,
                    account_id=account_id,
                    payload=sync_request_payload(request_id, folder_id=str(folder_id)),
                    priority=80,
                    dedupe_key=f"reconcile:{account_id}:{folder_id}",
                )
                enqueue_job(
                    session,
                    job_type=JobType.SYNC_FOLDER_DELTA.value,
                    execution_origin=origin,
                    account_id=account_id,
                    payload=sync_request_payload(request_id, folder_id=str(folder_id)),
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
                session.add(
                    OutboxEvent(
                        event_type=OutboxEventType.SYNC_COMPLETED.value,
                        account_id=account_id,
                        payload={"folder_id": str(folder_id), "kind": "metadata"},
                    )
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
            release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
            session.commit()
        return {"status": "ok", "upserted": total, "exhausted": exhausted, "pages": pages}


def local_remote_ids_for_folder(
    session: Session,
    folder_id: uuid.UUID,
    *,
    batch_size: int = 5_000,
    max_ids: int | None = 500_000,
) -> list[str]:
    """Collect remote_ids for a folder using chunked fetches (bounded).

    ``max_ids`` caps memory; reconcile callers should treat truncation as a signal
    to re-run with a higher cap or folder-scoped strategy.
    """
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
        if not isinstance(rid, str) or not rid.strip():
            continue
        out.append(rid)
        if max_ids is not None and len(out) >= max_ids:
            break
    return out
