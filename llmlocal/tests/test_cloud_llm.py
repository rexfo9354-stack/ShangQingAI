"""§19.3 云端模型可选：OpenAI 兼容客户端 + get_llm 工厂切换。"""

import app.llm as llm_mod
from app.llm.cloud_client import OpenAICompatClient
from app.llm.ollama_client import LLMUnavailable, OllamaClient


class _Cfg:
    ollama_url = "http://127.0.0.1:11434"
    ollama_main_model = "qwen2.5:7b"
    ollama_small_model = "qwen2.5:3b"
    ollama_embed_model = "bge-m3"
    ollama_timeout = 5
    ollama_keep_alive = "24h"
    llm_provider = "openai"
    openai_base_url = "https://api.test/v1"
    openai_api_key = "sk-test"
    openai_model = "gpt-4o-mini"


def _cfg(**over):
    attrs = {k: v for k, v in _Cfg.__dict__.items() if not k.startswith("__")}
    attrs.update(over)
    return type("C", (), attrs)()


class _Resp:
    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": '{"a": 1}'}}]}


class _Client:
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def post(self, url, json=None, headers=None):
        assert url == "https://api.test/v1/chat/completions"
        assert headers["Authorization"] == "Bearer sk-test"
        assert json["model"] == "gpt-4o-mini"
        return _Resp()


def test_cloud_chat_json(monkeypatch):
    client = OpenAICompatClient(config=_cfg())
    monkeypatch.setattr("app.llm.cloud_client.httpx.Client", _Client)
    assert client.chat_json("sys", "user") == {"a": 1}
    assert client.available() is True
    assert client.suggest_model() == "gpt-4o-mini"


def test_cloud_requires_key():
    client = OpenAICompatClient(config=_cfg(openai_api_key=""))
    assert client.available() is False
    try:
        client.chat([{"role": "user", "content": "hi"}])
    except LLMUnavailable:
        pass
    else:
        raise AssertionError("未配置 Key 应抛 LLMUnavailable")


def test_get_llm_factory(monkeypatch):
    monkeypatch.setattr(llm_mod, "_client", None)
    monkeypatch.setattr(llm_mod, "get_config", lambda: _cfg())
    assert isinstance(llm_mod.get_llm(), OpenAICompatClient)

    monkeypatch.setattr(llm_mod, "_client", None)
    monkeypatch.setattr(llm_mod, "get_config", lambda: _cfg(llm_provider="ollama"))
    assert isinstance(llm_mod.get_llm(), OllamaClient)
    monkeypatch.setattr(llm_mod, "_client", None)
