"""Shopify products.json 被 Cloudflare 限流时的价格兜底通道。

背景：部分店铺/出口 IP 对 `/products.json` 返回 429 `local_rate_limited`，但以下通道仍可用：
1. `GET /search/suggest.json?q=<handle>` —— 官方预测搜索接口，返回 JSON（price / compare_at_price / available）；
2. `GET /products/<handle>` —— 商品页 HTML 内嵌 JSON-LD `Product.offers`。
本模块按 handle 逐商品取价，更新 Product 并写 ProductSnapshot（与常规同步同语义），
使价格监测在 JSON 端被封时仍有数据；覆盖率受单轮上限约束，状态如实标注来源。
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_config
from app.crawler.client import make_client
from app.crawler.shopify import _maybe_write_snapshot
from app.models.competitor import Store
from app.models.product import PriceEvent, Product

log = logging.getLogger(__name__)

_LD_RE = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)
_IN_STOCK = {"instock", "in_stock", "limitedavailability", "onlineonly"}


def _to_price(value: Any) -> float | None:
    try:
        price = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return price if price > 0 else None


def _iter_products(node: Any) -> Iterator[dict]:
    """递归遍历 JSON-LD 节点，产出 @type 含 Product 的对象。"""
    if isinstance(node, list):
        for item in node:
            yield from _iter_products(item)
        return
    if not isinstance(node, dict):
        return
    types = node.get("@type")
    names = types if isinstance(types, list) else [types]
    if any(str(n).lower() == "product" for n in names):
        yield node
        return
    for key in ("@graph", "mainEntity", "itemListElement", "item", "hasVariant"):
        if key in node:
            yield from _iter_products(node[key])


def _offer_values(offer: Any) -> list[dict]:
    if isinstance(offer, list):
        return [o for o in offer if isinstance(o, dict)]
    return [offer] if isinstance(offer, dict) else []


def parse_product_offer(html: str) -> dict[str, Any] | None:
    """第二层兜底：从商品页 HTML 的 JSON-LD 解析最低可售价格。"""
    prices: list[float] = []
    currency = ""
    available = False
    for block in _LD_RE.findall(html or ""):
        try:
            data = json.loads(html_lib.unescape(block.strip()))
        except json.JSONDecodeError:
            continue
        for product in _iter_products(data):
            for offer in _offer_values(product.get("offers")):
                price = _to_price(offer.get("price") or offer.get("lowPrice"))
                if price is None:
                    continue
                prices.append(price)
                currency = str(offer.get("priceCurrency") or "") or currency
                availability = str(offer.get("availability") or "").rsplit("/", 1)[-1].lower()
                if availability in _IN_STOCK:
                    available = True
    if not prices:
        return None
    return {"price": min(prices), "available": available, "currency": currency or "USD"}


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


def _from_suggest_payload(payload: dict, handle: str, title: str) -> dict[str, Any] | None:
    """在 suggest 结果中定位同一商品。

    匹配优先级：handle 全等 → 父子规格 handle（本地 handle 以结果为前缀）→ 归一化标题。
    父子/标题匹配仅在价格区间唯一（price_min == price_max）时采用，避免把父商品最低价
    错写到具体规格上造成假降价。
    """
    try:
        products = payload["resources"]["results"]["products"] or []
    except (KeyError, TypeError):
        return None
    target = (handle or "").strip().lower()

    def _price_of(match: dict) -> float | None:
        return _to_price(match.get("price")) or _to_price(match.get("price_min"))

    def _range_is_unique(match: dict) -> bool:
        lo = _to_price(match.get("price_min")) or _price_of(match)
        hi = _to_price(match.get("price_max")) or lo
        return lo is not None and lo == hi

    def _offer(match: dict) -> dict[str, Any] | None:
        price = _price_of(match)
        if price is None:
            return None
        return {
            "price": price,
            "compare_at_price": _to_price(match.get("compare_at_price_min"))
            or _to_price(match.get("compare_at_price")),
            "available": bool(match.get("available")),
            "currency": str(match.get("price_currency") or match.get("currency") or "USD"),
            "method": "suggest",
        }

    exact = next((p for p in products if str(p.get("handle") or "").lower() == target), None)
    if exact is not None:
        return _offer(exact)

    # 父子规格：本地 handle 常为 "<父 handle>-<颜色/材质>"，取最长前缀结果
    parents = [
        p for p in products
        if target and target.startswith(f"{str(p.get('handle') or '').lower()}-")
    ]
    if parents:
        best = max(parents, key=lambda p: len(str(p.get("handle") or "")))
        return _offer(best) if _range_is_unique(best) else None

    if title:
        wanted = _norm(title.replace("<parent>", ""))
        by_title = next(
            (p for p in products if _norm(str(p.get("title") or "").replace("<parent>", "")) == wanted),
            None,
        )
        if by_title is not None:
            return _offer(by_title) if _range_is_unique(by_title) else None
    return None


def fetch_offer_via_suggest(base: str, handle: str, title: str = "", client=None) -> dict[str, Any] | None:
    """第一层兜底：官方预测搜索接口（体积小、通常不受 products.json 规则影响）。

    优先用商品标题检索（召回更好），未命中且 handle 不同时再用 handle 补一次。
    """
    root = (base or "").strip().rstrip("/")
    if not root or not (handle or title):
        return None
    owns = client is None
    client = client or make_client()
    queries = [q for q in (title, handle) if q]
    deduped: list[str] = []
    for q in queries:
        if q not in deduped:
            deduped.append(q)
    try:
        for query in deduped:
            try:
                resp = client.get(
                    f"{root}/search/suggest.json",
                    params={"q": query, "resources[type]": "product", "resources[limit]": 10},
                )
            except Exception as exc:
                log.debug("suggest 兜底失败 %s/%s: %s", root, query, exc)
                continue
            if resp.status_code != 200:
                log.debug("suggest 兜底跳过 %s/%s：HTTP %s", root, query, resp.status_code)
                continue
            offer = _from_suggest_payload(resp.json(), handle, title)
            if offer:
                return offer
        return None
    finally:
        if owns:
            client.close()


def fetch_offer_via_html(base: str, handle: str, client=None) -> dict[str, Any] | None:
    """第二层兜底：商品页 HTML 的 JSON-LD。"""
    root = (base or "").strip().rstrip("/")
    if not root or not handle:
        return None
    owns = client is None
    client = client or make_client()
    try:
        resp = client.get(f"{root}/products/{handle}")
        if resp.status_code != 200:
            log.debug("HTML 兜底跳过 %s/%s：HTTP %s", root, handle, resp.status_code)
            return None
        offer = parse_product_offer(resp.text)
        if offer:
            offer["method"] = "html"
        return offer
    except Exception as exc:
        log.debug("HTML 兜底请求失败 %s/%s: %s", root, handle, exc)
        return None
    finally:
        if owns:
            client.close()


def fetch_fallback_offer(base: str, handle: str, title: str = "", client=None) -> dict[str, Any] | None:
    """按优先级尝试 suggest → html，返回首个成功结果。"""
    return fetch_offer_via_suggest(base, handle, title, client=client) or fetch_offer_via_html(
        base, handle, client=client
    )


def sync_store_prices_via_fallback(session: Session, store: Store, limit: int = 20) -> dict[str, Any]:
    """按 handle 逐个走兜底通道更新价格（单轮最多 limit 个商品）。"""
    cfg = get_config()
    counts: dict[str, Any] = {
        "checked": 0,
        "synced": 0,
        "failed": 0,
        "by_suggest": 0,
        "by_html": 0,
        "source": "fallback",
    }
    if limit <= 0:
        counts["reason"] = "limit_disabled"
        return counts
    products = session.scalars(
        select(Product)
        .where(Product.store_id == store.id, Product.handle != "", Product.status == "active")
        .order_by(Product.last_seen.asc())
        .limit(limit)
    ).all()
    if not products:
        counts["reason"] = "no_products"
        return counts

    now = datetime.now(timezone.utc)
    delay = max(0.0, float(cfg.crawler_page_delay_seconds))
    client = make_client()
    try:
        for idx, prod in enumerate(products):
            if idx and delay:
                time.sleep(delay)
            counts["checked"] += 1
            offer = fetch_fallback_offer(store.url or "", prod.handle, prod.title or "", client=client)
            if offer is None:
                counts["failed"] += 1
                continue
            try:
                price = float(offer["price"])
                compare = offer.get("compare_at_price")
                # 兜底通道缺 compare_at_price 时保留库内原值，避免把划线价抹成空
                compare_at = compare if compare is not None else prod.compare_at_price
                changed = abs(float(prod.price or 0) - price) > 0.004
                prod.price = price
                prod.compare_at_price = compare_at
                prod.currency = offer.get("currency") or prod.currency or "USD"
                prod.last_seen = now
                if changed:
                    session.add(PriceEvent(
                        product_id=prod.id,
                        price=price,
                        compare_at_price=compare_at,
                        currency=prod.currency,
                        observed_at=now,
                    ))
                raw = {
                    "price": price,
                    "compare_at_price": compare_at,
                    "variants": [{"available": bool(offer.get("available"))}],
                }
                _maybe_write_snapshot(session, prod, raw, now)
                counts["synced"] += 1
                counts["by_suggest" if offer.get("method") == "suggest" else "by_html"] += 1
            except Exception as exc:
                counts["failed"] += 1
                log.debug("兜底落库失败 pid=%s: %s", prod.id, exc)
        session.flush()
    finally:
        client.close()
    return counts
