"""Web / SEO 采集：抓竞品首页与商品页，写 pages + seo 表。"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone

from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crawler.client import make_client
from app.models.competitor import Competitor
from app.models.product import Product
from app.models.web import Page, SeoRecord

log = logging.getLogger(__name__)

_SKIP_EXT = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".pdf", ".zip", ".mp4", ".mp3", ".woff", ".woff2", ".ttf")


def _hash(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8", errors="ignore")).hexdigest()


def extract_seo(html: str, url: str) -> dict:
    """从 HTML 抽取 SEO 字段：title / meta description / h1 / keywords / 词数。"""
    soup = BeautifulSoup(html, "lxml")
    title = (soup.title.get_text(strip=True) if soup.title else "")[:400]

    meta_desc = ""
    for m in soup.find_all("meta"):
        k = (m.get("name") or "").lower()
        if k == "description":
            meta_desc = (m.get("content") or "").strip()
            break

    keywords = ""
    for m in soup.find_all("meta"):
        k = (m.get("name") or "").lower()
        if k in ("keywords", "meta-keywords"):
            keywords = (m.get("content") or "").strip()
            break

    h1 = (soup.find("h1").get_text(" ", strip=True) if soup.find("h1") else "")[:400]

    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    word_count = len([w for w in text.split(" ") if w])
    return {
        "url": url,
        "title": title,
        "meta_description": meta_desc[:2000],
        "h1": h1,
        "keywords": keywords[:2000],
        "word_count": word_count,
        "content": text[:8000],
    }


def upsert_seo(session: Session, competitor_id: int, url: str, data: dict, now: datetime) -> None:
    rec = session.scalar(select(SeoRecord).where(SeoRecord.competitor_id == competitor_id, SeoRecord.url == url))
    if rec is None:
        rec = SeoRecord(competitor_id=competitor_id, url=url, first_seen=now)
        session.add(rec)
    rec.title = data.get("title", "")
    rec.meta_description = data.get("meta_description", "")
    rec.h1 = data.get("h1", "")
    rec.keywords = data.get("keywords", "")
    rec.word_count = data.get("word_count", 0)
    rec.indexed = bool(data.get("title"))
    rec.last_seen = now


def upsert_page(session: Session, competitor_id: int, url: str, kind: str, data: dict, now: datetime) -> None:
    page = session.scalar(select(Page).where(Page.competitor_id == competitor_id, Page.url == url))
    if page is None:
        page = Page(competitor_id=competitor_id, url=url, kind=kind)
        session.add(page)
    page.title = data.get("title", "")
    page.h1 = data.get("h1", "")
    page.content_hash = _hash(data.get("content", ""))
    page.content = data.get("content", "")
    page.crawled_at = now


def fetch_url(url: str) -> str | None:
    """抓页面 HTML；非 HTML 或失败返回 None。"""
    try:
        with make_client(timeout=15) as client:
            resp = client.get(url)
            if resp.status_code != 200:
                log.debug("抓取失败 %s -> %s", url, resp.status_code)
                return None
            ctype = resp.headers.get("content-type", "")
            if "html" not in ctype and "text/" not in ctype:
                return None
            return resp.text
    except Exception as exc:
        log.debug("抓取异常 %s: %s", url, exc)
        return None


def crawl_page(session: Session, competitor_id: int, url: str, kind: str = "page") -> dict | None:
    """抓单页并写 seo + pages。返回抽取字段或 None。"""
    html = fetch_url(url)
    if not html:
        return None
    now = datetime.now(timezone.utc)
    data = extract_seo(html, url)
    upsert_seo(session, competitor_id, url, data, now)
    upsert_page(session, competitor_id, url, kind, data, now)
    session.commit()
    return data


def crawl_competitor_seo(session: Session, competitor_id: int, limit: int = 10, crawl_products: bool = True) -> dict:
    """采集竞品首页 + 商品页 SEO 数据。"""
    comp = session.get(Competitor, competitor_id)
    if comp is None:
        return {"error": "竞品不存在"}
    stats = {"homepage": False, "pages": 0, "products": 0, "failed": 0}

    homepage = comp.homepage_url
    if homepage:
        ok = crawl_page(session, competitor_id, homepage, kind="home")
        stats["homepage"] = bool(ok)

    if crawl_products:
        for p in _store_products(session, competitor_id, limit):
            url = p.url
            if not url or url.lower().endswith(_SKIP_EXT):
                continue
            if stats["products"] >= limit:
                break
            if crawl_page(session, competitor_id, url, kind="product"):
                stats["products"] += 1
            else:
                stats["failed"] += 1

    stats["pages"] = stats["products"] + (1 if stats["homepage"] else 0)
    return {"competitor": comp.name, "homepage": comp.homepage_url, "stats": stats}


def _store_products(session: Session, competitor_id: int, limit: int) -> list[Product]:
    from app.models.competitor import Store

    return session.scalars(
        select(Product)
        .join(Store, Product.store_id == Store.id)
        .where(Store.competitor_id == competitor_id, Product.status == "active")
        .order_by(Product.id)
        .limit(limit)
    ).all()