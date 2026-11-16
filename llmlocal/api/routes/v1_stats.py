"""Phase 4 统计 API（方案文档 §11.6）。

所有响应带统计口径元信息：data_as_of / calculation_version /
aggregation_scope / count_semantics / is_estimated / source_coverage。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.competitor import Category
from app.models.industry_std import IndustryCategory
from app.models.market import WebsiteMarket
from app.models.stats import (
    MarketCategoryStatSnapshot,
    WebsiteCategoryStatSnapshot,
    WebsiteStatSnapshot,
)
from app.services.stats_snapshot import (
    CALCULATION_VERSION,
    latest_snapshot_at,
    refresh_all,
)

router = APIRouter()

_META = {
    "calculation_version": CALCULATION_VERSION,
    "aggregation_scope": "latest_snapshot",
    "count_semantics": "product_entities_excluding_variants",
    "is_estimated": False,
    "source_coverage": "product_category_relations + website_markets",
}


def _meta(session: Session) -> dict:
    ls = latest_snapshot_at(session)
    return {**_META, "data_as_of": ls.isoformat() if ls else None}


def _websites_in_market(session: Session, market_id: int | None) -> set[int] | None:
    """返回市场内网站集合；market_id 为空返回 None 表示不过滤。"""
    if market_id is None:
        return None
    return set(
        session.scalars(
            select(WebsiteMarket.website_id).where(
                WebsiteMarket.market_id == market_id,
                WebsiteMarket.verified_status != "rejected",
            )
        ).all()
    )


# ---------------------------------------------------------------------------
# 刷新
# ---------------------------------------------------------------------------
@router.post("/stats/refresh")
def trigger_refresh(db: Session = Depends(get_db)):
    """全量校准：同步映射 → 生成 3 类统计快照。"""
    result = refresh_all(db)
    return {"ok": True, **result}


# ---------------------------------------------------------------------------
# 总览
# ---------------------------------------------------------------------------
@router.get("/stats/overview")
def stats_overview(
    market_id: int | None = Query(None),
    industry_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    ls = latest_snapshot_at(db)
    if ls is None:
        return {**_meta(db), "stats": {}, "message": "no snapshot yet, POST /api/v1/stats/refresh"}

    ws_rows = db.scalars(
        select(WebsiteStatSnapshot).where(WebsiteStatSnapshot.snapshot_at == ls)
    ).all()
    market_sites = _websites_in_market(db, market_id)

    total = active = priced = reviewed = 0
    site_cat = mapped = 0
    website_count = 0
    for r in ws_rows:
        if market_sites is not None and r.website_id not in market_sites:
            continue
        website_count += 1
        total += r.product_count
        active += r.active_product_count
        priced += r.priced_product_count
        reviewed += r.reviewed_product_count
        site_cat += r.site_category_count
        mapped += r.mapped_category_count

    # 标准品类覆盖（可选按行业过滤）
    ind_stmt = select(func.count(distinct(IndustryCategory.id))).where(
        IndustryCategory.status == "active"
    )
    if industry_id is not None:
        ind_stmt = ind_stmt.where(IndustryCategory.industry_id == industry_id)
    std_cat_total = db.scalar(ind_stmt) or 0

    # 市场快照中出现的标准品类数（映射后即可见）
    mcs = db.scalars(
        select(MarketCategoryStatSnapshot).where(MarketCategoryStatSnapshot.snapshot_at == ls)
    ).all()
    covered: set[int] = set()
    for r in mcs:
        if market_id is not None and r.market_id != market_id:
            continue
        if industry_id is not None:
            ic = db.get(IndustryCategory, r.industry_category_id) if r.industry_category_id else None
            if ic is None or ic.industry_id != industry_id:
                continue
        if r.industry_category_id:
            covered.add(r.industry_category_id)

    return {
        **_meta(db),
        "filters": {"market_id": market_id, "industry_id": industry_id},
        "stats": {
            "website_count": website_count,
            "site_category_count": site_cat,
            "mapped_category_count": mapped,
            "unmapped_category_count": site_cat - mapped,
            "product_count": total,
            "active_product_count": active,
            "priced_product_count": priced,
            "reviewed_product_count": reviewed,
            "standard_category_total": std_cat_total,
            "standard_category_covered": len(covered),
        },
    }


# ---------------------------------------------------------------------------
# 分网站统计
# ---------------------------------------------------------------------------
@router.get("/stats/websites")
def stats_websites(
    market_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    ls = latest_snapshot_at(db)
    if ls is None:
        return {**_meta(db), "items": []}

    market_sites = _websites_in_market(db, market_id)
    rows = db.scalars(
        select(WebsiteStatSnapshot).where(WebsiteStatSnapshot.snapshot_at == ls)
    ).all()

    items = []
    for r in rows:
        if market_sites is not None and r.website_id not in market_sites:
            continue
        items.append({
            "website_id": r.website_id,
            "site_category_count": r.site_category_count,
            "mapped_category_count": r.mapped_category_count,
            "unmapped_category_count": r.unmapped_category_count,
            "product_count": r.product_count,
            "active_product_count": r.active_product_count,
            "priced_product_count": r.priced_product_count,
            "reviewed_product_count": r.reviewed_product_count,
            "last_successful_ingestion_at": (
                r.last_successful_ingestion_at.isoformat()
                if r.last_successful_ingestion_at else None
            ),
        })
    items.sort(key=lambda x: -x["product_count"])
    return {**_meta(db), "items": items}


# ---------------------------------------------------------------------------
# 分标准品类统计（跨网站，含未映射桶）
# ---------------------------------------------------------------------------
@router.get("/stats/categories")
def stats_categories(
    market_id: int | None = Query(None),
    industry_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    ls = latest_snapshot_at(db)
    if ls is None:
        return {**_meta(db), "items": []}

    stmt = select(MarketCategoryStatSnapshot).where(
        MarketCategoryStatSnapshot.snapshot_at == ls
    )
    if market_id is not None:
        stmt = stmt.where(MarketCategoryStatSnapshot.market_id == market_id)
    rows = db.scalars(stmt).all()

    ind_cache: dict[int, IndustryCategory] = {}
    # key = industry_category_id or None；聚合各市场
    agg: dict[int | None, dict] = {}
    for r in rows:
        # 缓存填充不依赖 industry_id 过滤：不传过滤时下方 else 分支同样需要 ic
        if r.industry_category_id and r.industry_category_id not in ind_cache:
            ind_cache[r.industry_category_id] = db.get(
                IndustryCategory, r.industry_category_id
            )
        if industry_id is not None:
            ic = ind_cache.get(r.industry_category_id)
            if ic is None or ic.industry_id != industry_id:
                continue
        a = agg.setdefault(r.industry_category_id, {
            "website_count": 0, "site_category_count": 0,
            "product_count": 0, "active_product_count": 0,
        })
        a["website_count"] += r.website_count
        a["site_category_count"] += r.site_category_count
        a["product_count"] += r.product_count
        a["active_product_count"] += r.active_product_count

    items = []
    for ind_id, a in agg.items():
        if ind_id is None:
            items.append({
                "industry_category_id": None,
                "industry_category_code": None,
                "industry_category_name": None,
                "industry_category_path": None,
                "is_unmapped_bucket": True,
                **a,
            })
        else:
            ic = ind_cache.get(ind_id)
            if ic is None:
                # 孤儿引用（品类已删除、快照残留）：按未映射展示，避免 500
                items.append({
                    "industry_category_id": ind_id,
                    "industry_category_code": None,
                    "industry_category_name": None,
                    "industry_category_path": None,
                    "is_unmapped_bucket": True,
                    **a,
                })
                continue
            items.append({
                "industry_category_id": ic.id,
                "industry_category_code": ic.code,
                "industry_category_name": ic.name,
                "industry_category_path": ic.path,
                "is_unmapped_bucket": False,
                **a,
            })
    items.sort(key=lambda x: (-x["is_unmapped_bucket"], -x["product_count"]))
    return {**_meta(db), "items": items}


# ---------------------------------------------------------------------------
# 网站分类级统计（最新快照，可按行业过滤）
# ---------------------------------------------------------------------------
@router.get("/stats/website-categories")
def stats_website_categories(
    website_id: int | None = Query(None),
    industry_category_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    ls = latest_snapshot_at(db)
    if ls is None:
        return {**_meta(db), "items": []}

    stmt = select(WebsiteCategoryStatSnapshot).where(
        WebsiteCategoryStatSnapshot.snapshot_at == ls
    )
    if website_id is not None:
        stmt = stmt.where(WebsiteCategoryStatSnapshot.website_id == website_id)
    if industry_category_id is not None:
        stmt = stmt.where(WebsiteCategoryStatSnapshot.industry_category_id == industry_category_id)
    rows = db.scalars(stmt).all()

    items = []
    for r in rows:
        items.append({
            "website_id": r.website_id,
            "website_category_id": r.website_category_id,
            "industry_category_id": r.industry_category_id,
            "product_count": r.product_count,
            "active_product_count": r.active_product_count,
            "priced_product_count": r.priced_product_count,
            "reviewed_product_count": r.reviewed_product_count,
            "collected_review_count": r.collected_review_count,
            "price_min": r.price_min,
            "price_max": r.price_max,
            "price_avg": r.price_avg,
        })
    items.sort(key=lambda x: -x["product_count"])
    return {**_meta(db), "items": items}
