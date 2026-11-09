"""告警 Webhook 触达（Phase 1 闭环补齐）。

- ALERT_WEBHOOK_URL 留空：不触达，delivery_status 保持 pending（站内可见）；
- 配置后：告警落库时尽力投递一次，HTTP 2xx → delivered，其余 → failed；
- 投递失败只记录状态，不抛出、不阻塞采集主流程。
"""

from __future__ import annotations

import logging

import httpx

from app.config import get_config

log = logging.getLogger(__name__)


def dispatch_alert(alert, event=None) -> str:
    """尽力投递单条告警，返回最新 delivery_status。"""
    cfg = get_config()
    url = (cfg.alert_webhook_url or "").strip()
    if not url:
        return alert.delivery_status or "pending"
    payload = {
        "type": "competitor_alert",
        "alert": alert.as_dict(),
        "event": event.as_dict() if event is not None else None,
    }
    try:
        resp = httpx.post(url, json=payload, timeout=cfg.alert_webhook_timeout)
        if 200 <= resp.status_code < 300:
            alert.delivery_status = "delivered"
        else:
            alert.delivery_status = "failed"
            log.warning("告警 Webhook 返回 %s：%s", resp.status_code, resp.text[:200])
    except Exception as exc:
        alert.delivery_status = "failed"
        log.warning("告警 Webhook 投递失败（不影响事件/采集）: %s", exc)
    return alert.delivery_status
