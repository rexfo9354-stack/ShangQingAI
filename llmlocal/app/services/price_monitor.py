"""竞品商品价格监测：周期拉取 Shopify products.json 并写入 ProductSnapshot。"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from app.config import get_config
from app.crawler.shopify import fetch_products_json, sync_shopify_store_prices
from app.db import SessionLocal
from app.models.competitor import Competitor, Store

log = logging.getLogger(__name__)
_cfg = get_config()

_STATE: dict[str, Any] = {
    "last_run_at": None,
    "last_ok": None,
    "last_error": "",
    "last_stats": {},
    "interval_minutes": _cfg.price_monitor_minutes,
    "cooldown_until": 0.0,
}


def monitor_state() -> dict[str, Any]:
    return dict(_STATE)


def run_price_monitor() -> dict[str, Any]:
    """对所有 Shopify 店铺同步现价（每次 upsert 写入 ProductSnapshot）。"""
    started = datetime.now(timezone.utc)
    stats: dict[str, Any] = {"stores": 0, "synced": 0, "failed": 0, "skipped": 0, "errors": []}
    cooldown_remaining = int(max(0.0, float(_STATE.get("cooldown_until") or 0) - time.time()))
    try:
        with SessionLocal() as session:
            stores = session.scalars(
                select(Store)
                .join(Competitor, Store.competitor_id == Competitor.id)
                .where(Competitor.is_shopify.is_(True))
            ).all()
            stats["stores"] = len(stores)
            if cooldown_remaining > 0:
                # 上一轮被平台限流，冷却期内不再发请求，等待限流窗口解除
                stats["skipped"] = len(stores)
                stats["rate_limited"] = True
                stats["cooldown_remaining_seconds"] = cooldown_remaining
                log.info("价格监测处于限流冷却期，本轮跳过 %s 家店铺（剩余 %ss）", len(stores), cooldown_remaining)
            else:
                store_delay = max(0.0, float(_cfg.crawler_store_delay_seconds))
                for idx, store in enumerate(stores):
                    if idx and store_delay:
                        time.sleep(store_delay)
                    try:
                        row = sync_shopify_store_prices(session, store)
                        stats["synced"] += int(row.get("synced") or 0)
                        stats["failed"] += int(row.get("failed") or 0)
                        if row.get("reason") == "rate_limited":
                            # Shopify 按出口 IP 限流，同源店铺共享配额：本轮直接中止，避免继续冲击
                            remaining = len(stores) - idx - 1
                            stats["skipped"] += 1 + remaining
                            stats["rate_limited"] = True
                            log.warning(
                                "价格监测被 Shopify 限流（%s），本轮跳过剩余 %s 家店铺",
                                store.url,
                                remaining,
                            )
                            break
                        if not int(row.get("total_raw") or 0):
                            stats["skipped"] += 1
                            log.warning("价格监测跳过 %s：无返回数据", store.url)
                    except Exception as exc:
                        stats["failed"] += 1
                        stats["errors"].append(f"{store.url}: {exc}")
                        log.exception("价格监测失败 %s", store.url)
                session.commit()
                if stats.get("rate_limited"):
                    _STATE["cooldown_until"] = time.time() + _cfg.crawler_rate_limit_cooldown_minutes * 60
                else:
                    _STATE["cooldown_until"] = 0.0
        _STATE["last_ok"] = True
        _STATE["last_error"] = ""
    except Exception as exc:
        _STATE["last_ok"] = False
        _STATE["last_error"] = str(exc)[:400]
        log.exception("价格监测任务异常: %s", exc)
        stats["errors"].append(str(exc))
    _STATE["last_run_at"] = started.isoformat()
    _STATE["last_stats"] = stats
    _STATE["interval_minutes"] = _cfg.price_monitor_minutes
    log.info("价格监测完成: %s", stats)
    return stats


_scheduler = None


def start_price_monitor_scheduler() -> None:
    global _scheduler
    if not _cfg.price_monitor_enabled:
        log.info("PRICE_MONITOR_ENABLED=false，跳过价格监测调度")
        return
    if _scheduler is not None:
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.interval import IntervalTrigger
    except ImportError:
        log.warning("未安装 APScheduler，价格监测调度未启动")
        return

    _scheduler = BackgroundScheduler(timezone="UTC")
    mins = max(1, int(_cfg.price_monitor_minutes))
    _scheduler.add_job(
        run_price_monitor,
        IntervalTrigger(minutes=mins),
        id="price_monitor",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    _scheduler.start()
    _STATE["interval_minutes"] = mins
    log.info("价格监测调度已启动 · 每 %s 分钟", mins)
    import threading

    threading.Thread(target=run_price_monitor, name="price_monitor_bootstrap", daemon=True).start()


def stop_price_monitor_scheduler() -> None:
    global _scheduler
    if _scheduler:
        _scheduler.shutdown(wait=False)
        _scheduler = None
