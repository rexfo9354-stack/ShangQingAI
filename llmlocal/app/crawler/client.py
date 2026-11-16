"""共享 HTTP 客户端（限速 / UA 指纹池 / 超时 / 可选出口代理 / Cloudflare 拦截检测）。

CRAWLER_PROXY_URL 留空时直连；配置后所有采集请求经该代理出口，
用于 429 出口 IP 封禁时切换 IP（如 http://user:pass@host:port 或 socks5://...）。
"""

from __future__ import annotations

import random

import httpx

from app.config import get_config

_cfg = get_config()

# 未安装 brotli 时不能声明支持 br，否则 httpx 拿到原始压缩字节，HTML 全是乱码
try:  # pragma: no cover - 取决于运行环境
    import brotli  # noqa: F401

    _ACCEPT_ENCODING = "gzip, deflate, br"
except ImportError:  # pragma: no cover
    _ACCEPT_ENCODING = "gzip, deflate"


def _proxy() -> str | None:
    return (getattr(_cfg, "crawler_proxy_url", "") or "").strip() or None


# --- Cloudflare 拦截特征（header + body）---
CF_HEADER_KEYWORDS = ("cf-ray", "server")
CF_HEADER_VALUES = ("cloudflare",)
CF_BODY_KEYWORDS = (
    "just a moment",
    "enable javascript and cookies",
    "challenge-platform",
    "window._cf_challenge",
    "checking your browser",
    "ray id:",
    "attention required!",
    "blocked",
)


def cf_challenged(status_code: int, headers: dict | httpx.Headers, body_head: str = "") -> bool:
    """Cloudflare / WAF 拦截判断。返回 True 表示已被挑战页拦截。

    判断优先级：
    1) 429 / 403 明确拦截
    2) body_head 含 Cloudflare challenge 特征（无论状态码 —— Cloudflare 人机校验经常返回 200）

    注意：**不能仅凭 server/响应头里含 cloudflare 就判拦截**，因为全球 30%+ 网站用 Cloudflare 做 CDN，
    响应头 server=cloudflare 是常态标记不是拦截标记。
    """
    body_head = (body_head or "").lower()
    if status_code in (429, 403):
        return True
    if body_head:
        for kw in CF_BODY_KEYWORDS:
            if kw in body_head:
                return True
    return False


# --- 浏览器指纹池（真实采集到的 UA + 配套 Sec-Ch-UA）---
# 每套指纹模拟一次"同浏览器会话"，避免 Cloudflare 按单次 UA 聚类封站
_UA_SET: list[dict[str, str]] = [
    # Chrome 124 · Win11
    {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
        "sec-ch-ua": '"Chromium";v="124", "Google Chrome";v="124", "Not-A.Brand";v="99"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "accept-language": "en-US,en;q=0.9",
    },
    # Chrome 122 · Mac
    {
        "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"),
        "sec-ch-ua": '"Chromium";v="122", "Google Chrome";v="122", "Not;A=Brand";v="24", "Not.A/Brand";v="8"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"macOS"',
        "accept-language": "en-GB,en;q=0.9",
    },
    # Edge 123 · Win10
    {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36 Edg/123.0.0.0"),
        "sec-ch-ua": '"Edg";v="123", "Not/A)Brand";v="8", "Chromium";v="123"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "accept-language": "en-US,en;q=0.9",
    },
    # Safari 17 · Mac（Cloudflare 对 Safari 宽松）
    {
        "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4) AppleWebKit/605.1.15 "
                       "(KHTML, like Gecko) Version/17.4 Safari/605.1.15"),
        "accept-language": "en-US,en;q=0.9",
    },
    # Firefox 126 · Win11
    {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:126.0) Gecko/20100101 Firefox/126.0",
        "accept-language": "en-US,en;q=0.8",
    },
]


def build_browser_headers(*, pick: int | None = None, extra: dict[str, str] | None = None) -> dict[str, str]:
    """返回一套随机浏览器指纹头，Cloudflare 看到的请求特征更接近真人。

    pick 指定索引时固定用某套指纹；否则随机。extra 里的键会覆盖默认指纹。
    """
    idx = pick if pick is not None else random.randrange(len(_UA_SET))
    headers = dict(_UA_SET[idx])
    headers.setdefault("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8")
    headers.setdefault("Accept-Encoding", _ACCEPT_ENCODING)
    if extra:
        headers.update(extra)
    return headers


def make_client(timeout: float | None = None, *, fingerprint: int | None = None) -> httpx.Client:
    return httpx.Client(
        timeout=timeout or _cfg.crawler_timeout,
        headers=build_browser_headers(pick=fingerprint),
        follow_redirects=True,
        proxy=_proxy(),
    )


async def make_async_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=_cfg.crawler_timeout,
        headers=build_browser_headers(),
        follow_redirects=True,
        proxy=_proxy(),
    )
