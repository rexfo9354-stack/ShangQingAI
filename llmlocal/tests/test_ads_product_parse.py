"""广告商品解析：落地页 handle、创意文本标题匹配、价格/促销提取与噪声清洗。"""

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.crawler.ads_collector import (
    _clean_creative_text,
    _parse_price_offer,
    _product_handle_from_url,
    import_ads,
)
from app.db import Base
from app.models import all_models  # noqa: F401  确保全部表注册
from app.models.ad import Ad, AdSnapshot
from app.models.competitor import Competitor, Store
from app.models.product import Product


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
def catalog(session):
    comp = Competitor(name="Demo", domain="demo.example", is_shopify=True)
    session.add(comp)
    session.flush()
    store = Store(competitor_id=comp.id, url="https://demo.example")
    session.add(store)
    session.flush()
    knife = Product(
        store_id=store.id,
        external_id="gid://1",
        handle="bone-ranch-knife",
        title="Bone Ranch Knife",
        price=89.0,
    )
    blanket = Product(
        store_id=store.id,
        external_id="gid://2",
        handle="cashmere-blanket",
        title="Cashmere Blend Blanket",
        price=149.0,
    )
    session.add_all([knife, blanket])
    session.commit()
    return comp, knife, blanket


def _ad(**over):
    rec = {
        "advertiser": "Demo",
        "landing_page": "https://demo.example/",
        "creative_hash": "CR1",
        "external_id": "CR1:US:SEARCH",
        "headline": "Demo",
        "body": "",
        "domain": "demo.example",
        "country": "US",
        "channel": "SEARCH",
        "format": "video",
    }
    rec.update(over)
    return rec


def test_clean_text_removes_verified_badges():
    assert _clean_creative_text("已验证 · 已验证 · 已验证") == ""
    assert _clean_creative_text("Bone Ranch Knife · Verified · $89.00") == "Bone Ranch Knife · $89.00"


@pytest.mark.parametrize(
    "text,price,offer",
    [
        ("Bone Ranch Knife $89.00", 89.0, ""),
        ("Save $30 today", None, "Save $30"),
        ("Cashmere blanket 20% off", None, "20% off"),
        ("€75 free shipping", 75.0, "free shipping"),
        ("Bone Ranch Knife", None, ""),
        ("", None, ""),
    ],
)
def test_parse_price_offer(text, price, offer):
    got_price, got_offer = _parse_price_offer(text)
    assert got_price == price
    assert got_offer == offer


def test_product_handle_from_url():
    assert _product_handle_from_url("https://demo.example/products/bone-ranch-knife?v=1") == "bone-ranch-knife"
    assert _product_handle_from_url("https://demo.example/") == ""
    assert _product_handle_from_url("") == ""


def test_import_matches_product_by_landing_handle(session, catalog):
    comp, knife, _ = catalog
    out = import_ads(session, [_ad(landing_page="https://demo.example/products/bone-ranch-knife")])
    assert out["added"] == 1
    ad = session.scalar(select(Ad).where(Ad.external_id == "CR1:US:SEARCH"))
    assert ad.product_id == knife.id
    assert ad.product_guess == "Bone Ranch Knife"
    assert ad.competitor_id == comp.id


def test_import_matches_product_by_headline_and_parses_offer(session, catalog):
    comp, knife, _ = catalog
    import_ads(session, [_ad(headline="Bone Ranch Knife", body="Save $30 · 20% off")])
    ad = session.scalar(select(Ad))
    assert ad.product_id == knife.id
    assert ad.product_guess == "Bone Ranch Knife"
    assert ad.offer == "Save $30"
    snap = session.scalar(select(AdSnapshot))
    assert snap.offer == "Save $30"


def test_import_does_not_guess_on_garbage_text(session, catalog):
    import_ads(session, [_ad(headline="Demo", body="已验证 · 已验证 · 已验证")])
    ad = session.scalar(select(Ad))
    assert ad.body == ""
    assert ad.product_id is None
    assert ad.product_guess == ""


def test_explicit_fields_win_over_derived(session, catalog):
    _, knife, _ = catalog
    import_ads(session, [_ad(
        landing_page="https://demo.example/products/bone-ranch-knife",
        product_guess="Knife (manual)",
        price=99.5,
        offer="Free engraving",
    )])
    ad = session.scalar(select(Ad))
    assert ad.product_id == knife.id
    assert ad.product_guess == "Knife (manual)"
    assert ad.price == 99.5
    assert ad.offer == "Free engraving"
