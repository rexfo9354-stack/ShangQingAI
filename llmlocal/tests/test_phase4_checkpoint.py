"""Phase 4 工作流 checkpoint + 人工审批（V2.0 §8 验收）：

- 准备阶段只读：pending 期间不产生任何业务写入；
- 审批通过才续跑落库（机会幂等 upsert / 事件确认）；
- 驳回不写业务数据（事件标记 ignored）；
- 直通模式（require_approval=false）保持原有行为；
- 非 pending 状态不可重复审批（幂等保护），步骤审计可回溯。
"""

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import all_models  # noqa: F401  触发模型注册
from app.models.competitor import Competitor, Store
from app.models.event import Alert, CompetitorEvent
from app.models.opportunity import Opportunity
from app.models.product import Product
from app.models.review import Review
from app.models.workflow import WorkflowRun
from app.services import workflow as wf_svc

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    from app.db import Base

    Base.metadata.create_all(bind=engine)
    S = sessionmaker(bind=engine)
    s = S()
    yield s
    s.close()


def _seed(session, *, category="laser engraver", products=4, reviews_each=2):
    comp = Competitor(name="xtool", domain="xtool.com")
    session.add(comp)
    session.flush()
    store = Store(competitor_id=comp.id, url="https://xtool.com")
    session.add(store)
    session.flush()

    pids = []
    for i in range(products):
        p = Product(
            store_id=store.id, external_id=f"p{i}", handle=f"h{i}",
            title=f"Laser {i}", product_type=category,
            price=200 + i * 60, compare_at_price=(200 + i * 60) * 1.3, vendor="xtool",
        )
        session.add(p)
        session.flush()
        pids.append(p.id)
        for j in range(reviews_each):
            session.add(Review(
                product_id=p.id, external_id=f"r{i}-{j}", rating=2,
                content=f"laser tube dies after 3 months #{i}-{j}",
                analyzed=True, topic="durability", subtopic="laser tube", severity=4,
                pain_point="laser tube dies early", sentiment="negative", confidence=0.9,
                analysis_source="llm", review_date=NOW - timedelta(days=j * 5 + 3),
            ))
    session.commit()
    return comp, pids


def _seed_event(session):
    comp, pids = _seed(session, products=1, reviews_each=1)
    event = CompetitorEvent(
        competitor_id=comp.id, product_id=pids[0], event_type="PRICE_DOWN",
        old_value="260.00", new_value="200.00", change_pct=-23.1,
        change_summary="价格从 $260.00 降至 $200.00（-23.1%）",
        severity="high", status="open", detected_at=NOW,
    )
    session.add(event)
    session.flush()
    session.add(Alert(event_id=event.id, alert_level="high", title="降价", content="降价 23.1%"))
    session.commit()
    return comp, event


# ---------------------------------------------------------------------------
# 机会生成工作流
# ---------------------------------------------------------------------------

def test_prepare_is_read_only_and_waits_for_approval(session):
    _seed(session)
    run = wf_svc.start_run(session, wf_svc.WORKFLOW_OPPORTUNITY, require_approval=True)
    assert run["status"] == "pending_approval"
    # 准备阶段只读：不产生机会记录
    assert session.scalar(select(Opportunity)) is None
    assert run["preview"]["candidates"] >= 1
    assert run["preview"]["items"]
    assert [s["step"] for s in run["steps"]] == ["prepare", "approval"]
    assert run["steps"][-1]["status"] == "pending_approval"


def test_approve_persists_and_completes_with_audit_steps(session):
    _seed(session)
    run = wf_svc.start_run(
        session, wf_svc.WORKFLOW_OPPORTUNITY, require_approval=True, actor="start"
    )
    out = wf_svc.approve(session, run["id"], actor="reviewer", note="结论可信")
    assert out is not None and out["status"] == "completed"
    assert out["actor"] == "reviewer" and out["note"] == "结论可信"
    steps = [(s["step"], s["status"]) for s in out["steps"]]
    assert ("approval", "approved") in steps and ("apply", "done") in steps
    assert out["result"]["candidates"] >= 1
    assert session.scalar(select(Opportunity)) is not None


def test_reject_discards_and_cannot_be_approved_again(session):
    _seed(session)
    run = wf_svc.start_run(session, wf_svc.WORKFLOW_OPPORTUNITY, require_approval=True)
    out = wf_svc.reject(session, run["id"], actor="reviewer", note="证据不足")
    assert out is not None and out["status"] == "rejected"
    assert session.scalar(select(Opportunity)) is None
    assert wf_svc.approve(session, run["id"]) is None       # 幂等保护：非 pending 不可再审
    assert wf_svc.reject(session, run["id"]) is None


def test_direct_pass_when_approval_disabled(session):
    _seed(session)
    run = wf_svc.start_run(session, wf_svc.WORKFLOW_OPPORTUNITY, require_approval=False)
    assert run["status"] == "completed"
    assert run["result"]["created"] >= 1
    assert session.scalar(select(Opportunity)) is not None


def test_unknown_workflow_rejected(session):
    with pytest.raises(ValueError):
        wf_svc.start_run(session, "not_a_workflow")


# ---------------------------------------------------------------------------
# 竞品事件处置工作流
# ---------------------------------------------------------------------------

def test_event_triage_approve_acknowledges_event_and_alerts(session):
    _, event = _seed_event(session)
    run = wf_svc.start_run(
        session, wf_svc.WORKFLOW_EVENT_TRIAGE,
        params={"event_id": event.id}, require_approval=True,
    )
    assert run["status"] == "pending_approval"
    assert run["preview"]["suggested_action"] == "acknowledge"
    assert event.status == "open"                            # 准备阶段不改状态

    out = wf_svc.approve(session, run["id"], actor="ops")
    assert out["status"] == "completed"
    session.refresh(event)
    assert event.status == "acknowledged"
    alerts = session.scalars(select(Alert).where(Alert.event_id == event.id)).all()
    assert all(a.acknowledged_at is not None for a in alerts)


def test_event_triage_reject_marks_ignored(session):
    _, event = _seed_event(session)
    run = wf_svc.start_run(
        session, wf_svc.WORKFLOW_EVENT_TRIAGE,
        params={"event_id": event.id}, require_approval=True,
    )
    out = wf_svc.reject(session, run["id"], actor="ops", note="噪声")
    assert out["status"] == "rejected"
    session.refresh(event)
    assert event.status == "ignored"


def test_event_triage_missing_event_fails_without_crash(session):
    run = wf_svc.start_run(
        session, wf_svc.WORKFLOW_EVENT_TRIAGE, params={"event_id": 999}, require_approval=True,
    )
    assert run["status"] == "failed"
    assert "不存在" in run["result"]["error"]


# ---------------------------------------------------------------------------
# 审批队列
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Phase 4 增强：统一重试 / Conditional Edges / 证据质量门 / VOC 第三条链路
# ---------------------------------------------------------------------------

def test_classify_error_categories():
    from sqlalchemy.exc import OperationalError

    assert wf_svc.classify_error(TimeoutError("llm timeout")) == "model_timeout"
    assert wf_svc.classify_error(ConnectionError("connection reset")) == "network"
    assert wf_svc.classify_error(RuntimeError("HTTP 429 rate limited")) == "rate_limit"
    assert wf_svc.classify_error(json.JSONDecodeError("bad", "", 0)) == "json_parse"
    assert wf_svc.classify_error(OperationalError("stmt", {}, Exception("database is locked"))) == "database"
    assert wf_svc.classify_error(ValueError("业务规则不通过")) == "business"


def test_prepare_retries_transient_timeout_then_succeeds(session, monkeypatch):
    _seed(session)
    original = wf_svc._PREPARE[wf_svc.WORKFLOW_OPPORTUNITY]
    calls = {"n": 0}

    def flaky(session_, params):
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("model timeout")
        return original(session_, params)

    monkeypatch.setitem(wf_svc._PREPARE, wf_svc.WORKFLOW_OPPORTUNITY, flaky)
    run = wf_svc.start_run(session, wf_svc.WORKFLOW_OPPORTUNITY, require_approval=True)
    assert run["status"] == "pending_approval"
    assert calls["n"] == 2
    retry_steps = [s for s in run["steps"] if s["step"] == "prepare_retry"]
    assert len(retry_steps) == 1 and retry_steps[0]["status"] == "retry"
    assert "model_timeout" in retry_steps[0]["summary"]


def test_business_error_is_not_retried(session, monkeypatch):
    calls = {"n": 0}

    def broken(session_, params):
        calls["n"] += 1
        raise ValueError("缺少 event_id")

    monkeypatch.setitem(wf_svc._PREPARE, wf_svc.WORKFLOW_OPPORTUNITY, broken)
    run = wf_svc.start_run(session, wf_svc.WORKFLOW_OPPORTUNITY, require_approval=True)
    assert run["status"] == "failed"
    assert calls["n"] == 1
    assert run["result"]["error_type"] == "business"


def test_quality_gate_blocks_empty_candidates(session):
    run = wf_svc.start_run(session, wf_svc.WORKFLOW_OPPORTUNITY, require_approval=True)
    assert run["status"] == "failed"
    assert run["current_step"] == "quality_gate"
    assert run["preview"]["route"] == "supplement_data"
    assert run["preview"]["quality"]["ok"] is False
    assert any(s["step"].startswith("quality_gate:") and s["status"] == "failed" for s in run["steps"])
    assert session.scalar(select(Opportunity)) is None


def test_quality_gate_blocks_low_coverage(session):
    _, pids = _seed(session, products=2, reviews_each=1)
    # 追加 20 个无评论商品，把类目评论覆盖率压到阈值以下
    store_id = session.get(Product, pids[0]).store_id
    for i in range(20):
        session.add(Product(
            store_id=store_id, external_id=f"cold{i}", handle=f"cold{i}",
            title=f"Cold Product {i}", product_type="laser engraver", price=100,
        ))
    session.commit()

    run = wf_svc.start_run(session, wf_svc.WORKFLOW_OPPORTUNITY, require_approval=True)
    assert run["status"] == "failed"
    assert run["preview"]["quality"]["route"] == "supplement_data"
    assert "证据不足" in run["preview"]["quality"]["reason"]
    assert session.scalar(select(Opportunity)) is None


def test_voc_workflow_prepare_read_only_then_approve_runs_agent(session, monkeypatch):
    comp, pids = _seed(session, products=1, reviews_each=0)
    session.add(Review(
        product_id=pids[0], external_id="pending-1", rating=2,
        content="laser tube dies after 3 months", analyzed=False,
        review_date=NOW - timedelta(days=1),
    ))
    session.commit()

    calls = {"n": 0}

    def fake_run(session_, **kwargs):
        calls["n"] += 1
        assert kwargs.get("limit") == 5
        return {"classified": 1, "pending_left": 0, "meta": {"analysis_source": "rules_fallback"}}

    import app.agents.voc_agent as voc_agent

    monkeypatch.setattr(voc_agent, "run", fake_run)
    run = wf_svc.start_run(
        session, wf_svc.WORKFLOW_VOC_ANALYSIS, params={"limit": 5}, require_approval=True,
    )
    assert run["status"] == "pending_approval"
    assert run["preview"]["pending"] == 1
    assert run["preview"]["quality"]["ok"] is True
    assert calls["n"] == 0                      # prepare 不触发分析

    out = wf_svc.approve(session, run["id"], actor="ops")
    assert out["status"] == "completed"
    assert out["result"]["classified"] == 1
    assert calls["n"] == 1                      # 审批后才执行


def test_voc_workflow_quality_gate_when_nothing_pending(session, monkeypatch):
    _seed(session, products=1, reviews_each=1)  # 全部已分析
    calls = {"n": 0}

    def fake_run(session_, **kwargs):
        calls["n"] += 1
        return {"classified": 0}

    import app.agents.voc_agent as voc_agent

    monkeypatch.setattr(voc_agent, "run", fake_run)
    run = wf_svc.start_run(session, wf_svc.WORKFLOW_VOC_ANALYSIS, require_approval=True)
    assert run["status"] == "failed"
    assert "没有待分析评论" in run["result"]["error"]
    assert calls["n"] == 0


def test_runs_payload_filters_pending_queue(session):
    _seed(session)
    r1 = wf_svc.start_run(session, wf_svc.WORKFLOW_OPPORTUNITY, require_approval=True)
    wf_svc.approve(session, r1["id"], actor="reviewer")
    wf_svc.start_run(session, wf_svc.WORKFLOW_OPPORTUNITY, require_approval=True)

    pending = wf_svc.runs_payload(session, status="pending_approval")
    assert pending["count"] == 1
    all_runs = wf_svc.runs_payload(session)
    assert all_runs["count"] == 2
    assert wf_svc.WORKFLOW_OPPORTUNITY in all_runs["workflows"]
    assert session.scalar(select(WorkflowRun).where(WorkflowRun.status == "completed")) is not None


# ---- Phase 5–8：Connector 采集工作流（checkpoint 补链路）----


def _fake_sync_platform(calls):
    def fake(session_, platform, *, max_products=0):
        calls.append({"platform": platform, "max_products": max_products})
        return {"platform": platform, "enabled": True, "stores": 1, "upserted": 3,
                "failed": 0, "ok": True, "results": []}
    return fake


def test_connector_sync_pending_is_readonly(session, monkeypatch):
    _seed(session, products=1, reviews_each=0)
    calls: list[dict] = []
    import app.services.connector_sync as cs

    monkeypatch.setattr(cs, "sync_platform", _fake_sync_platform(calls))
    run = wf_svc.start_run(
        session, wf_svc.WORKFLOW_CONNECTOR_SYNC,
        params={"platform": "shopify"}, require_approval=True,
    )
    assert run["status"] == "pending_approval"
    assert run["preview"]["stores"][0]["store_id"] is not None
    assert run["preview"]["quality"]["ok"] is True
    assert calls == []                      # pending 期间不发起采集

    out = wf_svc.approve(session, run["id"], actor="ops")
    assert out["status"] == "completed"
    assert out["result"]["upserted"] == 3
    assert len(calls) == 1 and calls[0]["platform"] == "shopify"


def test_connector_sync_reject_writes_nothing(session, monkeypatch):
    _seed(session, products=1, reviews_each=0)
    calls: list[dict] = []
    import app.services.connector_sync as cs

    monkeypatch.setattr(cs, "sync_platform", _fake_sync_platform(calls))
    run = wf_svc.start_run(
        session, wf_svc.WORKFLOW_CONNECTOR_SYNC,
        params={"platform": "shopify"}, require_approval=True,
    )
    out = wf_svc.reject(session, run["id"], actor="ops", note="暂不同步")
    assert out["status"] == "rejected"
    assert calls == []                      # 驳回不执行任何同步


def test_connector_sync_quality_gate_no_stores(session, monkeypatch):
    calls: list[dict] = []
    import app.services.connector_sync as cs

    monkeypatch.setattr(cs, "sync_platform", _fake_sync_platform(calls))
    run = wf_svc.start_run(
        session, wf_svc.WORKFLOW_CONNECTOR_SYNC,
        params={"platform": "shopify"}, require_approval=True,
    )
    assert run["status"] == "failed"
    assert "没有可同步的店铺" in run["result"]["error"]
    assert calls == []


def test_connector_sync_disabled_connector_fails_prepare(session):
    # amazon 连接器默认未启用（CONNECTOR_AMAZON_ENABLED=false）
    run = wf_svc.start_run(
        session, wf_svc.WORKFLOW_CONNECTOR_SYNC,
        params={"platform": "amazon"}, require_approval=True,
    )
    assert run["status"] == "failed"
    assert "未启用" in run["result"]["error"]


def test_connector_sync_unknown_platform_fails_prepare(session):
    run = wf_svc.start_run(
        session, wf_svc.WORKFLOW_CONNECTOR_SYNC,
        params={"platform": "temu"}, require_approval=True,
    )
    assert run["status"] == "failed"
    assert "未知平台" in run["result"]["error"]


def test_connector_sync_single_store_param(session, monkeypatch):
    _seed(session, products=1, reviews_each=0)
    store_id = session.scalars(select(Store.id)).first()
    calls: list[dict] = []
    import app.services.connector_sync as cs

    def fake_store(session_, store, platform, *, max_products=0):
        calls.append({"store_id": store.id, "platform": platform, "max_products": max_products})
        return {"upserted": 1, "failed": 0}

    monkeypatch.setattr(cs, "sync_store", fake_store)
    run = wf_svc.start_run(
        session, wf_svc.WORKFLOW_CONNECTOR_SYNC,
        params={"platform": "shopify", "store_id": store_id, "max_products": 5},
        require_approval=True,
    )
    assert run["status"] == "pending_approval"
    out = wf_svc.approve(session, run["id"])
    assert out["status"] == "completed"
    assert calls and calls[0]["store_id"] == store_id and calls[0]["max_products"] == 5
