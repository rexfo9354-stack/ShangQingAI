"""辅助调度任务：SEO 采集 / Embedding 增量补建 / 广告在线采集（§17.3）。"""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import all_models  # noqa: F401
from app.models.competitor import Competitor
from app.services import scheduler as sch


@pytest.fixture()
def session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


@pytest.fixture()
def env(session, monkeypatch):
    @contextmanager
    def _session_local():
        yield session

    cfg = SimpleNamespace(
        seo_schedule_enabled=True,
        seo_schedule_minutes=1440,
        seo_schedule_limit=3,
        embed_index_enabled=True,
        embed_index_minutes=60,
        embed_index_limit=2,
        embed_backfill_on_startup=False,
        ads_online_enabled=True,
        ads_online_minutes=1440,
        ads_online_limit=10,
        pop_default_geo="US",
        in_process_scheduler=True,
    )
    monkeypatch.setattr(sch, "_cfg", cfg)
    monkeypatch.setattr(sch, "SessionLocal", _session_local)
    monkeypatch.setattr(sch, "init_db", lambda: None)
    return cfg


def test_job_seo_crawl_iterates_competitors(session, env, monkeypatch):
    session.add_all([Competitor(name="A", domain="a.example"), Competitor(name="B", domain="b.example")])
    session.commit()
    calls: list[int] = []

    def fake_crawl(session, cid, limit=10, crawl_products=True):
        calls.append(cid)
        return {"competitor": "x", "stats": {"pages": 3, "failed": 1}}

    monkeypatch.setattr("app.crawler.web.crawl_competitor_seo", fake_crawl)
    sch.job_seo_crawl()

    assert len(calls) == 2


def test_job_embed_index_incremental_single_batch(env, monkeypatch):
    import app.services.embeddings as emb

    seq = iter([{"available": True, "embedded": 2}, {"available": True, "embedded": 2}])
    monkeypatch.setattr(emb, "ensure_embeddings", lambda db, limit=200: next(seq))
    out = sch.job_embed_index(full=False)
    assert out["embedded"] == 2 and out["batches"] == 1


def test_job_embed_index_full_loops_until_empty(env, monkeypatch):
    import app.services.embeddings as emb

    seq = iter([
        {"available": True, "embedded": 2},
        {"available": True, "embedded": 2},
        {"available": True, "embedded": 0},
    ])
    monkeypatch.setattr(emb, "ensure_embeddings", lambda db, limit=200: next(seq))
    out = sch.job_embed_index(full=True)
    assert out["embedded"] == 4 and out["batches"] == 3


def test_job_embed_index_unavailable_does_not_raise(env, monkeypatch):
    import app.services.embeddings as emb

    monkeypatch.setattr(
        emb, "ensure_embeddings",
        lambda db, limit=200: {"available": False, "embedded": 0, "detail": "模型未就绪"},
    )
    out = sch.job_embed_index(full=True)
    assert out["embedded"] == 0 and out["batches"] == 0


def test_job_ads_online_skips_without_token(env, monkeypatch):
    import app.services.external_fetch as ext

    called: list[str] = []
    snapshots: list[int] = []
    monkeypatch.setattr(ext, "integrations_status", lambda: {"meta_ad_library": {"configured": False}})
    monkeypatch.setattr(ext, "fetch_external_sources", lambda *a, **k: called.append("fetch") or {})
    monkeypatch.setattr(sch, "snapshot_all_ads", lambda db: snapshots.append(1) or 0)

    sch.job_ads_online()

    assert called == []       # 未配置 token：不发外部请求
    assert snapshots == []    # 也不写快照


def test_job_ads_online_collects_and_snapshots(session, env, monkeypatch):
    import app.services.external_fetch as ext

    session.add(Competitor(name="MetaBrand", domain="meta.example", status="active"))
    session.commit()

    monkeypatch.setattr(ext, "integrations_status", lambda: {"meta_ad_library": {"configured": True}})
    calls: list[dict] = []

    def fake_fetch(db, query, sources=None, geo=None, competitor_id=None):
        calls.append({"query": query, "sources": sources})
        return {"ok": True, "sources": {"meta_ad_library": {"error": None, "ads_import": {"added": 1}}}}

    monkeypatch.setattr(ext, "fetch_external_sources", fake_fetch)
    snapshots: list[int] = []
    monkeypatch.setattr(sch, "snapshot_all_ads", lambda db: snapshots.append(1) or 0)

    sch.job_ads_online()

    assert len(calls) == 1 and calls[0]["query"] == "MetaBrand"
    assert calls[0]["sources"] == ["meta_ad_library"]
    assert len(snapshots) == 1


class FakeScheduler:
    def __init__(self):
        self.jobs: dict[str, dict] = {}

    def add_job(self, func, trigger, id, **kwargs):
        self.jobs[id] = {"func": func, "trigger": trigger, **kwargs}


def test_register_aux_jobs_registers_three_jobs(env, monkeypatch):
    threads: list[str] = []

    class FakeThread:
        def __init__(self, target=None, kwargs=None, name=None, daemon=None):
            self.name, self.target, self.kwargs = name, target, kwargs or {}

        def start(self):
            threads.append(self.name)

    monkeypatch.setattr(sch.threading, "Thread", FakeThread)
    sched = FakeScheduler()
    sch.register_aux_jobs(sched)

    assert set(sched.jobs) == {"seo_crawl", "embed_index", "ads_online"}
    assert sched.jobs["seo_crawl"]["max_instances"] == 1
    assert threads == []          # 本用例关闭了启动补建，不应起线程


def test_register_aux_jobs_startup_backfill_thread(env, monkeypatch):
    env.embed_backfill_on_startup = True
    threads: list[str] = []

    class FakeThread:
        def __init__(self, target=None, kwargs=None, name=None, daemon=None):
            self.name, self.target, self.kwargs = name, target, kwargs or {}

        def start(self):
            threads.append(self.name)

    monkeypatch.setattr(sch.threading, "Thread", FakeThread)
    sch.register_aux_jobs(FakeScheduler())
    assert threads == ["embed_backfill"]


def test_register_aux_jobs_respects_flags(env, monkeypatch):
    env.seo_schedule_enabled = False
    env.embed_index_enabled = False
    env.ads_online_enabled = False
    sched = FakeScheduler()
    sch.register_aux_jobs(sched)
    assert sched.jobs == {}
