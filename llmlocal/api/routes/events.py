"""竞品变化事件与告警接口（Phase 1 监控闭环 · V2.0 §10.1）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.competitor import Competitor
from app.models.event import Alert, CompetitorEvent
from app.models.product import Product

router = APIRouter()

_VALID_STATUS = {"open", "acknowledged", "ignored"}
_SORT_COLUMNS = {
    "detected_at": CompetitorEvent.detected_at,
    "severity": CompetitorEvent.severity,
    "event_type": CompetitorEvent.event_type,
    "status": CompetitorEvent.status,
}


def _split_multi(value: str | None) -> list[str]:
    """多选筛选：逗号分隔（如 severity=critical,high）。"""
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def _parse_dt(value: str | None, *, end_of_day: bool = False) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if end_of_day and len(value.strip()) <= 10:
        dt = dt + timedelta(days=1) - timedelta(microseconds=1)
    return dt


@router.get("/competitor-events")
def list_events(
    competitor_id: int | None = None,
    product_id: int | None = None,
    event_type: str | None = None,
    severity: str | None = None,
    status: str | None = "open",
    q: str | None = None,
    start: str | None = None,
    end: str | None = None,
    sort: str = "detected_at",
    order: str = "desc",
    offset: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    """竞品事件列表：支持多选类型/严重度/状态、时间范围、关键词、排序与分页。"""
    stmt = select(CompetitorEvent)
    if competitor_id is not None:
        stmt = stmt.where(CompetitorEvent.competitor_id == competitor_id)
    if product_id is not None:
        stmt = stmt.where(CompetitorEvent.product_id == product_id)
    types = _split_multi(event_type)
    if types:
        stmt = stmt.where(CompetitorEvent.event_type.in_(types))
    severities = _split_multi(severity)
    if severities:
        stmt = stmt.where(CompetitorEvent.severity.in_(severities))
    statuses = [s for s in _split_multi(status) if s in _VALID_STATUS]
    if statuses:
        stmt = stmt.where(CompetitorEvent.status.in_(statuses))
    if q and q.strip():
        stmt = stmt.where(CompetitorEvent.change_summary.contains(q.strip()))
    since = _parse_dt(start)
    until = _parse_dt(end, end_of_day=True)
    if since:
        stmt = stmt.where(CompetitorEvent.detected_at >= since)
    if until:
        stmt = stmt.where(CompetitorEvent.detected_at <= until)

    column = _SORT_COLUMNS.get(sort, CompetitorEvent.detected_at)
    stmt = stmt.order_by(column.asc() if order == "asc" else column.desc(), CompetitorEvent.id.desc())
    offset = max(0, offset)
    stmt = stmt.offset(offset).limit(max(1, min(limit, 500)))
    rows = db.scalars(stmt).all()
    out = [e.as_dict() for e in rows]
    _enrich_events(db, out)
    return out


def _enrich_events(db: Session, rows: list[dict]) -> None:
    """补充商品标题 / 竞品名称，避免前端只看到裸 ID。"""
    product_ids = sorted({r["product_id"] for r in rows if r.get("product_id")})
    competitor_ids = sorted({r["competitor_id"] for r in rows if r.get("competitor_id")})
    products = {
        p.id: p.title or ""
        for p in db.scalars(select(Product).where(Product.id.in_(product_ids))).all()
    } if product_ids else {}
    competitors = {
        c.id: (c.name or c.domain or "")
        for c in db.scalars(select(Competitor).where(Competitor.id.in_(competitor_ids))).all()
    } if competitor_ids else {}
    for r in rows:
        r["product_title"] = products.get(r.get("product_id"), "")
        r["competitor_name"] = competitors.get(r.get("competitor_id"), "")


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
