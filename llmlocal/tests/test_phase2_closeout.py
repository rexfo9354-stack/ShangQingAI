"""Phase 2 收尾（V2.0 §4.3 / §4.7 / §4.8）：

- review_language 确定性判定；
- 存量已分析行溯源回填（legacy，不重跑 LLM）；
- 未分析评论受控分批（limit）与断点续跑口径 pending_left；
- DemandCandidate rationale（LLM 只解释不改分；无 LLM 时确定性降级）。
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models.demand import DemandCandidate
from app.models.review import Review
from app.processors import voc as pv

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _review(session, i, *, analyzed=False, content="", language="", source="", confidence=None, model=""):
    r = Review(
        product_id=1, external_id=f"e{i}", title="t", content=content or f"content {i}",
        rating=2, analyzed=analyzed, review_language=language,
        analysis_source=source, confidence=confidence, llm_model=model,
        topic="software" if analyzed else "", pain_point="battery drains fast" if analyzed else "",
        sentiment="negative" if analyzed else "", severity=3 if analyzed else 0,
        review_date=NOW - timedelta(days=2),
    )
    session.add(r)
    session.flush()
    return r


# ---------------------------------------------------------------------------
# 语言判定
# ---------------------------------------------------------------------------

def test_detect_review_language_deterministic():
    assert pv.detect_review_language("电池掉电太快") == "zh"
    assert pv.detect_review_language("battery drains too fast") == "en"
    assert pv.detect_review_language("电池 battery") == "en"      # 字符数口径：拉丁字母更多
    assert pv.detect_review_language("", None) == ""             # 无内容不硬猜


# ---------------------------------------------------------------------------
# 溯源回填
# ---------------------------------------------------------------------------

def test_provenance_stats_reports_gaps(session):
    from app.services import voc as voc_svc

    _review(session, 1, analyzed=True)                            # 存量：缺全部溯源字段
    _review(session, 2, analyzed=True, source="llm", confidence=0.85, model="qwen3:8b")
    _review(session, 3, analyzed=False)
    session.commit()

    stats = voc_svc.provenance_stats(session)
    assert stats["total_reviews"] == 3 and stats["analyzed"] == 2 and stats["pending_analysis"] == 1
    assert stats["missing"]["analysis_source"] == 1
    assert stats["missing"]["confidence"] == 1
    assert stats["missing"]["review_language"] == 3               # 含未分析行


def test_backfill_provenance_marks_legacy_without_touching_llm_rows(session):
    from app.services import voc as voc_svc

    legacy = _review(session, 1, analyzed=True)
    modern = _review(session, 2, analyzed=True, source="llm", confidence=0.85, model="qwen3:8b")
    modern.analyzed_at = NOW                                     # 现代行溯源完整
    pending = _review(session, 3, analyzed=False, content="电池掉电太快")
    session.commit()

    out = voc_svc.backfill_analysis_provenance(session)
    session.expire_all()
    legacy, modern, pending = session.get(Review, legacy.id), session.get(Review, modern.id), session.get(Review, pending.id)
    assert out["rows_backfilled"] == 1
    assert legacy.analysis_source == voc_svc.LEGACY_SOURCE
    assert legacy.confidence == pytest.approx(voc_svc.CONF_LEGACY)
    assert legacy.analyzed_at is not None and legacy.llm_model == voc_svc.LEGACY_MODEL
    assert legacy.review_language == "en"                         # 由内容确定性判定
    assert modern.analysis_source == "llm" and modern.confidence == pytest.approx(0.85)  # 不动已有溯源
    assert pending.review_language == "zh"                        # 未分析行也补语言
    # 回填后缺口归零（language 已全量补齐）
    stats = voc_svc.provenance_stats(session)
    assert all(v == 0 for v in stats["missing"].values())


def test_backfill_idempotent(session):
    from app.services import voc as voc_svc

    _review(session, 1, analyzed=True)
    session.commit()
    first = voc_svc.backfill_analysis_provenance(session)
    second = voc_svc.backfill_analysis_provenance(session)
    assert first["rows_backfilled"] == 1
    assert second["rows_backfilled"] == 0 and second["language_filled"] == 0


# ---------------------------------------------------------------------------
# 未分析评论：受控分批 + 断点续跑
# ---------------------------------------------------------------------------

def test_run_limit_batches_and_offline_fallback(session, monkeypatch):
    from app.agents import voc_agent

    for i in range(5):
        _review(session, i, analyzed=False, content=f"battery drains fast #{i}")
    session.commit()

    monkeypatch.setattr(voc_agent, "SessionLocal", sessionmaker(bind=session.bind), raising=True)
    monkeypatch.setattr(
        voc_agent, "_llm_classify_snaps", lambda snaps: ({}, {"llm_model": "", "llm_error": ""}), raising=True
    )
    monkeypatch.setattr(voc_agent, "get_llm", lambda: SimpleNamespace(available=lambda: False), raising=True)

    out = voc_agent.run(session, limit=2)
    assert out["classified"] == 2                                 # 单批上限生效
    assert out["pending_left"] == 3                               # 剩余量口径准确（不受 limit 影响）
    assert out["meta"]["analysis_source"] == "rules_fallback"
    session.expire_all()
    analyzed = session.scalars(select(Review).where(Review.analyzed.is_(True))).all()
    assert len(analyzed) == 2
    assert all(r.analysis_source == "rules_fallback" and r.confidence == pytest.approx(0.2) for r in analyzed)
    assert all(r.analyzed_at is not None for r in analyzed)

    # 断点续跑：再跑一批只处理剩余行
    out2 = voc_agent.run(session, limit=2)
    assert out2["classified"] == 2 and out2["pending_left"] == 1


# ---------------------------------------------------------------------------
# 需求 rationale：只解释不改分
# ---------------------------------------------------------------------------

def _seed_analyzed(session):
    for i, pain in enumerate(["battery drains fast"] * 4 + ["screen flicker"] * 2):
        session.add(Review(
            product_id=(i % 2) + 1, external_id=f"e{i}", title=f"T{i}", content=f"content {i % 3}",
            rating=2, analyzed=True, topic="software" if pain.startswith("battery") else "hardware",
            pain_point=pain, severity=3, sentiment="negative", review_date=NOW - timedelta(days=3),
            analysis_source="llm", confidence=0.85,
        ))
    session.commit()


def _fake_cfg(*, llm_enabled: bool):
    """真实配置的副本（仅改 LLM 开关），保证其余字段齐全。"""
    import dataclasses

    from app.config import get_config

    return dataclasses.replace(get_config(), llm_enabled=llm_enabled)


def test_rationale_rules_fallback_does_not_change_scores(session, monkeypatch):
    from app.services import voc as voc_svc

    # 无 LLM 环境：确定性降级（不改任何评分字段）
    monkeypatch.setattr(voc_svc, "get_config", lambda: _fake_cfg(llm_enabled=False), raising=True)
    _seed_analyzed(session)
    voc_svc.generate_demand_candidates(session)
    cands = session.scalars(select(DemandCandidate)).all()
    before = {c.id: (c.demand_score, c.frequency_score, c.growth_score, c.severity_score, c.coverage_score) for c in cands}

    out = voc_svc.generate_demand_rationales(session, force=True)
    assert out["generated"] == len(cands) and out["rules_fallback"] == len(cands) and out["llm"] == 0
    session.expire_all()
    for c in session.scalars(select(DemandCandidate)).all():
        assert c.rationale and "确定性公式" in c.rationale
        assert (c.demand_score, c.frequency_score, c.growth_score, c.severity_score, c.coverage_score) == before[c.id]


def test_rationale_skips_when_present_and_forces_on_demand(session, monkeypatch):
    from app.services import voc as voc_svc

    monkeypatch.setattr(voc_svc, "get_config", lambda: _fake_cfg(llm_enabled=False), raising=True)
    _seed_analyzed(session)
    voc_svc.generate_demand_candidates(session)
    cand = session.scalars(select(DemandCandidate)).first()

    first = voc_svc.generate_demand_rationale(session, cand.id)
    assert first["updated"] is True and first["source"] == "rules"
    again = voc_svc.generate_demand_rationale(session, cand.id)
    assert again["updated"] is False and again["source"] == "existing"
    assert voc_svc.generate_demand_rationale(session, 99999) is None


def test_api_rationale_and_provenance_endpoints(session, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import app.db as app_db
    from api.routes import voc as voc_routes
    from app.services import voc as voc_svc

    monkeypatch.setattr(voc_svc, "get_config", lambda: _fake_cfg(llm_enabled=False), raising=True)
    app = FastAPI()
    app.include_router(voc_routes.router, prefix="/api")
    app.dependency_overrides[app_db.get_db] = lambda: session
    client = TestClient(app)

    _review(session, 1, analyzed=True)
    _seed_analyzed(session)
    session.commit()

    # 溯源体检 → 回填
    assert client.get("/api/voc/provenance").json()["missing"]["analysis_source"] == 1
    assert client.post("/api/voc/provenance/backfill").json()["rows_backfilled"] >= 1
    assert client.get("/api/voc/provenance").json()["missing"]["analysis_source"] == 0

    # 生成候选 → 批量补解释 → 详情可见 rationale
    client.post("/api/demand-candidates/generate")
    r = client.post("/api/demand-candidates/rationale", params={"force": True}).json()
    assert r["generated"] >= 1 and r["rules_fallback"] >= 1
    items = client.get("/api/demand-candidates").json()["items"]
    detail = client.get(f"/api/demand-candidates/{items[0]['id']}").json()
    assert detail["rationale"]
    assert client.post(f"/api/demand-candidates/{items[0]['id']}/rationale").json()["updated"] is False
    assert client.post("/api/demand-candidates/99999/rationale").status_code == 404
    # vocab centers 语言分布不再为空占位
    centers = client.get("/api/voc/centers").json()
    assert centers["language_distribution"]
