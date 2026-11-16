"""Ollama 客户端：文本 / JSON / Embedding。与 AIUEBridge 同构。"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import get_config


class LLMUnavailable(Exception):
    """Ollama 不可用 / 未拉取模型。"""


_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def is_loopback_url(url: str) -> bool:
    """判断是否本机地址：系统代理常不遵守 localhost 例外，回环请求必须绕开代理。"""
    host = (urlparse(url or "").hostname or "").strip("[]").lower()
    return host in _LOOPBACK_HOSTS or host.startswith("127.")


def httpx_client_for(url: str, timeout: float) -> httpx.Client:
    """按目标地址建客户端：本机服务禁用环境代理，远程服务保留代理能力。"""
    return httpx.Client(timeout=timeout, trust_env=not is_loopback_url(url))


def httpx_async_client_for(url: str, timeout: httpx.Timeout) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, trust_env=not is_loopback_url(url))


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
            with httpx_client_for(self.base_url, 8) as client:
                resp = client.get(f"{self.base_url}/api/tags")
                return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def models(self) -> list[str]:
        try:
            with httpx_client_for(self.base_url, 8) as client:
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
            with httpx_client_for(self.base_url, self.timeout) as client:
                resp = client.post(f"{self.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                return resp.json().get("message", {}).get("content", "")
        except httpx.HTTPError as exc:
            raise LLMUnavailable(str(exc)) from exc

    def chat_tools(self, messages: list[dict], tools: list[dict], model: str | None = None,
                   temperature: float = 0.1) -> dict[str, Any]:
        """带 tools 的一轮对话。返回 content 与已解析的 tool_calls。"""
        payload: dict[str, Any] = {
            "model": model or self.main_model,
            "messages": messages,
            "tools": tools,
            "stream": False,
            "options": {"temperature": temperature, "keep_alive": self.cfg.ollama_keep_alive},
        }
        try:
            with httpx_client_for(self.base_url, min(float(self.timeout), 20)) as client:
                resp = client.post(f"{self.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                message = resp.json().get("message") or {}
        except httpx.HTTPError as exc:
            raise LLMUnavailable(str(exc)) from exc
        calls = []
        for tc in message.get("tool_calls") or []:
            fn = tc.get("function") or tc
            name = fn.get("name")
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if name:
                calls.append({"name": name, "arguments": args if isinstance(args, dict) else {}})
        return {"content": message.get("content") or "", "tool_calls": calls}

    def iter_chat(self, messages: list[dict], model: str | None = None, temperature: float = 0.2):
        """逐段产出模型文本（Ollama NDJSON）。"""
        payload: dict[str, Any] = {
            "model": model or self.main_model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": temperature, "keep_alive": self.cfg.ollama_keep_alive},
        }
        try:
            with httpx_client_for(self.base_url, self.timeout) as client:
                with client.stream("POST", f"{self.base_url}/api/chat", json=payload) as resp:
                    resp.raise_for_status()
                    for line in resp.iter_lines():
                        if not line:
                            continue
                        data = json.loads(line)
                        piece = (data.get("message") or {}).get("content") or ""
                        if piece:
                            yield piece
                        if data.get("done"):
                            break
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
                with httpx_client_for(self.base_url, self.timeout) as client:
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