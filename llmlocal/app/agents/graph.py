"""Agent 编排：Router + LangGraph 条件边；环境无 LangGraph 时退化为顺序管线。"""

from __future__ import annotations

import contextvars
import json
import logging
import uuid
from typing import Any, TypedDict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import (ads_agent, industry_agent, opportunity_agent, pricing_agent, product_agent, report_agent, seo_agent, voc_agent)
from app.models.product import Product
from app.agents.base import llm_json, md_list, md_section
from app.config import get_config
from app.agents import tools as agent_tools
from app.services import dashboard
from app.services import embeddings as emb_svc

log = logging.getLogger(__name__)
_SESSION: contextvars.ContextVar = contextvars.ContextVar("cr_agent_session", default=None)
_ON_STEP: contextvars.ContextVar = contextvars.ContextVar("cr_on_step", default=None)
_compiled_direct = None
_compiled_hitl = None
_hitl_saver = None

TOOL_INTENTS = {"product", "pricing", "review", "ads", "seo", "opportunity", "search", "report", "select", "translate"}

KEYWORD_INTENTS = [
    (("翻译", "译成", "translate"), "translate"),
    (("选品", "智能选品"), "select"),
    (("广告", "ads", "素材", "投放", "ATC", "推广"), "ads"),
    (("价格", "定价", "折扣", "促销", "套餐", "预算"), "pricing"),
    (("评论", "评价", "reviews", "痛点", "vocs", "售后"), "review"),
    (("seo", "关键词", "搜索排名"), "seo"),
    (("机会", "空白", "切入", "进入市场", "机会点", "差异化"), "opportunity"),
    (("语义搜索", "找类似", "相似商品", "类似产品", "语义检索"), "search"),
    (("商品", "产品分析", "画像", "型号"), "product"),
    (("saas", "插件市场", "应用市场", "app市场", "app store", "product hunt", "producthunt",
      "b2b", "工业品", "供应商", "起订量", "行业情报"), "industry"),
    (("报告", "report", "市场报告", "商业报告"), "report"),
    (("发现", "竞品", "添加", "品牌", "有哪些"), "competitor_discovery"),
    (("总览", "状态", "概况", "overview", "统计"), "overview"),
]


def _keyword_intent(question: str) -> str | None:
    q = question.lower()
    for kws, intent in KEYWORD_INTENTS:
        if any(k.lower() in q for k in kws):
            return intent
    return None


def route_intent(session: Session, question: str) -> dict:
    payload = {"user_input": question}
    default = {"intent": "report", "targets": [], "params": {}}
    kw = _keyword_intent(question)
    valid = {"overview", "competitor_discovery", "product", "pricing", "review", "ads", "seo", "opportunity", "report", "status", "industry", "search", "translate", "select"}
    try:
        result = llm_json("router", payload, default, model=None)
        if isinstance(result, dict) and result.get("intent") in valid:
            if kw and kw != result["intent"]:
                # 关键词是显式词典强信号；与 LLM 冲突时以关键词为准（保留 LLM 提取的 params/targets）
                return {**result, "intent": kw}
            return result
    except Exception:
        pass
    if kw:
        return {"intent": kw, "targets": [], "params": {}}
    return default


def _agent_for(intent: str):
    return {
        "product": product_agent.run,
        "pricing": pricing_agent.run,
        "review": voc_agent.run,
        "ads": ads_agent.run,
        "seo": seo_agent.run,
        "opportunity": opportunity_agent.run,
        "industry": industry_agent.run,
        "search": lambda *_a, **_k: {},  # 实际走下方 emb_svc 分支，占位避免「未实现意图」拦截
        "translate": lambda *_a, **_k: {},
        "select": lambda *_a, **_k: {},
        "report": None,
        "overview": None,
        "status": None,
        "competitor_discovery": None,
    }.get(intent)


# §17.4 Agent 执行日志：控制台逐步展示 Router → 子 Agent → Report
INTENT_LABELS = {
    "overview": "平台总览",
    "competitor_discovery": "竞品发现",
    "product": "商品画像",
    "pricing": "价格分析",
    "review": "评论/VOC 分析",
    "ads": "广告分析",
    "seo": "SEO 分析",
    "opportunity": "机会分析",
    "industry": "行业情报",
    "search": "语义搜索",
    "translate": "文案翻译",
    "select": "智能选品",
    "report": "报告生成",
    "status": "状态查询",
}

_AGENT_DISPLAY = {
    "product": "Product Agent",
    "pricing": "Pricing Agent",
    "review": "VOC Agent",
    "ads": "Ads Agent",
    "seo": "SEO Agent",
    "opportunity": "Opportunity Agent",
    "industry": "Industry Agent",
    "search": "Search Agent",
    "translate": "Translate Agent",
    "select": "Selection Agent",
    "report": "Report Agent",
}


def _step_detail(intent: str, result: dict) -> str:
    if intent == "product":
        if result.get("unresolved"):
            return f"未锁定商品，返回 {len(result.get('products') or [])} 条候选 [C]"
        return f"读取商品画像：{result.get('product', '—')}"
    if intent == "pricing":
        return f"程序计算折扣/价格带 [C]，策略标签 {len(result.get('strategy_labels') or [])} 个"
    if intent == "review":
        return "评论聚合统计完成（程序统计 [C]）"
    if intent == "ads":
        return f"活跃 {result.get('ad_duration_days', 0)} 天 · 持久度 {result.get('persistence_score', 0)} [A/C]"
    if intent == "seo":
        return "SEO 信号解析完成"
    if intent == "opportunity":
        return f"推断 {len(result.get('opportunities') or [])} 个机会点 [D]"
    if intent == "industry":
        labels = " / ".join(s["label"] for s in result.get("sections", []))
        return f"行业情报检索：{labels} · 命中 {result.get('total', 0)} 条 [C]"
    if intent == "search":
        if not result.get("available"):
            return f"语义索引不可用：{result.get('detail', '未知原因')[:60]}"
        return f"向量索引 {result.get('indexed', 0)} 条 · 命中 {len(result.get('results') or [])} 条 [C]"
    if intent == "report":
        return "生成 Markdown 报告"
    return "完成"


def _find_product(session: Session, query: str) -> int | None:
    if not query:
        return None
    from app.models.product import Product
    from sqlalchemy import select
    try:
        q = int(query)
        if session.get(Product, q):
            return q
    except (TypeError, ValueError):
        pass
    hit = session.scalar(select(Product).where(Product.title.ilike(f"%{query}%")).limit(1))
    if hit:
        return hit.id
    return None


def _build_answer(intent: str, result: dict) -> str:
    if intent == "report":
        return result.get("markdown", "（无报告）")
    if intent == "product":
        if result.get("unresolved"):
            lines = ["# 请先指定要分析的商品",
                     "在问题中带上库内商品名称（或部分关键词），例如「分析 xTool D1 Pro」。",
                     "\n最近入库的商品："]
            lines += [f"- {p['title']}（ID {p['id']}）" for p in result.get("products", [])] or ["- （库内暂无商品）"]
            return "\n".join(lines)
        return "\n".join([
            f"# {result.get('product', '商品画像')}",
            "",
            md_section("定位", result.get("positioning", "")),
            md_section("目标客群", md_list(result.get("target_customer", []) or [])),
            md_section("价格档位", result.get("price_level", "")),
            md_section("核心特性", md_list(result.get("core_features", []) or [])),
            md_section("卖点", md_list(result.get("selling_points", []) or [])),
            md_section("短板", md_list(result.get("weaknesses", []) or [])),
            md_section("数据事实", json.dumps(result.get("_facts", {}), ensure_ascii=False, indent=2)),
        ])
    if intent == "pricing":
        return "\n".join([
            "# 价格策略", "",
            md_section("策略", md_list(result.get("strategy_labels", []) or [])),
            md_section("备注", result.get("notes", "")),
            md_section("程序统计", json.dumps(result.get("_facts", {}), ensure_ascii=False, indent=2)),
        ])
    if intent == "review":
        agg = voc_agent.aggregate(session=None) if False else result.get("_facts", {})
        return "# 评论/VOC 分析\n\n" + json.dumps(result.get("_facts", {}), ensure_ascii=False, indent=2)
    if intent == "ads":
        return "\n".join([
            "# 广告分析", "",
            md_section("主推产品", json.dumps(result.get("primary_product", {}), ensure_ascii=False)),
            md_section("广告持久度", f"活跃 {result.get('ad_duration_days', 0)} 天，热度 {result.get('persistence_score', 0)}"),
            md_section("信息卖点", md_list(result.get("messaging_themes", []) or [])),
            md_section("备注", result.get("notes", "")),
            md_section("明细", json.dumps(result.get("_facts", {}), ensure_ascii=False, indent=2)),
        ])
    if intent == "seo":
        return "# SEO 分析\n\n" + json.dumps(result, ensure_ascii=False, indent=2)
    if intent == "opportunity":
        return "\n".join([
            "# 市场机会", "",
            md_section("空白总结", result.get("whitespace_summary", "")),
            md_section("机会列表", md_list([
                f"**[{o.get('priority')}] {o.get('title')}**（{o.get('type')}，置信 {o.get('confidence')}）\n  - 证据：{o.get('evidence')}\n  - 行动：{o.get('action')}"
                for o in result.get("opportunities", []) or []
            ])),
        ])
    if intent == "overview":
        return "# 平台总览\n\n" + json.dumps(result, ensure_ascii=False, indent=2)
    if intent == "search":
        if not result.get("available"):
            return ("# 语义搜索\n\n语义索引暂不可用：" + result.get("detail", "未知原因")
                    + "\n\n可先在 Console 右栏「语义搜索」Tab 点击「构建向量」。")
        parts = ["# 语义搜索结果",
                 f"> 向量索引 {result.get('indexed', 0)} 条 · 模型 {result.get('model', '-')}"]
        if not result.get("results"):
            parts.append("\n（无相似结果：索引为空或相似度过低，可先「构建向量」）")
        for r in result.get("results", []):
            kind = "商品" if r.get("kind") == "product" else "评论"
            parts.append(f"- **[{kind}] {r.get('title', '-')}**（相似度 {r.get('score', 0)}）\n  - {r.get('snippet', '')}")
        return "\n".join(parts)
    if intent == "industry":
        parts = ["# 行业情报"]
        if result.get("query"):
            parts.append(f"检索词：{result['query']}")
        if result.get("relaxed"):
            parts.append("（检索词未直接命中，已回退为各线热门 Top）")
        for sec in result.get("sections", []):
            parts.append(f"\n## {sec['label']}（{sec['total']} 条）")
            if not sec["items"]:
                parts.append("（暂无数据：可在 P10–P12 页面点击「同步数据」采集首批情报）")
            for it in sec["items"]:
                rating = f"评分 {it['rating']}" if it.get("rating") is not None else "暂无评分"
                vendor = it.get("vendor") or "未知厂商"
                link = f"[官网]({it['url']})" if it.get("url") else ""
                parts.append(f"- **{it['name']}**（{vendor}）{rating} · {it['pricing']} {link}".rstrip())
        parts.append("\n> 数据源：快照 feed + 官方 API（Product Hunt / Apple Search），明细见 P10–P12 页面。")
        return "\n".join(parts)
    return "# 结果\n\n" + json.dumps(result, ensure_ascii=False, indent=2)


class Runner:
    """顺序管线（LangGraph 不可用时）。"""

    def run(self, session: Session, question: str, on_step=None) -> dict:
        route = {**route_intent(session, question), "question": question}
        answer, steps = self.execute_traced(session, route, on_step=on_step)
        return {"question": question, "intent": route["intent"], "params": route.get("params", {}),
                "answer_md": answer, "mode": "pipeline", "steps": steps}

    def execute_traced(self, session: Session, route: dict, on_step=None) -> tuple[str, list[dict]]:
        """执行意图并返回 (answer_md, steps)。steps 供 §17.4 Agent 执行日志逐步展示；
        on_step(step) 在每一步产生时回调（SSE 真流式推送用）。"""
        intent = route["intent"]
        steps: list[dict] = []

        def emit(agent: str, detail: str, status: str = "ok") -> None:
            s = {"agent": agent, "status": status, "detail": detail}
            steps.append(s)
            if on_step is not None:
                on_step(s)

        emit("Router Agent", f"意图：{INTENT_LABELS.get(intent, intent)}")
        if intent in ("status", "competitor_discovery"):
            emit("System", "该能力需通过页面或 API 触发（/api/competitors/discover、/api/status）")
            return "该能力需要通过页面或 API 触发（/api/competitors/discover、/api/status）。", steps
        if intent == "overview":
            emit("Dashboard", "聚合 P01 总览数据（程序计算 [C]）")
            return json.dumps(dashboard.p01_overview(session), ensure_ascii=False, indent=2, default=str), steps
        if intent == "translate":
            cached = agent_tools.find_tool(route.get("tool_results") or [], "translate_copy")
            data = cached or agent_tools.translate_copy(route.get("question", ""), agent_tools.parse_target_lang(route.get("question", "")))
            emit("Translate Agent", f"引擎 {data.get('engine')} · 目标 {data.get('target')}")
            body = data.get("text") or ""
            note = "" if data.get("available") else f"\n\n> 模型不可用，原文原样返回：{data.get('detail', '')}"
            return f"# 文案翻译\n\n{body}{note}", steps
        if intent == "select":
            cached = agent_tools.find_tool(route.get("tool_results") or [], "select_products")
            budget = agent_tools.parse_budget(route.get("question", ""))
            data = cached or agent_tools.select_products(session, budget=budget)
            emit("Selection Agent", f"候选 {data.get('candidates', len(data.get('items') or []))} · 返回 {len(data.get('items') or [])}")
            lines = ["# 智能选品", ""]
            if data.get("budget") is not None:
                lines.append(f"预算上限：{data['budget']}")
            if not data.get("items"):
                lines.append("预算内没有在售商品。")
            for row in data.get("items") or []:
                why = "；".join(row.get("reasons") or [])
                lines.append(f"- **{row['title']}** · {row['score']} 分 · ${row['price']} · {why}")
            return "\n".join(lines), steps
        if intent == "report":
            result = report_agent.run(session, question=route.get("question", ""))
            emit("Report Agent", _step_detail(intent, result))
            md = result.get("markdown", "（无报告）")
            if route.get("evidence"):
                md += "\n\n## 检索证据\n\n" + route["evidence"]
            return md, steps
        fn = _agent_for(intent)
        if fn is None:
            return f"未实现意图: {intent}", steps
        params = route.get("params", {}) or {}

        # 解析目标商品 / 竞品
        product_id = params.get("product_id") or _find_product(session, params.get("product_query", ""))
        competitor_id = params.get("competitor_id")
        domain = params.get("domain")

        if intent == "product" and product_id:
            result = product_agent.run(session, product_id=product_id)
        elif intent == "product":
            # 未锁定商品（query 未命中库内标题）：返回候选清单，避免 500 并引导用户明确目标
            rows = session.scalars(select(Product).order_by(Product.id.desc()).limit(8)).all()
            result = {"unresolved": True,
                      "products": [{"id": p.id, "title": p.title} for p in rows]}
        elif intent == "pricing":
            result = pricing_agent.run(session, competitor_id=competitor_id, product_id=product_id)
        elif intent == "review":
            result = voc_agent.run(session, product_id=product_id, competitor_id=competitor_id, re_analyze=False)
        elif intent == "ads":
            result = ads_agent.run(session, competitor_id=competitor_id, domain=domain)
        elif intent == "seo":
            result = seo_agent.run(session, competitor_id=competitor_id, domain=domain)
        elif intent == "opportunity":
            result = opportunity_agent.run(session, competitor_ids=[competitor_id] if competitor_id else None, question=route.get("question", ""))
        elif intent == "industry":
            result = industry_agent.run(session, question=route.get("question", ""), params=params)
        elif intent == "search":
            query = str(params.get("query") or route.get("question", ""))
            result = emb_svc.semantic_search(session, query, limit=8)
        else:
            result = fn(session)
        emit(_AGENT_DISPLAY.get(intent, "Agent"), _step_detail(intent, result))
        return _build_answer(intent, result), steps


class GState(TypedDict, total=False):
    question: str
    intent: str
    params: dict
    plan: list
    tool_trace: list
    evidence: str
    answer_md: str
    steps: list
    require_approval: bool
    approved: bool


def _emit(step: dict) -> None:
    cb = _ON_STEP.get()
    if cb is None:
        return
    try:
        cb(step)
    except Exception:
        log.debug("on_step 回调失败", exc_info=True)


def _node_router(state: GState) -> dict:
    route = route_intent(_SESSION.get(), state.get("question", ""))
    step = {"agent": "Router Agent", "status": "ok", "detail": f"意图：{INTENT_LABELS.get(route['intent'], route['intent'])}"}
    _emit(step)
    return {"intent": route["intent"], "params": route.get("params") or {}, "steps": [step]}


def _node_retrieve(state: GState) -> dict:
    trace = agent_tools.run_tool_round(_SESSION.get(), state.get("question", ""), state.get("intent") or "report")
    evidence = agent_tools.format_evidence(trace["results"])
    names = "、".join(c["name"] for c in trace["calls"]) or "无"
    step = {"agent": "Tool Agent", "status": "ok", "detail": f"{trace['planned_by']} · {names}"}
    _emit(step)
    return {
        "plan": [c["name"] for c in trace["calls"]],
        "tool_trace": trace["results"],
        "evidence": evidence,
        "steps": list(state.get("steps") or []) + [step],
    }


def _node_gate(state: GState) -> dict:
    from langgraph.types import interrupt

    if not state.get("require_approval"):
        return {"approved": True}
    decision = interrupt({
        "kind": "report_approval",
        "intent": state.get("intent"),
        "question": (state.get("question") or "")[:200],
        "preview": (state.get("evidence") or "")[:400],
    })
    approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
    step = {"agent": "Human", "status": "ok" if approved else "rejected", "detail": "人工确认通过" if approved else "人工驳回"}
    _emit(step)
    return {"approved": approved, "steps": list(state.get("steps") or []) + [step]}


def _node_specialist(state: GState) -> dict:
    route = {
        "intent": state.get("intent") or "report",
        "params": state.get("params") or {},
        "question": state.get("question") or "",
        "tool_results": state.get("tool_trace") or [],
        "evidence": state.get("evidence") or "",
    }
    answer, exec_steps = Runner().execute_traced(_SESSION.get(), route)
    extra = exec_steps[1:] if exec_steps and exec_steps[0].get("agent") == "Router Agent" else exec_steps
    for step in extra:
        _emit(step)
    if state.get("evidence") and route["intent"] not in {"report", "translate", "select"}:
        answer += "\n\n## 工具检索\n\n" + state["evidence"]
    return {"answer_md": answer, "steps": list(state.get("steps") or []) + extra}


def _node_reject(state: GState) -> dict:
    return {
        "answer_md": "报告未生成：已驳回，或仍在等待人工确认。",
        "approved": False,
        "steps": list(state.get("steps") or []),
    }


def _after_router(state: GState) -> str:
    if state.get("intent") in TOOL_INTENTS:
        return "retrieve"
    return "specialist"


def _after_retrieve(state: GState) -> str:
    if state.get("intent") == "report" and state.get("require_approval"):
        return "gate"
    return "specialist"


def _after_gate(state: GState) -> str:
    if state.get("approved"):
        return "specialist"
    return "reject"


def _build_compiled(checkpointer=None):
    from langgraph.graph import END, START, StateGraph

    graph = StateGraph(GState)
    graph.add_node("router", _node_router)
    graph.add_node("retrieve", _node_retrieve)
    graph.add_node("gate", _node_gate)
    graph.add_node("specialist", _node_specialist)
    graph.add_node("reject", _node_reject)
    graph.add_edge(START, "router")
    graph.add_conditional_edges("router", _after_router, {"retrieve": "retrieve", "specialist": "specialist"})
    graph.add_conditional_edges("retrieve", _after_retrieve, {"gate": "gate", "specialist": "specialist"})
    graph.add_conditional_edges("gate", _after_gate, {"specialist": "specialist", "reject": "reject"})
    graph.add_edge("specialist", END)
    graph.add_edge("reject", END)
    return graph.compile(checkpointer=checkpointer)


def _direct_graph():
    global _compiled_direct
    if _compiled_direct is None:
        _compiled_direct = _build_compiled()
    return _compiled_direct


def _hitl_graph():
    global _compiled_hitl, _hitl_saver
    if _compiled_hitl is None:
        from langgraph.checkpoint.memory import InMemorySaver

        _hitl_saver = InMemorySaver()
        _compiled_hitl = _build_compiled(_hitl_saver)
    return _compiled_hitl


def _pack(question: str, final: dict, *, mode: str, thread_id: str | None, status: str, interrupt: Any = None) -> dict:
    return {
        "question": question,
        "intent": final.get("intent"),
        "params": final.get("params") or {},
        "answer_md": final.get("answer_md", ""),
        "mode": mode,
        "steps": final.get("steps") or [],
        "tool_trace": final.get("tool_trace") or [],
        "plan": final.get("plan") or [],
        "thread_id": thread_id,
        "status": status,
        "interrupt": interrupt,
    }


def _interrupt_value(compiled, config) -> Any | None:
    try:
        snap = compiled.get_state(config)
    except Exception:
        return None
    interrupts = list(getattr(snap, "interrupts", ()) or ())
    if interrupts:
        return getattr(interrupts[0], "value", interrupts[0])
    if getattr(snap, "next", None):
        return {"kind": "report_approval"}
    return None


def run_analysis(session: Session, question: str, on_step=None, require_approval: bool = False, thread_id: str | None = None) -> dict:
    """统一入口：LangGraph 条件边（检索工具 / 报告人工确认），失败时退回顺序管线。"""
    if not get_config().use_langgraph:
        out = Runner().run(session, question, on_step=on_step)
        out["status"] = "completed"
        return out
    try:
        compiled = _hitl_graph() if require_approval else _direct_graph()
    except Exception:
        log.exception("LangGraph 编译失败，退回顺序管线")
        out = Runner().run(session, question, on_step=on_step)
        out["status"] = "completed"
        return out

    tid = thread_id or uuid.uuid4().hex
    config: dict[str, Any] = {"recursion_limit": 20}
    if require_approval:
        config["configurable"] = {"thread_id": tid}
    session_token = _SESSION.set(session)
    step_token = _ON_STEP.set(on_step)
    try:
        final = compiled.invoke(
            {"question": question, "require_approval": require_approval, "steps": [], "approved": not require_approval},
            config=config,
        )
        pending = _interrupt_value(compiled, config) if require_approval else None
        if pending is not None:
            return _pack(question, final or {}, mode="langgraph", thread_id=tid, status="pending_approval", interrupt=pending)
        return _pack(question, final or {}, mode="langgraph", thread_id=tid if require_approval else None, status="completed")
    except Exception:
        log.exception("LangGraph 执行失败，退回顺序管线")
        return {**Runner().run(session, question, on_step=on_step), "status": "completed"}
    finally:
        _SESSION.reset(session_token)
        _ON_STEP.reset(step_token)


def resume_analysis(session: Session, thread_id: str, approved: bool) -> dict:
    """从报告确认断点继续。通过才执行 Report Agent。"""
    compiled = _hitl_graph()
    from langgraph.types import Command

    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 20}
    session_token = _SESSION.set(session)
    step_token = _ON_STEP.set(None)
    try:
        final = compiled.invoke(Command(resume=approved), config=config)
    finally:
        _SESSION.reset(session_token)
        _ON_STEP.reset(step_token)
    status = "completed" if approved else "rejected"
    return _pack("", final or {}, mode="langgraph", thread_id=thread_id, status=status)