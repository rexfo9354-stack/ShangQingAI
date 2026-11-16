"""价格监测 429 治理：店铺级冷却 + 每店状态外显（§17.2）。"""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import all_models  # noqa: F401  确保全部表注册
from app.models.competitor import Competitor, Store
from app.services import price_monitor as pm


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
def stores(session, monkeypatch, request):
    comp = Competitor(name="Demo", domain="demo.example", is_shopify=True)
    session.add(comp)
    session.flush()
    s1 = Store(competitor_id=comp.id, url="https://a.example")
    s2 = Store(competitor_id=comp.id, url="https://b.example")
    session.add_all([s1, s2])
    session.commit()

    @contextmanager
    def _session_local():
        yield session

    fallback_on = bool(getattr(request, "param", False))
    cfg = SimpleNamespace(
        crawler_store_delay_seconds=0.0,
        crawler_rate_limit_cooldown_minutes=15.0,
        price_monitor_minutes=5,
        crawler_proxy_url="",
        price_monitor_enabled=True,
        crawler_html_fallback_enabled=fallback_on,
        crawler_html_fallback_limit=5,
        crawler_html_fallback_minutes=60,
    )
    monkeypatch.setattr(pm, "_cfg", cfg)
    monkeypatch.setattr(pm, "SessionLocal", _session_local)
    pm._STATE["stores"].clear()
    return s1, s2


def test_rate_limited_store_does_not_abort_round(stores, monkeypatch):
    """首店 429 只冷却首店，第二家店铺继续采集。"""
    s1, s2 = stores
    calls: list[str] = []

    def fake_sync(session, store):
        calls.append(store.url)
        if store.url == s1.url:
            return {"total_raw": 0, "synced": 0, "failed": 0, "reason": "rate_limited"}
        return {"total_raw": 3, "synced": 3, "failed": 0, "reason": ""}

    monkeypatch.setattr(pm, "sync_shopify_store_prices", fake_sync)
    stats = pm.run_price_monitor()

    assert calls == [s1.url, s2.url]          # 没有因 429 中止整轮
    assert stats["rate_limited_stores"] == [s1.url]
    assert stats["synced"] == 3
    assert pm._STATE["stores"][str(s1.id)]["last_reason"] == "rate_limited"


def test_cooldown_skips_only_that_store_next_round(stores, monkeypatch):
    s1, s2 = stores
    calls: list[str] = []

    def fake_sync(session, store):
        calls.append(store.url)
        if store.url == s1.url:
            return {"total_raw": 0, "synced": 0, "failed": 0, "reason": "rate_limited"}
        return {"total_raw": 2, "synced": 2, "failed": 0, "reason": ""}

    monkeypatch.setattr(pm, "sync_shopify_store_prices", fake_sync)
    pm.run_price_monitor()
    second = pm.run_price_monitor()

    # 第二轮只有未冷却的 b 店发请求
    assert calls == [s1.url, s2.url, s2.url]
    assert second["skipped"] == 1
    assert s1.url not in second["rate_limited_stores"]
    state = pm.monitor_state()
    cache = {int(s["store_id"]): s for s in state["stores"]}
    assert cache[s1.id]["cooldown_remaining_seconds"] > 0
    assert cache[s2.id]["cooldown_remaining_seconds"] == 0
    assert state["proxy_enabled"] is False


def test_rate_limit_reason_of_second_store_keeps_first_success(stores, monkeypatch):
    s1, s2 = stores
    calls: list[str] = []

    def fake_sync(session, store):
        calls.append(store.url)
        if store.url == s2.url:
            return {"total_raw": 0, "synced": 0, "failed": 0, "reason": "rate_limited"}
        return {"total_raw": 1, "synced": 1, "failed": 0, "reason": ""}

    monkeypatch.setattr(pm, "sync_shopify_store_prices", fake_sync)
    stats = pm.run_price_monitor()

    assert calls == [s1.url, s2.url]
    assert stats["rate_limited_stores"] == [s2.url]
    assert stats["synced"] == 1
    cache = {int(s["store_id"]): s for s in pm.monitor_state()["stores"]}
    assert cache[s1.id]["last_ok"] is True
    assert cache[s2.id]["last_ok"] is False


@pytest.mark.parametrize("stores", [True], indirect=True)
def test_store_being_crawled_is_skipped(stores, monkeypatch):
    """全店采集中：价格监测跳过该店，避免并发 upsert 同一批商品。"""
    s1, s2 = stores
    from app.services import crawl_guard

    calls: list[str] = []

    def fake_sync(session, store):
        calls.append(store.url)
        return {"total_raw": 1, "synced": 1, "failed": 0, "reason": ""}

    monkeypatch.setattr(pm, "sync_shopify_store_prices", fake_sync)
    crawl_guard.mark_crawling(s1.id)
    try:
        stats = pm.run_price_monitor()
    finally:
        crawl_guard.clear_crawling(s1.id)

    assert calls == [s2.url]
    assert stats["skipped"] == 1
    assert pm._STATE["stores"][str(s1.id)]["last_reason"] == "crawling"


@pytest.mark.parametrize("stores", [True], indirect=True)
def test_rate_limited_store_uses_fallback_channel(stores, monkeypatch):
    """products.json 429 后走 suggest/HTML 兜底，价格仍有更新。"""
    s1, s2 = stores
    import app.crawler.shopify_fallback as fb

    calls: list[str] = []
    fb_calls: list[int] = []

    def fake_sync(session, store):
        calls.append(store.url)
        if store.url == s1.url:
            return {"total_raw": 0, "synced": 0, "failed": 0, "reason": "rate_limited"}
        return {"total_raw": 2, "synced": 2, "failed": 0, "reason": ""}

    def fake_fallback(session, store, limit=20):
        fb_calls.append(store.id)
        return {"checked": 5, "synced": 3, "failed": 2, "by_suggest": 3, "by_html": 0}

    monkeypatch.setattr(pm, "sync_shopify_store_prices", fake_sync)
    monkeypatch.setattr(fb, "sync_store_prices_via_fallback", fake_fallback)
    stats = pm.run_price_monitor()

    assert fb_calls == [s1.id]               # 只有被限流的店铺走兜底
    assert stats["fallback_synced"] == 3
    assert stats["synced"] == 5              # 2 家 JSON + 3 兜底
    entry = pm._STATE["stores"][str(s1.id)]
    assert entry["last_reason"] == "fallback"
    assert entry["data_source"] == "suggest"
    assert entry["last_ok"] is True


@pytest.mark.parametrize("stores", [True], indirect=True)
def test_fallback_is_throttled_per_store(stores, monkeypatch):
    """同店兜底按间隔节流：冷却期内第二轮不再重复抓取。"""
    s1, s2 = stores
    import app.crawler.shopify_fallback as fb

    fb_calls: list[int] = []

    def fake_sync(session, store):
        if store.url == s1.url:
            return {"total_raw": 0, "synced": 0, "failed": 0, "reason": "rate_limited"}
        return {"total_raw": 1, "synced": 1, "failed": 0, "reason": ""}

    def fake_fallback(session, store, limit=20):
        fb_calls.append(store.id)
        return {"checked": 1, "synced": 1, "failed": 0, "by_suggest": 1, "by_html": 0}

    monkeypatch.setattr(pm, "sync_shopify_store_prices", fake_sync)
    monkeypatch.setattr(fb, "sync_store_prices_via_fallback", fake_fallback)
    pm.run_price_monitor()
    second = pm.run_price_monitor()

    assert fb_calls == [s1.id]               # 第二轮命中节流
    assert second["skipped"] == 1
    assert second["fallback_synced"] == 0
