"""Single-process coordinator host (t0243 replaces the DB worker loop).

Starts the AccountCoordinatorPool (per-account serial threads), the IMAP
IDLE watcher, and the periodic scheduler (inbox poll, folder patrol,
half-open unreachable probe). No heartbeat rows, no liveness stamps, no
LISTEN/NOTIFY wake listeners: submission wakes coordinator threads directly.
"""

from __future__ import annotations

import logging
import math
import os
import signal
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, NamedTuple

from mail_core.accounts.health import (
    CFG_UNREACHABLE_PROBE_CLAIMED_AT as _CFG_UNREACHABLE_PROBE_CLAIMED_AT,
)
from mail_core.accounts.health import (
    CFG_UNREACHABLE_PROBE_CLAIM_TOKEN as _CFG_UNREACHABLE_PROBE_CLAIM_TOKEN,
)
from mail_core.config import get_config
from mail_core.logging_config import configure_logging

configure_logging(service_name="mail-core-worker")
log = logging.getLogger("mail_core.worker")
_stop = False
_stop_event = threading.Event()
_wake_event = threading.Event()
UNREACHABLE_PROBE_LEASE_S = 120.0


def __getattr__(name: str) -> Any:
    cfg = get_config()
    if name == "RECLAIM_INTERVAL_S":
        return cfg.worker_reclaim_interval_s
    if name == "SCHEDULE_INTERVAL_S":
        return cfg.schedule_interval_s
    if name == "DEFAULT_INBOX_POLL_INTERVAL_S":
        return cfg.inbox_poll_interval_s
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _positive_float_setting(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        value = None
    if value is None or not math.isfinite(value) or value <= 0:
        log.warning(
            "invalid numeric environment setting %s=%r; using default %s",
            name,
            raw,
            default,
        )
        return default
    return value


class TickResult(NamedTuple):
    claimed: int
    handled: int


def _handle_stop(signum: int, _frame: object) -> None:
    global _stop
    log.info("received signal %s; stopping", signum)
    _stop = True
    _stop_event.set()
    _wake_event.set()


def wake() -> None:
    _wake_event.set()


def request_stop() -> None:
    global _stop
    _stop = True
    _stop_event.set()
    _wake_event.set()


def _wait_for_next_poll(timeout_s: float) -> bool:
    _wake_event.wait(timeout_s)
    _wake_event.clear()
    return _stop or _stop_event.is_set()


def _reclaim_once() -> int:
    """In-process housekeeping: reclaim stale claims, prune quota, resume quota-paused."""
    total = 0
    try:
        from mail_core.blobs.archive import maybe_resume_quota_paused_archives
        from mail_core.blobs.quota import prune_expired_quota_reservations
        from mail_core.db.session import get_session_factory
        from mail_core.mail.application.sync_plans import get_sync_plan_tracker
        from mail_core.sync.jobs import reclaim_stale_claims

        Session = get_session_factory()
        reclaim_sec = _positive_float_setting("MAIL_CORE_RECLAIM_STALE_SECONDS", 300.0)
        with Session() as session:
            try:
                total += reclaim_stale_claims(
                    session, older_than=timedelta(seconds=reclaim_sec), limit=100
                )
                total += prune_expired_quota_reservations(session)
                get_sync_plan_tracker().evaluate_open(session)
                session.commit()
            except Exception:
                session.rollback()
                raise
        try:
            maybe_resume_quota_paused_archives(limit=100)
        except Exception:
            log.exception("quota resume sweep failed")
    except Exception as exc:
        log.error("worker degraded: reclaim sweep failed (%s)", exc)
        return 0
    return total


def schedule_periodic_inbox_sync(
    session: Any,
    *,
    poll_interval_s: float | None = None,
    now: Any = None,
    idle_held_account_ids: Any = None,
) -> int:
    from sqlalchemy import select

    from mail_core.mail.domain.enums import ExecutionOrigin, JobType
    from mail_core.mail.storage.models import (
        Account,
        Folder,
        SyncCheckpoint,
        syncable_folder_clauses,
    )
    from mail_core.sync.coordinator import get_coordinator_pool
    from mail_core.sync.jobs import enqueue_job

    interval = (
        poll_interval_s
        if poll_interval_s is not None
        else get_config().inbox_poll_interval_s
    )
    current_time = now or datetime.now(timezone.utc)
    stmt = (
        select(Folder.id, Folder.account_id)
        .join(Account, Account.id == Folder.account_id)
        .where(
            Account.sync_enabled.is_(True),
            Folder.role == "inbox",
            *syncable_folder_clauses(),
        )
        .order_by(Account.id, Folder.id)
    )
    inbox_rows = list(session.execute(stmt).all())
    if not inbox_rows:
        return 0
    held = set(idle_held_account_ids or ())
    pool = get_coordinator_pool()
    overdue: list[tuple[uuid.UUID, uuid.UUID]] = []
    for folder_id, account_id in inbox_rows:
        if account_id in held:
            continue
        if pool.get_active_by_dedupe(f"delta:{account_id}:{folder_id}") is not None:
            continue
        cp = session.get(
            SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id}
        )
        if cp is None or not cp.full_scan_complete:
            continue
        last_synced_at = cp.last_delta_settled_at
        if (
            last_synced_at is None
            or (current_time - last_synced_at).total_seconds() >= interval
        ):
            overdue.append((folder_id, account_id))
    if not overdue:
        return 0
    stagger_step = interval / max(len(overdue), 1)
    for idx, (folder_id, account_id) in enumerate(overdue):
        run_after = current_time + timedelta(seconds=idx * stagger_step)
        enqueue_job(
            session,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            execution_origin=ExecutionOrigin.BACKGROUND,
            account_id=account_id,
            payload={"folder_id": str(folder_id)},
            priority=75,
            run_after=run_after,
            dedupe_key=f"delta:{account_id}:{folder_id}",
        )
    return len(overdue)


@dataclass(frozen=True, slots=True)
class _UnreachableProbeCandidate:
    account_snapshot: Any
    inbox_remote_id: str | None


def _parse_utc_timestamp(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw))
    except (ValueError, TypeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _default_unreachable_probe_provider(account: Any) -> Any:
    from mail_core.providers.connection_slots import TrafficClass
    from mail_core.providers.factory import build_provider

    return build_provider(account, traffic_class=TrafficClass.BACKGROUND)


def _select_overdue_unreachable_candidates(
    session: Any, *, now: datetime
) -> list[_UnreachableProbeCandidate]:
    from sqlalchemy import select

    from mail_core.accounts.health import unreachable_probe_due
    from mail_core.mail.domain.enums import (
        ConnectivityState,
        CredentialState,
        FolderRole,
    )
    from mail_core.mail.storage.models import Account, Folder, syncable_folder_clauses

    accounts = list(
        session.scalars(
            select(Account)
            .where(
                Account.credential_state == CredentialState.VALID.value,
                Account.connectivity_state == ConnectivityState.UNREACHABLE.value,
            )
            .order_by(Account.id)
        ).all()
    )
    if not accounts:
        return []
    overdue_accounts: list[Account] = [
        acc
        for acc in accounts
        if unreachable_probe_due(dict(acc.config or {}), now=now)
    ]
    if not overdue_accounts:
        return []
    account_ids = [acc.id for acc in overdue_accounts]
    inbox_rows = session.execute(
        select(Folder.account_id, Folder.remote_id)
        .where(
            Folder.account_id.in_(account_ids),
            Folder.role == FolderRole.INBOX.value,
            *syncable_folder_clauses(),
        )
        .order_by(Folder.account_id, Folder.created_at.asc(), Folder.id.asc())
    ).all()
    inbox_by_account: dict[uuid.UUID, str] = {}
    for aid, remote_id in inbox_rows:
        inbox_by_account.setdefault(aid, remote_id)
    return [
        _UnreachableProbeCandidate(
            account_snapshot=Account(
                id=acc.id,
                email=acc.email,
                provider=acc.provider,
                credential_ref=acc.credential_ref,
                config=dict(acc.config or {}),
            ),
            inbox_remote_id=inbox_by_account.get(acc.id),
        )
        for acc in overdue_accounts
    ]


def _claim_unreachable_probe_lease(
    session: Any,
    *,
    account_id: uuid.UUID,
    now: datetime,
    lease_s: float = UNREACHABLE_PROBE_LEASE_S,
) -> str | None:
    from sqlalchemy import select, text

    from mail_core.accounts.health import unreachable_probe_due
    from mail_core.mail.domain.enums import ConnectivityState, CredentialState
    from mail_core.mail.storage.models import Account

    row = session.execute(
        select(Account.id, Account.config)
        .where(
            Account.id == account_id,
            Account.credential_state == CredentialState.VALID.value,
            Account.connectivity_state == ConnectivityState.UNREACHABLE.value,
        )
        .with_for_update(skip_locked=True)
    ).first()
    if row is None:
        return None
    cfg = dict(row[1] or {})
    if not unreachable_probe_due(cfg, now=now):
        return None
    claimed_at = _parse_utc_timestamp(cfg.get(_CFG_UNREACHABLE_PROBE_CLAIMED_AT))
    if claimed_at is not None and (now - claimed_at).total_seconds() < lease_s:
        return None
    token = uuid.uuid4().hex
    session.execute(
        text(
            """
            UPDATE accounts
            SET config = COALESCE(config, '{}'::jsonb)
                || jsonb_build_object(
                    CAST(:claim_key AS text), CAST(:claim_value AS text),
                    CAST(:token_key AS text), CAST(:token_value AS text)
                )
            WHERE id = :account_id
            """
        ),
        {
            "claim_key": _CFG_UNREACHABLE_PROBE_CLAIMED_AT,
            "claim_value": now.isoformat(),
            "token_key": _CFG_UNREACHABLE_PROBE_CLAIM_TOKEN,
            "token_value": token,
            "account_id": account_id,
        },
    )
    return token


def _probe_account_reachability(
    candidate: _UnreachableProbeCandidate, *, provider_factory: Any
) -> None:
    provider = provider_factory(candidate.account_snapshot)
    if candidate.inbox_remote_id:
        status = provider.probe_folder_status(candidate.inbox_remote_id)
        if status is not None:
            return
    list_folders = getattr(provider, "list_folders", None)
    if callable(list_folders):
        list_folders()
        return
    discover_folders = getattr(provider, "discover_folders", None)
    if callable(discover_folders):
        discover_folders()
        return
    raise RuntimeError(
        "provider supports neither probe_folder_status nor folder discovery"
    )


def _settle_unreachable_probe_result(
    session: Any,
    *,
    account_id: uuid.UUID,
    probe_exc: Exception | None,
    claim_token: str,
    now: datetime,
) -> None:
    from sqlalchemy import select

    from mail_core.accounts.health import (
        CFG_UNREACHABLE_PROBE_ATTEMPTS,
        CFG_UNREACHABLE_PROBE_LAST_ERROR,
        CFG_UNREACHABLE_PROBE_NEXT_AT,
        UNREACHABLE_RECHECK_INTERVAL,
        mark_credential_invalid,
        next_unreachable_probe_delay,
        record_connectivity_failure,
        record_connectivity_success,
    )
    from mail_core.mail.domain.enums import (
        ConnectivityState,
        CredentialState,
        ExecutionOrigin,
        FolderRole,
        JobType,
    )
    from mail_core.mail.domain.failures import FailureDomain, StructuredFailure
    from mail_core.mail.storage.models import (
        Account,
        Folder,
        SyncCheckpoint,
        syncable_folder_clauses,
    )
    from mail_core.providers.connection_slots import (
        get_capacity_retry_seconds,
        is_capacity_error,
    )
    from mail_core.sync.context import classify_failure
    from mail_core.sync.jobs import enqueue_job

    acc = session.scalar(
        select(Account).where(Account.id == account_id).with_for_update()
    )
    if acc is None:
        return
    cfg = dict(acc.config or {})
    if cfg.get(_CFG_UNREACHABLE_PROBE_CLAIM_TOKEN) != claim_token:
        return
    cfg.pop(_CFG_UNREACHABLE_PROBE_CLAIMED_AT, None)
    cfg.pop(_CFG_UNREACHABLE_PROBE_CLAIM_TOKEN, None)
    acc.config = cfg
    if (
        acc.credential_state != CredentialState.VALID.value
        or acc.connectivity_state != ConnectivityState.UNREACHABLE.value
    ):
        session.flush()
        return

    def _clear_probe_state() -> None:
        cfg.pop(CFG_UNREACHABLE_PROBE_ATTEMPTS, None)
        cfg.pop(CFG_UNREACHABLE_PROBE_NEXT_AT, None)
        cfg.pop(CFG_UNREACHABLE_PROBE_LAST_ERROR, None)

    if probe_exc is None:
        _clear_probe_state()
        acc.config = cfg
        record_connectivity_success(session, account_id, now=now)
        if not acc.sync_enabled:
            return
        has_inbox_baseline = session.scalar(
            select(SyncCheckpoint.folder_id)
            .join(Folder, Folder.id == SyncCheckpoint.folder_id)
            .where(
                SyncCheckpoint.account_id == account_id,
                Folder.account_id == account_id,
                Folder.role == FolderRole.INBOX.value,
                *syncable_folder_clauses(),
                SyncCheckpoint.full_scan_complete.is_(True),
            )
            .limit(1)
        )
        if has_inbox_baseline is None:
            from mail_core.sync.coordinator import get_coordinator_pool

            active = get_coordinator_pool().get_active_by_dedupe(f"sync:{account_id}")
            if active is None:
                enqueue_job(
                    session,
                    job_type=JobType.SYNC_ACCOUNT_FOLDERS.value,
                    execution_origin=ExecutionOrigin.BACKGROUND,
                    account_id=account_id,
                    payload={},
                    priority=50,
                    dedupe_key=f"sync:{account_id}",
                )
        return
    domain = classify_failure(probe_exc).domain
    if is_capacity_error(probe_exc) or domain is FailureDomain.CONTROL:
        raw_delay = getattr(probe_exc, "retry_after_seconds", None)
        try:
            delay = (
                float(raw_delay)
                if raw_delay is not None
                else float(get_capacity_retry_seconds())
            )
        except (TypeError, ValueError):
            delay = float(get_capacity_retry_seconds())
        if not math.isfinite(delay) or delay < 0:
            delay = float(get_capacity_retry_seconds())
        cfg[CFG_UNREACHABLE_PROBE_LAST_ERROR] = StructuredFailure.from_exception(
            probe_exc
        ).format()
        cfg[CFG_UNREACHABLE_PROBE_NEXT_AT] = (
            now + timedelta(seconds=delay)
        ).isoformat()
        acc.config = cfg
        session.flush()
        return
    if domain is FailureDomain.AUTH:
        _clear_probe_state()
        acc.config = cfg
        mark_credential_invalid(session, account_id)
        return
    if domain is FailureDomain.TRANSPORT:
        attempts = int(cfg.get(CFG_UNREACHABLE_PROBE_ATTEMPTS) or 0) + 1
        cfg[CFG_UNREACHABLE_PROBE_ATTEMPTS] = attempts
        cfg[CFG_UNREACHABLE_PROBE_LAST_ERROR] = StructuredFailure.from_exception(
            probe_exc
        ).format()
        cfg[CFG_UNREACHABLE_PROBE_NEXT_AT] = (
            now + next_unreachable_probe_delay(attempts)
        ).isoformat()
        acc.config = cfg
        record_connectivity_failure(session, account_id, error=probe_exc, now=now)
        if acc.connectivity_state != ConnectivityState.UNREACHABLE.value:
            acc.connectivity_state = ConnectivityState.UNREACHABLE.value
        session.flush()
        return
    cfg[CFG_UNREACHABLE_PROBE_LAST_ERROR] = StructuredFailure.from_exception(
        probe_exc
    ).format()
    cfg[CFG_UNREACHABLE_PROBE_NEXT_AT] = (
        now + UNREACHABLE_RECHECK_INTERVAL
    ).isoformat()
    acc.config = cfg
    session.flush()


def recheck_unreachable_with_probe(
    session_factory: Any,
    *,
    provider_factory: Any = None,
    now: datetime | None = None,
    lease_s: float = UNREACHABLE_PROBE_LEASE_S,
) -> int:
    current_time = now or datetime.now(timezone.utc)
    factory = provider_factory or _default_unreachable_probe_provider
    with session_factory() as session:
        candidates = _select_overdue_unreachable_candidates(session, now=current_time)
        session.commit()
    probed = 0
    for candidate in candidates:
        account_id = candidate.account_snapshot.id
        try:
            with session_factory() as session:
                try:
                    claim_token = _claim_unreachable_probe_lease(
                        session,
                        account_id=account_id,
                        now=current_time,
                        lease_s=lease_s,
                    )
                    if claim_token is not None:
                        session.commit()
                    else:
                        session.rollback()
                        continue
                except Exception:
                    session.rollback()
                    raise
            probe_exc: Exception | None = None
            try:
                _probe_account_reachability(candidate, provider_factory=factory)
            except Exception as exc:
                probe_exc = exc
            with session_factory() as session:
                try:
                    _settle_unreachable_probe_result(
                        session,
                        account_id=account_id,
                        probe_exc=probe_exc,
                        claim_token=claim_token,
                        now=current_time,
                    )
                    session.commit()
                except Exception:
                    session.rollback()
                    raise
            probed += 1
        except Exception:
            log.exception(
                "unreachable half-open re-check failed for account %s", account_id
            )
    return probed


VERIFICATION_INDEX_IDLE_S = 1.0
VERIFICATION_INDEX_ACTIVE_PAUSE_S = 0.05
VERIFICATION_INDEX_MAX_BACKOFF_S = 60.0


def _verification_index_loop(stop_event: threading.Event) -> None:
    from mail_core.db.session import get_session_factory
    from mail_core.mail.application.verification_codes import run_index_batch

    failures = 0
    while not stop_event.is_set() and not _stop_event.is_set():
        try:
            processed = run_index_batch(get_session_factory())
            failures = 0
            delay = VERIFICATION_INDEX_ACTIVE_PAUSE_S if processed else VERIFICATION_INDEX_IDLE_S
        except Exception as exc:
            failures += 1
            delay = min(VERIFICATION_INDEX_MAX_BACKOFF_S, 2.0 ** min(failures - 1, 6))
            if failures == 1 or failures % 10 == 0:
                from mail_core.security.redact import safe_error

                log.error(
                    "verification index sweep failed (attempt %s): %s",
                    failures,
                    safe_error(exc),
                )
        stop_event.wait(timeout=delay)


def _schedule_periodic_sync_once() -> int:
    try:
        from mail_core.db.session import get_session_factory
    except Exception as exc:
        log.error(
            "worker degraded: scheduler imports failed (%s); skipping schedule", exc
        )
        return 0
    Session = get_session_factory()
    enqueued = 0
    try:
        from mail_core.sync.idle_watcher import held_idle_account_ids

        with Session() as session:
            try:
                enqueued = schedule_periodic_inbox_sync(
                    session, idle_held_account_ids=held_idle_account_ids()
                )
                session.commit()
                if enqueued:
                    log.info("scheduled %s periodic inbox delta sync job(s)", enqueued)
            except Exception:
                session.rollback()
                raise
    except Exception:
        log.exception("periodic inbox scheduler sweep failed")
        enqueued = 0
    try:
        from mail_core.sync.patrol import schedule_folder_status_patrol

        with Session() as session:
            try:
                patrol_result = schedule_folder_status_patrol(session)
                session.commit()
                if patrol_result.changed:
                    log.info(
                        "patrol probed %s folder(s), %s changed, %s failed",
                        patrol_result.probed,
                        patrol_result.changed,
                        patrol_result.failed,
                    )
            except Exception:
                session.rollback()
                raise
    except Exception:
        log.exception("folder status patrol sweep failed")
    try:
        checked = recheck_unreachable_with_probe(Session)
        if checked:
            log.info("re-checked %s stale unreachable account breaker(s)", checked)
    except Exception:
        log.exception("connectivity breaker re-check sweep failed")
    try:
        from mail_core.sync.planner import run_planner_pass

        with Session() as session:
            try:
                run_planner_pass(session, limit=get_config().total_slots)
                session.commit()
            except Exception:
                session.rollback()
                raise
    except Exception:
        log.exception("sync planner pass failed")
    return enqueued


def _execute_single_job(
    Session: Any, job_id: uuid.UUID, worker_id: str, traffic_class: Any = None
) -> bool:
    from mail_core.sync.coordinator import get_coordinator_pool
    from mail_core.worker.handlers import handle_job

    pool = get_coordinator_pool()
    task = pool.get(job_id)
    if task is None:
        return False
    with Session() as session:
        try:
            ok = handle_job(session, task, worker_id=worker_id)
            if session.in_transaction():
                session.commit()
            return ok
        except Exception:
            log.exception("job %s failed", job_id)
            try:
                session.rollback()
            except Exception:
                pass
            return False


def _tick(
    worker_id: str, *, block: bool = True, limit: int | None = None
) -> TickResult:
    from mail_core.sync.coordinator import get_coordinator_pool

    pool = get_coordinator_pool()
    claimed, handled = pool.run_due_sync(worker_id=worker_id, limit=limit)
    return TickResult(claimed=claimed, handled=handled)


def next_poll_delay(
    handled: int, previous: float, *, base: float, max_idle: float, claimed: int = 0
) -> float:
    if claimed > 0 or handled > 0:
        return base
    return min(max_idle, max(base, previous * 2 if previous else base))


def run(
    poll_interval_s: float | None = None, schedule_interval_s: float | None = None
) -> None:
    global _stop
    _stop = False
    _stop_event.clear()
    _wake_event.clear()
    from mail_core.blobs.crypto import load_keyring_from_env
    from mail_core.sync.coordinator import get_coordinator_pool

    load_keyring_from_env()
    cfg = get_config()
    interval = poll_interval_s if poll_interval_s is not None else cfg.worker_poll_s
    worker_id = cfg.worker_id or f"coordinator-{uuid.uuid4().hex[:8]}"
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGINT, _handle_stop)
        signal.signal(signal.SIGTERM, _handle_stop)
    max_idle = cfg.worker_max_idle_s
    schedule_interval = (
        schedule_interval_s
        if schedule_interval_s is not None
        else cfg.schedule_interval_s
    )
    log.info(
        "coordinator host %s starting (poll=%ss, max_idle=%ss)",
        worker_id,
        interval,
        max_idle,
    )
    pool = get_coordinator_pool()
    pool.start()
    index_stop = threading.Event()
    index_thread = threading.Thread(
        target=_verification_index_loop,
        args=(index_stop,),
        name="verification-index",
        daemon=True,
    )
    index_thread.start()
    idle_manager = None
    try:
        from mail_core.sync.idle_watcher import get_idle_manager
        from mail_core.db.session import get_session_factory

        idle_manager = get_idle_manager(get_session_factory())
        idle_manager.start()
        log.info("idle watcher started (quota from central config)")
    except Exception:
        log.exception("idle watcher failed to start; polling remains authoritative")
    sleep_s = interval
    last_schedule_at: float | None = None
    last_reclaim_at: float | None = None
    reclaim_interval = cfg.worker_reclaim_interval_s
    schedule_thread: threading.Thread | None = None
    try:
        while not _stop and not _stop_event.is_set():
            now = time.monotonic()
            if last_reclaim_at is None or now - last_reclaim_at >= reclaim_interval:
                last_reclaim_at = now
                try:
                    _reclaim_once()
                except Exception as exc:
                    from mail_core.security.redact import safe_error

                    log.error("reclaim sweep failed: %s", safe_error(exc))
            if last_schedule_at is None or now - last_schedule_at >= schedule_interval:
                if schedule_thread is not None and schedule_thread.is_alive():
                    log.debug(
                        "previous periodic schedule sweep still in-flight; skipping new spawn"
                    )
                else:
                    last_schedule_at = now
                    try:
                        schedule_thread = threading.Thread(
                            target=_schedule_periodic_sync_once,
                            name="worker-periodic-schedule",
                            daemon=True,
                        )
                        schedule_thread.start()
                    except Exception as exc:
                        from mail_core.security.redact import safe_error

                        log.error("periodic schedule sweep failed: %s", safe_error(exc))
            sleep_s = next_poll_delay(0, sleep_s, base=interval, max_idle=max_idle)
            if sleep_s:
                _wait_for_next_poll(sleep_s)
    finally:
        index_stop.set()
        if index_thread.is_alive():
            index_thread.join(timeout=2.0)
        if idle_manager is not None:
            try:
                idle_manager.stop()
            except Exception:
                log.exception("idle watcher stop failed")
        pool.stop(timeout=5.0)
        if schedule_thread is not None and schedule_thread.is_alive():
            schedule_thread.join(timeout=2.0)
    log.info("coordinator host stopped")


if __name__ == "__main__":
    run()
