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
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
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


def _suggest_title(payload: dict, handle: str) -> str:
    """从 suggest 结果取匹配商品的标题（去掉 `<parent>` 标记）。"""
    try:
        products = payload["resources"]["results"]["products"] or []
    except (KeyError, TypeError):
        return ""
    target = (handle or "").strip().lower()
    for p in products:
        if str(p.get("handle") or "").lower() == target:
            return str(p.get("title") or "").replace("<parent>", "").strip()
    for p in products:
        parent = str(p.get("handle") or "").lower()
        if parent and target.startswith(f"{parent}-"):
            return str(p.get("title") or "").replace("<parent>", "").strip()
    return ""


_HANDLE_RE = re.compile(r"/products/([A-Za-z0-9][A-Za-z0-9_\-]*)")


def _handles_from_xml(text: str) -> list[str]:
    return _HANDLE_RE.findall(text or "")


def _host_variants(root: str) -> list[str]:
    """www 与 apex 互相兜底：部分店铺只在其一上响应 sitemap。"""
    out = [root]
    try:
        parsed = urlparse(root)
        host = parsed.hostname or ""
        if host.startswith("www."):
            alt = f"{parsed.scheme}://{host[4:]}"
        elif host:
            alt = f"{parsed.scheme}://www.{host}"
        else:
            return out
        if alt and alt not in out:
            out.append(alt)
    except Exception:
        pass
    return out


def fetch_sitemap_handles(base: str, client=None, max_pages: int = 3) -> list[str]:
    """枚举 Shopify 商品 handle：sitemap 索引 → 商品 sitemap → collections/all HTML。

    直接访问 `/sitemap_products_1.xml` 会返回 400，必须先读 `/sitemap.xml` 索引里带
    `from/to` 参数的真实地址；索引也不可用时退回 `/collections/all` 页面链接。
    """
    root = (base or "").strip().rstrip("/")
    if not root:
        return []
    owns = client is None
    client = client or make_client()
    try:
        for candidate in _host_variants(root):
            out = _handles_for_root(candidate, client, max_pages)
            if out:
                return out
        return []
    finally:
        if owns:
            client.close()


def _handles_for_root(root: str, client, max_pages: int) -> list[str]:
    out: list[str] = []
    try:
        index = client.get(f"{root}/sitemap.xml")
    except Exception as exc:
        log.debug("sitemap 索引失败 %s: %s", root, exc)
        index = None
    if index is not None and index.status_code == 200:
        locs = [
            html_lib.unescape(u).strip()
            for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", index.text or "")
        ]
        product_maps = [u for u in locs if "sitemap_products" in u][: max(1, max_pages)]
        for url in product_maps:
            try:
                resp = client.get(url)
            except Exception:
                continue
            if resp.status_code != 200:
                continue
            for handle in _handles_from_xml(resp.text):
                if handle not in out:
                    out.append(handle)
    if not out:
        try:
            page = client.get(f"{root}/collections/all")
        except Exception:
            page = None
        if page is not None and page.status_code == 200:
            for handle in _handles_from_xml(page.text):
                if handle not in out:
                    out.append(handle)
    return out


def seed_catalog_via_fallback(session: Session, store: Store, limit: int = 20) -> dict[str, Any]:
    """空店铺兜底建档：sitemap 枚举 handle → suggest 取价与标题 → 建 Product。

    products.json 被 429 且店内尚无商品时使用；external_id 记为 `handle:<handle>`，
    后续恢复 JSON 采集时由 upsert_product 按 handle 复用这条记录并纠正 external_id。
    """
    counts: dict[str, Any] = {
        "handles": 0,
        "checked": 0,
        "created": 0,
        "failed": 0,
        "source": "sitemap",
    }
    if limit <= 0:
        counts["reason"] = "limit_disabled"
        return counts
    root = (store.url or "").strip().rstrip("/")
    client = make_client()
    try:
        handles = fetch_sitemap_handles(root, client=client)
        counts["handles"] = len(handles)
        if not handles:
            counts["reason"] = "no_sitemap"
            return counts
        known = set(
            session.scalars(
                select(Product.handle).where(Product.store_id == store.id)
            ).all()
        )
        # 结束只读事务：否则网络抓取期间别处提交后，后续 INSERT 会因快照过期立刻 locked
        session.rollback()
        todo = [h for h in handles if h not in known][:limit]
        if not todo:
            counts["reason"] = "no_new"
            return counts

        now = datetime.now(timezone.utc)
        for handle in todo:
            counts["checked"] += 1
            payload = None
            try:
                resp = client.get(
                    f"{root}/search/suggest.json",
                    params={"q": handle, "resources[type]": "product", "resources[limit]": 10},
                )
                if resp.status_code == 200:
                    payload = resp.json()
            except Exception as exc:
                log.debug("兜底建档 suggest 失败 %s/%s: %s", root, handle, exc)
            offer = _from_suggest_payload(payload, handle, "") if payload else None
            if offer is None:
                offer = fetch_offer_via_html(root, handle, client=client)
            if offer is None:
                counts["failed"] += 1
                continue
            title = _suggest_title(payload, handle) if payload else ""
            price = float(offer["price"])
            compare = offer.get("compare_at_price")
            currency = offer.get("currency") or store.currency or "USD"
            # SQLite 并发写会短暂锁库：每件商品独立提交并重试，避免整轮采集失败
            for attempt in range(3):
                try:
                    prod = Product(
                        store_id=store.id,
                        external_id=f"handle:{handle}",
                        handle=handle,
                        title=title or handle.replace("-", " ").title(),
                        url=f"{root}/products/{handle}",
                        platform="shopify",
                        price=price,
                        compare_at_price=compare,
                        currency=currency,
                        status="active",
                        first_seen=now,
                        last_seen=now,
                    )
                    session.add(prod)
                    session.flush()
                    _maybe_write_snapshot(
                        session,
                        prod,
                        {
                            "price": price,
                            "compare_at_price": compare,
                            "variants": [{"available": bool(offer.get("available"))}],
                        },
                        now,
                    )
                    session.commit()
                    counts["created"] += 1
                    break
                except OperationalError:
                    session.rollback()
                    if attempt == 2:
                        log.warning("兜底建档写库失败（%s/%s），跳过", root, handle)
                        counts["failed"] += 1
                    else:
                        time.sleep(1.5 * (attempt + 1))
        session.flush()
    finally:
        client.close()
    return counts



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
