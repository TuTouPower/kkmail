"""t061 AC-001..AC-007: IDLE watcher holder selection, backoff, manager.

Pure selection/backoff logic is tested without a database; manager
behaviour (wake -> delta enqueue, quota, eligibility follow, failure
degradation) uses the shared DB fixtures and fake IDLE sessions.

Selection-semantics replacement (2026-10-28, user decision): the seat
ranking tests below replace the original checkpoint-based ones
wholesale. Seats used to be ranked by the inbox SyncCheckpoint's
``updated_at`` — a timestamp the sync machinery writes itself, so the
signal was self-confirming. The ranking signal is now the mail data
itself: the newest server arrival time (IMAP INTERNALDATE, stored as
``Message.sort_time``) among messages in the inbox; empty inboxes
form a trailing group ordered by other-folder arrivals, then account
creation time, then account id. The old expectations were removed
rather than edited in place, per the repo rule against re-pointing
old assertions at a new implementation's output.

t076: 文件中所有 "账号不该被误标为 failed" 的断言
(``sync_status != "failed"``) 整体重写为 ``credential_state == "valid"``：
旧 Account.sync_status 单列已移除，"不该被误标" 的意图由 credential
维度保留；Folder 级 sync_status 一律保留不动。

t100: 席位策略（IdleCandidate / select_idle_holders / backoff_delay /
IdleWatcherConfig）迁入无 I/O 的 ``idle_policy`` 模块；单账号会话
``IdleWatchSession`` 成为连接、续订、重连、通知与有界补偿的唯一所有者，
管理器只保留席位分配、关闭中资源与状态发布。原先挂在管理器上的
``_Watch`` / ``_register_blocked`` / ``_set_state`` / ``_enqueue_delta``
白盒接缝随所有权迁移整体替换为会话级接缝（类级 patch
``IdleWatchSession._enqueue_delta`` 与 host 回调
``session_blocked`` / ``session_state_changed``），断言语义不变。
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from mail_core.mail.domain.enums import FolderRemoteState, JobStatus, JobType
from mail_core.mail.storage.models import (
    Account,
    Folder,
    Message,
    MessageLocation,
    SyncCheckpoint,
    WorkerJob,
)
from mail_core.providers.base import IdleNotSupportedError
from mail_core.sync.idle_policy import (
    IdleCandidate,
    IdleWatcherConfig,
    backoff_delay,
    select_idle_holders,
)
from mail_core.sync.idle_watcher import IdleWatchSession, IdleWatcherManager

NOW = datetime(2026, 10, 28, 12, 0, 0, tzinfo=timezone.utc)


def _candidate(
    account_id: uuid.UUID,
    *,
    inbox_arrival_seconds_ago: float | None = None,
    inbox_has_messages: bool | None = None,
    other_arrival_seconds_ago: float | None = None,
    created_seconds_ago: float = 0.0,
) -> IdleCandidate:
    """Build a seat candidate from mail-data keys (see module docstring).

    ``inbox_arrival_seconds_ago`` is the newest server arrival time in
    the inbox, relative to NOW; None means no located message carries
    a timestamp. By default an arrival timestamp implies the inbox
    holds mail; pass ``inbox_has_messages`` explicitly to model an
    empty inbox (or one whose timestamps are all NULL).
    """
    if inbox_has_messages is None:
        inbox_has_messages = inbox_arrival_seconds_ago is not None
    return IdleCandidate(
        account_id=account_id,
        folder_id=uuid.uuid4(),
        inbox_latest_arrival_at=(
            NOW - timedelta(seconds=inbox_arrival_seconds_ago)
            if inbox_arrival_seconds_ago is not None
            else None
        ),
        inbox_has_messages=inbox_has_messages,
        other_latest_arrival_at=(
            NOW - timedelta(seconds=other_arrival_seconds_ago)
            if other_arrival_seconds_ago is not None
            else None
        ),
        account_created_at=NOW - timedelta(seconds=created_seconds_ago),
        credential_fingerprint=f"fp-{account_id}",
    )


# ---------------------------------------------------------------------------
# Holder selection (AC-005) — pure; ranked by mail arrival data
# ---------------------------------------------------------------------------


def test_select_holders_top_quota_by_inbox_arrival():
    ids = [uuid.uuid4() for _ in range(5)]
    candidates = [
        _candidate(ids[i], inbox_arrival_seconds_ago=100 * (i + 1)) for i in range(5)
    ]
    holders = select_idle_holders(candidates, current_holders=set(), quota=2, hysteresis_s=300, now=NOW)
    assert holders == {ids[0], ids[1]}


def test_select_holders_empty_inbox_ranks_below_any_mail():
    """An empty inbox loses even to an account whose newest inbox mail
    is ancient, no matter how fresh its other folders are."""
    ancient, empty = uuid.uuid4(), uuid.uuid4()
    candidates = [
        _candidate(empty, other_arrival_seconds_ago=10),
        _candidate(ancient, inbox_arrival_seconds_ago=86400 * 365),
    ]
    holders = select_idle_holders(candidates, current_holders=set(), quota=1, hysteresis_s=300, now=NOW)
    assert holders == {ancient}


def test_select_holders_empty_group_ordering():
    """Empty-inbox group: other-folder arrival first, then newest
    account, then account id — checked via widening quotas."""
    by_other, by_created, last = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    candidates = [
        _candidate(last, created_seconds_ago=5),
        _candidate(by_created, other_arrival_seconds_ago=200, created_seconds_ago=10),
        _candidate(by_other, other_arrival_seconds_ago=100, created_seconds_ago=1000),
    ]
    assert select_idle_holders(candidates, current_holders=set(), quota=1, hysteresis_s=300, now=NOW) == {by_other}
    assert select_idle_holders(candidates, current_holders=set(), quota=2, hysteresis_s=300, now=NOW) == {by_other, by_created}
    assert select_idle_holders(candidates, current_holders=set(), quota=3, hysteresis_s=300, now=NOW) == {by_other, by_created, last}


def test_select_holders_empty_group_created_then_id_tiebreak():
    newer, older = uuid.UUID(int=7), uuid.UUID(int=9)
    candidates = [
        _candidate(older, created_seconds_ago=100),
        _candidate(newer, created_seconds_ago=10),
    ]
    assert select_idle_holders(candidates, current_holders=set(), quota=1, hysteresis_s=300, now=NOW) == {newer}
    low_id, high_id = uuid.UUID(int=1), uuid.UUID(int=2)
    twins = [
        _candidate(high_id, created_seconds_ago=50),
        _candidate(low_id, created_seconds_ago=50),
    ]
    assert select_idle_holders(twins, current_holders=set(), quota=1, hysteresis_s=300, now=NOW) == {low_id}


def test_select_holders_hysteresis_keeps_incumbent():
    hot, warm, cold = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    candidates = [
        _candidate(hot, inbox_arrival_seconds_ago=60),
        _candidate(warm, inbox_arrival_seconds_ago=200),
        _candidate(cold, inbox_arrival_seconds_ago=400),
    ]
    # cold currently holds the seat; warm's newest inbox mail arrived
    # only 200s later, inside the 300s hysteresis margin, so cold
    # keeps its seat.
    holders = select_idle_holders(
        candidates, current_holders={cold}, quota=2, hysteresis_s=300, now=NOW
    )
    assert holders == {hot, cold}


def test_select_holders_hysteresis_yields_when_challenger_clearly_hotter():
    hot, warm, cold = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    candidates = [
        _candidate(hot, inbox_arrival_seconds_ago=10),
        _candidate(warm, inbox_arrival_seconds_ago=20),
        _candidate(cold, inbox_arrival_seconds_ago=4000),
    ]
    holders = select_idle_holders(
        candidates, current_holders={cold}, quota=2, hysteresis_s=300, now=NOW
    )
    assert holders == {hot, warm}


def test_select_holders_empty_group_hysteresis_uses_other_folder_arrival():
    holder, challenger = uuid.uuid4(), uuid.uuid4()
    candidates = [
        _candidate(challenger, other_arrival_seconds_ago=200),
        _candidate(holder, other_arrival_seconds_ago=400),
    ]
    # Both inboxes empty; the challenger's other-folder advantage is
    # 200s, inside the margin, so the incumbent keeps the seat.
    holders = select_idle_holders(
        candidates, current_holders={holder}, quota=1, hysteresis_s=300, now=NOW
    )
    assert holders == {holder}
    candidates = [
        _candidate(challenger, other_arrival_seconds_ago=10),
        _candidate(holder, other_arrival_seconds_ago=4000),
    ]
    holders = select_idle_holders(
        candidates, current_holders={holder}, quota=1, hysteresis_s=300, now=NOW
    )
    assert holders == {challenger}


def test_select_holders_hysteresis_stable_without_comparable_key():
    """No comparable arrival key on either side (empty inboxes, no
    other-folder mail): ranking alone must not churn the seat."""
    holder, challenger = uuid.uuid4(), uuid.uuid4()
    candidates = [
        _candidate(challenger, created_seconds_ago=10),
        _candidate(holder, created_seconds_ago=100),
    ]
    holders = select_idle_holders(
        candidates, current_holders={holder}, quota=1, hysteresis_s=300, now=NOW
    )
    assert holders == {holder}


def test_select_holders_cross_group_displacement_ignores_hysteresis():
    """An account holding mail outranks an empty-inbox incumbent
    categorically — hysteresis is a within-group time margin only."""
    holder, with_mail = uuid.uuid4(), uuid.uuid4()
    candidates = [
        _candidate(with_mail, inbox_arrival_seconds_ago=250),
        _candidate(holder, other_arrival_seconds_ago=60),
    ]
    holders = select_idle_holders(
        candidates, current_holders={holder}, quota=1, hysteresis_s=300, now=NOW
    )
    assert holders == {with_mail}


def test_select_holders_drops_ineligible_incumbent():
    a, b = uuid.uuid4(), uuid.uuid4()
    candidates = [_candidate(a, inbox_arrival_seconds_ago=10)]
    holders = select_idle_holders(
        candidates, current_holders={b}, quota=4, hysteresis_s=300, now=NOW
    )
    assert holders == {a}


def test_backoff_delay_grows_and_caps_with_jitter():
    cfg = IdleWatcherConfig(backoff_base_s=5.0, backoff_max_s=60.0)
    d0 = [backoff_delay(0, cfg, jitter_fraction=f) for f in (0.0, 0.5, 1.0)]
    assert d0 == [5.0, 7.5, 10.0]
    assert backoff_delay(1, cfg, jitter_fraction=0.0) == 10.0
    assert backoff_delay(50, cfg, jitter_fraction=0.0) == 60.0
    assert backoff_delay(50, cfg, jitter_fraction=1.0) == 120.0


# ---------------------------------------------------------------------------
# Manager behaviour with fake sessions (DB)
# ---------------------------------------------------------------------------


class _FakeSession:
    def __init__(self, *, outcomes: list[str] | None = None, fail_with: Exception | None = None):
        self._outcomes = list(outcomes or [])
        self._fail_with = fail_with
        self.closed = False
        self.waits = 0

    def wait_for_change(self, *, timeout_s: float, stop_event: threading.Event) -> str:
        self.waits += 1
        if self._fail_with is not None:
            raise self._fail_with
        if self._outcomes:
            return self._outcomes.pop(0)
        # Default: block briefly then report a timeout cycle.
        stop_event.wait(min(timeout_s, 0.05))
        return "stopped" if stop_event.is_set() else "timeout"

    def close(self) -> None:
        self.closed = True


def _seed_idle_account(
    session,
    *,
    provider: str = "imap",
    sync_enabled: bool = True,
    baseline: bool = True,
    paused: bool = False,
    checkpoint_seconds_ago: float = 60.0,
) -> tuple[Account, Folder]:
    """Seed an IDLE-eligible account. ``checkpoint_seconds_ago`` only
    ages the SyncCheckpoint row (the t057 scheduler reads it); since
    the 2026-10-28 signal replacement it has no effect on seat
    ranking, which is driven by message arrival data (see
    ``_seed_message``)."""
    acc = Account(
        id=uuid.uuid4(),
        email=f"idle-{uuid.uuid4().hex[:8]}@example.com",
        provider=provider,
        credential_ref=f"ref-{uuid.uuid4().hex[:6]}",
        sync_enabled=sync_enabled,
        config={"imap_host": "imap.example.com"},
    )
    session.add(acc)
    session.flush()
    folder = Folder(
        id=uuid.uuid4(),
        account_id=acc.id,
        remote_id="INBOX",
        name="Inbox",
        role="inbox",
        remote_state=FolderRemoteState.MISSING.value if paused else FolderRemoteState.ACTIVE.value,
    )
    session.add(folder)
    session.flush()
    cp = SyncCheckpoint(
        account_id=acc.id,
        folder_id=folder.id,
        full_scan_complete=baseline,
        updated_at=datetime.now(timezone.utc) - timedelta(seconds=checkpoint_seconds_ago),
    )
    session.add(cp)
    session.flush()
    return acc, folder


def _seed_message(
    session,
    account: Account,
    folder: Folder,
    *,
    arrival_seconds_ago: float,
) -> Message:
    """Locate a message in ``folder`` whose server arrival time
    (INTERNALDATE, stored as ``Message.sort_time``) is the given age."""
    msg = Message(
        id=uuid.uuid4(),
        account_id=account.id,
        remote_id=f"{folder.remote_id}:{uuid.uuid4().hex[:12]}",
        sort_time=datetime.now(timezone.utc) - timedelta(seconds=arrival_seconds_ago),
    )
    session.add(msg)
    session.flush()
    session.add(MessageLocation(message_id=msg.id, folder_id=folder.id, uid=1))
    session.flush()
    return msg


def _manager(session_factory, factory, **cfg_overrides) -> IdleWatcherManager:
    options = {
        "enabled": True,
        "quota": 32,
        "max_duration_s": 30.0,
        "backoff_base_s": 0.05,
        "backoff_max_s": 0.2,
        "hysteresis_s": 300.0,
        "reconcile_interval_s": 0.05,
    }
    options.update(cfg_overrides)
    cfg = IdleWatcherConfig(**options)
    return IdleWatcherManager(session_factory, idle_session_factory=factory, config=cfg)


def _wait_until(predicate, timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


db_only = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


@db_only
def test_ac001_ac002_wake_enqueues_delta():
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_idle_account(session)
        acc_id, folder_id = acc.id, folder.id
        session.commit()

    fake = _FakeSession(outcomes=["changed"])
    manager = _manager(Session, lambda account, folder_row: fake)
    manager.start()
    try:
        def _job_enqueued() -> bool:
            with Session() as session:
                job = session.scalar(
                    select(WorkerJob).where(
                        WorkerJob.dedupe_key == f"delta:{acc_id}:{folder_id}",
                        WorkerJob.job_type == JobType.SYNC_FOLDER_DELTA.value,
                    )
                )
                return job is not None

        assert _wait_until(_job_enqueued), "IDLE wake did not enqueue a delta job"
        assert manager.held_account_ids() == {acc_id}
        assert manager.snapshot()[acc_id] in ("idling", "changed")
    finally:
        manager.stop()


@db_only
def test_ac001_no_idle_capability_falls_back_to_polling():
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, _folder = _seed_idle_account(session)
        acc_id = acc.id
        session.commit()

    def factory(account, folder_row):
        raise IdleNotSupportedError("no IDLE here")

    manager = _manager(Session, factory)
    manager.start()
    try:
        assert _wait_until(lambda: manager.snapshot().get(acc_id) == "fallback")
        assert manager.held_account_ids() == set()
        with Session() as session:
            row = session.get(Account, acc_id)
            # Fallback must not poison the account status (AC-007).
            assert row.credential_state == "valid" and row.connectivity_state == "connected"
    finally:
        manager.stop()


@db_only
def test_ac005_quota_limits_sessions():
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    account_ids: list[uuid.UUID] = []
    with Session() as session:
        for i in range(3):
            acc, folder = _seed_idle_account(session)
            # Seat order follows the newest inbox arrival (30s, 60s,
            # 90s old), not any sync bookkeeping timestamp.
            _seed_message(session, acc, folder, arrival_seconds_ago=30.0 * (i + 1))
            account_ids.append(acc.id)
        session.commit()

    sessions: dict[uuid.UUID, _FakeSession] = {}

    def factory(account, folder_row):
        fake = _FakeSession()
        sessions[account.id] = fake
        return fake

    manager = _manager(Session, factory, quota=2)
    manager.start()
    try:
        assert _wait_until(lambda: len(manager.held_account_ids()) == 2)
        # The two accounts with the newest inbox arrivals hold the seats.
        assert manager.held_account_ids() == {account_ids[0], account_ids[1]}
    finally:
        manager.stop()


@db_only
def test_load_candidates_ranks_by_arrival_not_checkpoint():
    """Discriminative case for the 2026-10-28 signal replacement: an
    account whose checkpoint was touched just now but whose newest
    inbox mail is a month old must lose the seat to an account with a
    stale checkpoint and a fresh arrival. Under the old
    checkpoint-based ranking this assertion inverts."""
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        fresh_cp, fresh_cp_folder = _seed_idle_account(
            session, checkpoint_seconds_ago=0.0
        )
        _seed_message(session, fresh_cp, fresh_cp_folder, arrival_seconds_ago=86400 * 30)
        fresh_mail, fresh_mail_folder = _seed_idle_account(
            session, checkpoint_seconds_ago=86400 * 30
        )
        _seed_message(session, fresh_mail, fresh_mail_folder, arrival_seconds_ago=60.0)
        session.flush()
        fresh_cp_id, fresh_mail_id = fresh_cp.id, fresh_mail.id
        session.commit()

    manager = _manager(Session, lambda account, folder_row: _FakeSession())
    candidates = {
        c.account_id: c
        for c in manager._load_candidates()  # noqa: SLF001 - white-box seam
        if c.account_id in (fresh_cp_id, fresh_mail_id)
    }
    assert set(candidates) == {fresh_cp_id, fresh_mail_id}
    assert (
        candidates[fresh_mail_id].inbox_latest_arrival_at
        > candidates[fresh_cp_id].inbox_latest_arrival_at
    )
    holders = select_idle_holders(
        list(candidates.values()),
        current_holders=set(),
        quota=1,
        hysteresis_s=300,
        now=datetime.now(timezone.utc),
    )
    assert holders == {fresh_mail_id}


@db_only
def test_ac006_disabled_account_session_closed():
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, _folder = _seed_idle_account(session)
        acc_id = acc.id
        session.commit()

    fake = _FakeSession()
    manager = _manager(Session, lambda account, folder_row: fake)
    manager.start()
    try:
        assert _wait_until(lambda: manager.held_account_ids() == {acc_id})
        with Session() as session:
            row = session.get(Account, acc_id)
            row.sync_enabled = False
            session.commit()
        assert _wait_until(lambda: fake.closed is True)
        assert manager.held_account_ids() == set()
    finally:
        manager.stop()


class _FakeDbSession:
    """Minimal session double so manager tests can run without a DB."""

    def __init__(self, account: Account, folder: Folder):
        self._account = account
        self._folder = folder

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get(self, model, key):  # noqa: ANN001, ANN202
        if model is Account:
            return self._account
        if model is Folder:
            return self._folder
        return None

    def scalar(self, statement):  # noqa: ANN001, ANN202
        return None

    def add(self, obj) -> None:
        pass

    def commit(self) -> None:
        pass

    def flush(self) -> None:
        pass


def test_blocked_watch_deregisters_and_retries_after_expiry():
    """AC-006 regression (code review Round 2 f003): a watch that exits
    via the blocked path must deregister itself, otherwise reconcile
    skips the account before consulting the block and neither a
    fingerprint change nor the 3600s block expiry can ever retry it."""
    acc_id, folder_id = uuid.uuid4(), uuid.uuid4()
    account = Account(
        id=acc_id,
        email="blocked@example.com",
        provider="imap",
        credential_ref="ref-1",
        config={},
    )
    folder = Folder(
        id=folder_id,
        account_id=acc_id,
        remote_id="INBOX",
        name="Inbox",
        role="inbox",
        remote_state=FolderRemoteState.ACTIVE.value,
    )
    candidate = IdleCandidate(
        account_id=acc_id,
        folder_id=folder_id,
        inbox_latest_arrival_at=datetime.now(timezone.utc),
        inbox_has_messages=True,
        other_latest_arrival_at=None,
        account_created_at=datetime.now(timezone.utc),
        credential_fingerprint="fp-1",
    )
    calls: list[int] = []
    mode = {"fail": True}

    def idle_factory(account_snapshot, folder_row):
        calls.append(1)
        if mode["fail"]:
            raise IdleNotSupportedError("server does not advertise IDLE")
        return _FakeSession()

    manager = IdleWatcherManager(
        lambda: _FakeDbSession(account, folder),
        idle_session_factory=idle_factory,
        config=IdleWatcherConfig(
            enabled=True, quota=4, reconcile_interval_s=60.0,
            backoff_base_s=0.01, backoff_max_s=0.02,
        ),
    )
    manager._load_candidates = lambda: [candidate]  # noqa: SLF001 - test seam
    try:
        manager._reconcile_once()  # noqa: SLF001 - drive one cycle directly
        assert _wait_until(lambda: manager.snapshot().get(acc_id) == "fallback")
        assert len(calls) == 1
        # Still blocked and not aged: another cycle must not retry.
        manager._reconcile_once()  # noqa: SLF001
        assert len(calls) == 1
        # Age the block past the retry window; the "server" recovers
        # out-of-band with an unchanged credential fingerprint.
        fingerprint, _blocked_at = manager._blocked[acc_id]  # noqa: SLF001
        manager._blocked[acc_id] = (fingerprint, time.monotonic() - 7200)  # noqa: SLF001
        mode["fail"] = False
        manager._reconcile_once()  # noqa: SLF001
        assert _wait_until(lambda: manager.held_account_ids() == {acc_id})
        assert len(calls) == 2
        assert manager.snapshot()[acc_id] == "idling"
    finally:
        manager.stop()


def test_register_blocked_stale_thread_cannot_clobber_new_watch():
    """Code review Round 3 f004: a stale watch thread (replaced while
    stuck in connect) exiting via the blocked path must not overwrite
    the newer watch's state or block record.

    t100: the guard now lives on the manager's host callbacks
    (``session_blocked`` / ``session_state_changed``), keyed by
    session-instance identity; the scenario and assertions are the
    ones from the _Watch era, re-driven through the session API.
    """
    acc_id, folder_id = uuid.uuid4(), uuid.uuid4()
    account = Account(
        id=acc_id, email="stale@example.com", provider="imap",
        credential_ref="ref", config={},
    )
    folder = Folder(
        id=folder_id, account_id=acc_id, remote_id="INBOX", name="Inbox",
        role="inbox", remote_state=FolderRemoteState.ACTIVE.value,
    )
    manager = IdleWatcherManager(
        lambda: _FakeDbSession(account, folder),
        idle_session_factory=lambda a, f: _FakeSession(),
        config=IdleWatcherConfig(enabled=True),
    )

    def _session(fingerprint: str) -> IdleWatchSession:
        return IdleWatchSession(
            account_id=acc_id,
            folder_id=folder_id,
            fingerprint=fingerprint,
            account_snapshot=account,
            folder_snapshot=folder,
            session_factory=lambda: _FakeDbSession(account, folder),
            idle_session_factory=lambda a, f: _FakeSession(),
            config=IdleWatcherConfig(enabled=True),
            host=manager,
        )

    fresh = _session("fp-new")
    stale = _session("fp-old")
    manager._sessions[acc_id] = fresh  # noqa: SLF001 - white-box seam
    manager._states[acc_id] = "idling"  # noqa: SLF001
    manager.session_blocked(stale)  # noqa: SLF001
    assert manager._sessions[acc_id] is fresh  # noqa: SLF001
    assert manager._states[acc_id] == "idling"  # noqa: SLF001
    assert acc_id not in manager._blocked  # noqa: SLF001
    # f006: the generic state-commit path carries the same identity guard.
    manager.session_state_changed(stale, "backoff")  # noqa: SLF001
    assert manager._states[acc_id] == "idling"  # noqa: SLF001
    manager.session_state_changed(fresh, "changed")  # noqa: SLF001
    assert manager._states[acc_id] == "changed"  # noqa: SLF001
    manager.session_state_changed(fresh, "idling")  # noqa: SLF001
    # The current session blocking itself still registers + deregisters.
    manager.session_blocked(fresh)  # noqa: SLF001
    assert acc_id not in manager._sessions  # noqa: SLF001
    assert manager._states[acc_id] == "fallback"  # noqa: SLF001
    assert manager._blocked[acc_id][0] == "fp-new"  # noqa: SLF001


def test_reconcile_sweeps_blocked_state_for_departed_accounts():
    """Code review Round 3 f005: an account that leaves the candidate
    set while blocked must not keep a residual fallback state/block."""
    acc_id = uuid.uuid4()
    account = Account(
        id=acc_id, email="gone@example.com", provider="imap",
        credential_ref="ref", config={},
    )
    folder = Folder(
        id=uuid.uuid4(), account_id=acc_id, remote_id="INBOX", name="Inbox",
        role="inbox", remote_state=FolderRemoteState.ACTIVE.value,
    )
    manager = IdleWatcherManager(
        lambda: _FakeDbSession(account, folder),
        idle_session_factory=lambda a, f: _FakeSession(),
        config=IdleWatcherConfig(enabled=True),
    )
    manager._states[acc_id] = "fallback"  # noqa: SLF001 - white-box seam
    manager._blocked[acc_id] = ("fp", time.monotonic())  # noqa: SLF001
    manager._load_candidates = lambda: []  # noqa: SLF001 - account departed
    manager._reconcile_once()  # noqa: SLF001
    assert manager.snapshot() == {}
    assert manager._blocked == {}  # noqa: SLF001


def test_stop_tolerates_registered_but_unstarted_watch():
    """Round 2 code finding f003: stop() must not join a watch whose
    thread was registered but not started yet.

    t100: re-driven with an IdleWatchSession registered by hand.
    """
    acc_id, folder_id = uuid.uuid4(), uuid.uuid4()
    account = Account(
        id=acc_id, email="unstarted@example.com", provider="imap",
        credential_ref="ref", config={},
    )
    folder = Folder(
        id=folder_id, account_id=acc_id, remote_id="INBOX", name="Inbox",
        role="inbox", remote_state=FolderRemoteState.ACTIVE.value,
    )
    manager = IdleWatcherManager(
        lambda: None,
        idle_session_factory=lambda a, f: _FakeSession(),
        config=IdleWatcherConfig(enabled=True),
    )
    watch = IdleWatchSession(
        account_id=acc_id,
        folder_id=folder_id,
        fingerprint="fp",
        account_snapshot=account,
        folder_snapshot=folder,
        session_factory=lambda: None,
        idle_session_factory=lambda a, f: _FakeSession(),
        config=IdleWatcherConfig(enabled=True),
        host=manager,
    )
    watch.thread = threading.Thread(target=lambda: None)
    manager._sessions[acc_id] = watch  # noqa: SLF001 - white-box seam
    manager._states[acc_id] = "connecting"  # noqa: SLF001
    manager.stop()  # must not raise RuntimeError for the unstarted thread
    assert manager._sessions == {}  # noqa: SLF001
    assert manager.held_account_ids() == set()


def test_disabled_manager_is_noop():
    """AC-015: IDLE switch off -> start() builds nothing (test f005)."""
    calls: list = []

    def factory(account, folder_row):  # pragma: no cover - must not run
        calls.append(account.id)
        return _FakeSession()

    def forbidden_session_factory():  # pragma: no cover - must not run
        raise AssertionError("session factory used while disabled")

    manager = IdleWatcherManager(
        forbidden_session_factory,
        idle_session_factory=factory,
        config=IdleWatcherConfig(enabled=False),
    )
    manager.start()
    assert manager.held_account_ids() == set()
    assert manager.snapshot() == {}
    assert calls == []
    manager.stop()


@db_only
def test_ac003_manager_recovers_after_disconnect():
    """AC-003 manager level (test f002): a session that drops once is
    rebuilt after backoff and the account returns to held/idling."""
    from mail_core.db.session import get_session_factory
    from mail_core.providers.imap import IdleSessionDisconnected

    Session = get_session_factory()
    with Session() as session:
        acc, _folder = _seed_idle_account(session)
        acc_id = acc.id
        session.commit()

    class _DropOnceSession(_FakeSession):
        def wait_for_change(self, *, timeout_s, stop_event):
            raise IdleSessionDisconnected("server closed the connection")

    built: list[_FakeSession] = []

    def factory(account, folder_row):
        fake = _DropOnceSession() if not built else _FakeSession()
        built.append(fake)
        return fake

    manager = _manager(Session, factory)
    manager.start()
    try:
        assert _wait_until(lambda: len(built) >= 2), "manager never rebuilt the session"
        assert _wait_until(lambda: manager.held_account_ids() == {acc_id})
        assert manager.snapshot()[acc_id] == "idling"
    finally:
        manager.stop()


class _BlockedDropSession:
    """IDLE session that stays subscribed until the test releases a drop."""

    def __init__(self, drop_event: threading.Event) -> None:
        self._drop_event = drop_event
        self.closed = False

    def wait_for_change(self, *, timeout_s: float, stop_event: threading.Event) -> str:
        from mail_core.providers.imap import IdleSessionDisconnected

        while not self._drop_event.wait(0.01):
            if stop_event.is_set():
                return "stopped"
        raise IdleSessionDisconnected("test-triggered disconnect")

    def close(self) -> None:
        self.closed = True


def _delta_jobs_snapshot(Session, account_id: uuid.UUID, folder_id: uuid.UUID) -> list[WorkerJob]:
    with Session() as session:
        return list(
            session.scalars(
                select(WorkerJob).where(
                    WorkerJob.dedupe_key == f"delta:{account_id}:{folder_id}",
                    WorkerJob.job_type == JobType.SYNC_FOLDER_DELTA.value,
                )
            )
        )


@db_only
def test_ac001_first_connect_enqueues_catchup_delta():
    """AC-001: the first successful IDLE session reconciles the inbox
    once, then the held account skips t057 polling."""
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_idle_account(session)
        acc_id, folder_id = acc.id, folder.id
        session.commit()

    manager = _manager(Session, lambda account, folder_row: _FakeSession())
    manager.start()
    try:
        assert _wait_until(lambda: manager.held_account_ids() == {acc_id})
        assert _wait_until(
            lambda: len(_delta_jobs_snapshot(Session, acc_id, folder_id)) == 1
        ), "first IDLE connect did not enqueue exactly one catch-up delta"
        job = _delta_jobs_snapshot(Session, acc_id, folder_id)[0]
        assert job.status == JobStatus.PENDING.value
        assert job.priority == 60
        assert job.payload["folder_id"] == str(folder_id)
        assert manager.snapshot()[acc_id] == "idling"
    finally:
        manager.stop()


@db_only
def test_ac002_reconnect_enqueues_catchup_delta():
    """AC-002: a session drop followed by a reconnect reconciles again,
    even when the first catch-up job already completed or was removed."""
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_idle_account(session)
        acc_id, folder_id = acc.id, folder.id
        session.commit()

    drop_event = threading.Event()
    built: list[object] = []

    def factory(account, folder_row):
        session_fake = _BlockedDropSession(drop_event) if not built else _FakeSession()
        built.append(session_fake)
        return session_fake

    manager = _manager(Session, factory)
    manager.start()
    try:
        assert _wait_until(
            lambda: len(_delta_jobs_snapshot(Session, acc_id, folder_id)) == 1
        ), "first connect did not enqueue a catch-up delta"
        with Session() as session:
            job = session.scalar(
                select(WorkerJob).where(
                    WorkerJob.dedupe_key == f"delta:{acc_id}:{folder_id}"
                )
            )
            assert job is not None
            session.delete(job)
            session.commit()
        assert _delta_jobs_snapshot(Session, acc_id, folder_id) == []

        drop_event.set()
        assert _wait_until(lambda: len(built) >= 2), "manager never rebuilt the session"
        assert _wait_until(
            lambda: len(_delta_jobs_snapshot(Session, acc_id, folder_id)) == 1
        ), "reconnect did not enqueue a catch-up delta"
        assert manager.held_account_ids() == {acc_id}
    finally:
        manager.stop()


@db_only
def test_ac002_catchup_merges_with_pending_delta():
    """AC-002: a pending same-key delta is merged, never duplicated."""
    from mail_core.db.session import get_session_factory
    from mail_core.sync.jobs import enqueue_job

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_idle_account(session)
        acc_id, folder_id = acc.id, folder.id
        session.commit()
        enqueue_job(
            session,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            account_id=acc_id,
            payload={"folder_id": str(folder_id)},
            priority=75,
            run_after=datetime.now(timezone.utc) + timedelta(hours=1),
            dedupe_key=f"delta:{acc_id}:{folder_id}",
            execution_origin="foreground",
        )
        session.commit()

    manager = _manager(Session, lambda account, folder_row: _FakeSession())
    manager.start()
    try:
        def _merged() -> bool:
            jobs = _delta_jobs_snapshot(Session, acc_id, folder_id)
            if len(jobs) != 1:
                return False
            job = jobs[0]
            return job.priority == 60 and job.run_after <= datetime.now(
                timezone.utc
            ) + timedelta(seconds=1)

        assert _wait_until(lambda: manager.held_account_ids() == {acc_id})
        assert _wait_until(_merged), "catch-up did not merge into the pending job"
        job = _delta_jobs_snapshot(Session, acc_id, folder_id)[0]
        assert job.payload["folder_id"] == str(folder_id)
    finally:
        manager.stop()


@db_only
def test_ac002_catchup_merges_with_claimed_delta():
    """AC-002: a CLAIMED same-key delta receives a follow-up record
    instead of a second parallel job."""
    from mail_core.db.session import get_session_factory
    from mail_core.sync.jobs import claim_jobs, enqueue_job

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_idle_account(session)
        acc_id, folder_id = acc.id, folder.id
        session.commit()
        enqueue_job(
            session,
            job_type=JobType.SYNC_FOLDER_DELTA.value,
            account_id=acc_id,
            payload={"folder_id": str(folder_id)},
            priority=60,
            dedupe_key=f"delta:{acc_id}:{folder_id}",
            execution_origin="foreground",
        )
        session.commit()
        claimed = claim_jobs(session, worker_id="claimed-worker", limit=1)
        assert len(claimed) == 1
        session.commit()

    manager = _manager(Session, lambda account, folder_row: _FakeSession())
    manager.start()
    try:
        def _merged_claimed() -> bool:
            jobs = _delta_jobs_snapshot(Session, acc_id, folder_id)
            return (
                len(jobs) == 1
                and jobs[0].status == JobStatus.CLAIMED.value
                and bool(jobs[0].payload.get("_requeue_after_complete"))
            )

        assert _wait_until(_merged_claimed), "catch-up did not record a claimed follow-up"
        job = _delta_jobs_snapshot(Session, acc_id, folder_id)[0]
        assert job.payload["folder_id"] == str(folder_id)
        assert job.payload["_requeue_run_after"]
    finally:
        manager.stop()


@pytest.mark.parametrize("block_kind", ["no_idle", "permanent_auth", "oauth_auth"])
@db_only
def test_ac004_no_idle_capability_skips_catchup_and_keeps_polling(block_kind):
    """AC-004 / t107 AC-001: a capability-blocked account gets no catch-up
    job and remains eligible for t057 polling; a permanently rejected
    credential is invalidated and stops sync instead of retrying."""
    from mail_core.providers.http import PermanentAuthError
    from mail_core.worker.main import schedule_periodic_inbox_sync
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_idle_account(session, checkpoint_seconds_ago=99999.0)
        acc_id, folder_id = acc.id, folder.id
        session.commit()

    def factory(account, folder_row):
        if block_kind == "permanent_auth":
            raise PermanentAuthError("credentials rejected permanently")
        if block_kind == "oauth_auth":
            from mail_core.providers.oauth import OAuthError

            raise OAuthError(
                "token endpoint HTTP 400: invalid_grant",
                status=400,
                error_code="invalid_grant",
                permanent_auth=True,
            )
        raise IdleNotSupportedError("server does not advertise IDLE")

    manager = _manager(Session, factory)
    manager.start()
    try:
        assert _wait_until(lambda: manager.snapshot().get(acc_id) == "fallback")
        assert manager.held_account_ids() == set()
        assert _delta_jobs_snapshot(Session, acc_id, folder_id) == []
        with Session() as session:
            row = session.get(Account, acc_id)
            if block_kind in ("permanent_auth", "oauth_auth"):
                assert row.credential_state == "invalid"
                assert row.sync_enabled is False
            else:
                assert row.credential_state == "valid"
                assert row.connectivity_state == "connected"
            enqueued = schedule_periodic_inbox_sync(
                session,
                idle_held_account_ids=manager.held_account_ids(),
                poll_interval_s=1200.0,
            )
            session.commit()
        if block_kind in ("permanent_auth", "oauth_auth"):
            assert enqueued == 0
            assert _delta_jobs_snapshot(Session, acc_id, folder_id) == []
        else:
            assert enqueued == 1
            assert len(_delta_jobs_snapshot(Session, acc_id, folder_id)) == 1
    finally:
        manager.stop()


@db_only
def test_t073_ac001_catchup_retries_transient_enqueue_failure(monkeypatch):
    """t073 AC-001: a transient enqueue failure is retried and the
    account keeps its held/idling seat without a new IDLE event.

    t100: the enqueue seam moved with ownership to the session class.
    """
    from mail_core.db.session import get_session_factory
    from mail_core.sync.idle_watcher import _CATCHUP_RETRY_ATTEMPTS

    assert _CATCHUP_RETRY_ATTEMPTS > 1
    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_idle_account(session)
        acc_id, folder_id = acc.id, folder.id
        session.commit()

    manager = _manager(Session, lambda account, folder_row: _FakeSession())
    real_enqueue = IdleWatchSession._enqueue_delta  # noqa: SLF001 - test seam
    calls: list[int] = []

    def flaky_enqueue(session):  # noqa: ANN001
        calls.append(1)
        if len(calls) < _CATCHUP_RETRY_ATTEMPTS:
            raise RuntimeError("transient database failure")
        return real_enqueue(session)

    monkeypatch.setattr(IdleWatchSession, "_enqueue_delta", flaky_enqueue)
    manager.start()
    try:
        assert _wait_until(
            lambda: len(_delta_jobs_snapshot(Session, acc_id, folder_id)) == 1
        ), "catch-up never succeeded after transient failures"
        assert len(calls) == _CATCHUP_RETRY_ATTEMPTS
        assert manager.held_account_ids() == {acc_id}
        assert manager.snapshot()[acc_id] == "idling"
        with Session() as session:
            assert session.get(Account, acc_id).credential_state == "valid" and session.get(Account, acc_id).connectivity_state == "connected"
    finally:
        manager.stop()


@db_only
def test_t073_ac002_persistent_catchup_failure_releases_seat_for_polling(monkeypatch):
    """t073 AC-002: exhausting the retry budget closes the session,
    releases the held seat, and leaves t057 polling able to cover.

    t100: the enqueue seam moved with ownership to the session class.
    """
    from mail_core.db.session import get_session_factory
    from mail_core.sync.idle_watcher import _CATCHUP_RETRY_ATTEMPTS
    from mail_core.worker.main import schedule_periodic_inbox_sync

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_idle_account(session, checkpoint_seconds_ago=99999.0)
        acc_id, folder_id = acc.id, folder.id
        session.commit()

    built: list[_FakeSession] = []
    calls: list[int] = []

    def factory(account, folder_row):
        fake = _FakeSession()
        built.append(fake)
        return fake

    manager = _manager(Session, factory, backoff_base_s=5.0, backoff_max_s=5.0)

    def always_fail(session):  # noqa: ANN001
        calls.append(1)
        raise RuntimeError("persistent database failure")

    monkeypatch.setattr(IdleWatchSession, "_enqueue_delta", always_fail)
    manager.start()
    try:
        assert _wait_until(
            lambda: len(calls) >= _CATCHUP_RETRY_ATTEMPTS
            and manager.snapshot().get(acc_id) == "backoff"
        ), "persistent catch-up failure did not enter backoff"
        assert manager.held_account_ids() == set()
        assert _wait_until(lambda: built and built[0].closed)
        with Session() as session:
            assert session.get(Account, acc_id).credential_state == "valid" and session.get(Account, acc_id).connectivity_state == "connected"
            enqueued = schedule_periodic_inbox_sync(
                session,
                idle_held_account_ids=manager.held_account_ids(),
                poll_interval_s=1200.0,
            )
            session.commit()
        assert enqueued == 1
        assert len(_delta_jobs_snapshot(Session, acc_id, folder_id)) == 1
    finally:
        manager.stop()


@db_only
def test_t073_ac003_stop_during_catchup_retry_returns_promptly(monkeypatch):
    """t073 AC-003: a per-watch stop during retry backoff ends the
    retries, returns promptly, and leaves another watch unaffected.

    t100: the enqueue seam moved with ownership to the session class.
    """
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        failing, _failing_folder = _seed_idle_account(session)
        healthy, _healthy_folder = _seed_idle_account(session)
        failing_id, healthy_id = failing.id, healthy.id
        session.commit()

    sessions: dict[uuid.UUID, _FakeSession] = {}

    def factory(account, folder_row):
        fake = _FakeSession()
        sessions[account.id] = fake
        return fake

    manager = _manager(Session, factory)
    real_enqueue = IdleWatchSession._enqueue_delta  # noqa: SLF001 - test seam
    calls: list[int] = []

    def flaky_enqueue(session):  # noqa: ANN001
        if session.account_id == failing_id:
            calls.append(1)
            raise RuntimeError("database unavailable")
        return real_enqueue(session)

    monkeypatch.setattr(IdleWatchSession, "_enqueue_delta", flaky_enqueue)
    manager.start()
    try:
        # The second call proves a retry actually happened; the pre-fix
        # single-attempt implementation never reaches this point.
        assert _wait_until(lambda: len(calls) >= 2), "catch-up retry never ran"
        failing_watch = manager._sessions[failing_id]  # noqa: SLF001
        healthy_watch = manager._sessions[healthy_id]  # noqa: SLF001
        assert failing_watch.thread is not None
        started = time.monotonic()
        failing_watch.stop_event.set()
        assert _wait_until(
            lambda: failing_watch.thread is not None and not failing_watch.thread.is_alive()
        ), "stopped watch did not exit"
        elapsed = time.monotonic() - started
        assert elapsed < 2.0, f"stop took {elapsed:.2f}s during catch-up retry"
        # Longer than the remaining retry budget: no third attempt.
        time.sleep(0.8)
        assert len(calls) == 2
        assert healthy_id in manager.held_account_ids()
        assert healthy_watch.thread is not None and healthy_watch.thread.is_alive()
        assert sessions[healthy_id].closed is False
    finally:
        manager.stop()


@db_only
def test_ac005_catchup_enqueue_failure_does_not_stop_watch(monkeypatch):
    """AC-005: a failing catch-up enqueue is isolated; a later IDLE
    change still enqueues its delta and the account stays healthy.

    t100: the enqueue seam moved with ownership to the session class.
    """
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_idle_account(session)
        acc_id, folder_id = acc.id, folder.id
        session.commit()

    manager = _manager(Session, lambda account, folder_row: _FakeSession(outcomes=["changed"]))
    real_enqueue = IdleWatchSession._enqueue_delta  # noqa: SLF001 - test seam
    calls: list[int] = []

    def flaky_enqueue(session):  # noqa: ANN001
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database unavailable during catch-up")
        return real_enqueue(session)

    monkeypatch.setattr(IdleWatchSession, "_enqueue_delta", flaky_enqueue)
    manager.start()
    try:
        assert _wait_until(lambda: len(calls) >= 2), "watch stopped after catch-up enqueue failed"
        assert _wait_until(
            lambda: len(_delta_jobs_snapshot(Session, acc_id, folder_id)) == 1
        ), "IDLE change after a failed catch-up did not enqueue a delta"
        assert manager.held_account_ids() == {acc_id}
        assert manager.snapshot()[acc_id] in ("idling", "changed")
        with Session() as session:
            assert session.get(Account, acc_id).credential_state == "valid" and session.get(Account, acc_id).connectivity_state == "connected"
    finally:
        manager.stop()


@db_only
def test_ac003_catchup_delta_persists_mail_arrived_without_idle_session():
    """AC-003: mail appended while no IDLE session is active is stored
    by the catch-up delta without a manual sync."""
    import mail_core.sync.delta as delta_mod
    import mail_core.sync.engine as engine_mod
    from mail_core.db.session import get_session_factory
    from mail_core.providers.base import RemoteFolder, RemoteMessageMeta
    from mail_core.providers.stub_memory import MemoryProvider
    from mail_core.sync import sync_account_folders, sync_folder_delta, sync_folder_metadata

    Session = get_session_factory()
    provider = MemoryProvider(
        folders=[RemoteFolder("INBOX", "INBOX", "inbox")],
        page_size=10,
    )
    baseline_time = datetime.now(timezone.utc) - timedelta(minutes=5)
    provider.seed(
        "INBOX",
        [
            RemoteMessageMeta(
                "baseline-1",
                "Baseline",
                "a@example.com",
                "A",
                baseline_time,
                False,
                False,
                uid=1,
            )
        ],
    )
    originals = (engine_mod.build_provider, delta_mod.build_provider)

    def _build(account, store=None, traffic_class=None):
        return provider

    engine_mod.build_provider = _build
    delta_mod.build_provider = _build
    manager = None
    try:
        with Session() as session:
            acc = Account(
                id=uuid.uuid4(),
                email=f"idle-catchup-{uuid.uuid4().hex[:8]}@example.com",
                provider="imap",
                credential_ref="ref",
                sync_enabled=True,
                config={},
            )
            session.add(acc)
            session.commit()
            account_id = acc.id

        store = object()
        assert sync_account_folders(account_id, worker_id="w", store=store, execution_origin="foreground")["status"] == "ok"
        with Session() as session:
            folder_id = session.scalar(select(Folder.id).where(Folder.account_id == account_id))
        assert folder_id is not None
        assert sync_folder_metadata(account_id, folder_id, worker_id="w", store=store, execution_origin="foreground")["exhausted"]

        arrival = datetime.now(timezone.utc) - timedelta(seconds=1)
        provider.append_message(
            "INBOX",
            RemoteMessageMeta(
                "late-2",
                "Arrived while disconnected",
                "b@example.com",
                "B",
                arrival,
                False,
                False,
                uid=2,
            ),
        )

        manager = _manager(Session, lambda account, folder_row: _FakeSession())
        manager.start()
        assert _wait_until(
            lambda: len(_delta_jobs_snapshot(Session, account_id, folder_id)) == 1
        ), "catch-up delta was not enqueued after the idle account connected"

        result = sync_folder_delta(account_id, folder_id, worker_id="w", store=store, max_pages=5, execution_origin="foreground")
        assert result["status"] == "ok"
        with Session() as session:
            late = session.scalar(
                select(Message).where(
                    Message.account_id == account_id,
                    Message.remote_id == "late-2",
                )
            )
            assert late is not None, "mail arrived without an IDLE session was not ingested"
            assert late.sort_time == arrival
    finally:
        if manager is not None:
            manager.stop()
        engine_mod.build_provider, delta_mod.build_provider = originals


@db_only
def test_ac006_credential_change_rebuilds_session():
    """AC-006 (test f004): credential fingerprint change closes the old
    session and establishes a new one."""
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, _folder = _seed_idle_account(session)
        acc_id = acc.id
        session.commit()

    built: list[_FakeSession] = []

    def factory(account, folder_row):
        fake = _FakeSession()
        built.append(fake)
        return fake

    manager = _manager(Session, factory)
    manager.start()
    try:
        assert _wait_until(lambda: manager.held_account_ids() == {acc_id})
        with Session() as session:
            row = session.get(Account, acc_id)
            row.credential_ref = f"ref-rotated-{uuid.uuid4().hex[:6]}"
            session.commit()
        assert _wait_until(lambda: len(built) >= 2), "session not rebuilt after credential change"
        assert built[0].closed is True
        assert _wait_until(lambda: manager.held_account_ids() == {acc_id})
    finally:
        manager.stop()


@db_only
def test_ac006_paused_inbox_closes_session_and_disable_recovers():
    """AC-006 (test f004): paused inbox closes the session; disabling
    then re-enabling the account rebuilds it."""
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_idle_account(session)
        acc_id, folder_id = acc.id, folder.id
        session.commit()

    fake = _FakeSession()
    manager = _manager(Session, lambda account, folder_row: fake)
    manager.start()
    try:
        assert _wait_until(lambda: manager.held_account_ids() == {acc_id})
        with Session() as session:
            row = session.get(Folder, folder_id)
            row.remote_state = FolderRemoteState.MISSING.value
            session.commit()
        assert _wait_until(lambda: fake.closed is True)
        assert manager.held_account_ids() == set()

        with Session() as session:
            row = session.get(Folder, folder_id)
            row.remote_state = FolderRemoteState.ACTIVE.value
            acc_row = session.get(Account, acc_id)
            acc_row.sync_enabled = False
            session.commit()
        assert manager.held_account_ids() == set()
        with Session() as session:
            acc_row = session.get(Account, acc_id)
            acc_row.sync_enabled = True
            session.commit()
        assert _wait_until(lambda: manager.held_account_ids() == {acc_id})
    finally:
        manager.stop()


@db_only
def test_ac005_held_accounts_skip_inbox_polling():
    """AC-005 (test f003): the t057 scheduler skips IDLE-held accounts
    and resumes polling them once they no longer hold a seat."""
    from mail_core.db.session import get_session_factory
    from mail_core.worker.main import schedule_periodic_inbox_sync

    Session = get_session_factory()
    with Session() as session:
        acc, folder = _seed_idle_account(session, checkpoint_seconds_ago=99999.0)
        acc_id, folder_id = acc.id, folder.id
        session.commit()

    with Session() as session:
        enqueued = schedule_periodic_inbox_sync(
            session, idle_held_account_ids={acc_id}, now=datetime.now(timezone.utc)
        )
        session.commit()
        assert enqueued == 0
    with Session() as session:
        enqueued = schedule_periodic_inbox_sync(
            session, idle_held_account_ids=set(), now=datetime.now(timezone.utc)
        )
        session.commit()
        assert enqueued == 1
        job = session.scalar(
            select(WorkerJob).where(
                WorkerJob.dedupe_key == f"delta:{acc_id}:{folder_id}"
            )
        )
        assert job is not None


@db_only
def test_ac007_repeated_failures_degrade_without_poisoning_account():
    from mail_core.db.session import get_session_factory

    Session = get_session_factory()
    with Session() as session:
        acc, _folder = _seed_idle_account(session)
        acc_id = acc.id
        session.commit()

    attempts = {"count": 0}

    def factory(account, folder_row):
        attempts["count"] += 1
        raise ConnectionError("server unreachable")

    manager = _manager(Session, factory)
    manager.start()
    try:
        assert _wait_until(lambda: manager.snapshot().get(acc_id) in ("backoff", "fallback"))
        with Session() as session:
            row = session.get(Account, acc_id)
            assert row.credential_state == "valid" and row.connectivity_state == "connected"
    finally:
        manager.stop()
