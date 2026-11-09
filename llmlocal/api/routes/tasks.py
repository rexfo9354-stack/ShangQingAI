"""任务接口（采集任务落库）。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.web import CrawlTask

router = APIRouter()


@router.get("/tasks")
def list_tasks(db: Session = Depends(get_db)):
    rows = db.scalars(select(CrawlTask).order_by(CrawlTask.created_at.desc()).limit(50)).all()
    return [{
        "id": t.id, "task_type": t.task_type, "target_url": t.target_url,
        "status": t.status, "error": t.error,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    } for t in rows]


@router.post("/tasks/{task_type}")
def create_task(task_type: str, target_url: str = "", competitor_id: int | None = None, db: Session = Depends(get_db)):
    t = CrawlTask(task_type=task_type, target_url=target_url, competitor_id=competitor_id,
                   status="pending", created_at=datetime.now(timezone.utc))
    db.add(t)
    db.commit()
    db.refresh(t)
    return {"id": t.id, "task_type": t.task_type, "status": t.status}