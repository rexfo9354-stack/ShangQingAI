from __future__ import annotations

import httpx

from app.config import get_config


def http_client(timeout: float | None = None) -> httpx.Client:
    cfg = get_config()
    return httpx.Client(timeout=timeout or cfg.crawler_timeout, follow_redirects=True)
