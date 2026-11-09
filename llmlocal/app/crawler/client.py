"""共享 HTTP 客户端（限速 / UA / 超时 / 可选出口代理）。

CRAWLER_PROXY_URL 留空时直连；配置后所有采集请求经该代理出口，
用于 429 出口 IP 封禁时切换 IP（如 http://user:pass@host:port 或 socks5://...）。
"""

from __future__ import annotations

import httpx

from app.config import get_config

_cfg = get_config()


def _proxy() -> str | None:
    return (getattr(_cfg, "crawler_proxy_url", "") or "").strip() or None


def make_client(timeout: float | None = None) -> httpx.Client:
    return httpx.Client(
        timeout=timeout or _cfg.crawler_timeout,
        headers={"User-Agent": _cfg.crawler_user_agent, "Accept-Language": "en-US,en;q=0.9"},
        follow_redirects=True,
        proxy=_proxy(),
    )


async def make_async_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=_cfg.crawler_timeout,
        headers={"User-Agent": _cfg.crawler_user_agent},
        follow_redirects=True,
        proxy=_proxy(),
    )
