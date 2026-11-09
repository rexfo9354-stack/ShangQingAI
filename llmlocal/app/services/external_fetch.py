"""拉取外部 API 并写入 external_signals（+ Meta → ads 表）。"""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_config, reload_config
from app.integrations.google_ads_keywords import fetch_google_keyword_planner
from app.integrations.meta_ads import fetch_meta_ad_library
from app.integrations.reddit import fetch_reddit
from app.integrations.serp import fetch_serp, fetch_serpapi, fetch_serper
from app.integrations.trends import fetch_trends
from app.integrations.youtube import fetch_youtube
from app.models.external_signal import ExternalSignal

log = logging.getLogger(__name__)

SOURCE_HANDLERS = {
    "serper": lambda q, geo, **_: fetch_serper(q, geo),
    "serpapi": lambda q, geo, **_: fetch_serpapi(q, geo),
    "google_serp": lambda q, geo, **_: fetch_serp(q, geo),
    "google_trends": lambda q, geo, **_: fetch_trends(q, geo),
    "google_keyword_planner": lambda q, geo, **_: fetch_google_keyword_planner(q, geo),
    "reddit": lambda q, geo, **_: fetch_reddit(q),
    "youtube": lambda q, geo, **_: fetch_youtube(q),
}


def integrations_status() -> dict[str, Any]:
    cfg = reload_config()
    def masked(v: str) -> bool:
        return bool(v and v.strip())

    gkp_ok = all(
        masked(getattr(cfg, k, ""))
        for k in (
            "google_ads_developer_token",
            "google_ads_client_id",
            "google_ads_client_secret",
            "google_ads_refresh_token",
            "google_ads_customer_id",
        )
    )

    return {
        "serper": {
            "configured": masked(cfg.serper_api_key),
            "portal": "https://serper.dev",
        },
        "serpapi": {
            "configured": masked(cfg.serpapi_api_key),
            "portal": "https://serpapi.com",
        },
        "google_serp": {
            "configured": masked(cfg.serper_api_key) or masked(cfg.serpapi_api_key),
            "provider": "serper" if masked(cfg.serper_api_key) else ("serpapi" if masked(cfg.serpapi_api_key) else None),
        },
        "google_trends": {"configured": True, "note": "pytrends（非官方 Google API）"},
        "google_keyword_planner": {"configured": gkp_ok},
        "reddit": {
            "configured": masked(cfg.reddit_client_id) and masked(cfg.reddit_client_secret),
            "script_auth": masked(cfg.reddit_username),
        },
        "youtube": {"configured": masked(cfg.youtube_api_key)},
        "meta_ad_library": {"configured": masked(cfg.meta_ad_library_token) or masked(cfg.meta_access_token)},
        "default_geo": cfg.pop_default_geo,
    }


def _upsert_signal_rows(session: Session, rows: list[dict], competitor_id: int | None) -> tuple[int, int]:
    added = updated = 0
    for row in rows:
        if not row.get("dedupe_key"):
            continue
        existing = session.scalar(
            select(ExternalSignal).where(
                ExternalSignal.source == row["source"],
                ExternalSignal.dedupe_key == row["dedupe_key"],
            )
        )
        payload = row.get("payload_json")
        if isinstance(payload, dict):
            payload_str = json.dumps(payload, ensure_ascii=False)
        else:
            payload_str = str(payload or "{}")
        if existing is None:
            session.add(ExternalSignal(
                signal_type=row["signal_type"],
                source=row["source"],
                query=row.get("query") or "",
                dedupe_key=row["dedupe_key"],
                title=row.get("title") or "",
                body=row.get("body") or "",
                url=row.get("url") or "",
                value=row.get("value"),
                payload_json=payload_str,
                competitor_id=competitor_id,
            ))
            added += 1
        else:
            existing.title = row.get("title") or existing.title
            existing.body = row.get("body") or existing.body
            existing.url = row.get("url") or existing.url
            existing.value = row.get("value") if row.get("value") is not None else existing.value
            existing.payload_json = payload_str
            existing.query = row.get("query") or existing.query
            if competitor_id:
                existing.competitor_id = competitor_id
            updated += 1
    session.commit()
    return added, updated


def fetch_external_sources(
    session: Session,
    query: str,
    sources: list[str] | None = None,
    geo: str | None = None,
    competitor_id: int | None = None,
) -> dict[str, Any]:
    cfg = reload_config()
    geo = (geo or cfg.pop_default_geo or "US").upper()
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "query 为空"}

    want = set(sources or list(SOURCE_HANDLERS.keys()) + ["meta_ad_library"])
    results: dict[str, Any] = {"ok": True, "query": q, "geo": geo, "sources": {}}
    all_rows: list[dict] = []

    if "serper" in want:
        rows, err = fetch_serper(q, geo=geo.lower())
        results["sources"]["serper"] = {"count": len(rows), "error": err}
        all_rows.extend(rows)

    if "serpapi" in want:
        rows, err = fetch_serpapi(q, geo=geo.lower())
        results["sources"]["serpapi"] = {"count": len(rows), "error": err}
        all_rows.extend(rows)

    if "google_serp" in want:
        rows, err = fetch_serp(q, geo=geo.lower())
        results["sources"]["google_serp"] = {"count": len(rows), "error": err}
        all_rows.extend(rows)

    if "google_trends" in want:
        rows, err = fetch_trends(q, geo=geo)
        results["sources"]["google_trends"] = {"count": len(rows), "error": err}
        all_rows.extend(rows)

    if "reddit" in want:
        rows, err = fetch_reddit(q)
        results["sources"]["reddit"] = {"count": len(rows), "error": err}
        all_rows.extend(rows)

    if "youtube" in want:
        rows, err = fetch_youtube(q)
        results["sources"]["youtube"] = {"count": len(rows), "error": err}
        all_rows.extend(rows)

    if "google_keyword_planner" in want:
        rows, err = fetch_google_keyword_planner(q, geo=geo)
        results["sources"]["google_keyword_planner"] = {"count": len(rows), "error": err}
        all_rows.extend(rows)

    if "meta_ad_library" in want:
        rows, import_stats, err = fetch_meta_ad_library(session, q, country=geo)
        results["sources"]["meta_ad_library"] = {
            "count": len(rows),
            "error": err,
            "ads_import": import_stats,
        }
        all_rows.extend(rows)

    added, updated = _upsert_signal_rows(session, all_rows, competitor_id)
    results["signals_added"] = added
    results["signals_updated"] = updated
    results["signals_total"] = len(all_rows)
    return results


def external_signal_counts(session: Session) -> dict[str, int]:
    rows = session.execute(
        select(ExternalSignal.signal_type, func.count())
        .group_by(ExternalSignal.signal_type)
    ).all()
    return {str(r[0]): int(r[1]) for r in rows}


def load_external_signals(session: Session, limit_per_type: int = 30) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {
        "DemandSignal": [],
        "Keyword": [],
        "PainPoint": [],
        "ContentDemand": [],
    }
    for st in out:
        recs = session.scalars(
            select(ExternalSignal)
            .where(ExternalSignal.signal_type == st)
            .order_by(ExternalSignal.fetched_at.desc())
            .limit(limit_per_type)
        ).all()
        out[st] = [
            {
                "title": r.title,
                "body": (r.body or "")[:300],
                "url": r.url,
                "value": r.value,
                "source": r.source,
                "query": r.query,
            }
            for r in recs
        ]
    return out
