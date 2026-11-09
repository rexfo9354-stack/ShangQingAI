"""价格兜底通道：search/suggest.json 解析 + HTML JSON-LD 解析 + 落库（§17.2）。"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.crawler import shopify_fallback as fb
from app.db import Base
from app.models import all_models  # noqa: F401
from app.models.competitor import Competitor, Store
from app.models.product import PriceEvent, Product, ProductSnapshot

SUGGEST_PAYLOAD = {
    "resources": {
        "results": {
            "products": [
                {
                    "handle": "the-doc-sienna-suede",
                    "title": "The Doc - Sienna Suede",
                    "price": "295.00",
                    "compare_at_price_min": "325.00",
                    "available": True,
                    "price_currency": "USD",
                }
            ]
        }
    }
}


@pytest.fixture()
def session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def test_parse_suggest_matches_handle():
    offer = fb._from_suggest_payload(SUGGEST_PAYLOAD, "the-doc-sienna-suede", "")
    assert offer == {
        "price": 295.0,
        "compare_at_price": 325.0,
        "available": True,
        "currency": "USD",
        "method": "suggest",
    }


def test_parse_suggest_matches_title_when_handle_differs():
    offer = fb._from_suggest_payload(SUGGEST_PAYLOAD, "legacy-handle", "The Doc - Sienna Suede")
    assert offer and offer["price"] == 295.0


def test_parse_suggest_no_match_returns_none():
    assert fb._from_suggest_payload(SUGGEST_PAYLOAD, "other-handle", "Other Title") is None


def _parent_payload(lo="125.00", hi="125.00", title="Bone Ranch Knife"):
    return {
        "resources": {"results": {"products": [
            {"handle": "bone-ranch-knife", "title": f"{title}<parent>", "price": lo,
             "price_min": lo, "price_max": hi, "available": True,
             "compare_at_price_min": "0.00"},
        ]}}
    }


def test_parse_suggest_matches_variant_to_parent_when_price_unique():
    """本地是规格 handle，suggest 返回父商品：价格区间唯一时才采用。"""
    offer = fb._from_suggest_payload(
        _parent_payload(), "bone-ranch-knife-white-bone-steel", "Bone Ranch Knife"
    )
    assert offer and offer["price"] == 125.0


def test_parse_suggest_rejects_ambiguous_parent_price_range():
    """父商品价格区间不唯一时不猜规格价，避免假降价。"""
    assert fb._from_suggest_payload(
        _parent_payload(lo="99.00", hi="149.00"), "bone-ranch-knife-white-bone-steel", "Bone Ranch Knife"
    ) is None


def test_parse_suggest_matches_title_with_parent_tag():
    payload = _parent_payload(lo="195.00", hi="195.00", title="Men's Python Belt II")
    offer = fb._from_suggest_payload(payload, "mens-invasive-python-belt-mangrove", "Men's Python Belt II")
    assert offer and offer["price"] == 195.0


def test_parse_html_jsonld_prefers_lowest_offer():
    html = """
    <script type="application/ld+json">
    {"@type": "Product", "offers": [
      {"price": 375, "priceCurrency": "USD", "availability": "https://schema.org/InStock"},
      {"price": 199.5, "availability": "https://schema.org/OutOfStock"}
    ]}
    </script>"""
    offer = fb.parse_product_offer(html)
    assert offer == {"price": 199.5, "available": True, "currency": "USD"}


def test_parse_html_jsonld_graph_nested():
    html = """
    <script type="application/ld+json">
    {"@graph": [{"@type": ["ProductGroup"], "hasVariant": [
      {"@type": "Product", "offers": {"price": "88.00", "availability": "InStock"}}
    ]}]}
    </script>"""
    assert fb.parse_product_offer(html)["price"] == 88.0


def test_parse_html_without_ld_returns_none():
    assert fb.parse_product_offer("<html><body>no ld</body></html>") is None


def _seed(session, count=2):
    comp = Competitor(name="Demo", domain="demo.example")
    session.add(comp)
    session.flush()
    store = Store(competitor_id=comp.id, url="https://demo.example")
    session.add(store)
    session.flush()
    products = []
    for i in range(count):
        p = Product(
            store_id=store.id,
            external_id=f"p{i}",
            handle=f"handle-{i}",
            title=f"Product {i}",
            url=f"https://demo.example/products/handle-{i}",
            price=100.0 + i,
            compare_at_price=150.0,
            currency="USD",
            status="active",
        )
        session.add(p)
        products.append(p)
    session.commit()
    return store, products


def test_sync_updates_price_and_preserves_compare(session, monkeypatch):
    store, products = _seed(session, 1)
    monkeypatch.setattr(fb, "get_config", lambda: SimpleNamespace(crawler_page_delay_seconds=0.0))
    now = datetime.now(timezone.utc)
    calls: list[str] = []

    def fake_fetch(base, handle, title="", client=None):
        calls.append(handle)
        return {"price": 77.0, "compare_at_price": None, "available": True,
                "currency": "USD", "method": "suggest"}

    monkeypatch.setattr(fb, "fetch_fallback_offer", fake_fetch)
    monkeypatch.setattr(fb, "_maybe_write_snapshot", lambda *a, **k: True)
    counts = fb.sync_store_prices_via_fallback(session, store, limit=5)

    prod = session.get(Product, products[0].id)
    assert counts["synced"] == 1 and counts["by_suggest"] == 1
    assert prod.price == 77.0
    assert prod.compare_at_price == 150.0      # 兜底缺 compare 时保留原值
    assert prod.last_seen is not None and prod.last_seen >= now.replace(microsecond=0)
    event = session.scalars(select(PriceEvent).where(PriceEvent.product_id == prod.id)).first()
    assert event is not None and event.price == 77.0
    assert calls == ["handle-0"]


def test_sync_respects_limit_and_counts_failures(session, monkeypatch):
    store, _products = _seed(session, 3)
    monkeypatch.setattr(fb, "get_config", lambda: SimpleNamespace(crawler_page_delay_seconds=0.0))
    seen: list[str] = []

    def fake_fetch(base, handle, title="", client=None):
        seen.append(handle)
        return None

    monkeypatch.setattr(fb, "fetch_fallback_offer", fake_fetch)
    counts = fb.sync_store_prices_via_fallback(session, store, limit=2)

    assert counts["checked"] == 2 and counts["failed"] == 2 and counts["synced"] == 0
    assert len(seen) == 2


def test_sync_without_products_reports_reason(session, monkeypatch):
    store, _products = _seed(session, 0)
    monkeypatch.setattr(fb, "get_config", lambda: SimpleNamespace(crawler_page_delay_seconds=0.0))
    counts = fb.sync_store_prices_via_fallback(session, store, limit=5)
    assert counts["reason"] == "no_products"


def test_writes_snapshot_through_shared_helper(session, monkeypatch):
    """兜底与常规同步共用 _maybe_write_snapshot，等价产生 ProductSnapshot。"""
    store, products = _seed(session, 1)
    monkeypatch.setattr(fb, "get_config", lambda: SimpleNamespace(crawler_page_delay_seconds=0.0))
    monkeypatch.setattr(
        fb, "fetch_fallback_offer",
        lambda base, handle, title="", client=None: {
            "price": 66.0, "compare_at_price": 150.0, "available": True,
            "currency": "USD", "method": "html",
        },
    )
    counts = fb.sync_store_prices_via_fallback(session, store, limit=5)
    session.commit()

    assert counts["by_html"] == 1
    snap = session.scalars(
        select(ProductSnapshot).where(ProductSnapshot.product_id == products[0].id)
    ).first()
    assert snap is not None and snap.price == 66.0 and snap.available is True
