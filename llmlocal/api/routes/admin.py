"""Agent DB 管理 API：增删改查 / 导出。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import admin_db as svc

router = APIRouter(prefix="/admin", tags=["admin"])


class AdIn(BaseModel):
    advertiser: str
    landing_page: str
    external_id: str = ""
    creative_hash: str = ""
    headline: str = ""
    body: str = ""
    domain: str = ""
    format: str = "text"
    channel: str = ""
    country: str = "US"
    product_guess: str = ""
    offer: str = ""
    active: bool = True


class AdUpdateIn(BaseModel):
    advertiser: str | None = None
    external_id: str | None = None
    headline: str | None = None
    body: str | None = None
    landing_page: str | None = None
    domain: str | None = None
    format: str | None = None
    channel: str | None = None
    country: str | None = None
    product_guess: str | None = None
    offer: str | None = None
    active: bool | None = None


class BulkDeleteIn(BaseModel):
    ids: list[int]


class PurgeDomainIn(BaseModel):
    domain: str


@router.get("/stats")
def admin_stats(db: Session = Depends(get_db)):
    stats = svc.table_stats(db)
    stats["purge_api"] = True
    return stats


def _purge_bucket_handler(db: Session, bucket: str) -> dict:
    try:
        return svc.purge_bucket(db, bucket)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/purge/{bucket}")
def admin_purge_bucket(bucket: str, db: Session = Depends(get_db)):
    return _purge_bucket_handler(db, bucket)


@router.get("/ads")
def admin_list_ads(
    q: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return svc.list_ads(db, q=q, offset=offset, limit=limit)


@router.get("/ads/{ad_id}")
def admin_get_ad(ad_id: int, db: Session = Depends(get_db)):
    row = svc.get_ad(db, ad_id)
    if not row:
        raise HTTPException(404, "广告不存在")
    return row


@router.post("/ads")
def admin_create_ad(body: AdIn, db: Session = Depends(get_db)):
    try:
        return svc.create_ad(db, body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.put("/ads/{ad_id}")
def admin_update_ad(ad_id: int, body: AdUpdateIn, db: Session = Depends(get_db)):
    row = svc.update_ad(db, ad_id, body.model_dump(exclude_unset=True))
    if not row:
        raise HTTPException(404, "广告不存在")
    return row


@router.delete("/ads/{ad_id}")
def admin_delete_ad(ad_id: int, db: Session = Depends(get_db)):
    if not svc.delete_ad(db, ad_id):
        raise HTTPException(404, "广告不存在")
    return {"ok": True, "deleted": ad_id}


@router.post("/ads/bulk-delete")
def admin_bulk_delete_ads(body: BulkDeleteIn, db: Session = Depends(get_db)):
    n = svc.delete_ads_bulk(db, body.ids)
    return {"ok": True, "deleted": n}


@router.get("/competitors")
def admin_list_competitors(
    q: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return svc.list_competitors(db, q=q, offset=offset, limit=limit)


@router.put("/competitors/{comp_id}")
def admin_update_competitor(comp_id: int, body: dict, db: Session = Depends(get_db)):
    row = svc.update_competitor(db, comp_id, body)
    if not row:
        raise HTTPException(404, "竞品不存在")
    return row


@router.delete("/competitors/{comp_id}")
def admin_delete_competitor(comp_id: int, db: Session = Depends(get_db)):
    result = svc.delete_competitor(db, comp_id)
    if not result:
        raise HTTPException(404, "竞品不存在")
    return result


@router.delete("/competitors/{comp_id}/purge")
def admin_purge_competitor(comp_id: int, db: Session = Depends(get_db)):
    result = svc.purge_competitor_with_ads(db, comp_id)
    if not result:
        raise HTTPException(404, "竞品不存在")
    return result


@router.post("/ads/purge-domain")
def admin_purge_ads_by_domain(body: PurgeDomainIn, db: Session = Depends(get_db)):
    domain = body.domain.strip()
    if not domain:
        raise HTTPException(400, "domain 必填")
    return svc.purge_ads_by_domain(db, domain)


@router.get("/products")
def admin_list_products(
    q: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return svc.list_products(db, q=q, offset=offset, limit=limit)


@router.put("/products/{product_id}")
def admin_update_product(product_id: int, body: dict, db: Session = Depends(get_db)):
    row = svc.update_product(db, product_id, body)
    if not row:
        raise HTTPException(404, "商品不存在")
    return row


@router.delete("/products/{product_id}")
def admin_delete_product(product_id: int, db: Session = Depends(get_db)):
    from sqlalchemy.exc import IntegrityError, OperationalError

    try:
        result = svc.delete_product(db, product_id)
    except OperationalError as exc:
        db.rollback()
        msg = str(exc).lower()
        if "locked" in msg or "busy" in msg:
            raise HTTPException(503, "数据库繁忙，请稍后重试删除") from exc
        raise HTTPException(500, "删除失败：数据库错误") from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "删除失败：存在关联数据冲突，请刷新后重试") from exc
    if not result:
        raise HTTPException(404, "商品不存在")
    return {"ok": True, **result}


@router.get("/reviews")
def admin_list_reviews(
    q: str = "",
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return svc.list_reviews(db, q=q, offset=offset, limit=limit)


@router.put("/reviews/{review_id}")
def admin_update_review(review_id: int, body: dict, db: Session = Depends(get_db)):
    row = svc.update_review(db, review_id, body)
    if not row:
        raise HTTPException(404, "评论不存在")
    return row


@router.delete("/reviews/{review_id}")
def admin_delete_review(review_id: int, db: Session = Depends(get_db)):
    if not svc.delete_review(db, review_id):
        raise HTTPException(404, "评论不存在")
    return {"ok": True}


@router.get("/export/{table}")
def admin_export(table: str, format: str = Query("json", pattern="^(json|csv)$"), db: Session = Depends(get_db)):
    try:
        content, media_type, filename = svc.export_table(db, table, format)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return Response(
        content="\ufeff" + content if format == "csv" else content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
