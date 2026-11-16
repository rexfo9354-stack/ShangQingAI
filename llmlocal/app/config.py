"""竞品雷达 AI 平台 — 统一配置（.env）。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# 容器部署时可用 APP_ENV_FILE 指向持久化卷（如 /app/data/.env），避免重建镜像丢失页面录入的凭证
_ENV_PATH = Path(os.environ.get("APP_ENV_FILE") or (Path(__file__).resolve().parent.parent / ".env"))
load_dotenv(_ENV_PATH)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _env_bool(key: str, default: bool) -> bool:
    raw = os.environ.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(key: str, default: int) -> int:
    raw = os.environ.get(key)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


@dataclass(frozen=True)
class AppConfig:
    # Web
    web_host: str
    web_port: int
    web_debug: bool

    # Ollama
    ollama_url: str
    ollama_main_model: str
    ollama_small_model: str
    ollama_embed_model: str
    ollama_timeout: float
    ollama_keep_alive: str

    # Cloud LLM（§19.3 云端模型可选）：LLM_PROVIDER=ollama|openai
    llm_provider: str
    openai_base_url: str
    openai_api_key: str
    openai_model: str

    # DB
    database_url: str

    # Redis
    redis_url: str

    # Crawler
    crawler_headless: bool
    crawler_timeout: float
    crawler_user_agent: str
    crawler_concurrency: int
    crawler_max_products: int
    crawler_retry_max: int
    crawler_retry_base_seconds: float
    crawler_page_delay_seconds: float
    crawler_store_delay_seconds: float
    crawler_rate_limit_cooldown_minutes: float
    # 可选出口代理（429 封禁时改用不同出口 IP；留空 = 直连）
    crawler_proxy_url: str
    # products.json 被限流时的 HTML 兜底（商品页 JSON-LD）
    crawler_html_fallback_enabled: bool
    crawler_html_fallback_limit: int
    crawler_html_fallback_minutes: int
    # 非 Shopify 站点（sitemap / 分类页 / JSON-LD）逐商品抓取间隔（秒）
    crawler_nonshopify_delay: float

    # --- Phase 5–8 平台 Connector（§7）---
    connector_feed_dir: str
    industry_feed_dir: str
    connector_shopify_enabled: bool
    connector_amazon_enabled: bool
    connector_ebay_enabled: bool
    connector_walmart_enabled: bool
    connector_ebay_marketplace_id: str
    connector_amazon_paapi_host: str
    connector_amazon_paapi_region: str
    connector_amazon_paapi_search_index: str

    # Scheduler
    scheduler_enabled: bool
    crawl_schedule_minutes: int
    crawl_schedule_shopify_minutes: int
    crawl_schedule_amazon_minutes: int
    crawl_schedule_ebay_minutes: int
    crawl_schedule_walmart_minutes: int
    ads_snapshot_minutes: int
    price_monitor_enabled: bool
    price_monitor_minutes: int
    # SEO 采集 + Embedding 索引补建（§17.3 缺口补齐）
    seo_schedule_enabled: bool
    seo_schedule_minutes: int
    seo_schedule_limit: int
    embed_index_enabled: bool
    embed_index_minutes: int
    embed_index_limit: int
    embed_backfill_on_startup: bool
    # 广告在线采集（Meta Ad Library；未配置 token 时诚实跳过）
    ads_online_enabled: bool
    ads_online_minutes: int
    ads_online_limit: int

    # AI Agent
    llm_enabled: bool
    use_langgraph: bool

    # Search / POP 外部数据源
    serper_api_key: str
    serper_api_url: str
    serpapi_api_key: str
    youtube_api_key: str
    reddit_client_id: str
    reddit_client_secret: str
    reddit_user_agent: str
    reddit_username: str
    reddit_password: str
    meta_ad_library_token: str
    meta_access_token: str
    meta_graph_version: str
    pop_default_geo: str

    # TikTok Creative Center（无公开 API，走 Serper / SERPAPI 代理搜索）
    tiktok_api_key: str  # 可选：TikTok Marketing API（白名单）；留空时走 Serper 代理
    tiktok_api_url: str  # Creative Center 爬取入口（可选）

    # Google Ads / Keyword Planner
    google_ads_developer_token: str
    google_ads_client_id: str
    google_ads_client_secret: str
    google_ads_refresh_token: str
    google_ads_customer_id: str

    # Ads import dir
    ads_import_dir: str

    # --- Phase 0 安全加固（V2.0 实施方案 §9）---
    # API 认证：留空 = 不启用（单机现状兼容）；配置后局域网/远程访问需携带 Bearer Token
    api_auth_token: str
    auth_allow_loopback: bool
    cors_allow_origins: list[str]
    cors_allow_origin_regex: str

    # --- Phase 0 快照写放大治理（V2.0 实施方案 §8.1）---
    snapshot_skip_unchanged: bool
    snapshot_periodic_days: int

    # --- Phase 0 备份（V2.0 实施方案 §9.5）---
    backup_enabled: bool
    backup_dir: str
    backup_interval_minutes: int
    backup_retention_days: int

    # --- Phase 0 调度防重复（V2.0 实施方案 §9.4）---
    in_process_scheduler: bool
    scheduler_lock_path: str

    # --- Phase 0 日志轮转（V2.0 实施方案 §9.6）---
    log_dir: str

    # --- Phase 1 竞品监控闭环（变化事件与告警 §3.5）---
    alert_min_severity: str
    alert_webhook_url: str
    alert_webhook_timeout: float
    event_dedup_hours: int
    price_severity_critical_pct: float
    price_severity_high_pct: float
    price_severity_medium_pct: float
    events_quiet_first_sync: bool

    # --- Phase 2 VOC 用户需求闭环（§4.7 / §4.6）---
    voc_batch_size: int
    voc_max_workers: int
    voc_max_retries: int
    voc_recheck_min_confidence: float
    voc_dedup_enabled: bool
    voc_schedule_enabled: bool
    voc_analyze_minutes: int
    voc_schedule_limit: int
    demand_generate_minutes: int
    demand_window_days: int
    demand_min_group_reviews: int
    demand_weight_frequency: float
    demand_weight_growth: float
    demand_weight_severity: float
    demand_weight_coverage: float

    # --- Phase 3 商业机会闭环（§5.5 / §5.6）---
    opportunity_min_category_products: int
    opportunity_saturation_competitors: float
    opportunity_weight_demand: float
    opportunity_weight_pain: float
    opportunity_weight_competition: float
    opportunity_weight_price_space: float
    opportunity_weight_trend: float
    opportunity_weight_profitability: float

    # --- Phase 4 工作流 checkpoint / 人工审批（§8）---
    workflow_approval_enabled: bool
    workflow_max_preview_items: int
    workflow_max_retries: int
    workflow_retry_backoff_seconds: float
    workflow_min_evidence_coverage: float
    workflow_min_evidence_count: int

    @classmethod
    def load(cls) -> AppConfig:
        default_db = f"sqlite:///{str(_PROJECT_ROOT / 'data' / 'llm.db').replace(os.sep, '/')}"
        crawl_minutes = int(os.environ.get("CRAWL_SCHEDULE_MINUTES", "1440"))
        return cls(
            web_host=os.environ.get("WEB_HOST", "127.0.0.1"),
            web_port=int(os.environ.get("WEB_PORT", "8000")),
            web_debug=_env_bool("WEB_DEBUG", False),
            ollama_url=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
            ollama_main_model=os.environ.get("OLLAMA_MAIN_MODEL", "qwen2.5:7b"),
            ollama_small_model=os.environ.get("OLLAMA_SMALL_MODEL", "qwen2.5:3b"),
            ollama_embed_model=os.environ.get("OLLAMA_EMBED_MODEL", "bge-m3"),
            ollama_timeout=float(os.environ.get("OLLAMA_TIMEOUT", "120")),
            ollama_keep_alive=os.environ.get("OLLAMA_KEEP_ALIVE", "24h"),
            llm_provider=os.environ.get("LLM_PROVIDER", "ollama").strip().lower(),
            openai_base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            openai_api_key=os.environ.get("OPENAI_API_KEY", ""),
            openai_model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            database_url=os.environ.get("DATABASE_URL", default_db),
            redis_url=os.environ.get("REDIS_URL", ""),
            crawler_headless=_env_bool("CRAWLER_HEADLESS", True),
            crawler_timeout=float(os.environ.get("CRAWLER_TIMEOUT", "30")),
            # 公开端点请如实标识爬虫：冒充 Chrome 会触发 Shopify 429 local_rate_limited
            crawler_user_agent=os.environ.get("CRAWLER_USER_AGENT", "CompetitorRadar/1.0"),
            crawler_concurrency=int(os.environ.get("CRAWLER_CONCURRENCY", "3")),
            crawler_max_products=int(os.environ.get("CRAWLER_MAX_PRODUCTS", "0")),
            # 429 限流治理：指数退避重试 + 分页/店铺间节流（Shopify 按 IP 短时连发会限流）
            crawler_retry_max=max(0, _env_int("CRAWLER_RETRY_MAX", 1)),
            crawler_retry_base_seconds=max(0.1, float(os.environ.get("CRAWLER_RETRY_BASE_SECONDS", "1.0"))),
            crawler_page_delay_seconds=max(0.0, float(os.environ.get("CRAWLER_PAGE_DELAY_SECONDS", "0.6"))),
            crawler_store_delay_seconds=max(0.0, float(os.environ.get("CRAWLER_STORE_DELAY_SECONDS", "3.0"))),
            # 持续限流后的冷却期：期间不再发起采集，等待平台窗口解除
            crawler_rate_limit_cooldown_minutes=max(0.0, float(os.environ.get("CRAWLER_RATE_LIMIT_COOLDOWN_MINUTES", "15.0"))),
            crawler_proxy_url=os.environ.get("CRAWLER_PROXY_URL", "").strip(),
            crawler_html_fallback_enabled=_env_bool("CRAWLER_HTML_FALLBACK_ENABLED", True),
            crawler_html_fallback_limit=max(0, _env_int("CRAWLER_HTML_FALLBACK_LIMIT", 20)),
            crawler_html_fallback_minutes=max(1, _env_int("CRAWLER_HTML_FALLBACK_MINUTES", 60)),
            crawler_nonshopify_delay=max(0.0, float(os.environ.get("CRAWLER_NONSHOPIFY_DELAY", "0.4"))),
            # Phase 5–8：Shopify 保持在线；其余平台默认关闭，配置后按离线快照/官方 API 接入
            connector_feed_dir=os.environ.get("CONNECTOR_FEED_DIR", "data/connector_feeds"),
            industry_feed_dir=os.environ.get("INDUSTRY_FEED_DIR", "data/industry_feeds"),
            connector_shopify_enabled=_env_bool("CONNECTOR_SHOPIFY_ENABLED", True),
            connector_amazon_enabled=_env_bool("CONNECTOR_AMAZON_ENABLED", False),
            connector_ebay_enabled=_env_bool("CONNECTOR_EBAY_ENABLED", False),
            connector_walmart_enabled=_env_bool("CONNECTOR_WALMART_ENABLED", False),
            connector_ebay_marketplace_id=os.environ.get("EBAY_MARKETPLACE_ID", "EBAY_US"),
            connector_amazon_paapi_host=os.environ.get("AMAZON_PAAPI_HOST", "webservices.amazon.com"),
            connector_amazon_paapi_region=os.environ.get("AMAZON_PAAPI_REGION", "us-east-1"),
            connector_amazon_paapi_search_index=os.environ.get("AMAZON_PAAPI_SEARCH_INDEX", "All"),
            scheduler_enabled=_env_bool("SCHEDULER_ENABLED", False),
            crawl_schedule_minutes=crawl_minutes,
            crawl_schedule_shopify_minutes=_env_int("CRAWL_SCHEDULE_SHOPIFY_MINUTES", crawl_minutes),
            crawl_schedule_amazon_minutes=_env_int("CRAWL_SCHEDULE_AMAZON_MINUTES", crawl_minutes),
            crawl_schedule_ebay_minutes=_env_int("CRAWL_SCHEDULE_EBAY_MINUTES", crawl_minutes),
            crawl_schedule_walmart_minutes=_env_int("CRAWL_SCHEDULE_WALMART_MINUTES", crawl_minutes),
            ads_snapshot_minutes=int(os.environ.get("ADS_SNAPSHOT_MINUTES", "10080")),
            price_monitor_enabled=_env_bool("PRICE_MONITOR_ENABLED", True),
            price_monitor_minutes=max(1, int(os.environ.get("PRICE_MONITOR_MINUTES", "5"))),
            seo_schedule_enabled=_env_bool("SEO_SCHEDULE_ENABLED", True),
            seo_schedule_minutes=max(1, _env_int("SEO_SCHEDULE_MINUTES", 1440)),
            seo_schedule_limit=max(1, _env_int("SEO_SCHEDULE_LIMIT", 10)),
            embed_index_enabled=_env_bool("EMBED_INDEX_ENABLED", True),
            embed_index_minutes=max(1, _env_int("EMBED_INDEX_MINUTES", 60)),
            embed_index_limit=max(1, _env_int("EMBED_INDEX_LIMIT", 200)),
            embed_backfill_on_startup=_env_bool("EMBED_BACKFILL_ON_STARTUP", True),
            ads_online_enabled=_env_bool("ADS_ONLINE_ENABLED", False),
            ads_online_minutes=max(60, _env_int("ADS_ONLINE_MINUTES", 1440)),
            ads_online_limit=max(1, _env_int("ADS_ONLINE_LIMIT", 10)),
            llm_enabled=_env_bool("LLM_ENABLED", True),
            use_langgraph=_env_bool("USE_LANGGRAPH", True),
            serper_api_key=os.environ.get("SERPER_API_KEY", ""),
            serper_api_url=os.environ.get("SERPER_API_URL", "https://google.serper.dev/search"),
            serpapi_api_key=os.environ.get("SERPAPI_API_KEY", ""),
            youtube_api_key=os.environ.get("YOUTUBE_API_KEY", ""),
            reddit_client_id=os.environ.get("REDDIT_CLIENT_ID", ""),
            reddit_client_secret=os.environ.get("REDDIT_CLIENT_SECRET", ""),
            reddit_user_agent=os.environ.get("REDDIT_USER_AGENT", "ShopifyCompetitorRadar/1.0"),
            reddit_username=os.environ.get("REDDIT_USERNAME", ""),
            reddit_password=os.environ.get("REDDIT_PASSWORD", ""),
            meta_ad_library_token=os.environ.get("META_AD_LIBRARY_TOKEN", ""),
            meta_access_token=os.environ.get("META_ACCESS_TOKEN", ""),
            meta_graph_version=os.environ.get("META_GRAPH_VERSION", "v21.0"),
            pop_default_geo=os.environ.get("POP_DEFAULT_GEO", "US"),
            tiktok_api_key=os.environ.get("TIKTOK_API_KEY", ""),
            tiktok_api_url=os.environ.get("TIKTOK_API_URL", "https://ads.tiktok.com/business/creativecenter/"),
            google_ads_developer_token=os.environ.get("GOOGLE_ADS_DEVELOPER_TOKEN", ""),
            google_ads_client_id=os.environ.get("GOOGLE_ADS_CLIENT_ID", ""),
            google_ads_client_secret=os.environ.get("GOOGLE_ADS_CLIENT_SECRET", ""),
            google_ads_refresh_token=os.environ.get("GOOGLE_ADS_REFRESH_TOKEN", ""),
            google_ads_customer_id=os.environ.get("GOOGLE_ADS_CUSTOMER_ID", ""),
            ads_import_dir=os.environ.get("ADS_IMPORT_DIR", str(_PROJECT_ROOT / "data" / "ads")),
            # Phase 0 安全
            api_auth_token=os.environ.get("API_AUTH_TOKEN", ""),
            auth_allow_loopback=_env_bool("AUTH_ALLOW_LOOPBACK", True),
            cors_allow_origins=[
                o.strip()
                for o in os.environ.get(
                    "CORS_ALLOW_ORIGINS",
                    "http://127.0.0.1:5559,http://localhost:5559,http://127.0.0.1:8000,http://localhost:8000",
                ).split(",")
                if o.strip()
            ],
            cors_allow_origin_regex=os.environ.get("CORS_ALLOW_ORIGIN_REGEX", r"^chrome-extension://.*$"),
            # Phase 0 快照治理
            snapshot_skip_unchanged=_env_bool("SNAPSHOT_SKIP_UNCHANGED", True),
            snapshot_periodic_days=max(0, int(os.environ.get("SNAPSHOT_PERIODIC_DAYS", "30"))),
            # Phase 0 备份
            backup_enabled=_env_bool("BACKUP_ENABLED", True),
            backup_dir=os.environ.get("BACKUP_DIR", str(_PROJECT_ROOT / "data" / "backups")),
            backup_interval_minutes=max(10, int(os.environ.get("BACKUP_INTERVAL_MINUTES", "1440"))),
            backup_retention_days=max(1, int(os.environ.get("BACKUP_RETENTION_DAYS", "14"))),
            # Phase 0 调度形态
            in_process_scheduler=_env_bool("IN_PROCESS_SCHEDULER", True),
            scheduler_lock_path=os.environ.get("SCHEDULER_LOCK_PATH", str(_PROJECT_ROOT / "data" / "scheduler.lock")),
            # Phase 0 日志
            log_dir=os.environ.get("LOG_DIR", str(_PROJECT_ROOT / "data" / "logs")),
            # Phase 1 事件与告警
            alert_min_severity=os.environ.get("ALERT_MIN_SEVERITY", "medium"),
            # 告警 Webhook 触达：留空 = 仅站内（delivery_status 保持 pending）
            alert_webhook_url=os.environ.get("ALERT_WEBHOOK_URL", "").strip(),
            alert_webhook_timeout=max(1.0, float(os.environ.get("ALERT_WEBHOOK_TIMEOUT", "5.0"))),
            event_dedup_hours=max(1, int(os.environ.get("EVENT_DEDUP_HOURS", "72"))),
            price_severity_critical_pct=float(os.environ.get("PRICE_SEVERITY_CRITICAL_PCT", "30")),
            price_severity_high_pct=float(os.environ.get("PRICE_SEVERITY_HIGH_PCT", "15")),
            price_severity_medium_pct=float(os.environ.get("PRICE_SEVERITY_MEDIUM_PCT", "5")),
            events_quiet_first_sync=_env_bool("EVENTS_QUIET_FIRST_SYNC", True),
            # Phase 2 VOC（§4.7：批大小/并发/重试/低置信复核/去重可配置）
            voc_batch_size=max(1, int(os.environ.get("VOC_BATCH_SIZE", "10"))),
            voc_max_workers=max(1, int(os.environ.get("VOC_MAX_WORKERS", "2"))),
            voc_max_retries=max(0, int(os.environ.get("VOC_MAX_RETRIES", "1"))),
            voc_recheck_min_confidence=min(1.0, max(0.0, float(os.environ.get("VOC_RECHECK_MIN_CONFIDENCE", "0.3")))),
            voc_dedup_enabled=_env_bool("VOC_DEDUP_ENABLED", True),
            voc_schedule_enabled=_env_bool("VOC_SCHEDULE_ENABLED", True),
            voc_analyze_minutes=max(5, int(os.environ.get("VOC_ANALYZE_MINUTES", "60"))),
            voc_schedule_limit=max(1, int(os.environ.get("VOC_SCHEDULE_LIMIT", "200"))),
            demand_generate_minutes=max(60, int(os.environ.get("DEMAND_GENERATE_MINUTES", "1440"))),
            # Phase 2 需求评分（§4.6：窗口/最小样本/权重可配）
            demand_window_days=max(1, int(os.environ.get("DEMAND_WINDOW_DAYS", "30"))),
            demand_min_group_reviews=max(1, int(os.environ.get("DEMAND_MIN_GROUP_REVIEWS", "2"))),
            demand_weight_frequency=float(os.environ.get("DEMAND_WEIGHT_FREQUENCY", "0.30")),
            demand_weight_growth=float(os.environ.get("DEMAND_WEIGHT_GROWTH", "0.25")),
            demand_weight_severity=float(os.environ.get("DEMAND_WEIGHT_SEVERITY", "0.25")),
            demand_weight_coverage=float(os.environ.get("DEMAND_WEIGHT_COVERAGE", "0.20")),
            # Phase 3 商业机会（§5.5 权重与归一参考）
            opportunity_min_category_products=max(1, int(os.environ.get("OPPORTUNITY_MIN_CATEGORY_PRODUCTS", "3"))),
            opportunity_saturation_competitors=max(1.0, float(os.environ.get("OPPORTUNITY_SATURATION_COMPETITORS", "10"))),
            opportunity_weight_demand=float(os.environ.get("OPPORTUNITY_WEIGHT_DEMAND", "0.25")),
            opportunity_weight_pain=float(os.environ.get("OPPORTUNITY_WEIGHT_PAIN", "0.20")),
            opportunity_weight_competition=float(os.environ.get("OPPORTUNITY_WEIGHT_COMPETITION", "0.15")),
            opportunity_weight_price_space=float(os.environ.get("OPPORTUNITY_WEIGHT_PRICE_SPACE", "0.15")),
            opportunity_weight_trend=float(os.environ.get("OPPORTUNITY_WEIGHT_TREND", "0.10")),
            opportunity_weight_profitability=float(os.environ.get("OPPORTUNITY_WEIGHT_PROFITABILITY", "0.15")),
            # Phase 4 工作流审批（默认开启；旧直通接口不受影响）
            workflow_approval_enabled=_env_bool("WORKFLOW_APPROVAL_ENABLED", True),
            workflow_max_preview_items=max(1, int(os.environ.get("WORKFLOW_MAX_PREVIEW_ITEMS", "50"))),
            workflow_max_retries=max(0, int(os.environ.get("WORKFLOW_MAX_RETRIES", "2"))),
            workflow_retry_backoff_seconds=max(0.0, float(os.environ.get("WORKFLOW_RETRY_BACKOFF_SECONDS", "0.2"))),
            workflow_min_evidence_coverage=min(
                1.0, max(0.0, float(os.environ.get("WORKFLOW_MIN_EVIDENCE_COVERAGE", "0.25")))
            ),
            workflow_min_evidence_count=max(0, int(os.environ.get("WORKFLOW_MIN_EVIDENCE_COUNT", "1"))),
        )

    def public_dict(self) -> dict:
        return {
            "web_host": self.web_host,
            "web_port": self.web_port,
            "ollama_url": self.ollama_url,
            "ollama_main_model": self.ollama_main_model,
            "ollama_small_model": self.ollama_small_model,
            "ollama_embed_model": self.ollama_embed_model,
            "scheduler_enabled": self.scheduler_enabled,
            "database_url_short": "sqlite" if self.database_url.startswith("sqlite") else "postgresql",
            "use_langgraph": self.use_langgraph,
            # Phase 0 状态外显（不泄露 token 本体）
            "auth_enabled": bool(self.api_auth_token),
            "auth_allow_loopback": self.auth_allow_loopback,
            "in_process_scheduler": self.in_process_scheduler,
            "backup_enabled": self.backup_enabled,
            "snapshot_skip_unchanged": self.snapshot_skip_unchanged,
        }


_cached_config: AppConfig | None = None


def get_config() -> AppConfig:
    global _cached_config
    if _cached_config is None:
        # 12-factor：真实进程环境变量优先，.env 仅作缺省填充
        # （override=True 会让容器/Shell 注入的 env 被 .env 覆盖，已在 Docker 部署踩过）
        load_dotenv(_ENV_PATH, override=False)
        _cached_config = AppConfig.load()
    return _cached_config


def reload_config() -> AppConfig:
    global _cached_config
    load_dotenv(_ENV_PATH, override=False)
    _cached_config = AppConfig.load()
    return _cached_config


CONFIG = get_config()