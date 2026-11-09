"""变化事件与告警落库（Phase 1 竞品监控闭环 · 由采集钩子调用，V2.0 §3）。

设计：
- 事件类型/摘要/严重度 100% 来自 processors.events（纯函数）；
- 同窗去重（EVENT_DEDUP_HOURS）：同一竞品+商品+类型+同一 change_summary 的
  未处理事件不重复生成，防采集频率波动刷爆事件表（§3.7 验收第 2 条）；
- 告警只有达到阈值（ALERT_MIN_SEVERITY）才生成，low 变化只留事件不告警；
- 首采静默（EVENTS_QUIET_FIRST_SYNC）：存量商品已多的店铺首次接入时，
  一次性加全目录的 PRODUCT_NEW 事件是噪声不是情报——存量商品 >=5 的店铺首采静默；
- 不 commit：与调用方（采集循环）共享事务，由外层统一提交，避免长事务/锁竞争恶化。
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.config import get_config
from app.models.event import Alert, CompetitorEvent
from app.processors import events as ev

log = logging.getLogger(__name__)

# 非价格事件的固定严重度（§3.5：上新 low / 捄件 medium / 下架 medium）
_CONTENT_EVENT_SEVERITY = {
    ev.EVENT_PRODUCT_NEW: "low",
    ev.EVENT_PRODUCT_CHANGE: "medium",
    ev.EVENT_PRODUCT_DELISTED: "medium",
}


def _store_has_many_products(session, store_id: int | None, threshold: int = 5) -> bool:
    if not store_id:
        return False
    from app.models.product import Product

    n = session.scalar(select(func.count()).select_from(Product).where(Product.store_id == store_id)) or 0
    return n >= threshold



def record_snapshot_events(
    session,
    *,
    competitor_id: int,
    store_id: int | None,
    product_id: int,
    title: str,
    created: bool,
    prev_title_hash: str | None,
    prev_description_hash: str | None,
    prev_price: float | None,
    prev_available: bool | None,
    new_title_hash: str,
    new_description_hash: str,
    new_price: float,
    new_available: bool,
    now: datetime | None = None,
) -> list[CompetitorEvent]:
    """根据快照差异记录事件（可返回空列表；全部决策确定性）。"""
    cfg = get_config()
    now = now or datetime.now(timezone.utc)
    events_to_create: list[tuple[str, str, float | None]] = []  # (type, summary, pct)

    # ① 价格变化（触发快照写入的原因之一）
    if not created and prev_price is not None:
        price_change = ev.classify_price_change(prev_price, new_price)
        if price_change and abs(price_change[1]) > 0.05:  # 忽略亚分级噪声（<0.05%）
            etype, pct = price_change
            summary = ev.build_change_summary(etype, title=title, old_price=prev_price, new_price=new_price, pct=pct)
            events_to_create.append((etype, summary, pct))

    # ② 上架/捄件/下架
    if created:
        if not (cfg.events_quiet_first_sync and _store_has_many_products(session, store_id or 0)):
            summary = ev.build_change_summary(ev.EVENT_PRODUCT_NEW, title=title, new_price=new_price)
            events_to_create.append((ev.EVENT_PRODUCT_NEW, summary, None))
    else:
        title_changed = bool(prev_title_hash) and prev_title_hash != new_title_hash
        desc_changed = bool(prev_description_hash) and prev_description_hash != new_description_hash
        lost = bool(prev_available) and not new_available
        for etype in ev.snapshot_change_events(
            created=created, title_changed=title_changed, description_changed=desc_changed, availability_lost=lost
        ):
            events_to_create.append((etype, ev.build_change_summary(etype, title=title, new_price=new_price), None))

    if not events_to_create:
        return []

    dedupe_key = lambda etype, summary: f"{etype}|{product_id or 0}|{hashlib.sha1(summary.encode('utf-8')).hexdigest()[:24]}"
    dedup_since = now - timedelta(hours=cfg.event_dedup_hours)
    created_events: list[CompetitorEvent] = []
    for etype, summary, pct in events_to_create:
        dkey = dedupe_key(etype, summary)
        dup = session.scalar(
            select(CompetitorEvent)
            .where(
                CompetitorEvent.competitor_id == competitor_id,
                CompetitorEvent.product_id == product_id,
                CompetitorEvent.event_type == etype,
                CompetitorEvent.status == "open",
                CompetitorEvent.dedupe_key == dkey,
                CompetitorEvent.detected_at >= dedup_since,
            )
            .limit(1)
        )
        if dup is not None:
            continue
        if etype in (ev.EVENT_PRICE_DOWN, ev.EVENT_PRICE_UP):
            severity = ev.price_change_severity(
                abs(pct or 0),
                critical_pct=cfg.price_severity_critical_pct,
                high_pct=cfg.price_severity_high_pct,
                medium_pct=cfg.price_severity_medium_pct,
            )
        else:
            severity = _CONTENT_EVENT_SEVERITY.get(etype, "low")
        is_price = etype in (ev.EVENT_PRICE_DOWN, ev.EVENT_PRICE_UP)
        old_value = f"{prev_price:.2f}" if is_price and prev_price is not None else ""
        new_value = f"{new_price:.2f}" if is_price else ""
        event = CompetitorEvent(
            competitor_id=competitor_id,
            store_id=store_id,
            product_id=product_id,
            event_type=etype,
            old_value=old_value,
            new_value=new_value,
            change_pct=pct,
            change_summary=summary,
            severity=severity,
            status="open",
            detected_at=now,
            dedupe_key=dkey,
        )
        session.add(event)
        session.flush()  # 取 event.id 供告警关联
        created_events.append(event)
        if ev.severity_meets(severity, cfg.alert_min_severity):
            if is_price and pct is not None:
                content = f"竞品#{competitor_id} 商品#{product_id} {summary}（{etype}，幅度 {pct:+.1f}%）"
            else:
                content = f"竞品#{competitor_id} 商品#{product_id} {summary}（{etype}）"
            alert = Alert(
                event_id=event.id,
                alert_level=severity,
                title=summary[:200],
                content=content,
                delivery_status="pending",
                created_at=now,
            )
            session.add(alert)
            session.flush()
            try:
                from app.services.alert_dispatch import dispatch_alert

                dispatch_alert(alert, event)
            except Exception:  # 触达故障不得影响事件记录（外层采集事务继续）
                log.exception("告警 Webhook 触达异常（已忽略） alert=%s", alert.id)
    if created_events:
        log.info("竞品事件新增 %d 条（竞品#%s 商品#%s）", len(created_events), competitor_id, product_id)
    return created_events
