"""Agent 工具：Function Calling 优先，模型不可用时按意图规则选工具。"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_config
from app.llm import get_llm
from app.models.ad import Ad
from app.models.product import Product
from app.models.review import Review
from app.services import rag as rag_svc

_LANG = {
    "en": "English",
    "zh": "简体中文",
    "ja": "日本語",
    "de": "Deutsch",
    "es": "Español",
    "fr": "Français",
}


def tool_schemas() -> list[dict]:
    def fn(name: str, desc: str, props: dict, required: list[str]) -> dict:
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": desc,
                "parameters": {"type": "object", "properties": props, "required": required},
            },
        }

    return [
        fn("rag_search", "在商品、评论、广告、报告片段里做混合检索", {"query": {"type": "string"}}, ["query"]),
        fn("select_products", "按预算、评分、评论量和广告热度给选品打分", {"budget": {"type": "number"}}, []),
        fn("translate_copy", "把跨境电商文案译成目标语言", {
            "text": {"type": "string"},
            "target_lang": {"type": "string"},
        }, ["text", "target_lang"]),
    ]


def parse_budget(text: str) -> float | None:
    m = re.search(r"(?:预算|budget)\s*\$?\s*(\d+(?:\.\d+)?)", text or "", re.I)
    if m:
        return float(m.group(1))
    m = re.search(r"\$\s*(\d+(?:\.\d+)?)", text or "")
    return float(m.group(1)) if m else None


def parse_target_lang(text: str) -> str:
    q = text or ""
    if any(k in q for k in ("中文", "汉语")):
        return "zh"
    if "日" in q:
        return "ja"
    if any(k in q.lower() for k in ("德文", "德语", "german")):
        return "de"
    if "英文" in q or "英语" in q or "english" in q.lower():
        return "en"
    return "en"


def plan_tools(question: str, intent: str) -> list[dict]:
    """离线规划。翻译和选品只挂对应工具，其余分析意图挂检索。"""
    q = question or ""
    if intent == "translate" or any(k in q.lower() for k in ("翻译", "译成", "translate")):
        return [{"name": "translate_copy", "arguments": {"text": q[:1500], "target_lang": parse_target_lang(q)}}]
    calls: list[dict] = []
    if intent == "select" or any(k in q for k in ("选品", "智能选品")):
        budget = parse_budget(q)
        args: dict[str, Any] = {}
        if budget is not None:
            args["budget"] = budget
        calls.append({"name": "select_products", "arguments": args})
    if intent in {"product", "pricing", "review", "ads", "seo", "opportunity", "search", "report", "select"}:
        calls.append({"name": "rag_search", "arguments": {"query": q[:400]}})
    return calls


def try_function_calls(question: str) -> list[dict] | None:
    """让模型用 tools 字段选工具。失败或未选时返回 None，由规则规划接手。"""
    if not get_config().llm_enabled:
        return None
    chat_tools = getattr(get_llm(), "chat_tools", None)
    if chat_tools is None:
        return None
    try:
        out = chat_tools(
            [
                {"role": "system", "content": "只通过函数获取事实，选择 1 到 3 个工具，不要直接回答。"},
                {"role": "user", "content": (question or "")[:800]},
            ],
            tool_schemas(),
        )
    except Exception:
        return None
    allowed = {"rag_search", "select_products", "translate_copy"}
    calls = [c for c in (out.get("tool_calls") or []) if c.get("name") in allowed]
    return calls or None


def rag_search(db: Session, query: str, limit: int = 6) -> dict:
    return rag_svc.hybrid_search(db, query or "", limit=limit)


def translate_copy(text: str, target_lang: str = "en") -> dict:
    lang = _LANG.get(target_lang, target_lang or "English")
    source = (text or "").strip()
    if not source:
        return {"available": False, "target": target_lang, "text": "", "engine": "passthrough", "detail": "空文本"}
    try:
        translated = get_llm().chat(
            [
                {"role": "system", "content": f"你是跨境电商文案翻译。只输出{lang}译文，不要解释。"},
                {"role": "user", "content": source[:2000]},
            ],
            temperature=0.2,
        )
        return {"available": True, "target": target_lang, "text": (translated or "").strip(), "engine": "llm"}
    except Exception as exc:
        return {
            "available": False,
            "target": target_lang,
            "text": source,
            "engine": "passthrough",
            "detail": str(exc)[:180],
        }


def select_products(db: Session, budget: float | None = None, limit: int = 5) -> dict:
    """程序打分：评分、评论量、广告条数、折扣空间。预算以上的商品不进入候选。"""
    products = db.scalars(select(Product).where(Product.status == "active").limit(400)).all()
    review_rows = db.execute(select(Review.product_id, Review.rating, Review.sentiment)).all()
    ad_rows = db.execute(
        select(Ad.product_id, func.count()).where(Ad.product_id.is_not(None)).group_by(Ad.product_id)
    ).all()
    ad_count = {pid: int(n) for pid, n in ad_rows if pid}
    stats: dict[int, dict] = {}
    for pid, rating, sentiment in review_rows:
        bucket = stats.setdefault(pid, {"n": 0, "rating": 0.0, "neg": 0})
        bucket["n"] += 1
        bucket["rating"] += float(rating or 0)
        if sentiment == "negative":
            bucket["neg"] += 1

    raw = []
    for p in products:
        price = float(p.price or 0)
        if budget is not None and price > float(budget):
            continue
        st = stats.get(p.id, {"n": 0, "rating": 0.0, "neg": 0})
        avg = (st["rating"] / st["n"]) if st["n"] else 0.0
        compare = float(p.compare_at_price or 0)
        discount = ((compare - price) / compare) if compare > price > 0 else 0.0
        raw.append({
            "id": p.id,
            "title": p.title,
            "price": price,
            "rating": round(avg, 2),
            "reviews": st["n"],
            "ads": ad_count.get(p.id, 0),
            "discount": discount,
            "pain_ratio": (st["neg"] / st["n"]) if st["n"] else 0.0,
        })
    if not raw:
        return {"items": [], "budget": budget}

    def span(key: str) -> tuple[float, float]:
        vals = [float(row[key]) for row in raw]
        return min(vals), max(vals)

    def norm(key: str, value: float) -> float:
        lo, hi = span(key)
        if hi <= lo:
            return 0.0
        return (value - lo) / (hi - lo)

    items = []
    for row in raw:
        score = 100 * (
            0.35 * norm("rating", row["rating"])
            + 0.25 * norm("reviews", row["reviews"])
            + 0.20 * norm("ads", row["ads"])
            + 0.20 * norm("discount", row["discount"])
            - 0.10 * row["pain_ratio"]
        )
        reasons = []
        if row["reviews"]:
            reasons.append(f"评分 {row['rating']} / {row['reviews']} 条评论")
        if row["ads"]:
            reasons.append(f"关联广告 {row['ads']} 条")
        if row["discount"] > 0:
            reasons.append(f"标价折扣空间 {round(row['discount'] * 100)}%")
        if budget is not None:
            reasons.append(f"价格 {row['price']} 在预算 {budget} 内")
        items.append({**row, "score": round(max(score, 0), 1), "reasons": reasons or ["库内在售商品"]})
    items.sort(key=lambda x: x["score"], reverse=True)
    return {"items": items[:limit], "budget": budget, "candidates": len(raw)}


def execute_tool(db: Session, name: str, arguments: dict | None) -> dict:
    args = arguments or {}
    if name == "rag_search":
        data = rag_search(db, str(args.get("query") or ""), limit=int(args.get("limit") or 6))
    elif name == "select_products":
        budget = args.get("budget")
        data = select_products(db, budget=float(budget) if budget not in (None, "") else None)
    elif name == "translate_copy":
        data = translate_copy(str(args.get("text") or ""), str(args.get("target_lang") or "en"))
    else:
        return {"name": name, "ok": False, "data": {"detail": "未知工具"}}
    return {"name": name, "ok": True, "data": data}


def run_tool_round(db: Session, question: str, intent: str) -> dict:
    calls = try_function_calls(question)
    planned_by = "function_calling"
    if not calls:
        calls = plan_tools(question, intent)
        planned_by = "rules"
    results = [execute_tool(db, c["name"], c.get("arguments")) for c in calls]
    return {"planned_by": planned_by, "calls": calls, "results": results}


def format_evidence(results: list[dict]) -> str:
    lines: list[str] = []
    for item in results:
        data = item.get("data") or {}
        if item.get("name") == "rag_search":
            for hit in data.get("results") or []:
                lines.append(f"- [{hit.get('kind')}] {hit.get('snippet')}")
        elif item.get("name") == "select_products":
            for row in data.get("items") or []:
                lines.append(f"- {row.get('title')} · 分数 {row.get('score')} · {('；'.join(row.get('reasons') or []))}")
        elif item.get("name") == "translate_copy":
            lines.append(str(data.get("text") or ""))
    return "\n".join(lines)[:1500]


def find_tool(results: list[dict], name: str) -> dict | None:
    for item in results:
        if item.get("name") == name and item.get("ok"):
            return item.get("data") or {}
    return None
