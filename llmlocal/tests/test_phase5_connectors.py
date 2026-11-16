"""Phase 5–8 平台 Connector 验收：注册表 / 平台解析 / 离线快照降级 / 统一落库。

不发起任何真实网络请求：Amazon/eBay/Walmart 全部走本地快照；Shopify 用打桩验证委托。
"""

import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import importlib
import types
from dataclasses import asdict

from app.config import get_config
from app.crawler.connectors import all_connectors, connector_statuses, detect_connector, get_connector
from app.crawler.connectors.base import Connector, contract_violations, make_normalized
from app.models import all_models  # noqa: F401
from app.models.competitor import Competitor, Store
from app.models.product import Product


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
def store(session):
    comp = Competitor(name="acme", domain="acme.com", platform="unknown")
    session.add(comp)
    session.flush()
    st = Store(competitor_id=comp.id, url="https://acme.example.com", currency="USD")
    session.add(st)
    session.commit()
    return st


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    """可变配置替身：base 模块动态 get_config()，测试可翻转各平台开关。"""
    mutable = types.SimpleNamespace(**asdict(get_config()))
    mutable.connector_feed_dir = str(tmp_path)
    mutable.connector_shopify_enabled = True
    mutable.connector_amazon_enabled = False
    mutable.connector_ebay_enabled = False
    mutable.connector_walmart_enabled = False
    base_mod = importlib.import_module("app.crawler.connectors.base")
    monkeypatch.setattr(base_mod, "get_config", lambda: mutable)
    return mutable


@pytest.fixture()
def feed_dir(cfg):
    from pathlib import Path

    return Path(cfg.connector_feed_dir)


def _write_feed(feed_dir, platform, domain, payload):
    d = feed_dir / platform
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{domain}.json").write_text(json.dumps(payload), encoding="utf-8")


# ---------------------------------------------------------------------------
# 注册表 / 识别 / 状态
# ---------------------------------------------------------------------------

def test_registry_order_follows_rollout_plan():
    platforms = [c.platform for c in all_connectors()]
    assert platforms == ["shopify", "amazon", "ebay", "walmart"]
    assert get_connector("amazon").label == "Amazon"
    with pytest.raises(ValueError):
        get_connector("aliexpress")


def test_detect_platform_by_url():
    assert detect_connector("https://www.amazon.com/dp/B0001").platform == "amazon"
    assert detect_connector("https://www.ebay.com/itm/123").platform == "ebay"
    assert detect_connector("https://www.walmart.com/ip/456").platform == "walmart"


def test_status_reflects_disable_credentials_and_feed(cfg, feed_dir):
    # 默认关闭
    assert get_connector("amazon").status().status == "disabled"
    cfg.connector_amazon_enabled = True
    st = get_connector("amazon").status("https://acme.example.com")
    assert st.status == "needs_credentials"
    assert "AMAZON_PAAPI_ACCESS_KEY" in st.note

    _write_feed(feed_dir, "amazon", "acme.example.com", {"products": [
        {"asin": "B01", "title": "Laser A", "price": 199.0, "list_price": 249.0, "brand": "Acme"},
    ]})
    st2 = get_connector("amazon").status("https://acme.example.com")
    assert st2.status == "offline" and st2.feed_available
    assert connector_statuses("https://acme.example.com")[0]["platform"] == "shopify"


# ---------------------------------------------------------------------------
# Amazon / eBay / Walmart 解析与落库
# ---------------------------------------------------------------------------

def test_amazon_feed_sync_creates_products(session, store, cfg, feed_dir):
    cfg.connector_amazon_enabled = True
    _write_feed(feed_dir, "amazon", "acme.example.com", {"products": [
        {"asin": "B0A1", "title": "Laser Engraver A1", "price": 299, "list_price": 379,
         "brand": "Acme", "category": "Laser Engravers", "images": ["https://img/a1.jpg"]},
        {"asin": "B0A2", "title": "Laser Engraver A2", "price": "249.50", "msrp": "329.00",
         "brand": "Acme", "category": "Laser Engravers"},
        {"asin": "B0A3", "title": "无价格样本"},
    ]})
    out = get_connector("amazon").sync(session, store)
    assert out["ok"] and out["upserted"] == 2 and out["failed"] == 0
    prods = session.scalars(select(Product)).all()
    assert {p.external_id for p in prods} == {"B0A1", "B0A2"}
    p1 = next(p for p in prods if p.external_id == "B0A1")
    assert p1.price == 299 and p1.compare_at_price == 379
    assert p1.vendor == "Acme" and p1.product_type == "Laser Engravers"
    assert p1.url.endswith("/dp/B0A1")
    comp = session.get(Competitor, store.competitor_id)
    assert comp.platform == "amazon" and comp.product_count == 2
    assert store.last_crawl_at is not None


def test_ebay_feed_parses_dict_price_and_was_price(session, store, cfg, feed_dir):
    cfg.connector_ebay_enabled = True
    _write_feed(feed_dir, "ebay", "acme.example.com", {"items": [
        {"itemId": "v1|100|0", "title": "Rotary Roller", "price": {"value": 89.99, "currency": "USD"},
         "was_price": 129.99, "seller": "acme-store", "categoryPath": "Craft Tools",
         "image": {"imageUrl": "https://img/roller.jpg"}},
    ]})
    out = get_connector("ebay").sync(session, store)
    assert out["upserted"] == 1
    p = session.scalars(select(Product)).one()
    assert p.price == 89.99 and p.compare_at_price == 129.99
    assert p.vendor == "acme-store" and p.product_type == "Craft Tools"
    assert p.handle  # 自动 slug


def test_walmart_feed_uses_msrp_and_brand(session, store, cfg, feed_dir):
    cfg.connector_walmart_enabled = True
    _write_feed(feed_dir, "walmart", "acme.example.com", [
        {"item_id": "W1", "name": "Honeycomb Laser Bed", "salePrice": "129.00",
         "msrp": "199.00", "brand": "Acme", "category": "Laser Accessories",
         "images": ["https://img/bed.jpg"]},
    ])
    out = get_connector("walmart").sync(session, store)
    assert out["upserted"] == 1
    p = session.scalars(select(Product)).one()
    assert p.external_id == "W1" and p.price == 129.0 and p.compare_at_price == 199.0
    assert p.vendor == "Acme" and p.product_type == "Laser Accessories"


# ---------------------------------------------------------------------------
# 降级与开关
# ---------------------------------------------------------------------------

def test_sync_disabled_returns_hint_without_writes(session, store):
    out = get_connector("ebay").sync(session, store)  # 默认关闭
    assert out["ok"] is False and out["error"] == "connector_disabled"
    assert session.scalar(select(Product)) is None


def test_sync_missing_feed_degrades_gracefully(session, store, cfg, feed_dir):
    cfg.connector_walmart_enabled = True
    out = get_connector("walmart").sync(session, store)
    assert out["ok"] is False and out["error"] == "no_data"
    assert "离线快照" in out["hint"]
    assert session.scalar(select(Product)) is None


# ---------------------------------------------------------------------------
# 在线通道（HTTP 打桩，不触网）
# ---------------------------------------------------------------------------

def test_ebay_browse_api_live_path(session, store, cfg, monkeypatch):
    cfg.connector_ebay_enabled = True
    monkeypatch.setenv("EBAY_CLIENT_ID", "cid")
    monkeypatch.setenv("EBAY_CLIENT_SECRET", "secret")
    connector = get_connector("ebay")
    called: dict = {}

    def fake_http(method, url, **kwargs):
        called["url"] = url
        if "oauth2/token" in url:
            return {"access_token": "token-123"}
        return {"itemSummaries": [{
            "itemId": "v1|200|0", "title": "Fiber Laser 30W",
            "price": {"value": 899.0, "currency": "USD"}, "was_price": 999.0,
            "seller": {"username": "acme-laser"}, "categoryPath": "Laser Cutters",
            "itemWebUrl": "https://www.ebay.com/itm/200",
        }]}

    monkeypatch.setattr(connector, "http_json", fake_http)
    store.url = "https://www.ebay.com/str/laserengravers"
    out = connector.sync(session, store)
    assert out["ok"] and out["items"] == 1 and out["upserted"] == 1
    assert "search" in called["url"]
    p = session.scalars(select(Product)).one()
    assert p.external_id == "v1|200|0" and p.price == 899.0
    assert p.vendor == "acme-laser" and p.product_type == "Laser Cutters"


def test_ebay_api_failure_falls_back_to_feed(session, store, cfg, feed_dir, monkeypatch):
    cfg.connector_ebay_enabled = True
    monkeypatch.setenv("EBAY_CLIENT_ID", "cid")
    monkeypatch.setenv("EBAY_CLIENT_SECRET", "secret")
    _write_feed(feed_dir, "ebay", "www.ebay.com", {"items": [
        {"itemId": "F1", "title": "Fallback Item", "price": 59.0},
    ]})
    connector = get_connector("ebay")

    def boom(method, url, **kwargs):
        raise RuntimeError("api_down")

    monkeypatch.setattr(connector, "http_json", boom)
    store.url = "https://www.ebay.com/str/laserengravers"  # 在线失败 → 回落 www.ebay.com 快照
    out = connector.sync(session, store)
    assert out["ok"] and out["upserted"] == 1
    assert session.scalars(select(Product)).one().external_id == "F1"


def test_amazon_paapi_live_path_and_signature(session, store, cfg, monkeypatch):
    cfg.connector_amazon_enabled = True
    monkeypatch.setenv("AMAZON_PAAPI_ACCESS_KEY", "AKIDEXAMPLE")
    monkeypatch.setenv("AMAZON_PAAPI_SECRET_KEY", "secret")
    monkeypatch.setenv("AMAZON_PARTNER_TAG", "acme-20")
    connector = get_connector("amazon")

    headers = connector._sign('{"a":1}', "20260101T000000Z")
    assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20260101/us-east-1/ProductAdvertisingAPI/aws4_request")
    assert "SignedHeaders=content-encoding;content-type;host;x-amz-date;x-amz-target" in headers["Authorization"]
    assert headers["x-amz-target"].endswith("SearchItems")

    def fake_http(method, url, **kwargs):
        assert "paapi5/searchitems" in url
        assert kwargs["raw_body"] and "acme-20" in kwargs["raw_body"]
        return {"SearchResult": {"Items": [{
            "ASIN": "B0LIVE1",
            "DetailPageURL": "https://www.amazon.com/dp/B0LIVE1",
            "ItemInfo": {
                "Title": {"DisplayValue": "CO2 Laser 60W"},
                "ByLineInfo": {"Brand": {"DisplayValue": "Acme"}},
                "Classifications": {"ProductGroup": {"DisplayValue": "Laser Engravers"}},
            },
            "Images": {"Primary": {"Large": {"URL": "https://img/live.jpg"}}},
            "Offers": {"Listings": [{"Price": {"Amount": 1299.0, "Currency": "USD"},
                                     "SavingBasis": {"Amount": 1599.0, "Currency": "USD"}}]},
        }]}}

    monkeypatch.setattr(connector, "http_json", fake_http)
    store.url = "https://www.amazon.com/s?k=laser+engraver"
    out = connector.sync(session, store)
    assert out["ok"] and out["upserted"] == 1
    p = session.scalars(select(Product)).one()
    assert p.external_id == "B0LIVE1" and p.price == 1299.0 and p.compare_at_price == 1599.0
    assert p.vendor == "Acme" and p.product_type == "Laser Engravers"


def test_amazon_feed_when_credentials_missing(session, store, cfg, feed_dir):
    cfg.connector_amazon_enabled = True
    _write_feed(feed_dir, "amazon", "acme.example.com", {"products": [
        {"asin": "B0OFF1", "title": "Offline Item", "price": 99.0},
    ]})
    out = get_connector("amazon").sync(session, store)
    assert out["ok"] and session.scalars(select(Product)).one().external_id == "B0OFF1"


def test_shopify_connector_delegates_to_existing_crawler(session, store, monkeypatch):
    calls = {}

    def fake_crawl(session_, store_, **kwargs):
        calls["store_id"] = store_.id
        calls["kwargs"] = kwargs
        return {"upserted": 3, "total_raw": 3}

    import app.crawler.shopify as shopify_mod

    monkeypatch.setattr(shopify_mod, "crawl_shopify_store", fake_crawl)
    out = get_connector("shopify").sync(session, store, max_products=10)
    assert out["ok"] and out["upserted"] == 3 and out["platform"] == "shopify"
    assert calls["store_id"] == store.id and calls["kwargs"]["max_products"] == 10


# ---------------------------------------------------------------------------
# 落库契约守卫（⑤ 工程债）：不合格条目在 upsert 前被拒，与 DB 错误区分
# ---------------------------------------------------------------------------

class _StubConnector(Connector):
    """打桩连接器：返回预置条目，不触网、不读快照。"""

    platform = "stub"
    label = "Stub"

    def __init__(self, items):
        self._items = items

    @property
    def enabled(self):
        return True

    def fetch_items(self, store_url, *, limit=0):
        return list(self._items)


def test_contract_violations_passes_valid_item():
    assert contract_violations(make_normalized(
        external_id="p1", title="Widget", price=19.9,
    )) == []


def test_contract_violations_catches_missing_and_empty():
    good = make_normalized(external_id="p1", title="Widget", price=19.9)

    miss = dict(good)
    del miss["price"]
    assert any("缺少键 price" in p for p in contract_violations(miss))

    empty = dict(good)
    empty["title"] = "   "
    assert any("title 为空" in p for p in contract_violations(empty))

    empty_ext = dict(good)
    empty_ext["external_id"] = ""
    assert any("external_id 为空" in p for p in contract_violations(empty_ext))


def test_contract_violations_catches_bad_price_and_variants():
    good = make_normalized(external_id="p1", title="Widget", price=19.9)

    bad_price = dict(good)
    bad_price["price"] = "free"
    assert any("price 非数值" in p for p in contract_violations(bad_price))

    bad_variants = dict(good)
    bad_variants["variants"] = {"not": "a list"}
    assert any("variants 不是 list" in p for p in contract_violations(bad_variants))

    assert contract_violations("not-a-dict")  # 非 dict 本身即违规


def test_sync_rejects_contract_violation_without_db_error(session, store, caplog):
    bad = make_normalized(external_id="p-bad", title="Bad", price=10.0)
    del bad["handle"]                      # upsert_product 会 KeyError 的缺键
    good = make_normalized(external_id="p-ok", title="Good", price=20.0)

    with caplog.at_level("WARNING"):
        out = _StubConnector([bad, good]).sync(session, store)

    assert out["items"] == 2
    assert out["upserted"] == 1
    assert out["failed"] == 1
    assert out["contract_rejected"] == 1   # 与通用 DB 错误区分的显式计数
    assert out["ok"] is True
    # 只有合格条目落库
    rows = session.scalars(select(Product)).all()
    assert [p.external_id for p in rows] == ["p-ok"]
    # 日志如实记录被拒条目及原因（warning，不走 log.exception 的 traceback）
    assert any("契约拒绝条目" in r.getMessage() for r in caplog.records)


def test_sync_all_rejected_returns_not_ok(session, store):
    bad = make_normalized(external_id="p-bad", title="Bad", price=10.0)
    del bad["price"]

    out = _StubConnector([bad, bad]).sync(session, store)
    assert out["ok"] is False
    assert out["upserted"] == 0 and out["failed"] == 2
    assert out["contract_rejected"] == 2
    assert session.scalar(select(Product)) is None  # 无任何写入
