"""行业实体 × 竞品关联：匹配候选打分、关联/解除、对比快照、API 流程与轻量迁移。"""

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import all_models  # noqa: F401  触发模型注册
from app.models.ad import Ad
from app.models.competitor import Competitor, Store
from app.models.industry import IndustryEntity
from app.models.product import Product
from app.models.review import Review
from app.services import industry as svc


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


def _competitor(session, name="xTool", domain="xtool.com"):
    comp = Competitor(name=name, domain=domain, homepage_url=f"https://{domain}")
    session.add(comp)
    session.flush()
    store = Store(competitor_id=comp.id, url=f"https://{domain}")
    session.add(store)
    session.flush()
    session.add_all([
        Product(store_id=store.id, external_id="p1", handle="d1", title="xTool D1 Pro",
                price=699.0, status="active"),
        Product(store_id=store.id, external_id="p2", handle="s1", title="xTool S1",
                price=999.0, status="active"),
        Product(store_id=store.id, external_id="p3", handle="old", title="xTool Legacy",
                price=1.0, status="removed"),                       # 下架品不进对比
    ])
    session.flush()
    p1 = session.scalar(select(Product).where(Product.external_id == "p1"))
    session.add_all([
        Review(product_id=p1.id, external_id="r1", rating=5),
        Review(product_id=p1.id, external_id="r2", rating=3),
    ])
    session.add(Ad(competitor_id=comp.id, advertiser=name, external_id="a1"))
    session.commit()
    return comp


def _entity(session, **kw):
    row = IndustryEntity(industry="saas", external_id=kw.pop("external_id", "e1"),
                         name=kw.pop("name", "xTool"), source="snapshot:demo", **kw)
    session.add(row)
    session.commit()
    return row


def test_match_candidates_exact_name_ranks_first(session):
    comp = _competitor(session)
    session.add(Competitor(name="OtherBrand", domain="other.com"))
    session.commit()
    ent = _entity(session, name="xTool")
    cands = svc.match_candidates(session, ent)
    assert cands[0]["competitor_id"] == comp.id
    assert cands[0]["score"] >= 100
    assert "名称完全一致" in cands[0]["reason"]
    assert all(c["name"] != "OtherBrand" for c in cands)


def test_match_candidates_vendor_and_domain_signals(session):
    _competitor(session, name="Makeblock", domain="xtool.com")
    ent = _entity(session, name="xTool D1 Pro 激光雕刻机", vendor="xTool")
    cands = svc.match_candidates(session, ent)
    assert cands and cands[0]["name"] == "Makeblock"
    assert cands[0]["score"] > 0
    # 无任何信号时不产生候选
    lonely = _entity(session, external_id="e2", name="完全无关的产品zzz")
    assert svc.match_candidates(session, lonely) == []


def test_link_and_detail_carry_comparison(session):
    comp = _competitor(session)
    ent = _entity(session, vendor="xTool")
    out = svc.link_competitor(session, "saas", ent.id, comp.id)
    block = out["competitor"]
    assert block["id"] == comp.id and block["name"] == "xTool"
    cmp_ = block["comparison"]
    assert cmp_["product_count"] == 2                     # removed 不计
    assert cmp_["price_min"] == 699.0 and cmp_["price_max"] == 999.0
    assert cmp_["price_avg"] == pytest.approx(849.0)
    assert cmp_["review_count"] == 2 and cmp_["review_avg"] == pytest.approx(4.0)
    assert cmp_["ad_count"] == 1
    # 详情接口同样带对比块；解除后消失
    assert svc.detail(session, "saas", ent.id)["competitor"]["id"] == comp.id
    out2 = svc.link_competitor(session, "saas", ent.id, None)
    assert "competitor" not in out2
    assert session.get(IndustryEntity, ent.id).competitor_id is None


def test_link_rejects_unknown_targets(session):
    ent = _entity(session)
    with pytest.raises(ValueError, match="竞品不存在"):
        svc.link_competitor(session, "saas", ent.id, 9999)
    with pytest.raises(ValueError, match="行业实体不存在"):
        svc.link_competitor(session, "saas", 9999, 1)
    with pytest.raises(ValueError, match="未知行业"):
        svc.link_competitor(session, "nope", ent.id, 1)


def test_comparison_empty_competitor_is_zeroed(session):
    comp = Competitor(name="Empty", domain="empty.com")
    session.add(comp)
    session.commit()
    cmp_ = svc.competitor_comparison(session, comp.id)
    assert cmp_["product_count"] == 0 and cmp_["price_min"] is None
    assert cmp_["review_count"] == 0 and cmp_["review_avg"] is None
    assert cmp_["ad_count"] == 0


def test_match_link_api_flow(session):
    from fastapi.testclient import TestClient

    import api.main as main_mod
    from app.db import get_db

    comp = _competitor(session)
    ent = _entity(session)

    def _override_db():
        yield session

    main_mod.app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(main_mod.app)
        cand = client.get(f"/api/industry/saas/{ent.id}/match")
        linked = client.post(f"/api/industry/saas/{ent.id}/link", json={"competitor_id": comp.id})
        detail = client.get(f"/api/industry/saas/{ent.id}")
        unlinked = client.post(f"/api/industry/saas/{ent.id}/link", json={"competitor_id": None})
        missing = client.get("/api/industry/saas/9999/match")
        bad_industry = client.get("/api/industry/nope/1/match")
        bad_comp = client.post(f"/api/industry/saas/{ent.id}/link", json={"competitor_id": 9999})
    finally:
        main_mod.app.dependency_overrides.pop(get_db, None)

    assert cand.status_code == 200
    assert cand.json()["candidates"][0]["competitor_id"] == comp.id
    assert linked.status_code == 200
    assert linked.json()["competitor"]["comparison"]["product_count"] == 2
    assert detail.json()["competitor"]["name"] == "xTool"
    assert unlinked.status_code == 200 and "competitor" not in unlinked.json()
    assert missing.status_code == 404 and bad_industry.status_code == 404
    assert bad_comp.status_code == 404


def test_migration_adds_competitor_id_to_legacy_table(tmp_path):
    """旧库 industry_entities 无 competitor_id：轻量迁移补列 + 索引，幂等。"""
    from app.db import _ensure_columns

    eng = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE industry_entities (id INTEGER PRIMARY KEY, industry VARCHAR(20), "
            "name VARCHAR(300))"
        ))
        conn.execute(text("INSERT INTO industry_entities (industry, name) VALUES ('saas', 'Notion')"))
    _ensure_columns(eng)
    cols = {c["name"] for c in inspect(eng).get_columns("industry_entities")}
    assert "competitor_id" in cols
    idx = {i["name"] for i in inspect(eng).get_indexes("industry_entities")}
    assert "ix_industry_entities_competitor_id" in idx
    with eng.connect() as conn:
        assert conn.execute(text("SELECT competitor_id FROM industry_entities")).one()[0] is None
    _ensure_columns(eng)  # 二次执行幂等
