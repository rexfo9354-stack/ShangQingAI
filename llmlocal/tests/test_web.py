"""Web/SEO 采集器：解析 + 落库测试（不依赖网络）。"""

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.crawler.web import extract_seo, upsert_page, upsert_seo
from app.models import all_models
from app.models.competitor import Competitor
from app.models.web import Page, SeoRecord


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")
    from app.db import Base
    Base.metadata.create_all(bind=engine)
    S = sessionmaker(bind=engine)
    s = S()
    yield s
    s.close()


HTML = """<html><head>
<title>Xtool Laser Engraver | Official Store</title>
<meta name="description" content="Desktop laser engraver for makers.">
<meta name="keywords" content="laser,engraver,cutter">
</head><body><h1>Welcome to Xtool</h1><p>High precision laser engraving machines.</p></body></html>"""


def test_extract_seo_parses_fields():
    d = extract_seo(HTML, "https://xtool.com/")
    assert d["title"] == "Xtool Laser Engraver | Official Store"
    assert "Desktop laser engraver" in d["meta_description"]
    assert d["h1"] == "Welcome to Xtool"
    assert "laser" in d["keywords"]
    assert d["word_count"] >= 8
    assert "laser engraving" in d["content"]


def test_upsert_seo_and_page(session):
    comp = Competitor(name="xtool", domain="xtool.com", homepage_url="https://xtool.com")
    session.add(comp)
    session.flush()
    now = datetime.now(timezone.utc)
    data = extract_seo(HTML, "https://xtool.com/")
    upsert_seo(session, comp.id, "https://xtool.com/", data, now)
    upsert_page(session, comp.id, "https://xtool.com/", "home", data, now)
    session.commit()

    assert session.scalar(session.query(SeoRecord).where(SeoRecord.competitor_id == comp.id).statement) is not None
    rec = session.query(SeoRecord).one()
    assert rec.title == "Xtool Laser Engraver | Official Store"
    assert rec.indexed is True
    page = session.query(Page).one()
    assert page.kind == "home"
    assert page.content_hash

    # 重复写入应 upsert 而非重复行
    upsert_seo(session, comp.id, "https://xtool.com/", data, now)
    upsert_page(session, comp.id, "https://xtool.com/", "home", data, now)
    session.commit()
    assert session.query(SeoRecord).count() == 1
    assert session.query(Page).count() == 1


def test_extract_seo_empty_document():
    d = extract_seo("", "https://x.com/")
    assert d["title"] == ""
    assert d["word_count"] == 0