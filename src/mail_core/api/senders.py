"""Session-only sender settings. Messages are submitted by the outbox only."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import String, cast, select

from mail_core.accounts.submission import (
    SMTPSettings, sender_config, set_sender, smtp_login, smtp_secret,
)
from mail_core.api.deps import require_auth
from mail_core.db.session import get_session_factory
from mail_core.mail.storage.models import Account, AppSetting, CredentialSecret


def _session_only(principal=Depends(require_auth)):
    if principal.via != "session":
        raise HTTPException(403, "请使用网页登录")


router = APIRouter(prefix="/api/senders", dependencies=[Depends(_session_only)])
_DEFAULT = "default_sender_id"
_HOSTS = {
    "gmail.com": "smtp.gmail.com", "googlemail.com": "smtp.gmail.com",
    "qq.com": "smtp.qq.com", "foxmail.com": "smtp.qq.com",
    "163.com": "smtp.163.com", "126.com": "smtp.126.com", "yeah.net": "smtp.yeah.net",
    "icloud.com": "smtp.mail.me.com", "yahoo.com": "smtp.mail.yahoo.com",
    "zoho.com": "smtp.zoho.com",
}


class SenderOut(BaseModel):
    id: UUID
    email: str
    provider: str
    enabled: bool
    available: bool
    is_default: bool
    host: str
    port: int
    username: str
    starttls: bool


def _sender(account, config, preferred):
    smtp = config.get("smtp", {})
    domain = account.email.rpartition("@")[2].lower()
    enabled = bool(config.get("enabled"))
    return SenderOut(
        id=account.id, email=account.email, provider=account.provider, enabled=enabled,
        available=enabled and account.sync_enabled, is_default=str(account.id) == preferred,
        host=smtp.get("host", _HOSTS.get(domain, "")),
        port=smtp.get("port", 587 if domain == "icloud.com" else 465),
        username=smtp.get("username", account.email),
        starttls=smtp.get("tls", "starttls" if domain == "icloud.com" else "implicit") == "starttls",
    )


@router.get("")
def senders() -> list[SenderOut]:
    with get_session_factory()() as session:
        default = session.get(AppSetting, _DEFAULT)
        # Keep joined records live in the identity map for read-only credential lookup.
        rows = session.execute(
            select(Account, CredentialSecret)
            .outerjoin(CredentialSecret, CredentialSecret.ref == "sender:" + cast(Account.id, String))
            .where(Account.provider.in_(["imap", "graph"]))
            .order_by(Account.id)
        ).all()
        return [
            _sender(account, sender_config(session, account) if secret else {}, default.value if default else None)
            for account, secret in rows
        ]


@router.post("/{account_id}/smtp")
def configure_smtp(account_id: UUID, body: SMTPSettings, test_only: bool = False) -> bool:
    with get_session_factory()() as session:
        account = session.get(Account, account_id)
        if not account or account.provider != "imap":
            raise HTTPException(404, "普通邮箱不存在")
        config = sender_config(session, account)
        try:
            password = smtp_secret(body, config.get("smtp", {}))
            smtp_login(account, body, password).close()
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if not test_only:
            account = session.get(Account, account_id, with_for_update=True, populate_existing=True)
            if account is None:
                raise HTTPException(404, "账号已删除")
            if sender_config(session, account) != config:
                raise HTTPException(409, "发信配置已变化，请重新测试")
            set_sender(session, account, {**body.model_dump(exclude={"password"}), "password": password})
            session.commit()
    return True


@router.post("/{account_id}/disable")
def disable_sending(account_id: UUID) -> bool:
    with get_session_factory()() as session:
        account = session.get(Account, account_id, with_for_update=True)
        if not account:
            raise HTTPException(404, "账号不存在")
        set_sender(session, account, enabled=False)
        default = session.get(AppSetting, _DEFAULT)
        if default and default.value == str(account_id):
            session.delete(default)
        session.commit()
    return True


@router.post("/{account_id}/default")
def default_sender(account_id: UUID) -> bool:
    with get_session_factory()() as session:
        account = session.get(Account, account_id)
        if not account or not account.sync_enabled or not sender_config(session, account).get("enabled"):
            raise HTTPException(400, "请先启用该账号发信")
        session.merge(AppSetting(key=_DEFAULT, value=str(account.id)))
        session.commit()
    return True
