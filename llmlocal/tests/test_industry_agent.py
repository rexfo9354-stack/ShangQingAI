"""行业情报 Agent 接入 Console：意图路由 + 检索 + Markdown 回答。"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import all_models  # noqa: F401  触发模型注册
from app.models.industry import IndustryEntity
from app.agents import graph, industry_agent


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


def _seed(session):
    session.add_all([
        IndustryEntity(industry="saas", external_id="notion", name="Notion",
                       vendor="Notion Labs", pricing_model="freemium",
                       price_min=0, price_max=15, rating=4.7, review_count=5200,
                       popularity=9800, source="snapshot:demo", url="https://notion.so"),
        IndustryEntity(industry="saas", external_id="linear", name="Linear",
                       vendor="Linear", pricing_model="subscription",
                       price_min=8, price_max=14, rating=4.8, review_count=1100,
                       popularity=7600, source="snapshot:demo"),
        IndustryEntity(industry="app", external_id="1001", name="Laser App",
                       vendor="Acme", rating=4.2, review_count=350,
                       popularity=350, source="appstore"),
    ])
    session.commit()


def test_detect_industry_params_and_keywords():
    assert industry_agent.detect_industry("", {"industry": "b2b"}) == "b2b"
    assert industry_agent.detect_industry("有哪些 SaaS 工具值得关注") == "saas"
    assert industry_agent.detect_industry("插件市场竞争如何") == "app"
    assert industry_agent.detect_industry("激光雕刻机价格") is None


def test_run_detected_industry_returns_sections(session):
    _seed(session)
    out = industry_agent.run(session, question="saas 竞品有哪些")
    assert out["industry"] == "saas"
    assert len(out["sections"]) == 1
    sec = out["sections"][0]
    assert sec["total"] == 2
    assert sec["items"][0]["name"] == "Notion"          # popularity 排序
    assert sec["items"][0]["pricing"] == "USD 0.0~15.0"


def test_run_without_industry_covers_all_lines(session):
    _seed(session)
    out = industry_agent.run(session, question="行业情报")
    assert out["industry"] is None
    assert {s["industry"] for s in out["sections"]} == {"saas", "app", "b2b"}
    assert out["total"] == 3


def test_keyword_fallback_routes_to_industry(monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("LLM offline")

    monkeypatch.setattr(graph, "llm_json", _boom)
    assert graph.route_intent(None, "有哪些 SaaS 工具值得关注")["intent"] == "industry"
    assert graph.route_intent(None, "producthunt 上有什么新产品")["intent"] == "industry"
    assert graph.route_intent(None, "帮我生成市场报告")["intent"] == "report"   # 不被抢占
    assert graph.route_intent(None, "生成竞品情报报告")["intent"] == "report"   # 「报告」优先于「竞品」
    assert graph.route_intent(None, "有哪些竞品值得关注")["intent"] == "competitor_discovery"


def test_execute_traced_industry_answer(session):
    _seed(session)
    answer, steps = graph.Runner().execute_traced(
        session, {"intent": "industry", "params": {}, "question": "saas 竞品有哪些"})
    agents = [s["agent"] for s in steps]
    assert "Router Agent" in agents and "Industry Agent" in agents
    assert "# 行业情报" in answer
    assert "Notion" in answer and "Linear" in answer
    assert "Laser App" not in answer                                # 只查 saas 线
    assert "评分 4.7" in answer


def test_execute_traced_industry_empty_state(session):
    answer, _ = graph.Runner().execute_traced(
        session, {"intent": "industry", "params": {}, "question": "saas"})
    assert "同步数据" in answer                                     # 空库引导采集


def test_query_miss_falls_back_to_top(session):
    _seed(session)
    out = industry_agent.run(session, question="app 情报", params={"industry": "app", "query": "激光"})
    assert out["relaxed"] is True
    assert out["total"] == 1 and out["sections"][0]["items"][0]["name"] == "Laser App"
    hit = industry_agent.run(session, question="app 情报", params={"industry": "app", "query": "laser"})
    assert hit["relaxed"] is False and hit["total"] == 1


def test_b2b_agent_query(session):
    session.add(IndustryEntity(
        industry="b2b", external_id="raycus-rfl-c1500", name="RFL-C1500 光纤激光器",
        vendor="锐科激光 Raycus", category="激光器", pricing_model="quote",
        price_min=5200, price_max=7800, popularity=95, source="snapshot:laser",
        extra_data='{"moq": 1, "certifications": ["CE", "FDA"], "lead_time_days": 15}',
    ))
    session.commit()
    out = industry_agent.run(session, question="B2B 工业品供应商有哪些")
    assert out["industry"] == "b2b"
    assert out["total"] == 1
    item = out["sections"][0]["items"][0]
    assert item["vendor"] == "锐科激光 Raycus"
    assert item["pricing"] == "USD 5200.0~7800.0"
    answer, _ = graph.Runner().execute_traced(
        session, {"intent": "industry", "params": {}, "question": "B2B 供应商"})
    assert "RFL-C1500" in answer


def test_search_intent_keyword_and_answer(session, monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("LLM offline")

    monkeypatch.setattr(graph, "llm_json", _boom)
    assert graph.route_intent(None, "找类似便携激光雕刻机的商品")["intent"] == "search"
    assert graph.route_intent(None, "帮我生成市场报告")["intent"] == "report"  # 不被抢占

    fake = {"available": True, "model": "bge-m3", "indexed": 12, "results": [
        {"kind": "product", "id": 1, "score": 0.83, "title": "xTool D1 Pro", "snippet": "$699 · xTool"},
        {"kind": "review", "id": 2, "score": 0.71, "title": "雕刻精度超预期", "snippet": "5★ · 做工扎实"},
    ]}
    monkeypatch.setattr(graph.emb_svc, "semantic_search", lambda s, q, limit=8: fake)
    answer, steps = graph.Runner().execute_traced(
        session, {"intent": "search", "params": {}, "question": "找类似便携激光雕刻机的商品"})
    assert any(s["agent"] == "Search Agent" for s in steps)
    assert "# 语义搜索结果" in answer
    assert "xTool D1 Pro" in answer and "0.83" in answer
    assert "[评论]" in answer


def test_search_intent_unavailable_degrades(session, monkeypatch):
    fake = {"available": False, "detail": "Ollama 连接失败", "results": []}
    monkeypatch.setattr(graph.emb_svc, "semantic_search", lambda s, q, limit=8: fake)
    answer, steps = graph.Runner().execute_traced(
        session, {"intent": "search", "params": {}, "question": "找类似商品"})
    assert "语义索引暂不可用" in answer
    assert any("不可用" in s["detail"] for s in steps)


def test_product_intent_without_match_returns_candidates(session):
    """既有 500 bug 回归：product 意图未锁定商品时应返回候选清单而非 TypeError。"""
    from app.models.competitor import Competitor, Store
    from app.models.product import Product

    comp = Competitor(name="xTool", domain="xtool.com", homepage_url="https://xtool.com")
    session.add(comp)
    session.flush()
    store = Store(competitor_id=comp.id, url="https://xtool.com")
    session.add(store)
    session.flush()
    session.add(Product(store_id=store.id, external_id="d1p", handle="d1-pro", title="xTool D1 Pro"))
    session.commit()

    answer, steps = graph.Runner().execute_traced(
        session, {"intent": "product", "params": {"product_query": "便携雕刻机"}, "question": "分析商品"})
    assert "请先指定要分析的商品" in answer
    assert "xTool D1 Pro" in answer
    assert any("未锁定商品" in s["detail"] for s in steps)


def test_generic_query_treated_as_no_filter(session):
    """「查 SaaS」的 query="SaaS" 是行业同义词：不再按名称检索，直接列该线全量（不触发 relaxed 回退标注）。"""
    session.add(IndustryEntity(industry="saas", external_id="ph-1", name="Notion",
                               rating=4.7, source="producthunt"))
    session.commit()
    out = industry_agent.run(session, question="查 SaaS", params={"query": "SaaS"})
    assert out["industry"] == "saas"
    assert out["query"] == "" and out["relaxed"] is False
    assert out["total"] == 1
    # LLM 把整句塞进 query 也兜住
    out0 = industry_agent.run(session, question="查 SaaS", params={"query": "查 SaaS"})
    assert out0["query"] == "" and out0["relaxed"] is False
    # 具体检索词仍生效
    out2 = industry_agent.run(session, question="SaaS 里的 Notion 怎么样", params={"query": "notion"})
    assert out2["query"] == "notion" and out2["total"] == 1


def test_keyword_wins_over_llm_conflict(monkeypatch):
    """LLM 把 B2B 行业查询误判为 report 时，关键词强信号仲裁胜出且保留 params。"""
    monkeypatch.setattr(graph, "llm_json", lambda *a, **k: {
        "intent": "report", "targets": [], "params": {"market": "美国"}})
    route = graph.route_intent(None, "B2B 工业品里激光机床出口额最高的国家")
    assert route["intent"] == "industry"
    assert route["params"]["market"] == "美国"          # LLM 提取的参数不丢
    # 无关键词命中时 LLM 结果照用
    route2 = graph.route_intent(None, "分析一下整体竞争格局")
    assert route2["intent"] == "report"


def test_report_sanitize_replaces_llm_placeholders():
    from app.agents.report_agent import _sanitize

    fallback = {"pricing_strategy": "平均折扣 12%", "market_overview": "共监测 3 个竞品"}
    dirty = {
        "pricing_strategy": "价格策略分析段落",      # 照抄 prompt 示例 → 替换
        "market_overview": "共监测 5 个竞品，均价 $499",  # 真实内容 → 保留
        "ad_strategy": "  ",                        # 空 → 替换
        "user_pain_points": "市场空白段落",          # 占位 → 替换
    }
    out = _sanitize(dirty, fallback)
    assert out["pricing_strategy"] == "平均折扣 12%"
    assert out["market_overview"] == "共监测 5 个竞品，均价 $499"   # 正常内容不被误伤
    assert out["ad_strategy"] == ""
    assert out["user_pain_points"] == fallback.get("user_pain_points", "")
    assert _sanitize("not-a-dict", fallback) is fallback


def test_run_analysis_pipeline_industry(session, monkeypatch):
    monkeypatch.setattr(graph, "route_intent",
                        lambda s, q: {"intent": "industry", "targets": [], "params": {}})
    monkeypatch.setattr(graph, "get_config",
                        lambda: type("C", (), {"use_langgraph": False})())
    _seed(session)
    out = graph.run_analysis(session, "saas 竞品有哪些")
    assert out["intent"] == "industry"
    assert out["mode"] == "pipeline"
    assert "Notion" in out["answer_md"]
    assert out["steps"][0]["agent"] == "Router Agent"
