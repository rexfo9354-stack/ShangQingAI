"""Agent 公共设施：LLM 调用 + 兜底 + Markdown 拼接。"""

from __future__ import annotations

import json
from typing import Any

from app.config import get_config
from app.llm import get_llm
from app.llm.ollama_client import LLMUnavailable
from app.llm.prompts import PROMPTS


def llm_json(agent_key: str, user_payload: dict[str, Any], fallback: dict[str, Any],
             model: str | None = None) -> dict[str, Any]:
    """调用对应 Agent 的 LLM（JSON 模式）；不可用时返回兜底结构。"""
    if not get_config().llm_enabled:
        return fallback
    try:
        payload = user_payload if isinstance(user_payload, str) else json.dumps(user_payload, ensure_ascii=False, default=str)
        return get_llm().chat_json(PROMPTS[agent_key], payload, model=model)
    except LLMUnavailable:
        return fallback


def md_section(title: str, body: Any = "") -> str:
    return f"## {title}\n\n{body}\n\n"


def md_list(items: list[Any]) -> str:
    return "\n".join(f"- {i}" for i in items) if items else "- 无数据"


def md_table(headers: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return "- 无数据"
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join([" --- "] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)