"""AI Agent 接口：自然语言入口 + 单个 Agent 触发。"""

from __future__ import annotations

import json
import queue
import threading

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.agents import (ads_agent, keyword_agent, opportunity_agent, pricing_agent, product_agent, report_agent, seo_agent, voc_agent)
from app.agents.graph import Runner, route_intent, run_analysis
from app.db import SessionLocal, get_db
from app.models.web import Report
from api.routes.chat import get_or_create_session, history_context, save_exchange

router = APIRouter()


def _bind_new_reports(db: Session, chat_id: int, min_id: int) -> None:
    """报告会话绑定（§19.3）：本次分析新生成的 Report 挂到 Chat 会话，供 P06 回溯。"""
    db.execute(
        update(Report)
        .where(Report.id > min_id, Report.chat_session_id.is_(None))
        .values(chat_session_id=chat_id)
    )
    db.commit()


class AnalyzeIn(BaseModel):
    question: str
    session_id: int | None = None


class AgentIn(BaseModel):
    agent: str
    product_id: int | None = None
    competitor_id: int | None = None
    domain: str | None = None


@router.post("/analyze")
def analyze(body: AnalyzeIn, db: Session = Depends(get_db)):
    chat = get_or_create_session(db, body.session_id, body.question)
    ctx = history_context(db, chat.id)
    full_q = f"{ctx}用户最新问题：{body.question}" if ctx else body.question
    min_report_id = db.scalar(select(func.max(Report.id))) or 0
    resp = run_analysis(db, full_q)
    save_exchange(db, chat, body.question, resp.get("answer_md", ""), resp.get("steps", []), intent=resp.get("intent", ""))
    _bind_new_reports(db, chat.id, min_report_id)
    resp["session_id"] = chat.id
    return resp


@router.get("/analyze/stream")
def analyze_stream(q: str = Query(..., min_length=1), session_id: int | None = Query(None)) -> StreamingResponse:
    """SSE 真流式 Agent 日志（§17.4）：step 事件逐步推送，answer 事件带最终结果。

    事件：session {id,title} → step {agent,status,detail} → answer {answer_md,intent,mode,session_id} / failed {detail}
    带 session_id 时自动落库（§19.2 会话持久化）并注入多轮上下文。
    """

    def gen():
        events: queue.Queue = queue.Queue()

        def run() -> None:
            db = SessionLocal()
            chat = None
            try:
                chat = get_or_create_session(db, session_id, q)
                events.put(("session", {"id": chat.id, "title": chat.title}))
                ctx = history_context(db, chat.id)
                full_q = f"{ctx}用户最新问题：{q}" if ctx else q
                min_report_id = db.scalar(select(func.max(Report.id))) or 0
                route = route_intent(db, full_q)
                route = {**route, "question": full_q}
                answer, steps = Runner().execute_traced(
                    db, route, on_step=lambda s: events.put(("step", s))
                )
                save_exchange(db, chat, q, answer, steps, intent=route.get("intent", ""))
                _bind_new_reports(db, chat.id, min_report_id)
                events.put(("answer", {"answer_md": answer, "intent": route["intent"], "mode": "sse", "session_id": chat.id}))
            except Exception as exc:  # noqa: BLE001 - 流式端点统一兜底为 failed 事件
                if chat is not None:
                    try:
                        save_exchange(db, chat, q, f"分析失败：{exc}", [], error=True)
                    except Exception:  # noqa: BLE001
                        pass
                events.put(("failed", {"detail": str(exc)[:300]}))
            finally:
                db.close()
                events.put((None, None))

        threading.Thread(target=run, daemon=True).start()
        while True:
            try:
                ev, data = events.get(timeout=15)
            except queue.Empty:
                yield ": ping\n\n"  # 长 LLM 调用期间保活
                continue
            if ev is None:
                break
            yield f"event: {ev}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/agents/run")
def run_single_agent(body: AgentIn, db: Session = Depends(get_db)):
    dispatcher = {
        "product": lambda: product_agent.run(db, product_id=body.product_id),
        "keywords": lambda: keyword_agent.run(db, product_id=body.product_id),
        "pricing": lambda: pricing_agent.run(db, competitor_id=body.competitor_id, product_id=body.product_id),
        "voc": lambda: voc_agent.run(db, product_id=body.product_id, competitor_id=body.competitor_id),
        "ads": lambda: ads_agent.run(db, competitor_id=body.competitor_id, domain=body.domain),
        "seo": lambda: seo_agent.run(db, competitor_id=body.competitor_id, domain=body.domain),
        "opportunity": lambda: opportunity_agent.run(db, competitor_ids=[body.competitor_id] if body.competitor_id else None),
        "report": lambda: report_agent.run(db, competitor_ids=[body.competitor_id] if body.competitor_id else None),
    }
    if body.agent not in dispatcher:
        return {"error": f"未知 agent: {body.agent}，可选 {list(dispatcher)}"}
    return dispatcher[body.agent]()