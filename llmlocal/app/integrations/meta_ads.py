"""Meta Ad Library API → Ad 表 + ExternalSignal 摘要。"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_config
from app.crawler.ads_collector import import_ads
from app.integrations._http import http_client


def fetch_meta_ad_library(
    session: Session,
    query: str,
    country: str = "US",
    limit: int = 25,
) -> tuple[list[dict], dict[str, Any], str | None]:
    cfg = get_config()
    token = cfg.meta_ad_library_token or cfg.meta_access_token
    if not token:
        return [], {}, "未配置 META_AD_LIBRARY_TOKEN 或 META_ACCESS_TOKEN"

    params = {
        "search_terms": query,
        "ad_reached_countries": json.dumps([country.upper()]),
        "ad_type": "ALL",
        "fields": "id,ad_creation_time,ad_creative_bodies,ad_creative_link_captions,ad_creative_link_descriptions,"
        "ad_creative_link_titles,page_name,page_id,publisher_platforms,eu_total_reach",
        "limit": min(limit, 50),
        "access_token": token,
    }
    version = cfg.meta_graph_version or "v21.0"
    url = f"https://graph.facebook.com/{version}/ads_archive"

    try:
        with http_client(timeout=60) as client:
            resp = client.get(url, params=params)
            body = resp.json()
            if resp.status_code != 200:
                err = body.get("error", {}) if isinstance(body, dict) else {}
                return [], {}, f"Meta Ad Library: {err.get('message', resp.text[:200])}"
            items = body.get("data") or []
    except Exception as exc:
        return [], {}, f"Meta Ad Library: {exc}"

    ad_records: list[dict] = []
    signals: list[dict] = []
    for ad in items:
        ad_id = str(ad.get("id") or "")
        page = str(ad.get("page_name") or "Meta Advertiser")
        bodies = ad.get("ad_creative_bodies") or []
        titles = ad.get("ad_creative_link_titles") or []
        headline = (titles[0] if titles else "") or (bodies[0][:200] if bodies else query)
        body_text = "\n".join(bodies[:3]) if bodies else ""
        ch = hashlib.sha256(ad_id.encode()).hexdigest()[:32]
        ad_records.append({
            "advertiser": page[:200],
            "advertiser_id": str(ad.get("page_id") or ""),
            "landing_page": "",
            "creative_hash": ch,
            "external_id": f"meta:{ad_id}",
            "headline": headline[:500],
            "body": body_text[:4000],
            "platform": "META",
            "channel": "meta",
            "format": "image",
            "country": country.upper(),
            "active": True,
        })
        key = hashlib.sha1(f"meta|{ad_id}".encode()).hexdigest()[:24]
        signals.append({
            "signal_type": "DemandSignal",
            "source": "meta_ad_library",
            "query": query,
            "dedupe_key": key,
            "title": headline[:500] or page,
            "body": body_text[:2000],
            "url": f"https://www.facebook.com/ads/library/?id={ad_id}",
            "value": float(ad.get("eu_total_reach") or 0) or None,
            "payload_json": {"page_id": ad.get("page_id"), "platforms": ad.get("publisher_platforms")},
        })

    import_stats = import_ads(session, ad_records) if ad_records else {"added": 0, "updated": 0}
    return signals, import_stats, None
