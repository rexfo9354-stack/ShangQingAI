"""Agent DB 管理：统计 / 分页 / CRUD / 导出。"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.models.ad import Ad, AdSnapshot
from app.models.competitor import Category, Competitor, Store
from app.models.product import Product
from app.models.review import Review, ReviewSnapshot
from app.db import commit_with_retry
from app.services.product_delete import delete_product_deep

_AD_EDITABLE = (
    "advertiser", "external_id", "headline", "body", "landing_page", "domain",
    "format", "channel", "country", "product_guess", "offer", "active",
)
_COMP_EDITABLE = ("name", "domain", "homepage_url", "country", "platform", "industry", "status", "notes")
_PROD_EDITABLE = ("title", "handle", "url", "price", "vendor", "product_type", "status")
_REV_EDITABLE = ("author", "rating", "title", "content", "country", "topic", "sentiment")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def table_stats(session: Session) -> dict:
    return {
        "ads": int(session.scalar(select(func.count()).select_from(Ad)) or 0),
        "ad_snapshots": int(session.scalar(select(func.count()).select_from(AdSnapshot)) or 0),
        "competitors": int(session.scalar(select(func.count()).select_from(Competitor)) or 0),
        "products": int(session.scalar(select(func.count()).select_from(Product)) or 0),
        "reviews": int(session.scalar(select(func.count()).select_from(Review)) or 0),
    }


_PURGE_BUCKETS = frozenset({"ads", "ad_snapshots", "competitors", "products", "reviews"})


def purge_bucket(session: Session, bucket: str) -> dict:
    """按统计卡片类别清空整表业务数据（保留表结构）。"""
    key = (bucket or "").strip().lower()
    if key not in _PURGE_BUCKETS:
        raise ValueError(f"未知类别: {bucket}")

    deleted: dict[str, int] = {}

    if key == "ads":
        deleted["ad_snapshots"] = int(session.execute(delete(AdSnapshot)).rowcount or 0)
        deleted["ads"] = int(session.execute(delete(Ad)).rowcount or 0)
    elif key == "ad_snapshots":
        deleted["ad_snapshots"] = int(session.execute(delete(AdSnapshot)).rowcount or 0)
    elif key == "reviews":
        deleted["review_snapshots"] = int(session.execute(delete(ReviewSnapshot)).rowcount or 0)
        deleted["reviews"] = int(session.execute(delete(Review)).rowcount or 0)
    elif key == "products":
        product_ids = list(session.scalars(select(Product.id)).all())
        for pid in product_ids:
            delete_product_deep(session, pid)
        deleted["products"] = len(product_ids)
    elif key == "competitors":
        comp_ids = list(session.scalars(select(Competitor.id)).all())
        for cid in comp_ids:
            _delete_competitor_products(session, cid)
            _unlink_competitor_ads(session, cid)
            store_ids = list(session.scalars(select(Store.id).where(Store.competitor_id == cid)).all())
            if store_ids:
                session.execute(delete(Category).where(Category.store_id.in_(store_ids)))
            session.execute(delete(Store).where(Store.competitor_id == cid))
            comp = session.get(Competitor, cid)
            if comp:
                session.delete(comp)
        deleted["competitors"] = len(comp_ids)

    session.commit()
    return {"ok": True, "bucket": key, "deleted": deleted, "stats": table_stats(session)}


def _paginate(session: Session, query, offset: int, limit: int):
    total = int(session.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = session.scalars(query.offset(offset).limit(limit)).all()
    return total, rows


def list_ads(session: Session, q: str = "", offset: int = 0, limit: int = 50) -> dict:
    query = select(Ad).order_by(Ad.id.desc())
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(
            Ad.advertiser.ilike(like),
            Ad.headline.ilike(like),
            Ad.domain.ilike(like),
            Ad.landing_page.ilike(like),
        ))
    total, rows = _paginate(session, query, offset, limit)
    return {"total": total, "items": [r.as_dict() for r in rows]}


def get_ad(session: Session, ad_id: int) -> dict | None:
    ad = session.get(Ad, ad_id)
    return ad.as_dict() if ad else None


def create_ad(session: Session, data: dict) -> dict:
    now = _utcnow()
    advertiser = str(data.get("advertiser") or "").strip()
    landing = str(data.get("landing_page") or "").strip()
    if not advertiser or not landing:
        raise ValueError("advertiser 与 landing_page 必填")
    creative_hash = str(data.get("creative_hash") or f"manual:{advertiser}:{landing[:80]}")
    external_id = str(data.get("external_id") or creative_hash)[:120]
    ad = Ad(
        advertiser=advertiser[:200],
        external_id=external_id,
        landing_page=landing[:500],
        creative_hash=creative_hash[:64],
        headline=str(data.get("headline") or "")[:500],
        body=str(data.get("body") or ""),
        domain=str(data.get("domain") or "")[:200],
        format=str(data.get("format") or "text")[:20],
        channel=str(data.get("channel") or "")[:30],
        country=str(data.get("country") or "US")[:40],
        product_guess=str(data.get("product_guess") or "")[:300],
        offer=str(data.get("offer") or "")[:300],
        active=bool(data.get("active", True)),
        first_seen=now,
        last_seen=now,
    )
    session.add(ad)
    session.flush()
    session.add(AdSnapshot(ad_id=ad.id, crawl_time=now, creative_hash=ad.creative_hash, landing_page=ad.landing_page))
    session.commit()
    session.refresh(ad)
    return ad.as_dict()


def update_ad(session: Session, ad_id: int, data: dict) -> dict | None:
    ad = session.get(Ad, ad_id)
    if not ad:
        return None
    for key in _AD_EDITABLE:
        if key not in data:
            continue
        val = data[key]
        if key == "active":
            ad.active = bool(val)
        elif key == "body":
            ad.body = str(val or "")
        elif key in ("headline", "landing_page"):
            setattr(ad, key, str(val or "")[:500])
        else:
            max_len = 300 if key in ("product_guess", "offer") else 200 if key != "external_id" else 120
            setattr(ad, key, str(val or "")[:max_len])
    ad.last_seen = _utcnow()
    session.commit()
    session.refresh(ad)
    return ad.as_dict()


def delete_ad(session: Session, ad_id: int) -> bool:
    ad = session.get(Ad, ad_id)
    if not ad:
        return False
    session.execute(delete(AdSnapshot).where(AdSnapshot.ad_id == ad_id))
    session.delete(ad)
    session.commit()
    return True


def delete_ads_bulk(session: Session, ids: list[int]) -> int:
    if not ids:
        return 0
    session.execute(delete(AdSnapshot).where(AdSnapshot.ad_id.in_(ids)))
    result = session.execute(delete(Ad).where(Ad.id.in_(ids)))
    session.commit()
    return int(result.rowcount or 0)


def list_competitors(session: Session, q: str = "", offset: int = 0, limit: int = 50) -> dict:
    query = select(Competitor).order_by(Competitor.id.desc())
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(Competitor.name.ilike(like), Competitor.domain.ilike(like)))
    total, rows = _paginate(session, query, offset, limit)
    return {"total": total, "items": [r.as_dict() for r in rows]}


def update_competitor(session: Session, comp_id: int, data: dict) -> dict | None:
    comp = session.get(Competitor, comp_id)
    if not comp:
        return None
    for key in _COMP_EDITABLE:
        if key in data:
            setattr(comp, key, str(data[key] or "")[:500 if key == "homepage_url" else 200])
    session.commit()
    session.refresh(comp)
    return comp.as_dict()


def _normalize_domain(domain: str) -> str:
    return (
        domain.strip()
        .lower()
        .replace("https://", "")
        .replace("http://", "")
        .replace("www.", "")
        .split("/")[0]
    )


def _ad_ids_for_domain(session: Session, domain: str, comp_id: int | None = None) -> list[int]:
    d = _normalize_domain(domain)
    if not d:
        return []
    clauses = [
        func.lower(Ad.domain) == d,
        func.lower(Ad.domain) == f"www.{d}",
        Ad.landing_page.ilike(f"%{d}%"),
    ]
    if comp_id:
        clauses.append(Ad.competitor_id == comp_id)
    return list(session.scalars(select(Ad.id).where(or_(*clauses))).all())


def _delete_ads_by_ids(session: Session, ad_ids: list[int]) -> int:
    if not ad_ids:
        return 0
    session.execute(delete(AdSnapshot).where(AdSnapshot.ad_id.in_(ad_ids)))
    result = session.execute(delete(Ad).where(Ad.id.in_(ad_ids)))
    return int(result.rowcount or 0)


def purge_ads_by_domain(session: Session, domain: str) -> dict:
    ad_ids = _ad_ids_for_domain(session, domain)
    deleted = _delete_ads_by_ids(session, ad_ids)
    session.commit()
    return {"ok": True, "domain": _normalize_domain(domain), "deleted_ads": deleted}


def _extension_capture_ids_for_competitor(session: Session, comp_id: int) -> list[str]:
    store_ids = list(session.scalars(select(Store.id).where(Store.competitor_id == comp_id)).all())
    if not store_ids:
        return []
    external_ids = session.scalars(
        select(Product.external_id).where(Product.store_id.in_(store_ids))
    ).all()
    out: list[str] = []
    seen: set[str] = set()
    for ext in external_ids:
        if not ext or not str(ext).startswith("ext-"):
            continue
        cid = str(ext)[4:].split("::")[0]
        if cid and cid not in seen:
            seen.add(cid)
            out.append(cid)
    return out


def purge_competitor_with_ads(session: Session, comp_id: int) -> dict | None:
    comp = session.get(Competitor, comp_id)
    if not comp:
        return None
    domain = comp.domain
    capture_ids = _extension_capture_ids_for_competitor(session, comp_id)
    ad_ids = _ad_ids_for_domain(session, domain, comp_id)
    deleted_ads = _delete_ads_by_ids(session, ad_ids)
    _delete_competitor_products(session, comp_id)
    _unlink_competitor_ads(session, comp_id)
    _delete_competitor_stores(session, comp_id)
    session.delete(comp)
    commit_with_retry(session)
    return {
        "ok": True,
        "competitor_id": comp_id,
        "domain": domain,
        "deleted_ads": deleted_ads,
        "capture_ids": capture_ids,
    }


def _unlink_competitor_ads(session: Session, comp_id: int) -> None:
    for ad in session.scalars(select(Ad).where(Ad.competitor_id == comp_id)).all():
        ad.competitor_id = None


def _delete_competitor_stores(session: Session, comp_id: int) -> None:
    """删除竞品下店铺（先清 categories，避免 FK 失败）。"""
    store_ids = list(session.scalars(select(Store.id).where(Store.competitor_id == comp_id)).all())
    if not store_ids:
        return
    session.execute(delete(Category).where(Category.store_id.in_(store_ids)))
    session.execute(delete(Store).where(Store.competitor_id == comp_id))


def _delete_competitor_products(session: Session, comp_id: int) -> None:
    store_ids = list(session.scalars(select(Store.id).where(Store.competitor_id == comp_id)).all())
    if not store_ids:
        return
    product_ids = list(session.scalars(select(Product.id).where(Product.store_id.in_(store_ids))).all())
    for pid in product_ids:
        delete_product_deep(session, pid)


def _cleanup_competitor_if_empty(session: Session, comp_id: int) -> bool:
    store_ids = list(session.scalars(select(Store.id).where(Store.competitor_id == comp_id)).all())
    if not store_ids:
        comp = session.get(Competitor, comp_id)
        if comp:
            _unlink_competitor_ads(session, comp_id)
            session.delete(comp)
            return True
        return False
    left = int(session.scalar(select(func.count()).select_from(Product).where(Product.store_id.in_(store_ids))) or 0)
    if left > 0:
        return False
    comp = session.get(Competitor, comp_id)
    if not comp:
        return False
    _unlink_competitor_ads(session, comp_id)
    _delete_competitor_stores(session, comp_id)
    session.delete(comp)
    return True


def delete_competitor(session: Session, comp_id: int) -> dict | None:
    comp = session.get(Competitor, comp_id)
    if not comp:
        return None
    domain = comp.domain
    capture_ids = _extension_capture_ids_for_competitor(session, comp_id)
    _delete_competitor_products(session, comp_id)
    _unlink_competitor_ads(session, comp_id)
    _delete_competitor_stores(session, comp_id)
    session.delete(comp)
    commit_with_retry(session)
    return {
        "ok": True,
        "competitor_id": comp_id,
        "domain": domain,
        "capture_ids": capture_ids,
    }


def list_products(session: Session, q: str = "", offset: int = 0, limit: int = 50) -> dict:
    query = select(Product).order_by(Product.id.desc())
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(Product.title.ilike(like), Product.handle.ilike(like), Product.url.ilike(like)))
    total, rows = _paginate(session, query, offset, limit)
    return {"total": total, "items": [r.as_dict() for r in rows]}


def update_product(session: Session, product_id: int, data: dict) -> dict | None:
    prod = session.get(Product, product_id)
    if not prod:
        return None
    for key in _PROD_EDITABLE:
        if key in data:
            if key == "price":
                try:
                    prod.price = float(data[key])
                except (TypeError, ValueError):
                    pass
            else:
                setattr(prod, key, str(data[key] or "")[:400 if key == "title" else 500])
    session.commit()
    session.refresh(prod)
    return prod.as_dict()


def delete_product(session: Session, product_id: int) -> dict | None:
    prod = session.get(Product, product_id)
    if not prod:
        return None
    external_id = prod.external_id
    competitor_id = prod.store.competitor_id if prod.store else None
    delete_product_deep(session, product_id)
    removed_competitor = False
    if competitor_id:
        removed_competitor = _cleanup_competitor_if_empty(session, competitor_id)
    commit_with_retry(session)
    capture_id = external_id[4:] if external_id.startswith("ext-") else None
    return {
        "id": product_id,
        "external_id": external_id,
        "capture_id": capture_id,
        "competitor_removed": removed_competitor,
    }


def list_reviews(session: Session, q: str = "", offset: int = 0, limit: int = 50) -> dict:
    query = select(Review).order_by(Review.id.desc())
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(or_(Review.author.ilike(like), Review.content.ilike(like), Review.title.ilike(like)))
    total, rows = _paginate(session, query, offset, limit)
    return {"total": total, "items": [r.as_dict() for r in rows]}


def update_review(session: Session, review_id: int, data: dict) -> dict | None:
    rev = session.get(Review, review_id)
    if not rev:
        return None
    for key in _REV_EDITABLE:
        if key in data:
            if key == "rating":
                try:
                    rev.rating = max(0, min(5, int(data[key])))
                except (TypeError, ValueError):
                    pass
            else:
                setattr(rev, key, str(data[key] or "")[:400 if key in ("title", "content") else 200])
    session.commit()
    session.refresh(rev)
    return rev.as_dict()


def delete_review(session: Session, review_id: int) -> bool:
    rev = session.get(Review, review_id)
    if not rev:
        return False
    session.delete(rev)
    session.commit()
    return True


def export_table(session: Session, table: str, fmt: str = "json") -> tuple[str, str, str]:
    """返回 (content, media_type, filename)。"""
    rows: list[dict[str, Any]] = []
    name = table.lower()
    if name == "ads":
        rows = [a.as_dict() for a in session.scalars(select(Ad).order_by(Ad.id)).all()]
        filename = "ads_export"
    elif name == "competitors":
        rows = [c.as_dict() for c in session.scalars(select(Competitor).order_by(Competitor.id)).all()]
        filename = "competitors_export"
    elif name == "products":
        rows = [p.as_dict() for p in session.scalars(select(Product).order_by(Product.id)).all()]
        filename = "products_export"
    elif name == "reviews":
        rows = [r.as_dict() for r in session.scalars(select(Review).order_by(Review.id)).all()]
        filename = "reviews_export"
    else:
        raise ValueError(f"未知表: {table}")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    if fmt == "csv":
        buf = io.StringIO()
        if rows:
            writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        return buf.getvalue(), "text/csv; charset=utf-8", f"{filename}_{ts}.csv"
    return json.dumps(rows, ensure_ascii=False, indent=2), "application/json; charset=utf-8", f"{filename}_{ts}.json"
