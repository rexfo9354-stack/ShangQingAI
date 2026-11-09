"""数据标准化：把 shopify products.json 原始字段规整为入库结构。"""

from __future__ import annotations

import re
from typing import Any


def _clean_price(raw: Any) -> float:
    try:
        return round(float(str(raw).replace("$", "").replace(",", "").strip()), 2)
    except (TypeError, ValueError):
        return 0.0


def parse_currency(raw: str | None) -> str:
    if not raw:
        return "USD"
    m = re.search(r"[A-Z]{3}", raw)
    return m.group(0) if m else "USD"


def _normalize_tags(raw: Any) -> list[str]:
    """Shopify 多数店 tags 为逗号分隔字符串；部分店（如 Mattel）返回 list。"""
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(t).strip() for t in raw if str(t).strip()]
    if isinstance(raw, str):
        return [t.strip() for t in raw.split(",") if t.strip()]
    return [str(raw).strip()] if str(raw).strip() else []


def guess_target_customer(name: str) -> list[str]:
    """基于名称启发式判断目标客群（供 product agent 参考）。"""
    n = name.lower()
    customers = []
    if any(k in n for k in ("biz", "pro", "industrial", "business", "deluxe")):
        customers.append("professional")
    if any(k in n for k in ("mini", "learner", "hobby", "eco", "beginner", "compact")):
        customers.append("hobby")
    if any(k in n for k in ("bundl", "kit", "edu", "school", "classroom")):
        customers.append("education")
    return customers or ["maker"]


def _as_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        return value
    return str(value)


def normalize_product(raw: dict[str, Any], base_url: str, currency: str = "USD") -> dict[str, Any]:
    """规整单个 Shopify product（来自 /products.json）。"""
    handle = _as_str(raw.get("handle")).strip()
    external_id = _as_str(raw.get("id") or handle or "").strip()
    if not external_id:
        raise ValueError("missing product id/handle")
    url = f"{base_url.rstrip('/')}/products/{handle}" if handle else base_url.rstrip("/")

    variants = []
    price = 0.0
    compare_at_price = None
    variants_raw = raw.get("variants") or []
    if not isinstance(variants_raw, list):
        variants_raw = []
    for i, v in enumerate(variants_raw):
        if not isinstance(v, dict):
            continue
        vp = _clean_price(v.get("price"))
        vca = v.get("compare_at_price")
        vca = _clean_price(vca) if vca not in (None, "", "0") else None
        if i == 0:
            price = vp
            compare_at_price = vca
        option1 = v.get("option1") or ""
        option2 = v.get("option2") or ""
        option3 = v.get("option3") or ""
        variants.append({
            "external_id": str(v.get("id", "")),
            "title": v.get("title", ""),
            "sku": v.get("sku", "") or "",
            "price": vp,
            "compare_at_price": vca,
            "option1": option1,
            "option2": option2,
            "option3": option3,
            "available": bool(v.get("available", True)),
            "inventory_visible": bool(v.get("inventory_policy", "") == "deny"),
            "position": v.get("position", i + 1),
        })

    tags = _normalize_tags(raw.get("tags"))
    images = []
    for img in raw.get("images") or []:
        if isinstance(img, dict) and img.get("src"):
            images.append(img.get("src"))
        elif isinstance(img, str) and img.strip():
            images.append(img.strip())
    options = []
    for o in raw.get("options") or []:
        if not isinstance(o, dict):
            continue
        vals = o.get("values") or []
        if not isinstance(vals, list):
            vals = [vals] if vals else []
        options.append({"name": o.get("name"), "values": vals})

    def _iso(s: str | None):
        if not s:
            return None
        return s

    return {
        "external_id": external_id,
        "handle": handle,
        "title": _as_str(raw.get("title")),
        "url": url,
        "description": _as_str(raw.get("body_html")),
        "vendor": _as_str(raw.get("vendor")),
        "product_type": _as_str(raw.get("product_type")),
        "tags": tags,
        "images": images,
        "options": options,
        "price": price,
        "compare_at_price": compare_at_price,
        "currency": currency,
        "shopify_created_at": _iso(raw.get("created_at")),
        "shopify_updated_at": _iso(raw.get("updated_at")),
        "variants": variants,
    }


def strip_html(html: str) -> str:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    return soup.get_text(" ", strip=True)[:4000]