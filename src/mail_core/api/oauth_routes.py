"OAuth2 authorization flow & callback HTTP routes for mail-core (t054)."

from __future__ import annotations
import html
import logging
import os
import secrets
from dataclasses import asdict
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from mail_core.accounts import enqueue_account_sync
from mail_core.accounts.microsoft_oauth import exchange_redirect_url_for_tokens
from mail_core.accounts.oauth_flow import (
    cancel_oauth_flow,
    complete_oauth_callback,
    get_active_oauth_flow,
    get_oauth_flow_status,
    get_oauth_metadata,
    start_oauth_flow,
)
from mail_core.api.accounts import AccountOut
from mail_core.api.deps import require_auth
from mail_core.mail.domain.enums import ExecutionOrigin
from mail_core.db.session import get_session_factory
from mail_core.mail.application.accounts import create_account_app, update_account_app
from mail_core.mail.storage.models import Account, AccountGroup
from mail_core.security.auth import AuthPrincipal
from mail_core.security.redact import safe_error

log = logging.getLogger("mail_core.api.oauth_routes")


def prevent_oauth_cache(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"


router = APIRouter(tags=["accounts-oauth"], dependencies=[Depends(prevent_oauth_cache)])


class OAuthMetadataOut(BaseModel):
    provider: str
    runtime_mode: Literal["web"]
    default_client_type: Literal["public", "confidential"]
    redirect_uri: str | None = None
    callback_path: str
    origin_configured: bool
    notice: str | None = None
    microsoft_client_id: str | None = None


class OAuthStartIn(BaseModel):
    enable_sending: bool = False
    provider: str = Field(default="microsoft", max_length=32)
    intent: Literal["create", "reauthorize"] = "create"
    account_id: UUID | None = None
    email_hint: str | None = Field(default=None, max_length=320)
    group_id: UUID | None = None
    client_type: Literal["public", "confidential"] | None = None
    client_id: str | None = Field(default=None, max_length=512)
    client_secret: str | None = Field(default=None, max_length=512)
    method: Literal["authorization_code", "device_code"] = "authorization_code"
    tenant: str | None = Field(default=None, max_length=253)


class OAuthStartOut(BaseModel):
    flow_id: str
    provider: str
    intent: Literal["create", "reauthorize"]
    status: str
    auth_url: str
    redirect_uri: str
    client_type: Literal["public", "confidential"]
    expires_at: float
    method: Literal["authorization_code", "device_code"] = "authorization_code"
    tenant: str | None = None
    user_code: str | None = None
    verification_uri: str | None = None


class OAuthFlowStatusOut(BaseModel):
    flow_id: str
    provider: str
    intent: Literal["create", "reauthorize"]
    account_id: str | None = None
    group_id: str | None = None
    client_type: Literal["public", "confidential"]
    client_id: str
    status: Literal[
        "pending", "authorized", "failed", "expired", "cancelled", "consumed"
    ]
    verified_email: str | None = None
    error: str | None = None
    redirect_uri: str
    expires_at: float
    method: Literal["authorization_code", "device_code"] = "authorization_code"
    tenant: str | None = None
    user_code: str | None = None
    verification_uri: str | None = None


class OAuthActiveOut(BaseModel):
    flow: OAuthFlowStatusOut | None = None


class OAuthCancelOut(BaseModel):
    ok: bool = True
    status: str = "cancelled"


class ExchangeRedirectUrlRequest(BaseModel):
    "p056: pasted Microsoft redirect URL exchanged for a Graph account."

    redirected_url: str = Field(max_length=8192)
    group_id: str | None = Field(default=None, max_length=64)
    client_id: str | None = Field(default=None, max_length=512)
    redirect_uri: str | None = Field(default=None, max_length=2048)


def _find_graph_account_id(email: str) -> UUID | None:
    if not (os.environ.get("MAIL_CORE_DATABASE_URL") or "").strip():
        return None
    with get_session_factory()() as session:
        return session.scalar(
            select(Account.id).where(Account.email == email.strip().lower())
        )


def _ensure_group_exists(group_id: UUID) -> None:
    if not (os.environ.get("MAIL_CORE_DATABASE_URL") or "").strip():
        return
    with get_session_factory()() as session:
        if session.get(AccountGroup, group_id) is None:
            raise LookupError("group not found")


def _enqueue_sync_best_effort(account_id: UUID) -> None:
    try:
        with get_session_factory()() as session:
            enqueue_account_sync(
                session, account_id, execution_origin=ExecutionOrigin.FOREGROUND
            )
            session.commit()
    except Exception as exc:
        log.warning(
            "initial sync enqueue failed for account %s: %s",
            account_id,
            safe_error(exc),
        )


def _save_redirect_exchange_account(
    *,
    email: str,
    client_id: str,
    refresh_token: str,
    group_id: UUID | None,
    principal: AuthPrincipal,
    provider_aliases: list[str] | None = None,
):
    credentials = {"client_id": client_id, "refresh_token": refresh_token}
    config = {"provider_profile": "microsoft", "oauth_client_type": "public"}
    if group_id is not None:
        _ensure_group_exists(group_id)
    existing_id = _find_graph_account_id(email)
    if existing_id is None:
        try:
            return create_account_app(
                email=email,
                provider="graph",
                group_id=group_id,
                config=config,
                credentials=credentials,
                principal=principal,
                provider_aliases=provider_aliases,
            )
        except IntegrityError:
            existing_id = _find_graph_account_id(email)
            if existing_id is None:
                raise
    dto = update_account_app(
        existing_id,
        group_id=group_id,
        config=config,
        credentials=credentials,
        clear_credentials=["client_secret"],
        principal=principal,
        provider_aliases=provider_aliases,
    )
    if dto.sync_enabled:
        _enqueue_sync_best_effort(existing_id)
    return dto


def _callback_html(
    ok: bool, message: str, provider: str = "microsoft", *, nonce: str
) -> str:
    safe_nonce = html.escape(nonce, quote=True)
    safe_msg = html.escape(message)
    label = "Microsoft"
    title = f"{label} 授权已完成" if ok else f"{label} 授权未完成"
    badge = "授权已核实并暂存" if ok else "授权未完成"
    color = "#10b981" if ok else "#ef4444"
    return f'<!doctype html>\n<html lang="zh-CN">\n<head>\n  <meta charset="utf-8" />\n  <meta name="viewport" content="width=device-width, initial-scale=1" />\n  <meta name="referrer" content="no-referrer" />\n  <title>{title} - kkmail</title>\n  <style nonce="{safe_nonce}">\n    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: #0f172a; color: #f8fafc; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; padding: 16px; box-sizing: border-box; }}\n    main {{ max-width: 460px; width: 100%; background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 24px; box-sizing: border-box; }}\n    .badge {{ display: inline-block; font-size: 12px; font-weight: 600; color: {color}; border: 1px solid {color}; border-radius: 999px; padding: 2px 10px; margin-bottom: 12px; }}\n    h1 {{ font-size: 18px; margin: 0 0 10px; }}\n    p {{ font-size: 14px; line-height: 1.6; color: #cbd5e1; margin: 0 0 16px; word-break: break-word; }}\n    a.btn {{ display: inline-block; background: #3b82f6; color: #fff; text-decoration: none; padding: 8px 16px; border-radius: 6px; font-size: 14px; }}\n  </style>\n</head>\n<body>\n  <main>\n    <span class="badge">{badge}</span>\n    <h1>{title}</h1>\n    <p id="oauth-callback-message">{safe_msg}</p>\n    <p>可关闭此页面并返回 kkmail。</p>\n    <a class="btn" id="oauth-return-link" href="/#oauth-return">返回 kkmail</a>\n  </main>\n  <script nonce="{safe_nonce}">\n    if (window.history && window.history.replaceState) {{\n      window.history.replaceState(null, "", window.location.pathname);\n    }}\n  </script>\n</body>\n</html>'


@router.get("/api/accounts/oauth/metadata", response_model=OAuthMetadataOut)
def api_oauth_metadata(
    provider: str = Query("microsoft", max_length=32),
    _principal: AuthPrincipal = Depends(require_auth),
) -> OAuthMetadataOut:
    try:
        data = get_oauth_metadata(provider)
        return OAuthMetadataOut(**data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/accounts/oauth/active", response_model=OAuthActiveOut)
def api_oauth_active(
    principal: AuthPrincipal = Depends(require_auth),
) -> OAuthActiveOut:
    try:
        view = get_active_oauth_flow(principal)
        return OAuthActiveOut(flow=OAuthFlowStatusOut(**view) if view else None)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/api/accounts/oauth/start", response_model=OAuthStartOut)
def api_oauth_start(
    body: OAuthStartIn, principal: AuthPrincipal = Depends(require_auth)
) -> OAuthStartOut:
    try:
        res = start_oauth_flow(
            principal,
            provider=body.provider,
            intent=body.intent,
            account_id=body.account_id,
            email_hint=body.email_hint,
            group_id=body.group_id,
            client_type=body.client_type,
            client_id=body.client_id,
            client_secret=body.client_secret,
            method=body.method,
            tenant=body.tenant,
            enable_sending=body.enable_sending,
        )
        return OAuthStartOut(**res)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/accounts/oauth/exchange-redirect-url", response_model=AccountOut)
def api_exchange_redirect_url(
    body: ExchangeRedirectUrlRequest, principal: AuthPrincipal = Depends(require_auth)
) -> AccountOut:
    group_uuid: UUID | None = None
    if body.group_id and body.group_id.strip():
        try:
            group_uuid = UUID(body.group_id.strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail="所属分组无效，请重新选择分组"
            ) from exc
    exchange_kwargs: dict[str, str] = {}
    if body.redirect_uri and body.redirect_uri.strip():
        exchange_kwargs["redirect_uri"] = body.redirect_uri.strip()
    try:
        tokens = exchange_redirect_url_for_tokens(
            body.redirected_url, body.client_id, **exchange_kwargs
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        log.error("microsoft redirect exchange failed: %s", safe_error(exc))
        raise HTTPException(
            status_code=502, detail="Microsoft 令牌交换失败，请检查网络后重试。"
        ) from None
    email = str(tokens["email"])
    try:
        dto = _save_redirect_exchange_account(
            email=email,
            client_id=str(tokens["client_id"]),
            refresh_token=str(tokens["refresh_token"]),
            group_id=group_uuid,
            principal=principal,
            provider_aliases=list(tokens.get("provider_aliases") or ()),
        )
        return AccountOut(**asdict(dto))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/accounts/oauth/flows/{flow_id}", response_model=OAuthFlowStatusOut)
def api_oauth_flow_status(
    flow_id: str, principal: AuthPrincipal = Depends(require_auth)
) -> OAuthFlowStatusOut:
    try:
        view = get_oauth_flow_status(flow_id, principal)
        return OAuthFlowStatusOut(**view)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post(
    "/api/accounts/oauth/flows/{flow_id}/poll", response_model=OAuthFlowStatusOut
)
def api_oauth_device_poll(
    flow_id: str, principal: AuthPrincipal = Depends(require_auth)
) -> OAuthFlowStatusOut:
    from mail_core.accounts.device_oauth import DevicePollTooSoon, poll_device_flow

    try:
        return OAuthFlowStatusOut(**poll_device_flow(flow_id, principal))
    except DevicePollTooSoon as exc:
        raise HTTPException(
            429,
            detail="设备码轮询间隔尚未到达，请稍后重试。",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post(
    "/api/accounts/oauth/flows/{flow_id}/cancel", response_model=OAuthCancelOut
)
def api_oauth_flow_cancel(
    flow_id: str, principal: AuthPrincipal = Depends(require_auth)
) -> OAuthCancelOut:
    try:
        res = cancel_oauth_flow(flow_id, principal)
        return OAuthCancelOut(**res)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/api/accounts/oauth/callback/{provider}", response_class=HTMLResponse)
def api_oauth_callback(
    provider: str,
    state: str | None = Query(default=None, max_length=256),
    code: str | None = Query(default=None, max_length=2048),
    error: str | None = Query(default=None, max_length=256),
    error_description: str | None = Query(default=None, max_length=1024),
) -> HTMLResponse:
    ok, status_code, message = complete_oauth_callback(
        provider,
        state=state,
        code=code,
        error=error,
        error_description=error_description,
    )
    nonce = secrets.token_urlsafe(24)
    headers = {
        "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
        "Pragma": "no-cache",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": f"default-src 'none'; style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    }
    return HTMLResponse(
        content=_callback_html(ok, message, provider, nonce=nonce),
        status_code=status_code,
        headers=headers,
    )
