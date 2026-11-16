"""Phase 4：商品-品类关系 + 统计快照表（方案文档 §6.4 / §8.3）。

表：
- product_category_relations — 商品 ↔ 网站原生分类 ↔ 标准品类 关系
- website_category_stat_snapshot — 网站×网站分类 统计快照
- website_stat_snapshot — 网站 级统计快照
- market_category_stat_snapshot — 市场×标准品类 统计快照
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    Float,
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


class ProductCategoryRelation(Base):
    """商品与网站原生分类的关系（§6.4）。

    - 一个商品可属于多个网站原生分类
    - industry_category_id 冗余自 category_mappings，用于统计查询
    - relation_source: crawl_collections / manual / llm
    - valid_from/valid_to 支持历史关系失效
    """

    __tablename__ = "product_category_relations"
    __table_args__ = (
        # 同一商品同一网站分类只保留一条有效关系
        Index("ix_pcr_product", "product_id"),
        Index("ix_pcr_website_cat", "website_category_id"),
        Index("ix_pcr_industry_cat", "industry_category_id"),
        UniqueConstraint(
            "product_id", "website_category_id", "valid_to",
            name="uq_pcr_prod_cat_valid",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    website_category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    industry_category_id: Mapped[int | None] = mapped_column(
        ForeignKey("industry_categories.id"), nullable=True
    )
    relation_source: Mapped[str] = mapped_column(String(40), default="crawl_collections")
    mapping_id: Mapped[int | None] = mapped_column(
        ForeignKey("category_mappings.id"), nullable=True
    )
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    # NULL = 当前有效；非 NULL = 历史关系（已失效）
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class WebsiteCategoryStatSnapshot(Base):
    """网站 × 网站原生分类 统计快照（§8.3）。"""

    __tablename__ = "website_category_stat_snapshot"
    __table_args__ = (
        Index("ix_wcs_website", "website_id"),
        Index("ix_wcs_industry_cat", "industry_category_id"),
        Index("ix_wcs_time", "snapshot_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    website_id: Mapped[int] = mapped_column(ForeignKey("competitors.id"))
    website_category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    industry_category_id: Mapped[int | None] = mapped_column(
        ForeignKey("industry_categories.id"), nullable=True
    )
    product_count: Mapped[int] = mapped_column(default=0)
    active_product_count: Mapped[int] = mapped_column(default=0)
    priced_product_count: Mapped[int] = mapped_column(default=0)
    reviewed_product_count: Mapped[int] = mapped_column(default=0)
    collected_review_count: Mapped[int] = mapped_column(default=0)
    price_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_avg: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency_distribution_json: Mapped[str] = mapped_column(Text, default="{}")
    snapshot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    calculation_version: Mapped[str] = mapped_column(String(20), default="1.0")


class WebsiteStatSnapshot(Base):
    """网站 级统计快照（§8.3）。"""

    __tablename__ = "website_stat_snapshot"
    __table_args__ = (
        Index("ix_ws_website", "website_id"),
        Index("ix_ws_time", "snapshot_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    website_id: Mapped[int] = mapped_column(ForeignKey("competitors.id"))
    site_category_count: Mapped[int] = mapped_column(default=0)
    mapped_category_count: Mapped[int] = mapped_column(default=0)
    unmapped_category_count: Mapped[int] = mapped_column(default=0)
    product_count: Mapped[int] = mapped_column(default=0)
    active_product_count: Mapped[int] = mapped_column(default=0)
    priced_product_count: Mapped[int] = mapped_column(default=0)
    reviewed_product_count: Mapped[int] = mapped_column(default=0)
    last_successful_ingestion_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    snapshot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    calculation_version: Mapped[str] = mapped_column(String(20), default="1.0")


class MarketCategoryStatSnapshot(Base):
    """市场 × 标准品类 统计快照（§8.3）。"""

    __tablename__ = "market_category_stat_snapshot"
    __table_args__ = (
        Index("ix_mcs_market", "market_id"),
        Index("ix_mcs_industry_cat", "industry_category_id"),
        Index("ix_mcs_time", "snapshot_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    market_id: Mapped[int] = mapped_column(ForeignKey("markets.id"))
    industry_category_id: Mapped[int | None] = mapped_column(
        ForeignKey("industry_categories.id"), nullable=True
    )
    site_type_code: Mapped[str] = mapped_column(String(40), default="all")
    website_count: Mapped[int] = mapped_column(default=0)
    site_category_count: Mapped[int] = mapped_column(default=0)
    product_count: Mapped[int] = mapped_column(default=0)
    active_product_count: Mapped[int] = mapped_column(default=0)
    snapshot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    calculation_version: Mapped[str] = mapped_column(String(20), default="1.0")
