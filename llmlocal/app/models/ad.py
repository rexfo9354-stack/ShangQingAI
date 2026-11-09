"""广告 Ads + 广告快照。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Ad(Base):
    __tablename__ = "ads"
    __table_args__ = (UniqueConstraint("advertiser", "external_id", name="uq_ad_advertiser_external"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(String(120), index=True, default="")
    advertiser: Mapped[str] = mapped_column(String(200), index=True, default="")
    advertiser_id: Mapped[str] = mapped_column(String(80), index=True, default="")
    competitor_id: Mapped[int | None] = mapped_column(ForeignKey("competitors.id"), nullable=True, index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True, index=True)
    product_guess: Mapped[str] = mapped_column(Text, default="")  # LLM 推断的产品（长度不可控）
    domain: Mapped[str] = mapped_column(String(200), default="")
    format: Mapped[str] = mapped_column(String(20), default="text")  # text / image / video
    channel: Mapped[str] = mapped_column(String(30), default="")     # search / shopping / youtube / display
    country: Mapped[str] = mapped_column(String(40), default="US")
    creative_hash: Mapped[str] = mapped_column(String(64), default="")
    copy_hash: Mapped[str] = mapped_column(String(64), default="")
    landing_page: Mapped[str] = mapped_column(String(500), default="")
    headline: Mapped[str] = mapped_column(String(500), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    offer: Mapped[str] = mapped_column(String(300), default="")
    impressions_low: Mapped[int] = mapped_column(Integer, default=0)
    impressions_high: Mapped[int] = mapped_column(Integer, default=0)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    active: Mapped[bool] = mapped_column(default=True)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "external_id": self.external_id,
            "advertiser": self.advertiser,
            "advertiser_id": self.advertiser_id,
            "product_guess": self.product_guess,
            "domain": self.domain,
            "format": self.format,
            "channel": self.channel,
            "country": self.country,
            "landing_page": self.landing_page,
            "headline": self.headline,
            "body": self.body,
            "price": self.price,
            "offer": self.offer,
            "first_seen": self.first_seen.isoformat() if self.first_seen else None,
            "last_seen": self.last_seen.isoformat() if self.last_seen else None,
            "active": self.active,
        }


class AdSnapshot(Base):
    __tablename__ = "ad_snapshots"
    __table_args__ = (Index("ix_adsnap_ad_time", "ad_id", "crawl_time"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ad_id: Mapped[int] = mapped_column(ForeignKey("ads.id"), index=True)
    crawl_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    creative_hash: Mapped[str] = mapped_column(String(64), default="")
    copy_hash: Mapped[str] = mapped_column(String(64), default="")
    landing_page: Mapped[str] = mapped_column(String(500), default="")
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    offer: Mapped[str] = mapped_column(String(300), default="")