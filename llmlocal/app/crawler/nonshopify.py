"""非 Shopify 站点采集：站点地图 / 分类页发现 + schema.org JSON-LD 解析。

适配逻辑（不依赖 Shopify products.json）：
1. 首页导航识别分类页 → 抓分类页里的商品链接，同时得到「分类 → 商品」归属；
2. 分类页不足时补站点地图（sitemap.xml，含 Shopify 型的 /api/sitemap_*.xml 索引）；
3. 逐个商品页解析 JSON-LD `Product`（名称 / 价格 / 币种 / 图片 / SKU / 品牌 / 分类），
   缺失时退到 og:* 与 itemprop=price；
4. 商品写入 products（platform 标记为站点平台），分类写入 categories 并回填
   products.crawl_collections。未取到的字段保持空值，界面显示「暂无数据」。
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_config
from app.crawler.client import _UA_SET, build_browser_headers, cf_challenged, make_client
from app.crawler.shopify import upsert_product
from app.crawler.shopify_fallback import _iter_products
from app.models.competitor import Category, Competitor, Store
from app.models.product import Product

log = logging.getLogger(__name__)
_cfg = get_config()

# 部分非 Shopify 站点对 python-httpx UA 直接 403：此处用常规浏览器 UA（仍遵守限速）
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
DEFAULT_MAX_PRODUCTS = 200
MAX_CATEGORY_PAGES = 24

_LD_RE = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I
)
_PRODUCT_PATH_RE = re.compile(
    r"(/products?/|/productStyle/|/content_prod/|/item/|/dp/|/p/|/goods/|/pi/"
    r"|/[^/]+/1/\d+(?:/|$))",
    re.I,
)
_NON_CATEGORY_RE = re.compile(
    r"(cart|basket|checkout|login|logout|account|register|wishlist|compare|search|"
    r"contact|about|delivery|returns?|privacy|cookie|terms|policy|faq|blog|article|"
    r"news|stores?|brands?|help|support|shipping|payment|sitemap|feed|api/|my-lists|/my$)",
    re.I,
)
# sitemap 分类页只认明确的分类标记，避免把 welcome / sell / accessibility 等静态页当分类
_SITEMAP_CATEGORY_RE = re.compile(
    r"(/collections?/|/content_cat/|/categor(?:y|ies)/|/c/|/brand/|/shop/|/3/\d+(?:/|$))",
    re.I,
)
_SKIP_EXT = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".pdf", ".zip",
    ".xml", ".css", ".js", ".ico", ".woff", ".woff2", ".mp4",
)
_IN_STOCK = {"instock", "in_stock", "limitedavailability", "onlineonly"}


def _host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().replace("www.", "")
    except Exception:
        return ""


def _clean_url(url: str, base: str) -> str:
    """同站 URL 规范化：去 fragment / 查询串，补全相对路径。"""
    try:
        full = urljoin(base, (url or "").strip())
        parsed = urlparse(full)
        if parsed.scheme not in ("http", "https"):
            return ""
        return parsed._replace(fragment="", query="").geturl().rstrip("/")
    except Exception:
        return ""


def _is_product_path(path: str) -> bool:
    p = (path or "").lower()
    if not p or p == "/" or p.endswith(_SKIP_EXT):
        return False
    return bool(_PRODUCT_PATH_RE.search(p))


def _is_category_path(path: str) -> bool:
    p = (path or "").lower()
    if not p or p == "/" or p.endswith(_SKIP_EXT):
        return False
    if _is_product_path(p) or _NON_CATEGORY_RE.search(p):
        return False
    return len(p) < 120


def _slug_title(path: str) -> str:
    """URL 路径 → 可读分类名（无法解析时用最后一段）。"""
    parts = [p for p in (path or "").split("/") if p and not p.isdigit()]
    seg = parts[-1] if parts else ""
    seg = re.sub(r"\.(html?|php|aspx?)$", "", seg, flags=re.I)
    return re.sub(r"[\-_]+", " ", seg).strip().title()[:200]


def _text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip() if el else ""


def _to_price(value: Any) -> float | None:
    try:
        price = float(str(value).replace(",", "").replace("£", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None
    return price if price > 0 else None


def _offer_list(offer: Any) -> list[dict]:
    if isinstance(offer, list):
        return [o for o in offer if isinstance(o, dict)]
    return [offer] if isinstance(offer, dict) else []


def _first_image(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list) and value:
        return _first_image(value[0])
    if isinstance(value, dict):
        return str(value.get("url") or value.get("contentUrl") or "").strip()
    return ""


def _brand_name(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return str(value.get("name") or "").strip()
    return ""


def _category_of(value: Any) -> str:
    if isinstance(value, list):
        value = value[0] if value else ""
    raw = str(value or "").strip()
    if not raw:
        return ""
    # 「A > B > C」只取末级，便于跨站对齐
    return re.split(r"\s*(?:>|›|/)\s*", raw)[-1].strip()[:200]


def parse_product_page(html: str, url: str) -> dict | None:
    """从商品页 HTML 解析名称/价格/币种/图片/品牌/分类；无标题时返回 None。"""
    soup = BeautifulSoup(html or "", "lxml")
    title = ""
    description = ""
    price: float | None = None
    currency = ""
    image = ""
    sku = ""
    brand = ""
    category = ""
    breadcrumb = ""
    available = False

    for block in _LD_RE.findall(html or ""):
        try:
            data = json.loads(html_lib.unescape(block.strip()))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and str(data.get("@type") or "").lower() == "breadcrumblist":
            names = [
                str(item.get("name") or (item.get("item") or {}).get("name") or "").strip()
                for item in (data.get("itemListElement") or [])
                if isinstance(item, dict)
            ]
            names = [n for n in names if n]
            if len(names) >= 2:
                breadcrumb = names[-2][:200]
        for product in _iter_products(data):
            title = title or str(product.get("name") or "").strip()
            description = description or str(product.get("description") or "").strip()
            image = image or _first_image(product.get("image"))
            sku = sku or str(product.get("sku") or "").strip()
            brand = brand or _brand_name(product.get("brand"))
            category = category or _category_of(product.get("category"))
            for offer in _offer_list(product.get("offers")):
                p = _to_price(offer.get("price") or offer.get("lowPrice"))
                if p is not None and (price is None or p < price):
                    price = p
                currency = currency or str(offer.get("priceCurrency") or "").strip()
                availability = str(offer.get("availability") or "").rsplit("/", 1)[-1].lower()
                if availability in _IN_STOCK:
                    available = True

    og = soup.find("meta", attrs={"property": "og:title"})
    title = title or (og.get("content", "").strip() if og else "")
    if not title and soup.title:
        title = _text(soup.title)
    if not title and soup.h1:
        title = _text(soup.h1)

    if not breadcrumb:
        for el in soup.select('[itemtype*="BreadcrumbList"]'):
            names = [n for n in (_text(x) for x in el.select('[itemprop="name"]')) if n]
            if len(names) >= 2:
                breadcrumb = names[-2][:200]
                break

    if price is None:
        for prop in ("product:price:amount", "og:price:amount"):
            meta = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
            price = _to_price(meta.get("content") if meta else None)
            if price is not None:
                break
    if price is None:
        meta = soup.find(attrs={"itemprop": "price"})
        if meta is not None:
            price = _to_price(meta.get("content") or _text(meta))
    if not currency:
        for prop in ("product:price:currency", "og:price:currency"):
            meta = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
            currency = (meta.get("content") or "").strip() if meta else ""
            if currency:
                break
    if not image:
        og_img = soup.find("meta", attrs={"property": "og:image"})
        image = (og_img.get("content") or "").strip() if og_img else ""
    if not description:
        desc = soup.find("meta", attrs={"name": "description"})
        description = (desc.get("content") or "").strip() if desc else ""

    title = re.sub(r"\s+", " ", title).strip()[:400]
    if not title:
        return None
    return {
        "title": title,
        "description": description[:8000],
        "price": price,
        "currency": currency,
        "image": image,
        "sku": sku[:100],
        "brand": brand[:200],
        "category": category or breadcrumb,
        "available": available,
    }


def _collect_links(html: str, base: str) -> tuple[list[str], list[str]]:
    """页面链接 → (商品 URL, 分类 URL)，保持出现顺序并去重。"""
    soup = BeautifulSoup(html or "", "lxml")
    products: list[str] = []
    categories: list[str] = []
    host = _host(base)
    seen_p: set[str] = set()
    seen_c: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        full = _clean_url(href, base)
        if not full or _host(full) != host:
            continue
        path = urlparse(full).path
        if _is_product_path(path):
            if full not in seen_p:
                seen_p.add(full)
                products.append(full)
        elif _is_category_path(path):
            if full not in seen_c:
                seen_c.add(full)
                categories.append(full)
    return products, categories


def _sitemap_catalog(base: str, client, max_children: int = 4) -> tuple[list[str], list[str]]:
    """解析 sitemap（含索引型），返回 (商品 URL, 分类 URL)。"""
    root = (base or "").rstrip("/")
    if not root:
        return [], []
    try:
        resp = client.get(f"{root}/sitemap.xml")
    except Exception as exc:
        log.debug("sitemap 获取失败 %s: %s", root, exc)
        return [], []
    if resp.status_code != 200:
        return [], []
    locs = [html_lib.unescape(u).strip() for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", resp.text or "")]
    children = [u for u in locs if u.lower().endswith(".xml")]
    if children:
        collected: list[str] = []
        # 商品 sitemap 优先，避免把页面/图片 sitemap 全抓一遍
        ordered = sorted(children, key=lambda u: 0 if "product" in u.lower() else 1)[:max_children]
        for child in ordered:
            try:
                sub = client.get(child)
            except Exception:
                continue
            if sub.status_code != 200:
                continue
            collected.extend(
                html_lib.unescape(u).strip()
                for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", sub.text or "")
            )
        locs = collected
    products: list[str] = []
    categories: list[str] = []
    seen_p: set[str] = set()
    seen_c: set[str] = set()
    for url in locs:
        path = urlparse(url).path
        if _is_product_path(path):
            if url not in seen_p:
                seen_p.add(url)
                products.append(url)
        elif _is_category_path(path) and _SITEMAP_CATEGORY_RE.search(path):
            if url not in seen_c:
                seen_c.add(url)
                categories.append(url)
    return products, categories


def discover_catalog(base: str, client, max_categories: int = MAX_CATEGORY_PAGES) -> dict:
    """首页分类页 → 商品链接与分类归属；不足时补 sitemap。"""
    result: dict[str, Any] = {
        "product_urls": [],
        "categories": [],  # [{name, url, product_count}]
        "memberships": {},  # product_url -> [分类名]
        "source": [],
    }
    seen_products: set[str] = set()
    seen_cat_urls: set[str] = set()

    def _add_product(url: str, category: str = "") -> None:
        if url not in seen_products:
            seen_products.add(url)
            result["product_urls"].append(url)
        if category:
            names = result["memberships"].setdefault(url, [])
            if category not in names:
                names.append(category)

    try:
        home = client.get(base)
        home_html = home.text if home.status_code == 200 else ""
    except Exception as exc:
        log.debug("首页获取失败 %s: %s", base, exc)
        home_html = ""

    home_products, cat_links = _collect_links(home_html, base)
    for url in home_products:
        _add_product(url)
    if home_products or cat_links:
        result["source"].append("homepage")

    category_rows: list[dict] = []
    for cat_url in cat_links[: max(1, max_categories)]:
        if cat_url in seen_cat_urls:
            continue
        seen_cat_urls.add(cat_url)
        try:
            page = client.get(cat_url)
        except Exception:
            continue
        if page.status_code != 200:
            continue
        soup = BeautifulSoup(page.text, "lxml")
        name = _text(soup.find("h1")) or _text(soup.title) or _slug_title(urlparse(cat_url).path)
        name = re.sub(r"\s*[|–-]\s*[^|–-]{0,60}$", "", name).strip()[:200] or _slug_title(
            urlparse(cat_url).path
        )
        products, _ = _collect_links(page.text, base)
        for url in products:
            _add_product(url, name)
        category_rows.append({"name": name, "url": cat_url, "product_count": len(products)})

    if len(result["product_urls"]) < 10:
        sitemap_products, sitemap_cats = _sitemap_catalog(base, client)
        for url in sitemap_products:
            _add_product(url)
        for url in sitemap_cats:
            if url in seen_cat_urls:
                continue
            seen_cat_urls.add(url)
            category_rows.append(
                {"name": _slug_title(urlparse(url).path), "url": url, "product_count": 0}
            )
        if sitemap_products or sitemap_cats:
            result["source"].append("sitemap")

    result["categories"] = category_rows
    return result


def _currency_for(comp: Competitor, store: Store | None, detected: str) -> str:
    if detected:
        return detected[:10].upper()
    country = (comp.country or "").strip().upper()
    if country in ("UK", "GB", "UNITED KINGDOM", "BRITAIN"):
        return "GBP"
    if country in ("DE", "FR", "IT", "ES", "NL", "EU"):
        return "EUR"
    return (store.currency if store else "") or "USD"


def _external_id(url: str, sku: str) -> str:
    if sku:
        return f"sku:{sku}"[:100]
    return "url:" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:24]


def _handle_from(title: str, url: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    if slug:
        return slug[:200]
    tail = [p for p in urlparse(url).path.split("/") if p]
    return (tail[-1] if tail else "item")[:200]


def sync_categories(session: Session, store: Store, rows: list[dict]) -> dict:
    """分类页 / sitemap 发现结果落库；按 store_id + slug 幂等更新。"""
    existing = {
        (c.slug or ""): c
        for c in session.scalars(select(Category).where(Category.store_id == store.id)).all()
    }
    seen: set[str] = set()
    synced = 0
    for row in rows:
        name = (row.get("name") or "").strip()[:200]
        url = (row.get("url") or "").strip()[:500]
        if not name or not url:
            continue
        slug = (urlparse(url).path.rstrip("/").split("/")[-1] or name)[:200]
        key = slug or name
        if key in seen:
            continue
        seen.add(key)
        cat = existing.get(key)
        if cat is None:
            cat = Category(store_id=store.id, slug=key)
            session.add(cat)
            existing[key] = cat
        cat.name = name
        cat.url = url
        cat.product_count = int(row.get("product_count") or 0)
        synced += 1
    session.flush()
    return {"categories": synced}


def _commit_item(session: Session) -> bool:
    for attempt in range(3):
        try:
            session.commit()
            return True
        except OperationalError:
            session.rollback()
            if attempt == 2:
                return False
    return False


def crawl_non_shopify_store(
    session: Session,
    comp: Competitor,
    max_products: int = 0,
) -> dict:
    """非 Shopify 站点采集：发现商品 → JSON-LD 解析 → 写库（含分类）。"""
    store = session.scalar(select(Store).where(Store.competitor_id == comp.id))
    base = ((store.url if store else "") or comp.homepage_url or f"https://{comp.domain}").strip().rstrip("/")
    if not base:
        return {"ok": False, "reason": "no_url", "hint": "竞品缺少可用网址"}
    if store is None:
        store = Store(competitor_id=comp.id, url=base, source="generic_crawl")
        session.add(store)
        session.flush()

    counts: dict[str, Any] = {
        "ok": True,
        "store_url": base,
        "discovered": 0,
        "upserted": 0,
        "failed": 0,
        "categories": 0,
        "limit_applied": 0,
        "reason": "",
    }
    client = make_client(timeout=30)
    try:
        catalog = discover_catalog(base, client)
        urls = catalog["product_urls"]
        counts["discovered"] = len(urls)
        counts["discovery_source"] = catalog["source"]
        cap = max(0, int(max_products or 0)) or int(_cfg.crawler_max_products or 0) or DEFAULT_MAX_PRODUCTS
        if len(urls) > cap:
            urls = urls[:cap]
            counts["limit_applied"] = cap
            counts["truncated"] = True
        else:
            counts["limit_applied"] = len(urls)
        if not urls:
            counts["reason"] = "no_products_found"
            counts["hint"] = "未在首页分类页或站点地图中发现商品链接，可在该站补充商品页后重试"
            return counts

        memberships = catalog["memberships"]
        delay = float(getattr(_cfg, "crawler_nonshopify_delay", 0.4) or 0)
        blocked = 0
        fingerprint_idx = None  # None = 每次随机；设成整数则固定（拦截后换一套）
        for idx, url in enumerate(urls):
            if idx and delay:
                time.sleep(delay)
            headers = build_browser_headers(pick=fingerprint_idx)
            try:
                resp = client.get(url, headers=headers)
            except Exception as exc:
                counts["failed"] += 1
                log.debug("商品页请求失败 %s: %s", url, exc)
                continue
            body_head = (resp.text or "")[:4000].lower()
            challenged = cf_challenged(resp.status_code, resp.headers, body_head)
            if challenged:
                # 拦截 → 延迟 + 换指纹重试 1 次
                blocked += 1
                log.info("Cloudflare 拦截 %s（status=%s, blocked=%s），延迟重试",
                         url, resp.status_code, blocked)
                time.sleep(3.0 + min(blocked * 1.5, 5.0))  # 3-8s
                # 换一套指纹（用 int() 规避 None 的 random）
                fingerprint_idx = (int(fingerprint_idx if fingerprint_idx is not None else -1) + 1) % len(_UA_SET)
                retry_headers = build_browser_headers(pick=fingerprint_idx)
                try:
                    resp2 = client.get(url, headers=retry_headers)
                except Exception as exc:
                    log.debug("拦截后重试也失败 %s: %s", url, exc)
                    counts["failed"] += 1
                    counts["blocked_pages"] = blocked
                    if blocked >= 3:
                        counts["blocked"] = True
                        counts["hint"] = (
                            "站点启用了 Cloudflare 人机校验，连续 3 个商品页被拦截；"
                            "已入库商品保留，可更换住宅代理（CRAWLER_PROXY_URL）或稍后重试"
                        )
                        break
                    continue
                body_head2 = (resp2.text or "")[:4000].lower()
                challenged = cf_challenged(resp2.status_code, resp2.headers, body_head2)
                if challenged:
                    counts["failed"] += 1
                    counts["blocked_pages"] = blocked
                    if blocked >= 3:
                        counts["blocked"] = True
                        counts["hint"] = (
                            "站点启用了 Cloudflare 人机校验，连续 3 个商品页被拦截；"
                            "已入库商品保留，可更换住宅代理（CRAWLER_PROXY_URL）或稍后重试"
                        )
                        break
                    continue
                resp = resp2
                # 重试成功 → 让后续请求继续用这套指纹
                headers = retry_headers
                fingerprint_idx = fingerprint_idx
            if resp.status_code != 200 or "html" not in (resp.headers.get("content-type", "") or ""):
                counts["failed"] += 1
                continue
            data = parse_product_page(resp.text, url)
            if not data:
                counts["failed"] += 1
                continue
            category_names = list(memberships.get(url, []))
            if data.get("category") and data["category"] not in category_names:
                category_names.insert(0, data["category"])
            price = float(data["price"]) if data.get("price") is not None else 0.0
            raw = {
                "external_id": _external_id(url, data.get("sku") or ""),
                "handle": _handle_from(data["title"], url),
                "title": data["title"],
                "url": url,
                "description": data.get("description") or "",
                "vendor": data.get("brand") or "",
                "product_type": (category_names[0] if category_names else "")[:200],
                "platform": (comp.platform or "").lower() if comp.platform not in ("", "unknown") else "other",
                "crawl_collections": category_names,
                "tags": [],
                "images": [data["image"]] if data.get("image") else [],
                "options": [],
                "price": price,
                "compare_at_price": None,
                "currency": _currency_for(comp, store, data.get("currency") or ""),
                "variants": [],
            }
            try:
                upsert_product(session, store, raw)
                counts["upserted"] += 1
            except Exception as exc:
                session.rollback()
                counts["failed"] += 1
                log.warning("非 Shopify 商品落库失败 %s: %s", url, exc)
                continue
            if (idx + 1) % 10 == 0 and not _commit_item(session):
                counts["hint"] = "部分商品写入遇到数据库锁，已跳过该批次"

        counts.update(sync_categories(session, store, catalog["categories"]))
        store.last_crawl_at = datetime.now(timezone.utc)
        store.source = "generic_crawl"
        session.flush()
        comp.product_count = int(
            session.scalar(
                select(func.count())
                .select_from(Product)
                .where(Product.store_id == store.id, Product.status == "active")
            )
            or 0
        )
        if not _commit_item(session):
            counts["reason"] = "db_locked"
        counts["active_products"] = comp.product_count
        counts["hint"] = counts.get("hint") or (
            "非 Shopify 站点按分类页/站点地图发现商品并解析 JSON-LD；"
            "单轮上限可在「商品上限」调整，价格未公开的商品显示暂无数据"
        )
        return counts
    except Exception as exc:
        session.rollback()
        log.exception("非 Shopify 采集失败 %s", base)
        counts["ok"] = False
        counts["reason"] = "failed"
        counts["error"] = str(exc)
        return counts
    finally:
        client.close()
