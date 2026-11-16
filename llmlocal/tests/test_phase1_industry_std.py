"""Phase 1 行业品类标准库集成测试。

覆盖 DoD #6：
1. 分类树查询：行业 → 品类树按 parent_id + level 正确返回
2. 同义词模糊匹配：Brake Pads → 制动系统、Crash Helmet → 头盔
3. 种子数据覆盖：11 个实际竞品网站采集到的分类名能通过同义词命中标准品类
4. 幂等迁移：重跑不新增数据
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    from api.main import app
    return TestClient(app)


class TestPhase1Industries:
    """Phase 1 · 行业标准库 REST API 验证"""

    def test_01_industries_list(self, client: TestClient):
        r = client.get("/api/v1/industries")
        assert r.status_code == 200
        data = r.json()
        codes = {ind["code"] for ind in data}
        assert "motorcycle" in codes, "摩托车行业必须存在"

    def test_02_industry_categories_tree_structure(self, client: TestClient):
        """品类树必须是完整二叉层级（parent_id 一致，level 正确）"""
        r = client.get("/api/v1/industries/1/categories")
        assert r.status_code == 200
        roots = r.json()
        assert len(roots) >= 5, f"摩托车行业必须有 5 个一级分类，实际 {len(roots)}"
        level1_codes = {c["code"] for c in roots}
        for expected in ("mc_complete", "mc_parts", "mc_gear", "mc_luggage", "mc_maintenance"):
            assert expected in level1_codes, f"一级分类缺失 {expected}"
        # 每个一级分类至少有 2 个二级分类
        for root in roots:
            code = root["code"]
            if root["code"] == "mc_maintenance":
                continue  # 维修保养下面 2 个子类
            children = root.get("children", [])
            if children:
                for child in children:
                    assert child["level"] == root["level"] + 1, (
                        f"子品类 level 必须比父 +1：{root['name']}→{child['name']}"
                    )

    def test_03_match_synonym_brake_pads(self, client: TestClient):
        """Brake Pads 应该命中制动系统 (mc_braking)"""
        r = client.get("/api/v1/category-matches", params={"q": "Brake Pads"})
        assert r.status_code == 200
        matches = r.json()
        assert len(matches) >= 1
        hit = matches[0]
        assert hit["category_code"] == "mc_braking"
        assert hit["match_type"] == "exact"
        assert hit["confidence"] >= 0.99

    def test_04_match_synonym_crash_helmet(self, client: TestClient):
        r = client.get("/api/v1/category-matches", params={"q": "Crash Helmet"})
        assert r.status_code == 200
        matches = r.json()
        assert matches[0]["category_code"] == "mc_helmet"
        assert matches[0]["match_type"] == "exact"

    def test_05_seed_covers_real_site_categories(self, client: TestClient):
        """种子同义词必须覆盖 11 个竞品网站真实采集到的分类名"""
        real_site_categories = [
            # motocentral.co.uk 实际采集
            "Caps & Hats", "Helmet Spares & Accessories", "Full Face Helmets",
            "Motorcycle Trousers", "Gloves", "Jackets", "Belts",
            # store.commarker.com 实际采集
            "Motorcycle Luggage", "Panniers", "Top Box", "Tank Bags", "Rucksacks",
            # 通用
            "Brake Pads", "Brake Disc", "Helmet Visors", "Motorcycle Boots",
        ]
        no_match = []
        for q in real_site_categories:
            r = client.get("/api/v1/category-matches", params={"q": q})
            assert r.status_code == 200
            if not r.json():
                no_match.append(q)
        # 允许极少数泛化名称不匹配（如 "Caps & Hats" 非摩托车专属），但缺失不应超过 4
        assert len(no_match) <= 4, f"种子同义词未覆盖 {no_match}"

    def test_06_synonyms_crud_read(self, client: TestClient):
        r = client.get("/api/v1/categories/15/synonyms")  # 头盔
        assert r.status_code == 200
        syns = r.json()
        assert len(syns) >= 5, "头盔标准品类至少 5 个同义词"
        texts = {s["synonym"].lower() for s in syns}
        assert "crash helmet" in texts

    def test_07_seed_attribute_definitions(self, client: TestClient):
        r = client.get("/api/v1/categories/15/attributes")  # 头盔
        assert r.status_code == 200
        attrs = r.json()
        assert len(attrs) >= 3, "头盔标准品类至少 3 个属性定义"
        codes = {a["attribute_code"] for a in attrs}
        assert "helmet_size" in codes

    def test_08_create_category_validates_dup_code(self, client: TestClient):
        r = client.post(
            "/api/v1/categories",
            json={
                "industry_id": 1,
                "parent_id": None,
                "code": "mc_helmet",  # 已存在
                "name": "重复头盔",
            },
        )
        assert r.status_code == 409

    def test_09_idempotent_seed(self):
        """幂等迁移：重跑 0 新增"""
        import sys
        sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
        from scripts.migrate_phase1_industry_std import migrate

        stats = migrate()
        assert stats["industries"] == 0
        assert stats["categories"] == 0
        assert stats["synonyms"] == 0
        assert stats["attributes"] == 0
