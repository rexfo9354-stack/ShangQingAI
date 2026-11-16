"""集成层 HTTP 客户端（⑤ 工程债）：请求级重试 + 按 host 熔断。

- 429/5xx 重试后成功、404 不重试、重试耗尽如实抛出；
- 网络异常重试后恢复；
- 连续失败达阈值 → 熔断打开（快速失败）→ 冷却后半开试探成功即复位；
- 成功清零失败计数；
- 对调用方透明（http_client() 用法不变，CircuitOpenError 是 TransportError 子类）。
"""

import httpx
import pytest

from app.integrations._http import CircuitOpenError, RetryTransport, _Breaker


class _FakeInner(httpx.BaseTransport):
    """按脚本依次返回响应/抛异常的假底层传输。"""

    def __init__(self, script):
        self.script = list(script)
        self.calls = 0

    def handle_request(self, request):
        self.calls += 1
        action = self.script.pop(0) if self.script else (200, {})
        if isinstance(action, Exception):
            raise action
        status, headers = action
        return httpx.Response(
            status, headers=headers, request=request, content=b"{}"
        )


def _client(inner, **kw):
    kw.setdefault("breakers", {})  # 每个测试独立的熔断状态，互不污染
    transport = RetryTransport(backoff=0.0, inner=inner, **kw)
    return httpx.Client(transport=transport, base_url="http://example.test")


def _get(client, path="/x"):
    with client as c:
        return c.get(path)


# ---- 重试 ----


def test_429_retries_then_success():
    inner = _FakeInner([(429, {}), (429, {}), (200, {})])
    resp = _get(_client(inner))
    assert resp.status_code == 200
    assert inner.calls == 3


def test_404_not_retried():
    inner = _FakeInner([(404, {})])
    resp = _get(_client(inner))
    assert resp.status_code == 404
    assert inner.calls == 1


def test_retry_exhausted_raises():
    inner = _FakeInner([(503, {}), (503, {}), (503, {})])
    with _client(inner, retries=2) as c:
        resp = c.get("/x")
    with pytest.raises(httpx.HTTPStatusError):
        resp.raise_for_status()
    assert inner.calls == 3  # 1 次首发 + 2 次重试


def test_network_error_recovers():
    inner = _FakeInner([httpx.ConnectError("boom"), (200, {})])
    resp = _get(_client(inner))
    assert resp.status_code == 200
    assert inner.calls == 2


def test_network_error_exhausted_raises():
    inner = _FakeInner([httpx.ConnectError("a"), httpx.ConnectError("b")])
    with pytest.raises(httpx.ConnectError):
        _get(_client(inner, retries=1))
    assert inner.calls == 2


def test_retry_after_header_respected_zero_backoff():
    # Retry-After: 0 → 立即重试（不 sleep），验证头被解析
    inner = _FakeInner([(429, {"retry-after": "0"}), (200, {})])
    resp = _get(_client(inner))
    assert resp.status_code == 200
    assert inner.calls == 2


# ---- 熔断 ----


def _open_breaker(breaker):
    """把断路器推到 open 状态。"""
    breaker.failures = breaker.threshold
    import time

    breaker.open_until = time.monotonic() + 999


def test_breaker_opens_after_threshold():
    breakers: dict[str, _Breaker] = {}
    inner = _FakeInner([(503, {})] * 3)  # 重试耗尽 → failure
    client = _client(inner, retries=0, threshold=2, cooldown=60, breakers=breakers)
    with client as c:
        with pytest.raises(httpx.HTTPStatusError):
            c.get("/x").raise_for_status()   # failure 1
        with pytest.raises(httpx.HTTPStatusError):
            c.get("/x").raise_for_status()   # failure 2 → open
        assert breakers["example.test"].open_until > 0
        # open 期间快速失败：底层不再被调用
        with pytest.raises(CircuitOpenError):
            c.get("/x")
    assert inner.calls == 2


def test_breaker_open_is_transport_error_subclass():
    # 调用方既有 except httpx.HTTPError 分支无需改动
    assert issubclass(CircuitOpenError, httpx.TransportError)
    assert issubclass(CircuitOpenError, httpx.HTTPError)


def test_half_open_probe_success_closes():
    breakers: dict[str, _Breaker] = {}
    breaker = _Breaker(threshold=2, cooldown=60)
    breakers["example.test"] = breaker
    _open_breaker(breaker)

    # 冷却过期 → 半开放行一个试探
    import time

    breaker.open_until = time.monotonic() - 0.01
    inner = _FakeInner([(200, {})])
    client = _client(inner, threshold=2, cooldown=60, breakers=breakers)
    with client as c:
        resp = c.get("/x")
    assert resp.status_code == 200
    assert breaker.failures == 0 and breaker.open_until == 0.0
    assert breaker._probing is False


def test_half_open_probe_failure_reopens():
    breakers: dict[str, _Breaker] = {}
    breaker = _Breaker(threshold=2, cooldown=60)
    breakers["example.test"] = breaker
    _open_breaker(breaker)
    import time

    breaker.open_until = time.monotonic() - 0.01  # 进入半开
    inner = _FakeInner([(503, {})])
    client = _client(inner, retries=0, threshold=2, cooldown=60, breakers=breakers)
    with client as c:
        with pytest.raises(httpx.HTTPStatusError):
            c.get("/x").raise_for_status()  # 试探失败（503）
        with pytest.raises(CircuitOpenError):
            c.get("/x")  # 立即重新 open（cooldown 60s）
    assert breaker.open_until > time.monotonic()


def test_success_resets_failures():
    breakers: dict[str, _Breaker] = {}
    breaker = _Breaker(threshold=3, cooldown=60)
    breakers["example.test"] = breaker
    breaker.failures = 2  # 差一次就熔断
    inner = _FakeInner([(200, {})])
    client = _client(inner, threshold=3, cooldown=60, breakers=breakers)
    with client as c:
        c.get("/x")
    assert breaker.failures == 0 and breaker.open_until == 0.0
    assert breaker._probing is False


def test_breaker_is_per_host():
    breakers: dict[str, _Breaker] = {}
    breaker = _Breaker(threshold=1, cooldown=60)
    breakers["example.test"] = breaker
    _open_breaker(breaker)
    # 另一个 host 不受影响
    inner = _FakeInner([(200, {})])
    client = _client(inner, threshold=1, cooldown=60, breakers=breakers)
    with client as c:
        resp = c.get("http://other.test/x")
    assert resp.status_code == 200
    assert "other.test" in breakers and breakers["other.test"].failures == 0
