"""Single-user drafts and outbox. No external actions on GET or service startup."""
import asyncio
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
from typing import Annotated, Literal
from mail_core.mail.application.correspondence import conversation, derive

from pydantic import AwareDatetime, BaseModel, BeforeValidator, Field
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import literal_column, select, tuple_
from sqlalchemy.exc import IntegrityError

from mail_core.api.senders import _session_only
from mail_core.blobs.quota import QuotaExceededError
from mail_core.db.session import get_session_factory
from mail_core.mail.application.outgoing import Draft, deliver, prepare, store_files
from mail_core.mail.storage.models import Account, Message, OutgoingMessage


class OutgoingValidationError(BaseModel):
    detail: str


router = APIRouter(
    prefix="/api/outgoing", dependencies=[Depends(_session_only)],
    responses={422: {"model": OutgoingValidationError}},
)


def validation_message(errors: list) -> str:
    hints = {
        "limit": "分页大小应为 1 至 500",
        "before_id": "分页游标中的邮件标识无效",
        "before_updated_at": "分页游标中的更新时间无效，请提供带时区的时间",
        "revision": "请检查邮件修订号",
        "action": "请选择有效的原信操作",
    }
    for error in errors:
        location = error.get("loc", ())
        if location[:1] == ("path",):
            return "邮件标识无效"
        if location[:1] == ("query",) and len(location) > 1:
            return hints.get(location[1], "请检查发件箱筛选条件")
    return "请检查草稿字段及附件大小"



def _find(session, uid, revision=None):
    msg = session.get(OutgoingMessage, uid, with_for_update=revision is not None)
    if msg is None:
        raise HTTPException(404, "草稿不存在")
    if revision is not None and msg.content.get("history"):
        raise HTTPException(409, "历史提交不可修改")
    if revision is not None and msg.revision != revision:
        raise HTTPException(409, "邮件已在其他窗口更新，请保留当前输入并重新打开")
    return msg


class OutgoingSummary(BaseModel):
    id: UUID
    state: str
    history: bool = False
    revision: int
    updated_at: datetime
    due_at: datetime | None = None
    submitted_at: datetime | None = None
    refused: list[str] = Field(default_factory=list)
    sender_id: UUID | None = None
    sender: str | None = None
    subject: str | None = None


class OutgoingDraftDetail(OutgoingSummary):
    history: Literal[False]
    draft: Draft


class OutgoingReceipt(OutgoingSummary):
    history: Literal[True]


# Boolean literals distinguish these branches. OpenAPI discriminator mappings
# use string keys and would turn the generated client flags into strings.
OutgoingDetail = OutgoingDraftDetail | OutgoingReceipt
ExistingRevision = Annotated[int, Query(ge=1)]


def _summary(row) -> dict:
    return dict(id=row.id, state=row.state, history=bool(row.content.get("history")), revision=row.revision, updated_at=row.updated_at,
                due_at=row.due_at, submitted_at=row.submitted_at, refused=row.refused,
                sender_id=row.content.get("sender_id"), sender=row.content.get("sender"),
                subject=row.content.get("subject"))


def _cursor_timestamp(value: str) -> str:
    # AwareDatetime also accepts numeric epochs; this API only exposes RFC 3339.
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
                        r"(?:[.][0-9]+)?(?:[Zz]|[+-][0-9]{2}:[0-9]{2})", value):
        raise ValueError("分页游标时间格式无效")
    return value


CursorTime = Annotated[AwareDatetime, BeforeValidator(_cursor_timestamp)]


@router.get("", response_model=list[OutgoingSummary])
def messages(
    state: Literal["draft", "waiting", "sending", "accepted", "partial", "rejected", "unknown"] | None = None,
    exclude_draft: bool = False,
    visible_only: bool = False,
    account_id: UUID | None = None,
    limit: int = Query(100, ge=1, le=500),
    before_updated_at: CursorTime | None = None,
    before_id: UUID | None = None,
):
    if (before_updated_at is None) != (before_id is None):
        raise HTTPException(422, "分页游标参数需成对提供")
    ordering = (OutgoingMessage.updated_at.desc(), OutgoingMessage.id.desc())
    page = select(OutgoingMessage).order_by(*ordering).limit(limit)
    if state:
        page = page.where(OutgoingMessage.state == state)
    if visible_only:
        page = page.where(OutgoingMessage.state != literal_column("'accepted'"))
    if exclude_draft:
        page = page.where(OutgoingMessage.state != "draft")
    if account_id is not None:
        page = page.where(OutgoingMessage.content["sender_id"].astext == str(account_id))
    if before_updated_at is not None and before_id is not None:
        page = page.where(tuple_(OutgoingMessage.updated_at, OutgoingMessage.id) < (before_updated_at, before_id))
    # Keep JSON extraction above LIMIT, including for generic prepared plans.
    row = page.subquery("page").c
    stmt = select(
        row.id, row.state, row.revision, row.updated_at, row.due_at,
        row.submitted_at, row.refused,
        row.content["sender_id"].astext.label("sender_id"),
        row.content["sender"].astext.label("sender"),
        row.content["subject"].astext.label("subject"),
        (row.content["history"].astext == "true").label("history"),
    ).order_by(row.updated_at.desc(), row.id.desc())
    with get_session_factory()() as session:
        rows = session.execute(stmt).all()
    return [
        OutgoingSummary(
            id=r.id, state=r.state, history=bool(r.history), revision=r.revision,
            updated_at=r.updated_at, due_at=r.due_at, submitted_at=r.submitted_at,
            refused=list(r.refused or []),
            sender_id=UUID(r.sender_id) if r.sender_id else None,
            sender=r.sender, subject=r.subject)
        for r in rows
    ]


@router.get("/{uid}", response_model=OutgoingDetail)
def detail(uid: UUID):
    with get_session_factory()() as session:
        row = _find(session, uid)
        summary = _summary(row)
        if summary["history"]:
            return summary
        return {**summary, "draft": row.content}


@router.put("/{uid}", response_model=OutgoingSummary)
def save(uid: UUID, revision: Annotated[int, Query(ge=0)], body: Draft):
    try:
        with get_session_factory().begin() as session:
            if revision == 0:
                row = OutgoingMessage(id=uid, revision=0, state="draft")
                session.add(row)
            else:
                row = _find(session, uid, revision)
                if row.state not in {"draft", "rejected", "partial"}:
                    raise HTTPException(409, "当前状态不允许编辑")
            account = session.get(Account, body.sender_id) if body.sender_id else None
            size = sum(f.size for f in body.files)
            if account and account.provider == "graph" and any(f.data for f in body.files):
                from mail_core.mail.application.outgoing import validate_limit
                validate_limit("graph", size)
            restricted = (row.content or {}).get("retry_only", [])
            if row.state in ("partial", "rejected"):
                # Keep the immutable receipt even when the retry draft is later deleted.
                receipt = {k: row.content.get(k) for k in ("sender", "sender_id", "subject")}
                receipt["history"] = True
                session.add(OutgoingMessage(
                    id=uuid4(), revision=1, state=row.state, content=receipt,
                    updated_at=row.updated_at, submitted_at=row.submitted_at, refused=row.refused,
                ))
                if row.state == "partial":
                    restricted = list(row.refused)
                row.refused = []
                row.due_at = row.submitted_at = None
            row.content = body.model_dump(mode="json", exclude={"files": {"__all__": {"data"}}})
            row.content["sender"] = account.email if account else None
            if restricted:
                row.content["retry_only"] = restricted
            row.updated_at = datetime.now(timezone.utc)
            row.revision += 1
            row.state = "draft"
            session.flush()
            store_files(session, uid, body)
            return _summary(row)
    except IntegrityError:
        raise HTTPException(409, "草稿或附件版本冲突，未覆盖已有内容") from None
    except (ValueError, QuotaExceededError):
        raise HTTPException(400, "附件未保存，请检查大小、文件和可用空间") from None


@router.delete("/{uid}", response_model=bool)
def discard(uid: UUID, revision: ExistingRevision):
    with get_session_factory().begin() as session:
        row = _find(session, uid, revision)
        if row.state not in {"draft", "rejected", "partial"}:
            raise HTTPException(409, "只可删除草稿或明确失败的邮件")
        session.delete(row)
    return True


async def _wait_and_send(uid: UUID, revision: int, due_at: datetime):
    await asyncio.sleep(max(0, (due_at - datetime.now(timezone.utc)).total_seconds()))
    await asyncio.to_thread(deliver, uid, revision)


@router.post("/{uid}/send", response_model=OutgoingSummary)
def enqueue(uid: UUID, revision: ExistingRevision, background: BackgroundTasks):
    with get_session_factory().begin() as session:
        row = _find(session, uid, revision)
        if row.state != "draft":
            raise HTTPException(409, "请勿重复发送")
        try:
            prepare(session, row)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        row.state = "waiting"
        row.updated_at = datetime.now(timezone.utc)
        row.due_at = row.updated_at + timedelta(seconds=10)
        row.revision += 1
        background.add_task(_wait_and_send, uid, row.revision, row.due_at)
        return _summary(row)


@router.post("/{uid}/undo", response_model=OutgoingSummary)
def undo(uid: UUID, revision: ExistingRevision):
    with get_session_factory().begin() as session:
        row = _find(session, uid, revision)
        if row.state != "waiting" or datetime.now(timezone.utc) >= row.due_at:
            raise HTTPException(409, "已过撤销时间")
        row.state = "draft"
        row.due_at = None
        row.revision += 1
        row.updated_at = datetime.now(timezone.utc)
        return _summary(row)


class OriginalDraft(BaseModel):
    draft: Draft
    missing: list[str]
    sender: str
    warn_identity: bool
    changed_target: bool
    unreadable: bool


class ConversationEntry(BaseModel):
    codes: list[str] = Field(default_factory=list)
    id: UUID
    sender: str
    date: datetime | None
    subject: str
    text: str | None


@router.get("/original/{uid}", response_model=OriginalDraft | list[ConversationEntry])
def original(uid: UUID, action: Literal["reply", "all", "forward", "conversation"]):
    with get_session_factory().begin() as session:
        message = session.get(Message, uid)
        if message is None:
            raise HTTPException(404, "原信不存在")
        if action == "conversation":
            from mail_core.mail.application.verification_codes import for_ids
            rows = [row for row in conversation(session, message) if row["id"] != uid]
            hints = for_ids(session, [row["id"] for row in rows])
            for row in rows:
                if row["id"] in hints:
                    row["codes"] = hints[row["id"]].codes
            return rows
        return derive(session, message, action)
