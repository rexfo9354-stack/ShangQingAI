"""商业机会中心接口（Phase 3 · V2.0 §10.1 商业机会 / §5）。

GET  /api/opportunities               机会列表（按总分降序）
POST /api/opportunities/generate      多源信号 → 机会候选（幂等，可重复执行）
GET  /api/opportunities/{id}          机会详情（评分 + 证据可回溯）
GET  /api/opportunities/{id}/evidence 机会证据（统一 Evidence Service）
GET  /api/opportunities/{id}/report   机会报告（§5.7 12 段）
POST /api/opportunities/{id}/evaluate 修改测算假设并重算（§5.8）
POST /api/opportunities/{id}/review   人工评审状态流转（§5.8）
GET  /api/opportunities/{id}/experiments      验证实验列表
POST /api/opportunities/{id}/experiments      新建验证实验
POST /api/experiments/{exp_id}/finish         回填实验结果
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.opportunity import Opportunity
from app.services import opportunity as opp_svc

router = APIRouter()


class EvaluateIn(BaseModel):
    """§5.6 测算假设（缺省沿用上次假设；售价默认取类目中位价）。"""

    expected_units: float | None = None
    selling_price: float | None = None
    unit_cost_ratio: float | None = Field(default=None, ge=0, le=1)
    fulfillment_per_unit: float | None = None
    platform_fee_pct: float | None = Field(default=None, ge=0, le=1)
    ad_cost_per_unit: float | None = None
    other_fixed_cost: float | None = None


class ReviewIn(BaseModel):
    status: str


class ExperimentIn(BaseModel):
    hypothesis: str = ""
    metric: str = ""
    target_value: float | None = None
    notes: str = ""


class ExperimentFinishIn(BaseModel):
    actual_value: float | None = None
    result: str = "inconclusive"  # passed / failed / inconclusive
    notes: str | None = None


@router.get("/opportunities")
def list_opportunities(
    status: str | None = None,
    category: str | None = None,
    min_score: float | None = None,
    min_confidence: float | None = None,
    q: str | None = None,
    sort: str = "score",
    order: str = "desc",
    db: Session = Depends(get_db),
):
    return opp_svc.opportunities_payload(
        db,
        status=status,
        category=category,
        min_score=min_score,
        min_confidence=min_confidence,
        q=q,
        sort=sort,
        order=order,
    )


@router.post("/opportunities/generate")
def generate_opportunities(competitor_id: int | None = None, db: Session = Depends(get_db)):
    """类目供给 + VOC 需求候选 → 机会候选（幂等 upsert）。"""
    return opp_svc.discover_opportunities(db, competitor_id=competitor_id)


@router.get("/opportunities/{opportunity_id}")
def opportunity_detail(opportunity_id: int, db: Session = Depends(get_db)):
    detail = opp_svc.opportunity_detail(db, opportunity_id)
    if detail is None:
        raise HTTPException(404, "机会不存在")
    return detail


@router.get("/opportunities/{opportunity_id}/evidence")
def opportunity_evidence(opportunity_id: int, limit: int = 60, db: Session = Depends(get_db)):
    detail = opp_svc.opportunity_detail(db, opportunity_id, evidence_limit=max(1, min(200, limit)))
    if detail is None:
        raise HTTPException(404, "机会不存在")
    return {
        "opportunity_id": opportunity_id,
        "count": len(detail["evidence"]),
        "summary": detail["evidence_summary"],
        "items": detail["evidence"],
    }


@router.get("/opportunities/{opportunity_id}/report")
def opportunity_report(opportunity_id: int, db: Session = Depends(get_db)):
    report = opp_svc.opportunity_report(db, opportunity_id)
    if report is None:
        raise HTTPException(404, "机会不存在")
    return report


@router.post("/opportunities/{opportunity_id}/evaluate")
def evaluate_opportunity(opportunity_id: int, payload: EvaluateIn, db: Session = Depends(get_db)):
    """修改测算假设并重算（§5.8）；只接受显式传入的字段。"""
    assumptions: dict[str, Any] = {
        k: v for k, v in payload.model_dump().items() if v is not None
    }
    out = opp_svc.evaluate(db, opportunity_id, assumptions)
    if out is None:
        raise HTTPException(404, "机会不存在")
    return out


@router.post("/opportunities/{opportunity_id}/review")
def review_opportunity(opportunity_id: int, payload: ReviewIn, db: Session = Depends(get_db)):
    if payload.status not in Opportunity.STATUSES:
        raise HTTPException(400, f"status 必须是 {Opportunity.STATUSES} 之一")
    opp = opp_svc.set_status(db, opportunity_id, payload.status)
    if opp is None:
        raise HTTPException(404, "机会不存在")
    return opp.as_dict()


@router.get("/opportunities/{opportunity_id}/experiments")
def list_experiments(opportunity_id: int, db: Session = Depends(get_db)):
    return opp_svc.experiments_payload(db, opportunity_id)


@router.post("/opportunities/{opportunity_id}/experiments")
def create_experiment(opportunity_id: int, payload: ExperimentIn, db: Session = Depends(get_db)):
    exp = opp_svc.add_experiment(
        db, opportunity_id,
        hypothesis=payload.hypothesis, metric=payload.metric,
        target_value=payload.target_value, notes=payload.notes,
    )
    if exp is None:
        raise HTTPException(404, "机会不存在")
    return exp.as_dict()


@router.post("/experiments/{experiment_id}/finish")
def finish_experiment(experiment_id: int, payload: ExperimentFinishIn, db: Session = Depends(get_db)):
    if payload.result not in ("passed", "failed", "inconclusive"):
        raise HTTPException(400, "result 必须是 passed / failed / inconclusive")
    exp = opp_svc.finish_experiment(
        db, experiment_id,
        actual_value=payload.actual_value, result=payload.result, notes=payload.notes,
    )
    if exp is None:
        raise HTTPException(404, "验证实验不存在")
    return exp.as_dict()
