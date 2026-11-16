"""Shopify 全店采集：products.json（无需 JS）+ Playwright 兜底 / 评论抓取。"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Iterator

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_config
from app.crawler.client import make_client
from app.models.competitor import Category, Competitor, Store
from app.models.product import PriceEvent, Product, ProductSnapshot, Variant
from app.models.review import Review
from app.processors.normalize import normalize_product

log = logging.getLogger(__name__)
_cfg = get_config()

SHOPIFY_DETECT_ENDPOINTS = ("/products.json", "/storefronts.json", "/collections.json")

# 站点内部/聚合型 collection（排除券、全员促销、全店商品等），不作为分类目录
_NOISE_COLLECTION_RE = re.compile(
    r"(exclude|excluding|gift card|employee|upsell|wismo|do not (delete|publish|activate)|"
    r"勿动|home page|out of stock|full price|discount code|creator gift|all products|all product|"
    r"all except|shop all|best sellers|trending now|cozy earth general|markdown|hidden|"
    r"internal|test collection)",
    re.I,
)

# 属性 facet（颜色/尺码/风格/配送/价格区间）不是商品分类：按 handle 前缀识别
_FACET_COLLECTION_RE = re.compile(
    r"^(colour[_-]|color[_-]|select-size|size[_-]|finish[_-]|style[_-]|delivery-time[_-]|"
    r"gender[_-]|material[_-]|price[_-]|under-|over-|new-for-|select-)",
    re.I,
)


def is_shopify(url: str) -> tuple[bool, str]:
    base = url.rstrip("/")
    for ep in SHOPIFY_DETECT_ENDPOINTS:
        try:
            with make_client(timeout=12) as client:
                resp = client.get(f"{base}{ep}")
                if resp.status_code == 200 and "application/json" in resp.headers.get("content-type", "") or (resp.status_code == 200 and resp.text.strip().startswith(("{\"products\"", "{\"collections\""))):
                    return True, ep
        except Exception:
            continue
    return False, ""


def resolve_shopify_store_url(url: str) -> str:
    """解析可用的 Shopify 店铺根 URL（部分站点 www 无 products.json，需落到 apex 或反之）。"""
    from urllib.parse import urlparse

    raw = (url or "").strip()
    if not raw:
        return ""
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw.lstrip("/")
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if not host:
        return raw.rstrip("/")
    scheme = parsed.scheme if parsed.scheme in ("http", "https") else "https"
    candidates: list[str] = []
    netloc = parsed.netloc or host
    candidates.append(f"{scheme}://{netloc}".rstrip("/"))
    if host.startswith("www."):
        candidates.append(f"{scheme}://{host[4:]}".rstrip("/"))
    else:
        candidates.append(f"{scheme}://www.{host}".rstrip("/"))
    seen: set[str] = set()
    for base in candidates:
        if base in seen:
            continue
        seen.add(base)
        ok, _ = is_shopify(base)
        if ok:
            return base
    return candidates[0] if candidates else raw.rstrip("/")


_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _backoff_delay(attempt: int, resp) -> float:
    """429/5xx 退避秒数：优先 Retry-After（尊重平台窗口，上限 60s），否则指数退避。"""
    retry_after = resp.headers.get("retry-after") if resp is not None else None
    try:
        delay = float(retry_after)
    except (TypeError, ValueError):
        delay = _cfg.crawler_retry_base_seconds * (2 ** attempt)
    return max(0.0, min(delay, 60.0))


def _get_with_backoff(client, url: str, *, params: dict, label: str):
    """带指数退避的 GET；持续 429/5xx 返回最后一次响应，由调用方降级跳过。"""
    attempts = max(1, int(_cfg.crawler_retry_max) + 1)
    last_exc: Exception | None = None
    for i in range(attempts):
        try:
            resp = client.get(url, params=params)
        except Exception as exc:
            last_exc = exc
            if i >= attempts - 1:
                raise
            delay = _backoff_delay(i, None)
            log.warning("%s 请求失败（%s），%ss 后重试 %s/%s", label, exc, delay, i + 1, attempts - 1)
            time.sleep(delay)
            continue
        if resp.status_code in _RETRYABLE_STATUS:
            if i >= attempts - 1:
                log.warning("%s 持续返回 %s，跳过该资源", label, resp.status_code)
                return resp
            delay = _backoff_delay(i, resp)
            log.warning("%s 返回 %s，%ss 后重试 %s/%s", label, resp.status_code, delay, i + 1, attempts - 1)
            time.sleep(delay)
            continue
        return resp
    if last_exc:
        raise last_exc
    raise RuntimeError(f"{label} 重试耗尽")


def _fetch_products_json_with_reason(base: str) -> tuple[list[dict], str]:
    """分页拉取 /products.json，并返回失败原因（rate_limited / http_error / error / ''）。"""
    out: list[dict] = []
    page = 1
    limit = 250
    root = (base or "").rstrip("/")
    if not root:
        return out, ""
    reason = ""
    with make_client() as client:
        while True:
            try:
                resp = _get_with_backoff(
                    client,
                    f"{root}/products.json",
                    params={"limit": limit, "page": page},
                    label=f"{root} products.json page={page}",
                )
                if resp.status_code != 200:
                    reason = "rate_limited" if resp.status_code == 429 else "http_error"
                    break
                try:
                    data = resp.json()
                except Exception:
                    log.warning("products.json 非 JSON: %s page=%s", root, page)
                    reason = "error"
                    break
                items = data.get("products", [])
                if not isinstance(items, list):
                    reason = "error"
                    break
                if not items:
                    break
                out.extend(items)
                if len(items) < limit:
                    break
                page += 1
                if _cfg.crawler_page_delay_seconds:
                    time.sleep(_cfg.crawler_page_delay_seconds)
            except Exception as exc:
                log.warning("products.json 拉取失败 page=%s: %s", page, exc)
                reason = "error"
                break
    return out, reason


def fetch_products_json(base: str) -> list[dict]:
    """分页拉取 /products.json 全店商品原始数据（复用连接 + 限流退避）。"""
    return _fetch_products_json_with_reason(base)[0]


def fetch_collections_json(base: str) -> list[dict]:
    """分页拉取 /collections.json（Shopify 前台导航分类）。"""
    out: list[dict] = []
    page = 1
    limit = 250
    root = (base or "").rstrip("/")
    if not root:
        return out
    while True:
        try:
            with make_client(timeout=20) as client:
                resp = client.get(f"{root}/collections.json", params={"limit": limit, "page": page})
                if resp.status_code != 200:
                    break
                try:
                    data = resp.json()
                except Exception:
                    log.warning("collections.json 非 JSON: %s page=%s", root, page)
                    break
                items = data.get("collections", [])
                if not isinstance(items, list) or not items:
                    break
                out.extend(items)
                if len(items) < limit:
                    break
                page += 1
        except Exception as exc:
            log.warning("collections.json 拉取失败 page=%s: %s", page, exc)
            break
    return out


def _collection_product_count(base: str, handle: str, hinted: int | None = None) -> int:
    """集合内 SKU 数：优先 API 字段，否则分页 /collections/{handle}/products.json。"""
    if hinted is not None and hinted >= 0:
        return int(hinted)
    root = (base or "").rstrip("/")
    handle = (handle or "").strip()
    if not root or not handle:
        return 0
    total = 0
    page = 1
    limit = 250
    while page <= 50:
        try:
            with make_client(timeout=20) as client:
                resp = client.get(
                    f"{root}/collections/{handle}/products.json",
                    params={"limit": limit, "page": page},
                )
                if resp.status_code != 200:
                    break
                items = resp.json().get("products", [])
                if not isinstance(items, list) or not items:
                    break
                total += len(items)
                if len(items) < limit:
                    break
                page += 1
        except Exception:
            break
    return total


def analyze_shopify_store_catalog(url: str) -> dict:
    """分析 Shopify 店铺：一级 collections + product_type 分布与数量（不写入库）。"""
    seed = (url or "").strip()
    if not seed:
        return {"ok": False, "error": "网址为空"}
    root = resolve_shopify_store_url(seed)
    ok, _ = is_shopify(root)
    if not ok:
        return {
            "ok": False,
            "error": "未识别为 Shopify 或无法访问 products/collections.json",
            "url": seed,
            "store_url": root,
        }

    raw_list, effective = fetch_products_json_resolved(root)
    store_url = (effective or root).rstrip("/")

    type_counts: dict[str, int] = {}
    for raw in raw_list:
        pt = (raw.get("product_type") or "").strip() or "未分类"
        type_counts[pt] = type_counts.get(pt, 0) + 1

    collections_out: list[dict] = []
    for c in fetch_collections_json(store_url):
        title = (c.get("title") or "").strip()
        handle = (c.get("handle") or "").strip()
        if not title:
            continue
        if handle in ("frontpage", "all"):
            continue
        hinted = c.get("products_count")
        hinted_int = int(hinted) if hinted is not None else None
        count = _collection_product_count(store_url, handle, hinted_int)
        collections_out.append(
            {
                "title": title,
                "handle": handle,
                "product_count": count,
                "collection_url": f"{store_url}/collections/{handle}",
            }
        )
    collections_out.sort(key=lambda x: (-x["product_count"], x["title"]))

    product_types = [
        {"name": name, "product_count": cnt}
        for name, cnt in sorted(type_counts.items(), key=lambda x: (-x[1], x[0]))
    ]

    return {
        "ok": True,
        "store_url": store_url,
        "total_products": len(raw_list),
        "collections": collections_out,
        "product_types": product_types,
        "collections_available": bool(collections_out),
    }


def fetch_collection_products_json(base: str, handle: str, max_items: int = 0) -> list[dict]:
    """拉取单个 collection 下的 products.json 分页；max_items > 0 时提前截断。"""
    out: list[dict] = []
    handle = (handle or "").strip()
    root = (base or "").rstrip("/")
    if not root or not handle:
        return out
    page = 1
    limit = 250
    while page <= 50:
        try:
            with make_client(timeout=25) as client:
                resp = client.get(
                    f"{root}/collections/{handle}/products.json",
                    params={"limit": limit, "page": page},
                )
                if resp.status_code != 200:
                    break
                items = resp.json().get("products", [])
                if not isinstance(items, list) or not items:
                    break
                out.extend(items)
                if max_items and len(out) >= max_items:
                    return out[:max_items]
                if len(items) < limit:
                    break
                page += 1
        except Exception as exc:
            log.warning("collection products 拉取失败 %s/%s page=%s: %s", root, handle, page, exc)
            break
    return out


def sync_store_categories(
    session: Session,
    store: Store,
    base: str = "",
    *,
    max_collections: int = 80,
    max_products_per_collection: int = 250,
) -> dict:
    """把 Shopify 前台 collections 落库到 categories，并回填商品所属分类。

    - 分类数来自 /collections.json（name/handle/商品数/URL），不受商品采集范围影响；
    - 商品归属按 /collections/{handle}/products.json 前 N 个 SKU 建立映射，
      写入 products.crawl_collections；超出上限的分类/商品如实标记 truncated。
    """
    root = (base or store.url or "").strip().rstrip("/")
    counts: dict = {
        "collections_total": 0,
        "collections_synced": 0,
        "products_mapped": 0,
        "truncated": False,
        "reason": "",
    }
    if not root:
        counts["reason"] = "no_url"
        return counts
    raw_cols = fetch_collections_json(root)
    total_products = int(
        session.scalar(
            select(func.count()).select_from(Product).where(Product.store_id == store.id)
        )
        or 0
    )
    cols: list[dict] = []
    seen_titles: set[str] = set()
    for col in raw_cols:
        title = str(col.get("title") or "").strip()
        handle = str(col.get("handle") or "").strip()
        if not title or handle in ("frontpage", "all"):
            continue
        if _NOISE_COLLECTION_RE.search(title) or _NOISE_COLLECTION_RE.search(handle):
            continue
        if _FACET_COLLECTION_RE.search(handle):
            continue
        # 聚合型 collection（覆盖全店 70% 以上商品）不算分类
        if total_products and int(col.get("products_count") or 0) > total_products * 0.7:
            continue
        key = title.lower()
        if key in seen_titles:
            continue
        seen_titles.add(key)
        cols.append(col)
    counts["collections_total"] = len(cols)
    if not cols:
        counts["reason"] = "no_collections"
        return counts
    cols.sort(key=lambda c: int(c.get("products_count") or 0), reverse=True)
    if len(cols) > max_collections:
        cols = cols[:max_collections]
        counts["truncated"] = True

    fetched: list[tuple[str, str, int]] = []
    membership: dict[str, list[str]] = {}
    for col in cols:
        title = str(col.get("title") or "").strip()[:200]
        handle = str(col.get("handle") or "").strip()[:200]
        if not title or not handle:
            continue
        raws = fetch_collection_products_json(root, handle, max_items=max_products_per_collection)
        for raw in raws:
            ext = str(raw.get("id") or "")
            if not ext:
                continue
            names = membership.setdefault(ext, [])
            if title not in names:
                names.append(title)
        hinted = col.get("products_count")
        fetched.append(
            (handle, title, int(hinted) if hinted is not None else len(raws))
        )

    # 先把网络请求全部做完，再集中写库：避免长时间持写锁导致 database is locked
    last_exc: Exception | None = None
    for attempt in range(4):
        try:
            existing = {
                (c.slug or ""): c
                for c in session.scalars(
                    select(Category).where(Category.store_id == store.id)
                ).all()
            }
            for key, cat in list(existing.items()):
                if _NOISE_COLLECTION_RE.search(cat.name or "") or _NOISE_COLLECTION_RE.search(
                    cat.slug or ""
                ):
                    session.delete(cat)
                    existing.pop(key, None)
                elif _FACET_COLLECTION_RE.search(cat.slug or ""):
                    session.delete(cat)
                    existing.pop(key, None)
            for handle, title, count in fetched:
                cat = existing.get(handle)
                if cat is None:
                    cat = Category(store_id=store.id, slug=handle)
                    session.add(cat)
                    existing[handle] = cat
                cat.name = title
                cat.url = f"{root}/collections/{handle}"[:500]
                cat.product_count = count
            counts["products_mapped"] = 0
            if fetched:
                for prod in session.scalars(
                    select(Product).where(Product.store_id == store.id)
                ).all():
                    try:
                        current = json.loads(prod.crawl_collections or "[]")
                    except (TypeError, ValueError):
                        current = []
                    if not isinstance(current, list):
                        current = []
                    current = [str(n) for n in current if str(n).strip() and not _NOISE_COLLECTION_RE.search(str(n))]
                    names = membership.get(str(prod.external_id)) or current
                    if not names and (prod.product_type or "").strip():
                        # 未命中分类目录的商品用商品类型回填，避免分类覆盖率为 0
                        names = [prod.product_type.strip()]
                    prod.crawl_collections = json.dumps(names, ensure_ascii=False)
                    if membership.get(str(prod.external_id)):
                        counts["products_mapped"] += 1
            session.commit()
            counts["collections_synced"] = len(fetched)
            return counts
        except OperationalError as exc:
            session.rollback()
            last_exc = exc
            time.sleep(0.6 * (attempt + 1))
    counts["reason"] = "db_locked"
    counts["error"] = str(last_exc)
    return counts


def _sync_categories_safe(session: Session, store: Store, base: str = "") -> dict:
    """分类同步失败不影响商品采集：先提交释放读事务，再单独拦截异常。"""
    try:
        session.commit()
    except Exception:
        session.rollback()
    try:
        return sync_store_categories(session, store, base)
    except Exception as exc:
        session.rollback()
        log.warning("分类同步失败 store=%s: %s", store.url, exc)
        return {"reason": "failed", "error": str(exc)}


def fetch_products_for_collection_handles(
    base: str,
    handles: list[str],
    *,
    title_by_handle: dict[str, str] | None = None,
) -> tuple[list[dict], dict[str, list[str]]]:
    """按多个 collection handle 合并去重商品，返回 (raw_list, external_id -> 分类名列表)。"""
    title_by_handle = title_by_handle or {}
    by_ext: dict[str, dict] = {}
    memberships: dict[str, list[str]] = {}
    for handle in handles:
        h = (handle or "").strip()
        if not h:
            continue
        label = (title_by_handle.get(h) or h).strip()
        for raw in fetch_collection_products_json(base, h):
            ext = str(raw.get("id") or raw.get("handle") or "")
            if not ext:
                continue
            by_ext[ext] = raw
            bucket = memberships.setdefault(ext, [])
            if label and label not in bucket:
                bucket.append(label)
    return list(by_ext.values()), memberships


def fetch_products_json_resolved_with_reason(base: str) -> tuple[list[dict], str, str]:
    """返回 (商品列表, 生效根 URL, 原因)；被限流时不再探测 www/apex 变体。"""
    root = (base or "").strip().rstrip("/")
    if not root:
        return [], "", ""
    items, reason = _fetch_products_json_with_reason(root)
    if items:
        return items, root, ""
    if reason == "rate_limited":
        return [], root, reason
    resolved = resolve_shopify_store_url(root).rstrip("/")
    if resolved and resolved != root:
        items, reason = _fetch_products_json_with_reason(resolved)
        if items:
            return items, resolved, ""
        if reason == "rate_limited":
            return [], resolved, reason
    return [], resolved or root, reason


def fetch_products_json_resolved(base: str) -> tuple[list[dict], str]:
    """在 www / apex 等候选根 URL 上尝试拉取，返回 (商品列表, 生效根 URL)。

    先直连已保存的根域名，命中即返回；仅当无数据时才探测 www/apex 变体，
    避免每次同步都额外发起 3–6 次探测请求放大限流风险。
    """
    items, base_url, _ = fetch_products_json_resolved_with_reason(base)
    return items, base_url


_REVIEW_BLOCK_SELECTORS = (
    ".jdgm-rev, .yotpo-review, .stamped-review, .okendo-review, "
    ".junip-review-list-item, "
    ".spr-review, [itemprop='review'], [data-hook='review']"
)
_REVIEW_BODY_SELECTORS = (
    ".jdgm-rev__body, .jdgm-rev__content, .yotpo-review-content, "
    ".stamped-review-content, .okendo-review__content, .junip-review-body, "
    ".junip-review-content, .spr-content, "
    ".wc_review_content, .rivyo-review-txt, [itemprop='reviewBody'], [data-hook='review-body']"
)
_REVIEW_LOAD_MORE = (
    ".jdgm-rev-widg__load-more, .yotpo .yotpo-load-more, "
    "[data-load-more-reviews], button[class*='load-more' i]"
)
_REVIEW_NEXT_PAGE = (
    "a.jdgm-paginate__next:not(.jdgm-disabled), a[rel=next], "
    "li.a-last:not(.a-disabled) a, .pagination__next a, "
    ".junip-pagination button.junip-active + button, "
    "button[aria-label*='Next' i], a[aria-label*='Next' i]"
)


def _prime_reviews_widget(page) -> None:
    """滚动并尝试打开评论 Tab，便于 Junip 等懒加载组件渲染。"""
    for label in ("Reviews", "Customer Reviews", "Product Reviews", "评论", "商品评价"):
        try:
            page.get_by_role("button", name=re.compile(re.escape(label), re.I)).first.click(timeout=1500)
            page.wait_for_timeout(800)
        except Exception:
            pass
        try:
            page.get_by_role("link", name=re.compile(re.escape(label), re.I)).first.click(timeout=1500)
            page.wait_for_timeout(800)
        except Exception:
            pass
    for _ in range(4):
        page.evaluate("window.scrollBy(0, Math.min(900, document.body.scrollHeight))")
        page.wait_for_timeout(450)
    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    page.wait_for_timeout(1200)
    try:
        page.wait_for_selector(
            ".junip-review-list-item, .jdgm-rev, .yotpo-review, .stamped-review",
            timeout=12000,
        )
    except Exception:
        pass


def _collect_reviews_on_dom(page, reviews: list[dict], seen: set[str], limit: int) -> int:
    added = 0
    for block in page.query_selector_all(_REVIEW_BLOCK_SELECTORS):
        if len(reviews) >= limit:
            break
        try:
            author = ""
            for a_sel in (
                ".jdgm-rev__author",
                ".yotpo-user-name",
                ".junip-customer-name",
                ".review-author",
                "[class*='author']",
            ):
                el = block.query_selector(a_sel)
                if el:
                    author = (el.inner_text() or "").strip()[:200]
                    break
            rating = 0
            for r_sel in (
                ".jdgm-rev__rating",
                "[data-score]",
                "[itemprop='ratingValue']",
                ".junip-star-rating",
                ".junip-review-rating",
                "[class*='junip-star']",
            ):
                el = block.query_selector(r_sel)
                if el:
                    raw = (
                        el.get_attribute("data-score")
                        or el.get_attribute("data-rating")
                        or el.get_attribute("aria-label")
                        or el.get_attribute("content")
                        or el.inner_text()
                        or ""
                    )
                    m = re.search(r"(\d(?:\.\d)?)", raw)
                    if m:
                        rating = max(0, min(5, int(round(float(m.group(1))))))
                    if not rating:
                        filled = block.query_selector_all(
                            ".junip-star--full, .junip-star-full, [class*='junip-star'][class*='full'], .junip-star.filled"
                        )
                        if filled:
                            rating = max(0, min(5, len(filled)))
                    if rating:
                        break
            if not rating:
                aria = block.get_attribute("aria-label") or ""
                m = re.search(r"(\d)\s*(?:out of|\/)\s*5", aria, re.I)
                if m:
                    rating = max(0, min(5, int(m.group(1))))
            text = ""
            for b_sel in _REVIEW_BODY_SELECTORS.split(", "):
                el = block.query_selector(b_sel.strip())
                if el:
                    text = (el.inner_text() or "").strip()
                    if text:
                        break
            if not text:
                text = (block.inner_text() or "").strip()
            if not text or len(text) < 8:
                continue
            key = text[:160].lower()
            if key in seen:
                continue
            seen.add(key)
            reviews.append({
                "content": text[:4000],
                "author": author,
                "rating": rating,
                "source": "playwright",
            })
            added += 1
        except Exception:
            continue
    return added


def fetch_reviews_playwright_on_page(
    page,
    base: str,
    handle: str,
    limit: int = 800,
    max_pages: int = 15,
) -> list[dict]:
    """在已有 Playwright page 上抓单 SKU 评论（含加载更多 / 翻页）。"""
    reviews: list[dict] = []
    if not handle:
        return reviews
    try:
        nav_timeout = max(int(_cfg.crawler_timeout * 1000), 90000)
        page.goto(
            f"{base.rstrip('/')}/products/{handle}",
            timeout=nav_timeout,
            wait_until="domcontentloaded",
        )
        page.wait_for_timeout(2800)
        _prime_reviews_widget(page)
        seen: set[str] = set()
        max_pages = max(1, min(int(max_pages or 15), 30))
        for _page in range(max_pages):
            before = len(reviews)
            for _ in range(8):
                for sel in _REVIEW_LOAD_MORE.split(", "):
                    try:
                        btn = page.query_selector(sel.strip())
                        if btn and btn.is_visible():
                            btn.click()
                            page.wait_for_timeout(900)
                            break
                    except Exception:
                        continue
                _collect_reviews_on_dom(page, reviews, seen, limit)
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                page.wait_for_timeout(500)
            _collect_reviews_on_dom(page, reviews, seen, limit)
            if len(reviews) >= limit:
                break
            if len(reviews) == before and _page > 0:
                break
            clicked = False
            for sel in _REVIEW_NEXT_PAGE.split(", "):
                try:
                    nxt = page.query_selector(sel.strip())
                    if nxt and nxt.is_visible():
                        nxt.click()
                        page.wait_for_timeout(1200)
                        clicked = True
                        break
                except Exception:
                    continue
            if not clicked:
                break
    except Exception as exc:
        log.debug("评论抓取失败 %s/%s: %s", base, handle, exc)
    return reviews


def fetch_reviews_playwright(base: str, handle: str, limit: int = 800, max_pages: int = 15) -> list[dict]:
    """用 Playwright 抓商品页内嵌评论（Shopify App 评论需 JS 渲染）。失败返回空。"""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=_cfg.crawler_headless)
        page = browser.new_page(user_agent=_cfg.crawler_user_agent)
        try:
            return fetch_reviews_playwright_on_page(page, base, handle, limit=limit, max_pages=max_pages)
        finally:
            browser.close()


def import_playwright_reviews(session: Session, prod: Product, items: list[dict]) -> int:
    """Playwright / 全店采集评论落库（按内容去重）。"""
    added = 0
    handle = (prod.handle or "sku").strip()
    for it in items or []:
        content = str(it.get("content") or "").strip()
        if not content:
            continue
        author = str(it.get("author") or "").strip()
        digest = hashlib_hex(f"{author}|{content[:240]}")[:16]
        ext = f"pw-{handle}-{digest}"
        exists = session.scalar(
            select(Review).where(Review.product_id == prod.id, Review.external_id == ext)
        )
        if exists:
            continue
        try:
            rating = max(0, min(5, int(round(float(it.get("rating") or 0)))))
        except (TypeError, ValueError):
            rating = 0
        session.add(Review(
            product_id=prod.id,
            external_id=ext,
            source=str(it.get("source") or "playwright"),
            author=author,
            rating=rating,
            content=content[:4000],
            analyzed=False,
        ))
        added += 1
    return added


class _PlaywrightReviewSession:
    """全店采集时复用单个 Chromium 实例。"""

    def __init__(self) -> None:
        self._pw = None
        self._browser = None
        self.page = None
        self.ok = False
        self.error = ""

    def __enter__(self) -> _PlaywrightReviewSession:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.error = "playwright_not_installed"
            return self
        try:
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=_cfg.crawler_headless)
            self.page = self._browser.new_page(user_agent=_cfg.crawler_user_agent)
            self.ok = True
        except Exception as exc:
            self.error = str(exc)[:200]
            log.warning("Playwright 评论会话启动失败: %s", exc)
        return self

    def __exit__(self, *_) -> None:
        try:
            if self._browser:
                self._browser.close()
            if self._pw:
                self._pw.stop()
        except Exception:
            pass
        self.page = None
        self.ok = False


def upsert_product(session: Session, store: Store, raw: dict) -> Product:
    ext = str(raw["external_id"])
    prod = session.scalar(select(Product).where(Product.store_id == store.id, Product.external_id == ext))
    if prod is None:
        # 429 兜底建档写入的是 handle:<handle> 临时 external_id：按 handle 复用并纠正
        prod = session.scalar(
            select(Product).where(
                Product.store_id == store.id,
                Product.external_id == f"handle:{raw['handle']}",
            )
        )
        if prod is not None:
            prod.external_id = ext
    now = datetime.now(timezone.utc)

    def _dt(s):
        if not s:
            return None
        try:
            return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        except ValueError:
            return None

    created = prod is None
    if created:
        prod = Product(store_id=store.id, external_id=ext, first_seen=now, last_seen=now)
        session.add(prod)
    else:
        prod.last_seen = now

    changed_price = (
        created
        or abs((prod.price or 0) - float(raw["price"])) > 0.004
        or (prod.compare_at_price or 0) != (raw["compare_at_price"] or 0)
    )

    prod.handle = raw["handle"]
    prod.title = raw["title"]
    prod.url = raw["url"]
    prod.description = raw["description"]
    prod.vendor = raw["vendor"]
    prod.product_type = raw["product_type"]
    # Phase 5 跨平台：来源平台 + 标题归一化关联键（下次采集自动回填存量商品）
    from app.services.cross_platform import canonical_key

    platform = str(raw.get("platform") or "").strip().lower()
    if not platform:
        comp = session.get(Competitor, store.competitor_id) if store.competitor_id else None
        platform = (comp.platform or "").strip().lower() if comp else ""
    prod.platform = platform or "shopify"
    prod.cross_platform_key = canonical_key(prod.vendor, prod.title)
    cols = raw.get("crawl_collections")
    if cols is not None:
        if isinstance(cols, list):
            prod.crawl_collections = json.dumps(cols, ensure_ascii=False)
        elif isinstance(cols, str):
            prod.crawl_collections = cols
    prod.tags = json.dumps(raw["tags"], ensure_ascii=False)
    prod.images = json.dumps(raw["images"], ensure_ascii=False)
    prod.options = json.dumps(raw["options"], ensure_ascii=False)
    prod.price = float(raw["price"])
    prod.compare_at_price = raw["compare_at_price"]
    prod.currency = raw["currency"]
    prod.shopify_created_at = _dt(raw.get("shopify_created_at"))
    prod.shopify_updated_at = _dt(raw.get("shopify_updated_at"))
    prod.status = "active"
    session.flush()

    if changed_price and float(raw["price"]) > 0:
        session.add(PriceEvent(product_id=prod.id, price=float(raw["price"]), compare_at_price=raw["compare_at_price"], currency=raw["currency"], observed_at=now))

    _maybe_write_snapshot(session, prod, raw, now)

    # 变体
    for vw in raw.get("variants", []):
        v = session.scalar(select(Variant).where(Variant.product_id == prod.id, Variant.external_id == str(vw["external_id"])))
        if v is None:
            v = Variant(product_id=prod.id, external_id=str(vw["external_id"]), first_seen=now)
            session.add(v)
        v.last_seen = now
        v.title = vw["title"]
        v.sku = vw["sku"]
        v.price = float(vw["price"])
        v.compare_at_price = vw["compare_at_price"]
        v.option1 = vw["option1"]
        v.option2 = vw["option2"]
        v.option3 = vw["option3"]
        v.available = vw["available"]
        v.inventory_visible = vw["inventory_visible"]
        v.position = vw.get("position", 1)
        v.image_url = str(vw.get("image_url") or "")[:500]

    # 清理下架变体
    live_ids = {str(v["external_id"]) for v in raw.get("variants", [])}
    for v in prod.variants:
        if str(v.external_id) not in live_ids:
            v.available = False

    return prod


def hashlib_hex(s: str) -> str:
    import hashlib
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def _maybe_write_snapshot(session: Session, prod: Product, raw: dict, now: datetime) -> bool:
    """快照写入决策：内容无变化跳写 + 周期性全量兜底（Phase 0 写放大治理）。

    返回是否实际写入。跳写原因见 app/processors/snapshot.should_write_snapshot。
    """
    from app.processors.snapshot import should_write_snapshot

    cfg = get_config()
    # 价格未公开（非 Shopify 商品页无 JSON-LD 价格）不写 0 元快照，避免污染价格走势
    if float(raw.get("price") or 0) <= 0 and not raw.get("compare_at_price"):
        return False
    available = bool(raw.get("variants") and any(v["available"] for v in raw["variants"]))
    title_hash = hashlib_hex(prod.title)
    description_hash = hashlib_hex(prod.description)

    last = session.scalars(
        select(ProductSnapshot)
        .where(ProductSnapshot.product_id == prod.id)
        .order_by(ProductSnapshot.crawl_time.desc(), ProductSnapshot.id.desc())
        .limit(1)
    ).first()
    last_dict = None
    if last is not None:
        last_dict = {
            "crawl_time": last.crawl_time,
            "price": last.price,
            "compare_at_price": last.compare_at_price,
            "available": last.available,
            "title_hash": last.title_hash,
            "description_hash": last.description_hash,
        }

    write, reason = should_write_snapshot(
        last_snapshot=last_dict,
        title_hash=title_hash,
        description_hash=description_hash,
        price=float(raw["price"]),
        compare_at_price=raw["compare_at_price"],
        available=available,
        now=now,
        skip_unchanged=cfg.snapshot_skip_unchanged,
        periodic_days=cfg.snapshot_periodic_days,
    )
    if not write:
        return False

    session.add(ProductSnapshot(
        product_id=prod.id,
        crawl_time=now,
        price=float(raw["price"]),
        compare_at_price=raw["compare_at_price"],
        available=available,
        title_hash=title_hash,
        description_hash=description_hash,
    ))
    log.debug("快照写入 pid=%s reason=%s", prod.id, reason)

    # Phase 1 竞品监控闭环：基于快照差异记录变化事件（确定性，零 LLM）。
    # 事件记录异常不得打断采集主流程（§3.7：「Agent 故障不影响变化计算」的同族要求）。
    try:
        from app.services.competitor_events import record_snapshot_events

        store = session.get(Store, prod.store_id)
        if store is None:
            log.warning("商品缺店铺归属，跳过事件记录 pid=%s store_id=%s", prod.id, prod.store_id)
            return True
        record_snapshot_events(
            session,
            competitor_id=store.competitor_id if store else 0,
            store_id=prod.store_id,
            product_id=prod.id,
            title=prod.title,
            created=last is None,
            prev_title_hash=last.title_hash if last else None,
            prev_description_hash=last.description_hash if last else None,
            prev_price=float(last.price) if last is not None and last.price is not None else None,
            prev_available=bool(last.available) if last is not None else None,
            new_title_hash=title_hash,
            new_description_hash=description_hash,
            new_price=float(raw["price"]),
            new_available=available,
            now=now,
        )
    except Exception:
        log.exception("竞品事件记录失败（不影响采集与快照） pid=%s", prod.id)
    return True


def _iter_raw(raw_list: list[dict]) -> Iterator[dict]:
    for r in raw_list:
        yield r


def snapshot_review_stats(session: Session, store_id: int, crawl_time: datetime | None = None) -> int:
    """为店内每个商品写入评论数/均分快照（V4 评论增长趋势）。"""
    from sqlalchemy import func

    from app.models.review import Review, ReviewSnapshot

    now = crawl_time or datetime.now(timezone.utc)
    prods = session.scalars(select(Product).where(Product.store_id == store_id, Product.status == "active")).all()
    n = 0
    for p in prods:
        cnt, avg = session.execute(select(func.count(Review.id), func.avg(Review.rating)).where(Review.product_id == p.id)).one()
        session.add(ReviewSnapshot(
            product_id=p.id,
            crawl_time=now,
            review_count=int(cnt or 0),
            avg_rating=round(float(avg or 0), 2),
        ))
        n += 1
    return n


def sync_shopify_store_prices(session: Session, store: Store, max_products: int = 0) -> dict:
    """轻量价格同步：products.json → upsert（每次写入 ProductSnapshot，供 P02 走势图）。"""
    raw_list, base, reason = fetch_products_json_resolved_with_reason(store.url or "")
    if base and store.url.rstrip("/") != base:
        store.url = base
    counts = {"total_raw": len(raw_list), "synced": 0, "failed": 0, "reason": reason}
    limit = max_products or _cfg.crawler_max_products or 0
    for raw in raw_list:
        if limit and counts["synced"] >= limit:
            break
        try:
            norm = normalize_product(raw, base, store.currency or "USD")
            upsert_product(session, store, norm)
            counts["synced"] += 1
        except Exception as exc:
            counts["failed"] += 1
            log.debug("价格同步 SKU 失败: %s", exc)
    return counts


def _commit_session_with_retry(session: Session, *, attempts: int = 20) -> None:
    """提交；锁冲突时 rollback 后抛出，由调用方按失败记账（无法安全重放对象）。"""
    from app.db import commit_with_retry

    commit_with_retry(session, attempts=attempts)


def _refresh_comp_product_count(session: Session, store: Store) -> int:
    """按库内 active 商品数刷新竞品的 product_count，返回最新值。"""
    comp = session.get(Competitor, store.competitor_id) if store.competitor_id else None
    if comp is None:
        return 0
    comp.product_count = int(
        session.scalar(
            select(func.count())
            .select_from(Product)
            .where(Product.store_id == store.id, Product.status == "active")
        )
        or 0
    )
    return comp.product_count


def _apply_rate_limit_fallback(session: Session, store: Store) -> dict:
    """products.json 被 429 时的降级：先更新存量价格，空店再用 sitemap 建档。"""
    from app.crawler.shopify_fallback import seed_catalog_via_fallback, sync_store_prices_via_fallback

    limit = int(getattr(_cfg, "crawler_html_fallback_limit", 0) or 0)
    if not getattr(_cfg, "crawler_html_fallback_enabled", False) or limit <= 0:
        return {"reason": "fallback_disabled"}
    out: dict = {}
    try:
        out["prices"] = sync_store_prices_via_fallback(session, store, limit=limit)
    except OperationalError:
        session.rollback()
        out["prices"] = {"reason": "db_locked"}
    try:
        # 每轮继续补建尚未入库的 handle（已存在的会跳过，无新增时快速返回 no_new）
        out["catalog"] = seed_catalog_via_fallback(session, store, limit=limit)
    except OperationalError:
        session.rollback()
        out["catalog"] = {"reason": "db_locked"}
    session.commit()
    return out


def crawl_shopify_store(
    session: Session,
    store: Store,
    max_products: int = 0,
    *,
    fetch_reviews: bool = False,
    review_max_pages: int = 15,
    catalog_category: str = "",
    collection_handles: list[str] | None = None,
    collection_titles: dict[str, str] | None = None,
) -> dict:
    """执行全店采集并落库；可选每个 SKU 同步 Playwright 翻页抓评论。"""
    handles = [h.strip() for h in (collection_handles or []) if (h or "").strip()]
    memberships: dict[str, list[str]] = {}
    reason = ""
    if handles:
        base_resolved = resolve_shopify_store_url(store.url or "")
        raw_list, memberships = fetch_products_for_collection_handles(
            base_resolved,
            handles,
            title_by_handle=collection_titles or {},
        )
        base = base_resolved.rstrip("/")
    else:
        raw_list, base, reason = fetch_products_json_resolved_with_reason(store.url or "")
    if base and (store.url or "").rstrip("/") != base:
        log.info("采集使用解析后店铺 URL: %s", base)
        store.url = base
    counts = {
        "total_raw": len(raw_list),
        "upserted": 0,
        "failed": 0,
        "reviews_added": 0,
        "review_fetch_errors": 0,
        "fetch_reviews": bool(fetch_reviews),
        "store_url": base,
        "collection_handles": handles,
        "reason": reason,
    }
    if not raw_list:
        if reason == "rate_limited":
            counts["fallback"] = _apply_rate_limit_fallback(session, store)
            counts["active_products"] = _refresh_comp_product_count(session, store)
            _commit_session_with_retry(session)
            counts["hint"] = (
                "products.json 被限流（429）· 已改走 sitemap/suggest 兜底；"
                "价格与部分商品仍会更新，恢复全量需更换出口 IP（CRAWLER_PROXY_URL）"
            )
        else:
            counts["hint"] = (
                "所选分类下无商品 · 请检查勾选分类或取消勾选改为全店"
                if handles
                else "products.json 无数据 · 请确认 Shopify 及 www/根域名"
            )
        counts["categories"] = _sync_categories_safe(session, store, base)
        return counts
    limit = max(0, int(max_products or 0)) or int(_cfg.crawler_max_products or 0) or 0
    review_max_pages = max(1, min(int(review_max_pages or 15), 30))
    catalog_cat = (catalog_category or "").strip()[:200]
    if fetch_reviews and limit <= 0:
        limit = 30
        counts["review_product_cap"] = limit
        counts["hint"] = (
            "同时抓评论且未设「商品上限」时，默认仅处理前 30 个 SKU（避免超时/500）；"
            "全店请先取消评论或填写商品上限"
        )

    pending_commit = 0

    def _process_raw_list(review_page) -> None:
        nonlocal pending_commit
        for raw in raw_list:
            if limit and counts["upserted"] >= limit:
                break
            try:
                norm = normalize_product(raw, base, store.currency or "USD")
                ext = str(norm.get("external_id") or "")
                if ext and ext in memberships:
                    norm["crawl_collections"] = memberships[ext]
                elif handles:
                    norm["crawl_collections"] = []
                if catalog_cat and not handles:
                    norm["product_type"] = catalog_cat
                prod = upsert_product(session, store, norm)
                counts["upserted"] += 1
                pending_commit += 1
                # 评论 Playwright 很慢：必须先 commit 释放 SQLite 写锁，避免与定时任务/同步冲突
                if review_page and prod.handle:
                    _commit_session_with_retry(session)
                    pending_commit = 0
                    try:
                        items = fetch_reviews_playwright_on_page(
                            review_page, base, prod.handle, max_pages=review_max_pages
                        )
                        counts["reviews_added"] += import_playwright_reviews(session, prod, items)
                        _commit_session_with_retry(session)
                    except Exception as exc:
                        session.rollback()
                        counts["review_fetch_errors"] += 1
                        log.debug("SKU 评论失败 %s: %s", prod.handle, exc)
                elif pending_commit >= 10:
                    _commit_session_with_retry(session)
                    pending_commit = 0
            except Exception as exc:
                session.rollback()
                counts["failed"] += 1
                log.exception("商品落库失败: %s", exc)

    if fetch_reviews:
        with _PlaywrightReviewSession() as pw:
            review_page = pw.page if pw.ok else None
            if not pw.ok:
                err = pw.error or "playwright_unavailable"
                counts["review_playwright_error"] = err
                log.warning("Playwright 不可用，仍入库商品（跳过评论）: %s", err)
            _process_raw_list(review_page)
    else:
        _process_raw_list(None)

    if pending_commit:
        _commit_session_with_retry(session)

    now = datetime.now(timezone.utc)
    try:
        snapshot_review_stats(session, store.id, now)
    except Exception as exc:
        log.exception("评论快照写入失败: %s", exc)

    store.last_crawl_at = now
    if catalog_cat:
        store.catalog_category = catalog_cat
    if (store.source or "").strip().lower() in ("manual", "discover", ""):
        store.source = "shopify_crawl"
    session.flush()

    counts["categories"] = _sync_categories_safe(session, store, base)

    comp = session.get(Competitor, store.competitor_id) if store.competitor_id else None
    if comp is not None:
        _refresh_comp_product_count(session, store)
    _commit_session_with_retry(session)

    counts["active_products"] = comp.product_count if comp else counts["upserted"]
    return counts