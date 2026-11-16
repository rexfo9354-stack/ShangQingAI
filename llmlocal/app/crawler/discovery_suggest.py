"""关键词发现：中文关键词 → 检索词翻译 → Serper 多查询 → 独立站候选打分。

只产出候选（不写库）：向导里由用户勾选后才作为种子进入 discover()。
"""

from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.parse import urlparse

import httpx

from app.config import get_config
from app.crawler.client import build_browser_headers, make_client
from app.llm.ollama_client import LLMUnavailable, get_ollama

log = logging.getLogger(__name__)
_cfg = get_config()

# 本机出口代理未启动时，整条检索链路会静默返回空；这里记住一次降级结果，改为直连
_DIRECT_MODE = False
# 本轮检索的失败信息（Serper 连接失败 / 非 200），用于把「空结果」和「服务不可用」区分开
_LAST_ERRORS: list[str] = []

# 市场 → (gl, hl)：gl 影响 Google 地区，hl 影响界面语言
MARKET_LOCALES = {
    "美国": ("us", "en"),
    "欧洲": ("gb", "en"),
    "东南亚": ("sg", "en"),
    "全球": ("us", "en"),
    "日本": ("jp", "ja"),
    "韩国": ("kr", "ko"),
    "中东": ("ae", "en"),
    "拉美": ("mx", "es"),
}

# gl → 查询用国家名：统一用英文，避免中文市场名混入英文检索词
_COUNTRY_NAME = {"us": "USA", "gb": "UK", "sg": "Singapore", "jp": "Japan", "kr": "Korea",
                 "ae": "UAE", "mx": "Mexico"}

# 平台 / 媒体 / 工具站：作为竞品种子没有意义，直接排除
_BLOCKED_DOMAINS = {
    "amazon.com", "amazon.co.uk", "amazon.de", "ebay.com", "etsy.com", "walmart.com",
    "aliexpress.com", "alibaba.com", "1688.com", "taobao.com", "jd.com", "temu.com",
    "target.com", "bestbuy.com", "homedepot.com", "wayfair.com", "costco.com",
    "reddit.com", "youtube.com", "pinterest.com", "facebook.com", "instagram.com",
    "tiktok.com", "twitter.com", "x.com", "linkedin.com", "quora.com", "medium.com",
    "wikipedia.org", "forbes.com", "businessinsider.com", "nytimes.com", "bbc.com",
    "cnn.com", "theguardian.com", "techcrunch.com", "trustpilot.com", "yelp.com",
    "shopify.com", "google.com", "bing.com", "similarweb.com", "semrush.com",
    "ahrefs.com", "g2.com", "capterra.com", "github.com", "crunchbase.com",
    "upwork.com", "fiverr.com", "indeed.com", "glassdoor.com", "apps.apple.com",
}

_SHOPIFY_SIGNALS = ("cdn.shopify.com", "shopify.theme", "myshopify.com", "shopifycdn.com")

# 榜单 / 媒体文章：本身不能当竞品，但可从中反查品牌外链
_ARTICLE_HOSTS = (
    "forbes.com", "businessinsider.com", "nytimes.com", "bbc.com", "cnn.com",
    "theguardian.com", "techcrunch.com", "medium.com", "wired.com", "engadget.com",
    "theverge.com", "pcmag.com", "cnet.com", "vice.com", "buzzfeed.com",
)

# 静态资源 / 社交 / 统计域名：从文章里抽外链时排除
_ASSET_HOSTS = (
    "google.com", "gstatic.com", "fonts.googleapis.com", "cloudflare.com", "jsdelivr.net",
    "unpkg.com", "youtube.com", "facebook.com", "instagram.com", "twitter.com", "x.com",
    "linkedin.com", "pinterest.com", "tiktok.com", "doubleclick.net", "googletagmanager.com",
)

# 平台店铺：默认按噪音过滤；仅当用户显式勾选对应站点类型时才放行
_MARKETPLACE_ALLOW: dict[str, tuple[str, ...]] = {
    "amazon": ("amazon.",),
    "ebay": ("ebay.",),
    "walmart": ("walmart.com",),
    "etsy": ("etsy.com",),
    "aliexpress": ("aliexpress.",),
    "temu": ("temu.com",),
}


def _marketplace_of(domain: str) -> str:
    d = (domain or "").lower()
    for code, suffixes in _MARKETPLACE_ALLOW.items():
        if any(s in d for s in suffixes):
            return code
    return ""


def _wants_marketplace(site_type: str) -> bool:
    """用户是否显式勾选了平台店铺（默认全部类型不收平台域，避免噪音）。"""
    wanted = {p.strip() for p in (site_type or "").lower().split(",") if p.strip()}
    if not wanted or "all" in wanted:
        return False
    return "marketplace" in wanted or any(w in _MARKETPLACE_ALLOW for w in wanted)


def _wants_shopify(site_type: str) -> bool:
    """是否需要追加 site:myshopify.com 高召回查询。"""
    wanted = {p.strip() for p in (site_type or "").lower().split(",") if p.strip()}
    if not wanted or "all" in wanted or "independent" in wanted:
        return True
    return "shopify" in wanted


# 站点类型细分：按首页特征识别建站平台（顺序敏感，命中即止）
_PLATFORM_SIGNALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("shopify", _SHOPIFY_SIGNALS),
    ("woocommerce", ("wp-content/plugins/woocommerce", "/wp-json/wc/store", "woocommerce")),
    ("bigcommerce", ("cdn11.bigcommerce.com", "bigcommerce.com/s-", "stencil-utils")),
    ("magento", ("mage/cookies", "static/version", "magento")),
    ("shopline", ("shoplineapp.com", "shopline")),
    ("shoplazza", ("shoplazza.com", "shoplazza")),
    ("shopware", ("shopware",)),
    ("prestashop", ("prestashop",)),
    ("opencart", ("opencart",)),
    ("squarespace", ("squarespace.com", "static1.squarespace.com")),
    ("wix", ("wixstatic.com", "wix.com")),
)

# 平台店铺（按域名识别），均需 API 凭证，默认走离线采集
# 多选站点的分组别名：前端可只传 independent / marketplace
_SITE_TYPE_GROUPS: dict[str, set[str] | None] = {
    "all": None,
    "independent": {
        "shopify", "woocommerce", "bigcommerce", "magento", "shopline", "shoplazza",
        "shopware", "prestashop", "opencart", "squarespace", "wix", "unknown",
    },
    "marketplace": {"amazon", "ebay", "walmart", "etsy", "aliexpress", "temu"},
}


def _detect_platform(domain: str, head: str) -> str:
    """域名 / 首页特征 → 站点类型编码（默认 unknown）。"""
    mp = _marketplace_of(domain)
    if mp:
        return mp
    for code, signals in _PLATFORM_SIGNALS:
        if any(sig in head for sig in signals):
            return code
    return "unknown"


def site_type_matches(platform: str, site_type: str) -> bool:
    """site_type 支持逗号分隔多值 / 分组别名（independent、marketplace）/ all。"""
    raw = (site_type or "").strip().lower()
    if not raw:
        return True
    wanted = {p.strip() for p in raw.split(",") if p.strip()}
    if not wanted or "all" in wanted:
        return True
    expanded: set[str] = set()
    for w in wanted:
        group = _SITE_TYPE_GROUPS.get(w)
        if group is None and w in _SITE_TYPE_GROUPS:
            return True
        expanded |= group if group else {w}
    return (platform or "unknown") in expanded


_CACHE_TTL = 600
_CACHE: dict[tuple, tuple[float, dict]] = {}


def _is_blocked(domain: str, allow_marketplace: bool = False) -> bool:
    d = (domain or "").lower().strip(".")
    if not any(d == b or d.endswith("." + b) for b in _BLOCKED_DOMAINS):
        return False
    # 用户显式勾选平台店铺时，不放行的平台域仍会被过滤
    return not (allow_marketplace and _marketplace_of(d))


def _is_article(domain: str) -> bool:
    d = (domain or "").lower()
    return any(d == h or d.endswith("." + h) for h in _ARTICLE_HOSTS)


def _article_brand_domains(urls: list[str], limit: int = 3) -> set[str]:
    """从榜单文章中抽取外链品牌域名（最多取 limit 篇，失败静默跳过）。"""
    from concurrent.futures import ThreadPoolExecutor as _Pool

    def one(u: str) -> set[str]:
        out: set[str] = set()
        try:
            resp = _request("GET", u, timeout=6)
            if resp.status_code >= 400:
                return out
            for m in re.finditer(r'href=["\'](https?://[^"\'#\s]+)', resp.text or ""):
                d = _domain_of(m.group(1))
                if not d or d == _domain_of(u) or _is_blocked(d):
                    continue
                if any(s in d for s in _ASSET_HOSTS):
                    continue
                out.add(d)
        except Exception:
            pass
        return out

    merged: set[str] = set()
    try:
        with _Pool(max_workers=3) as pool:
            for part in pool.map(one, urls[:limit]):
                merged |= part
    except Exception:
        return merged
    return merged



def _domain_of(url: str) -> str:
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _masks_zh(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def _clean_list(values, limit: int = 4) -> list[str]:
    out: list[str] = []
    for v in values or []:
        if not isinstance(v, str):
            continue
        s = re.sub(r"\s+", " ", v).strip()
        if s and s.lower() not in {x.lower() for x in out}:
            out.append(s)
        if len(out) >= limit:
            break
    return out


def translate_keyword(keyword: str, market: str = "") -> dict:
    """把输入关键词翻译为英文检索词；纯英文输入直接使用，避免无谓模型调用。"""
    gl, hl = MARKET_LOCALES.get((market or "").strip(), ("us", "en"))
    base = {"category_en": "", "synonyms": [], "local_terms": {}, "source": "fallback"}
    kw = (keyword or "").strip()
    if not kw:
        return base
    if not _masks_zh(kw):
        return {**base, "category_en": kw, "source": "as_is"}
    system = (
        "你是跨境电商选品助手。把用户给出的品类关键词翻译并扩展为可用于 Google 检索的词语。"
        "只输出 JSON 对象，字段：category_en（最准确的英文品类词，2-5 个单词）、"
        "synonyms（2-4 个英文近义品类词数组）、"
        "local_terms（目标市场非英语国家时给出 1-2 个当地语言词的对象，否则为空对象）。不要任何解释。"
    )
    user = f"关键词：{kw}\n目标市场：{market or '美国'}\n地区代码：{gl}/{hl}"
    try:
        data = get_ollama().chat_json(system, user, temperature=0.0)
    except (LLMUnavailable, Exception) as exc:  # 模型不可用不应阻断整个检索
        log.warning("关键词翻译失败：%s", exc)
        return {**base, "error": f"翻译失败：{exc}"}
    local = data.get("local_terms") if isinstance(data.get("local_terms"), dict) else {}
    cleaned = _clean_list([data.get("category_en")], 1)
    return {
        "category_en": cleaned[0] if cleaned else "",
        "synonyms": _clean_list(data.get("synonyms")),
        "local_terms": {str(k): str(v) for k, v in local.items() if isinstance(v, str) and v.strip()},
        "source": "llm",
    }


def build_queries(translated: dict, country: str = "", site_type: str = "") -> list[str]:
    """多模板查询，提升召回；每个模板只取前几个词，避免过长导致结果发散。"""
    terms = [translated.get("category_en", "")] + list(translated.get("synonyms") or [])
    terms = [t for t in _clean_list(terms, 3) if t]
    if not terms:
        return []
    primary = terms[0]
    queries = [f"best {t} brands" for t in terms[:2]]
    queries.append(f"{primary} shopify store")
    if country:
        queries.append(f"top {primary} companies {country}")
    queries.append(f"best {primary} online store")
    # 高召回：直接命中 Shopify 店铺子域，避开榜单/平台噪音
    if _wants_shopify(site_type):
        queries.append(f'"{primary}" site:myshopify.com')
    seen: set[str] = set()
    out = []
    for q in queries:
        q = q.strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            out.append(q)
    return out[:6]


def _http_client(timeout: float) -> httpx.Client:
    """优先走采集配置的出口代理；已判定代理不可用时改直连。"""
    if _DIRECT_MODE:
        return httpx.Client(timeout=timeout, headers=build_browser_headers(), follow_redirects=True)
    return make_client(timeout=timeout)


def _request(method: str, url: str, timeout: float = 8, **kwargs) -> httpx.Response:
    """发请求；代理连接失败时自动降级直连一次，避免整条检索链路静默返回空。"""
    global _DIRECT_MODE
    try:
        with _http_client(timeout) as client:
            return client.request(method, url, **kwargs)
    except (httpx.ProxyError, httpx.ConnectError) as exc:
        if _DIRECT_MODE:
            raise
        log.warning("采集代理不可用，检索链路降级直连：%s", exc)
        _DIRECT_MODE = True
        with _http_client(timeout) as client:
            return client.request(method, url, **kwargs)


def _serper_search(query: str, gl: str, hl: str, num: int = 10) -> list[dict]:
    key = (getattr(_cfg, "serper_api_key", "") or "").strip()
    if not key:
        return []
    try:
        resp = _request(
            "POST",
            _cfg.serper_api_url,
            timeout=20,
            headers={"X-API-KEY": key, "Content-Type": "application/json"},
            json={"q": query, "gl": gl, "hl": hl, "num": num},
        )
        if resp.status_code != 200:
            log.warning("Serper 返回 %s：%s", resp.status_code, resp.text[:160])
            _LAST_ERRORS.append(f"Serper HTTP {resp.status_code}")
            return []
        return resp.json().get("organic") or []
    except Exception as exc:
        log.warning("Serper 查询失败 %s：%s", query, exc)
        _LAST_ERRORS.append(str(exc)[:120])
        return []


def _brand_key(domain: str) -> str:
    """品牌归一键：xxx.myshopify.com / xxx.com → xxx，用于合并同品牌镜像站。"""
    d = (domain or "").lower()
    if d.endswith(".myshopify.com"):
        d = d[: -len(".myshopify.com")].split(".")[0]
    else:
        d = d.split(".")[0]
    return re.sub(r"[^a-z0-9]", "", d)


def _extract_title(html: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.DOTALL | re.IGNORECASE)
    return unescape(re.sub(r"\s+", " ", m.group(1)).strip())[:160] if m else ""


def _probe_domain(domain: str, terms: list[str], gl: str) -> dict:
    """抓首页判断平台/品类相关性并打分；抓不到直接 0 分（会被过滤）。"""
    out = {"domain": domain, "url": f"https://{domain}", "title": "", "platform": "unknown",
           "score": 0, "reasons": []}
    html = ""
    try:
        resp = _request("GET", out["url"], timeout=8)
        if resp.status_code < 400:
            html = resp.text or ""
            out["title"] = _extract_title(html)
            out["platform"] = _detect_platform(domain, html[:200000].lower())
    except Exception:
        pass
    # 首页被 WAF 拦（403）/ JS 空壳时用 products.json 兜底识别 Shopify，只多一次请求
    if out["platform"] == "unknown":
        try:
            pj = _request("GET", f"{out['url']}/products.json?limit=1", timeout=6)
            if pj.status_code == 200 and '"products"' in pj.text[:300]:
                out["platform"] = "shopify"
                out["reasons"].append("products.json 可用")
        except Exception:
            pass
    if not html and out["platform"] == "unknown":
        return out
    if out["platform"] == "shopify":
        out["score"] += 3
        if "products.json 可用" not in out["reasons"]:
            out["reasons"].append("Shopify 信号")
    elif out["platform"] != "unknown":
        out["score"] += 1
        out["reasons"].append(f"{out['platform']} 信号")
    if "/products/" in html or "/collections/" in html:
        out["score"] += 2
        out["reasons"].append("有商品/集合页")
    text = (out["title"] + " " + html[:200000]).lower()
    hits = [t for t in terms if t and t.lower() in text]
    if hits:
        out["score"] += 2
        out["reasons"].append("命中品类词 " + hits[0])
    tld = domain.rsplit(".", 1)[-1]
    if (gl == "us" and tld in ("com", "us")) or (gl == "gb" and domain.endswith(".co.uk")) or tld == gl:
        out["score"] += 1
        out["reasons"].append("市场域名")
    return out


def suggest_sites(keyword: str, market: str = "", site_type: str = "", limit: int = 12) -> dict:
    """入口：返回翻译结果、查询词与候选站点（不写库）。"""
    kw = (keyword or "").strip()
    if not kw:
        return {"ok": False, "error": "请输入关键词", "candidates": [], "queries": [], "translated": {}}
    cache_key = (kw.lower(), market or "", site_type or "")
    cached = _CACHE.get(cache_key)
    if cached and time.time() - cached[0] < _CACHE_TTL:
        return cached[1]
    if not (getattr(_cfg, "serper_api_key", "") or "").strip():
        return {"ok": False, "error": "未配置 SERPER_API_KEY，无法联网检索", "candidates": [],
                "queries": [], "translated": translate_keyword(kw, market)}

    gl, hl = MARKET_LOCALES.get((market or "").strip(), ("us", "en"))
    translated = translate_keyword(kw, market)
    terms = [translated.get("category_en", "")] + list(translated.get("synonyms") or [])
    terms = [t for t in terms if t]
    if not terms:
        return {"ok": False, "error": translated.get("error") or "关键词翻译为空，请换一个更具体的品类词",
                "candidates": [], "queries": [], "translated": translated}

    queries = build_queries(translated, _COUNTRY_NAME.get(gl, ""), site_type)
    allow_mp = _wants_marketplace(site_type)
    raw: list[dict] = []
    _LAST_ERRORS.clear()
    with ThreadPoolExecutor(max_workers=6) as pool:
        searched = list(pool.map(lambda q: (q, _serper_search(q, gl, hl)), queries))
    for q, items in searched:
        raw.extend({**item, "_q": q} for item in items)

    # 全部查询都失败：这是检索服务/网络问题，不能当作「没有匹配的竞品」返回
    if not raw and _LAST_ERRORS and len(_LAST_ERRORS) >= len(queries):
        return {"ok": False, "error": f"检索服务不可用：{_LAST_ERRORS[0]}", "candidates": [],
                "queries": queries, "translated": translated,
                "stats": {"raw": 0, "unique": 0, "blocked": 0, "article": 0,
                          "probed": 0, "relaxed": False, "returned": 0}}

    found: dict[str, dict] = {}
    blocked: set[str] = set()
    article_urls: list[str] = []
    for item in raw:
        domain = _domain_of(item.get("link") or "")
        if not domain:
            continue
        if _is_blocked(domain, allow_marketplace=allow_mp):
            blocked.add(domain)
            if _is_article(domain) and item.get("link"):
                article_urls.append(item["link"])
            continue
        entry = found.setdefault(domain, {"domain": domain,
                                          "title": (item.get("title") or "").strip()[:160],
                                          "found_by": []})
        if item.get("_q") and item["_q"] not in entry["found_by"]:
            entry["found_by"].append(item["_q"])

    # 搜索结果几乎被榜单/平台占满时，从榜单文章反查品牌外链（高召回兜底）
    article_domains: set[str] = set()
    if len(found) < 8 and article_urls:
        article_domains = _article_brand_domains(article_urls)
        for d in list(article_domains)[:10]:
            if d not in found and not _is_blocked(d, allow_marketplace=allow_mp):
                found[d] = {"domain": d, "title": "", "found_by": ["榜单文章引用"]}

    probe_terms = terms
    probe_list = list(found)[:20]
    with ThreadPoolExecutor(max_workers=10) as pool:
        probed = list(pool.map(lambda d: _probe_domain(d, probe_terms, gl), probe_list))

    matched = [r for r in probed if site_type_matches(r["platform"], site_type)]
    candidates = [r for r in matched if r["score"] >= 3]
    relaxed = False
    if len(candidates) < 5:
        # 兜底：放宽到 score==2（有商品页 / 命中品类词 / 平台+市场域名），并标记为推测
        for r in matched:
            if r["score"] == 2:
                r["is_guess"] = True
                candidates.append(r)
        relaxed = bool(candidates)
    # 同一品牌常同时出现 xxx.com 与 xxx.myshopify.com，只保留信息更全的那个
    ranked = sorted(candidates, key=lambda r: (r["domain"].endswith(".myshopify.com"),
                                               -r["score"], r["domain"]))
    candidates, seen_brands = [], set()
    for r in ranked:
        key = _brand_key(r["domain"])
        if key in seen_brands:
            continue
        seen_brands.add(key)
        candidates.append(r)
    candidates.sort(key=lambda r: (-r["score"], r["domain"]))
    result = {
        "ok": True,
        "translated": translated,
        "queries": queries,
        "candidates": candidates[:limit],
        "stats": {
            "raw": len(raw),
            "unique": len(found),
            "blocked": len(blocked),
            "article": len(article_domains),
            "probed": len(probe_list),
            "relaxed": relaxed,
            "returned": len(candidates[:limit]),
        },
    }
    # 空结果不缓存：网络抖动 / 检索配额耗尽时，用户重试应立即生效
    if candidates:
        _CACHE[cache_key] = (time.time(), result)
    return result
