"""Phase 3：网站原生分类 category_mapping model。
表：category_mappings — 把网站原生 categories 映射到行业标准 industry_categories。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CategoryMapping(Base):
    """网站原生分类 → 行业标准分类映射。

    review_status 流转：
      pending → auto_approved（confidence >= 0.9 自动批准）
      pending → approved / rejected（人工审核）
    """

    __tablename__ = "category_mappings"
    __table_args__ = (
        UniqueConstraint(
            "website_category_id", "industry_category_id",
            name="uq_cm_web_ind",
        ),
        Index("ix_cm_website_cat", "website_category_id"),
        Index("ix_cm_industry_cat", "industry_category_id"),
        Index("ix_cm_review", "review_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    website_category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id"), index=True
    )
    industry_category_id: Mapped[int] = mapped_column(
        ForeignKey("industry_categories.id"), index=True
    )
    mapping_type: Mapped[str] = mapped_column(
        String(30), default="synonym_match"
    )  # exact_match / synonym_match / keyword_path / llm / manual
    mapping_method: Mapped[str] = mapped_column(
        String(60), default=""
    )  # 方法描述，如 "synonym_exact+keyword_path"
    confidence: Mapped[float] = mapped_column(default=0.0)
    review_status: Mapped[str] = mapped_column(
        String(20), default="pending"
    )  # pending / auto_approved / approved / rejected
    evidence: Mapped[str] = mapped_column(Text, default="")  # 匹配证据 JSON/文本
    reviewed_by: Mapped[str] = mapped_column(String(80), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
