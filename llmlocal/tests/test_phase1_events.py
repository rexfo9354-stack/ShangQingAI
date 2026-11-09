"""Phase 1 竞品监控闭环（V2.0 §3.7 验收）：

- processors.events 纯函数：变化幅度 / 分级 / 摘要（全确定性，零 LLM）；
- services.competitor_events.record_snapshot_events：
  * 同一变化不会在去重窗口内反复生成重复事件（§3.7 第 2 条）；
  * 告警只按 ALERT_MIN_SEVERITY 阈值生成（§3.5：low 不告警）；
  * 首采静默：存量店铺首采不批量生成 PRODUCT_NEW；
  * 不 commit（由调用方事务统一提交）。
不依赖网络与 LLM。
"""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models import all_models
from app.models.event import Alert, CompetitorEvent
from app.processors import events as ev
from app.services import competitor_events as svc

NOW = datetime.now(timezone.utc)


@pytest.fixture()
def session():
    # check_same_thread=False + StaticPool：内存库跨线程共享（API 用例里 TestClient 在工作线程跑）
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    from app.db import Base

    Base.metadata.create_all(bind=engine)
    S = sessionmaker(bind=engine)
    s = S()
    yield s
    s.close()


# ---------------------------------------------------------------------------
# 纯函数层
# ---------------------------------------------------------------------------

def test_change_pct_basic_and_none():
    assert ev.change_pct(100.0, 80.0) == -20.0
    assert ev.change_pct(100.0, 130.0) == 30.0
    assert ev.change_pct(None, 80.0) is None
    assert ev.change_pct(0, 80.0) is None          # 旧价 0 无基准
    assert ev.change_pct("x", 80.0) is None        # 非法输入不抛异常


def test_classify_price_change_direction():
    assert ev.classify_price_change(100.0, 90.0) == (ev.EVENT_PRICE_DOWN, -10.0)
    assert ev.classify_price_change(100.0, 110.0)[0] == ev.EVENT_PRICE_UP
    assert ev.classify_price_change(100.0, 100.0) is None  # 无变化
    assert ev.classify_price_change(None, 90.0) is None


def test_price_change_severity_thresholds():
    assert ev.price_change_severity(31.0, critical_pct=30, high_pct=15, medium_pct=5) == "critical"
    assert ev.price_change_severity(30.0, critical_pct=30, high_pct=15, medium_pct=5) == "critical"
    assert ev.price_change_severity(15.0, critical_pct=30, high_pct=15, medium_pct=5) == "high"
    assert ev.price_change_severity(5.0, critical_pct=30, high_pct=15, medium_pct=5) == "medium"
    assert ev.price_change_severity(4.9, critical_pct=30, high_pct=15, medium_pct=5) == "low"


def test_snapshot_change_events_order_and_content():
    assert ev.snapshot_change_events(created=True, title_changed=False, description_changed=False, availability_lost=False) == [ev.EVENT_PRODUCT_NEW]
    out = ev.snapshot_change_events(created=False, title_changed=True, description_changed=False, availability_lost=True)
    assert out == [ev.EVENT_PRODUCT_CHANGE, ev.EVENT_PRODUCT_DELISTED]
    assert ev.snapshot_change_events(created=False, title_changed=False, description_changed=False, availability_lost=False) == []


def test_build_change_summary_is_deterministic():
    a = ev.build_change_summary(ev.EVENT_PRICE_DOWN, title="Xtool Laser", old_price=99.99, new_price=79.99, pct=-20.0)
    b = ev.build_change_summary(ev.EVENT_PRICE_DOWN, title="Xtool Laser", old_price=99.99, new_price=79.99, pct=-20.0)
    assert a == b                      # 相同输入恒定输出（无 LLM / 时间戳）
    assert "79.99" in a and "-20.0%" in a


def test_severity_meets():
    assert ev.severity_meets("critical", "medium") is True
    assert ev.severity_meets("medium", "medium") is True
    assert ev.severity_meets("low", "medium") is False


# ---------------------------------------------------------------------------
# 服务层 record_snapshot_events
# ---------------------------------------------------------------------------

def _record(session, store_id=1, product_id=1, **kw):
    args = dict(
        competitor_id=1,
        store_id=store_id,
        product_id=product_id,
        title="Test Laser Engraver",
        created=False,
        prev_title_hash="t1",
        prev_description_hash="d1",
        prev_price=100.0,
        prev_available=True,
        new_title_hash="t1",
        new_description_hash="d1",
        new_price=100.0,
        new_available=True,
        now=NOW,
    )
    args.update(kw)
    return svc.record_snapshot_events(session, **args)


def test_no_change_no_events(session):
    assert _record(session) == []
    assert session.scalars(select(CompetitorEvent)).all() == []


def test_price_cut_creates_event_and_alert_above_threshold(session):
    """降价 20% = high 级（§3.5：15–30% 为 high）→ 有事件；达到默认 medium 阈值 → 有告警。"""
    events = _record(session, new_price=80.0)
    assert len(events) == 1
    e = events[0]
    assert e.event_type == ev.EVENT_PRICE_DOWN
    assert e.change_pct == -20.0
    assert e.severity == "high"
    assert e.status == "open"
    assert e.dedupe_key
    # high ≥ ALERT_MIN_SEVERITY=medium → 生成告警
    alerts = session.scalars(select(Alert)).all()
    assert len(alerts) == 1
    assert alerts[0].event_id == e.id
    assert alerts[0].delivery_status == "pending"


def test_small_price_change_no_event_no_alert(session):
    """0.03% 噪声变化：不生成事件不生成告警。"""
    events = _record(session, new_price=100.03)
    assert events == []
    assert session.scalars(select(Alert)).all() == []


def test_dedup_same_change_not_repeated_within_window(session):
    """同一变化不会反复生成重复事件（§3.7 验收第 2 条）。"""
    first = _record(session, new_price=80.0, now=NOW)
    assert len(first) == 1
    # 4h 后采集到同样价格与同样 prev（模拟反复写入同页面内容）
    second = _record(session, new_price=80.0, now=NOW + timedelta(hours=4))
    assert second == []
    third = _record(session, new_price=80.0, now=NOW + timedelta(hours=71))
    assert third == []
    # 超窗（73h）→ 允许再次记录
    fourth = _record(session, new_price=80.0, now=NOW + timedelta(hours=73))
    assert len(fourth) == 1
    all_events = session.scalars(select(CompetitorEvent)).all()
    assert len(all_events) == 2


def test_dedup_broken_when_event_acknowledged(session):
    """事件被确认后即使同窗也允许新事件（用户已处理过旧事件）。"""
    first = _record(session, new_price=80.0)[0]
    first.status = "acknowledged"
    session.flush()
    again = _record(session, new_price=80.0, now=NOW + timedelta(hours=1))
    assert len(again) == 1


def test_first_sync_quiet_for_existing_store(session):
    """首采静默：存量商品 >=5 的店铺首采不生成 PRODUCT_NEW（防 46k 行噪声）。"""
    from app.models.competitor import Store
    from app.models.product import Product

    store = Store(competitor_id=1, url="https://x.example")
    session.add(store)
    session.flush()
    for i in range(5):
        session.add(Product(store_id=store.id, external_id=f"p{i}", handle=f"p{i}", title=f"P{i}", price=10.0, currency="USD"))
    session.flush()

    events = _record(session, store_id=store.id, product_id=1, created=True, now=NOW)
    assert events == []  # 静默


def test_product_new_for_empty_store(session):
    """空店铺首采：PRODUCT_NEW 正常生成（无存量噪声问题）。"""
    from app.models.competitor import Store

    store = Store(competitor_id=1, url="https://y.example")
    session.add(store)
    session.flush()
    events = _record(session, store_id=store.id, created=True, prev_price=None, prev_available=None, now=NOW)
    assert [e.event_type for e in events] == [ev.EVENT_PRODUCT_NEW]
    # PRODUCT_NEW = low，低于默认 medium 阈值 → 不告警
    assert session.scalars(select(Alert)).all() == []


def test_title_change_and_delist(session):
    """捄件 medium 事件 + 下架 medium 事件；标题变化生成 PRODUCT_CHANGE。"""
    events = _record(session, new_title_hash="t2", new_available=False)
    types = sorted(e.event_type for e in events)
    assert types == [ev.EVENT_PRODUCT_CHANGE, ev.EVENT_PRODUCT_DELISTED]
    # 均为 medium → 达到告警阈值
    assert len(session.scalars(select(Alert)).all()) == 2


def test_configurable_alert_threshold_blocks_medium(session, monkeypatch):
    """ALERT_MIN_SEVERITY=high 时 medium 降价只留事件不告警。"""
    import app.config as cfg_mod

    monkeypatch.setenv("ALERT_MIN_SEVERITY", "high")
    cfg_mod._cached_config = None
    try:
        events = _record(session, new_price=90.0)  # 10% → medium
        assert len(events) == 1
        assert events[0].severity == "medium"
        assert session.scalars(select(Alert)).all() == []
        # 降价 35% → critical ≥ high → 告警
        events2 = _record(session, new_price=65.0, now=NOW + timedelta(hours=1))
        assert events2[0].severity == "critical"
        assert len(session.scalars(select(Alert)).all()) == 1
    finally:
        monkeypatch.delenv("ALERT_MIN_SEVERITY", raising=False)
        cfg_mod._cached_config = None


def test_service_does_not_commit(session):
    """服务层约定不 commit：未提交前其他 session 不可见，回滚即清空。"""
    _record(session, new_price=80.0)
    session.rollback()
    assert session.scalars(select(CompetitorEvent)).all() == []


# ---------------------------------------------------------------------------
# API 层（§10.1 端点）：临时 app 挂真路由，内存库
# ---------------------------------------------------------------------------

@pytest.fixture()
def api_client(session):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import app.db as app_db
    from api.routes import events as event_routes

    app = FastAPI()
    app.include_router(event_routes.router, prefix="/api")
    app.dependency_overrides[app_db.get_db] = lambda: session
    return TestClient(app)


def test_api_event_flow_list_ack_ignore(api_client, session):
    e = _record(session, new_price=80.0)[0]  # high 降价事件
    session.commit()

    # 列表（open）
    resp = api_client.get("/api/competitor-events")
    assert resp.status_code == 200
    rows = resp.json()
    assert len(rows) == 1 and rows[0]["event_type"] == ev.EVENT_PRICE_DOWN

    # 详情含关联告警
    detail = api_client.get(f"/api/competitor-events/{e.id}").json()
    assert len(detail["alerts"]) == 1

    # 过滤
    assert api_client.get("/api/competitor-events", params={"event_type": ev.EVENT_PRODUCT_NEW}).json() == []
    assert api_client.get("/api/competitor-events", params={"severity": "critical"}).json() == []

    # acknowledge → 状态与告警确认时间联动
    resp = api_client.post(f"/api/competitor-events/{e.id}/acknowledge")
    assert resp.status_code == 200 and resp.json()["status"] == "acknowledged"
    alert = session.scalars(select(Alert)).first()
    assert alert.acknowledged_at is not None
    # acknowledged 后 open 列表为空
    assert api_client.get("/api/competitor-events").json() == []

    # ignore + 404
    assert api_client.post(f"/api/competitor-events/{e.id}/ignore").json()["status"] == "ignored"
    assert api_client.get("/api/competitor-events/99999").status_code == 404


def test_api_alerts_list_and_ack(api_client, session):
    _record(session, new_price=80.0)
    session.commit()
    rows = api_client.get("/api/alerts").json()
    assert len(rows) == 1 and rows[0]["event"] is not None
    unack = api_client.get("/api/alerts", params={"only_unacknowledged": "true"}).json()
    assert len(unack) == 1
    aid = rows[0]["id"]
    resp = api_client.post(f"/api/alerts/{aid}/acknowledge")
    assert resp.status_code == 200 and resp.json()["acknowledged_at"]
    assert api_client.get("/api/alerts", params={"only_unacknowledged": "true"}).json() == []
