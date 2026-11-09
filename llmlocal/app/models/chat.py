"""Chat 会话持久化（§19.2 P1）：AI 控制台多会话 + 多轮上下文。

只新增两张表，不改既有 Agent/报告链路：
- chat_sessions：会话（标题取首条用户消息前 20 字）
- chat_messages：消息（role/user+assistant，steps 存 JSON 文本供执行日志回放）
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120), default="新会话")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    def as_dict(self, message_count: int = 0) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "message_count": message_count,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_messages_session_id", "session_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("chat_sessions.id"))
    role: Mapped[str] = mapped_column(String(20))  # user / assistant
    text: Mapped[str] = mapped_column(Text, default="")
    steps: Mapped[str] = mapped_column(Text, default="[]")  # JSON：[{agent,status,detail}]
    intent: Mapped[str] = mapped_column(String(40), default="")
    error: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    def as_dict(self) -> dict:
        try:
            steps = json.loads(self.steps) if self.steps else []
        except (json.JSONDecodeError, TypeError):
            steps = []
        return {
            "id": self.id,
            "session_id": self.session_id,
            "role": self.role,
            "text": self.text,
            "steps": steps,
            "intent": self.intent,
            "error": bool(self.error),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
