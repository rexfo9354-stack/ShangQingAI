"""§19.3 Embedding 检索：向量构建（幂等）+ 语义排序 + 引擎缺失降级。"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.services.embeddings as emb_svc
from app.llm.ollama_client import LLMUnavailable
from app.models.competitor import Competitor, Store
from app.models.product import Product
from app.models.review import Review
from app.models.web import Embedding


@pytest.fixture()
def session():
    from sqlalchemy.pool import StaticPool

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    from app.db import Base
    import app.models  # noqa: F401 注册全部模型

    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as s:
        yield s


class _FakeLLM:
    """确定性向量：文本含 laser → [1,0]，否则 → [0,1]。"""

    def embed(self, texts):
        return [[1.0, 0.0] if "laser" in t.lower() else [0.0, 1.0] for t in texts]


class _NoLLM:
    def embed(self, texts):
        raise LLMUnavailable("no engine")


def _seed(s):
    c = Competitor(name="xTool", domain="xtool.com")
    s.add(c)
    s.flush()
    st = Store(competitor_id=c.id, url="https://xtool.com")
    s.add(st)
    s.flush()
    p1 = Product(store_id=st.id, external_id="a", handle="p2", title="Laser engraver P2", product_type="laser", price=999)
    p2 = Product(store_id=st.id, external_id="b", handle="mug", title="Coffee mug", product_type="drinkware", price=19)
    s.add_all([p1, p2])
    s.flush()
    r1 = Review(product_id=p1.id, title="Great laser", content="laser software is hard to learn", rating=4)
    s.add(r1)
    s.commit()
    return p1, p2, r1


def test_ensure_embeddings_idempotent(session, monkeypatch):
    monkeypatch.setattr(emb_svc, "get_llm", lambda: _FakeLLM())
    p1, p2, r1 = _seed(session)
    out = emb_svc.ensure_embeddings(session, limit=50)
    assert out == {"available": True, "embedded": 3, "model": "bge-m3"}
    rows = session.query(Embedding).all()
    assert len(rows) == 3 and all(r.dim == 2 for r in rows)
    # 幂等：再跑一轮 0 新增
    assert emb_svc.ensure_embeddings(session, limit=50)["embedded"] == 0


def test_semantic_search_ranks_and_hydrates(session, monkeypatch):
    monkeypatch.setattr(emb_svc, "get_llm", lambda: _FakeLLM())
    p1, p2, r1 = _seed(session)
    emb_svc.ensure_embeddings(session, limit=50)
    out = emb_svc.semantic_search(session, "laser cutter")
    assert out["available"] is True and out["indexed"] == 3
    titles = [r["title"] for r in out["results"]]
    assert "Coffee mug" not in titles            # 正交向量被过滤
    assert "Laser engraver P2" in titles[0]      # 商品命中排最前
    prod = next(r for r in out["results"] if r["kind"] == "product")
    assert prod["snippet"].startswith("$999") and "xTool" in prod["snippet"]
    rev = next(r for r in out["results"] if r["kind"] == "review")
    assert rev["product_id"] == p1.id and "4★" in rev["snippet"]


def test_degrades_when_engine_missing(session, monkeypatch):
    monkeypatch.setattr(emb_svc, "get_llm", lambda: _NoLLM())
    _seed(session)
    assert emb_svc.ensure_embeddings(session)["available"] is False
    out = emb_svc.semantic_search(session, "laser")
    assert out["available"] is False and out["results"] == []
