from __future__ import annotations
import logging
import math
import uuid
from datetime import datetime
from typing import Any
from sqlalchemy.orm import Session
from mail_core.accounts.health import (
    mark_credential_invalid,
    record_connectivity_failure,
    record_connectivity_success,
    set_sync_activity,
)
from mail_core.mail.domain.failures import FailureDomain, StructuredFailure
from mail_core.sync.context import (
    AccountFailureKind,
    account_failure_kind,
    execution_origin_for_job,
    resolve_sync_context,
    structured_failure_from_outcome,
)
from mail_core.mail.domain.enums import (
    CredentialState,
    ExecutionOrigin,
    JobStatus,
    JobType,
)
from mail_core.mail.storage.models import Account
from mail_core.sync.coordinator import CoordinatorTask
from mail_core.security.credentials import get_credential_store
from mail_core.providers.connection_slots import (
    get_capacity_retry_seconds,
    is_capacity_error,
    traffic_class_for_job,
)
from mail_core.sync.jobs import complete_job, fail_job, reschedule_job

log = logging.getLogger("mail_core.worker.handlers")
_ACCOUNT_SYNC_JOB_TYPES = (
    JobType.SYNC_ACCOUNT_FOLDERS.value,
    JobType.SYNC_FOLDER_METADATA.value,
    JobType.SYNC_FOLDER_DELTA.value,
    JobType.RECONCILE_FOLDER.value,
)
_FOLDER_SYNC_JOB_TYPES = (
    JobType.SYNC_FOLDER_METADATA.value,
    JobType.SYNC_FOLDER_DELTA.value,
    JobType.RECONCILE_FOLDER.value,
)
_PROVIDER_JOB_TYPES = (
    *_ACCOUNT_SYNC_JOB_TYPES,
    JobType.REMOTE_OPERATION_PUSH.value,
    JobType.ARCHIVE_MIME_BATCH.value,
)
_RESULT_LOG_COUNT_KEYS = (
    "actions",
    "claimed",
    "completed",
    "deleted",
    "failed",
    "flagged",
    "folders",
    "pages",
    "pushed",
    "upserted",
    "used_bytes",
)
_RESULT_LOG_DURATION_KEYS = ("duration_s", "duration_seconds")


def _result_log_summary(result: dict[str, Any]) -> dict[str, str | int | float]:
    summary: dict[str, str | int | float] = {}
    status = result.get("status")
    if isinstance(status, str):
        summary["status"] = status
    for key in _RESULT_LOG_COUNT_KEYS:
        value = result.get(key)
        if isinstance(value, int) and (not isinstance(value, bool)):
            summary[key] = value
    for key in _RESULT_LOG_DURATION_KEYS:
        value = result.get(key)
        if isinstance(value, (int, float)) and (not isinstance(value, bool)):
            summary[key] = value
    return summary


def _uuid_or_none(value: Any) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _coerce_retry_after(value: Any, *, fallback: float | None = None) -> float:
    fb = get_capacity_retry_seconds() if fallback is None else fallback
    if isinstance(value, bool):
        return fb
    try:
        delay = float(value)
    except (TypeError, ValueError):
        return fb
    if not math.isfinite(delay) or delay < 0:
        return fb
    return delay


def _validate_job_payload(job: CoordinatorTask) -> tuple[dict[str, Any], str | None]:
    if job.payload is None:
        payload: dict[str, Any] = {}
    elif isinstance(job.payload, dict):
        payload = dict(job.payload)
    else:
        return ({}, "payload must be an object")
    if job.job_type in _FOLDER_SYNC_JOB_TYPES:
        folder_id = payload.get("folder_id")
        if not isinstance(folder_id, str) or not folder_id.strip():
            return (payload, "folder_id is required")
        try:
            uuid.UUID(folder_id)
        except ValueError:
            return (payload, "folder_id must be a UUID")
    if job.job_type == JobType.SYNC_FOLDER_DELTA.value:
        poll_round = payload.get("poll_round")
        if poll_round not in (None, ""):
            if isinstance(poll_round, bool) or not isinstance(poll_round, (int, str)):
                return (payload, "poll_round must be an integer")
            try:
                int(poll_round)
            except ValueError:
                return (payload, "poll_round must be an integer")
    if job.job_type == JobType.GC_BLOBS.value:
        cool_off_hours = payload.get("cool_off_hours")
        if cool_off_hours not in (None, ""):
            if isinstance(cool_off_hours, bool) or not isinstance(
                cool_off_hours, (int, float, str)
            ):
                return (payload, "cool_off_hours must be a finite number >= 0")
            try:
                cool_off_value = float(cool_off_hours)
            except ValueError:
                return (payload, "cool_off_hours must be a finite number >= 0")
            if not math.isfinite(cool_off_value) or cool_off_value < 0:
                return (payload, "cool_off_hours must be a finite number >= 0")
    if job.job_type == JobType.BACKUP_RUN.value:
        output_dir = payload.get("output_dir")
        if output_dir is not None and (not isinstance(output_dir, str)):
            return (payload, "output_dir must be a string")
    return (payload, None)


def _apply_account_health(session: Session, job: CoordinatorTask, result: Any) -> None:
    if job.account_id is None or job.job_type not in _ACCOUNT_SYNC_JOB_TYPES:
        return
    status = result.get("status") if isinstance(result, dict) else None
    is_background, _ = resolve_sync_context(session, job)
    if status == "ok":
        record_connectivity_success(session, job.account_id)
        return
    kind = account_failure_kind(result=result, is_background=is_background)
    if kind is AccountFailureKind.AUTH:
        mark_credential_invalid(session, job.account_id)
    elif kind is AccountFailureKind.TRANSPORT:
        failure = structured_failure_from_outcome(result)
        record_connectivity_failure(session, job.account_id, error=failure)


def _finish_activity(session: Session, job: CoordinatorTask) -> None:
    if job.account_id is not None and job.job_type in _ACCOUNT_SYNC_JOB_TYPES:
        set_sync_activity(session, job.account_id, active=False)


def _evaluate_result(
    session: Session, job: CoordinatorTask, result: dict, worker_id: str
) -> bool:
    status = result.get("status")
    _apply_account_health(session, job, result)
    if status == "capacity_unavailable":
        if result.get("followup_scheduled"):
            complete_job(session, job, worker_id=worker_id, result=result)
            return True
        delay = result.get("retry_after")
        reschedule_job(
            session, job, worker_id=worker_id, delay_seconds=_coerce_retry_after(delay)
        )
        return False
    if status == "provider_error" and (not result.get("followup_scheduled")):
        failure = structured_failure_from_outcome(result)
        if failure.domain is FailureDomain.AUTH:
            fail_job(session, job, failure, worker_id=worker_id, max_attempts=1)
            return False
        if result.get("fencing_token") is not None and (
            not isinstance(result.get("fencing_token"), bool)
        ):
            if isinstance(getattr(job, "payload", None), dict):
                stamped = dict(job.payload or {})
                stamped["_fencing_token"] = int(result["fencing_token"])
                job.payload = stamped
        reschedule_job(
            session, job, worker_id=worker_id, count_failure=True, error=failure
        )
        return False
    if status in ("ok", "sync_disabled", "skipped", "rate_limited") or result.get(
        "followup_scheduled"
    ):
        complete_job(session, job, worker_id=worker_id, result=result)
        return True
    err_msg = str(result.get("error") or status or "job failed")
    log.warning("job %s (%s) returned non-ok status: %s", job.id, job.job_type, status)
    fail_job(session, job, f"{status}: {err_msg}", worker_id=worker_id)
    return False


def handle_job(
    session: Session, job: CoordinatorTask, *, worker_id: str | None = None
) -> bool:
    from mail_core.logging_config import trace_scope

    with trace_scope(f"job:{job.id.hex[:8]}"):
        try:
            return _handle_job_impl(session, job, worker_id=worker_id)
        finally:
            if job.status in (JobStatus.DONE.value, JobStatus.FAILED.value):
                _finish_activity(session, job)


def _handle_job_impl(
    session: Session, job: CoordinatorTask, *, worker_id: str | None = None
) -> bool:
    worker_id = worker_id or job.locked_by or "worker"
    payload, invalid_payload = _validate_job_payload(job)
    if invalid_payload is not None:
        log.warning(
            "job %s (%s) has invalid_payload: %s", job.id, job.job_type, invalid_payload
        )
        fail_job(
            session,
            job,
            f"invalid_payload: {invalid_payload}",
            worker_id=worker_id,
            max_attempts=1,
        )
        return False
    account_id = job.account_id
    execution_origin, _ = execution_origin_for_job(session, job)
    traffic_class = traffic_class_for_job(
        job.job_type, payload=payload, execution_origin=execution_origin
    )
    execution_owner = f"{worker_id}:{job.id}"
    if account_id is not None and job.job_type in _ACCOUNT_SYNC_JOB_TYPES:
        set_sync_activity(session, account_id, active=True)
    try:
        if job.job_type in _PROVIDER_JOB_TYPES:
            if account_id is None:
                log.info("job %s missing account_id, marking complete", job.id)
                complete_job(session, job, worker_id=worker_id)
                return True
            acc = session.get(Account, account_id)
            sync_disabled = job.job_type in _ACCOUNT_SYNC_JOB_TYPES and (
                acc is not None and (not acc.sync_enabled)
            )
            credential_invalid = (
                acc is not None
                and acc.credential_state == CredentialState.INVALID.value
            )
            if acc is None or sync_disabled or credential_invalid:
                log.info(
                    "account %s not found, sync disabled or credential invalid; skipping job %s",
                    account_id,
                    job.id,
                )
                complete_job(session, job, worker_id=worker_id)
                return True
        if job.job_type == JobType.SYNC_ACCOUNT_FOLDERS.value:
            if account_id is None:
                raise ValueError("account_id required")
            from mail_core.sync.engine import sync_account_folders

            session.commit()
            result = sync_account_folders(
                account_id,
                worker_id=execution_owner,
                store=get_credential_store(),
                traffic_class=traffic_class,
                execution_origin=execution_origin,
                request_id=_uuid_or_none(payload.get("plan_id")),
                plan_driven=bool(payload.get("target_ids")),
            )
            log.info("sync_account_folders %s", _result_log_summary(result))
            return _evaluate_result(session, job, result, worker_id)
        if job.job_type == JobType.SYNC_FOLDER_METADATA.value:
            if account_id is None:
                raise ValueError("account_id required")
            folder_id = uuid.UUID(str(payload["folder_id"]))
            from mail_core.sync.engine import sync_folder_metadata

            session.commit()
            result = sync_folder_metadata(
                account_id,
                folder_id,
                worker_id=execution_owner,
                store=get_credential_store(),
                traffic_class=traffic_class,
                request_id=_uuid_or_none(payload.get("plan_id")),
                execution_origin=execution_origin,
                priority=job.priority,
                plan_driven=bool(payload.get("target_ids")),
            )
            log.info("sync_folder_metadata %s", _result_log_summary(result))
            return _evaluate_result(session, job, result, worker_id)
        if job.job_type == JobType.RECONCILE_FOLDER.value:
            if account_id is None:
                raise ValueError("account_id required")
            folder_id = uuid.UUID(str(payload["folder_id"]))
            from mail_core.sync.reconcile import reconcile_folder

            session.commit()
            result = reconcile_folder(
                account_id,
                folder_id,
                worker_id=execution_owner,
                store=get_credential_store(),
                traffic_class=traffic_class,
            )
            log.info("reconcile_folder %s", _result_log_summary(result))
            return _evaluate_result(session, job, result, worker_id)
        if job.job_type == JobType.REMOTE_OPERATION_PUSH.value:
            if account_id is None:
                raise ValueError("account_id required")
            from mail_core.sync.remote_push import push_remote_operations

            session.commit()
            result = push_remote_operations(
                account_id,
                worker_id=execution_owner,
                store=get_credential_store(),
                traffic_class=traffic_class,
                execution_origin=execution_origin,
            )
            log.info("remote_operation_push %s", _result_log_summary(result))
            return _evaluate_result(session, job, result, worker_id)
        if job.job_type == JobType.ARCHIVE_MIME_BATCH.value:
            from mail_core.blobs.archive import run_archive_batch

            session.commit()
            result = run_archive_batch(
                account_id=account_id,
                worker_id=execution_owner,
                store=get_credential_store(),
                payload=payload,
                traffic_class=traffic_class,
            )
            log.info("archive_mime_batch %s", _result_log_summary(result))
            return _evaluate_result(session, job, result, worker_id)
        if job.job_type == JobType.OUTBOX_DISPATCH_WAKE.value:
            complete_job(session, job, worker_id=worker_id)
            log.info("outbox_dispatch_wake is a no-op in the in-process model")
            return True
        if job.job_type == JobType.SYNC_FOLDER_DELTA.value:
            if account_id is None:
                raise ValueError("account_id required")
            folder_id = uuid.UUID(str(payload["folder_id"]))
            from mail_core.sync.delta import sync_folder_delta

            session.commit()
            result = sync_folder_delta(
                account_id,
                folder_id,
                worker_id=execution_owner,
                store=get_credential_store(),
                traffic_class=traffic_class,
                poll_round=int(payload.get("poll_round") or 0),
                priority=job.priority,
                request_id=_uuid_or_none(payload.get("plan_id")),
                execution_origin=execution_origin,
                job_id=job.id,
                final_session=session,
                plan_driven=bool(payload.get("target_ids")),
            )
            log.info("sync_folder_delta %s", _result_log_summary(result))
            return _evaluate_result(session, job, result, worker_id)
        if job.job_type == JobType.GC_BLOBS.value:
            from mail_core.blobs.archive import maybe_resume_quota_paused_archives
            from mail_core.blobs.gc import run_gc_blobs

            session.commit()
            hours = float(payload.get("cool_off_hours") or 24)
            result = run_gc_blobs(
                cool_off_hours=hours, dry_run=bool(payload.get("dry_run"))
            )
            log.info("gc_blobs %s", _result_log_summary(result))
            if not payload.get("dry_run"):
                try:
                    maybe_resume_quota_paused_archives()
                except Exception as resume_exc:
                    log.warning(
                        "post-gc maybe_resume_quota_paused_archives error: %s",
                        resume_exc,
                    )
            return _evaluate_result(session, job, result, worker_id)
        if job.job_type == JobType.BACKUP_RUN.value:
            from mail_core.backup.package import run_backup

            session.commit()
            result = run_backup(output_dir=payload.get("output_dir"))
            log.info("backup_run %s", _result_log_summary(result))
            return _evaluate_result(session, job, result, worker_id)
        fail_job(session, job, f"unknown job_type {job.job_type}", worker_id=worker_id)
        return False
    except Exception as exc:
        if is_capacity_error(exc):
            log.info(
                "job %s (%s) deferred: provider connection capacity",
                job.id,
                job.job_type,
            )
            session.rollback()
            reschedule_job(
                session,
                job,
                worker_id=worker_id,
                delay_seconds=_coerce_retry_after(
                    getattr(exc, "retry_after_seconds", None)
                ),
            )
            return False
        failure = StructuredFailure.from_exception(exc)
        log.error("job %s (%s) failed: %s", job.id, job.job_type, failure)
        log.debug("job %s traceback", job.id, exc_info=True)
        session.rollback()
        _apply_account_health(session, job, failure)
        if failure.domain is FailureDomain.AUTH:
            fail_job(session, job, failure, worker_id=worker_id, max_attempts=1)
            return False
        reschedule_job(
            session, job, worker_id=worker_id, count_failure=True, error=failure
        )
        return False
