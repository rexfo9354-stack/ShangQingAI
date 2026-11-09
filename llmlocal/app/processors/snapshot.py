"""快照写入决策（纯函数，零 LLM · L3 计算层）。

Phase 0 快照写放大治理（V2.0 实施方案 §8.1）：
- 首次采集 → 必写；
- 内容无变化 → 跳写（止住 137:1 写放大）；
- 内容有变化 → 写新快照；
- 周期性全量兜底（可配置天数，防止长期无变化商品丢失"活体心跳"）。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

Reason = str  # first_snapshot | content_changed | periodic_full | unchanged_skip | detection_disabled


def _norm_num(v: Any) -> float:
    if v in (None, ""):
        return 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _same_timebase(a: datetime, b: datetime) -> tuple[datetime, datetime]:
    """让 aware/naive 两个 datetime 可以相减（周期兜底判断允许粗粒度时区误差）。"""
    if a.tzinfo and not b.tzinfo:
        b = b.replace(tzinfo=a.tzinfo)
    elif b.tzinfo and not a.tzinfo:
        a = a.replace(tzinfo=b.tzinfo)
    return a, b


def should_write_snapshot(
    *,
    last_snapshot: dict[str, Any] | None,
    title_hash: str,
    description_hash: str,
    price: float,
    compare_at_price: Any,
    available: bool,
    now: datetime,
    skip_unchanged: bool = True,
    periodic_days: int = 30,
) -> tuple[bool, Reason]:
    """纯决策函数：是否写入新快照 + 写入原因。

    last_snapshot 为 None → 首次必写。
    可比字段范围刻意收窄到 title/description/price/compare_at/available，
    避免无关字段变化造成快照（V2.0 §8.1 注意事项）。
    """
    if last_snapshot is None:
        return True, "first_snapshot"
    if not skip_unchanged:
        return True, "detection_disabled"

    same = (
        (last_snapshot.get("title_hash") or "") == (title_hash or "")
        and (last_snapshot.get("description_hash") or "") == (description_hash or "")
        and _norm_num(last_snapshot.get("price")) == _norm_num(price)
        and _norm_num(last_snapshot.get("compare_at_price")) == _norm_num(compare_at_price)
        and bool(last_snapshot.get("available")) == bool(available)
    )
    if not same:
        return True, "content_changed"

    if periodic_days > 0:
        last_time = last_snapshot.get("crawl_time")
        if isinstance(last_time, datetime):
            a, b = _same_timebase(now, last_time)
            if (a - b) >= timedelta(days=periodic_days):
                return True, "periodic_full"

    return False, "unchanged_skip"
