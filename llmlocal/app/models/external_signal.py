"""外部 API 标准化信号（Demand / Keyword / PainPoint / ContentDemand）。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ExternalSignal(Base):
    __tablename__ = "external_signals"
    __table_args__ = (
        UniqueConstraint("source", "dedupe_key", name="uq_ext_signal_source_dedupe"),
        Index("ix_ext_signal_type_source", "signal_type", "source"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    signal_type: Mapped[str] = mapped_column(String(40), index=True)  # DemandSignal | Keyword | PainPoint | ContentDemand
    source: Mapped[str] = mapped_column(String(40), index=True)
    query: Mapped[str] = mapped_column(String(300), default="")
    dedupe_key: Mapped[str] = mapped_column(String(200), default="")
    title: Mapped[str] = mapped_column(String(500), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(500), default="")
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    competitor_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
