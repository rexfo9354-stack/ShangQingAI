"""竞品 / 店铺网址规范化（支持多种用户输入格式）。"""

from __future__ import annotations

from urllib.parse import urlparse


def normalize_competitor_site(*candidates: str) -> tuple[str, str]:
    """
    解析用户输入的站点网址，返回 (根域名, 首页 URL)。

    支持例如：
    - http://www.example.com/
    - https://www.example.com/
    - www.example.com
    - example.com
    """
    raw = ""
    for c in candidates:
        if (c or "").strip():
            raw = c.strip()
            break
    if not raw:
        return "", ""
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw.lstrip("/")
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if not host or "." not in host:
        return "", ""
    domain = host[4:] if host.startswith("www.") else host
    scheme = parsed.scheme if parsed.scheme in ("http", "https") else "https"
    netloc = parsed.netloc or host
    homepage = f"{scheme}://{netloc}".rstrip("/")
    return domain, homepage
