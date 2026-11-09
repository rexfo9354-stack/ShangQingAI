"""Ollama 模型管理 · 与 AIUEBridge 同构（检测 / 加载 / 卸载 / 删除 / pull）。"""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from app.config import get_config
from app.llm.ollama_client import httpx_async_client_for, httpx_client_for

OLLAMA_LIBRARY_URL = "https://ollama.com/library"

POPULAR_OLLAMA_MODELS: list[dict[str, str]] = [
    {"name": "qwen2.5", "label": "Qwen 2.5", "desc": "工具调用", "pull_tag": "qwen2.5:7b"},
    {"name": "llama3.1", "label": "Llama 3.1", "desc": "通用", "pull_tag": "llama3.1:8b"},
    {"name": "mistral", "label": "Mistral", "desc": "轻量", "pull_tag": "mistral:latest"},
    {"name": "deepseek-r1", "label": "DeepSeek R1", "desc": "推理", "pull_tag": "deepseek-r1:latest"},
    {"name": "codellama", "label": "Code Llama", "desc": "代码", "pull_tag": "codellama:latest"},
    {"name": "gemma2", "label": "Gemma 2", "desc": "Google", "pull_tag": "gemma2:latest"},
    {"name": "phi3", "label": "Phi-3", "desc": "小型", "pull_tag": "phi3:latest"},
    {"name": "llava", "label": "LLaVA", "desc": "多模态", "pull_tag": "llava:latest"},
]

_active_model: str | None = None


def get_active_model() -> str:
    global _active_model
    cfg = get_config()
    if _active_model:
        return _active_model
    return cfg.ollama_main_model


def set_active_model(model: str) -> str:
    global _active_model
    _active_model = model.strip()
    return _active_model


def library_catalog() -> dict[str, Any]:
    return {
        "library_url": OLLAMA_LIBRARY_URL,
        "popular": [
            {
                "name": item["name"],
                "label": item["label"],
                "desc": item["desc"],
                "url": f"{OLLAMA_LIBRARY_URL}/{item['name']}",
                "pull_tag": item.get("pull_tag", f"{item['name']}:latest"),
            }
            for item in POPULAR_OLLAMA_MODELS
        ],
    }


def check_status() -> dict[str, Any]:
    cfg = get_config()
    try:
        with httpx_client_for(cfg.ollama_url, 8) as client:
            tags_resp = client.get(f"{cfg.ollama_url}/api/tags")
            tags_resp.raise_for_status()
            models = [m.get("name", "") for m in tags_resp.json().get("models", []) if m.get("name")]

            running_models: list[str] = []
            try:
                ps_resp = client.get(f"{cfg.ollama_url}/api/ps")
                if ps_resp.status_code == 200:
                    running_models = [
                        m.get("name", "") for m in ps_resp.json().get("models", []) if m.get("name")
                    ]
            except httpx.HTTPError:
                pass

            # 当前模型以用户/Agent 显式选择为准（set_active_model），
            # 勿用 /api/ps 里第一个运行中模型覆盖（多模型并存或 unload 延迟时会误切回旧模型）
            active = get_active_model()

            return {
                "ok": True,
                "url": cfg.ollama_url,
                "models": models,
                "running_models": running_models,
                "active_model": active,
                "configured_model": cfg.ollama_main_model,
                "small_model": cfg.ollama_small_model,
            }
    except httpx.HTTPError as exc:
        return {"ok": False, "error": str(exc), "url": cfg.ollama_url, "models": [], "running_models": []}


def load_model(model: str) -> dict[str, Any]:
    cfg = get_config()
    model = model.strip()
    if not model:
        return {"ok": False, "error": "模型名不能为空"}

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "stream": False,
        "keep_alive": cfg.ollama_keep_alive,
        "options": {"num_predict": 1},
    }
    try:
        with httpx_client_for(cfg.ollama_url, cfg.ollama_timeout) as client:
            resp = client.post(f"{cfg.ollama_url}/api/chat", json=payload)
            resp.raise_for_status()
            set_active_model(model)
            return {"ok": True, "model": model, "active_model": model, "loaded": True}
    except httpx.HTTPError as exc:
        return {"ok": False, "model": model, "error": str(exc)}


def unload_model(model: str) -> dict[str, Any]:
    cfg = get_config()
    model = model.strip()
    if not model:
        return {"ok": False, "error": "模型名不能为空"}

    payload = {"model": model, "prompt": "", "stream": False, "keep_alive": 0}
    try:
        with httpx_client_for(cfg.ollama_url, cfg.ollama_timeout) as client:
            resp = client.post(f"{cfg.ollama_url}/api/generate", json=payload)
            resp.raise_for_status()
            return {"ok": True, "model": model, "unloaded": True}
    except httpx.HTTPError as exc:
        return {"ok": False, "model": model, "error": str(exc)}


def delete_model(model: str) -> dict[str, Any]:
    cfg = get_config()
    model = model.strip()
    if not model:
        return {"ok": False, "error": "模型名不能为空"}

    try:
        with httpx_client_for(cfg.ollama_url, 120.0) as client:
            resp = client.request("DELETE", f"{cfg.ollama_url}/api/delete", json={"name": model})
            resp.raise_for_status()
            return {"ok": True, "model": model, "deleted": True}
    except httpx.HTTPError as exc:
        return {"ok": False, "model": model, "error": str(exc)}


async def iter_pull(model: str) -> AsyncIterator[str]:
    cfg = get_config()
    model = model.strip()
    if not model:
        yield json.dumps({"error": "模型名不能为空"}, ensure_ascii=False) + "\n"
        return

    timeout = httpx.Timeout(connect=10.0, read=None, write=30.0, pool=10.0)
    try:
        async with httpx_async_client_for(cfg.ollama_url, timeout) as client:
            async with client.stream(
                "POST",
                f"{cfg.ollama_url}/api/pull",
                json={"name": model, "stream": True},
            ) as resp:
                if resp.status_code != 200:
                    body = (await resp.aread()).decode("utf-8", errors="replace")
                    yield json.dumps({"error": body or f"HTTP {resp.status_code}"}, ensure_ascii=False) + "\n"
                    return
                async for line in resp.aiter_lines():
                    if line.strip():
                        yield line + "\n"
    except httpx.HTTPError as exc:
        yield json.dumps({"error": str(exc)}, ensure_ascii=False) + "\n"
