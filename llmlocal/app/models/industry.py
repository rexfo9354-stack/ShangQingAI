"""行业扩展实体（Phase 6–8 骨架）。

三类业务共用一张最小只读表，按 `industry` 区分：
- saas：SaaS 产品情报（定价、评分、评论量、品类）；
- app：App / 插件市场（下载/评分、商店、分类）；
- b2b：B2B 工业品（型号、起订量、价格区间、供应商）。
扩展字段放 extra_data(JSON)，避免为每条业务线重复建表；当前只提供只读查询。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class IndustryEntity(Base):
    __tablename__ = "industry_entities"
    __table_args__ = (
        UniqueConstraint("industry", "source", "external_id", name="uq_industry_source_external"),
        Index("ix_industry_entities_industry_category", "industry", "category"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    industry: Mapped[str] = mapped_column(String(20), index=True)   # saas / app / b2b
    external_id: Mapped[str] = mapped_column(String(160), default="")

    name: Mapped[str] = mapped_column(String(300), index=True)
    vendor: Mapped[str] = mapped_column(String(200), default="")
    category: Mapped[str] = mapped_column(String(200), default="")
    subcategory: Mapped[str] = mapped_column(String(200), default="")
    url: Mapped[str] = mapped_column(String(1000), default="")
    description: Mapped[str] = mapped_column(Text, default="")

    pricing_model: Mapped[str] = mapped_column(String(60), default="")  # free / freemium / subscription / quote
    price_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="USD")

    rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    review_count: Mapped[int] = mapped_column(Integer, default=0)
    popularity: Mapped[float | None] = mapped_column(Float, nullable=True)  # 下载量 / 搜索热度 / 询盘指数

    source: Mapped[str] = mapped_column(String(60), default="manual")
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    extra_data: Mapped[str] = mapped_column(Text, default="{}")

    # 行业实体 ↔ 竞品监控打通：人工确认的关联（匹配候选由 services.industry.match_candidates 计算）
    competitor_id: Mapped[int | None] = mapped_column(ForeignKey("competitors.id"), nullable=True, index=True)

    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    def metadata_dict(self) -> dict:
        try:
            return json.loads(self.extra_data) if self.extra_data else {}
        except (json.JSONDecodeError, TypeError):
            return {}

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "industry": self.industry,
            "external_id": self.external_id,
            "name": self.name,
            "vendor": self.vendor,
            "category": self.category,
            "subcategory": self.subcategory,
            "url": self.url,
            "description": self.description,
            "pricing_model": self.pricing_model,
            "price_min": self.price_min,
            "price_max": self.price_max,
            "currency": self.currency,
            "rating": self.rating,
            "review_count": self.review_count,
            "popularity": self.popularity,
            "source": self.source,
            "status": self.status,
            "competitor_id": self.competitor_id,
            "metadata": self.metadata_dict(),
            "first_seen": self.first_seen.isoformat() if self.first_seen else None,
            "last_seen": self.last_seen.isoformat() if self.last_seen else None,
        }
