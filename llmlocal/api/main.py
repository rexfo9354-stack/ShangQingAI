"""竞品雷达 AI 平台 · FastAPI 入口。

启动：uvicorn api.main:app --host 127.0.0.1 --port 5559

Phase 0 加固（V2.0 实施方案 §9）：
- 日志轮转（RotatingFileHandler -> data/logs）；
- CORS 白名单（替代 allow_origins=["*"]，扩展来源用 allow_origin_regex 放行）；
- API 认证：API_AUTH_TOKEN 配置后，非 loopback 访问需 Bearer Token（loopback 默认豁免，
  覆盖浏览器控制台与 Chrome 扩展桥接）；Token 留空 = 维持单机现状不启用。
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import CONFIG, get_config
from app.db import get_db, init_db
from app.services import admin_db as admin_db_svc
from api.routes import (admin, ads, agents, a2a, chat, competitors, connectors, dashboard as dash_routes, events as event_routes, extension, industry, ollama, opportunities, products, reviews, search, tasks, voc, workflows)
from api.routes import v1_industry, v1_market, v1_mapping, v1_stats

_STATIC = Path(__file__).resolve().parent.parent / "static"


def setup_logging() -> None:
    """Phase 0 P1：文件日志 + 轮转（控制台交给 uvicorn）。"""
    cfg = get_config()
    try:
        log_dir = Path(cfg.log_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(log_dir / "cr-radar.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root = logging.getLogger()
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    except OSError as exc:
        logging.getLogger(__name__).warning("日志文件初始化失败（仅控制台日志生效）: %s", exc)


setup_logging()

app = FastAPI(title="商擎 AI 平台", version="0.1.1", docs_url="/api/docs", openapi_url="/api/openapi.json")

_cfg0 = get_config()
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cfg0.cors_allow_origins,
    allow_origin_regex=_cfg0.cors_allow_origin_regex or None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 认证豁免路径：健康检查 / 文档（文档在启用 token 时仍受 loopback 便利，但不进豁免白名单需再讨论）
_AUTH_PUBLIC_PATHS = {"/api/health", "/api/openapi.json", "/api/docs"}
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _client_ip(request) -> str:
    return getattr(request.client, "host", "") if request.client else ""


async def _auth_gate(request, call_next):
    """Phase 0 P0：Token 认证。

    规则（可审计、最小改动、兼容扩展桥接）：
    - API_AUTH_TOKEN 留空 → 不启用（单机单用户现状）；
    - 配置后：/api 下所有端点（豁免 _AUTH_PUBLIC_PATHS）需要
      Authorization: Bearer <token> 或 X-Api-Token: <token>；
    - 本机来源（loopback）默认豁免：_eq 控制台与扩展 Service Worker 的
      fetch 均从 127.0.0.1 发起，行为不变；局域网/公网访问必须带 token。
    """
    if request.method == "OPTIONS":
        return await call_next(request)
    cfg = get_config()
    path = request.url.path
    if path.startswith("/api") and cfg.api_auth_token:
        public = path in _AUTH_PUBLIC_PATHS
        allowed = public
        if not allowed:
            host = _client_ip(request)
            if cfg.auth_allow_loopback and host in _LOOPBACK_HOSTS:
                allowed = True
            if not allowed:
                header = request.headers.get("authorization", "")
                if header.startswith("Bearer ") and header[7:].strip() == cfg.api_auth_token:
                    allowed = True
                elif request.headers.get("x-api-token", "") == cfg.api_auth_token:
                    allowed = True
        if not allowed:
            logging.getLogger(__name__).warning(
                "未授权访问被拒: %s %s from %s", request.method, path, _client_ip(request) or "unknown"
            )
            return JSONResponse(
                {"detail": "未授权：请携带 Authorization: Bearer <API_AUTH_TOKEN>"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
    return await call_next(request)


@app.middleware("http")
async def auth_middleware(request, call_next):
    return await _auth_gate(request, call_next)


@app.middleware("http")
async def no_cache_static(request, call_next):
    """静态资源禁用缓存，避免浏览器命中旧的 app.js 导致白屏。"""
    response = await call_next(request)
    if request.url.path.startswith("/static") or request.url.path in ("/", "/favicon.ico"):
        response.headers["Cache-Control"] = "no-store, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response

app.include_router(admin.router, prefix="/api", tags=["admin"])
app.include_router(dash_routes.router, prefix="/api", tags=["dashboard"])
app.include_router(competitors.router, prefix="/api", tags=["competitors"])
app.include_router(connectors.router, prefix="/api", tags=["connectors"])
app.include_router(products.router, prefix="/api", tags=["products"])
app.include_router(reviews.router, prefix="/api", tags=["reviews"])
app.include_router(ads.router, prefix="/api", tags=["ads"])
app.include_router(agents.router, prefix="/api", tags=["agents"])
app.include_router(a2a.router, prefix="/api/a2a", tags=["a2a"])
app.include_router(chat.router, prefix="/api", tags=["chat"])
app.include_router(tasks.router, prefix="/api", tags=["tasks"])
app.include_router(search.router, prefix="/api", tags=["search"])
app.include_router(event_routes.router, prefix="/api", tags=["events"])
app.include_router(voc.router, prefix="/api", tags=["voc"])
app.include_router(opportunities.router, prefix="/api", tags=["opportunities"])
app.include_router(workflows.router, prefix="/api", tags=["workflows"])
app.include_router(industry.router, prefix="/api", tags=["industry"])
app.include_router(extension.router, prefix="/api", tags=["extension"])
app.include_router(ollama.router, prefix="/api", tags=["ollama"])
# Phase 1 · 行业品类标准库 RESTful v1
app.include_router(v1_industry.router, prefix="/api/v1", tags=["industry-standard"])
app.include_router(v1_market.router, prefix="/api/v1", tags=["market"])
app.include_router(v1_mapping.router, prefix="/api/v1", tags=["category-mapping"])
app.include_router(v1_stats.router, prefix="/api/v1", tags=["stats"])


class AdminPurgeIn(BaseModel):
    bucket: str


@app.post("/api/admin/purge")
def admin_purge_bucket_main(body: AdminPurgeIn, db: Session = Depends(get_db)):
    """整类清空（与 admin 路由双注册，避免旧进程未加载 routes 时 404）。"""
    try:
        return admin_db_svc.purge_bucket(db, body.bucket)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.on_event("startup")
def _startup() -> None:
    init_db()
    cfg = get_config()
    if cfg.in_process_scheduler:
        if cfg.price_monitor_enabled:
            from app.services.price_monitor import start_price_monitor_scheduler

            start_price_monitor_scheduler()
        else:
            logging.getLogger(__name__).info("PRICE_MONITOR_ENABLED=false，进程内价格监测未启动")
        from app.services.backup import start_backup_scheduler

        start_backup_scheduler()
        from app.services.scheduler import start_inprocess_jobs

        start_inprocess_jobs()
    else:
        logging.getLogger(__name__).info(
            "IN_PROCESS_SCHEDULER=false：进程内调度/备份关闭，交由独立 scheduler 容器（防 api+scheduler 双跑）"
        )


@app.on_event("shutdown")
def _shutdown() -> None:
    from app.services.backup import stop_backup_scheduler
    from app.services.price_monitor import stop_price_monitor_scheduler
    from app.services.scheduler import stop_inprocess_jobs

    stop_price_monitor_scheduler()
    stop_backup_scheduler()
    stop_inprocess_jobs()


@app.get("/.well-known/agent-card.json")
def well_known_agent_card():
    return a2a.agent_card()


@app.get("/api/health")
def health():
    """公开健康检查（免认证豁免路径，用于负载探测与容器 healthcheck）。"""
    return {"ok": True, "version": app.version}


@app.get("/api/status")
def status():
    from app.llm import ollama_admin
    from app.services import dashboard
    with_ = __import__("app.db", fromlist=["SessionLocal"]).SessionLocal()
    try:
        data = dashboard.status(with_)
        from app.config import get_config

        cfg = get_config()
        data["llm_provider"] = cfg.llm_provider
        if cfg.llm_provider == "openai":
            # §19.3 云端模式：就绪判据为已配置 Key，引擎卡片显示云端模型，无本地下载流程
            data["ollama"] = bool(cfg.openai_api_key)
            data["ollama_models"] = [cfg.openai_model] if cfg.openai_api_key else []
            data["active_model"] = cfg.openai_model if cfg.openai_api_key else None
            data["ollama_detail"] = {"provider": "openai", "base_url": cfg.openai_base_url, "configured_model": cfg.openai_model}
        else:
            ollama = ollama_admin.check_status()
            data["ollama_detail"] = ollama
            data["ollama"] = ollama.get("ok", False)
            data["ollama_models"] = ollama.get("models", [])
            data["active_model"] = ollama.get("active_model")
        from app.services.price_monitor import monitor_state

        data["price_monitor"] = monitor_state()
        from api.routes.extension import extension_status as _ext_status

        data["extension"] = _ext_status()
        data["app_version"] = app.version
        data["purge_api"] = True
        return data
    finally:
        with_.close()


@app.get("/api/config")
def public_config():
    return CONFIG.public_dict()


@app.get("/")
def index() -> FileResponse:
    return FileResponse(_STATIC / "index.html")


@app.get("/favicon.ico")
def favicon() -> FileResponse:
    return FileResponse(_STATIC / "favicon.svg")


if _STATIC.exists():
    app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")