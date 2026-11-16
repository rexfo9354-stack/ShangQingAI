"""广告接口：列表 / 导入 / 快照 / 多平台采集。"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Query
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


class AdsFetchIn(BaseModel):
    query: str = Query("", description="搜索关键词（平台/产品/品类）")
    country: str = Query("US", description="国家代码（US/GB/DE…）")
    limit: int = Query(25, ge=1, le=100, description="每次拉取上限")


_PLATFORM_REGISTRY = {
    "google": {
        "label": "Google Ads Transparency",
        "channel": "SEARCH",
    },
    "meta": {
        "label": "Meta Ad Library",
        "channel": "META",
    },
    "youtube": {
        "label": "YouTube Data API",
        "channel": "YOUTUBE",
    },
    "tiktok": {
        "label": "TikTok Creative Center",
        "channel": "TIKTOK",
    },
}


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


@router.post("/ads/fetch/{platform}")
def fetch_platform(platform: str, body: AdsFetchIn, db: Session = Depends(get_db)):
    """统一触发多平台广告采集。platform ∈ {google, meta, youtube, tiktok}。"""
    platform = platform.lower()
    if platform not in _PLATFORM_REGISTRY:
        raise HTTPException(status_code=400, detail=f"未知平台 {platform}，支持 {list(_PLATFORM_REGISTRY.keys())}")

    cfg = _PLATFORM_REGISTRY[platform]
    records: list[dict] = []
    meta: dict[str, Any] = {"source": "", "count": 0}
    err: str | None = None

    if platform == "meta":
        from app.integrations.meta_ads import fetch_meta_ad_library
        records, meta, err = fetch_meta_ad_library(db, body.query, body.country, body.limit)

    elif platform == "tiktok":
        from app.integrations.tiktok_ads import fetch_tiktok_creative_center
        records, meta, err = fetch_tiktok_creative_center(body.query, body.country, body.limit)

    elif platform == "youtube":
        from app.integrations.youtube import fetch_youtube
        # YouTube 返回 ContentDemand / Keyword（写 ExternalSignal），不直接写 Ad 表
        signals, err = fetch_youtube(body.query, body.limit)
        return {
            "platform": platform,
            "label": cfg["label"],
            "records": 0,
            "signals": len(signals),
            "channel": cfg["channel"],
            "error": err,
            "hint": "YouTube Data API 返回内容信号而非广告素材，已写入 ExternalSignal。",
        }

    elif platform == "google":
        # Google Ads Transparency 无 API，走 Serper/SERPAPI 代理（复用 ATC 前端 JS 快照）
        from app.integrations.tiktok_ads import _serper_search
        from app.config import get_config
        gcfg = get_config()
        if gcfg.serper_api_key:
            raw, err = _serper_search(
                f"site:ads.google.com/aw/anuncios/ {body.query}",
                gcfg.serper_api_key,
                body.limit,
            )
            for r in raw:
                r["channel"] = "SEARCH"
            records = raw
            meta = {"source": "serper", "count": len(records)}
        elif gcfg.serpapi_api_key:
            # SERPAPI 的 Google Ads 接口
            try:
                from app.integrations._http import http_client
                with http_client(timeout=30) as client:
                    resp = client.get(
                        "https://serpapi.com/search.json",
                        params={
                            "engine": "google_ads",
                            "q": body.query,
                            "hl": "en",
                            "gl": body.country.lower(),
                            "num": min(body.limit, 50),
                            "api_key": gcfg.serpapi_api_key,
                        },
                    )
                    resp.raise_for_status()
                    data = resp.json()
                records = []
                for item in data.get("ads_results") or []:
                    records.append({
                        "advertiser": str(item.get("advertiser_name") or "Google Advertiser"),
                        "advertiser_id": str(item.get("advertiser_id") or ""),
                        "landing_page": str(item.get("link") or ""),
                        "headline": str(item.get("title") or "")[:500],
                        "body": str(item.get("snippet") or "")[:2000],
                        "format": "text",
                        "channel": "SEARCH",
                        "country": body.country,
                        "price": None,
                        "offer": "",
                        "creative_hash": "",
                        "copy_hash": "",
                    })
                meta = {"source": "serpapi", "count": len(records)}
            except Exception as exc:
                err = f"SERPAPI Google Ads: {exc}"
        else:
            err = "未配置 SERPER_API_KEY 或 SERPAPI_API_KEY（Google Ads Transparency 无公开 API，需代理搜索）"

    # 统一入库（meta / tiktok / google 三条路径都返回 Ad records）
    if records and not err:
        try:
            result = import_ads(db, records)
            return {
                "platform": platform,
                "label": cfg["label"],
                "channel": cfg["channel"],
                "records": len(records),
                "imported": result.get("imported", 0),
                "skipped": result.get("skipped", 0),
                "source": meta.get("source", ""),
                "error": None,
            }
        except Exception as exc:
            db.rollback()
            log.exception("fetch_platform import failed")
            raise HTTPException(status_code=500, detail=f"入库失败: {exc}") from exc

    return {
        "platform": platform,
        "label": cfg["label"],
        "channel": cfg["channel"],
        "records": 0,
        "imported": 0,
        "source": meta.get("source", ""),
        "error": err,
        "hint": err and ("请在 .env 配置对应 API_KEY，或先手动导出后通过「导入 data/ads 目录」入库" if "未配置" in err else None),
    }


@router.get("/ads/platforms")
def platforms():
    """返回可用广告平台清单（前端动态渲染采集面板）。"""
    cfg = __import__("app.config", fromlist=["get_config"]).get_config()
    out = []
    for key, meta in _PLATFORM_REGISTRY.items():
        has_key = False
        hint = ""
        if key == "meta":
            has_key = bool(cfg.meta_ad_library_token or cfg.meta_access_token)
        elif key == "youtube":
            has_key = bool(cfg.youtube_api_key)
        elif key in ("tiktok", "google"):
            has_key = bool(cfg.serper_api_key or cfg.serpapi_api_key)
            hint = "Serper/SERPAPI 代理搜索"
        out.append({
            "platform": key,
            "label": meta["label"],
            "channel": meta["channel"],
            "configured": has_key,
            "hint": hint,
        })
    return out
