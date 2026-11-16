"""市场与站点类型模型 Phase 2。
表：markets · market_members · website_markets · website_platforms
字段严格对齐方案文档 §4。SQLite INTEGER 自增主键。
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
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Market(Base):
    """市场（国家 / 区域 / 全球）。code 稳定、market_type 区分粒度。"""

    __tablename__ = "markets"
    __table_args__ = (
        UniqueConstraint("code", name="uq_market_code"),
        Index("ix_market_type", "market_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), index=True)  # US / GB / EU / GLOBAL
    name: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200), default="")
    market_type: Mapped[str] = mapped_column(
        String(20), default="country"
    )  # country / region / global
    iso2: Mapped[str] = mapped_column(String(2), default="")
    iso3: Mapped[str] = mapped_column(String(3), default="")
    currency_code: Mapped[str] = mapped_column(String(3), default="USD")
    default_locale: Mapped[str] = mapped_column(String(20), default="en")
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("markets.id"), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="active")  # active/disabled
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    members: Mapped[list["MarketMember"]] = relationship(
        back_populates="market",
        foreign_keys="MarketMember.market_id",
        cascade="all, delete-orphan",
    )
    websites: Mapped[list["WebsiteMarket"]] = relationship(
        back_populates="market", cascade="all, delete-orphan"
    )


class MarketMember(Base):
    """区域市场包含哪些国家市场。仅当 market_type=region 时有意义。"""

    __tablename__ = "market_members"
    __table_args__ = (
        UniqueConstraint("market_id", "country_market_id", name="uq_mm_market_country"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    market_id: Mapped[int] = mapped_column(ForeignKey("markets.id"), index=True)
    country_market_id: Mapped[int] = mapped_column(ForeignKey("markets.id"), index=True)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    market: Mapped["Market"] = relationship(
        back_populates="members", foreign_keys=[market_id]
    )


class WebsiteMarket(Base):
    """站点(competitor)覆盖哪些市场。多对多关系表，含证据和置信度。"""

    __tablename__ = "website_markets"
    __table_args__ = (
        UniqueConstraint("website_id", "market_id", name="uq_wm_website_market"),
        Index("ix_wm_market", "market_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    website_id: Mapped[int] = mapped_column(
        ForeignKey("competitors.id"), index=True
    )  # competitor_id
    market_id: Mapped[int] = mapped_column(ForeignKey("markets.id"), index=True)
    coverage_type: Mapped[str] = mapped_column(
        String(20), default="secondary"
    )  # primary / secondary / shipping_to
    evidence: Mapped[str] = mapped_column(Text, default="")  # 检测到的信号
    confidence: Mapped[float] = mapped_column(default=0.5)  # 0..1
    verified_status: Mapped[str] = mapped_column(
        String(20), default="unverified"
    )  # unverified / verified / rejected
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    market: Mapped["Market"] = relationship(back_populates="websites")


class WebsitePlatform(Base):
    """站点(competitor)使用的电商平台。一个站点可能多平台。"""

    __tablename__ = "website_platforms"
    __table_args__ = (
        UniqueConstraint("website_id", "platform_code", name="uq_wp_website_platform"),
        Index("ix_wp_platform", "platform_code"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    website_id: Mapped[int] = mapped_column(ForeignKey("competitors.id"), index=True)
    platform_code: Mapped[str] = mapped_column(
        String(40), index=True
    )  # shopify / woocommerce / magento / bigcommerce / custom / unknown
    detection_method: Mapped[str] = mapped_column(
        String(40), default="unknown"
    )  # header_meta / fingerprint / manual
    detection_evidence: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(default=0.5)
    verified_status: Mapped[str] = mapped_column(
        String(20), default="unverified"
    )  # unverified / verified / rejected
    first_detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
