"""Ads Agent：广告热度与主推产品推断。"""

from __future__ import annotations

import json

from datetime import datetime, timezone
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.base import llm_json
from app.models.ad import Ad, AdSnapshot
from app.models.competitor import Competitor


def _active_days(first_seen, last_seen) -> int:
    if not first_seen or not last_seen:
        return 0
    return max((last_seen.date() - first_seen.date()).days, 0)


def persistence_score(ad: Ad, snapshots: list[AdSnapshot]) -> dict:
    """广告持久度：活跃天数 + 素材数 + 快照数 + 价格变化。"""
    days = _active_days(ad.first_seen, ad.last_seen)
    price_seq = [s.price for s in snapshots if s.price]
    price_changes = sum(1 for i in range(1, len(price_seq)) if price_seq[i] != price_seq[i - 1])
    score = 0
    if days > 0:
        score += min(days * 2, 40)
    score += min(len(snapshots) * 8, 30)
    if ad.creative_hash:
        score += 10
    if ad.product_guess:
        score += 10
    score += min(price_changes * 5, 10)
    return {
        "ad_id": ad.id,
        "advertiser": ad.advertiser,
        "product_guess": ad.product_guess,
        "active_days": days,
        "snapshots": len(snapshots),
        "price_changes": price_changes,
        "persistence_score": min(score, 100),
    }


def run(session: Session, competitor_id: int | None = None, domain: str | None = None) -> dict:
    q = select(Ad).where(Ad.active.is_(True))
    if competitor_id:
        q = q.where(Ad.competitor_id == competitor_id)
    elif domain:
        comp = session.scalar(select(Competitor).where(Competitor.domain == domain.lower()))
        q = q.where(Ad.competitor_id == comp.id if comp else False)
    ads = session.scalars(q).all()

    metrics = []
    for ad in ads:
        snaps = session.scalars(select(AdSnapshot).where(AdSnapshot.ad_id == ad.id)).all()
        metrics.append(persistence_score(ad, snaps))

    metrics.sort(key=lambda m: m["persistence_score"], reverse=True)
    for m in metrics:
        ad = session.get(Ad, m["ad_id"])
        if ad:
            m["headline"] = ad.headline
            m["landing_page"] = ad.landing_page
            m["format"] = ad.format
            m["channel"] = ad.channel
            m["country"] = ad.country
            m["price"] = ad.price
            m["offer"] = ad.offer
            m["first_seen"] = ad.first_seen.isoformat() if ad.first_seen else None
            m["last_seen"] = ad.last_seen.isoformat() if ad.last_seen else None

    if not metrics:
        return {"error": "无活跃广告（先在总览导入 ATC 快照）", "ads": 0}

    top = metrics[0]
    payload = {
        "top_ad": top,
        "all_metrics": metrics[:8],
        "count": len(metrics),
    }
    fallback = {
        "primary_product": {"product": top.get("product_guess") or "", "product_id": None, "confidence": 0},
        "ad_duration_days": top.get("active_days", 0),
        "creative_count": top.get("snapshots", 0),
        "messaging_themes": [top.get("headline") or ""],
        "offer_strength": "unknown",
        "persistence_score": top.get("persistence_score", 0),
        "notes": "LLM 未开启：仅程序统计。",
    }
    result = llm_json("ads", payload, fallback)

    if isinstance(result, dict) and result.get("primary_product"):
        pp = result["primary_product"]
        if isinstance(pp, dict) and pp.get("product") and not pp.get("product_id"):
            # 尝试关联已采集商品
            from app.models.product import Product
            hit = session.scalar(select(Product).where(Product.title.ilike(f"%{pp['product']}%")))
            if hit:
                pp["product_id"] = hit.id
        if isinstance(pp, dict) and pp.get("product"):
            ad0 = session.get(Ad, top["ad_id"])
            if ad0:
                ad0.product_guess = pp["product"]
                session.commit()

    result["_facts"] = {"ad_count": len(metrics), "top_ad": top, "all": metrics}
    return result