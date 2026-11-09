"""竞品发现：种子域名探测 + 搜索引擎补充 + 平台/国别/B2B 判定。"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_config
from app.crawler.client import make_client
from app.crawler.shopify import is_shopify, resolve_shopify_store_url
from app.models.competitor import Competitor, Store

log = logging.getLogger(__name__)
_cfg = get_config()


def _normalize_domain(raw: str) -> str:
    d = raw.strip().lower().replace("https://", "").replace("http://", "").replace("www.", "").split("/")[0]
    return d


def country_from_domain(domain: str) -> str:
    tld = domain.rsplit(".", 1)[-1]
    known = {"com": "US", "us": "US", "de": "DE", "fr": "FR", "uk": "UK", "co.uk": "UK", "eu": "EU", "in": "IN", "au": "AU", "ca": "CA", "jp": "JP", "cn": "CN"}
    return known.get(tld, "")


def _guess_b2b(name: str) -> bool:
    n = name.lower()
    return any(k in n for k in ("b2b", "industrial", "wholesale", "distributor", "business", "biz", "pro", "enterprise"))


def fetch_home_title(url: str) -> str:
    try:
        with make_client(timeout=12) as client:
            resp = client.get(url)
            text = resp.text
            import re
            m = re.search(r"<title[^>]*>(.*?)</title>", text, re.DOTALL | re.IGNORECASE)
            return re.sub(r"\s+", " ", m.group(1)).strip()[:200] if m else ""
    except Exception:
        return ""


def assess_domain(session: Session, domain: str, industry: str = "") -> Competitor:
    """探测一个域名，upsert 竞品档案。"""
    domain = _normalize_domain(domain)
    homepage = resolve_shopify_store_url(f"https://{domain}")
    comp = session.scalar(select(Competitor).where(Competitor.domain == domain))
    if comp is None:
        comp = Competitor(name=domain, domain=domain, homepage_url=homepage, industry=industry)
        session.add(comp)
    session.flush()

    comp.country = country_from_domain(domain)
    comp.b2b = _guess_b2b(domain)
    comp.homepage_url = homepage

    ok, ep = is_shopify(homepage)
    comp.is_shopify = ok
    comp.platform = "shopify" if ok else ("unknown" if not ep else "other")

    title = fetch_home_title(homepage)
    if title and not comp.notes:
        comp.notes = title

    store = session.scalar(select(Store).where(Store.competitor_id == comp.id))
    if ok and store is None:
        session.add(Store(competitor_id=comp.id, url=homepage, currency="USD", source="discover"))
    elif ok and store is not None and store.url != homepage:
        store.url = homepage
    comp.status = "discovered"
    session.commit()
    session.refresh(comp)
    return comp


def search_domains(query: str, num: int = 10) -> list[str]:
    """搜索引擎找候选域名（Serper）。无 key 时返回空（依赖手工种子）。"""
    if not _cfg.serper_api_key:
        return []
    try:
        with make_client(timeout=20) as client:
            resp = client.post(_cfg.serper_api_url, json={"q": query, "num": num},
                               headers={"X-API-KEY": _cfg.serper_api_key})
            resp.raise_for_status()
            urls = []
            for item in resp.json().get("organic", []) or []:
                link = item.get("link", "")
                if link:
                    urls.append(_normalize_domain(link))
            return urls[:num]
    except Exception as exc:
        log.warning("搜索失败: %s", exc)
        return []


def discover(session: Session, market_query: str, seeds: list[str] | None = None) -> dict:
    """竞品发现入口：seeds 优先，其次搜索引擎，最后探测记录。"""
    domains = list(dict.fromkeys([_normalize_domain(s) for s in (seeds or [])]))
    if not domains:
        domains = search_domains(market_query)

    results = {"found": [], "failed": []}
    for d in domains:
        try:
            comp = assess_domain(session, d, industry=market_query)
            results["found"].append(comp.as_dict())
        except Exception as exc:
            log.exception("探测失败 %s", d)
            results["failed"].append({"domain": d, "error": str(exc)})
    return results