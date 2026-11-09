"""平台 Connector 接口（Phase 5–8 · V2.0 §7）：

GET  /api/connectors                 连接器状态（在线 / 离线快照 / 关闭 / 缺凭证）
GET  /api/connectors/quality         按平台的数据质量监控（完整度 / 新鲜度）
GET  /api/connectors/detect?url=     按网址识别平台
POST /api/connectors/{platform}/sync 指定店铺执行同步（复用统一落库链路）

说明：Amazon / eBay / Walmart 无凭证时读取本地快照（CONNECTOR_FEED_DIR/<platform>/），
不会发起未授权 HTML 抓取；Shopify 仍走既有 products.json 在线采集。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import get_config
from app.crawler.connectors import connector_statuses, detect_connector, get_connector
from app.db import get_db
from app.models.competitor import Store
from app.services.connector_sync import sync_platform
from app.services.data_quality import data_quality

router = APIRouter()


class SyncIn(BaseModel):
    store_id: int
    max_products: int = 0


class SyncAllIn(BaseModel):
    max_products: int = 0


@router.get("/connectors")
def list_connectors(store_url: str | None = None):
    cfg = get_config()
    rows = connector_statuses(store_url)
    for row in rows:
        row["crawl_interval_minutes"] = int(
            getattr(cfg, f"crawl_schedule_{row['platform']}_minutes", 0) or 0
        )
    return {"connectors": rows}


@router.get("/connectors/quality")
def quality(stale_hours: int = 48, db: Session = Depends(get_db)):
    """按平台的数据质量监控：缺失价格/标题/关联键、采集新鲜度、质量分。"""
    return data_quality(db, stale_hours=max(1, stale_hours))


@router.post("/connectors/{platform}/verify")
def verify(platform: str):
    """Phase 5 凭证验收：最小真实调用验证凭证有效性。

    eBay 走 OAuth token 获取（不消耗搜索配额）；
    Amazon 走 SearchItems(Keywords=laser, ItemCount=1)（单次最小调用）。
    返回 ok/detail，不回显任何密钥材料。
    """
    import os

    try:
        conn = get_connector(platform)
    except KeyError:
        raise HTTPException(404, f"未知平台：{platform}")
    if not getattr(conn, "requires_credentials", False):
        return {"platform": platform, "ok": True, "detail": "无需凭证（公开通道）"}
    if not conn.credentials_configured():
        missing = [k for k in getattr(conn, "credential_env", ()) if not os.environ.get(k)]
        return {"platform": platform, "ok": False, "detail": f"未配置凭证：{', '.join(missing)}"}
    try:
        if platform == "ebay":
            conn.oauth_token()
            return {"platform": platform, "ok": True, "detail": "OAuth token 获取成功，凭证有效"}
        if platform == "amazon":
            items = conn.search_items("laser", limit=1)
            return {"platform": platform, "ok": True, "detail": f"PA-API 调用成功（返回 {len(items)} 条），凭证有效"}
        return {"platform": platform, "ok": False, "detail": "该平台暂无验收通道"}
    except Exception as exc:  # noqa: BLE001 — 验收需如实透出失败原因（响应不含密钥材料）
        return {"platform": platform, "ok": False, "detail": str(exc)[:300]}


@router.get("/connectors/detect")
def detect(url: str):
    connector = detect_connector(url)
    if connector is None:
        return {"url": url, "platform": None, "detected": False}
    return {"url": url, "platform": connector.platform, "label": connector.label, "detected": True}


@router.post("/connectors/{platform}/sync")
def sync_connector_store(platform: str, body: SyncIn, db: Session = Depends(get_db)):
    try:
        connector = get_connector(platform)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    store = db.get(Store, body.store_id)
    if store is None:
        raise HTTPException(404, "店铺不存在")
    if not connector.enabled:
        raise HTTPException(400, f"{connector.label} 连接器未启用（CONNECTOR_{platform.upper()}_ENABLED=false）")
    try:
        result = connector.sync(db, store, max_products=max(0, int(body.max_products or 0)))
    except Exception as exc:
        db.rollback()
        raise HTTPException(500, f"同步异常: {exc}") from exc
    if result.get("error"):
        raise HTTPException(400, result.get("hint") or result["error"])
    return {"platform": connector.platform, "store_id": store.id, **result}


@router.post("/connectors/{platform}/sync-all")
def sync_all(platform: str, body: SyncAllIn, db: Session = Depends(get_db)):
    """同步该平台下全部店铺（管理面板按钮；单店失败不影响其它店铺）。"""
    try:
        connector = get_connector(platform)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    result = sync_platform(db, connector.platform, max_products=max(0, int(body.max_products or 0)))
    if result.get("error"):
        raise HTTPException(400, result.get("hint") or result["error"])
    return result
