"""竞品变化事件 + 告警（Phase 1 竞品监控闭环 · V2.0 §3.4）。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CompetitorEvent(Base):
    """竞品发生的业务级变化（价格/捄件/上新/下架…），可追溯。"""

    __tablename__ = "competitor_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    competitor_id: Mapped[int] = mapped_column(ForeignKey("competitors.id"), index=True)
    store_id: Mapped[int | None] = mapped_column(ForeignKey("stores.id"), nullable=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(40), index=True)  # PRICE_DOWN/PRICE_UP/PRODUCT_NEW/PRODUCT_CHANGE/PRODUCT_DELISTED
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)  # 价格类事件的变化幅度（负=降价）
    change_summary: Mapped[str] = mapped_column(Text, default="")  # 确定性摘要（计算层生成）
    severity: Mapped[str] = mapped_column(String(10), index=True, default="low")  # critical/high/medium/low
    status: Mapped[str] = mapped_column(String(20), index=True, default="open")  # open/acknowledged/ignored
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    dedupe_key: Mapped[str] = mapped_column(String(120), default="", index=True)  # 同窗去重键

    alerts: Mapped[list["Alert"]] = relationship(back_populates="event", cascade="all, delete-orphan")

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "competitor_id": self.competitor_id,
            "store_id": self.store_id,
            "product_id": self.product_id,
            "event_type": self.event_type,
            "old_value": self.old_value,
            "new_value": self.new_value,
            "change_pct": self.change_pct,
            "change_summary": self.change_summary,
            "severity": self.severity,
            "status": self.status,
            "detected_at": self.detected_at.isoformat() if self.detected_at else None,
        }


class Alert(Base):
    """事件告警（达到分级阈值的才生成，§3.5）。"""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("competitor_events.id"), index=True)
    alert_level: Mapped[str] = mapped_column(String(10), index=True)  # 跟随事件 severity
    title: Mapped[str] = mapped_column(Text, default="")  # 事件标题常拼接商品标题（400），200 不够用
    content: Mapped[str] = mapped_column(Text, default="")
    delivery_status: Mapped[str] = mapped_column(String(20), default="pending")  # pending/delivered/none（暂无推送通道，诚实留待演进）
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    event: Mapped["CompetitorEvent"] = relationship(back_populates="alerts")

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "event_id": self.event_id,
            "alert_level": self.alert_level,
            "title": self.title,
            "content": self.content,
            "delivery_status": self.delivery_status,
            "acknowledged_at": self.acknowledged_at.isoformat() if self.acknowledged_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
