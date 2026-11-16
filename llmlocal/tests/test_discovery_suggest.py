"""关键词发现：翻译、查询构造、过滤打分与候选返回。"""

from typing import Any
from types import SimpleNamespace

import pytest

import app.crawler.discovery_suggest as ds


@pytest.fixture(autouse=True)
def _clear_cache():
    ds._CACHE.clear()
    yield
    ds._CACHE.clear()


def test_ascii_keyword_skips_llm(monkeypatch):
    def boom():
        raise AssertionError("纯英文关键词不应调用模型")

    monkeypatch.setattr(ds, "get_ollama", boom)
    out = ds.translate_keyword("pet treats", "美国")
    assert out["category_en"] == "pet treats"
    assert out["source"] == "as_is"


def test_translate_uses_llm_and_sanitizes(monkeypatch):
    class Fake:
        def chat_json(self, system: str, user: str, temperature: float = 0.1) -> dict:
            return {
                "category_en": "pet bakery treats",
                "synonyms": ["dog biscuits", "pet snacks", "dog biscuits"],
                "local_terms": {"de": "Hundeleckerli", "bad": 1},
            }

    monkeypatch.setattr(ds, "get_ollama", lambda: Fake())
    out = ds.translate_keyword("宠物烘焙零食", "欧洲")
    assert out["category_en"] == "pet bakery treats"
    assert out["synonyms"] == ["dog biscuits", "pet snacks"]  # 去重
    assert out["local_terms"] == {"de": "Hundeleckerli"}       # 丢弃非字符串
    assert out["source"] == "llm"


def test_translate_unavailable_degrades(monkeypatch):
    def boom():
        raise RuntimeError("ollama down")

    monkeypatch.setattr(ds, "get_ollama", boom)
    out = ds.translate_keyword("宠物零食", "美国")
    assert out["category_en"] == ""
    assert "翻译失败" in out["error"]


def test_build_queries_dedup_and_cap():
    translated = {
        "category_en": "dog treats",
        "synonyms": ["dog biscuits", "pet snacks", "extra1", "extra2"],
    }
    q = ds.build_queries(translated, "美国")
    assert q[:4] == [
        "best dog treats brands",
        "best dog biscuits brands",
        "dog treats shopify store",
        "top dog treats companies 美国",
    ]
    # 高召回兜底与更多模板，但总条数仍受上限约束
    assert "best dog treats online store" in q
    assert '"dog treats" site:myshopify.com' in q
    assert len(q) <= 6
    # 只勾选平台店铺时，不追加 Shopify 专属查询
    mp = ds.build_queries(translated, "美国", "marketplace")
    assert not any("myshopify" in item for item in mp)


def _patch_cfg(monkeypatch, key: str = "k"):
    monkeypatch.setattr(ds, "_cfg", SimpleNamespace(serper_api_key=key, serper_api_url="http://serper.test"))


def test_suggest_without_key_reports_error(monkeypatch):
    _patch_cfg(monkeypatch, key="")
    out = ds.suggest_sites("boots", market="美国")
    assert out["ok"] is False
    assert "SERPER_API_KEY" in out["error"]


def test_suggest_blocks_platforms_and_ranks(monkeypatch):
    _patch_cfg(monkeypatch)

    def fake_search(q: str, gl: str, hl: str, num: int = 10) -> list[dict[str, Any]]:
        return [
            {"link": "https://www.amazon.com/dp/1", "title": "Amazon"},
            {"link": "https://www.reddit.com/r/x", "title": "Reddit"},
            {"link": "https://www.tecovas.com/boots", "title": "Tecovas Boots"},
            {"link": "https://polyandbark.com/", "title": "Poly & Bark"},
        ]

    def fake_probe(domain: str, terms: list[str], gl: str) -> dict[str, Any]:
        return {
            "domain": domain,
            "url": f"https://{domain}",
            "title": "Boots",
            "platform": "shopify",
            "score": 7 if domain == "tecovas.com" else 3,
            "reasons": ["Shopify 信号"],
        }

    monkeypatch.setattr(ds, "_serper_search", fake_search)
    monkeypatch.setattr(ds, "_probe_domain", fake_probe)

    out = ds.suggest_sites("boots", market="美国", site_type="shopify")
    assert out["ok"] is True
    assert [c["domain"] for c in out["candidates"]] == ["tecovas.com", "polyandbark.com"]
    assert out["stats"]["blocked"] == 2
    assert out["translated"]["category_en"] == "boots"


def test_site_type_filters_non_shopify(monkeypatch):
    _patch_cfg(monkeypatch)
    monkeypatch.setattr(ds, "_serper_search", lambda q, gl, hl, num=10: [
        {"link": "https://brand-a.com", "title": "A"},
        {"link": "https://brand-b.com", "title": "B"},
    ])

    def fake_probe(domain: str, terms: list[str], gl: str) -> dict[str, Any]:
        platform = "shopify" if domain == "brand-a.com" else "unknown"
        return {"domain": domain, "url": f"https://{domain}", "title": "x", "platform": platform,
                "score": 5, "reasons": []}

    monkeypatch.setattr(ds, "_probe_domain", fake_probe)
    out = ds.suggest_sites("boots", market="美国", site_type="shopify")
    assert [c["domain"] for c in out["candidates"]] == ["brand-a.com"]
    all_out = ds.suggest_sites("boots", market="美国", site_type="all")
    assert len(all_out["candidates"]) == 2


def test_low_score_is_relaxed_as_guess(monkeypatch):
    _patch_cfg(monkeypatch)
    monkeypatch.setattr(ds, "_serper_search", lambda q, gl, hl, num=10: [
        {"link": "https://blog.example.com", "title": "blog"},
    ])
    monkeypatch.setattr(ds, "_probe_domain", lambda d, t, g: {
        "domain": d, "url": f"https://{d}", "title": "", "platform": "unknown", "score": 2, "reasons": []})
    out = ds.suggest_sites("boots", market="美国")
    assert out["ok"] is True
    # 严格阈值不足 5 个时放宽到 score==2，并标记为推测项
    assert [c["domain"] for c in out["candidates"]] == ["blog.example.com"]
    assert out["candidates"][0]["is_guess"] is True
    assert out["stats"]["relaxed"] is True


def test_results_are_cached(monkeypatch):
    _patch_cfg(monkeypatch)
    calls = {"n": 0}

    def fake_search(q, gl, hl, num=10):
        calls["n"] += 1
        return [{"link": "https://brand-a.com", "title": "A"}]

    monkeypatch.setattr(ds, "_serper_search", fake_search)
    monkeypatch.setattr(ds, "_probe_domain", lambda d, t, g: {
        "domain": d, "url": f"https://{d}", "title": "x", "platform": "shopify", "score": 5, "reasons": []})

    ds.suggest_sites("boots", market="美国")
    first = calls["n"]
    ds.suggest_sites("boots", market="美国")
    assert calls["n"] == first  # 第二次命中缓存，不再发请求
