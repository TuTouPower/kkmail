from email.message import EmailMessage
from types import SimpleNamespace
from uuid import uuid4

import pytest

from mail_core.accounts import submission as send


def account(provider="imap"):
    return SimpleNamespace(id=uuid4(), provider=provider, email="one@example.com",
                           config={}, credential_ref="account:test", sync_enabled=True)


def message():
    mail = EmailMessage()
    mail["From"] = "one@example.com"
    mail["To"] = "two@example.com"
    mail["Bcc"] = "private@example.com"
    mail["Subject"] = "测试投递"
    mail.set_content("中文正文")
    return mail


def test_identity_and_recipient_validation():
    a = account()
    mail = message()
    assert send.envelope(a, mail) == ["two@example.com", "private@example.com"]
    mail.replace_header("From", "alias@example.com")
    with pytest.raises(ValueError):
        send.envelope(a, mail)


def test_smtp_endpoint_change_requires_new_secret():
    smtp = send.SMTPSettings(host="smtp.example.com", username="one")
    key = uuid4().hex
    saved = {**smtp.model_dump(), "password": key}
    assert send.smtp_secret(smtp, saved) == key
    for field, value in [("host","other.example.com"), ("port", 587), ("username","other"), ("tls","starttls")]:
        with pytest.raises(ValueError):
            send.smtp_secret(smtp.model_copy(update={field:value}), saved)


def test_disabled_does_not_submit():
    with pytest.raises(ValueError):
        send.submit(account(), {}, message())


def test_graph_reject_missing_scope():
    assert "mail.send" in send.oauth_scope(True).lower().split()[-1]
    assert "mail.send" not in send.oauth_scope(False).lower()


@pytest.mark.parametrize("refusals,state", [
    ([], "accepted"), (["two@example.com"], "partial"),
    (["two@example.com", "private@example.com"], "rejected"),
])
def test_smtp_result_and_privacy(monkeypatch, refusals, state):
    from email.parser import BytesParser
    import smtplib
    events = []

    class Server(smtplib.SMTP):
        def __init__(self, **kwargs):
            pass

        def connect(self, host, port):
            return 220, b"ok"

        def starttls(self, *, context):
            assert context.check_hostname
            events.append("tls")

        def login(self, user, password):
            events.append("auth")

        def ehlo_or_helo_if_needed(self):
            pass

        def sendmail(self, sender, addresses, body, *args):
            events.append("send")
            assert addresses == ["two@example.com", "private@example.com"]
            assert not BytesParser().parsebytes(body).get("Bcc")
            errors = dict.fromkeys(refusals, (550, b"invalid"))
            if len(errors) == len(addresses):
                raise smtplib.SMTPRecipientsRefused(errors)
            return errors

        def close(self):
            events.append("close")

    monkeypatch.setattr(send, "_SMTP", Server)
    a = account()
    cfg = dict(host="smtp.example.com", username="one", tls="starttls", password=uuid4().hex)
    send.smtp_login(a, send.SMTPSettings(**cfg), cfg["password"]).close()
    assert events == ["tls", "auth", "close"]
    outcome = send.submit(a, dict(enabled=True, provider=a.provider, email=a.email, smtp=cfg), message())
    assert outcome.state == state
    assert outcome.refused == tuple(refusals)
    assert events.count("send") == 1


def test_graph_submission_and_unknown_result(monkeypatch):
    from contextlib import nullcontext
    from email.parser import BytesParser
    import base64
    from urllib.error import HTTPError
    a = account("graph")
    cfg = dict(enabled=True, provider=a.provider, email=a.email)
    monkeypatch.setattr(send.OAuthTokenClient, "get_access_token", lambda self: uuid4().hex)
    monkeypatch.setattr(send, "get_credential_store", lambda: None)
    requests = []

    def post(req, **kwargs):
        requests.append(req)
        parsed = BytesParser(policy=send.policy.default).parsebytes(base64.b64decode(req.data))
        assert parsed["Subject"] == "测试投递"
        assert parsed["Bcc"] == "private@example.com"
        assert "中文正文" in parsed.get_content()
        assert kwargs["max_redirects"] == 0
        if len(requests) == 2:
            raise TimeoutError()
        if len(requests) == 3:
            raise HTTPError(req.full_url, 400, "", {}, None)
        return nullcontext(SimpleNamespace(status=202))

    monkeypatch.setattr(send, "urlopen_outbound", post)
    for expected in ("accepted", "unknown", "rejected"):
        assert send.submit(a, cfg, message()).state == expected
    assert len(requests) == 3


def test_missing_grant_leaves_prior_credentials_untouched():
    from mail_core.accounts.microsoft_oauth import stage_verified_response
    flow = {"enable_sending": True}
    ok, _, detail = stage_verified_response(flow, {
        "scope": send.oauth_scope(False), "access_token": uuid4().hex, "refresh_token": uuid4().hex,
    }, 0)
    assert not ok and "Mail.Send" in detail and "staged_credentials" not in flow


def test_graph_uncertain_protocol_and_refuses_redirect(monkeypatch):
    from http.client import BadStatusLine
    a = account("graph")
    cfg = dict(enabled=True, provider=a.provider, email=a.email)
    monkeypatch.setattr(send.OAuthTokenClient, "get_access_token", lambda self: uuid4().hex)
    monkeypatch.setattr(send, "get_credential_store", lambda: None)

    def malformed(*args, **kwargs):
        raise BadStatusLine("incomplete")

    def redirect(*args, **kwargs):
        kwargs["redirect_validator"]("https://example.org/")
        pytest.fail("followed a redirect")

    for opener in (malformed, redirect):
        monkeypatch.setattr(send, "urlopen_outbound", opener)
        assert send.submit(a, cfg, message()).state == "unknown"


def test_graph_allows_initial_destination_but_never_redirects(monkeypatch):
    from contextlib import nullcontext
    import urllib.request
    from mail_core.net.http_client import _SecurityRedirectHandler
    from mail_core.net.policy import NetworkSecurityError

    actual = []
    def local_opener(*handlers):
        redirect = next(h for h in handlers if isinstance(h, _SecurityRedirectHandler))
        def accept(req, **opts):
            actual.append(req.full_url)
            with pytest.raises(NetworkSecurityError):
                redirect.http_error_302(req, None, 302, "", {"Location": req.full_url})
            return nullcontext(SimpleNamespace(status=202))
        return SimpleNamespace(open=accept)

    monkeypatch.setattr(urllib.request, "build_opener", local_opener)
    monkeypatch.setattr(send.OAuthTokenClient, "get_access_token", lambda self: uuid4().hex)
    monkeypatch.setattr(send, "get_credential_store", lambda: None)
    a = account("graph")
    config = dict(enabled=True, provider=a.provider, email=a.email)
    assert send.submit(a, config, message()).state == "accepted"
    assert actual == ["https://graph.microsoft.com/v1.0/me/sendMail"]
