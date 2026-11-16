"""非 Shopify 解析 + 分类目录 / VOC 三级筛选。"""

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.crawler.nonshopify import parse_product_page
from app.db import Base
from app.models import all_models  # noqa: F401
from app.models.competitor import Category, Competitor, Store
from app.models.product import Product
from app.models.review import Review
from app.services.dashboard import p03_site_catalog, p05_voc

PRODUCT_LD = """
<html><head>
<script type="application/ld+json">
{"@type":"Product","name":"Trail Boot","description":"Waterproof boot",
 "image":["https://a.example/boot.jpg"],"sku":"TB-1","brand":{"name":"Acme"},
 "category":"Footwear > Boots",
 "offers":{"@type":"Offer","price":"129.00","priceCurrency":"GBP","availability":"https://schema.org/InStock"}}
</script></head><body><h1>Trail Boot</h1></body></html>
"""

BREADCRUMB_HTML = """
<html><head><title>Brake Pads | Shop</title>
<meta property="product:price:amount" content="24.50">
<meta property="product:price:currency" content="GBP">
</head><body>
<ul itemtype="https://schema.org/BreadcrumbList">
  <li itemprop="name">Home</li><li itemprop="name">Brakes</li><li itemprop="name">Pads</li>
</ul></body></html>
"""


@pytest.fixture()
def session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def test_parse_product_jsonld():
    data = parse_product_page(PRODUCT_LD, "https://a.example/products/trail-boot")
    assert data["title"] == "Trail Boot"
    assert data["price"] == 129.0
    assert data["currency"] == "GBP"
    assert data["sku"] == "TB-1"
    assert data["brand"] == "Acme"
    assert data["category"] == "Boots"
    assert data["image"] == "https://a.example/boot.jpg"


def test_parse_product_price_meta_and_breadcrumb():
    data = parse_product_page(BREADCRUMB_HTML, "https://a.example/b/1/000123")
    assert data["title"] == "Brake Pads | Shop"
    assert data["price"] == 24.5
    assert data["currency"] == "GBP"
    assert data["category"] == "Brakes"


def test_parse_product_without_title_returns_none():
    assert parse_product_page("<html><body>empty</body></html>", "https://a.example/x") is None


def test_catalog_prefers_collections_and_voc_cascades(session):
    comp = Competitor(name="Acme", domain="a.example", is_shopify=False)
    session.add(comp)
    session.flush()
    store = Store(competitor_id=comp.id, url="https://a.example")
    session.add(store)
    session.flush()
    boots = Product(
        store_id=store.id,
        external_id="1",
        handle="boots",
        title="Trail Boot",
        price=129,
        product_type="Boots",
        crawl_collections=json.dumps(["Boots", "New Arrivals"]),
    )
    hats = Product(
        store_id=store.id,
        external_id="2",
        handle="hats",
        title="Wool Hat",
        price=0,
        product_type="Accessories",
        crawl_collections=json.dumps(["Accessories"]),
    )
    session.add_all([boots, hats])
    session.flush()
    session.add_all(
        [
            Review(product_id=boots.id, rating=5, content="great boots", sentiment="positive",
                   topic="hardware", analyzed=True),
            Review(product_id=hats.id, rating=2, content="too small", sentiment="negative",
                   topic="hardware", analyzed=True),
        ]
    )
    session.add_all(
        [
            Category(store_id=store.id, slug="boots", name="Boots", product_count=1),
            Category(store_id=store.id, slug="accessories", name="Accessories", product_count=1),
        ]
    )
    session.commit()

    catalog = p03_site_catalog(session, comp.id)
    assert catalog["site"]["category_source"] == "collections"
    # 分类表 2 个 + 商品目录里额外出现的 New Arrivals
    assert catalog["site"]["categories"] == 3
    assert {c["name"] for c in catalog["categories"]} == {"Boots", "Accessories", "New Arrivals"}
    boots_row = next(c for c in catalog["categories"] if c["name"] == "Boots")
    assert boots_row["products"] == 1
    assert boots_row["price_avg"] == 129.0
    # 未公开价格的分类不显示 0 元均价
    acc_row = next(c for c in catalog["categories"] if c["name"] == "Accessories")
    assert acc_row["price_avg"] is None

    voc = p05_voc(session)
    assert voc["total_reviews"] == 2
    assert voc["facets"]["sites"][0]["id"] == comp.id
    assert voc["samples"][0]["site_name"] == "Acme"
    assert voc["samples"][0]["product_title"] in ("Trail Boot", "Wool Hat")

    scoped = p05_voc(session, competitor_id=comp.id, category="Boots")
    assert scoped["total_reviews"] == 1
    assert scoped["scope"]["category"] == "Boots"
    assert scoped["samples"][0]["product_title"] == "Trail Boot"
