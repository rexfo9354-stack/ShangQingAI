"""Phase 3 商业机会闭环（V2.0 §5.8 验收）：

- 确定性评分（processors.opportunity 纯函数）：缺失分项不记零、覆盖率/置信度可解释；
- 商业测算（§5.6）：收入/毛利/贡献利润/盈亏平衡 + 来源标注；
- 机会发现幂等（重复执行不新增候选）、人工评审状态不被重跑覆盖；
- 报告 12 段、证据可追溯（统一 Evidence Service）、验证实验结果可回填。
"""

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models import all_models  # noqa: F401  触发模型注册
from app.models.competitor import Competitor, Store
from app.models.opportunity import Opportunity
from app.models.product import Product
from app.models.review import Review
from app.processors import opportunity as po
from app.services import opportunity as opp_svc

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def session():
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    from app.db import Base

    Base.metadata.create_all(bind=engine)
    S = sessionmaker(bind=engine)
    s = S()
    yield s
    s.close()


# ---------------------------------------------------------------------------
# 纯函数层：评分归一与缺失处理
# ---------------------------------------------------------------------------

def test_total_score_renormalizes_over_available_weights():
    """缺失分项不当作 0 分：按可用权重归一，同时报告覆盖率与缺失项。"""
    full = {"demand": 80, "pain": 80, "competition": 80, "price_space": 80, "trend": 80, "profitability": 80}
    total_full, meta_full = po.total_score(full)
    assert total_full == pytest.approx(80.0)
    assert meta_full["coverage"] == 1.0 and meta_full["missing"] == []

    partial = dict(full, price_space=None, trend=None)
    total_partial, meta_partial = po.total_score(partial)
    assert total_partial == pytest.approx(80.0)          # 未被缺失项拉低
    assert meta_partial["coverage"] < 1.0                # 但覆盖率下降
    assert set(meta_partial["missing"]) == {"price_space", "trend"}


def test_total_score_all_missing_is_zero():
    total, meta = po.total_score({k: None for k in po.DEFAULT_WEIGHTS})
    assert total == 0.0 and meta["coverage"] == 0.0


def test_competition_score_drops_as_competition_burns():
    """§5.5：竞争越激烈，竞争环境友好度得分越低。"""
    assert po.competition_score(1, 20, 0.0) > po.competition_score(10, 20, 0.0)
    assert po.competition_score(1, 20, 0.0) > po.competition_score(1, 20, 0.5)   # 价格战压低
    assert po.competition_score(0, 0, 0.0) is None                                # 无商品=缺失


def test_price_space_score_needs_three_prices():
    assert po.price_space_score([10, 20]) is None
    wide = po.price_space_score([10, 40, 70, 120, 300])
    narrow = po.price_space_score([45, 50, 55, 60, 65])
    assert wide > narrow


def test_trend_score_none_without_window_data():
    assert po.trend_score(0, 0) is None
    assert po.trend_score(10, 0) == 100.0
    assert po.trend_score(0, 10) == 0.0
    assert po.trend_score(5, 5) == 50.0


def test_confidence_needs_both_coverage_and_evidence():
    assert po.confidence_from(1.0, 0) == 0.0
    assert po.confidence_from(0.0, 100) == 0.0
    assert po.confidence_from(1.0, 12) == 1.0
    assert 0 < po.confidence_from(0.5, 6) < 1


def test_economics_formulas_and_source_flags():
    econ = po.economics({"expected_units": 100, "selling_price": 50})
    out = econ["outputs"]
    # 收入 5000；产品成本 30%（1500）；履约 5×100=500 → 毛利 3000 / 毛利率 60%
    assert out["revenue"] == pytest.approx(5000.0)
    assert out["gross_profit"] == pytest.approx(3000.0)
    assert out["gross_margin"] == pytest.approx(0.6)
    # 平台佣金 15%(750) + 广告 8×100(800) → 贡献利润 1450
    assert out["contribution_profit"] == pytest.approx(1450.0)
    assert econ["source_flags"]["unit_cost_ratio"] == "assumption"
    assert econ["source_flags"]["selling_price"] == "user_input"


def test_economics_rejects_missing_price_or_units():
    assert po.economics({"expected_units": 0, "selling_price": 50})["ok"] is False
    assert po.economics({"expected_units": 100, "selling_price": None})["ok"] is False


def test_profitability_and_assumption_defaults():
    assert po.profitability_score(None) is None
    assert po.profitability_score(0.5) == 100.0
    a = po.suggest_assumptions(120.0)
    assert a["selling_price"] == 120.0 and a["selling_price_source"] == "actual"


# ---------------------------------------------------------------------------
# 服务层：发现 / 幂等 / 评审 / 报告 / 验证
# ---------------------------------------------------------------------------

def _seed(session, *, category="laser engraver", products=4, reviews_each=3):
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
            price=200 + i * 60, compare_at_price=(200 + i * 60) * 1.3,
            vendor="xtool",
        )
        session.add(p)
        session.flush()
        pids.append(p.id)
        for j in range(reviews_each):
            session.add(Review(
                product_id=p.id, external_id=f"r{i}-{j}", rating=2,
                content=f"laser tube dies after 3 months #{i}-{j}",
                analyzed=True, topic="durability", subtopic="laser tube",
                severity=4, pain_point="laser tube dies early", sentiment="negative",
                confidence=0.9, analysis_source="llm",
                review_date=NOW - timedelta(days=j * 5 + 3),
            ))
    session.commit()
    return comp, pids


def test_discovery_is_idempotent(session):
    _seed(session)
    first = opp_svc.discover_opportunities(session)
    assert first["candidates"] >= 1
    second = opp_svc.discover_opportunities(session)
    assert second["created"] == 0                       # 幂等：不新增重复机会
    assert session.scalar(select(Opportunity.group_key).limit(1)) is not None


def test_review_status_survives_rerun(session):
    _seed(session)
    opp_svc.discover_opportunities(session)
    opp = session.scalars(select(Opportunity)).first()
    opp_svc.set_status(session, opp.id, "confirmed")
    opp_svc.discover_opportunities(session)
    session.refresh(opp)
    assert opp.status == "confirmed"                    # §5.8 人工结论不被重跑覆盖


def test_scores_expose_coverage_and_missing(session):
    _seed(session)
    opp_svc.discover_opportunities(session)
    opp = session.scalars(select(Opportunity)).first()
    assert 0.0 <= opp.data_coverage <= 1.0
    assert 0.0 <= opp.confidence <= 1.0
    missing = json.loads(opp.missing_data)
    assert isinstance(missing, list)
    # 类目机会有价格与竞品数据 → 价格空间分项应有值
    assert opp.price_space_score is not None


def test_detail_has_traceable_evidence(session):
    _seed(session)
    opp_svc.discover_opportunities(session)
    opp = session.scalars(select(Opportunity)).first()
    detail = opp_svc.opportunity_detail(session, opp.id)
    assert detail is not None
    assert detail["evidence"], "机会必须带可追溯证据（§5.8）"
    for e in detail["evidence"]:
        assert {"evidence_type", "source_type", "source_id", "raw_reference"} <= set(e)


def test_report_has_twelve_sections(session):
    _seed(session)
    opp_svc.discover_opportunities(session)
    opp = session.scalars(select(Opportunity)).first()
    report = opp_svc.opportunity_report(session, opp.id)
    for key in (
        "title", "market_demand_evidence", "top_pain_points", "main_competitors",
        "price_range", "competition_environment", "product_directions", "economics",
        "key_risks", "suggested_validation", "evidence_sources", "confidence",
    ):
        assert key in report


def test_evaluate_accepts_new_assumptions(session):
    _seed(session)
    opp_svc.discover_opportunities(session)
    opp = session.scalars(select(Opportunity)).first()
    before = opp.total_score
    out = opp_svc.evaluate(session, opp.id, {"expected_units": 500, "selling_price": 300, "unit_cost_ratio": 0.1})
    assert out["economics"]["ok"] is True
    assert out["assumptions"]["selling_price"] == 300
    assert out["profitability_score"] is not None
    assert opp.total_score != before or out["profitability_score"] is not None


def test_experiment_lifecycle(session):
    _seed(session)
    opp_svc.discover_opportunities(session)
    opp = session.scalars(select(Opportunity)).first()
    exp = opp_svc.add_experiment(
        session, opp.id, hypothesis="2 周内 CPA 低于 $12", metric="cpa", target_value=12.0
    )
    assert exp is not None and exp.result == "running"
    done = opp_svc.finish_experiment(session, exp.id, actual_value=10.5, result="passed", notes="首周达标")
    assert done.result == "passed" and done.ended_at is not None
    payload = opp_svc.experiments_payload(session, opp.id)
    assert payload["count"] == 1
