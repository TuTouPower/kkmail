"""Push pending remote_operations via provider.apply_remote_operation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import uuid
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from mail_core.mail.application.remote_ops import (
    mark_outcome_unknown,
    mark_remote_operation,
    reclaim_stale_in_progress,
)
from mail_core.mail.domain.enums import (
    ExecutionOrigin,
    JobStatus,
    JobType,
    RemoteOperationStatus,
    normalize_execution_origin,
)
from mail_core.mail.domain.failures import StructuredFailure
from mail_core.mail.storage.models import Account, RemoteOperation
from mail_core.providers.connection_slots import (
    CAPACITY_ERRORS,
    TrafficClass,
    get_capacity_retry_seconds,
    is_capacity_error,
)
from mail_core.providers.factory import build_provider
from mail_core.providers.remote_writeback import normalize_op_type
from mail_core.security.credentials import CredentialStore, get_credential_store
from mail_core.sync.jobs import enqueue_job
from mail_core.sync.leases import (
    FencingMismatch,
    LeaseBusy,
    acquire_lease,
    assert_fencing,
    heartbeat_lease,
    release_lease,
)
from mail_core.sync.remote_push_errors import (
    DEFAULT_MAX_REMOTE_OP_ATTEMPTS,
    get_retry_after_seconds,
    is_rate_limited_error,
    is_transient_error,
    resolve_push_op_failure as _resolve_push_op_failure,
)
from mail_core.sync.remote_op_reconcile import (
    UNKNOWN_RECONCILE_AFTER,
    reconcile_unknown_remote_operations,
)
from mail_core.sync.remote_push_move import (
    RemoteIdentityConflict,
    persist_move_remote_state as _persist_move_remote_state,
)

__all__ = [
    "DEFAULT_MAX_REMOTE_OP_ATTEMPTS",
    "RemoteIdentityConflict",
    "_persist_move_remote_state",
    "_resolve_push_op_failure",
    "get_retry_after_seconds",
    "get_unconverged_field_intents",
    "is_rate_limited_error",
    "is_transient_error",
    "push_remote_operations",
]

log = logging.getLogger("mail_core.sync.remote_push")

_FIELD_INTENT_NAMES = {"read": "is_read", "flag": "is_flagged"}


@dataclass(frozen=True)
class _PushContext:
    session_factory: Any
    account_id: uuid.UUID
    provider_type: str
    worker_id: str
    fencing: int
    origin: ExecutionOrigin
    lease_ttl: timedelta


def _get_session_factory():
    return __import__("mail_core.db.session", fromlist=["get_session_factory"]).get_session_factory()


def _release_lease_quietly(session: Session, *, account_id: uuid.UUID, worker_id: str, fencing: int) -> None:
    try:
        release_lease(session, account_id=account_id, owner_id=worker_id, fencing_token=fencing)
    except FencingMismatch:
        pass


def _enqueue_followup_push(
    session: Session,
    *,
    account_id: uuid.UUID,
    origin: ExecutionOrigin,
    run_after: datetime | None = None,
):
    kwargs: dict[str, Any] = {
        "job_type": JobType.REMOTE_OPERATION_PUSH.value,
        "execution_origin": origin,
        "account_id": account_id,
        "payload": {},
        "priority": 40,
        "dedupe_key": f"remote-op-push:{account_id}",
    }
    if run_after is not None:
        kwargs["run_after"] = run_after
    return enqueue_job(session, **kwargs)


def _acquire_and_fetch_pending_ops(
    session_factory: Any,
    *,
    account_id: uuid.UUID,
    worker_id: str,
    limit: int,
    lease_ttl: timedelta,
) -> tuple[Account, int, list[tuple[uuid.UUID, str, dict]]] | dict[str, Any]:
    with session_factory() as session:
        account = session.get(Account, account_id)
        if account is None:
            raise ValueError("account not found")
        try:
            lease = acquire_lease(session, account_id=account_id, owner_id=worker_id, ttl=lease_ttl)
        except LeaseBusy:
            return {"status": "lease_busy"}
        reconciled = reconcile_unknown_remote_operations(session, account_id=account_id)
        if reconciled:
            log.info("reconciled %s unknown remote operation outcome(s)", reconciled)
        reclaimed = reclaim_stale_in_progress(session, older_than=timedelta(minutes=15), limit=limit)
        if reclaimed:
            log.info("reclaimed %s stale in_progress remote op(s)", reclaimed)
        now = datetime.now(timezone.utc)
        ops = list(
            session.scalars(
                select(RemoteOperation)
                .where(RemoteOperation.account_id == account_id)
                .where(RemoteOperation.status == RemoteOperationStatus.PENDING.value)
                .where(
                    or_(
                        RemoteOperation.next_attempt_at.is_(None),
                        RemoteOperation.next_attempt_at <= now,
                    )
                )
                .order_by(RemoteOperation.created_at.asc())
                .limit(limit)
            ).all()
        )
        work = [(op.id, op.op_type, dict(op.desired_state or {})) for op in ops]
        account_snapshot = Account(
            id=account.id,
            email=account.email,
            provider=account.provider,
            credential_ref=account.credential_ref,
            config=dict(account.config or {}),
        )
        session.commit()
        return account_snapshot, lease.fencing_token, work


def _finish_empty_push_work(ctx: _PushContext) -> dict[str, Any]:
    with ctx.session_factory() as session:
        _enqueue_push_followup(session, account_id=ctx.account_id, origin=ctx.origin)
        try:
            release_lease(session, account_id=ctx.account_id, owner_id=ctx.worker_id, fencing_token=ctx.fencing)
            session.commit()
        except FencingMismatch:
            pass
    return {"status": "ok", "pushed": 0, "failed": 0}


def _claim_ops_in_progress(
    ctx: _PushContext,
    work: list[tuple[uuid.UUID, str, dict]],
) -> tuple[dict[uuid.UUID, dict], dict[uuid.UUID, Any], dict[uuid.UUID, int]] | None:
    claimed_desired: dict[uuid.UUID, dict] = {}
    claimed_updated_at: dict[uuid.UUID, Any] = {}
    claimed_attempts: dict[uuid.UUID, int] = {}
    with ctx.session_factory() as session:
        try:
            assert_fencing(session, account_id=ctx.account_id, fencing_token=ctx.fencing)
        except FencingMismatch:
            return None

        for op_id, _op_type, _desired in work:
            op = session.get(RemoteOperation, op_id, with_for_update=True)
            if op is not None and op.status == RemoteOperationStatus.PENDING.value:
                mark_remote_operation(session, op, status=RemoteOperationStatus.IN_PROGRESS)
                claimed_desired[op_id] = dict(op.desired_state or {})
                claimed_updated_at[op_id] = op.updated_at
                claimed_attempts[op_id] = int(op.attempts or 0)

        try:
            heartbeat_lease(
                session,
                account_id=ctx.account_id,
                owner_id=ctx.worker_id,
                fencing_token=ctx.fencing,
                ttl=ctx.lease_ttl,
            )
        except FencingMismatch:
            session.rollback()
            return None
        session.commit()
    return claimed_desired, claimed_updated_at, claimed_attempts


def _resolve_batch_trash_folder(
    ctx: _PushContext,
    work: list[tuple[uuid.UUID, str, dict]],
) -> str | None:
    if ctx.provider_type != "imap":
        return None
    if not any(op_type == "trash" for _, op_type, _ in work):
        return None
    try:
        from mail_core.mail.application.mutations import _resolve_imap_trash_folder

        with ctx.session_factory() as session:
            return _resolve_imap_trash_folder(session, ctx.account_id)
    except Exception:
        return None


def _build_provider_items(
    work: list[tuple[uuid.UUID, str, dict]],
    claimed_desired: dict[uuid.UUID, dict],
    real_trash: str | None,
) -> tuple[list[Any], list[Any], dict[Any, Any]]:
    from mail_core.providers.base import RemoteOperationItem, RemoteOperationResult

    items: list[RemoteOperationItem] = []
    valid_items: list[RemoteOperationItem] = []
    pre_failed_results: dict[Any, RemoteOperationResult] = {}

    for op_id, op_type, _desired in work:
        if op_id not in claimed_desired:
            continue
        effective_desired = dict(claimed_desired[op_id])
        if op_type == "trash" and real_trash and effective_desired.get("trash_folder_remote_id") in (None, "", "Trash"):
            effective_desired["trash_folder_remote_id"] = real_trash
        item = RemoteOperationItem(op_id=op_id, op_type=op_type, desired_state=effective_desired)
        items.append(item)
        rid = effective_desired.get("remote_id")
        if not isinstance(rid, str) or not rid.strip():
            pre_failed_results[op_id] = RemoteOperationResult(success=False, error="remote_id_missing")
        else:
            valid_items.append(item)

    return items, valid_items, pre_failed_results


@dataclass
class _ChunkOutcome:
    """Per-item result classification for one bounded push run.

    ``results`` holds definitive provider outcomes, ``unknown_ids`` items whose
    chunk raised after dispatch (the side effect may have landed), and
    ``unexecuted_ids`` items from later chunks that were never handed to the
    provider.
    """

    results: dict[Any, Any]
    unknown_ids: set[Any]
    retry_ids: set[Any]
    unexecuted_ids: set[Any]
    batch_exc: Exception | None = None
    fencing_lost: bool = False
    capacity: bool = False


def _is_idempotent_retry(item: Any) -> bool:
    """Whether replaying this op after an unknown outcome is harmless."""
    return normalize_op_type(item.op_type) in ("mark_read", "set_flag")


def _heartbeat_between_chunks(ctx: _PushContext) -> bool:
    with ctx.session_factory() as hb_session:
        try:
            heartbeat_lease(
                hb_session,
                account_id=ctx.account_id,
                owner_id=ctx.worker_id,
                fencing_token=ctx.fencing,
                ttl=ctx.lease_ttl,
            )
            hb_session.commit()
        except FencingMismatch:
            log.warning("fencing mismatch during batched remote push heartbeat for %s", ctx.account_id)
            return False
        except Exception as hb_exc:
            log.warning("lease heartbeat between chunks failed: %s", hb_exc)
    return True


def _apply_provider_chunk(provider: Any, chunk: list[Any], results_map: dict[Any, Any]) -> None:
    if hasattr(provider, "apply_remote_operations"):
        # Consume incrementally: a provider may yield some definitive results
        # before raising on a later item. Those results must survive (t108).
        for op_id, result in provider.apply_remote_operations(chunk):
            results_map[op_id] = result
    else:
        for item in chunk:
            results_map[item.op_id] = provider.apply_remote_operation(item.op_type, item.desired_state)


def _chunk_failure_outcome(
    results_map: dict[Any, Any],
    *,
    chunk: list[Any],
    remaining: list[Any],
    exc: Exception,
) -> _ChunkOutcome:
    failure = StructuredFailure.from_exception(exc)
    log.error("remote push batch failed: %s", failure)
    if is_capacity_error(exc):
        # Capacity is a pre-dispatch control failure: nothing in this batch
        # was sent. Defer it together with the untouched tail.
        return _ChunkOutcome(
            results=results_map,
            unknown_ids=set(),
            retry_ids=set(),
            unexecuted_ids={
                item.op_id for item in chunk + remaining if item.op_id not in results_map
            },
            batch_exc=exc,
            capacity=True,
        )
    pending = [item for item in chunk if item.op_id not in results_map]
    # A move/trash may already have landed; keep it IN_PROGRESS for
    # reconciliation. Idempotent flag writes are safe to replay.
    return _ChunkOutcome(
        results=results_map,
        unknown_ids={item.op_id for item in pending if not _is_idempotent_retry(item)},
        retry_ids={item.op_id for item in pending if _is_idempotent_retry(item)},
        unexecuted_ids={item.op_id for item in remaining},
        batch_exc=exc,
    )


def _execute_provider_chunks(
    ctx: _PushContext,
    *,
    provider: Any,
    valid_items: list[Any],
    initial_results: dict[Any, Any],
) -> _ChunkOutcome:
    results_map: dict[Any, Any] = dict(initial_results)
    chunk_size = 100
    for i in range(0, len(valid_items), chunk_size):
        chunk = valid_items[i : i + chunk_size]
        remaining = valid_items[i + chunk_size :]
        try:
            _apply_provider_chunk(provider, chunk, results_map)
        except Exception as exc:  # noqa: BLE001
            return _chunk_failure_outcome(
                results_map, chunk=chunk, remaining=remaining, exc=exc
            )

        if remaining and not _heartbeat_between_chunks(ctx):
            # Fencing is gone: stop dispatching immediately. The expired
            # executor must not write back; every item stays IN_PROGRESS and
            # the unexecuted tail is known not to have been sent.
            return _ChunkOutcome(
                results=results_map,
                unknown_ids=set(),
                retry_ids=set(),
                unexecuted_ids={item.op_id for item in remaining},
                fencing_lost=True,
            )
    return _ChunkOutcome(results=results_map, unknown_ids=set(), retry_ids=set(), unexecuted_ids=set())


def _compute_retry_schedule(
    attempts: int,
    err: StructuredFailure | str | None,
    remote_state: dict,
    caught_batch_exc: Exception | None,
) -> tuple[RemoteOperationStatus, StructuredFailure | str, datetime | None]:
    if attempts >= DEFAULT_MAX_REMOTE_OP_ATTEMPTS:
        return RemoteOperationStatus.FAILED, err or "push failed", None

    now_retry = datetime.now(timezone.utc)
    err_text = err.format() if isinstance(err, StructuredFailure) else err
    retry_after_sec = remote_state.get("retry_after") if isinstance(remote_state, dict) else None
    if retry_after_sec is None and isinstance(err, StructuredFailure):
        retry_after_sec = err.retry_after_s

    if retry_after_sec is not None or is_rate_limited_error(caught_batch_exc, err_text):
        delay = float(retry_after_sec or get_retry_after_seconds(caught_batch_exc, fallback=60.0))
        return RemoteOperationStatus.PENDING, err or "rate limited", now_retry + timedelta(seconds=delay)
    if is_transient_error(caught_batch_exc, err_text):
        delay = min(3600, 2 ** max(0, attempts - 1))
        return RemoteOperationStatus.PENDING, err or "transient failure", now_retry + timedelta(seconds=delay)
    return RemoteOperationStatus.FAILED, err or "push failed", None


def _schedule_retry_or_fail(
    session: Session,
    *,
    op: RemoteOperation,
    err: StructuredFailure | str | None,
    remote_state: dict,
    caught_batch_exc: Exception | None,
) -> None:
    status, final_err, next_attempt_at = _compute_retry_schedule(
        int(op.attempts), err, remote_state, caught_batch_exc
    )
    mark_remote_operation(session, op, status=status, error=final_err, next_attempt_at=next_attempt_at)


def _resolve_settlement_outcome(
    session: Session,
    *,
    ctx: _PushContext,
    item: Any,
    results_map: dict[Any, Any],
) -> tuple[bool, StructuredFailure | str | None, dict]:
    from mail_core.providers.base import RemoteOperationResult

    result = results_map.get(item.op_id) or RemoteOperationResult(
        success=False, error="operation unhandled in provider batch"
    )

    ok = bool(result.success)
    err = _resolve_push_op_failure(None, result)
    remote_state = getattr(result, "remote_state", {}) or {}
    if ok:
        try:
            _persist_move_remote_state(
                session,
                account_id=ctx.account_id,
                provider_type=ctx.provider_type,
                op_type=item.op_type,
                desired_state=item.desired_state,
                remote_state=remote_state,
            )
        except RemoteIdentityConflict as exc:
            ok = False
            err = StructuredFailure.from_exception(exc)
    return ok, err, remote_state


def _claim_still_current(
    op: RemoteOperation,
    *,
    claimed_desired: dict[uuid.UUID, dict],
    claimed_updated_at: dict[uuid.UUID, Any],
    claimed_attempts: dict[uuid.UUID, int],
    op_id: uuid.UUID,
) -> bool:
    return (
        op.status == RemoteOperationStatus.IN_PROGRESS.value
        and dict(op.desired_state or {}) == claimed_desired[op_id]
        and op.updated_at == claimed_updated_at[op_id]
        and int(op.attempts or 0) == claimed_attempts[op_id]
    )


def _release_stale_claim(
    op: RemoteOperation,
    *,
    claimed_attempts: dict[uuid.UUID, int],
    op_id: uuid.UUID,
) -> None:
    """Requeue our own claim after a desired-state change.

    A newer *claim* increments ``attempts`` and owns the row; it is left
    untouched. Only the row this execution claimed returns to PENDING so the
    coalesced desired state is pushed again.
    """
    if op.status == RemoteOperationStatus.IN_PROGRESS.value and int(op.attempts or 0) == claimed_attempts.get(op_id):
        op.status = RemoteOperationStatus.PENDING.value
        op.next_attempt_at = None


def _settle_single_push_op(
    session: Session,
    *,
    ctx: _PushContext,
    item: Any,
    claimed_desired: dict[uuid.UUID, dict],
    claimed_updated_at: dict[uuid.UUID, Any],
    claimed_attempts: dict[uuid.UUID, int],
    results_map: dict[Any, Any],
) -> tuple[int, int]:
    op_id = item.op_id
    op = session.get(RemoteOperation, op_id, with_for_update=True)
    if op is None:
        return 0, 0

    # A newer claimant/revision owns this row now: never clear its state with
    # an old execution's result.
    if not _claim_still_current(
        op,
        claimed_desired=claimed_desired,
        claimed_updated_at=claimed_updated_at,
        claimed_attempts=claimed_attempts,
        op_id=op_id,
    ):
        log.info("remote op %s changed during push; preserving the newer claim", op_id)
        _release_stale_claim(op, claimed_attempts=claimed_attempts, op_id=op_id)
        return 0, 0

    ok, err, remote_state = _resolve_settlement_outcome(
        session, ctx=ctx, item=item, results_map=results_map
    )
    if ok:
        applied = mark_remote_operation(
            session,
            op,
            status=RemoteOperationStatus.DONE,
            next_attempt_at=None,
            expected_revision=int(claimed_desired[op_id].get("revision") or 0),
        )
        if applied:
            return 1, 0
        if op.status == RemoteOperationStatus.IN_PROGRESS.value:
            op.status = RemoteOperationStatus.PENDING.value
        return 0, 0

    _schedule_retry_or_fail(
        session, op=op, err=err, remote_state=remote_state, caught_batch_exc=None
    )
    return 0, 1


def _defer_unexecuted(
    session: Session,
    *,
    op: RemoteOperation,
    exc: Exception,
    capacity: bool,
) -> None:
    """Return a never-sent item to PENDING with the failure's retry hint."""
    if capacity:
        delay = float(getattr(exc, "retry_after_seconds", None) or get_capacity_retry_seconds())
        error: StructuredFailure | str | None = None
    else:
        hint = getattr(exc, "retry_after_seconds", None)
        failure = StructuredFailure.from_exception(exc)
        if hint is None:
            hint = failure.retry_after_s
        if hint is not None:
            delay = max(1.0, min(float(hint), 86400.0))
        elif is_rate_limited_error(exc):
            delay = get_retry_after_seconds(exc, fallback=60.0)
        else:
            delay = float(min(3600, 2 ** max(0, int(op.attempts) - 1)))
        error = failure
    next_attempt = datetime.now(timezone.utc) + timedelta(seconds=delay)
    mark_remote_operation(
        session,
        op,
        status=RemoteOperationStatus.PENDING,
        error=error,
        next_attempt_at=next_attempt,
    )
    # The claim incremented attempts even though this item never ran; a failed
    # earlier chunk must not consume the item's retry budget.
    op.attempts = max(0, int(op.attempts) - 1)


def _enqueue_push_followup(
    session: Session, *, account_id: uuid.UUID, origin: ExecutionOrigin
) -> Any | None:
    now_check = datetime.now(timezone.utc)
    immediate_pending = session.scalar(
        select(func.count(RemoteOperation.id))
        .where(RemoteOperation.account_id == account_id)
        .where(RemoteOperation.status == RemoteOperationStatus.PENDING.value)
        .where(
            or_(
                RemoteOperation.next_attempt_at.is_(None),
                RemoteOperation.next_attempt_at <= now_check,
            )
        )
    )
    if immediate_pending and immediate_pending > 0:
        return _enqueue_followup_push(session, account_id=account_id, origin=origin)

    next_due = session.scalar(
        select(func.min(RemoteOperation.next_attempt_at))
        .where(RemoteOperation.account_id == account_id)
        .where(RemoteOperation.status == RemoteOperationStatus.PENDING.value)
        .where(RemoteOperation.next_attempt_at.is_not(None))
    )
    next_unknown = session.scalar(
        select(func.min(RemoteOperation.updated_at))
        .where(RemoteOperation.account_id == account_id)
        .where(RemoteOperation.status == RemoteOperationStatus.IN_PROGRESS.value)
        .where(RemoteOperation.op_type.in_(("move", "trash")))
    )
    if next_unknown is not None:
        unknown_due = next_unknown + UNKNOWN_RECONCILE_AFTER
        next_due = unknown_due if next_due is None else min(next_due, unknown_due)
    if next_due is not None:
        return _enqueue_followup_push(session, account_id=account_id, origin=origin, run_after=next_due)
    return None


def _settle_claimed_item(
    session: Session,
    *,
    ctx: _PushContext,
    item: Any,
    claimed_desired: dict[uuid.UUID, dict],
    claimed_updated_at: dict[uuid.UUID, Any],
    claimed_attempts: dict[uuid.UUID, int],
    outcome: _ChunkOutcome,
) -> tuple[int, int]:
    op_id = item.op_id
    op = session.get(RemoteOperation, op_id, with_for_update=True)
    if op is None:
        return 0, 0
    current = _claim_still_current(
        op,
        claimed_desired=claimed_desired,
        claimed_updated_at=claimed_updated_at,
        claimed_attempts=claimed_attempts,
        op_id=op_id,
    )
    if not current:
        _release_stale_claim(op, claimed_attempts=claimed_attempts, op_id=op_id)
    if op_id in outcome.unknown_ids:
        if current:
            failure = (
                StructuredFailure.from_exception(outcome.batch_exc)
                if outcome.batch_exc is not None
                else None
            )
            mark_outcome_unknown(session, op, failure)
        return 0, 0
    if op_id in outcome.retry_ids:
        if current:
            exc = outcome.batch_exc or RuntimeError("remote push dispatch stopped")
            _schedule_retry_or_fail(
                session,
                op=op,
                err=StructuredFailure.from_exception(exc),
                remote_state={},
                caught_batch_exc=exc,
            )
            return 0, 1
        return 0, 0
    if op_id in outcome.unexecuted_ids:
        if current:
            exc = outcome.batch_exc or RuntimeError("remote push dispatch stopped")
            _defer_unexecuted(session, op=op, exc=exc, capacity=outcome.capacity)
        return 0, 0
    return _settle_single_push_op(
        session,
        ctx=ctx,
        item=item,
        claimed_desired=claimed_desired,
        claimed_updated_at=claimed_updated_at,
        claimed_attempts=claimed_attempts,
        results_map=outcome.results,
    )


def _settle_push_results(
    ctx: _PushContext,
    *,
    items: list[Any],
    claimed_desired: dict[uuid.UUID, dict],
    claimed_updated_at: dict[uuid.UUID, Any],
    claimed_attempts: dict[uuid.UUID, int],
    outcome: _ChunkOutcome,
) -> dict[str, Any]:
    if outcome.fencing_lost:
        # The remote outcome of everything dispatched is unknown and the lease
        # no longer belongs to this executor; leave every row IN_PROGRESS for
        # reconciliation and do not write back.
        return {"status": "fencing_mismatch", "pushed": 0, "failed": 0}

    pushed = 0
    failed = 0
    with ctx.session_factory() as session:
        try:
            assert_fencing(session, account_id=ctx.account_id, fencing_token=ctx.fencing)
        except FencingMismatch:
            return {"status": "fencing_mismatch", "pushed": 0, "failed": 0}

        for item in items:
            pushed_delta, failed_delta = _settle_claimed_item(
                session,
                ctx=ctx,
                item=item,
                claimed_desired=claimed_desired,
                claimed_updated_at=claimed_updated_at,
                claimed_attempts=claimed_attempts,
                outcome=outcome,
            )
            pushed += pushed_delta
            failed += failed_delta

        followup = _enqueue_push_followup(session, account_id=ctx.account_id, origin=ctx.origin)
        followup_scheduled = followup is not None
        followup_coalesced = bool(
            followup_scheduled and followup.status == JobStatus.CLAIMED.value
        )
        _release_lease_quietly(session, account_id=ctx.account_id, worker_id=ctx.worker_id, fencing=ctx.fencing)
        session.commit()

    result: dict[str, Any] = {"status": "ok", "pushed": pushed, "failed": failed}
    if outcome.capacity:
        exc = outcome.batch_exc
        result = {
            "status": "capacity_unavailable",
            "retry_after": float(getattr(exc, "retry_after_seconds", None) or get_capacity_retry_seconds()),
            "followup_scheduled": followup_scheduled,
            "followup_coalesced": followup_coalesced,
            "pushed": pushed,
            "failed": failed,
        }
    elif outcome.batch_exc is not None:
        result["followup_scheduled"] = followup_scheduled
        result["followup_coalesced"] = followup_coalesced
    return result


def push_remote_operations(
    account_id: uuid.UUID,
    *,
    worker_id: str,
    execution_origin: ExecutionOrigin | str,
    store: CredentialStore | None = None,
    limit: int = 500,
    lease_ttl: timedelta = timedelta(seconds=120),
    traffic_class: TrafficClass = TrafficClass.FOREGROUND,
) -> dict:
    """Push pending remote ops in batches with per-op isolation and fencing *before* side effects.

    Execution settles each item on its own evidence (t108):

    1. assert fencing in a short TX and mark all batch operations ``in_progress``;
    2. dispatch bounded chunks (100) and keep every definitive per-item result;
    3. classify the rest as *sent but outcome unknown* (the raising chunk,
       left IN_PROGRESS for reconciliation) or *definitely unexecuted* (later
       chunks, returned to PENDING with a retry delay);
    4. fencing loss stops dispatch immediately and forbids write-back.

    A capacity error never requeues items that already succeeded.
    """
    origin = normalize_execution_origin(execution_origin)
    session_factory = _get_session_factory()
    acquired = _acquire_and_fetch_pending_ops(
        session_factory, account_id=account_id, worker_id=worker_id, limit=limit, lease_ttl=lease_ttl
    )
    if isinstance(acquired, dict):
        return acquired
    account_snapshot, fencing, work = acquired
    ctx = _PushContext(
        session_factory=session_factory,
        account_id=account_id,
        provider_type=str(account_snapshot.provider or "").lower(),
        worker_id=worker_id,
        fencing=fencing,
        origin=origin,
        lease_ttl=lease_ttl,
    )

    if not work:
        return _finish_empty_push_work(ctx)

    claimed = _claim_ops_in_progress(ctx, work)
    if claimed is None:
        return {"status": "fencing_mismatch", "pushed": 0, "failed": 0}
    claimed_desired, claimed_updated_at, claimed_attempts = claimed

    real_trash = _resolve_batch_trash_folder(ctx, work)
    items, valid_items, pre_failed_results = _build_provider_items(work, claimed_desired, real_trash)

    try:
        provider = build_provider(account_snapshot, store or get_credential_store(), traffic_class=traffic_class)
    except CAPACITY_ERRORS as exc:
        # Nothing was dispatched: every claimed item is definitely unexecuted.
        return _settle_push_results(
            ctx,
            items=items,
            claimed_desired=claimed_desired,
            claimed_updated_at=claimed_updated_at,
            claimed_attempts=claimed_attempts,
            outcome=_ChunkOutcome(
                results=pre_failed_results,
                unknown_ids=set(),
                retry_ids=set(),
                unexecuted_ids={item.op_id for item in valid_items},
                batch_exc=exc,
                capacity=True,
            ),
        )
    except Exception as exc:
        # Provider construction failed before any item was dispatched: every
        # claimed item is definitely unexecuted. Settle them back to PENDING
        # (with retry delay) before letting the job failure propagate.
        _settle_push_results(
            ctx,
            items=items,
            claimed_desired=claimed_desired,
            claimed_updated_at=claimed_updated_at,
            claimed_attempts=claimed_attempts,
            outcome=_ChunkOutcome(
                results=pre_failed_results,
                unknown_ids=set(),
                retry_ids=set(),
                unexecuted_ids={item.op_id for item in valid_items},
                batch_exc=exc,
            ),
        )
        raise

    outcome = _execute_provider_chunks(
        ctx, provider=provider, valid_items=valid_items, initial_results=pre_failed_results
    )
    return _settle_push_results(
        ctx,
        items=items,
        claimed_desired=claimed_desired,
        claimed_updated_at=claimed_updated_at,
        claimed_attempts=claimed_attempts,
        outcome=outcome,
    )


def _record_intent_if_applicable(intents: dict[str, dict[str, Any]], op: RemoteOperation) -> None:
    entity, separator, field = op.entity_key.rpartition(":")
    if not separator or not entity.startswith("msg:"):
        return
    field_name = _FIELD_INTENT_NAMES.get(field)
    if not field_name:
        return
    desired_state = op.desired_state or {}
    if field_name in desired_state:
        intents.setdefault(entity.removeprefix("msg:"), {})[field_name] = desired_state[field_name]


def get_unconverged_field_intents(
    session: Session,
    account_id: uuid.UUID,
    remote_ids: list[str],
    now: datetime | None = None,
    grace_seconds: float = 60.0,
) -> dict[str, dict[str, Any]]:
    """Return {remote_id: {"is_read": bool, "is_flagged": bool}} for unconverged local intents."""
    if not remote_ids:
        return {}
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(seconds=grace_seconds)
    entity_keys = [key for remote_id in remote_ids for key in (f"msg:{remote_id}:read", f"msg:{remote_id}:flag")]

    ops = list(
        session.scalars(
            select(RemoteOperation)
            .where(RemoteOperation.account_id == account_id)
            .where(RemoteOperation.entity_key.in_(entity_keys))
            .where(
                or_(
                    RemoteOperation.status.in_([RemoteOperationStatus.PENDING.value, RemoteOperationStatus.IN_PROGRESS.value]),
                    and_(
                        RemoteOperation.status == RemoteOperationStatus.DONE.value,
                        RemoteOperation.updated_at >= cutoff,
                    ),
                )
            )
            .order_by(RemoteOperation.created_at.asc(), RemoteOperation.id.asc())
        ).all()
    )
    intents: dict[str, dict[str, Any]] = {}
    for op in ops:
        _record_intent_if_applicable(intents, op)
    return intents
