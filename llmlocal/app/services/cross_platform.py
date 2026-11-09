"""跨平台商品关联（Phase 5 · V2.0 §7.3）。

统一商品模型已由 Connector 落库（商品字段同构），本模块只做「同一商品在不同平台」
的确定性关联与价格差异汇总，不引入语义模型、不改任何商品数据：

- `canonical_key(vendor, title)`：标题归一化 key（小写、去标点/停用词、取前 6 个词）；
- `cross_platform_groups()`：按 key 分组，只返回跨 >= 2 个平台的组，附带平台价格区间与价差。
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.competitor import Competitor, Store
from app.models.product import Product

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is",
    "it", "of", "on", "or", "the", "to", "with", "new", "best", "sale", "hot",
}


def canonical_key(vendor: str, title: str) -> str:
    """标题 → 跨平台关联键（确定性、可回溯；不参与评分）。"""
    text = f"{title or ''}".lower()
    tokens = [t for t in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", text) if t not in _STOPWORDS]
    # 同一词连续重复（如 "laser laser"）只保留一次
    deduped: list[str] = []
    for token in tokens:
        if deduped and deduped[-1] == token:
            continue
        deduped.append(token)
    if not deduped:
        return ""
    return "-".join(deduped[:6])[:160]


def _price_summary(prices: list[float]) -> dict[str, Any] | None:
    if not prices:
        return None
    return {
        "min": round(min(prices), 2),
        "median": round(statistics.median(prices), 2),
        "max": round(max(prices), 2),
        "count": len(prices),
    }


def _price_spread(by_platform: dict[str, dict[str, Any]]) -> float | None:
    medians = [v["median"] for v in by_platform.values() if v.get("median")]
    if len(medians) < 2:
        return None
    low, high = min(medians), max(medians)
    if low <= 0:
        return None
    return round((high - low) / low * 100, 2)


def backfill_product_keys(session: Session) -> dict[str, int]:
    """为存量商品回填 platform 与 cross_platform_key（幂等，只补空值）。"""
    stores = {s.id: s for s in session.scalars(select(Store)).all()}
    competitors = {c.id: c for c in session.scalars(select(Competitor)).all()}
    updated_platform = updated_key = 0
    for p in session.scalars(select(Product)).all():
        if not (p.platform or "").strip():
            store = stores.get(p.store_id)
            comp = competitors.get(store.competitor_id) if store and store.competitor_id else None
            platform = ((comp.platform if comp else "") or "").strip().lower() or "shopify"
            p.platform = platform
            updated_platform += 1
        if not (p.cross_platform_key or "").strip():
            p.cross_platform_key = canonical_key(p.vendor, p.title)
            updated_key += 1
    session.commit()
    return {"platform": updated_platform, "cross_platform_key": updated_key}


def cross_platform_groups(
    session: Session,
    *,
    min_platforms: int = 2,
    limit: int = 200,
    category: str | None = None,
) -> dict[str, Any]:
    """按跨平台关联键分组（只读），返回平台价格差异与商品明细。"""
    stores = {s.id: s for s in session.scalars(select(Store)).all()}
    competitors = {c.id: c for c in session.scalars(select(Competitor)).all()}
    store_platform = {
        sid: ((competitors.get(s.competitor_id).platform if s.competitor_id and competitors.get(s.competitor_id) else "") or "")
        for sid, s in stores.items()
    }

    q = select(Product).where(Product.status == "active")
    if category:
        q = q.where(Product.product_type == category)
    products = list(session.scalars(q).all())

    grouped: dict[str, list[Product]] = defaultdict(list)
    for p in products:
        key = (p.cross_platform_key or "").strip() or canonical_key(p.vendor, p.title)
        if not key:
            continue
        grouped[key].append(p)

    groups: list[dict[str, Any]] = []
    for key, rows in grouped.items():
        platforms: dict[str, dict[str, Any]] = defaultdict(lambda: {"prices": [], "products": 0})
        competitors_in_group: set[str] = set()
        for p in rows:
            platform = (p.platform or store_platform.get(p.store_id) or "unknown").lower()
            entry = platforms[platform]
            entry["products"] += 1
            if p.price and p.price > 0:
                entry["prices"].append(float(p.price))
            comp = competitors.get(stores[p.store_id].competitor_id) if p.store_id in stores else None
            if comp is not None and comp.name:
                competitors_in_group.add(comp.name)

        by_platform = {
            platform: {**(_price_summary(entry["prices"]) or {"min": None, "median": None, "max": None, "count": 0}),
                       "products": entry["products"]}
            for platform, entry in platforms.items()
        }
        if len(by_platform) < max(1, int(min_platforms)):
            continue

        groups.append({
            "key": key,
            "title": rows[0].title,
            "category": rows[0].product_type or "",
            "platforms": sorted(by_platform),
            "platform_count": len(by_platform),
            "product_count": len(rows),
            "competitors": sorted(competitors_in_group),
            "price_by_platform": by_platform,
            "price_spread_pct": _price_spread(by_platform),
            "products": [
                {
                    "id": p.id,
                    "platform": (p.platform or store_platform.get(p.store_id) or "unknown"),
                    "title": p.title,
                    "price": p.price,
                    "currency": p.currency,
                    "url": p.url,
                    "competitor": (
                        competitors.get(stores[p.store_id].competitor_id).name
                        if p.store_id in stores and stores[p.store_id].competitor_id in competitors else ""
                    ),
                }
                for p in sorted(rows, key=lambda x: (x.platform or "", x.price or 0))
            ],
        })

    groups.sort(key=lambda g: (-g["platform_count"], -g["product_count"], g["key"]))
    groups = groups[:max(1, min(limit, 1000))]
    pairs = Counter()
    for g in groups:
        plats = g["platforms"]
        for i in range(len(plats)):
            for j in range(i + 1, len(plats)):
                pairs[f"{plats[i]}+{plats[j]}"] += 1

    return {
        "count": len(groups),
        "products_linked": sum(g["product_count"] for g in groups),
        "platform_pairs": dict(pairs.most_common()),
        "groups": groups,
        "note": "按标题归一化键确定性关联；同一商品跨平台价差可用于平台价格策略对比。",
    }
