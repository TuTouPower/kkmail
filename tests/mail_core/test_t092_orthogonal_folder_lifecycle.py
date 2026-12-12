"""Tests for t092 AC-001/AC-002/AC-003: orthogonal Folder state, IMAP roles, and system folder rebinding."""

from __future__ import annotations
from mail_core.realtime.dispatcher import get_dispatcher
from mail_core.sync.coordinator import get_coordinator_pool

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, delete, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from mail_core.db.baseline import CURRENT_HEAD_REVISION
from mail_core.db.session import get_session_factory
from mail_core.mail.application.queries import unified_inbox
from mail_core.mail.application.sync_plans import create_sync_plan
from mail_core.mail.domain.enums import ExecutionOrigin, FolderRemoteState, FolderRole, JobType
from mail_core.mail.domain.folder_views import CONTAINER, VIEW
from mail_core.mail.storage.models import Account, Folder, Message, MessageLocation, RemoteOperation, SyncCheckpoint
from mail_core.providers.base import RemoteFolder
from mail_core.providers.imap import ImapProvider, format_imap_remote_id, parse_imap_remote_id
from mail_core.sync import acquire_lease, apply_delta_page, engine, reconcile as reconcile_mod

ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = str(ROOT / "src/mail_core/db/alembic.ini")

pytestmark_db = pytest.mark.skipif(
    not os.environ.get("MAIL_CORE_DATABASE_URL"),
    reason="MAIL_CORE_DATABASE_URL not set",
)


def _alembic_config_for(url: str) -> Config:
    cfg = Config(ALEMBIC_INI)
    cfg.set_main_option("script_location", str(ROOT / "src/mail_core/db/alembic"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


class _FakeGmailImap:
    def __init__(self, lines: list[bytes] | None = None) -> None:
        self._lines = lines or [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasChildren \\Noselect) "/" "[Gmail]"',
            b'(\\HasNoChildren \\Important) "/" "[Gmail]/Important"',
            b'(\\HasNoChildren) "/" "[Gmail]/&kc2JgQ-"',
            b'(\\HasNoChildren \\Important) "/" "My Custom Priority"',
            b'(\\HasNoChildren \\Flagged) "/" "[Gmail]/Starred"',
            b'(\\HasNoChildren) "/" "[Gmail]/&XfJSoGYfaAc-"',
            b'(\\HasNoChildren \\All) "/" "[Gmail]/All Mail"',
            b'(\\HasNoChildren) "/" "[Gmail]/&YkBnCZCuTvY-"',
            b'(\\HasNoChildren) "/" "[Gmail]/Sent Mail"',
            b'(\\HasNoChildren) "/" "[Gmail]/&XfJT0ZCuTvY-"',
            b'(\\HasNoChildren) "/" "[Gmail]/Drafts"',
            b'(\\HasNoChildren) "/" "[Gmail]/&g0l6Pw-"',
            b'(\\HasNoChildren) "/" "[Gmail]/Spam"',
            b'(\\HasNoChildren) "/" "[Gmail]/&V4NXPpCuTvY-"',
            b'(\\HasNoChildren) "/" "[Gmail]/Bin"',
            b'(\\HasNoChildren) "/" "[Gmail]/Important Clients"',
            b'(\\HasNoChildren) "/" "[Gmail]/&kc2JgQhbW2I-"',
            b'(\\HasNoChildren) "/" "Sent Backup"',
        ]

    def list(self):
        return "OK", self._lines

    def logout(self):
        return "OK", []


def test_ac002_folder_role_enum_and_imap_important_and_prefix_mapping(monkeypatch):
    """AC-002: FolderRole includes flagged/important and IMAP resolves \\Important & [Gmail]/ names."""
    assert FolderRole.FLAGGED.value == "flagged"
    assert FolderRole.IMPORTANT.value == "important"

    provider = ImapProvider("imap.gmail.com", 993, "user@gmail.com", "pw", use_ssl=False)
    monkeypatch.setattr(provider, "_connect_with_permit", lambda: (_FakeGmailImap(), None))
    catalog = {rf.remote_id: rf for rf in provider.list_folder_catalog()}

    assert catalog["INBOX"].role == FolderRole.INBOX.value
    assert catalog["[Gmail]"].selectable is False
    assert catalog["[Gmail]/Important"].role == FolderRole.IMPORTANT.value
    assert catalog["[Gmail]/&kc2JgQ-"].role == FolderRole.IMPORTANT.value
    assert catalog["My Custom Priority"].role == FolderRole.IMPORTANT.value
    assert catalog["[Gmail]/Starred"].role == FolderRole.FLAGGED.value
    assert catalog["[Gmail]/&XfJSoGYfaAc-"].role == FolderRole.FLAGGED.value
    assert catalog["[Gmail]/All Mail"].role == FolderRole.ALL.value
    assert catalog["[Gmail]/&YkBnCZCuTvY-"].role == FolderRole.ALL.value
    assert catalog["[Gmail]/Sent Mail"].role == FolderRole.SENT.value
    assert catalog["[Gmail]/&XfJT0ZCuTvY-"].role == FolderRole.SENT.value
    assert catalog["[Gmail]/Drafts"].role == FolderRole.DRAFTS.value
    assert catalog["[Gmail]/&g0l6Pw-"].role == FolderRole.DRAFTS.value
    assert catalog["[Gmail]/Spam"].role == FolderRole.JUNK.value
    assert catalog["[Gmail]/&V4NXPpCuTvY-"].role == FolderRole.JUNK.value
    assert catalog["[Gmail]/Bin"].role == FolderRole.TRASH.value
    assert catalog["[Gmail]/Important Clients"].role == FolderRole.OTHER.value
    assert catalog["[Gmail]/&kc2JgQhbW2I-"].role == FolderRole.OTHER.value
    assert catalog["Sent Backup"].role == FolderRole.OTHER.value


@pytestmark_db
def test_ac002_imap_catalog_persists_roles_and_orthogonal_fields(monkeypatch):
    """AC-002: ImapProvider catalog sync persists roles, kind, and selectable into Postgres."""
    Session = get_session_factory()
    with Session() as session:
        acc = Account(
            email=f"imap-sync-{uuid.uuid4().hex[:8]}@gmail.com",
            provider="imap",
            config={"imap_host": "imap.gmail.com"},
            sync_enabled=True,
        )
        session.add(acc)
        session.commit()
        account_id = acc.id

    imap_lines = [
        b'(\\HasNoChildren) "/" "INBOX"',
        b'(\\HasChildren \\Noselect) "/" "[Gmail]"',
        b'(\\HasNoChildren \\Important) "/" "My Custom Priority"',
        b'(\\HasNoChildren) "/" "[Gmail]/&XfJSoGYfaAc-"',
        b'(\\HasNoChildren) "/" "[Gmail]/&g0l6Pw-"',
        b'(\\HasNoChildren) "/" "[Gmail]/&V4NXPpCuTvY-"',
        b'(\\HasNoChildren) "/" "[Gmail]/&kc2JgQhbW2I-"',
        b'(\\HasNoChildren) "/" "Sent Backup"',
    ]
    provider = ImapProvider("imap.gmail.com", 993, "imap-sync@gmail.com", "pw", use_ssl=False)
    monkeypatch.setattr(provider, "_connect_with_permit", lambda: (_FakeGmailImap(imap_lines), None))
    monkeypatch.setattr(engine, "build_provider", lambda *_a, **_k: provider)

    assert engine.sync_account_folders(account_id, worker_id="w-imap", store=object(), execution_origin=ExecutionOrigin.FOREGROUND)["status"] == "ok"

    with Session() as session:
        by_rid = {
            f.remote_id: f
            for f in session.scalars(select(Folder).where(Folder.account_id == account_id)).all()
        }
        assert by_rid["My Custom Priority"].role == FolderRole.IMPORTANT.value
        assert by_rid["My Custom Priority"].kind == VIEW
        assert by_rid["[Gmail]/&XfJSoGYfaAc-"].role == FolderRole.FLAGGED.value
        assert by_rid["[Gmail]/&XfJSoGYfaAc-"].kind == CONTAINER
        assert by_rid["[Gmail]/&g0l6Pw-"].role == FolderRole.DRAFTS.value
        assert by_rid["[Gmail]/&g0l6Pw-"].kind == CONTAINER
        assert by_rid["[Gmail]/&V4NXPpCuTvY-"].role == FolderRole.JUNK.value
        assert by_rid["[Gmail]/&V4NXPpCuTvY-"].kind == CONTAINER
        assert by_rid["[Gmail]/&kc2JgQhbW2I-"].role == FolderRole.OTHER.value
        assert by_rid["Sent Backup"].role == FolderRole.OTHER.value
        assert by_rid["[Gmail]"].selectable is False




@pytestmark_db
def test_ac003_rebind_patrol_delta_view_disappearance_and_revive(monkeypatch):
    """AC-003: system folders rebind 1-to-1 with delta resume; missing container/view converge & revive."""
    Session = get_session_factory()
    with Session() as session:
        account = Account(email=f"rebind-{uuid.uuid4().hex[:8]}@gmail.com", provider="imap", config={"imap_host": "imap.gmail.com"}, sync_enabled=True)
        session.add(account)
        session.commit()
        account_id = account.id

    zh_catalog = [
        RemoteFolder("INBOX", "INBOX", role="inbox", selectable=True),
        RemoteFolder("[Gmail]", "[Gmail]", role="other", selectable=False),
        RemoteFolder("[Gmail]/&XfJT0ZCuTvY-", "[Gmail]/已发邮件", role="sent", parent_remote_id="[Gmail]", selectable=True),
        RemoteFolder("[Gmail]/&YkBnCZCuTvY-", "[Gmail]/所有邮件", role="all", parent_remote_id="[Gmail]", selectable=True),
        RemoteFolder("[Gmail]/&kc2JgQ-", "[Gmail]/重要", role="important", parent_remote_id="[Gmail]", selectable=True),
        RemoteFolder("CustomTemp", "CustomTemp", role="other", selectable=True),
    ]
    en_omit_both_catalog = [
        RemoteFolder("INBOX", "INBOX", role="inbox", selectable=True),
        RemoteFolder("[Gmail]", "[Gmail]", role="other", selectable=False),
        RemoteFolder("[Gmail]/Sent Mail", "[Gmail]/Sent Mail", role="sent", parent_remote_id="[Gmail]", selectable=True),
        RemoteFolder("[Gmail]/Important", "[Gmail]/Important", role="important", parent_remote_id="[Gmail]", selectable=True),
    ]
    revived_catalog = en_omit_both_catalog + [
        RemoteFolder("CustomTemp", "CustomTemp", role="other", selectable=True),
        RemoteFolder("[Gmail]/&YkBnCZCuTvY-", "[Gmail]/所有邮件", role="all", parent_remote_id="[Gmail]", selectable=True),
    ]

    active_catalog = zh_catalog
    monkeypatch.setattr(engine, "build_provider", lambda *_a, **_k: SimpleNamespace(list_folder_catalog=lambda: active_catalog))
    assert engine.sync_account_folders(account_id, worker_id="w1", store=object(), execution_origin=ExecutionOrigin.FOREGROUND)["status"] == "ok"

    now = datetime.now(timezone.utc)
    with Session() as session:
        by_rid = {f.remote_id: f for f in session.scalars(select(Folder).where(Folder.account_id == account_id)).all()}
        sent_id = by_rid["[Gmail]/&XfJT0ZCuTvY-"].id
        all_id = by_rid["[Gmail]/&YkBnCZCuTvY-"].id
        imp_id = by_rid["[Gmail]/&kc2JgQ-"].id
        custom_id = by_rid["CustomTemp"].id
        session.add(SyncCheckpoint(account_id=account_id, folder_id=sent_id, cursor={"uid_next": 10}, uidvalidity=5, full_scan_complete=True))
        session.get(Folder, sent_id).last_patrol_status = {
            "status": None,
            "last_probe_at": now.isoformat(),
            "last_probe_failures": 0,
        }
        sent_msg = Message(account_id=account_id, remote_id=format_imap_remote_id("[Gmail]/&XfJT0ZCuTvY-", 5, 101), subject="Sent one", is_read=False)
        session.add(sent_msg)
        session.flush()
        session.add(MessageLocation(message_id=sent_msg.id, folder_id=sent_id, uid=101))
        stale_sent = Folder(account_id=account_id, remote_id="LegacySentMissing", name="LegacySentMissing", role="sent", kind=CONTAINER, selectable=True, remote_state="missing")
        sent_op = RemoteOperation(
            account_id=account_id,
            entity_key=f"msg:{sent_msg.remote_id}:read",
            op_type="mark_read",
            desired_state={"remote_id": sent_msg.remote_id, "folder_remote_id": "[Gmail]/&XfJT0ZCuTvY-", "is_read": True},
            status="pending",
        )
        session.add_all([stale_sent, sent_op])

        # A custom folder plan resolves to a live target; a derived Gmail view
        # resolves to zero targets with an explicit reason. A manually seeded
        # open target for the view exercises folder-vanish convergence.
        req_custom, _ = create_sync_plan(
            session,
            client_request_id=f"req-c-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "folder", "folder_id": str(custom_id)},
        )
        req_all_empty, _ = create_sync_plan(
            session,
            client_request_id=f"req-ve-{uuid.uuid4().hex}",
            trigger="manual",
            scope={"kind": "folder", "folder_id": str(all_id)},
        )
        assert req_all_empty.state == "complete"
        assert req_all_empty.zero_target_reason == "derived_view"
        from mail_core.mail.application.sync_plans import TrackedPlan, TrackedTarget, get_sync_plan_tracker

        _tracker = get_sync_plan_tracker()
        req_all_view = TrackedPlan(
            id=uuid.uuid4(),
            client_request_id=f"req-v-{uuid.uuid4().hex}",
            mode="delta",
            trigger="manual",
            priority_class="foreground",
            state="queued",
            intent={"scope": {"kind": "folder", "folder_id": str(all_id)}},
            created_at=now,
        )
        _view_target = TrackedTarget(
            id=uuid.uuid4(),
            plan_id=req_all_view.id,
            account_id=account_id,
            folder_id=all_id,
            folder_role="all",
            target_key=f"account:{account_id}:folder:{all_id}:role:all",
            kind="delta",
            priority_class="foreground",
            state="queued",
            requested_at=now,
            created_at=now,
        )
        req_all_view.targets.append(_view_target)
        _tracker._plans[req_all_view.id] = req_all_view
        _tracker._by_request[req_all_view.client_request_id] = req_all_view.id
        _tracker._targets[_view_target.id] = _view_target
        for _t in [t for t in get_coordinator_pool().snapshot() if t.account_id == account_id]:
            get_coordinator_pool().remove(_t)
        session.commit()
        sent_msg_id, sent_op_id, req_custom_id, req_all_view_id = sent_msg.id, sent_op.id, req_custom.id, req_all_view.id

    active_catalog = en_omit_both_catalog
    assert engine.sync_account_folders(account_id, worker_id="w2", store=object(), execution_origin=ExecutionOrigin.FOREGROUND)["status"] == "ok"

    with Session() as session:
        all_rows = session.scalars(select(Folder).where(Folder.account_id == account_id)).all()
        by_id = {f.id: f for f in all_rows}
        assert len([f for f in all_rows if f.role == "sent" and f.remote_state == "active"]) == 1
        assert by_id[sent_id].remote_id == "[Gmail]/Sent Mail" and by_id[sent_id].remote_state == "active"
        assert by_id[imp_id].remote_id == "[Gmail]/Important" and by_id[imp_id].remote_state == "active"
        assert by_id[custom_id].remote_state == "missing" and by_id[all_id].remote_state == "missing"
        assert session.get(Folder, sent_id).last_patrol_status is not None

        step2_jobs = [t for t in get_coordinator_pool().snapshot() if t.account_id == account_id]
        sent_job_types = [j.job_type for j in step2_jobs if str(sent_id) in (j.dedupe_key or "")]
        assert JobType.SYNC_FOLDER_DELTA.value in sent_job_types
        assert JobType.SYNC_FOLDER_METADATA.value not in sent_job_types

        _tracker = get_sync_plan_tracker()
        t_custom = _tracker.get_plan(req_custom_id).targets[0]
        t_all = _tracker.get_plan(req_all_view_id).targets[0]
        assert t_custom is not None and t_custom.state == "failed" and t_custom.error_code == "folder_deleted"
        assert t_all is not None and t_all.state == "failed" and t_all.error_code == "folder_deleted"

        expected_sent_rid = format_imap_remote_id("[Gmail]/Sent Mail", 5, 101)
        assert session.get(Message, sent_msg_id).remote_id == expected_sent_rid
        refreshed_op = session.get(RemoteOperation, sent_op_id)
        assert refreshed_op.entity_key == f"msg:{expected_sent_rid}:read"
        assert parse_imap_remote_id(refreshed_op.desired_state["remote_id"])[1] == "[Gmail]/Sent Mail"

    monkeypatch.setattr(reconcile_mod, "build_provider", lambda *_a, **_k: SimpleNamespace(reconcile=lambda _rid, _ids: []))
    assert reconcile_mod.reconcile_folder(account_id, sent_id, worker_id="w-rec")["deleted"] == 0

    with Session() as session:
        for _t in [t for t in get_coordinator_pool().snapshot() if t.account_id == account_id]:
            get_coordinator_pool().remove(_t)
        session.commit()

    active_catalog = revived_catalog
    assert engine.sync_account_folders(account_id, worker_id="w3", store=object(), execution_origin=ExecutionOrigin.FOREGROUND)["status"] == "ok"

    with Session() as session:
        assert session.get(Folder, custom_id).remote_state == "active"
        assert session.get(Folder, all_id).remote_state == "active"
        step3_jobs = [t for t in get_coordinator_pool().snapshot() if t.account_id == account_id]
        custom_jobs = [j for j in step3_jobs if str(custom_id) in (j.dedupe_key or "") or (j.payload or {}).get("folder_id") == str(custom_id)]
        all_jobs = [j for j in step3_jobs if str(all_id) in (j.dedupe_key or "") or (j.payload or {}).get("folder_id") == str(all_id)]
        assert any(j.job_type == JobType.SYNC_FOLDER_METADATA.value for j in custom_jobs)
        assert all_jobs == []


def _t109_account_with_folders(Session):
    session = Session()
    account = Account(email=f"t109-{uuid.uuid4().hex[:8]}@gmail.com", provider="imap")
    session.add(account)
    session.flush()
    inbox = Folder(
        account_id=account.id,
        remote_id="INBOX",
        name="INBOX",
        role="inbox",
        kind=CONTAINER,
        remote_state=FolderRemoteState.ACTIVE.value,
    )
    archive = Folder(
        account_id=account.id,
        remote_id="Archive",
        name="Archive",
        role="archive",
        kind=CONTAINER,
        remote_state=FolderRemoteState.ACTIVE.value,
    )
    important = Folder(
        account_id=account.id,
        remote_id="[Gmail]/Important",
        name="Important",
        role="important",
        kind=VIEW,
        remote_state=FolderRemoteState.ACTIVE.value,
    )
    all_mail = Folder(
        account_id=account.id,
        remote_id="[Gmail]/All Mail",
        name="All Mail",
        role="all",
        kind=VIEW,
        remote_state=FolderRemoteState.ACTIVE.value,
    )
    session.add_all([inbox, archive, important, all_mail])
    session.flush()
    return session, account, inbox, archive, important, all_mail


@pytestmark_db
def test_t109_delta_delete_removes_message_when_only_view_location_remains():
    pass
    from mail_core.providers.base import DeltaChange, DeltaPage
    from mail_core.sync import apply_delta_page

    Session = get_session_factory()
    session, account, inbox, _archive, important, all_mail = _t109_account_with_folders(Session)
    with session:
        message = Message(
            account_id=account.id,
            remote_id="t109-view-only",
            subject="View only",
            from_address="sender@example.test",
        )
        session.add(message)
        session.flush()
        session.add_all(
            [
                MessageLocation(message_id=message.id, folder_id=inbox.id, uid=1),
                MessageLocation(message_id=message.id, folder_id=important.id),
            ]
        )
        lease = acquire_lease(
            session,
            account_id=account.id,
            owner_id="w-t109-delta",
            ttl=timedelta(minutes=5),
        )
        apply_delta_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=DeltaPage(
                changes=[DeltaChange(kind="delete", remote_id="t109-view-only")],
                next_cursor={"uid_next": 2},
                exhausted=True,
            ),
        )
        session.flush()
        assert session.get(Message, message.id) is None
        assert list(
            session.scalars(
                select(MessageLocation).where(MessageLocation.message_id == message.id)
            )
        ) == []
        assert any(item.event_type == "message.removed" and item.payload.get("message_id") == str(message.id) for _seq, item in (get_dispatcher().fetch_since(after_seq=0, limit=1000) or []))
        assert unified_inbox(session, folder_id=important.id).items == []
        assert unified_inbox(session, folder_id=all_mail.id).items == []


@pytestmark_db
def test_t109_delta_delete_keeps_message_with_another_physical_location():
    from mail_core.providers.base import DeltaChange, DeltaPage
    from mail_core.sync import apply_delta_page

    Session = get_session_factory()
    session, account, inbox, archive, important, _all_mail = _t109_account_with_folders(Session)
    with session:
        message = Message(
            account_id=account.id,
            remote_id="t109-multi-physical",
            subject="Multi physical",
            from_address="sender@example.test",
        )
        session.add(message)
        session.flush()
        session.add_all(
            [
                MessageLocation(message_id=message.id, folder_id=inbox.id, uid=1),
                MessageLocation(message_id=message.id, folder_id=archive.id, uid=9),
                MessageLocation(message_id=message.id, folder_id=important.id),
            ]
        )
        lease = acquire_lease(
            session,
            account_id=account.id,
            owner_id="w-t109-delta-keep",
            ttl=timedelta(minutes=5),
        )
        apply_delta_page(
            session,
            account_id=account.id,
            folder_id=inbox.id,
            fencing_token=lease.fencing_token,
            page=DeltaPage(
                changes=[DeltaChange(kind="delete", remote_id="t109-multi-physical")],
                next_cursor={"uid_next": 2},
                exhausted=True,
            ),
        )
        session.flush()
        assert session.get(Message, message.id) is not None
        assert session.scalar(
            select(MessageLocation.id).where(
                MessageLocation.message_id == message.id,
                MessageLocation.folder_id == archive.id,
            )
        ) is not None
        assert session.scalar(
            select(MessageLocation.id).where(
                MessageLocation.message_id == message.id,
                MessageLocation.folder_id == important.id,
            )
        ) is not None


@pytestmark_db
def test_t109_reconcile_cleans_pre_upgrade_view_only_messages(monkeypatch):
    pass

    Session = get_session_factory()
    session, account, inbox, _archive, important, _all_mail = _t109_account_with_folders(Session)
    with session:
        message = Message(
            account_id=account.id,
            remote_id="t109-orphan",
            subject="Orphaned view member",
            from_address="sender@example.test",
        )
        session.add(message)
        session.flush()
        session.add(MessageLocation(message_id=message.id, folder_id=important.id))
        session.add(
            SyncCheckpoint(
                account_id=account.id,
                folder_id=inbox.id,
                cursor={"uid_next": 5},
                full_scan_complete=True,
            )
        )
        session.commit()
        account_id, inbox_id, message_id = account.id, inbox.id, message.id

    monkeypatch.setattr(
        reconcile_mod,
        "build_provider",
        lambda *_a, **_k: SimpleNamespace(reconcile=lambda _rid, _ids: []),
    )
    result = reconcile_mod.reconcile_folder(account_id, inbox_id, worker_id="w-t109-rec")
    assert result["status"] == "ok"
    assert result["deleted"] == 1
    with Session() as session:
        assert session.get(Message, message_id) is None
        assert any(item.event_type == "message.removed" and item.payload.get("message_id") == str(message_id) for _seq, item in (get_dispatcher().fetch_since(after_seq=0, limit=1000) or []))


@pytestmark_db
def test_t109_reconcile_delete_cleans_view_only_remainder(monkeypatch):
    pass

    Session = get_session_factory()
    session, account, inbox, _archive, important, _all_mail = _t109_account_with_folders(Session)
    with session:
        message = Message(
            account_id=account.id,
            remote_id="t109-rec-delete",
            subject="Reconcile delete",
            from_address="sender@example.test",
        )
        session.add(message)
        session.flush()
        session.add_all(
            [
                MessageLocation(message_id=message.id, folder_id=inbox.id, uid=3),
                MessageLocation(message_id=message.id, folder_id=important.id),
            ]
        )
        session.add(
            SyncCheckpoint(
                account_id=account.id,
                folder_id=inbox.id,
                cursor={"uid_next": 6},
                full_scan_complete=True,
            )
        )
        session.commit()
        account_id, inbox_id, message_id = account.id, inbox.id, message.id

    monkeypatch.setattr(
        reconcile_mod,
        "build_provider",
        lambda *_a, **_k: SimpleNamespace(
            reconcile=lambda _rid, _ids: [
                SimpleNamespace(kind="delete", remote_id="t109-rec-delete")
            ]
        ),
    )
    result = reconcile_mod.reconcile_folder(account_id, inbox_id, worker_id="w-t109-rec2")
    assert result["status"] == "ok"
    assert result["deleted"] == 1
    with Session() as session:
        assert session.get(Message, message_id) is None
        assert any(item.event_type == "message.removed" and item.payload.get("message_id") == str(message_id) for _seq, item in (get_dispatcher().fetch_since(after_seq=0, limit=1000) or []))
