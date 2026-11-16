"""TikTok Creative Center → Ad 表集成。

TikTok Creative Center 无公开 API，本模块按以下优先级获取数据：
1. TIKTOK_API_KEY（可选）：TikTok Marketing API 白名单（极少人有）
2. SERPER_API_KEY / SERPAPI_API_KEY：代理搜索 Creative Center 页面
3. 全部缺失时诚实跳过，返回 err 说明配置缺失

输出：list[dict]（对齐 ads_collector.import_ads 字段）+ 可选 ExternalSignal。
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from app.config import get_config
from app.integrations._http import http_client

log = logging.getLogger(__name__)


def _serper_search(query: str, api_key: str, limit: int = 25) -> tuple[list[dict], str | None]:
    """走 Serper 的 creative center 搜索（免费层每天 2500 次）。"""
    try:
        with http_client(timeout=30) as client:
            resp = client.post(
                "https://google.serper.dev/search",
                headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
                json={"q": query, "num": min(limit, 50)},
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        return [], f"Serper: {exc}"

    organic = data.get("organic") or []
    out: list[dict] = []
    for item in organic:
        link = str(item.get("link") or "")
        if "tiktok.com" not in link and "ads.tiktok.com" not in link:
            continue
        title = str(item.get("title") or "")
        snippet = str(item.get("snippet") or "")
        out.append({
            "advertiser": _guess_advertiser_from_title(title, snippet),
            "advertiser_id": "",
            "landing_page": link,
            "headline": title[:500],
            "body": snippet[:2000],
            "format": "video",
            "channel": "TIKTOK",
            "country": "US",
            "price": None,
            "offer": "",
            "creative_hash": hashlib.sha256((title + link).encode()).hexdigest()[:32],
            "copy_hash": hashlib.sha256(snippet.encode()).hexdigest()[:32],
            "first_seen": item.get("date") or "",
            "source": "serper",
        })
    return out, None


def _guess_advertiser_from_title(title: str, snippet: str) -> str:
    """从标题/摘要粗糙提取品牌名（首段大写词或站点域名）。"""
    # 尝试从 URL 里取域名的反方向——标题里找首段非标点词
    import re
    # "Brand Name — Product: Description" → "Brand Name"
    parts = re.split(r"\s*[—|:\-–]\s*", title, maxsplit=2)
    if parts and parts[0]:
        adv = parts[0].strip()[:80]
        if adv and len(adv) >= 2 and not adv.lower().startswith(("tiktok", "shop", "buy", "best")):
            return adv
    return snippet[:80] if snippet else "TikTok Advertiser"


def fetch_tiktok_creative_center(
    query: str,
    country: str = "US",
    limit: int = 25,
) -> tuple[list[dict], dict[str, Any], str | None]:
    """采集 TikTok Creative Center 广告。

    返回：(ad_records, meta, err)
    ad_records 对齐 ads_collector.import_ads 的 records 字段。
    优先走 Serper/SERPAPI 代理；TikTok Marketing API 保留为扩展入口。
    """
    cfg = get_config()

    # 路径 1：Serper 代理搜索（推荐）
    if cfg.serper_api_key:
        records, err = _serper_search(
            f"site:ads.tiktok.com/business/creativecenter/ {query}",
            cfg.serper_api_key,
            limit,
        )
        meta = {"source": "serper", "count": len(records), "platform": "tiktok"}
        return records, meta, err

    # 路径 2：SERPAPI 代理（Serper 也有配额但不同服务商）
    if cfg.serpapi_api_key:
        try:
            with http_client(timeout=30) as client:
                resp = client.get(
                    "https://serpapi.com/search.json",
                    params={
                        "engine": "google",
                        "q": f"site:ads.tiktok.com/business/creativecenter/ {query}",
                        "gl": country.lower(),
                        "num": min(limit, 50),
                        "api_key": cfg.serpapi_api_key,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            return [], {"source": "serpapi", "count": 0}, f"SERPAPI: {exc}"
        records = []
        for item in data.get("organic_results") or []:
            link = str(item.get("link") or "")
            if "tiktok.com" not in link:
                continue
            title = str(item.get("title") or "")
            snippet = str(item.get("snippet") or "")
            records.append({
                "advertiser": _guess_advertiser_from_title(title, snippet),
                "advertiser_id": "",
                "landing_page": link,
                "headline": title[:500],
                "body": snippet[:2000],
                "format": "video",
                "channel": "TIKTOK",
                "country": country,
                "price": None,
                "offer": "",
                "creative_hash": hashlib.sha256((title + link).encode()).hexdigest()[:32],
                "copy_hash": hashlib.sha256(snippet.encode()).hexdigest()[:32],
                "source": "serpapi",
            })
        meta = {"source": "serpapi", "count": len(records), "platform": "tiktok"}
        return records, meta, None

    # 全部缺失：诚实跳过
    return [], {"source": "none", "count": 0}, "未配置 SERPER_API_KEY 或 SERPAPI_API_KEY（TikTok Creative Center 无公开 API，需代理搜索）"
