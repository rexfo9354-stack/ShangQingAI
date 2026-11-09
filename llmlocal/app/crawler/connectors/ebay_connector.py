"""eBay Connector（Phase 6）：Browse API 在线（OAuth client_credentials）+ 离线快照降级。"""

from __future__ import annotations

import base64
import logging
from urllib.parse import parse_qs, unquote, urlparse

from app.crawler.connectors._util import first, to_float, to_images, to_tags
from app.crawler.connectors.base import Connector, make_normalized

log = logging.getLogger(__name__)

_API = "https://api.ebay.com"


class EbayConnector(Connector):
    platform = "ebay"
    label = "eBay"
    requires_credentials = True
    live_supported = True
    credential_env = ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET")

    def detect(self, url: str) -> bool:
        host = (url or "").lower().replace("https://", "").replace("http://", "").split("/")[0]
        return "ebay." in host

    # ---------------------------------------------------------------- 在线通道
    def query_from_url(self, store_url: str) -> str:
        """从店铺/搜索 URL 提取检索词：_nkw / q / keyword / 路径 slug。"""
        raw = (store_url or "").strip()
        if not raw.startswith(("http://", "https://")):
            raw = "https://" + raw
        parsed = urlparse(raw)
        qs = parse_qs(parsed.query)
        for key in ("_nkw", "q", "keyword", "keywords"):
            if qs.get(key):
                return qs[key][0].strip()
        skip = {"sch", "str", "itm", "i.html", "usr", "b"}
        segments = [s for s in parsed.path.split("/") if s and s.lower() not in skip]
        if segments:
            return unquote(segments[-1]).replace("-", " ").strip()
        return ""

    def oauth_token(self) -> str:
        import os

        cid, secret = os.environ["EBAY_CLIENT_ID"], os.environ["EBAY_CLIENT_SECRET"]
        basic = base64.b64encode(f"{cid}:{secret}".encode()).decode()
        data = self.http_json(
            "POST", f"{_API}/identity/v1/oauth2/token",
            form={"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"},
            headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
        )
        token = str(data.get("access_token") or "")
        if not token:
            raise ValueError("eBay OAuth 未返回 access_token")
        return token

    def browse_items(self, query: str, *, limit: int = 0) -> list[dict]:
        token = self.oauth_token()
        data = self.http_json(
            "GET", f"{_API}/buy/browse/v1/item_summary/search",
            params={"q": query, "limit": min(limit or 50, 100)},
            headers={
                "Authorization": f"Bearer {token}",
                "X-EBAY-C-MARKETPLACE-ID": self.cfg.connector_ebay_marketplace_id,
            },
        )
        items = data.get("itemSummaries") or []
        return items if not limit else items[:limit]

    def fetch_items(self, store_url: str, *, limit: int = 0) -> list[dict]:
        if not (self.credentials_configured() and self.query_from_url(store_url)):
            return super().fetch_items(store_url, limit=limit)
        try:
            raw = self.browse_items(self.query_from_url(store_url), limit=limit)
            out = []
            for item in raw:
                try:
                    out.append(self.item_to_normalized(item, base="", currency="USD"))
                except Exception as exc:
                    log.debug("eBay 在线条目解析失败: %s", exc)
            if out:
                return out
            log.warning("eBay Browse API 返回空结果，降级离线快照")
        except Exception as exc:
            log.warning("eBay Browse API 失败，降级离线快照：%s", exc)
        return super().fetch_items(store_url, limit=limit)

    # ---------------------------------------------------------------- 归一化
    def item_to_normalized(self, item: dict, *, base: str, currency: str) -> dict:
        ext = str(first(item, "itemId", "item_id", "legacyItemId", "id", default=""))
        if not ext:
            raise ValueError("缺少 itemId")
        price = to_float(first(item, "price", "price_value", "currentPrice", "convertedPrice"))
        if price is None:
            raise ValueError(f"商品 {ext} 缺少价格")
        compare = to_float(first(item, "was_price", "wasPrice", "list_price", "originalPrice", "listPrice"))
        title = str(first(item, "title", "name", default=ext))
        url = first(item, "itemWebUrl", "url", "link", default="")
        if not url:
            url = f"{base.rstrip('/')}/itm/{ext}" if base else f"https://www.ebay.com/itm/{ext}"
        currency = str(first(item, "currency", default=currency) or currency)
        if isinstance(item.get("price"), dict):
            currency = str(item["price"].get("currency") or currency)

        seller = first(item, "seller", "sellerName", default="")
        if isinstance(seller, dict):
            seller = seller.get("username") or seller.get("sellerName") or ""
        images = to_images(item.get("image"), item.get("images"), item.get("additionalImages"))
        return make_normalized(
            external_id=ext,
            title=title,
            price=price,
            currency=currency,
            url=str(url),
            description=str(first(item, "description", "shortDescription", "subtitle", default=""))[:4000],
            vendor=str(seller or first(item, "brand", default="")),
            product_type=str(first(item, "category", "categoryPath", "categoryName", default="")),
            compare_at_price=compare,
            images=images,
            tags=to_tags(first(item, "tags", "keywords", default=[])),
            updated_at=first(item, "updated_at", "itemEndDate"),
        )
