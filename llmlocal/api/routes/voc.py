"""VOC 主题中心 / 痛点中心 / 需求候选接口（Phase 2 · V2.0 §11 Phase 2 交付物）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import voc as voc_svc

router = APIRouter()


@router.get("/voc/centers")
def voc_centers(competitor_id: int | None = None, db: Session = Depends(get_db)):
    """主题中心 + 痛点中心（一次返回：一级/二级主题分布、TOP 痛点、月度趋势）。"""
    return voc_svc.voc_centers(db, competitor_id=competitor_id)


@router.get("/voc/provenance")
def voc_provenance(competitor_id: int | None = None, db: Session = Depends(get_db)):
    """溯源体检：未分析量 + 已分析行 analysis_source/confidence/analyzed_at/llm_model 缺口。"""
    return voc_svc.provenance_stats(db, competitor_id=competitor_id)


@router.post("/voc/provenance/backfill")
def voc_provenance_backfill(competitor_id: int | None = None, db: Session = Depends(get_db)):
    """存量已分析行确定性回填溯源字段（不重跑 LLM，标记 legacy）。"""
    return voc_svc.backfill_analysis_provenance(db, competitor_id=competitor_id)


@router.post("/voc/analyze-pending")
def voc_analyze_pending(
    limit: int | None = None,
    competitor_id: int | None = None,
    product_id: int | None = None,
    re_analyze: bool = False,
    db: Session = Depends(get_db),
):
    """分析未分析评论（断点续跑；limit 控制单批上限，离线降级为 rules_fallback）。"""
    return voc_svc.analyze_pending_reviews(
        db, limit=limit, competitor_id=competitor_id, product_id=product_id, re_analyze=re_analyze
    )


@router.post("/demand-candidates/rationale")
def generate_demand_rationales_batch(
    competitor_id: int | None = None,
    force: bool = False,
    limit: int = 10,
    db: Session = Depends(get_db),
):
    """批量补需求解释（只解释不改分；默认只补空 rationale）。"""
    return voc_svc.generate_demand_rationales(db, competitor_id=competitor_id, force=force, limit=limit)


@router.post("/demand-candidates/generate")
def generate_demand_candidates(competitor_id: int | None = None, db: Session = Depends(get_db)):
    """主题与痛点聚合 → 需求候选生成/更新（幂等，可重复执行）。"""
    return voc_svc.generate_demand_candidates(db, competitor_id=competitor_id)


@router.get("/demand-candidates")
def list_demand_candidates(
    competitor_id: int | None = None,
    status: str | None = None,
    category: str | None = None,
    min_score: float | None = None,
    max_score: float | None = None,
    q: str | None = None,
    sort: str = "score",
    order: str = "desc",
    db: Session = Depends(get_db),
):
    """需求候选列表（默认按 demand_score 降序；支持细粒度筛选与分面计数）。"""
    return voc_svc.demand_candidates_payload(
        db,
        competitor_id=competitor_id,
        status=status,
        category=category,
        min_score=min_score,
        max_score=max_score,
        q=q,
        sort=sort,
        order=order,
    )


@router.get("/demand-candidates/{candidate_id}")
def demand_candidate_detail(candidate_id: int, db: Session = Depends(get_db)):
    """需求详情（可追溯到原始评论证据，§4.8 验收）。"""
    detail = voc_svc.demand_candidate_detail(db, candidate_id)
    if detail is None:
        raise HTTPException(404, "需求候选不存在")
    return detail


@router.post("/demand-candidates/{candidate_id}/rationale")
def generate_demand_rationale(candidate_id: int, force: bool = False, db: Session = Depends(get_db)):
    """生成/刷新单个需求解释（只解释不改分）。"""
    out = voc_svc.generate_demand_rationale(db, candidate_id, force=force)
    if out is None:
        raise HTTPException(404, "需求候选不存在")
    return out


@router.post("/demand-candidates/{candidate_id}/confirm")
def confirm_demand(candidate_id: int, db: Session = Depends(get_db)):
    cand = voc_svc.set_demand_status(db, candidate_id, "confirmed")
    if cand is None:
        raise HTTPException(404, "需求候选不存在")
    return cand.as_dict()


@router.post("/demand-candidates/{candidate_id}/reject")
def reject_demand(candidate_id: int, db: Session = Depends(get_db)):
    cand = voc_svc.set_demand_status(db, candidate_id, "rejected")
    if cand is None:
        raise HTTPException(404, "需求候选不存在")
    return cand.as_dict()


@router.post("/demand-candidates/{candidate_id}/archive")
def archive_demand(candidate_id: int, db: Session = Depends(get_db)):
    cand = voc_svc.set_demand_status(db, candidate_id, "archived")
    if cand is None:
        raise HTTPException(404, "需求候选不存在")
    return cand.as_dict()
