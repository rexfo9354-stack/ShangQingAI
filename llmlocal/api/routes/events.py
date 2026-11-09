"""竞品变化事件与告警接口（Phase 1 监控闭环 · V2.0 §10.1）。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.event import Alert, CompetitorEvent

router = APIRouter()

_VALID_STATUS = {"open", "acknowledged", "ignored"}


@router.get("/competitor-events")
def list_events(
    competitor_id: int | None = None,
    product_id: int | None = None,
    event_type: str | None = None,
    severity: str | None = None,
    status: str | None = "open",
    limit: int = 100,
    db: Session = Depends(get_db),
):
    stmt = select(CompetitorEvent).order_by(CompetitorEvent.detected_at.desc()).limit(max(1, min(limit, 500)))
    if competitor_id is not None:
        stmt = stmt.where(CompetitorEvent.competitor_id == competitor_id)
    if product_id is not None:
        stmt = stmt.where(CompetitorEvent.product_id == product_id)
    if event_type:
        stmt = stmt.where(CompetitorEvent.event_type == event_type)
    if severity:
        stmt = stmt.where(CompetitorEvent.severity == severity)
    if status:
        stmt = stmt.where(CompetitorEvent.status == status)
    rows = db.scalars(stmt).all()
    return [e.as_dict() for e in rows]


@router.get("/competitor-events/{event_id}")
def get_event(event_id: int, db: Session = Depends(get_db)):
    e = db.get(CompetitorEvent, event_id)
    if e is None:
        raise HTTPException(status_code=404, detail="事件不存在")
    out = e.as_dict()
    out["alerts"] = [a.as_dict() for a in db.scalars(select(Alert).where(Alert.event_id == e.id)).all()]
    return out


def _set_event_status(event_id: int, status: str, db: Session) -> dict:
    e = db.get(CompetitorEvent, event_id)
    if e is None:
        raise HTTPException(status_code=404, detail="事件不存在")
    e.status = status
    # 同步事件下未确认告警的确认时间（acknowledge 语义）
    if status == "acknowledged":
        now = datetime.now(timezone.utc)
        for a in db.scalars(select(Alert).where(Alert.event_id == e.id, Alert.acknowledged_at.is_(None))).all():
            a.acknowledged_at = now
    db.commit()
    return e.as_dict()


@router.post("/competitor-events/{event_id}/acknowledge")
def acknowledge_event(event_id: int, db: Session = Depends(get_db)):
    return _set_event_status(event_id, "acknowledged", db)


@router.post("/competitor-events/{event_id}/ignore")
def ignore_event(event_id: int, db: Session = Depends(get_db)):
    return _set_event_status(event_id, "ignored", db)


@router.get("/alerts")
def list_alerts(
    alert_level: str | None = None,
    only_unacknowledged: bool = False,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    stmt = select(Alert).order_by(Alert.created_at.desc()).limit(max(1, min(limit, 500)))
    if alert_level:
        stmt = stmt.where(Alert.alert_level == alert_level)
    if only_unacknowledged:
        stmt = stmt.where(Alert.acknowledged_at.is_(None))
    rows = db.scalars(stmt).all()
    events = {e.id: e for e in db.scalars(select(CompetitorEvent).where(CompetitorEvent.id.in_([r.event_id for r in rows]))).all()} if rows else {}
    out = []
    for a in rows:
        d = a.as_dict()
        e = events.get(a.event_id)
        d["event"] = e.as_dict() if e else None
        out.append(d)
    return out


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: int, db: Session = Depends(get_db)):
    a = db.get(Alert, alert_id)
    if a is None:
        raise HTTPException(status_code=404, detail="告警不存在")
    a.acknowledged_at = datetime.now(timezone.utc)
    db.commit()
    return a.as_dict()
