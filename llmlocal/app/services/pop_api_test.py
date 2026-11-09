"""P07 外部 API · 轻量连通性探测（使用已保存的 .env）。

注意：本模块是业务代码（被 API 路由引用），文件名以 _test.py 结尾会被 pytest
误当作测试模块收集（test_pop_provider 会被要求 provider fixture）。
用 __test__ = False 显式声明，避免污染测试套件。
"""

from __future__ import annotations

__test__ = False

import time
from typing import Any, Callable

from app.config import get_config, reload_config
from app.integrations.google_ads_keywords import fetch_google_keyword_planner
from app.integrations.reddit import _reddit_token
from app.integrations.trends import fetch_trends
from app.integrations.youtube import fetch_youtube
from app.integrations._http import http_client


def _timed(fn: Callable[[], tuple[bool, str]]) -> dict[str, Any]:
    t0 = time.perf_counter()
    ok, message = fn()
    ms = int((time.perf_counter() - t0) * 1000)
    return {"ok": ok, "message": message, "latency_ms": ms}


def _test_serper() -> tuple[bool, str]:
    cfg = get_config()
    if not (cfg.serper_api_key or "").strip():
        return False, "未配置 SERPER_API_KEY（请先保存）"
    try:
        with http_client(timeout=25) as client:
            resp = client.post(
                cfg.serper_api_url,
                headers={"X-API-KEY": cfg.serper_api_key, "Content-Type": "application/json"},
                json={"q": "test", "gl": "us", "hl": "en", "num": 3},
            )
            resp.raise_for_status()
            data = resp.json()
        n = len(data.get("organic") or [])
        return True, f"Serper 连接成功 · 返回 {n} 条 organic 结果"
    except Exception as exc:
        return False, f"Serper 失败 · {exc}"


def _test_serpapi() -> tuple[bool, str]:
    cfg = get_config()
    if not (cfg.serpapi_api_key or "").strip():
        return False, "未配置 SERPAPI_API_KEY（请先保存）"
    try:
        with http_client(timeout=45) as client:
            resp = client.get(
                "https://serpapi.com/search.json",
                params={"engine": "google", "q": "test", "gl": "us", "api_key": cfg.serpapi_api_key, "num": 3},
            )
            resp.raise_for_status()
            data = resp.json()
        if data.get("error"):
            return False, f"SerpAPI · {data['error']}"
        n = len(data.get("organic_results") or [])
        return True, f"SerpAPI 连接成功 · 返回 {n} 条 organic 结果"
    except Exception as exc:
        return False, f"SerpAPI 失败 · {exc}"


def _test_youtube() -> tuple[bool, str]:
    rows, err = fetch_youtube("test", limit=1)
    if err:
        return False, err
    return True, f"YouTube Data API 连接成功 · 样本 {len(rows)} 条"


def _test_reddit() -> tuple[bool, str]:
    cfg = get_config()
    token, err = _reddit_token(cfg)
    if err:
        return False, err
    return True, "Reddit OAuth 成功 · 已获取 access_token"


def _test_meta() -> tuple[bool, str]:
    cfg = get_config()
    token = (cfg.meta_ad_library_token or cfg.meta_access_token or "").strip()
    if not token:
        return False, "未配置 META_AD_LIBRARY_TOKEN 或 META_ACCESS_TOKEN"
    version = cfg.meta_graph_version or "v21.0"
    url = f"https://graph.facebook.com/{version}/ads_archive"
    params = {
        "search_terms": "test",
        "ad_reached_countries": '["US"]',
        "ad_type": "ALL",
        "fields": "id",
        "limit": 1,
        "access_token": token,
    }
    try:
        with http_client(timeout=45) as client:
            resp = client.get(url, params=params)
            body = resp.json()
            if resp.status_code != 200:
                err = body.get("error", {}) if isinstance(body, dict) else {}
                return False, f"Meta Ad Library · {err.get('message', resp.text[:200])}"
        return True, "Meta Ad Library API 连接成功"
    except Exception as exc:
        return False, f"Meta 失败 · {exc}"


def _test_trends() -> tuple[bool, str]:
    rows, err = fetch_trends("test", geo="US")
    if err:
        return False, err
    return True, f"Google Trends（pytrends）可用 · 样本 {len(rows)} 条（非官方 API）"


def _test_gads() -> tuple[bool, str]:
    rows, err = fetch_google_keyword_planner("test", geo="US")
    if err:
        return False, err
    return True, f"Keyword Planner 连接成功 · 样本 {len(rows)} 条关键词指标"


_PROVIDERS: dict[str, Callable[[], tuple[bool, str]]] = {
    "serper": _test_serper,
    "serpapi": _test_serpapi,
    "trends": _test_trends,
    "youtube": _test_youtube,
    "reddit": _test_reddit,
    "meta": _test_meta,
    "gads": _test_gads,
}


def test_pop_provider(provider: str) -> dict[str, Any]:
    reload_config()
    key = (provider or "").strip().lower()
    fn = _PROVIDERS.get(key)
    if not fn:
        return {"ok": False, "provider": key, "message": f"未知 provider: {provider}"}
    out = _timed(fn)
    out["provider"] = key
    return out
