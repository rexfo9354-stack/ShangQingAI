"""VOC 主题/痛点中心 + DemandCandidate 生成与评分（Phase 2 · V2.0 §4）。

- 中心查询与需求生成的统计口径由 processors.voc 纯函数给出（§4.8：重复评论不重复计数）；
- DemandCandidate 以 group_key（major|aspect|pain）幂等 upsert：
  * draft：全量更新（含量化分数）；
  * 人工评审过的（confirmed/rejected/archived）：只更新计数与证据，不动人工结论；
- 需求总分 = §4.6 确定性公式（权重可配）；LLM 解释（rationale）后补，不改分数。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_config
from app.models.demand import DemandCandidate
from app.models.product import Product
from app.models.review import Review
from app.processors import voc as pv
from app.processors.voc import monthly_trend

log = logging.getLogger(__name__)


def _scoped_reviews(session: Session, competitor_id: int | None = None) -> list[Review]:
    q = select(Review)
    if competitor_id:
        from app.models.competitor import Store

        pids = session.scalars(
            select(Product.id).where(Product.store_id.in_(select(Store.id).where(Store.competitor_id == competitor_id)))
        ).all()
        q = q.where(Review.product_id.in_(pids) if pids else False)
    return session.scalars(q).all()


def voc_centers(session: Session, competitor_id: int | None = None) -> dict:
    """主题中心 + 痛点中心（一次拉取，两个页面共用）。"""
    reviews = _scoped_reviews(session, competitor_id)
    seen: set[str] = set()
    scoped: list[Review] = []
    duplicate_excluded = 0
    for r in reviews:
        if r.analyzed is not True:
            continue
        if (r.analysis_source or "") == "duplicate":
            duplicate_excluded += 1
            continue
        key = pv.review_content_key(r.product_id, r.content)
        if key in seen:
            duplicate_excluded += 1
            continue
        seen.add(key)
        scoped.append(r)

    # 主题中心：一级主题分布 + 二级 aspect 明细
    major_counts: dict[str, int] = {t: 0 for t in pv.MAJOR_TOPICS}
    major_counts["other"] = 0
    aspect_by_major: dict[str, dict[str, int]] = {}
    for r in scoped:
        aspect = (r.topic or "").strip().lower()
        major = pv.major_topic(r.topic)
        major_counts[major] = major_counts.get(major, 0) + 1
        if aspect:
            aspect_by_major.setdefault(major, {})
            aspect_by_major[major][aspect] = aspect_by_major[major].get(aspect, 0) + 1

    # 痛点中心：TOP 痛点 + 月度趋势
    pain_counts: dict[str, int] = {}
    for r in scoped:
        if r.pain_point:
            pain = pv.normalize_pain(r.pain_point)
            pain_counts[pain] = pain_counts.get(pain, 0) + 1
    trend_raw = monthly_trend(
        scoped, months=6, topic_getter=lambda r: r.topic, pain_getter=lambda r: r.pain_point
    )
    top_pains = sorted(pain_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:20]
    trends = {p: trend_raw.get(p, {}) for p, _ in top_pains}

    cfg = get_config()
    return {
        "total_reviews": len(reviews),
        "analyzed_unique": len(scoped),
        "duplicate_excluded": duplicate_excluded,
        "major_topic_system": {
            t: pv.MAJOR_TOPICS_CN[t] for t in pv.MAJOR_TOPICS
        },
        "major_topic_distribution": dict(sorted(major_counts.items(), key=lambda kv: -kv[1])),
        "aspects_by_major_topic": {
            mj: dict(sorted(d.items(), key=lambda kv: -kv[1])) for mj, d in aspect_by_major.items()
        },
        "language_distribution": _language_counts(scoped),
        "top_pain_points": [{"pain": p, "count": c} for p, c in top_pains],
        "pain_trend_months": 6,
        "pain_trends": trends,
        "features_requested": _top_feature_requests(scoped),
        "analysis_sources": _source_counts(reviews),
        "weights": {
            "frequency": cfg.demand_weight_frequency,
            "growth": cfg.demand_weight_growth,
            "severity": cfg.demand_weight_severity,
            "coverage": cfg.demand_weight_coverage,
        },
    }


def _top_feature_requests(scoped: list[Review], limit: int = 15) -> list[dict]:
    from collections import Counter

    c = Counter((r.feature_request or "").strip() for r in scoped if (r.feature_request or "").strip())
    return [{"request": k, "count": v} for k, v in c.most_common(limit)]


def _language_counts(scoped: list[Review]) -> dict[str, int]:
    """语言分布（去重后的已分析评论）：review_language 为空的行不计入（不硬猜）。"""
    from collections import Counter

    c = Counter((r.review_language or "").strip() for r in scoped if (r.review_language or "").strip())
    return dict(c.most_common())


def _source_counts(reviews: list[Review]) -> dict:
    from collections import Counter

    c = Counter((r.analysis_source or ("analyzed" if r.analyzed else "pending")) for r in reviews)
    return dict(c.most_common())


def demand_candidates_payload(
    session: Session,
    competitor_id: int | None = None,
    status: str | None = None,
    category: str | None = None,
    min_score: float | None = None,
    max_score: float | None = None,
    q: str | None = None,
    sort: str = "score",
    order: str = "desc",
) -> dict:
    """需求候选列表：状态/类别/评分区间/关键词筛选 + 排序；同时返回分面计数供 chips 使用。"""
    from collections import Counter

    base = select(DemandCandidate)
    if competitor_id is not None:
        base = base.where(DemandCandidate.competitor_id == competitor_id)
    scoped = list(session.scalars(base).all())

    status_counts = dict(Counter(r.status for r in scoped))
    category_counts = dict(Counter(r.category for r in scoped if r.category))

    rows = scoped
    if status:
        rows = [r for r in rows if r.status == status]
    if category:
        rows = [r for r in rows if r.category == category]
    if min_score is not None:
        rows = [r for r in rows if (r.demand_score or 0) >= min_score]
    if max_score is not None:
        rows = [r for r in rows if (r.demand_score or 0) <= max_score]
    if q and q.strip():
        needle = q.strip().lower()
        rows = [
            r for r in rows
            if needle in (r.title or "").lower() or needle in (r.description or "").lower()
        ]

    sort_key = {
        "score": lambda r: r.demand_score or 0,
        "reviews": lambda r: r.source_count or 0,
        "products": lambda r: r.affected_product_count or 0,
        "id": lambda r: r.id,
    }.get(sort, lambda r: r.demand_score or 0)
    rows = sorted(rows, key=sort_key, reverse=(order != "asc"))
    return {
        "count": len(rows),
        "items": [r.as_dict() for r in rows],
        "status_counts": status_counts,
        "category_counts": category_counts,
        "score_formula": "demand_score = frequency×w1 + growth×w2 + severity×w3 + coverage×w4（§4.6，确定性；LLM 仅解释）",
    }


def demand_candidate_detail(session: Session, candidate_id: int, *, evidence_limit: int = 20) -> dict | None:
    cand = session.get(DemandCandidate, candidate_id)
    if cand is None:
        return None
    out = cand.as_dict()
    try:
        ids = json.loads(cand.evidence_ids or "[]")
    except json.JSONDecodeError:
        ids = []
    evidence: list[dict] = []
    if ids:
        rows = session.scalars(select(Review).where(Review.id.in_(ids[:evidence_limit]))).all()
        by_id = {r.id: r for r in rows}
        for rid in ids[:evidence_limit]:
            r = by_id.get(rid)
            if r is None:
                continue
            evidence.append({
                "review_id": r.id,
                "product_id": r.product_id,
                "rating": r.rating,
                "title": r.title,
                "content": (r.content or "")[:200],
                "review_date": r.review_date.isoformat() if r.review_date else None,
                "sentiment": r.sentiment,
                "severity": r.severity,
                "analysis_source": r.analysis_source,
            })
    out["evidence"] = evidence
    out["evidence_truncated"] = len(ids) > evidence_limit
    out["rationale"] = cand.rationale
    return out


def generate_demand_candidates(session: Session, competitor_id: int | None = None) -> dict:
    """主题与痛点聚合 → 需求候选生成（§4.2），幂等：同输入重跑不产生重复候选。"""
    cfg = get_config()
    reviews = _scoped_reviews(session, competitor_id)
    groups = pv.aggregate_demand_groups(
        reviews,
        window_days=cfg.demand_window_days,
        min_group_reviews=cfg.demand_min_group_reviews,
    )
    weighted = {
        "frequency": cfg.demand_weight_frequency,
        "growth": cfg.demand_weight_growth,
        "severity": cfg.demand_weight_severity,
        "coverage": cfg.demand_weight_coverage,
    }
    scored = pv.score_demand_groups(groups, weights=weighted)

    now = datetime.now(timezone.utc)
    existing = {
        (c.group_key): c
        for c in session.scalars(
            select(DemandCandidate).where(
                DemandCandidate.competitor_id.is_(None) if competitor_id is None else DemandCandidate.competitor_id == competitor_id
            )
        ).all()
    }
    created = updated = 0
    seen_keys: set[str] = set()
    for g in scored:
        gkey = g["group_key"]
        seen_keys.add(gkey)
        cand = existing.get(gkey)
        if cand is None:
            cand = DemandCandidate(
                competitor_id=competitor_id,
                group_key=gkey,
                title=g["title"][:160],
                description=g["description"],
                category=g["category"],
                status="draft",
                created_at=now,
            )
            session.add(cand)
            created += 1
        # 更新：draft 全量；人工评审过的只更新计数与证据（不动 title/描述/状态）
        cand.source_count = g["source_count"]
        cand.affected_product_count = g["affected_product_count"]
        cand.total_product_count = g["total_product_count"]
        cand.frequency_score = g["scores"]["frequency"]
        cand.growth_score = g["scores"]["growth"]
        cand.severity_score = g["scores"]["severity"]
        cand.coverage_score = g["scores"]["coverage"]
        cand.demand_score = g["demand_score"]
        cand.evidence_ids = json.dumps(g["evidence_ids"], ensure_ascii=False)
        cand.updated_at = now
        if cand.status == "draft":
            cand.title = g["title"][:160]
            cand.description = g["description"]
            cand.category = g["category"]
    # 归档僵尸候选：本轮聚合中消失且仍是 draft → archived（人工评审过的不动）
    archived = 0
    for gkey, cand in existing.items():
        if gkey not in seen_keys and cand.status == "draft":
            cand.status = "archived"
            cand.updated_at = now
            archived += 1

    session.commit()
    log.info(
        "DemandCandidate 生成：new=%d updated=%d archived=%d（评论 %d 条/EVIDENCE_TOP100）",
        created, updated, archived, len(reviews),
    )
    return {
        "created": created,
        "updated": len(scored) - created,
        "archived_zombie_drafts": archived,
        "candidates": len(scored),
        "review_scope": len(reviews),
        "window_days": cfg.demand_window_days,
        "min_group_reviews": cfg.demand_min_group_reviews,
    }


def set_demand_status(session: Session, candidate_id: int, status: str) -> DemandCandidate | None:
    """人工评审状态流转（§4.5 / §4.8「支持需求人工确认和状态管理」）。"""
    if status not in DemandCandidate.STATUSES:
        return None
    cand = session.get(DemandCandidate, candidate_id)
    if cand is None:
        return None
    cand.status = status
    cand.reviewed_at = datetime.now(timezone.utc)
    session.commit()
    return cand


# ---------------------------------------------------------------------------
# Phase 2 收尾：存量溯源回填 / 待分析评论批处理 / 需求 rationale（只解释不改分）
# ---------------------------------------------------------------------------

CONF_LEGACY = 0.5        # 存量（早于溯源字段的回填）置信度：未知先验，标记为 legacy 以便区分
LEGACY_SOURCE = "legacy"
LEGACY_MODEL = "unknown"


def provenance_stats(session: Session, competitor_id: int | None = None) -> dict:
    """溯源完整度体检：未分析量 + 已分析行的字段缺口（§4.3 / §4.7 #7）。"""
    from collections import Counter

    reviews = _scoped_reviews(session, competitor_id)
    analyzed = [r for r in reviews if r.analyzed is True]
    return {
        "total_reviews": len(reviews),
        "analyzed": len(analyzed),
        "pending_analysis": len(reviews) - len(analyzed),
        "analysis_source": dict(Counter((r.analysis_source or "pending") for r in reviews).most_common()),
        "missing": {
            "analysis_source": sum(1 for r in analyzed if not (r.analysis_source or "").strip()),
            "confidence": sum(1 for r in analyzed if r.confidence is None),
            "analyzed_at": sum(1 for r in analyzed if r.analyzed_at is None),
            "llm_model": sum(1 for r in analyzed if not (r.llm_model or "").strip()),
            "review_language": sum(1 for r in reviews if not (r.review_language or "").strip()),
        },
    }


def backfill_analysis_provenance(session: Session, competitor_id: int | None = None) -> dict:
    """存量已分析行补齐溯源字段（不重跑 LLM，标记 analysis_source=legacy）。

    确定性回填：缺 source → legacy；缺 confidence → 0.5；缺 analyzed_at → 回填时刻；
    缺 llm_model → unknown；review_language 由 processors.voc 字符判定补齐（全量，含未分析行）。
    """
    now = datetime.now(timezone.utc)
    reviews = _scoped_reviews(session, competitor_id)
    backfilled = languages = 0
    changed = False
    for r in reviews:
        if not (r.review_language or "").strip():
            lang = pv.detect_review_language(r.title, r.content)
            if lang:
                r.review_language = lang
                languages += 1
                changed = True
        if r.analyzed is not True:
            continue
        touched = False
        if not (r.analysis_source or "").strip():
            r.analysis_source = LEGACY_SOURCE
            touched = True
        if r.confidence is None:
            r.confidence = CONF_LEGACY
            touched = True
        if r.analyzed_at is None:
            r.analyzed_at = now
            touched = True
        if not (r.llm_model or "").strip():
            r.llm_model = LEGACY_MODEL
            touched = True
        if touched:
            backfilled += 1
            changed = True
    if changed:
        session.commit()
    log.info("溯源回填：rows=%d language=%d", backfilled, languages)
    return {
        "rows_backfilled": backfilled,
        "language_filled": languages,
        "analysis_source_marked": LEGACY_SOURCE,
        "confidence": CONF_LEGACY,
        **{"remaining_" + k: v for k, v in provenance_stats(session, competitor_id)["missing"].items()},
    }


def analyze_pending_reviews(
    session: Session,
    *,
    limit: int | None = None,
    competitor_id: int | None = None,
    product_id: int | None = None,
    re_analyze: bool = False,
) -> dict:
    """分析未分析评论（断点续跑；离线降级为 rules_fallback 并落低置信度）。"""
    from app.agents import voc_agent

    return voc_agent.run(
        session,
        product_id=product_id,
        competitor_id=competitor_id,
        re_analyze=re_analyze,
        limit=limit,
    )


def _candidate_evidence(session: Session, cand: DemandCandidate, limit: int = 5) -> list[Review]:
    try:
        ids = json.loads(cand.evidence_ids or "[]")
    except json.JSONDecodeError:
        ids = []
    if not ids:
        return []
    rows = session.scalars(select(Review).where(Review.id.in_(ids[:limit]))).all()
    return sorted(rows, key=lambda r: -r.id)


def _rules_rationale(cand: DemandCandidate, evidence: list[Review]) -> str:
    """无 LLM 时的确定性解释：只陈述已算好的计数与分量，不引入新结论、不产生新分数。"""
    cfg = get_config()
    parts = [
        f"该需求在近 {cfg.demand_window_days} 天窗口内被 {cand.source_count} 条去重评论提及，"
        f"涉及 {cand.affected_product_count}/{cand.total_product_count} 个商品。",
        f"分量：频次 {cand.frequency_score:.1f}、增长 {cand.growth_score:.1f}、"
        f"严重度 {cand.severity_score:.1f}、覆盖 {cand.coverage_score:.1f}，"
        f"综合得分 {cand.demand_score:.1f}（确定性公式计算，模型不参与打分）。",
    ]
    pains = [pv.normalize_pain(r.pain_point) for r in evidence if (r.pain_point or "").strip()]
    if pains:
        parts.append("典型表达：" + "；".join(pains[:3]) + "。")
    return "".join(parts)


def _llm_rationale(cand: DemandCandidate, evidence: list[Review]) -> str:
    """LLM 解释（§4.6 只解释不改分）；失败/无模型时返回空串由调用方降级。"""
    from app.llm import get_llm
    from app.llm.prompts import PROMPTS

    cfg = get_config()
    client = get_llm()
    installed = set(client.models())
    model = cfg.ollama_small_model or cfg.ollama_main_model
    if model not in installed:
        model = cfg.ollama_main_model if cfg.ollama_main_model in installed else client.suggest_model()
    payload = {
        "title": cand.title,
        "category": cand.category,
        "source_count": cand.source_count,
        "affected_product_count": cand.affected_product_count,
        "total_product_count": cand.total_product_count,
        "scores": {
            "frequency": cand.frequency_score,
            "growth": cand.growth_score,
            "severity": cand.severity_score,
            "coverage": cand.coverage_score,
            "demand_score": cand.demand_score,
        },
        "evidence": [
            {
                "rating": r.rating,
                "sentiment": r.sentiment,
                "pain_point": r.pain_point,
                "content": (r.content or "")[:160],
            }
            for r in evidence
        ],
    }
    result = client.chat_json(PROMPTS["demand_rationale"], json.dumps(payload, ensure_ascii=False), model=model)
    text = (result or {}).get("rationale") if isinstance(result, dict) else ""
    return (text or "").strip()[:800]


def generate_demand_rationale(
    session: Session, candidate_id: int, *, force: bool = False
) -> dict | None:
    cand = session.get(DemandCandidate, candidate_id)
    if cand is None:
        return None
    if (cand.rationale or "").strip() and not force:
        return {"id": cand.id, "rationale": cand.rationale, "source": "existing", "updated": False}
    evidence = _candidate_evidence(session, cand)
    text, source, err = "", "rules", ""
    if get_config().llm_enabled:
        try:
            text = _llm_rationale(cand, evidence)
            source = "llm" if text else "rules"
        except Exception as exc:  # 网络/模型缺失不阻断，降级确定性解释
            err = f"rationale_llm_error: {exc}"[:200]
            text, source = "", "rules"
    if not text:
        text = _rules_rationale(cand, evidence)
    cand.rationale = text
    session.commit()
    return {
        "id": cand.id,
        "rationale": cand.rationale,
        "source": source,
        "updated": True,
        "demand_score": cand.demand_score,
        "llm_error": err,
    }


def generate_demand_rationales(
    session: Session,
    *,
    competitor_id: int | None = None,
    force: bool = False,
    limit: int = 10,
) -> dict:
    """批量补 rationale（默认只补空的，按得分降序）；绝不改动任何评分字段（§4.6 铁律）。"""
    q = select(DemandCandidate).order_by(DemandCandidate.demand_score.desc(), DemandCandidate.id.asc())
    if competitor_id is not None:
        q = q.where(DemandCandidate.competitor_id == competitor_id)
    if not force:
        q = q.where(DemandCandidate.rationale == "")
    cands = session.scalars(q.limit(max(1, limit))).all()
    llm_used = rules_used = 0
    errors: list[str] = []
    for cand in cands:
        if (cand.rationale or "").strip() and not force:
            continue
        evidence = _candidate_evidence(session, cand)
        text, source, err = "", "rules", ""
        if get_config().llm_enabled:
            try:
                text = _llm_rationale(cand, evidence)
                if text:
                    source = "llm"
            except Exception as exc:
                err = f"rationale_llm_error: {exc}"[:200]
        if not text:
            text, source = _rules_rationale(cand, evidence), "rules"
        cand.rationale = text
        if source == "llm":
            llm_used += 1
        else:
            rules_used += 1
        if err:
            errors.append(err)
    if cands:
        session.commit()
    log.info("需求解释生成：llm=%d rules=%d", llm_used, rules_used)
    return {
        "generated": llm_used + rules_used,
        "llm": llm_used,
        "rules_fallback": rules_used,
        "llm_errors": errors[:5],
        "note": "rationale 只解释得分，不改任何分数（V2.0 §4.6）",
    }
