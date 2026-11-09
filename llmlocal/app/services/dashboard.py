"""6 个页面（P01–P06）的数据查询服务。"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.voc_agent import _normalize_sentiment, aggregate as voc_aggregate
from app.models.ad import Ad, AdSnapshot
from app.models.competitor import Competitor, Store
from app.models.product import Product, ProductSnapshot, Variant
from app.models.review import Review
from app.models.web import Report
from app.processors.pricing import avg_discount, band_distribution, bundle_ladder, price_stats, promo_ratio
from app.services.price_insight import product_price_change, product_price_timeline


def _normalize_root_domain(domain: str, store_url: str = "") -> str:
    d = (domain or "").strip().lower()
    if d.startswith("www."):
        d = d[4:]
    if d:
        return d
    if not store_url:
        return ""
    from urllib.parse import urlparse

    try:
        host = (urlparse(store_url if store_url.startswith("http") else f"https://{store_url}").hostname or "").lower()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def _p03_list_category(product: Product, store: Store | None) -> str:
    """P03 左侧「品类」：插件采集用 product_type/品类名；整站抓取用根域名。"""
    if store is None:
        pt = (product.product_type or "").strip()
        return pt or "未分类"
    comp = store.competitor
    domain = _normalize_root_domain(comp.domain if comp else "", store.url)
    cat = (store.catalog_category or "").strip()
    if cat:
        return cat
    src = (store.source or "").strip().lower()
    if src == "extension":
        pt = (product.product_type or "").strip()
        return pt or "未分类"
    if store.last_crawl_at or src in ("shopify_crawl", "crawl"):
        return domain or "未分类"
    if comp and comp.is_shopify and src in ("manual", "discover") and domain:
        home = _normalize_root_domain("", comp.homepage_url or store.url)
        store_host = _normalize_root_domain("", store.url)
        if home and store_host == home == domain:
            return domain or "未分类"
    pt = (product.product_type or "").strip()
    return pt or "未分类"


def p01_overview(session: Session) -> dict:
    competitors = session.scalars(select(Competitor)).all()
    products = session.scalars(select(Product).where(Product.status == "active")).all()
    ads = session.scalars(select(Ad).where(Ad.active.is_(True))).all()
    comp_ids = [c.id for c in competitors]

    prices = [p.price for p in products if p.price]
    hot_products = []
    for p in products:
        snaps = session.scalars(select(ProductSnapshot).where(ProductSnapshot.product_id == p.id).order_by(ProductSnapshot.id.desc()).limit(2)).all() or []
        revs = session.scalars(select(Review).where(Review.product_id == p.id)).all()
        comp = p.store.competitor.name if p.store and p.store.competitor else ""
        if len(snaps) >= 2 and revs:
            hot_products.append({
                "product": p.title,
                "competitor": comp,
                "price": p.price,
                "review_count": len(revs),
                "snapshot_delta": len(revs),
                "why": f"{len(revs)} 条评论",
            })
    hot_products.sort(key=lambda x: x["review_count"], reverse=True)
    hot_products = hot_products[:8]

    voc = voc_aggregate(session, competitor_id=comp_ids[0]) if comp_ids else {"topic_distribution": {}, "top_pain_points": [], "total_reviews": 0}

    # 最近报告（机会来源）
    latest_report = session.scalars(select(Report).order_by(Report.created_at.desc()).limit(1)).first()

    return {
        "competitors": len(competitors),
        "products": len(products),
        "stores": sum(1 for c in competitors if c.is_shopify),
        "ads": len(ads),
        "avg_price": round(sum(prices) / len(prices), 2) if prices else 0,
        "promo_ratio_pct": promo_ratio(products),
        "avg_discount_pct": avg_discount(products),
        "hot_products": hot_products,
        "top_pain_points": voc.get("top_pain_points", [])[:6],
        "topic_distribution": voc.get("topic_distribution", {}),
        "opportunities": {"latest_report_id": latest_report.id if latest_report else None,
                          "whitespace": (latest_report.content_md[:400] if latest_report else "请先生成市场报告（AI 分析页）。")},
    }


def p02_competitors(session: Session, include_products: bool = True) -> list[dict]:
    comps = session.scalars(select(Competitor)).all()
    rows = []
    for c in comps:
        stores = c.stores
        prods = []
        for s in stores:
            prods += session.scalars(select(Product).where(Product.store_id == s.id, Product.status == "active")).all()
        prices = [p.price for p in prods if p.price]
        ads_count = int(session.scalar(select(func.count()).select_from(Ad).where(Ad.competitor_id == c.id)) or 0)
        categories = {}
        for p in prods:
            if p.product_type:
                categories[p.product_type] = categories.get(p.product_type, 0) + 1
        rows.append({
            "id": c.id,
            "name": c.name,
            "domain": c.domain,
            "homepage_url": c.homepage_url,
            "country": c.country,
            "platform": c.platform,
            "is_shopify": bool(c.is_shopify),
            "product_count": len(prods) or c.product_count,
            "price_range": [round(min(prices), 2), round(max(prices), 2)] if prices else [0, 0],
            "main_categories": [k for k, v in sorted(categories.items(), key=lambda x: x[1], reverse=True)[:4]],
            "ads_count": ads_count,
            "has_google_ads": bool(c.has_google_ads or ads_count),
            "status": c.status,
            "b2b": bool(c.b2b),
        })
    return rows


def _infer_review_sentiment(sentiment: str | None, rating: int | None) -> str:
    """与前端详情饼图一致：有打标用语义，否则按星级推断。"""
    key = _normalize_sentiment(sentiment)
    if key:
        return key
    rating = int(rating or 0)
    if rating >= 4:
        return "positive"
    if 1 <= rating <= 2:
        return "negative"
    return "neutral"


def _p03_voc_sentiment_by_product(session: Session) -> dict[int, dict]:
    """评论情感计数（供三级列表迷你舆情图，逻辑与详情页一致）。"""
    out: dict[int, dict] = {}
    rows = session.execute(
        select(Review.product_id, Review.sentiment, Review.rating, func.count(Review.id))
        .group_by(Review.product_id, Review.sentiment, Review.rating)
    ).all()
    for pid, sent, rating, cnt in rows:
        if pid is None:
            continue
        pid = int(pid)
        n = int(cnt or 0)
        bucket = out.setdefault(pid, {"positive": 0, "neutral": 0, "negative": 0, "analyzed": 0})
        key = _infer_review_sentiment(sent, rating)
        if key in bucket:
            bucket[key] += n

    analyzed_rows = session.execute(
        select(Review.product_id, func.count(Review.id))
        .where(Review.analyzed.is_(True))
        .group_by(Review.product_id)
    ).all()
    for pid, cnt in analyzed_rows:
        if pid is None:
            continue
        bucket = out.setdefault(int(pid), {"positive": 0, "neutral": 0, "negative": 0, "analyzed": 0})
        bucket["analyzed"] = int(cnt or 0)
    return out


def p03_voc_sentiment_map(session: Session) -> dict[int, dict]:
    """全站 SKU 舆情计数（三级列表批量渲染）。"""
    return _p03_voc_sentiment_by_product(session)


def p03_products(session: Session, competitor_id: int | None = None, store_id: int | None = None) -> list[dict]:
    q = select(Product).where(Product.status == "active")
    if store_id:
        q = q.where(Product.store_id == store_id)
    elif competitor_id:
        q = q.where(Product.store_id.in_(select(Store.id).where(Store.competitor_id == competitor_id)))
    prods = session.scalars(q).all()
    voc_sent_map = _p03_voc_sentiment_by_product(session)
    rows = []
    for p in prods:
        variants = session.scalars(select(Variant).where(Variant.product_id == p.id)).all()
        ads = int(session.scalar(select(func.count()).select_from(Ad).where(Ad.product_id == p.id)) or 0)
        review_stats = session.execute(select(func.count(Review.id), func.avg(Review.rating)).where(Review.product_id == p.id)).one()
        timeline = product_price_timeline(session, p.id)
        price_meta = product_price_change(timeline, p.price)
        rows.append({
            "id": p.id,
            "handle": p.handle,
            "title": p.title,
            "url": p.url,
            "product_type": p.product_type,
            "crawl_collections": p.crawl_collections or "[]",
            "list_category": _p03_list_category(p, p.store),
            "price": p.price,
            "compare_at_price": p.compare_at_price,
            "discount_pct": round((p.compare_at_price - p.price) / p.compare_at_price * 100, 1) if p.compare_at_price and p.price < p.compare_at_price else 0,
            "bundle_ladder": bundle_ladder(variants),
            "variant_count": len(variants),
            "ads_count": ads,
            "rating": round(float(review_stats[1] or 0), 2),
            "reviews_count": int(review_stats[0] or 0),
            "voc_sentiment": voc_sent_map.get(p.id, {"positive": 0, "neutral": 0, "negative": 0, "analyzed": 0}),
            "store": p.store.url if p.store else "",
            "competitor": p.store.competitor.name if p.store and p.store.competitor else "",
            "domain": p.store.competitor.domain if p.store and p.store.competitor else "",
            "external_id": p.external_id,
            "first_seen": p.first_seen.isoformat() if p.first_seen else None,
            "price_changed": price_meta["price_changed"],
            "price_delta": price_meta["price_delta"],
            "price_direction": price_meta["price_direction"],
            "price_points": price_meta["price_points"],
        })
    return rows


def p04_ads(session: Session, competitor_id: int | None = None) -> list[dict]:
    from app.agents.ads_agent import persistence_score
    q = select(Ad)
    if competitor_id:
        q = q.where(Ad.competitor_id == competitor_id)
    ads = session.scalars(q).all()
    rows = []
    for ad in ads:
        snaps = session.scalars(select(AdSnapshot).where(AdSnapshot.ad_id == ad.id)).all()
        ps = persistence_score(ad, snaps)
        rows.append({
            **ad.as_dict(),
            "active_days": ps["active_days"],
            "persistence_score": ps["persistence_score"],
            "snapshots": len(snaps),
        })
    rows.sort(key=lambda r: r["persistence_score"], reverse=True)
    return rows


def p05_voc(session: Session, competitor_id: int | None = None, product_id: int | None = None) -> dict:
    agg = voc_aggregate(session, product_id=product_id, competitor_id=competitor_id)
    q = select(Review)
    if product_id:
        q = q.where(Review.product_id == product_id)
    elif competitor_id:
        q = q.where(Review.product_id.in_(select(Product.id).where(Product.store_id.in_(select(Store.id).where(Store.competitor_id == competitor_id)))))
    reviews = session.scalars(q.order_by(Review.rating, Review.id.desc()).limit(200)).all()
    agg["samples"] = [r.as_dict() for r in reviews]
    agg["buckets"] = {
        "software": 0, "hardware": 0, "guide": 0, "after_sale": 0, "logistics": 0, "price": 0, "other": 0
    }
    for r in reviews:
        agg["buckets"][r.topic if r.topic in agg["buckets"] else "other"] += 1
    return agg


def p06_reports(session: Session, limit: int = 20) -> list[dict]:
    reports = session.scalars(select(Report).order_by(Report.created_at.desc()).limit(limit)).all()
    return [{"id": r.id, "type": r.report_type, "title": r.title, "content_md": r.content_md, "chat_session_id": r.chat_session_id, "created_at": r.created_at.isoformat() if r.created_at else None} for r in reports]


def status(session: Session) -> dict:
    from app.llm import get_llm
    llm = get_llm()
    return {
        "db": True,
        "ollama": llm.available(),
        "ollama_models": llm.models(),
        "competitors": int(session.scalar(select(func.count()).select_from(Competitor)) or 0),
        "products": int(session.scalar(select(func.count()).select_from(Product)) or 0),
        "reviews": int(session.scalar(select(func.count()).select_from(Review)) or 0),
        "ads": int(session.scalar(select(func.count()).select_from(Ad)) or 0),
    }