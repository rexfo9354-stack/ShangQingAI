"""工作流 checkpoint 与人工审批接口（Phase 4 · V2.0 §8）。

POST /api/workflows/runs                       启动工作流（默认停在待审批）
POST /api/workflows/opportunities/generate     机会生成工作流（可 require_approval=false 直通）
POST /api/workflows/events/{event_id}/triage   竞品事件处置工作流
POST /api/workflows/voc/analyze                 VOC 批量分析工作流（审批后才执行）
POST /api/workflows/connectors/{platform}/sync Connector 采集工作流（审批后才执行采集写库）
GET  /api/workflows/runs                       审批队列 / 运行记录
GET  /api/workflows/runs/{run_id}              运行详情（含步骤审计）
POST /api/workflows/runs/{run_id}/approve      审批通过 → 续跑写入
POST /api/workflows/runs/{run_id}/reject       驳回 → 不写业务数据
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.workflow import WorkflowRun
from app.services import workflow as wf_svc

router = APIRouter()


class RunIn(BaseModel):
    workflow: str
    params: dict[str, Any] = {}
    require_approval: bool | None = None
    actor: str = ""
    subject_type: str = ""
    subject_id: int | None = None


class DecisionIn(BaseModel):
    actor: str = ""
    note: str = ""


@router.get("/workflows")
def list_workflows():
    return {"workflows": wf_svc.WORKFLOWS}


@router.post("/workflows/runs")
def start_run(body: RunIn, db: Session = Depends(get_db)):
    try:
        return wf_svc.start_run(
            db, body.workflow,
            params=body.params, require_approval=body.require_approval,
            actor=body.actor, subject_type=body.subject_type, subject_id=body.subject_id,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/workflows/opportunities/generate")
def generate_opportunities(
    competitor_id: int | None = None,
    min_category_products: int | None = None,
    require_approval: bool | None = None,
    db: Session = Depends(get_db),
):
    """机会生成工作流：准备阶段只读，审批通过后才落库。"""
    return wf_svc.start_run(
        db, wf_svc.WORKFLOW_OPPORTUNITY,
        params={"competitor_id": competitor_id, "min_category_products": min_category_products},
        require_approval=require_approval,
        subject_type="competitor" if competitor_id is not None else "all",
        subject_id=competitor_id,
    )


@router.post("/workflows/events/{event_id}/triage")
def triage_event(event_id: int, require_approval: bool | None = None, actor: str = "", db: Session = Depends(get_db)):
    """竞品事件处置工作流：审批通过 → 事件确认；驳回 → 事件忽略。"""
    return wf_svc.start_run(
        db, wf_svc.WORKFLOW_EVENT_TRIAGE,
        params={"event_id": event_id}, require_approval=require_approval, actor=actor,
        subject_type="competitor_event", subject_id=event_id,
    )


@router.post("/workflows/voc/analyze")
def analyze_voc(
    competitor_id: int | None = None,
    limit: int | None = None,
    require_approval: bool | None = None,
    db: Session = Depends(get_db),
):
    """VOC 批量分析工作流：准备阶段只统计待分析量，审批通过后才执行分析。"""
    return wf_svc.start_run(
        db, wf_svc.WORKFLOW_VOC_ANALYSIS,
        params={"competitor_id": competitor_id, "limit": limit},
        require_approval=require_approval,
        subject_type="competitor" if competitor_id is not None else "all",
        subject_id=competitor_id,
    )


@router.post("/workflows/connectors/{platform}/sync")
def sync_connector(
    platform: str,
    store_id: int | None = None,
    max_products: int | None = None,
    require_approval: bool | None = None,
    actor: str = "",
    db: Session = Depends(get_db),
):
    """Connector 采集工作流：准备阶段只读列出目标店铺，审批通过后才执行采集写库。"""
    return wf_svc.start_run(
        db, wf_svc.WORKFLOW_CONNECTOR_SYNC,
        params={"platform": platform, "store_id": store_id, "max_products": max_products},
        require_approval=require_approval, actor=actor,
        subject_type="store" if store_id is not None else "connector",
        subject_id=store_id,
    )


@router.get("/workflows/runs")
def list_runs(
    status: str | None = None, workflow: str | None = None, limit: int = 50, db: Session = Depends(get_db)
):
    return wf_svc.runs_payload(db, status=status, workflow=workflow, limit=limit)


@router.get("/workflows/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(WorkflowRun, run_id)
    if run is None:
        raise HTTPException(404, "工作流运行不存在")
    return wf_svc.run_detail(db, run)


@router.post("/workflows/runs/{run_id}/approve")
def approve_run(run_id: int, body: DecisionIn, db: Session = Depends(get_db)):
    out = wf_svc.approve(db, run_id, actor=body.actor, note=body.note)
    if out is None:
        raise HTTPException(409, "仅 pending_approval 状态的运行可审批")
    return out


@router.post("/workflows/runs/{run_id}/reject")
def reject_run(run_id: int, body: DecisionIn, db: Session = Depends(get_db)):
    out = wf_svc.reject(db, run_id, actor=body.actor, note=body.note)
    if out is None:
        raise HTTPException(409, "仅 pending_approval 状态的运行可审批")
    return out
