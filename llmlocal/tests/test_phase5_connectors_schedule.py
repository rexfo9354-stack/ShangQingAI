"""Phase 5–8 平台调度与管理面板后端验收：

- 店铺按竞品 platform 归类（未知平台保持 Shopify 兼容行为）；
- 平台采集计划受连接器开关与独立间隔控制；
- sync_platform 聚合多家店铺，单店失败不影响其它店铺；
- 管理面板依赖的 `/api/connectors` 返回各平台采集频率。
"""

import importlib
import json
import types
from dataclasses import asdict

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_config
from app.models import all_models  # noqa: F401
from app.models.competitor import Competitor, Store
from app.models.product import Product
from app.services.connector_sync import stores_for_platform, sync_platform
from app.services.scheduler import platform_crawl_plan


@pytest.fixture()
def session():
    from app.db import Base

    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    S = sessionmaker(bind=engine)
    s = S()
    yield s
    s.close()


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    mutable = types.SimpleNamespace(**asdict(get_config()))
    mutable.connector_feed_dir = str(tmp_path)
    mutable.connector_shopify_enabled = True
    mutable.connector_amazon_enabled = False
    mutable.connector_ebay_enabled = False
    mutable.connector_walmart_enabled = False
    mutable.crawl_schedule_minutes = 1440
    mutable.crawl_schedule_shopify_minutes = 1440
    mutable.crawl_schedule_amazon_minutes = 1440
    mutable.crawl_schedule_ebay_minutes = 1440
    mutable.crawl_schedule_walmart_minutes = 1440
    base_mod = importlib.import_module("app.crawler.connectors.base")
    monkeypatch.setattr(base_mod, "get_config", lambda: mutable)
    return mutable


def _add_competitor(session, name, platform):
    comp = Competitor(name=name, domain=f"{name}.com", platform=platform)
    session.add(comp)
    session.flush()
    store = Store(competitor_id=comp.id, url=f"https://{name}.example.com")
    session.add(store)
    session.commit()
    return comp, store


def _write_feed(cfg, platform, domain, items):
    from pathlib import Path

    d = Path(cfg.connector_feed_dir) / platform
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{domain}.json").write_text(json.dumps({"products": items}), encoding="utf-8")


# ---------------------------------------------------------------------------
# 店铺归类
# ---------------------------------------------------------------------------

def test_stores_for_platform_groups_and_keeps_shopify_compat(session):
    _add_competitor(session, "legacy", "")
    _add_competitor(session, "woo", "woocommerce")
    _add_competitor(session, "shp", "shopify")
    _add_competitor(session, "amz", "amazon")
    _add_competitor(session, "eb", "ebay")
    _add_competitor(session, "wm", "walmart")

    shopify_urls = {s.url for s in stores_for_platform(session, "shopify")}
    assert len(shopify_urls) == 3
    assert "https://amz.example.com" not in shopify_urls
    assert {s.url for s in stores_for_platform(session, "amazon")} == {"https://amz.example.com"}
    assert {s.url for s in stores_for_platform(session, "ebay")} == {"https://eb.example.com"}
    assert {s.url for s in stores_for_platform(session, "walmart")} == {"https://wm.example.com"}


# ---------------------------------------------------------------------------
# 平台采集计划
# ---------------------------------------------------------------------------

def test_platform_crawl_plan_respects_toggle_and_interval(cfg):
    cfg.crawl_schedule_shopify_minutes = 60
    cfg.crawl_schedule_amazon_minutes = 120
    cfg.connector_amazon_enabled = True
    cfg.crawl_schedule_ebay_minutes = 30       # 开关关闭 → 不排程
    cfg.crawl_schedule_walmart_minutes = 0      # 间隔 0 → 不排程

    plan = platform_crawl_plan(cfg)
    assert [(i["platform"], i["minutes"], i["job_id"]) for i in plan] == [
        ("shopify", 60, "crawl_stores_shopify"),
        ("amazon", 120, "crawl_stores_amazon"),
    ]


def test_platform_crawl_plan_empty_when_all_disabled(cfg):
    cfg.connector_shopify_enabled = False
    assert platform_crawl_plan(cfg) == []


# ---------------------------------------------------------------------------
# 平台批量同步
# ---------------------------------------------------------------------------

def test_sync_platform_disabled_returns_reason(session):
    _add_competitor(session, "amz", "amazon")
    out = sync_platform(session, "amazon")
    assert out["ok"] is False and out["error"] == "connector_disabled"
    assert out["stores"] == 0


def test_sync_platform_aggregates_stores(session, cfg):
    cfg.connector_amazon_enabled = True
    _add_competitor(session, "amz1", "amazon")
    _add_competitor(session, "amz2", "amazon")
    _write_feed(cfg, "amazon", "amz1.example.com", [
        {"asin": "A1", "title": "Item A1", "price": 100.0},
    ])
    _write_feed(cfg, "amazon", "amz2.example.com", [
        {"asin": "A2", "title": "Item A2", "price": 200.0},
    ])
    out = sync_platform(session, "amazon")
    assert out["ok"] and out["stores"] == 2 and out["upserted"] == 2
    assert len(out["results"]) == 2 and all(r["ok"] for r in out["results"])
    assert {p.external_id for p in session.scalars(select(Product)).all()} == {"A1", "A2"}


def test_sync_platform_one_store_failure_does_not_block_others(session, cfg):
    cfg.connector_amazon_enabled = True
    _, s1 = _add_competitor(session, "amz1", "amazon")
    _, s2 = _add_competitor(session, "amz2", "amazon")
    _write_feed(cfg, "amazon", "amz2.example.com", [
        {"asin": "A2", "title": "Item A2", "price": 200.0},
    ])
    out = sync_platform(session, "amazon")
    assert out["upserted"] == 1 and out["failed"] >= 0
    results = {r["store_id"]: r for r in out["results"]}
    assert results[s2.id]["ok"] is True
    assert results[s1.id]["ok"] is False


def test_sync_all_endpoint_disabled_returns_400_not_500(session):
    from fastapi.testclient import TestClient

    import api.main as main_mod
    from app.db import get_db

    def _override_db():
        yield session

    main_mod.app.dependency_overrides[get_db] = _override_db
    try:
        resp = TestClient(main_mod.app).post("/api/connectors/amazon/sync-all", json={"max_products": 0})
    finally:
        main_mod.app.dependency_overrides.pop(get_db, None)
    assert resp.status_code == 400
    assert "已关闭" in resp.json()["detail"]


def test_sync_all_endpoint_delegates_to_service(session, monkeypatch):
    """回归：路由函数曾与 service 同名导致 TypeError 500。"""
    from fastapi.testclient import TestClient

    import api.main as main_mod
    import app.crawler.shopify as shopify_mod
    from app.db import get_db

    _add_competitor(session, "shp", "shopify")
    monkeypatch.setattr(shopify_mod, "crawl_shopify_store", lambda s, st, **kw: {"upserted": 2})

    def _override_db():
        yield session

    main_mod.app.dependency_overrides[get_db] = _override_db
    try:
        resp = TestClient(main_mod.app).post("/api/connectors/shopify/sync-all", json={"max_products": 0})
    finally:
        main_mod.app.dependency_overrides.pop(get_db, None)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["platform"] == "shopify" and body["stores"] == 1 and body["upserted"] == 2


# ---------------------------------------------------------------------------
# 采集 UA（Shopify 429 修复）与提示透传
# ---------------------------------------------------------------------------

def test_crawler_ua_default_is_transparent_bot(monkeypatch):
    from app.config import AppConfig

    monkeypatch.delenv("CRAWLER_USER_AGENT", raising=False)
    cfg = AppConfig.load()
    assert cfg.crawler_user_agent == "CompetitorRadar/1.0"
    assert "Chrome/" not in cfg.crawler_user_agent


def test_crawler_ua_env_override(monkeypatch):
    from app.config import AppConfig

    monkeypatch.setenv("CRAWLER_USER_AGENT", "MyBot/2.0")
    assert AppConfig.load().crawler_user_agent == "MyBot/2.0"


def test_crawler_client_uses_browser_fingerprint_pool(cfg, monkeypatch):
    from app.crawler import client

    monkeypatch.setattr(client, "_cfg", cfg)
    with client.make_client() as c:
        ua = c.headers["User-Agent"]
        # 浏览器指纹池的 UA（Chrome/Edge/Safari/Firefox），不应是 httpx 默认 python-httpx
        assert not ua.startswith("python-httpx/"), f"UA must not be httpx default, got {ua}"
        assert ua in {s["User-Agent"] for s in client._UA_SET}, f"UA should come from fingerprint pool, got {ua}"


# ---------------------------------------------------------------------------
# Shopify products.json 429 限流治理：退避重试 / 持续限流跳过 / 减少变体探测
# ---------------------------------------------------------------------------

def _fake_shopify_client(statuses):
    """构造按顺序返回指定状态码的假 client（最后一项重复返回）。"""
    class FakeResp:
        def __init__(self, status, headers=None, payload=None):
            self.status_code = status
            self.headers = headers or {}
            self._payload = payload or {}

        def json(self):
            return self._payload

    class FakeClient:
        def __init__(self):
            self.calls = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, *args, **kwargs):
            idx = min(self.calls, len(statuses) - 1)
            self.calls += 1
            status, headers, payload = statuses[idx]
            return FakeResp(status, headers, payload)

    return FakeClient()


def test_fetch_products_json_retries_429_then_succeeds(monkeypatch):
    from app.crawler import shopify

    sleeps = []
    client = _fake_shopify_client([
        (429, {"retry-after": "2"}, {}),
        (200, {}, {"products": [{"id": 1, "title": "demo"}]}),
    ])
    monkeypatch.setattr(shopify, "make_client", lambda *a, **k: client)
    monkeypatch.setattr(shopify.time, "sleep", lambda s: sleeps.append(s))

    items = shopify.fetch_products_json("https://demo.com")

    assert [p["id"] for p in items] == [1]
    assert client.calls == 2
    assert sleeps and sleeps[0] == 2.0


def test_fetch_products_json_skips_after_persistent_429(monkeypatch):
    from app.crawler import shopify

    sleeps = []
    client = _fake_shopify_client([(429, {}, {})])
    monkeypatch.setattr(shopify, "make_client", lambda *a, **k: client)
    monkeypatch.setattr(shopify.time, "sleep", lambda s: sleeps.append(s))

    items = shopify.fetch_products_json("https://demo.com")

    assert items == []
    assert client.calls == shopify._cfg.crawler_retry_max + 1
    assert len(sleeps) == shopify._cfg.crawler_retry_max


def test_fetch_products_json_resolved_skips_variant_probe(monkeypatch):
    from app.crawler import shopify

    monkeypatch.setattr(
        shopify,
        "_fetch_products_json_with_reason",
        lambda base: ([{"id": base}], "") if base == "https://demo.com" else ([], ""),
    )

    def _should_not_probe(base):
        raise AssertionError("根域名已命中，不应再探测 www/apex 变体")

    monkeypatch.setattr(shopify, "resolve_shopify_store_url", _should_not_probe)

    items, base = shopify.fetch_products_json_resolved("https://demo.com")

    assert items and base == "https://demo.com"


def test_fetch_products_json_resolved_stops_when_rate_limited(monkeypatch):
    from app.crawler import shopify

    monkeypatch.setattr(
        shopify,
        "_fetch_products_json_with_reason",
        lambda base: ([], "rate_limited"),
    )

    def _should_not_probe(base):
        raise AssertionError("已确认限流，不应继续探测变体")

    monkeypatch.setattr(shopify, "resolve_shopify_store_url", _should_not_probe)

    items, base, reason = shopify.fetch_products_json_resolved_with_reason("https://demo.com")

    assert items == []
    assert base == "https://demo.com"
    assert reason == "rate_limited"


def test_connector_status_live_after_credentials(cfg, monkeypatch):
    from app.crawler.connectors import get_connector
    import app.crawler.connectors.base as base

    cfg.connector_amazon_enabled = True
    cfg.connector_feed_dir = str(__import__("pathlib").Path(cfg.connector_feed_dir) / "empty")
    monkeypatch.setattr(base, "get_config", lambda: cfg)
    monkeypatch.setenv("AMAZON_PAAPI_ACCESS_KEY", "test_access")
    monkeypatch.setenv("AMAZON_PAAPI_SECRET_KEY", "test_secret")
    monkeypatch.setenv("AMAZON_PARTNER_TAG", "test_tag")
    st = get_connector("amazon").status()
    assert st.credentials_configured is True
    assert st.status == "live"
    monkeypatch.delenv("AMAZON_PAAPI_ACCESS_KEY")
    assert get_connector("amazon").status().status != "live"


def test_sync_platform_surfaces_hint_when_no_data(session, cfg):
    cfg.connector_amazon_enabled = True
    _add_competitor(session, "amz", "amazon")
    out = sync_platform(session, "amazon")
    assert out["ok"] is False and out["stores"] == 1
    assert "缺少离线快照" in out["hint"]
    assert "缺少离线快照" in out["results"][0]["hint"]


def test_connectors_api_includes_crawl_interval(session, cfg, monkeypatch):
    from fastapi.testclient import TestClient

    import api.main as main_mod
    from app.db import get_db

    def _override_db():
        yield session

    main_mod.app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(main_mod.app)
        resp = client.get("/api/connectors")
    finally:
        main_mod.app.dependency_overrides.pop(get_db, None)
    assert resp.status_code == 200
    rows = resp.json()["connectors"]
    assert {r["platform"] for r in rows} == {"shopify", "amazon", "ebay", "walmart"}
    assert all("crawl_interval_minutes" in r for r in rows)
