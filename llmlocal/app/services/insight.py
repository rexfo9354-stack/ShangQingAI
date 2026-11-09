"""商品情报关联：Shopify + Ads + Reviews 聚合成像。"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ad import Ad
from app.models.product import Product, Variant
from app.services.price_insight import product_price_change, product_price_timeline
from app.models.review import Review, ReviewSnapshot

DEFAULT_REVIEW_ITEMS_LIMIT = 80
MAX_REVIEW_ITEMS_LIMIT = 200


def product_intelligence(
    session: Session,
    product_id: int,
    *,
    review_items_limit: int = DEFAULT_REVIEW_ITEMS_LIMIT,
) -> dict:
    """单个商品的完整情报画像（价格/广告/评论/历史）。"""
    prod = session.get(Product, product_id)
    if prod is None:
        return {"error": "not found"}

    variants = session.scalars(select(Variant).where(Variant.product_id == product_id)).all()
    ads = session.scalars(select(Ad).where(Ad.product_id == product_id)).all()
    review_items_limit = max(0, min(int(review_items_limit), MAX_REVIEW_ITEMS_LIMIT))
    total_reviews = int(
        session.scalar(select(func.count()).select_from(Review).where(Review.product_id == product_id)) or 0
    )
    analyzed_reviews = int(
        session.scalar(
            select(func.count()).select_from(Review).where(
                Review.product_id == product_id,
                Review.analyzed.is_(True),
            )
        )
        or 0
    )

    price_trend = product_price_timeline(session, product_id)
    price_meta = product_price_change(price_trend, prod.price if prod else None)
    rsnaps = session.scalars(select(ReviewSnapshot).where(ReviewSnapshot.product_id == product_id).order_by(ReviewSnapshot.id)).all()
    review_trend = [{"at": s.crawl_time.isoformat() if s.crawl_time else None, "count": s.review_count, "avg": s.avg_rating} for s in rsnaps]

    from app.agents.voc_agent import _normalize_sentiment, review_aspect_keys

    sentiment = {k: 0 for k in ("positive", "negative", "neutral")}
    topics: dict[str, int] = {}
    topic_mentions: dict[str, int] = {}
    pain_points: dict[str, int] = {}
    positive_keywords: dict[str, int] = {}
    negative_keywords: dict[str, int] = {}
    agg_rows = session.execute(
        select(
            Review.sentiment,
            Review.topic,
            Review.subtopic,
            Review.pain_point,
            Review.opportunity,
        ).where(Review.product_id == product_id)
    ).all()
    for sent_raw, topic, subtopic, pain_point, opportunity in agg_rows:
        sent = _normalize_sentiment(sent_raw)
        if sent in sentiment:
            sentiment[sent] += 1
        if topic:
            topics[topic] = topics.get(topic, 0) + 1
        snap = {"topic": topic or "", "subtopic": subtopic or ""}
        for ak in review_aspect_keys(snap):
            topic_mentions[ak] = topic_mentions.get(ak, 0) + 1
        if sent == "positive":
            phrase = (opportunity or subtopic or "").strip()
            if phrase:
                positive_keywords[phrase] = positive_keywords.get(phrase, 0) + 1
        elif sent == "negative":
            phrase = (pain_point or subtopic or "").strip()
            if phrase:
                negative_keywords[phrase] = negative_keywords.get(phrase, 0) + 1
        if pain_point:
            pain_points[pain_point] = pain_points.get(pain_point, 0) + 1

    item_rows: list[Review] = []
    if review_items_limit > 0:
        item_rows = list(
            session.scalars(
                select(Review)
                .where(Review.product_id == product_id)
                .order_by(Review.id.desc())
                .limit(review_items_limit)
            ).all()
        )
    items_truncated = total_reviews > len(item_rows)

    profit_margin = None
    if prod.compare_at_price and prod.compare_at_price > prod.price:
        profit_margin = round((prod.compare_at_price - prod.price) / prod.compare_at_price * 100, 1)

    return {
        "product": prod.as_dict(),
        "store": prod.store.url if prod.store else "",
        "competitor": prod.store.competitor.name if prod.store and prod.store.competitor else "",
        "variants": [v.as_dict() for v in variants],
        "price_history": price_trend,
        "price_change": price_meta,
        "discount": profit_margin,
        "ads": [a.as_dict() for a in ads],
        "ad_count": len(ads),
        "reviews": {
            "total": total_reviews,
            "analyzed_count": analyzed_reviews,
            "sentiment": sentiment,
            "topic_distribution": topics,
            "topic_mention_counts": topic_mentions,
            "topic_mention_total": sum(topic_mentions.values()),
            "top_pain_points": sorted(pain_points.items(), key=lambda x: x[1], reverse=True)[:10],
            "top_positive_keywords": sorted(positive_keywords.items(), key=lambda x: x[1], reverse=True)[:12],
            "top_negative_keywords": sorted(negative_keywords.items(), key=lambda x: x[1], reverse=True)[:12],
            "items_limit": review_items_limit,
            "items_returned": len(item_rows),
            "items_truncated": items_truncated,
            "items": [r.as_dict() for r in item_rows],
        },
        "review_trend": review_trend,
    }


def competitor_intelligence(session: Session, competitor_id: int) -> dict:
    """竞品整体画像：结构 / 价格 / 广告 / VOC 汇总。"""
    from app.models.competitor import Competitor
    comp = session.get(Competitor, competitor_id)
    products = dashboard.p03_products(session, competitor_id=competitor_id)
    prices = [p["price"] for p in products if p["price"]]
    return {
        "competitor": comp.as_dict() if comp else None,
        "product_count": len(products),
        "price_range": [min(prices), max(prices)] if prices else [0, 0],
        "ads_total": sum(p["ads_count"] for p in products),
        "products": products,
    }