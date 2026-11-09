"""价格指标计算：折扣 / 套餐阶梯 / 价格带 / 促销率。纯函数，不让 LLM 算数。"""

from __future__ import annotations

from statistics import mean, median
from typing import Sequence

from app.models.product import Product, Variant


def discount_pct(price: float, compare_at: float | None) -> float | None:
    """折扣率：(compare_at - price) / compare_at。无原价返回 None。"""
    if compare_at is None or compare_at <= 0 or price is None or price <= 0:
        return None
    if price >= compare_at:
        return 0.0
    return round((compare_at - price) / compare_at * 100, 1)


def is_promo(product: Product) -> bool:
    d = discount_pct(product.price, product.compare_at_price)
    return d is not None and d >= 1.0


def if_is_promo(price: float, compare_at: float | None) -> bool:
    d = discount_pct(price, compare_at)
    return d is not None and d >= 1.0


def bundle_ladder(variants: Sequence[Variant]) -> list[dict]:
    """套餐阶梯：按价格升序输出变体阶梯，含折扣。"""
    rows = []
    for v in sorted(variants, key=lambda x: (x.price or 0, x.position or 0)):
        rows.append({
            "title": v.title,
            "price": v.price,
            "compare_at_price": v.compare_at_price,
            "discount_pct": discount_pct(v.price, v.compare_at_price),
            "option1": v.option1,
            "option2": v.option2,
            "option3": v.option3,
            "available": v.available,
        })
    return rows


def price_band(price: float) -> str:
    """价格带分桶。"""
    if price <= 0:
        return "unknown"
    if price < 50:
        return "<50"
    if price < 200:
        return "50-199"
    if price < 500:
        return "200-499"
    if price < 1000:
        return "500-999"
    if price < 2000:
        return "1000-1999"
    if price < 4000:
        return "2000-3999"
    if price < 6000:
        return "4000-5999"
    return "6000+"


_BAND_ORDER = {"unknown": -1, "<50": 0, "50-199": 1, "200-499": 2, "500-999": 3, "1000-1999": 4, "2000-3999": 5, "4000-5999": 6, "6000+": 7}


def band_distribution(prices: Sequence[float]) -> dict[str, int]:
    dist: dict[str, int] = {}
    for p in prices:
        b = price_band(p)
        dist[b] = dist.get(b, 0) + 1
    return dict(sorted(dist.items(), key=lambda kv: _BAND_ORDER.get(kv[0], 99)))


def promo_ratio(products: Sequence[Product]) -> float:
    if not products:
        return 0.0
    return round(sum(1 for p in products if is_promo(p)) / len(products) * 100, 1)


def avg_discount(products: Sequence[Product]) -> float:
    ds = [d for d in (discount_pct(p.price, p.compare_at_price) for p in products) if d]
    return round(mean(ds), 1) if ds else 0.0


def price_stats(prices: Sequence[float]) -> dict:
    if not prices:
        return {"min": 0, "max": 0, "mean": 0, "median": 0, "count": 0}
    return {
        "min": round(min(prices), 2),
        "max": round(max(prices), 2),
        "mean": round(mean(prices), 2),
        "median": round(median(prices), 2),
        "count": len(prices),
    }


def classify_bundle_products(products: Sequence[Product]) -> dict[str, int]:
    """商品结构：营销款/主力款/高端款的分层。基于价格带。"""
    tiers = {"entry": 0, "main": 0, "premium": 0, "unknown": 0}
    for p in products:
        b = price_band(p.price)
        if b in ("<50", "50-199", "200-499"):
            tiers["entry"] += 1
        elif b in ("500-999",):
            tiers["main"] += 1
        elif b in ("1000-1999", "2000-3999", "4000-5999", "6000+"):
            tiers["premium"] += 1
        else:
            tiers["unknown"] += 1
    return tiers