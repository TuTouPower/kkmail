"""Gmail aggregate labels are derived views, never paused sync units (t086)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from mail_core.mail.domain.enums import FolderRemoteState
from mail_core.mail.domain.folder_views import CONTAINER, VIEW, is_gmail_account
from mail_core.mail.storage.models import Account, Folder
from mail_core.providers.base import RemoteFolder
from mail_core.sync import engine


class _Scalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class _Harness:
    def __init__(self, account, existing_folders, remote_folders):
        self.account = account
        self.folders = list(existing_folders)
        self.remote_folders = remote_folders
        self.enqueued: list[dict] = []
        self.released = 0

    def session(self):
        harness = self

        class _Session:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def get(self, model, _key):
                if model is Account:
                    return harness.account
                return None

            def scalars(self, _stmt):
                return _Scalars(harness.folders)

            def add(self, obj):
                if isinstance(obj, Folder) and obj not in harness.folders:
                    harness.folders.append(obj)

            def flush(self):
                return None

            def commit(self):
                return None

            def rollback(self):
                return None

        return _Session()


def _run(monkeypatch, harness):
    monkeypatch.setattr(engine, "_session_factory", lambda: harness.session)
    monkeypatch.setattr(engine, "acquire_lease", lambda *_a, **_k: SimpleNamespace(fencing_token=7))
    monkeypatch.setattr(engine, "assert_fencing", lambda *_a, **_k: None)
    monkeypatch.setattr(engine, "fail_open_targets", lambda *_a, **_k: None)

    def _release(_session, **_kwargs):
        harness.released += 1

    monkeypatch.setattr(engine, "release_lease", _release)
    provider = SimpleNamespace(list_folders=lambda: harness.remote_folders)
    monkeypatch.setattr(engine, "build_provider", lambda *_a, **_k: provider)

    def _enqueue(_session, **kwargs):
        harness.enqueued.append(kwargs)
        return SimpleNamespace(status="pending")

    monkeypatch.setattr(engine, "enqueue_job", _enqueue)
    return engine.sync_account_folders(harness.account.id, worker_id="w-t086", store=object(), execution_origin="foreground")


def _gmail_account():
    return SimpleNamespace(
        id=uuid.uuid4(),
        email="user@gmail.com",
        provider="imap",
        credential_ref="ref",
        config={"imap_host": "imap.gmail.com"},
        sync_enabled=True,
        credential_state="valid",
        connectivity_state="connected",
        sync_activity="idle",
    )


def test_user_label_with_virtual_substring_stays_syncable(monkeypatch):
    account = _gmail_account()
    remote = [
        RemoteFolder("[Gmail]/重要客户", "[Gmail]/重要客户", role="other", selectable=True),
        RemoteFolder("[Gmail]/All Mail 备份", "[Gmail]/All Mail 备份", role="other", selectable=True),
    ]
    harness = _Harness(account, [], remote)
    assert _run(monkeypatch, harness)["status"] == "ok"
    by_remote = {f.remote_id: f for f in harness.folders}
    for folder in by_remote.values():
        assert folder.kind == CONTAINER
        assert folder.remote_state == FolderRemoteState.ACTIVE.value
    enqueued_ids = {str(j["payload"]["folder_id"]) for j in harness.enqueued}
    assert str(by_remote["[Gmail]/重要客户"].id) in enqueued_ids


def test_exact_virtual_labels_become_idle_views_without_jobs(monkeypatch):
    account = _gmail_account()
    remote = [
        RemoteFolder("[Gmail]/All Mail", "[Gmail]/All Mail", role="other", selectable=True),
        RemoteFolder("[Gmail]/&YkBnCZCuTvY-", "[Gmail]/所有邮件", role="other", selectable=True),
        RemoteFolder("custom-all", "custom-all", role="all", selectable=True),
        RemoteFolder("custom-important", "custom-important", role="important", selectable=True),
    ]
    harness = _Harness(account, [], remote)
    assert _run(monkeypatch, harness)["status"] == "ok"
    assert len(harness.folders) == 4
    for folder in harness.folders:
        assert folder.kind == VIEW, folder.remote_id
        assert folder.remote_state == FolderRemoteState.ACTIVE.value, folder.remote_id
    assert harness.enqueued == []


def test_gmail_identity_uses_exact_host_or_domain_not_substring():
    assert is_gmail_account(SimpleNamespace(email="user@gmail.com", config={}))
    assert is_gmail_account(SimpleNamespace(email="user@googlemail.com", config={}))
    assert is_gmail_account(
        SimpleNamespace(email="user@workspace.example", config={"host": "imap.gmail.com"})
    )
    assert is_gmail_account(
        SimpleNamespace(email="user@workspace.example", config={"imap_host": "IMAP.GMAIL.COM."})
    )
    assert is_gmail_account(
        SimpleNamespace(email="user@workspace.example", config={"host": " imap.gmail.com "})
    )
    assert not is_gmail_account(
        SimpleNamespace(email="user@workspace.example", config={"host": "notgmail.example.com"})
    )
    assert not is_gmail_account(
        SimpleNamespace(email="user@example.com", config={"imap_host": "imap.notgmail.example.com"})
    )


def test_host_only_gmail_account_discovers_aggregate_labels_as_views(monkeypatch):
    account = SimpleNamespace(
        id=uuid.uuid4(),
        email="workspace-user@corp.example",
        provider="imap",
        credential_ref="ref",
        config={"host": "imap.gmail.com"},
        sync_enabled=True,
        credential_state="valid",
        connectivity_state="connected",
        sync_activity="idle",
    )
    remote = [
        RemoteFolder("[Gmail]/All Mail", "[Gmail]/All Mail", role="all", selectable=True),
        RemoteFolder("[Gmail]/Important", "[Gmail]/Important", role="important", selectable=True),
        RemoteFolder("INBOX", "INBOX", role="inbox", selectable=True),
    ]
    harness = _Harness(account, [], remote)
    assert _run(monkeypatch, harness)["status"] == "ok"
    by_remote = {folder.remote_id: folder for folder in harness.folders}
    assert by_remote["[Gmail]/All Mail"].kind == VIEW
    assert by_remote["[Gmail]/Important"].kind == VIEW
    assert by_remote["INBOX"].kind == CONTAINER
