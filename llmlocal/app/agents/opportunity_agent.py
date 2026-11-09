"""Opportunity Agent：市场空白与机会识别（整合价格/评论/广告/结构）。"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import llm_json
from app.models.ad import Ad
from app.models.competitor import Competitor, Store
from app.models.product import Product
from app.processors.pricing import band_distribution, classify_bundle_products, price_stats
from app.agents.voc_agent import aggregate


def gather_market_facts(session: Session, competitor_ids: list[int] | None = None) -> dict:
    q = select(Competitor)
    if competitor_ids:
        q = q.where(Competitor.id.in_(competitor_ids))
    comps = session.scalars(q).all()
    facts = {"competitors": len(comps), "stores": [], "products": [], "prices": [], "band_dist": {}, "tiers": {}, "voc": {}, "ads": 0}
    for c in comps:
        stores = session.scalars(select(Store).where(Store.competitor_id == c.id)).all()
        for s in stores:
            prods = session.scalars(select(Product).where(Product.store_id == s.id, Product.status == "active")).all()
            facts["products"].extend(prods)
            facts["stores"].append({"competitor": c.name, "domain": c.domain, "products": len(prods)})
    facts["prices"] = [p.price for p in facts["products"] if p.price]
    facts["price_stats"] = price_stats(facts["prices"])
    facts["band_dist"] = band_distribution(facts["prices"])
    facts["tiers"] = classify_bundle_products(facts["products"])
    facts["ads"] = int(session.scalar(select(__import__("sqlalchemy").func.count()).select_from(Ad).where(Ad.active.is_(True))) or 0)

    cid_list = [c.id for c in comps]
    if cid_list:
        facts["voc"] = aggregate(session, competitor_id=cid_list[0])
    return facts


def run(session: Session, competitor_ids: list[int] | None = None, question: str = "") -> dict:
    facts = gather_market_facts(session, competitor_ids)
    if not facts["products"]:
        return {"error": "暂无可分析的商品数据。请先 /api/crawl 采集店铺或导入 CSV。", "opportunities": []}

    payload = {
        "question": question or "一般市场空白分析",
        "price_stats": facts["price_stats"],
        "price_band_distribution": facts["band_dist"],
        "product_tier_structure": facts["tiers"],
        "active_ads": facts["ads"],
        "stores": facts["stores"],
        "voc": {k: v for k, v in facts["voc"].items() if k != "subtopic_distribution"},
    }

    fallback = {
        "opportunities": [
            {"id": 1, "title": "基于程序统计的初步机会", "type": "price_gap",
             "evidence": f"价格中位数 ${facts['price_stats'].get('median', 0)}，促销或入门档较少" if facts["band_dist"] else "数据不足",
             "action": "补充数据后由 LLM 深入分析", "confidence": 0.5, "priority": "medium"}
        ],
        "whitespace_summary": "LLM 未开启：仅程序统计。",
    }
    result = llm_json("opportunity", payload, fallback)
    result["_facts"] = {
        "products": len(facts["products"]),
        "price_stats": facts["price_stats"],
        "band_dist": facts["band_dist"],
        "tiers": facts["tiers"],
        "ads": facts["ads"],
        "voc": facts["voc"],
    }
    return result