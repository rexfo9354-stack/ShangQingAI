"""需求候选 DemandCandidate（Phase 2 VOC 需求闭环 · V2.0 §4.5）。

生命周期（§4.2）：聚合生成 → 确定性评分 → 人工评审 → 产品需求/验证任务。
分数由 processors.voc 确定性公式计算；LLM 只写 rationale 解释，不改分数。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DemandCandidate(Base):
    __tablename__ = "demand_candidates"
    __table_args__ = (
        UniqueConstraint("group_key", name="uq_demand_group_key"),  # 幂等 upsert 锚点
        Index("ix_demand_status_score", "status", "demand_score"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    competitor_id: Mapped[int | None] = mapped_column(ForeignKey("competitors.id"), nullable=True, index=True)
    group_key: Mapped[str] = mapped_column(String(300), unique=True)  # major|aspect|pain 幂等指纹
    title: Mapped[str] = mapped_column(String(160), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(60), default="")   # 一级主题

    source_count: Mapped[int] = mapped_column(Integer, default=0)          # 来源评论数（去重后）
    affected_product_count: Mapped[int] = mapped_column(Integer, default=0)
    total_product_count: Mapped[int] = mapped_column(Integer, default=0)

    frequency_score: Mapped[float] = mapped_column(Float, default=0.0)
    growth_score: Mapped[float] = mapped_column(Float, default=0.0)
    severity_score: Mapped[float] = mapped_column(Float, default=0.0)
    coverage_score: Mapped[float] = mapped_column(Float, default=0.0)
    demand_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)  # §4.6 总分 0-100

    evidence_ids: Mapped[str] = mapped_column(Text, default="[]")   # JSON 评论 id 列表（可追溯到原始评论）
    rationale: Mapped[str] = mapped_column(Text, default="")         # LLM 解释（后补，只解释不改分）

    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)  # draft/confirmed/rejected/archived
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    STATUSES = ("draft", "confirmed", "rejected", "archived")

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "competitor_id": self.competitor_id,
            "group_key": self.group_key,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "source_count": self.source_count,
            "affected_product_count": self.affected_product_count,
            "total_product_count": self.total_product_count,
            "frequency_score": self.frequency_score,
            "growth_score": self.growth_score,
            "severity_score": self.severity_score,
            "coverage_score": self.coverage_score,
            "demand_score": self.demand_score,
            "status": self.status,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
