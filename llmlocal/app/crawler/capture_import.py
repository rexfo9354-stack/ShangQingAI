"""Chrome 扩展收藏（captures）入库。"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.crawler.shopify import upsert_product
from app.models.competitor import Competitor, Store
from app.models.product import Product
from app.models.review import Review, ReviewSnapshot
from app.processors.normalize import _clean_price
from app.services.admin_db import _cleanup_competitor_if_empty
from app.services.product_delete import delete_product_deep

log = logging.getLogger(__name__)

_HANDLE_RE = re.compile(r"/products/([^/?#]+)", re.I)


def _domain_from_url(url: str) -> str:
    if not url:
        return ""
    raw = url if "://" in url else f"https://{url}"
    host = urlparse(raw).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _handle_from_url(url: str) -> str:
    m = _HANDLE_RE.search(url or "")
    return m.group(1) if m else ""


def _slug_handle(title: str, url: str) -> str:
    h = _handle_from_url(url)
    if h:
        return h
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "item").lower()).strip("-")
    return slug[:120] or "item"


def _ext_id(capture: dict, handle: str) -> str:
    cid = str(capture.get("id") or "").strip()
    if cid:
        return f"ext-{cid}"
    digest = hashlib.sha1(f"{capture.get('url', '')}|{handle}".encode()).hexdigest()[:16]
    return f"ext-{digest}"


_PLATFORM_ONLY = frozenset(
    {"shopify", "amazon", "1688", "aliexpress", "temu", "sfcc", "other", "extension", "woocommerce", "unknown", ""}
)


def _product_type_from_capture(capture: dict) -> str:
    name = str(capture.get("categoryName") or capture.get("productCategory") or "").strip()
    if name and name != "未分类":
        return name[:200]
    platform = str(capture.get("platform") or "").strip()
    if platform.lower() not in _PLATFORM_ONLY:
        return platform[:200]
    return "未分类"


def _platform_flags(platform: str) -> tuple[bool, str]:
    p = (platform or "").strip().lower()
    if p == "shopify":
        return True, "shopify"
    return False, "unknown"


def _variant_id_from_url(url: str) -> str:
    try:
        return str(parse_qs(urlparse(url).query).get("variant", [""])[0] or "").strip()
    except Exception:
        return ""


def _pick_primary_variant_detail(details: list[dict], capture: dict) -> dict | None:
    if not details:
        return None
    vid = _variant_id_from_url(str(capture.get("url") or ""))
    if vid:
        for d in details:
            if not isinstance(d, dict):
                continue
            dvid = str(d.get("variantId") or d.get("id") or "")
            if dvid and (dvid == vid or vid.endswith(dvid) or dvid.endswith(vid)):
                return d
    sel = str(capture.get("variant") or capture.get("optionValue") or "").strip()
    if sel:
        for d in details:
            if not isinstance(d, dict):
                continue
            name = str(d.get("name") or "")
            if name == sel or (name and (sel in name or name in sel)):
                return d
    first = details[0]
    return first if isinstance(first, dict) else None


def _build_variants(capture: dict, fallback_price: float, fallback_compare: float | None) -> list[dict]:
    details = capture.get("variantDetails") if isinstance(capture.get("variantDetails"), list) else []
    if details:
        out = []
        for i, d in enumerate(details):
            if not isinstance(d, dict):
                continue
            vid = str(d.get("variantId") or d.get("id") or f"v{i}")
            out.append({
                "external_id": vid,
                "title": str(d.get("name") or capture.get("variant") or f"Variant {i + 1}"),
                "sku": str(d.get("sku") or capture.get("sku") or ""),
                "price": _clean_price(d.get("price") or fallback_price),
                "compare_at_price": _clean_price(d.get("compareAt")) if d.get("compareAt") not in (None, "", "0") else fallback_compare,
                "option1": str(d.get("name") or ""),
                "option2": "",
                "option3": "",
                "available": True,
                "inventory_visible": False,
                "position": i + 1,
                "image_url": str(d.get("image") or d.get("imageUrl") or "")[:500],
            })
        if out:
            return out

    title = str(capture.get("variant") or capture.get("optionValue") or "Default")
    return [{
        "external_id": "default",
        "title": title,
        "sku": str(capture.get("sku") or ""),
        "price": fallback_price,
        "compare_at_price": fallback_compare,
        "option1": title,
        "option2": "",
        "option3": "",
        "available": True,
        "inventory_visible": False,
        "position": 1,
        "image_url": str(capture.get("productImage") or capture.get("image") or "")[:500],
    }]


def capture_to_raw(capture: dict, base_url: str) -> dict | None:
    url = str(capture.get("url") or "").strip()
    title = str(capture.get("title") or "").strip()
    if not url and not title:
        return None
    if not url:
        url = base_url

    handle = _slug_handle(title, url)
    details = capture.get("variantDetails") if isinstance(capture.get("variantDetails"), list) else []
    primary = _pick_primary_variant_detail([d for d in details if isinstance(d, dict)], capture)
    price = _clean_price(capture.get("priceAtCapture") or capture.get("price") or 0)
    compare_raw = capture.get("compareAtPrice") or capture.get("compare_at_price")
    compare = _clean_price(compare_raw) if compare_raw not in (None, "", "0") else None
    if primary:
        p = _clean_price(primary.get("price"))
        if p:
            price = p
        c = primary.get("compareAt") or primary.get("compare_at_price")
        if c not in (None, "", "0"):
            compare = _clean_price(c)
    variants = _build_variants(capture, price, compare)
    if variants and price == 0:
        price = variants[0]["price"]
        compare = variants[0].get("compare_at_price")

    images = []
    img = capture.get("productImage") or capture.get("image")
    if img:
        images.append(str(img))

    tags = []
    note = str(capture.get("note") or "").strip()
    if note:
        tags.append(note[:80])
    ctx = str(capture.get("sourceContext") or "").strip()
    if ctx:
        tags.append(ctx[:80])

    return {
        "external_id": _ext_id(capture, handle),
        "handle": handle,
        "title": title or handle,
        "url": url if "/products/" in url else f"{base_url.rstrip('/')}/products/{handle}",
        "description": str(capture.get("description") or ""),
        "vendor": str(capture.get("platform") or ""),
        "product_type": _product_type_from_capture(capture),
        "tags": tags,
        "images": images,
        "options": [],
        "price": price,
        "compare_at_price": compare,
        "currency": "USD",
        "shopify_created_at": None,
        "shopify_updated_at": None,
        "variants": variants,
    }


def _ensure_store(session: Session, domain: str, capture: dict) -> Store | None:
    if not domain:
        return None
    is_shopify, platform = _platform_flags(str(capture.get("platform") or ""))
    homepage = f"https://{domain}"

    comp = session.scalar(select(Competitor).where(Competitor.domain == domain))
    if comp is None:
        brand = domain.split(".")[0].replace("-", " ").title() or domain
        comp = Competitor(
            name=brand,
            domain=domain,
            homepage_url=homepage,
            industry="extension-import",
            platform="shopify" if is_shopify else platform,
            is_shopify=is_shopify,
            status="active",
        )
        session.add(comp)
        session.flush()
    else:
        if is_shopify:
            comp.is_shopify = True
            comp.platform = "shopify"
        comp.status = "active"

    store = session.scalar(select(Store).where(Store.competitor_id == comp.id, Store.url == homepage))
    if store is None:
        store = Store(competitor_id=comp.id, url=homepage, currency="USD", source="extension")
        session.add(store)
        session.flush()
    return store


_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %b %Y",
    "%d %B %Y",
)


def _parse_review_date(value) -> datetime | None:
    """扩展评论日期 → datetime；无法识别返回 None（不猜日期）。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    raw = str(value).strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    cleaned = re.sub(r"\s+at\s+.*$", "", raw, flags=re.I).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _review_text_from_item(item: dict) -> str:
    body = str(item.get("body") or item.get("content") or item.get("text") or "").strip()
    title = str(item.get("title") or "").strip()
    if body and title and title != body:
        return f"{title}\n{body}"[:4000]
    return (body or title)[:4000]


def _import_reviews(session: Session, product_id: int, capture: dict) -> int:
    items = capture.get("reviewItems") if isinstance(capture.get("reviewItems"), list) else []
    if not items:
        summary = capture.get("reviewSummary")
        if isinstance(summary, dict) and summary.get("display"):
            items = [{"content": summary.get("display", ""), "rating": summary.get("rating") or 0}]
        else:
            return 0

    cap_id = str(capture.get("id") or product_id)
    n = 0
    for i, item in enumerate(items[:500]):
        if not isinstance(item, dict):
            continue
        content = _review_text_from_item(item)
        if not content:
            continue
        author = str(item.get("author") or "").strip()
        digest = hashlib.sha1(f"{author}|{content[:240]}".encode()).hexdigest()[:16]
        ext = f"ext-rev-{cap_id}-{digest}"
        exists = session.scalar(select(Review).where(Review.product_id == product_id, Review.external_id == ext))
        if exists:
            continue
        try:
            rating = int(round(float(item.get("rating") or 0)))
        except (TypeError, ValueError):
            rating = 0
        session.add(Review(
            product_id=product_id,
            external_id=ext,
            source="extension",
            author=author,
            title=str(item.get("title") or "")[:400],
            rating=max(0, min(5, rating)),
            content=content,
            review_date=_parse_review_date(
                item.get("date") or item.get("datePublished") or item.get("created_at")
            ),
            analyzed=False,
        ))
        n += 1
    return n


def _refresh_review_snapshot(session: Session, product_id: int) -> None:
    """评论入库后补写当日快照：/api/trends/reviews 只读快照，扩展路径原本不产生。"""
    session.flush()
    cnt, avg = session.execute(
        select(func.count(Review.id), func.avg(Review.rating)).where(Review.product_id == product_id)
    ).one()
    session.add(ReviewSnapshot(
        product_id=product_id,
        crawl_time=datetime.now(timezone.utc),
        review_count=int(cnt or 0),
        avg_rating=round(float(avg or 0), 2),
    ))


def capture_external_id(capture_id: str) -> str:
    return f"ext-{capture_id}"


def delete_captures(session: Session, capture_ids: list[str], *, all_extension: bool = False) -> dict:
    """按扩展 capture.id 删除对应商品（external_id = ext-{id}）。"""
    deleted = 0
    not_found = 0
    capture_ids = [str(x).strip() for x in (capture_ids or []) if str(x).strip()]

    if all_extension:
        prods = list(session.scalars(select(Product).where(Product.external_id.like("ext-%"))).all())
    else:
        prods = []
        seen: set[int] = set()
        for cid in capture_ids:
            ext = capture_external_id(cid)
            rows = session.scalars(
                select(Product).where(
                    or_(
                        Product.external_id == ext,
                        Product.external_id.like(f"{ext}::%"),
                    )
                )
            ).all()
            for prod in rows:
                if prod.id not in seen:
                    seen.add(prod.id)
                    prods.append(prod)

    competitors_touched: set[int] = set()
    for prod in prods:
        competitor_id = prod.store.competitor_id if prod.store else None
        delete_product_deep(session, prod.id)
        deleted += 1
        if competitor_id:
            competitors_touched.add(competitor_id)

    competitors_removed = 0
    for comp_id in competitors_touched:
        if _cleanup_competitor_if_empty(session, comp_id):
            competitors_removed += 1

    if not all_extension:
        found_bases = set()
        for p in prods:
            ext = p.external_id or ""
            if ext.startswith("ext-"):
                found_bases.add(ext[4:].split("::")[0])
        not_found = sum(1 for cid in capture_ids if cid not in found_bases)

    session.commit()
    return {
        "ok": True,
        "deleted": deleted,
        "not_found": not_found,
        "competitors_removed": competitors_removed,
    }


def import_captures(session: Session, records: list[dict]) -> dict:
    """批量导入扩展收藏。返回 added / updated / skipped 统计。"""
    added = updated = skipped = reviews = 0
    errors: list[dict] = []
    synced: list[dict] = []
    review_done: set[str] = set()

    for rec in records:
        if not isinstance(rec, dict):
            skipped += 1
            continue
        url = str(rec.get("url") or "").strip()
        domain = str(rec.get("siteDomain") or rec.get("domain") or "").strip().lower()
        if domain.startswith("www."):
            domain = domain[4:]
        if not domain:
            domain = _domain_from_url(url)
        if not domain:
            skipped += 1
            errors.append({"id": rec.get("id"), "error": "missing_url"})
            continue
        try:
            store = _ensure_store(session, domain, rec)
            if not store:
                skipped += 1
                continue
            raw = capture_to_raw(rec, store.url)
            if not raw:
                skipped += 1
                continue
            existed = session.scalar(
                select(Product).where(Product.store_id == store.id, Product.external_id == raw["external_id"])
            )
            prod = upsert_product(session, store, raw)
            base_cid = str(rec.get("id") or "").split("::")[0]
            if base_cid and base_cid not in review_done:
                imported = _import_reviews(session, prod.id, rec)
                reviews += imported
                review_done.add(base_cid)
                if imported:
                    _refresh_review_snapshot(session, prod.id)
            synced.append({
                "capture_id": rec.get("id"),
                "product_id": prod.id,
                "external_id": raw["external_id"],
            })
            if existed:
                updated += 1
            else:
                added += 1
        except Exception as exc:
            log.exception("import capture failed")
            errors.append({"id": rec.get("id"), "error": str(exc)[:200]})
            skipped += 1

    session.commit()
    return {
        "ok": True,
        "total": len(records),
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "reviews": reviews,
        "synced": synced,
        "errors": errors[:20],
    }
