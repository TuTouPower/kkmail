"""Explicit derived/unselectable/vanished folders resolve to zero targets.

A Gmail aggregate label is a read-only derived view (``kind=view``) and a
``\\Noselect`` structure node is a paused container; both must resolve to an
empty target set with an explicit reason, never a raw 422/500 or a broadened
account sync.
"""

from __future__ import annotations

import os
import uuid

import pytest

from mail_core.db.session import get_session_factory
from mail_core.mail.application.sync_scope import canonical_scope, resolve_intent_targets
from mail_core.mail.domain.enums import FolderRemoteState
from mail_core.mail.domain.folder_views import CONTAINER, VIEW
from mail_core.mail.storage.models import Account, Folder

pytestmark = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _seed(Session) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    account_id = uuid.uuid4()
    inbox_id = uuid.uuid4()
    important_id = uuid.uuid4()
    noselect_id = uuid.uuid4()
    with Session() as session:
        session.add(
            Account(id=account_id, email="virtuals@example.test", provider="imap", sync_enabled=True)
        )
        session.add_all(
            [
                Folder(
                    id=inbox_id,
                    account_id=account_id,
                    remote_id="INBOX",
                    name="INBOX",
                    role="inbox",
                    kind=CONTAINER,
                    remote_state=FolderRemoteState.ACTIVE.value,
                ),
                Folder(
                    id=important_id,
                    account_id=account_id,
                    remote_id="[Gmail]/Important",
                    name="Important",
                    role="important",
                    kind=VIEW,
                    remote_state=FolderRemoteState.ACTIVE.value,
                ),
                Folder(
                    id=noselect_id,
                    account_id=account_id,
                    remote_id="[Gmail]",
                    name="[Gmail]",
                    role=None,
                    kind=CONTAINER,
                    selectable=False,
                    remote_state=FolderRemoteState.ACTIVE.value,
                ),
            ]
        )
        session.commit()
    return account_id, inbox_id, important_id, noselect_id


def test_derived_view_resolves_to_zero_targets_with_reason():
    Session = get_session_factory()
    _account_id, _inbox_id, important_id, _noselect_id = _seed(Session)
    with Session() as session:
        targets, reason = resolve_intent_targets(
            session, canonical_scope({"kind": "folder", "folder_id": str(important_id)})
        )
    assert targets == []
    assert reason == "derived_view"


def test_unselectable_structure_node_resolves_to_zero_targets_with_reason():
    Session = get_session_factory()
    _account_id, _inbox_id, _important_id, noselect_id = _seed(Session)
    with Session() as session:
        targets, reason = resolve_intent_targets(
            session, canonical_scope({"kind": "folder", "folder_id": str(noselect_id)})
        )
    assert targets == []
    assert reason == "folder_not_selectable"


def test_vanished_folder_resolves_to_zero_targets_with_reason():
    Session = get_session_factory()
    _account_id, _inbox_id, _important_id, noselect_id = _seed(Session)
    with Session() as session:
        folder = session.get(Folder, noselect_id)
        folder.remote_state = FolderRemoteState.MISSING.value
        session.commit()
    with Session() as session:
        targets, reason = resolve_intent_targets(
            session, canonical_scope({"kind": "folder", "folder_id": str(noselect_id)})
        )
    assert targets == []
    assert reason == "folder_deleted"


def test_sync_disabled_account_resolves_to_zero_targets_with_reason():
    Session = get_session_factory()
    account_id, _inbox_id, _important_id, _noselect_id = _seed(Session)
    with Session() as session:
        account = session.get(Account, account_id)
        account.sync_enabled = False
        session.commit()
    with Session() as session:
        targets, reason = resolve_intent_targets(
            session, canonical_scope({"kind": "account", "account_id": str(account_id)})
        )
    assert targets == []
    assert reason == "account_sync_disabled"


def test_syncable_inbox_resolves_to_a_delta_target():
    Session = get_session_factory()
    _account_id, inbox_id, _important_id, _noselect_id = _seed(Session)
    with Session() as session:
        targets, reason = resolve_intent_targets(
            session, canonical_scope({"kind": "folder", "folder_id": str(inbox_id)})
        )
    assert reason is None
    assert len(targets) == 1
    assert targets[0].folder_id == inbox_id
