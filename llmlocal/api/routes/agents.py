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
from app.agents.graph import resume_analysis, run_analysis
from app.llm import get_llm
from app.llm.ollama_client import LLMUnavailable
from app.models.web import AnalysisTask, Report
from app.services.task_queue import enqueue_analysis, task_view
from app.db import SessionLocal, get_db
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
    require_approval: bool = False


class ResumeIn(BaseModel):
    thread_id: str
    approved: bool = True


class AsyncAnalyzeIn(BaseModel):
    question: str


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
    resp = run_analysis(db, full_q, require_approval=body.require_approval)
    if resp.get("status") == "pending_approval" and not resp.get("answer_md"):
        resp["answer_md"] = "报告生成前需要确认。检索已完成，通过后才会写入报告。"
    save_exchange(db, chat, body.question, resp.get("answer_md", ""), resp.get("steps", []), intent=resp.get("intent", ""))
    _bind_new_reports(db, chat.id, min_report_id)
    resp["session_id"] = chat.id
    return resp


@router.get("/analyze/stream")
def analyze_stream(
    q: str = Query(..., min_length=1),
    session_id: int | None = Query(None),
    approve: int = Query(0),
) -> StreamingResponse:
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
                resp = run_analysis(
                    db, full_q,
                    on_step=lambda s: events.put(("step", s)),
                    require_approval=bool(approve),
                )
                answer = resp.get("answer_md") or ""
                if resp.get("status") == "pending_approval":
                    answer = "报告生成前需要确认。检索已完成，通过后才会写入报告。"
                save_exchange(db, chat, q, answer, resp.get("steps") or [], intent=resp.get("intent", ""))
                _bind_new_reports(db, chat.id, min_report_id)
                if resp.get("status") == "pending_approval":
                    events.put(("approval", {
                        "thread_id": resp.get("thread_id"),
                        "interrupt": resp.get("interrupt"),
                        "session_id": chat.id,
                    }))
                else:
                    step = 48
                    for i in range(0, len(answer), step):
                        events.put(("token", {"text": answer[i:i + step]}))
                    events.put(("answer", {
                        "answer_md": answer,
                        "intent": resp.get("intent"),
                        "mode": resp.get("mode") or "sse",
                        "session_id": chat.id,
                        "thread_id": resp.get("thread_id"),
                    }))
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


@router.post("/analyze/resume")
def analyze_resume(body: ResumeIn, db: Session = Depends(get_db)):
    resp = resume_analysis(db, body.thread_id, body.approved)
    return resp


@router.post("/analyze/async")
def analyze_async(body: AsyncAnalyzeIn):
    """入队后立即返回。worker 串行执行，避免长分析堵住请求。"""
    task_id = enqueue_analysis(body.question)
    return {"id": task_id, "status": "pending"}


@router.get("/analyze/tasks/{task_id}")
def analyze_task(task_id: int, db: Session = Depends(get_db)):
    task = db.get(AnalysisTask, task_id)
    if task is None:
        return {"error": "任务不存在"}
    return task_view(task)


@router.get("/translate/stream")
def translate_stream(q: str = Query(..., min_length=1), target: str = Query("en")) -> StreamingResponse:
    """模型逐段输出译文。模型不可用时发 failed，不把原文伪装成译文。"""
    lang = {"en": "English", "zh": "简体中文", "ja": "日本語", "de": "Deutsch"}.get(target, target)

    def gen():
        try:
            for piece in get_llm().iter_chat([
                {"role": "system", "content": f"你是跨境电商文案翻译。只输出{lang}译文，不要解释。"},
                {"role": "user", "content": q[:2000]},
            ]):
                yield f"event: token\ndata: {json.dumps({'text': piece}, ensure_ascii=False)}\n\n"
            yield "event: done\ndata: {}\n\n"
        except LLMUnavailable as exc:
            yield f"event: failed\ndata: {json.dumps({'detail': str(exc)[:180]}, ensure_ascii=False)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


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