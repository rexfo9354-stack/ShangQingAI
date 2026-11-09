"""Phase 0 安全加固验收（V2.0 实施方案 §13.4 安全测试）：

- 未授权访问被拒（401）；
- 正确 Bearer / X-Api-Token 放行；
- 豁免路径（/api/health）开着；
- loopback 豁免逻辑生效；
- Token 未配置时行为与现状一致（全放行）；
- pop_env 凭证写入：换行注入拒绝、白名单键通过、审计不泄露值。
"""

import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.main as api_main
from app.config import reload_config
from app.services import pop_env


@pytest.fixture()
def client(monkeypatch):
    """构建最小 app，复用 api.main 的真认证中间件。"""
    app = FastAPI()
    app.middleware("http")(api_main._auth_gate)

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/admin/stats")
    def stats():
        return {"ok": True}

    @app.get("/")
    def index():
        return {"ok": True}

    return TestClient(app, raise_server_exceptions=False)


def test_401_when_token_set_and_no_header(client, monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "unit-token")
    reload_config()
    try:
        resp = client.get("/api/admin/stats")
        assert resp.status_code == 401
        assert "WWW-Authenticate" in resp.headers
        assert resp.json()["detail"]
    finally:
        monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
        reload_config()


def test_bearer_and_x_api_token_pass(client, monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "unit-token")
    reload_config()
    try:
        assert client.get("/api/admin/stats", headers={"Authorization": "Bearer unit-token"}).status_code == 200
        assert client.get("/api/admin/stats", headers={"X-Api-Token": "unit-token"}).status_code == 200
        assert client.get("/api/admin/stats", headers={"Authorization": "Bearer wrong"}).status_code == 401
    finally:
        monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
        reload_config()


def test_health_is_public_other_paths_not(client, monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "unit-token")
    reload_config()
    try:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/admin/stats").status_code == 401
        # 非受限前缀路径不受影响
        assert client.get("/").status_code == 200
    finally:
        monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
        reload_config()


def test_loopback_bypass(client, monkeypatch):
    """本机来源豁免：覆盖浏览器控制台与扩展 Service Worker 的 fetch 行为。"""
    monkeypatch.setenv("API_AUTH_TOKEN", "unit-token")
    reload_config()
    try:
        monkeypatch.setattr(api_main, "_client_ip", lambda request: "127.0.0.1", raising=True)
        assert client.get("/api/admin/stats").status_code == 200
        # 局域网来源则仍被拒
        monkeypatch.setattr(api_main, "_client_ip", lambda request: "192.168.1.50", raising=True)
        assert client.get("/api/admin/stats").status_code == 401
    finally:
        monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
        reload_config()


def test_options_preflight_bypass(client, monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "unit-token")
    reload_config()
    try:
        resp = client.options("/api/admin/stats", headers={"Origin": "http://localhost:5559", "Access-Control-Request-Method": "GET"})
        # 最小 app 未挂 CORS，预检最终为 405；关键验收点：不因缺 token 而 401（中间件已放行预检）
        assert resp.status_code != 401
    finally:
        monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
        reload_config()


def test_token_empty_no_auth_matches_current_behavior(client):
    import app.config as cfg_mod

    cfg_mod._cached_config = None  # 强制重新加载（默认 .env 无 token 时行为不变）
    reload_config()
    token = api_main.get_config().api_auth_token
    if token:
        pytest.skip("本机 .env 已配置 API_AUTH_TOKEN，跳过 open-mode 用例")
    assert client.get("/api/admin/stats").status_code == 200


def test_public_config_never_leaks_token(client, monkeypatch):
    monkeypatch.setenv("API_AUTH_TOKEN", "unit-token")
    reload_config()
    try:
        pub = api_main.get_config().public_dict()
        assert "api_auth_token" not in pub
        assert pub["auth_enabled"] is True
    finally:
        monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
        reload_config()


# ---------------------------------------------------------------------------
# pop_env 凭证写入加固
# ---------------------------------------------------------------------------

@pytest.fixture()
def fake_env_file(monkeypatch, tmp_path):
    path = tmp_path / "test.env"
    path.write_text("")
    monkeypatch.setattr(pop_env, "_ENV_PATH", path, raising=True)
    yield path


def _cleanup_env(key):
    os.environ.pop(key, None)


def test_pop_env_rejects_newline_injection(fake_env_file, monkeypatch):
    result = pop_env.apply_pop_env_updates({"SERPER_API_KEY": "abc\nMALICIOUS_KEY=1"})
    assert result["rejected"] == ["SERPER_API_KEY"]
    assert "MALICIOUS_KEY" not in fake_env_file.read_text(encoding="utf-8")
    _cleanup_env("SERPER_API_KEY")


def test_pop_env_applies_whitelisted_key(fake_env_file):
    result = pop_env.apply_pop_env_updates({"SERPER_API_KEY": "sk_test_123"})
    assert result["applied"] == ["SERPER_API_KEY"]
    # 断言写入虚路径文件（os.environ 会被真实 .env 的 reload_config 覆盖，不作断言面）
    content = fake_env_file.read_text(encoding="utf-8")
    assert "sk_test_123" in content
    _cleanup_env("SERPER_API_KEY")


def test_pop_env_does_not_return_plain_text(fake_env_file):
    pop_env.apply_pop_env_updates({"SERPER_API_KEY": "sk_secret_value"})
    fields = pop_env.get_pop_env_form()["fields"]["SERPER_API_KEY"]
    assert fields["set"] is True
    assert fields["hint"].startswith("••••")
    assert "sk_secret_value" not in fields["hint"]
    _cleanup_env("SERPER_API_KEY")


def test_pop_env_rejects_unknown_key(fake_env_file):
    result = pop_env.apply_pop_env_updates({"NOT_ALLOWED_KEY": "x"})
    assert result["skipped"] == ["NOT_ALLOWED_KEY"]


def test_pop_env_masks_placeholder_as_skip(fake_env_file):
    result = pop_env.apply_pop_env_updates({"YOUTUBE_API_KEY": "••••abcd"})
    assert result["skipped"] == ["YOUTUBE_API_KEY"]
    _cleanup_env("YOUTUBE_API_KEY")


def test_pop_env_accepts_connector_credentials(fake_env_file):
    updates = {
        "CONNECTOR_AMAZON_ENABLED": "true",
        "AMAZON_PAAPI_ACCESS_KEY": "AKIA_TEST",
        "AMAZON_PAAPI_SECRET_KEY": "secret_test",
        "AMAZON_PARTNER_TAG": "tag-20",
        "AMAZON_PAAPI_HOST": "webservices.amazon.com",
        "AMAZON_PAAPI_REGION": "us-east-1",
        "EBAY_CLIENT_ID": "client_test",
        "EBAY_CLIENT_SECRET": "ebay_secret_test",
        "EBAY_MARKETPLACE_ID": "EBAY_US",
    }
    result = pop_env.apply_pop_env_updates(updates)
    assert set(result["applied"]) == set(updates)
    content = fake_env_file.read_text(encoding="utf-8")
    for key, value in updates.items():
        assert f"{key}={value}" in content
    for key in updates:
        _cleanup_env(key)


def test_pop_env_form_includes_connector_credentials():
    fields = pop_env.get_pop_env_form()["fields"]
    assert "AMAZON_PAAPI_ACCESS_KEY" in fields
    assert "AMAZON_PAAPI_SECRET_KEY" in fields
    assert "EBAY_CLIENT_ID" in fields
    assert "EBAY_CLIENT_SECRET" in fields
    assert "CONNECTOR_AMAZON_ENABLED" in fields
