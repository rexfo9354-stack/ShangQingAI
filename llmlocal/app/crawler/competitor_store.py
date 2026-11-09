"""竞品 / 店铺采集前就绪（URL 解析、去重、与 DB 对齐）。"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.crawler.discovery import assess_domain
from app.crawler.shopify import is_shopify, resolve_shopify_store_url
from app.models.competitor import Competitor, Store

log = logging.getLogger(__name__)


def prepare_store_url(session: Session, store: Store, comp: Competitor | None = None) -> str:
    """将店铺 URL 解析为可拉 products.json 的根地址，并写回 DB。"""
    seed = (store.url or "").strip() or (comp.homepage_url if comp else "") or ""
    resolved = resolve_shopify_store_url(seed)
    if not resolved:
        return store.url.rstrip("/") if store.url else ""
    if store.url != resolved:
        log.info("店铺 URL 规范化 %s → %s", store.url, resolved)
        store.url = resolved
    if comp is not None:
        if comp.homepage_url != resolved:
            comp.homepage_url = resolved
        ok, _ = is_shopify(resolved)
        if ok:
            comp.is_shopify = True
            comp.platform = "shopify"
    return resolved.rstrip("/")


def ensure_competitor_ready_for_crawl(session: Session, comp: Competitor) -> Competitor:
    """采集前：按 domain 复核 Shopify，保证有 Store 且 URL 可用。"""
    if not comp.domain:
        return comp
    if not comp.stores or not comp.is_shopify:
        comp = assess_domain(session, comp.domain, comp.industry or "")
    else:
        for store in list(comp.stores):
            prepare_store_url(session, store, comp)
        session.commit()
        session.refresh(comp)
    return comp


def _pick_competitor_name(session: Session, domain: str, preferred: str) -> str:
    base = (preferred or domain.split(".")[0] or domain).strip()[:200] or domain[:200]
    if session.scalar(select(Competitor.id).where(Competitor.name == base)) is None:
        return base
    alt = f"{base}-{domain}"[:200]
    if session.scalar(select(Competitor.id).where(Competitor.name == alt)) is None:
        return alt
    return domain[:200]


def upsert_competitor_by_domain(
    session: Session,
    *,
    domain: str,
    homepage: str,
    name: str = "",
    industry: str = "",
) -> Competitor:
    """按根域名 upsert 竞品，避免重复插入导致采集错绑。"""
    comp = session.scalar(select(Competitor).where(Competitor.domain == domain))
    homepage = resolve_shopify_store_url(homepage)
    ok, _ = is_shopify(homepage)
    if comp is None:
        comp = Competitor(
            name=_pick_competitor_name(session, domain, name or domain),
            domain=domain,
            homepage_url=homepage,
            industry=industry,
        )
        session.add(comp)
        session.flush()
    else:
        if name and comp.name != name:
            comp.name = name
        comp.homepage_url = homepage
        comp.industry = industry or comp.industry
    comp.is_shopify = ok
    comp.platform = "shopify" if ok else (comp.platform or "unknown")
    store = session.scalar(select(Store).where(Store.competitor_id == comp.id))
    if ok:
        if store is None:
            session.add(Store(competitor_id=comp.id, url=homepage, source="manual"))
        elif store.url != homepage:
            store.url = homepage
    session.flush()
    return comp
