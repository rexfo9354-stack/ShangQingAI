"""定时调度：周期爬取店铺 + 广告快照（APScheduler）。"""

from __future__ import annotations

import atexit
import logging
import os
import threading
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from app.config import get_config
from app.db import SessionLocal, init_db
from app.crawler.ads_collector import import_ads_from_dir, snapshot_all_ads

log = logging.getLogger(__name__)
_cfg = get_config()


def _pid_alive(pid: int) -> bool:
    """跨平台进程存活检测（Windows: kernel32；POSIX: os.kill(pid, 0)）。"""
    if os.name == "nt":
        try:
            import ctypes

            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if handle:
                k32.CloseHandle(handle)
                return True
            return False
        except Exception:
            return True  # 无法判断时保守返回存活，避免双跑
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def acquire_scheduler_lock(lock_path: str | Path) -> bool:
    """PID 文件锁：防止 api 进程与 scheduler 进程同时跑同一批任务（Phase 0 P0）。

    锁文件内容为占用进程 PID；PID 已死则视为陈旧锁，自动抢占。
    """
    path = Path(lock_path)
    if path.exists():
        try:
            pid_line = path.read_text(encoding="utf-8").strip()
        except OSError:
            pid_line = ""
        if pid_line.isdigit():
            pid = int(pid_line)
            if pid != os.getpid() and _pid_alive(pid):
                log.warning("调度器锁被占用 (pid=%s)，本实例退出", pid)
                return False
        # 陈旧锁：PID 已死或非法 → 抢占
        log.info("检测到陈旧调度锁 (%s)，抢占", pid_line or "empty")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(os.getpid()), encoding="utf-8")
    except OSError as exc:
        log.error("无法写调度器锁 %s: %s", path, exc)
        return False
    atexit.register(lambda: path.unlink(missing_ok=True))
    return True


def job_crawl_platform(platform: str) -> None:
    """按平台采集（Phase 5–8）：各平台独立调度，统一走 connector_sync。"""
    init_db()
    from app.services.connector_sync import sync_platform

    with SessionLocal() as session:
        try:
            result = sync_platform(session, platform)
            log.info("平台采集完成 %s: stores=%s upserted=%s failed=%s",
                     platform, result.get("stores"), result.get("upserted"), result.get("failed"))
        except Exception as exc:
            log.exception("平台采集失败 %s: %s", platform, exc)


def job_crawl_all_stores() -> None:
    for item in platform_crawl_plan():
        job_crawl_platform(item["platform"])


def platform_crawl_plan(cfg=None) -> list[dict]:
    """各平台采集计划：关闭的连接器或间隔 <=0 不排程。"""
    cfg = cfg or _cfg
    plan: list[dict] = []
    from app.services.connector_sync import PLATFORMS

    for platform in PLATFORMS:
        minutes = int(getattr(cfg, f"crawl_schedule_{platform}_minutes", 0) or 0)
        if minutes <= 0:
            continue
        if not bool(getattr(cfg, f"connector_{platform}_enabled", True)):
            continue
        plan.append({
            "platform": platform,
            "minutes": minutes,
            "job_id": f"crawl_stores_{platform}",
        })
    return plan


def job_ads_snapshot() -> None:
    init_db()
    with SessionLocal() as session:
        import_ads_from_dir(session)
        n = snapshot_all_ads(session)
        log.info("广告快照完成，共 %s 条活跃广告", n)


def job_voc_analysis() -> None:
    """VOC 定时分析（Phase 2）：只处理未分析评论，单批上限防长跑；失败降级 rules_fallback。"""
    init_db()
    from app.agents import voc_agent

    with SessionLocal() as session:
        try:
            result = voc_agent.run(session, limit=_cfg.voc_schedule_limit)
            log.info(
                "VOC 定时分析完成：classified=%s pending_left=%s source=%s",
                result.get("classified"),
                result.get("pending_left"),
                (result.get("meta") or {}).get("analysis_source"),
            )
        except Exception as exc:
            log.exception("VOC 定时分析失败: %s", exc)


def job_demand_generate() -> None:
    """需求候选定时生成 + 补 rationale（Phase 2；解释不改分）。"""
    init_db()
    from app.services import voc as voc_svc

    with SessionLocal() as session:
        try:
            r = voc_svc.generate_demand_candidates(session)
            log.info("需求候选定时生成：created=%s updated=%s", r.get("created"), r.get("updated"))
        except Exception as exc:
            log.exception("需求候选定时生成失败: %s", exc)
            return
    with SessionLocal() as session:
        try:
            rr = voc_svc.generate_demand_rationales(session)
            log.info("需求解释 ：generated=%s llm=%s rules=%s", rr.get("generated"), rr.get("llm"), rr.get("rules_fallback"))
        except Exception as exc:
            log.exception("需求解释生成失败: %s", exc)





def job_seo_crawl() -> None:
    """SEO 定时采集：竞品首页 + 前 N 个商品页（§17.3 缺口）。"""
    init_db()
    from app.crawler.web import crawl_competitor_seo
    from app.models.competitor import Competitor

    with SessionLocal() as session:
        ids = session.scalars(select(Competitor.id).order_by(Competitor.id)).all()
    stats = {"competitors": 0, "pages": 0, "failed": 0}
    limit = max(1, int(_cfg.seo_schedule_limit))
    for cid in ids:
        with SessionLocal() as session:
            try:
                r = crawl_competitor_seo(session, cid, limit=limit, crawl_products=True)
                s = r.get("stats") or {}
                if r.get("error"):
                    stats["failed"] += 1
                    log.warning("SEO 采集跳过竞品#%s: %s", cid, r["error"])
                    continue
                stats["competitors"] += 1
                stats["pages"] += int(s.get("pages") or 0)
                stats["failed"] += int(s.get("failed") or 0)
            except Exception as exc:
                stats["failed"] += 1
                log.exception("SEO 采集失败 竞品#%s: %s", cid, exc)
    log.info("SEO 定时采集完成: %s", stats)


def job_embed_index(*, full: bool = False) -> dict:
    """Embedding 增量补建；full=True 时循环到无新实体（启动全量补建用）。"""
    init_db()
    from app.services import embeddings as emb_svc

    total = 0
    batches = 0
    with SessionLocal() as session:
        while True:
            result = emb_svc.ensure_embeddings(session, limit=max(1, int(_cfg.embed_index_limit)))
            if not result.get("available"):
                log.warning("Embedding 补建不可用（模型未就绪）: %s", result.get("detail") or result)
                break
            n = int(result.get("embedded") or 0)
            total += n
            batches += 1
            if n == 0 or not full:
                break
            if batches >= 50:  # 启动补建上限，剩余交给定时增量
                log.info("Embedding 启动补建达到单轮上限（%s 批），剩余由定时任务继续", batches)
                break
    log.info("Embedding 补建完成: embedded=%s batches=%s full=%s", total, batches, full)
    return {"embedded": total, "batches": batches, "full": full}


def job_ads_online() -> None:
    """广告在线定时采集：Meta Ad Library（未配置 token 时诚实跳过）。"""
    init_db()
    from app.services.external_fetch import fetch_external_sources, integrations_status
    from app.models.competitor import Competitor

    if not integrations_status().get("meta_ad_library", {}).get("configured"):
        log.info("广告在线采集跳过：未配置 META_AD_LIBRARY_TOKEN / META_ACCESS_TOKEN")
        return
    with SessionLocal() as session:
        comps = session.scalars(
            select(Competitor).where(Competitor.status == "active").order_by(Competitor.id).limit(_cfg.ads_online_limit)
        ).all()
        names = [(c.id, c.name) for c in comps if c.name]
    stats = {"competitors": 0, "ads": 0, "errors": 0}
    for cid, name in names:
        with SessionLocal() as session:
            try:
                r = fetch_external_sources(
                    session, query=name, sources=["meta_ad_library"],
                    geo=_cfg.pop_default_geo, competitor_id=cid,
                )
                src = (r.get("sources") or {}).get("meta_ad_library") or {}
                if src.get("error"):
                    stats["errors"] += 1
                    log.warning("广告在线采集失败 %s: %s", name, src["error"])
                else:
                    stats["competitors"] += 1
                    stats["ads"] += int((src.get("ads_import") or {}).get("added") or 0)
            except Exception as exc:
                stats["errors"] += 1
                log.exception("广告在线采集异常 %s: %s", name, exc)
    with SessionLocal() as session:
        try:
            snapshot_all_ads(session)
        except Exception as exc:
            log.exception("广告在线采集后快照失败: %s", exc)
    log.info("广告在线采集完成: %s", stats)


def main() -> None:
    init_db()
    if not _cfg.scheduler_enabled:
        log.info("SCHEDULER_ENABLED=false，调度器未启动（可手动运行脚本）")
        return
    if not acquire_scheduler_lock(_cfg.scheduler_lock_path):
        return
    sched = BlockingScheduler(timezone="UTC")
    plan = platform_crawl_plan()
    for item in plan:
        sched.add_job(
            lambda platform=item["platform"]: job_crawl_platform(platform),
            IntervalTrigger(minutes=item["minutes"]),
            id=item["job_id"],
            max_instances=1,
            coalesce=True,
        )
    sched.add_job(job_ads_snapshot, IntervalTrigger(minutes=_cfg.ads_snapshot_minutes), id="ads_snapshot", max_instances=1, coalesce=True)
    log.info(
        "调度器启动: %s | ads=%smin (pid=%s)",
        " / ".join(f"{i['platform']}={i['minutes']}min" for i in plan) or "无启用的采集平台",
        _cfg.ads_snapshot_minutes,
        os.getpid(),
    )
    # Phase 0：与 api 进程分工——独立 scheduler 容器（IN_PROCESS_SCHEDULER=true）
    # 额外接管价格监测与备份，确保 api IN_PROCESS_SCHEDULER=false 时这两类任务不丢
    if _cfg.in_process_scheduler and _cfg.price_monitor_enabled:
        from app.services.price_monitor import run_price_monitor

        sched.add_job(
            run_price_monitor,
            IntervalTrigger(minutes=max(1, _cfg.price_monitor_minutes)),
            id="price_monitor",
            max_instances=1,
            coalesce=True,
        )
        log.info("价格监测已并入调度进程 · 每 %s 分钟", _cfg.price_monitor_minutes)
    if _cfg.in_process_scheduler and _cfg.backup_enabled:
        from app.services.backup import run_backup

        sched.add_job(
            lambda: run_backup("scheduled"),
            IntervalTrigger(minutes=max(10, _cfg.backup_interval_minutes)),
            id="db_backup",
            max_instances=1,
            coalesce=True,
        )
        log.info("数据库备份已并入调度进程 · 每 %s 分钟", _cfg.backup_interval_minutes)
    if _cfg.in_process_scheduler and _cfg.voc_schedule_enabled:
        sched.add_job(
            job_voc_analysis,
            IntervalTrigger(minutes=_cfg.voc_analyze_minutes),
            id="voc_analysis",
            max_instances=1,
            coalesce=True,
        )
        sched.add_job(
            job_demand_generate,
            IntervalTrigger(minutes=_cfg.demand_generate_minutes),
            id="demand_generate",
            max_instances=1,
            coalesce=True,
        )
        log.info(
            "VOC 定时任务已并入调度进程 · 分析每 %s 分钟（单批 %s 条）/ 需求生成每 %s 分钟",
            _cfg.voc_analyze_minutes,
            _cfg.voc_schedule_limit,
            _cfg.demand_generate_minutes,
        )
    register_aux_jobs(sched)
    sched.start()


def register_aux_jobs(sched) -> None:
    """SEO / Embedding / 广告在线任务（独立 scheduler 与 api 进程内调度共用）。"""
    if _cfg.seo_schedule_enabled:
        sched.add_job(
            job_seo_crawl,
            IntervalTrigger(minutes=max(1, _cfg.seo_schedule_minutes)),
            id="seo_crawl",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        log.info("SEO 定时采集已排程 · 每 %s 分钟（单竞品 %s 页）", _cfg.seo_schedule_minutes, _cfg.seo_schedule_limit)
    if _cfg.embed_index_enabled:
        sched.add_job(
            job_embed_index,
            IntervalTrigger(minutes=max(1, _cfg.embed_index_minutes)),
            id="embed_index",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        log.info("Embedding 增量索引已排程 · 每 %s 分钟（单批 %s）", _cfg.embed_index_minutes, _cfg.embed_index_limit)
        if _cfg.embed_backfill_on_startup:
            threading.Thread(target=job_embed_index, kwargs={"full": True}, name="embed_backfill", daemon=True).start()
    if _cfg.ads_online_enabled:
        sched.add_job(
            job_ads_online,
            IntervalTrigger(minutes=max(60, _cfg.ads_online_minutes)),
            id="ads_online",
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        log.info("广告在线采集已排程 · 每 %s 分钟", _cfg.ads_online_minutes)


_bg_scheduler = None


def start_inprocess_jobs() -> None:
    """api 进程内调度（IN_PROCESS_SCHEDULER=true 时）：SEO / Embedding / 广告在线。

    价格监测与备份由各自 start_*_scheduler 负责，避免重复排程。
    """
    global _bg_scheduler
    if not _cfg.in_process_scheduler or _bg_scheduler is not None:
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
    except ImportError:
        log.warning("未安装 APScheduler，进程内辅助调度未启动")
        return
    _bg_scheduler = BackgroundScheduler(timezone="UTC")
    register_aux_jobs(_bg_scheduler)
    _bg_scheduler.start()


def stop_inprocess_jobs() -> None:
    global _bg_scheduler
    if _bg_scheduler:
        _bg_scheduler.shutdown(wait=False)
        _bg_scheduler = None


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()