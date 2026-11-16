"""工作流 checkpoint + 人工审批（Phase 4 · V2.0 §8）。

最小改造：只在最痛链路插入 checkpoint，不重写 Agent / 采集链路：
- opportunity_generation：准备阶段只读预计算（preview_opportunities），
  审批通过才 persist_opportunities 落库（reject 丢弃）；
- competitor_event_triage：准备阶段只读构造事件预览，审批通过才确认事件
  （acknowledged），驳回则标记 ignored；
- voc_batch_analysis：准备阶段只统计待分析量，审批通过才执行分析；
- connector_sync：准备阶段只读列出目标店铺与连接器状态，审批通过才执行采集写库
  （Phase 5–8 Connector 链路）。
报告生成链路不走本服务：由 LangGraph interrupt 实现（app/agents/graph.py
run_analysis(require_approval=True) + resume_analysis），测试见
test_rag_graph_tools.py。

默认行为：WORKFLOW_APPROVAL_ENABLED=true 时进入 pending_approval；传
require_approval=false 可直接直通（旧接口 /api/opportunities/generate 不经过本服务，
保持原行为）。
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import get_config
from app.models.competitor import Competitor, Store
from app.models.event import Alert, CompetitorEvent
from app.models.product import Product
from app.models.review import Review
from app.models.workflow import WorkflowRun, WorkflowStep
from app.services import opportunity as opp_svc
from app.services import voc as voc_svc

log = logging.getLogger(__name__)

WORKFLOW_OPPORTUNITY = "opportunity_generation"
WORKFLOW_EVENT_TRIAGE = "competitor_event_triage"
WORKFLOW_VOC_ANALYSIS = "voc_batch_analysis"
WORKFLOW_CONNECTOR_SYNC = "connector_sync"
WORKFLOWS = {
    WORKFLOW_OPPORTUNITY: "机会生成（多源信号 → 机会候选，落库前审批）",
    WORKFLOW_EVENT_TRIAGE: "竞品事件处置（事件 → 确认/忽略，处置前审批）",
    WORKFLOW_VOC_ANALYSIS: "VOC 批量分析（待分析评论 → 主题/痛点，执行前审批）",
    WORKFLOW_CONNECTOR_SYNC: "Connector 采集（目标店铺 → 商品落库，执行前审批）",
}

# 统一重试策略（§6.3 #4）：按错误类型区分可用重试次数，业务规则错误不重试
_RETRY_LIMITS = {
    "network": 3,
    "rate_limit": 2,
    "model_timeout": 2,
    "json_parse": 1,
    "database": 2,
    "business": 0,
}
_RETRYABLE = {"network", "rate_limit", "model_timeout", "json_parse", "database"}

_SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def _step(session: Session, run: WorkflowRun, step: str, status: str, summary: str) -> WorkflowStep:
    row = WorkflowStep(run_id=run.id, step=step, status=status, summary=summary)
    session.add(row)
    return row


# ---------------------------------------------------------------- 统一重试 / 质量门
def classify_error(exc: BaseException) -> str:
    """错误分类（§6.3 #4）：网络 / 限流 / 模型超时 / JSON / 数据库 / 业务规则。"""
    msg = str(exc).lower()
    if isinstance(exc, json.JSONDecodeError):
        return "json_parse"
    if isinstance(exc, TimeoutError) or "timeout" in msg or "timed out" in msg:
        return "model_timeout"
    if "429" in msg or "rate limit" in msg or "too many requests" in msg or "throttl" in msg:
        return "rate_limit"
    if isinstance(exc, OperationalError) or "database is locked" in msg:
        return "database"
    if isinstance(exc, (ConnectionError, OSError)) or "connection" in msg or "network" in msg:
        return "network"
    return "business"


def _retry_attempts(category: str) -> int:
    cfg = get_config()
    limits = _RETRY_LIMITS.get(category, 0)
    if not limits:
        return 0
    return min(limits, max(0, cfg.workflow_max_retries))


def _call_with_retry(
    session: Session,
    run: WorkflowRun,
    step: str,
    fn,
    *,
    retry_attempts: int | None = None,
):
    """执行 fn，可重试错误按分类重试；每次重试写一条 step=retry 审计。"""
    cfg = get_config()
    attempt = 0
    while True:
        try:
            return fn()
        except Exception as exc:
            category = classify_error(exc)
            limit = _retry_attempts(category) if retry_attempts is None else max(0, retry_attempts)
            if category not in _RETRYABLE or attempt >= limit:
                raise
            attempt += 1
            delay = cfg.workflow_retry_backoff_seconds * attempt
            _step(
                session, run, f"{step}_retry", "retry",
                f"{category} 错误，第 {attempt}/{limit} 次重试：{str(exc)[:160]}",
            )
            session.flush()
            log.warning("工作流 #%s %s 重试 %s/%s（%s）：%s", run.id, step, attempt, limit, category, exc)
            if delay > 0:
                time.sleep(delay)


def _quality_gate(workflow: str, preview: dict[str, Any]) -> dict[str, Any]:
    """证据质量门（§6.2）：证据充分 → apply；不足 → supplement_data（不落库）。"""
    cfg = get_config()
    if workflow == WORKFLOW_OPPORTUNITY:
        items = preview.get("items") or []
        if not items or int(preview.get("candidates") or 0) <= 0:
            return {
                "ok": False, "route": "supplement_data",
                "reason": preview.get("reason") or "没有可用机会候选，需补充商品/评论数据",
                "candidates": 0, "coverage": 0.0, "evidence_count": 0,
            }
        coverages = [
            float(i.get("review_coverage") if i.get("review_coverage") is not None else (i.get("data_coverage") or 0.0))
            for i in items
        ]
        evidence = [int(i.get("evidence_count") or 0) for i in items]
        coverage = sum(coverages) / len(coverages)
        min_evidence = min(evidence)
        ok = coverage >= cfg.workflow_min_evidence_coverage and min_evidence >= cfg.workflow_min_evidence_count
        reason = (
            f"证据充分（平均覆盖率 {coverage:.2f}，最少证据 {min_evidence} 条）"
            if ok else
            f"证据不足（平均覆盖率 {coverage:.2f} < {cfg.workflow_min_evidence_coverage}，"
            f"或最少证据 {min_evidence} < {cfg.workflow_min_evidence_count}），需补充数据"
        )
        return {
            "ok": ok, "route": "apply" if ok else "supplement_data", "reason": reason,
            "candidates": len(items), "coverage": round(coverage, 3), "evidence_count": min_evidence,
            "thresholds": {
                "coverage": cfg.workflow_min_evidence_coverage,
                "evidence_count": cfg.workflow_min_evidence_count,
            },
        }

    if workflow == WORKFLOW_VOC_ANALYSIS:
        pending = int(preview.get("pending") or 0)
        ok = pending > 0
        return {
            "ok": ok, "route": "apply" if ok else "supplement_data",
            "reason": f"待分析评论 {pending} 条" if ok else "没有待分析评论，无需执行",
            "pending": pending,
        }

    if workflow == WORKFLOW_CONNECTOR_SYNC:
        stores = preview.get("stores") or []
        ok = len(stores) > 0
        return {
            "ok": ok, "route": "apply" if ok else "supplement_data",
            "reason": (
                f"待同步店铺 {len(stores)} 家"
                if ok else "该平台没有可同步的店铺，需先添加竞品/店铺"
            ),
            "stores": len(stores),
        }

    return {"ok": True, "route": "apply", "reason": "该链路不设证据质量门"}


def run_detail(session: Session, run: WorkflowRun) -> dict[str, Any]:
    out = run.as_dict()
    steps = session.scalars(
        select(WorkflowStep).where(WorkflowStep.run_id == run.id).order_by(WorkflowStep.id.asc())
    ).all()
    out["steps"] = [s.as_dict() for s in steps]
    return out


# ---------------------------------------------------------------- prepare（只读）
def _prepare_opportunity(session: Session, params: dict[str, Any]) -> tuple[dict[str, Any], str]:
    cfg = get_config()
    competitor_id = params.get("competitor_id")
    preview = opp_svc.preview_opportunities(
        session,
        competitor_id=int(competitor_id) if competitor_id is not None else None,
        min_category_products=params.get("min_category_products"),
    )
    items = preview["preview"][: cfg.workflow_max_preview_items]
    summary = (
        f"候选 {preview['candidates']} 个（类目+需求交叉；窗口 {preview['window_days']} 天，"
        f"类目最少 SKU {preview['min_category_products']}）"
    )
    payload = {
        "type": WORKFLOW_OPPORTUNITY,
        "summary": summary,
        "candidates": preview["candidates"],
        "items": items,
        "weights": preview["weights"],
        "window_days": preview["window_days"],
        "min_category_products": preview["min_category_products"],
        "reason": preview["reason"],
        "note": "审批通过后才写入机会表；驳回不会改变任何数据。",
    }
    return payload, summary


def _prepare_event(session: Session, params: dict[str, Any]) -> tuple[dict[str, Any], str]:
    event_id = params.get("event_id")
    if event_id is None:
        raise ValueError("缺少 event_id")
    event = session.get(CompetitorEvent, int(event_id))
    if event is None:
        raise ValueError(f"竞品事件 #{event_id} 不存在")

    competitor = session.get(Competitor, event.competitor_id)
    product = session.get(Product, event.product_id) if event.product_id else None
    pending_alerts = session.scalars(
        select(Alert).where(Alert.event_id == event.id, Alert.acknowledged_at.is_(None))
    ).all()
    rank = _SEVERITY_RANK.get(event.severity or "low", 1)
    suggested = "acknowledge" if rank >= 2 else "ignore"

    payload = {
        "type": WORKFLOW_EVENT_TRIAGE,
        "summary": f"事件#{event.id} {event.change_summary or event.event_type}（严重度 {event.severity}）",
        "event": event.as_dict(),
        "competitor": {
            "id": competitor.id if competitor else None,
            "name": competitor.name if competitor else "",
            "domain": competitor.domain if competitor else "",
        },
        "product": {
            "id": product.id if product else None,
            "title": product.title if product else "",
            "price": product.price if product else None,
        },
        "pending_alerts": len(pending_alerts),
        "suggested_action": suggested,
        "rationale": (
            f"严重度 {event.severity}（rank {rank}）："
            + ("建议确认并跟进价格/内容变化。" if suggested == "acknowledge" else "低影响变化，建议忽略。")
            + (f"关联未确认告警 {len(pending_alerts)} 条。" if pending_alerts else "")
        ),
    }
    return payload, payload["summary"]


def _prepare_voc_analysis(session: Session, params: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """VOC 批量分析准备：只读统计待分析量，审批通过后才调用分析 Agent。"""
    cfg = get_config()
    competitor_id = params.get("competitor_id")
    limit = params.get("limit") or cfg.voc_schedule_limit

    pending_q = select(Review).where(or_(Review.analyzed.is_(False), Review.analyzed.is_(None)))
    total_q = select(Review)
    if competitor_id is not None:
        pids = session.scalars(
            select(Product.id).where(
                Product.store_id.in_(select(Store.id).where(Store.competitor_id == int(competitor_id)))
            )
        ).all()
        scope = list(pids)
        pending_q = pending_q.where(Review.product_id.in_(scope) if scope else False)
        total_q = total_q.where(Review.product_id.in_(scope) if scope else False)

    pending = len(session.scalars(pending_q).all())
    total = len(session.scalars(total_q).all())
    summary = f"待分析评论 {pending}/{total} 条（本批最多 {limit} 条）"
    payload = {
        "type": WORKFLOW_VOC_ANALYSIS,
        "summary": summary,
        "pending": pending,
        "analyzed": total - pending,
        "total": total,
        "limit": int(limit),
        "competitor_id": competitor_id,
        "note": "审批通过后才执行 LLM/规则分析并写入评论字段；驳回不触发任何分析。",
    }
    return payload, summary


def _prepare_connector_sync(session: Session, params: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """Connector 采集准备（Phase 5–8）：只读列出目标店铺与连接器状态，审批通过才同步。"""
    from app.crawler.connectors import get_connector
    from app.services.connector_sync import PLATFORMS, stores_for_platform

    platform = str(params.get("platform") or "").strip().lower()
    if platform not in PLATFORMS:
        raise ValueError(f"未知平台 {platform or '(空)'}，可选 {list(PLATFORMS)}")
    connector = get_connector(platform)
    if not connector.enabled:
        raise ValueError(f"{connector.label} 连接器未启用（CONNECTOR_{platform.upper()}_ENABLED=false）")

    max_products = max(0, int(params.get("max_products") or 0))
    store_id = params.get("store_id")
    if store_id is not None:
        store = session.get(Store, int(store_id))
        if store is None:
            raise ValueError(f"店铺 #{store_id} 不存在")
        stores = [store]
    else:
        stores = stores_for_platform(session, platform)

    rows = [
        {
            "store_id": s.id,
            "url": s.url,
            "competitor": s.competitor.name if s.competitor else "",
            "last_crawl_at": s.last_crawl_at.isoformat() if s.last_crawl_at else None,
            "product_count": len(s.products),
        }
        for s in stores
    ]
    summary = f"平台 {platform}：{len(rows)} 家店铺待同步（max_products={max_products or '不限'}）"
    payload = {
        "type": WORKFLOW_CONNECTOR_SYNC,
        "summary": summary,
        "platform": platform,
        "connector": connector.label,
        "max_products": max_products,
        "store_id": store_id,
        "stores": rows,
        "note": "审批通过后才执行采集写库；驳回不发起任何网络请求与写入。",
    }
    return payload, summary


_PREPARE = {
    WORKFLOW_OPPORTUNITY: _prepare_opportunity,
    WORKFLOW_EVENT_TRIAGE: _prepare_event,
    WORKFLOW_VOC_ANALYSIS: _prepare_voc_analysis,
    WORKFLOW_CONNECTOR_SYNC: _prepare_connector_sync,
}


def _apply(session: Session, workflow: str, params: dict[str, Any], preview: dict[str, Any]) -> dict[str, Any]:
    """审批通过后的写入步骤（幂等：机会 upsert / 事件状态幂等 set）。"""
    if workflow == WORKFLOW_OPPORTUNITY:
        competitor_id = params.get("competitor_id")
        return opp_svc.discover_opportunities(
            session,
            competitor_id=int(competitor_id) if competitor_id is not None else None,
            min_category_products=params.get("min_category_products"),
        )

    if workflow == WORKFLOW_VOC_ANALYSIS:
        competitor_id = params.get("competitor_id")
        out = voc_svc.analyze_pending_reviews(
            session,
            limit=int(params.get("limit") or preview.get("limit") or get_config().voc_schedule_limit),
            competitor_id=int(competitor_id) if competitor_id is not None else None,
        )
        return out

    if workflow == WORKFLOW_CONNECTOR_SYNC:
        from app.services.connector_sync import sync_platform, sync_store

        platform = str(params.get("platform") or "").strip().lower()
        max_products = max(0, int(params.get("max_products") or 0))
        store_id = params.get("store_id")
        if store_id is not None:
            store = session.get(Store, int(store_id))
            if store is None:
                raise ValueError(f"店铺 #{store_id} 不存在")
            return sync_store(session, store, platform, max_products=max_products)
        return sync_platform(session, platform, max_products=max_products)

    event_id = int(params.get("event_id"))
    event = session.get(CompetitorEvent, event_id)
    if event is None:
        raise ValueError(f"竞品事件 #{event_id} 不存在")
    event.status = "acknowledged"
    now = _now()
    for alert in session.scalars(
        select(Alert).where(Alert.event_id == event.id, Alert.acknowledged_at.is_(None))
    ).all():
        alert.acknowledged_at = now
    session.commit()
    return {"event_id": event.id, "status": event.status}


# ---------------------------------------------------------------- 运行 / 审批
def start_run(
    session: Session,
    workflow: str,
    *,
    params: dict[str, Any] | None = None,
    require_approval: bool | None = None,
    actor: str = "",
    subject_type: str = "",
    subject_id: int | None = None,
) -> dict[str, Any]:
    if workflow not in WORKFLOWS:
        raise ValueError(f"未知工作流 {workflow}，可选 {list(WORKFLOWS)}")
    cfg = get_config()
    need_approval = cfg.workflow_approval_enabled if require_approval is None else bool(require_approval)
    params = params or {}
    now = _now()

    run = WorkflowRun(
        workflow=workflow,
        subject_type=subject_type,
        subject_id=subject_id,
        params=_json(params),
        status="pending_approval" if need_approval else "completed",
        current_step="prepare",
        actor=actor,
        created_at=now,
        updated_at=now,
    )
    session.add(run)
    session.flush()

    try:
        preview, summary = _call_with_retry(
            session, run, "prepare", lambda: _PREPARE[workflow](session, params)
        )
    except Exception as exc:  # 准备阶段失败：留档失败原因，不写业务数据
        run.status = "failed"
        run.current_step = "prepare"
        run.result = _json({"error": str(exc), "error_type": classify_error(exc)})
        _step(session, run, "prepare", "failed", f"准备失败（{classify_error(exc)}）：{exc}")
        session.commit()
        log.warning("工作流 %s 准备失败：%s", workflow, exc)
        return run_detail(session, run)

    # Conditional Edges：证据质量决定「落库执行」还是「补充数据」
    gate = _quality_gate(workflow, preview)
    preview["quality"] = gate
    preview["route"] = gate["route"]
    run.preview = _json(preview)
    _step(session, run, "prepare", "done", summary)

    if not gate["ok"]:
        _step(session, run, f"quality_gate:{gate['route']}", "failed", gate["reason"])
        run.status = "failed"
        run.current_step = "quality_gate"
        run.result = _json({"error": gate["reason"], "route": gate["route"], "quality": gate})
        run.updated_at = _now()
        session.commit()
        log.info("工作流 %s 证据质量门拦截：%s", workflow, gate["reason"])
        return run_detail(session, run)

    if need_approval:
        _step(session, run, "approval", "pending_approval", "等待人工审批（prepare 只读，未写库）")
        run.current_step = "approval"
        run.updated_at = _now()
        session.commit()
        return run_detail(session, run)

    try:
        out = _call_with_retry(
            session, run, "apply", lambda: _apply(session, workflow, params, preview)
        )
    except Exception as exc:
        run.status = "failed"
        run.current_step = "apply"
        run.result = _json({"error": str(exc), "error_type": classify_error(exc)})
        _step(session, run, "apply", "failed", f"直通执行失败（{classify_error(exc)}）：{exc}")
        session.commit()
        log.warning("工作流 %s 直通执行失败：%s", workflow, exc)
        return run_detail(session, run)

    run.result = _json(out)
    run.current_step = "done"
    run.status = "completed"
    run.decided_at = _now()
    _step(session, run, "apply", "done", "无需审批直通执行")
    session.commit()
    return run_detail(session, run)


def _pending_approval_step(session: Session, run_id: int) -> WorkflowStep | None:
    return session.scalars(
        select(WorkflowStep).where(
            WorkflowStep.run_id == run_id,
            WorkflowStep.step == "approval",
            WorkflowStep.status == "pending_approval",
        )
    ).first()


def _pending_run(session: Session, run_id: int) -> WorkflowRun | None:
    run = session.get(WorkflowRun, run_id)
    if run is None or run.status != "pending_approval":
        return None
    return run


def approve(session: Session, run_id: int, *, actor: str = "", note: str = "") -> dict[str, Any] | None:
    """人工审批通过 → 按当前数据续跑 apply；非 pending 状态返回 None（幂等保护）。"""
    run = _pending_run(session, run_id)
    if run is None:
        return None
    now = _now()
    params = run.as_dict()["params"]
    preview = run.as_dict()["preview"]
    run.actor = actor or run.actor
    run.note = note or run.note
    run.decided_at = now
    approval_step = _pending_approval_step(session, run.id)
    try:
        out = _call_with_retry(
            session, run, "apply", lambda: _apply(session, run.workflow, params, preview)
        )
    except Exception as exc:
        run.status = "failed"
        run.result = _json({"error": str(exc), "error_type": classify_error(exc)})
        if approval_step is not None:
            approval_step.status = "approved"
            approval_step.decided_at = now
        session.add(WorkflowStep(
            run_id=run.id, step="apply", status="failed",
            summary=f"执行失败（{classify_error(exc)}）：{exc}", decided_at=now,
        ))
        session.commit()
        log.warning("工作流 #%s 审批通过但执行失败：%s", run.id, exc)
        return run_detail(session, run)

    run.result = _json(out)
    run.status = "completed"
    run.current_step = "done"
    if approval_step is not None:
        approval_step.status = "approved"
        approval_step.summary = f"通过：{actor or '人工'}（apply 已执行）"
        approval_step.decided_at = now
    session.add(WorkflowStep(run_id=run.id, step="apply", status="done", summary=f"已执行：{json.dumps(out, ensure_ascii=False)[:200]}", decided_at=now))
    session.commit()
    return run_detail(session, run)


def reject(session: Session, run_id: int, *, actor: str = "", note: str = "") -> dict[str, Any] | None:
    """人工驳回 → 不写业务数据，事件类工作流标记 ignored。"""
    run = _pending_run(session, run_id)
    if run is None:
        return None
    now = _now()
    params = run.as_dict()["params"]
    run.actor = actor or run.actor
    run.note = note or run.note
    run.status = "rejected"
    run.current_step = "approval"
    run.decided_at = now

    if run.workflow == WORKFLOW_EVENT_TRIAGE and params.get("event_id") is not None:
        event = session.get(CompetitorEvent, int(params["event_id"]))
        if event is not None:
            event.status = "ignored"

    run.result = _json({"rejected": True, "note": note})
    approval_step = _pending_approval_step(session, run.id)
    if approval_step is None:
        session.add(WorkflowStep(run_id=run.id, step="approval", status="rejected", summary=f"驳回：{actor or '人工'}", decided_at=now))
    else:
        approval_step.status = "rejected"
        approval_step.summary = f"驳回：{actor or '人工'} {note}".strip()
        approval_step.decided_at = now
    session.commit()
    return run_detail(session, run)


def runs_payload(session: Session, *, status: str | None = None, workflow: str | None = None, limit: int = 50) -> dict[str, Any]:
    stmt = select(WorkflowRun).order_by(WorkflowRun.id.desc()).limit(max(1, min(limit, 200)))
    if status:
        stmt = stmt.where(WorkflowRun.status == status)
    if workflow:
        stmt = stmt.where(WorkflowRun.workflow == workflow)
    rows = session.scalars(stmt).all()
    return {
        "count": len(rows),
        "items": [r.as_dict() for r in rows],
        "workflows": WORKFLOWS,
    }
