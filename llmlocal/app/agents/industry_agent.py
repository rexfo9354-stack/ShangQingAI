"""Phase 6–8 · 行业情报 Agent：把 SaaS / App·插件 / B2B 实体库接入 Console 对话。

程序检索 [C]：行业识别（路由参数优先，关键词兜底）→ IndustryEntity 检索 → 结构化结果。
不新增 LLM 调用，离线/无模型环境同样可用；数据采集走 industry_ingest（快照 + 官方 API）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.services.industry import INDUSTRIES
from app.services import industry as svc

INDUSTRY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "saas": ("saas", "订阅制", "软件服务", "软件工具", "product hunt", "producthunt"),
    "app": ("app", "应用市场", "插件", "小程序", "应用商店", "app store"),
    "b2b": ("b2b", "工业品", "供应商", "型号", "起订量", "询盘"),
}


def detect_industry(question: str, params: dict[str, Any] | None = None) -> str | None:
    """路由参数 params.industry 优先；否则按问题关键词识别；都不中返回 None（查三条线）。"""
    ind = str((params or {}).get("industry") or "").strip().lower()
    if ind in INDUSTRIES:
        return ind
    q = (question or "").lower()
    for key, kws in INDUSTRY_KEYWORDS.items():
        if any(k in q for k in kws):
            return key
    return None


def _pricing_text(row: dict[str, Any]) -> str:
    lo, hi, cur = row.get("price_min"), row.get("price_max"), row.get("currency") or "USD"
    if lo is None and hi is None:
        return row.get("pricing_model") or "-"
    if lo is not None and hi is not None:
        return f"{cur} {lo}~{hi}"
    single = lo if lo is not None else hi
    model = row.get("pricing_model") or ""
    if single == 0 and model == "free":
        return "free"
    if model and model not in ("free", "paid"):
        return model                                  # freemium/subscription 等模式优先
    return f"{cur} {single}"


def _item_brief(row: dict[str, Any]) -> dict[str, Any]:
    rating = row.get("rating")
    return {
        "id": row["id"],
        "name": row["name"],
        "vendor": row["vendor"],
        "category": row["category"],
        "url": row["url"],
        "rating": round(rating, 2) if rating is not None else None,
        "review_count": row["review_count"],
        "popularity": row["popularity"],
        "pricing": _pricing_text(row),
        "source": row["source"],
    }


def run(session: Session, question: str = "", params: dict[str, Any] | None = None) -> dict[str, Any]:
    """检索行业实体库：识别到具体行业查单线，否则三条线各取 Top。"""
    params = params or {}
    industry = detect_industry(question, params)
    q = str(params.get("query") or params.get("q") or "").strip()
    # 检索词剥离行业同义词后为空（如 LLM 把「查 SaaS」提取成 query="SaaS"/"查 SaaS"）：视为无检索词，列全量
    generic = sorted({k for kws in INDUSTRY_KEYWORDS.values() for k in kws}
                     | {"行业", "情报", "行业情报", "查", "看看", "竞品"}, key=len, reverse=True)
    cleaned = q.lower()
    for w in generic:
        cleaned = cleaned.replace(w, " ")
    if q and not cleaned.strip():
        q = ""
    sections = []
    total = 0
    relaxed = False
    for key in ([industry] if industry else list(INDUSTRIES)):
        page = svc.page(session, key, q=q, limit=6)
        if q and page["total"] == 0:
            # 中英文/字段不命中时回退全量 Top（诚实标注，不静默替换）
            page = svc.page(session, key, q="", limit=6)
            relaxed = relaxed or page["total"] > 0
        total += page["total"]
        sections.append({
            "industry": key,
            "label": INDUSTRIES[key]["label"],
            "total": page["total"],
            "items": [_item_brief(r) for r in page["items"]],
        })
    return {"industry": industry, "query": q, "relaxed": relaxed, "sections": sections, "total": total}
