"""Amazon Connector（Phase 5）：PA-API v5（SigV4）在线 + 离线快照降级。"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote, urlparse

from app.crawler.connectors._util import first, to_float, to_images, to_tags
from app.crawler.connectors.base import Connector, make_normalized

log = logging.getLogger(__name__)

_SERVICE = "ProductAdvertisingAPI"
_TARGET = "com.amazon.paapi5.v1.ProductAdvertisingAPIv1.SearchItems"
_CONTENT_TYPE = "application/json; charset=utf-8"
_CONTENT_ENCODING = "amz-1.0"
_RESOURCES = [
    "ItemInfo.Title",
    "ItemInfo.ByLineInfo",
    "ItemInfo.Classifications",
    "Images.Primary.Large",
    "Offers.Listings.Price",
    "Offers.Listings.SavingBasis",
]


class AmazonConnector(Connector):
    platform = "amazon"
    label = "Amazon"
    requires_credentials = True
    live_supported = True
    credential_env = ("AMAZON_PAAPI_ACCESS_KEY", "AMAZON_PAAPI_SECRET_KEY", "AMAZON_PARTNER_TAG")

    def detect(self, url: str) -> bool:
        host = (url or "").lower().replace("https://", "").replace("http://", "").split("/")[0]
        return "amazon." in host

    # ---------------------------------------------------------------- 在线通道
    def query_from_url(self, store_url: str) -> str:
        raw = (store_url or "").strip()
        if not raw.startswith(("http://", "https://")):
            raw = "https://" + raw
        parsed = urlparse(raw)
        qs = parse_qs(parsed.query)
        for key in ("k", "keywords", "q"):
            if qs.get(key):
                return qs[key][0].strip()
        segments = [s for s in parsed.path.split("/") if s]
        for i, seg in enumerate(segments):
            if seg.lower() in ("stores", "s") and i + 1 < len(segments):
                return unquote(segments[i + 1]).replace("-", " ").strip()
        for seg in reversed(segments):
            if not seg.isdigit() and seg.lower() not in ("dp", "gp", "product"):
                return unquote(seg).replace("-", " ").strip()
        return ""

    def marketplace(self) -> str:
        host = self.cfg.connector_amazon_paapi_host
        return host.replace("webservices.", "", 1) if host.startswith("webservices.") else "www.amazon.com"

    def _sign(self, payload: str, amz_date: str) -> dict[str, str]:
        """PA-API v5 的 AWS SigV4 请求头（service=ProductAdvertisingAPI）。"""
        access = os.environ["AMAZON_PAAPI_ACCESS_KEY"]
        secret = os.environ["AMAZON_PAAPI_SECRET_KEY"]
        region = self.cfg.connector_amazon_paapi_region
        host = self.cfg.connector_amazon_paapi_host
        path = "/paapi5/searchitems"
        payload_hash = hashlib.sha256(payload.encode()).hexdigest()

        canonical_headers = (
            f"content-encoding:{_CONTENT_ENCODING}\n"
            f"content-type:{_CONTENT_TYPE}\n"
            f"host:{host}\n"
            f"x-amz-date:{amz_date}\n"
            f"x-amz-target:{_TARGET}\n"
        )
        signed_headers = "content-encoding;content-type;host;x-amz-date;x-amz-target"
        canonical_request = (
            f"POST\n{path}\n\n{canonical_headers}\n{signed_headers}\n{payload_hash}"
        )
        date_stamp = amz_date[:8]
        scope = f"{date_stamp}/{region}/{_SERVICE}/aws4_request"
        string_to_sign = (
            "AWS4-HMAC-SHA256\n"
            f"{amz_date}\n{scope}\n"
            f"{hashlib.sha256(canonical_request.encode()).hexdigest()}"
        )

        def _hmac(key: bytes, msg: str) -> bytes:
            return hmac.new(key, msg.encode(), hashlib.sha256).digest()

        key = _hmac(("AWS4" + secret).encode(), date_stamp)
        key = _hmac(key, region)
        key = _hmac(key, _SERVICE)
        key = _hmac(key, "aws4_request")
        signature = hmac.new(key, string_to_sign.encode(), hashlib.sha256).hexdigest()

        return {
            "content-encoding": _CONTENT_ENCODING,
            "content-type": _CONTENT_TYPE,
            "x-amz-date": amz_date,
            "x-amz-target": _TARGET,
            "Authorization": (
                f"AWS4-HMAC-SHA256 Credential={access}/{scope}, "
                f"SignedHeaders={signed_headers}, Signature={signature}"
            ),
        }

    def search_items(self, query: str, *, limit: int = 0) -> list[dict]:
        body = {
            "Keywords": query,
            "SearchIndex": self.cfg.connector_amazon_paapi_search_index,
            "ItemCount": min(limit or 10, 10),
            "PartnerTag": os.environ["AMAZON_PARTNER_TAG"],
            "PartnerType": "Associates",
            "Marketplace": self.marketplace(),
            "Resources": _RESOURCES,
        }
        payload = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
        amz_date = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        headers = self._sign(payload, amz_date)
        data = self.http_json(
            "POST", f"https://{self.cfg.connector_amazon_paapi_host}/paapi5/searchitems",
            headers=headers,
            raw_body=payload,
        )
        items = ((data.get("SearchResult") or {}).get("Items")) or []
        return items if not limit else items[:limit]

    def fetch_items(self, store_url: str, *, limit: int = 0) -> list[dict]:
        query = self.query_from_url(store_url)
        if not (self.credentials_configured() and query):
            return super().fetch_items(store_url, limit=limit)
        try:
            raw = self.search_items(query, limit=limit)
            out = [self._paapi_item_to_normalized(i) for i in raw]
            out = [x for x in out if x]
            if out:
                return out
            log.warning("Amazon PA-API 返回空结果，降级离线快照")
        except Exception as exc:
            log.warning("Amazon PA-API 失败，降级离线快照：%s", exc)
        return super().fetch_items(store_url, limit=limit)

    # ---------------------------------------------------------------- 归一化
    def _paapi_item_to_normalized(self, item: dict) -> dict | None:
        asin = str(item.get("ASIN") or "")
        if not asin:
            return None
        info = item.get("ItemInfo") or {}
        title = ((info.get("Title") or {}).get("DisplayValue")) or asin
        brand = ((info.get("ByLineInfo") or {}).get("Brand") or {}).get("DisplayValue") or \
            ((info.get("ByLineInfo") or {}).get("Manufacturer") or {}).get("DisplayValue") or ""
        ptype = ((info.get("Classifications") or {}).get("ProductGroup") or {}).get("DisplayValue") or ""
        images = to_images((((item.get("Images") or {}).get("Primary") or {}).get("Large") or {}).get("URL"))

        listing = ((item.get("Offers") or {}).get("Listings") or [{}])[0]
        price = to_float((listing.get("Price") or {}).get("Amount"))
        if price is None:
            return None
        compare = to_float((listing.get("SavingBasis") or {}).get("Amount"))
        currency = (listing.get("Price") or {}).get("Currency") or "USD"
        return make_normalized(
            external_id=asin,
            title=str(title),
            price=price,
            currency=currency,
            url=str(item.get("DetailPageURL") or f"https://www.amazon.com/dp/{asin}"),
            vendor=str(brand),
            product_type=str(ptype),
            compare_at_price=compare,
            images=images,
        )

    def item_to_normalized(self, item: dict, *, base: str, currency: str) -> dict:
        """离线快照字段归一化（ASIN / price / list_price / brand ...）。"""
        ext = str(first(item, "asin", "ASIN", "item_id", "itemId", "id", default=""))
        if not ext:
            raise ValueError("缺少 ASIN")
        price = to_float(first(item, "price", "sale_price", "salePrice", "buyBoxPrice", "current_price"))
        if price is None:
            raise ValueError(f"ASIN {ext} 缺少价格")
        compare = to_float(first(item, "list_price", "listPrice", "was_price", "msrp", "strike_price"))
        title = str(first(item, "title", "name", "itemName", default=ext))
        desc = first(item, "description", "feature_bullets", "features", "bullet_points", default="")
        if isinstance(desc, list):
            desc = "\n".join(str(d) for d in desc)
        url = first(item, "url", "detailPageURL", "link", "itemUrl", default="")
        if not url:
            url = f"{base.rstrip('/')}/dp/{ext}" if base else f"https://www.amazon.com/dp/{ext}"
        images = to_images(
            item.get("images"), item.get("image"), item.get("imageUrl"), item.get("mainImage"),
        )
        return make_normalized(
            external_id=ext,
            title=title,
            price=price,
            currency=str(first(item, "currency", default=currency) or currency),
            url=str(url),
            description=str(desc)[:4000],
            vendor=str(first(item, "brand", "vendor", "seller", "manufacturer", default="")),
            product_type=str(first(item, "category", "product_type", "productType", "categoryName", default="")),
            compare_at_price=compare,
            images=images,
            tags=to_tags(first(item, "tags", "keywords", default=[])),
            created_at=first(item, "created_at", "release_date"),
            updated_at=first(item, "updated_at"),
        )
