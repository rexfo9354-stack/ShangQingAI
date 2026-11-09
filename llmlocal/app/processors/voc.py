"""VOC 主题体系 / 评论去重 / 痛点趋势 / 需求聚合与评分（纯函数，零 LLM · L3 计算层）。

铁律对应（V2.0 §4.6）：需求最终分数由本模块确定性公式计算；
LLM 只负责解释「为什么某需求得分高」的措辞，永不改分数。

Phase 2（§4）：评论分析结构统一、三级主题、评论去重不重复计数、
痛点频率与变化趋势、DemandCandidate 幂等聚合。
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

# ---------------------------------------------------------------------------
# §4.4 三级主题体系：一级主题固定 8 类；二级=现有 aspect 细分（保留存量口径）；
# 三级=用户原始痛点表达（pain_point 原文，不过度归类）。
# ---------------------------------------------------------------------------

MAJOR_TOPICS: tuple[str, ...] = (
    "product_quality",   # 产品质量
    "product_feature",   # 产品功能
    "price_value",       # 价格价值
    "usage_experience",  # 使用体验
    "logistics",         # 物流配送
    "after_service",     # 售后服务
    "packaging",         # 包装设计
    "purchase_experience",  # 购买体验
)

MAJOR_TOPICS_CN = {
    "product_quality": "产品质量",
    "product_feature": "产品功能",
    "price_value": "价格价值",
    "usage_experience": "使用体验",
    "logistics": "物流配送",
    "after_service": "售后服务",
    "packaging": "包装设计",
    "purchase_experience": "购买体验",
    "other": "其他",
}

# 二级 aspect（沿用 voc_agent 存量 keys）→ 一级主题
ASPECT_TO_MAJOR: dict[str, str] = {
    "material": "product_quality",
    "durability": "product_quality",
    "software": "product_feature",
    "hardware": "product_feature",
    "guide": "product_feature",
    "comfort": "usage_experience",
    "appearance": "usage_experience",
    "fit_size": "usage_experience",
    "color": "usage_experience",
    "price": "price_value",
    "value": "price_value",
    "logistics": "logistics",
    "service": "after_service",
    "after_sale": "after_service",
    "other": "other",
}

_OTHER = "other"


def major_topic(aspect: str | None) -> str:
    """二级 aspect → 一级主题（未映射的一律 other，不硬猜）。"""
    a = (aspect or "").strip().lower()
    return ASPECT_TO_MAJOR.get(a, _OTHER)


def review_content_key(product_id: Any, content: str) -> str:
    """评论去重键：同商品 + 归一化内容同一 → 视为重复评论（跨用户复制粘贴常见）。"""
    norm = re.sub(r"\s+", " ", (content or "")).strip().lower()
    return f"{product_id}|{hashlib.sha1(norm.encode('utf-8')).hexdigest()}"


def dedupe_review_rows(
    rows: Iterable[Any],
    *,
    product_id_getter=lambda r: r.product_id,
    content_getter=lambda r: r.content,
    id_getter=lambda r: r.id,
) -> dict[int, list[int]]:
    """重复评论分组：返回 {代表评论 id: [重复评论 id...]}。

    §4.8「重复评论不会重复计数」：每组代表参加 LLM 分析，
    重复行继承代表的分析结果，不计入主题/痛点频率。
    """
    groups: dict[str, list[Any]] = defaultdict(list)
    for r in rows:
        key = review_content_key(product_id_getter(r), content_getter(r))
        groups[key].append(r)
    out: dict[int, list[int]] = {}
    for rows_same in groups.values():
        if len(rows_same) <= 1:
            continue
        rep = min(rows_same, key=id_getter)  # 最早入库的做代表
        out[id_getter(rep)] = [id_getter(r) for r in rows_same if id_getter(r) != id_getter(rep)]
    return out


# ---------------------------------------------------------------------------
# 痛点归一与趋势
# ---------------------------------------------------------------------------

def normalize_pain(pain: str | None) -> str:
    """三级主题：保留原始表达，仅做空白/长度归一（不翻译不归类）。"""
    s = re.sub(r"\s+", " ", (pain or "")).strip()
    return s[:120]


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def detect_review_language(*texts: str | None) -> str:
    """评论语言确定性判定（§4.3 review_language）：CJK 字符多于拉丁字母 → zh，反之 en。

    不做语言模型推断：仅用于统计口径与筛选，无法判定时返回空串（不硬猜）。
    """
    joined = " ".join(t for t in texts if t)
    cjk = len(_CJK_RE.findall(joined))
    latin = len(_LATIN_RE.findall(joined))
    if cjk == 0 and latin == 0:
        return ""
    return "zh" if cjk > latin else "en"


def pain_chain_keys(review: Any, *, aspect_getter=None, pain_getter=None) -> tuple[str, str, str] | None:
    """评论 → (一级主题, 二级 aspect, 归一痛点)。无任何主题信息返回 None。"""
    if aspect_getter is None:
        aspect_getter = lambda r: r.topic  # noqa: E731
    if pain_getter is None:
        pain_getter = lambda r: r.pain_point  # noqa: E731
    aspect = (aspect_getter(review) or "").strip().lower()
    pain = normalize_pain(pain_getter(review))
    if not aspect and not pain:
        return None
    return (major_topic(aspect), aspect or _OTHER, pain or (aspect or _OTHER))


def monthly_trend(
    reviews: Iterable[Any],
    *,
    months: int = 6,
    now: datetime | None = None,
    date_getter=lambda r: r.review_date,
    topic_getter=lambda r: r.topic,
    pain_getter=lambda r: r.pain_point,
) -> dict[str, dict[str, int]]:
    """近 N 个月痛点提及趋势：{pain: {YYYY-MM: count}}（月度计数，确定性）。
    仅统计有 review_date 且未被去重排除的评论；无日期评论不影响趋势但计入总量。
    """
    now = now or datetime.now(timezone.utc)
    month_start = [None] * months
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in reviews:
        chain = pain_chain_keys(r, aspect_getter=topic_getter, pain_getter=pain_getter)
        if chain is None:
            continue
        pain = chain[2]
        d = date_getter(r)
        if not isinstance(d, datetime):
            continue
        d = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        delta = (now.year - d.year) * 12 + (now.month - d.month)
        if delta < 0 or delta >= months:
            continue
        ym = f"{d.year:04d}-{d.month:02d}"
        counts[pain][ym] += 1
    # 只返回窗口内出现过的痛点；总量排序由调用方控制
    return {pain: dict(ymc) for pain, ymc in counts.items()}


# ---------------------------------------------------------------------------
# DemandCandidate 聚合与评分（§4.5 / §4.6，全确定性）
# ---------------------------------------------------------------------------

DEFAULT_WEIGHTS = {"frequency": 0.30, "growth": 0.25, "severity": 0.25, "coverage": 0.20}


def growth_score(recent_count: int, prev_count: int) -> float:
    """增长分 0–100：-100%~+100% 线性映射到 0–100（50=持平）。分母含 +1 防爆。"""
    rev, prev = max(0, int(recent_count)), max(0, int(prev_count))
    pct = (rev - prev) / (max(prev, 1)) * 100.0
    pct = max(-100.0, min(100.0, pct))
    return round((pct + 100.0) / 2.0, 2)


def frequency_score(count: int, max_count: int) -> float:
    """频次分 0–100：以最高频需求为 100 的相对量（指示相对热度，非绝对）。"""
    if max_count <= 0:
        return 0.0
    return round(max(0.0, min(100.0, count / max_count * 100.0)), 2)


def severity_score_from_reviews(severities: Iterable[int]) -> float:
    """严重度分 0–100：评论 severity(1–5，缺省 3) 均值 → /5*100。"""
    vals = [float(s) for s in severities if s and int(s) > 0]
    if not vals:
        return 50.0  # 无信号取中性
    return round(min(100.0, (sum(vals) / len(vals)) / 5.0 * 100.0), 2)


def coverage_score(product_count: int, total_products: int) -> float:
    """覆盖分 0–100：受影响商品数 / 范围内商品总数。"""
    if total_products <= 0:
        return 0.0
    return round(max(0.0, min(100.0, product_count / total_products * 100.0)), 2)


def demand_score(
    *, frequency: float, growth: float, severity: float, coverage: float, weights: dict[str, float] | None = None
) -> tuple[float, dict[str, float]]:
    """§4.6 需求优先级评分：Frequency×0.30 + Growth×0.25 + Severity×0.25 + Coverage×0.20。

    四个分量均已归一 0–100；返回 (总分, 分量快照)。LLM 之后只解释，不改分。
    """
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    parts = {"frequency": frequency, "growth": growth, "severity": severity, "coverage": coverage}
    total = sum(parts[k] * w.get(k, 0) for k in parts)
    return round(total, 2), parts


def build_demand_title(major: str, aspect: str, pain: str) -> str:
    """候选标题：优先用户原始表达（三级），缺省落到主题名（确定性、可复现）。"""
    if pain and pain != aspect:
        return pain[:120]
    aspect_short = aspect.replace("_", " ")
    return f"{MAJOR_TOPICS_CN.get(major, major)} · {aspect_short}"[:120]


def aggregate_demand_groups(
    reviews: Iterable[Any],
    *,
    window_days: int = 30,
    now: datetime | None = None,
    min_group_reviews: int = 2,
) -> list[dict[str, Any]]:
    """已分析评论 → 需求候选分组（§4.2「主题与痛点聚合 → 需求候选生成」）。

    分组键 = (一级主题, 二级 aspect, 归一痛点)；输出确定性 Stats 字典列表：
    - source_count / affected_product_count / severities
    - recent_count / prev_count（近 window vs 前 window，供 growth）
    - evidence_ids（全部证据评论 id，按时间倒序）
    幂等：同输入必同输出（无时间戳字段进入任何键）。
    """
    now = now or datetime.now(timezone.utc)
    cur_cut = now - timedelta(days=window_days)
    prev_cut = now - timedelta(days=window_days * 2)

    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    seen_dup: set[str] = set()  # 去重（§4.8：重复评论不重复计数）
    total_products: set[Any] = set()
    scoped_products: set[Any] = set()

    for r in reviews:
        scoped_products.add(r.product_id)
        if getattr(r, "analyzed", False) is not True:
            continue
        dup_key = review_content_key(r.product_id, r.content)
        if dup_key in seen_dup:
            continue
        seen_dup.add(dup_key)
        chain = pain_chain_keys(r)
        if chain is None:
            continue
        gkey = chain
        g = groups.setdefault(gkey, {
            "source_count": 0,
            "product_ids": set(),
            "severities": [],
            "recent": 0,
            "prev": 0,
            "evidence": [],
        })
        g["source_count"] += 1
        g["product_ids"].add(r.product_id)
        g["severities"].append(getattr(r, "severity", 0) or 0)
        g["evidence"].append(r.id)
        d = getattr(r, "review_date", None)
        if isinstance(d, datetime):
            d = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
            if d >= cur_cut:
                g["recent"] += 1
            elif d >= prev_cut:
                g["prev"] += 1

    out: list[dict[str, Any]] = []
    for (mj, aspect, pain), g in groups.items():
        if g["source_count"] < max(1, min_group_reviews):
            continue  # 单条评论不成需求（噪声过滤，§4.2 聚合语义）
        max_src = max(x["source_count"] for x in groups.values())
        out.append({
            "group_key": f"{mj}|{aspect}|{pain}",
            "major_topic": mj,
            "aspect": aspect,
            "pain": pain,
            "title": build_demand_title(mj, aspect, pain),
            "description": (
                f"{MAJOR_TOPICS_CN.get(mj, mj)} / {aspect.replace('_', ' ')}："
                f"「{pain[:80]}」 被 {g['source_count']} 条评论提及，涉及 {len(g['product_ids'])} 个商品"
                f"（近 {window_days} 天 {g['recent']} 条，之前 {window_days} 天 {g['prev']} 条）"
            ),
            "category": mj,
            "source_count": g["source_count"],
            "affected_product_count": len(g["product_ids"]),
            "total_product_count": len(scoped_products),
            "evidence_ids": sorted(g["evidence"], reverse=True)[:100],
            "recent_count": g["recent"],
            "prev_count": g["prev"],
            "severities": list(g["severities"]),
            "_max_source": max_src,
        })
    out.sort(key=lambda x: (-x["source_count"], x["group_key"]))
    return out


def score_demand_groups(groups: list[dict[str, Any]], *, weights: dict[str, float] | None = None) -> list[dict[str, Any]]:
    """为聚合组补齐四项分量与总分（纯计算，排序稳定：总分降序 → group_key）。"""
    enriched: list[dict[str, Any]] = []
    for g in groups:
        freq = frequency_score(g["source_count"], g["_max_source"])
        growth = growth_score(g["recent_count"], g["prev_count"])
        sev = severity_score_from_reviews(g.get("severities") or [])
        cov = coverage_score(g["affected_product_count"], g["total_product_count"])
        score, parts = demand_score(frequency=freq, growth=growth, severity=sev, coverage=cov, weights=weights)
        enriched.append({**g, "scores": parts, "demand_score": score})
    enriched.sort(key=lambda x: (-x["demand_score"], x["group_key"]))
    return enriched
