"""商品 / 变体 / 价格事件 / 商品快照。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("store_id", "external_id", name="uq_product_store_external"),
        Index("ix_product_type_vendor", "product_type", "vendor"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(100), index=True)
    handle: Mapped[str] = mapped_column(String(200), index=True)
    title: Mapped[str] = mapped_column(String(400))
    url: Mapped[str] = mapped_column(String(500), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    vendor: Mapped[str] = mapped_column(String(200), default="")
    product_type: Mapped[str] = mapped_column(String(200), default="")
    platform: Mapped[str] = mapped_column(String(30), default="", index=True)  # shopify / amazon / ebay / walmart
    cross_platform_key: Mapped[str] = mapped_column(String(160), default="", index=True)
    crawl_collections: Mapped[str] = mapped_column(Text, default="[]")  # JSON · 整站采集所属 Shopify 分类名
    tags: Mapped[str] = mapped_column(Text, default="[]")  # JSON
    images: Mapped[str] = mapped_column(Text, default="[]")  # JSON
    options: Mapped[str] = mapped_column(Text, default="[]")  # JSON
    price: Mapped[float] = mapped_column(Float, default=0.0)  # 首变体价格
    compare_at_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    shopify_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    shopify_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active / removed
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    store: Mapped["Store"] = relationship()  # noqa: F821
    variants: Mapped[list["Variant"]] = relationship(back_populates="product", cascade="all, delete-orphan")
    reviews: Mapped[list["Review"]] = relationship(back_populates="product", cascade="all, delete-orphan")

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "external_id": self.external_id,
            "handle": self.handle,
            "title": self.title,
            "url": self.url,
            "description": self.description,
            "product_type": self.product_type,
            "crawl_collections": self.crawl_collections,
            "vendor": self.vendor,
            "platform": self.platform or "",
            "cross_platform_key": self.cross_platform_key or "",
            "tags": self.tags,
            "images": self.images,
            "price": self.price,
            "compare_at_price": self.compare_at_price,
            "currency": self.currency,
            "status": self.status,
            "first_seen": self.first_seen.isoformat() if self.first_seen else None,
            "last_seen": self.last_seen.isoformat() if self.last_seen else None,
        }


class Variant(Base):
    __tablename__ = "variants"
    __table_args__ = (UniqueConstraint("product_id", "external_id", name="uq_variant_product_external"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    external_id: Mapped[str] = mapped_column(String(100), index=True)
    title: Mapped[str] = mapped_column(String(200), default="")
    sku: Mapped[str] = mapped_column(String(100), default="")
    price: Mapped[float] = mapped_column(Float, default=0.0)
    compare_at_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    option1: Mapped[str] = mapped_column(String(100), default="")
    option2: Mapped[str] = mapped_column(String(100), default="")
    option3: Mapped[str] = mapped_column(String(100), default="")
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    inventory_visible: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(Integer, default=1)
    image_url: Mapped[str] = mapped_column(String(500), default="")
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    product: Mapped[Product] = relationship(back_populates="variants")

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "external_id": self.external_id,
            "title": self.title,
            "sku": self.sku,
            "price": self.price,
            "compare_at_price": self.compare_at_price,
            "option1": self.option1,
            "option2": self.option2,
            "option3": self.option3,
            "available": self.available,
            "image_url": self.image_url or "",
        }


class PriceEvent(Base):
    __tablename__ = "prices"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("variants.id"), nullable=True)
    price: Mapped[float] = mapped_column(Float)
    compare_at_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


class ProductSnapshot(Base):
    __tablename__ = "product_snapshots"
    __table_args__ = (Index("ix_psnap_product_time", "product_id", "crawl_time"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    crawl_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    price: Mapped[float] = mapped_column(Float, default=0.0)
    compare_at_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    title_hash: Mapped[str] = mapped_column(String(64), default="")
    description_hash: Mapped[str] = mapped_column(String(64), default="")