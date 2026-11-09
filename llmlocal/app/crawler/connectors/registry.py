"""Connector 注册表：Shopify → Amazon → eBay → Walmart（V2.0 Phase 5–8 接入顺序）。"""

from __future__ import annotations

from app.crawler.connectors.amazon_connector import AmazonConnector
from app.crawler.connectors.base import Connector
from app.crawler.connectors.ebay_connector import EbayConnector
from app.crawler.connectors.shopify_connector import ShopifyConnector
from app.crawler.connectors.walmart_connector import WalmartConnector

_CONNECTORS: tuple[Connector, ...] = (
    ShopifyConnector(),
    AmazonConnector(),
    EbayConnector(),
    WalmartConnector(),
)


def all_connectors() -> list[Connector]:
    return list(_CONNECTORS)


def get_connector(platform: str) -> Connector:
    key = (platform or "").strip().lower()
    for c in _CONNECTORS:
        if c.platform == key:
            return c
    raise ValueError(f"未知平台 {platform}，可选 {[c.platform for c in _CONNECTORS]}")


def detect_connector(url: str) -> Connector | None:
    """按 URL 识别平台（Shopify 兜底做过 HTTP 探测，放最后）。"""
    for c in _CONNECTORS:
        if c.platform != "shopify" and c.detect(url):
            return c
    return _CONNECTORS[0] if _CONNECTORS[0].detect(url) else None


def connector_statuses(store_url: str | None = None) -> list[dict]:
    return [c.status(store_url).as_dict() for c in _CONNECTORS]
