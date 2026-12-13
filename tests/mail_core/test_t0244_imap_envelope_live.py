"""t0244 real Dovecot: delivery envelope headers flow through sync_folder_metadata + sync_folder_delta."""

from __future__ import annotations

import imaplib
import os
import socket
import uuid

import pytest
from sqlalchemy import select

from mail_core.db.session import get_session_factory
from mail_core.mail.storage.models import Account, AccountAlias, Folder
from mail_core.providers.imap import ImapProvider
from mail_core.security.credentials import DictCredentialStore, set_credential_store
from mail_core.sync import sync_folder_metadata
from mail_core.sync.delta import sync_folder_delta

HOST = os.environ.get("MAIL_CORE_IMAP_HOST", "127.0.0.1")
PORT = int(os.environ.get("MAIL_CORE_IMAP_PORT", "1143"))
USER = os.environ.get("MAIL_CORE_IMAP_USER", "alice@kkmail.test")
PASS = os.environ.get("MAIL_CORE_IMAP_PASS", "alice-imap-pass")


def _port_open() -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=0.5):
            return True
    except OSError:
        return False


pytestmark = [
    pytest.mark.skipif(not os.environ.get("MAIL_CORE_DATABASE_URL"), reason="MAIL_CORE_DATABASE_URL not set"),
    pytest.mark.skipif(not _port_open(), reason="test IMAP not available"),
]


def _raw() -> imaplib.IMAP4:
    c = imaplib.IMAP4(HOST, PORT, timeout=10)
    assert c.login(USER, PASS)[0] == "OK"
    return c


def _uids(c: imaplib.IMAP4, folder: str) -> set[bytes]:
    c.select(folder)
    typ, data = c.uid("SEARCH", None, "ALL")
    return set(data[0].split()) if typ == "OK" and data and data[0] else set()


def _mime(subject: str, *, to_header: str | None = "To: list@vendor.example\r\n", extra_headers: str = "") -> bytes:
    to_line = to_header or ""
    text = (
        f"From: Sender <sender@vendor.example>\r\n"
        f"{to_line}"
        f"{extra_headers}"
        f"Subject: {subject}\r\n"
        f"Message-ID: <{subject}@vendor.example>\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\nbody\r\n"
    )
    return text.encode()


def _aliases(session, account_id) -> set[str]:
    return set(
        session.scalars(
            select(AccountAlias.alias_email).where(AccountAlias.account_id == account_id)
        ).all()
    )


def test_dovecot_envelope_baseline_delta_and_sent_isolation(monkeypatch):
    monkeypatch.setenv("MAIL_CORE_ALLOW_PRIVATE_HOSTS", "1")
    tag = uuid.uuid4().hex[:8]
    primary = f"t0244-{tag}@custom.example"
    baseline_subject = f"t0244-base-{tag}"
    delta_env_subject = f"t0244-delta-env-{tag}"
    delta_mass_subject = f"t0244-delta-mass-{tag}"
    sent_base_subject = f"t0244-sent-base-{tag}"
    sent_delta_subject = f"t0244-sent-delta-{tag}"

    inbox_before: set[bytes] = set()
    sent_before: set[bytes] = set()
    strangers = [f"stranger{i}@outside{i}.example" for i in range(10)]

    store = DictCredentialStore()
    ref = f"test:t0244-{tag}"
    store.put(ref, PASS)
    set_credential_store(store)

    try:
        client = _raw()
        try:
            inbox_before = _uids(client, "INBOX")
            # Baseline INBOX message has Delivered-To and no To header.
            client.append(
                "INBOX", None, None,
                _mime(baseline_subject, to_header=None, extra_headers="Delivered-To: env-base@custom.example\r\n"),
            )
            try:
                client.create("Sent")
            except Exception:
                pass
            sent_before = _uids(client, "Sent")
            client.append(
                "Sent", None, None,
                _mime(sent_base_subject, to_header="To: sent-base-ext@vendor.example\r\n"),
            )
        finally:
            client.logout()

        provider = ImapProvider(host=HOST, port=PORT, username=USER, password=PASS, use_ssl=False)
        folders = {f.remote_id: f for f in provider.list_folders()}
        inbox_remote = next(rid for rid in folders if rid.upper() == "INBOX")
        sent_remote = next(rid for rid, f in folders.items() if f.role == "sent")

        Session = get_session_factory()
        with Session() as session:
            acc = Account(
                email=primary,
                provider="imap",
                credential_ref=ref,
                config={"imap_host": HOST, "imap_port": PORT, "imap_user": USER, "use_ssl": False},
            )
            session.add(acc)
            session.flush()
            inbox = Folder(account_id=acc.id, remote_id=inbox_remote, name=folders[inbox_remote].name, role="inbox")
            sent = Folder(account_id=acc.id, remote_id=sent_remote, name=folders[sent_remote].name, role="sent")
            session.add_all([inbox, sent])
            session.commit()
            account_id, inbox_id, sent_id = acc.id, inbox.id, sent.id

        # 1. Full baseline scan via production sync_folder_metadata.
        assert sync_folder_metadata(
            account_id, inbox_id, worker_id="w-t0244", execution_origin="foreground", store=store
        )["status"] == "ok"
        assert sync_folder_metadata(
            account_id, sent_id, worker_id="w-t0244", execution_origin="foreground", store=store
        )["status"] == "ok"

        with Session() as session:
            aliases = _aliases(session, account_id)
            assert "env-base@custom.example" in aliases
            assert "sent-base-ext@vendor.example" not in aliases

        # 2. Append new delta messages AFTER baseline completed (empty To with all
        #    envelope headers + 10-stranger mass mail + Sent delta message).
        client = _raw()
        try:
            client.append(
                "INBOX", None, None,
                _mime(
                    delta_env_subject,
                    to_header=None,
                    extra_headers=(
                        'X-Original-To: "Real One" <env-delta@custom.example>\r\n'
                        "Envelope-To: env-to@custom.example\r\n"
                        "X-Forwarded-To: fwd-to@custom.example\r\n"
                    ),
                ),
            )
            client.append(
                "INBOX", None, None,
                _mime(
                    delta_mass_subject,
                    to_header=f"To: {', '.join(strangers)}, mine@custom.example\r\n",
                ),
            )
            client.append(
                "Sent", None, None,
                _mime(sent_delta_subject, to_header="To: sent-delta-ext@vendor.example\r\n"),
            )
        finally:
            client.logout()

        # 3. Incremental delta sync via production sync_folder_delta -> ImapProvider.delta_changes.
        assert sync_folder_delta(
            account_id, inbox_id, worker_id="w-t0244", execution_origin="foreground", store=store
        )["status"] == "ok"
        assert sync_folder_delta(
            account_id, sent_id, worker_id="w-t0244", execution_origin="foreground", store=store
        )["status"] == "ok"

        with Session() as session:
            aliases = _aliases(session, account_id)
            assert {
                "env-base@custom.example",
                "env-delta@custom.example",
                "env-to@custom.example",
                "fwd-to@custom.example",
                "mine@custom.example",
            } <= aliases
            for s in strangers:
                assert s not in aliases
            assert "sent-base-ext@vendor.example" not in aliases
            assert "sent-delta-ext@vendor.example" not in aliases
    finally:
        client = _raw()
        try:
            for folder, before in (("INBOX", inbox_before), ("Sent", sent_before)):
                current = _uids(client, folder)
                for uid in current - before:
                    client.uid("STORE", uid.decode(), "+FLAGS", r"(\Deleted)")
                client.expunge()
        finally:
            client.logout()
