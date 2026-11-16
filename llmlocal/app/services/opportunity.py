"""商业机会发现 / 确定性评分 / 报告 / 评审与验证实验（Phase 3 · V2.0 §5）。

- 发现（§5.3）：类目供给 + VOC 需求候选，交叉价格/广告/外部信号，单一信号不直接成机会；
- 评分（§5.5）：processors.opportunity 确定性公式；缺失分项记 None 并降低覆盖率/置信度；
- 测算（§5.6）：售价取实际数据（类目中位价），成本等标注为推测假设，可由人工修改；
- 报告（§5.7）：12 段结构化输出，全部可回溯到证据；
- 评审（§5.8）：状态流转 + 验证实验结果记录。
"""

from __future__ import annotations

import json
import logging
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_config
from app.models.competitor import Competitor, Store
from app.models.demand import DemandCandidate
from app.models.opportunity import Opportunity, OpportunityExperiment
from app.models.product import Product
from app.models.review import Review
from app.processors import opportunity as po
from app.services import evidence as ev_svc

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- 统计上下文
def _products_by_category(products: list[Product]) -> dict[str, list[Product]]:
    out: dict[str, list[Product]] = defaultdict(list)
    for p in products:
        cat = (p.product_type or "").strip()
        if cat:
            out[cat].append(p)
    return dict(out)


def _split_window(reviews: list[Review], window_days: int) -> tuple[int, int]:
    now = datetime.now(timezone.utc)
    cur_cut = now - timedelta(days=window_days)
    prev_cut = now - timedelta(days=window_days * 2)
    recent = prev = 0
    for r in reviews:
        d = r.review_date
        if d is None:
            continue
        d = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        if d >= cur_cut:
            recent += 1
        elif d >= prev_cut:
            prev += 1
    return recent, prev


def _avg_severity(reviews: list[Review]) -> float | None:
    vals = [float(r.severity) for r in reviews if r.severity]
    return sum(vals) / len(vals) if vals else None


def _discounted_share(products: list[Product]) -> float:
    """价格战信号：有划线价且折扣 ≥15% 的商品占比。"""
    priced = discounted = 0
    for p in products:
        if not p.price or p.price <= 0:
            continue
        priced += 1
        if p.compare_at_price and p.compare_at_price >= p.price * 1.15:
            discounted += 1
    return discounted / priced if priced else 0.0


def _competitor_ids(session: Session, products: list[Product]) -> list[int]:
    store_ids = {p.store_id for p in products}
    if not store_ids:
        return []
    return sorted({
        c for c in session.scalars(
            select(Store.competitor_id).where(Store.id.in_(store_ids))
        ).all() if c is not None
    })


def _signal_count(session: Session, keyword: str, *, days: int = 180) -> int:
    from app.models.external_signal import ExternalSignal

    if not keyword:
        return 0
    since = datetime.now(timezone.utc) - timedelta(days=days)
    return len(session.scalars(
        select(ExternalSignal.id).where(
            ExternalSignal.fetched_at >= since,
            ExternalSignal.query.ilike(f"%{keyword}%"),
        )
    ).all())


def _price_range(prices: list[float]) -> dict[str, float] | None:
    if not prices:
        return None
    return {
        "min": round(min(prices), 2),
        "median": round(po._percentile(prices, 0.5), 2),
        "max": round(max(prices), 2),
    }


def _category_context(
    session: Session,
    category: str,
    products: list[Product],
    reviews_by_product: dict[int, list[Review]],
    *,
    window_days: int,
) -> dict[str, Any]:
    pids = [p.id for p in products]
    reviews = [r for pid in pids for r in reviews_by_product.get(pid, [])]
    prices = [p.price for p in products if p.price and p.price > 0]
    competitor_ids = _competitor_ids(session, products)
    recent, prev = _split_window(reviews, window_days)
    median = po._percentile(prices, 0.5) if prices else None

    return {
        "group_key": f"category:{category}",
        "source_type": "category",
        "title": f"{category} 细分市场机会",
        "category": category,
        "keyword": category,
        "description": (
            f"类目「{category}」共 {len(products)} 个在售商品、{len(competitor_ids)} 个竞品、"
            f"{len(reviews)} 条已分析评论；价格区间 "
            + (f"{_price_range(prices)['min']}–{_price_range(prices)['max']}" if prices else "缺失")
        ),
        "product_ids": pids,
        "competitor_ids": competitor_ids,
        "review_ids": [r.id for r in reviews][:100],
        "prices": prices,
        "price_range": _price_range(prices),
        "review_count": len(reviews),
        "signal_count": _signal_count(session, category),
        "recent": recent,
        "prev": prev,
        "avg_severity": _avg_severity(reviews),
        "product_coverage": len({r.product_id for r in reviews}) / len(products) if products else None,
        "discounted_share": _discounted_share(products),
        "assumptions": po.suggest_assumptions(median),
    }


def _demand_context(
    cand: DemandCandidate,
    reviews_by_id: dict[int, Review],
    product_by_id: dict[int, Product],
    *,
    window_days: int,
) -> dict[str, Any]:
    try:
        ids = json.loads(cand.evidence_ids or "[]")
    except json.JSONDecodeError:
        ids = []
    reviews = [reviews_by_id[i] for i in ids if i in reviews_by_id]
    pids = sorted({r.product_id for r in reviews})
    products = [product_by_id[p] for p in pids if p in product_by_id]
    prices = [p.price for p in products if p.price and p.price > 0]
    recent, prev = _split_window(reviews, window_days)
    median = po._percentile(prices, 0.5) if prices else None

    return {
        "group_key": f"demand:{cand.group_key}",
        "source_type": "demand",
        "demand_candidate_id": cand.id,
        "title": cand.title[:200] or "未命名需求机会",
        "category": cand.category or "other",
        "keyword": "",
        "description": cand.description,
        "product_ids": pids,
        "competitor_ids": [],  # 由评分阶段补齐（需要 session）
        "review_ids": ids[:100],
        "prices": prices,
        "price_range": _price_range(prices),
        "review_count": int(cand.source_count or 0),
        "signal_count": 0,
        "recent": recent,
        "prev": prev,
        "avg_severity": _avg_severity(reviews),
        "product_coverage": None,
        "discounted_share": _discounted_share(products),
        "assumptions": po.suggest_assumptions(median),
        "_demand": cand,
    }


def _score_context(ctx: dict[str, Any], *, weights: dict[str, float], max_reviews: int, max_signals: int, saturation: float) -> dict[str, Any]:
    econ = po.economics(ctx["assumptions"])
    products_count = len(ctx["product_ids"])
    if ctx["source_type"] == "demand":
        cand: DemandCandidate = ctx["_demand"]
        scores = {
            "demand": po.market_demand_score(ctx["review_count"], max_reviews, 0, 1),
            "pain": round(float(cand.severity_score), 2) if cand.severity_score else None,
            "competition": po.competition_score(
                len(ctx["competitor_ids"]), products_count, ctx["discounted_share"],
                saturation_competitors=saturation,
            ),
            "price_space": po.price_space_score(ctx["prices"]),
            "trend": po.trend_score(ctx["recent"], ctx["prev"])
            if (ctx["recent"] or ctx["prev"]) else (round(float(cand.growth_score), 2) if cand.growth_score else None),
            "profitability": po.profitability_score((econ.get("outputs") or {}).get("gross_margin")),
        }
    else:
        scores = {
            "demand": po.market_demand_score(ctx["review_count"], max_reviews, ctx["signal_count"], max_signals),
            "pain": po.pain_point_score(ctx["avg_severity"], ctx["product_coverage"]),
            "competition": po.competition_score(
                len(ctx["competitor_ids"]), products_count, ctx["discounted_share"],
                saturation_competitors=saturation,
            ),
            "price_space": po.price_space_score(ctx["prices"]),
            "trend": po.trend_score(ctx["recent"], ctx["prev"]),
            "profitability": po.profitability_score((econ.get("outputs") or {}).get("gross_margin")),
        }
    ctx["scores"] = scores
    ctx["weights"] = weights
    ctx["economics"] = econ
    return ctx


def _confidence_from(coverage: float, evidence_count: int) -> float:
    return po.confidence_from(coverage, evidence_count)


# ---------------------------------------------------------------- 发现与幂等落库
def preview_opportunities(
    session: Session,
    *,
    competitor_id: int | None = None,
    min_category_products: int | None = None,
) -> dict[str, Any]:
    """只读预计算（Phase 4 checkpoint 用）：不写库，返回候选与评分摘要。"""
    cfg = get_config()
    min_products = min_category_products if min_category_products is not None else cfg.opportunity_min_category_products
    weights = {
        "demand": cfg.opportunity_weight_demand,
        "pain": cfg.opportunity_weight_pain,
        "competition": cfg.opportunity_weight_competition,
        "price_space": cfg.opportunity_weight_price_space,
        "trend": cfg.opportunity_weight_trend,
        "profitability": cfg.opportunity_weight_profitability,
    }
    window_days = cfg.demand_window_days
    saturation = float(cfg.opportunity_saturation_competitors)

    products = list(session.scalars(select(Product)).all())
    reviews = list(session.scalars(select(Review).where(Review.analyzed.is_(True))).all())
    reviews_by_product: dict[int, list[Review]] = defaultdict(list)
    product_by_id = {p.id: p for p in products}
    for r in reviews:
        reviews_by_product[r.product_id].append(r)
    reviews_by_id = {r.id: r for r in reviews}

    contexts: list[dict[str, Any]] = []
    for category, cat_products in _products_by_category(products).items():
        if len(cat_products) < min_products:
            continue
        contexts.append(_category_context(
            session, category, cat_products, reviews_by_product, window_days=window_days,
        ))

    demand_q = select(DemandCandidate).where(DemandCandidate.status.in_(["draft", "confirmed", "testing"]))
    if competitor_id is not None:
        demand_q = demand_q.where(DemandCandidate.competitor_id == competitor_id)
    for cand in session.scalars(demand_q).all():
        contexts.append(_demand_context(cand, reviews_by_id, product_by_id, window_days=window_days))

    if not contexts:
        return {
            "results": [], "preview": [], "candidates": 0,
            "weights": weights, "window_days": window_days, "min_category_products": min_products,
            "reason": "没有满足条件的类目或需求候选（可减少 OPPORTUNITY_MIN_CATEGORY_PRODUCTS）",
        }

    # 需求类机会的竞品范围由商品所属店铺推导
    for ctx in contexts:
        if ctx["source_type"] == "demand" and not ctx["competitor_ids"]:
            stores = {product_by_id[p].store_id for p in ctx["product_ids"] if p in product_by_id}
            if stores:
                ctx["competitor_ids"] = sorted({
                    c for c in session.scalars(select(Store.competitor_id).where(Store.id.in_(stores))).all()
                    if c is not None
                })

    max_reviews = max(1, max(c["review_count"] for c in contexts))
    max_signals = max(1, max(c["signal_count"] for c in contexts))

    now = datetime.now(timezone.utc)
    results: list[dict[str, Any]] = []
    for ctx in contexts:
        _score_context(ctx, weights=weights, max_reviews=max_reviews, max_signals=max_signals, saturation=saturation)
        total, meta = po.total_score(ctx["scores"], weights)
        evidence = ev_svc.collect_evidence(
            session, product_ids=ctx["product_ids"], competitor_ids=ctx["competitor_ids"],
            keyword=ctx["keyword"], limit=60,
        )
        ctx.update({
            "total": total,
            "coverage": meta["coverage"],
            "missing": meta["missing"],
            "confidence": _confidence_from(meta["coverage"], len(evidence)),
            "evidence": evidence,
        })
        results.append(ctx)

    return {
        "results": results,
        "candidates": len(results),
        "weights": weights,
        "window_days": window_days,
        "min_category_products": min_products,
        "reason": "",
        "preview": [
            {
                "group_key": ctx["group_key"],
                "title": ctx["title"][:200],
                "category": ctx["category"][:120],
                "source_type": ctx["source_type"],
                "total_score": ctx["total"],
                "data_coverage": ctx["coverage"],
                "review_coverage": ctx.get("product_coverage"),
                "confidence": ctx["confidence"],
                "evidence_count": len(ctx["evidence"]),
                "missing_data": [po.COMPONENT_CN.get(m, m) for m in ctx["missing"]],
            }
            for ctx in results
        ],
    }


def persist_opportunities(session: Session, results: list[dict[str, Any]], *, commit: bool = True) -> dict[str, Any]:
    """预计算结果 → 幂等 upsert（人工审批通过后才调用）。"""
    now = datetime.now(timezone.utc)
    existing = {o.group_key: o for o in session.scalars(select(Opportunity)).all()}
    created = archived = 0
    seen: set[str] = set()
    for ctx in results:
        gkey = ctx["group_key"]
        seen.add(gkey)
        opp = existing.get(gkey)
        if opp is None:
            opp = Opportunity(group_key=gkey, status="draft", created_at=now)
            session.add(opp)
            created += 1
        opp.source_type = ctx["source_type"]
        opp.demand_candidate_id = ctx.get("demand_candidate_id")
        opp.market_demand_score = ctx["scores"]["demand"]
        opp.pain_point_score = ctx["scores"]["pain"]
        opp.competition_score = ctx["scores"]["competition"]
        opp.price_space_score = ctx["scores"]["price_space"]
        opp.trend_score = ctx["scores"]["trend"]
        opp.profitability_score = ctx["scores"]["profitability"]
        opp.total_score = ctx["total"]
        opp.data_coverage = ctx["coverage"]
        opp.confidence = ctx["confidence"]
        opp.evidence_count = len(ctx["evidence"])
        opp.missing_data = json.dumps([po.COMPONENT_CN.get(m, m) for m in ctx["missing"]], ensure_ascii=False)
        opp.evidence_ids = json.dumps([e["id"] for e in ctx["evidence"]], ensure_ascii=False)
        opp.assumptions = json.dumps(ctx["assumptions"], ensure_ascii=False)
        opp.economics = json.dumps(ctx["economics"], ensure_ascii=False)
        opp.updated_at = now
        if opp.status == "draft":  # 人工评审过的不覆盖结论（§5.8）
            opp.title = ctx["title"][:200]
            opp.category = ctx["category"][:120]
            opp.description = ctx["description"]
    for gkey, opp in existing.items():
        if gkey not in seen and opp.status == "draft":
            opp.status = "archived"
            opp.updated_at = now
            archived += 1

    if commit:
        session.commit()
    log.info("Opportunity 生成：new=%d updated=%d archived=%d", created, len(results) - created, archived)
    return {
        "created": created,
        "updated": len(results) - created,
        "archived_zombie_drafts": archived,
        "candidates": len(results),
    }


def discover_opportunities(
    session: Session,
    *,
    competitor_id: int | None = None,
    min_category_products: int | None = None,
) -> dict[str, Any]:
    """直通版本（既有接口 / 定时任务保持原行为）：预计算 + 幂等落库。"""
    preview = preview_opportunities(
        session, competitor_id=competitor_id, min_category_products=min_category_products
    )
    if not preview["results"]:
        return {
            "created": 0, "updated": 0, "archived_zombie_drafts": 0, "candidates": 0,
            "reason": preview["reason"],
        }
    out = persist_opportunities(session, preview["results"])
    out.update({
        "weights": preview["weights"],
        "window_days": preview["window_days"],
        "min_category_products": preview["min_category_products"],
    })
    return out


# ---------------------------------------------------------------- 列表 / 详情 / 报告
def opportunities_payload(
    session: Session,
    *,
    status: str | None = None,
    category: str | None = None,
    min_score: float | None = None,
    min_confidence: float | None = None,
    q: str | None = None,
    sort: str = "score",
    order: str = "desc",
) -> dict[str, Any]:
    """机会列表：状态/类目/分数与置信度阈值/关键词筛选 + 排序；附分面计数。"""
    from collections import Counter

    scoped = list(session.scalars(select(Opportunity)).all())
    status_counts = dict(Counter(r.status for r in scoped))
    category_counts = dict(Counter(r.category for r in scoped if r.category))

    rows = scoped
    if status:
        rows = [r for r in rows if r.status == status]
    if category:
        rows = [r for r in rows if r.category == category]
    if min_score is not None:
        rows = [r for r in rows if (r.total_score or 0) >= min_score]
    if min_confidence is not None:
        rows = [r for r in rows if (r.confidence or 0) >= min_confidence]
    if q and q.strip():
        needle = q.strip().lower()
        rows = [
            r for r in rows
            if needle in (r.title or "").lower() or needle in (r.description or "").lower()
        ]

    sort_key = {
        "score": lambda r: r.total_score or 0,
        "confidence": lambda r: r.confidence or 0,
        "evidence": lambda r: r.evidence_count or 0,
        "id": lambda r: r.id,
    }.get(sort, lambda r: r.total_score or 0)
    rows = sorted(rows, key=sort_key, reverse=(order != "asc"))
    return {
        "count": len(rows),
        "items": [r.as_dict() for r in rows],
        "status_counts": status_counts,
        "category_counts": category_counts,
        "score_formula": (
            "total = demand×0.25 + pain×0.20 + competition×0.15 + price_space×0.15 "
            "+ trend×0.10 + profitability×0.15（§5.5，确定性；缺失分项按可用权重归一）"
        ),
    }


def _opp_scope(session: Session, opp: Opportunity) -> tuple[list[int], list[int], str]:
    """机会 → 证据范围（商品 / 竞品 / 关键词）。"""
    if opp.source_type == "demand" and opp.demand_candidate_id:
        cand = session.get(DemandCandidate, opp.demand_candidate_id)
        if cand is not None:
            try:
                ids = json.loads(cand.evidence_ids or "[]")
            except json.JSONDecodeError:
                ids = []
            pids = list({r.product_id for r in session.scalars(
                select(Review).where(Review.id.in_(ids[:100]))
            ).all()})
            return pids, ev_svc.competitor_ids_for_products(session, pids), ""
    pids = ev_svc.product_ids_for_category(session, opp.category)
    return pids, ev_svc.competitor_ids_for_products(session, pids), opp.category


def opportunity_detail(session: Session, opportunity_id: int, *, evidence_limit: int = 60) -> dict[str, Any] | None:
    opp = session.get(Opportunity, opportunity_id)
    if opp is None:
        return None
    out = opp.as_dict()
    pids, cids, keyword = _opp_scope(session, opp)
    evidence = ev_svc.collect_evidence(
        session, product_ids=pids, competitor_ids=cids, keyword=keyword, limit=evidence_limit
    )
    out["evidence"] = evidence
    out["evidence_summary"] = ev_svc.summarize(evidence)
    out["missing_data"] = _safe_json(opp.missing_data, [])
    out["assumptions"] = _safe_json(opp.assumptions, {})
    out["economics"] = _safe_json(opp.economics, {})
    out["evidence_truncated"] = len(evidence) >= evidence_limit
    return out


def opportunity_report(session: Session, opportunity_id: int) -> dict[str, Any] | None:
    """§5.7 机会报告 12 段（确定性生成；LLM 只可补充措辞，不改分）。"""
    detail = opportunity_detail(session, opportunity_id)
    if detail is None:
        return None
    opp = session.get(Opportunity, opportunity_id)
    pids, _, _ = _opp_scope(session, opp)
    evidence = detail["evidence"]

    products = session.scalars(select(Product).where(Product.id.in_(pids))).all() if pids else []
    prices = [p.price for p in products if p.price and p.price > 0]
    reviews = session.scalars(
        select(Review).where(Review.product_id.in_(pids), Review.analyzed.is_(True))
    ).all() if pids else []
    pain_counts = Counter((r.pain_point or "").strip() for r in reviews if (r.pain_point or "").strip())
    feature_counts = Counter((r.feature_request or "").strip() for r in reviews if (r.feature_request or "").strip())

    comp_ids = sorted({
        c for c in session.scalars(
            select(Store.competitor_id).where(Store.id.in_({p.store_id for p in products}))
        ).all() if c is not None
    }) if products else []
    comp_names = list(session.scalars(select(Competitor.name).where(Competitor.id.in_(comp_ids))).all()) if comp_ids else []

    risks: list[str] = []
    if detail["missing_data"]:
        risks.append(f"以下分项缺数据，评分依据不完整：{'、'.join(detail['missing_data'])}")
    if detail["confidence"] < 0.5:
        risks.append(f"评分置信度偏低（{detail['confidence']}），建议先补数据再决策")
    if detail["evidence_count"] < 5:
        risks.append("证据数量不足 5 条，结论稳定性差")
    if not (detail.get("economics") or {}).get("ok"):
        risks.append("商业测算缺少售价/销量输入，无法给出贡献利润")

    return {
        "opportunity_id": detail["id"],
        "title": detail["title"],
        "category": detail["category"],
        "status": detail["status"],
        "total_score": detail["total_score"],
        "scores": {
            "market_demand": detail["market_demand_score"],
            "pain_point": detail["pain_point_score"],
            "competition": detail["competition_score"],
            "price_space": detail["price_space_score"],
            "trend": detail["trend_score"],
            "profitability": detail["profitability_score"],
        },
        "market_demand_evidence": [
            e for e in evidence
            if e["evidence_type"] in ("SEARCH_TREND", "KEYWORD_SIGNAL", "MARKET_SIGNAL", "AD_CHANGE")
        ][:8],
        "top_pain_points": [{"pain": p, "count": c} for p, c in pain_counts.most_common(8)],
        "main_competitors": comp_names[:10],
        "price_range": _price_range(prices),
        "competition_environment": {
            "score": detail["competition_score"],
            "competitor_count": len(comp_ids),
            "product_count": len(products),
            "discounted_share": round(_discounted_share(products), 3),
        },
        "product_directions": (
            [{"direction": f, "count": c} for f, c in feature_counts.most_common(5)]
            or [{"direction": p, "count": c} for p, c in pain_counts.most_common(5)]
        ),
        "economics": detail.get("economics"),
        "key_risks": risks,
        "suggested_validation": (
            "建议小样本验证：先用 1 个细分 SKU 投放 2 周，记录 CPA/转化率/退货率，"
            "再回填本机会的验证实验结果（§5.8）。"
        ),
        "evidence_sources": detail["evidence_summary"],
        "data_coverage": detail["data_coverage"],
        "confidence": detail["confidence"],
        "assumptions": detail.get("assumptions", {}),
    }


# ---------------------------------------------------------------- 评审 / 测算 / 验证
def set_status(session: Session, opportunity_id: int, status: str) -> Opportunity | None:
    if status not in Opportunity.STATUSES:
        return None
    opp = session.get(Opportunity, opportunity_id)
    if opp is None:
        return None
    opp.status = status
    opp.reviewed_at = datetime.now(timezone.utc)
    session.commit()
    return opp


def evaluate(session: Session, opportunity_id: int, assumptions: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """§5.8「商业测算可以修改假设」：合并人工假设 → 重算测算与盈利分项 → 总分。"""
    opp = session.get(Opportunity, opportunity_id)
    if opp is None:
        return None
    cfg = get_config()
    weights = {
        "demand": cfg.opportunity_weight_demand,
        "pain": cfg.opportunity_weight_pain,
        "competition": cfg.opportunity_weight_competition,
        "price_space": cfg.opportunity_weight_price_space,
        "trend": cfg.opportunity_weight_trend,
        "profitability": cfg.opportunity_weight_profitability,
    }
    merged = {**_safe_json(opp.assumptions, {}), **(assumptions or {})}
    econ = po.economics(merged)
    opp.assumptions = json.dumps(merged, ensure_ascii=False)
    opp.economics = json.dumps(econ, ensure_ascii=False)
    opp.profitability_score = po.profitability_score((econ.get("outputs") or {}).get("gross_margin"))

    total, meta = po.total_score({
        "demand": opp.market_demand_score,
        "pain": opp.pain_point_score,
        "competition": opp.competition_score,
        "price_space": opp.price_space_score,
        "trend": opp.trend_score,
        "profitability": opp.profitability_score,
    }, weights)
    opp.total_score = total
    opp.data_coverage = meta["coverage"]
    opp.missing_data = json.dumps([po.COMPONENT_CN.get(m, m) for m in meta["missing"]], ensure_ascii=False)
    opp.confidence = po.confidence_from(meta["coverage"], opp.evidence_count)
    opp.updated_at = datetime.now(timezone.utc)
    session.commit()
    out = opp.as_dict()
    out["economics"] = econ
    out["missing_data"] = _safe_json(opp.missing_data, [])
    out["assumptions"] = merged
    return out


def add_experiment(
    session: Session,
    opportunity_id: int,
    *,
    hypothesis: str,
    metric: str,
    target_value: float | None = None,
    notes: str = "",
) -> OpportunityExperiment | None:
    if session.get(Opportunity, opportunity_id) is None:
        return None
    exp = OpportunityExperiment(
        opportunity_id=opportunity_id, hypothesis=hypothesis, metric=metric,
        target_value=target_value, notes=notes,
    )
    session.add(exp)
    session.commit()
    return exp


def finish_experiment(
    session: Session, experiment_id: int, *, actual_value: float | None, result: str, notes: str | None = None
) -> OpportunityExperiment | None:
    exp = session.get(OpportunityExperiment, experiment_id)
    if exp is None:
        return None
    exp.actual_value = actual_value
    exp.result = result
    exp.ended_at = datetime.now(timezone.utc)
    if notes is not None:
        exp.notes = notes
    session.commit()
    return exp


def experiments_payload(session: Session, opportunity_id: int) -> dict[str, Any]:
    rows = session.scalars(
        select(OpportunityExperiment).where(OpportunityExperiment.opportunity_id == opportunity_id)
        .order_by(OpportunityExperiment.started_at.desc())
    ).all()
    return {"count": len(rows), "items": [r.as_dict() for r in rows]}


def _safe_json(raw: str | None, default: Any) -> Any:
    try:
        return json.loads(raw) if raw else default
    except json.JSONDecodeError:
        return default
