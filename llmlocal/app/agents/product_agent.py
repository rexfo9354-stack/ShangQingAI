"""Product Agent：单个商品标准画像。"""

from __future__ import annotations

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.base import llm_json
from app.models.product import Product, Variant
from app.models.review import Review
from app.processors.normalize import strip_html
from app.processors.pricing import bundle_ladder, discount_pct, price_band


def gather_product_facts(session: Session, product_id: int) -> Product | None:
    return session.get(Product, product_id)


def run(session: Session, product_id: int) -> dict:
    prod = gather_product_facts(session, product_id)
    if prod is None:
        return {"error": f"product {product_id} 不存在", "product": None}

    ladder = bundle_ladder(session.scalars(select(Variant).where(Variant.product_id == prod.id)).all())
    rev_stats = {"count": 0, "avg": 0, "positive": 0, "negative": 0, "top_pains": []}
    count, avg = session.execute(
        select(func.count(Review.id), func.avg(Review.rating)).where(Review.product_id == prod.id)
    ).one()
    rev_stats["count"] = int(count or 0)
    rev_stats["avg"] = round(float(avg or 0), 2)
    rev_stats["positive"] = int(session.scalar(select(func.count()).select_from(Review).where(Review.product_id == prod.id, Review.sentiment == "positive")) or 0)
    rev_stats["negative"] = int(session.scalar(select(func.count()).select_from(Review).where(Review.product_id == prod.id, Review.sentiment == "negative")) or 0)

    payload = {
        "title": prod.title,
        "description": strip_html(prod.description) or "(无描述)",
        "product_type": prod.product_type,
        "tags": prod.tags,
        "price": prod.price,
        "compare_at_price": prod.compare_at_price,
        "discount_pct": discount_pct(prod.price, prod.compare_at_price),
        "bundle_ladder": ladder,
        "review_count": rev_stats["count"],
        "avg_rating": rev_stats["avg"],
    }

    fallback = {
        "product": prod.title,
        "positioning": prod.product_type or "未知定位",
        "target_customer": [],
        "price_level": "mid",
        "core_features": [],
        "selling_points": [],
        "weaknesses": [],
        "market_position": "mid",
        "feature_matrix": {"power_w": None, "work_area": None, "camera": None, "auto_focus": None, "software_rating": None, "price_band": price_band(prod.price)},
    }
    result = llm_json("product", payload, fallback)

    # 程序侧兜底字段（LLM 可能缺失）
    if not result.get("price_level") or result["price_level"] not in ("premium", "mid", "budget"):
        b = price_band(prod.price)
        result["price_level"] = "budget" if b in ("<50", "50-199", "200-499") else ("mid" if b in ("500-999", "1000-1999") else "premium")
    fm = result.setdefault("feature_matrix", {})
    fm.setdefault("price_band", price_band(prod.price))
    result["_facts"] = {
        "product_id": prod.id,
        "price": prod.price,
        "compare_at_price": prod.compare_at_price,
        "discount_pct": discount_pct(prod.price, prod.compare_at_price),
        "bundle_ladder": ladder,
        "review_count": rev_stats["count"],
        "avg_rating": rev_stats["avg"],
    }
    return result