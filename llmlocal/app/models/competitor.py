"""竞品/店铺表。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Competitor(Base):
    __tablename__ = "competitors"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    domain: Mapped[str] = mapped_column(String(200), index=True)
    homepage_url: Mapped[str] = mapped_column(String(500), default="")
    country: Mapped[str] = mapped_column(String(40), default="")
    platform: Mapped[str] = mapped_column(String(40), default="unknown")  # shopify / woocommerce / other
    is_shopify: Mapped[bool] = mapped_column(Boolean, default=False)
    industry: Mapped[str] = mapped_column(String(100), default="")
    b2b: Mapped[bool] = mapped_column(Boolean, default=False)
    product_count: Mapped[int] = mapped_column(Integer, default=0)
    has_google_ads: Mapped[bool] = mapped_column(Boolean, default=False)
    google_advertiser_id: Mapped[str] = mapped_column(String(80), default="", index=True)
    status: Mapped[str] = mapped_column(String(20), default="discovered")  # discovered / active / archived
    notes: Mapped[str] = mapped_column(Text, default="")
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    stores: Mapped[list["Store"]] = relationship(back_populates="competitor", cascade="all, delete-orphan")

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "domain": self.domain,
            "homepage_url": self.homepage_url,
            "country": self.country,
            "platform": self.platform,
            "is_shopify": self.is_shopify,
            "industry": self.industry,
            "b2b": self.b2b,
            "product_count": self.product_count,
            "has_google_ads": self.has_google_ads,
            "google_advertiser_id": self.google_advertiser_id,
            "status": self.status,
            "notes": self.notes,
        }


class Store(Base):
    __tablename__ = "stores"
    __table_args__ = (UniqueConstraint("competitor_id", "url", name="uq_store_competitor_url"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    competitor_id: Mapped[int] = mapped_column(ForeignKey("competitors.id"), index=True)
    url: Mapped[str] = mapped_column(String(500), index=True)
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    locale: Mapped[str] = mapped_column(String(20), default="en")
    source: Mapped[str] = mapped_column(String(40), default="manual")  # manual / discover / search
    catalog_category: Mapped[str] = mapped_column(String(200), default="")
    last_crawl_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    competitor: Mapped[Competitor] = relationship(back_populates="stores")
    products: Mapped[list["Product"]] = relationship(back_populates="store", cascade="all, delete-orphan")


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(200), default="")
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id"), nullable=True)
    url: Mapped[str] = mapped_column(String(500), default="")
    product_count: Mapped[int] = mapped_column(Integer, default=0)
    # Phase 3 新增字段
    normalized_name: Mapped[str] = mapped_column(String(200), default="", index=True)
    source_type: Mapped[str] = mapped_column(String(30), default="crawl")  # crawl / manual / import
    source_record_id: Mapped[str] = mapped_column(String(80), default="")
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active / disabled / merged