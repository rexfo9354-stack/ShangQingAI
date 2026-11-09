/**
 * 本地 Agent 页面 ↔ 扩展通信桥（127.0.0.1:5559）
 * 供 mvp-demo 采集器页触发 ATC 采集等扩展能力
 */
(function agentBridge() {
  if (window.__radarAgentBridge) return;
  window.__radarAgentBridge = true;

  const INVALID_CTX = /extension context invalidated/i;

  function markBridgeReady() {
    try {
      document.documentElement.setAttribute('data-radar-bridge', '1');
      document.documentElement.removeAttribute('data-radar-bridge-stale');
    } catch (_) {}
  }

  function markBridgeStale(reason) {
    window.__radarAgentBridgeStale = true;
    try {
      document.documentElement.removeAttribute('data-radar-bridge');
      document.documentElement.setAttribute('data-radar-bridge-stale', '1');
    } catch (_) {}
    window.postMessage({
      source: 'competitor-radar-extension',
      type: 'bridge-stale',
      reason: reason || 'extension_context_invalidated'
    }, '*');
  }

  function isContextValid() {
    try {
      return !!(typeof chrome !== 'undefined' && chrome.runtime && chrome.runtime.id);
    } catch (_) {
      return false;
    }
  }

  function isInvalidContextError(err) {
    const msg = err?.message || String(err || '');
    return INVALID_CTX.test(msg);
  }

  markBridgeReady();

  function reply(requestId, response) {
    if (!requestId) return;
    window.postMessage({
      source: 'competitor-radar-extension',
      requestId,
      response
    }, '*');
  }

  function notifyBridgeReady() {
    markBridgeReady();
    window.postMessage({ source: 'competitor-radar-extension', type: 'bridge-ready' }, '*');
  }

  /** MV3 Service Worker 休眠时首次 sendMessage 可能失败，自动重试；上下文失效时不重试 */
  function sendToBackground(payload, requestId, retriesLeft, onDone) {
    if (window.__radarAgentBridgeStale || !isContextValid()) {
      markBridgeStale('extension_context_invalidated');
      const staleErr = { message: 'Extension context invalidated.' };
      if (requestId) reply(requestId, { ok: false, error: staleErr.message, stale: true });
      onDone?.(null, staleErr);
      return;
    }

    let finished = false;
    const finish = (response, err) => {
      if (finished) return;
      finished = true;
      if (requestId) {
        if (err) reply(requestId, { ok: false, error: err.message || 'extension_error', stale: isInvalidContextError(err) });
        else reply(requestId, response ?? { ok: false, error: 'empty_response' });
      }
      onDone?.(response, err);
    };

    try {
      chrome.runtime.sendMessage(payload || {}, (response) => {
        const err = chrome.runtime.lastError;
        if (err) {
          if (isInvalidContextError(err)) {
            markBridgeStale(err.message);
            finish(null, err);
            return;
          }
          if (retriesLeft > 0) {
            setTimeout(() => sendToBackground(payload, requestId, retriesLeft - 1, onDone), 280);
            finished = true;
            return;
          }
          finish(null, err);
          return;
        }
        finish(response, null);
      });
    } catch (err) {
      if (isInvalidContextError(err)) markBridgeStale(err.message);
      finish(null, err);
    }
  }

  window.addEventListener('message', (ev) => {
    if (ev.source !== window) return;
    const data = ev.data;
    if (!data || data.source !== 'competitor-radar-demo') return;
    sendToBackground(data.payload, data.requestId, 4);
  });

  chrome.runtime.onMessage.addListener((msg) => {
    if (!msg || msg.type !== 'agent-data-changed') return;
    window.postMessage({
      source: 'competitor-radar-extension',
      type: 'agent-data-changed',
      detail: msg
    }, '*');
  });

  /* 打开 demo 页时唤醒 Service Worker；仅 ping 成功才广播 bridge-ready */
  sendToBackground({ type: 'ping-agent-heartbeat' }, null, 2);
  sendToBackground({ type: 'ping-bridge' }, null, 4, (resp, err) => {
    if (!err && resp?.ok) notifyBridgeReady();
  });
})();
