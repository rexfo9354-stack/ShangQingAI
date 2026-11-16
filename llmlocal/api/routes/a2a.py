"""A2A 最小面：Agent Card + tasks/send，把外部 Agent 的文本交给本机分析图。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.graph import run_analysis
from app.db import get_db

router = APIRouter()


def agent_card() -> dict:
    return {
        "name": "竞品雷达",
        "description": "跨境竞品情报任务型 Agent：价格、评论、广告、选品、翻译。",
        "version": "0.1.1",
        "url": "http://127.0.0.1:5559/api/a2a",
        "capabilities": {"streaming": True},
        "skills": [
            {"id": "analyze", "name": "商业分析", "description": "按意图调度价格、VOC、广告、报告"},
            {"id": "select", "name": "智能选品", "description": "按预算和口碑给在售商品打分"},
            {"id": "translate", "name": "文案翻译", "description": "跨境商品与广告文案翻译"},
        ],
    }


class A2ATaskIn(BaseModel):
    message: dict | None = None
    text: str | None = None


def _text_of(body: A2ATaskIn) -> str:
    if body.text:
        return body.text
    parts = ((body.message or {}).get("parts") or [])
    for part in parts:
        if isinstance(part, dict) and part.get("text"):
            return str(part["text"])
        if isinstance(part, str):
            return part
    return ""


@router.get("/agent-card")
def card() -> dict:
    return agent_card()


@router.post("/tasks")
def send_task(body: A2ATaskIn, db: Session = Depends(get_db)):
    text = _text_of(body).strip()
    if not text:
        return {"status": {"state": "failed"}, "error": "缺少 message.parts[].text"}
    result = run_analysis(db, text)
    state = "input-required" if result.get("status") == "pending_approval" else "completed"
    return {
        "status": {"state": state},
        "intent": result.get("intent"),
        "thread_id": result.get("thread_id"),
        "artifacts": [{"parts": [{"kind": "text", "text": result.get("answer_md") or ""}]}],
    }
