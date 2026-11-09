"""P07 外部数据源 · .env 读写（本地 Agent，不回传完整密钥）。

Phase 0 加固（V2.0 实施方案 §9.3）：
- 永不返回明文（field_status 只返回 set/hint 掩码）；
- 写入值守名单校验（POP_ENV_KEYS 外的键一律拒绝）；
- 值中含换行/回车 → 拒绝（防 .env 注入新键）；
- 单值长度上限 2048；
- 每次变更写审计日志（仅键名，不记值）。
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any

from dotenv import set_key

from app.config import _ENV_PATH, reload_config

log = logging.getLogger(__name__)

POP_ENV_KEYS: tuple[str, ...] = (
    "SERPER_API_KEY",
    "SERPER_API_URL",
    "SERPAPI_API_KEY",
    "YOUTUBE_API_KEY",
    "REDDIT_CLIENT_ID",
    "REDDIT_CLIENT_SECRET",
    "REDDIT_USER_AGENT",
    "REDDIT_USERNAME",
    "REDDIT_PASSWORD",
    "META_AD_LIBRARY_TOKEN",
    "META_ACCESS_TOKEN",
    "META_GRAPH_VERSION",
    "POP_DEFAULT_GEO",
    "GOOGLE_ADS_DEVELOPER_TOKEN",
    "GOOGLE_ADS_CLIENT_ID",
    "GOOGLE_ADS_CLIENT_SECRET",
    "GOOGLE_ADS_REFRESH_TOKEN",
    "GOOGLE_ADS_CUSTOMER_ID",
    # Phase 5 平台连接器：页面录入凭证/开关，保存后写入 .env 并热加载
    "CONNECTOR_AMAZON_ENABLED",
    "CONNECTOR_EBAY_ENABLED",
    "AMAZON_PAAPI_ACCESS_KEY",
    "AMAZON_PAAPI_SECRET_KEY",
    "AMAZON_PARTNER_TAG",
    "AMAZON_PAAPI_HOST",
    "AMAZON_PAAPI_REGION",
    "AMAZON_PAAPI_SEARCH_INDEX",
    "EBAY_CLIENT_ID",
    "EBAY_CLIENT_SECRET",
    "EBAY_MARKETPLACE_ID",
)

_PLACEHOLDER_RE = re.compile(r"^[\u2022•*.\s]+$")


def _mask(value: str) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    if len(v) <= 4:
        return "••••"
    return "••••" + v[-4:]


def _is_unchanged_sentinel(value: str) -> bool:
    v = (value or "").strip()
    if not v:
        return False
    return bool(_PLACEHOLDER_RE.match(v)) or v.startswith("••••")


def field_status(key: str, raw: str) -> dict[str, Any]:
    v = (raw or "").strip()
    return {"key": key, "set": bool(v), "hint": _mask(v) if v else ""}


def get_pop_env_form() -> dict[str, Any]:
    reload_config()
    fields = {k: field_status(k, os.environ.get(k, "")) for k in POP_ENV_KEYS}
    return {"env_path": str(_ENV_PATH), "fields": fields}


def apply_pop_env_updates(updates: dict[str, str | None]) -> dict[str, Any]:
    if not _ENV_PATH.parent.exists():
        _ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not _ENV_PATH.exists():
        _ENV_PATH.touch()

    applied: list[str] = []
    skipped: list[str] = []
    rejected: list[str] = []

    for key, value in updates.items():
        if key not in POP_ENV_KEYS:
            skipped.append(key)
            continue
        if value is None:
            continue
        text = str(value)
        if _is_unchanged_sentinel(text):
            skipped.append(key)
            continue
        if "\n" in text or "\r" in text:
            rejected.append(key)  # 防 .env 注入换行制造新键
            log.warning("POP 凭证更新被拒（含换行）: %s", key)
            continue
        if len(text) > 2048:
            rejected.append(key)
            log.warning("POP 凭证更新被拒（超长 %d 字符）: %s", len(text), key)
            continue
        set_key(str(_ENV_PATH), key, text.strip(), quote_mode="never")
        os.environ[key] = text.strip()
        applied.append(key)

    reload_config()
    if applied:
        log.info("POP 凭证更新 applied=%s skipped=%s", applied, skipped)  # 仅键名审计，不记值
    return {"ok": True, "applied": applied, "skipped": skipped, "rejected": rejected, "fields": get_pop_env_form()["fields"]}
