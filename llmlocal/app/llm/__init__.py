"""LLM 客户端工厂（§19.3 云端模型可选）。

LLM_PROVIDER=ollama（默认，本地引擎）| openai（OpenAI 兼容云端端点）。
各 Agent/服务统一用 get_llm() 取客户端，不感知 provider 差异；
Ollama 管理面（拉模型/引擎状态）仍走 ollama_admin / get_ollama。
"""

from app.config import get_config
from app.llm.ollama_client import LLMUnavailable, OllamaClient

_client = None


def get_llm():
    """按配置返回当前 provider 的 LLM 客户端（带缓存，provider 变更时重建）。"""
    global _client
    cfg = get_config()
    if cfg.llm_provider == "openai":
        from app.llm.cloud_client import OpenAICompatClient

        if not isinstance(_client, OpenAICompatClient):
            _client = OpenAICompatClient(cfg)
    else:
        if not isinstance(_client, OllamaClient):
            _client = OllamaClient(cfg)
    return _client


__all__ = ["get_llm", "LLMUnavailable"]
