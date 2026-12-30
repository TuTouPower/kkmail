from __future__ import annotations
import json
import math
import os
import re
import uuid
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit
from mail_core.providers.http import ProviderHttpError

MICROSOFT_SCOPE = "https://graph.microsoft.com/Mail.ReadWrite https://graph.microsoft.com/User.Read offline_access"
PROFILE_URI = "https://graph.microsoft.com/v1.0/me?$select=id,mail"
MAILBOX_URI = "https://graph.microsoft.com/v1.0/me/mailFolders/inbox?$select=id"
DEFAULT_MICROSOFT_CLIENT_ID = "9e5f94bc-e8a4-4e73-b8be-63364c29d753"
DEFAULT_MICROSOFT_REDIRECT_URI = "http://localhost:8080"
MICROSOFT_TOKEN_URI = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
MICROSOFT_ME_URI = "https://graph.microsoft.com/v1.0/me"
ALIASES_URI = (
    "https://graph.microsoft.com/v1.0/me"
    "?$select=mail,userPrincipalName,otherMails,proxyAddresses"
)


def fetch_provider_aliases(
    access_token: str,
    *,
    primary_email: str | None,
    profile_get: ProfileGetFn | None = None,
) -> list[str]:
    """Best-effort static alias read (spike s0001/d0004): any failure degrades to [].

    Personal accounts silently omit proxyAddresses/otherMails; otherMails also
    needs a scope we do not hold. This must never break authorization.
    """
    if not access_token:
        return []
    get = profile_get
    if get is None:
        from mail_core.accounts import oauth_flow as lifecycle

        get = lifecycle._call_optional_profile_endpoint
    try:
        profile = get(ALIASES_URI, access_token)
    except Exception:
        return []
    from mail_core.mail.domain.recipient_aliases import extract_provider_aliases

    try:
        return extract_provider_aliases(profile, primary_email)
    except Exception:
        return []
TokenPostFn = Callable[[str, dict[str, str]], dict[str, Any]]
ProfileGetFn = Callable[[str, str], dict[str, Any]]
_CONSUMER_MAIL_DOMAINS = frozenset(
    {"outlook.com", "hotmail.com", "live.com", "msn.com"}
)
_CONSUMER_COUNTRY_SUFFIX = re.compile("(?:[a-z]{2}|com\\.[a-z]{2}|co\\.[a-z]{2})")


def _is_microsoft_consumer_mail_domain(domain: str) -> bool:
    normalized = domain.strip().lower().rstrip(".")
    if normalized in _CONSUMER_MAIL_DOMAINS:
        return True
    for prefix in ("outlook.", "hotmail."):
        if normalized.startswith(prefix):
            return bool(_CONSUMER_COUNTRY_SUFFIX.fullmatch(normalized[len(prefix) :]))
    return False


def default_microsoft_client_id() -> str:
    return (
        os.environ.get("MICROSOFT_CLIENT_ID") or ""
    ).strip() or DEFAULT_MICROSOFT_CLIENT_ID


def parse_redirect_code(redirected_url: str) -> str:
    params = parse_qs(urlsplit((redirected_url or "").strip()).query)
    errors = params.get("error")
    if errors:
        description = (params.get("error_description") or [""])[0].strip()
        raise ValueError(f"微软授权失败：{description or errors[0]}")
    codes = params.get("code")
    if not codes or not codes[0].strip():
        raise ValueError(
            "链接中未找到授权码 (code)，请确保复制的是授权完成后的完整地址"
        )
    return codes[0]


def exchange_redirect_url_for_tokens(
    redirected_url: str,
    client_id: str | None = None,
    *,
    redirect_uri: str | None = None,
    token_post: TokenPostFn | None = None,
    profile_get: ProfileGetFn | None = None,
) -> dict[str, Any]:
    from mail_core.accounts import oauth_flow as lifecycle

    code = parse_redirect_code(redirected_url)
    explicit_redirect_uri = (redirect_uri or "").strip()
    if explicit_redirect_uri:
        explicit_parts = urlsplit(explicit_redirect_uri)
        if explicit_parts.scheme not in ("http", "https") or not explicit_parts.netloc:
            raise ValueError(
                "粘贴的重定向链接无效：无法确定回调地址 (redirect_uri)，请确保复制的是授权完成后的完整地址"
            )
        derived_redirect_uri = explicit_redirect_uri
    else:
        derived_parts = urlsplit((redirected_url or "").strip())
        if derived_parts.path == "/":
            derived_parts = derived_parts._replace(path="")
        derived_redirect_uri = derived_parts._replace(query="", fragment="").geturl()
        if (
            not derived_redirect_uri
            or derived_parts.scheme not in ("http", "https")
            or (not derived_parts.netloc)
        ):
            raise ValueError(
                "粘贴的重定向链接无效：无法确定回调地址 (redirect_uri)，请确保复制的是授权完成后的完整地址"
            )
    effective_client_id = (client_id or "").strip() or default_microsoft_client_id()
    post = token_post or lifecycle._call_token_endpoint
    get = profile_get or lifecycle._call_profile_endpoint
    form = {
        "client_id": effective_client_id,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": derived_redirect_uri,
        "scope": MICROSOFT_SCOPE,
    }
    try:
        result = post(MICROSOFT_TOKEN_URI, form)
    except ProviderHttpError as exc:
        err, desc = http_error(exc)
        raise ValueError(
            friendly_error(err, desc)
            if err
            else "Microsoft 令牌交换网络或服务错误，请检查网络后重试。"
        ) from exc
    except Exception as exc:
        raise ValueError("Microsoft 令牌交换失败，请检查网络后重试。") from exc
    if not isinstance(result, dict):
        raise ValueError("Microsoft 令牌端点响应格式无效，请重试。")
    if result.get("error"):
        raise ValueError(friendly_error(*response_error(result)))
    access = result.get("access_token")
    refresh = result.get("refresh_token")
    if not isinstance(access, str) or not access.strip():
        raise ValueError("Microsoft 未返回有效 Access Token，请重新授权。")
    scopes = {
        s.lower().removeprefix("https://graph.microsoft.com/")
        for s in str(result.get("scope") or "").split()
    }
    if not {"mail.readwrite", "user.read"} <= scopes:
        raise ValueError(
            "Microsoft 缺少 Mail.ReadWrite 或 User.Read 委托权限；请完成同意或联系管理员。"
        )
    if not isinstance(refresh, str) or not refresh.strip():
        raise ValueError(
            "Microsoft 未返回 Refresh Token，无法后台继续同步；请重新授权并允许持续访问。"
        )
    try:
        profile = get(MICROSOFT_ME_URI, access)
    except Exception as exc:
        raise ValueError("无法核实 Microsoft 账号邮箱，请确认授权后重试。") from exc
    email = profile.get("mail") if isinstance(profile, dict) else None
    if not isinstance(email, str) or not re.fullmatch(
        "[^\\s@]+@[^\\s@]+\\.[^\\s@]+", email.strip()
    ):
        upn = profile.get("userPrincipalName") if isinstance(profile, dict) else None
        if (
            isinstance(upn, str)
            and re.fullmatch("[^\\s@]+@[^\\s@]+\\.[^\\s@]+", upn.strip())
            and _is_microsoft_consumer_mail_domain(upn.strip().rsplit("@", 1)[1])
        ):
            email = upn
        else:
            raise ValueError(
                "Graph /me 未返回已核实的邮箱地址；账号可能没有可用邮箱，请确认 Microsoft 邮箱服务已启用。"
            )
    try:
        mailbox = get(MAILBOX_URI, access)
    except Exception as exc:
        raise ValueError("无法核实 Microsoft 账号邮箱，请确认授权后重试。") from exc
    if not isinstance(mailbox, dict) or not mailbox.get("id"):
        raise ValueError(
            "当前 Microsoft 用户没有可访问的邮箱，请确认邮箱许可及管理员策略。"
        )
    normalized_email = email.strip().lower()
    alias_get = profile_get or lifecycle._call_optional_profile_endpoint
    provider_aliases = fetch_provider_aliases(
        access, primary_email=normalized_email, profile_get=alias_get
    )
    return {
        "client_id": effective_client_id,
        "access_token": access,
        "refresh_token": refresh,
        "email": normalized_email,
        "provider_aliases": provider_aliases,
    }


_TENANT = re.compile(
    "^(common|consumers|organizations|[a-zA-Z0-9][a-zA-Z0-9.-]{0,252})$"
)


def authority(tenant: str) -> str:
    if not _TENANT.fullmatch(tenant):
        raise ValueError("微软租户格式无效，请选择账号类型或填写租户 ID/域名")
    return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0"


def resolve_tenant(tenant: str | None, config: dict, credentials: dict) -> str:
    existing = config.get("oauth_tenant")
    if not existing and credentials.get("token_uri"):
        parts = urlsplit(str(credentials["token_uri"]))
        if parts.hostname == "login.microsoftonline.com":
            existing = parts.path.strip("/").split("/")[0]
    selected = (tenant or existing or "common").strip().lower()
    authority(selected)
    if existing and selected != str(existing).lower():
        raise ValueError("重新授权的租户/账号类型与原账户不一致，请使用原配置")
    return selected


def friendly_error(code: str, description: str | None = None) -> str:
    text = f"{code} {description or ''}".lower()
    if any(
        (
            part in text
            for part in (
                "65001",
                "65004",
                "90094",
                "consent_required",
                "interaction_required",
            )
        )
    ):
        return "微软尚未同意所需权限；请完成同意或联系组织管理员批准 Graph 委托权限。"
    if code in ("access_denied", "authorization_declined"):
        return "Microsoft 授权已拒绝或取消；原凭据未变，可重新登录。"
    if code in ("expired_token", "bad_verification_code", "invalid_grant"):
        return "微软验证码或授权码已失效，请重新发起登录。"
    if "50011" in text or "redirect_uri_mismatch" in text:
        return "微软回调地址不匹配：按表单地址登记 Web 或移动和桌面应用回调，核对路径与端口规则。"
    if any(
        (part in text for part in ("7000215", "7000218", "7000222", "invalid_client"))
    ):
        return "Microsoft 客户端配置无效或 Secret 过期：核对 Client ID、应用类型和 Secret value（不是 secret ID）。设备码需在 Authentication 启用公共客户端流程。"
    if any(
        (
            part in text
            for part in (
                "50020",
                "50194",
                "700016",
                "unauthorized_client",
                "invalid_tenant",
            )
        )
    ):
        return "微软账号类型、租户或应用注册不匹配；核对 App registrations 的账号类型及 Authentication 公共客户端设置，或切换浏览器登录。"
    return "Microsoft 登录失败；请核对应用注册、租户、权限及组织策略后重试。"


def response_error(response: Any) -> tuple[str, str]:
    if isinstance(response, dict):
        return (
            str(response.get("error") or ""),
            str(response.get("error_description") or ""),
        )
    return ("", "")


def http_error(exc: ProviderHttpError) -> tuple[str, str]:
    if isinstance(exc.body, dict):
        return response_error(exc.body)
    try:
        return response_error(json.loads(exc.body or "{}"))
    except (TypeError, ValueError):
        return ("", "")


def exchange_code(flow: dict, code: str, now: float) -> tuple[bool, int, str]:
    from mail_core.accounts import oauth_flow as lifecycle

    form = {
        "grant_type": "authorization_code",
        "client_id": flow["client_id"],
        "code": code,
        "redirect_uri": flow["redirect_uri"],
        "code_verifier": flow["code_verifier"],
        **(
            {"client_secret": flow["client_secret"]}
            if flow.get("client_secret")
            else {}
        ),
    }
    try:
        result = lifecycle._call_token_endpoint(
            authority(flow["tenant"]) + "/token", form
        )
    except ProviderHttpError as exc:
        err, desc = http_error(exc)
        return lifecycle._fail_flow(
            flow,
            friendly_error(err, desc)
            if err
            else "Microsoft 令牌交换网络或服务错误，请检查网络后重试。",
        )
    except Exception:
        return lifecycle._fail_flow(
            flow, "Microsoft 令牌交换失败，请检查网络与应用配置后重试。"
        )
    return stage_verified_response(flow, result, now)


def _granted_token_scopes(response: dict) -> set[str]:
    return {
        s.lower().removeprefix("https://graph.microsoft.com/")
        for s in str(response.get("scope") or "").split()
    }


def _missing_scope_message(flow: dict, scopes: set[str]) -> str | None:
    if flow.get("enable_sending") and "mail.send" not in scopes:
        return "缺少 Mail.Send 发信权限，保留原收信授权"
    if not {"mail.readwrite", "user.read"} <= scopes:
        return "Microsoft 缺少 Mail.ReadWrite 或 User.Read 委托权限；请完成同意或联系管理员。"
    return None


def _verify_graph_identity(
    access: str, lifecycle: Any
) -> tuple[str | None, str | None, str | None]:
    """Return (user_id, email, error_message); error_message set on failure."""
    try:
        profile = lifecycle._call_profile_endpoint(PROFILE_URI, access)
        user_id, email = (profile.get("id"), profile.get("mail"))
        if not isinstance(user_id, str) or not user_id.strip():
            return None, None, "Graph /me 未返回可核对的微软用户身份。"
        if not isinstance(email, str) or not re.fullmatch(
            "[^\\s@]+@[^\\s@]+\\.[^\\s@]+", email.strip()
        ):
            return (
                None,
                None,
                "Graph /me 未返回已核实的邮箱地址；账号可能没有可用邮箱，请确认 Microsoft 邮箱服务已启用。",
            )
        email = email.strip().lower()
        mailbox = lifecycle._call_profile_endpoint(MAILBOX_URI, access)
        if not isinstance(mailbox, dict) or not mailbox.get("id"):
            return (
                None,
                None,
                "当前 Microsoft 用户没有可访问的邮箱，请确认邮箱许可及管理员策略。",
            )
    except Exception:
        return (
            None,
            None,
            "无法核实 Microsoft 身份或访问邮箱；请确认 User.Read/Mail.ReadWrite 权限、邮箱许可及网络。",
        )
    return user_id, email, None


def _reauthorize_identity_failure(
    flow: dict, user_id: str, email: str, lifecycle: Any
) -> str | None:
    try:
        original_email, _, config, saved = lifecycle._load_account_for_reauthorize(
            uuid.UUID(flow["account_id"]), "microsoft"
        )
    except (LookupError, ValueError):
        return "原 Graph 账户已删除或不再可重新授权。"
    if email != original_email or (
        config.get("microsoft_user_id") and config["microsoft_user_id"] != user_id
    ):
        return "微软用户身份或邮箱与原账户不一致，请使用原账号登录；旧凭据未变。"
    if saved.get("client_id") and saved["client_id"] != flow["client_id"]:
        return "原账户客户端配置已变化，请重新发起授权。"
    try:
        resolve_tenant(flow["tenant"], config, saved)
    except ValueError:
        return "原账户租户配置已变化，请重新发起授权。"
    return None


def _build_staged_credentials(
    flow: dict, access: str, refresh: str, response: dict, now: float
) -> dict[str, Any]:
    staged = {
        "client_id": flow["client_id"],
        "access_token": access,
        "refresh_token": refresh,
        "token_uri": authority(flow["tenant"]) + "/token",
        "scope": str(response["scope"]),
        **(
            {"client_secret": flow["client_secret"]}
            if flow.get("client_secret")
            else {}
        ),
    }
    try:
        lifetime = float(response.get("expires_in", 0))
        if math.isfinite(lifetime) and lifetime > 0:
            staged["expires_at"] = now + lifetime
    except (TypeError, ValueError):
        pass
    return staged


def stage_verified_response(
    flow: dict, response: Any, now: float
) -> tuple[bool, int, str]:
    from mail_core.accounts import oauth_flow as lifecycle

    if not isinstance(response, dict):
        return lifecycle._fail_flow(flow, "Microsoft 令牌端点响应格式无效，请重试。")
    if response.get("error"):
        return lifecycle._fail_flow(flow, friendly_error(*response_error(response)))
    access, refresh = (response.get("access_token"), response.get("refresh_token"))
    if not isinstance(access, str) or not access.strip():
        return lifecycle._fail_flow(
            flow, "Microsoft 未返回有效 Access Token，请重新登录。"
        )
    missing_scope = _missing_scope_message(flow, _granted_token_scopes(response))
    if missing_scope:
        return lifecycle._fail_flow(flow, missing_scope)
    if not isinstance(refresh, str) or not refresh.strip():
        return lifecycle._fail_flow(
            flow,
            "Microsoft 未返回 Refresh Token，无法后台继续同步；请重新登录并允许持续访问。",
        )
    user_id, email, identity_error = _verify_graph_identity(access, lifecycle)
    if identity_error:
        return lifecycle._fail_flow(flow, identity_error)
    assert user_id and email
    if flow["intent"] == "reauthorize":
        reauthorize_error = _reauthorize_identity_failure(
            flow, user_id, email, lifecycle
        )
        if reauthorize_error:
            return lifecycle._fail_flow(flow, reauthorize_error)
    elif lifecycle._email_exists(email):
        return lifecycle._fail_flow(
            flow, f"邮箱账户 {email} 已存在，不能重复添加或覆盖。"
        )
    if lifecycle.time.time() >= float(flow["expires_at"]):
        flow["status"] = "expired"
        flow["error"] = lifecycle.EXPIRED_FLOW_MESSAGE
        return (False, 400, lifecycle.EXPIRED_FLOW_MESSAGE)
    staged = _build_staged_credentials(flow, access, refresh, response, now)
    provider_aliases = fetch_provider_aliases(
        access,
        primary_email=email,
        profile_get=lifecycle._call_optional_profile_endpoint,
    )
    flow.update(
        status="authorized",
        verified_email=email,
        microsoft_user_id=user_id,
        staged_credentials=staged,
        provider_aliases=provider_aliases,
        error=None,
    )
    for key in ("client_secret", "code_verifier", "device_code", "user_code"):
        flow.pop(key, None)
    return (
        True,
        200,
        f"已完成 Microsoft 账号 {email} 授权，请返回 kkmail 点击保存完成确认。",
    )
