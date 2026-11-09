"""Keyword Agent：从商品描述提炼投放关键词（四类）。"""

from __future__ import annotations

import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_config
from app.llm import get_llm
from app.llm.ollama_client import LLMUnavailable
from app.llm.prompts import PROMPTS
from app.models.product import Product
from app.processors.normalize import strip_html

_CATEGORIES = (
    "core_precise",
    "feature_long_tail",
    "scenario_demand",
    "competitor_alternative",
)

_STOP = frozenset(
    "a an the and or for with from this that your our is are was were be been being "
    "in on at to of by as it its into out up down over under about after before "
    "shop now buy get free new best top all more also just very".split()
)


def _parse_tags(raw: str) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [str(t).strip() for t in data if str(t).strip()]
    except (json.JSONDecodeError, TypeError):
        pass
    return [t.strip() for t in raw.split(",") if t.strip()]


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-zA-Z0-9\u4e00-\u9fff]+", text.lower()) if len(w) > 1]


def _dedupe(items: list[str], limit: int = 12) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item.strip())
        if len(out) >= limit:
            break
    return out


def _phrases_from_text(text: str, min_len: int = 2, max_len: int = 4) -> list[str]:
    tokens = [w for w in _words(text) if w not in _STOP]
    phrases: list[str] = []
    for n in range(min_len, max_len + 1):
        for i in range(len(tokens) - n + 1):
            chunk = tokens[i : i + n]
            if any(w not in _STOP for w in chunk):
                phrases.append(" ".join(chunk))
    return phrases


def _fallback_keywords(prod: Product, competitor: str, pain_points: list[str]) -> dict:
    title = (prod.title or "").strip()
    desc = strip_html(prod.description or "") if prod.description else ""
    tags = _parse_tags(prod.tags)
    ptype = (prod.product_type or "").strip()
    vendor = (prod.vendor or "").strip()
    brand = competitor or vendor

    core: list[str] = []
    if title:
        core.append(title)
        core.extend(_phrases_from_text(title, 2, 3))
    if ptype:
        core.append(ptype)
        if title:
            core.append(f"{ptype} {title.split()[0]}".strip())

    long_tail: list[str] = list(tags)
    for tag in tags:
        if title and tag.lower() not in title.lower():
            long_tail.append(f"{title.split()[0]} {tag}".strip())
    long_tail.extend(_phrases_from_text(desc, 3, 5)[:8])
    try:
        opts = json.loads(prod.options or "[]")
        if isinstance(opts, list):
            for opt in opts:
                if isinstance(opt, dict):
                    for val in opt.get("values") or []:
                        if val:
                            long_tail.append(str(val))
    except (json.JSONDecodeError, TypeError):
        pass

    scenario: list[str] = []
    for pat in (
        r"(?:for|ideal for|perfect for|great for)\s+([^\.!\n,;]{4,60})",
        r"(?:use(?:d)? for|designed for)\s+([^\.!\n,;]{4,60})",
    ):
        for m in re.finditer(pat, desc, re.I):
            scenario.append(m.group(1).strip())
    scenario.extend(pain_points[:5])
    scenario.extend(_phrases_from_text(desc, 2, 3)[:6])

    competitor_kw: list[str] = []
    if brand:
        competitor_kw.append(f"{brand} alternative")
        competitor_kw.append(f"alternative to {brand}")
        competitor_kw.append(f"vs {brand}")
        competitor_kw.append(f"{brand} vs")
        if title:
            competitor_kw.append(f"{title} vs {brand}")
    if vendor and vendor.lower() != brand.lower():
        competitor_kw.append(f"{vendor} alternative")

    return {
        "core_precise": _dedupe(core, 10),
        "feature_long_tail": _dedupe(long_tail, 12),
        "scenario_demand": _dedupe(scenario, 10),
        "competitor_alternative": _dedupe(competitor_kw, 8),
        "summary": "基于标题/描述/标签的规则提炼（LLM 未启用或不可用）",
    }


def run(session: Session, product_id: int) -> dict:
    prod = session.get(Product, product_id)
    if prod is None:
        return {"error": f"product {product_id} 不存在"}

    competitor = ""
    if prod.store and prod.store.competitor:
        competitor = prod.store.competitor.name or prod.store.competitor.domain or ""

    from app.models.review import Review

    pains = session.scalars(
        select(Review.pain_point)
        .where(Review.product_id == product_id, Review.pain_point.isnot(None), Review.pain_point != "")
        .limit(20)
    ).all()
    pain_points = [p for p in pains if p]

    desc_plain = strip_html(prod.description or "") if prod.description else ""
    payload = {
        "title": prod.title,
        "description": desc_plain or "(无描述)",
        "product_type": prod.product_type,
        "vendor": prod.vendor,
        "tags": _parse_tags(prod.tags),
        "competitor_brand": competitor,
        "price": prod.price,
        "review_pain_points": pain_points[:8],
    }
    fallback = _fallback_keywords(prod, competitor, pain_points)
    fallback["summary"] = fallback.get("summary", "")

    source = "fallback"
    result = dict(fallback)
    if get_config().llm_enabled:
        try:
            llm_result = get_llm().chat_json(
                PROMPTS["product_keywords"],
                json.dumps(payload, ensure_ascii=False, default=str),
            )
            for key in _CATEGORIES:
                raw = llm_result.get(key, [])
                if isinstance(raw, list):
                    result[key] = _dedupe([str(x) for x in raw if str(x).strip()], 15)
                else:
                    result[key] = fallback.get(key, [])
            result["summary"] = str(llm_result.get("summary") or "").strip() or "LLM 提炼完成"
            source = "llm"
        except LLMUnavailable:
            pass

    # 确保四类都有内容
    for key in _CATEGORIES:
        if not result.get(key):
            result[key] = fallback.get(key, [])

    result["_meta"] = {
        "product_id": product_id,
        "source": source,
        "llm_enabled": get_config().llm_enabled,
    }
    return result
