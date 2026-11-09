"""统一 Evidence 证据模型（Phase 3 · V2.0 §2.2）。

按 §2.2 的建议不立即建独立物理表：Evidence Service 从现有表（价格事件、商品快照、
评论、广告、外部信号、竞品事件、需求候选）统一汇聚成标准化证据条目，
每条都能回溯到原始记录（source_type + source_id + raw_reference）。

证据类型：PRICE_CHANGE / PRODUCT_CHANGE / REVIEW_SIGNAL / AD_CHANGE /
KEYWORD_SIGNAL / SEARCH_TREND / COMPETITOR_EVENT / MARKET_SIGNAL
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.ad import Ad
from app.models.competitor import Store
from app.models.demand import DemandCandidate
from app.models.event import CompetitorEvent
from app.models.external_signal import ExternalSignal
from app.models.product import PriceEvent, Product
from app.models.review import Review

EVIDENCE_TYPES = (
    "PRICE_CHANGE",
    "PRODUCT_CHANGE",
    "REVIEW_SIGNAL",
    "AD_CHANGE",
    "KEYWORD_SIGNAL",
    "SEARCH_TREND",
    "COMPETITOR_EVENT",
    "MARKET_SIGNAL",
)

# 外部信号类型 → 证据类型
_SIGNAL_MAP = {
    "DemandSignal": "SEARCH_TREND",
    "Keyword": "KEYWORD_SIGNAL",
    "PainPoint": "REVIEW_SIGNAL",
    "ContentDemand": "MARKET_SIGNAL",
}

_EVENT_MAP_PREFIX = {
    "PRICE": "PRICE_CHANGE",
    "PRODUCT": "PRODUCT_CHANGE",
}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _item(
    evidence_type: str,
    source_type: str,
    source_id: Any,
    *,
    raw_reference: str = "",
    observed_at: datetime | None = None,
    confidence: float | None = None,
    competitor_id: int | None = None,
    product_id: int | None = None,
    event_id: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": f"{source_type}:{source_id}",
        "evidence_type": evidence_type,
        "source_type": source_type,
        "source_id": source_id,
        "competitor_id": competitor_id,
        "product_id": product_id,
        "event_id": event_id,
        "raw_reference": raw_reference,
        "observed_at": _iso(observed_at),
        "collected_at": _iso(datetime.now(timezone.utc)),
        "confidence": confidence,
        "extra": extra or {},
    }


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def collect_evidence(
    session: Session,
    *,
    product_ids: Iterable[int] | None = None,
    competitor_ids: Iterable[int] | None = None,
    keyword: str = "",
    limit: int = 80,
    days: int = 180,
) -> list[dict[str, Any]]:
    """汇聚指定范围内的可追溯证据（按观测时间倒序，最多 limit 条）。"""
    pids = [int(p) for p in (product_ids or [])]
    cids = [int(c) for c in (competitor_ids or [])]
    if not pids and not cids:
        return []
    since = datetime.now(timezone.utc) - timedelta(days=max(1, days))
    out: list[dict[str, Any]] = []

    # --- 竞品事件（价格/商品/其他）---
    ev_q = select(CompetitorEvent).where(CompetitorEvent.detected_at >= since).limit(limit)
    if pids and cids:
        ev_q = ev_q.where(or_(CompetitorEvent.product_id.in_(pids), CompetitorEvent.competitor_id.in_(cids)))
    elif pids:
        ev_q = ev_q.where(CompetitorEvent.product_id.in_(pids))
    else:
        ev_q = ev_q.where(CompetitorEvent.competitor_id.in_(cids))
    for e in session.scalars(ev_q).all():
        prefix = (e.event_type or "").split("_")[0]
        out.append(_item(
            _EVENT_MAP_PREFIX.get(prefix, "COMPETITOR_EVENT"),
            "competitor_event", e.id,
            raw_reference=e.change_summary or f"{e.event_type} {e.old_value} → {e.new_value}",
            observed_at=_as_utc(e.detected_at),
            confidence={"critical": 0.95, "high": 0.85, "medium": 0.7, "low": 0.55}.get(e.severity, 0.6),
            competitor_id=e.competitor_id,
            product_id=e.product_id,
            event_id=e.id,
            extra={"event_type": e.event_type, "change_pct": e.change_pct, "severity": e.severity},
        ))

    # --- 价格事件 ---
    if pids:
        for p in session.scalars(
            select(PriceEvent).where(PriceEvent.product_id.in_(pids), PriceEvent.observed_at >= since)
            .order_by(PriceEvent.observed_at.desc()).limit(limit)
        ).all():
            out.append(_item(
                "PRICE_CHANGE", "price_event", p.id,
                raw_reference=f"价格 {p.price} {p.currency}",
                observed_at=_as_utc(p.observed_at),
                confidence=0.95,
                product_id=p.product_id,
                extra={"price": p.price, "compare_at_price": p.compare_at_price},
            ))

    # --- 已分析评论（用户痛点证据）---
    if pids:
        for r in session.scalars(
            select(Review).where(Review.product_id.in_(pids), Review.analyzed.is_(True))
            .order_by(Review.review_date.desc(), Review.id.desc()).limit(limit)
        ).all():
            out.append(_item(
                "REVIEW_SIGNAL", "review", r.id,
                raw_reference=(r.content or r.title or "")[:200],
                observed_at=_as_utc(r.review_date),
                confidence=r.confidence if r.confidence is not None else 0.5,
                product_id=r.product_id,
                extra={
                    "rating": r.rating, "severity": r.severity, "topic": r.topic,
                    "pain_point": r.pain_point, "analysis_source": r.analysis_source,
                },
            ))

    # --- 广告投放 ---
    if cids:
        for a in session.scalars(
            select(Ad).where(Ad.competitor_id.in_(cids), Ad.active.is_(True))
            .order_by(Ad.last_seen.desc()).limit(limit)
        ).all():
            out.append(_item(
                "AD_CHANGE", "ad", a.id,
                raw_reference=(a.headline or a.body or a.advertiser or "")[:200],
                observed_at=_as_utc(a.last_seen),
                confidence=0.7,  # 投放存在不等于盈利（§5.3）
                competitor_id=a.competitor_id,
                product_id=a.product_id,
                extra={"channel": a.channel, "format": a.format, "landing_page": a.landing_page},
            ))

    # --- 外部信号（关键词/搜索趋势/社区需求）---
    sig_q = select(ExternalSignal).where(ExternalSignal.fetched_at >= since).limit(limit)
    if keyword:
        sig_q = sig_q.where(or_(
            ExternalSignal.query.ilike(f"%{keyword}%"),
            ExternalSignal.title.ilike(f"%{keyword}%"),
        ))
    if cids:
        sig_q = sig_q.where(ExternalSignal.competitor_id.in_(cids))
    for s in session.scalars(sig_q.order_by(ExternalSignal.fetched_at.desc())).all():
        out.append(_item(
            _SIGNAL_MAP.get(s.signal_type, "MARKET_SIGNAL"),
            "external_signal", s.id,
            raw_reference=(s.title or s.query or "")[:200],
            observed_at=_as_utc(s.fetched_at),
            confidence=0.6,  # 外部信号需与内部数据交叉验证（§5.3）
            competitor_id=s.competitor_id,
            extra={"source": s.source, "signal_type": s.signal_type, "url": s.url, "value": s.value},
        ))

    # --- 需求候选（VOC 结论作为市场信号）---
    if cids or keyword:
        dc_q = select(DemandCandidate).limit(limit)
        if cids:
            dc_q = dc_q.where(DemandCandidate.competitor_id.in_(cids))
        for d in session.scalars(dc_q.order_by(DemandCandidate.demand_score.desc())).all():
            out.append(_item(
                "MARKET_SIGNAL", "demand_candidate", d.id,
                raw_reference=f"{d.title}（需求分 {d.demand_score}）"[:200],
                observed_at=_as_utc(d.updated_at),
                confidence=0.8,
                competitor_id=d.competitor_id,
                extra={"demand_score": d.demand_score, "source_count": d.source_count},
            ))

    out.sort(key=lambda x: (x["observed_at"] or ""), reverse=True)
    return out[:limit]


def summarize(evidence: list[dict[str, Any]]) -> dict[str, int]:
    """按证据类型计数（供数据覆盖率与前端展示使用）。"""
    counts: dict[str, int] = {t: 0 for t in EVIDENCE_TYPES}
    for e in evidence:
        counts[e["evidence_type"]] = counts.get(e["evidence_type"], 0) + 1
    return counts


def product_ids_for_category(session: Session, category: str) -> list[int]:
    """类目（商品 product_type）下的商品 id。"""
    if not category:
        return []
    return list(session.scalars(
        select(Product.id).where(Product.product_type == category)
    ).all())


def competitor_ids_for_products(session: Session, product_ids: Iterable[int]) -> list[int]:
    """商品 → 所属店铺 → 竞品 id（去重）。"""
    pids = [int(p) for p in product_ids]
    if not pids:
        return []
    store_ids = session.scalars(select(Product.store_id).where(Product.id.in_(pids))).all()
    if not store_ids:
        return []
    return list({
        c for c in session.scalars(
            select(Store.competitor_id).where(Store.id.in_(store_ids))
        ).all() if c is not None
    })
