"""6 个页面（P01–P06）的数据查询服务。"""

from __future__ import annotations

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.voc_agent import (
    _normalize_sentiment,
    _review_filters,
    aggregate as voc_aggregate,
    category_condition,
)
from app.models.ad import Ad, AdSnapshot
from app.models.competitor import Category, Competitor, Store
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


def _resolve_market_ids(session: Session, market: str | None) -> list[int] | None:
    """market code（US/GB/EU/GLOBAL...）→ 该市场及区域成员市场 id 列表。

    未知 code 返回 None 表示不过滤。
    """
    from app.models.market import Market, MarketMember

    if not market:
        return None
    m = session.scalar(select(Market).where(Market.code == market.strip().upper()))
    if m is None:
        return None
    ids = [m.id]
    ids += list(
        session.scalars(
            select(MarketMember.country_market_id).where(MarketMember.market_id == m.id)
        ).all()
    )
    return ids


def _filter_competitor_ids(
    session: Session,
    industry: str | None = None,
    market: str | None = None,
) -> set[int] | None:
    """P01/P02 行业 / 市场过滤（Phase 5）。

    - market: website_markets 覆盖关系（排除 rejected）
    - industry: 标准 Industry 行匹配 competitors.industry 自由文本
    无可用过滤条件时返回 None（不过滤）。
    """
    from app.models.industry_std import Industry
    from app.models.market import WebsiteMarket

    allowed: set[int] | None = None

    market_ids = _resolve_market_ids(session, market)
    if market_ids:
        web_ids = set(
            session.scalars(
                select(WebsiteMarket.website_id).where(
                    WebsiteMarket.market_id.in_(market_ids),
                    WebsiteMarket.verified_status != "rejected",
                )
            ).all()
        )
        allowed = web_ids if allowed is None else (allowed & web_ids)

    if industry:
        ind = session.scalar(
            select(Industry).where(
                (Industry.code == industry.strip())
                | (Industry.name == industry.strip())
            )
        )
        if ind is None:
            ind = session.scalar(
                select(Industry).where(Industry.name.contains(industry.strip()))
            )
        if ind is not None:
            # CJK 名称取前 3 字作关键词（"摩托车及配件" → "摩托车"）
            keyword = (ind.name or "")[:3] if ind.name else ind.code
            comps = session.scalars(
                select(Competitor).where(
                    Competitor.industry.ilike(f"%{keyword}%")
                )
            ).all()
            ind_ids = {c.id for c in comps}
            allowed = ind_ids if allowed is None else (allowed & ind_ids)

    return allowed


def p01_overview(
    session: Session,
    industry: str | None = None,
    market: str | None = None,
) -> dict:
    allowed = _filter_competitor_ids(session, industry=industry, market=market)
    competitors = session.scalars(select(Competitor)).all()
    if allowed is not None:
        competitors = [c for c in competitors if c.id in allowed]
    comp_ids = [c.id for c in competitors]
    allowed_store_ids = {s.id for c in competitors for s in c.stores}

    products = session.scalars(
        select(Product).where(Product.status == "active")
    ).all()
    if allowed is not None:
        products = [p for p in products if p.store_id in allowed_store_ids]
    ads = session.scalars(select(Ad).where(Ad.active.is_(True))).all()
    if allowed is not None:
        ads = [a for a in ads if a.competitor_id in allowed]

    prices = [p.price for p in products if p.price]

    # 一次性预聚合快照数和评论数，避免 6002×2 次 N+1 查询
    snap_counts = dict(
        session.execute(
            select(ProductSnapshot.product_id, func.count()).group_by(ProductSnapshot.product_id)
        ).all()
    )
    rev_counts: dict[int, int] = dict(
        session.execute(select(Review.product_id, func.count()).group_by(Review.product_id)).all()
    )
    store_to_comp: dict[int, str] = {
        s.id: (s.competitor.name if s.competitor else "")
        for c in competitors
        for s in c.stores
    }

    hot_products = []
    for p in products:
        snaps = int(snap_counts.get(p.id, 0))
        rev_cnt = int(rev_counts.get(p.id, 0))
        if snaps >= 2 and rev_cnt > 0:
            hot_products.append({
                "product": p.title,
                "competitor": store_to_comp.get(p.store_id, ""),
                "price": p.price,
                "review_count": rev_cnt,
                "snapshot_delta": rev_cnt,
                "why": f"{rev_cnt} 条评论",
            })
    hot_products.sort(key=lambda x: x["review_count"], reverse=True)
    hot_products = hot_products[:8]

    voc = (
        voc_aggregate(session, competitor_ids=comp_ids)
        if comp_ids
        else {
            "topic_distribution": {},
            "top_pain_points": [],
            "total_reviews": 0,
            "analyzed_unique": 0,
            "sentiment": {},
        }
    )

    store_to_comp_id: dict[int, int] = {s.id: c.id for c in competitors for s in c.stores}
    prod_by_comp: dict[int, int] = {}
    for p in products:
        cid = store_to_comp_id.get(p.store_id)
        if cid is not None:
            prod_by_comp[cid] = prod_by_comp.get(cid, 0) + 1
    ads_by_comp: dict[int, int] = {}
    for a in ads:
        if a.competitor_id is not None:
            ads_by_comp[a.competitor_id] = ads_by_comp.get(a.competitor_id, 0) + 1

    competitor_top: list[dict] = []
    total_prods = len(products) or 1
    for c in competitors:
        pc = prod_by_comp.get(c.id, 0)
        competitor_top.append({
            "id": c.id,
            "name": c.name,
            "domain": c.domain,
            "market_label": _market_label(c.country),
            "product_count": pc,
            "ads_count": ads_by_comp.get(c.id, 0),
            "is_shopify": bool(c.is_shopify),
            "share_pct": round(pc / total_prods * 100, 1),
        })
    competitor_top.sort(key=lambda x: x["product_count"], reverse=True)
    competitor_top = competitor_top[:8]

    review_count = sum(int(rev_counts.get(p.id, 0)) for p in products)
    shopify_sites = sum(1 for c in competitors if c.is_shopify)
    store_count = sum(len(c.stores) for c in competitors)
    collected_sites = sum(
        1
        for c in competitors
        if prod_by_comp.get(c.id, 0) > 0
        or any(s.last_crawl_at for s in c.stores)
    )

    from app.models.industry_std import Industry
    from app.models.market import Market
    from app.models.stats import WebsiteStatSnapshot
    from app.services.stats_snapshot import latest_snapshot_at

    industry_label = ""
    if industry:
        ind = session.scalar(select(Industry).where(Industry.code == industry.strip()))
        industry_label = ind.name if ind else industry
    market_label = ""
    if market:
        mkt = session.scalar(select(Market).where(Market.code == market.strip().upper()))
        market_label = mkt.name if mkt else market

    snapshot_stats: dict | None = None
    ls = latest_snapshot_at(session)
    if ls and comp_ids:
        snap_rows = session.scalars(
            select(WebsiteStatSnapshot).where(
                WebsiteStatSnapshot.snapshot_at == ls,
                WebsiteStatSnapshot.website_id.in_(comp_ids),
            )
        ).all()
        if snap_rows:
            mapped = sum(r.mapped_category_count for r in snap_rows)
            site_cat = sum(r.site_category_count for r in snap_rows)
            snapshot_stats = {
                "data_as_of": ls.isoformat(),
                "site_category_count": site_cat,
                "mapped_category_count": mapped,
                "unmapped_category_count": max(0, site_cat - mapped),
                "mapped_category_pct": round(mapped / site_cat * 100, 1) if site_cat else 0,
                "priced_product_count": sum(r.priced_product_count for r in snap_rows),
                "reviewed_product_count": sum(r.reviewed_product_count for r in snap_rows),
            }

    # 最近报告（机会来源）
    latest_report = session.scalars(select(Report).order_by(Report.created_at.desc()).limit(1)).first()

    return {
        "competitors": len(competitors),
        "products": len(products),
        "stores": store_count,
        "shopify_sites": shopify_sites,
        "collected_sites": collected_sites,
        "reviews": review_count,
        "ads": len(ads),
        "filters": {
            "industry": industry or "",
            "market": market or "",
            "industry_label": industry_label,
            "market_label": market_label,
        },
        "avg_price": round(sum(prices) / len(prices), 2) if prices else 0,
        "promo_ratio_pct": promo_ratio(products),
        "avg_discount_pct": avg_discount(products),
        "hot_products": hot_products,
        "competitor_top": competitor_top,
        "top_pain_points": voc.get("top_pain_points", [])[:6],
        "topic_distribution": voc.get("topic_distribution", {}),
        "voc_summary": {
            "total_reviews": voc.get("total_reviews", 0),
            "analyzed_unique": voc.get("analyzed_unique", 0),
            "sentiment": voc.get("sentiment", {}),
        },
        "snapshot_stats": snapshot_stats,
        "opportunities": {"latest_report_id": latest_report.id if latest_report else None,
                          "whitespace": (latest_report.content_md[:400] if latest_report else "请先生成市场报告（AI 分析页）。")},
    }


def p02_competitors(
    session: Session,
    include_products: bool = True,
    industry: str | None = None,
    market: str | None = None,
) -> list[dict]:
    comps = session.scalars(select(Competitor)).all()
    allowed = _filter_competitor_ids(session, industry=industry, market=market)
    if allowed is not None:
        comps = [c for c in comps if c.id in allowed]
    rows = []
    for c in comps:
        stores = c.stores
        store_ids = [s.id for s in stores]
        prods = []
        for s in stores:
            prods += session.scalars(select(Product).where(Product.store_id == s.id, Product.status == "active")).all()
        prices = [p.price for p in prods if p.price]
        ads_count = int(session.scalar(select(func.count()).select_from(Ad).where(Ad.competitor_id == c.id)) or 0)
        category_count = 0
        review_count = 0
        if store_ids:
            category_count = int(
                session.scalar(
                    select(func.count(func.distinct(Category.name))).where(Category.store_id.in_(store_ids))
                )
                or 0
            )
            review_count = int(
                session.scalar(
                    select(func.count())
                    .select_from(Review)
                    .join(Product, Product.id == Review.product_id)
                    .where(Product.store_id.in_(store_ids))
                )
                or 0
            )
        categories = {}
        for p in prods:
            if p.product_type:
                categories[p.product_type] = categories.get(p.product_type, 0) + 1
        last_crawl = max((s.last_crawl_at for s in stores if s.last_crawl_at), default=None)
        rows.append({
            "id": c.id,
            "name": c.name,
            "domain": c.domain,
            "homepage_url": c.homepage_url,
            "country": c.country,
            "market_label": _market_label(c.country),
            "industry": c.industry or "",
            "platform": c.platform,
            "platform_label": "Shopify" if c.is_shopify else ((c.platform or "unknown").strip() or "unknown"),
            "is_shopify": bool(c.is_shopify),
            "product_count": len(prods) or c.product_count,
            "price_range": [round(min(prices), 2), round(max(prices), 2)] if prices else None,
            "main_categories": [k for k, v in sorted(categories.items(), key=lambda x: x[1], reverse=True)[:4]],
            "ads_count": ads_count,
            "category_count": category_count,
            "review_count": review_count,
            "store_count": len(stores),
            "last_crawl_at": last_crawl.isoformat() if last_crawl else None,
            "has_google_ads": bool(c.has_google_ads or ads_count),
            "status": c.status,
            "b2b": bool(c.b2b),
        })
    return rows


_PRICE_BAND_LABELS = {
    "unknown": "未标价",
    "<50": "$0–$50",
    "50-199": "$50–$200",
    "200-499": "$200–$500",
    "500-999": "$500–$1,000",
    "1000-1999": "$1,000–$2,000",
    "2000-3999": "$2,000–$4,000",
    "4000-5999": "$4,000–$6,000",
    "6000+": "$6,000 以上",
}


def p02_competitor_detail(session: Session, competitor_id: int) -> dict | None:
    """P02 右侧详情：站点概览 / 分类结构（含标准品类映射状态）/ 价格带 / 广告 / 采集通道。

    数据全部来自已入库记录，缺失字段返回 None 而不是 0（前端显示“暂无数据”）。
    """
    from app.models.industry_std import IndustryCategory
    from app.models.mapping import CategoryMapping

    comp = session.get(Competitor, competitor_id)
    if comp is None:
        return None
    stores = session.scalars(select(Store).where(Store.competitor_id == comp.id)).all()
    store_ids = [s.id for s in stores]
    prods = (
        session.scalars(
            select(Product).where(Product.store_id.in_(store_ids), Product.status == "active")
        ).all()
        if store_ids
        else []
    )
    total = len(prods)
    prices = [float(p.price) for p in prods if p.price and p.price > 0]

    # ---- 概览 ----
    ads_total = int(
        session.scalar(select(func.count()).select_from(Ad).where(Ad.competitor_id == comp.id)) or 0
    )
    ads_active = int(
        session.scalar(
            select(func.count())
            .select_from(Ad)
            .where(Ad.competitor_id == comp.id, Ad.active.is_(True))
        )
        or 0
    )
    review_total = 0
    rating_avg = None
    if store_ids:
        review_total = int(
            session.scalar(
                select(func.count())
                .select_from(Review)
                .join(Product, Product.id == Review.product_id)
                .where(Product.store_id.in_(store_ids))
            )
            or 0
        )
        rating_avg = session.scalar(
            select(func.avg(Review.rating))
            .join(Product, Product.id == Review.product_id)
            .where(Product.store_id.in_(store_ids), Review.rating.is_not(None))
        )

    # ---- 广告概览 ----
    ad_rows = session.execute(
        select(Ad.country, Ad.first_seen, Ad.last_seen).where(Ad.competitor_id == comp.id)
    ).all()
    countries = sorted({(r[0] or "").strip() for r in ad_rows if (r[0] or "").strip()})
    persist_days = [
        max(0, (r[2] - r[1]).days) for r in ad_rows if r[1] is not None and r[2] is not None
    ]

    # ---- 分类结构（网站原始分类 + 标准品类映射） ----
    cats = (
        session.scalars(select(Category).where(Category.store_id.in_(store_ids))).all()
        if store_ids
        else []
    )
    cat_ids = [c.id for c in cats]
    mapping_rows = (
        session.execute(
            select(CategoryMapping, IndustryCategory)
            .join(IndustryCategory, IndustryCategory.id == CategoryMapping.industry_category_id)
            .where(
                CategoryMapping.website_category_id.in_(cat_ids),
                CategoryMapping.review_status.in_(("approved", "auto_approved")),
            )
        ).all()
        if cat_ids
        else []
    )
    mapped: dict[int, tuple[IndustryCategory, CategoryMapping]] = {
        m.website_category_id: (ic, m) for m, ic in mapping_rows
    }
    grouped: dict[str, list[Product]] = {}
    for p in prods:
        for name in _product_collections(p):
            grouped.setdefault(name, []).append(p)

    category_rows: list[dict] = []
    seen: set[str] = set()
    for cat in cats:
        name = (cat.name or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        items = grouped.get(name, [])
        row = _category_stats(
            name,
            items,
            total,
            "collections",
            slug=cat.slug or "",
            url=cat.url or "",
            category_id=cat.id,
            fallback_count=int(cat.product_count or 0),
        )
        ic, m = mapped.get(cat.id, (None, None))
        row["mapped_name"] = ic.name if ic else None
        row["mapped_code"] = ic.code if ic else None
        row["mapping_status"] = (m.review_status if m else "unmapped")
        row["mapping_confidence"] = round(float(m.confidence or 0), 2) if m else None
        category_rows.append(row)
    for name, items in grouped.items():
        if name in seen:
            continue
        seen.add(name)
        row = _category_stats(name, items, total, "collections")
        row.update({"mapped_name": None, "mapped_code": None, "mapping_status": "unmapped", "mapping_confidence": None})
        category_rows.append(row)
    category_rows.sort(key=lambda c: (-c["matched_products"], -c["products"], c["name"]))

    mapped_products = sum(r["matched_products"] for r in category_rows if r.get("mapped_name"))
    unmapped_products = max(0, total - mapped_products)
    coverage_pct = round(mapped_products / total * 100, 1) if total else 0.0

    main_categories = [
        {
            "name": r["name"],
            "mapped_name": r.get("mapped_name"),
            "products": r["products"],
            "share": r["share"],
            "price_avg": r["price_avg"],
        }
        for r in category_rows[:6]
    ]

    # ---- 价格带 ----
    dist = band_distribution(prices)
    price_bands = [
        {
            "key": key,
            "label": _PRICE_BAND_LABELS.get(key, key),
            "count": int(cnt),
            "share": round(int(cnt) / len(prices) * 100, 1) if prices else 0.0,
        }
        for key, cnt in dist.items()
    ]

    # ---- 采集通道（平台级连接器状态） ----
    from app.config import get_config
    from app.crawler.connectors import connector_statuses

    cfg = get_config()
    connector_rows = connector_statuses(comp.homepage_url or (stores[0].url if stores else None))
    platform_key = (comp.platform or "").strip().lower()
    connector = next((r for r in connector_rows if r["platform"] == platform_key), None)
    if connector is None:
        connector = next((r for r in connector_rows if r["platform"] == "shopify"), None)
    if connector is not None:
        connector = {
            **connector,
            "crawl_interval_minutes": int(
                getattr(cfg, f"crawl_schedule_{connector['platform']}_minutes", 0) or 0
            ),
        }

    last_crawl = max((s.last_crawl_at for s in stores if s.last_crawl_at), default=None)
    return {
        "site": {
            "id": comp.id,
            "name": comp.name,
            "domain": comp.domain,
            "homepage_url": comp.homepage_url,
            "market": comp.country or "",
            "market_label": _market_label(comp.country),
            "industry": comp.industry or "",
            "platform": comp.platform or "unknown",
            "platform_label": "Shopify" if comp.is_shopify else ((comp.platform or "unknown").strip() or "unknown"),
            "is_shopify": bool(comp.is_shopify),
            "status": comp.status,
            "stores": len(stores),
            "last_crawl_at": last_crawl.isoformat() if last_crawl else None,
        },
        "overview": {
            "products": total,
            "price_min": round(min(prices), 2) if prices else None,
            "price_max": round(max(prices), 2) if prices else None,
            "ads": ads_total,
            "reviews": review_total,
            "rating_avg": round(float(rating_avg), 2) if rating_avg is not None else None,
        },
        "main_categories": main_categories,
        "categories": category_rows,
        "coverage": {
            "products": total,
            "categories": len(category_rows),
            "mapped_products": mapped_products,
            "unmapped_products": unmapped_products,
            "coverage_pct": coverage_pct,
        },
        "price_bands": price_bands,
        "priced_products": len(prices),
        "ads": {
            "total": ads_total,
            "active": ads_active,
            "active_pct": round(ads_active / ads_total * 100, 1) if ads_total else None,
            "countries": countries,
            "avg_persistence_days": round(sum(persist_days) / len(persist_days), 1) if persist_days else None,
        },
        "crawl": {
            "platform": comp.platform or "unknown",
            "connector": connector,
            "stores": [
                {
                    "id": s.id,
                    "url": s.url,
                    "source": s.source,
                    "last_crawl_at": s.last_crawl_at.isoformat() if s.last_crawl_at else None,
                }
                for s in stores
            ],
        },
    }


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
            "currency": p.currency or "USD",
            "first_seen": p.first_seen.isoformat() if p.first_seen else None,
            "last_seen": p.last_seen.isoformat() if p.last_seen else None,
            "price_changed": price_meta["price_changed"],
            "price_delta": price_meta["price_delta"],
            "price_direction": price_meta["price_direction"],
            "price_points": price_meta["price_points"],
        })
    return rows


def _market_label(country: str) -> str:
    """国家代码 → 市场展示文案（用于商品工作台的站点表）。"""
    c = (country or "").strip().upper()
    if c in ("UK", "GB", "UNITED KINGDOM", "BRITAIN"):
        return "英国 / 欧洲"
    if c in ("US", "USA", "UNITED STATES"):
        return "美国"
    if c in ("DE", "FR", "IT", "ES", "NL", "EU"):
        return "欧洲"
    return country or "未标注"


def p03_sites(session: Session) -> dict:
    """全部网站采集状态：已采集 / 未采集 / 非 Shopify，并给出已入库商品与分类条数。"""
    items: list[dict] = []
    for comp in session.scalars(select(Competitor).order_by(Competitor.id)).all():
        stores = session.scalars(select(Store).where(Store.competitor_id == comp.id)).all()
        store_ids = [s.id for s in stores]
        active = typed = type_cats = 0
        collection_cats = collection_products = 0
        if store_ids:
            active = int(
                session.scalar(
                    select(func.count())
                    .select_from(Product)
                    .where(Product.store_id.in_(store_ids), Product.status == "active")
                )
                or 0
            )
            for pt, n in session.execute(
                select(Product.product_type, func.count())
                .where(Product.store_id.in_(store_ids), Product.status == "active")
                .group_by(Product.product_type)
            ).all():
                if (pt or "").strip():
                    type_cats += 1
                    typed += int(n or 0)
            collection_cats = int(
                session.scalar(
                    select(func.count(func.distinct(Category.name))).where(
                        Category.store_id.in_(store_ids)
                    )
                )
                or 0
            )
            collection_products = int(
                session.scalar(
                    select(func.count())
                    .select_from(Product)
                    .where(
                        Product.store_id.in_(store_ids),
                        Product.status == "active",
                        Product.crawl_collections != "",
                        Product.crawl_collections != "[]",
                    )
                )
                or 0
            )
        cats = collection_cats or type_cats
        covered = collection_products if collection_cats else typed
        last_crawl = max((s.last_crawl_at for s in stores if s.last_crawl_at), default=None)
        if active > 0:
            status, label = "collected", "已采集"
        elif comp.is_shopify:
            status, label = "pending", "未采集"
        else:
            status, label = "unsupported", "非 Shopify"
        items.append(
            {
                "id": comp.id,
                "name": comp.name,
                "domain": comp.domain,
                "market": comp.country or "",
                "market_label": _market_label(comp.country),
                "industry": comp.industry or "",
                "platform": comp.platform or "unknown",
                "platform_label": "Shopify 线索" if comp.is_shopify else "平台待确认",
                "is_shopify": bool(comp.is_shopify),
                "site_type": "Shopify 独立站" if comp.is_shopify else "非 Shopify",
                "stores": len(stores),
                "store_url": stores[0].url if stores else "",
                "status": status,
                "status_label": label,
                "products": active,
                "categories": cats,
                "category_coverage": round(covered / active * 100, 1) if active else 0.0,
                "category_source": "collections" if collection_cats else ("product_type" if type_cats else "none"),
                "last_crawl_at": last_crawl.isoformat() if last_crawl else None,
            }
        )
    return {
        "summary": {
            "total": len(items),
            "collected": sum(1 for i in items if i["status"] == "collected"),
            "pending": sum(1 for i in items if i["status"] == "pending"),
            "unsupported": sum(1 for i in items if i["status"] == "unsupported"),
            "products": sum(i["products"] for i in items),
            "categories": sum(i["categories"] for i in items),
        },
        "items": items,
    }


def _parse_collections(raw: str | None) -> list[str]:
    try:
        names = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(names, list):
        return []
    return [str(n).strip() for n in names if str(n).strip()]


def _product_collections(product: Product) -> list[str]:
    """解析商品所属站点分类（crawl_collections JSON 数组）。"""
    return _parse_collections(product.crawl_collections)


def _category_stats(name: str, products: list[Product], total: int, source: str, **extra) -> dict:
    prices = [float(p.price) for p in products if p.price and p.price > 0]
    fallback = int(extra.pop("fallback_count", 0) or 0)
    count = len(products) or fallback
    # 占比只按已入库商品计算，避免分类目录商品数（可能含未采集 SKU）超过已采集总数
    share = round(len(products) / total * 100, 1) if total else 0.0
    return {
        "name": name,
        "products": count,
        "matched_products": len(products),
        "count_source": "crawled" if products else ("catalog" if fallback else "crawled"),
        "share": min(100.0, share),
        "price_min": round(min(prices), 2) if prices else None,
        "price_max": round(max(prices), 2) if prices else None,
        "price_avg": round(sum(prices) / len(prices), 2) if prices else None,
        "source": source,
        **extra,
    }


def p03_site_catalog(session: Session, competitor_id: int) -> dict | None:
    """单站目录：分类 → 商品数 / 均价 / 价格带，供商品页右侧抽屉展示。

    Phase 5 分组优先级：标准品类（industry_categories，经已审核映射）→
    categories（Shopify collections / 导航分类）→ 回退 product_type。
    响应里标注实际使用的来源。
    """
    comp = session.get(Competitor, competitor_id)
    if comp is None:
        return None
    stores = session.scalars(select(Store).where(Store.competitor_id == comp.id)).all()
    store_ids = [s.id for s in stores]
    total = 0
    typed = 0
    categories: list[dict] = []
    category_source = "none"
    if store_ids:
        base = (Product.store_id.in_(store_ids), Product.status == "active")
        total = int(session.scalar(select(func.count()).select_from(Product).where(*base)) or 0)

        # ---- Phase 5：优先标准品类分组（经已审核映射的有效关系） ----
        from app.models.industry_std import IndustryCategory
        from app.models.stats import ProductCategoryRelation

        std_rows = session.execute(
            select(ProductCategoryRelation, Product)
            .join(Product, Product.id == ProductCategoryRelation.product_id)
            .join(Category, Category.id == ProductCategoryRelation.website_category_id)
            .where(
                ProductCategoryRelation.valid_to.is_(None),
                Category.store_id.in_(store_ids),
                Product.status == "active",
                ProductCategoryRelation.industry_category_id.is_not(None),
            )
        ).all()
        if std_rows and total:
            category_source = "industry_std"
            ind_ids = {r.industry_category_id for r, _p in std_rows}
            ind_names: dict[int, IndustryCategory] = {
                ic.id: ic
                for ic in session.scalars(
                    select(IndustryCategory).where(IndustryCategory.id.in_(ind_ids))
                ).all()
            }
            grouped_std: dict[int, list[Product]] = {}
            std_products: set[int] = set()
            for rel, prod in std_rows:
                grouped_std.setdefault(rel.industry_category_id, []).append(prod)
                std_products.add(prod.id)
            prods_all = session.scalars(select(Product).where(*base)).all()
            for ic_id, items in grouped_std.items():
                ic = ind_names.get(ic_id)
                categories.append(
                    _category_stats(
                        ic.name if ic else f"标准品类 #{ic_id}",
                        items,
                        total,
                        "industry_std",
                        code=(ic.code if ic else ""),
                        path=(ic.path if ic else ""),
                    )
                )
            # 未覆盖商品按 collections 分组补充展示
            rest = [p for p in prods_all if p.id not in std_products]
            typed = len(std_products)
            if rest:
                cat_rows_std = session.scalars(
                    select(Category).where(Category.store_id.in_(store_ids))
                ).all()
                cat_names = {c.id: (c.name or "").strip() for c in cat_rows_std}
                grouped_rest: dict[str, list[Product]] = {}
                for p in rest:
                    for name in _product_collections(p):
                        if cat_names and name not in cat_names.values():
                            continue
                        grouped_rest.setdefault(name, []).append(p)
                for name, items in grouped_rest.items():
                    categories.append(_category_stats(name, items, total, "collections"))
            categories.sort(key=lambda c: (-c["matched_products"], -c["products"], c["name"]))
        else:
            cat_rows = session.scalars(
                select(Category)
                .where(Category.store_id.in_(store_ids))
                .order_by(Category.product_count.desc(), Category.id)
            ).all()
            if cat_rows and total:
                category_source = "collections"
                prods = session.scalars(select(Product).where(*base)).all()
                grouped: dict[str, list[Product]] = {}
                for p in prods:
                    for name in _product_collections(p):
                        grouped.setdefault(name, []).append(p)
                seen: set[str] = set()
                for cat in cat_rows:
                    name = (cat.name or "").strip()
                    if not name or name in seen:
                        continue
                    seen.add(name)
                    categories.append(
                        _category_stats(
                            name,
                            grouped.get(name, []),
                            total,
                            "collections",
                            slug=cat.slug or "",
                            url=cat.url or "",
                            fallback_count=int(cat.product_count or 0),
                        )
                    )
                for name, items in grouped.items():
                    if name in seen:
                        continue
                    seen.add(name)
                    categories.append(_category_stats(name, items, total, "collections"))
                typed = sum(1 for p in prods if _product_collections(p))
                categories.sort(key=lambda c: (-c["matched_products"], -c["products"], c["name"]))
            elif total:
                category_source = "product_type"
                for name, cnt, pmin, pmax, pavg in session.execute(
                    select(
                        Product.product_type,
                        func.count(),
                        func.min(Product.price),
                        func.max(Product.price),
                        func.avg(Product.price),
                    )
                    .where(*base)
                    .group_by(Product.product_type)
                    .order_by(func.count().desc())
                ).all():
                    label = (name or "").strip()
                    if not label:
                        continue
                    typed += int(cnt or 0)
                    categories.append(
                        {
                            "name": label,
                            "products": int(cnt or 0),
                            "matched_products": int(cnt or 0),
                            "count_source": "crawled",
                            "share": round(int(cnt or 0) / total * 100, 1) if total else 0.0,
                            "price_min": round(float(pmin), 2) if pmin is not None else None,
                            "price_max": round(float(pmax), 2) if pmax is not None else None,
                            "price_avg": round(float(pavg), 2) if pavg is not None else None,
                            "source": "product_type",
                        }
                    )
    last_crawl = max((s.last_crawl_at for s in stores if s.last_crawl_at), default=None)
    quality = {
        "title_pct": 0.0,
        "price_pct": 0.0,
        "category_pct": 0.0,
        "review_pct": 0.0,
        "variant_pct": 0.0,
        "last_seen": None,
    }
    if store_ids and total:
        base = (Product.store_id.in_(store_ids), Product.status == "active")
        title_ok = int(session.scalar(select(func.count()).select_from(Product).where(*base, Product.title != "")) or 0)
        price_ok = int(session.scalar(select(func.count()).select_from(Product).where(*base, Product.price > 0)) or 0)
        review_ok = int(
            session.scalar(
                select(func.count(func.distinct(Review.product_id)))
                .select_from(Review)
                .join(Product, Product.id == Review.product_id)
                .where(*base)
            )
            or 0
        )
        variant_ok = int(
            session.scalar(
                select(func.count(func.distinct(Variant.product_id)))
                .select_from(Variant)
                .join(Product, Product.id == Variant.product_id)
                .where(*base)
            )
            or 0
        )
        last_seen = session.scalar(select(func.max(Product.last_seen)).where(*base))
        quality.update(
            {
                "title_pct": round(title_ok / total * 100, 1),
                "price_pct": round(price_ok / total * 100, 1),
                "category_pct": round(typed / total * 100, 1),
                "review_pct": round(review_ok / total * 100, 1),
                "variant_pct": round(variant_ok / total * 100, 1),
                "last_seen": last_seen.isoformat() if last_seen else None,
            }
        )
    source_label = {
        "industry_std": "标准品类（行业库映射）",
        "collections": "站点分类目录",
        "product_type": "商品类型字段（product_type）",
        "none": "暂无分类数据",
    }[category_source]
    return {
        "site": {
            "id": comp.id,
            "domain": comp.domain,
            "name": comp.name,
            "market": comp.country or "",
            "market_label": _market_label(comp.country),
            "industry": comp.industry or "",
            "site_type": "Shopify 独立站" if comp.is_shopify else "非 Shopify",
            "is_shopify": bool(comp.is_shopify),
            "products": total,
            "categories": len(categories),
            "untyped": max(0, total - typed),
            "category_coverage": round(typed / total * 100, 1) if total else 0.0,
            "category_source": category_source,
            "category_source_label": source_label,
            "last_crawl_at": last_crawl.isoformat() if last_crawl else None,
        },
        "categories": categories,
        "category_source": category_source,
        "category_source_label": source_label,
        "quality": quality,
    }


# 渠道/格式标签字典（统一维护，前端同步使用）
_CHANNEL_LABELS = {
    "SEARCH": "Google 搜索", "SHOPPING": "Google 购物", "PERFORMANCE_MAX": "PMax",
    "YOUTUBE": "YouTube", "DISPLAY": "展示",
    "FACEBOOK": "Facebook", "INSTAGRAM": "Instagram", "META": "Meta",
    "TIKTOK": "TikTok", "TWITTER": "Twitter/X",
    "BING": "Bing", "OTHER": "其他",
}
_FORMAT_LABELS = {
    "video": "🎬 视频", "image": "🖼 图片", "text": "📝 文字", "report": "📊 报告", "carousel": "🎠 轮播",
}


def _channel_label(ch: str) -> str:
    if not ch:
        return "—"
    up = ch.upper()
    return _CHANNEL_LABELS.get(up, ch)


def _format_label(fmt: str) -> str:
    return _FORMAT_LABELS.get((fmt or "video").lower(), (fmt or "VIDEO").upper())


def p04_ads(
    session: Session,
    competitor_id: int | None = None,
    channel: str = "",
    fmt: str = "",
    country: str = "",
    active_only: bool = False,
) -> list[dict]:
    from app.agents.ads_agent import persistence_score
    q = select(Ad)
    if competitor_id:
        q = q.where(Ad.competitor_id == competitor_id)
    if channel:
        q = q.where(func.upper(Ad.channel) == channel.upper())
    if fmt:
        q = q.where(func.lower(Ad.format) == fmt.lower())
    if country:
        q = q.where(func.upper(Ad.country) == country.upper())
    if active_only:
        q = q.where(Ad.active == True)  # noqa: E712
    ads = session.scalars(q).all()
    rows = []
    for ad in ads:
        snaps = session.scalars(select(AdSnapshot).where(AdSnapshot.ad_id == ad.id)).all()
        ps = persistence_score(ad, snaps)
        adv = ad.advertiser or ""
        advertiser_display = adv
        if adv.startswith("AR") and adv[2:].isdigit():
            advertiser_display = ad.domain or adv[:12] + "…"
        product_display = (ad.product_guess or "").strip()
        if not product_display:
            product_display = (ad.headline or "").strip()
        if not product_display:
            product_display = ad.domain or ""
        rows.append({
            **ad.as_dict(),
            "advertiser_display": advertiser_display,
            "product_display": product_display,
            "format_label": _format_label(ad.format),
            "channel_label": _channel_label(ad.channel),
            "active_days": ps["active_days"],
            "persistence_score": ps["persistence_score"],
            "snapshots": len(snaps),
        })
    rows.sort(key=lambda r: r["persistence_score"], reverse=True)
    return rows


def p04_ads_summary(
    session: Session,
    competitor_id: int | None = None,
    channel: str = "",
) -> dict:
    """广告统计看板：总数、活跃数、平台分布、地区分布、格式分布、渠道选项。"""
    q = select(Ad)
    if competitor_id:
        q = q.where(Ad.competitor_id == competitor_id)
    if channel:
        q = q.where(func.upper(Ad.channel) == channel.upper())
    ads = session.scalars(q).all()
    total = len(ads)
    active = sum(1 for a in ads if a.active)

    by_channel: dict[str, int] = {}
    by_country: dict[str, int] = {}
    by_format: dict[str, int] = {}
    for a in ads:
        c = (a.channel or "").upper() or "OTHER"
        by_channel[c] = by_channel.get(c, 0) + 1
        co = (a.country or "").upper() or "UNKNOWN"
        by_country[co] = by_country.get(co, 0) + 1
        f = (a.format or "video").lower()
        by_format[f] = by_format.get(f, 0) + 1

    channels_top = sorted(by_channel.items(), key=lambda kv: kv[1], reverse=True)[:10]
    countries_top = sorted(by_country.items(), key=lambda kv: kv[1], reverse=True)[:10]
    formats_top = sorted(by_format.items(), key=lambda kv: kv[1], reverse=True)

    # 渠道筛选下拉的可选项（从现有数据 + 配置合并）
    all_channels = sorted(set(list(by_channel.keys()) + list(_CHANNEL_LABELS.keys())))

    # 竞品下拉
    from app.models.competitor import Competitor
    comp_rows = session.execute(
        select(Competitor.id, Competitor.name, func.count(Ad.id).label("n"))
        .outerjoin(Ad, Ad.competitor_id == Competitor.id)
        .group_by(Competitor.id, Competitor.name)
        .having(func.count(Ad.id) > 0)
    ).all()
    comp_options = [{"id": cid, "name": cname, "count": cnt} for cid, cname, cnt in comp_rows]

    return {
        "total": total,
        "active": active,
        "active_pct": round(active / total * 100, 1) if total else 0,
        "by_channel": [{"code": k, "label": _channel_label(k), "count": v} for k, v in channels_top],
        "by_country": [{"code": k, "count": v} for k, v in countries_top],
        "by_format": [{"code": k, "label": _format_label(k), "count": v} for k, v in formats_top],
        "channel_options": [{"code": c, "label": _channel_label(c)} for c in all_channels],
        "country_options": sorted(by_country.keys()),
        "competitor_options": comp_options,
    }


def _review_counts_by_product(session: Session) -> dict[int, int]:
    return {
        int(pid): int(cnt or 0)
        for pid, cnt in session.execute(
            select(Review.product_id, func.count()).group_by(Review.product_id)
        ).all()
        if pid
    }


def _voc_facets(
    session: Session,
    competitor_id: int | None,
    category: str,
    product_id: int | None,
) -> dict:
    """VOC 三级筛选可选项：网站（竞品）→ 分类 → 产品。"""
    site_rows = session.execute(
        select(Competitor.id, Competitor.name, Competitor.domain, func.count(Review.id))
        .outerjoin(Store, Store.competitor_id == Competitor.id)
        .outerjoin(Product, Product.store_id == Store.id)
        .outerjoin(Review, Review.product_id == Product.id)
        .group_by(Competitor.id)
        .order_by(func.count(Review.id).desc(), Competitor.id)
    ).all()
    sites = [
        {"id": int(cid), "name": name or domain or "", "domain": domain or "", "reviews": int(cnt or 0)}
        for cid, name, domain, cnt in site_rows
    ]

    pq = select(Product.id, Product.title, Product.product_type, Product.crawl_collections)
    if competitor_id:
        pq = pq.where(Product.store_id.in_(select(Store.id).where(Store.competitor_id == competitor_id)))
    products = session.execute(pq).all()
    counts = _review_counts_by_product(session)
    cat_counter: dict[str, int] = {}
    for pid, title, ptype, collections in products:
        reviews = counts.get(int(pid), 0)
        names: list[str] = []
        if (ptype or "").strip():
            names.append(ptype.strip())
        for name in _parse_collections(collections):
            if name not in names:
                names.append(name)
        for name in names:
            cat_counter[name] = cat_counter.get(name, 0) + reviews

    if product_id:
        filter_products = [p for p in products if int(p[0]) == int(product_id)]
    elif category:
        filter_products = [
            p for p in products
            if category == (p[2] or "").strip() or category in _parse_collections(p[3])
        ]
    else:
        filter_products = list(products)
    prod_facet = sorted(
        (
            {"id": int(pid), "title": title or "", "reviews": counts.get(int(pid), 0)}
            for pid, title, _, _ in filter_products
            if counts.get(int(pid), 0) > 0
        ),
        key=lambda p: (-p["reviews"], p["id"]),
    )[:200]
    categories = [
        {"name": name, "reviews": n}
        for name, n in sorted(cat_counter.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    return {"sites": sites, "categories": categories, "products": prod_facet}


def p05_voc(
    session: Session,
    competitor_id: int | None = None,
    product_id: int | None = None,
    category: str = "",
    sentiment: str | None = None,
    min_rating: float | None = None,
    max_rating: float | None = None,
    start: str | None = None,
    end: str | None = None,
    q_text: str | None = None,
    sort: str = "review_date",
    order: str = "desc",
    limit: int = 200,
    offset: int = 0,
) -> dict:
    category = (category or "").strip()
    agg = voc_aggregate(
        session,
        product_id=product_id,
        competitor_id=competitor_id,
        category=category,
        sentiment=sentiment,
        min_rating=min_rating,
        max_rating=max_rating,
        start=start,
        end=end,
        q_text=q_text,
    )
    q = select(Review)
    if product_id:
        q = q.where(Review.product_id == product_id)
    elif competitor_id:
        q = q.where(
            Review.product_id.in_(
                select(Product.id).where(
                    Product.store_id.in_(select(Store.id).where(Store.competitor_id == competitor_id))
                )
            )
        )
    if category:
        q = q.where(*category_condition(category))
    q = q.where(*_review_filters(sentiment, min_rating, max_rating, start, end, q_text))
    total = int(session.scalar(select(func.count()).select_from(q.subquery())) or 0)

    sort_col = {
        "review_date": Review.review_date,
        "rating": Review.rating,
        "severity": Review.severity,
    }.get(sort, Review.review_date)
    primary = sort_col.asc() if order == "asc" else sort_col.desc()
    offset = max(0, offset)
    reviews = session.scalars(q.order_by(primary, Review.id.desc()).offset(offset).limit(max(1, min(limit, 500)))).all()

    prod_ids = sorted({r.product_id for r in reviews if r.product_id})
    products = {
        p.id: p
        for p in session.scalars(select(Product).where(Product.id.in_(prod_ids))).all()
    } if prod_ids else {}
    store_ids = sorted({p.store_id for p in products.values() if p.store_id})
    stores = {
        s.id: s
        for s in session.scalars(select(Store).where(Store.id.in_(store_ids))).all()
    } if store_ids else {}
    comp_ids = sorted({s.competitor_id for s in stores.values() if s.competitor_id})
    comps = {
        c.id: c
        for c in session.scalars(select(Competitor).where(Competitor.id.in_(comp_ids))).all()
    } if comp_ids else {}

    samples: list[dict] = []
    for r in reviews:
        row = r.as_dict()
        product = products.get(r.product_id)
        if product is not None:
            row["product_title"] = product.title or ""
            row["product_url"] = product.url or ""
            row["category"] = (product.product_type or "").strip()
            row["collections"] = _product_collections(product)
            store = stores.get(product.store_id)
            if store is not None:
                row["site_url"] = store.url or ""
                row["domain"] = _normalize_root_domain("", store.url or "")
                comp = comps.get(store.competitor_id)
                if comp is not None:
                    row["site_name"] = comp.name or comp.domain or ""
                    row["competitor_id"] = comp.id
        samples.append(row)
    agg["samples"] = samples
    agg["samples_total"] = total
    agg["samples_offset"] = offset
    agg["samples_limit"] = max(1, min(limit, 500))
    agg["filters"] = {
        "sentiment": sentiment or "",
        "min_rating": min_rating,
        "max_rating": max_rating,
        "start": start or "",
        "end": end or "",
        "q": q_text or "",
        "sort": sort,
        "order": order,
    }
    agg["buckets"] = {
        "software": 0, "hardware": 0, "guide": 0, "after_sale": 0, "logistics": 0, "price": 0, "other": 0
    }
    for r in reviews:
        agg["buckets"][r.topic if r.topic in agg["buckets"] else "other"] += 1
    agg["facets"] = _voc_facets(session, competitor_id, category, product_id)
    selected_site = next((s for s in agg["facets"]["sites"] if competitor_id and s["id"] == competitor_id), None)
    agg["scope"] = {
        "competitor_id": competitor_id,
        "category": category,
        "product_id": product_id,
        "site_label": (selected_site or {}).get("name", "") if competitor_id else "全部网站",
        "category_label": category or "全部分类",
    }
    return agg


def p06_reports(
    session: Session,
    limit: int = 20,
    offset: int = 0,
    report_type: str = "",
    q: str = "",
    start: str | None = None,
    end: str | None = None,
) -> list[dict]:
    """历史报告：支持类型 / 关键词 / 创建时间范围 / 分页（默认保持最新 20 条）。"""
    from datetime import datetime, timezone

    stmt = select(Report)
    if report_type:
        stmt = stmt.where(Report.report_type == report_type)
    if q and q.strip():
        needle = q.strip()
        stmt = stmt.where(Report.title.contains(needle) | Report.content_md.contains(needle))
    if start:
        try:
            since = datetime.fromisoformat(start)
            if since.tzinfo is None:
                since = since.replace(tzinfo=timezone.utc)
            stmt = stmt.where(Report.created_at >= since)
        except ValueError:
            pass
    if end:
        try:
            until = datetime.fromisoformat(end)
            if until.tzinfo is None:
                until = until.replace(tzinfo=timezone.utc)
            stmt = stmt.where(Report.created_at <= until)
        except ValueError:
            pass
    offset = max(0, offset)
    stmt = stmt.order_by(Report.created_at.desc(), Report.id.desc()).offset(offset).limit(max(1, min(limit, 200)))
    reports = session.scalars(stmt).all()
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