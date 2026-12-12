"""Clean-slate account-level patrol failure settlement, session reuse, and transaction boundaries."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text

from mail_core.db.session import get_session_factory
from mail_core.mail.domain.enums import (
    ConnectivityState,
    CredentialState,
    FolderRemoteState,
    SyncActivity,
)
from mail_core.mail.storage.models import Account, Folder, SyncCheckpoint
from mail_core.providers.base import FolderStatus
from mail_core.providers.http import PermanentAuthError
from mail_core.sync.patrol import (



    PATROL_COOLDOWN_S,
    PatrolConfig,
    _is_account_in_cooldown,
    _set_account_cooldown,
    reset_patrol_cooldowns,
    schedule_folder_status_patrol,
)

class _PatrolSnap:
    def __init__(self, payload):
        self.last_status = payload.get("status") if payload else None
        raw_at = payload.get("last_probe_at") if payload else None
        self.last_probe_at = datetime.fromisoformat(str(raw_at)) if raw_at else None
        self.last_probe_failures = int(payload.get("last_probe_failures") or 0) if payload else 0


def _fps(session, folder_id):
    folder = session.get(Folder, folder_id)
    if folder is None:
        return None
    payload = folder.last_patrol_status if isinstance(folder.last_patrol_status, dict) else None
    return _PatrolSnap(payload) if payload is not None else None


_PG_SKIP = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


@pytest.fixture(autouse=True)
def _clean_patrol_cooldowns():
    reset_patrol_cooldowns()
    yield
    reset_patrol_cooldowns()


def _patrol_cfg(*, interval_s: float = 0.0) -> PatrolConfig:
    return PatrolConfig(enabled=True, interval_s=interval_s, max_probes=200, max_unprobed_s=0.0)


def _seed_account(
    session,
    *,
    roles: tuple[str, ...] = ("sent", "trash", "archive"),
    config: dict | None = None,
    credential_ref: str | None = "ref-ok",
) -> tuple[Account, dict[str, Folder]]:
    acc = Account(
        id=uuid.uuid4(),
        email=f"t097-{uuid.uuid4().hex[:8]}@example.test",
        provider="imap",
        credential_ref=credential_ref,
        sync_enabled=True,
        connectivity_state=ConnectivityState.CONNECTED.value,
        credential_state=CredentialState.VALID.value,
        sync_activity=SyncActivity.IDLE.value,
        config=dict(config or {}),
    )
    session.add(acc)
    session.flush()
    folders: dict[str, Folder] = {}
    for role in roles:
        folder = Folder(
            id=uuid.uuid4(),
            account_id=acc.id,
            remote_id=f"{role.upper()}-{uuid.uuid4().hex[:6]}",
            name=role.title(),
            role=role,
            remote_state=FolderRemoteState.ACTIVE.value,
        )
        session.add(folder)
        session.flush()
        session.add(SyncCheckpoint(account_id=acc.id, folder_id=folder.id, cursor={"modseq": 1}, full_scan_complete=True))
        folders[role] = folder
    session.flush()
    return acc, folders


@_PG_SKIP
def test_ac001_build_failure_settles_once_per_account_with_zero_folder_writes():
    Session = get_session_factory()
    with Session() as session:
        bad, bad_folders = _seed_account(session, credential_ref=None)
        good, _good_folders = _seed_account(session, roles=("sent",))
        bad_id, good_id = bad.id, good.id
        bad_folder_ids = [f.id for f in bad_folders.values()]
        session.commit()

    build_calls: list[uuid.UUID] = []

    class _HealthyProvider:
        def probe_folder_status(self, _remote_id: str):
            return FolderStatus(messages=1, uidnext=2, unseen=0, highestmodseq=1)

    def _factory(account: Account):
        build_calls.append(account.id)
        if account.id == bad_id:
            raise ValueError("imap account missing credential_ref")
        return _HealthyProvider()

    now = datetime.now(timezone.utc)
    with Session() as session:
        res = schedule_folder_status_patrol(session, config=_patrol_cfg(), provider_factory=_factory, now=now)
        session.commit()

    assert build_calls.count(bad_id) == 1
    assert res.failed == 1
    assert res.probed == 1

    with Session() as session:
        fps_rows = list([f for f in session.scalars(select(Folder).where(Folder.id.in_(bad_folder_ids))).all() if f.last_patrol_status])
        assert fps_rows == []
        assert _is_account_in_cooldown(bad_id, now) is True
        assert _is_account_in_cooldown(good_id, now) is False
        bad_row = session.get(Account, bad_id)
        assert "patrol_cooldown_until" not in (bad_row.config or {})
        assert bad_row.credential_state == CredentialState.VALID.value

    build_calls.clear()
    with Session() as session:
        res2 = schedule_folder_status_patrol(session, config=_patrol_cfg(), provider_factory=_factory, now=now + timedelta(seconds=30))
        session.commit()
    assert build_calls.count(bad_id) == 0
    assert res2.skipped_not_due >= 3
    assert res2.failed == 0


@_PG_SKIP
def test_ac001_build_auth_failure_invalidates_credential_once():
    Session = get_session_factory()
    with Session() as session:
        acc, folders = _seed_account(session)
        acc_id = acc.id
        folder_ids = [f.id for f in folders.values()]
        session.commit()

    builds: list[int] = []

    def _factory(_account: Account):
        builds.append(1)
        raise PermanentAuthError("535 authentication failed")

    now = datetime.now(timezone.utc)
    with Session() as session:
        res = schedule_folder_status_patrol(session, config=_patrol_cfg(), provider_factory=_factory, now=now)
        session.commit()

    assert len(builds) == 1
    assert res.failed == 1
    assert res.probed == 0
    with Session() as session:
        row = session.get(Account, acc_id)
        assert row.credential_state == CredentialState.INVALID.value
        assert row.sync_enabled is False
        assert [f for f in session.scalars(select(Folder).where(Folder.id.in_(folder_ids))).all() if f.last_patrol_status] == []
        assert _is_account_in_cooldown(acc_id, now) is True


@_PG_SKIP
def test_ac002_probe_transport_fault_records_only_the_probed_folder():
    Session = get_session_factory()
    t0 = datetime(2026, 11, 20, 8, 0, tzinfo=timezone.utc)
    with Session() as session:
        acc, folders = _seed_account(session)
        acc_id = acc.id
        probed_id = folders["sent"].id
        sibling_existing_id = folders["trash"].id
        sibling_missing_id = folders["archive"].id
        session.get(Folder, sibling_existing_id).last_patrol_status = {
            "status": {"messages": 7},
            "last_probe_at": (t0).isoformat() if t0 else None,
            "last_probe_failures": 3,
        }
        session.commit()

    probe_calls: list[str] = []

    class _TransportDownProvider:
        def probe_folder_status(self, remote_id: str):
            probe_calls.append(remote_id)
            raise ConnectionError("network unreachable")

    now = datetime.now(timezone.utc)
    with Session() as session:
        res = schedule_folder_status_patrol(session, config=_patrol_cfg(), provider_factory=lambda _a: _TransportDownProvider(), now=now)
        session.commit()

    assert res.failed == 1
    assert len(probe_calls) == 1
    with Session() as session:
        recorded = [fid for fid in (probed_id, sibling_missing_id) if _fps(session, fid) is not None]
        assert len(recorded) == 1
        hit = _fps(session, recorded[0])
        assert hit is not None and hit.last_probe_at == now and hit.last_probe_failures == 1
        sibling = _fps(session, sibling_existing_id)
        assert sibling is not None and sibling.last_probe_at == t0 and sibling.last_probe_failures == 3
        row = session.get(Account, acc_id)
        assert row.connectivity_state == ConnectivityState.CONNECTED.value
        assert row.credential_state == CredentialState.VALID.value
        assert _is_account_in_cooldown(acc_id, now) is True


@_PG_SKIP
def test_ac003_active_cooldown_skips_with_zero_probes_and_zero_folder_writes():
    Session = get_session_factory()
    now = datetime.now(timezone.utc)
    with Session() as session:
        acc, folders = _seed_account(session)
        acc_id = acc.id
        folder_ids = [f.id for f in folders.values()]
        session.commit()

    _set_account_cooldown(acc_id, now)
    probe_calls: list[str] = []

    class _RecorderProvider:
        def probe_folder_status(self, remote_id: str):
            probe_calls.append(remote_id)
            return FolderStatus(messages=1, uidnext=2, unseen=0, highestmodseq=1)

    with Session() as session:
        res = schedule_folder_status_patrol(session, config=_patrol_cfg(), provider_factory=lambda _a: _RecorderProvider(), now=now + timedelta(seconds=60))
        session.commit()

    assert probe_calls == []
    assert res.probed == 0 and res.failed == 0 and res.skipped_not_due >= 3
    with Session() as session:
        assert [f for f in session.scalars(select(Folder).where(Folder.id.in_(folder_ids))).all() if f.last_patrol_status] == []


@_PG_SKIP
def test_ac005_build_and_probe_run_outside_transactions_and_reuse_session():
    Session = get_session_factory()
    now0 = datetime.now(timezone.utc)
    with Session() as session:
        acc, _folders = _seed_account(session, roles=("sent", "trash"), config={"outbound_proxy": "socks5://127.0.0.1:1080"})
        acc_id = acc.id
        session.commit()

    observed: dict[str, object] = {"open_sessions": 0, "close_sessions": 0}

    with Session() as patrol:
        def _factory(_account: Account):
            observed["build_in_tx"] = patrol.in_transaction()
            with Session() as other:
                idle_in_tx = other.scalar(
                    text("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid() AND state = 'idle in transaction'")
                )
                observed["idle_in_tx_at_build"] = int(idle_in_tx or 0)
                row = other.get(Account, acc_id)
                row.config = {**(row.config or {}), "concurrent_fg_key": "keep-me"}
                other.commit()

            class _Provider:
                def open_session(self):
                    observed["open_sessions"] = int(observed["open_sessions"]) + 1

                def close_session(self):
                    observed["close_sessions"] = int(observed["close_sessions"]) + 1

                def probe_folder_status(self, _remote_id: str):
                    observed["probe_in_tx"] = patrol.in_transaction()
                    return FolderStatus(messages=1, uidnext=2, unseen=0, highestmodseq=1)

            return _Provider()

        res = schedule_folder_status_patrol(patrol, config=_patrol_cfg(), provider_factory=_factory, now=now0)
        patrol.commit()

    assert res.probed == 2 and res.failed == 0
    assert observed == {
        "build_in_tx": False,
        "idle_in_tx_at_build": 0,
        "probe_in_tx": False,
        "open_sessions": 1,
        "close_sessions": 1,
    }
    with Session() as session:
        row = session.get(Account, acc_id)
        assert row.config["concurrent_fg_key"] == "keep-me"
        assert row.config["outbound_proxy"] == "socks5://127.0.0.1:1080"
        assert "patrol_cooldown_until" not in (row.config or {})
