"""Phase 2 VOC 用户需求闭环（V2.0 §4.8 验收）：

- 三级主题体系 / 去重 / 趋势 / 需求评分（processors.voc 纯函数，确定性）；
- DemandCandidate 幂等生成（重复执行不产生重复候选）；
- 人工评审状态不被重跑覆盖（§4.8「支持需求人工确认和状态管理」）；
- 行级溯源落库（analysis_source/confidence/analyzed_at/llm_model）+ duplicate 继承；
- API：候选列表/详情（证据可回溯）/confirm/reject/archive。
不依赖网络与 LLM（LLM 路径用空返回模拟规则降级）。
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models import all_models
from app.models.demand import DemandCandidate
from app.models.review import Review
from app.processors import voc as pv

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def session():
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    from app.db import Base

    Base.metadata.create_all(bind=engine)
    S = sessionmaker(bind=engine)
    s = S()
    yield s
    s.close()


# ---------------------------------------------------------------------------
# 纯函数层
# ---------------------------------------------------------------------------

def test_major_topic_mapping():
    assert pv.major_topic("software") == "product_feature"
    assert pv.major_topic("物流".upper() if False else "logistics") == "logistics"
    assert pv.major_topic("value") == "price_value"
    assert pv.major_topic("durability") == "product_quality"
    assert pv.major_topic("未知分类") == "other"          # 不硬猜
    assert pv.major_topic(None) == "other"


def test_review_content_key_stable_and_normalized():
    a = pv.review_content_key(1, "Battery  drains  FAST!")
    b = pv.review_content_key(1, "battery drains fast!")
    assert a == b                                  # 空白/大小写归一
    assert a != pv.review_content_key(2, "battery drains fast!")  # 不同商品不去重


def test_dedup_review_rows_keeps_representative():
    rows = [
        SimpleNamespace(id=3, product_id=1, content=" battery drains fast"),
        SimpleNamespace(id=1, product_id=1, content="battery drains fast"),
        SimpleNamespace(id=2, product_id=1, content="great product"),
    ]
    groups = pv.dedupe_review_rows(rows)
    assert groups == {1: [3]}                       # 代表=最早入库 id=1，重复=3
    assert list(pv.dedupe_review_rows(rows).values()) == [[3]]


def test_growth_score_boundaries():
    assert pv.growth_score(0, 0) == 50.0            # 无信号=持平
    assert pv.growth_score(10, 0) > 50.0            # 增长
    assert pv.growth_score(0, 10) < 50.0            # 下降
    assert pv.growth_score(100, 50) > pv.growth_score(60, 50)


def test_demand_score_formula_and_clone_of_weights():
    score, parts = pv.demand_score(
        frequency=100.0, growth=100.0, severity=100.0, coverage=100.0
    )
    assert parts == {"frequency": 100.0, "growth": 100.0, "severity": 100.0, "coverage": 100.0}
    assert score == pytest.approx(100.0, abs=1e-6)  # 全满分 → 100
    score_low, _ = pv.demand_score(frequency=0, growth=0, severity=0, coverage=0)
    assert score_low == 0.0
    # 权重可配（§4.6）：把 frequency 权重调 0 → 分数相应变化
    s2, _ = pv.demand_score(frequency=100, growth=0, severity=0, coverage=0, weights={"frequency": 0.0})
    assert s2 == 0.0


def test_aggregate_and_score_groups_deterministic_and_deduped():
    def rev(i, pain, topic="software", content=None, date=None, product_id=None):
        return SimpleNamespace(
            id=i, product_id=product_id if product_id is not None else 1, analyzed=True,
            content=content or f"content-{i}",
            topic=topic, pain_point=pain, severity=3,
            review_date=date or NOW - timedelta(days=3), analysis_source="llm",
        )

    rows = [
        rev(1, "battery drains fast", content="same text", product_id=2),
        rev(2, "battery drains fast", content="Same  text", product_id=2),  # 同商品重复 → 不计数
        rev(3, "battery drains fast", date=NOW - timedelta(days=40), product_id=1),
        rev(4, "screen flicker", topic="hardware"),
    ]
    groups = pv.aggregate_demand_groups(rows, window_days=30, min_group_reviews=2)
    battery = next(g for g in groups if "battery" in g["pain"])
    assert battery["source_count"] == 2             # 重复评论未被计数（3 条→2 条）
    assert battery["recent_count"] == 1 and battery["prev_count"] == 1
    assert battery["affected_product_count"] == 2
    scored = pv.score_demand_groups(groups)
    assert scored[0]["demand_score"] >= scored[-1]["demand_score"]
    assert all(0 <= x["demand_score"] <= 100 for x in scored)
    # 单条评论组被滤（min_group_reviews=2）
    assert not any(g["pain"] == "screen flicker" and g["source_count"] == 1 for g in groups)


def test_aggregate_groups_deterministic_idempotent():
    rows = [
        SimpleNamespace(id=i, product_id=1, analyzed=True, content=f"c{i % 3}",
                        topic="software", pain_point=f"pain {i % 3}", severity=4,
                        review_date=NOW - timedelta(days=i % 50), analysis_source="llm")
        for i in range(9)
    ]
    g1 = pv.aggregate_demand_groups(rows, now=NOW)
    g2 = pv.aggregate_demand_groups(rows, now=NOW)
    assert g1 == g2                                 # 同输入恒同输出（幂等，无隐藏时戳）


def test_monthly_trend_counts_within_window():
    rows = [
        SimpleNamespace(topic="software", pain_point="lag", review_date=NOW - timedelta(days=10)),
        SimpleNamespace(topic="software", pain_point="lag", review_date=NOW - timedelta(days=40)),
        SimpleNamespace(topic="software", pain_point="lag", review_date=NOW - timedelta(days=200)),  # 窗外
        SimpleNamespace(topic="software", pain_point="lag", review_date=None),                       # 无日期
    ]
    trend = pv.monthly_trend(rows, months=6, now=NOW)
    assert sum(trend["lag"].values()) == 2          # 6 个月窗口内 2 条


# ---------------------------------------------------------------------------
# 行级溯源（agent 内部，SessionLocal 打桩到内存库）
# ---------------------------------------------------------------------------

def _make_review(session, i, content="x", analyzed=False):
    r = Review(product_id=1, external_id=f"e{i}", title="t", content=content, rating=2, analyzed=analyzed)
    session.add(r)
    session.flush()
    return r


def test_persist_classifications_sources_and_duplicate_inheritance(session, monkeypatch):
    from app.agents import voc_agent

    monkeypatch.setattr(voc_agent, "SessionLocal", sessionmaker(bind=session.bind), raising=True)
    rep = _make_review(session, 1, content="battery drains")
    dup = _make_review(session, 2, content="battery drains")
    snaps = [voc_agent._ReviewSnap(id=rep.id, rating=2, title="t", content="battery drains")]
    # LLM 命中：llm 来源 + 高置信 + 模型名 + duplicate 行继承
    stats = voc_agent._persist_classifications(
        snaps, {rep.id: {"sentiment": "negative", "topic": "durability", "pain_point": "battery dies in 2 weeks", "severity": 4}},
        dup_map={rep.id: [dup.id]}, llm_model="qwen3:8b",
    )
    # _persist 用独立 connection 写入，需让本 session 重新读取
    session.expire_all()
    r1, r2 = session.get(Review, rep.id), session.get(Review, dup.id)
    assert stats["llm_matched"] == 1 and stats["dedup_marked"] == 1
    assert r1.analysis_source == "llm" and r1.confidence == pytest.approx(0.85)
    assert r1.llm_model == "qwen3:8b" and r1.analyzed_at is not None
    assert r1.feature_request or r1.feature_request == ""  # 字段落库通道打通
    assert r2.analysis_source == "duplicate" and r2.topic == r1.topic  # 继承代表
    # 规则兜底：低置信 + rules_fallback
    rep2 = _make_review(session, 9, content="another one")
    stats2 = voc_agent._persist_classifications(
        [voc_agent._ReviewSnap(id=rep2.id, rating=1, title="", content="another one")], {}, llm_model="",
    )
    session.expire_all()
    r9 = session.get(Review, rep2.id)
    assert stats2["fallback_used"] == 1
    assert r9.analysis_source == "rules_fallback" and r9.confidence == pytest.approx(0.2)
    assert r9.sentiment == "negative"               # 星级 1 → 规则降级仍正确


# ---------------------------------------------------------------------------
# 需求候选：生成幂等 / 人工状态口径
# ---------------------------------------------------------------------------

def _seed_reviews(session, n_reviews=6):
    """造已分析评论：同一痛点 battery + 少量其他。"""
    pains = ["battery drains fast"] * 4 + ["screen flicker"] * 2
    for i, pain in enumerate(pains):
        session.add(Review(
            product_id=(i % 2) + 1, external_id=f"e{i}", title=f"T{i}",
            content=f"content {i % 3}", rating=2, analyzed=True,
            topic="software" if pain.startswith("battery") else "hardware",
            pain_point=pain, severity=3, sentiment="negative",
            review_date=NOW - timedelta(days=(i % 40)), analysis_source="llm",
        ))
    session.flush()


def test_generate_demand_candidates_idempotent(session):
    from app.services import voc as voc_svc

    _seed_reviews(session)
    r1 = voc_svc.generate_demand_candidates(session)
    assert r1["created"] >= 1
    r2 = voc_svc.generate_demand_candidates(session)
    assert r2["created"] == 0                        # 重跑不重复生成
    rows = session.scalars(select(DemandCandidate)).all()
    assert len(rows) == r1["candidates"] == r2["candidates"]
    battery = next(c for c in rows if "battery" in c.title)
    assert battery.source_count == 4
    assert battery.affected_product_count == 2
    assert 0 <= battery.demand_score <= 100
    evidence = json.loads(battery.evidence_ids)
    assert len(evidence) == 4 and all(isinstance(x, int) for x in evidence)  # 可追溯（§4.8）


def test_manual_review_survives_regeneration(session):
    """人工 confirmed 的候选：重跑只更新计数/证据，不动人工结论。"""
    from app.services import voc as voc_svc

    _seed_reviews(session)
    voc_svc.generate_demand_candidates(session)
    bat = next(c for c in session.scalars(select(DemandCandidate)).all() if "battery" in c.title)
    bat.status = "confirmed"
    bat.title = "人工改过的标题"
    bat.description = "人工描述"
    session.commit()

    voc_svc.generate_demand_candidates(session)
    session.expire_all()
    bat2 = next(c for c in session.scalars(select(DemandCandidate)).all() if c.group_key == bat.group_key)
    assert bat2.status == "confirmed" and bat2.title == "人工改过的标题" and bat2.description == "人工描述"
    assert bat2.source_count == 4                    # 计数/证据仍更新


def test_zombie_draft_archived_on_regenerate(session):
    from app.services import voc as voc_svc

    _seed_reviews(session)
    voc_svc.generate_demand_candidates(session)
    # 移除一个痛点的全部评论 → 重跑后该 draft 候选应归档
    for r in session.scalars(select(Review).where(Review.pain_point == "screen flicker")).all():
        session.delete(r)
    session.flush()
    r = voc_svc.generate_demand_candidates(session)
    flicker = next(c for c in session.scalars(select(DemandCandidate)).all() if "flicker" in c.title)
    assert flicker.status == "archived"


def test_set_demand_status_validates(session):
    from app.services import voc as voc_svc

    assert voc_svc.set_demand_status(session, 999, "confirmed") is None
    _seed_reviews(session)
    voc_svc.generate_demand_candidates(session)
    cand = session.scalars(select(DemandCandidate)).first()
    out = voc_svc.set_demand_status(session, cand.id, "rejected")
    assert out.status == "rejected" and out.reviewed_at is not None
    assert voc_svc.set_demand_status(session, cand.id, "bad-status") is None


# ---------------------------------------------------------------------------
# API 层
# ---------------------------------------------------------------------------

@pytest.fixture()
def api_client(session):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import app.db as app_db
    from api.routes import voc as voc_routes

    app = FastAPI()
    app.include_router(voc_routes.router, prefix="/api")
    app.dependency_overrides[app_db.get_db] = lambda: session
    return TestClient(app)


def test_api_demand_flow_generate_list_confirm_detail_evidence(api_client, session):
    _seed_reviews(session)
    # 生成
    resp = api_client.post("/api/demand-candidates/generate")
    assert resp.status_code == 200 and resp.json()["created"] >= 1
    # 列表
    items = api_client.get("/api/demand-candidates").json()["items"]
    assert all(0 <= it["demand_score"] <= 100 for it in items)
    assert items == sorted(items, key=lambda x: -x["demand_score"])
    # 状态过滤
    assert api_client.get("/api/demand-candidates", params={"status": "confirmed"}).json()["count"] == 0
    # 详情含证据（§4.8 可追溯）
    battery_id = next(it["id"] for it in items if "battery" in it["title"])
    detail = api_client.get(f"/api/demand-candidates/{battery_id}").json()
    assert len(detail["evidence"]) == 4
    assert detail["evidence"][0]["analysis_source"] == "llm"
    # 确认 → confirmed 可见
    assert api_client.post(f"/api/demand-candidates/{battery_id}/confirm").json()["status"] == "confirmed"
    assert api_client.get("/api/demand-candidates", params={"status": "confirmed"}).json()["count"] == 1
    assert api_client.get("/api/demand-candidates/99999").status_code == 404


def test_api_voc_centers(api_client, session):
    _seed_reviews(session)
    data = api_client.get("/api/voc/centers").json()
    assert data["analyzed_unique"] == 6
    assert data["total_reviews"] == 6
    dist = data["major_topic_distribution"]
    # 全部映射到产品功能（software/hardware → product_feature，§4.4 语义）
    assert dist["product_feature"] == 6
    pains = [p["pain"] for p in data["top_pain_points"]]
    assert pains[0] == "battery drains fast"
    assert set(data["major_topic_system"].values()) & {"产品质量", "产品功能"}
