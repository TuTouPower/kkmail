from __future__ import annotations
import base64
import hashlib
import ipaddress
import logging
import os
import re
import secrets
import time
from typing import Any, Callable
from urllib.parse import urlencode, urlsplit
import uuid
from sqlalchemy import select
from sqlalchemy.orm import Session
from mail_core.security.credentials import (
    CompositeCredentialStore,
    CredentialStore,
    DbCredentialStore,
    DictCredentialStore,
    credential_edit,
    get_credential_store,
    load_json_secret,
    save_json_secret,
)
from mail_core.db.session import get_session_factory
from mail_core.mail.domain.enums import CredentialState
from mail_core.mail.storage.models import Account, AccountGroup
from mail_core.providers.oauth import default_urllib_token_post, urllib_json_request
from mail_core.security.auth import AuthPrincipal, get_session_epoch

log = logging.getLogger("mail_core.accounts.oauth_flow")
FLOW_TTL_SECONDS = 600.0
EXPIRED_FLOW_MESSAGE = "授权流程已超过 10 分钟有效期，请重新发起授权。"
_STATE_RE = re.compile("^[A-Za-z0-9_-]{16,128}$")
_unit_memory_store = DictCredentialStore()
TokenPostFn = Callable[[str, dict[str, str]], dict[str, Any]]
ProfileGetFn = Callable[[str, str], dict[str, Any]]
_token_http_post: TokenPostFn | None = None
_profile_http_get: ProfileGetFn | None = None
_memory_fallback_warned = False


def set_oauth_http_hooks(
    *, token_post: TokenPostFn | None = None, profile_get: ProfileGetFn | None = None
) -> None:
    global _token_http_post, _profile_http_get
    _token_http_post = token_post
    _profile_http_get = profile_get


def reset_oauth_flow_state() -> None:
    global _token_http_post, _profile_http_get, _memory_fallback_warned
    _token_http_post = None
    _profile_http_get = None
    _memory_fallback_warned = False
    _unit_memory_store._mapping.clear()


def _flow_store() -> CredentialStore:
    global _memory_fallback_warned
    store = get_credential_store()
    if (
        isinstance(store, CompositeCredentialStore)
        and isinstance(store.db, DbCredentialStore)
        and (not (os.environ.get("MAIL_CORE_DATABASE_URL") or "").strip())
    ):
        if not _memory_fallback_warned:
            _memory_fallback_warned = True
            log.warning(
                "OAuth flow store falling back to in-process in-memory plaintext store because MAIL_CORE_DATABASE_URL is not set: flow data (including client_secret and staged tokens) is non-durable, held in plaintext, and lost on restart; configure MAIL_CORE_DATABASE_URL for durable storage"
            )
        return _unit_memory_store
    return store


def _delete_ref(
    store: CredentialStore, ref: str, *, session: Session | None = None
) -> None:
    try:
        store.delete_secret(ref, session=session)
    except TypeError:
        store.delete_secret(ref)
    except KeyError:
        pass


def _clear_matching_active_pointer(
    store: CredentialStore,
    sess_key: str,
    flow_id: str,
    *,
    session: Session | None = None,
) -> None:
    with credential_edit(store, f"oauth_active:{sess_key}", session=session) as active:
        if active.get("flow_id") == flow_id:
            active.clear()


def _cancel_superseded_pending_flow(
    store: CredentialStore, sess_key: str, *, keep_flow_id: str
) -> None:
    try:
        pointer = load_json_secret(store, f"oauth_active:{sess_key}")
    except KeyError:
        return
    old_flow_id = str(pointer.get("flow_id") or "").strip()
    if not old_flow_id or old_flow_id == keep_flow_id:
        return
    try:
        old_flow = load_json_secret(store, f"oauth_flow:{old_flow_id}")
    except KeyError:
        return
    if str(old_flow.get("status") or "pending") != "pending":
        return
    old_state = str(old_flow.get("state") or "").strip()
    _delete_ref(store, f"oauth_flow:{old_flow_id}")
    if old_state:
        _delete_ref(store, f"oauth_state:{old_state}")


def session_binding_key(principal: AuthPrincipal | None) -> str:
    if principal is None:
        raise PermissionError("authentication required")
    if principal.via == "session" and principal.csrf_token:
        digest = hashlib.sha256(principal.csrf_token.encode("utf-8")).hexdigest()
        return f"session:{digest}"
    if principal.via == "api_key" and principal.api_key_digest:
        return f"api_key:{principal.api_key_digest}"
    raise PermissionError("authentication required")


def _verify_flow_owner(flow: dict[str, Any], principal: AuthPrincipal | None) -> None:
    if not flow:
        raise LookupError("OAuth 授权流程不存在或已失效")
    if flow.get("session_key") != session_binding_key(principal):
        raise PermissionError("无权访问其他会话发起的 OAuth 授权流程")
    if int(flow.get("session_epoch") or 0) != get_session_epoch():
        raise PermissionError("当前登录会话已失效，请重新登录后再发起授权")


def _validate_public_origin(raw_origin: str) -> str | None:
    parts = urlsplit(raw_origin)
    allow_loopback = os.environ.get(
        "MAIL_CORE_ALLOW_LOOPBACK_OAUTH_ORIGIN", ""
    ).strip().lower() in ("1", "true", "yes", "on")
    host = (parts.hostname or "").lower()
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    loopback_host = (
        host == "localhost"
        or host.endswith(".localhost")
        or bool(address and address.is_loopback)
    )
    local_hostname = loopback_host or host.endswith(".local")
    non_public_ip = bool(address and (not address.is_global))
    allowed_local_ip = bool(
        allow_loopback and address and (address.is_loopback or address.is_link_local)
    )
    if (
        local_hostname
        and (not allow_loopback)
        or (non_public_ip and (not allowed_local_ip))
    ):
        return None
    valid_scheme = parts.scheme == "https" or (
        parts.scheme == "http" and allow_loopback and loopback_host
    )
    if (
        not host
        or not valid_scheme
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or (parts.path not in ("", "/"))
    ):
        return None
    return f"{parts.scheme}://{parts.netloc}"


def get_oauth_metadata(provider: str = "microsoft") -> dict[str, Any]:
    from mail_core.accounts.microsoft_oauth import default_microsoft_client_id

    norm = (provider or "").strip().lower()
    if norm != "microsoft":
        raise ValueError(f"不支持的 OAuth 供应商: {provider}")
    callback_path = f"/api/accounts/oauth/callback/{norm}"
    microsoft_client_id = default_microsoft_client_id()
    raw_origin = (os.environ.get("MAIL_CORE_PUBLIC_ORIGIN") or "").strip()
    if not raw_origin:
        return {
            "provider": norm,
            "runtime_mode": "web",
            "default_client_type": "confidential",
            "redirect_uri": None,
            "callback_path": callback_path,
            "origin_configured": False,
            "notice": f"自托管网页部署需配置可信 HTTPS 公网 Origin（MAIL_CORE_PUBLIC_ORIGIN），固定回调路径为 {callback_path}",
            "microsoft_client_id": microsoft_client_id,
        }
    clean_origin = _validate_public_origin(raw_origin)
    if not clean_origin:
        return {
            "provider": norm,
            "runtime_mode": "web",
            "default_client_type": "confidential",
            "redirect_uri": None,
            "callback_path": callback_path,
            "origin_configured": False,
            "notice": "MAIL_CORE_PUBLIC_ORIGIN 必须为可信 HTTPS 公网 Origin（不得包含路径或指向未授权 loopback）",
            "microsoft_client_id": microsoft_client_id,
        }
    return {
        "provider": norm,
        "runtime_mode": "web",
        "default_client_type": "confidential",
        "redirect_uri": f"{clean_origin}{callback_path}",
        "callback_path": callback_path,
        "origin_configured": True,
        "notice": None,
        "microsoft_client_id": microsoft_client_id,
    }


def _load_account_for_reauthorize(
    account_id: uuid.UUID, provider: str = "microsoft"
) -> tuple[str, str | None, dict[str, Any], dict[str, Any]]:
    if not (os.environ.get("MAIL_CORE_DATABASE_URL") or "").strip():
        raise LookupError("account not found")
    with get_session_factory()() as session:
        acc = session.get(Account, account_id)
        if acc is None:
            raise LookupError("account not found")
        expected = "graph"
        if (acc.provider or "").lower() != expected:
            raise ValueError(
                f"仅已有 {expected} 账户支持对应 OAuth 重新授权，不能切换账户协议"
            )
        saved: dict[str, Any] = {}
        if acc.credential_ref:
            try:
                saved = load_json_secret(get_credential_store(), acc.credential_ref)
            except KeyError:
                saved = {}
        return (
            acc.email.strip().lower(),
            str(acc.group_id) if acc.group_id else None,
            dict(acc.config or {}),
            saved,
        )


def _email_exists(email: str) -> bool:
    if not (os.environ.get("MAIL_CORE_DATABASE_URL") or "").strip():
        return False
    with get_session_factory()() as session:
        return (
            session.scalar(
                select(Account.id).where(Account.email == email.strip().lower())
            )
            is not None
        )


def _validate_oauth_start_request(
    principal: AuthPrincipal,
    provider: str,
    intent: str,
    method: str,
    enable_sending: bool,
) -> str:
    if enable_sending and (intent != "reauthorize" or principal.via != "session"):
        raise ValueError("请登录后为已有微软账号启用发信")
    norm_provider = (provider or "").strip().lower()
    if norm_provider != "microsoft":
        raise ValueError(f"不支持的 OAuth 供应商: {provider}")
    if intent not in ("create", "reauthorize"):
        raise ValueError("无效的 OAuth 授权用途")
    if method not in ("authorization_code", "device_code"):
        raise ValueError("当前供应商不支持此登录方式")
    return norm_provider


def _resolve_oauth_target(
    intent: str,
    norm_provider: str,
    account_id: uuid.UUID | None,
    email_hint: str | None,
    group_id: uuid.UUID | None,
) -> tuple[str | None, str | None, dict[str, Any], dict[str, Any]]:
    target_email = (email_hint or "").strip().lower() or None
    effective_group_id = str(group_id) if group_id else None
    saved_config: dict[str, Any] = {}
    saved_creds: dict[str, Any] = {}
    if intent == "reauthorize":
        if account_id is None:
            raise ValueError("重新授权必须指定目标账户 ID")
        target_email, existing_group, saved_config, saved_creds = (
            _load_account_for_reauthorize(account_id, norm_provider)
        )
        effective_group_id = effective_group_id or existing_group
    elif account_id is not None:
        raise ValueError("新增账户流程不能指定已有账户 ID")
    return target_email, effective_group_id, saved_config, saved_creds


def _resolve_oauth_client(
    device: bool,
    client_type: str | None,
    client_id: str | None,
    client_secret: str | None,
    meta: dict[str, Any],
    saved_config: dict[str, Any],
    saved_creds: dict[str, Any],
) -> tuple[str, str, str]:
    effective_client_type = (
        "public"
        if device
        else (client_type or "").strip()
        or str(saved_config.get("oauth_client_type") or "").strip()
        or str(meta["default_client_type"])
    )
    if effective_client_type not in ("public", "confidential") or (
        device and client_type == "confidential"
    ):
        raise ValueError(
            "设备码登录需使用允许公共客户端流程的 Client ID；不使用 Client Secret"
        )
    if not device and effective_client_type != meta["default_client_type"]:
        raise ValueError(
            "微软浏览器登录需使用与运行环境匹配的应用：网页选择 Web 机密客户端；设备码请选择设备码登录；粘贴重定向链接请使用简化授权流程"
        )
    cid = (client_id or "").strip() or str(saved_creds.get("client_id") or "").strip()
    csecret = (
        ""
        if device
        else (client_secret or "").strip()
        or (
            str(saved_creds.get("client_secret") or "").strip()
            if effective_client_type == "confidential"
            else ""
        )
    )
    missing = [
        name
        for condition, name in (
            (not cid, "Client ID"),
            (
                not device
                and effective_client_type == "confidential"
                and (not csecret),
                "Client Secret",
            ),
            (
                not device and (not meta["redirect_uri"]),
                "可信回调地址 (MAIL_CORE_PUBLIC_ORIGIN)",
            ),
        )
        if condition
    ]
    if missing:
        raise ValueError(
            f"缺少 OAuth 配置项：{'、'.join(missing)}。请补齐配置或打开凭据帮助查看步骤。"
        )
    return effective_client_type, cid, csecret


def _begin_oauth_authorization(
    flow: dict[str, Any],
    device: bool,
    effective_tenant: str,
    target_email: str | None,
) -> str:
    if device:
        from mail_core.accounts.device_oauth import begin_device_authorization

        begin_device_authorization(flow)
        return str(flow["verification_uri"])
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    flow.update(state=state, code_verifier=verifier)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    from mail_core.accounts.microsoft_oauth import authority

    params = {
        "response_type": "code",
        "client_id": flow["client_id"],
        "redirect_uri": flow["redirect_uri"],
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
        "scope": flow["requested_scope"],
    }
    auth_uri = authority(str(effective_tenant)) + "/authorize"
    if target_email:
        params["login_hint"] = target_email
    return f"{auth_uri}?{urlencode(params)}"


def start_oauth_flow(
    principal: AuthPrincipal,
    *,
    provider: str = "microsoft",
    intent: str = "create",
    account_id: uuid.UUID | None = None,
    email_hint: str | None = None,
    group_id: uuid.UUID | None = None,
    client_type: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
    method: str = "authorization_code",
    tenant: str | None = None,
    enable_sending: bool = False,
) -> dict[str, Any]:
    norm_provider = _validate_oauth_start_request(
        principal, provider, intent, method, enable_sending
    )
    device = method == "device_code"
    meta = get_oauth_metadata(norm_provider)
    target_email, effective_group_id, saved_config, saved_creds = _resolve_oauth_target(
        intent, norm_provider, account_id, email_hint, group_id
    )
    effective_client_type, cid, csecret = _resolve_oauth_client(
        device, client_type, client_id, client_secret, meta, saved_config, saved_creds
    )
    from mail_core.accounts.microsoft_oauth import resolve_tenant

    effective_tenant = resolve_tenant(tenant, saved_config, saved_creds)
    if (
        intent == "reauthorize"
        and saved_creds.get("client_id")
        and (cid != saved_creds["client_id"])
    ):
        raise ValueError("重新授权的 Client ID 与原账户不一致，请使用原应用配置")
    flow_id = secrets.token_urlsafe(24)
    now = time.time()
    sess_key = session_binding_key(principal)
    from mail_core.accounts.submission import oauth_scope

    flow: dict[str, Any] = {
        "enable_sending": enable_sending,
        "requested_scope": oauth_scope(enable_sending),
        "flow_id": flow_id,
        "provider": norm_provider,
        "account_provider": "graph",
        "method": method,
        "tenant": effective_tenant,
        "intent": intent,
        "account_id": str(account_id) if account_id else None,
        "target_email": target_email,
        "group_id": effective_group_id,
        "client_type": effective_client_type,
        "client_id": cid,
        "client_secret": csecret,
        "redirect_uri": "" if device else str(meta["redirect_uri"]),
        "session_key": sess_key,
        "session_epoch": get_session_epoch(),
        "status": "pending",
        "code_consumed": False,
        "consumed": False,
        "verified_email": None,
        "error": None,
        "created_at": now,
        "expires_at": now + FLOW_TTL_SECONDS,
    }
    auth_url = _begin_oauth_authorization(flow, device, effective_tenant, target_email)
    store = _flow_store()
    save_json_secret(store, f"oauth_flow:{flow_id}", flow)
    if not device:
        save_json_secret(
            store,
            f"oauth_state:{flow['state']}",
            {
                "flow_id": flow_id,
                "provider": norm_provider,
                "expires_at": flow["expires_at"],
            },
        )
    _cancel_superseded_pending_flow(store, sess_key, keep_flow_id=flow_id)
    with credential_edit(store, f"oauth_active:{sess_key}") as active:
        active.clear()
        active.update({"flow_id": flow_id, "updated_at": now})
    return {**_public_flow_view(flow), "auth_url": auth_url}


def _call_token_endpoint(url: str, form: dict[str, str]) -> dict[str, Any]:
    if _token_http_post is not None:
        return _token_http_post(url, form)
    from mail_core.providers.connection_slots import (
        TrafficClass,
        default_permit_factory,
    )

    return default_urllib_token_post(
        "POST",
        url,
        form,
        {"Content-Type": "application/x-www-form-urlencoded"},
        permit_factory=default_permit_factory(),
        traffic_class=TrafficClass.FOREGROUND,
    )


def _call_profile_endpoint(url: str, access_token: str) -> dict[str, Any]:
    if _profile_http_get is not None:
        return _profile_http_get(url, access_token)
    from mail_core.providers.connection_slots import (
        TrafficClass,
        default_permit_factory,
    )

    res = urllib_json_request(
        "GET",
        url,
        None,
        {"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        permit_factory=default_permit_factory(),
        traffic_class=TrafficClass.FOREGROUND,
    )
    return res if isinstance(res, dict) else {}


def _call_optional_profile_endpoint(url: str, access_token: str) -> dict[str, Any]:
    """Short-timeout, non-retrying Graph lookup for optional static aliases (t0244)."""
    if _profile_http_get is not None:
        return _profile_http_get(url, access_token)
    from mail_core.providers.connection_slots import (
        TrafficClass,
        default_permit_factory,
    )

    res = urllib_json_request(
        "GET",
        url,
        None,
        {"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
        timeout=8.0,
        connect_timeout=5.0,
        max_retries=0,
        permit_factory=default_permit_factory(),
        traffic_class=TrafficClass.FOREGROUND,
    )
    return res if isinstance(res, dict) else {}


def _fail_flow(
    flow: dict[str, Any], message: str, *, status: str = "failed"
) -> tuple[bool, int, str]:
    flow["status"] = status
    flow["error"] = message
    flow.pop("staged_credentials", None)
    for key in ("client_secret", "code_verifier", "device_code"):
        flow.pop(key, None)
    return (False, 400, message)


def complete_oauth_callback(
    provider: str,
    *,
    state: str | None = None,
    code: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> tuple[bool, int, str]:
    norm_provider = (provider or "").strip().lower()
    if norm_provider != "microsoft":
        return (False, 400, "不支持的 OAuth 供应商回调。")
    clean_state = (state or "").strip()
    if not clean_state or not _STATE_RE.match(clean_state):
        return (False, 400, "授权回调缺少有效的 state 参数，已拒绝处理。")
    store = _flow_store()
    try:
        state_record = load_json_secret(store, f"oauth_state:{clean_state}")
    except KeyError:
        return (
            False,
            400,
            "授权状态无效、已过期或已被使用，请返回 kkmail 重新发起授权。",
        )
    flow_id = str(state_record.get("flow_id") or "").strip()
    if not flow_id or state_record.get("provider") != norm_provider:
        return (False, 400, "授权状态与当前供应商不匹配，已拒绝处理。")
    with credential_edit(store, f"oauth_flow:{flow_id}") as flow:
        _delete_ref(store, f"oauth_state:{clean_state}")
        if (
            not flow
            or flow.get("provider") != norm_provider
            or (not secrets.compare_digest(str(flow.get("state") or ""), clean_state))
        ):
            return (False, 400, "授权状态校验失败，已拒绝处理。")
        now = time.time()
        if flow.get("status") == "cancelled":
            return (False, 400, "该授权流程已取消，请返回 kkmail 重新发起。")
        if now >= float(flow.get("expires_at") or 0):
            flow["status"] = "expired"
            flow["error"] = EXPIRED_FLOW_MESSAGE
            flow["code_consumed"] = True
            flow.pop("staged_credentials", None)
            return (False, 400, EXPIRED_FLOW_MESSAGE)
        if flow.get("code_consumed") or flow.get("status") != "pending":
            return (False, 400, "授权回调已被处理，拒绝重复请求。")
        flow["code_consumed"] = True
        if error:
            from mail_core.accounts.microsoft_oauth import friendly_error

            return _fail_flow(flow, friendly_error(error, error_description))
        clean_code = (code or "").strip()
        if not clean_code:
            return _fail_flow(
                flow, "授权回调缺少授权码（code），请返回 kkmail 重新发起授权。"
            )
        code_ref = f"oauth_code:{hashlib.sha256(f'{norm_provider}:{clean_code}'.encode('utf-8')).hexdigest()}"
        with credential_edit(store, code_ref) as claim:
            if claim:
                return _fail_flow(flow, "该授权码已被使用，拒绝重放。")
            claim.update({"flow_id": flow_id, "used_at": now})
        from mail_core.accounts.microsoft_oauth import exchange_code

        return exchange_code(flow, clean_code, now)


def _public_flow_view(flow: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    status = str(flow.get("status") or "pending")
    error = flow.get("error")
    expires_at = float(flow.get("expires_at") or 0)
    if status in ("pending", "authorized") and now >= expires_at:
        status = "expired"
        error = error or EXPIRED_FLOW_MESSAGE
    return {
        "flow_id": str(flow["flow_id"]),
        "provider": str(flow.get("provider") or "microsoft"),
        "intent": str(flow.get("intent") or "create"),
        "account_id": flow.get("account_id"),
        "group_id": flow.get("group_id"),
        "client_type": str(flow.get("client_type") or "public"),
        "client_id": str(flow.get("client_id") or ""),
        "status": status,
        "verified_email": flow.get("verified_email") if status != "expired" else None,
        "error": error,
        "redirect_uri": str(flow.get("redirect_uri") or ""),
        "expires_at": expires_at,
        "method": flow.get("method", "authorization_code"),
        "tenant": flow.get("tenant"),
        "user_code": flow.get("user_code") if status == "pending" else None,
        "verification_uri": flow.get("verification_uri")
        if status == "pending"
        else None,
    }


def _expire_flow_if_needed(store: CredentialStore, flow_id: str, sess_key: str) -> None:
    state = ""
    with credential_edit(store, f"oauth_flow:{flow_id}") as current:
        if not current:
            return
        status = str(current.get("status") or "pending")
        if status not in ("pending", "authorized") or time.time() < float(
            current.get("expires_at") or 0
        ):
            return
        state = str(current.get("state") or "").strip()
        current["status"] = "expired"
        current["error"] = current.get("error") or EXPIRED_FLOW_MESSAGE
        current.pop("staged_credentials", None)
        current.pop("code_verifier", None)
        current.pop("client_secret", None)
    if state:
        _delete_ref(store, f"oauth_state:{state}")
    _clear_matching_active_pointer(store, sess_key, flow_id)


def get_oauth_flow_status(flow_id: str, principal: AuthPrincipal) -> dict[str, Any]:
    clean_id = (flow_id or "").strip()
    if not clean_id:
        raise LookupError("OAuth 授权流程不存在")
    store = _flow_store()
    flow_ref = f"oauth_flow:{clean_id}"
    with credential_edit(store, flow_ref) as flow:
        if not flow:
            raise LookupError("OAuth 授权流程不存在或已取消")
        _verify_flow_owner(flow, principal)
        view = _public_flow_view(flow)
        should_expire = view["status"] == "expired" and flow.get("status") != "expired"
    if should_expire:
        _expire_flow_if_needed(store, clean_id, session_binding_key(principal))
    return view


def get_active_oauth_flow(principal: AuthPrincipal) -> dict[str, Any] | None:
    sess_key = session_binding_key(principal)
    store = _flow_store()
    try:
        pointer = load_json_secret(store, f"oauth_active:{sess_key}")
    except KeyError:
        return None
    flow_id = str(pointer.get("flow_id") or "").strip()
    if not flow_id:
        return None
    try:
        flow = load_json_secret(store, f"oauth_flow:{flow_id}")
        _verify_flow_owner(flow, principal)
    except (KeyError, PermissionError, LookupError):
        return None
    view = _public_flow_view(flow)
    if view["status"] == "expired":
        _expire_flow_if_needed(store, flow_id, sess_key)
        return None
    if view["status"] in ("cancelled", "consumed"):
        return None
    return view


def cancel_oauth_flow(flow_id: str, principal: AuthPrincipal) -> dict[str, Any]:
    clean_id = (flow_id or "").strip()
    if not clean_id:
        raise LookupError("OAuth 授权流程不存在")
    store = _flow_store()
    flow_ref = f"oauth_flow:{clean_id}"
    state = ""
    with credential_edit(store, flow_ref) as flow:
        if not flow:
            return {"ok": True, "status": "cancelled"}
        _verify_flow_owner(flow, principal)
        state = str(flow.get("state") or "").strip()
        flow.clear()
    if state:
        _delete_ref(store, f"oauth_state:{state}")
    _delete_ref(store, flow_ref)
    _clear_matching_active_pointer(store, session_binding_key(principal), clean_id)
    return {"ok": True, "status": "cancelled"}


def _assert_create_flow_not_expired(
    flow: dict[str, Any],
    *,
    store: CredentialStore,
    principal: AuthPrincipal | None,
    clean_id: str,
) -> None:
    """Reject an expired create flow without writing any flow state.

    Only the active-flow pointer is cleared before raising. Stateful expiry
    (rewriting ``status``/dropping staged secrets) is ``_expire_flow_if_needed``.
    """
    if time.time() < float(flow.get("expires_at") or 0):
        return
    if principal is not None:
        _clear_matching_active_pointer(store, session_binding_key(principal), clean_id)
    raise ValueError("OAuth 授权结果已过期，请重新发起授权")


def _assert_create_flow_available(flow: dict[str, Any], provider: str) -> None:
    if flow.get("consumed") or flow.get("status") != "authorized":
        raise ValueError("OAuth 授权尚未完成或授权结果已被使用，请重新发起授权")
    if flow.get("intent") != "create":
        raise ValueError("该 OAuth 授权流程仅用于重新授权既有账户，不能用于新建账户")
    if flow.get("account_provider") != (provider or "").lower():
        raise ValueError("OAuth 授权协议与当前账户协议不匹配")


def _create_flow_credentials(flow: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    verified_email = str(flow.get("verified_email") or "").strip().lower()
    staged = dict(flow.get("staged_credentials") or {})
    if not verified_email or not staged.get("refresh_token") or not staged.get("client_id"):
        raise ValueError("OAuth 授权结果缺少已核实的邮箱或离线凭据")
    return verified_email, staged


def _merged_create_config(flow: dict[str, Any], config: dict[str, Any] | None) -> dict[str, Any]:
    from mail_core.accounts.connection import normalize_account_config

    provider_options: dict[str, Any] = {}
    if flow.get("provider") == "microsoft":
        provider_options = {
            "oauth_tenant": flow["tenant"],
            "microsoft_user_id": flow["microsoft_user_id"],
        }
    return normalize_account_config(
        {
            **(config or {}),
            "provider_profile": str(flow.get("provider") or "microsoft"),
            "oauth_client_type": str(flow.get("client_type") or "public"),
            **provider_options,
        }
    )


def _assert_create_email_available(session: Session, verified_email: str) -> None:
    if session.scalar(select(Account.id).where(Account.email == verified_email)) is not None:
        raise ValueError(
            f"邮箱账户 {verified_email} 已存在，不能重复添加或覆盖现有账户"
        )


def _mark_create_flow_consumed(
    flow: dict[str, Any], collected_aliases: list[str] | None
) -> None:
    flow["consumed"] = True
    flow["status"] = "consumed"
    flow.pop("staged_credentials", None)
    if collected_aliases is not None:
        collected_aliases.extend(
            str(a) for a in (flow.pop("provider_aliases", None) or ()) if a
        )


def consume_oauth_flow_for_create(
    session: Session,
    *,
    flow_id: str,
    principal: AuthPrincipal | None,
    provider: str,
    config: dict[str, Any] | None,
    group_id: uuid.UUID | None = None,
    collected_aliases: list[str] | None = None,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    clean_id = (flow_id or "").strip()
    store = _flow_store()
    ref = f"oauth_flow:{clean_id}"
    sess_arg = (
        session
        if isinstance(store, (DbCredentialStore, CompositeCredentialStore))
        else None
    )
    with credential_edit(store, ref, session=sess_arg) as flow:
        _verify_flow_owner(flow, principal)
        _assert_create_flow_not_expired(
            flow, store=store, principal=principal, clean_id=clean_id
        )
        _assert_create_flow_available(flow, provider)
        if group_id is not None and session.get(AccountGroup, group_id) is None:
            raise LookupError("group not found")
        verified_email, staged = _create_flow_credentials(flow)
        merged_config = _merged_create_config(flow, config)
        from mail_core.accounts.connection import validate_connection

        validate_connection(
            verified_email, (provider or "").lower(), merged_config, staged
        )
        _assert_create_email_available(session, verified_email)
        _mark_create_flow_consumed(flow, collected_aliases)
    _delete_ref(store, ref, session=session)
    if principal is not None:
        _clear_matching_active_pointer(
            store, session_binding_key(principal), clean_id, session=session
        )
    return (verified_email, merged_config, staged)


def _persist_flow_aliases(
    session: Session, account: Account, aliases: list[Any]
) -> None:
    if not aliases:
        return
    from mail_core.mail.domain.enums import OutboxEventType
    from mail_core.mail.storage.account_aliases import upsert_account_aliases
    from mail_core.realtime.events import emit_event

    outcome = upsert_account_aliases(
        session, account_id=account.id, aliases=aliases, source="provider"
    )
    if outcome.inserted:
        emit_event(
            session,
            event_type=OutboxEventType.ACCOUNT_UPDATED.value,
            account_id=account.id,
            payload={"aliases_added": outcome.inserted},
        )


def consume_oauth_flow_for_reauthorize(
    session: Session,
    *,
    account: Account,
    flow_id: str,
    principal: AuthPrincipal | None,
    config_patch: dict[str, Any] | None,
    group_id: uuid.UUID | None | object = ...,
) -> dict[str, Any]:
    clean_id = (flow_id or "").strip()
    store = _flow_store()
    ref = f"oauth_flow:{clean_id}"
    sess_arg = (
        session
        if isinstance(store, (DbCredentialStore, CompositeCredentialStore))
        else None
    )
    with credential_edit(store, ref, session=sess_arg) as flow:
        _verify_flow_owner(flow, principal)
        if time.time() >= float(flow.get("expires_at") or 0):
            if principal is not None:
                _clear_matching_active_pointer(
                    store, session_binding_key(principal), clean_id
                )
            raise ValueError("OAuth 授权结果已过期，请重新发起授权")
        if flow.get("consumed") or flow.get("status") != "authorized":
            raise ValueError("OAuth 授权尚未完成或授权结果已被使用，请重新发起授权")
        if flow.get("intent") != "reauthorize" or str(
            flow.get("account_id") or ""
        ) != str(account.id):
            raise ValueError("OAuth 授权流程与目标编辑账户不匹配")
        if (account.provider or "").lower() != str(
            flow.get("account_provider") or ""
        ).lower():
            raise ValueError("不能通过 OAuth 重新授权切换账户协议")
        if (
            group_id is not ...
            and group_id is not None
            and (session.get(AccountGroup, group_id) is None)
        ):
            raise LookupError("group not found")
        verified_email = str(flow.get("verified_email") or "").strip().lower()
        if verified_email != account.email.strip().lower():
            raise ValueError(
                f"授权邮箱（{verified_email}）与当前账户（{account.email}）不一致"
            )
        if flow.get("provider") == "microsoft":
            current_id = (account.config or {}).get("microsoft_user_id")
            if current_id and current_id != flow.get("microsoft_user_id"):
                raise ValueError("微软用户身份与原账户不一致，未更新凭据")
        staged = dict(flow.get("staged_credentials") or {})
        keep_existing_refresh = bool(flow.get("keep_existing_refresh_token"))
        client_type = str(flow.get("client_type") or "public")
        provider_profile = str(flow.get("provider") or "microsoft")
        from mail_core.accounts.connection import (
            normalize_account_config,
            validate_connection,
        )

        merged_config = normalize_account_config(
            {
                **(account.config or {}),
                **(config_patch or {}),
                "provider_profile": provider_profile,
                "oauth_client_type": client_type,
                **(
                    {
                        "oauth_tenant": flow["tenant"],
                        "microsoft_user_id": flow["microsoft_user_id"],
                    }
                    if provider_profile == "microsoft"
                    else {}
                ),
            }
        )
        validate_connection(
            account.email,
            account.provider,
            merged_config,
            None,
            require_credentials=False,
        )
        cred_ref = account.credential_ref or f"account:{account.id}"
        with credential_edit(
            get_credential_store(), cred_ref, session=session
        ) as saved:
            if provider_profile == "microsoft":
                from mail_core.accounts.microsoft_oauth import resolve_tenant

                resolve_tenant(flow["tenant"], account.config or {}, saved)
                if saved.get("client_id") and saved["client_id"] != staged.get(
                    "client_id"
                ):
                    raise ValueError("原账户客户端配置已变化，请重新发起授权")
            if keep_existing_refresh and (not staged.get("refresh_token")):
                if (
                    str(saved.get("client_id") or "").strip()
                    == str(staged.get("client_id") or "").strip()
                    and str(saved.get("refresh_token") or "").strip()
                ):
                    staged["refresh_token"] = str(saved["refresh_token"])
                else:
                    raise ValueError("缺少可复用的有效 Refresh Token，请重新发起授权")
            if not staged.get("refresh_token") or not staged.get("client_id"):
                raise ValueError("OAuth 授权结果缺少必需的凭据字段")
            merged = {**saved, **staged}
            if client_type == "public" and "client_secret" not in staged:
                merged.pop("client_secret", None)
            if "expires_at" not in staged:
                merged.pop("expires_at", None)
            validate_connection(account.email, account.provider, merged_config, merged)
            saved.clear()
            saved.update(merged)
        from mail_core.accounts.submission import set_sender

        set_sender(session, account, enabled=bool(flow.get("enable_sending")))
        flow["consumed"] = True
        flow["status"] = "consumed"
        flow.pop("staged_credentials", None)
        prefetched_aliases = list(flow.pop("provider_aliases", None) or ())
    account.credential_ref = cred_ref
    account.config = merged_config
    _persist_flow_aliases(session, account, prefetched_aliases)
    if account.credential_state == CredentialState.INVALID.value:
        from mail_core.accounts.health import reset_credential

        reset_credential(session, account.id)
    _delete_ref(store, ref, session=session)
    if principal is not None:
        _clear_matching_active_pointer(
            store, session_binding_key(principal), clean_id, session=session
        )
    return merged_config
