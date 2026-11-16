"""行业扩展接口（Phase 6–8）。

GET  /api/industry/summary                 三条业务线汇总（SaaS / App / B2B）
GET  /api/industry/{industry}              列表（q / category / limit / offset）
GET  /api/industry/{industry}/{entity_id}  详情（已关联竞品时带对比快照）
POST /api/industry/{industry}/sync         采集同步（快照 feed + 可选官方 API，幂等）
GET  /api/industry/{industry}/{entity_id}/match  竞品匹配候选（仅建议）
POST /api/industry/{industry}/{entity_id}/link   确认/解除竞品关联（competitor_id 为空即解除）
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import industry as industry_svc
from app.services import industry_ingest

router = APIRouter()


@router.get("/industry/summary")
def industry_summary(db: Session = Depends(get_db)):
    return industry_svc.summary(db)


@router.get("/industry/{industry}")
def industry_list(
    industry: str,
    q: str = "",
    category: str = "",
    limit: int = 50,
    offset: int = 0,
    sort: str = "popularity",
    order: str = "desc",
    linked: str = "",
    db: Session = Depends(get_db),
):
    try:
        return industry_svc.page(
            db, industry, q=q, category=category, limit=limit, offset=offset,
            sort=sort, order=order, linked=linked,
        )
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/industry/{industry}/{entity_id}")
def industry_detail(industry: str, entity_id: int, db: Session = Depends(get_db)):
    try:
        row = industry_svc.detail(db, industry, entity_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "行业实体不存在")
    return row


@router.post("/industry/{industry}/sync")
def industry_sync(industry: str, limit: int = 20, terms: str = "", db: Session = Depends(get_db)):
    """采集同步：读取 INDUSTRY_FEED_DIR/<industry>/ 快照；saas 支持 Product Hunt 官方 API，
    app 支持 Apple iTunes Search API（terms 逗号分隔搜索词，默认 APP_STORE_TERMS 或激光类目词）。"""
    term_list = [t.strip() for t in terms.split(",") if t.strip()] or None
    try:
        return industry_ingest.sync_industry(db, industry, limit=limit, terms=term_list)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


def _get_entity_or_404(db: Session, industry: str, entity_id: int):
    from app.models.industry import IndustryEntity

    if industry not in industry_svc.INDUSTRIES:
        raise HTTPException(404, f"未知行业 {industry}")
    row = db.get(IndustryEntity, entity_id)
    if row is None or row.industry != industry:
        raise HTTPException(404, "行业实体不存在")
    return row


@router.get("/industry/{industry}/{entity_id}/match")
def industry_match(industry: str, entity_id: int, db: Session = Depends(get_db)):
    """竞品匹配候选：按名称/厂商/域名打分，仅建议不自动落库。"""
    row = _get_entity_or_404(db, industry, entity_id)
    return {"entity_id": row.id, "candidates": industry_svc.match_candidates(db, row)}


class LinkBody(BaseModel):
    competitor_id: int | None = None     # 为空即解除关联


@router.post("/industry/{industry}/{entity_id}/link")
def industry_link(industry: str, entity_id: int, body: LinkBody, db: Session = Depends(get_db)):
    """确认/解除行业实体与竞品的关联；返回更新后的详情（含对比快照）。"""
    try:
        result = industry_svc.link_competitor(db, industry, entity_id, body.competitor_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    return result
