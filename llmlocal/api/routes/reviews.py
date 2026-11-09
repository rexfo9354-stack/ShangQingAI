"""评论接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.agents import voc_agent
from app.crawler.capture_import import _import_reviews
from app.crawler.shopify import fetch_reviews_playwright, import_playwright_reviews
from app.db import get_db
from app.models.product import Product
from app.models.review import Review
from app.services import dashboard as svc

router = APIRouter()


class ReviewsImportIn(BaseModel):
    items: list[dict] = []
    capture_id: str = ""


@router.get("/reviews")
def reviews(competitor_id: int | None = None, product_id: int | None = None, db: Session = Depends(get_db)):
    return svc.p05_voc(db, competitor_id=competitor_id, product_id=product_id)


@router.get("/reviews/pending")
def pending_reviews(product_id: int | None = None, db: Session = Depends(get_db)):
    q = select(Review).where(Review.analyzed.is_(False))
    if product_id:
        q = q.where(Review.product_id == product_id)
    rows = db.scalars(q.limit(50)).all()
    return [{"id": r.id, "product_id": r.product_id, "rating": r.rating, "content": r.content[:160]} for r in rows]


@router.post("/reviews/analyze")
def analyze_reviews(
    product_id: int | None = None,
    competitor_id: int | None = None,
    re_analyze: bool = False,
    db: Session = Depends(get_db),
):
    try:
        return voc_agent.run(db, product_id=product_id, competitor_id=competitor_id, re_analyze=re_analyze)
    except OperationalError as exc:
        msg = str(exc).lower()
        if "locked" in msg or "busy" in msg:
            raise HTTPException(
                503,
                "数据库写入繁忙（SQLite locked），请关闭全店采集/定时任务后重试「重新分析」",
            ) from exc
        raise


@router.post("/products/{product_id}/reviews/import")
def import_product_reviews(product_id: int, body: ReviewsImportIn, db: Session = Depends(get_db)):
    """扩展/客户端翻页采集结果写入评论库。"""
    prod = db.get(Product, product_id)
    if not prod:
        raise HTTPException(404, "product not found")
    if not body.items:
        raise HTTPException(400, "items 为空")
    cap_id = body.capture_id.strip() or f"p03-{product_id}"
    normalized = []
    for it in body.items:
        if not isinstance(it, dict):
            continue
        normalized.append({
            "author": it.get("author"),
            "rating": it.get("rating"),
            "title": it.get("title"),
            "body": it.get("body") or it.get("content") or it.get("text"),
            "content": it.get("body") or it.get("content") or it.get("text"),
        })
    added = _import_reviews(db, prod.id, {"id": cap_id, "reviewItems": normalized})
    db.commit()
    total = int(db.scalar(select(func.count()).select_from(Review).where(Review.product_id == prod.id)) or 0)
    return {"ok": True, "added": added, "total": total}


@router.post("/reviews/fetch/{product_id}")
def fetch_reviews(product_id: int, max_pages: int = 15, db: Session = Depends(get_db)):
    prod = db.get(Product, product_id)
    if not prod:
        return {"error": "product not found", "fetched": 0}
    base = prod.store.url if prod.store else ""
    max_pages = max(1, min(max_pages, 30))
    try:
        items = fetch_reviews_playwright(base, prod.handle, max_pages=max_pages)
    except Exception as exc:
        return {
            "ok": False,
            "error": "playwright_failed",
            "detail": str(exc)[:400],
            "hint": "在 llmlocal 目录执行: playwright install chromium",
            "fetched": 0,
        }
    added = import_playwright_reviews(db, prod, items)
    db.commit()
    total = int(db.scalar(select(func.count()).select_from(Review).where(Review.product_id == prod.id)) or 0)
    return {"fetched": added, "total": total}