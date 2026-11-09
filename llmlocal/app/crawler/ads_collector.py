"""Google Ads Transparency Center 数据采集：导入 + 快照 + 产品解析。

说明：ATC 为前端 JS 应用且无官方 API，本模块定位为「公共广告情报」采集：
- import_ads: 从 ATC 手动快照（CSV/JSON）批量导入
- snapshot_all_ads: 每次采集把活跃广告复制进 ad_snapshots（历史追踪）
- 未来可扩展 BigQuery 公开数据集 google_ads_transparency_center 适配器
"""

from __future__ import annotations

import csv
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ad import Ad, AdSnapshot
from app.models.competitor import Competitor
from app.models.product import Product

log = logging.getLogger(__name__)

_REQUIRED_KEYS = ("advertiser", "landing_page", "creative_hash")


def _clip(value: object, max_len: int) -> str:
    return str(value or "")[:max_len]


def _safe_int(value: object, default: int = 0) -> int:
    if value in (None, "", False):
        return default
    try:
        if isinstance(value, str):
            cleaned = value.replace(",", "").strip()
            if not cleaned:
                return default
            return int(float(cleaned))
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _safe_external_id(raw: object, max_len: int = 120) -> str:
    s = str(raw or "")
    if len(s) <= max_len:
        return s
    import hashlib
    digest = hashlib.sha1(s.encode("utf-8")).hexdigest()[: max_len - 2]
    return f"h{digest}"


def _domain_from_url(url: str) -> str:
    if not url:
        return ""
    try:
        host = urlparse(url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        if not host or "adstransparency.google.com" in host:
            return ""
        return host
    except Exception:
        return ""


def _extract_advertiser_id(rec: dict) -> str:
    aid = rec.get("advertiser_id") or rec.get("advertiserId")
    if aid:
        return _clip(aid, 80).strip()
    meta = rec.get("meta")
    if isinstance(meta, dict):
        mid = meta.get("advertiserId") or meta.get("advertiser_id")
        if mid:
            return _clip(mid, 80).strip()
    return ""


def _upsert_advertiser_competitor(
    session: Session,
    name: str,
    *,
    domain: str = "",
    advertiser_id: str = "",
    country: str = "",
) -> tuple[Competitor | None, str]:
    """将 ATC 广告主写入 competitors 表，返回 (competitor, added|updated|unchanged)。"""
    name = _clip(name, 200).strip()
    advertiser_id = _clip(advertiser_id, 80).strip()
    if not name and not advertiser_id:
        return None, ""

    display_name = name or advertiser_id
    domain_key = _clip(str(domain or "").lower().replace("www.", ""), 200)

    comp = None
    if advertiser_id:
        comp = session.scalar(
            select(Competitor).where(Competitor.google_advertiser_id == advertiser_id)
        )
    if comp is None and domain_key and "." in domain_key:
        comp = session.scalar(select(Competitor).where(Competitor.domain == domain_key))
    if comp is None and display_name:
        comp = session.scalar(select(Competitor).where(Competitor.name == display_name))

    if comp is None:
        if not domain_key or "." not in domain_key:
            if advertiser_id:
                domain_key = f"atc-{advertiser_id.lower()}"
            else:
                slug = re.sub(r"[^a-z0-9]+", "-", display_name.lower()).strip("-")[:60] or "advertiser"
                domain_key = f"{slug}.ads"
        homepage = ""
        if domain_key and "." in domain_key and not domain_key.startswith("atc-"):
            homepage = f"https://{domain_key}"
        comp = Competitor(
            name=display_name,
            domain=domain_key,
            homepage_url=homepage,
            country=_clip(country, 40).upper() if country else "",
            has_google_ads=True,
            google_advertiser_id=advertiser_id,
            status="active",
            industry="advertiser",
        )
        session.add(comp)
        session.flush()
        return comp, "added"

    changed = False
    if advertiser_id and comp.google_advertiser_id != advertiser_id:
        comp.google_advertiser_id = advertiser_id
        changed = True
    if not comp.has_google_ads:
        comp.has_google_ads = True
        changed = True
    if name and comp.name != name and (
        comp.name.startswith("AR") or comp.name == comp.google_advertiser_id or len(comp.name) < 3
    ):
        comp.name = name
        changed = True
    if domain_key and "." in domain_key and not domain_key.startswith("atc-"):
        if comp.domain.startswith("atc-") or not comp.domain:
            comp.domain = domain_key
            if not comp.homepage_url:
                comp.homepage_url = f"https://{domain_key}"
            changed = True
    if country and not comp.country:
        comp.country = _clip(country, 40).upper()
        changed = True
    return comp, "updated" if changed else "unchanged"


def import_advertisers(
    session: Session,
    advertisers: list[dict],
    default_domain: str = "",
) -> dict:
    """批量入库广告主（写入 competitors 表）。"""
    added = updated = skipped = 0
    seen: set[str] = set()
    for adv in advertisers:
        if not isinstance(adv, dict):
            skipped += 1
            continue
        aid = _clip(adv.get("id") or adv.get("advertiser_id") or adv.get("advertiserId"), 80).strip()
        name = _clip(adv.get("name") or adv.get("advertiser") or "", 200).strip()
        if not name and not aid:
            skipped += 1
            continue
        dedupe_key = aid or name.lower()
        if dedupe_key in seen:
            skipped += 1
            continue
        seen.add(dedupe_key)
        domain = _clip(adv.get("domain") or default_domain, 200)
        country = _clip(adv.get("region") or adv.get("country") or "US", 40)
        try:
            with session.begin_nested():
                comp, action = _upsert_advertiser_competitor(
                    session,
                    name or aid,
                    domain=domain,
                    advertiser_id=aid,
                    country=country,
                )
            if comp is None:
                skipped += 1
            elif action == "added":
                added += 1
            elif action == "updated":
                updated += 1
            else:
                skipped += 1
        except Exception as exc:
            skipped += 1
            log.warning("import_advertisers skip: %s", exc)
    session.commit()
    return {"added": added, "updated": updated, "skipped": skipped, "total": added + updated}


def _detect_product(product_id: int | None, landing_page: str, session: Session) -> int | None:
    if product_id:
        return product_id
    if not landing_page:
        return None
    # 从落地页 handle 匹配商品
    try:
        handle = landing_page.rstrip("/").split("/")[-1]
        prod = session.scalar(select(Product).where(Product.handle == handle))
        return prod.id if prod else None
    except Exception:
        return None


def _ad_record_dedupe_key(rec: dict) -> str:
    adv = _clip(rec.get("advertiser", ""), 200).lower()
    ch = _clip(rec.get("creative_hash", ""), 64)
    if ch:
        return f"{adv}::h::{ch}"
    ext = str(rec.get("external_id") or "")
    base = ext.split(":")[0] if ext else ""
    if base:
        return f"{adv}::e::{base}"
    lp = str(rec.get("landing_page", "")).lower()[:200]
    hl = str(rec.get("headline", "")).lower()[:120]
    return f"{adv}::f::{lp}::{hl}"


def _dedupe_ad_records(records: list[dict]) -> tuple[list[dict], int]:
    seen: set[str] = set()
    out: list[dict] = []
    removed = 0
    for rec in records:
        if not isinstance(rec, dict):
            removed += 1
            continue
        key = _ad_record_dedupe_key(rec)
        if key in seen:
            removed += 1
            continue
        seen.add(key)
        out.append(rec)
    return out, removed


def _find_existing_ad(session: Session, adv: str, ext: str, creative_hash: str) -> Ad | None:
    ad = session.scalar(select(Ad).where(Ad.advertiser == adv, Ad.external_id == ext))
    if ad:
        return ad
    ch = _clip(creative_hash, 64)
    if ch:
        return session.scalar(select(Ad).where(Ad.advertiser == adv, Ad.creative_hash == ch))
    return None


def _import_one_ad(session: Session, rec: dict, now: datetime) -> str:
    """写入单条广告，返回 'added' | 'updated'。"""
    if not all(k in rec for k in _REQUIRED_KEYS):
        return "skipped"
    adv = _clip(rec["advertiser"], 200)
    if not adv.strip():
        return "skipped"

    advertiser_id = _extract_advertiser_id(rec)
    country = _clip(rec.get("country") or rec.get("region") or "US", 40).upper()
    platform = _clip(rec.get("platform") or rec.get("channel") or "", 30).upper()
    creative_hash = _clip(rec.get("creative_hash", ""), 64)
    ext_raw = rec.get("external_id") or f"{adv}:{creative_hash or ''}"
    if not rec.get("external_id") and (platform or country):
        ext_raw = f"{ext_raw}:{platform or 'ALL'}:{country}"
    ext = _safe_external_id(ext_raw, 120)

    ad = _find_existing_ad(session, adv, ext, creative_hash)
    action = "updated"
    if ad is None:
        ad = Ad(advertiser=adv, external_id=ext, first_seen=now, last_seen=now)
        session.add(ad)
        action = "added"
    else:
        ad.last_seen = now

    lp = _clip(rec.get("landing_page", ""), 500)
    domain_key = _clip(str(rec.get("domain", "")).lower().replace("www.", ""), 200)
    if not domain_key:
        domain_key = _domain_from_url(lp)

    comp, _ = _upsert_advertiser_competitor(
        session,
        adv,
        domain=domain_key,
        advertiser_id=advertiser_id,
        country=country,
    )
    if comp is None and domain_key:
        comp = session.scalar(select(Competitor).where(Competitor.domain == domain_key))
    if comp:
        ad.competitor_id = comp.id

    ad.advertiser_id = advertiser_id
    ad.landing_page = lp
    ad.product_id = _detect_product(ad.product_id, lp, session)
    ad.product_guess = _clip(rec.get("product_guess", rec.get("product", "")), 300)
    ad.domain = domain_key
    ad.format = _clip(rec.get("format", "text"), 20)
    ad.channel = platform or _clip(rec.get("channel", ""), 30)
    ad.country = country
    ad.creative_hash = creative_hash or ad.creative_hash
    ad.copy_hash = _clip(rec.get("copy_hash", ""), 64)
    ad.headline = _clip(rec.get("headline", ""), 500)
    ad.body = _clip(rec.get("body", ""), 4000)
    try:
        ad.price = float(rec["price"]) if rec.get("price") not in (None, "", 0) else ad.price
    except (TypeError, ValueError):
        pass
    ad.offer = _clip(rec.get("offer", ""), 300)
    ad.impressions_low = _safe_int(rec.get("impressions_low"), 0)
    ad.impressions_high = _safe_int(rec.get("impressions_high"), 0)
    ad.active = bool(rec.get("active", True))

    session.flush()
    session.add(AdSnapshot(
        ad_id=ad.id,
        crawl_time=now,
        creative_hash=ad.creative_hash,
        copy_hash=ad.copy_hash,
        landing_page=lp,
        price=ad.price,
        offer=ad.offer,
    ))
    return action


def import_ads(session: Session, records: list[dict]) -> dict:
    now = datetime.now(timezone.utc)
    records, deduped = _dedupe_ad_records(records)
    added = updated = skipped = 0
    for rec in records:
        try:
            with session.begin_nested():
                action = _import_one_ad(session, rec, now)
            if action == "added":
                added += 1
            elif action == "updated":
                updated += 1
            else:
                skipped += 1
        except Exception as exc:
            skipped += 1
            log.warning("import_ads skip record: %s", exc)
    session.commit()
    return {
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "deduped": deduped,
        "total": added + updated,
    }


def snapshot_all_ads(session: Session) -> int:
    """为所有活跃广告写入一次快照（供历史追踪）。"""
    now = datetime.now(timezone.utc)
    ads = session.scalars(select(Ad).where(Ad.active.is_(True))).all()
    for ad in ads:
        session.add(AdSnapshot(ad_id=ad.id, crawl_time=now, creative_hash=ad.creative_hash, copy_hash=ad.copy_hash, landing_page=ad.landing_page, price=ad.price, offer=ad.offer))
    session.commit()
    return len(ads)


def import_ads_from_dir(session: Session, import_dir: str | None = None) -> dict:
    """读取目录下所有 .json/.csv 广告快照。"""
    from app.config import get_config
    path = Path(import_dir or get_config().ads_import_dir)
    if not path.exists():
        path.mkdir(parents=True, exist_ok=True)
        return {"files": 0, "imported": 0}
    total = 0
    files = 0
    for f in sorted(path.iterdir()):
        if f.suffix.lower() == ".json":
            records = json.loads(f.read_text(encoding="utf-8"))
            files += 1
        elif f.suffix.lower() == ".csv":
            with f.open(encoding="utf-8-sig") as fp:
                records = list(csv.DictReader(fp))
            files += 1
        else:
            continue
        total += import_ads(session, records).get("total", 0)
    return {"files": files, "imported": total}