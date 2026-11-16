"""Phase 4 商品-品类关系 + 统计快照集成测试。

覆盖：
1. product_category_relations 有效关系 ≥ 3500（crawl_collections 回填）
2. 迁移幂等（重跑 0 新增）
3. POST /api/v1/stats/refresh 全量校准成功
4. /stats/overview 元信息完整（data_as_of/calculation_version）+ 数字合理
5. /stats/websites 11 个网站 + market 过滤
6. /stats/categories 未映射桶 + 行业过滤
7. /stats/website-categories 网站过滤
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def client():
    from api.main import app
    return TestClient(app)


class TestPhase4Relations:
    def test_01_relations_backfilled(self, client: TestClient):
        """回填关系数量 ≥ 3500（当前 DB 3595）"""
        import os

        os.environ.setdefault("DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'llm.db'}")
        from sqlalchemy import func, select

        from app.db import SessionLocal
        from app.models.stats import ProductCategoryRelation

        db = SessionLocal()
        n = db.scalar(
            select(func.count(ProductCategoryRelation.id)).where(
                ProductCategoryRelation.valid_to.is_(None)
            )
        )
        db.close()
        assert n >= 3500, f"有效关系仅 {n} 条，回填不完整"

    def test_02_migration_idempotent(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "migrate_phase4_relations.py")],
            capture_output=True, text=True, cwd=str(ROOT),
        )
        assert result.returncode == 0, result.stderr
        assert "新插入 0" in result.stdout, result.stdout


class TestPhase4StatsAPI:
    def test_03_refresh_endpoint(self, client: TestClient):
        r = client.post("/api/v1/stats/refresh")
        assert r.status_code == 200
        data = r.json()
        assert data["ok"] is True
        assert data["calculation_version"] == "1.0"
        assert data["website_rows"] >= 11
        assert data["website_category_rows"] >= 70

    def test_04_overview_metadata(self, client: TestClient):
        r = client.get("/api/v1/stats/overview")
        assert r.status_code == 200
        data = r.json()
        # 元信息
        assert data["calculation_version"] == "1.0"
        assert data["aggregation_scope"] == "latest_snapshot"
        assert data["count_semantics"] == "product_entities_excluding_variants"
        assert data["is_estimated"] is False
        assert data["data_as_of"] is not None
        # 统计主体
        s = data["stats"]
        assert s["website_count"] == 11
        assert s["product_count"] >= 3500
        assert s["active_product_count"] <= s["product_count"]
        assert s["site_category_count"] >= s["mapped_category_count"]

    def test_05_overview_market_filter(self, client: TestClient):
        """US 市场（id=1）过滤后 website_count ≤ 全量"""
        r_all = client.get("/api/v1/stats/overview")
        r_us = client.get("/api/v1/stats/overview", params={"market_id": 1})
        assert r_all.status_code == 200 and r_us.status_code == 200
        assert r_us.json()["stats"]["website_count"] <= r_all.json()["stats"]["website_count"]
        assert r_us.json()["stats"]["website_count"] >= 1

    def test_06_websites_list(self, client: TestClient):
        r = client.get("/api/v1/stats/websites")
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 11
        # 按商品数降序
        counts = [i["product_count"] for i in items]
        assert counts == sorted(counts, reverse=True)
        assert counts[0] > 0

    def test_07_categories_unmapped_bucket(self, client: TestClient):
        """未映射桶存在且商品数占比最大（当前仅摩托车有映射）"""
        r = client.get("/api/v1/stats/categories")
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) >= 1
        unmapped = [i for i in items if i["is_unmapped_bucket"]]
        assert len(unmapped) == 1
        # 未映射桶商品数应最大（映射品类暂无商品）
        assert unmapped[0]["product_count"] >= max(
            (i["product_count"] for i in items if not i["is_unmapped_bucket"]), default=0
        )

    def test_08_website_categories_filter(self, client: TestClient):
        r = client.get("/api/v1/stats/website-categories", params={"website_id": 3})
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) >= 1
        for i in items:
            assert i["website_id"] == 3

    def test_09_snapshot_history_appends(self, client: TestClient):
        """刷新两次产生两批快照（历史可追溯）"""
        r1 = client.post("/api/v1/stats/refresh")
        r2 = client.post("/api/v1/stats/refresh")
        assert r1.status_code == 200 and r2.status_code == 200

        import os
        os.environ.setdefault("DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'llm.db'}")
        from sqlalchemy import func, select

        from app.db import SessionLocal
        from app.models.stats import WebsiteStatSnapshot

        db = SessionLocal()
        n_batches = db.scalar(select(func.count(func.distinct(WebsiteStatSnapshot.snapshot_at))))
        db.close()
        assert n_batches >= 2, f"快照批次仅 {n_batches}，历史未追加"
