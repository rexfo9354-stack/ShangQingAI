"""pgvector 升级（PG 专属）：幂等 DDL、写路径同步 vector 列、检索走 <=> 距离。

测试环境为 SQLite，PG 行为以假 bind/execute 模拟；同时验证失败时诚实回退 Python 路径。
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.services.embeddings as emb_svc
from app.models import all_models  # noqa: F401  触发模型注册
from app.models.competitor import Competitor, Store
from app.models.product import Product
from app.models.web import Embedding


@pytest.fixture(autouse=True)
def _clear_pg_cache():
    emb_svc._pg_ready.clear()
    yield
    emb_svc._pg_ready.clear()


@pytest.fixture()
def session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    from app.db import Base

    Base.metadata.create_all(bind=engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


class _FakeResult:
    def __init__(self, scalar=None, rows=None):
        self._scalar = scalar
        self._rows = rows or []

    def scalar(self):
        return self._scalar

    def mappings(self):
        return self

    def all(self):
        return self._rows


class _FakeBind:
    class dialect:
        name = "postgresql"


class _FakePGDB:
    """最小 PG 会话替身：记录 SQL，列探查返回「不存在」。"""

    def __init__(self, fail_on: str | None = None):
        self.bind = _FakeBind()
        self.sql: list[str] = []
        self.fail_on = fail_on
        self.rolled_back = False

    def execute(self, stmt, params=None):
        s = str(stmt)
        if self.fail_on and self.fail_on in s:
            raise RuntimeError("extension unavailable")
        self.sql.append(s)
        if "format_type" in s:
            return _FakeResult(scalar=None)          # vector 列不存在 → 走建列分支
        return _FakeResult()

    def scalar(self, stmt, params=None):
        return None                                    # 无历史 dim → default_dim

    def commit(self):
        pass

    def rollback(self):
        self.rolled_back = True


def test_upgrade_skips_on_sqlite(session):
    out = emb_svc.upgrade_to_pgvector(session)
    assert out == {"upgraded": False, "reason": "sqlite"}
    assert emb_svc._vector_dim(session) is None


def test_upgrade_ddl_and_backfill_on_pg():
    db = _FakePGDB()
    out = emb_svc.upgrade_to_pgvector(db)
    assert out["upgraded"] is True and out["dim"] == 1024
    joined = "\n".join(db.sql)
    assert "CREATE EXTENSION IF NOT EXISTS vector" in joined
    assert "ALTER TABLE embeddings ADD COLUMN vector vector(1024)" in joined
    assert "UPDATE embeddings SET vector = vector_json::vector" in joined
    assert "USING hnsw (vector vector_cosine_ops)" in joined
    cached = emb_svc.upgrade_to_pgvector(db)           # 幂等：第二次不重复 DDL
    assert cached["cached"] is True
    assert joined == "\n".join(db.sql)


def test_upgrade_failure_degrades_honestly():
    db = _FakePGDB(fail_on="CREATE EXTENSION")
    out = emb_svc.upgrade_to_pgvector(db)
    assert out["upgraded"] is False and out["dim"] is None
    assert db.rolled_back is True


class _WideFakeLLM:
    """1024 维假向量，匹配 pgvector 列维度。"""

    def embed(self, texts):
        return [[0.5] * 1024 for _ in texts]


def _seed_product(session):
    comp = Competitor(name="xTool", domain="xtool.com")
    session.add(comp)
    session.flush()
    store = Store(competitor_id=comp.id, url="https://xtool.com")
    session.add(store)
    session.flush()
    p = Product(store_id=store.id, external_id="a", handle="d1", title="Laser engraver", price=999)
    session.add(p)
    session.commit()
    return p


def test_write_path_syncs_vector_column(session, monkeypatch):
    monkeypatch.setattr(emb_svc, "get_llm", lambda: _WideFakeLLM())
    monkeypatch.setattr(emb_svc, "_vector_dim", lambda db: 1024)
    _seed_product(session)
    calls = []
    orig_execute = session.execute

    def _spy(stmt, params=None, **kw):
        s = str(stmt)
        calls.append(s)
        if "UPDATE embeddings SET vector" in s:
            return _FakeResult()                      # sqlite 无 vector 列：只记录不执行
        return orig_execute(stmt, params)

    monkeypatch.setattr(session, "execute", _spy)
    out = emb_svc.ensure_embeddings(session, kinds=("product",), limit=5)
    assert out["embedded"] == 1
    vector_updates = [s for s in calls if "UPDATE embeddings SET vector = CAST(" in s]
    assert len(vector_updates) == 1
    row = session.query(Embedding).one()
    assert row.dim == 1024 and row.vector_json.startswith("[")


def test_search_uses_pgvector_engine(session, monkeypatch):
    p = _seed_product(session)
    session.add(Embedding(entity_type="product", entity_id=p.id, model="bge-m3",
                          vector_json="[0.5]", dim=1024))
    session.commit()
    monkeypatch.setattr(emb_svc, "get_llm", lambda: _WideFakeLLM())
    monkeypatch.setattr(emb_svc, "_vector_dim", lambda db: 1024)
    captured = {}
    orig_execute = session.execute

    def _fake_execute(stmt, params=None, **kw):
        s = str(stmt)
        if "vector <=>" not in s:                        # ORM 补水等其余查询放行
            return orig_execute(stmt, params, **kw)
        captured["sql"] = s
        assert "vector_json" not in s                     # PG 路径不再读文本列
        return _FakeResult(rows=[{"id": 1, "entity_type": "product",
                                  "entity_id": p.id, "score": 0.88}])

    monkeypatch.setattr(session, "execute", _fake_execute)
    monkeypatch.setattr(session, "scalar", lambda *a, **k: 1)
    out = emb_svc.semantic_search(session, "laser cutter")
    assert out["engine"] == "pgvector" and out["indexed"] == 1
    assert "ORDER BY vector <=> CAST(:q AS vector)" in captured["sql"]
    assert "IN (__[POSTCOMPILE_kinds])" in captured["sql"]
    hit = out["results"][0]
    assert hit["title"] == "Laser engraver" and hit["score"] == 0.88
    assert "xTool" in hit["snippet"]


def test_search_falls_back_when_dim_mismatch(session, monkeypatch):
    class _SmallLLM:
        def embed(self, texts):
            return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(emb_svc, "get_llm", lambda: _SmallLLM())
    monkeypatch.setattr(emb_svc, "_vector_dim", lambda db: 1024)   # 列 1024 ≠ query 2 维
    p = _seed_product(session)
    session.add(Embedding(entity_type="product", entity_id=p.id, model="bge-m3",
                          vector_json="[1.0, 0.0]", dim=2))
    session.commit()
    out = emb_svc.semantic_search(session, "laser")
    assert out["engine"] == "python"                    # 维度不匹配诚实回退
    assert out["results"][0]["title"] == "Laser engraver"
