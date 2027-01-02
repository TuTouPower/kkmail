"Mail read/mutation API: unified inbox, folder stats, search, detail, flags, trash, attachments."

from __future__ import annotations
import re
from mail_core.blobs.crypto import BlobCryptoError
from mail_core.blobs.archive import blob_root
from mail_core.blobs.store import BlobStore
from mail_core.mail.application.browser_files import verified_type
from mail_core.blobs.access import is_valid_image_magic as _is_valid_image_magic
import time
import uuid
from datetime import datetime
from email.utils import formataddr, getaddresses
from typing import Any, Literal
from uuid import UUID
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from mail_core.accounts import enabled_account_ids
from mail_core.accounts.settings_store import get_translation_settings
from mail_core.api.http_headers import content_disposition_attachment
from mail_core.config import get_config
from mail_core.db.session import get_session_factory
from mail_core.mail.application.attachments import (
    AttachmentAccessError,
    PathTraversalRejected,
    load_attachment,
)
from mail_core.mail.application.message_details import (
    MessageArchiveStateUnavailable,
    MessageHasNoProviderRemoteId,
    get_message_detail_with_archive_status,
    sync_message_body,
)
from mail_core.mail.application.mutations import (
    MARK_ALL_READ_BATCH_SIZE,
    MutationResult,
    UnaddressableMessageError,
    mark_all_messages_read,
    set_message_flagged,
    set_message_read,
    trash_message,
)
from mail_core.mail.application.verification_codes import Verification, confirmed_alias, for_ids, code_page
from mail_core.mail.application.queries import (
    messages_by_ids,
    AccountInboxStatsOut,
    GlobalStatsOut,
    InvalidCursor,
    MessageDetail,
    MessageListItem,
    account_emails_by_id,
    list_folder_stats_by_accounts,
    list_folder_stats_for_account,
    query_global_inbox_stats,
    query_group_inbox_stats,
    unified_inbox,
)
from mail_core.mail.application.remote_images import (
    InvalidSenderEmailError,
    allow_message_remote_images,
    allow_sender_remote_images,
    is_remote_images_allowed,
    remote_image_authorization,
    list_allowed_senders,
    normalize_sender_email,
    remove_allowed_sender,
)
from mail_core.mail.application.search import (
    SearchPage,
    search_message_ids,
    search_messages_page,
    match_contexts,
)
from mail_core.mail.application.sync_plans import (
    SyncPlanOut,
    build_plan_report,
    create_sync_plan,
    get_sync_plan_report,
)
from mail_core.mail.storage.models import Attachment, Message, MessageBlob
from mail_core.security.inline_preview import (
    build_inline_image_preview_url,
    is_supported_inline_image_mime,
    verify_inline_image_preview_token,
)
from mail_core.security.remote_image_proxy import (
    RemoteImageFetchError,
    RemoteImageSizeLimitError,
    RemoteImageTimeoutError,
    SSRFSecurityError,
    UnsupportedImageFormatError,
    build_remote_image_proxy_url,
    extract_remote_image_urls,
    fetch_safe_remote_image,
    verify_remote_image_proxy_token,
)
from mail_core.translation import (
    TranslationEndpointError,
    TranslationInputError,
    TranslationNotConfigured,
    TranslationPrivateEndpointError,
    TranslationService,
    TranslationServiceUnavailable,
    TranslationTargetBlocked,
    translation_config_from_settings,
)

router = APIRouter(prefix="/api/mail", tags=["mail"])
preview_router = APIRouter(prefix="/api/mail", tags=["preview"])
_MEDIA_TYPE_TOKEN = "[A-Za-z0-9!#$%&'*+.^_`|~-]+"
_MEDIA_TYPE_PATTERN = re.compile(f"{_MEDIA_TYPE_TOKEN}/{_MEDIA_TYPE_TOKEN}", re.ASCII)
MAX_INLINE_PREVIEWS_PER_MESSAGE = 50
MARK_ALL_READ_MAX_BATCHES = 200
MARK_ALL_READ_MAX_SECONDS = 120.0


def _safe_attachment_media_type(value: str | None) -> str:
    return (
        value
        if value and _MEDIA_TYPE_PATTERN.fullmatch(value)
        else "application/octet-stream"
    )


class MessageFolderLocationOut(BaseModel):
    folder_id: str
    role: str


class MessageOut(BaseModel):
    verification: Verification | None = None
    id: str
    account_id: str
    account_email: str | None = None
    subject: str
    from_address: str
    from_name: str | None
    sort_time: datetime | None
    is_read: bool | None
    is_flagged: bool | None
    has_attachments: bool | None
    snippet: str | None
    body_preview: str = Field(
        "", description="Display-only fallback from body when snippet is empty."
    )
    folder_id: str | None
    locations: list[MessageFolderLocationOut]


class PageOut(BaseModel):
    items: list[MessageOut]
    next_cursor: str | None = Field(
        None, description="Opaque keyset token; pass back as `cursor`."
    )


class SearchPageOut(BaseModel):
    contexts: dict[UUID, str] = Field(default_factory=dict)
    query: str
    items: list[MessageOut]
    total: int
    offset: int
    next_offset: int | None
    next_cursor: str | None = None
    unread_total: int = 0


class FolderStatsOut(BaseModel):
    folder_id: str
    total_count: int
    unread_count: int | None
    updated_at: datetime | None = None


class AccountFolderStatsItemOut(BaseModel):
    folder_id: UUID
    role: str
    kind: str
    selectable: bool
    name: str
    total_count: int | None
    unread_count: int | None
    remote_id: str
    parent_remote_id: str | None = None


class AccountFolderStatsOut(BaseModel):
    account_id: str
    folders: list[AccountFolderStatsItemOut]


class GlobalInboxStatsResponseOut(GlobalStatsOut):
    folder_stats_by_account: dict[str, list[AccountFolderStatsItemOut]] | None = None


class AttachmentOut(BaseModel):
    id: str
    name: str
    contentType: str | None
    size: int | None
    is_inline: bool
    content_id: str | None = None
    preview_url: str | None = None


class MessageEmailAddressOut(BaseModel):
    name: str | None
    address: str | None
    text: str | None = None


class RemoteImageMappingOut(BaseModel):
    url: str
    proxy_url: str


class MessageDetailOut(BaseModel):
    recipient_alias: str | None = None
    verification: Verification | None = None
    id: str
    account_id: str
    subject: str
    from_address: str
    from_name: str | None
    from_: str = Field(serialization_alias="from")
    to: str
    cc: str
    to_addresses: list[MessageEmailAddressOut]
    cc_addresses: list[MessageEmailAddressOut]
    date: datetime | None
    is_read: bool | None
    is_flagged: bool | None
    has_attachments: bool | None
    snippet: str | None
    body: str
    body_type: str
    parse_error: str | None
    color_scheme_hint: str | None = None
    is_archived: bool | None
    archive_state: str | None = None
    archive_has_error: bool = False
    remote_images_allowed: bool = False
    remote_images_message_allowed: bool = False
    remote_images_sender_allowed: bool = False
    can_allow_sender: bool = False
    remote_images: list[RemoteImageMappingOut] = []
    attachments: list[AttachmentOut]


class SenderAllowIn(BaseModel):
    message_id: UUID


class SenderRemoteImageAllowOut(BaseModel):
    id: str
    from_address: str
    created_at: datetime


class RemoteImagesAllowedOut(BaseModel):
    success: bool = True
    remote_images_allowed: bool = True


class SenderAllowDeleteOut(BaseModel):
    success: bool = True


class ReadBody(BaseModel):
    is_read: bool


class FlagBody(BaseModel):
    is_flagged: bool


class MarkAllReadBody(BaseModel):
    account_id: UUID | None = None
    group_id: UUID | None = None
    folder_role: str | None = "inbox"
    folder_id: UUID | None = None
    is_flagged: bool | None = None
    q: str | None = Field(default=None, max_length=256)


class MarkAllReadOut(BaseModel):
    success: bool = True
    count: int
    account_id: str | None = None
    scope_type: Literal["global", "account", "group", "folder"]
    scope_id: str | None


class MutationOut(BaseModel):
    id: str
    account_id: str
    operation_id: str | None = None
    is_read: bool | None = None
    is_flagged: bool | None = None
    success: bool = True


class SyncBodyAcceptedOut(BaseModel):
    message_id: str
    job_id: str | None = None
    status: Literal["queued", "in_progress", "complete"]


class TranslateBody(BaseModel):
    segments: list[str] = Field(..., min_length=1)


class TranslateOut(BaseModel):
    translations: list[str]
    target_lang: str


class TranslationLimitsOut(BaseModel):
    max_segments: int
    max_chars: int
    timeout_s: float


class SyncIntentIn(BaseModel):
    client_request_id: str = Field(min_length=1, max_length=64)
    trigger: Literal["manual", "focus", "navigation", "initialization"] = "manual"
    scope: dict = Field(default_factory=dict)


def _is_reliable_email_address(value: str) -> bool:
    if (
        not value
        or any((c.isspace() or c in "<>,;" for c in value))
        or value.count("@") != 1
    ):
        return False
    local, domain = value.split("@", 1)
    local_punct = "!#$%&'*+-/=?^_`{|}~."
    if (
        not local
        or local.startswith(".")
        or local.endswith(".")
        or (".." in local)
        or any((not (c.isalnum() or c in local_punct) for c in local))
        or (len(domain) > 253)
    ):
        return False
    labels = domain.split(".")
    return bool(labels) and all(
        (
            lbl
            and len(lbl) <= 63
            and lbl[0].isalnum()
            and lbl[-1].isalnum()
            and all((c.isalnum() or c == "-" for c in lbl))
            for lbl in labels
        )
    )


def _recipient_addresses(values: list[object]) -> list[MessageEmailAddressOut]:
    result: list[MessageEmailAddressOut] = []
    for value in values:
        raw = "" if value is None else str(value).strip()
        if not raw:
            continue
        try:
            parsed = getaddresses([raw])
        except (TypeError, ValueError):
            parsed = []
        reliable = {
            (n.strip() or None, a.strip())
            for n, a in parsed
            if _is_reliable_email_address(a.strip())
        }
        if not reliable:
            result.append(MessageEmailAddressOut(name=None, address=None, text=raw))
            continue
        for name, address in parsed:
            pair = (name.strip() or None, address.strip())
            if pair in reliable:
                result.append(MessageEmailAddressOut(name=pair[0], address=pair[1]))
            else:
                result.append(
                    MessageEmailAddressOut(
                        name=None,
                        address=None,
                        text=formataddr((name, address)).strip() or raw,
                    )
                )
    return result


def _detail_out(
    detail: MessageDetail,
    is_archived: bool | None,
    archive_state: str | None = None,
    archive_has_error: bool = False,
    remote_images_allowed: bool = False,
    remote_images_message_allowed: bool = False,
    remote_images_sender_allowed: bool = False,
    can_allow_sender: bool = False,
) -> MessageDetailOut:
    signed_count = 0
    att_outs: list[AttachmentOut] = []
    for att in detail.attachments:
        preview_url = None
        if (
            att.is_inline
            and is_supported_inline_image_mime(att.content_type)
            and (signed_count < MAX_INLINE_PREVIEWS_PER_MESSAGE)
        ):
            preview_url = build_inline_image_preview_url(str(att.id))
            signed_count += 1
        att_outs.append(
            AttachmentOut(
                id=str(att.id),
                name=att.filename,
                contentType=att.content_type,
                size=att.size_bytes,
                is_inline=att.is_inline,
                content_id=att.content_id,
                preview_url=preview_url,
            )
        )
    remote_image_mappings = (
        [
            RemoteImageMappingOut(
                url=u, proxy_url=build_remote_image_proxy_url(str(detail.id), u)
            )
            for u in extract_remote_image_urls(detail.body)
        ]
        if remote_images_allowed and detail.body
        else []
    )
    return MessageDetailOut(
        id=str(detail.id),
        account_id=str(detail.account_id),
        subject=detail.subject,
        from_address=detail.from_address,
        from_name=detail.from_name,
        from_=f"{detail.from_name} <{detail.from_address}>"
        if detail.from_name
        else detail.from_address,
        to=", ".join((str(v) for v in detail.to_addresses))
        if detail.to_addresses
        else "",
        cc=", ".join((str(v) for v in detail.cc_addresses))
        if detail.cc_addresses
        else "",
        to_addresses=_recipient_addresses(detail.to_addresses),
        cc_addresses=_recipient_addresses(detail.cc_addresses),
        date=detail.sort_time,
        is_read=detail.is_read,
        is_flagged=detail.is_flagged,
        has_attachments=detail.has_attachments,
        snippet=detail.snippet,
        body=detail.body,
        body_type=detail.body_type,
        parse_error=detail.parse_error,
        color_scheme_hint=getattr(detail, "color_scheme_hint", None),
        is_archived=is_archived,
        archive_state=archive_state,
        archive_has_error=archive_has_error,
        remote_images_allowed=remote_images_allowed,
        remote_images_message_allowed=remote_images_message_allowed,
        remote_images_sender_allowed=remote_images_sender_allowed,
        can_allow_sender=can_allow_sender,
        remote_images=remote_image_mappings,
        attachments=att_outs,
    )


def _rows(items: list[MessageListItem], emails: dict, hints=None) -> list[MessageOut]:
    return [
        MessageOut(
            id=str(i.id),
            verification=hints.get(i.id) if hints else None,
            account_id=str(i.account_id),
            account_email=emails.get(i.account_id),
            subject=i.subject,
            from_address=i.from_address,
            from_name=i.from_name,
            sort_time=i.sort_time,
            is_read=i.is_read,
            is_flagged=i.is_flagged,
            has_attachments=i.has_attachments,
            snippet=i.snippet,
            body_preview=i.body_preview,
            folder_id=str(i.folder_id) if i.folder_id else None,
            locations=[
                MessageFolderLocationOut(folder_id=str(loc.folder_id), role=loc.role)
                for loc in i.locations
            ],
        )
        for i in items
    ]


def _mutation_out(r: MutationResult) -> MutationOut:
    return MutationOut(
        id=str(r.message_id),
        account_id=str(r.account_id),
        operation_id=str(r.operation_id) if r.operation_id is not None else None,
        is_read=r.is_read,
        is_flagged=r.is_flagged,
    )


@router.get("/stats", response_model=GlobalInboxStatsResponseOut)
def api_global_inbox_stats(
    group_id: UUID | None = None,
    folder_role: str = "inbox",
    include_folders: bool = False,
) -> GlobalInboxStatsResponseOut:
    Session = get_session_factory()
    with Session() as session:
        if group_id is not None:
            try:
                base = query_group_inbox_stats(
                    session, group_id, folder_role=folder_role
                )
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
        else:
            base = query_global_inbox_stats(session, folder_role=folder_role)
        folder_map = None
        if include_folders:
            raw_map = list_folder_stats_by_accounts(
                session, [a.account_id for a in base.accounts]
            )
            folder_map = {
                aid: [AccountFolderStatsItemOut(**row) for row in rows]
                for aid, rows in raw_map.items()
            }
        return GlobalInboxStatsResponseOut(
            total_unread=base.total_unread,
            total_count=base.total_count,
            accounts=list(base.accounts),
            folder_stats_by_account=folder_map,
        )


@router.get("/inbox", response_model=PageOut)
def api_unified_inbox(
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = Query(
        None, description="`next_cursor` from the previous page"
    ),
    account_id: UUID | None = None,
    group_id: UUID | None = None,
    is_read: bool | None = Query(None, description="Filter messages by read status"),
    is_flagged: bool | None = Query(
        None, description="Filter messages by flagged status"
    ),
    folder_role: str = Query(
        "inbox", description="Folder role to query (default: inbox)"
    ),
    folder_id: UUID | None = Query(None, description="Specific folder ID to query"),
    sort_order: str = Query(
        "desc",
        pattern="^(asc|desc)$",
        description="Sort order by sort_time (desc or asc)",
    ),
) -> PageOut:
    Session = get_session_factory()
    with Session() as session:
        if group_id is not None and (account_id is not None or folder_id is not None):
            raise HTTPException(
                400, "group_id cannot be combined with account_id or folder_id"
            )
        try:
            if group_id is not None:
                account_ids = enabled_account_ids(session, group_id)
            elif account_id is not None:
                account_ids = [account_id]
            elif folder_id is None:
                account_ids = enabled_account_ids(session)
            else:
                account_ids = None
            page = unified_inbox(
                session,
                account_ids=account_ids,
                folder_id=folder_id,
                limit=limit,
                cursor=cursor,
                is_read=is_read,
                is_flagged=is_flagged,
                folder_role=folder_role,
                sort_order=sort_order,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except InvalidCursor as exc:
            raise HTTPException(400, str(exc)) from exc
        emails = account_emails_by_id(session, [i.account_id for i in page.items])
        return PageOut(items=_rows(page.items, emails, for_ids(session, [i.id for i in page.items])), next_cursor=page.next_cursor)


@router.get("/accounts/{account_id}/folder-stats", response_model=AccountFolderStatsOut)
def api_folder_stats(account_id: UUID) -> AccountFolderStatsOut:
    Session = get_session_factory()
    with Session() as session:
        return AccountFolderStatsOut(
            account_id=str(account_id),
            folders=list_folder_stats_for_account(session, account_id),
        )


def _search_account_ids(
    session, group_id: UUID | None, account_id: UUID | None, folder_id: UUID | None
) -> list[UUID] | None:
    if group_id is not None and (account_id is not None or folder_id is not None):
        raise HTTPException(
            400, "group_id cannot be combined with account_id or folder_id"
        )
    if group_id is not None:
        return enabled_account_ids(session, group_id)
    if account_id is not None:
        return [account_id]
    if folder_id is not None:
        return None
    return enabled_account_ids(session)


def _search_filter_kwargs(
    *,
    folder_role: str | None,
    is_read: bool | None,
    is_flagged: bool | None,
    cursor: str | None,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    if folder_role is not None:
        kwargs["folder_role"] = folder_role
    if is_read is not None:
        kwargs["is_read"] = is_read
    if is_flagged is not None:
        kwargs["is_flagged"] = is_flagged
    if cursor is not None:
        kwargs["cursor"] = cursor
    return kwargs


def _search_page_out(session, page, q: str) -> SearchPageOut:
    item_ids = [i.id for i in page.items]
    emails = account_emails_by_id(session, [i.account_id for i in page.items])
    return SearchPageOut(
        query=page.query,
        contexts=match_contexts(session, item_ids, q),
        items=_rows(page.items, emails, for_ids(session, item_ids)),
        total=page.total,
        offset=page.offset,
        next_offset=page.next_offset,
        next_cursor=getattr(page, "next_cursor", None),
        unread_total=int(getattr(page, "unread_total", 0) or 0),
    )


@router.get("/search", response_model=SearchPageOut)
def api_search(
    q: str = Query(..., min_length=1, max_length=256),
    account_id: UUID | None = None,
    group_id: UUID | None = None,
    folder_id: UUID | None = None,
    folder_role: str | None = None,
    is_read: bool | None = None,
    is_flagged: bool | None = None,
    cursor: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0, le=10000),
) -> SearchPageOut:
    q = q.strip()
    if not q:
        raise HTTPException(422, "search query must not be blank")
    Session = get_session_factory()
    with Session() as session:
        try:
            account_ids = _search_account_ids(session, group_id, account_id, folder_id)
            extra_kwargs = _search_filter_kwargs(
                folder_role=folder_role,
                is_read=is_read,
                is_flagged=is_flagged,
                cursor=cursor,
            )
            page = search_messages_page(
                session,
                query=q,
                account_ids=account_ids,
                folder_id=folder_id,
                limit=limit,
                offset=offset,
                **extra_kwargs,
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except InvalidCursor as exc:
            raise HTTPException(400, str(exc)) from exc
        return _search_page_out(session, page, q)


@router.get("/messages/{message_id}/locate", response_model=MessageOut)
def locate_message(message_id: UUID):
    with get_session_factory()() as session:
        items = messages_by_ids(session, [message_id])
        if not items:
            raise HTTPException(404, "邮件不存在或已移除")
        emails = account_emails_by_id(session, [items[0].account_id])
        return _rows(items, emails, for_ids(session, [message_id]))[0]


@router.get("/messages/{message_id}/source", response_model=str)
def api_original_source(message_id: UUID, response: Response):
    with get_session_factory()() as session:
        message = session.get(Message, message_id)
        if not message:
            raise HTTPException(404, "邮件不存在或已移除")
        blob = session.get(MessageBlob, message.raw_blob_id) if message.raw_blob_id else None
        if not blob:
            raise HTTPException(409, "原文尚未归档")
        digest = blob.content_sha256
    try:
        source = b"".join(BlobStore(blob_root()).iter_plaintext_verified(digest))
    except (OSError, ValueError, BlobCryptoError, RuntimeError):
        raise HTTPException(404, "原文缺失或校验失败") from None
    response.headers["Cache-Control"] = "no-store"
    try:
        return source.decode("utf-8")
    except UnicodeDecodeError:
        return source.decode("latin-1")


class CodePageOut(PageOut):
    indexing: bool


@router.get("/verification-codes", response_model=CodePageOut)
def verification_codes(
    response: Response,
    cursor: str | None = None,
    account_id: UUID | None = None,
    limit: int = Query(50, ge=1, le=100),
):
    response.headers["Cache-Control"] = "no-store"
    with get_session_factory()() as session:
        try:
            hints, next_cursor, indexing = code_page(session, limit, cursor, account_id=account_id)
        except InvalidCursor as exc:
            raise HTTPException(400, str(exc)) from exc
        items = messages_by_ids(session, list(hints))
        emails = account_emails_by_id(session, [i.account_id for i in items])
        return CodePageOut(items=_rows(items, emails, hints), next_cursor=next_cursor, indexing=indexing)


@router.get(
    "/messages/{message_id}",
    response_model=MessageDetailOut,
    response_model_by_alias=True,
)
def api_get_message(message_id: UUID) -> MessageDetailOut:
    Session = get_session_factory()
    with Session() as session:
        result = get_message_detail_with_archive_status(session, message_id)
        if result is None:
            raise HTTPException(404, "message not found")
        detail, is_archived = result
        msg_row = session.get(Message, message_id)
        archive_state_value = msg_row.archive_state if msg_row is not None else None
        archive_error_value = msg_row.archive_error if msg_row is not None else None
        authorization = remote_image_authorization(
            session, message_id, detail.from_address
        )
        try:
            normalize_sender_email(detail.from_address)
            can_allow = True
        except InvalidSenderEmailError:
            can_allow = False
        response = _detail_out(
            detail,
            is_archived,
            archive_state=archive_state_value,
            archive_has_error=bool(archive_error_value),
            remote_images_allowed=authorization.allowed,
            remote_images_message_allowed=authorization.message_allowed,
            remote_images_sender_allowed=authorization.sender_allowed,
            can_allow_sender=can_allow,
        )
        response.recipient_alias = confirmed_alias(session, detail.account_id, detail.to_addresses)
        response.verification = for_ids(session, [message_id]).get(message_id)
        return response


@router.post(
    "/messages/{message_id}/sync-body",
    response_model=SyncBodyAcceptedOut,
    response_model_by_alias=True,
    status_code=202,
)
def api_sync_message_body(message_id: UUID, response: Response) -> SyncBodyAcceptedOut:
    try:
        result = sync_message_body(message_id)
    except (MessageHasNoProviderRemoteId, MessageArchiveStateUnavailable) as exc:
        raise HTTPException(409, str(exc)) from exc
    if result is None:
        raise HTTPException(404, "message not found")
    response.status_code = 200 if result.status == "complete" else 202
    return SyncBodyAcceptedOut(
        message_id=str(result.message_id),
        job_id=str(result.job_id) if result.job_id else None,
        status=result.status,
    )


@router.get("/translation/limits", response_model=TranslationLimitsOut)
def api_translation_limits() -> TranslationLimitsOut:
    Session = get_session_factory()
    with Session() as session:
        overrides = get_translation_settings(session)
    try:
        service = TranslationService(
            config=translation_config_from_settings(get_config(), overrides)
        )
    except TranslationPrivateEndpointError as exc:
        raise HTTPException(
            403, {"code": "translation_private_target_blocked", "error": str(exc)}
        ) from None
    except TranslationEndpointError as exc:
        raise HTTPException(503, str(exc)) from None
    return TranslationLimitsOut(
        max_segments=service.max_segments,
        max_chars=service.max_chars,
        timeout_s=service.timeout_s,
    )


@router.post("/messages/{message_id}/translate", response_model=TranslateOut)
def api_translate_message(message_id: UUID, body: TranslateBody) -> TranslateOut:
    Session = get_session_factory()
    with Session() as session:
        if session.get(Message, message_id) is None:
            raise HTTPException(404, "message not found")
        overrides = get_translation_settings(session)
    try:
        service = TranslationService(
            config=translation_config_from_settings(get_config(), overrides)
        )
        result = service.translate(body.segments)
    except (TranslationPrivateEndpointError, TranslationTargetBlocked) as exc:
        raise HTTPException(
            403, {"code": "translation_private_target_blocked", "error": str(exc)}
        ) from None
    except (TranslationNotConfigured, TranslationEndpointError) as exc:
        raise HTTPException(503, str(exc)) from None
    except TranslationInputError as exc:
        raise HTTPException(422, str(exc)) from None
    except TranslationServiceUnavailable as exc:
        raise HTTPException(502, str(exc)) from None
    return TranslateOut(
        translations=list(result.translations), target_lang=result.target_lang
    )


@router.post("/messages/{message_id}/read", response_model=MutationOut)
def api_set_message_read(message_id: UUID, body: ReadBody) -> MutationOut:
    Session = get_session_factory()
    with Session() as session:
        try:
            result = set_message_read(session, message_id, is_read=body.is_read)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        session.commit()
        return _mutation_out(result)


@router.post("/mark-all-read", response_model=MarkAllReadOut)
def api_mark_all_read(body: MarkAllReadBody) -> MarkAllReadOut:
    Session = get_session_factory()
    if body.group_id is not None and (
        body.account_id is not None or body.folder_id is not None
    ):
        raise HTTPException(
            400, "group_id cannot be combined with account_id or folder_id"
        )
    scope_account_ids = None
    if body.group_id is not None:
        with Session() as scope_session:
            try:
                scope_account_ids = enabled_account_ids(scope_session, body.group_id)
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
    elif body.account_id is None and body.folder_id is None:
        with Session() as scope_session:
            scope_account_ids = enabled_account_ids(scope_session)
    if body.group_id is not None:
        scope_type, scope_id = ("group", str(body.group_id))
    elif body.folder_id is not None:
        scope_type, scope_id = ("folder", str(body.folder_id))
    elif body.account_id is not None:
        scope_type, scope_id = ("account", str(body.account_id))
    else:
        scope_type, scope_id = ("global", None)
    total_count = batches_done = 0
    after_message_id = None
    started_at = time.monotonic()
    query_kw = {"query": body.q} if body.q is not None else {}
    while True:
        if (
            batches_done >= MARK_ALL_READ_MAX_BATCHES
            or time.monotonic() - started_at > MARK_ALL_READ_MAX_SECONDS
        ):
            raise HTTPException(
                500,
                "mark-all-read exceeded its batch/time budget; batches already committed stay applied — retry to continue (idempotent)",
            )
        with Session() as session:
            try:
                batch = mark_all_messages_read(
                    session,
                    account_id=body.account_id,
                    folder_role=body.folder_role,
                    folder_id=body.folder_id,
                    is_flagged=body.is_flagged,
                    group_id=body.group_id if scope_account_ids is None else None,
                    account_ids=scope_account_ids,
                    after_message_id=after_message_id,
                    limit=MARK_ALL_READ_BATCH_SIZE,
                    **query_kw,
                )
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            session.commit()
        batches_done += 1
        total_count += batch.count
        if batch.count < MARK_ALL_READ_BATCH_SIZE:
            break
        if batch.last_message_id is None:
            raise RuntimeError("mark-all-read batch did not return its keyset cursor")
        if after_message_id is not None and batch.last_message_id <= after_message_id:
            raise HTTPException(
                500,
                "mark-all-read cursor did not advance; batches already committed stay applied — retry to continue (idempotent)",
            )
        after_message_id = batch.last_message_id
    return MarkAllReadOut(
        success=True,
        count=total_count,
        account_id=str(body.account_id) if body.account_id else None,
        scope_type=scope_type,
        scope_id=scope_id,
    )


@router.post("/messages/{message_id}/flag", response_model=MutationOut)
def api_set_message_flag(message_id: UUID, body: FlagBody) -> MutationOut:
    Session = get_session_factory()
    with Session() as session:
        try:
            result = set_message_flagged(
                session, message_id, is_flagged=body.is_flagged
            )
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        session.commit()
        return _mutation_out(result)


@router.post("/messages/{message_id}/trash", response_model=MutationOut)
def api_trash_message(message_id: UUID) -> MutationOut:
    Session = get_session_factory()
    with Session() as session:
        try:
            result = trash_message(session, message_id)
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except UnaddressableMessageError as exc:
            raise HTTPException(409, str(exc)) from exc
        session.commit()
        return _mutation_out(result)


@router.get("/attachments/{attachment_id}/open", response_class=StreamingResponse)
def open_attachment(attachment_id: str):
    with get_session_factory()() as session:
        try:
            payload = load_attachment(session, attachment_id)
        except (AttachmentAccessError, PathTraversalRejected):
            raise HTTPException(404, "附件不可用") from None
    try:
        file = payload.open_file()
        kind = verified_type(payload.filename, payload.content_type, file, payload.is_inline)
        file.seek(0)
    except (OSError, ValueError, BlobCryptoError, RuntimeError):
        raise HTTPException(404, "附件不可用") from None
    def chunks():
        with file:
            yield from iter(lambda: file.read(64 * 1024), b"")

    headers = {
        "Content-Disposition": "inline" if kind else content_disposition_attachment(payload.filename),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
        "Cross-Origin-Resource-Policy": "same-origin",
    }
    if kind == "text/plain":
        headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return StreamingResponse(chunks(), media_type=kind or "application/octet-stream", headers=headers)


@router.get(
    "/attachments/{attachment_id}",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def api_get_attachment(attachment_id: str):
    Session = get_session_factory()
    with Session() as session:
        try:
            payload = load_attachment(session, attachment_id)
        except PathTraversalRejected as exc:
            raise HTTPException(400, str(exc)) from exc
        except AttachmentAccessError as exc:
            raise HTTPException(404, str(exc)) from exc
    headers = {
        "Content-Disposition": content_disposition_attachment(payload.filename),
        "X-Content-SHA256": payload.content_sha256,
        "X-Content-Type-Options": "nosniff",
    }
    if payload.size_bytes is not None:
        headers["X-Attachment-Size"] = str(payload.size_bytes)
    return StreamingResponse(
        payload.open_stream(),
        media_type=_safe_attachment_media_type(payload.content_type),
        headers=headers,
    )


def _initial_admission_limit() -> int:
    try:
        return max(1, int(get_config().total_slots))
    except Exception:
        return 1


@router.post("/sync/intents", response_model=SyncPlanOut, status_code=202)
def api_create_sync_intent(body: SyncIntentIn) -> SyncPlanOut:
    Session = get_session_factory()
    with Session() as session:
        try:
            plan, _ = create_sync_plan(
                session,
                client_request_id=body.client_request_id,
                trigger=body.trigger,
                scope=body.scope,
                initial_admission_limit=_initial_admission_limit(),
            )
            session.commit()
            return build_plan_report(session, plan)
        except LookupError as exc:
            session.rollback()
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            session.rollback()
            raise HTTPException(409, str(exc)) from exc


@router.get("/sync/plans/{plan_id}", response_model=SyncPlanOut)
def api_get_sync_plan(plan_id: UUID) -> SyncPlanOut:
    Session = get_session_factory()
    with Session() as session:
        report = get_sync_plan_report(session, plan_id)
        if report is None:
            raise HTTPException(404, "sync plan not found")
        return report


@router.post(
    "/messages/{message_id}/allow-remote-images", response_model=RemoteImagesAllowedOut
)
def api_allow_message_remote_images(message_id: UUID) -> RemoteImagesAllowedOut:
    Session = get_session_factory()
    with Session() as session:
        try:
            allow_message_remote_images(session, message_id)
            session.commit()
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
    return RemoteImagesAllowedOut(success=True, remote_images_allowed=True)


@router.post("/senders/allow-remote-images", response_model=RemoteImagesAllowedOut)
def api_allow_sender_remote_images(body: SenderAllowIn) -> RemoteImagesAllowedOut:
    Session = get_session_factory()
    with Session() as session:
        msg = session.get(Message, body.message_id)
        if msg is None:
            raise HTTPException(404, "message not found")
        try:
            allow_sender_remote_images(session, msg.from_address)
            session.commit()
        except InvalidSenderEmailError as exc:
            raise HTTPException(422, str(exc)) from exc
    return RemoteImagesAllowedOut(success=True, remote_images_allowed=True)


@router.get(
    "/senders/allowed-remote-images", response_model=list[SenderRemoteImageAllowOut]
)
def api_list_allowed_senders() -> list[SenderRemoteImageAllowOut]:
    Session = get_session_factory()
    with Session() as session:
        return [
            SenderRemoteImageAllowOut(
                id=str(r.id), from_address=r.from_address, created_at=r.created_at
            )
            for r in list_allowed_senders(session)
        ]


@router.delete(
    "/senders/allowed-remote-images/{sender_id}", response_model=SenderAllowDeleteOut
)
def api_remove_allowed_sender(sender_id: UUID) -> SenderAllowDeleteOut:
    Session = get_session_factory()
    with Session() as session:
        if not remove_allowed_sender(session, sender_id):
            raise HTTPException(404, "Allowed sender not found")
        session.commit()
    return SenderAllowDeleteOut(success=True)


@preview_router.get(
    "/attachments/{attachment_id}/preview",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"image/*": {}}},
        400: {"description": "Bad Request"},
        401: {"description": "Invalid or expired preview token"},
        403: {"description": "Forbidden attachment preview"},
        404: {"description": "Attachment not found"},
    },
)
@preview_router.head("/attachments/{attachment_id}/preview", include_in_schema=False)
def api_preview_inline_attachment(
    attachment_id: str, request: Request, token: str = Query(...)
):
    if not verify_inline_image_preview_token(attachment_id, token):
        raise HTTPException(401, "Invalid or expired preview token")
    Session = get_session_factory()
    with Session() as session:
        try:
            att_uuid = uuid.UUID(attachment_id)
        except (ValueError, TypeError):
            raise HTTPException(400, "invalid attachment UUID")
        att = session.get(Attachment, att_uuid)
        if att is None:
            raise HTTPException(404, "attachment not found")
        if not att.is_inline:
            raise HTTPException(403, "attachment is not inline")
        if not is_supported_inline_image_mime(att.content_type):
            raise HTTPException(403, "unsupported inline image format")
        try:
            payload = load_attachment(session, attachment_id)
        except PathTraversalRejected as exc:
            raise HTTPException(400, str(exc)) from exc
        except AttachmentAccessError as exc:
            raise HTTPException(404, str(exc)) from exc
    stream = payload.open_stream()
    first_chunk = next(stream, b"")
    if not _is_valid_image_magic(first_chunk, att.content_type):
        raise HTTPException(403, "attachment content magic does not match image format")
    headers = {
        "Content-Disposition": "inline",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    if payload.size_bytes is not None:
        headers["X-Attachment-Size"] = str(payload.size_bytes)
    media = payload.content_type or "application/octet-stream"
    if request.method == "HEAD":
        return Response(status_code=200, media_type=media, headers=headers)

    def _safe_stream():
        if first_chunk:
            yield first_chunk
        yield from stream

    return StreamingResponse(_safe_stream(), media_type=media, headers=headers)


@preview_router.get(
    "/messages/{message_id}/remote-images",
    response_class=StreamingResponse,
    responses={
        200: {"content": {"image/*": {}}},
        400: {"description": "Bad Request or SSRF check failed"},
        401: {"description": "Invalid or expired remote image token"},
        403: {"description": "Remote images are not allowed for this message"},
        404: {"description": "Message not found"},
        413: {"description": "Remote image exceeded size limit"},
        415: {"description": "Unsupported or dangerous image format"},
        502: {"description": "Bad Gateway fetching remote image"},
    },
)
@preview_router.head("/messages/{message_id}/remote-images", include_in_schema=False)
def api_proxy_remote_image(
    message_id: str, request: Request, url: str = Query(...), token: str = Query(...)
):
    if not verify_remote_image_proxy_token(message_id, url, token):
        raise HTTPException(401, "Invalid or expired remote image token")
    Session = get_session_factory()
    with Session() as session:
        try:
            msg_uuid = uuid.UUID(message_id)
        except (ValueError, TypeError):
            raise HTTPException(400, "Invalid message UUID")
        msg = session.get(Message, msg_uuid)
        if msg is None:
            raise HTTPException(404, "Message not found")
        if not is_remote_images_allowed(session, msg_uuid, msg.from_address):
            raise HTTPException(403, "Remote images are not allowed for this message")
    try:
        mime, stream = fetch_safe_remote_image(url)
    except SSRFSecurityError:
        raise HTTPException(400, "Remote image target is not allowed")
    except UnsupportedImageFormatError:
        raise HTTPException(415, "Unsupported or dangerous image format")
    except RemoteImageSizeLimitError:
        raise HTTPException(413, "Remote image exceeded maximum allowed size")
    except RemoteImageTimeoutError:
        raise HTTPException(504, "Upstream image request timed out")
    except RemoteImageFetchError:
        raise HTTPException(502, "Failed to fetch remote image from upstream")
    except Exception:
        raise HTTPException(500, "Internal error proxying remote image")
    headers = {
        "Content-Disposition": "inline",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=86400",
        "Content-Security-Policy": "default-src 'none'",
    }
    if request.method == "HEAD":
        return Response(status_code=200, media_type=mime, headers=headers)
    return StreamingResponse(stream, media_type=mime, headers=headers)
