"""Phase 6–8 行业情报采集（SaaS 先行）。

合规分层（与平台 Connector 同一原则）：
1. 离线快照 feed：INDUSTRY_FEED_DIR/<industry>/*.json（数组或 {"items": [...]}），始终可用；
2. 可选官方 API：Product Hunt GraphQL（需 PRODUCTHUNT_API_TOKEN，无 token 不发起任何网络请求）、
   Apple iTunes Search 与 App Store 排行榜 RSS（公开免凭证）、UN Comtrade（可选 key）；
不做未授权 HTML 抓取。所有来源按 (industry, source, external_id) 幂等 upsert。
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_config
from app.models.industry import IndustryEntity
from app.services.industry import INDUSTRIES

logger = logging.getLogger(__name__)

PH_GRAPHQL_URL = "https://api.producthunt.com/v2/api/graphql"
ITUNES_SEARCH_URL = "https://itunes.apple.com/search"
# Apple 官方公开 Search API（免凭证）；Google Play / Chrome 商店无官方公开 API，保持快照通道
DEFAULT_APP_TERMS = ("laser engraver", "laser cutter")

# UN Comtrade 官方 API：preview 端点免 key（限流，文本字段为空，自行映射国家/品名）；
# 有 COMTRADE_API_KEY 时附加 subscription-key 提高限额
COMTRADE_URL = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"
COMTRADE_REPORTERS = {"156": "中国", "276": "德国", "392": "日本", "410": "韩国", "842": "美国", "380": "意大利"}
HS8456_DESC = "激光/光子束/超声波等加工机床（HS 8456）"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:150]


def _f(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _i(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _normalize(item: dict[str, Any], source: str) -> dict[str, Any] | None:
    """宽容字段映射：name 必填，其余缺省；extra 字段收进 metadata。"""
    name = str(item.get("name") or "").strip()
    if not name:
        return None
    known = {
        "external_id", "name", "vendor", "category", "subcategory", "url", "description",
        "pricing_model", "price_min", "price_max", "currency",
        "rating", "review_count", "popularity", "metadata",
    }
    extra = {k: v for k, v in item.items() if k not in known}
    metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
    return {
        "external_id": str(item.get("external_id") or _slug(name)),
        "name": name,
        "vendor": str(item.get("vendor") or ""),
        "category": str(item.get("category") or ""),
        "subcategory": str(item.get("subcategory") or ""),
        "url": str(item.get("url") or ""),
        "description": str(item.get("description") or ""),
        "pricing_model": str(item.get("pricing_model") or ""),
        "price_min": _f(item.get("price_min")),
        "price_max": _f(item.get("price_max")),
        "currency": str(item.get("currency") or "USD"),
        "rating": _f(item.get("rating")),
        "review_count": _i(item.get("review_count")),
        "popularity": _f(item.get("popularity")),
        "source": source,
        "extra_data": json.dumps({**extra, **metadata}, ensure_ascii=False),
    }


def load_feed_items(industry: str, feed_dir: str | None = None) -> list[dict[str, Any]]:
    """读取 <feed_dir>/<industry>/*.json；文件内容为数组或 {"items": [...]}。"""
    base = Path(feed_dir or get_config().industry_feed_dir) / industry
    if not base.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(base.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("行业快照解析失败 %s: %s", path, exc)
            continue
        rows = payload.get("items") if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            continue
        source = f"snapshot:{path.stem}"
        items.extend(n for n in (_normalize(r, source) for r in rows if isinstance(r, dict)) if n)
    return items


def fetch_producthunt(limit: int = 20, token: str | None = None) -> list[dict[str, Any]]:
    """Product Hunt 官方 GraphQL API；无 token 返回空（不发起请求）。"""
    token = token if token is not None else os.environ.get("PRODUCTHUNT_API_TOKEN", "")
    if not token:
        return []
    query = """
    query($first: Int!) {
      posts(first: $first, order: VOTES) {
        edges { node { id name tagline slug website votesCount reviewsCount reviewsRating
                       topics(first: 1) { edges { node { name } } } } }
      }
    }"""
    resp = requests.post(
        PH_GRAPHQL_URL,
        json={"query": query, "variables": {"first": max(1, min(limit, 50))}},
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        timeout=20,
    )
    resp.raise_for_status()
    edges = (resp.json().get("data") or {}).get("posts", {}).get("edges") or []
    items = []
    for edge in edges:
        node = edge.get("node") or {}
        topics = (node.get("topics") or {}).get("edges") or []
        norm = _normalize({
            "external_id": node.get("slug") or node.get("id"),
            "name": node.get("name"),
            "description": node.get("tagline"),
            "url": node.get("website"),
            "category": (topics[0].get("node") or {}).get("name", "") if topics else "",
            "rating": node.get("reviewsRating"),
            "review_count": node.get("reviewsCount"),
            "popularity": node.get("votesCount"),
            "metadata": {"ph_id": node.get("id")},
        }, "producthunt")
        if norm:
            items.append(norm)
    return items


def fetch_appstore(
    terms: list[str] | None = None,
    country: str = "us",
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Apple 官方 iTunes Search API（公开免凭证）。按搜索词拉取 App，按 external_id 去重。"""
    if terms is None:
        env_terms = [t.strip() for t in os.environ.get("APP_STORE_TERMS", "").split(",") if t.strip()]
        terms = env_terms or list(DEFAULT_APP_TERMS)
    items: list[dict[str, Any]] = []
    for term in terms:
        resp = requests.get(
            ITUNES_SEARCH_URL,
            params={"term": term, "entity": "software", "country": country,
                    "limit": max(1, min(limit, 200))},
            timeout=20,
        )
        resp.raise_for_status()
        for r in resp.json().get("results", []):
            price = _f(r.get("price"))
            norm = _normalize({
                "external_id": str(r.get("trackId") or r.get("bundleId") or ""),
                "name": r.get("trackName"),
                "vendor": r.get("artistName"),
                "category": r.get("primaryGenreName"),
                "url": r.get("trackViewUrl"),
                "description": (r.get("description") or "")[:500],
                "pricing_model": "free" if not price else "paid",
                "price_min": price,
                "currency": r.get("currency") or "USD",
                "rating": r.get("averageUserRating"),
                "review_count": r.get("userRatingCount"),
                "popularity": r.get("userRatingCount"),
                "metadata": {"store": "App Store", "bundle_id": r.get("bundleId"),
                             "version": r.get("version"), "term": term},
            }, "appstore")
            if norm:
                items.append(norm)
    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for it in items:
        if it["external_id"] in seen:
            continue
        seen.add(it["external_id"])
        deduped.append(it)
    return deduped


def fetch_appstore_top(
    country: str = "us",
    chart: str = "top-free",
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Apple 官方 App Store 排行榜 RSS（rss.applemarketingtools.com，免凭证公开接口）。

    rank = 榜内名次（1 起），写入 metadata 随每次同步幂等刷新；不伪造 popularity。
    出网代理复用 CRAWLER_PROXY_URL（未配置则直连）。
    """
    limit = max(1, min(limit, 200))
    proxy = (getattr(get_config(), "crawler_proxy_url", "") or "").strip()
    resp = requests.get(
        f"https://rss.applemarketingtools.com/api/v2/{country}/apps/{chart}/{limit}/apps.json",
        timeout=20,
        proxies={"http": proxy, "https": proxy} if proxy else None,
    )
    resp.raise_for_status()
    results = (resp.json().get("feed") or {}).get("results") or []
    items: list[dict[str, Any]] = []
    for rank, r in enumerate(results, start=1):
        if not isinstance(r, dict):
            continue
        genres = r.get("genres") if isinstance(r.get("genres"), list) else []
        norm = _normalize({
            "external_id": str(r.get("id") or ""),
            "name": r.get("name"),
            "vendor": r.get("artistName"),
            "category": str(genres[0]) if genres else "",
            "url": r.get("url"),
            "metadata": {"rank": rank, "chart": chart, "country": country,
                         "release_date": r.get("releaseDate"),
                         "artwork": r.get("artworkUrl100")},
        }, "appstore_top")
        if norm:
            items.append(norm)
    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for it in items:
        if it["external_id"] in seen:
            continue
        seen.add(it["external_id"])
        deduped.append(it)
    return deduped


def fetch_comtrade(
    reporters: dict[str, str] | None = None,
    period: str | None = None,
    api_key: str | None = None,
) -> list[dict[str, Any]]:
    """UN Comtrade 官方 API：HS 8456 激光加工机床主要出口国年度出口额（流向=世界）。

    工业品宏观情报：回答「谁在生产/出口激光设备、规模多大」。
    免 key preview 端点文本字段为空，国家/品名自行映射；单国失败不中断其余。
    """
    reporters = reporters or COMTRADE_REPORTERS
    period = period or os.environ.get("COMTRADE_PERIOD", "2024")
    key = api_key if api_key is not None else os.environ.get("COMTRADE_API_KEY", "")
    headers = {"Ocp-Apim-Subscription-Key": key} if key else {}
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    for idx, (code, country) in enumerate(reporters.items()):
        if idx and not key:
            time.sleep(1.2)                       # preview 免 key 限流：突发请求需间隔
        try:
            resp = requests.get(
                COMTRADE_URL,
                params={"reporterCode": code, "period": period, "cmdCode": "8456",
                        "partnerCode": "0", "flowCode": "X", "maxRecords": 1},
                headers=headers, timeout=30,
            )
            if resp.status_code == 429 and not key:   # preview 限流：退避后重试一次
                time.sleep(6)
                resp = requests.get(
                    COMTRADE_URL,
                    params={"reporterCode": code, "period": period, "cmdCode": "8456",
                            "partnerCode": "0", "flowCode": "X", "maxRecords": 1},
                    headers=headers, timeout=30,
                )
            resp.raise_for_status()
        except requests.RequestException as exc:
            errors.append(f"{country}: {str(exc)[:80]}")
            continue
        data = (resp.json().get("data") or [])
        if not data:
            continue
        value = _f(data[0].get("primaryValue"))
        norm = _normalize({
            "external_id": f"comtrade-{code}-{period}-X",
            "name": f"HS 8456 激光加工机床 · {country}出口 {period}",
            "vendor": country,
            "category": "贸易流向",
            "subcategory": HS8456_DESC,
            "url": "https://comtradeplus.un.org/",
            "description": f"{period} 年{country}{HS8456_DESC}出口总额 "
                           f"${value:,.0f}（UN Comtrade 官方统计）" if value else "",
            "pricing_model": "",
            "currency": "USD",
            "popularity": value,
            "metadata": {"hs_code": "8456", "period": period, "flow": "export",
                         "trade_value_usd": value, "reporter_code": code},
        }, "comtrade")
        if norm:
            items.append(norm)
    if not items and errors:
        raise requests.RequestException("; ".join(errors)[:200])
    if errors:
        logger.warning("Comtrade 部分国家拉取失败：%s", errors)
    return items


def upsert_items(db: Session, industry: str, items: list[dict[str, Any]]) -> dict[str, int]:
    """按 (industry, source, external_id) 幂等 upsert。"""
    inserted = updated = 0
    for data in items:
        existing = db.scalars(
            select(IndustryEntity).where(
                IndustryEntity.industry == industry,
                IndustryEntity.source == data["source"],
                IndustryEntity.external_id == data["external_id"],
            )
        ).first()
        if existing is None:
            db.add(IndustryEntity(industry=industry, **data))
            inserted += 1
        else:
            for key, value in data.items():
                setattr(existing, key, value)
            existing.status = "active"
            updated += 1
    db.commit()
    return {"inserted": inserted, "updated": updated}


def sync_industry(
    db: Session,
    industry: str,
    *,
    limit: int = 20,
    terms: list[str] | None = None,
    feed_dir: str | None = None,
    ph_token: str | None = None,
) -> dict[str, Any]:
    """同步指定行业：快照 feed + 可选官方 API，幂等落库。"""
    if industry not in INDUSTRIES:
        raise ValueError(f"未知行业 {industry}，可选 {list(INDUSTRIES)}")
    sources: list[dict[str, Any]] = []
    items = load_feed_items(industry, feed_dir)
    if items:
        stats = upsert_items(db, industry, items)
        sources.append({"source": "snapshot", "items": len(items), **stats})
    if industry == "saas":
        try:
            api_items = fetch_producthunt(limit=limit, token=ph_token)
        except requests.RequestException as exc:
            api_items = []
            sources.append({"source": "producthunt", "error": str(exc)[:200]})
        if api_items:
            stats = upsert_items(db, industry, api_items)
            sources.append({"source": "producthunt", "items": len(api_items), **stats})
    if industry == "app":
        try:
            api_items = fetch_appstore(terms=terms, limit=limit)
        except requests.RequestException as exc:
            api_items = []
            sources.append({"source": "appstore", "error": str(exc)[:200]})
        if api_items:
            stats = upsert_items(db, industry, api_items)
            sources.append({"source": "appstore", "items": len(api_items), **stats})
        try:
            top_items = fetch_appstore_top(limit=limit)
        except requests.RequestException as exc:
            top_items = []
            sources.append({"source": "appstore_top", "error": str(exc)[:200]})
        if top_items:
            stats = upsert_items(db, industry, top_items)
            sources.append({"source": "appstore_top", "items": len(top_items), **stats})
    if industry == "b2b":
        try:
            api_items = fetch_comtrade()
        except requests.RequestException as exc:
            api_items = []
            sources.append({"source": "comtrade", "error": str(exc)[:200]})
        if api_items:
            stats = upsert_items(db, industry, api_items)
            sources.append({"source": "comtrade", "items": len(api_items), **stats})
    total = db.scalars(
        select(IndustryEntity.id).where(
            IndustryEntity.industry == industry, IndustryEntity.status == "active"
        )
    ).all()
    return {
        "industry": industry,
        "sources": sources,
        "synced": sum(s.get("items", 0) for s in sources),
        "total": len(total),
        "hint": "" if sources else "无可用数据源：请放入快照文件到 INDUSTRY_FEED_DIR/<industry>/ 或配置官方 API 凭证",
    }
