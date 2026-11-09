"""Walmart Connector（Phase 5–8）：Affiliate API 在线 + 离线快照降级。

在线通道使用 Walmart Affiliate API：
- token：POST /api-proxy/service/affil/product/v2/token（Basic: consumer_id:private_key）
- 搜索：GET  /api-proxy/service/affil/product/v2/search（WM_SEC.ACCESS_TOKEN）
无凭证 / 无检索词 / 调用失败时统一降级到本地快照，不在 Walmart 页面做未授权抓取。
"""

from __future__ import annotations

import logging
import time
import uuid
from urllib.parse import parse_qs, unquote, urlparse

from app.crawler.connectors._util import first, to_float, to_images, to_tags
from app.crawler.connectors.base import Connector, make_normalized

log = logging.getLogger(__name__)

_API = "https://developer.api.walmart.com/api-proxy/service/affil/product/v2"


class WalmartConnector(Connector):
    platform = "walmart"
    label = "Walmart"
    requires_credentials = True
    live_supported = True
    credential_env = ("WALMART_CONSUMER_ID", "WALMART_PRIVATE_KEY")
    docs_url = "https://developer.walmart.com/api/us/marketplace"

    def __init__(self) -> None:
        self._token = ""
        self._token_expires_at = 0.0

    def detect(self, url: str) -> bool:
        host = (url or "").lower().replace("https://", "").replace("http://", "").split("/")[0]
        return "walmart." in host

    # ---------------------------------------------------------------- 在线通道
    def query_from_url(self, store_url: str) -> str:
        """从搜索/类目/商品 URL 提取检索词：q / query / keyword / 路径 slug。"""
        raw = (store_url or "").strip()
        if not raw.startswith(("http://", "https://")):
            raw = "https://" + raw
        parsed = urlparse(raw)
        qs = parse_qs(parsed.query)
        for key in ("q", "query", "keyword", "keywords"):
            if qs.get(key):
                return qs[key][0].strip()
        segments = [s for s in parsed.path.split("/") if s and s.lower() not in ("browse", "cp", "ip")]
        if segments:
            return unquote(segments[-1]).replace("-", " ").replace("_", " ").strip()
        return ""

    def access_token(self) -> str:
        import os

        if self._token and time.time() < self._token_expires_at:
            return self._token
        cid, secret = os.environ["WALMART_CONSUMER_ID"], os.environ["WALMART_PRIVATE_KEY"]
        data = self.http_json(
            "POST", f"{_API}/token",
            auth=(cid, secret),
            headers={
                "WM_SVC.NAME": "Walmart Marketplace",
                "WM_QOS.CORRELATION_ID": uuid.uuid4().hex,
                "Accept": "application/json",
            },
        )
        token = str(data.get("access_token") or "")
        if not token:
            raise ValueError("Walmart Affiliate 未返回 access_token")
        self._token = token
        self._token_expires_at = time.time() + max(60, int(data.get("expires_in") or 900) - 60)
        return token

    def search_items(self, query: str, *, limit: int = 0) -> list[dict]:
        data = self.http_json(
            "GET", f"{_API}/search",
            params={"query": query, "numItems": min(limit or 20, 25), "format": "json"},
            headers={
                "WM_SEC.ACCESS_TOKEN": self.access_token(),
                "WM_QOS.CORRELATION_ID": uuid.uuid4().hex,
                "Accept": "application/json",
            },
        )
        items = data.get("items") or []
        return items if not limit else items[:limit]

    def fetch_items(self, store_url: str, *, limit: int = 0) -> list[dict]:
        query = self.query_from_url(store_url)
        if not (self.credentials_configured() and query):
            return super().fetch_items(store_url, limit=limit)
        try:
            raw = self.search_items(query, limit=limit)
            out = []
            for item in raw:
                try:
                    out.append(self.item_to_normalized(item, base="", currency="USD"))
                except Exception as exc:
                    log.debug("Walmart 在线条目解析失败: %s", exc)
            if out:
                return out
            log.warning("Walmart Affiliate 返回空结果，降级离线快照")
        except Exception as exc:
            log.warning("Walmart Affiliate 失败，降级离线快照：%s", exc)
        return super().fetch_items(store_url, limit=limit)

    def item_to_normalized(self, item: dict, *, base: str, currency: str) -> dict:
        ext = str(first(item, "item_id", "itemId", "sku", "id", "upc", default=""))
        if not ext:
            raise ValueError("缺少 item_id / sku")
        price = to_float(first(item, "salePrice", "sale_price", "price", "currentPrice"))
        if price is None:
            raise ValueError(f"商品 {ext} 缺少价格")
        compare = to_float(first(item, "msrp", "list_price", "listPrice", "was_price"))
        title = str(first(item, "name", "title", "productName", default=ext))
        url = first(item, "url", "productUrl", "link", default="")
        if not url:
            url = f"{base.rstrip('/')}/ip/{ext}" if base else f"https://www.walmart.com/ip/{ext}"
        images = to_images(item.get("image"), item.get("images"), item.get("thumbnailImage"))
        return make_normalized(
            external_id=ext,
            title=title,
            price=price,
            currency=str(first(item, "currency", default=currency) or currency),
            url=str(url),
            description=str(first(item, "description", "shortDescription", "longDescription", default=""))[:4000],
            vendor=str(first(item, "brand", "brandName", "seller", "sellerName", default="")),
            product_type=str(first(item, "category", "categoryName", "productType", default="")),
            compare_at_price=compare,
            images=images,
            tags=to_tags(first(item, "tags", "keywords", default=[])),
            updated_at=first(item, "updated_at"),
        )
