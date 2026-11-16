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
from app.models.competitor import Competitor, Store
from app.models.product import Product

log = logging.getLogger(__name__)

_REQUIRED_KEYS = ("advertiser", "landing_page", "creative_hash")

# 商品解析：落地页商品 handle、创意文本价格/促销、badge 噪声清洗
_PRODUCT_PATH_RE = re.compile(r"/products/([^/?#]+)", re.I)
_PRICE_RE = re.compile(
    r"(?:(US\$|USD|\$|€|EUR|£|GBP)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
    r"|([0-9][0-9,]*(?:\.[0-9]{1,2})?)\s*(USD|EUR|GBP))",
    re.I,
)
_OFFER_PATTERNS = (
    re.compile(r"\b\d{1,2}%\s*off\b", re.I),
    re.compile(r"\bsave\s+(?:up\s+to\s+)?(?:US\$|USD|\$|€|EUR|£|GBP)\s*[0-9][0-9,.]*", re.I),
    re.compile(r"\bfree\s+(?:standard\s+)?shipping\b", re.I),
    re.compile(r"\bbuy\s+\d+[,\s]*get\s+\d+\b", re.I),
    re.compile(r"\b\d+\s+for\s+(?:US\$|USD|\$|€|EUR|£|GBP)\s*[0-9][0-9,.]*", re.I),
    re.compile(r"\b(?:limited|holiday|seasonal|clearance)\s+(?:sale|offer|deal)\b", re.I),
)
_BADGE_NOISE = re.compile(r"^(?:已验证|已驗證|verified|verification)$", re.I)
_STOPWORDS = {
    "the", "and", "with", "for", "from", "this", "that", "your", "our", "new",
    "sale", "shop", "buy", "free", "best", "more", "all", "set", "pack", "men",
    "women", "mens", "womens", "kids", "unisex", "size", "color", "off",
}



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


def _clean_creative_text(text: object, max_len: int = 4000) -> str:
    """清洗 ATC 卡片文本：去掉「已验证/Verified」等 badge 噪声与空分隔符。"""
    raw = str(text or "")
    if not raw:
        return ""
    parts = re.split(r"\s*[·•|]\s*|\n", raw)
    kept: list[str] = []
    seen: set[str] = set()
    for part in parts:
        item = part.strip()
        if not item or _BADGE_NOISE.match(item):
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        kept.append(item)
    return " · ".join(kept)[:max_len].strip()


def _parse_price_offer(text: str) -> tuple[float | None, str]:
    """从创意文本解析价格与促销信息；解析不到就返回 None/空串，不猜。"""
    body = _clean_creative_text(text)
    if not body:
        return None, ""
    price = None
    for m in _PRICE_RE.finditer(body):
        start, end = m.span()
        prefix = body[max(0, start - 12):start].lower()
        suffix = body[end:end + 6].lower()
        # 折扣语境里的金额（save $30 / $30 off / orders over $50）不是商品价
        if re.search(r"(?:save|saving|savings|spend|over|under)\s*(?:up\s+to\s+)?$", prefix):
            continue
        if suffix.startswith(" off"):
            continue
        num = m.group(2) or m.group(3) or ""
        try:
            price = float(num.replace(",", ""))
        except ValueError:
            price = None
        break
    offer = ""
    earliest = None
    for pattern in _OFFER_PATTERNS:
        hit = pattern.search(body)
        if hit and (earliest is None or hit.start() < earliest):
            earliest = hit.start()
            offer = hit.group(0).strip()[:300]
    return price, offer


def _product_handle_from_url(url: str) -> str:
    """落地页 → 商品 handle（仅 /products/<handle> 形式可确定商品）。"""
    if not url:
        return ""
    try:
        path = urlparse(url).path or ""
    except Exception:
        return ""
    m = _PRODUCT_PATH_RE.search(path)
    return m.group(1).strip("/") if m else ""


def _tokens(text: str) -> list[str]:
    return [
        t for t in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(t) >= 4 and t not in _STOPWORDS
    ]


class _ProductResolver:
    """广告 → 商品匹配：先按落地页 handle 精确匹配，再按创意文本做标题 token 匹配。"""

    def __init__(self, session: Session):
        self.session = session
        self._by_competitor: dict[int, list[Product]] = {}

    def by_handle(self, handle: str) -> Product | None:
        handle = (handle or "").strip()
        if not handle:
            return None
        return self.session.scalar(select(Product).where(Product.handle == handle))

    def _candidates(self, competitor_id: int | None) -> list[Product]:
        if not competitor_id:
            return []
        if competitor_id not in self._by_competitor:
            self._by_competitor[competitor_id] = list(
                self.session.scalars(
                    select(Product)
                    .join(Store, Product.store_id == Store.id)
                    .where(Store.competitor_id == competitor_id)
                    .order_by(Product.id.desc())
                    .limit(800)
                ).all()
            )
        return self._by_competitor[competitor_id]

    def by_text(self, competitor_id: int | None, text: str) -> Product | None:
        """标题 token 覆盖率 ≥75% 且至少命中 2 个有效词才采用，避免误配。"""
        tokens = _tokens(text)
        if len(tokens) < 2:
            return None
        haystack = " ".join(tokens)
        best: tuple[float, Product] | None = None
        for prod in self._candidates(competitor_id):
            ptoks = _tokens(prod.title)
            if len(ptoks) < 2:
                continue
            hits = [t for t in ptoks if t in tokens]
            coverage = len(hits) / len(ptoks)
            if coverage < 0.75 or len(hits) < 2:
                continue
            score = coverage + (0.2 if " ".join(ptoks) in haystack else 0.0)
            if best is None or score > best[0]:
                best = (score, prod)
        return best[1] if best else None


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


def _import_one_ad(session: Session, rec: dict, now: datetime, resolver: "_ProductResolver | None" = None) -> str:
    """写入单条广告，返回 'added' | 'updated'。"""
    if not all(k in rec for k in _REQUIRED_KEYS):
        return "skipped"
    adv = _clip(rec["advertiser"], 200)
    if not adv.strip():
        return "skipped"

    resolver = resolver or _ProductResolver(session)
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

    lp = _clip(
        rec.get("landing_page") or rec.get("click_url") or rec.get("final_url") or rec.get("target_url") or "",
        500,
    )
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
    ad.domain = domain_key

    # 创意文本清洗 + 商品/价格/促销解析（顺序：显式字段 → 落地页 handle → 标题 token 匹配）
    headline = _clip(_clean_creative_text(rec.get("headline"), 500), 500)
    body_text = _clean_creative_text(rec.get("body"))
    creative_text = " ".join(x for x in (headline, body_text) if x)

    product = None
    explicit_pid = rec.get("product_id") or ad.product_id
    if explicit_pid:
        product = session.get(Product, int(explicit_pid))
    if product is None:
        product = resolver.by_handle(_product_handle_from_url(lp))
    if product is None:
        product = resolver.by_text(ad.competitor_id, creative_text)
    if product is not None:
        ad.product_id = product.id

    explicit_guess = _clip(rec.get("product_guess", rec.get("product", "")), 300).strip()
    ad.product_guess = explicit_guess or (product.title if product else "")

    parsed_price, parsed_offer = _parse_price_offer(creative_text)
    ad.format = _clip(rec.get("format", "text"), 20)
    ad.channel = platform or _clip(rec.get("channel", ""), 30)
    ad.country = country
    ad.creative_hash = creative_hash or ad.creative_hash
    ad.copy_hash = _clip(rec.get("copy_hash", ""), 64)
    ad.headline = headline
    ad.body = body_text
    try:
        ad.price = float(rec["price"]) if rec.get("price") not in (None, "", 0) else (parsed_price or ad.price)
    except (TypeError, ValueError):
        ad.price = parsed_price or ad.price
    ad.offer = _clip(rec.get("offer", ""), 300) or parsed_offer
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
    resolver = _ProductResolver(session)
    added = updated = skipped = 0
    for rec in records:
        try:
            with session.begin_nested():
                action = _import_one_ad(session, rec, now, resolver)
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