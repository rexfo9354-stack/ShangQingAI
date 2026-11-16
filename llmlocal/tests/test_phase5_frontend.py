"""Phase 5 前端改造后端支撑集成测试。

覆盖：
1. p01/p02 市场过滤（US 子集 / GLOBAL 全量）
2. p01/p02 行业过滤（motorcycle → 3 个摩托车站）
3. p01 响应带 filters 字段
4. p03_site_catalog 标准品类分组优先（注入标准关系后 source=industry_std）
5. 移除注入后回退 collections
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def client():
    from api.main import app
    return TestClient(app)


@pytest.fixture()
def db_session():
    os.environ.setdefault("DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'llm.db'}")
    from app.db import SessionLocal
    db = SessionLocal()
    yield db
    db.close()


class TestPhase5Filters:
    def test_01_p01_market_filter(self, client: TestClient):
        r_all = client.get("/api/p01/overview")
        r_us = client.get("/api/p01/overview", params={"market": "US"})
        r_global = client.get("/api/p01/overview", params={"market": "GLOBAL"})
        assert r_all.status_code == r_us.status_code == r_global.status_code == 200
        assert r_us.json()["competitors"] < r_all.json()["competitors"]
        assert r_global.json()["competitors"] == r_all.json()["competitors"]
        assert r_us.json()["products"] < r_all.json()["products"]
        # filters 字段回显
        assert r_us.json()["filters"]["market"] == "US"

    def test_02_p01_industry_filter(self, client: TestClient):
        r = client.get("/api/p01/overview", params={"industry": "motorcycle"})
        assert r.status_code == 200
        data = r.json()
        assert data["competitors"] == 3
        assert data["filters"]["industry"] == "motorcycle"

    def test_03_p01_combined_filter(self, client: TestClient):
        """market=GLOBAL + industry=motorcycle → 仍是 3 个摩托车站"""
        r = client.get("/api/p01/overview", params={"market": "GLOBAL", "industry": "motorcycle"})
        assert r.status_code == 200
        assert r.json()["competitors"] == 3

    def test_04_p02_market_filter(self, client: TestClient):
        r_all = client.get("/api/p02/competitors")
        r_us = client.get("/api/p02/competitors", params={"market": "US"})
        assert r_all.status_code == r_us.status_code == 200
        assert 0 < len(r_us.json()) < len(r_all.json())
        domains = {c["domain"] for c in r_us.json()}
        assert "tecovas.com" in domains  # US 站必在

    def test_05_p02_industry_filter(self, client: TestClient):
        r = client.get("/api/p02/competitors", params={"industry": "摩托车"})
        assert r.status_code == 200
        domains = {c["domain"] for c in r.json()}
        assert domains == {
            "motocentral.co.uk", "motorcycleproducts.co.uk", "sportsbikeshop.co.uk",
        }

    def test_06_unknown_market_no_filter(self, client: TestClient):
        """未知 market code 回退为不过滤（宽松处理）"""
        r = client.get("/api/p02/competitors", params={"market": "XXX"})
        assert r.status_code == 200
        assert len(r.json()) == 11


class TestPhase5StdCatalog:
    """p03_site_catalog 标准品类分组优先"""

    def test_07_industry_std_grouping(self, client: TestClient, db_session):
        """注入标准关系 → catalog source=industry_std，标准组在前列"""
        from sqlalchemy import func, select

        from app.models.competitor import Category, Store
        from app.models.industry_std import IndustryCategory
        from app.models.stats import ProductCategoryRelation

        # 取 website 3 已有关系最多的网站分类（crawl 真实匹配过）
        stores = db_session.scalars(select(Store).where(Store.competitor_id == 3)).all()
        store_ids = [s.id for s in stores]
        cat_id, n_rel = db_session.execute(
            select(ProductCategoryRelation.website_category_id, func.count())
            .join(Category, Category.id == ProductCategoryRelation.website_category_id)
            .where(
                Category.store_id.in_(store_ids),
                ProductCategoryRelation.valid_to.is_(None),
                ProductCategoryRelation.industry_category_id.is_(None),
            )
            .group_by(ProductCategoryRelation.website_category_id)
            .order_by(func.count().desc())
            .limit(1)
        ).one()
        assert n_rel >= 5, f"测试前提：分类 {cat_id} 关系仅 {n_rel} 条"

        prods = db_session.scalars(
            select(ProductCategoryRelation.product_id)
            .where(
                ProductCategoryRelation.website_category_id == cat_id,
                ProductCategoryRelation.valid_to.is_(None),
            )
            .limit(5)
        ).all()
        assert len(prods) == 5

        ic = db_session.scalars(select(IndustryCategory)).first()
        assert ic is not None
        injected = [
            ProductCategoryRelation(
                product_id=pid,
                website_category_id=cat_id,
                industry_category_id=ic.id,
                relation_source="test_inject",
                confidence=1.0,
            )
            for pid in prods
        ]
        db_session.add_all(injected)
        db_session.commit()

        try:
            r = client.get("/api/p03/sites/3/catalog")
            assert r.status_code == 200
            data = r.json()
            assert data["category_source"] == "industry_std"
            std_groups = [c for c in data["categories"] if c.get("source") == "industry_std"]
            assert std_groups, "应有标准品类分组"
            assert any(c["name"] == ic.name for c in std_groups)
            # 标准组商品数 ≥ 注入数（可能有原有关系）
            top_std = max(c["matched_products"] for c in std_groups)
            assert top_std >= 5
        finally:
            for rel in injected:
                db_session.delete(rel)
            db_session.commit()

    def test_08_fallback_collections(self, client: TestClient):
        """无标准关系时回退 collections（现状：映射品类无商品关系）"""
        r = client.get("/api/p03/sites/3/catalog")
        assert r.status_code == 200
        data = r.json()
        assert data["category_source"] in ("collections", "product_type")
        assert len(data["categories"]) >= 1
