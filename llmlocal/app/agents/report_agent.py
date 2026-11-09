"""Report Agent：生成 Markdown 商业情报报告并入库。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import llm_json, md_list, md_section
from app.agents.opportunity_agent import gather_market_facts
from app.models.competitor import Competitor
from app.models.web import Report
from app.processors.pricing import price_stats


_PLACEHOLDER_RE = re.compile(r"(段落|分析文本|占位|示例文本|待补充|略)$")
_TEXT_KEYS = ("market_overview", "pricing_strategy", "ad_strategy",
              "user_pain_points", "whitespace", "opportunities")


def _sanitize(result: dict, fallback: dict) -> dict:
    """LLM 照抄 prompt 示例值（如「价格策略分析段落」）时，用程序生成的 fallback 对应字段替换。"""
    if not isinstance(result, dict):
        return fallback
    for key in _TEXT_KEYS:
        v = result.get(key)
        if isinstance(v, str) and (not v.strip() or _PLACEHOLDER_RE.search(v.strip())):
            result[key] = fallback.get(key, "")
    return result


def _top_competitors(session: Session, facts: dict) -> list[dict]:
    out = []
    ads = bool(facts.get("ads"))
    for i, s in enumerate(facts.get("stores", []), start=1):
        count = s.get("products") if isinstance(s.get("products"), int) else len(s.get("products") or [])
        out.append({"rank": i, "name": s["competitor"], "score": min(100, 40 + count * 4 + (10 if ads else 0)), "strength": f"{count} 个商品"})
    return out


def run(session: Session, competitor_ids: list[int] | None = None, question: str = "") -> dict:
    facts = gather_market_facts(session, competitor_ids)
    opps = []
    try:
        from app.agents import opportunity_agent
        opp_result = opportunity_agent.run(session, competitor_ids, question)
        opps = opp_result.get("opportunities", [])
        facts["opportunities_meta"] = opp_result.get("_facts", {})
    except Exception:
        pass

    ranking = _top_competitors(session, facts)
    stats = facts.get("price_stats", price_stats([]))

    payload = {
        "question": question or "市场竞品情报报告",
        "competitors": facts.get("stores", []),
        "product_count": len(facts["products"]),
        "price_stats": stats,
        "band_dist": facts.get("band_dist", {}),
        "ads_count": facts.get("ads", 0),
        "voc": facts.get("voc", {}),
        "opportunities": opps,
        "market": question,
    }

    fallback = {
        "title": f"竞品情报报告（{question or '全量'}）",
        "market_overview": f"共监测 {len(facts.get('stores', []))} 个竞品，商品 {len(facts['products'])} 个，价格区间 ${stats.get('min', 0)}–${stats.get('max', 0)}，广告 {facts.get('ads', 0)} 条。",
        "competitor_ranking": ranking,
        "pricing_strategy": f"平均折扣计算中；价格带分布：{facts.get('band_dist', {})}",
        "hot_products": [],
        "ad_strategy": f"活跃广告 {facts.get('ads', 0)} 条。" if facts.get("ads") else "暂无广告数据。",
        "user_pain_points": json.dumps(facts.get("voc", {}), ensure_ascii=False),
        "whitespace": "由 Opportunity Agent 输出：\n" + "\n".join(f"- {o.get('title')}（{o.get('evidence')}）" for o in opps),
        "opportunities": json.dumps(opps, ensure_ascii=False),
        "entry_price_band": "",
        "suggested_bundle": "",
        "suggested_selling_points": "",
    }

    result = llm_json("report", payload, fallback)
    result = _sanitize(result, fallback)

    md = build_markdown(result, facts)
    report = Report(report_type="market", title=result.get("title", "竞品情报报告"), content_md=md,
                    content_html="", meta=json.dumps(payload, ensure_ascii=False, default=str),
                    created_at=datetime.now(timezone.utc))
    session.add(report)
    session.commit()
    result["_report_id"] = report.id
    result["markdown"] = md
    return result


def build_markdown(result: dict, facts: dict) -> str:
    lines = ["# " + result.get("title", "竞品情报报告"), "",
             md_section("市场概况", result.get("market_overview", "")),
             md_section("竞品排名", md_list([f"**{r.get('name')}**（评分 {r.get('score')}）— {r.get('strength')}" for r in result.get("competitor_ranking", []) or []])),
             md_section("价格策略", result.get("pricing_strategy", "")),
             md_section("爆款产品", md_list([f"{h.get('product')} — {h.get('reason')}" for h in result.get("hot_products", []) or []])) if result.get("hot_products") else "## 爆款产品\n\n- 暂无\n",
             md_section("广告策略", result.get("ad_strategy", "")),
             md_section("用户痛点", result.get("user_pain_points", "")),
             md_section("市场空白", result.get("whitespace", "")),
             md_section("产品机会", result.get("opportunities", "")),
             md_section("建议进入价格区间", result.get("entry_price_band", "")),
             md_section("建议产品组合", result.get("suggested_bundle", "")),
             md_section("建议营销卖点", result.get("suggested_selling_points", "")),
             "---",
             f"*生成时间：{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')} UTC*",
    ]
    return "\n".join(lines)