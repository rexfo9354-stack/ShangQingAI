"""数据质量监控（Phase 5 · V2.0 §7.4）。

按平台汇总商品完整度与采集新鲜度，只读，不触发采集：
- 缺失价格 / 标题 / 平台标识 / 跨平台关联键；
- 店铺最近采集时间与陈旧标记（默认 48h）；
- 平台质量分（100 分制，扣分项可回溯）。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.competitor import Competitor, Store
from app.models.product import Product

PLATFORMS = ("shopify", "amazon", "ebay", "walmart")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _iso(value: datetime | None) -> str | None:
    value = _aware(value)
    return value.isoformat() if value else None


def _platform_row(platform: str, products: list[Product], stores: list[Store], *, now: datetime, stale_hours: int) -> dict[str, Any]:
    total = len(products)
    missing_price = sum(1 for p in products if not p.price or p.price <= 0)
    missing_title = sum(1 for p in products if not (p.title or "").strip())
    missing_platform = sum(1 for p in products if not (p.platform or "").strip())
    missing_key = sum(1 for p in products if not (p.cross_platform_key or "").strip())

    crawl_times = [_aware(s.last_crawl_at) for s in stores if s.last_crawl_at]
    last_crawl = max(crawl_times) if crawl_times else None
    stale = bool(last_crawl and now - last_crawl > timedelta(hours=stale_hours))

    def pct(n: int) -> float:
        return round(n / total * 100, 2) if total else 0.0

    # 质量分：商品完整度 60% + 关联键 20% + 新鲜度 20%
    completeness = 100.0 if not total else 100.0 - pct(missing_price) * 0.6 - pct(missing_title) * 0.6
    link_score = 0.0 if not total else 100.0 - pct(missing_key)
    freshness = 0.0 if not total else (0.0 if stale else (60.0 if last_crawl is None else 100.0))
    score = round(completeness * 0.6 + link_score * 0.2 + freshness * 0.2, 1) if total else 0.0

    return {
        "platform": platform,
        "stores": len(stores),
        "products": total,
        "missing_price": missing_price,
        "missing_title": missing_title,
        "missing_platform": missing_platform,
        "missing_cross_platform_key": missing_key,
        "missing_price_pct": pct(missing_price),
        "missing_cross_platform_key_pct": pct(missing_key),
        "last_crawl_at": _iso(last_crawl),
        "stale": stale,
        "quality_score": score,
        "alerts": [
            msg for msg in (
                f"缺失价格 {missing_price} 个" if missing_price else "",
                f"缺失标题 {missing_title} 个" if missing_title else "",
                f"缺失跨平台关联键 {missing_key} 个" if missing_key else "",
                f"超过 {stale_hours}h 未采集" if stale else "",
            ) if msg
        ],
    }


def data_quality(session: Session, *, stale_hours: int = 48) -> dict[str, Any]:
    now = _now()
    stores = list(session.scalars(select(Store)).all())
    competitors = {c.id: c for c in session.scalars(select(Competitor)).all()}
    products = list(session.scalars(select(Product).where(Product.status == "active")).all())

    store_platform: dict[int, str] = {}
    for s in stores:
        comp = competitors.get(s.competitor_id)
        store_platform[s.id] = ((comp.platform if comp else "") or "").strip().lower() or "unknown"

    buckets: dict[str, tuple[list[Product], list[Store]]] = {
        p: ([], []) for p in (*PLATFORMS, "unknown")
    }
    for s in stores:
        plat = store_platform.get(s.id, "unknown")
        if plat not in buckets:
            plat = "unknown"
        buckets[plat][1].append(s)
    for p in products:
        plat = (p.platform or "").strip().lower() or store_platform.get(p.store_id, "unknown")
        if plat not in buckets:
            plat = "unknown"
        buckets[plat][0].append(p)

    rows = [
        _platform_row(plat, prods, sts, now=now, stale_hours=stale_hours)
        for plat, (prods, sts) in buckets.items()
        if prods or sts
    ]
    rows.sort(key=lambda r: (-r["products"], r["platform"]))

    total = len(products)
    return {
        "generated_at": _iso(now),
        "stale_hours": stale_hours,
        "totals": {
            "platforms": len([r for r in rows if r["products"]]),
            "stores": len(stores),
            "products": total,
            "missing_price": sum(r["missing_price"] for r in rows),
            "missing_cross_platform_key": sum(r["missing_cross_platform_key"] for r in rows),
            "stale_platforms": [r["platform"] for r in rows if r["stale"]],
        },
        "platforms": rows,
        "note": "只读监控；缺失关联键的商品会在下次采集时自动回填。",
    }
