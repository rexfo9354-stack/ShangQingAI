"""Connector 抽象层（Phase 5–8 · V2.0 §7）。

统一四件事：平台识别、配置开关、数据获取（在线 API 或离线快照）、落库。
落库复用 app.crawler.shopify.upsert_product，因此快照 / 价格事件 / 竞品事件 /
评论统计对所有平台完全一致，避免"每个平台一套写入逻辑"。

合规边界：Amazon / eBay / Walmart 不做未授权 HTML 抓取；无凭证时降级读取
本地快照（CONNECTOR_FEED_DIR/<platform>/<domain>.json），保证离线可演示、可测试。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from sqlalchemy.orm import Session

from app.config import get_config

log = logging.getLogger(__name__)


@dataclass
class ConnectorStatus:
    platform: str
    label: str
    enabled: bool
    requires_credentials: bool
    credentials_configured: bool
    live_supported: bool
    feed_available: bool
    status: str            # live / offline / disabled / needs_credentials / feed_missing
    note: str = ""
    env: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "platform": self.platform,
            "label": self.label,
            "enabled": self.enabled,
            "requires_credentials": self.requires_credentials,
            "credentials_configured": self.credentials_configured,
            "live_supported": self.live_supported,
            "feed_available": self.feed_available,
            "status": self.status,
            "note": self.note,
            "env": self.env,
        }


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:80] or "item"


def make_normalized(
    *,
    external_id: str,
    title: str,
    price: float,
    currency: str = "USD",
    handle: str = "",
    url: str = "",
    description: str = "",
    vendor: str = "",
    product_type: str = "",
    compare_at_price: float | None = None,
    images: list[str] | None = None,
    variants: list[dict] | None = None,
    tags: list[str] | None = None,
    options: dict | None = None,
    created_at: str | None = None,
    updated_at: str | None = None,
) -> dict:
    """构造与 app.processors.normalize.normalize_product 同构的商品 dict。"""
    price = round(float(price or 0), 2)
    compare = round(float(compare_at_price), 2) if compare_at_price else None
    ext = str(external_id)
    handle = handle or _slug(title or ext)
    images = images or []
    variants = variants or [{
        "external_id": f"{ext}-default",
        "title": "Default Title",
        "sku": ext,
        "price": price,
        "compare_at_price": compare,
        "option1": None,
        "option2": None,
        "option3": None,
        "available": True,
        "inventory_visible": False,
        "position": 1,
        "image_url": images[0] if images else "",
    }]
    return {
        "external_id": ext,
        "handle": handle,
        "title": (title or ext)[:300],
        "url": url,
        "description": description or "",
        "vendor": vendor or "",
        "product_type": product_type or "",
        "tags": tags or [],
        "images": images,
        "options": options or {},
        "price": price,
        "compare_at_price": compare,
        "currency": currency or "USD",
        "shopify_created_at": created_at,
        "shopify_updated_at": updated_at,
        "variants": variants,
    }


# upsert_product 直接下标访问的键（缺任一键 → KeyError，落库前必须拦截）
_CONTRACT_KEYS = (
    "external_id", "handle", "title", "url", "description", "vendor",
    "product_type", "price", "compare_at_price", "currency",
    "tags", "images", "options", "variants",
)
_CONTRACT_NONEMPTY = ("external_id", "handle", "title")


def contract_violations(item: Any) -> list[str]:
    """落库契约校验（纯函数）：返回违规原因列表，空列表 = 通过。

    - 必需键存在：upsert_product 直接下标访问的 13 键 + variants；
    - 标识字段非空：external_id / handle / title；
    - price 可数值化（variants 须为 list，compare_at_price 允许 None）。
    """
    if not isinstance(item, dict):
        return [f"item 不是 dict: {type(item).__name__}"]
    problems: list[str] = []
    for key in _CONTRACT_KEYS:
        if key not in item:
            problems.append(f"缺少键 {key}")
    for key in _CONTRACT_NONEMPTY:
        if key in item and not str(item.get(key) or "").strip():
            problems.append(f"{key} 为空")
    if "price" in item:
        try:
            float(item["price"])
        except (TypeError, ValueError):
            problems.append(f"price 非数值: {item['price']!r}")
    if "variants" in item and not isinstance(item["variants"], list):
        problems.append(f"variants 不是 list: {type(item['variants']).__name__}")
    return problems


class Connector:
    """平台连接器基类：detect / enabled / fetch_items / sync。"""

    platform: ClassVar[str] = ""
    label: ClassVar[str] = ""
    requires_credentials: ClassVar[bool] = False
    live_supported: ClassVar[bool] = False
    credential_env: ClassVar[tuple[str, ...]] = ()
    docs_url: ClassVar[str] = ""

    @property
    def cfg(self) -> Any:
        """动态读取配置，便于测试替换与运行时开关。"""
        return get_config()

    @property
    def enabled(self) -> bool:
        return bool(getattr(self.cfg, f"connector_{self.platform}_enabled", False))

    # ---------------------------------------------------------------- 状态
    def credentials_configured(self) -> bool:
        import os

        return bool(self.credential_env) and all(os.environ.get(k) for k in self.credential_env)

    def feed_base(self) -> Path:
        return Path(self.cfg.connector_feed_dir) / self.platform

    def feed_path(self, store_url: str) -> Path | None:
        """本地快照：<domain>.json，其次 products.json；不存在返回 None。"""
        base = self.feed_base()
        domain = (store_url or "").replace("https://", "").replace("http://", "").split("/")[0]
        keys = [k for k in (domain.lower(), domain.lower().replace("www.", "")) if k]
        for key in keys:
            for name in (f"{key}.json", f"{key.replace('.', '_')}.json"):
                path = base / name
                if path.exists():
                    return path
        fallback = base / "products.json"
        return fallback if fallback.exists() else None

    def feed_available(self, store_url: str | None = None) -> bool:
        if store_url:
            return self.feed_path(store_url) is not None
        return self.feed_base().exists() and any(self.feed_base().glob("*.json"))

    def status(self, store_url: str | None = None) -> ConnectorStatus:
        enabled = self.enabled
        creds = self.credentials_configured()
        feed = self.feed_available(store_url)
        if not enabled:
            state, note = "disabled", "连接器已关闭（CONNECTOR_%s_ENABLED=false）" % self.platform.upper()
        elif self.requires_credentials and not creds:
            state = "needs_credentials" if not feed else "offline"
            note = (
                f"缺少凭证 {', '.join(self.credential_env)}；当前降级读取离线快照"
                if feed else f"缺少凭证 {', '.join(self.credential_env)}，且无离线快照"
            )
        elif self.live_supported and (creds or not self.requires_credentials):
            state, note = "live", "在线通道可用"
        elif feed:
            state, note = "offline", f"离线快照：{self.feed_base()}"
        else:
            state, note = "feed_missing", f"未找到离线快照，请放置 {self.feed_base()}/<domain>.json"
        return ConnectorStatus(
            platform=self.platform,
            label=self.label,
            enabled=enabled,
            requires_credentials=self.requires_credentials,
            credentials_configured=creds,
            live_supported=self.live_supported,
            feed_available=feed,
            status=state,
            note=note,
            env=list(self.credential_env),
        )

    # ---------------------------------------------------------------- 数据获取
    def detect(self, url: str) -> bool:
        return False

    def resolve_url(self, url: str) -> str:
        return (url or "").strip().rstrip("/")

    def load_feed(self, store_url: str, *, limit: int = 0) -> list[dict]:
        path = self.feed_path(store_url)
        if path is None:
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("%s 离线快照解析失败 %s: %s", self.platform, path, exc)
            return []
        if isinstance(data, dict):
            data = data.get("products") or data.get("items") or []
        if not isinstance(data, list):
            return []
        return data[:limit] if limit and limit > 0 else data

    def http_json(
        self, method: str, url: str, *, params: dict | None = None, body: dict | None = None,
        raw_body: str | None = None, form: dict | None = None,
        headers: dict | None = None, auth: tuple[str, str] | None = None,
    ) -> dict:
        """统一 HTTP 出口（测试可打桩替换，不触网）。raw_body 保证签名与实际载荷逐字节一致。"""
        from app.crawler.client import make_client

        with make_client(timeout=max(float(self.cfg.crawler_timeout), 20)) as client:
            resp = client.request(
                method, url, params=params, json=body, content=raw_body, data=form,
                headers=headers, auth=auth,
            )
            resp.raise_for_status()
            return resp.json()

    def item_to_normalized(self, item: dict, *, base: str, currency: str) -> dict:
        raise NotImplementedError

    def fetch_items(self, store_url: str, *, limit: int = 0) -> list[dict]:
        """在线 API → 原始 item 列表；无凭证时降级离线快照。"""
        raw = self.load_feed(store_url, limit=limit)
        base = self.resolve_url(store_url)
        items = []
        for r in raw:
            try:
                items.append(self.item_to_normalized(r, base=base, currency="USD"))
            except Exception as exc:
                log.debug("%s 快照条目解析失败: %s", self.platform, exc)
        return items

    # ---------------------------------------------------------------- 落库
    def sync(self, session: Session, store: Any, *, max_products: int = 0, **_: Any) -> dict:
        from app.crawler.shopify import _commit_session_with_retry, upsert_product
        from app.models.competitor import Competitor
        from app.models.product import Product

        out: dict[str, Any] = {
            "platform": self.platform,
            "ok": False,
            "items": 0,
            "upserted": 0,
            "failed": 0,
        }
        if not self.enabled:
            out.update({"error": "connector_disabled", "hint": f"{self.label} 连接器已关闭"})
            return out

        items = self.fetch_items(store.url or "", limit=max_products)
        out["items"] = len(items)
        if not items:
            out.update({
                "error": "no_data",
                "hint": (
                    f"缺少离线快照：请放置 {self.feed_base()}/<domain>.json"
                    + (f"（需凭证 {', '.join(self.credential_env)} 才能走在线通道）" if self.requires_credentials else "")
                ),
            })
            return out

        cur = store.currency or "USD"
        for item in items:
            if max_products and out["upserted"] >= max_products:
                break
            item["currency"] = cur
            item["platform"] = self.platform
            problems = contract_violations(item)
            if problems:
                # 契约拒绝：不进 DB、不 rollback（未产生任何写入），与通用落库错误区分
                out["failed"] += 1
                out["contract_rejected"] = out.get("contract_rejected", 0) + 1
                log.warning(
                    "%s 契约拒绝条目（未落库）external_id=%s: %s",
                    self.platform, item.get("external_id", "?"), "; ".join(problems),
                )
                continue
            try:
                upsert_product(session, store, item)
                out["upserted"] += 1
            except Exception as exc:
                session.rollback()
                out["failed"] += 1
                log.exception("%s 商品落库失败: %s", self.platform, exc)
        if out["upserted"]:
            _commit_session_with_retry(session)

        from datetime import datetime, timezone

        store.last_crawl_at = datetime.now(timezone.utc)
        if (store.source or "").strip().lower() in ("manual", "discover", ""):
            store.source = f"{self.platform}_feed"
        comp = session.get(Competitor, store.competitor_id) if store.competitor_id else None
        if comp is not None:
            comp.platform = self.platform
            comp.product_count = int(
                session.query(Product)
                .filter(Product.store_id == store.id, Product.status == "active")
                .count()
            )
        session.commit()
        out["ok"] = bool(out["upserted"])
        out["active_products"] = comp.product_count if comp else out["upserted"]
        return out
