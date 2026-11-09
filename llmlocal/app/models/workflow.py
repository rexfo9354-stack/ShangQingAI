"""工作流 checkpoint 与人工审批（Phase 4 · V2.0 §8）。

只记录「关键步骤 + 审批结论」，不重写既有 Agent / 采集链路：
- prepare 阶段只读（预览），approve 才落库或改状态，reject 丢弃；
- 步骤级审计（prepare → approval），可回溯谁在何时通过了什么。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (Index("ix_workflow_runs_status_created", "status", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workflow: Mapped[str] = mapped_column(String(60), index=True)  # opportunity_generation / competitor_event_triage
    subject_type: Mapped[str] = mapped_column(String(40), default="")
    subject_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    status: Mapped[str] = mapped_column(String(20), default="pending_approval", index=True)
    # pending_approval / completed / rejected / failed
    current_step: Mapped[str] = mapped_column(String(40), default="")

    params: Mapped[str] = mapped_column(Text, default="{}")   # JSON 输入参数（审批通过后据此续跑）
    preview: Mapped[str] = mapped_column(Text, default="{}")  # JSON 审批预览（只读结论摘要）
    result: Mapped[str] = mapped_column(Text, default="{}")   # JSON 应用结果

    actor: Mapped[str] = mapped_column(String(60), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    STATUSES = ("pending_approval", "completed", "rejected", "failed")

    def as_dict(self) -> dict:
        import json

        def _load(raw: str, default):
            try:
                return json.loads(raw) if raw else default
            except (json.JSONDecodeError, TypeError):
                return default

        return {
            "id": self.id,
            "workflow": self.workflow,
            "subject_type": self.subject_type,
            "subject_id": self.subject_id,
            "status": self.status,
            "current_step": self.current_step,
            "params": _load(self.params, {}),
            "preview": _load(self.preview, {}),
            "result": _load(self.result, {}),
            "actor": self.actor,
            "note": self.note,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "decided_at": self.decided_at.isoformat() if self.decided_at else None,
        }


class WorkflowStep(Base):
    __tablename__ = "workflow_steps"
    __table_args__ = (Index("ix_workflow_steps_run_step", "run_id", "step"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("workflow_runs.id"), index=True)
    step: Mapped[str] = mapped_column(String(40))          # prepare / approval / apply
    status: Mapped[str] = mapped_column(String(20), default="done")
    # done / pending_approval / approved / rejected / failed
    summary: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "run_id": self.run_id,
            "step": self.step,
            "status": self.status,
            "summary": self.summary,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "decided_at": self.decided_at.isoformat() if self.decided_at else None,
        }
