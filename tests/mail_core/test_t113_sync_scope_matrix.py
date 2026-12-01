"""t113: the view-sync scope matrix (task AC-001/AC-002/AC-003/AC-010).

Every rule is asserted directly on resolver output: which accounts/folders are
in scope, foreground vs background class, and the explicit zero-target reason.
"""

from __future__ import annotations

import os
import uuid

import pytest

from mail_core.db.session import get_session_factory
from mail_core.mail.application.sync_scope import canonical_scope, resolve_intent_targets
from mail_core.mail.domain.enums import FolderRemoteState
from mail_core.mail.domain.folder_views import CONTAINER, VIEW
from mail_core.mail.storage.models import Account, AccountGroup, Folder, SyncCheckpoint

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _folder(session, account_id, *, remote_id, role, name=None, kind=CONTAINER, selectable=True, state="active"):
    folder = Folder(
        account_id=account_id,
        remote_id=remote_id,
        name=name or remote_id,
        role=role,
        kind=kind,
        selectable=selectable,
        remote_state=state,
    )
    session.add(folder)
    session.flush()
    return folder


def _account(session, *, enabled=True, group_id=None):
    account = Account(
        id=uuid.uuid4(),
        email=f"matrix-{uuid.uuid4().hex[:8]}@example.test",
        provider="imap",
        sync_enabled=enabled,
        group_id=group_id,
    )
    session.add(account)
    session.flush()
    return account


def _baseline(session, account_id, folder_id):
    session.add(
        SyncCheckpoint(account_id=account_id, folder_id=folder_id, full_scan_complete=True)
    )


@pytest.fixture()
def world():
    Session = get_session_factory()
    with Session() as session:
        group = AccountGroup(name=f"matrix-{uuid.uuid4().hex[:6]}", sort_order=0)
        session.add(group)
        session.flush()
        a1 = _account(session, group_id=group.id)
        a2 = _account(session, group_id=group.id)
        a3 = _account(session)
        disabled = _account(session, enabled=False)
        ids = {"group": group.id, "a1": a1.id, "a2": a2.id, "a3": a3.id, "disabled": disabled.id}
        for key in ("a1", "a2", "a3", "disabled"):
            aid = ids[key]
            folders = {}
            for role, remote, kind, selectable, state in (
                ("inbox", "INBOX", CONTAINER, True, "active"),
                ("sent", f"{key}-Sent-A", CONTAINER, True, "active"),
                ("sent", f"{key}-Sent-B", CONTAINER, True, "active"),
                ("drafts", f"{key}-Drafts", CONTAINER, True, "active"),
                ("trash", f"{key}-Trash", CONTAINER, True, "active"),
                ("junk", f"{key}-Junk", CONTAINER, True, "active"),
                ("important", f"{key}-Important", VIEW, True, "active"),
                (None, f"{key}-Structure", CONTAINER, False, "active"),
                (None, f"{key}-Gone", CONTAINER, True, "missing"),
            ):
                folders.setdefault(role, []).append(
                    _folder(
                        session,
                        aid,
                        remote_id=remote,
                        role=role,
                        kind=kind,
                        selectable=selectable,
                        state=state,
                    ).id
                )
            for folder_id in folders["inbox"] + folders["sent"]:
                _baseline(session, aid, folder_id)
            ids[f"{key}_folders"] = folders
        session.commit()
        return ids


def _resolve(session, scope):
    return resolve_intent_targets(session, canonical_scope(scope))


def test_all_inbox_and_unread_resolve_to_every_enabled_account_inbox(world):
    Session = get_session_factory()
    with Session() as session:
        for role in ("inbox", "unread"):
            targets, reason = _resolve(session, {"kind": "all", "folder_role": role})
            assert reason is None
            assert {t.account_id for t in targets} == {world["a1"], world["a2"], world["a3"]}
            assert all(t.folder_role == "inbox" and t.priority_class == "foreground" for t in targets)
            assert world["disabled"] not in {t.account_id for t in targets}


def test_all_role_resolves_to_every_alias_folder(world):
    Session = get_session_factory()
    with Session() as session:
        targets, reason = _resolve(session, {"kind": "all", "folder_role": "sent"})
        assert reason is None
        assert {t.folder_id for t in targets} == {
            world["a1_folders"]["sent"][0],
            world["a1_folders"]["sent"][1],
            world["a2_folders"]["sent"][0],
            world["a2_folders"]["sent"][1],
            world["a3_folders"]["sent"][0],
            world["a3_folders"]["sent"][1],
        }
        assert all(t.priority_class == "foreground" for t in targets)


def test_group_role_only_covers_group_accounts(world):
    Session = get_session_factory()
    with Session() as session:
        targets, reason = _resolve(
            session, {"kind": "group", "group_id": str(world["group"]), "folder_role": "drafts"}
        )
        assert reason is None
        assert {t.account_id for t in targets} == {world["a1"], world["a2"]}
        assert {t.folder_id for t in targets} == {
            world["a1_folders"]["drafts"][0],
            world["a2_folders"]["drafts"][0],
        }


def test_account_role_and_folder_view_are_exact(world):
    Session = get_session_factory()
    with Session() as session:
        targets, _ = _resolve(
            session, {"kind": "account", "account_id": str(world["a1"]), "folder_role": "sent"}
        )
        assert {t.folder_id for t in targets} == set(world["a1_folders"]["sent"])

        exact = world["a2_folders"]["sent"][1]
        targets, reason = _resolve(session, {"kind": "folder", "folder_id": str(exact)})
        assert reason is None
        assert [t.folder_id for t in targets] == [exact]


def test_derived_view_unselectable_vanished_and_disabled_zero_targets(world):
    Session = get_session_factory()
    with Session() as session:
        cases = [
            ("important", 0, "derived_view"),
            (None, 1, "folder_deleted"),
        ]
        for role, index, expected in cases:
            folder_id = world["a1_folders"][role][index]
            targets, reason = _resolve(session, {"kind": "folder", "folder_id": str(folder_id)})
            assert targets == [] and reason == expected

        # Non-selectable structural node (active).
        Session2 = get_session_factory()
        with Session2() as s2:
            structure = _folder(
                s2, world["a1"], remote_id="Structure-2", role=None, selectable=False
            )
            s2.commit()
            structure_id = structure.id
        with Session2() as s2:
            targets, reason = _resolve(s2, {"kind": "folder", "folder_id": str(structure_id)})
            assert targets == [] and reason == "folder_not_selectable"

        targets, reason = _resolve(
            session, {"kind": "account", "account_id": str(world["disabled"])}
        )
        assert targets == [] and reason == "account_sync_disabled"


@pytest.mark.parametrize("role", ["inbox", "unread", "sent", "drafts", "trash", "junk"])
@pytest.mark.parametrize("scope_kind", ["all", "account", "group"])
def test_six_category_matrix_for_all_account_and_group(world, role, scope_kind):
    Session = get_session_factory()
    if scope_kind == "all":
        scope = {"kind": "all", "folder_role": role}
        account_keys = ["a1", "a2", "a3"]
    elif scope_kind == "account":
        scope = {"kind": "account", "account_id": str(world["a1"]), "folder_role": role}
        account_keys = ["a1"]
    else:
        scope = {"kind": "group", "group_id": str(world["group"]), "folder_role": role}
        account_keys = ["a1", "a2"]
    folder_key = "inbox" if role in ("inbox", "unread") else role
    with Session() as session:
        targets, reason = _resolve(session, scope)
    assert reason is None
    assert {t.account_id for t in targets} == {world[key] for key in account_keys}
    assert {t.folder_id for t in targets} == {
        folder_id
        for key in account_keys
        for folder_id in world[f"{key}_folders"][folder_key]
    }
    assert all(t.priority_class == "foreground" for t in targets)


def test_missing_account_or_group_is_lookup_error(world):
    Session = get_session_factory()
    with Session() as session:
        with pytest.raises(LookupError):
            _resolve(session, {"kind": "account", "account_id": str(uuid.uuid4())})
        with pytest.raises(LookupError):
            _resolve(session, {"kind": "group", "group_id": str(uuid.uuid4())})
