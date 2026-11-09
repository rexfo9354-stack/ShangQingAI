"""云端 LLM 客户端（§19.3 云端模型可选）：OpenAI 兼容 chat/completions 协议。

适用任何兼容端点（OpenAI / DeepSeek / 通义 / 各类网关），通过 .env 配置：
LLM_PROVIDER=openai + OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_MODEL。
接口与 OllamaClient 对齐，供 get_llm() 工厂按 provider 切换。
"""

from __future__ import annotations

from typing import Any

import httpx

from app.config import get_config
from app.llm.ollama_client import LLMUnavailable, _extract_json


class OpenAICompatClient:
    def __init__(self, config=None):
        self.cfg = config or get_config()
        self.base_url = self.cfg.openai_base_url.rstrip("/")
        self.api_key = self.cfg.openai_api_key
        self.main_model = self.cfg.openai_model
        self.timeout = self.cfg.ollama_timeout

    def available(self) -> bool:
        """云端模式的就绪判据：已配置 Key（不做远程探活，保持状态接口轻量）。"""
        return bool(self.api_key)

    def models(self) -> list[str]:
        return [self.main_model] if self.api_key else []

    def suggest_model(self) -> str:
        return self.main_model

    def chat(self, messages: list[dict], model: str | None = None, format: str | None = None,
             temperature: float = 0.2, json_schema: dict | None = None) -> str:
        if not self.api_key:
            raise LLMUnavailable("云端模式未配置 OPENAI_API_KEY")
        payload: dict[str, Any] = {
            "model": model or self.main_model,
            "messages": messages,
            "temperature": temperature,
        }
        if format == "json" or json_schema:
            payload["response_format"] = {"type": "json_object"}
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(
                    f"{self.base_url}/chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"].get("content") or ""
        except (httpx.HTTPError, KeyError, IndexError) as exc:
            raise LLMUnavailable(str(exc)) from exc

    def chat_json(self, system: str, user: str, model: str | None = None,
                  temperature: float = 0.1) -> dict[str, Any]:
        text = self.chat(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            model=model, format="json", temperature=temperature,
        )
        parsed = _extract_json(text)
        if parsed is None or not isinstance(parsed, dict):
            raise LLMUnavailable(f"模型未返回合法 JSON: {text[:200]}")
        return parsed

    def embed(self, texts: list[str]) -> list[list[float]]:
        # 云端 embedding 属后续专项；本地 bge-m3 走 Ollama 路径
        raise LLMUnavailable("云端 embedding 未启用：请使用本地 Ollama（bge-m3）提供向量能力")

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]
