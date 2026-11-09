"""变化事件分级与摘要（纯函数，零 LLM · L3 计算层）。

铁律：事件类型判定、严重度分级、变化摘要全部确定性计算；
LLM 只负责后续"为什么变/什么影响"的解释（Phase 1 的 Agent 解释钩子单独实现）。
"""

from __future__ import annotations

EVENT_PRICE_DOWN = "PRICE_DOWN"
EVENT_PRICE_UP = "PRICE_UP"
EVENT_PRODUCT_NEW = "PRODUCT_NEW"
EVENT_PRODUCT_CHANGE = "PRODUCT_CHANGE"
EVENT_PRODUCT_DELISTED = "PRODUCT_DELISTED"

SEVERITY_ORDER = {"critical": 3, "high": 2, "medium": 1, "low": 0}
SEVERITY_LEVELS = ("critical", "high", "medium", "low")


def change_pct(old: float | None, new: float | None) -> float | None:
    """旧价 → 新价的百分比变化（负 = 降价）。旧价缺失或为 0 时返回 None。"""
    if old is None or new is None:
        return None
    try:
        old_f, new_f = float(old), float(new)
    except (TypeError, ValueError):
        return None
    if old_f <= 0:
        return None
    return round((new_f - old_f) / old_f * 100.0, 2)


def classify_price_change(old_price: float | None, new_price: float | None) -> tuple[str, float | None] | None:
    """价格变化 → (事件类型, 幅度%)。无有效变化（缺基准 / 相等）返回 None。"""
    pct = change_pct(old_price, new_price)
    if not pct:  # None 或 round 后 0.0 均视为无变化
        return None
    return (EVENT_PRICE_DOWN if (new_price or 0) < (old_price or 0) else EVENT_PRICE_UP), pct


def price_change_severity(
    pct_abs: float,
    *,
    critical_pct: float = 30.0,
    high_pct: float = 15.0,
    medium_pct: float = 5.0,
) -> str:
    """价格变化幅度 → 严重度（§3.5 分级；阈值应可配置）。"""
    if pct_abs >= critical_pct:
        return "critical"
    if pct_abs >= high_pct:
        return "high"
    if pct_abs >= medium_pct:
        return "medium"
    return "low"


def snapshot_change_events(
    *,
    created: bool,
    title_changed: bool,
    description_changed: bool,
    availability_lost: bool,
) -> list[str]:
    """快照内容差异 → 事件类型列表（顺序稳定，便于测试）。"""
    out: list[str] = []
    if created:
        out.append(EVENT_PRODUCT_NEW)
    if title_changed or description_changed:
        out.append(EVENT_PRODUCT_CHANGE)
    if availability_lost:
        out.append(EVENT_PRODUCT_DELISTED)
    return out


def build_change_summary(
    event_type: str,
    *,
    title: str = "",
    old_price: float | None = None,
    new_price: float | None = None,
    pct: float | None = None,
) -> str:
    """确定性摘要（给告警与列表页直接展示，不做任何推断）。"""
    t = (title or "").strip()
    short = f"「{t[:40]}…」" if len(t) > 40 else (f"「{t}」" if t else "")
    if event_type == EVENT_PRICE_DOWN:
        return f"{short} 价格 ${new_price:.2f}（原 ${old_price:.2f}，{pct:+.1f}%）" if old_price else f"{short} 价格 ${new_price:.2f}"
    if event_type == EVENT_PRICE_UP:
        return f"{short} 价格 ${new_price:.2f}（原 ${old_price:.2f}，{pct:+.1f}%）" if old_price else f"{short} 价格 ${new_price:.2f}"
    if event_type == EVENT_PRODUCT_NEW:
        return f"{short} 新商品上架 @ ${new_price or 0:.2f}"
    if event_type == EVENT_PRODUCT_CHANGE:
        return f"{short} 商品信息变化（标题/描述）"
    if event_type == EVENT_PRODUCT_DELISTED:
        return f"{short} 商品下架（有货 → 无货）"
    return f"{short} 变化 {event_type}"


def severity_meets(severity: str, min_severity: str) -> bool:
    """severity 是否达到告警阈值（§3.5：Critical 立即 / High 优先 / Medium 常规 / Low 不告警只汇总）。"""
    return SEVERITY_ORDER.get(severity, 0) >= SEVERITY_ORDER.get(min_severity, 1)
