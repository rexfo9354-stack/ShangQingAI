"""Phase 6–8 采集验收：行业情报摄取（快照 feed + 可选官方 API）幂等落库。"""

import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import all_models  # noqa: F401  触发模型注册
from app.models.industry import IndustryEntity
from app.services import industry as svc
from app.services import industry_ingest as ingest


@pytest.fixture()
def session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    from app.db import Base

    Base.metadata.create_all(bind=engine)
    S = sessionmaker(bind=engine)
    s = S()
    yield s
    s.close()


@pytest.fixture()
def feed_dir(tmp_path):
    d = tmp_path / "feeds" / "saas"
    d.mkdir(parents=True)
    (d / "sample.json").write_text(json.dumps({
        "items": [
            {"name": "Notion", "vendor": "Notion Labs", "category": "Productivity",
             "pricing_model": "freemium", "price_min": 0, "price_max": 15,
             "rating": 4.7, "review_count": 5200, "popularity": 9800,
             "metadata": {"plans": ["Free", "Plus"]}},
            {"name": "Linear", "url": "https://linear.app", "popularity": 7600},
            {"name": ""},  # 无 name：应被丢弃
            "not-a-dict",  # 非对象：应被丢弃
        ]
    }), encoding="utf-8")
    (d / "broken.json").write_text("{invalid json", encoding="utf-8")  # 坏文件不致命
    return str(tmp_path / "feeds")


def test_feed_ingest_normalizes_and_skips_invalid(session, feed_dir):
    out = ingest.sync_industry(session, "saas", feed_dir=feed_dir, ph_token="")
    assert out["synced"] == 2 and out["total"] == 2
    rows = session.scalars(select(IndustryEntity).where(IndustryEntity.industry == "saas")).all()
    by_name = {r.name: r for r in rows}
    assert by_name["Notion"].external_id == "notion"            # slug 兜底 external_id
    assert by_name["Notion"].source == "snapshot:sample"
    assert by_name["Notion"].metadata_dict()["plans"] == ["Free", "Plus"]
    assert by_name["Linear"].url == "https://linear.app"


def test_feed_ingest_is_idempotent_upsert(session, feed_dir):
    ingest.sync_industry(session, "saas", feed_dir=feed_dir, ph_token="")
    out = ingest.sync_industry(session, "saas", feed_dir=feed_dir, ph_token="")
    assert out["sources"][0]["inserted"] == 0
    assert out["sources"][0]["updated"] == 2
    assert out["total"] == 2                                    # 不产生重复行


def test_summary_becomes_active_after_ingest(session, feed_dir):
    before = {r["industry"]: r for r in svc.summary(session)["industries"]}
    assert before["saas"]["status"] == "skeleton"
    ingest.sync_industry(session, "saas", feed_dir=feed_dir, ph_token="")
    after = {r["industry"]: r for r in svc.summary(session)["industries"]}
    assert after["saas"]["status"] == "active"
    assert after["saas"]["sources"][0]["name"] == "snapshot:sample"
    assert after["saas"]["last_sync"] is not None


def test_no_feed_no_token_returns_hint(session, tmp_path):
    out = ingest.sync_industry(session, "saas", feed_dir=str(tmp_path), ph_token="")
    assert out["synced"] == 0 and out["hint"]                   # 不发起任何网络请求


def test_unknown_industry_rejected(session):
    with pytest.raises(ValueError):
        ingest.sync_industry(session, "unknown")


def test_producthunt_requires_token(monkeypatch):
    calls = []

    def _boom(*a, **k):
        calls.append(1)
        raise AssertionError("无 token 不应发起网络请求")

    monkeypatch.setattr(ingest.requests, "post", _boom)
    assert ingest.fetch_producthunt(token="") == []
    assert calls == []


# --- Phase 7：Apple iTunes Search API ---

class _FakeResp:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def _appstore_payload():
    return {"results": [
        {"trackId": 1001, "trackName": "Laser Engraver Pro", "artistName": "Acme",
         "primaryGenreName": "Utilities", "trackViewUrl": "https://apps.apple.com/app/id1001",
         "description": "控制激光雕刻", "price": 4.99, "currency": "USD",
         "averageUserRating": 4.2, "userRatingCount": 350,
         "bundleId": "com.acme.laser", "version": "2.1"},
        {"trackId": 1002, "trackName": "Free Laser", "artistName": "Beta",
         "primaryGenreName": "Utilities", "price": 0,
         "averageUserRating": 3.8, "userRatingCount": 120},
    ]}


def test_fetch_appstore_maps_and_dedupes(monkeypatch):
    monkeypatch.setattr(ingest.requests, "get",
                        lambda *a, **k: _FakeResp(_appstore_payload()))
    items = ingest.fetch_appstore(terms=["laser", "laser engraver"])  # 两词返回同样 payload
    assert len(items) == 2                                            # 按 trackId 去重
    pro = next(i for i in items if i["name"] == "Laser Engraver Pro")
    assert pro["external_id"] == "1001"
    assert pro["pricing_model"] == "paid" and pro["price_min"] == 4.99
    assert pro["rating"] == 4.2 and pro["review_count"] == 350
    assert pro["source"] == "appstore"
    assert pro["extra_data"] and "bundle_id" in pro["extra_data"]
    free = next(i for i in items if i["name"] == "Free Laser")
    assert free["pricing_model"] == "free" and free["price_min"] == 0.0


def test_app_sync_feed_plus_api(session, tmp_path, monkeypatch):
    d = tmp_path / "feeds" / "app"
    d.mkdir(parents=True)
    (d / "plugins.json").write_text(json.dumps([
        {"name": "Koala Inspector", "vendor": "Koala", "popularity": 300000,
         "metadata": {"store": "Chrome Web Store"}},
    ]), encoding="utf-8")
    monkeypatch.setattr(ingest.requests, "get",
                        lambda *a, **k: _FakeResp(_appstore_payload()))
    out = ingest.sync_industry(session, "app", terms=["laser"], feed_dir=str(tmp_path / "feeds"))
    assert out["total"] == 3
    by_source = {s["source"]: s for s in out["sources"]}
    assert by_source["snapshot"]["items"] == 1
    assert by_source["appstore"]["items"] == 2
    rows = session.scalars(
        select(IndustryEntity).where(IndustryEntity.industry == "app")
    ).all()
    assert {r.name for r in rows} == {"Koala Inspector", "Laser Engraver Pro", "Free Laser"}


def test_app_sync_api_failure_degrades(session, tmp_path, monkeypatch):
    def _fail(*a, **k):
        raise ingest.requests.RequestException("boom")

    monkeypatch.setattr(ingest.requests, "get", _fail)
    out = ingest.sync_industry(session, "app", feed_dir=str(tmp_path))
    assert out["synced"] == 0
    assert any("error" in s and s["source"] == "appstore" for s in out["sources"])


# --- Phase 8 深化：App Store 官方排行榜 RSS（免凭证） ---


def _rss_payload():
    return {"feed": {"results": [
        {"id": "111", "name": "Top One", "artistName": "Acme",
         "url": "https://apps.apple.com/us/app/one/id111",
         "genres": ["Productivity"], "releaseDate": "2026-01-01",
         "artworkUrl100": "https://img/1.png"},
        {"id": "222", "name": "Top Two", "artistName": "Beta",
         "url": "https://apps.apple.com/us/app/two/id222", "genres": []},
    ]}}


def test_fetch_appstore_top_maps_rank(monkeypatch):
    seen: dict[str, str] = {}

    def fake_get(url, **kw):
        seen["url"] = url
        return _FakeResp(_rss_payload())

    monkeypatch.setattr(ingest.requests, "get", fake_get)
    items = ingest.fetch_appstore_top(country="us", chart="top-free", limit=5)
    assert seen["url"].endswith("/us/apps/top-free/5/apps.json")
    assert len(items) == 2
    first, second = items
    assert first["source"] == "appstore_top"
    assert first["external_id"] == "111" and first["vendor"] == "Acme"
    assert first["category"] == "Productivity"
    meta1 = json.loads(first["extra_data"])
    assert meta1["rank"] == 1 and meta1["chart"] == "top-free" and meta1["country"] == "us"
    assert meta1["release_date"] == "2026-01-01"
    assert json.loads(second["extra_data"])["rank"] == 2
    assert second["category"] == ""  # genres 为空时 category 留空


def test_app_sync_includes_top_chart_idempotent(session, tmp_path, monkeypatch):
    def routed_get(url, **kw):
        if "marketingtools" in url or "rss" in url:
            return _FakeResp(_rss_payload())
        return _FakeResp({"results": []})  # Search 空回

    monkeypatch.setattr(ingest.requests, "get", routed_get)
    out = ingest.sync_industry(session, "app", feed_dir=str(tmp_path))
    by_source = {s["source"]: s for s in out["sources"]}
    assert by_source["appstore_top"]["items"] == 2

    # 幂等：再同步一次 → 全部 update，不新增行
    out2 = ingest.sync_industry(session, "app", feed_dir=str(tmp_path))
    by2 = {s["source"]: s for s in out2["sources"]}
    assert by2["appstore_top"]["inserted"] == 0 and by2["appstore_top"]["updated"] == 2
    rows = session.scalars(
        select(IndustryEntity).where(
            IndustryEntity.industry == "app",
            IndustryEntity.source == "appstore_top",
        )
    ).all()
    assert len(rows) == 2


def test_app_top_chart_failure_degrades(session, tmp_path, monkeypatch):
    def routed_get(url, **kw):
        if "marketingtools" in url or "rss" in url:
            raise ingest.requests.RequestException("rss boom")
        return _FakeResp(_appstore_payload())

    monkeypatch.setattr(ingest.requests, "get", routed_get)
    out = ingest.sync_industry(session, "app", feed_dir=str(tmp_path))
    assert any(s.get("error") and s["source"] == "appstore_top" for s in out["sources"])
    # Search 源不受排行榜故障影响
    by_source = {s["source"]: s for s in out["sources"]}
    assert by_source["appstore"]["items"] == 2


def test_b2b_feed_sync_with_quote_metadata(session, tmp_path, monkeypatch):
    monkeypatch.setattr(ingest.requests, "get",
                        lambda *a, **k: _FakeResp({"data": []}))  # Comtrade 空回
    monkeypatch.setattr(ingest.time, "sleep", lambda *_: None)
    d = tmp_path / "feeds" / "b2b"
    d.mkdir(parents=True)
    (d / "supply.json").write_text(json.dumps({"items": [
        {"name": "RFL-C1500 光纤激光器", "vendor": "锐科激光 Raycus", "category": "激光器",
         "pricing_model": "quote", "price_min": 5200, "price_max": 7800, "popularity": 95,
         "metadata": {"moq": 1, "certifications": ["CE", "FDA"], "lead_time_days": 15}},
    ]}), encoding="utf-8")
    out = ingest.sync_industry(session, "b2b", feed_dir=str(tmp_path / "feeds"))
    assert out["total"] == 1 and out["sources"][0]["source"] == "snapshot"
    row = session.scalars(select(IndustryEntity).where(IndustryEntity.industry == "b2b")).one()
    assert row.pricing_model == "quote"
    assert row.metadata_dict()["moq"] == 1
    assert row.metadata_dict()["certifications"] == ["CE", "FDA"]
    assert row.metadata_dict()["lead_time_days"] == 15


def test_fetch_comtrade_maps_and_continues_on_empty(monkeypatch):
    payloads = {
        "156": {"data": [{"primaryValue": 2330892333.0}]},
        "276": {"data": [{"primaryValue": 512345678.0}]},
        "392": {"data": []},  # 无数据国：跳过不致命
    }
    calls = []

    def _get(url, params=None, headers=None, timeout=None):
        calls.append(params["reporterCode"])
        return _FakeResp(payloads[params["reporterCode"]])

    monkeypatch.setattr(ingest.requests, "get", _get)
    monkeypatch.setattr(ingest.time, "sleep", lambda *_: None)
    items = ingest.fetch_comtrade(
        reporters={"156": "中国", "276": "德国", "392": "日本"}, period="2024")
    assert calls == ["156", "276", "392"]
    assert len(items) == 2
    cn = items[0]
    assert cn["external_id"] == "comtrade-156-2024-X"
    assert cn["vendor"] == "中国" and cn["source"] == "comtrade"
    assert cn["popularity"] == 2330892333.0
    assert "23.3" in cn["description"] or "2,330,892,333" in cn["description"]
    meta = json.loads(cn["extra_data"])
    assert meta["hs_code"] == "8456" and meta["flow"] == "export"


def test_b2b_sync_feed_plus_comtrade(session, tmp_path, monkeypatch):
    d = tmp_path / "feeds" / "b2b"
    d.mkdir(parents=True)
    (d / "supply.json").write_text(json.dumps([
        {"name": "RFL-C1500 光纤激光器", "vendor": "锐科激光", "popularity": 95},
    ]), encoding="utf-8")
    monkeypatch.setattr(ingest.requests, "get",
                        lambda *a, **k: _FakeResp({"data": [{"primaryValue": 1e9}]}))
    monkeypatch.setattr(ingest.time, "sleep", lambda *_: None)
    out = ingest.sync_industry(session, "b2b", feed_dir=str(tmp_path / "feeds"))
    by_source = {s["source"]: s for s in out["sources"]}
    assert by_source["snapshot"]["items"] == 1
    assert by_source["comtrade"]["items"] == 6          # 默认 6 个出口国
    assert out["total"] == 7


def test_b2b_sync_comtrade_failure_degrades(session, tmp_path, monkeypatch):
    def _fail(*a, **k):
        raise ingest.requests.RequestException("timeout")

    monkeypatch.setattr(ingest.requests, "get", _fail)
    out = ingest.sync_industry(session, "b2b", feed_dir=str(tmp_path))
    assert any("error" in s and s["source"] == "comtrade" for s in out["sources"])


def test_fetch_comtrade_retries_once_on_429(monkeypatch):
    """preview 限流 429：退避重试一次成功；持续 429 则跳过该国不致命。"""
    class R429:
        status_code = 429

        def raise_for_status(self):
            raise ingest.requests.HTTPError("429 Too Many Requests")

        def json(self):
            return {"data": []}

    calls = {"n": 0}

    def _get_flaky(*a, **k):
        calls["n"] += 1
        return R429() if calls["n"] == 1 else _FakeResp({"data": [{"primaryValue": 5e8}]})

    monkeypatch.setattr(ingest.requests, "get", _get_flaky)
    monkeypatch.setattr(ingest.time, "sleep", lambda *_: None)
    items = ingest.fetch_comtrade(reporters={"392": "日本"}, period="2024")
    assert calls["n"] == 2 and len(items) == 1 and items[0]["vendor"] == "日本"

    monkeypatch.setattr(ingest.requests, "get", lambda *a, **k: R429())
    with pytest.raises(ingest.requests.RequestException):   # 全败：抛错由 sync 层如实记录
        ingest.fetch_comtrade(reporters={"392": "日本"}, period="2024")


def test_sync_endpoint(session, feed_dir, monkeypatch):
    from fastapi.testclient import TestClient

    import api.main as main_mod
    from app.db import get_db

    monkeypatch.delenv("PRODUCTHUNT_API_TOKEN", raising=False)  # 确保不触网

    def _override_db():
        yield session

    main_mod.app.dependency_overrides[get_db] = _override_db
    # 指向测试 feed 目录（AppConfig 为 frozen dataclass，用 replace 派生）
    import dataclasses

    import app.services.industry_ingest as ing
    cfg = dataclasses.replace(ing.get_config(), industry_feed_dir=feed_dir)
    monkeypatch.setattr(ing, "get_config", lambda: cfg)
    try:
        client = TestClient(main_mod.app)
        ok = client.post("/api/industry/saas/sync")
        listing = client.get("/api/industry/saas")
        missing = client.post("/api/industry/unknown/sync")
    finally:
        main_mod.app.dependency_overrides.pop(get_db, None)

    assert ok.status_code == 200
    assert ok.json()["total"] == 2
    assert listing.status_code == 200
    assert listing.json()["total"] == 2
    assert missing.status_code == 404
