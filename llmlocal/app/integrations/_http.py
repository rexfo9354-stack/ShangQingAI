"""集成层 HTTP 客户端：连接 + 请求级重试 + 按 host 熔断（⑤ 工程债）。

对调用方完全透明，用法不变：

    with http_client() as client:
        resp = client.get(...)

- 重试：网络异常与 429/5xx 指数退避重试（尊重 Retry-After，单次上限 30s）；
- 熔断：同一 host 连续失败达阈值 → open（快速失败 cooldown 秒）→ 冷却后
  放行一个试探请求（半开），成功即复位；
- 熔断打开抛 CircuitOpenError（httpx.TransportError 子类），调用方既有的
  `except httpx.HTTPError` 分支无需改动。
"""

from __future__ import annotations

import logging
import os
import threading
import time

import httpx

from app.config import get_config

log = logging.getLogger(__name__)

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


RETRIES = _env_int("HTTP_MAX_RETRIES", 2)
BACKOFF = _env_float("HTTP_RETRY_BACKOFF_SECONDS", 0.5)
BREAKER_THRESHOLD = _env_int("HTTP_BREAKER_THRESHOLD", 5)
BREAKER_COOLDOWN = _env_float("HTTP_BREAKER_COOLDOWN_SECONDS", 30.0)
MAX_DELAY = 30.0


class CircuitOpenError(httpx.TransportError):
    """熔断打开期间的快速失败。"""


class _Breaker:
    """连续失败熔断：threshold 次连续失败 → open(cooldown) → 半开放行一个试探。"""

    def __init__(self, threshold: int, cooldown: float):
        self.threshold = max(1, int(threshold))
        self.cooldown = max(0.1, float(cooldown))
        self.failures = 0
        self.open_until = 0.0
        self._probing = False

    def before(self) -> None:
        now = time.monotonic()
        if self.open_until and now < self.open_until:
            raise CircuitOpenError(
                f"熔断打开：连续失败 {self.failures} 次，{self.open_until - now:.0f}s 后重试"
            )
        if self.open_until and now >= self.open_until:
            if self._probing:
                raise CircuitOpenError("熔断半开：等待试探请求结果")
            self._probing = True  # 冷却过期，放行唯一试探

    def success(self) -> None:
        self.failures = 0
        self.open_until = 0.0
        self._probing = False

    def failure(self) -> None:
        self.failures += 1
        self._probing = False
        if self.failures >= self.threshold:
            self.open_until = time.monotonic() + self.cooldown


_BREAKERS: dict[str, _Breaker] = {}
_BREAKERS_LOCK = threading.Lock()


def _breaker_for(host: str, *, threshold: int | None = None, cooldown: float | None = None) -> _Breaker:
    with _BREAKERS_LOCK:
        breaker = _BREAKERS.get(host)
        if breaker is None:
            breaker = _Breaker(
                BREAKER_THRESHOLD if threshold is None else threshold,
                BREAKER_COOLDOWN if cooldown is None else cooldown,
            )
            _BREAKERS[host] = breaker
        return breaker


class RetryTransport(httpx.BaseTransport):
    """包装底层传输：请求级重试 + 按 host 熔断；inner 可注入（测试）。"""

    def __init__(
        self,
        *,
        retries: int = RETRIES,
        backoff: float = BACKOFF,
        threshold: int | None = None,
        cooldown: float | None = None,
        inner: httpx.BaseTransport | None = None,
        breakers: dict[str, _Breaker] | None = None,
    ):
        self._retries = max(0, int(retries))
        self._backoff = max(0.0, float(backoff))
        self._threshold = threshold
        self._cooldown = cooldown
        self._inner = inner or httpx.HTTPTransport()
        self._breakers = breakers  # None → 全局按 host 共享

    def _breaker(self, host: str) -> _Breaker:
        if self._breakers is not None:
            b = self._breakers.get(host)
            if b is None:
                b = _Breaker(
                    BREAKER_THRESHOLD if self._threshold is None else self._threshold,
                    BREAKER_COOLDOWN if self._cooldown is None else self._cooldown,
                )
                self._breakers[host] = b
            return b
        return _breaker_for(host, threshold=self._threshold, cooldown=self._cooldown)

    @staticmethod
    def _retry_after(resp: httpx.Response) -> float | None:
        raw = resp.headers.get("retry-after")
        try:
            return float(raw) if raw is not None else None
        except ValueError:
            return None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        breaker = self._breaker(request.url.host)
        breaker.before()
        attempt = 0
        while True:
            try:
                resp = self._inner.handle_request(request)
            except Exception:
                if attempt >= self._retries:
                    breaker.failure()
                    raise
                attempt += 1
                time.sleep(min(self._backoff * (2 ** (attempt - 1)), MAX_DELAY))
                continue

            retryable = resp.status_code in _RETRYABLE_STATUS
            if retryable and attempt < self._retries:
                delay = self._retry_after(resp) or (self._backoff * (2 ** attempt))
                attempt += 1
                time.sleep(min(max(delay, 0.0), MAX_DELAY))
                continue
            if retryable:
                breaker.failure()  # 重试耗尽仍失败
            else:
                breaker.success()
            return resp


def http_client(timeout: float | None = None) -> httpx.Client:
    cfg = get_config()
    return httpx.Client(
        timeout=timeout or cfg.crawler_timeout,
        follow_redirects=True,
        transport=RetryTransport(),
    )
