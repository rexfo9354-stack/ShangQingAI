"""扩展收藏入库：评论日期与评论快照补齐（P13 评论趋势的数据源）。"""

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.crawler.capture_import import _parse_review_date, import_captures
from app.db import Base
from app.models import all_models  # noqa: F401  确保全部表注册
from app.models.product import Product
from app.models.review import Review, ReviewSnapshot
from app.services.trends import review_trends


@pytest.fixture()
def session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _capture(**over):
    rec = {
        "id": "cap-1",
        "url": "https://demo.example/products/lamp",
        "title": "Lamp",
        "platform": "Shopify",
        "price": "49.00",
        "reviewItems": [
            {"author": "A", "rating": 5, "content": "great", "date": "2024-05-01"},
            {"author": "B", "rating": 4, "content": "good", "date": "May 2, 2024"},
        ],
    }
    rec.update(over)
    return rec


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2024-05-01", "2024-05-01"),
        ("2024-05-01T10:30:00Z", "2024-05-01"),
        ("2024/05/01", "2024-05-01"),
        ("May 1, 2024", "2024-05-01"),
        ("1 May 2024", "2024-05-01"),
        ("May 1, 2024 at 3:00 PM", "2024-05-01"),
        ("", None),
        ("unknown", None),
    ],
)
def test_parse_review_date_formats(raw, expected):
    got = _parse_review_date(raw)
    if expected is None:
        assert got is None
    else:
        assert got is not None and got.strftime("%Y-%m-%d") == expected


def test_import_writes_review_date_and_snapshot(session):
    out = import_captures(session, [_capture()])
    assert out["reviews"] == 2

    prod = session.scalar(select(Product).where(Product.handle == "lamp"))
    dates = sorted(
        r.review_date.strftime("%Y-%m-%d")
        for r in session.scalars(select(Review).where(Review.product_id == prod.id))
    )
    assert dates == ["2024-05-01", "2024-05-02"]

    snap = session.scalar(select(ReviewSnapshot).where(ReviewSnapshot.product_id == prod.id))
    assert snap is not None
    assert snap.review_count == 2
    assert snap.avg_rating == 4.5

    # 趋势接口读快照：扩展来源也应出现在评论曲线上
    trend = review_trends(session, product_id=prod.id, days=90)
    assert trend["points"] and trend["points"][-1]["review_count"] == 2


def test_reimport_does_not_duplicate_snapshot(session):
    import_captures(session, [_capture()])
    again = import_captures(session, [_capture()])
    assert again["reviews"] == 0
    snaps = session.scalars(select(ReviewSnapshot)).all()
    assert len(snaps) == 1
    reviews = session.scalars(select(Review)).all()
    assert len(reviews) == 2
