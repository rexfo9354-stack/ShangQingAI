"""Shopify Connector：包装既有 products.json 全店采集（在线，行为与 Phase 0–4 一致）。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.crawler.connectors.base import Connector


class ShopifyConnector(Connector):
    platform = "shopify"
    label = "Shopify"
    live_supported = True

    def detect(self, url: str) -> bool:
        from app.crawler.shopify import is_shopify, resolve_shopify_store_url

        raw = (url or "").strip()
        if not raw:
            return False
        root = resolve_shopify_store_url(raw)
        return bool(is_shopify(root)[0])

    def resolve_url(self, url: str) -> str:
        from app.crawler.shopify import resolve_shopify_store_url

        return resolve_shopify_store_url(url)

    def fetch_items(self, store_url: str, *, limit: int = 0) -> list[dict]:
        from app.crawler.shopify import fetch_products_json_resolved
        from app.processors.normalize import normalize_product

        raw_list, base = fetch_products_json_resolved(store_url)
        if limit and limit > 0:
            raw_list = raw_list[:limit]
        return [normalize_product(raw, base, "USD") for raw in raw_list]

    def status(self, store_url: str | None = None):
        st = super().status(store_url)
        if st.status == "feed_missing":
            st.status = "live"
            st.note = "在线 products.json 采集（无需凭证）"
        return st

    def sync(self, session: Session, store: Any, *, max_products: int = 0, **kwargs: Any) -> dict:
        from app.crawler.shopify import crawl_shopify_store

        if not self.enabled:
            return {"platform": self.platform, "ok": False, "error": "connector_disabled",
                    "hint": "Shopify 连接器已关闭（CONNECTOR_SHOPIFY_ENABLED=false）"}
        counts = crawl_shopify_store(session, store, max_products=max_products, **kwargs)
        counts["platform"] = self.platform
        counts["ok"] = counts.get("upserted", 0) > 0
        return counts
