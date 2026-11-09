"""Pricing Agent：价格策略识别。计算全部走程序，LLM 只做策略分类注释。"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import llm_json
from app.models.product import Product, Variant
from app.processors.pricing import (avg_discount, band_distribution, bundle_ladder, classify_bundle_products, price_band, price_stats, promo_ratio)


def run(session: Session, competitor_id: int | None = None, product_id: int | None = None) -> dict:
    if product_id:
        products = [session.get(Product, product_id)]
        products = [p for p in products if p]
    else:
        from app.models.competitor import Store
        stores = session.scalars(select(Store).where(Store.competitor_id == competitor_id)).all()
        products = []
        for s in stores:
            products += session.scalars(select(Product).where(Product.store_id == s.id, Product.status == "active")).all()

    if not products:
        return {"error": "没有可分析的商品", "products": 0}

    prices = [p.price for p in products if p.price]
    stats = price_stats(prices)
    bands = band_distribution(prices)
    promos = promo_ratio(products)
    avg_disc = avg_discount(products)
    tiers = classify_bundle_products(products)

    # 代表性商品：取主价格带的第一个 + 旗舰
    ladder = []
    if products:
        representative = sorted(products, key=lambda p: p.price)[0]
        variants = session.scalars(select(Variant).where(Variant.product_id == representative.id)).all()
        ladder = bundle_ladder(variants)
    flagship = max(products, key=lambda p: p.price) if products else None

    payload = {
        "price_stats": stats,
        "price_bands": bands,
        "promo_ratio_pct": promos,
        "avg_discount_pct": avg_disc,
        "tier_structure": tiers,
        "example_ladder": ladder,
        "flagship": {"title": flagship.title, "price": flagship.price, "compare_at": flagship.compare_at_price} if flagship else None,
    }

    fallback = {
        "strategy": [],
        "strategy_labels": [],
        "bundle_ladder": ladder,
        "entry_price": stats["min"] or 0,
        "main_price": stats["median"] or 0,
        "flagship_price": stats["max"] or 0,
        "anchor": "",
        "notes": "LLM 未开启：仅程序统计。",
    }
    result = llm_json("pricing", payload, fallback)

    # 程序推断（LLM 缺失时兜底）
    if not result.get("strategy"):
        strat = []
        labels = []
        if avg_disc >= 15:
            strat.append("mid_threshold"); labels.append("中度折扣")
        if promos >= 30:
            strat.append("flash_sale"); labels.append("限时促销/促销款比例高")
        if tiers["premium"] >= 2:
            strat.append("high_anchor"); labels.append("高价旗舰锚定")
        result["strategy"] = strat
        result["strategy_labels"] = labels

    result["_facts"] = {
        "price_stats": stats,
        "price_bands": bands,
        "promo_ratio_pct": promos,
        "avg_discount_pct": avg_disc,
        "tier_structure": tiers,
    }
    return result