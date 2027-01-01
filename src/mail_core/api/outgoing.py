"""Single-user drafts and outbox. No external actions on GET or service startup."""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4
from typing import Literal
from mail_core.mail.application.correspondence import conversation, derive

from pydantic import BaseModel, Field
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import select, tuple_
from sqlalchemy.exc import IntegrityError

from mail_core.api.senders import _session_only
from mail_core.blobs.quota import QuotaExceededError
from mail_core.db.session import get_session_factory
from mail_core.mail.application.outgoing import Draft, deliver, prepare, store_files
from mail_core.mail.storage.models import Account, Message, OutgoingMessage

router = APIRouter(prefix="/api/outgoing", dependencies=[Depends(_session_only)])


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


class OutgoingDetail(OutgoingSummary):
    draft: Draft


def _summary(row) -> dict:
    return dict(id=row.id, state=row.state, history=bool(row.content.get("history")), revision=row.revision, updated_at=row.updated_at,
                due_at=row.due_at, submitted_at=row.submitted_at, refused=row.refused,
                sender_id=row.content.get("sender_id"), sender=row.content.get("sender"),
                subject=row.content.get("subject"))


@router.get("", response_model=list[OutgoingSummary])
def messages(
    state: Literal["draft", "waiting", "sending", "accepted", "partial", "rejected", "unknown"] | None = None,
    exclude_draft: bool = False,
    visible_only: bool = False,
    limit: int = Query(100, ge=1, le=500),
    before_updated_at: datetime | None = None,
    before_id: UUID | None = None,
):
    if (before_updated_at is None) != (before_id is None):
        raise HTTPException(422, "分页游标参数需成对提供")
    content = OutgoingMessage.content
    ordering = (OutgoingMessage.updated_at.desc(), OutgoingMessage.id.desc())
    page = select(OutgoingMessage.id).order_by(*ordering).limit(limit)
    if state:
        page = page.where(OutgoingMessage.state == state)
    if visible_only:
        page = page.where(OutgoingMessage.state != "accepted")
    if exclude_draft:
        page = page.where(OutgoingMessage.state != "draft")
    if before_updated_at is not None and before_id is not None:
        page = page.where(tuple_(OutgoingMessage.updated_at, OutgoingMessage.id) < (before_updated_at, before_id))
    page_rows = page.subquery("page")
    stmt = (
        select(
            OutgoingMessage.id, OutgoingMessage.state, OutgoingMessage.revision,
            OutgoingMessage.updated_at, OutgoingMessage.due_at,
            OutgoingMessage.submitted_at, OutgoingMessage.refused,
            content["sender_id"].astext.label("sender_id"),
            content["sender"].astext.label("sender"),
            content["subject"].astext.label("subject"),
            (content["history"].astext == "true").label("history"),
        )
        .join(page_rows, OutgoingMessage.id == page_rows.c.id)
        .order_by(*ordering)
    )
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
        return {**_summary(row), "draft": row.content}


@router.put("/{uid}", response_model=OutgoingSummary)
def save(uid: UUID, revision: int, body: Draft):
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
def discard(uid: UUID, revision: int):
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
def enqueue(uid: UUID, revision: int, background: BackgroundTasks):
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
def undo(uid: UUID, revision: int):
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
