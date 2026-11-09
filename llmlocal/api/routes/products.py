"""商品接口。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import keyword_agent
from app.models.review import Review
from app.crawler.capture_import import delete_captures, import_captures
from app.db import get_db
from app.services import cross_platform
from app.services import dashboard as svc
from app.services import insight

router = APIRouter()
log = logging.getLogger(__name__)


class CapturesImportIn(BaseModel):
    records: list[dict]


class CapturesDeleteIn(BaseModel):
    capture_ids: list[str] = []
    all_extension: bool = False


@router.get("/products")
def products(competitor_id: int | None = None, store_id: int | None = None, db: Session = Depends(get_db)):
    return svc.p03_products(db, competitor_id=competitor_id, store_id=store_id)


@router.post("/products/import")
def import_products_from_extension(body: CapturesImportIn, db: Session = Depends(get_db)):
    """Chrome 扩展收藏批量入库（竞品 + 商品 + 变体 + 可选评论）。"""
    if not body.records:
        raise HTTPException(400, "records 为空")
    try:
        return import_captures(db, body.records)
    except Exception as exc:
        db.rollback()
        log.exception("import_captures failed")
        raise HTTPException(status_code=500, detail=f"收藏入库失败: {exc}") from exc


@router.post("/products/import/delete")
def delete_products_from_extension(body: CapturesDeleteIn, db: Session = Depends(get_db)):
    """按扩展 capture.id 删除 Agent 中对应商品。"""
    if not body.all_extension and not body.capture_ids:
        raise HTTPException(400, "capture_ids 为空")
    try:
        return delete_captures(db, body.capture_ids, all_extension=body.all_extension)
    except Exception as exc:
        db.rollback()
        log.exception("delete_captures failed")
        raise HTTPException(status_code=500, detail=f"收藏删除失败: {exc}") from exc


@router.get("/products/{product_id}/reviews")
def product_reviews(
    product_id: int,
    limit: int = 500,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    """商品全部评价正文（分页，默认最多 500 条）。"""
    limit = max(1, min(limit, 1000))
    offset = max(0, offset)
    q = select(Review).where(Review.product_id == product_id).order_by(Review.id.desc())
    rows = db.scalars(q.offset(offset).limit(limit)).all()
    total = int(db.scalar(select(func.count()).select_from(Review).where(Review.product_id == product_id)) or 0)
    return {
        "product_id": product_id,
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": [r.as_dict() for r in rows],
    }


@router.get("/products/cross-platform")
def cross_platform_view(
    min_platforms: int = 2,
    limit: int = 200,
    category: str | None = None,
    db: Session = Depends(get_db),
):
    """跨平台商品关联：同款商品在不同平台的价格区间 / 价差。"""
    return cross_platform.cross_platform_groups(
        db, min_platforms=min_platforms, limit=limit, category=category
    )


@router.get("/products/{product_id}")
def product_detail(
    product_id: int,
    review_items_limit: int = insight.DEFAULT_REVIEW_ITEMS_LIMIT,
    db: Session = Depends(get_db),
):
    info = insight.product_intelligence(db, product_id, review_items_limit=review_items_limit)
    if "error" in info:
        raise HTTPException(404, info["error"])
    return info


@router.post("/products/{product_id}/keywords")
def extract_product_keywords(product_id: int, db: Session = Depends(get_db)):
    """从商品描述提炼四类投放关键词（LLM 优先，不可用时规则兜底）。"""
    result = keyword_agent.run(db, product_id)
    if "error" in result:
        raise HTTPException(404, result["error"])
    return result