"""平台维度同步编排（Phase 5–8）：调度器与 Connector API 共用同一套逻辑。

- `stores_for_platform`：按竞品 platform 归类店铺（未知平台归入 Shopify，保持旧行为）；
- `sync_platform`：逐店铺执行统一落库，单店失败不影响其它店铺。
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.competitor import Competitor, Store

log = logging.getLogger(__name__)

PLATFORMS = ("shopify", "amazon", "ebay", "walmart")
_NON_SHOPIFY = {"amazon", "ebay", "walmart"}


def stores_for_platform(session: Session, platform: str) -> list[Store]:
    rows = session.scalars(
        select(Store).join(Competitor, Store.competitor_id == Competitor.id)
    ).all()
    if platform == "shopify":
        return [s for s in rows if ((s.competitor.platform or "").lower() not in _NON_SHOPIFY)]
    return [s for s in rows if (s.competitor.platform or "").lower() == platform]


def sync_store(session: Session, store: Store, platform: str, *, max_products: int = 0) -> dict[str, Any]:
    if platform == "shopify":
        from app.crawler.shopify import crawl_shopify_store

        return crawl_shopify_store(session, store, max_products=max_products)
    from app.crawler.connectors import get_connector

    return get_connector(platform).sync(session, store, max_products=max_products)


def sync_platform(session: Session, platform: str, *, max_products: int = 0) -> dict[str, Any]:
    """同步某平台下全部店铺；未启用连接器时返回结构化原因。"""
    from app.crawler.connectors import get_connector

    connector = get_connector(platform)
    out: dict[str, Any] = {
        "platform": platform,
        "enabled": connector.enabled,
        "stores": 0,
        "upserted": 0,
        "failed": 0,
        "ok": False,
        "results": [],
    }
    if not connector.enabled:
        out.update({"error": "connector_disabled", "hint": f"{connector.label} 连接器已关闭"})
        return out

    stores = stores_for_platform(session, platform)
    out["stores"] = len(stores)
    for store in stores:
        try:
            result = sync_store(session, store, platform, max_products=max_products)
        except Exception as exc:
            session.rollback()
            log.exception("%s 店铺同步失败 %s: %s", platform, store.url, exc)
            out["failed"] += 1
            out["results"].append({"store_id": store.id, "url": store.url, "ok": False, "error": str(exc)})
            continue
        upserted = int(result.get("upserted") or 0)
        out["upserted"] += upserted
        out["failed"] += int(result.get("failed") or 0)
        out["results"].append({
            "store_id": store.id,
            "url": store.url,
            "ok": bool(upserted),
            "upserted": upserted,
            "error": result.get("error"),
            "hint": result.get("hint"),
        })
        if result.get("hint") and not upserted:
            out.setdefault("hint", result["hint"])
    out["ok"] = out["upserted"] > 0
    return out
