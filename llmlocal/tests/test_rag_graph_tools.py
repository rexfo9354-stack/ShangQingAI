"""补齐项：切分混合检索、选品、LangGraph 条件边与报告人工确认、分析队列、MCP。"""

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.agents.graph as graph
import app.agents.tools as tools
import app.services.rag as rag_svc
from app.llm.ollama_client import LLMUnavailable
from app.models.competitor import Competitor, Store
from app.models.product import Product
from app.models.review import Review
from app.models.web import AnalysisTask, Report
from app.services import task_queue
from mcp_server import handle_message


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    from app.db import Base
    import app.models  # noqa: F401

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    s = factory()
    s._factory = factory
    yield s
    s.close()


def _seed(session):
    comp = Competitor(name="xtool", domain="xtool.com")
    session.add(comp)
    session.flush()
    store = Store(competitor_id=comp.id, url="https://xtool.com")
    session.add(store)
    session.flush()
    cheap = Product(store_id=store.id, external_id="a", handle="a", title="Laser cutter", description="laser tube module", price=80, compare_at_price=120, status="active")
    dear = Product(store_id=store.id, external_id="b", handle="b", title="Cotton shirt", description="soft cotton", price=180, status="active")
    session.add_all([cheap, dear])
    session.flush()
    session.add(Review(product_id=cheap.id, external_id="r1", rating=5, content="laser tube is reliable", sentiment="positive"))
    session.commit()
    return cheap


def test_chunk_text_keeps_overlap():
    text = "激光" * 200
    parts = rag_svc.chunk_text(text, size=320, overlap=48)
    assert len(parts) >= 2
    assert parts[0][-48:] == parts[1][:48]


def test_hybrid_keyword_ranks_laser_chunk(session, monkeypatch):
    _seed(session)

    class _L:
        def embed(self, texts):
            raise LLMUnavailable("no")

    monkeypatch.setattr(rag_svc, "get_llm", lambda: _L())
    rag_svc.ensure_chunks(session, limit=10)
    out = rag_svc.hybrid_search(session, "laser tube", limit=3)
    assert out["engine"] == "keyword"
    assert out["results"]
    assert out["results"][0]["kind"] == "product"
    assert "Laser" in out["results"][0]["title"] or "laser" in out["results"][0]["snippet"]


def test_hybrid_fuses_vector(session, monkeypatch):
    _seed(session)

    class _L:
        embed_model = "fake"

        def embed(self, texts):
            return [[1.0, 0.0] if "laser" in t.lower() else [0.0, 1.0] for t in texts]

    monkeypatch.setattr(rag_svc, "get_llm", lambda: _L())
    indexed = rag_svc.embed_chunks(session, limit=10)
    assert indexed["embedded"] >= 1
    out = rag_svc.hybrid_search(session, "laser tube", limit=3)
    assert out["engine"] == "hybrid"
    assert out["results"][0]["score"] >= out["results"][-1]["score"]


def test_select_products_respects_budget(session):
    _seed(session)
    picked = tools.select_products(session, budget=100)
    titles = [row["title"] for row in picked["items"]]
    assert titles == ["Laser cutter"]


def test_function_call_plan_overrides_rules(session, monkeypatch):
    _seed(session)

    class Cfg:
        llm_enabled = True

    class _L:
        def chat_tools(self, messages, tools_, temperature=0.1):
            return {"content": "", "tool_calls": [{"name": "select_products", "arguments": {"budget": 100}}]}

    monkeypatch.setattr(tools, "get_config", lambda: Cfg())
    monkeypatch.setattr(tools, "get_llm", lambda: _L())
    trace = tools.run_tool_round(session, "随便问问", "report")
    assert trace["planned_by"] == "function_calling"
    assert trace["calls"][0]["name"] == "select_products"
    assert trace["results"][0]["data"]["items"][0]["title"] == "Laser cutter"


def test_translate_passthrough_when_llm_down(monkeypatch):
    class _L:
        def chat(self, *a, **k):
            raise LLMUnavailable("down")

    monkeypatch.setattr(tools, "get_llm", lambda: _L())
    out = tools.translate_copy("防水灯", "en")
    assert out["available"] is False
    assert out["engine"] == "passthrough"
    assert out["text"] == "防水灯"


def test_langgraph_routes_overview_without_tools(session, monkeypatch):
    class Cfg:
        use_langgraph = True
        llm_enabled = False

    monkeypatch.setattr(graph, "get_config", lambda: Cfg())
    monkeypatch.setattr(graph, "route_intent", lambda s, q: {"intent": "overview", "targets": [], "params": {}})
    out = graph.run_analysis(session, "看一下总览")
    assert out["mode"] == "langgraph"
    assert out["intent"] == "overview"
    assert out["status"] == "completed"
    assert "Tool Agent" not in {s["agent"] for s in out["steps"]}


def test_report_waits_for_approval(session, monkeypatch):
    class Cfg:
        use_langgraph = True
        llm_enabled = False

    calls = {"n": 0}

    def fake_report(db, question=""):
        calls["n"] += 1
        return {"markdown": "# 已生成", "title": "t"}

    monkeypatch.setattr(graph, "get_config", lambda: Cfg())
    monkeypatch.setattr(graph, "route_intent", lambda s, q: {"intent": "report", "targets": [], "params": {}})
    monkeypatch.setattr(graph.report_agent, "run", fake_report)
    monkeypatch.setattr(graph.agent_tools, "try_function_calls", lambda q: None)

    paused = graph.run_analysis(session, "生成市场报告", require_approval=True)
    assert paused["status"] == "pending_approval"
    assert paused["thread_id"]
    assert calls["n"] == 0
    assert session.scalar(select(Report.id)) is None

    rejected = graph.resume_analysis(session, paused["thread_id"], False)
    assert rejected["status"] == "rejected"
    assert calls["n"] == 0

    paused_again = graph.run_analysis(session, "再生成一份市场报告", require_approval=True)
    done = graph.resume_analysis(session, paused_again["thread_id"], True)
    assert done["status"] == "completed"
    assert calls["n"] == 1
    assert "已生成" in done["answer_md"]


def test_analysis_queue_drains_one_task(session, monkeypatch):
    monkeypatch.setattr(graph, "run_analysis", lambda db, question, **k: {"answer_md": "ok", "intent": "report", "mode": "pipeline"})
    task_id = task_queue.create_analysis_task("选品", session_factory=session._factory)
    task_queue.process_one(task_id, session_factory=session._factory)
    row = session.get(AnalysisTask, task_id)
    session.refresh(row)
    assert row.status == "success"
    assert "ok" in row.result_json


def test_mcp_lists_tools():
    init = handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["serverInfo"]["name"] == "competitor-radar"
    listed = handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {t["name"] for t in listed["result"]["tools"]}
    assert {"rag_search", "select_products", "translate_copy"} <= names
