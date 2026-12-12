"""Scope resolution and plan creation against the real PostgreSQL schema (t113)."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import select

from mail_core.db.session import get_session_factory
from mail_core.mail.application.sync_plans import create_sync_plan
from mail_core.mail.application.sync_scope import canonical_scope, resolve_intent_targets
from mail_core.mail.storage.models import Account, Folder, SyncCheckpoint

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _seed_accounts(Session, n: int, *, baseline: bool = True):
    ids = []
    with Session() as session:
        for i in range(n):
            aid = uuid.uuid4()
            fid = uuid.uuid4()
            session.add(
                Account(
                    id=aid,
                    email=f"s3-{i}-{uuid.uuid4().hex[:6]}@example.test",
                    provider="imap",
                    sync_enabled=True,
                )
            )
            session.add(
                Folder(
                    id=fid,
                    account_id=aid,
                    remote_id="INBOX",
                    name="INBOX",
                    role="inbox",
                    remote_state="active",
                )
            )
            session.flush()
            if baseline:
                session.add(
                    SyncCheckpoint(
                        account_id=aid,
                        folder_id=fid,
                        cursor={"modseq": 0},
                        full_scan_complete=True,
                    )
                )
            ids.append((aid, fid))
        session.commit()
    return ids


def test_inbox_view_resolves_to_each_enabled_account_inbox():
    Session = get_session_factory()
    seeded = _seed_accounts(Session, 3)
    with Session() as session:
        targets, reason = resolve_intent_targets(session, canonical_scope({"kind": "all", "folder_role": "inbox"}))
    assert reason is None
    assert {t.account_id for t in targets} == {aid for aid, _fid in seeded}
    assert {t.folder_id for t in targets} == {fid for _aid, fid in seeded}
    assert all(t.kind == "delta" and t.priority_class == "foreground" for t in targets)


def test_inbox_view_without_baseline_resolves_metadata_targets_not_discovery():
    Session = get_session_factory()
    _seed_accounts(Session, 2, baseline=False)
    with Session() as session:
        targets, reason = resolve_intent_targets(session, canonical_scope({"kind": "all", "folder_role": "inbox"}))
    assert reason is None
    assert targets
    assert all(t.kind == "metadata" and t.folder_id is not None for t in targets)


def test_view_intent_never_creates_background_targets():
    Session = get_session_factory()
    accounts = _seed_accounts(Session, 2)
    with Session() as session:
        for index, (account_id, _inbox_id) in enumerate(accounts):
            session.add(
                Folder(
                    account_id=account_id,
                    remote_id=f"Sent-{index}",
                    name="Sent",
                    role="sent",
                    remote_state="active",
                )
            )
        session.commit()
    with Session() as session:
        targets, _reason = resolve_intent_targets(
            session, canonical_scope({"kind": "all", "folder_role": "sent"})
        )
    assert len(targets) == 2
    assert all(t.priority_class == "foreground" for t in targets)


def test_maintenance_plan_is_one_plan_with_foreground_inbox_and_background_siblings():
    Session = get_session_factory()
    aid, inbox_id = _seed_accounts(Session, 1)[0]
    with Session() as session:
        sibling = Folder(
            account_id=aid,
            remote_id="Sent",
            name="Sent",
            role="sent",
            remote_state="active",
        )
        session.add(sibling)
        session.commit()
        sibling_id = sibling.id

    with Session() as session:
        plan, created = create_sync_plan(
            session,
            client_request_id=f"maint-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "maintenance_account", "account_id": str(aid)},
        )
        session.commit()
        assert created is True
        assert plan.priority_class == "maintenance"
        plan_id = plan.id

    with Session() as session:
        from mail_core.mail.application.sync_plans import get_sync_plan_tracker

        _plan = get_sync_plan_tracker().get_plan(plan_id)
        assert _plan is not None
        plans = [_plan]
        assert [p.id for p in plans] == [plan_id]
        targets = list(_plan.targets)
        by_folder = {t.folder_id: t for t in targets}
        assert by_folder[inbox_id].priority_class == "foreground"
        assert by_folder[sibling_id].priority_class == "background"
        discovery = [t for t in targets if t.kind == "discovery"]
        assert len(discovery) == 1
        assert discovery[0].priority_class == "background"


def test_same_client_request_id_is_idempotent_and_different_intent_conflicts():
    Session = get_session_factory()
    aid, _fid = _seed_accounts(Session, 1)[0]
    scope = {"kind": "account", "account_id": str(aid)}
    with Session() as session:
        first, created = create_sync_plan(
            session, client_request_id="same-id", trigger="manual", scope=scope
        )
        session.commit()
        assert created is True
        first_id = first.id
    with Session() as session:
        again, created = create_sync_plan(
            session, client_request_id="same-id", trigger="manual", scope=scope
        )
        session.commit()
        assert created is False
        assert again.id == first_id
    with Session() as session:
        with pytest.raises(ValueError, match="client_request_id_conflict"):
            create_sync_plan(
                session,
                client_request_id="same-id",
                trigger="focus",
                scope=scope,
            )
        session.rollback()
