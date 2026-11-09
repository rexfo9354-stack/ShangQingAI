"""共享 HTTP 客户端（限速 / UA / 超时）。"""

from __future__ import annotations

import httpx

from app.config import get_config

_cfg = get_config()


def make_client(timeout: float | None = None) -> httpx.Client:
    return httpx.Client(
        timeout=timeout or _cfg.crawler_timeout,
        headers={"User-Agent": _cfg.crawler_user_agent, "Accept-Language": "en-US,en;q=0.9"},
        follow_redirects=True,
    )


async def make_async_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=_cfg.crawler_timeout,
        headers={"User-Agent": _cfg.crawler_user_agent},
        follow_redirects=True,
    )