"""Phase 3 分类映射 RESTful API —— /api/v1/category-mappings + 审核端点。

路由顺序注意：非参数化路径（stats / auto-approve / 聚合查询）必须在
参数化路径（{mapping_id}）之前，否则 FastAPI 会把 'stats' 当成 mapping_id 报错。
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.competitor import Category
from app.models.industry_std import IndustryCategory
from app.models.mapping import CategoryMapping

router = APIRouter()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------
class CategoryMappingOut(BaseModel):
    id: int
    website_category_id: int
    industry_category_id: int
    mapping_type: str = "synonym_match"
    mapping_method: str = ""
    confidence: float = 0.0
    review_status: str = "pending"
    evidence: str = ""
    reviewed_by: str = ""

    website_category_name: str | None = None
    industry_category_name: str | None = None
    industry_category_code: str | None = None

    class Config:
        from_attributes = True


class CategoryMappingIn(BaseModel):
    website_category_id: int
    industry_category_id: int
    mapping_type: str = "manual"
    confidence: float = 1.0
    evidence: str = ""


class CategoryMappingUpdate(BaseModel):
    confidence: float | None = None
    evidence: str | None = None


class MappingApproveIn(BaseModel):
    reviewed_by: str = "system"
    note: str = ""


# ---------------------------------------------------------------------------
# 列表 / 创建
# ---------------------------------------------------------------------------
@router.get("/category-mappings", response_model=list[CategoryMappingOut])
def list_category_mappings(
    website_category_id: int | None = Query(None),
    industry_category_id: int | None = Query(None),
    review_status: str | None = Query(None),
    store_id: int | None = Query(None, description="按 store 过滤网站原生分类"),
    db: Session = Depends(get_db),
):
    """列表查询，支持多维过滤。"""
    stmt = select(CategoryMapping)
    if website_category_id:
        stmt = stmt.where(CategoryMapping.website_category_id == website_category_id)
    if industry_category_id:
        stmt = stmt.where(CategoryMapping.industry_category_id == industry_category_id)
    if review_status:
        stmt = stmt.where(CategoryMapping.review_status == review_status)

    mappings = db.scalars(stmt.order_by(
        CategoryMapping.review_status,
        CategoryMapping.confidence.desc(),
    )).all()

    out: list[dict] = []
    cat_cache: dict[int, Category] = {}
    ind_cache: dict[int, IndustryCategory] = {}

    for m in mappings:
        row = {
            "id": m.id,
            "website_category_id": m.website_category_id,
            "industry_category_id": m.industry_category_id,
            "mapping_type": m.mapping_type,
            "mapping_method": m.mapping_method,
            "confidence": m.confidence,
            "review_status": m.review_status,
            "evidence": m.evidence,
            "reviewed_by": m.reviewed_by,
        }
        wc = cat_cache.get(m.website_category_id)
        if wc is None:
            wc = db.get(Category, m.website_category_id)
            cat_cache[m.website_category_id] = wc
        row["website_category_name"] = wc.name if wc else None

        ic = ind_cache.get(m.industry_category_id)
        if ic is None:
            ic = db.get(IndustryCategory, m.industry_category_id)
            ind_cache[m.industry_category_id] = ic
        row["industry_category_name"] = ic.name if ic else None
        row["industry_category_code"] = ic.code if ic else None

        if store_id is not None and (wc is None or wc.store_id != store_id):
            continue
        out.append(row)

    return out


@router.post("/category-mappings", response_model=CategoryMappingOut, status_code=201)
def create_category_mapping(body: CategoryMappingIn, db: Session = Depends(get_db)):
    wc = db.get(Category, body.website_category_id)
    if wc is None:
        raise HTTPException(400, f"website category {body.website_category_id} not found")
    ic = db.get(IndustryCategory, body.industry_category_id)
    if ic is None:
        raise HTTPException(400, f"industry category {body.industry_category_id} not found")

    existing = db.scalar(select(CategoryMapping).where(
        CategoryMapping.website_category_id == body.website_category_id,
        CategoryMapping.industry_category_id == body.industry_category_id,
    ))
    if existing:
        raise HTTPException(409, "mapping already exists")

    cm = CategoryMapping(
        **body.model_dump(),
        mapping_method="api_create",
        review_status="pending",
    )
    db.add(cm)
    db.commit()
    db.refresh(cm)
    return cm


# ---------------------------------------------------------------------------
# 非参数化聚合端点（必须在 {mapping_id} 之前注册）
# ---------------------------------------------------------------------------
@router.get("/category-mappings/stats", response_model=dict)
def mapping_stats(db: Session = Depends(get_db)):
    from sqlalchemy import func

    total = db.scalar(select(func.count(CategoryMapping.id))) or 0

    status_rows = db.execute(
        select(CategoryMapping.review_status, func.count(CategoryMapping.id))
        .group_by(CategoryMapping.review_status)
    ).all()
    by_status = {row[0] or "null": row[1] for row in status_rows}

    type_rows = db.execute(
        select(CategoryMapping.mapping_type, func.count(CategoryMapping.id))
        .group_by(CategoryMapping.mapping_type)
    ).all()
    by_type = {row[0] or "null": row[1] for row in type_rows}

    total_wc = db.scalar(select(func.count(Category.id))) or 0
    mapped_wc = db.execute(
        select(func.count(func.distinct(CategoryMapping.website_category_id)))
    ).scalar_one() or 0

    return {
        "total_mappings": total,
        "by_status": by_status,
        "by_mapping_type": by_type,
        "website_categories_total": total_wc,
        "website_categories_mapped": mapped_wc,
        "coverage_rate": round(mapped_wc / total_wc, 4) if total_wc else 0,
    }


@router.post("/category-mappings/auto-approve", response_model=dict)
def auto_approve_all(
    min_confidence: float = Query(0.9, ge=0.0, le=1.0),
    db: Session = Depends(get_db),
):
    """批量把 pending 且 confidence >= min_confidence 的映射自动批准。"""
    pending = db.scalars(select(CategoryMapping).where(
        CategoryMapping.review_status == "pending",
        CategoryMapping.confidence >= min_confidence,
    )).all()
    count = 0
    for m in pending:
        m.review_status = "auto_approved"
        m.reviewed_by = "auto"
        m.reviewed_at = _utcnow()
        count += 1
    db.commit()
    return {"approved": count, "min_confidence": min_confidence}


# ---------------------------------------------------------------------------
# 单条 CRUD（参数化路径）
# ---------------------------------------------------------------------------
@router.get("/category-mappings/{mapping_id}", response_model=CategoryMappingOut)
def get_category_mapping(mapping_id: int, db: Session = Depends(get_db)):
    m = db.get(CategoryMapping, mapping_id)
    if m is None:
        raise HTTPException(404, f"mapping {mapping_id} not found")
    return m


@router.put("/category-mappings/{mapping_id}", response_model=CategoryMappingOut)
def update_category_mapping(mapping_id: int, body: CategoryMappingUpdate, db: Session = Depends(get_db)):
    m = db.get(CategoryMapping, mapping_id)
    if m is None:
        raise HTTPException(404, f"mapping {mapping_id} not found")
    for field in ("confidence", "evidence"):
        v = getattr(body, field)
        if v is not None:
            setattr(m, field, v)
    db.commit()
    db.refresh(m)
    return m


@router.delete("/category-mappings/{mapping_id}", status_code=204)
def delete_category_mapping(mapping_id: int, db: Session = Depends(get_db)):
    m = db.get(CategoryMapping, mapping_id)
    if m is None:
        raise HTTPException(404, f"mapping {mapping_id} not found")
    db.delete(m)
    db.commit()


# ---------------------------------------------------------------------------
# 审核端点（Phase 3 核心）——也在参数化路径下
# ---------------------------------------------------------------------------
@router.post(
    "/category-mappings/{mapping_id}/approve", response_model=CategoryMappingOut
)
def approve_mapping(mapping_id: int, body: MappingApproveIn, db: Session = Depends(get_db)):
    m = db.get(CategoryMapping, mapping_id)
    if m is None:
        raise HTTPException(404, f"mapping {mapping_id} not found")
    if m.review_status in ("approved", "rejected"):
        raise HTTPException(400, f"mapping 已是 {m.review_status}，不可重复审核")
    m.review_status = "approved"
    m.reviewed_by = body.reviewed_by
    m.reviewed_at = _utcnow()
    if body.note:
        m.evidence = (m.evidence or "") + f"\n[审核备注] {body.note}"
    db.commit()
    db.refresh(m)
    return m


@router.post(
    "/category-mappings/{mapping_id}/reject", response_model=CategoryMappingOut
)
def reject_mapping(mapping_id: int, body: MappingApproveIn, db: Session = Depends(get_db)):
    m = db.get(CategoryMapping, mapping_id)
    if m is None:
        raise HTTPException(404, f"mapping {mapping_id} not found")
    if m.review_status == "rejected":
        raise HTTPException(400, "mapping 已是 rejected")
    m.review_status = "rejected"
    m.reviewed_by = body.reviewed_by
    m.reviewed_at = _utcnow()
    if body.note:
        m.evidence = (m.evidence or "") + f"\n[拒绝理由] {body.note}"
    db.commit()
    db.refresh(m)
    return m
