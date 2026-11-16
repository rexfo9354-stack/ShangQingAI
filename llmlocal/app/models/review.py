"""评论 Reviews + 评论快照。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("product_id", "external_id", name="uq_review_product_external"),
        Index("ix_review_product_rating", "product_id", "rating"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(120), default="")
    source: Mapped[str] = mapped_column(String(40), default="shopify")  # shopify / amazon / import
    author: Mapped[str] = mapped_column(String(200), default="")
    rating: Mapped[int] = mapped_column(Integer, default=0)  # 1-5
    title: Mapped[str] = mapped_column(String(400), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    country: Mapped[str] = mapped_column(String(40), default="")
    review_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    sentiment: Mapped[str] = mapped_column(String(20), default="")  # positive / negative / neutral
    topic: Mapped[str] = mapped_column(String(60), default="")      # 一级痛点：software/hardware/guide/after-sale/logistics
    subtopic: Mapped[str] = mapped_column(String(80), default="")
    severity: Mapped[int] = mapped_column(Integer, default=0)       # 1-5
    customer_type: Mapped[str] = mapped_column(String(60), default="")
    pain_point: Mapped[str] = mapped_column(Text, default="")   # LLM 输出，长度不可控（PG 严格限长）
    opportunity: Mapped[str] = mapped_column(Text, default="")
    analyzed: Mapped[bool] = mapped_column(default=False)

    # --- Phase 2 VOC 分析结构统一（V2.0 §4.3）---
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)  # 0-1；LLM 结果高 / 规则兜底低
    analysis_source: Mapped[str] = mapped_column(String(20), default="")    # llm / rules_fallback / duplicate / legacy
    review_language: Mapped[str] = mapped_column(String(20), default="")    # 评论语言（en/zh…）
    feature_request: Mapped[str] = mapped_column(Text, default="")   # 功能需求表达
    product_attribute: Mapped[str] = mapped_column(Text, default="") # 涉及产品属性
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    llm_model: Mapped[str] = mapped_column(String(80), default="")          # 分析所用模型版本（§4.7）

    product: Mapped["Product"] = relationship(back_populates="reviews")  # noqa: F821

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "external_id": self.external_id,
            "source": self.source,
            "author": self.author,
            "rating": self.rating,
            "title": self.title,
            "content": self.content,
            "country": self.country,
            "review_date": self.review_date.isoformat() if self.review_date else None,
            "sentiment": self.sentiment,
            "topic": self.topic,
            "subtopic": self.subtopic,
            "severity": self.severity,
            "customer_type": self.customer_type,
            "pain_point": self.pain_point,
            "opportunity": self.opportunity,
            "analyzed": self.analyzed,
            "confidence": self.confidence,
            "analysis_source": self.analysis_source,
            "review_language": self.review_language,
            "feature_request": self.feature_request,
            "product_attribute": self.product_attribute,
            "analyzed_at": self.analyzed_at.isoformat() if self.analyzed_at else None,
            "llm_model": self.llm_model,
        }


class ReviewSnapshot(Base):
    __tablename__ = "review_snapshots"
    __table_args__ = (Index("ix_rsnap_product_time", "product_id", "crawl_time"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    crawl_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    review_count: Mapped[int] = mapped_column(Integer, default=0)
    avg_rating: Mapped[float] = mapped_column(Float, default=0.0)