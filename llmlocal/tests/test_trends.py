"""评论 / 广告趋势聚合（§19.2-6）：按日归并、同日仅取最新快照。"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import all_models  # noqa: F401
from app.models.ad import Ad, AdSnapshot
from app.models.competitor import Competitor, Store
from app.models.product import Product
from app.models.review import ReviewSnapshot
from app.services.trends import ad_trends, review_trends

NOW = datetime.now(timezone.utc)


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
def shop(session):
    comp = Competitor(name="Demo", domain="demo.example")
    session.add(comp)
    session.flush()
    store = Store(competitor_id=comp.id, url="https://demo.example")
    session.add(store)
    session.flush()
    product = Product(store_id=store.id, external_id="lamp", handle="lamp", title="Lamp", url="https://demo.example/p/lamp")
    session.add(product)
    session.commit()
    return comp, store, product


def test_review_trends_same_day_keeps_latest_per_product(session, shop):
    comp, _store, product = shop
    session.add_all([
        ReviewSnapshot(product_id=product.id, crawl_time=NOW - timedelta(days=1, hours=2), review_count=10, avg_rating=4.6),
        ReviewSnapshot(product_id=product.id, crawl_time=NOW - timedelta(days=1, hours=1), review_count=12, avg_rating=4.7),
        ReviewSnapshot(product_id=product.id, crawl_time=NOW, review_count=15, avg_rating=4.8),
    ])
    session.commit()
    out = review_trends(session, competitor_id=comp.id, days=7)
    assert out["product_count"] == 1
    assert [p["review_count"] for p in out["points"]] == [12, 15]
    assert out["points"][0]["avg_rating"] == 4.7


def test_review_trends_filters_product(session, shop):
    comp, _store, product = shop
    other = Product(store_id=_store.id, external_id="chair", handle="chair", title="Chair", url="https://demo.example/p/chair")
    session.add(other)
    session.flush()
    session.add_all([
        ReviewSnapshot(product_id=product.id, crawl_time=NOW, review_count=15, avg_rating=4.8),
        ReviewSnapshot(product_id=other.id, crawl_time=NOW, review_count=3, avg_rating=4.2),
    ])
    session.commit()
    out = review_trends(session, product_id=other.id, days=7)
    assert len(out["points"]) == 1 and out["points"][0]["review_count"] == 3
    assert out["product_count"] == 1


def test_ad_trends_daily_active_and_new(session, shop):
    comp, _store, product = shop
    a1 = Ad(advertiser="Demo", external_id="ad-1", competitor_id=comp.id, first_seen=NOW - timedelta(days=2))
    a2 = Ad(advertiser="Demo", external_id="ad-2", competitor_id=comp.id, first_seen=NOW)
    session.add_all([a1, a2])
    session.flush()
    session.add_all([
        AdSnapshot(ad_id=a1.id, crawl_time=NOW - timedelta(days=1), creative_hash="c1"),
        AdSnapshot(ad_id=a1.id, crawl_time=NOW, creative_hash="c1"),
        AdSnapshot(ad_id=a2.id, crawl_time=NOW, creative_hash="c2"),
    ])
    session.commit()
    out = ad_trends(session, competitor_id=comp.id, days=7)
    assert out["ad_count"] == 2
    assert [p["ads"] for p in out["points"]] == [1, 2]
    assert [p["new_ads"] for p in out["points"]] == [0, 1]   # a1 首见在窗口前，a2 当日新增


def test_ad_trends_competitor_filter(session, shop):
    comp, _store, _p = shop
    other = Competitor(name="Other", domain="other.example")
    session.add(other)
    session.flush()
    mine = Ad(advertiser="Demo", external_id="ad-3", competitor_id=comp.id, first_seen=NOW)
    theirs = Ad(advertiser="Other", external_id="ad-4", competitor_id=other.id, first_seen=NOW)
    session.add_all([mine, theirs])
    session.flush()
    session.add_all([
        AdSnapshot(ad_id=mine.id, crawl_time=NOW, creative_hash="c3"),
        AdSnapshot(ad_id=theirs.id, crawl_time=NOW, creative_hash="c4"),
    ])
    session.commit()
    out = ad_trends(session, competitor_id=comp.id, days=7)
    assert out["ad_count"] == 1
    assert out["points"][0]["ads"] == 1
