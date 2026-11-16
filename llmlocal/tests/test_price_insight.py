"""价格洞察单元测试（P13）。

覆盖：
- product_price_change：纯函数边界（空时间线 / 单点 / 涨跌 / flat / ±0.004 阈值 /
  current_price 覆盖 / 首尾相同但中间变动）；
- product_price_timeline：快照优先、回退 PriceEvent、两者皆无；
- competitor_price_trends：handle 去重、status 过滤、跨竞品隔离、排序。
"""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import Base
from app.models import all_models  # noqa: F401
from app.models.competitor import Competitor, Store
from app.models.product import PriceEvent, Product, ProductSnapshot
from app.services.price_insight import (
    competitor_price_trends,
    product_price_change,
    product_price_timeline,
)

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def session():
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _pt(price):
    return {"price": price}


# ── product_price_change：纯函数 ─────────────────────────────


def test_change_empty_timeline():
    r = product_price_change([])
    assert r["price_changed"] is False
    assert r["price_delta"] == 0.0
    assert r["price_direction"] == "flat"
    assert r["price_points"] == 0
    assert r["first_price"] is None and r["previous_price"] is None

    r2 = product_price_change([], current_price=99.0)
    assert r2["first_price"] == 99.0 and r2["previous_price"] == 99.0
    assert r2["price_changed"] is False


def test_change_single_point():
    r = product_price_change([_pt(100.0)])
    assert r["price_points"] == 1
    assert r["price_delta"] == 0.0
    assert r["price_direction"] == "flat"
    assert r["price_changed"] is False
    assert r["first_price"] == 100.0 and r["previous_price"] == 100.0


def test_change_up_and_down():
    up = product_price_change([_pt(100.0), _pt(120.0)])
    assert up["price_changed"] is True
    assert up["price_delta"] == 20.0
    assert up["price_direction"] == "up"
    assert up["first_price"] == 100.0 and up["previous_price"] == 100.0

    down = product_price_change([_pt(120.0), _pt(100.0)])
    assert down["price_changed"] is True
    assert down["price_delta"] == -20.0
    assert down["price_direction"] == "down"


def test_change_flat_series():
    r = product_price_change([_pt(100.0), _pt(100.0), _pt(100.0)])
    assert r["price_changed"] is False
    assert r["price_direction"] == "flat"
    assert r["price_delta"] == 0.0


def test_change_threshold_boundary():
    # |delta| 恰为 0.004（不足 1 分）：round 到 0.0 → 不算变动、方向 flat
    r = product_price_change([_pt(100.0)], current_price=100.004)
    assert r["price_delta"] == 0.0
    assert r["price_changed"] is False
    assert r["price_direction"] == "flat"

    # 恰 1 分钱 → 变动生效
    up = product_price_change([_pt(100.0)], current_price=100.01)
    assert up["price_delta"] == 0.01
    assert up["price_changed"] is True
    assert up["price_direction"] == "up"

    down = product_price_change([_pt(100.0)], current_price=99.99)
    assert down["price_delta"] == -0.01
    assert down["price_changed"] is True
    assert down["price_direction"] == "down"


def test_change_current_price_override():
    # current_price 覆盖末点：delta = current - 倒数第二个点
    r = product_price_change([_pt(100.0), _pt(120.0)], current_price=110.0)
    assert r["price_delta"] == 10.0
    assert r["price_direction"] == "up"
    assert r["price_points"] == 2
    assert r["first_price"] == 100.0
    assert r["previous_price"] == 100.0  # timeline[-2]


def test_change_first_equals_last_but_middle_dipped():
    # 首尾同价但中间降过：unique>1 → changed；末段回升 → up
    r = product_price_change([_pt(100.0), _pt(80.0), _pt(100.0)])
    assert r["price_changed"] is True
    assert r["price_direction"] == "up"
    assert r["price_delta"] == 20.0
    assert r["first_price"] == 100.0
    assert r["previous_price"] == 80.0


def test_change_early_move_but_last_leg_flat():
    # 早前变过、末两段持平：changed=True（unique>1）但 direction=flat
    r = product_price_change([_pt(100.0), _pt(80.0), _pt(80.0)])
    assert r["price_changed"] is True
    assert r["price_direction"] == "flat"
    assert r["price_delta"] == 0.0


# ── product_price_timeline：DB 读取 ─────────────────────────


def _mk_competitor_store(session, cid=1, sid=1):
    session.add(Competitor(id=cid, name=f"c{cid}", domain=f"c{cid}.com"))
    session.flush()
    session.add(Store(id=sid, competitor_id=cid, url=f"https://c{cid}.com"))
    session.flush()


def _mk_product(session, pid, sid, **kw):
    args = dict(store_id=sid, external_id=f"e{pid}", handle=f"h{pid}", title=f"p{pid}")
    args.update(kw)
    session.add(Product(id=pid, **args))
    session.flush()


def test_timeline_prefers_snapshots(session):
    _mk_competitor_store(session)
    _mk_product(session, 1, 1)
    base = NOW - timedelta(days=2)
    for i, price in enumerate((100.0, 120.0)):
        session.add(ProductSnapshot(
            product_id=1, crawl_time=base + timedelta(hours=i), price=price))
    # 快照存在时应完全忽略 PriceEvent
    session.add(PriceEvent(product_id=1, price=999.0, observed_at=base))
    session.commit()

    tl = product_price_timeline(session, 1)
    assert [p["price"] for p in tl] == [100.0, 120.0]
    assert all("at" in p and "compare_at" in p for p in tl)


def test_timeline_falls_back_to_events(session):
    _mk_competitor_store(session)
    _mk_product(session, 1, 1)
    base = NOW - timedelta(days=1)
    session.add(PriceEvent(product_id=1, price=90.0, observed_at=base + timedelta(minutes=5)))
    session.add(PriceEvent(product_id=1, price=95.0, observed_at=base))
    session.commit()

    tl = product_price_timeline(session, 1)
    assert [p["price"] for p in tl] == [95.0, 90.0]  # 按 observed_at 排序


def test_timeline_empty(session):
    _mk_competitor_store(session)
    _mk_product(session, 1, 1)
    session.commit()
    assert product_price_timeline(session, 1) == []


# ── competitor_price_trends：聚合 ────────────────────────────


def test_trends_dedupe_filter_sort(session):
    _mk_competitor_store(session, cid=1, sid=1)
    _mk_competitor_store(session, cid=2, sid=2)

    # A：handle=wayne，有变动（+20）
    _mk_product(session, 1, 1, handle="wayne", title="Wayne A", price=120.0)
    base = NOW - timedelta(days=1)
    for i, price in enumerate((100.0, 120.0)):
        session.add(ProductSnapshot(product_id=1, crawl_time=base + timedelta(hours=i), price=price))
    # B：同 handle 去重（应被 A 挤掉）
    _mk_product(session, 2, 1, handle="wayne", title="Wayne B", price=999.0)
    # C：无快照（空时间线，不算变动）
    _mk_product(session, 3, 1, handle="belt", title="Belt C", price=50.0)
    # D：已下架，应被过滤
    _mk_product(session, 4, 1, handle="hat", title="Hat D", price=10.0, status="removed")
    # E：竞品 2 的商品，不应出现在竞品 1 的结果里
    _mk_product(session, 5, 2, handle="other", title="Other E", price=77.0)
    session.commit()

    out = competitor_price_trends(session, 1)
    ids = [p["id"] for p in out["products"]]
    assert ids == [1, 3]  # 变动的排前；去重、下架、跨竞品均排除
    assert out["product_count"] == 2
    assert out["changed_count"] == 1
    assert out["competitor_id"] == 1

    changed = out["products"][0]
    assert changed["price_history"] and changed["price_changed"] is True
    assert changed["price_delta"] == 20.0 and changed["price_direction"] == "up"

    unchanged = out["products"][1]
    assert unchanged["price_changed"] is False
    assert unchanged["price_points"] == 0

    assert "price_monitor" in out
