"""告警 Webhook 触达（§3.5 闭环）：投递成功/失败均如实更新 delivery_status，不阻塞主流程。"""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import all_models  # noqa: F401
from app.models.event import Alert, CompetitorEvent
from app.services import alert_dispatch as ad
from app.services import competitor_events as svc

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


def _record(session, **kw):
    args = dict(
        competitor_id=1,
        store_id=1,
        product_id=1,
        title="Test Laser",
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


def _alert(session, status="pending"):
    event = CompetitorEvent(competitor_id=1, event_type="PRICE_DOWN", severity="high")
    session.add(event)
    session.flush()
    alert = Alert(event_id=event.id, alert_level="high", title="t", delivery_status=status)
    session.add(alert)
    session.flush()
    return alert, event


def test_no_webhook_keeps_pending(session, monkeypatch):
    monkeypatch.setattr(ad, "get_config", lambda: SimpleNamespace(alert_webhook_url="", alert_webhook_timeout=5.0))
    called: list[str] = []
    monkeypatch.setattr(ad.httpx, "post", lambda *a, **k: called.append("x"))
    alert, event = _alert(session)
    assert ad.dispatch_alert(alert, event) == "pending"
    assert called == []


def test_webhook_success_marks_delivered(session, monkeypatch):
    monkeypatch.setattr(
        ad, "get_config",
        lambda: SimpleNamespace(alert_webhook_url="https://hooks.example/x", alert_webhook_timeout=5.0),
    )
    payloads: list[dict] = []

    class Resp:
        status_code = 200
        text = ""

    monkeypatch.setattr(ad.httpx, "post", lambda url, json, timeout: payloads.append(json) or Resp())
    alert, event = _alert(session)
    assert ad.dispatch_alert(alert, event) == "delivered"
    assert payloads[0]["type"] == "competitor_alert"
    assert payloads[0]["event"]["event_type"] == "PRICE_DOWN"


def test_webhook_http_error_marks_failed(session, monkeypatch):
    monkeypatch.setattr(
        ad, "get_config",
        lambda: SimpleNamespace(alert_webhook_url="https://hooks.example/x", alert_webhook_timeout=5.0),
    )

    class Resp:
        status_code = 500
        text = "boom"

    monkeypatch.setattr(ad.httpx, "post", lambda *a, **k: Resp())
    alert, event = _alert(session)
    assert ad.dispatch_alert(alert, event) == "failed"


def test_webhook_exception_marks_failed_without_raising(session, monkeypatch):
    monkeypatch.setattr(
        ad, "get_config",
        lambda: SimpleNamespace(alert_webhook_url="https://hooks.example/x", alert_webhook_timeout=5.0),
    )

    def boom(*a, **k):
        raise RuntimeError("network down")

    monkeypatch.setattr(ad.httpx, "post", boom)
    alert, event = _alert(session)
    assert ad.dispatch_alert(alert, event) == "failed"   # 不抛出


def test_event_creation_dispatches_webhook(session, monkeypatch):
    """record_snapshot_events 生成告警时即触达，状态写入同一事务。"""
    monkeypatch.setattr(
        ad, "get_config",
        lambda: SimpleNamespace(alert_webhook_url="https://hooks.example/x", alert_webhook_timeout=5.0),
    )

    class Resp:
        status_code = 200
        text = ""

    calls: list[str] = []
    monkeypatch.setattr(ad.httpx, "post", lambda url, json, timeout: calls.append(url) or Resp())

    events = _record(session, new_price=80.0)
    assert len(events) == 1
    alert = session.scalars(select(Alert)).first()
    assert alert.delivery_status == "delivered"
    assert calls == ["https://hooks.example/x"]


def test_event_creation_webhook_failure_does_not_block(session, monkeypatch):
    monkeypatch.setattr(
        ad, "get_config",
        lambda: SimpleNamespace(alert_webhook_url="https://hooks.example/x", alert_webhook_timeout=5.0),
    )

    def boom(*a, **k):
        raise RuntimeError("timeout")

    monkeypatch.setattr(ad.httpx, "post", boom)
    events = _record(session, new_price=80.0)
    assert len(events) == 1                      # 事件照常记录
    alert = session.scalars(select(Alert)).first()
    assert alert.delivery_status == "failed"     # 状态如实标记
