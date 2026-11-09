"""Chrome 扩展心跳 · 供服务中台检测是否在线。"""

from __future__ import annotations

import sys
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import extension_catalog as cat_svc

router = APIRouter()

_HEARTBEAT: dict[str, Any] = {}
_TTL_SEC = 90


class HeartbeatIn(BaseModel):
    version: str = ""
    extension_id: str = ""


@router.post("/extension/heartbeat")
def heartbeat(body: HeartbeatIn) -> dict:
    _HEARTBEAT.update({
        "ts": time.time(),
        "version": body.version,
        "extension_id": body.extension_id or _HEARTBEAT.get("extension_id") or "",
    })
    return {"ok": True}


class ExtensionCategoriesIn(BaseModel):
    categories: list[dict] = []


@router.get("/extension/categories")
def get_extension_categories(db: Session = Depends(get_db)) -> dict:
    """插件品类目录（P03 左侧与扩展双向同步）。"""
    return {"ok": True, "categories": cat_svc.list_extension_categories(db)}


@router.put("/extension/categories")
def put_extension_categories(body: ExtensionCategoriesIn, db: Session = Depends(get_db)) -> dict:
    """扩展全量上报品类目录并入库。"""
    stats = cat_svc.replace_extension_categories(db, body.categories)
    return {**stats, "categories": cat_svc.list_extension_categories(db)}


@router.get("/extension/status")
def extension_status() -> dict:
    ts = float(_HEARTBEAT.get("ts") or 0)
    age = time.time() - ts if ts else None
    connected = age is not None and age < _TTL_SEC
    return {
        "connected": connected,
        "last_seen_sec": round(age, 1) if age is not None else None,
        "version": _HEARTBEAT.get("version") or None,
        "extension_id": _HEARTBEAT.get("extension_id") or None,
    }


class CsvImportIn(BaseModel):
    """§19.1 P0：Extension CSV → 平台 UI 导入（替代 CLI tools/import_csv.py）。"""

    filename: str = "upload.csv"
    content: str
    domain: str | None = None
    kind: str = "auto"


@router.post("/extension/import-csv")
def import_extension_csv(body: CsvImportIn) -> dict:
    import os
    import tempfile
    from pathlib import Path as _P

    if not body.content.strip():
        raise HTTPException(400, "CSV 内容为空")
    if body.kind not in ("auto", "products", "reviews", "competitors", "ads"):
        raise HTTPException(400, f"未知导入类型: {body.kind}")

    root = _P(__file__).resolve().parent.parent.parent  # llmlocal/
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from tools.import_csv import import_csv  # noqa: E402

    suffix = ".csv" if body.filename.lower().endswith(".csv") else ".csv"
    fd, tmp = tempfile.mkstemp(prefix="cr-import-", suffix=suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fp:
            fp.write(body.content)
        result = import_csv(tmp, body.kind, body.domain)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    if isinstance(result, dict) and result.get("error"):
        raise HTTPException(400, result["error"])
    return {"ok": True, **result}
