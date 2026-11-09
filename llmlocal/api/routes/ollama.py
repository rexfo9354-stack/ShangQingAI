"""Ollama 模型管理 API。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.llm import ollama_admin

router = APIRouter()


class ModelRequest(BaseModel):
    model: str


@router.get("/ollama/library")
def ollama_library() -> dict:
    return ollama_admin.library_catalog()


@router.post("/ollama/model")
def set_model(body: ModelRequest) -> dict:
    active = ollama_admin.set_active_model(body.model)
    result = ollama_admin.load_model(body.model)
    if not result.get("ok"):
        raise HTTPException(400, result.get("error", "加载失败"))
    return {"status": "ok", "active_model": active, **result}


@router.post("/ollama/unload")
def unload_model(body: ModelRequest) -> dict:
    result = ollama_admin.unload_model(body.model)
    if not result.get("ok"):
        raise HTTPException(400, result.get("error", "停止失败"))
    return result


@router.post("/ollama/delete")
def delete_model(body: ModelRequest) -> dict:
    result = ollama_admin.delete_model(body.model)
    if not result.get("ok"):
        raise HTTPException(400, result.get("error", "删除失败"))
    return result


@router.post("/ollama/pull")
async def pull_model(body: ModelRequest) -> StreamingResponse:
    async def stream():
        async for line in ollama_admin.iter_pull(body.model):
            yield line

    return StreamingResponse(stream(), media_type="application/x-ndjson")
