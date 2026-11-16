"""竞品发现：子域归并 + 首页标题实体反转义。"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.crawler import discovery as disc
from app.db import Base
from app.models import all_models  # noqa: F401  确保全部表注册
from app.models.competitor import Competitor


@pytest.fixture()
def session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


@pytest.mark.parametrize("domain,root", [
    ("uk.xtool.com", "xtool.com"),
    ("store.commarker.com", "commarker.com"),
    ("shop.example.co.uk", "example.co.uk"),
    ("www.brand.com", "brand.com"),
    ("omtech.uk", "omtech.uk"),
    ("xtool.com", "xtool.com"),
])
def test_root_domain(domain, root):
    assert disc._root_domain(domain) == root


def _fake_assess(calls: list[str]):
    def fake(session, domain, industry=""):
        calls.append(domain)
        comp = Competitor(name=domain, domain=domain, is_shopify=True,
                          platform="shopify", status="discovered")
        session.add(comp)
        session.commit()
        session.refresh(comp)
        return comp
    return fake


def test_regional_subdomain_merges_into_existing_root(session, monkeypatch):
    owner = Competitor(name="xTool", domain="xtool.com", product_count=120, status="discovered")
    session.add(owner)
    session.commit()
    calls: list[str] = []
    monkeypatch.setattr(disc, "assess_domain", _fake_assess(calls))

    out = disc.discover(session, "激光", seeds=["uk.xtool.com"])

    assert calls == []                                   # 不再重复探测
    assert [c["domain"] for c in out["found"]] == ["xtool.com"]
    assert out["merged"] == [{"domain": "uk.xtool.com", "merged_into": "xtool.com"}]
    assert session.query(Competitor).count() == 1


def test_apex_is_preferred_over_subdomain(session, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(disc, "assess_domain", _fake_assess(calls))

    out = disc.discover(session, "激光", seeds=["uk.xtool.com", "xtool.com"])

    assert calls == ["xtool.com"]                        # 主域先建，子域归并
    assert [c["domain"] for c in out["found"]] == ["xtool.com"]
    assert out["merged"] == [{"domain": "uk.xtool.com", "merged_into": "xtool.com"}]


def test_same_root_seeds_collapse_to_one_record(session, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(disc, "assess_domain", _fake_assess(calls))

    out = disc.discover(session, "激光", seeds=["uk.xtool.com", "de.xtool.com"])

    assert len(calls) == 1                               # 同一根域只探测一次
    assert len(out["found"]) == 1
    assert len(out["merged"]) == 1
    assert session.query(Competitor).count() == 1


def test_multiple_subdomains_merge_without_duplicate_found(session, monkeypatch):
    session.add(Competitor(name="xTool", domain="xtool.com", status="discovered"))
    session.commit()
    monkeypatch.setattr(disc, "assess_domain", _fake_assess([]))

    out = disc.discover(session, "激光", seeds=["uk.xtool.com", "de.xtool.com", "store.xtool.com"])

    assert len(out["found"]) == 1                        # 所有者只出现一次
    assert len(out["merged"]) == 3


def test_home_title_unescapes_entities(monkeypatch):
    class FakeResp:
        text = "<html><head><title>Tecovas &amp; Co &#8211; Boots</title></head></html>"

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            return FakeResp()

    monkeypatch.setattr(disc, "make_client", lambda timeout=12: FakeClient())
    assert disc.fetch_home_title("https://tecovas.com") == "Tecovas & Co – Boots"
