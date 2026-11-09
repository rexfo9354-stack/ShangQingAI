"""SEO Agent：关键词覆盖 / 缺口分析。"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import llm_json
from app.models.competitor import Competitor
from app.models.web import SeoRecord

CORE_TERMS = ["laser", "engraver", "cutter", "desktop", "portable", "co2", "diode", "fiber", "bundle", "beginner", "software", "education", "accessories"]


def run(session: Session, competitor_id: int | None = None, domain: str | None = None) -> dict:
    comp = session.get(Competitor, competitor_id) if competitor_id else None
    if comp is None and domain:
        comp = session.scalar(select(Competitor).where(Competitor.domain == domain.lower()))
    if comp is None:
        return {"error": "未找到竞品", "seo": 0}

    recs = session.scalars(select(SeoRecord).where(SeoRecord.competitor_id == comp.id)).all()
    if not recs:
        # 没有采集 SEO 记录，用竞品名做基础缺口分析
        hay = f"{comp.name} {comp.notes} {comp.industry}".lower()
        coverage = {t: (t in hay) for t in CORE_TERMS}
        return {"coverage": coverage, "keywords_found": [k for k, v in coverage.items() if v],
                "keyword_gaps": [k for k, v in coverage.items() if not v], "content_gaps": [], "opportunities": [], "note": "无页面 SEO 数据，仅基于竞品档案。"}

    hay = " ".join(f"{r.title} {r.meta_description} {r.h1}" for r in recs).lower()
    coverage = {t: (t in hay) for t in CORE_TERMS}
    payload = {"domain": comp.domain, "records": [{"url": r.url, "title": r.title, "meta": r.meta_description[:200], "h1": r.h1} for r in recs[:20]], "coverage": coverage}
    fallback = {
        "coverage": coverage,
        "keywords_found": [k for k, v in coverage.items() if v],
        "keyword_gaps": [k for k, v in coverage.items() if not v],
        "content_gaps": [],
        "opportunities": [],
    }
    result = llm_json("seo", payload, fallback)
    result.setdefault("_facts", {"pages": len(recs), "coverage": coverage})
    return result