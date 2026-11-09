"""商业机会确定性评分与商业测算（纯函数 · L3 计算层 · V2.0 §5.5 / §5.6）。

铁律（§2.1）：机会评分与商业测算全部确定性可复算，LLM 只解释不改分。
缺失数据处理（§5.5）：分项缺失记为 None，不记零分；总分按「可用分项权重」归一，
同时输出覆盖率、证据数与缺失说明，避免看似精确但实际无依据的分数。
"""

from __future__ import annotations

from typing import Any, Iterable

# §5.5 官方权重（可配置覆盖）
DEFAULT_WEIGHTS: dict[str, float] = {
    "demand": 0.25,
    "pain": 0.20,
    "competition": 0.15,
    "price_space": 0.15,
    "trend": 0.10,
    "profitability": 0.15,
}

COMPONENT_CN = {
    "demand": "市场需求",
    "pain": "用户痛点",
    "competition": "竞争环境",
    "price_space": "价格空间",
    "trend": "趋势信号",
    "profitability": "盈利潜力",
}


def _clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, value))


def _percentile(values: list[float], q: float) -> float:
    """线性插值分位数（q∈[0,1]），不依赖 numpy。"""
    if not values:
        return 0.0
    data = sorted(values)
    if len(data) == 1:
        return data[0]
    pos = (len(data) - 1) * _clamp(q, 0.0, 1.0)
    lo = int(pos)
    hi = min(lo + 1, len(data) - 1)
    frac = pos - lo
    return data[lo] + (data[hi] - data[lo]) * frac


# ---------------------------------------------------------------- 分项评分
def market_demand_score(
    review_count: int,
    max_review_count: int,
    external_signal_count: int = 0,
    max_signal_count: int = 0,
) -> float | None:
    """市场需求 0–100：评论量与外部需求信号量的相对归一（0.6 评论 + 0.4 外部信号）。

    归一规则：各自除以同批候选中的最大值 → 0–100；两类都无数据 → None（视为缺失）。
    """
    rev_norm = clamp_ratio(review_count, max_review_count)
    sig_norm = clamp_ratio(external_signal_count, max_signal_count)
    if rev_norm is None and sig_norm is None:
        return None
    parts = [(rev_norm, 0.6), (sig_norm, 0.4)]
    used = [(v, w) for v, w in parts if v is not None]
    wsum = sum(w for _, w in used)
    return round(_clamp(sum(v * w for v, w in used) / wsum), 2)


def clamp_ratio(value: float, max_value: float) -> float | None:
    """相对归一：value/max × 100；max 缺失或无意义时返回 None（不臆造 0 分）。"""
    if max_value is None or max_value <= 0:
        return None
    return _clamp(value / max_value * 100.0)


def pain_point_score(avg_severity: float | None, coverage: float | None) -> float | None:
    """用户痛点 0–100：严重度（1–5 → 0–100）0.6 + 需求覆盖度 0.4。

    覆盖度 = 受影响商品数 / 类目商品总数；缺任一分项时只用另一项，两者皆缺 → None。
    """
    sev = None if avg_severity is None else _clamp(avg_severity / 5.0 * 100.0)
    cov = None if coverage is None else _clamp(coverage * 100.0)
    if sev is None and cov is None:
        return None
    if sev is None:
        return round(cov, 2)
    if cov is None:
        return round(sev, 2)
    return round(sev * 0.6 + cov * 0.4, 2)


def competition_score(
    competitor_count: int,
    product_count: int,
    discounted_share: float = 0.0,
    *,
    saturation_competitors: float = 10.0,
) -> float | None:
    """竞争环境友好度 0–100（越高越友好；§5.5：竞争越激烈得分越低）。

    归一规则：竞争者密度 = min(1, 同类目竞品数 / 饱和参考数)；
    价格压力 = 打折商品占比（compare_at_price 折扣 ≥15% 视为价格战信号）；
    得分 = 100 × (1 − 0.6×密度 − 0.4×价格压力)。
    无任何商品数据 → None（缺失）。
    """
    if product_count <= 0:
        return None
    density = _clamp(competitor_count / max(1.0, saturation_competitors), 0.0, 1.0)
    pressure = _clamp(discounted_share, 0.0, 1.0)
    return round(_clamp(100.0 * (1.0 - 0.6 * density - 0.4 * pressure)), 2)


def price_space_score(prices: Iterable[float], *, full_width_ratio: float = 0.6) -> float | None:
    """价格空间 0–100：价格带宽（P90−P10）/ 中位数，0.6 及以上记满分。

    归一规则：band_ratio = (P90 − P10) / median；score = min(100, band_ratio / 0.6 × 100)。
    有效价格少于 3 个 → None（样本不足，不臆造）。
    """
    vals = sorted(float(p) for p in prices if p and p > 0)
    if len(vals) < 3:
        return None
    median = _percentile(vals, 0.5)
    if median <= 0:
        return None
    band = _percentile(vals, 0.9) - _percentile(vals, 0.1)
    return round(_clamp(band / max(0.01, full_width_ratio * median) * 100.0), 2)


def trend_score(recent_count: int, prev_count: int) -> float | None:
    """趋势信号 0–100：近窗口 vs 前一窗口提及量，−100%~+100% 线性映射（50=持平）。

    两窗口均为 0 → None（无趋势数据）。
    """
    rev, prev = max(0, int(recent_count)), max(0, int(prev_count))
    if rev == 0 and prev == 0:
        return None
    pct = (rev - prev) / max(prev, 1) * 100.0
    pct = max(-100.0, min(100.0, pct))
    return round((pct + 100.0) / 2.0, 2)


def profitability_score(gross_margin: float | None, *, good_margin: float = 0.5) -> float | None:
    """盈利潜力 0–100：毛利率 / 良好毛利率基准（默认 50%）× 100，封顶 100。"""
    if gross_margin is None:
        return None
    return round(_clamp(max(0.0, gross_margin) / max(0.01, good_margin) * 100.0), 2)


# ---------------------------------------------------------------- 综合评分
def total_score(scores: dict[str, float | None], weights: dict[str, float] | None = None) -> tuple[float, dict[str, Any]]:
    """§5.5 综合评分：按可用分项权重归一（缺失项不拉低总分，但计入 coverage/missing）。

    返回 (总分, {coverage, missing, effective_weights})。
    """
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    available = {k: v for k, v in scores.items() if v is not None and k in w}
    missing = [k for k in w if scores.get(k) is None]
    wsum = sum(w[k] for k in available) if available else 0.0
    wtotal = sum(w.values()) or 1.0
    if wsum <= 0:
        return 0.0, {"coverage": 0.0, "missing": missing, "effective_weights": {}}
    total = sum(available[k] * w[k] for k in available) / wsum
    return round(total, 2), {
        "coverage": round(wsum / wtotal, 3),
        "missing": missing,
        "effective_weights": {k: round(w[k] / wsum, 4) for k in available},
    }


def confidence_from(coverage: float, evidence_count: int, *, evidence_saturation: int = 12) -> float:
    """评分置信度 0–1：数据覆盖率 × 证据充足度（证据数/饱和数，封顶 1）。

    说明（§5.5）：覆盖率与证据数都低时置信度必须低，避免「高分行不可信」。
    """
    ev = _clamp(evidence_count / max(1, evidence_saturation), 0.0, 1.0)
    return round(_clamp(coverage, 0.0, 1.0) * ev, 3)


# ---------------------------------------------------------------- 商业测算（§5.6）
DEFAULT_ASSUMPTIONS: dict[str, Any] = {
    "expected_units": 100.0,        # 预期销量（用户假设）
    "selling_price": None,          # 售价（实际数据优先：类目中位价）
    "unit_cost_ratio": 0.30,        # 产品成本 = 售价 × 比例（推测假设）
    "fulfillment_per_unit": 5.0,    # 单件履约成本（推测假设）
    "platform_fee_pct": 0.15,       # 平台佣金比例
    "ad_cost_per_unit": 8.0,        # 单件广告成本
    "other_fixed_cost": 0.0,        # 其他固定成本
}


def economics(assumptions: dict[str, Any] | None = None) -> dict[str, Any]:
    """§5.6 商业测算：收入 / 毛利 / 毛利率 / 贡献利润 / 盈亏平衡销量。

    每项输入都标注来源（actual=实际数据 / user_input=用户输入 / assumption=推测假设），
    便于前端提示与评审复核（§5.6「必须明确标注」）。
    """
    a = {**DEFAULT_ASSUMPTIONS, **(assumptions or {})}
    price = float(a.get("selling_price") or 0)
    units = float(a.get("expected_units") or 0)
    if price <= 0 or units <= 0:
        return {"ok": False, "reason": "售价或预期销量缺失", "inputs": a}

    unit_cost = float(a.get("unit_cost_ratio") or 0) * price
    fulfillment = float(a.get("fulfillment_per_unit") or 0)
    platform_pct = _clamp(float(a.get("platform_fee_pct") or 0), 0.0, 1.0)
    ad_unit = float(a.get("ad_cost_per_unit") or 0)
    other_fixed = float(a.get("other_fixed_cost") or 0)

    revenue = units * price
    cogs = units * unit_cost
    fulfill_total = units * fulfillment
    platform_fee = revenue * platform_pct
    ad_total = units * ad_unit

    gross_profit = revenue - cogs - fulfill_total
    gross_margin = gross_profit / revenue if revenue else None
    contribution = revenue - cogs - fulfill_total - platform_fee - ad_total - other_fixed

    per_unit_contribution = price - unit_cost - fulfillment - price * platform_pct - ad_unit
    breakeven_units = None
    if per_unit_contribution > 0:
        breakeven_units = round(other_fixed / per_unit_contribution, 2)

    flags = {
        "expected_units": "user_input",
        "selling_price": "actual" if (assumptions or {}).get("selling_price_source") == "actual" else "user_input",
        "unit_cost_ratio": "assumption",
        "fulfillment_per_unit": "assumption",
        "platform_fee_pct": "assumption",
        "ad_cost_per_unit": "assumption",
        "other_fixed_cost": "assumption",
    }
    return {
        "ok": True,
        "inputs": {
            "expected_units": units,
            "selling_price": price,
            "unit_cost": round(unit_cost, 2),
            "fulfillment_per_unit": fulfillment,
            "platform_fee_pct": platform_pct,
            "ad_cost_per_unit": ad_unit,
            "other_fixed_cost": other_fixed,
        },
        "outputs": {
            "revenue": round(revenue, 2),
            "cogs": round(cogs, 2),
            "fulfillment_total": round(fulfill_total, 2),
            "platform_fee": round(platform_fee, 2),
            "ad_total": round(ad_total, 2),
            "gross_profit": round(gross_profit, 2),
            "gross_margin": None if gross_margin is None else round(gross_margin, 4),
            "contribution_profit": round(contribution, 2),
            "contribution_margin": round(contribution / revenue, 4) if revenue else None,
            "breakeven_units": breakeven_units,
        },
        "source_flags": flags,
    }


def suggest_assumptions(median_price: float | None, weight: dict[str, Any] | None = None) -> dict[str, Any]:
    """用实际价格数据给出默认假设（median_price 为实际数据，其余为推测假设）。"""
    w = {**DEFAULT_ASSUMPTIONS, **(weight or {})}
    if median_price and median_price > 0:
        w["selling_price"] = round(float(median_price), 2)
        w["selling_price_source"] = "actual"
    return w
