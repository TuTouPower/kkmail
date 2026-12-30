"""Authenticated, single-attempt mail submission. No public send endpoint."""
from __future__ import annotations

import base64
from http.client import HTTPException
import json
import smtplib
import ssl
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from typing import Literal
from urllib.error import HTTPError
from urllib.request import Request

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from mail_core.accounts.microsoft_oauth import MICROSOFT_SCOPE
from mail_core.net.dialer import dial_stream
from mail_core.net.http_client import urlopen_outbound
from mail_core.net.policy import NetworkSecurityError
from mail_core.net.proxy import resolve_outbound_proxy
from mail_core.providers.oauth import OAuthTokenClient
from mail_core.security.credentials import get_credential_store


def oauth_scope(send: bool) -> str:
    return MICROSOFT_SCOPE + (" https://graph.microsoft.com/Mail.Send" if send else "")


class SMTPSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    host: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}$")
    port: int = Field(default=465, ge=1, le=65535)
    tls: Literal["implicit", "starttls"] = "implicit"
    username: str = Field(min_length=1, max_length=320, pattern=r"^[^\r\n\x00]+$")
    password: SecretStr | None = None


def smtp_secret(settings: SMTPSettings, saved: dict) -> str:
    password = settings.password and settings.password.get_secret_value()
    if password:
        return password
    endpoint = settings.model_dump(exclude={"password"})
    if all(saved.get(k) == v for k, v in endpoint.items()) and saved.get("password"):
        return saved["password"]
    raise ValueError("请为当前发信服务器和账号重新输入凭据")


@dataclass(frozen=True)
class SubmissionResult:
    state: Literal["accepted", "partial", "rejected", "unknown"]
    refused: tuple[str, ...] = ()


def _check_sender(account, mail: EmailMessage) -> None:
    if any(key in mail for key in ("Sender", "Return-Path")) or any(
        k.lower().startswith("resent-") for k in mail
    ):
        raise ValueError("发件身份不匹配")
    senders = [a.addr_spec for h in mail.get_all("From", []) for a in h.addresses]
    if senders != [account.email]:
        raise ValueError("发件身份不匹配")


def envelope(account, mail: EmailMessage) -> list[str]:
    _check_sender(account, mail)
    return recipient_addresses(mail)


def recipient_addresses(mail: EmailMessage) -> list[str]:
    recipients = []
    for key in ("To", "Cc", "Bcc"):
        for header in mail.get_all(key, []):
            if header.defects:
                raise ValueError("收件地址无效")
            for address in header.addresses:
                if not address.username or not address.domain:
                    raise ValueError("收件地址无效")
                recipients.append(address.addr_spec)
    if not recipients or len(recipients) != len({r.casefold() for r in recipients}):
        raise ValueError("收件人为空或重复")
    return recipients


class _SMTP(smtplib.SMTP):
    def _get_socket(self, host, port, timeout):
        return dial_stream(host, port, tls=self.implicit, proxy=self.proxy, io_timeout=timeout)


def smtp_login(account, settings: SMTPSettings, password: str) -> _SMTP:
    config = account.config or {}
    client = _SMTP(local_hostname="localhost", timeout=30)
    client.implicit = settings.tls == "implicit"
    client.proxy = resolve_outbound_proxy(
        settings.host, settings.port, explicit_proxy=config.get("outbound_proxy"),
        proxy_mode=config.get("proxy_mode"),
    )
    try:
        client._host = settings.host
        code, _ = client.connect(settings.host, settings.port)
        if code != 220:
            raise ValueError("发信服务器未就绪")
        if not client.implicit:
            client.starttls(context=ssl.create_default_context())
        client.login(settings.username, password)
        return client
    except Exception as exc:
        client.close()
        if isinstance(exc, smtplib.SMTPAuthenticationError):
            raise ValueError("发信认证失败，请检查用户名和授权码") from None
        if isinstance(exc, smtplib.SMTPNotSupportedError):
            raise ValueError("无法连接发信服务器，请检查 STARTTLS 与认证方式") from None
        if isinstance(exc, ssl.SSLError):
            raise ValueError("无法连接发信服务器，请检查证书和加密方式") from None
        raise ValueError("无法连接发信服务器，请检查地址、端口和网络") from None


_SEND_URL = "https://graph.microsoft.com/v1.0/me/sendMail"


def _validate_submission_url(target: str) -> None:
    if target != _SEND_URL:
        raise NetworkSecurityError("Graph submission redirect denied")


def _graph(account, mail):
    cfg = account.config or {}
    proxy, mode = cfg.get("outbound_proxy"), cfg.get("proxy_mode")
    client = OAuthTokenClient(credential_ref=account.credential_ref, store=get_credential_store(),
                              outbound_proxy=proxy, proxy_mode=mode)
    try:
        token = client.get_access_token()
    except Exception:
        raise ValueError("微软发信授权不可用，请重新授权") from None
    request = Request(
        _SEND_URL,
        data=base64.b64encode(mail.as_bytes(policy=policy.SMTP)),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "text/plain"},
    )
    try:
        with urlopen_outbound(request, explicit_proxy=proxy, proxy_mode=mode,
                              max_redirects=0, redirect_validator=_validate_submission_url, timeout=30) as response:
            return SubmissionResult("accepted" if response.status == 202 else "unknown")
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise ValueError("微软发信授权不可用，请重新授权") from None
        return SubmissionResult("rejected" if 400 <= exc.code < 500 else "unknown")
    except (OSError, HTTPException, NetworkSecurityError):
        return SubmissionResult("unknown")


def submit(account, config: dict, mail: EmailMessage) -> SubmissionResult:
    """Called by the outbox with a freshly loaded account and private configuration."""
    if (
        not account.sync_enabled
        or not config.get("enabled")
        or config.get("email") != account.email
        or config.get("provider") != account.provider
    ):
        raise ValueError("当前账号不可发信")
    recipients = envelope(account, mail)
    if account.provider == "graph":
        return _graph(account, mail)
    if account.provider != "imap":
        raise ValueError("不支持此账号发信")
    settings = SMTPSettings.model_validate(config["smtp"])
    client = smtp_login(account, settings, smtp_secret(settings, {}))
    try:
        refused = client.send_message(mail, from_addr=account.email, to_addrs=recipients)
        return SubmissionResult("partial" if refused else "accepted", tuple(refused))
    except smtplib.SMTPRecipientsRefused as exc:
        return SubmissionResult("rejected", tuple(exc.recipients))
    except smtplib.SMTPResponseException:
        return SubmissionResult("rejected")
    except OSError:
        return SubmissionResult("unknown")
    finally:
        client.close()


def sender_config(session, account):
    from mail_core.security.credentials import CompositeCredentialStore, DbCredentialStore

    store = get_credential_store()
    ref = f"sender:{account.id}"
    try:
        if isinstance(store, (CompositeCredentialStore, DbCredentialStore)):
            raw = store.get_secret(ref, session=session)
        else:
            raw = store.get_secret(ref)
    except KeyError:
        return {}
    data = json.loads(raw)
    if data.get("email") != account.email or data.get("provider") != account.provider:
        return {}
    return data


def set_sender(session, account, smtp=None, *, enabled=True):
    from mail_core.security.credentials import save_json_secret

    data = dict(enabled=enabled, email=account.email, provider=account.provider)
    if smtp is not None:
        data["smtp"] = smtp
    save_json_secret(get_credential_store(), f"sender:{account.id}", data, session=session)


def submit_for_account(session, account_id, mail):
    from mail_core.mail.storage.models import Account

    # Serialize with reauthorization, manual credential edits and account removal.
    # No credential lock is held while the token client opens its own transaction.
    account = session.get(Account, account_id, populate_existing=True, with_for_update=True)
    if not account:
        raise ValueError("发件账号不存在")
    return submit(account, sender_config(session, account), mail)
