"""分析任务队列：请求先落库再由单 worker 串行执行，避免分析请求打满接口。"""

from __future__ import annotations

import json
import logging
import queue
import threading
from datetime import datetime, timezone

from app.db import SessionLocal
from app.models.web import AnalysisTask

log = logging.getLogger(__name__)

_queue: queue.Queue[int] = queue.Queue()
_worker: threading.Thread | None = None
_lock = threading.Lock()


def create_analysis_task(question: str, session_factory=None) -> int:
    factory = session_factory or SessionLocal
    db = factory()
    try:
        task = AnalysisTask(
            agent_type="analyze",
            input_json=json.dumps({"question": question}, ensure_ascii=False),
            status="pending",
        )
        db.add(task)
        db.commit()
        db.refresh(task)
        return task.id
    finally:
        db.close()


def process_one(task_id: int, session_factory=None) -> None:
    from app.agents.graph import run_analysis

    factory = session_factory or SessionLocal
    db = factory()
    try:
        task = db.get(AnalysisTask, task_id)
        if task is None or task.status not in {"pending", "running"}:
            return
        task.status = "running"
        db.commit()
        question = json.loads(task.input_json or "{}").get("question") or ""
        result = run_analysis(db, question)
        task.status = "success"
        task.result_json = json.dumps(
            {"answer_md": result.get("answer_md", ""), "intent": result.get("intent"), "mode": result.get("mode")},
            ensure_ascii=False,
        )
        task.finished_at = datetime.now(timezone.utc)
        db.commit()
    except Exception as exc:
        log.exception("分析任务 %s 失败", task_id)
        db.rollback()
        task = db.get(AnalysisTask, task_id)
        if task is not None:
            task.status = "failed"
            task.error = str(exc)[:500]
            task.finished_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()


def _loop() -> None:
    while True:
        task_id = _queue.get()
        try:
            process_one(task_id)
        finally:
            _queue.task_done()


def start_worker() -> None:
    global _worker
    with _lock:
        if _worker and _worker.is_alive():
            return
        _worker = threading.Thread(target=_loop, name="analysis-queue", daemon=True)
        _worker.start()


def enqueue_analysis(question: str) -> int:
    task_id = create_analysis_task(question)
    _queue.put(task_id)
    start_worker()
    return task_id


def task_view(task: AnalysisTask) -> dict:
    result = {}
    try:
        result = json.loads(task.result_json or "{}")
    except json.JSONDecodeError:
        result = {}
    return {
        "id": task.id,
        "status": task.status,
        "error": task.error,
        "intent": result.get("intent"),
        "mode": result.get("mode"),
        "answer_md": result.get("answer_md", ""),
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "finished_at": task.finished_at.isoformat() if task.finished_at else None,
    }
