"""平台连接器包（Phase 5–8）：Connector 抽象 + 注册表。"""

from app.crawler.connectors.amazon_connector import AmazonConnector
from app.crawler.connectors.base import Connector, ConnectorStatus, make_normalized
from app.crawler.connectors.ebay_connector import EbayConnector
from app.crawler.connectors.registry import (
    all_connectors,
    connector_statuses,
    detect_connector,
    get_connector,
)
from app.crawler.connectors.shopify_connector import ShopifyConnector
from app.crawler.connectors.walmart_connector import WalmartConnector

__all__ = [
    "AmazonConnector",
    "Connector",
    "ConnectorStatus",
    "EbayConnector",
    "ShopifyConnector",
    "WalmartConnector",
    "all_connectors",
    "connector_statuses",
    "detect_connector",
    "get_connector",
    "make_normalized",
]
