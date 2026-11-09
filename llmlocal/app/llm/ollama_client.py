"""Ollama 客户端：文本 / JSON / Embedding。与 AIUEBridge 同构。"""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from app.config import get_config


class LLMUnavailable(Exception):
    """Ollama 不可用 / 未拉取模型。"""


def _extract_json(text: str) -> dict[str, Any] | list[Any] | None:
    """从模型输出中稳健提取 JSON（纯文本/代码块/嵌套）。"""
    if not text or not text.strip():
        return None

    text = text.strip()
    # 去掉围栏
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)

    # 全量直接解析
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 找最长平衡 JSON 对象/数组
    candidates = re.findall(r"(\{.*\}|\[.*\])", text, re.DOTALL)
    for cand in candidates:
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            continue
    return None


class OllamaClient:
    def __init__(self, config=None):
        self.cfg = config or get_config()
        self.base_url = self.cfg.ollama_url
        self.main_model = self.cfg.ollama_main_model
        self.small_model = self.cfg.ollama_small_model
        self.embed_model = self.cfg.ollama_embed_model
        self.timeout = self.cfg.ollama_timeout

    def available(self) -> bool:
        try:
            with httpx.Client(timeout=8) as client:
                resp = client.get(f"{self.base_url}/api/tags")
                return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def models(self) -> list[str]:
        try:
            with httpx.Client(timeout=8) as client:
                resp = client.get(f"{self.base_url}/api/tags")
                resp.raise_for_status()
                return [m["name"] for m in resp.json().get("models", [])]
        except httpx.HTTPError:
            return []

    def chat(self, messages: list[dict], model: str | None = None, format: str | None = None,
             temperature: float = 0.2, json_schema: dict | None = None) -> str:
        """普通文本聊天。model=None 用主模型。"""
        payload: dict[str, Any] = {"model": model or self.main_model, "messages": messages, "stream": False, "options": {"temperature": temperature, "keep_alive": self.cfg.ollama_keep_alive}}
        if format:
            payload["format"] = format
        if json_schema:
            payload["format"] = json_schema
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(f"{self.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                return resp.json().get("message", {}).get("content", "")
        except httpx.HTTPError as exc:
            raise LLMUnavailable(str(exc)) from exc

    def chat_json(self, system: str, user: str, model: str | None = None,
                  temperature: float = 0.1) -> dict[str, Any]:
        """JSON 模式调用，返回 dict。失败抛 LLMUnavailable。"""
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        text = self.chat(messages, model=model, format="json", temperature=temperature)
        parsed = _extract_json(text)
        if parsed is None or not isinstance(parsed, dict):
            raise LLMUnavailable(f"模型未返回合法 JSON: {text[:200]}")
        return parsed

    def embed(self, texts: list[str]) -> list[list[float]]:
        """批量嵌入。返回 [[...], ...]；失败抛 LLMUnavailable。"""
        # 优先新接口 /api/embed，旧接口 /api/embeddings 兜底
        for path, payload_key in (("/api/embed", "embeddings"), ("/api/embeddings", "embeddings")):
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    resp = client.post(f"{self.base_url}{path}", json={"model": self.embed_model, "input": texts})
                    if resp.status_code != 200:
                        continue
                    data = resp.json()
                    if payload_key in data and data[payload_key]:
                        return data[payload_key]
                    if "embedding" in data:
                        return [data["embedding"]]
            except httpx.HTTPError:
                continue
        raise LLMUnavailable("Ollama embedding 不可用")

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]

    def suggest_model(self) -> str:
        """返回可用模型中最大的；无则默认。"""
        installed = self.models()
        if not installed:
            return self.main_model
        for pref in (self.main_model, self.small_model, self.embed_model):
            if pref in installed:
                return pref
        return installed[0]


_default_client: OllamaClient | None = None


def get_ollama() -> OllamaClient:
    global _default_client
    if _default_client is None:
        _default_client = OllamaClient()
    return _default_client