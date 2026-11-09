"""Serper / SerpAPI → Keyword + DemandSignal（SERP 意图）。"""

from __future__ import annotations

import hashlib
from typing import Any

from app.config import get_config
from app.integrations._http import http_client


def _signals_from_serper(data: dict, query: str) -> list[dict]:
    out: list[dict] = []
    for item in data.get("organic", [])[:15]:
        link = str(item.get("link") or "")
        title = str(item.get("title") or "")
        snippet = str(item.get("snippet") or "")
        key = hashlib.sha1(f"serper|{link}|{title}".encode()).hexdigest()[:24]
        out.append({
            "signal_type": "Keyword",
            "source": "google_serp",
            "query": query,
            "dedupe_key": key,
            "title": title,
            "body": snippet,
            "url": link,
            "value": None,
            "payload_json": {"provider": "serper", "position": item.get("position")},
        })
    for item in data.get("relatedSearches", [])[:10]:
        q = str(item if isinstance(item, str) else item.get("query") or "")
        if not q:
            continue
        key = hashlib.sha1(f"serper|rel|{q}".encode()).hexdigest()[:24]
        out.append({
            "signal_type": "DemandSignal",
            "source": "google_serp",
            "query": query,
            "dedupe_key": key,
            "title": q,
            "body": "related search",
            "url": "",
            "value": None,
            "payload_json": {"provider": "serper", "kind": "related_search"},
        })
    if data.get("answerBox"):
        ab = data["answerBox"]
        title = str(ab.get("title") or ab.get("snippet") or query)
        key = hashlib.sha1(f"serper|ab|{title}".encode()).hexdigest()[:24]
        out.append({
            "signal_type": "DemandSignal",
            "source": "google_serp",
            "query": query,
            "dedupe_key": key,
            "title": title,
            "body": str(ab.get("snippet") or ""),
            "url": str(ab.get("link") or ""),
            "value": None,
            "payload_json": {"provider": "serper", "kind": "answer_box"},
        })
    return out


def _signals_from_serpapi(data: dict, query: str) -> list[dict]:
    out: list[dict] = []
    for item in data.get("organic_results", [])[:15]:
        link = str(item.get("link") or "")
        title = str(item.get("title") or "")
        snippet = str(item.get("snippet") or "")
        key = hashlib.sha1(f"serpapi|{link}|{title}".encode()).hexdigest()[:24]
        out.append({
            "signal_type": "Keyword",
            "source": "google_serp",
            "query": query,
            "dedupe_key": key,
            "title": title,
            "body": snippet,
            "url": link,
            "value": None,
            "payload_json": {"provider": "serpapi", "position": item.get("position")},
        })
    for item in data.get("related_searches", [])[:10]:
        q = str(item.get("query") or "")
        if not q:
            continue
        key = hashlib.sha1(f"serpapi|rel|{q}".encode()).hexdigest()[:24]
        out.append({
            "signal_type": "DemandSignal",
            "source": "google_serp",
            "query": query,
            "dedupe_key": key,
            "title": q,
            "body": "related search",
            "url": "",
            "value": None,
            "payload_json": {"provider": "serpapi", "kind": "related_search"},
        })
    return out


def fetch_serper(query: str, geo: str = "us") -> tuple[list[dict], str | None]:
    cfg = get_config()
    if not (cfg.serper_api_key or "").strip():
        return [], "未配置 SERPER_API_KEY"
    try:
        with http_client() as client:
            resp = client.post(
                cfg.serper_api_url,
                headers={"X-API-KEY": cfg.serper_api_key, "Content-Type": "application/json"},
                json={"q": query, "gl": geo.lower(), "hl": "en"},
            )
            resp.raise_for_status()
            return _signals_from_serper(resp.json(), query), None
    except Exception as exc:
        return [], f"Serper: {exc}"


def fetch_serpapi(query: str, geo: str = "us") -> tuple[list[dict], str | None]:
    cfg = get_config()
    if not (cfg.serpapi_api_key or "").strip():
        return [], "未配置 SERPAPI_API_KEY"
    try:
        with http_client(timeout=45) as client:
            resp = client.get(
                "https://serpapi.com/search.json",
                params={"engine": "google", "q": query, "gl": geo.lower(), "api_key": cfg.serpapi_api_key},
            )
            resp.raise_for_status()
            return _signals_from_serpapi(resp.json(), query), None
    except Exception as exc:
        return [], f"SerpAPI: {exc}"


def fetch_serp(query: str, geo: str = "us") -> tuple[list[dict], str | None]:
    """兼容旧调用：优先 Serper，否则 SerpAPI。"""
    cfg = get_config()
    if (cfg.serper_api_key or "").strip():
        return fetch_serper(query, geo)
    if (cfg.serpapi_api_key or "").strip():
        return fetch_serpapi(query, geo)
    return [], "未配置 SERPER_API_KEY 或 SERPAPI_API_KEY"
