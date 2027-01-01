import base64
import os
import uuid
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from mail_core.accounts.submission import SubmissionResult, set_sender
from mail_core.api.app import app
from mail_core.db.session import get_session_factory
from mail_core.mail.application.outgoing import deliver, recover_submissions
from mail_core.mail.storage.models import Account, OutgoingMessage, OutgoingFile
from tests.mail_core.conftest import TEST_LOGIN_PASSWORD

pytestmark = pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")


@pytest.fixture
def setup_sender():
    client = TestClient(app)
    r = client.post("/api/auth/login", json={"password": TEST_LOGIN_PASSWORD})
    client.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    with get_session_factory().begin() as s:
        a = Account(email=f"{uuid.uuid4()}@example.org", provider="imap", config={})
        s.add(a)
        s.flush()
        set_sender(s, a)
        aid = str(a.id)
    return client, {"to":"self@example.org", "sender_id":aid, "subject":"测试", "text":"hello"}


def test_versioned_drafts_and_file_ownership(setup_sender, api_client):
    c, payload = setup_sender
    url = "/api/outgoing/" + str(uuid.uuid4())
    assert api_client.put(url, params={"revision":0}, json=payload).status_code == 403
    assert TestClient(app).get(url).status_code == 401
    f = dict(id=str(uuid.uuid4()), name="a.txt", size=3, data=base64.b64encode(b"abc").decode())
    payload["files"] = [f]
    r = c.put(url + "?revision=0", json=payload)
    assert r.status_code == 200, r.text
    assert c.put(url + "?revision=0", json=payload).status_code == 409
    f.pop("data")
    assert c.get(url).json()["draft"]["files"][0]["size"] == 3
    other = "/api/outgoing/" + str(uuid.uuid4())
    assert c.put(other + "?revision=0", json=payload).status_code == 400
    assert c.put(url + "?revision=1", json=payload).status_code == 200
    assert c.put(url + "?revision=1", json=payload).status_code == 409
    discard = c.delete(url + "?revision=2")
    assert discard.status_code == 200 and discard.json() is True
    assert c.get(url).status_code == 404


def test_queue_undo_and_recovery(setup_sender, monkeypatch):
    c, payload = setup_sender
    uid = uuid.uuid4()
    url = f"/api/outgoing/{uid}"
    monkeypatch.setattr("mail_core.api.outgoing._wait_and_send", lambda *args: None)
    assert c.put(url + "?revision=0", json=payload).status_code == 200
    waiting = c.post(url + "/send?revision=1").json()
    assert waiting["state"] == "waiting"
    assert (datetime.fromisoformat(waiting["due_at"]) - datetime.fromisoformat(waiting["updated_at"])).total_seconds() == 10
    assert c.post(url + "/send?revision=1").status_code == 409
    assert c.post(url + "/undo?revision=2").json()["state"] == "draft"
    with patch("mail_core.mail.application.outgoing.submit_for_account") as submit:
        deliver(uid, 2)
        submit.assert_not_called()
        assert c.post(url + "/send?revision=3").status_code == 200
        with get_session_factory().begin() as s:
            recover_submissions(s)
        deliver(uid, 4)
        submit.assert_not_called()
        assert c.get(url).json()["state"] == "unknown"


def test_partial_refusal_can_only_retry_rejected_address(setup_sender, monkeypatch):
    c, payload = setup_sender
    uid = uuid.uuid4()
    url = f"/api/outgoing/{uid}"
    payload["cc"] = "denied@example.org"
    monkeypatch.setattr("mail_core.api.outgoing._wait_and_send", lambda *args: None)
    c.put(url + "?revision=0", json=payload)
    assert c.post(url + "/send?revision=1").status_code == 200
    with patch("mail_core.mail.application.outgoing.submit_for_account",
               return_value=SubmissionResult("partial", (payload["cc"],))) as submit:
        deliver(uid, 2)
        deliver(uid, 2)
        submit.assert_called_once()
    assert c.get(url).json()["refused"] == [payload["cc"]]
    assert c.put(url + "?revision=3", json=payload).status_code == 200
    assert c.post(url + "/send?revision=4").status_code == 400
    payload["to"] = ""
    assert c.put(url + "?revision=4", json=payload).status_code == 200
    assert c.post(url + "/send?revision=5").status_code == 200


def test_shared_attachment_gc_and_csrf(setup_sender, api_client):
    from mail_core.blobs.gc import mark_unreferenced_blobs
    from mail_core.mail.storage.models import MessageBlob
    c, payload = setup_sender
    urls = ["/api/outgoing/" + str(uuid.uuid4()) for _ in range(2)]
    for url in urls:
        payload['files'] = [dict(id=str(uuid.uuid4()), name="proof.txt", size=3, data="YWJj")]
        assert c.put(url + "?revision=0", json=payload).status_code == 200
    assert api_client.post(urls[0] + "/send?revision=1").status_code == 403
    csrf = c.headers.pop("X-CSRF-Token")
    assert c.post(urls[0] + "/send?revision=1").status_code == 403
    c.headers['X-CSRF-Token'] = csrf
    assert c.delete(urls[0] + "?revision=1").status_code == 200
    with get_session_factory()() as s:
        mark_unreferenced_blobs(s)
        fid = uuid.UUID(payload['files'][0]['id'])
        blob = s.get(MessageBlob, s.get(OutgoingFile, fid).blob_id)
        assert blob.ref_count == 1 and blob.gc_eligible_at is None


def test_submit_rechecks_permission_and_does_not_replay(setup_sender, monkeypatch):
    c, payload = setup_sender
    uid = uuid.uuid4()
    url = f"/api/outgoing/{uid}"
    monkeypatch.setattr("mail_core.api.outgoing._wait_and_send", lambda *args: None)
    assert c.put(url + "?revision=0", json=payload).status_code == 200
    assert c.post(url + "/send?revision=1").status_code == 200
    assert c.post("/api/senders/" + payload['sender_id'] + "/disable").status_code == 200
    with patch("mail_core.mail.application.outgoing.submit_for_account") as submit:
        deliver(uid, 2)
        submit.assert_not_called()
    assert c.get(url).json()['state'] == 'rejected'
    assert c.put(url + "?revision=3", json=payload).status_code == 200
    assert c.post(url + "/send?revision=4").status_code == 400


@pytest.mark.parametrize("outcome", ["accepted", "unknown", "rejected"])
def test_outbox_retains_outcome_without_sent_folder(setup_sender, outcome, monkeypatch):
    c, payload = setup_sender
    uid = uuid.uuid4()
    url = f"/api/outgoing/{uid}"
    monkeypatch.setattr("mail_core.api.outgoing._wait_and_send", lambda *args: None)
    assert c.put(url + "?revision=0", json=payload).status_code == 200
    assert c.post(url + "/send?revision=1").status_code == 200
    with patch("mail_core.mail.application.outgoing.submit_for_account",
               return_value=SubmissionResult(outcome)) as submit:
        deliver(uid, 2)
        for _ in range(2):
            row = next(r for r in c.get('/api/outgoing').json() if r["id"] == str(uid))
            assert row["state"] == outcome and row["sender_id"] == payload["sender_id"]
            assert datetime.fromisoformat(row["submitted_at"]).tzinfo
            assert c.post(url + "/undo?revision=2").status_code == 409
            assert c.post(url + "/send?revision=2").status_code == 409
        assert c.get(url).json()['draft']['text'] == payload['text']
        submit.assert_called_once()


def test_queued_message_preserves_attachment_and_hidden_recipients(setup_sender, monkeypatch):
    c, payload = setup_sender
    uid = uuid.uuid4()
    url = f"/api/outgoing/{uid}"
    monkeypatch.setattr("mail_core.api.outgoing._wait_and_send", lambda *args: None)
    payload['bcc'] = 'hidden@example.org'
    payload['files'] = [dict(id=str(uuid.uuid4()), name="proof.txt", size=3, data="YWJj")]
    assert c.put(url + "?revision=0", json=payload).status_code == 200
    assert c.post(url + "/send?revision=1").status_code == 200
    with patch("mail_core.mail.application.outgoing.submit_for_account",
               return_value=SubmissionResult("accepted")) as submit:
        deliver(uid, 2)
        mail = submit.call_args.args[2]
        assert mail["Bcc"] == payload["bcc"]
        assert next(mail.iter_attachments()).get_payload(decode=True) == b"abc"


def test_real_background_timer_survives_page_close(setup_sender):
    import asyncio
    from fastapi import BackgroundTasks
    from mail_core.api.outgoing import enqueue

    c, payload = setup_sender
    uid = uuid.uuid4()
    url = f"/api/outgoing/{uid}"
    assert c.put(url + "?revision=0", json=payload).status_code == 200
    tasks = BackgroundTasks()
    waiting = enqueue(uid, 1, tasks)
    c.close()
    with patch("mail_core.mail.application.outgoing.submit_for_account",
               return_value=SubmissionResult("accepted")) as submit:
        asyncio.run(tasks())
        submit.assert_called_once()
    with get_session_factory()() as session:
        result = session.get(OutgoingMessage, uid)
        assert result.state == "accepted"
        assert result.submitted_at >= waiting["due_at"]


def test_retry_keeps_prior_receipt_and_clears_rejected_list(setup_sender, monkeypatch):
    c, body = setup_sender
    uid = uuid.uuid4()
    url = f"/api/outgoing/{uid}"
    monkeypatch.setattr("mail_core.api.outgoing._wait_and_send", lambda *args: None)
    body["bcc"] = "other@example.org"
    assert c.put(url + "?revision=0", json=body).is_success
    assert c.post(url + "/send?revision=1").is_success
    with patch("mail_core.mail.application.outgoing.submit_for_account",
               return_value=SubmissionResult("partial", (body["bcc"],))):
        deliver(uid, 2)
    body['to'] = ''
    assert c.put(url + "?revision=3", json=body).is_success
    assert c.post(url + "/send?revision=4").is_success
    with patch("mail_core.mail.application.outgoing.submit_for_account",
               return_value=SubmissionResult("accepted")):
        deliver(uid, 5)
    results = c.get('/api/outgoing').json()
    assert any(r['history'] and r['state'] == 'partial' and r['refused'] == [body['bcc']] for r in results)
    assert any(r['id'] == str(uid) and r['state'] == 'accepted' and not r['refused'] for r in results)


def test_outbox_list_is_projected_summary_with_pagination(setup_sender):
    c, body = setup_sender
    ids = []
    for index, subject in enumerate(("older", "newer")):
        uid = uuid.uuid4()
        payload = {**body, "subject": subject, "text": f"body-{subject}"}
        assert c.put(f"/api/outgoing/{uid}?revision=0", json=payload).is_success
        ids.append(uid)
    with get_session_factory().begin() as s:
        for uid, offset in zip(ids, (0, 60)):
            row = s.get(OutgoingMessage, uid)
            from datetime import timedelta
            row.updated_at = row.updated_at + timedelta(seconds=offset)
    page1 = c.get("/api/outgoing", params={"state": "draft", "limit": 1}).json()
    page2 = c.get("/api/outgoing", params={"state": "draft", "limit": 1,
        "before_updated_at": page1[0]["updated_at"], "before_id": page1[0]["id"]}).json()
    assert [r["id"] for r in page1 + page2] == [str(ids[1]), str(ids[0])]
    first = page1[0]
    assert first["subject"] == "newer" and first["sender"] and first["sender_id"]
    assert "due_at" in first and "draft" not in first and "text" not in first
    assert c.get("/api/outgoing", params={"exclude_draft": True}).json() == []
    assert c.get("/api/outgoing", params={"limit": 1, "before_id": first["id"]}).status_code == 422
    detail = c.get(f"/api/outgoing/{ids[0]}").json()
    assert detail["draft"]["text"] == "body-older" and "due_at" in detail


def test_local_outbox_filters_accepted_before_limit(setup_sender):
    client, payload = setup_sender
    uid = uuid.uuid4()
    assert client.put(f"/api/outgoing/{uid}?revision=0", json=payload).is_success
    with get_session_factory().begin() as session:
        receipt = OutgoingMessage(id=uuid.uuid4(), revision=1, state="accepted", updated_at=datetime.now(timezone.utc),
                                  content={"history": True, "subject": "history"})
        session.add(receipt)
        session.flush()
        rid = receipt.id
    assert client.get('/api/outgoing?limit=1').json()[0]['id'] == str(rid)
    assert client.get('/api/outgoing?visible_only=true&limit=1').json()[0]['id'] == str(uid)


def test_local_edits_and_receipt_do_not_mutate_provider_folders(setup_sender):
    from mail_core.mail.storage.models import Folder, FolderStats, Message, MessageLocation, RemoteOperation

    client, payload = setup_sender
    aid = uuid.UUID(payload["sender_id"])
    expected = {}
    with get_session_factory().begin() as session:
        for role in ("drafts", "sent"):
            folder = Folder(account_id=aid, name=role, role=role, remote_id=role)
            message = Message(account_id=aid, remote_id=role, subject=role, from_address="sender@example.org")
            session.add_all([folder, message])
            session.flush()
            session.add_all([MessageLocation(message_id=message.id, folder_id=folder.id),
                             FolderStats(folder_id=folder.id, total_count=1, unread_count=0)])
            expected[role] = (message.id, 1, 0)

    def assert_remote_unchanged():
        with get_session_factory()() as session:
            rows = session.execute(select(Folder.role, MessageLocation.message_id,
                                          FolderStats.total_count, FolderStats.unread_count)
                                   .join(MessageLocation, MessageLocation.folder_id == Folder.id)
                                   .join(FolderStats, FolderStats.folder_id == Folder.id)
                                   .where(Folder.account_id == aid)).all()
            assert len(rows) == 2
            assert {role: (mid, total, unread) for role, mid, total, unread in rows} == expected
            assert session.scalar(select(RemoteOperation.id).where(RemoteOperation.account_id == aid)) is None

    url = "/api/outgoing/" + str(uuid.uuid4())
    assert client.put(url + "?revision=0", json=payload).is_success
    assert_remote_unchanged()
    assert client.delete(url + "?revision=1").is_success
    with get_session_factory().begin() as session:
        session.add(OutgoingMessage(id=uuid.uuid4(), revision=1, state="accepted",
                                    content={"sender_id": str(aid)}, updated_at=datetime.now(timezone.utc)))
    assert_remote_unchanged()
