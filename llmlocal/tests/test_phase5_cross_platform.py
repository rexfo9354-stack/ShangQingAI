"""Phase 5 增强：跨平台商品关联 / Walmart 在线通道 / 数据质量监控。"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import all_models  # noqa: F401  触发模型注册
from app.models.competitor import Competitor, Store
from app.models.product import Product
from app.services import cross_platform
from app.services.data_quality import data_quality

NOW = datetime.now(timezone.utc)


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


def _add_store(session, name, platform, *, last_crawl=None):
    comp = Competitor(name=name, domain=f"{name}.com", platform=platform)
    session.add(comp)
    session.flush()
    store = Store(competitor_id=comp.id, url=f"https://{name}.com", last_crawl_at=last_crawl)
    session.add(store)
    session.flush()
    return comp, store


def _add_product(session, store, *, ext, title, price, platform, key=None, status="active"):
    p = Product(
        store_id=store.id, external_id=ext, handle=ext, title=title,
        price=price, platform=platform, status=status,
        cross_platform_key=cross_platform.canonical_key("", title) if key is None else key,
    )
    session.add(p)
    return p


# ---------------------------------------------------------------------------
# 跨平台关联
# ---------------------------------------------------------------------------

def test_canonical_key_is_deterministic_and_drops_stopwords():
    assert cross_platform.canonical_key("", "The Honeycomb Laser Bed for Engraver") == \
        "honeycomb-laser-bed-engraver"
    assert cross_platform.canonical_key("", "  Laser   LASER Bed  ") == "laser-bed"
    assert cross_platform.canonical_key("", "") == ""


def test_cross_platform_groups_join_same_title_across_platforms(session):
    _, amazon_store = _add_store(session, "amazon-shop", "amazon")
    _, ebay_store = _add_store(session, "ebay-shop", "ebay")
    _add_product(session, amazon_store, ext="a1", title="Honeycomb Laser Bed 400x400",
                 price=199.0, platform="amazon")
    _add_product(session, ebay_store, ext="e1", title="Honeycomb Laser Bed 400x400",
                 price=249.0, platform="ebay")
    session.commit()

    out = cross_platform.cross_platform_groups(session)
    assert out["count"] == 1
    group = out["groups"][0]
    assert group["platforms"] == ["amazon", "ebay"]
    assert group["platform_count"] == 2
    assert group["price_by_platform"]["amazon"]["median"] == 199.0
    assert group["price_by_platform"]["ebay"]["median"] == 249.0
    assert group["price_spread_pct"] == 25.13
    assert out["platform_pairs"] == {"amazon+ebay": 1}


def test_cross_platform_groups_min_platforms_filters(session):
    _, shop = _add_store(session, "single", "shopify")
    _add_product(session, shop, ext="s1", title="Laser Bed", price=100, platform="shopify")
    _add_product(session, shop, ext="s2", title="Laser Bed", price=120, platform="shopify")
    session.commit()

    out = cross_platform.cross_platform_groups(session, min_platforms=2)
    assert out["count"] == 0

    out = cross_platform.cross_platform_groups(session, min_platforms=1)
    assert out["count"] == 1


# ---------------------------------------------------------------------------
# 数据质量监控
# ---------------------------------------------------------------------------

def test_data_quality_reports_missing_fields_and_stale(session):
    _, good = _add_store(session, "good", "amazon", last_crawl=NOW - timedelta(hours=1))
    _add_product(session, good, ext="g1", title="Laser Bed", price=100, platform="amazon")
    _, bad = _add_store(session, "bad", "shopify", last_crawl=NOW - timedelta(hours=72))
    session.add(Product(
        store_id=bad.id, external_id="b1", handle="b1", title="", price=0,
        platform="", cross_platform_key="", status="active",
    ))
    session.commit()

    out = data_quality(session)
    rows = {r["platform"]: r for r in out["platforms"]}
    assert rows["amazon"]["products"] == 1
    assert rows["amazon"]["missing_price"] == 0
    assert rows["amazon"]["quality_score"] > 90
    assert rows["shopify"]["missing_price"] == 1
    assert rows["shopify"]["missing_title"] == 1
    assert rows["shopify"]["missing_cross_platform_key"] == 1
    assert rows["shopify"]["stale"] is True
    assert "amazon" not in out["totals"]["stale_platforms"]
    assert out["totals"]["missing_cross_platform_key"] == 1


# ---------------------------------------------------------------------------
# Walmart 在线通道
# ---------------------------------------------------------------------------

def test_walmart_query_from_url():
    from app.crawler.connectors.walmart_connector import WalmartConnector

    c = WalmartConnector()
    assert c.query_from_url("https://www.walmart.com/search?q=laser+engraver") == "laser engraver"
    assert c.query_from_url("https://www.walmart.com/browse/honeycomb-laser-bed") == "honeycomb laser bed"


def test_walmart_live_path_uses_affiliate_api(monkeypatch):
    from app.crawler.connectors.walmart_connector import WalmartConnector

    monkeypatch.setenv("WALMART_CONSUMER_ID", "cid")
    monkeypatch.setenv("WALMART_PRIVATE_KEY", "secret")
    c = WalmartConnector()

    calls = []

    def fake_http(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if url.endswith("/token"):
            assert kwargs["auth"] == ("cid", "secret")
            return {"access_token": "tok", "expires_in": 900}
        return {"items": [{
            "itemId": "123", "name": "Laser Engraver", "salePrice": 99.5,
            "categoryName": "Tools", "brand": "Acme",
        }]}

    monkeypatch.setattr(c, "http_json", fake_http)
    items = c.fetch_items("https://www.walmart.com/search?q=laser", limit=1)
    assert items[0]["external_id"] == "123"
    assert items[0]["price"] == 99.5
    assert items[0]["title"] == "Laser Engraver"
    assert any("WM_SEC.ACCESS_TOKEN" in (kw.get("headers") or {}) for _, _, kw in calls)


def test_walmart_falls_back_when_api_errors(monkeypatch):
    from app.crawler.connectors.walmart_connector import WalmartConnector

    monkeypatch.setenv("WALMART_CONSUMER_ID", "cid")
    monkeypatch.setenv("WALMART_PRIVATE_KEY", "secret")
    c = WalmartConnector()

    def boom(*args, **kwargs):
        raise RuntimeError("walmart 503")

    monkeypatch.setattr(c, "http_json", boom)
    # 无离线快照 → 返回空列表，不抛异常
    assert c.fetch_items("https://www.walmart.com/search?q=laser") == []
