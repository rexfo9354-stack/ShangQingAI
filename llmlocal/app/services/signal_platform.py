"""Product Opportunity Platform · 混合架构统一信号层。

程序采集/入库 → 标准化为 Demand/Competitor/Ad/PainPoint/Keyword/Product → LLM 只做理解。
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.base import llm_json
from app.models.ad import Ad
from app.models.competitor import Competitor, Store
from app.models.external_signal import ExternalSignal
from app.models.product import Product
from app.models.review import Review
from app.models.web import SeoRecord
from app.processors.pricing import band_distribution, price_stats
from app.services.external_fetch import integrations_status, load_external_signals

# 优先数据源 · 合规与接入方式（非爬虫承诺）
SOURCE_CATALOG = [
    {
        "id": "google_trends",
        "name": "Google Trends",
        "role": "需求趋势",
        "channel": "api",
        "status": "planned",
        "compliance": "使用 Google 官方 API / 合规第三方；遵守速率与归因要求",
    },
    {
        "id": "google_keyword_planner",
        "name": "Google Keyword Planner",
        "portal": "https://ads.google.com/home/tools/keyword-planner/",
        "role": "搜索量 / CPC",
        "channel": "api",
        "status": "partial",
        "compliance": "Google Ads API + Keyword Planner 权限；禁止未授权再分发",
    },
    {
        "id": "serper",
        "name": "Serper",
        "portal": "https://serper.dev",
        "role": "Google 搜索结果 / 相关搜索",
        "channel": "api",
        "status": "planned",
        "compliance": "Serper 服务条款；SERPER_API_KEY · 勿违反 robots 大规模抓取",
    },
    {
        "id": "serpapi",
        "name": "SerpAPI",
        "portal": "https://serpapi.com",
        "role": "Google / SERP 数据",
        "channel": "api",
        "status": "planned",
        "compliance": "SerpAPI 服务条款；SERPAPI_API_KEY · 与 Serper 二选一即可",
    },
    {
        "id": "reddit",
        "name": "Reddit",
        "role": "用户痛点",
        "channel": "api",
        "status": "planned",
        "compliance": "Reddit Data API 条款；速率限制与存储期限",
    },
    {
        "id": "youtube",
        "name": "YouTube",
        "role": "内容需求",
        "channel": "api",
        "status": "planned",
        "compliance": "YouTube Data API；配额与缓存策略",
    },
    {
        "id": "shopify_competitor",
        "name": "Shopify 竞品",
        "role": "产品 / 价格 / SKU",
        "channel": "extension",
        "status": "live",
        "compliance": "用户主动浏览 + Extension 抽取 / 店铺 products.json 全店 crawl",
    },
    {
        "id": "google_ads_transparency",
        "name": "Google Ads Transparency",
        "role": "竞品广告",
        "channel": "extension",
        "status": "live",
        "compliance": "公开 ATC 页面 + 用户触发采集；无官方 API，禁止冒充 Google",
    },
    {
        "id": "meta_ad_library",
        "name": "Meta Ad Library",
        "role": "竞品广告",
        "channel": "extension",
        "status": "planned",
        "compliance": "Meta Ad Library API / 用户浏览 Extension；遵守 Meta 平台政策",
    },
]


def _serp_provider_counts(session: Session) -> dict[str, int]:
    """external_signals.source=google_serp 按 payload provider 拆分。"""
    rows = session.scalars(
        select(ExternalSignal).where(ExternalSignal.source == "google_serp")
    ).all()
    counts = {"serper": 0, "serpapi": 0, "other": 0}
    for row in rows:
        blob = row.payload_json or ""
        if '"provider": "serper"' in blob or '"provider":"serper"' in blob:
            counts["serper"] += 1
        elif '"provider": "serpapi"' in blob or '"provider":"serpapi"' in blob:
            counts["serpapi"] += 1
        else:
            counts["other"] += 1
    return counts


def _source_stats(session: Session) -> dict[str, int | str]:
    products = int(session.scalar(select(func.count()).select_from(Product).where(Product.status == "active")) or 0)
    competitors = int(session.scalar(select(func.count()).select_from(Competitor)) or 0)
    ads = int(session.scalar(select(func.count()).select_from(Ad)) or 0)
    reviews = int(session.scalar(select(func.count()).select_from(Review)) or 0)
    seo_pages = int(session.scalar(select(func.count()).select_from(SeoRecord)) or 0)
    return {
        "products": products,
        "competitors": competitors,
        "ads": ads,
        "reviews": reviews,
        "seo_pages": seo_pages,
    }


def build_platform_snapshot(session: Session) -> dict:
    """从现有 SQLite 事实聚合为统一信号视图（可扩展外部 API 写入同一结构）。"""
    stats = _source_stats(session)

    prods = session.scalars(select(Product).where(Product.status == "active").limit(200)).all()
    prices = [p.price for p in prods if p.price]
    price_summary = price_stats(prices) if prices else {}
    bands = band_distribution(prices) if prices else {}

    products_signal = [
        {
            "id": p.id,
            "title": p.title,
            "price": p.price,
            "handle": p.handle,
            "competitor": p.store.competitor.name if p.store and p.store.competitor else "",
            "source": "shopify_competitor",
        }
        for p in prods[:30]
    ]

    comps = session.scalars(select(Competitor)).all()
    competitor_signal = []
    for c in comps:
        cnt = int(
            session.scalar(
                select(func.count())
                .select_from(Product)
                .join(Store, Product.store_id == Store.id)
                .where(Store.competitor_id == c.id, Product.status == "active")
            )
            or 0
        )
        competitor_signal.append({
            "competitor_id": c.id,
            "name": c.name,
            "domain": c.domain,
            "product_count": cnt,
            "source": "shopify_competitor",
        })

    ads = session.scalars(select(Ad).order_by(Ad.id.desc()).limit(40)).all()
    ad_signal = []
    for a in ads[:25]:
        ch = (a.channel or a.format or "").lower()
        src = "meta_ad_library" if ch == "meta" else "google_ads_transparency"
        ad_signal.append({
            "id": a.id,
            "advertiser": a.advertiser,
            "headline": (a.headline or "")[:120],
            "channel": a.channel or a.format,
            "landing_page": (a.landing_page or "")[:200],
            "source": src,
        })

    pain_rows = session.execute(
        select(Review.pain_point, func.count())
        .where(Review.pain_point.isnot(None), Review.pain_point != "")
        .group_by(Review.pain_point)
        .order_by(func.count().desc())
        .limit(15)
    ).all()
    pain_point = [{"text": row[0], "count": int(row[1]), "source": "reviews_voc"} for row in pain_rows]

    keywords: list[dict] = []
    for rec in session.scalars(select(SeoRecord).limit(20)).all():
        if rec.title:
            keywords.append({"keyword": rec.title[:80], "source": "google_serp", "url": rec.url})
        if rec.meta_description:
            keywords.append({"keyword": rec.meta_description[:80], "source": "google_serp", "url": rec.url})
    for p in prods[:15]:
        if p.product_type:
            keywords.append({"keyword": p.product_type, "source": "shopify_competitor", "url": p.url})

    demand_signal: list[dict] = []
    if bands:
        for band, cnt in sorted(bands.items(), key=lambda x: -x[1])[:8]:
            demand_signal.append({
                "signal": f"price_band_{band}",
                "value": cnt,
                "interpretation": f"活跃 SKU 价格带 {band} 共 {cnt} 个",
                "source": "shopify_competitor",
            })
    if stats["ads"]:
        demand_signal.append({
            "signal": "competitor_ad_activity",
            "value": stats["ads"],
            "interpretation": f"已入库公开广告创意 {stats['ads']} 条（投放热度代理指标）",
            "source": "google_ads_transparency",
        })

    ext = load_external_signals(session, limit_per_type=25)
    ext_source_counts = {
        r[0]: int(r[1])
        for r in session.execute(
            select(ExternalSignal.source, func.count()).group_by(ExternalSignal.source)
        ).all()
    }
    for item in ext.get("DemandSignal", []):
        demand_signal.append({
            "signal": item.get("title") or "demand",
            "value": item.get("value"),
            "interpretation": (item.get("body") or "")[:200],
            "source": item.get("source"),
            "url": item.get("url"),
        })
    for item in ext.get("Keyword", []):
        keywords.append({
            "keyword": item.get("title") or "",
            "source": item.get("source"),
            "url": item.get("url"),
        })
    for item in ext.get("PainPoint", []):
        pain_point.append({
            "text": item.get("title") or item.get("body", "")[:80],
            "count": int(item.get("value") or 1),
            "source": item.get("source"),
            "url": item.get("url"),
        })
    content_demand = [
        {
            "title": item.get("title"),
            "source": item.get("source"),
            "url": item.get("url"),
            "body": (item.get("body") or "")[:160],
        }
        for item in ext.get("ContentDemand", [])
    ]

    integ = integrations_status()
    serp_by_provider = _serp_provider_counts(session)
    sources = []
    for s in SOURCE_CATALOG:
        row = dict(s)
        sid = s["id"]
        if sid == "shopify_competitor":
            row["records"] = stats["products"]
            row["status"] = "live" if stats["products"] else "partial"
        elif sid == "google_ads_transparency":
            atc_ads = sum(1 for a in ads if (a.channel or "").lower() != "meta")
            row["records"] = atc_ads
            row["status"] = "live" if atc_ads else "partial"
        elif sid == "serper":
            cnt = serp_by_provider["serper"] + stats["seo_pages"]
            row["records"] = cnt
            cfg_ok = integ.get("serper", {}).get("configured")
            row["status"] = "live" if serp_by_provider["serper"] else ("partial" if cfg_ok else "planned")
        elif sid == "serpapi":
            cnt = serp_by_provider["serpapi"]
            row["records"] = cnt
            cfg_ok = integ.get("serpapi", {}).get("configured")
            row["status"] = "live" if cnt else ("partial" if cfg_ok else "planned")
        elif sid == "google_trends":
            cnt = ext_source_counts.get("google_trends", 0)
            row["records"] = cnt
            row["status"] = "live" if cnt else "partial"
        elif sid == "google_keyword_planner":
            cnt = ext_source_counts.get("google_keyword_planner", 0)
            row["records"] = cnt
            cfg_ok = integ.get("google_keyword_planner", {}).get("configured")
            row["status"] = "live" if cnt else ("partial" if cfg_ok else "planned")
        elif sid == "reddit":
            cnt = ext_source_counts.get("reddit", 0)
            row["records"] = cnt
            cfg_ok = integ.get("reddit", {}).get("configured")
            row["status"] = "live" if cnt else ("partial" if cfg_ok else "planned")
        elif sid == "youtube":
            cnt = ext_source_counts.get("youtube", 0)
            row["records"] = cnt
            cfg_ok = integ.get("youtube", {}).get("configured")
            row["status"] = "live" if cnt else ("partial" if cfg_ok else "planned")
        elif sid == "meta_ad_library":
            cnt = ext_source_counts.get("meta_ad_library", 0) + sum(
                1 for a in ads if (a.channel or "").lower() == "meta"
            )
            row["records"] = cnt
            cfg_ok = integ.get("meta_ad_library", {}).get("configured")
            row["status"] = "live" if cnt else ("partial" if cfg_ok else "planned")
        else:
            row["records"] = ext_source_counts.get(sid, 0)
        sources.append(row)

    unified = {
        "DemandSignal": demand_signal,
        "CompetitorSignal": competitor_signal,
        "AdSignal": ad_signal,
        "PainPoint": pain_point,
        "Keyword": keywords[:60],
        "Product": products_signal,
        "ContentDemand": content_demand,
    }

    return {
        "title": "Product Opportunity Platform",
        "architecture": "hybrid",
        "principle": "程序负责拿真实数据，Ollama 负责理解真实数据",
        "stats": stats,
        "price_summary": price_summary,
        "sources": sources,
        "signals": unified,
        "signal_counts": {k: len(v) for k, v in unified.items()},
        "integrations": integ,
        "external_signal_total": sum(ext_source_counts.values()),
    }


def analyze_platform_opportunity(session: Session, question: str = "") -> dict:
    """基于统一信号 JSON 做 LLM 机会分析（无信号时程序兜底）。"""
    snapshot = build_platform_snapshot(session)
    payload = {
        "question": question or "基于当前已入库的真实信号，给出产品机会与下一步应优先接入的数据源",
        "stats": snapshot["stats"],
        "price_summary": snapshot["price_summary"],
        "signal_counts": snapshot["signal_counts"],
        "signals_sample": {
            k: v[:8] for k, v in snapshot["signals"].items()
        },
        "sources_status": [
            {"id": s["id"], "name": s["name"], "status": s["status"], "records": s.get("records", 0)}
            for s in snapshot["sources"]
        ],
    }
    fallback = {
        "title": "产品机会报告（程序兜底）",
        "executive_summary": "当前主要信号来自 Extension 同步的 Shopify 商品与 Google Ads Transparency 广告；需求侧 API（Trends/SERP/Reddit/YouTube）尚未接入，结论仅基于已入库事实。",
        "demand_insights": [d.get("interpretation", "") for d in snapshot["signals"]["DemandSignal"][:5]],
        "competitor_insights": [
            f"{c['name']} · {c['product_count']} SKU" for c in snapshot["signals"]["CompetitorSignal"][:5]
        ],
        "ad_insights": [a.get("headline") or a.get("advertiser") for a in snapshot["signals"]["AdSignal"][:5]],
        "pain_points": [p["text"] for p in snapshot["signals"]["PainPoint"][:5]],
        "recommended_actions": [
            "在 P07 填写关键词并「拉取外部信号」，或在右侧 API 配置 Serper/YouTube/Reddit/Meta/Google Ads Keyword Planner",
            "保持 Extension 同步 Shopify + ATC 作为 CompetitorSignal / AdSignal 主通道",
            "Meta Ad Library 与 ATC 并列写入 AdSignal（channel=meta）",
        ],
        "data_gaps": [s["name"] for s in snapshot["sources"] if s["status"] == "planned"],
        "opportunities": [],
    }
    if not snapshot["stats"]["products"] and not snapshot["stats"]["ads"]:
        fallback["executive_summary"] = "尚无入库商品或广告。请通过 Chrome 扩展采集并同步 Agent 后再生成报告。"
        return {**fallback, "_snapshot": snapshot, "_meta": {"source": "fallback", "reason": "empty"}}

    result = llm_json("platform_opportunity", payload, fallback)
    result["_snapshot"] = snapshot
    result.setdefault("_meta", {"source": "llm"})
    return result
