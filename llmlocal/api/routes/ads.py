"""广告接口：列表 / 导入 / 快照。"""

from __future__ import annotations

import logging

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.crawler.ads_collector import import_ads, import_advertisers, import_ads_from_dir, snapshot_all_ads
from app.db import get_db
from app.services import dashboard as svc

router = APIRouter()
log = logging.getLogger(__name__)


class AdsImportIn(BaseModel):
    records: list[dict]
    advertisers: list[dict] = []
    default_domain: str = ""


@router.get("/ads")
def ads(competitor_id: int | None = None, db: Session = Depends(get_db)):
    return svc.p04_ads(db, competitor_id=competitor_id)


@router.post("/ads")
def create_ads(body: AdsImportIn, db: Session = Depends(get_db)):
    try:
        adv_result = (
            import_advertisers(db, body.advertisers, default_domain=body.default_domain)
            if body.advertisers
            else {"added": 0, "updated": 0, "skipped": 0, "total": 0}
        )
        ads_result = import_ads(db, body.records)
        return {**ads_result, "advertisers": adv_result}
    except Exception as exc:
        db.rollback()
        log.exception("import_ads failed")
        raise HTTPException(status_code=500, detail=f"广告入库失败: {exc}") from exc


@router.post("/ads/snapshot")
def snapshot(db: Session = Depends(get_db)):
    return {"snapshots": snapshot_all_ads(db)}


@router.post("/ads/import-dir")
def import_dir(db: Session = Depends(get_db)):
    return import_ads_from_dir(db)