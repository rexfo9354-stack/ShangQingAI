"""竞品管理 / 发现 / 采集接口。"""

from __future__ import annotations

import logging

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crawler.competitor_store import ensure_competitor_ready_for_crawl, upsert_competitor_by_domain
from app.crawler.discovery import assess_domain, discover
from app.crawler.discovery_suggest import suggest_sites
from app.crawler.nonshopify import crawl_non_shopify_store
from app.crawler.shopify import analyze_shopify_store_catalog, crawl_shopify_store, sync_shopify_store_prices
from app.crawler.site_url import normalize_competitor_site
from app.crawler.web import crawl_competitor_seo
from app.services.crawl_guard import clear_crawling, try_mark_crawling
from app.db import get_db
from app.models.competitor import Competitor, Store

router = APIRouter()
log = logging.getLogger(__name__)


class CompetitorIn(BaseModel):
    name: str
    domain: str
    industry: str = ""
    homepage_url: str = ""


class DiscoverIn(BaseModel):
    market: str = ""
    seeds: list[str] = []


class SuggestIn(BaseModel):
    keyword: str = ""
    market: str = ""
    site_type: str = ""


class StoreUrlIn(BaseModel):
    url: str = ""


@router.get("/competitors")
def list_competitors(db: Session = Depends(get_db)):
    return [c.as_dict() for c in db.scalars(select(Competitor)).all()]


@router.post("/competitors")
def create_competitor(body: CompetitorIn, db: Session = Depends(get_db)):
    domain, homepage = normalize_competitor_site(body.homepage_url, body.domain)
    if not domain:
        raise HTTPException(400, "无效的采集网址")
    try:
        comp = upsert_competitor_by_domain(
            db,
            domain=domain,
            homepage=homepage,
            name=body.name or domain,
            industry=body.industry,
        )
        db.commit()
        db.refresh(comp)
        return comp.as_dict()
    except Exception as exc:
        db.rollback()
        log.exception("create_competitor failed domain=%s", domain)
        raise HTTPException(500, f"创建竞品失败: {exc}") from exc


@router.post("/competitors/discover")
def discover_competitors(body: DiscoverIn, db: Session = Depends(get_db)):
    return discover(db, market_query=body.market, seeds=body.seeds)


@router.post("/discovery/suggest")
def discovery_suggest(body: SuggestIn):
    """关键词 → 翻译 → 全网检索 → 候选站点（只返回候选，不写库）。"""
    return suggest_sites(body.keyword, market=body.market, site_type=body.site_type)


@router.post("/shopify/catalog-preview")
def shopify_catalog_preview(body: StoreUrlIn):
    """分析网址：Shopify 一级分类（collections）与各分类 SKU 数 + product_type 分布。"""
    result = analyze_shopify_store_catalog(body.url)
    if not result.get("ok"):
        raise HTTPException(400, result.get("error") or "分析失败")
    return result


@router.post("/competitors/{competitor_id}/assess")
def assess(competitor_id: int, db: Session = Depends(get_db)):
    comp = db.get(Competitor, competitor_id)
    if not comp:
        raise HTTPException(404, "竞品不存在")
    updated = assess_domain(db, comp.domain, comp.industry)
    return updated.as_dict()


@router.post("/competitors/{competitor_id}/crawl")
def crawl(
    competitor_id: int,
    fetch_reviews: bool = False,
    review_max_pages: int = 15,
    catalog_category: str = "",
    max_products: int = 0,
    collection_handles: str = "",
    collection_titles: str = "",
    db: Session = Depends(get_db),
):
    comp = db.get(Competitor, competitor_id)
    if not comp:
        raise HTTPException(404, "竞品不存在")
    try:
        comp = ensure_competitor_ready_for_crawl(db, comp)
        if not comp.is_shopify or not comp.stores:
            # 非 Shopify：走分类页 / sitemap + JSON-LD 通用采集
            store = db.scalar(select(Store).where(Store.competitor_id == comp.id))
            guard_id = store.id if store is not None else -comp.id
            key = (store.url if store is not None else "") or comp.homepage_url or comp.domain
            if not try_mark_crawling(guard_id):
                raise HTTPException(409, f"{key} 正在采集中，请等待本次采集完成")
            try:
                result = crawl_non_shopify_store(db, comp, max_products=max(0, int(max_products or 0)))
            finally:
                clear_crawling(guard_id)
            return {"competitor": comp.name, "domain": comp.domain, "results": {key: result}}
        handles = [h.strip() for h in (collection_handles or "").split(",") if h.strip()]
        title_map: dict[str, str] = {}
        if collection_titles:
            try:
                import json as _json

                parsed = _json.loads(collection_titles)
                if isinstance(parsed, dict):
                    title_map = {str(k): str(v) for k, v in parsed.items()}
            except Exception:
                pass
        results = {}
        for s in list(comp.stores):
            key = s.url or comp.homepage_url or str(s.id)
            # 同步采集可能持续数分钟：重复点击会并发写同一批商品（UNIQUE 冲突），直接拒绝
            if not try_mark_crawling(s.id):
                raise HTTPException(
                    409,
                    f"{key} 正在采集中，请等待本次采集完成（全店采集可能需要数分钟）",
                )
            try:
                results[key] = crawl_shopify_store(
                    db,
                    s,
                    max_products=max(0, int(max_products or 0)),
                    fetch_reviews=fetch_reviews,
                    review_max_pages=review_max_pages,
                    catalog_category=catalog_category,
                    collection_handles=handles or None,
                    collection_titles=title_map or None,
                )
            finally:
                clear_crawling(s.id)
        return {"competitor": comp.name, "domain": comp.domain, "results": results}
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        log.exception("crawl failed competitor_id=%s", competitor_id)
        raise HTTPException(500, f"采集异常: {exc}") from exc


@router.post("/competitors/{competitor_id}/seo")
def crawl_seo(competitor_id: int, limit: int = 10, crawl_products: bool = True, db: Session = Depends(get_db)):
    return crawl_competitor_seo(db, competitor_id, limit=limit, crawl_products=crawl_products)


@router.post("/competitors/{competitor_id}/price-sync")
def price_sync(competitor_id: int, db: Session = Depends(get_db)):
    """立即同步该竞品 Shopify 店铺商品价格（写入 ProductSnapshot）。"""
    comp = db.get(Competitor, competitor_id)
    if not comp:
        raise HTTPException(404, "竞品不存在")
    if not comp.stores:
        raise HTTPException(400, "无店铺")
    results = {}
    for s in comp.stores:
        results[s.url] = sync_shopify_store_prices(db, s)
    db.commit()
    return {"competitor": comp.name, "results": results}