"""行业品类标准库 Phase 1。
表：industries · industry_categories · category_synonyms · category_attributes
字段严格对齐方案文档 §3.2–§3.5。SQLite INTEGER 自增主键。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Industry(Base):
    """行业根节点。示例：汽车与摩托车 / 庭院与园艺 / 家居与家具。"""

    __tablename__ = "industries"
    __table_args__ = (UniqueConstraint("code", name="uq_industry_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="active")  # active/disabled
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    categories: Mapped[list["IndustryCategory"]] = relationship(
        back_populates="industry", cascade="all, delete-orphan"
    )


class IndustryCategory(Base):
    """行业标准品类（树状）。code 稳定、name 可改名、物理删除优先停用。"""

    __tablename__ = "industry_categories"
    __table_args__ = (
        UniqueConstraint("industry_id", "code", name="uq_ic_industry_code"),
        Index("ix_ic_industry_level", "industry_id", "level"),
        Index("ix_ic_parent", "parent_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    industry_id: Mapped[int] = mapped_column(ForeignKey("industries.id"), index=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("industry_categories.id"), nullable=True)
    code: Mapped[str] = mapped_column(String(64), index=True)  # 稳定编码，改名不换 code
    name: Mapped[str] = mapped_column(String(200))
    name_en: Mapped[str] = mapped_column(String(200), default="")
    slug: Mapped[str] = mapped_column(String(200), default="")
    level: Mapped[int] = mapped_column(Integer, default=1)
    path: Mapped[str] = mapped_column(String(500), default="")  # 物化路径，如 "12/35/78"
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="active")  # active/disabled/draft
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    schema_version: Mapped[str] = mapped_column(String(40), default="v1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    industry: Mapped["Industry"] = relationship(back_populates="categories")
    parent: Mapped["IndustryCategory | None"] = relationship(remote_side=lambda: IndustryCategory.id)
    synonyms: Mapped[list["CategorySynonym"]] = relationship(
        back_populates="category", cascade="all, delete-orphan"
    )
    attributes: Mapped[list["CategoryAttribute"]] = relationship(
        back_populates="category", cascade="all, delete-orphan"
    )


class CategorySynonym(Base):
    """品类同义词。用于搜索召回和映射候选。"""

    __tablename__ = "category_synonyms"
    __table_args__ = (
        UniqueConstraint("category_id", "locale", "synonym", name="uq_synonym_cat_locale_syn"),
        Index("ix_synonym_norm", "normalized_synonym"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("industry_categories.id"), index=True)
    locale: Mapped[str] = mapped_column(String(16), default="en")  # en / zh / de / ...
    synonym: Mapped[str] = mapped_column(String(200))
    normalized_synonym: Mapped[str] = mapped_column(String(200), default="")
    synonym_type: Mapped[str] = mapped_column(
        String(30), default="alias"
    )  # alias / translation / abbreviation / spelling_variant
    source: Mapped[str] = mapped_column(String(80), default="seed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    category: Mapped["IndustryCategory"] = relationship(back_populates="synonyms")


class CategoryAttribute(Base):
    """品类属性定义。用于后续筛选、商品对比。Phase 1 只存定义不做强制。"""

    __tablename__ = "category_attributes"
    __table_args__ = (
        UniqueConstraint("category_id", "attribute_code", name="uq_attr_cat_code"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("industry_categories.id"), index=True)
    attribute_code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    data_type: Mapped[str] = mapped_column(String(30), default="string")  # string / number / enum / boolean
    unit: Mapped[str] = mapped_column(String(20), default="")
    is_required: Mapped[bool] = mapped_column(default=False)
    is_filterable: Mapped[bool] = mapped_column(default=True)
    validation_schema: Mapped[str] = mapped_column(Text, default="{}")  # JSON · 扩展用
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    category: Mapped["IndustryCategory"] = relationship(back_populates="attributes")
