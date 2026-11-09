"""YouTube Data API → ContentDemand + Keyword。"""

from __future__ import annotations

import hashlib

from app.config import get_config
from app.integrations._http import http_client


def fetch_youtube(query: str, limit: int = 12) -> tuple[list[dict], str | None]:
    cfg = get_config()
    if not cfg.youtube_api_key:
        return [], "未配置 YOUTUBE_API_KEY"
    try:
        with http_client() as client:
            resp = client.get(
                "https://www.googleapis.com/youtube/v3/search",
                params={
                    "part": "snippet",
                    "q": query,
                    "type": "video",
                    "maxResults": min(limit, 25),
                    "order": "relevance",
                    "key": cfg.youtube_api_key,
                },
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        return [], f"YouTube API: {exc}"

    out: list[dict] = []
    for item in data.get("items", []):
        vid = str(item.get("id", {}).get("videoId") or "")
        sn = item.get("snippet") or {}
        title = str(sn.get("title") or "")
        desc = str(sn.get("description") or "")[:1500]
        url = f"https://www.youtube.com/watch?v={vid}" if vid else ""
        key = hashlib.sha1(f"yt|{vid}".encode()).hexdigest()[:24]
        out.append({
            "signal_type": "ContentDemand",
            "source": "youtube",
            "query": query,
            "dedupe_key": key,
            "title": title,
            "body": desc,
            "url": url,
            "value": None,
            "payload_json": {"channel": sn.get("channelTitle"), "published": sn.get("publishedAt")},
        })
        if title:
            out.append({
                "signal_type": "Keyword",
                "source": "youtube",
                "query": query,
                "dedupe_key": key + ":kw",
                "title": title,
                "body": "video title keyword proxy",
                "url": url,
                "value": None,
                "payload_json": {"kind": "video_title"},
            })
    return out, None
