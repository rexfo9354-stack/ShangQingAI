"""商业机会 Opportunity 与验证实验（Phase 3 · V2.0 §5.4）。

分数由 processors.opportunity 确定性公式计算（§5.5），缺失数据不记零而是降低覆盖率/置信度；
LLM 只解释不改分。评估假设（§5.6）与验证实验结果（§5.8）均可追溯。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Opportunity(Base):
    __tablename__ = "opportunities"
    __table_args__ = (
        UniqueConstraint("group_key", name="uq_opportunity_group_key"),  # 幂等 upsert 锚点
        Index("ix_opportunity_status_score", "status", "total_score"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    group_key: Mapped[str] = mapped_column(String(300), unique=True)
    title: Mapped[str] = mapped_column(Text, default="")  # LLM 机会标题，长度不可控
    category: Mapped[str] = mapped_column(String(120), default="", index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    source_type: Mapped[str] = mapped_column(String(20), default="category")  # category / demand
    demand_candidate_id: Mapped[int | None] = mapped_column(
        ForeignKey("demand_candidates.id"), nullable=True, index=True
    )

    # §5.4 分项评分（None = 数据缺失，不当作 0 分）
    market_demand_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    pain_point_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    competition_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_space_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    trend_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    profitability_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_score: Mapped[float] = mapped_column(Float, default=0.0, index=True)

    data_coverage: Mapped[float] = mapped_column(Float, default=0.0)  # 0-1，可用分项权重占比
    confidence: Mapped[float] = mapped_column(Float, default=0.0)     # 0-1，覆盖率×证据充足度
    evidence_count: Mapped[int] = mapped_column(Integer, default=0)
    missing_data: Mapped[str] = mapped_column(Text, default="[]")     # JSON 缺失分项说明

    evidence_ids: Mapped[str] = mapped_column(Text, default="[]")     # JSON 证据引用（type:id）
    assumptions: Mapped[str] = mapped_column(Text, default="{}")      # JSON 测算假设（用户可改）
    economics: Mapped[str] = mapped_column(Text, default="{}")        # JSON 测算结果
    rationale: Mapped[str] = mapped_column(Text, default="")          # LLM 解释（后补，不改分）

    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    # draft / confirmed / rejected / testing / validated / archived
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    STATUSES = ("draft", "confirmed", "rejected", "testing", "validated", "archived")

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "group_key": self.group_key,
            "title": self.title,
            "category": self.category,
            "description": self.description,
            "source_type": self.source_type,
            "demand_candidate_id": self.demand_candidate_id,
            "market_demand_score": self.market_demand_score,
            "pain_point_score": self.pain_point_score,
            "competition_score": self.competition_score,
            "price_space_score": self.price_space_score,
            "trend_score": self.trend_score,
            "profitability_score": self.profitability_score,
            "total_score": self.total_score,
            "data_coverage": self.data_coverage,
            "confidence": self.confidence,
            "evidence_count": self.evidence_count,
            "status": self.status,
            "reviewed_at": self.reviewed_at.isoformat() if self.reviewed_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class OpportunityExperiment(Base):
    """验证实验与复盘（§5.2 验证实验 → 结果复盘；§5.8「能够记录验证实验结果」）。"""

    __tablename__ = "opportunity_experiments"
    __table_args__ = (Index("ix_oppexp_opportunity", "opportunity_id", "started_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id"), index=True)
    hypothesis: Mapped[str] = mapped_column(Text, default="")       # 验证假设
    metric: Mapped[str] = mapped_column(String(120), default="")    # 指标名
    target_value: Mapped[float | None] = mapped_column(Float, nullable=True)  # 目标值
    actual_value: Mapped[float | None] = mapped_column(Float, nullable=True)  # 实测值
    result: Mapped[str] = mapped_column(String(20), default="running")  # running/passed/failed/inconclusive
    notes: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "opportunity_id": self.opportunity_id,
            "hypothesis": self.hypothesis,
            "metric": self.metric,
            "target_value": self.target_value,
            "actual_value": self.actual_value,
            "result": self.result,
            "notes": self.notes,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "ended_at": self.ended_at.isoformat() if self.ended_at else None,
        }
