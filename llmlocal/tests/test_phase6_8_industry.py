"""Phase 6–8 骨架验收：行业扩展实体（SaaS / App / B2B）只读 API。"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import all_models  # noqa: F401  触发模型注册
from app.models.industry import IndustryEntity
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


def _seed(session):
    session.add_all([
        IndustryEntity(
            industry="saas", external_id="notion", name="Notion", vendor="Notion Labs",
            category="知识库", pricing_model="freemium", price_min=0, price_max=15,
            rating=4.7, review_count=3200, popularity=98, source="manual",
            extra_data='{"plans": ["free", "plus", "business"]}',
        ),
        IndustryEntity(
            industry="saas", external_id="airtable", name="Airtable", vendor="Airtable",
            category="数据库", pricing_model="subscription", price_min=12, price_max=45,
            rating=4.5, review_count=1800, popularity=85,
        ),
        IndustryEntity(
            industry="app", external_id="com.figma.figma", name="Figma Mirror", vendor="Figma",
            category="设计工具", pricing_model="free", rating=4.6, review_count=1200,
            popularity=12000, extra_data='{"store": "App Store"}',
        ),
        IndustryEntity(
            industry="b2b", external_id="b2b-100w", name="100W 激光器", vendor="Raycus",
            category="激光器", pricing_model="quote", price_min=800, price_max=1600,
            extra_data='{"moq": 1, "certifications": ["CE"]}',
        ),
    ])
    session.commit()


def test_summary_covers_three_business_lines(session):
    _seed(session)
    out = svc.summary(session)
    rows = {r["industry"]: r for r in out["industries"]}
    assert set(rows) == {"saas", "app", "b2b"}
    assert rows["saas"]["total"] == 2
    assert rows["saas"]["vendor_count"] == 2
    assert rows["saas"]["avg_rating"] == 4.6
    assert rows["app"]["total"] == 1
    assert rows["b2b"]["total"] == 1
    assert out["total"] == 4


def test_page_filters_and_search(session):
    _seed(session)
    out = svc.page(session, "saas")
    assert out["total"] == 2
    assert out["items"][0]["name"] == "Notion"          # popularity 排序
    assert out["items"][0]["metadata"]["plans"] == ["free", "plus", "business"]

    out = svc.page(session, "saas", q="airtable")
    assert out["total"] == 1 and out["items"][0]["vendor"] == "Airtable"

    out = svc.page(session, "saas", category="知识库")
    assert out["total"] == 1 and out["items"][0]["name"] == "Notion"


def test_detail_and_unknown_industry(session):
    _seed(session)
    row = next(r for r in session.query(IndustryEntity).all() if r.external_id == "notion")
    assert svc.detail(session, "saas", row.id)["name"] == "Notion"
    assert svc.detail(session, "app", row.id) is None
    with pytest.raises(ValueError):
        svc.page(session, "unknown")


def test_read_only_endpoints(session):
    from fastapi.testclient import TestClient

    import api.main as main_mod
    from app.db import get_db

    _seed(session)

    def _override_db():
        yield session

    main_mod.app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(main_mod.app)
        summary = client.get("/api/industry/summary")
        listing = client.get("/api/industry/saas?q=notion")
        missing = client.get("/api/industry/unknown")
    finally:
        main_mod.app.dependency_overrides.pop(get_db, None)

    assert summary.status_code == 200
    assert summary.json()["total"] == 4
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert missing.status_code == 404
