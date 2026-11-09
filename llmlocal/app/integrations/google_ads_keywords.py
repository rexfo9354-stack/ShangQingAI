"""Google Ads API · Keyword Planner → Keyword + DemandSignal。"""

from __future__ import annotations

import hashlib
from typing import Any

from app.config import get_config

# Geo target constant IDs (Google Ads) · 常用市场
_GEO_TARGET_IDS: dict[str, int] = {
    "US": 2840,
    "GB": 2826,
    "CA": 2124,
    "AU": 2036,
    "DE": 2276,
    "FR": 2250,
    "JP": 2392,
    "CN": 2156,
    "HK": 2344,
    "TW": 2158,
    "SG": 2702,
}


def _competition_label(enum_val: Any) -> str:
    name = getattr(enum_val, "name", None) or str(enum_val)
    return name.replace("UNSPECIFIED", "—").replace("_", " ").title()


def _micros_to_cpc(micros: int | None) -> float | None:
    if micros is None:
        return None
    try:
        return round(int(micros) / 1_000_000, 2)
    except (TypeError, ValueError):
        return None


def fetch_google_keyword_planner(query: str, geo: str = "US") -> tuple[list[dict], str | None]:
    cfg = get_config()
    missing = [
        name
        for name, val in (
            ("GOOGLE_ADS_DEVELOPER_TOKEN", cfg.google_ads_developer_token),
            ("GOOGLE_ADS_CLIENT_ID", cfg.google_ads_client_id),
            ("GOOGLE_ADS_CLIENT_SECRET", cfg.google_ads_client_secret),
            ("GOOGLE_ADS_REFRESH_TOKEN", cfg.google_ads_refresh_token),
            ("GOOGLE_ADS_CUSTOMER_ID", cfg.google_ads_customer_id),
        )
        if not (val or "").strip()
    ]
    if missing:
        return [], f"未配置 {', '.join(missing)}（见 P07 · API 配置）"

    try:
        from google.ads.googleads.client import GoogleAdsClient
    except ImportError:
        return [], "未安装 google-ads（pip install google-ads）"

    geo_key = (geo or cfg.pop_default_geo or "US").upper()
    geo_id = _GEO_TARGET_IDS.get(geo_key, _GEO_TARGET_IDS["US"])
    customer_id = cfg.google_ads_customer_id.replace("-", "").strip()

    credentials = {
        "developer_token": cfg.google_ads_developer_token.strip(),
        "client_id": cfg.google_ads_client_id.strip(),
        "client_secret": cfg.google_ads_client_secret.strip(),
        "refresh_token": cfg.google_ads_refresh_token.strip(),
        "use_proto_plus": True,
    }

    try:
        client = GoogleAdsClient.load_from_dict(credentials)
        service = client.get_service("KeywordPlanIdeaService")
        request = client.get_type("GenerateKeywordIdeasRequest")
        request.customer_id = customer_id
        request.language = "languageConstants/1000"
        request.geo_target_constants.append(f"geoTargetConstants/{geo_id}")
        request.include_adult_keywords = False
        request.keyword_plan_network = client.enums.KeywordPlanNetworkEnum.GOOGLE_SEARCH
        request.keyword_seed.keywords.append(query.strip())

        ideas = service.generate_keyword_ideas(request=request)
    except Exception as exc:
        return [], f"Google Keyword Planner: {exc}"

    out: list[dict] = []
    for idea in ideas:
        if len(out) >= 25:
            break
        metrics = idea.keyword_idea_metrics
        kw = str(idea.text or "").strip()
        if not kw:
            continue
        monthly = getattr(metrics, "avg_monthly_seearches", None)
        try:
            monthly_int = int(monthly) if monthly is not None else None
        except (TypeError, ValueError):
            monthly_int = None
        competition = _competition_label(getattr(metrics, "competition", None))
        cpc = _micros_to_cpc(getattr(metrics, "average_cpc_micros", None))
        low_bid = _micros_to_cpc(getattr(metrics, "low_top_of_page_bid_micros", None))
        high_bid = _micros_to_cpc(getattr(metrics, "high_top_of_page_bid_micros", None))

        key = hashlib.sha1(f"gkp|{kw}|{geo_key}".encode()).hexdigest()[:24]
        body_parts = [f"competition={competition}"]
        if cpc is not None:
            body_parts.append(f"avg_cpc={cpc}")
        if low_bid is not None and high_bid is not None:
            body_parts.append(f"top_bid={low_bid}-{high_bid}")

        out.append({
            "signal_type": "Keyword",
            "source": "google_keyword_planner",
            "query": query,
            "dedupe_key": key,
            "title": kw,
            "body": " · ".join(body_parts),
            "url": "",
            "value": float(monthly_int) if monthly_int is not None else None,
            "payload_json": {
                "monthly_searches": monthly_int,
                "competition": competition,
                "average_cpc": cpc,
                "low_top_of_page_bid": low_bid,
                "high_top_of_page_bid": high_bid,
                "geo": geo_key,
            },
        })

        if monthly_int is not None and monthly_int >= 1000:
            dkey = hashlib.sha1(f"gkp|demand|{kw}".encode()).hexdigest()[:24]
            out.append({
                "signal_type": "DemandSignal",
                "source": "google_keyword_planner",
                "query": query,
                "dedupe_key": dkey,
                "title": kw,
                "body": f"monthly_searches={monthly_int} · competition={competition}",
                "url": "",
                "value": float(monthly_int),
                "payload_json": {
                    "monthly_searches": monthly_int,
                    "competition": competition,
                    "average_cpc": cpc,
                    "geo": geo_key,
                },
            })

    return out, None
