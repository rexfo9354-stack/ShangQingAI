"""行业扩展只读服务（Phase 6–8 骨架）。

不接支付、不做商店审核、不新增采集 Agent：只提供统一实体的只读列表/详情/汇总，
让三条业务线（SaaS 情报 / App·插件市场 / B2B 工业品）可以先有导航与数据入口。
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ad import Ad
from app.models.competitor import Competitor, Store
from app.models.industry import IndustryEntity
from app.models.product import Product
from app.models.review import Review

INDUSTRIES: dict[str, dict[str, Any]] = {
    "saas": {
        "industry": "saas",
        "label": "SaaS 产品情报",
        "phase": "Phase 6",
        "description": "跟踪 SaaS 产品的定价档位、功能变化、评分与评论量，形成订阅制竞品情报。",
        "focus": ["定价与套餐", "功能矩阵", "评分/评论量", "更新节奏"],
        "status": "skeleton",
        "fields": ["pricing_model", "price_min", "price_max", "rating", "review_count"],
    },
    "app": {
        "industry": "app",
        "label": "App / 插件市场",
        "phase": "Phase 7",
        "description": "跟踪 App Store / Google Play / 浏览器插件市场的榜单、评分、下载量与差评主题。",
        "focus": ["榜单与分类", "评分与下载", "差评主题", "版本更新"],
        "status": "skeleton",
        "fields": ["category", "rating", "review_count", "popularity", "metadata.store"],
    },
    "b2b": {
        "industry": "b2b",
        "label": "B2B 工业品",
        "phase": "Phase 8",
        "description": "跟踪工业品供应商、型号、起订量与价格区间，沉淀询盘与供应链情报。",
        "focus": ["供应商/型号", "起订量", "价格区间", "交期/认证"],
        "status": "skeleton",
        "fields": ["vendor", "price_min", "price_max", "metadata.moq", "metadata.certifications"],
    },
}


def _summary_for(session: Session, industry: str) -> dict[str, Any]:
    rows = list(session.scalars(
        select(IndustryEntity).where(IndustryEntity.industry == industry)
    ).all())
    active = [r for r in rows if r.status == "active"]
    categories = Counter(r.category for r in active if r.category).most_common(5)
    vendors = Counter(r.vendor for r in active if r.vendor).most_common(5)
    sources = Counter(r.source for r in active if r.source).most_common(5)
    ratings = [r.rating for r in active if r.rating is not None]
    last_seen = max((r.last_seen for r in active if r.last_seen), default=None)
    return {
        **INDUSTRIES[industry],
        "status": "active" if active else "skeleton",
        "total": len(active),
        "vendor_count": len({r.vendor for r in active if r.vendor}),
        "categories": [{"name": name, "count": count} for name, count in categories],
        "vendors": [{"name": name, "count": count} for name, count in vendors],
        "sources": [{"name": name, "count": count} for name, count in sources],
        "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
        "last_sync": last_seen.isoformat() if last_seen else None,
        "empty": len(active) == 0,
    }


def summary(session: Session) -> dict[str, Any]:
    items = [_summary_for(session, industry) for industry in INDUSTRIES]
    return {
        "industries": items,
        "total": sum(i["total"] for i in items),
        "note": "Phase 6–8：快照 feed + 可选官方 API 采集已接入（POST /api/industry/{industry}/sync）；支付与商店审核不在范围。",
    }


def page(
    session: Session,
    industry: str,
    *,
    q: str = "",
    category: str = "",
    limit: int = 50,
    offset: int = 0,
    sort: str = "popularity",
    order: str = "desc",
    linked: str = "",
) -> dict[str, Any]:
    """行业实体分页列表：搜索 / 分类（可多选，逗号分隔）/ 关联状态 / 排序。

    默认排序保持「热度 → 评论量 → 名称」，与既有行为一致。
    """
    if industry not in INDUSTRIES:
        raise ValueError(f"未知行业 {industry}，可选 {list(INDUSTRIES)}")
    stmt = select(IndustryEntity).where(
        IndustryEntity.industry == industry, IndustryEntity.status == "active"
    )
    rows = list(session.scalars(stmt).all())
    categories = sorted({r.category for r in rows if r.category})
    linked_count = sum(1 for r in rows if r.competitor_id is not None)

    cats = [c.strip() for c in (category or "").split(",") if c.strip()]
    if cats:
        rows = [r for r in rows if r.category in cats]
    if q:
        needle = q.strip().lower()
        rows = [
            r for r in rows
            if needle in (r.name or "").lower()
            or needle in (r.vendor or "").lower()
            or needle in (r.category or "").lower()
        ]
    if linked == "linked":
        rows = [r for r in rows if r.competitor_id is not None]
    elif linked == "unlinked":
        rows = [r for r in rows if r.competitor_id is None]

    sort_key = {
        "popularity": lambda r: (r.popularity or 0, r.review_count or 0),
        "rating": lambda r: (r.rating or 0, r.review_count or 0),
        "reviews": lambda r: (r.review_count or 0, r.popularity or 0),
        "price": lambda r: (r.price_min if r.price_min is not None else 1e12),
        "name": lambda r: (r.name or "").lower(),
    }.get(sort, lambda r: (r.popularity or 0, r.review_count or 0))
    rows.sort(key=sort_key, reverse=(order != "asc"))
    total = len(rows)
    offset = max(0, offset)
    limit = max(1, min(limit, 200))
    return {
        "industry": INDUSTRIES[industry],
        "total": total,
        "offset": offset,
        "limit": limit,
        "categories": categories,
        "linked_count": linked_count,
        "items": [r.as_dict() for r in rows[offset:offset + limit]],
    }


def detail(session: Session, industry: str, entity_id: int) -> dict[str, Any] | None:
    if industry not in INDUSTRIES:
        raise ValueError(f"未知行业 {industry}，可选 {list(INDUSTRIES)}")
    row = session.get(IndustryEntity, entity_id)
    if row is None or row.industry != industry:
        return None
    data = row.as_dict()
    if row.competitor_id:
        comp = session.get(Competitor, row.competitor_id)
        if comp is not None:
            data["competitor"] = {
                "id": comp.id, "name": comp.name, "domain": comp.domain,
                "comparison": competitor_comparison(session, comp.id),
            }
    return data


# ---------- 行业实体 × 竞品关联 ----------

def _tokens(text: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9\u4e00-\u9fff]+", (text or "").lower()) if len(t) >= 2}


def match_candidates(session: Session, entity: IndustryEntity, limit: int = 5) -> list[dict[str, Any]]:
    """按名称/厂商/域名 token 重叠为行业实体推荐竞品候选（仅建议，关联需人工确认）。"""
    name_tokens = _tokens(entity.name)
    vendor_tokens = _tokens(entity.vendor)
    slug = re.sub(r"[^a-z0-9]+", "", (entity.name or "").lower())
    scored: list[tuple[float, str, Competitor]] = []
    for comp in session.scalars(select(Competitor)).all():
        comp_name = (comp.name or "").lower()
        comp_tokens = _tokens(comp.name) | _tokens(comp.domain)
        overlap = len((name_tokens | vendor_tokens) & comp_tokens)
        score, reasons = 0.0, []
        if comp_name and comp_name == (entity.name or "").lower():
            score, reasons = 100.0, ["名称完全一致"]
        elif comp_name and slug and (slug in comp_name.replace(" ", "") or comp_name.replace(" ", "") in slug):
            score, reasons = 70.0, ["名称包含关系"]
        if vendor_tokens and vendor_tokens & comp_tokens:
            score += 30
            reasons.append("厂商名命中")
        if overlap:
            score += min(overlap, 4) * 8
            if not reasons:
                reasons.append("名称/域名关键词重叠")
        if slug and slug in (comp.domain or "").lower().replace(".", "").replace("-", ""):
            score += 15
            reasons.append("域名包含实体名")
        if score > 0:
            scored.append((score, "、".join(reasons), comp))
    scored.sort(key=lambda x: (-x[0], x[2].name))
    return [
        {"competitor_id": c.id, "name": c.name, "domain": c.domain, "score": round(s, 1), "reason": r}
        for s, r, c in scored[:limit]
    ]


def link_competitor(
    session: Session, industry: str, entity_id: int, competitor_id: int | None
) -> dict[str, Any]:
    """确认/解除行业实体与竞品的关联（competitor_id 为空即解除）。"""
    if industry not in INDUSTRIES:
        raise ValueError(f"未知行业 {industry}，可选 {list(INDUSTRIES)}")
    row = session.get(IndustryEntity, entity_id)
    if row is None or row.industry != industry:
        raise ValueError("行业实体不存在")
    if competitor_id:
        if session.get(Competitor, competitor_id) is None:
            raise ValueError("竞品不存在")
        row.competitor_id = competitor_id
    else:
        row.competitor_id = None
    session.commit()
    return detail(session, industry, entity_id)


def competitor_comparison(session: Session, competitor_id: int) -> dict[str, Any]:
    """竞品侧监控快照：与行业实体信号并列展示，构成对比视图。"""
    store_ids = select(Store.id).where(Store.competitor_id == competitor_id)
    product_stmt = select(
        func.count(Product.id),
        func.min(Product.price),
        func.max(Product.price),
        func.avg(Product.price),
    ).where(Product.store_id.in_(store_ids), Product.status == "active")
    p_count, p_min, p_max, p_avg = session.execute(product_stmt).one()
    product_ids = select(Product.id).where(Product.store_id.in_(store_ids))
    r_count, r_avg = session.execute(
        select(func.count(Review.id), func.avg(Review.rating)).where(Review.product_id.in_(product_ids))
    ).one()
    ad_count = session.scalar(
        select(func.count(Ad.id)).where(Ad.competitor_id == competitor_id)
    ) or 0
    return {
        "product_count": p_count or 0,
        "price_min": round(p_min, 2) if p_min is not None else None,
        "price_max": round(p_max, 2) if p_max is not None else None,
        "price_avg": round(p_avg, 2) if p_avg is not None else None,
        "review_count": r_count or 0,
        "review_avg": round(r_avg, 2) if r_avg is not None else None,
        "ad_count": ad_count,
    }
