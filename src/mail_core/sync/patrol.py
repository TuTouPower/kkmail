"""All-folder STATUS patrol with persistent per-account session reuse."""

from __future__ import annotations
import logging
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from sqlalchemy import Integer, cast, exists, func, literal, null, select, update
from sqlalchemy.dialects.postgresql import JSONB, UUID, insert as pg_insert
from sqlalchemy.orm import Session
from mail_core.accounts.health import mark_credential_invalid
from mail_core.config import get_config
from mail_core.mail.domain.enums import ExecutionOrigin, JobType
from mail_core.mail.domain.failures import FailureDomain
from mail_core.mail.storage.models import (
    Account,
    Folder,
    SyncCheckpoint,
    syncable_folder_clauses,
)
from mail_core.providers.base import FolderStatus
from mail_core.providers.factory import build_provider
from mail_core.security.redact import safe_error
from mail_core.sync.context import classify_failure
from mail_core.sync.jobs import enqueue_job

log = logging.getLogger("mail_core.sync.patrol")
_DIMENSIONS = ("messages", "uidnext", "unseen", "highestmodseq")
PATROL_COOLDOWN_S = 300.0
_cooldown_lock = threading.Lock()
_account_cooldown_until: dict[uuid.UUID, datetime] = {}
_probe_inflight_lock = threading.Lock()
_probe_inflight: set[uuid.UUID] = set()


def reset_patrol_cooldowns() -> None:
    with _cooldown_lock:
        _account_cooldown_until.clear()


def _is_account_in_cooldown(account_id: uuid.UUID, now: datetime) -> bool:
    with _cooldown_lock:
        until = _account_cooldown_until.get(account_id)
        if until is None:
            return False
        if now >= until:
            _account_cooldown_until.pop(account_id, None)
            return False
        return True


def _set_account_cooldown(account_id: uuid.UUID, now: datetime) -> None:
    with _cooldown_lock:
        _account_cooldown_until[account_id] = now + timedelta(seconds=PATROL_COOLDOWN_S)


def _clear_account_cooldown(account_id: uuid.UUID) -> None:
    with _cooldown_lock:
        _account_cooldown_until.pop(account_id, None)


@dataclass
class PatrolConfig:
    enabled: bool = True
    interval_s: float = 1200.0
    max_probes: int = 200
    max_unprobed_s: float = 2400.0

    @classmethod
    def from_app_config(cls, cfg: Any) -> "PatrolConfig":
        return cls(
            enabled=bool(cfg.folder_patrol_enabled),
            interval_s=float(cfg.folder_patrol_interval_s),
            max_probes=int(cfg.folder_patrol_max_probes),
            max_unprobed_s=float(cfg.folder_patrol_max_unprobed_s),
        )


@dataclass
class PatrolResult:
    probed: int = 0
    changed: int = 0
    failed: int = 0
    skipped_not_due: int = 0


@dataclass(frozen=True, slots=True)
class _ProbeTarget:
    folder_id: uuid.UUID
    folder_remote_id: str
    account_id: uuid.UUID
    account_snapshot: Account
    had_fps: bool
    baseline: FolderStatus | None
    baseline_ready: bool


def _snapshot_account(account: Account) -> Account:
    return Account(
        id=account.id,
        email=account.email,
        provider=account.provider,
        display_name=account.display_name,
        credential_ref=account.credential_ref,
        group_id=account.group_id,
        sync_enabled=account.sync_enabled,
        credential_state=account.credential_state,
        connectivity_state=account.connectivity_state,
        sync_activity=account.sync_activity,
        config=dict(account.config or {}),
    )


def changed_dimensions(baseline: FolderStatus, probe: FolderStatus) -> tuple[str, ...]:
    return tuple(
        (
            dim
            for dim in _DIMENSIONS
            if getattr(baseline, dim) is not None
            and getattr(probe, dim) is not None
            and (getattr(baseline, dim) != getattr(probe, dim))
        )
    )


def _patrol_payload(folder: Folder) -> dict[str, Any]:
    raw = (
        folder.last_patrol_status
        if isinstance(getattr(folder, "last_patrol_status", None), dict)
        else {}
    )
    return dict(raw or {})


def _record_attempt(
    session: Session,
    folder_id: uuid.UUID,
    *,
    had_fps: bool,
    current_time: datetime,
    failed: bool,
    last_status: dict[str, Any] | None = None,
) -> None:
    folder = session.get(Folder, folder_id)
    if folder is None:
        return
    prev = _patrol_payload(folder)
    failures = int(prev.get("last_probe_failures") or 0)
    payload: dict[str, Any] = {
        "status": prev.get("status")
        if failed
        else (last_status if last_status is not None else prev.get("status")),
        "last_probe_at": current_time.isoformat(),
        "last_probe_failures": failures + 1 if failed else 0,
    }
    folder.last_patrol_status = payload
    session.flush()


def _default_provider_factory(account: Account) -> Any:
    from mail_core.providers.connection_slots import TrafficClass

    return build_provider(account, traffic_class=TrafficClass.BACKGROUND)


def schedule_folder_status_patrol(
    session: Session,
    *,
    config: PatrolConfig | None = None,
    provider_factory: Callable[[Account], Any] | None = None,
    now: datetime | None = None,
) -> PatrolResult:
    if config is None:
        config = PatrolConfig.from_app_config(get_config())
    result = PatrolResult()
    if not config.enabled:
        return result
    factory = provider_factory or _default_provider_factory
    current_time = now or datetime.now(timezone.utc)
    now_epoch = current_time.timestamp()
    caller_had_tx = bool(session.in_transaction())

    def _end_tx_if_owned() -> None:
        if not caller_had_tx and session.in_transaction():
            session.commit()

    def _run_short_tx(fn: Callable[[], Any]) -> Any:
        try:
            val = fn()
            _end_tx_if_owned()
            return val
        except Exception:
            if not caller_had_tx and session.in_transaction():
                session.rollback()
            raise

    rows = list(
        session.execute(
            select(Folder, Account, SyncCheckpoint)
            .join(Account, Account.id == Folder.account_id)
            .outerjoin(
                SyncCheckpoint,
                (SyncCheckpoint.account_id == Folder.account_id)
                & (SyncCheckpoint.folder_id == Folder.id),
            )
            .where(
                Account.sync_enabled.is_(True),
                *syncable_folder_clauses(),
                Folder.role != "inbox",
            )
            .order_by(Account.id, Folder.id)
        ).all()
    )
    due: list[
        tuple[float, Folder, Account, SyncCheckpoint | None, dict[str, Any] | None]
    ] = []
    for folder, account, cp in rows:
        fps_payload = (
            folder.last_patrol_status
            if isinstance(folder.last_patrol_status, dict)
            else None
        )
        if _is_account_in_cooldown(account.id, current_time):
            result.skipped_not_due += 1
            continue
        _lpa = fps_payload.get("last_probe_at") if fps_payload else None
        last_epoch = datetime.fromisoformat(str(_lpa)).timestamp() if _lpa else None
        if last_epoch is not None and now_epoch - last_epoch < config.interval_s:
            result.skipped_not_due += 1
            continue
        due.append(
            (
                last_epoch if last_epoch is not None else 0.0,
                folder,
                account,
                cp,
                fps_payload,
            )
        )
    due.sort(
        key=lambda item: (
            0 if item[0] == 0.0 or now_epoch - item[0] > config.max_unprobed_s else 1,
            item[0],
            str(item[1].id),
        )
    )
    selected = due[: config.max_probes]
    # Single-process single-flight: a folder already being probed by a
    # concurrent patrol pass in this process is skipped (t0243 replaces the
    # former DB-row holder semantics).
    with _probe_inflight_lock:
        selected = [item for item in selected if item[1].id not in _probe_inflight]
        _probe_inflight.update(item[1].id for item in selected)
    account_snapshots: dict[uuid.UUID, Account] = {}
    targets: list[_ProbeTarget] = []
    for _epoch, folder, account, cp, fps_payload in selected:
        snapshot = account_snapshots.setdefault(account.id, _snapshot_account(account))
        baseline = (
            FolderStatus.from_dict(fps_payload.get("status"))
            if fps_payload and fps_payload.get("status") is not None
            else None
        )
        targets.append(
            _ProbeTarget(
                folder_id=folder.id,
                folder_remote_id=folder.remote_id,
                account_id=account.id,
                account_snapshot=snapshot,
                had_fps=fps_payload is not None,
                baseline=baseline,
                baseline_ready=bool(cp.full_scan_complete) if cp is not None else False,
            )
        )
    _end_tx_if_owned()
    providers: dict[uuid.UUID, Any] = {}
    short_circuited: set[uuid.UUID] = set()

    def _settle_account_fault(account_id: uuid.UUID, domain: FailureDomain) -> None:
        _set_account_cooldown(account_id, current_time)
        if domain == FailureDomain.AUTH:

            def _mark_auth() -> None:
                if (
                    session.scalar(
                        select(Account.id)
                        .where(Account.id == account_id)
                        .with_for_update(key_share=True)
                    )
                    is not None
                ):
                    mark_credential_invalid(session, account_id)

            _run_short_tx(_mark_auth)

    try:
        for target in targets:
            if target.account_id in short_circuited:
                continue
            provider = providers.get(target.account_id)
            if provider is None:
                try:
                    provider = factory(target.account_snapshot)
                    if hasattr(provider, "open_session"):
                        try:
                            provider.open_session()
                        except Exception:
                            if hasattr(provider, "close_session"):
                                try:
                                    provider.close_session()
                                except Exception:
                                    pass
                            raise
                except Exception as exc:
                    log.warning(
                        "patrol provider build/open failed for account %s: %s",
                        target.account_id,
                        safe_error(exc),
                    )
                    _settle_account_fault(
                        target.account_id, classify_failure(exc).domain
                    )
                    short_circuited.add(target.account_id)
                    result.failed += 1
                    continue
                providers[target.account_id] = provider
            try:
                status = provider.probe_folder_status(target.folder_remote_id)
            except Exception as exc:
                log.warning(
                    "patrol probe failed for folder %s: %s",
                    target.folder_id,
                    safe_error(exc),
                )
                domain = classify_failure(exc).domain
                if domain in (FailureDomain.TRANSPORT, FailureDomain.AUTH):
                    _settle_account_fault(target.account_id, domain)
                    short_circuited.add(target.account_id)
                _run_short_tx(
                    lambda t=target: _record_attempt(
                        session,
                        t.folder_id,
                        had_fps=t.had_fps,
                        current_time=current_time,
                        failed=True,
                    )
                )
                result.failed += 1
                continue
            if status is None:
                _run_short_tx(
                    lambda t=target: _record_attempt(
                        session,
                        t.folder_id,
                        had_fps=t.had_fps,
                        current_time=current_time,
                        failed=True,
                    )
                )
                result.failed += 1
                continue
            result.probed += 1
            _clear_account_cooldown(target.account_id)
            is_changed = (
                target.baseline is not None
                and target.baseline_ready
                and bool(changed_dimensions(target.baseline, status))
            )

            def _persist_ok(
                t: _ProbeTarget = target,
                st: FolderStatus = status,
                chg: bool = is_changed,
            ) -> None:
                _record_attempt(
                    session,
                    t.folder_id,
                    had_fps=t.had_fps,
                    current_time=current_time,
                    failed=False,
                    last_status=st.to_dict(),
                )
                if chg:
                    enqueue_job(
                        session,
                        job_type=JobType.SYNC_FOLDER_DELTA.value,
                        execution_origin=ExecutionOrigin.BACKGROUND,
                        account_id=t.account_id,
                        payload={"folder_id": str(t.folder_id)},
                        priority=75,
                        dedupe_key=f"delta:{t.account_id}:{t.folder_id}",
                    )
                    result.changed += 1

            _run_short_tx(_persist_ok)
    finally:
        for p in providers.values():
            if hasattr(p, "close_session"):
                try:
                    p.close_session()
                except Exception:
                    pass
        with _probe_inflight_lock:
            for target in targets:
                _probe_inflight.discard(target.folder_id)
    return result
