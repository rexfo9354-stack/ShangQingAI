"""Reddit Data API → PainPoint + ContentDemand。"""

from __future__ import annotations

import hashlib

from app.config import get_config
from app.integrations._http import http_client


def _reddit_token(cfg) -> tuple[str | None, str | None]:
    if not cfg.reddit_client_id or not cfg.reddit_client_secret:
        return None, "未配置 REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET"
    auth = (cfg.reddit_client_id, cfg.reddit_client_secret)
    headers = {"User-Agent": cfg.reddit_user_agent or "ShopifyCompetitorRadar/1.0"}
    data: dict[str, str]
    if cfg.reddit_username and cfg.reddit_password:
        data = {"grant_type": "password", "username": cfg.reddit_username, "password": cfg.reddit_password}
    else:
        data = {"grant_type": "client_credentials"}
    try:
        with http_client() as client:
            resp = client.post(
                "https://www.reddit.com/api/v1/access_token",
                auth=auth,
                data=data,
                headers=headers,
            )
            resp.raise_for_status()
            token = resp.json().get("access_token")
            if not token:
                return None, "Reddit token 为空"
            return token, None
    except Exception as exc:
        return None, f"Reddit OAuth: {exc}"


def fetch_reddit(query: str, limit: int = 15) -> tuple[list[dict], str | None]:
    cfg = get_config()
    token, err = _reddit_token(cfg)
    if err:
        return [], err
    headers = {
        "Authorization": f"bearer {token}",
        "User-Agent": cfg.reddit_user_agent or "ShopifyCompetitorRadar/1.0",
    }
    try:
        with http_client() as client:
            resp = client.get(
                "https://oauth.reddit.com/search",
                params={"q": query, "limit": limit, "sort": "relevance", "type": "link"},
                headers=headers,
            )
            if resp.status_code == 403:
                return [], "Reddit Search 需 script 账号：配置 REDDIT_USERNAME / REDDIT_PASSWORD"
            resp.raise_for_status()
            data = resp.json()
    except Exception as exc:
        return [], f"Reddit Search: {exc}"

    out: list[dict] = []
    for child in data.get("data", {}).get("children", []):
        post = child.get("data") or {}
        pid = str(post.get("id") or "")
        title = str(post.get("title") or "")
        selftext = str(post.get("selftext") or "")[:2000]
        subreddit = str(post.get("subreddit") or "")
        url = f"https://www.reddit.com{post.get('permalink') or ''}"
        score = float(post.get("score") or 0)
        key = hashlib.sha1(f"reddit|{pid}".encode()).hexdigest()[:24]
        pain_text = title if len(title) > 20 else (selftext[:200] or title)
        out.append({
            "signal_type": "PainPoint",
            "source": "reddit",
            "query": query,
            "dedupe_key": key,
            "title": title,
            "body": selftext or title,
            "url": url,
            "value": score,
            "payload_json": {"subreddit": subreddit, "comments": post.get("num_comments")},
        })
        out.append({
            "signal_type": "ContentDemand",
            "source": "reddit",
            "query": query,
            "dedupe_key": key + ":cd",
            "title": f"r/{subreddit}: {title[:120]}",
            "body": "community discussion demand",
            "url": url,
            "value": score,
            "payload_json": {"subreddit": subreddit, "kind": "post"},
        })
    return out, None
