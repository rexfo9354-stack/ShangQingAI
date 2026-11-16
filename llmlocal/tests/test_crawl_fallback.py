"""单店采集 429 兜底：sitemap 建档 + 临时 external_id 复用。"""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.crawler import shopify as sh
from app.crawler import shopify_fallback as fb
from app.db import Base
from app.models import all_models  # noqa: F401
from app.models.competitor import Competitor, Store
from app.models.product import Product, ProductSnapshot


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
def store(session):
    comp = Competitor(name="Demo", domain="a.example", is_shopify=True)
    session.add(comp)
    session.flush()
    st = Store(competitor_id=comp.id, url="https://a.example")
    session.add(st)
    session.commit()
    return st


class _Resp:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _Client:
    def __init__(self, suggest_payload=None):
        self.suggest_payload = suggest_payload or {}

    def get(self, url, params=None):
        if "suggest.json" in url:
            return _Resp(200, self.suggest_payload)
        return _Resp(404, None)

    def close(self):
        pass


SUGGEST = {
    "resources": {
        "results": {
            "products": [
                {
                    "handle": "knife-a",
                    "title": "Knife A<parent>",
                    "price": "89.00",
                    "price_min": "89.00",
                    "price_max": "89.00",
                    "compare_at_price_min": "120.00",
                    "available": True,
                }
            ]
        }
    }
}


def test_fetch_sitemap_handles_reads_index_and_unescapes(monkeypatch):
    class C:
        def get(self, url):
            if url.endswith("/sitemap.xml"):
                return _Resp(200, None, '<loc>https://a.example/sitemap_products_1.xml?from=1&amp;to=9</loc>')
            return _Resp(200, None, '<loc>https://a.example/products/knife-a</loc>'
                                   '<loc>https://a.example/products/knife-b</loc>')

        def close(self):
            pass

    monkeypatch.setattr(fb, "make_client", lambda *a, **k: C())
    assert fb.fetch_sitemap_handles("https://a.example") == ["knife-a", "knife-b"]


def test_fetch_sitemap_handles_falls_back_to_collections(monkeypatch):
    calls: list[str] = []

    class C:
        def get(self, url):
            calls.append(url)
            if url.endswith("/sitemap.xml"):
                return _Resp(200, None, "<sitemapindex/>")
            return _Resp(200, None, '<a href="/products/knife-a">Knife A</a>')

        def close(self):
            pass

    monkeypatch.setattr(fb, "make_client", lambda *a, **k: C())
    assert fb.fetch_sitemap_handles("https://a.example") == ["knife-a"]
    assert calls[-1].endswith("/collections/all")


def test_seed_catalog_creates_product_from_sitemap(session, store, monkeypatch):
    monkeypatch.setattr(fb, "make_client", lambda *a, **k: _Client(SUGGEST))
    monkeypatch.setattr(fb, "fetch_sitemap_handles", lambda base, client=None, max_pages=3: ["knife-a", "gone"])

    out = fb.seed_catalog_via_fallback(session, store, limit=5)

    assert out["handles"] == 2
    assert out["checked"] == 2
    assert out["created"] == 1
    assert out["failed"] == 1                      # gone 在 suggest/HTML 都取不到
    prod = session.scalar(select(Product).where(Product.store_id == store.id))
    assert prod is not None
    assert prod.external_id == "handle:knife-a"
    assert prod.title == "Knife A"                 # 去掉 <parent> 标记
    assert prod.price == 89.0
    assert prod.compare_at_price == 120.0
    assert prod.url.endswith("/products/knife-a")
    assert session.scalar(select(ProductSnapshot).where(ProductSnapshot.product_id == prod.id))


def test_seed_catalog_respects_limit_and_existing(session, store, monkeypatch):
    monkeypatch.setattr(fb, "make_client", lambda *a, **k: _Client(SUGGEST))
    monkeypatch.setattr(fb, "fetch_sitemap_handles", lambda base, client=None, max_pages=3: ["knife-a", "knife-b"])
    session.add(Product(store_id=store.id, external_id="1", handle="knife-b", title="B"))
    session.commit()

    out = fb.seed_catalog_via_fallback(session, store, limit=5)

    assert out["checked"] == 1                     # 已有的 handle 不重复建档
    assert session.query(Product).filter_by(store_id=store.id).count() == 2


def test_crawl_rate_limited_runs_fallback(session, store, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(
        sh, "fetch_products_json_resolved_with_reason", lambda url: ([], "https://a.example", "rate_limited")
    )
    monkeypatch.setattr(
        sh, "_cfg", SimpleNamespace(crawler_html_fallback_enabled=True, crawler_html_fallback_limit=5)
    )
    monkeypatch.setattr(
        fb, "sync_store_prices_via_fallback",
        lambda s, st, limit=20: (calls.append("prices"), {"synced": 3})[1],
    )
    monkeypatch.setattr(
        fb, "seed_catalog_via_fallback",
        lambda s, st, limit=20: (calls.append("catalog"), {"created": 2})[1],
    )

    out = sh.crawl_shopify_store(session, store)

    assert out["reason"] == "rate_limited"
    assert "429" in out["hint"]
    assert calls == ["prices", "catalog"]           # 空店：先补价再建档
    assert out["fallback"]["prices"]["synced"] == 3
    assert out["fallback"]["catalog"]["created"] == 2


def test_crawl_rate_limited_also_seeds_catalog_when_has_products(session, store, monkeypatch):
    calls: list[str] = []
    session.add(Product(store_id=store.id, external_id="1", handle="x", title="X"))
    session.commit()
    monkeypatch.setattr(
        sh, "fetch_products_json_resolved_with_reason", lambda url: ([], "https://a.example", "rate_limited")
    )
    monkeypatch.setattr(
        sh, "_cfg", SimpleNamespace(crawler_html_fallback_enabled=True, crawler_html_fallback_limit=5)
    )
    monkeypatch.setattr(
        fb, "sync_store_prices_via_fallback",
        lambda s, st, limit=20: (calls.append("prices"), {"synced": 1})[1],
    )
    monkeypatch.setattr(
        fb, "seed_catalog_via_fallback",
        lambda s, st, limit=20: (calls.append("catalog"), {"created": 0})[1],
    )

    out = sh.crawl_shopify_store(session, store)

    # 有存量商品也继续补建未入库 handle（已存在会跳过）
    assert calls == ["prices", "catalog"]
    assert out["fallback"]["catalog"]["created"] == 0


def test_upsert_reuses_placeholder_external_id(session, store):
    session.add(Product(store_id=store.id, external_id="handle:knife-a", handle="knife-a", title="旧"))
    session.commit()

    prod = sh.upsert_product(session, store, {
        "external_id": "9911",
        "handle": "knife-a",
        "title": "新标题",
        "url": "https://a.example/products/knife-a",
        "description": "",
        "vendor": "Demo",
        "product_type": "刀",
        "price": 99.0,
        "compare_at_price": None,
        "currency": "USD",
        "tags": [],
        "images": [],
        "options": [],
        "shopify_created_at": None,
        "shopify_updated_at": None,
    })
    session.commit()

    assert session.query(Product).filter_by(store_id=store.id).count() == 1
    assert prod.external_id == "9911"
    assert prod.title == "新标题"
