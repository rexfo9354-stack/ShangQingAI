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
            from html import unescape
            m = re.search(r"<title[^>]*>(.*?)</title>", text, re.DOTALL | re.IGNORECASE)
            return unescape(re.sub(r"\s+", " ", m.group(1)).strip())[:200] if m else ""
    except Exception:
        return ""


# 常见站点前缀/地区子域：归并到根域，避免同品牌重复建竞品
_ROOT_PREFIXES = {
    "www", "m", "shop", "store", "buy",
    "us", "uk", "eu", "de", "fr", "es", "it", "nl", "se", "pl", "jp", "au", "ca", "mx",
    "intl", "global",
}


def _root_domain(domain: str) -> str:
    """剥离前缀与地区子域：uk.xtool.com / store.commarker.com → 根域。"""
    parts = (domain or "").lower().strip(".").split(".")
    while len(parts) > 2 and parts[0] in _ROOT_PREFIXES:
        parts = parts[1:]
    return ".".join(parts)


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
    """竞品发现入口：seeds 优先，其次搜索引擎，最后探测记录。

    子域归并：同一根域只保留一个竞品；若根域已有记录，地区子域合并到已有竞品。
    """
    domains = list(dict.fromkeys([_normalize_domain(s) for s in (seeds or [])]))
    if not domains:
        domains = search_domains(market_query)
    # 根域优先：同批同时出现 xtool.com 与 uk.xtool.com 时，以主域为归属
    domains.sort(key=lambda d: d != _root_domain(d))

    results = {"found": [], "failed": [], "merged": []}
    existing: dict[str, Competitor] = {}
    for comp in session.scalars(select(Competitor)).all():
        existing.setdefault(_root_domain(comp.domain), comp)
    found_ids: set[int] = set()

    for d in domains:
        root = _root_domain(d)
        owner = existing.get(root)
        if owner is not None and owner.domain != d:
            results["merged"].append({"domain": d, "merged_into": owner.domain})
            if owner.id not in found_ids:
                found_ids.add(owner.id)
                results["found"].append(owner.as_dict())
            continue
        try:
            comp = assess_domain(session, d, industry=market_query)
            existing[root] = comp
            if comp.id not in found_ids:
                found_ids.add(comp.id)
                results["found"].append(comp.as_dict())
        except Exception as exc:
            log.exception("探测失败 %s", d)
            results["failed"].append({"domain": d, "error": str(exc)})
    return results