"""Phase 2 市场与站点类型集成测试。

覆盖 DoD #6：
1. markets 种子数据：US/UK/EU/GLOBAL 必须存在，market_type 正确
2. competitors.country → website_markets 迁移：11 个 competitor 至少有 primary market 记录
3. competitors.is_shopify → website_platforms 迁移：shopify/unknown 正确
4. CRUD：创建 market 重复 code → 409，正常创建 → 201
5. 幂等迁移：重跑 0 新增
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    from api.main import app
    return TestClient(app)


class TestPhase2Markets:
    """Phase 2 · 市场与站点类型 REST API 验证"""

    def test_01_markets_seed_exists(self, client: TestClient):
        r = client.get("/api/v1/markets")
        assert r.status_code == 200
        data = r.json()
        codes = {m["code"] for m in data}
        for expected in ("US", "GB", "EU", "GLOBAL"):
            assert expected in codes, f"必须存在 market code {expected}"
        # market_type 正确
        by_code = {m["code"]: m for m in data}
        assert by_code["US"]["market_type"] == "country"
        assert by_code["EU"]["market_type"] == "region"
        assert by_code["GLOBAL"]["market_type"] == "global"

    def test_02_markets_filter_by_type(self, client: TestClient):
        r = client.get("/api/v1/markets", params={"market_type": "country"})
        assert r.status_code == 200
        countries = r.json()
        assert len(countries) >= 2
        for c in countries:
            assert c["market_type"] == "country"

    def test_03_website_markets_seeded_from_country(self, client: TestClient):
        """competitor.country 迁移后必须有 website_markets 记录"""
        r = client.get("/api/v1/website-markets")
        assert r.status_code == 200
        links = r.json()
        assert len(links) >= 11, "11 个 competitor 至少各有一条 market 覆盖"
        # Tecovas (id=1, US) 必须有 primary + GLOBAL
        tecovas = [l for l in links if l["website_id"] == 1]
        assert any(l["coverage_type"] == "primary" for l in tecovas)
        assert len(tecovas) >= 2, "Tecovas 应该有 primary US + secondary GLOBAL"

    def test_04_website_platforms_seeded_from_is_shopify(self, client: TestClient):
        """competitor.is_shopify 迁移后必须有 website_platforms 记录"""
        r = client.get("/api/v1/website-platforms")
        assert r.status_code == 200
        plats = r.json()
        assert len(plats) == 11, "每个 competitor 必须有且仅有一个 platform"
        # Tecovas is_shopify=True → shopify
        tecovas = next((p for p in plats if p["website_id"] == 1), None)
        assert tecovas is not None
        assert tecovas["platform_code"] == "shopify"
        # motocentral (id=11, is_shopify=False) → unknown
        moto = next((p for p in plats if p["website_id"] == 11), None)
        assert moto is not None
        assert moto["platform_code"] == "unknown"

    def test_05_create_market_dup_code_409(self, client: TestClient):
        r = client.post("/api/v1/markets", json={"code": "US", "name": "重复"})
        assert r.status_code == 409

    def test_06_create_and_update_market(self, client: TestClient):
        import time
        unique_code = f"DE_{int(time.time())}"
        r = client.post(
            "/api/v1/markets",
            json={
                "code": unique_code,
                "name": "德国",
                "name_en": "Germany",
                "market_type": "country",
                "iso2": "DE",
                "iso3": "DEU",
                "currency_code": "EUR",
            },
        )
        assert r.status_code == 201, f"创建失败: {r.json()}"
        mid = r.json()["id"]

        r2 = client.put(f"/api/v1/markets/{mid}", json={"status": "disabled"})
        assert r2.status_code == 200
        assert r2.json()["status"] == "disabled"

    def test_07_404_for_unknown_market(self, client: TestClient):
        r = client.get("/api/v1/markets/99999")
        assert r.status_code == 404

    def test_08_idempotent_migration(self):
        """幂等迁移：重跑 0 新增"""
        import subprocess
        import sys

        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            [sys.executable, str(root / "scripts" / "migrate_phase2_market.py")],
            capture_output=True,
            text=True,
            cwd=str(root),
        )
        assert result.returncode == 0, f"迁移脚本失败: {result.stderr}"
        assert "新插入 0" in result.stdout or "新插入 0" in result.stdout, (
            f"幂等失败，输出: {result.stdout}"
        )
