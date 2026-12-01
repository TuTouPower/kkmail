"""Single source of truth for sync intent scope resolution (t113).

A ``SyncIntent`` is the user's request; ``resolve_intent_targets`` turns it into
the concrete data targets a plan owns. The frontend list query and the sync
button derive their scope from the same view scope, so there is no second
scope derivation in the backend either.

Resolution rules (task contract AC-001/AC-002/AC-003/AC-010):

* view inbox / unread (global, group or account) -> the inbox of every enabled
  account in scope; all targets are foreground;
* view of another role (sent/drafts/trash/junk/...) -> every syncable folder
  with that role in scope, including every alias folder;
* exact folder view -> that folder only;
* an account without a known inbox -> a discovery target, expanded into the
  resolved folders once discovery completes;
* account-level maintenance (settings page / new-account initialization) ->
  inbox foreground + every other syncable folder background, in one plan.

Derived read-only views, unselectable structural nodes, vanished folders and
sync-disabled accounts resolve to zero targets with an explicit reason.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from mail_core.accounts import enabled_account_ids
from mail_core.mail.domain.enums import SyncPriorityClass, SyncTargetKind
from mail_core.mail.domain.folder_views import folder_sync_skip_reason, is_syncable_folder
from mail_core.mail.storage.models import Account, AccountGroup, Folder, SyncCheckpoint

VIEW_SCOPE_KINDS: frozenset[str] = frozenset({"account", "group", "all", "folder"})
MAINTENANCE_SCOPE_KINDS: frozenset[str] = frozenset({"maintenance_account", "maintenance_all"})
SCOPE_KINDS: frozenset[str] = VIEW_SCOPE_KINDS | MAINTENANCE_SCOPE_KINDS

#: Roles that mean "the inbox view". Unread is a list filter over the inbox,
#: never a distinct sync target.
INBOX_ROLES: frozenset[str] = frozenset({"inbox", "unread", ""})


class UnsupportedScope(ValueError):
    """The requested intent scope is structurally invalid."""


@dataclass(frozen=True, slots=True)
class TargetSpec:
    account_id: uuid.UUID
    folder_id: uuid.UUID | None
    folder_role: str | None
    kind: str
    priority_class: str
    target_key: str


def canonical_scope(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize an intent scope so idempotency compares intent, not spelling."""
    scope = raw or {}
    kind = str(scope.get("kind") or "").strip()
    if kind not in SCOPE_KINDS:
        raise UnsupportedScope(f"unsupported sync scope kind: {kind!r}")
    canonical: dict[str, Any] = {"kind": kind}
    for key in ("account_id", "group_id", "folder_id"):
        value = scope.get(key)
        if value is not None and str(value).strip():
            canonical[key] = str(value)
    role = scope.get("folder_role")
    if role is not None and str(role).strip():
        canonical["folder_role"] = str(role).strip().lower()
    if kind == "folder" and "folder_id" not in canonical:
        raise UnsupportedScope("folder scope requires folder_id")
    if kind in ("account", "maintenance_account") and "account_id" not in canonical:
        raise UnsupportedScope(f"{kind} scope requires account_id")
    if kind == "group" and "group_id" not in canonical:
        raise UnsupportedScope("group scope requires group_id")
    if kind == "group" and "folder_role" in canonical and "account_id" in canonical:
        raise UnsupportedScope("group scope cannot combine account_id and folder_role")
    if kind == "folder" and canonical.get("folder_role") is not None:
        raise UnsupportedScope("folder scope cannot combine folder_id and folder_role")
    return canonical


def intent_priority_class(scope: dict[str, Any]) -> str:
    return (
        "maintenance"
        if str(scope.get("kind")) in MAINTENANCE_SCOPE_KINDS
        else SyncPriorityClass.FOREGROUND.value
    )


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


def _inbox_folders(session: Session, account_id: uuid.UUID) -> list[Folder]:
    return _syncable(
        list(
            session.scalars(
                select(Folder)
                .where(Folder.account_id == account_id)
                .where(Folder.role == "inbox")
                .order_by(Folder.id)
            ).all()
        )
    )


def _checkpoint(session: Session, account_id: uuid.UUID, folder_id: uuid.UUID) -> SyncCheckpoint | None:
    return session.get(SyncCheckpoint, {"account_id": account_id, "folder_id": folder_id})


def _folder_target(
    session: Session,
    *,
    account_id: uuid.UUID,
    folder: Folder,
    role: str | None,
    priority_class: str,
) -> TargetSpec:
    cp = _checkpoint(session, account_id, folder.id)
    kind = (
        SyncTargetKind.DELTA.value
        if cp is not None and bool(cp.full_scan_complete)
        else SyncTargetKind.METADATA.value
    )
    role_label = role or folder.role or "all"
    return TargetSpec(
        account_id=account_id,
        folder_id=folder.id,
        folder_role=folder.role,
        kind=kind,
        priority_class=priority_class,
        target_key=f"account:{account_id}:folder:{folder.id}:role:{role_label}",
    )


def _discovery_target(account_id: uuid.UUID) -> TargetSpec:
    return TargetSpec(
        account_id=account_id,
        folder_id=None,
        folder_role=None,
        kind=SyncTargetKind.DISCOVERY.value,
        priority_class=SyncPriorityClass.FOREGROUND.value,
        target_key=f"account:{account_id}:folder:all:role:all",
    )


def _role_folders(session: Session, account_id: uuid.UUID, role: str) -> list[Folder]:
    return list(
        session.scalars(
            select(Folder)
            .where(Folder.account_id == account_id)
            .where(Folder.role == role)
            .order_by(Folder.id)
        ).all()
    )


def _syncable(folders: list[Folder]) -> list[Folder]:
    return [folder for folder in folders if is_syncable_folder(folder)]


def _account_view_targets(
    session: Session,
    *,
    account_id: uuid.UUID,
    role: str | None,
    priority_class: str = SyncPriorityClass.FOREGROUND.value,
) -> list[TargetSpec]:
    role_key = (role or "inbox").strip().lower()
    if role_key in INBOX_ROLES:
        inboxes = _inbox_folders(session, account_id)
        if not inboxes:
            return [_discovery_target(account_id)]
        return [
            _folder_target(
                session,
                account_id=account_id,
                folder=folder,
                role="inbox",
                priority_class=priority_class,
            )
            for folder in inboxes
        ]
    return [
        _folder_target(session, account_id=account_id, folder=folder, role=role_key, priority_class=priority_class)
        for folder in _syncable(_role_folders(session, account_id, role_key))
    ]


def _maintenance_targets(session: Session, account_id: uuid.UUID) -> list[TargetSpec]:
    inboxes = _inbox_folders(session, account_id)
    inbox_ids = {folder.id for folder in inboxes}
    targets = [
        _folder_target(
            session,
            account_id=account_id,
            folder=folder,
            role="inbox",
            priority_class=SyncPriorityClass.FOREGROUND.value,
        )
        for folder in inboxes
    ]
    if not inboxes:
        targets.append(_discovery_target(account_id))
    else:
        targets.append(
            TargetSpec(
                account_id=account_id,
                folder_id=None,
                folder_role=None,
                kind=SyncTargetKind.DISCOVERY.value,
                priority_class=SyncPriorityClass.BACKGROUND.value,
                target_key=f"account:{account_id}:folder:all:role:all",
            )
        )
    siblings = list(
        session.scalars(
            select(Folder).where(Folder.account_id == account_id).order_by(Folder.id)
        ).all()
    )
    for folder in siblings:
        if folder.id in inbox_ids or not is_syncable_folder(folder):
            continue
        targets.append(
            _folder_target(
                session,
                account_id=account_id,
                folder=folder,
                role=folder.role,
                priority_class=SyncPriorityClass.BACKGROUND.value,
            )
        )
    return targets


def _account_ids_for_scope(session: Session, scope: dict[str, Any]) -> list[uuid.UUID]:
    kind = scope["kind"]
    group_id = _uuid(scope.get("group_id"))
    if kind in ("group", "all", "maintenance_all"):
        return enabled_account_ids(session, group_id=group_id)
    account_id = _uuid(scope.get("account_id"))
    if account_id is None:
        return []
    return _single_enabled_account(session, account_id)


def _single_enabled_account(session: Session, account_id: uuid.UUID) -> list[uuid.UUID]:
    account = session.get(Account, account_id)
    if account is None:
        return []
    if not account.sync_enabled:
        return []
    return [account.id]


def resolve_intent_targets(
    session: Session,
    scope: dict[str, Any],
) -> tuple[list[TargetSpec], str | None]:
    """Resolve a canonical intent scope to target specs plus a zero-target reason.

    Raises ``LookupError`` for a structurally missing account/group so callers
    can map it to 404, mirroring the previous scoped endpoints.
    """
    kind = scope["kind"]
    group_id = _uuid(scope.get("group_id"))
    account_id = _uuid(scope.get("account_id"))
    if kind == "group" and (group_id is None or session.get(AccountGroup, group_id) is None):
        raise LookupError("group not found")
    if kind in ("account", "maintenance_account"):
        account = session.get(Account, account_id) if account_id else None
        if account is None:
            raise LookupError("account not found")
    if kind == "folder":
        folder = session.get(Folder, _uuid(scope.get("folder_id")))
        if folder is None:
            return [], "folder_not_found"
        account = session.get(Account, folder.account_id)
        if account is None:
            return [], "account_not_found"
        if not account.sync_enabled:
            return [], "account_sync_disabled"
        reason = folder_sync_skip_reason(folder)
        if reason is not None:
            return [], reason
        cp = _checkpoint(session, folder.account_id, folder.id)
        target_kind = (
            SyncTargetKind.DELTA.value
            if cp is not None and bool(cp.full_scan_complete)
            else SyncTargetKind.METADATA.value
        )
        return [
            TargetSpec(
                account_id=folder.account_id,
                folder_id=folder.id,
                folder_role=folder.role,
                kind=target_kind,
                priority_class=SyncPriorityClass.FOREGROUND.value,
                target_key=f"account:{folder.account_id}:folder:{folder.id}:role:{folder.role or 'all'}",
            )
        ], None

    if kind in ("account", "maintenance_account"):
        account = session.get(Account, account_id) if account_id else None
        if account is not None and not account.sync_enabled:
            return [], "account_sync_disabled"
        if kind == "maintenance_account":
            return _maintenance_targets(session, account.id), None
        role = scope.get("folder_role")
        targets = _account_view_targets(session, account_id=account.id, role=role)
        return (targets, None) if targets else ([], "no_matching_folders")

    account_ids = _account_ids_for_scope(session, scope)
    if not account_ids:
        return [], "no_enabled_accounts"
    targets: list[TargetSpec] = []
    for aid in account_ids:
        if kind == "maintenance_all":
            targets.extend(_maintenance_targets(session, aid))
        else:
            targets.extend(_account_view_targets(session, account_id=aid, role=scope.get("folder_role")))
    if not targets:
        return [], "no_matching_folders"
    return targets, None


def expand_targets_after_discovery(
    session: Session,
    *,
    plan_intent: dict[str, Any],
    account_id: uuid.UUID,
) -> list[TargetSpec]:
    """Targets a plan gains for one account once its inbox is discovered."""
    scope = plan_intent.get("scope") or {}
    kind = scope.get("kind")
    if kind == "maintenance_account" or kind == "maintenance_all":
        return _maintenance_targets(session, account_id)
    if kind == "account" or kind == "group" or kind == "all":
        return _account_view_targets(session, account_id=account_id, role=scope.get("folder_role"))
    return []
