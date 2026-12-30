import os
import pytest

from mail_core.mail.application.browser_files import preview_type


@pytest.mark.parametrize("name, declared, data", [
    ("report.pdf", "application/pdf", b"%PDF-1.7\n"),
    ("image.png", "image/png", b"\x89PNG\r\n\x1a\n"),
    ("image.jpg", "image/jpeg", b"\xff\xd8\xff"),
    ("image.gif", "image/gif", b"GIF89a"),
    ("image.webp", "image/webp", b"RIFF0000WEBP"),
    ("readme.txt", "text/plain", "纯文本".encode()),
])
def test_inline_types(name, declared, data):
    assert preview_type(name, declared, data) == declared
    assert not preview_type(name + ".html", declared, data)
    assert not preview_type(name, declared, b"<script>alert('test')</script>")


@pytest.mark.parametrize("name, declared, data", [
    ("a.pdf","text/plain",b"%PDF-1.4"),
    ("a.txt","text/plain",b"PK\x03\x04\x00"),
    ("a.svg","image/svg+xml",b"<svg/>"),
    ("a.zip","application/zip",b"PK"),
    ("a.doc","application/msword",b"hello"),
])
def test_only_download(name, declared, data):
    assert not preview_type(name, declared, data)


@pytest.mark.skipif(not os.getenv("MAIL_CORE_DATABASE_URL"), reason="PG required")
def test_local_source_keeps_wire_headers():
    from mail_core.db.session import get_session_factory
    from mail_core.blobs.archive import archive_message_mime
    from mail_core.mail.storage.models import Account, Message
    from mail_core.api.mail import api_original_source, locate_message
    from fastapi import HTTPException, Response
    source = b'Received: first\r\n second\r\nReceived: third\r\nContent-Type: text/html\r\n\r\n<img src="https://example.org/x">'
    with get_session_factory().begin() as db:
        account = Account(email="source@example.org", provider="imap")
        db.add(account)
        db.flush()
        m = Message(account_id=account.id, remote_id="1", subject="source")
        db.add(m)
        db.flush()
        archive_message_mime(db, message=m, mime_bytes=source)
        uid, aid = m.id, account.id
    assert api_original_source(uid, Response()) == source.decode()
    assert locate_message(uid).account_id == str(aid)
    import uuid
    with pytest.raises(HTTPException) as error:
        locate_message(uuid.uuid4())
    assert error.value.status_code == 404


def test_complete_text_validation_and_inline_boundary():
    from mail_core.mail.application.browser_files import verified_type
    from io import BytesIO
    for tail in [b'\x00', b'<html>', b'\xe2', b'<script>bad()']:
        assert not verified_type('a.txt','text/plain',BytesIO(b' ' * 65535 + tail),False)
    assert verified_type('a.txt','text/plain',BytesIO(b'a' * 65535 + '你'.encode()),False) == 'text/plain'
    assert not verified_type('a.png','image/png',BytesIO(b'\x89PNG\r\n\x1a\n'),True)


def test_large_incoming_file_has_no_outbound_limit(tmp_path, monkeypatch):
    import asyncio
    from mail_core.api import mail
    from types import SimpleNamespace
    from contextlib import nullcontext
    from io import BytesIO
    data = b'T' * (11 * 1024 * 1024)
    payload = SimpleNamespace(filename='large.txt', content_type='text/plain', size_bytes=len(data), is_inline=False,
                              content_sha256='hash', open_stream=lambda: iter([data]), open_file=lambda: BytesIO(data))
    monkeypatch.setattr(mail, 'get_session_factory', lambda: nullcontext)
    monkeypatch.setattr(mail, 'load_attachment', lambda *args: payload)

    async def read(response):
        return b''.join([piece async for piece in response.body_iterator])

    for endpoint, mode in [(mail.open_attachment,'inline'),(mail.api_get_attachment,'attachment')]:
        response = endpoint('one')
        assert response.headers['Content-Disposition'].startswith(mode)
        assert asyncio.run(read(response)) == data
