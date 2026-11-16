"""Chat 会话持久化 API（§19.2 P1）：多会话 CRUD + 消息读写。

写消息在 /api/analyze(/stream) 内完成（带 session_id 时）；
本模块另暴露 save_exchange / history_context 供 Agent 路由复用。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db import commit_with_retry, get_db
from app.models.chat import ChatMessage, ChatSession

log = logging.getLogger(__name__)

router = APIRouter()

_TITLE_LEN = 20
_HISTORY_LIMIT = 6
_HISTORY_TEXT_LEN = 200


def get_or_create_session(db: Session, session_id: int | None, first_question: str = "") -> ChatSession:
    """session_id 有效则返回；否则自动建会话（标题取首条问题前 20 字）。"""
    if session_id:
        s = db.get(ChatSession, session_id)
        if s is not None:
            return s
    title = (first_question or "").strip().replace("\n", " ")[:_TITLE_LEN] or "新会话"
    s = ChatSession(title=title)
    db.add(s)
    db.flush()
    return s


def save_exchange(
    db: Session,
    chat: ChatSession,
    question: str,
    answer_md: str,
    steps: list[dict],
    intent: str = "",
    error: bool = False,
) -> None:
    """一问一答落库，并刷新会话标题（首条）与更新时间。"""

    def _stage() -> None:
        # rollback 会丢弃待提交对象，重试前需重新挂载
        db.add(ChatMessage(session_id=chat.id, role="user", text=question))
        db.add(
            ChatMessage(
                session_id=chat.id,
                role="assistant",
                text=answer_md or "",
                steps=json.dumps(steps or [], ensure_ascii=False),
                intent=intent or "",
                error=1 if error else 0,
            )
        )
        if chat.title in ("", "新会话"):
            chat.title = question.strip().replace("\n", " ")[:_TITLE_LEN] or "新会话"
        chat.updated_at = datetime.now(timezone.utc)

    _stage()
    try:
        commit_with_retry(db, replay=_stage)
    except OperationalError:
        # 落库失败不应吞掉本次分析结果：回滚并记录，回答照常返回
        log.exception("对话落库失败（不影响本次回答）")
        db.rollback()


def history_context(db: Session, session_id: int, limit: int = _HISTORY_LIMIT) -> str:
    """最近 N 条消息拼成多轮上下文前缀（截断防爆 token）。"""
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id.desc())
        .limit(limit)
        .all()
    )
    rows.reverse()
    if not rows:
        return ""
    lines = [f"{'用户' if r.role == 'user' else '助手'}：{(r.text or '')[:_HISTORY_TEXT_LEN]}" for r in rows]
    return "【历史对话】\n" + "\n".join(lines) + "\n"


class SessionIn(BaseModel):
    title: str = "新会话"


@router.get("/chat/sessions")
def list_sessions(db: Session = Depends(get_db)) -> list[dict]:
    cnt = func.count(ChatMessage.id)
    rows = (
        db.query(ChatSession, cnt)
        .outerjoin(ChatMessage, ChatMessage.session_id == ChatSession.id)
        .group_by(ChatSession.id)
        .order_by(ChatSession.updated_at.desc())
        .all()
    )
    return [s.as_dict(message_count=n) for s, n in rows]


@router.post("/chat/sessions")
def create_session(body: SessionIn, db: Session = Depends(get_db)) -> dict:
    s = ChatSession(title=(body.title or "新会话")[:120])
    db.add(s)
    commit_with_retry(db)
    db.refresh(s)
    return s.as_dict()


@router.get("/chat/sessions/{session_id}/messages")
def list_messages(session_id: int, db: Session = Depends(get_db)) -> list[dict]:
    if db.get(ChatSession, session_id) is None:
        raise HTTPException(404, "会话不存在")
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id.asc())
        .all()
    )
    return [r.as_dict() for r in rows]


class MessageIn(BaseModel):
    role: str
    text: str = ""
    steps: list = []
    intent: str = ""
    error: bool = False


@router.post("/chat/sessions/{session_id}/messages")
def add_message(session_id: int, body: MessageIn, db: Session = Depends(get_db)) -> dict:
    """快捷指令/CSV 导入等非 analyze 链路产生的消息落库。"""
    s = db.get(ChatSession, session_id)
    if s is None:
        raise HTTPException(404, "会话不存在")
    if body.role not in ("user", "assistant"):
        raise HTTPException(400, "role 仅支持 user/assistant")
    m = ChatMessage(
        session_id=session_id,
        role=body.role,
        text=body.text,
        steps=json.dumps(body.steps or [], ensure_ascii=False),
        intent=body.intent,
        error=1 if body.error else 0,
    )
    if s.title in ("", "新会话") and body.role == "user" and body.text.strip():
        s.title = body.text.strip().replace("\n", " ")[:_TITLE_LEN]
    s.updated_at = datetime.now(timezone.utc)
    db.add(m)
    commit_with_retry(db)
    db.refresh(m)
    return m.as_dict()


@router.delete("/chat/sessions/{session_id}")
def delete_session(session_id: int, db: Session = Depends(get_db)) -> dict:
    s = db.get(ChatSession, session_id)
    if s is None:
        raise HTTPException(404, "会话不存在")
    db.query(ChatMessage).filter(ChatMessage.session_id == session_id).delete()
    db.delete(s)
    db.commit()
    return {"ok": True}
