"""竞品商品价格监测：周期拉取 Shopify products.json 并写入 ProductSnapshot。

429 治理（§17.2）：
- 店铺级冷却：某店返回 429 时只冷却该店，其余店铺继续（不再因首店 429 中止整轮）；
- 可选出口代理（CRAWLER_PROXY_URL）：切换出口 IP 兜底；
- 状态外显：/api/status 的 price_monitor 暴露每店最近结果与冷却剩余时间。
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from app.config import get_config
from app.crawler.shopify import _commit_session_with_retry, sync_shopify_store_prices
from app.db import SessionLocal
from app.models.competitor import Competitor, Store
from app.services.crawl_guard import is_crawling

log = logging.getLogger(__name__)
_cfg = get_config()

_STATE: dict[str, Any] = {
    "last_run_at": None,
    "last_ok": None,
    "last_error": "",
    "last_stats": {},
    "interval_minutes": _cfg.price_monitor_minutes,
    "stores": {},  # store_id(str) -> 每店状态
}


def _store_key(store_id: int) -> str:
    return str(store_id)


def _store_state(store: Store) -> dict[str, Any]:
    return _STATE["stores"].setdefault(
        _store_key(store.id),
        {
            "store_id": store.id,
            "url": store.url or "",
            "last_run_at": None,
            "last_ok": None,
            "last_reason": "",
            "last_error": "",
            "cooldown_until": 0.0,
            "last_synced": 0,
            "data_source": "",
            "fallback_at": 0.0,
        },
    )


def monitor_state() -> dict[str, Any]:
    """对外状态快照：每店冷却剩余秒数按当前时间换算，避免前端自行算时区。"""
    now = time.time()
    stores = []
    for entry in _STATE["stores"].values():
        cooldown = float(entry.get("cooldown_until") or 0.0)
        stores.append({
            **entry,
            "cooldown_remaining_seconds": int(max(0.0, cooldown - now)),
            "cooldown_until_iso": (
                datetime.fromtimestamp(cooldown, tz=timezone.utc).isoformat() if cooldown > now else ""
            ),
        })
    return {
        **{k: v for k, v in _STATE.items() if k != "stores"},
        "stores": stores,
        "proxy_enabled": bool((_cfg.crawler_proxy_url or "").strip()),
    }


def _fallback_due(entry: dict[str, Any]) -> bool:
    """兜底节流：仅 products.json 受限时启用，且同店按配置间隔最多一次。"""
    if not getattr(_cfg, "crawler_html_fallback_enabled", False):
        return False
    if int(getattr(_cfg, "crawler_html_fallback_limit", 0) or 0) <= 0:
        return False
    last = float(entry.get("fallback_at") or 0.0)
    return time.time() - last >= float(_cfg.crawler_html_fallback_minutes) * 60


def _run_fallback(session, store: Store, entry: dict[str, Any], stats: dict[str, Any]) -> int:
    """products.json 被限流时走 suggest/HTML 兜底，返回本轮同步成功的商品数。"""
    from app.crawler.shopify_fallback import sync_store_prices_via_fallback

    entry["fallback_at"] = time.time()
    try:
        row = sync_store_prices_via_fallback(session, store, limit=_cfg.crawler_html_fallback_limit)
    except Exception as exc:
        log.exception("价格兜底异常 %s: %s", store.url, exc)
        stats["errors"].append(f"{store.url} fallback: {exc}")
        return 0
    synced = int(row.get("synced") or 0)
    stats["synced"] += synced
    stats["fallback_synced"] += synced
    stats["fallback"].append({
        "store": store.url,
        "synced": synced,
        "checked": int(row.get("checked") or 0),
        "failed": int(row.get("failed") or 0),
        "by_suggest": int(row.get("by_suggest") or 0),
        "by_html": int(row.get("by_html") or 0),
    })
    if synced:
        entry["last_ok"] = True
        entry["last_reason"] = "fallback"
        entry["data_source"] = "suggest" if row.get("by_suggest") else "html"
        entry["last_synced"] = synced
        entry["last_error"] = ""
        log.info("价格兜底同步 %s：%s/%s 个商品", store.url, synced, row.get("checked"))
    return synced


def run_price_monitor() -> dict[str, Any]:
    """对所有 Shopify 店铺同步现价（每次 upsert 写入 ProductSnapshot）。"""
    started = datetime.now(timezone.utc)
    stats: dict[str, Any] = {
        "stores": 0,
        "synced": 0,
        "failed": 0,
        "skipped": 0,
        "fallback_synced": 0,
        "fallback": [],
        "rate_limited_stores": [],
        "errors": [],
    }
    try:
        with SessionLocal() as session:
            stores = session.scalars(
                select(Store)
                .join(Competitor, Store.competitor_id == Competitor.id)
                .where(Competitor.is_shopify.is_(True))
            ).all()
            stats["stores"] = len(stores)
            store_delay = max(0.0, float(_cfg.crawler_store_delay_seconds))
            for idx, store in enumerate(stores):
                entry = _store_state(store)
                entry["url"] = store.url or entry.get("url") or ""
                if is_crawling(store.id):
                    # 该店正在全店采集：本轮跳过，避免并发 upsert 同一批商品触发唯一约束/锁冲突
                    stats["skipped"] += 1
                    entry["last_reason"] = "crawling"
                    log.info("价格监测跳过正在采集的店铺 %s", store.url)
                    continue
                cooldown = float(entry.get("cooldown_until") or 0.0)
                if cooldown > time.time():
                    # 该店仍在自身冷却窗口内：跳过 JSON 拉取，但到期可走 HTML 兜底
                    if _fallback_due(entry):
                        _run_fallback(session, store, entry, stats)
                    else:
                        stats["skipped"] += 1
                        entry["last_reason"] = entry.get("last_reason") or "cooldown"
                    log.info(
                        "价格监测跳过店铺 %s 的 products.json（冷却剩余 %ss）",
                        store.url,
                        int(cooldown - time.time()),
                    )
                    continue
                if idx and store_delay:
                    time.sleep(store_delay)
                entry["last_run_at"] = started.isoformat()
                try:
                    row = sync_shopify_store_prices(session, store)
                    entry["last_synced"] = int(row.get("synced") or 0)
                    stats["synced"] += int(row.get("synced") or 0)
                    stats["failed"] += int(row.get("failed") or 0)
                    reason = str(row.get("reason") or "")
                    entry["last_reason"] = reason
                    if reason == "rate_limited":
                        # 店铺级冷却：仅该店退避，其余店铺按计划继续，避免整轮停摆
                        entry["cooldown_until"] = time.time() + _cfg.crawler_rate_limit_cooldown_minutes * 60
                        entry["last_ok"] = False
                        entry["last_error"] = "429 rate limited"
                        stats["rate_limited_stores"].append(store.url)
                        log.warning(
                            "价格监测被 Shopify 限流（%s），该店冷却 %s 分钟，继续其余店铺",
                            store.url,
                            _cfg.crawler_rate_limit_cooldown_minutes,
                        )
                        # JSON 端被封但商品页可用：立即走一次 HTML 兜底，保证价格仍有更新
                        if _fallback_due(entry):
                            _run_fallback(session, store, entry, stats)
                        continue
                    if not int(row.get("total_raw") or 0):
                        stats["skipped"] += 1
                        entry["last_ok"] = False
                        entry["last_error"] = reason or "no_data"
                        log.warning("价格监测跳过 %s：无返回数据 (%s)", store.url, reason or "empty")
                        continue
                    entry["last_ok"] = True
                    entry["last_error"] = ""
                    entry["cooldown_until"] = 0.0
                    entry["data_source"] = "products_json"
                except Exception as exc:
                    stats["failed"] += 1
                    stats["errors"].append(f"{store.url}: {exc}")
                    entry["last_ok"] = False
                    entry["last_error"] = str(exc)[:200]
                    log.exception("价格监测失败 %s", store.url)
            _commit_session_with_retry(session)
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
    if stats["rate_limited_stores"]:
        stats["rate_limited"] = True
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
