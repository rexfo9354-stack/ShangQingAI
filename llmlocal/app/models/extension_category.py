"""Chrome 扩展「品类目录」同步表（与店铺 Category 无关）。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ExtensionCategory(Base):
    __tablename__ = "extension_categories"
    __table_args__ = (UniqueConstraint("ext_id", name="uq_extension_category_ext_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    ext_id: Mapped[str] = mapped_column(String(80), index=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    emoji: Mapped[str] = mapped_column(String(16), default="📁")
    sort_order: Mapped[int] = mapped_column(Integer, default=50)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    def as_dict(self) -> dict:
        return {
            "id": self.ext_id,
            "name": self.name,
            "emoji": self.emoji,
            "order": self.sort_order,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
