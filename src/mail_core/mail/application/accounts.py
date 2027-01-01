from __future__ import annotations
from mail_core.realtime.events import emit_event
import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID
from sqlalchemy import func, select
from mail_core.accounts import (
    create_account,
    create_group,
    delete_account,
    delete_group,
    get_sidebar_layout,
    get_public_settings,
    health_fields,
    is_translation_api_key_configured,
    list_accounts,
    list_groups,
    rename_group,
    reset_sidebar_account_order,
    save_sidebar_layout,
    update_account,
    update_public_settings,
    update_translation_api_key,
)
from mail_core.db.session import get_session_factory
from mail_core.mail.domain.enums import OutboxEventType
from mail_core.mail.storage.models import Account, AccountGroup
from mail_core.security.redact import safe_error

log = logging.getLogger("mail_core.mail.application.accounts")


@dataclass(frozen=True, slots=True)
class AccountDTO:
    id: str
    email: str
    provider: str
    display_name: str | None
    group_id: str | None
    group_name: str | None
    group_color: str | None
    status: str
    credential_state: str
    connectivity_state: str
    sync_activity: str
    last_connectivity_error: str | None
    sync_enabled: bool
    account_type: str
    remark: str | None
    master_order: int | None = None
    group_order: int | None = None
    imap_config: dict[str, Any] | None = None
    provider_profile: str | None = None
    oauth_client_type: str | None = None
    oauth_tenant: str | None = None
    recipient_addresses: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class AccountPageDTO:
    accounts: list[AccountDTO]
    total: int
    limit: int
    offset: int
    has_more: bool


@dataclass(frozen=True, slots=True)
class GroupDTO:
    id: str
    name: str
    color: str | None
    account_count: int
    sort_order: int


@contextmanager
def _run_in_session() -> Iterator[Any]:
    Session = get_session_factory()
    with Session() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def _enqueue_initial_sync(session: Any, account_id: UUID) -> None:
    try:
        from mail_core.mail.application.sync_plans import create_sync_plan

        create_sync_plan(
            session,
            client_request_id=f"init_{uuid.uuid4().hex}",
            trigger="initialization",
            scope={"kind": "maintenance_account", "account_id": str(account_id)},
            initial_admission_limit=1,
        )
    except Exception as exc:
        log.warning(
            "initial sync enqueue failed for account %s: %s",
            account_id,
            safe_error(exc),
        )


@dataclass(frozen=True, slots=True)
class SettingsDTO:
    settings: dict[str, str]
    translation_api_key_configured: bool = False


def _groups_by_id(session: Any) -> dict[UUID, AccountGroup]:
    return {group.id: group for group in session.scalars(select(AccountGroup)).all()}


def _recipient_addresses_for(acc: Account) -> list[str]:
    from sqlalchemy.orm import object_session
    from mail_core.mail.storage.account_aliases import list_account_aliases

    try:
        session = object_session(acc)
    except Exception:
        return []
    if session is None:
        return []
    return list_account_aliases(session, acc.id)


def _to_account_dto(acc: Account, groups: dict[UUID, AccountGroup]) -> AccountDTO:
    g = groups.get(acc.group_id) if acc.group_id else None
    remark = None
    imap_config = None
    if isinstance(acc.config, dict):
        val = acc.config.get("remark")
        if val is not None:
            remark = str(val)
        if (acc.provider or "").lower() == "imap":
            use_ssl_value = acc.config.get("use_ssl", True)
            use_ssl = (
                use_ssl_value
                if isinstance(use_ssl_value, bool)
                else str(use_ssl_value).strip().lower()
                not in ("0", "false", "no", "off")
            )
            port_value = acc.config.get("imap_port") or acc.config.get("port")
            try:
                port = (
                    int(port_value)
                    if port_value is not None
                    else 993
                    if use_ssl
                    else 143
                )
            except (TypeError, ValueError):
                port = 993 if use_ssl else 143
            raw_user = acc.config.get("imap_user") or acc.config.get("username")
            imap_user = (
                raw_user.strip()
                if isinstance(raw_user, str) and raw_user.strip()
                else None
            )
            imap_config = {
                **({"imap_user": imap_user} if imap_user else {}),
                "imap_host": acc.config.get("imap_host") or acc.config.get("host"),
                "imap_port": port,
                "use_ssl": use_ssl,
            }
    return AccountDTO(
        id=str(acc.id),
        email=acc.email,
        provider=acc.provider,
        display_name=acc.display_name,
        group_id=str(acc.group_id) if acc.group_id else None,
        group_name=g.name if g else None,
        group_color=g.color if g else None,
        master_order=acc.master_order,
        group_order=acc.group_order,
        status="active" if acc.sync_enabled else "disabled",
        **health_fields(acc),
        sync_enabled=acc.sync_enabled,
        account_type=acc.provider,
        remark=remark,
        imap_config=imap_config,
        provider_profile=(acc.config or {}).get("provider_profile"),
        oauth_client_type=(acc.config or {}).get("oauth_client_type"),
        oauth_tenant=(acc.config or {}).get("oauth_tenant"),
        recipient_addresses=_recipient_addresses_for(acc),
    )


def list_accounts_app(
    *, group_id: UUID | None = None, limit: int = 200, offset: int = 0
) -> AccountPageDTO:
    Session = get_session_factory()
    with Session() as session:
        rows, total = list_accounts(
            session, group_id=group_id, limit=limit, offset=offset
        )
        gmap = _groups_by_id(session)
        items = [_to_account_dto(a, gmap) for a in rows]
        return AccountPageDTO(
            accounts=items,
            total=total,
            limit=limit,
            offset=offset,
            has_more=offset + len(items) < total,
        )


def create_account_app(
    *,
    email: str,
    provider: str,
    display_name: str | None = None,
    group_id: UUID | None = None,
    config: dict[str, Any] | None = None,
    credentials: dict[str, Any] | None = None,
    oauth_flow_id: str | None = None,
    principal: Any = None,
    provider_aliases: list[str] | None = None,
) -> AccountDTO:
    if oauth_flow_id and credentials:
        raise ValueError("不能同时提交 OAuth 授权结果和手动凭据，请选择一种保存方式")
    prefetched_aliases = (
        list(provider_aliases)
        if provider_aliases is not None
        else _prefetch_provider_aliases(
            provider=provider, email=email, credentials=credentials
        )
        if not oauth_flow_id
        else []
    )
    with _run_in_session() as session:
        if oauth_flow_id:
            from mail_core.accounts.oauth_flow import consume_oauth_flow_for_create
            from mail_core.accounts.service import lock_sidebar_layout

            lock_sidebar_layout(session)
            flow_aliases: list[str] = []
            email, config, credentials = consume_oauth_flow_for_create(
                session,
                flow_id=oauth_flow_id,
                principal=principal,
                provider=provider,
                config=config,
                group_id=group_id,
                collected_aliases=flow_aliases,
            )
            prefetched_aliases = flow_aliases
        acc = create_account(
            session,
            email=email,
            provider=provider,
            display_name=display_name,
            group_id=group_id,
            config=config,
            credentials=credentials,
        )
        _save_provider_aliases(session, acc, prefetched_aliases)
        if acc.sync_enabled:
            _enqueue_initial_sync(session, acc.id)
        gmap = _groups_by_id(session)
        return _to_account_dto(acc, gmap)


def update_account_app(
    account_id: UUID,
    *,
    display_name: str | None = None,
    group_id: UUID | None = None,
    clear_group: bool = False,
    sync_enabled: bool | None = None,
    config: dict[str, Any] | None = None,
    credentials: dict[str, Any] | None = None,
    clear_credentials: list[str] | None = None,
    oauth_flow_id: str | None = None,
    principal: Any = None,
    provider_aliases: list[str] | None = None,
) -> AccountDTO:
    if oauth_flow_id and (credentials or clear_credentials):
        raise ValueError(
            "不能同时提交 OAuth 授权结果和手动凭据修改，请选择一种保存方式"
        )
    prefetched_aliases = _resolve_prefetched_aliases(
        provider_aliases, credentials, oauth_flow_id
    )
    with _run_in_session() as session:
        group_arg = _resolve_group_arg(group_id, clear_group)
        from mail_core.accounts.service import lock_sidebar_layout

        lock_sidebar_layout(session)
        prior_sync_enabled = _lock_prior_sync_enabled(session, account_id, sync_enabled)
        if oauth_flow_id:
            _apply_reauthorization(
                session,
                account_id=account_id,
                flow_id=oauth_flow_id,
                principal=principal,
                config_patch=config,
                group_arg=group_arg,
            )
            config = None
        acc = update_account(
            session,
            account_id,
            display_name=display_name,
            group_id=group_arg,
            sync_enabled=sync_enabled,
            config_patch=config,
            credentials=credentials,
            clear_credentials=clear_credentials,
        )
        _apply_update_side_effects(
            session,
            acc,
            prefetched_aliases=prefetched_aliases,
            prior_sync_enabled=prior_sync_enabled,
            oauth_flow_id=oauth_flow_id,
        )
        gmap = _groups_by_id(session)
        return _to_account_dto(acc, gmap)


def delete_account_app(account_id: UUID) -> None:
    with _run_in_session() as session:
        delete_account(session, account_id)
        emit_event(
            session,
            event_type=OutboxEventType.ACCOUNT_UPDATED.value,
            account_id=account_id,
            payload={"account_id": str(account_id), "deleted": True},
        )


def _lock_prior_sync_enabled(
    session: Any, account_id: UUID, sync_enabled: bool | None
) -> bool | None:
    if sync_enabled is None:
        return None
    account_row = session.scalar(
        select(Account).where(Account.id == account_id).with_for_update()
    )
    if account_row is None:
        raise LookupError("account not found")
    return account_row.sync_enabled


def _apply_update_side_effects(
    session: Any,
    acc: Any,
    *,
    prefetched_aliases: list[str],
    prior_sync_enabled: bool | None,
    oauth_flow_id: str | None,
) -> None:
    if (acc.provider or "").lower() == "graph" and prefetched_aliases:
        _save_provider_aliases(session, acc, prefetched_aliases, emit_updated=True)
    if prior_sync_enabled is not None and prior_sync_enabled != acc.sync_enabled:
        emit_event(
            session,
            event_type=OutboxEventType.ACCOUNT_UPDATED.value,
            account_id=acc.id,
            payload={"account_id": str(acc.id), "sync_enabled": acc.sync_enabled},
        )
    if oauth_flow_id and acc.sync_enabled:
        _enqueue_initial_sync(session, acc.id)


def _resolve_prefetched_aliases(
    provider_aliases: list[str] | None,
    credentials: dict[str, Any] | None,
    oauth_flow_id: str | None,
) -> list[str]:
    if provider_aliases is not None:
        return list(provider_aliases)
    if oauth_flow_id or not credentials or not credentials.get("access_token"):
        return []
    return _prefetch_provider_aliases(
        provider="graph", email=None, credentials=credentials
    )


def _resolve_group_arg(group_id: UUID | None, clear_group: bool) -> object:
    if clear_group:
        return None
    return group_id if group_id is not None else ...


def _apply_reauthorization(
    session: Any,
    *,
    account_id: UUID,
    flow_id: str,
    principal: Any,
    config_patch: dict[str, Any] | None,
    group_arg: object,
) -> None:
    from mail_core.accounts.oauth_flow import consume_oauth_flow_for_reauthorize

    acc_row = session.scalar(
        select(Account).where(Account.id == account_id).with_for_update()
    )
    if acc_row is None:
        raise LookupError("account not found")
    consume_oauth_flow_for_reauthorize(
        session,
        account=acc_row,
        flow_id=flow_id,
        principal=principal,
        config_patch=config_patch,
        group_id=group_arg,
    )


def _prefetch_provider_aliases(
    *,
    provider: str,
    email: str | None,
    credentials: dict[str, Any] | None,
) -> list[str]:
    """Fetch static Graph aliases before opening any DB session or advisory lock."""
    try:
        if (provider or "").lower() != "graph":
            return []
        token = (credentials or {}).get("access_token")
        if not isinstance(token, str) or not token.strip():
            return []
        from mail_core.accounts.microsoft_oauth import fetch_provider_aliases

        return fetch_provider_aliases(token, primary_email=email)
    except Exception as exc:
        log.warning("provider alias prefetch skipped: %s", safe_error(exc))
        return []


def _save_provider_aliases(
    session: Any,
    account: Account,
    aliases: list[str],
    *,
    emit_updated: bool = False,
) -> None:
    """Persist prefetched Graph static aliases inside the account transaction."""
    try:
        if not aliases or (account.provider or "").lower() != "graph":
            return
        from mail_core.mail.storage.account_aliases import upsert_account_aliases

        outcome = upsert_account_aliases(
            session, account_id=account.id, aliases=aliases, source="provider"
        )
        if emit_updated and outcome.inserted:
            emit_event(
                session,
                event_type=OutboxEventType.ACCOUNT_UPDATED.value,
                account_id=account.id,
                payload={"aliases_added": outcome.inserted},
            )
    except Exception as exc:
        log.warning(
            "provider alias sync skipped for account %s: %s",
            account.id,
            safe_error(exc),
        )


def add_account_alias_app(account_id: UUID, alias: str) -> AccountDTO:
    from mail_core.mail.domain.recipient_aliases import normalize_addr_spec
    from mail_core.mail.storage.account_aliases import upsert_account_aliases

    cleaned = normalize_addr_spec(alias)
    if cleaned is None:
        raise ValueError("别名格式无效，请输入完整邮箱地址")
    with _run_in_session() as session:
        account = session.scalar(select(Account).where(Account.id == account_id))
        if account is None:
            raise LookupError("account not found")
        if cleaned == normalize_addr_spec(account.email):
            raise ValueError("别名不能与主邮箱相同")
        outcome = upsert_account_aliases(
            session, account_id=account.id, aliases=[cleaned], source="manual"
        )
        if outcome.inserted:
            emit_event(
                session,
                event_type=OutboxEventType.ACCOUNT_UPDATED.value,
                account_id=account.id,
                payload={"aliases_added": outcome.inserted},
            )
        gmap = _groups_by_id(session)
        return _to_account_dto(account, gmap)


def delete_account_alias_app(account_id: UUID, alias: str) -> AccountDTO:
    from mail_core.mail.domain.recipient_aliases import normalize_addr_spec
    from mail_core.mail.storage.account_aliases import delete_account_alias

    cleaned = normalize_addr_spec(alias)
    if cleaned is None:
        raise ValueError("别名格式无效，请输入完整邮箱地址")
    with _run_in_session() as session:
        account = session.scalar(select(Account).where(Account.id == account_id))
        if account is None:
            raise LookupError("account not found")
        if not delete_account_alias(session, account_id=account.id, alias=cleaned):
            raise LookupError("alias not found")
        emit_event(
            session,
            event_type=OutboxEventType.ACCOUNT_UPDATED.value,
            account_id=account.id,
            payload={"alias_removed": cleaned},
        )
        gmap = _groups_by_id(session)
        return _to_account_dto(account, gmap)


def list_groups_app() -> list[GroupDTO]:
    Session = get_session_factory()
    with Session() as session:
        return [
            GroupDTO(
                id=str(g.id),
                name=g.name,
                color=g.color,
                account_count=n,
                sort_order=g.sort_order,
            )
            for g, n in list_groups(session)
        ]


def create_group_app(*, name: str, color: str | None = None) -> GroupDTO:
    with _run_in_session() as session:
        g = create_group(session, name=name, color=color)
        return GroupDTO(
            id=str(g.id),
            name=g.name,
            color=g.color,
            account_count=0,
            sort_order=g.sort_order,
        )


def delete_group_app(group_id: UUID) -> None:
    with _run_in_session() as session:
        delete_group(session, group_id)


def rename_group_app(group_id: UUID, *, name: str) -> GroupDTO:
    with _run_in_session() as session:
        group = rename_group(session, group_id, name=name)
        count = int(
            session.scalar(
                select(func.count())
                .select_from(Account)
                .where(Account.group_id == group_id)
            )
            or 0
        )
        return GroupDTO(
            id=str(group.id),
            name=group.name,
            color=group.color,
            account_count=count,
            sort_order=group.sort_order,
        )


def save_sidebar_layout_app(
    *,
    expected_revision: str,
    group_ids: list[UUID],
    master_account_ids: list[UUID],
    ungrouped_account_ids: list[UUID],
    group_account_ids: dict[UUID, list[UUID]],
) -> None:
    with _run_in_session() as session:
        save_sidebar_layout(
            session,
            expected_revision=expected_revision,
            group_ids=group_ids,
            master_account_ids=master_account_ids,
            ungrouped_account_ids=ungrouped_account_ids,
            group_account_ids=group_account_ids,
        )


def get_sidebar_layout_app() -> dict[str, object]:
    Session = get_session_factory()
    with Session() as session:
        return get_sidebar_layout(session)


def reset_sidebar_account_order_app(*, expected_revision: str) -> None:
    with _run_in_session() as session:
        reset_sidebar_account_order(session, expected_revision=expected_revision)


def get_settings_app() -> SettingsDTO:
    Session = get_session_factory()
    with Session() as session:
        return SettingsDTO(
            settings=get_public_settings(session),
            translation_api_key_configured=is_translation_api_key_configured(session),
        )


def update_settings_app(
    settings: dict[str, str],
    *,
    translation_api_key: str | None = None,
    clear_translation_api_key: bool = False,
) -> SettingsDTO:
    with _run_in_session() as session:
        updated = update_public_settings(session, settings)
        update_translation_api_key(
            session, api_key=translation_api_key, clear=clear_translation_api_key
        )
        return SettingsDTO(
            settings=updated,
            translation_api_key_configured=is_translation_api_key_configured(session),
        )
