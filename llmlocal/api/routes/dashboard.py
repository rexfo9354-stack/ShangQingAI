"""P01–P06 仪表盘接口。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.web import Report
from app.services import dashboard as svc
from app.services.price_insight import competitor_price_trends
from app.services.external_fetch import fetch_external_sources, integrations_status
from app.services.pop_api_test import test_pop_provider
from app.services.pop_env import apply_pop_env_updates, get_pop_env_form
from app.services.signal_platform import analyze_platform_opportunity, build_platform_snapshot

router = APIRouter()


@router.get("/p01/overview")
def p01(
    industry: str | None = None,
    market: str | None = None,
    db: Session = Depends(get_db),
):
    """总览（Phase 5：支持行业/市场过滤，market 传市场 code 如 US/GB/EU/GLOBAL）。"""
    return svc.p01_overview(db, industry=industry, market=market)


@router.get("/p02/competitors")
def p02(
    industry: str | None = None,
    market: str | None = None,
    db: Session = Depends(get_db),
):
    """竞品列表（Phase 5：支持行业/市场过滤）。"""
    return svc.p02_competitors(db, industry=industry, market=market)


@router.get("/p02/competitors/{competitor_id}/detail")
def p02_detail(competitor_id: int, db: Session = Depends(get_db)):
    """竞品详情（右侧主面板）：站点概览 / 分类结构 / 价格带 / 广告 / 采集通道。"""
    data = svc.p02_competitor_detail(db, competitor_id)
    if data is None:
        raise HTTPException(404, "竞品不存在")
    return data


@router.get("/p02/competitors/{competitor_id}/price-trends")
def p02_price_trends(competitor_id: int, db: Session = Depends(get_db)):
    """竞品下商品价格走势（插件同步 ProductSnapshot / 变动检测）。"""
    return competitor_price_trends(db, competitor_id)


@router.get("/trends/reviews")
def trends_reviews(
    competitor_id: int | None = None,
    product_id: int | None = None,
    days: int = 90,
    start: str | None = None,
    end: str | None = None,
    db: Session = Depends(get_db),
):
    """评论数 / 评分趋势（review_snapshots 按日归并；支持自定义区间）。"""
    from app.services.trends import review_trends

    return review_trends(db, competitor_id=competitor_id, product_id=product_id, days=days, start=start, end=end)


@router.get("/trends/ads")
def trends_ads(
    competitor_id: int | None = None,
    days: int = 90,
    start: str | None = None,
    end: str | None = None,
    db: Session = Depends(get_db),
):
    """广告在投 / 新增趋势（ad_snapshots 按日归并；支持自定义区间）。"""
    from app.services.trends import ad_trends

    return ad_trends(db, competitor_id=competitor_id, days=days, start=start, end=end)


@router.get("/p03/products")
def p03(competitor_id: int | None = None, store_id: int | None = None, db: Session = Depends(get_db)):
    return svc.p03_products(db, competitor_id=competitor_id, store_id=store_id)


@router.get("/p03/sites")
def p03_sites(db: Session = Depends(get_db)):
    """全部网站采集状态统计（已采集 / 未采集 / 非 Shopify + 商品条数）。"""
    return svc.p03_sites(db)


@router.get("/p03/sites/{competitor_id}/catalog")
def p03_site_catalog(competitor_id: int, db: Session = Depends(get_db)):
    """单站分类目录（右侧抽屉）：分类、商品数、均价与价格带。"""
    from fastapi import HTTPException

    data = svc.p03_site_catalog(db, competitor_id)
    if data is None:
        raise HTTPException(404, "竞品不存在")
    return data


@router.get("/p03/voc-sentiment")
def p03_voc_sentiment(db: Session = Depends(get_db)):
    """各 product_id 的好评/中评/差评计数，供列表首次批量绘迷你图。"""
    by = svc.p03_voc_sentiment_map(db)
    return {"by_product": {str(k): v for k, v in by.items()}}


@router.get("/p04/ads")
def p04(
    competitor_id: int | None = None,
    channel: str = "",
    fmt: str = "",
    country: str = "",
    active_only: bool = False,
    db: Session = Depends(get_db),
):
    return svc.p04_ads(
        db,
        competitor_id=competitor_id,
        channel=channel,
        fmt=fmt,
        country=country,
        active_only=active_only,
    )


@router.get("/p04/ads/summary")
def p04_summary(
    competitor_id: int | None = None,
    channel: str = "",
    db: Session = Depends(get_db),
):
    return svc.p04_ads_summary(db, competitor_id=competitor_id, channel=channel)


@router.get("/p05/voc")
def p05(
    competitor_id: int | None = None,
    product_id: int | None = None,
    category: str = "",
    sentiment: str | None = None,
    min_rating: float | None = None,
    max_rating: float | None = None,
    start: str | None = None,
    end: str | None = None,
    q: str | None = None,
    sort: str = "review_date",
    order: str = "desc",
    limit: int = 200,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    """VOC：三级范围 + 情感/星级/日期/关键词筛选，汇总与明细同口径。"""
    return svc.p05_voc(
        db,
        competitor_id=competitor_id,
        product_id=product_id,
        category=category,
        sentiment=sentiment,
        min_rating=min_rating,
        max_rating=max_rating,
        start=start,
        end=end,
        q_text=q,
        sort=sort,
        order=order,
        limit=limit,
        offset=offset,
    )


@router.get("/p06/reports")
def p06(
    limit: int = 20,
    offset: int = 0,
    report_type: str = "",
    q: str = "",
    start: str | None = None,
    end: str | None = None,
    db: Session = Depends(get_db),
):
    return svc.p06_reports(
        db, limit=limit, offset=offset, report_type=report_type, q=q, start=start, end=end
    )


# ---- 报告导出（§19.3 #16）：md 直出；html 自包含（内联本地 marked，离线可打开）----

_MARKED_JS_CACHE: str | None = None


def _marked_js() -> str:
    global _MARKED_JS_CACHE
    if _MARKED_JS_CACHE is None:
        path = Path(__file__).resolve().parents[2] / "static" / "vendor" / "marked.min.js"
        _MARKED_JS_CACHE = path.read_text(encoding="utf-8")
    return _MARKED_JS_CACHE


def _report_html(report: Report) -> str:
    md_js = json.dumps(report.content_md or "", ensure_ascii=False).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{report.title or "竞品情报报告"}</title>
<style>
body{{font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;max-width:860px;margin:40px auto;padding:0 24px;color:#1f2329;line-height:1.75}}
h1{{border-bottom:2px solid #4e6ef2;padding-bottom:10px}} h2{{margin-top:32px;color:#4a5568}}
table{{border-collapse:collapse;width:100%}} td,th{{border:1px solid #e2e8f0;padding:6px 10px}}
blockquote{{border-left:3px solid #4a5568;margin:0;padding-left:12px;color:#718096}}
code{{background:#f1f5f9;padding:2px 5px;border-radius:4px}}
</style></head><body>
<div id="report"></div>
<script>{_marked_js()}</script>
<script>document.getElementById("report").innerHTML = marked.parse({md_js});</script>
</body></html>"""


def _content_disposition(stem: str, ext: str) -> str:
    """RFC 5987：中文标题走 filename*=UTF-8''，附 ASCII 兜底名。"""
    from urllib.parse import quote

    encoded = quote(f"{stem}.{ext}")
    ascii_fallback = re.sub(r"-{2,}", "-", re.sub(r"[^A-Za-z0-9-]+", "-", stem)).strip("-") or "report"
    return f"attachment; filename=\"{ascii_fallback}.{ext}\"; filename*=UTF-8''{encoded}"


@router.get("/reports/{report_id}/export")
def export_report(report_id: int, format: str = "md", db: Session = Depends(get_db)):
    report = db.get(Report, report_id)
    if report is None:
        raise HTTPException(404, "报告不存在")
    slug = re.sub(r"[^\w一-鿿-]+", "-", report.title or f"report-{report_id}")[:60].strip("-")
    if format == "md":
        return Response(report.content_md or "", media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": _content_disposition(slug, "md")})
    if format == "html":
        return Response(_report_html(report), media_type="text/html; charset=utf-8",
                        headers={"Content-Disposition": _content_disposition(slug, "html")})
    if format == "pdf":
        from app.services.report_pdf import markdown_to_pdf

        pdf_bytes = markdown_to_pdf(report.title or f"report-{report_id}", report.content_md or "")
        return Response(pdf_bytes, media_type="application/pdf",
                        headers={"Content-Disposition": _content_disposition(slug, "pdf")})
    raise HTTPException(400, "format 仅支持 md / html / pdf")


@router.get("/p07/platform")
def p07_platform(db: Session = Depends(get_db)):
    """混合架构 · 8 类数据源状态 + 统一信号快照（程序聚合，非 LLM 采集）。"""
    return build_platform_snapshot(db)


class PlatformAnalyzeIn(BaseModel):
    question: str = ""


@router.post("/p07/platform/analyze")
def p07_platform_analyze(body: PlatformAnalyzeIn, db: Session = Depends(get_db)):
    """基于真实入库信号生成产品机会报告（Ollama 理解，不负责采集）。"""
    return analyze_platform_opportunity(db, question=body.question)


class PlatformFetchIn(BaseModel):
    query: str
    geo: str = "US"
    sources: list[str] | None = None
    competitor_id: int | None = None


@router.get("/p07/platform/integrations")
def p07_integrations():
    """外部 API 密钥是否已配置（不返回密钥本身）。"""
    return integrations_status()


@router.get("/p07/platform/env")
def p07_env_form():
    """P07 API 配置表单状态（不含完整密钥）。"""
    return get_pop_env_form()


class PopEnvUpdateIn(BaseModel):
    updates: dict[str, str] = {}


@router.post("/p07/platform/env")
def p07_env_save(body: PopEnvUpdateIn):
    """写入 llmlocal/.env 并热加载（本地 Agent）。"""
    return apply_pop_env_updates(body.updates)


class PopTestIn(BaseModel):
    provider: str


@router.post("/p07/platform/test")
def p07_platform_test(body: PopTestIn):
    """探测已保存密钥能否连通外部 API（轻量请求，不入库）。"""
    return test_pop_provider(body.provider)


@router.post("/p07/platform/fetch")
def p07_platform_fetch(body: PlatformFetchIn, db: Session = Depends(get_db)):
    """拉取 Serper/SerpAPI、Trends、Keyword Planner、Reddit、YouTube、Meta Ad Library 并入库。"""
    return fetch_external_sources(
        db,
        query=body.query,
        sources=body.sources,
        geo=body.geo,
        competitor_id=body.competitor_id,
    )