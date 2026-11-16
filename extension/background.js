/* 商擎 AI · Service Worker（MV3） */
importScripts('domain-lookup.js');

const MENUS = [
  { id: 'radar-save-page', title: '收藏此页面到商擎 AI', contexts: ['page', 'link'] },
  { id: 'radar-save-selection', title: '把选中文字存入商擎 AI', contexts: ['selection'] },
  { id: 'radar-save-image', title: '把这张图片存入商擎 AI', contexts: ['image'] }
];

/** 最近一次有效的 http(s) 商品页标签，Side Panel 打开时 active 可能是 chrome:// */
let lastValidTabId = null;

function isValidContentUrl(url) {
  return typeof url === 'string' && (url.startsWith('http://') || url.startsWith('https://'));
}

function isValidContentTab(tab) {
  return tab?.id != null && isValidContentUrl(tab.url);
}

function isProductPageUrl(url) {
  if (!url || !isValidContentUrl(url)) return false;
  if (/\/products?\//i.test(url)) return true;
  if (/\/\d{5,}\.html(?:\?|$)/i.test(url)) return true;
  if (/\/(special-editions|collections)\/[^/]+\/[^/]+\/\d+/i.test(url)) return true;
  return false;
}

function detectPlatform(url) {
  if (/amazon\./i.test(url)) return 'Amazon';
  if (/1688\.com/i.test(url)) return '1688';
  if (/aliexpress/i.test(url)) return 'AliExpress';
  if (/temu\.com/i.test(url)) return 'Temu';
  if (/mvmt\.com|demandware/i.test(url)) return 'SFCC';
  if (/myshopify|shopify/i.test(url)) return 'Shopify';
  if (/\/products?\//i.test(url)) return 'Shopify';
  return 'Other';
}

function rememberValidTab(tab) {
  if (isValidContentTab(tab)) lastValidTabId = tab.id;
}

function normalizeProductUrlKey(url) {
  try {
    const u = new URL(url);
    return `${u.hostname.replace(/^www\./, '')}${u.pathname.replace(/\/$/, '')}`.toLowerCase();
  } catch (_) {
    return String(url || '').toLowerCase();
  }
}

async function findTabForProductUrl(productUrl) {
  if (!productUrl) return null;
  const key = normalizeProductUrlKey(productUrl);
  const tabs = await chrome.tabs.query({});
  for (const tab of tabs) {
    if (!tab.id || !tab.url || !isValidContentTab(tab)) continue;
    if (normalizeProductUrlKey(tab.url) === key) return tab;
  }
  const [active] = await chrome.tabs.query({ active: true, currentWindow: true });
  return active?.id && isValidContentTab(active) ? active : null;
}

async function harvestReviewsOnTab(tabId, maxPages = 25) {
  if (!tabId) return { ok: false, error: 'no_tab' };
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      func: (n) => { window.__harvestReviewMaxPages = n; },
      args: [maxPages]
    });
    const results = await chrome.scripting.executeScript({
      target: { tabId },
      files: ['content/harvest-reviews.js']
    });
    const result = results?.[0]?.result;
    if (result && typeof result.then === 'function') {
      return await result;
    }
    return result || { ok: false, error: 'empty_result' };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

async function extractProductFromTab(tabId) {
  try {
    const timeout = new Promise(resolve => setTimeout(() => resolve(null), 12000));
    const run = chrome.scripting.executeScript({
      target: { tabId },
      files: ['content/extract-product.js']
    }).then(r => r?.[0]?.result || null).catch(() => null);
    return await Promise.race([run, timeout]);
  } catch (_) {
    return null;
  }
}

function isAtcUrl(url) {
  return typeof url === 'string' && /adstransparency\.google\.com/i.test(url);
}

const AGENT_BRIDGE_PORTS = ['5559', '8000'];

function isAgentBridgeUrl(url) {
  if (!url || !isValidContentUrl(url)) return false;
  try {
    const u = new URL(url);
    const local = u.hostname === '127.0.0.1' || u.hostname === 'localhost';
    return local && AGENT_BRIDGE_PORTS.includes(u.port);
  } catch (_) {
    return false;
  }
}

function isAgentDemoUrl(url) {
  if (!isAgentBridgeUrl(url)) return false;
  try {
    return /mvp-demo\.html/i.test(new URL(url).pathname);
  } catch (_) {
    return false;
  }
}

async function prepareAtcTab(tabId, options = {}) {
  try {
    const maxScrolls = options.maxScrolls ?? 40;
    const timeoutMs = Math.min(120000, 15000 + maxScrolls * 900);
    const timeout = new Promise(resolve => setTimeout(() => resolve({ ok: false, error: 'prepare_timeout' }), timeoutMs));
    if (options && Object.keys(options).length) {
      await chrome.scripting.executeScript({
        target: { tabId },
        func: (opts) => { window.__atcPrepareOpts = opts; },
        args: [options]
      }).catch(() => {});
    }
    const run = chrome.scripting.executeScript({
      target: { tabId },
      files: ['content/prepare-atc-page.js']
    }).then(r => r?.[0]?.result || { ok: false, error: 'prepare_empty' }).catch(err => ({
      ok: false, error: String(err)
    }));
    return await Promise.race([run, timeout]);
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

async function prepareExtractAtcTab(tabId, options = {}) {
  let prepared = await prepareAtcTab(tabId, options);
  let data = await extractAtcFromTab(tabId);
  const hint = parseInt(String(prepared?.adCountHint || prepared?.expectedAds || '').replace(/,/g, ''), 10) || 0;
  const got = data?.records?.length || prepared?.creativeLinks || 0;

  if (hint > got && got <= 8 && hint > 4) {
    prepared = await prepareAtcTab(tabId, {
      maxScrolls: Math.min(100, Math.max(50, Math.ceil(hint / 2))),
      scrollDelay: 550,
      targetCreatives: hint,
      aggressive: true
    });
    const data2 = await extractAtcFromTab(tabId);
    if ((data2?.records?.length || 0) > got) data = data2;
  } else if (got <= 4 && !hint) {
    prepared = await prepareAtcTab(tabId, { maxScrolls: 50, aggressive: true });
    const data2 = await extractAtcFromTab(tabId);
    if ((data2?.records?.length || 0) > got) data = data2;
  }

  if (data?.ok) data.prepare = prepared;
  return { prepared, data };
}

async function extractAtcFromTab(tabId) {
  try {
    const timeout = new Promise(resolve => setTimeout(() => resolve({ ok: false, error: 'timeout', records: [] }), 8000));
    const run = chrome.scripting.executeScript({
      target: { tabId },
      files: ['content/extract-atc-ads.js']
    }).then(r => r?.[0]?.result || { ok: false, error: 'empty', records: [] }).catch(err => ({
      ok: false, error: String(err), records: []
    }));
    return await Promise.race([run, timeout]);
  } catch (err) {
    return { ok: false, error: String(err), records: [] };
  }
}

function buildAtcRpcOpts(domain, region, platform, dateOpts = {}, extra = {}) {
  const startDate = dateOpts.startDate || dateOpts.start || '';
  const endDate = dateOpts.endDate || dateOpts.end || '';
  return {
    domain: String(domain || '').trim().toLowerCase().replace(/^www\./, ''),
    region: String(region || 'US').trim().toUpperCase(),
    platform: String(platform || '').trim().toUpperCase(),
    startDate,
    endDate,
    format: String(dateOpts.format || extra.format || '').trim().toUpperCase(),
    maxPages: extra.maxPages || 25,
    maxRecords: extra.maxRecords || 800,
    maxAdvertisers: extra.maxAdvertisers || 15,
    pageDelay: extra.pageDelay || 420
  };
}

async function extractAtcRpcFromTab(tabId, options = {}) {
  try {
    if (options && Object.keys(options).length) {
      await chrome.scripting.executeScript({
        target: { tabId },
        func: (opts) => { window.__atcRpcOpts = opts; },
        args: [options]
      }).catch(() => {});
    }
    const timeoutMs = Math.min(
      Math.max((options.maxPages || 25) * (options.pageDelay || 420) + 20000, 45000),
      180000
    );
    const timeout = new Promise(resolve => setTimeout(
      () => resolve({ ok: false, error: 'timeout', records: [], mode: 'rpc' }),
      timeoutMs
    ));
    const run = chrome.scripting.executeScript({
      target: { tabId },
      files: ['content/extract-atc-rpc.js']
    }).then(r => r?.[0]?.result || { ok: false, error: 'empty', records: [], mode: 'rpc' }).catch(err => ({
      ok: false, error: String(err), records: [], mode: 'rpc'
    }));
    return await Promise.race([run, timeout]);
  } catch (err) {
    return { ok: false, error: String(err), records: [], mode: 'rpc' };
  }
}

async function waitForAtcContent(tabId, minCreatives = 1, timeoutMs = 35000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const run = await chrome.scripting.executeScript({
        target: { tabId },
        func: () => ({
          creatives: document.querySelectorAll('a[href*="/creative/"]').length,
          reports: document.querySelectorAll('[class*="tfaaReport"]').length,
          state: document.readyState
        })
      });
      const snap = run?.[0]?.result;
      if (snap && (snap.creatives >= minCreatives || snap.reports >= 1)) return snap;
    } catch (_) {}
    await sleep(600);
  }
  return null;
}

async function extractAtcWithFallback(tabId, rpcOpts, domOpts = {}) {
  let rpc = await extractAtcRpcFromTab(tabId, rpcOpts);
  if (rpc?.records?.length) return rpc;

  if (!domOpts.strictFilters && !rpc?.records?.length && (rpcOpts.format || rpcOpts.startDate || rpcOpts.endDate)) {
    const relaxed = { ...rpcOpts, format: '', startDate: '', endDate: '' };
    const rpc2 = await extractAtcRpcFromTab(tabId, relaxed);
    if (rpc2?.records?.length) {
      return { ...rpc2, relaxedFilters: true, rpcError: rpc?.error || null };
    }
    rpc = rpc2?.records?.length ? rpc2 : rpc;
  }

  for (const pass of [
    { maxScrolls: domOpts.maxScrolls || 40, aggressive: !!domOpts.aggressive },
    { maxScrolls: 60, aggressive: true }
  ]) {
    const { prepared, data: domData } = await prepareExtractAtcTab(tabId, pass);
    if (domData?.records?.length) {
      return {
        ...domData,
        mode: 'dom',
        fallbackFrom: 'rpc',
        rpcError: rpc?.error || null,
        prepare: prepared
      };
    }
  }
  return rpc?.records?.length ? rpc : (rpc || { ok: false, records: [], error: 'no_records', mode: 'dom' });
}

function finalizeAtcCapture(data, imported, meta = {}) {
  const useRpc = meta.useRpc !== false;
  if (!data?.records?.length) {
    return {
      ok: false,
      error: data?.error || 'no_records',
      hint: useRpc
        ? '页面可见广告但程序未解析到（可能 Angular 未渲染完或筛选过严）。Side Panel 可再试，或取消 IMAGE 日期筛选'
        : '请在 ATC 页滚动加载后，于 Side Panel 再次采集，或切换 EEA 国家视图',
      extract: data,
      extractMethod: data?.mode || 'unknown',
      ...meta
    };
  }
  if (!imported?.ok) {
    const detail = imported.detail ? String(imported.detail).slice(0, 120) : '';
    return {
      ok: false,
      error: imported.error || 'import_failed',
      hint: `已解析 ${data.records.length} 条，Agent 入库失败：${imported.error || '未知'}${detail ? ' · ' + detail : ''}。请确认 start.bat @ 5559 已重启`,
      extract: data,
      extractMethod: data.mode || 'unknown',
      import: imported,
      count: data.records.length,
      ...meta
    };
  }
  return {
    ok: true,
    extract: data,
    extractMethod: data.mode || (useRpc ? 'rpc' : 'dom'),
    import: imported,
    added: imported.added,
    updated: imported.updated,
    advertisersAdded: imported.advertisers?.added ?? 0,
    advertisersUpdated: imported.advertisers?.updated ?? 0,
    count: data.records.length,
    ...meta
  };
}

function advertisersFromRecords(records, defaultDomain = '') {
  const map = new Map();
  for (const r of records || []) {
    const id = r.advertiser_id || r.meta?.advertiserId || '';
    const name = String(r.advertiser || '').trim() || id;
    if (!id && !name) continue;
    const key = id || name.toLowerCase();
    if (map.has(key)) continue;
    map.set(key, {
      id,
      name,
      domain: r.domain || defaultDomain || '',
      region: r.country || r.region || ''
    });
  }
  return [...map.values()];
}

function mergeAdvertiserLists(...lists) {
  const map = new Map();
  for (const list of lists) {
    for (const a of list || []) {
      const id = a.id || a.advertiser_id || a.advertiserId || '';
      const name = String(a.name || a.advertiser || '').trim() || id;
      const key = id || name.toLowerCase();
      if (!key) continue;
      const prev = map.get(key) || {};
      map.set(key, {
        id: id || prev.id || '',
        name: name || prev.name || '',
        domain: a.domain || prev.domain || '',
        region: a.region || a.country || prev.region || ''
      });
    }
  }
  return [...map.values()];
}

async function importAdsToAgent(records, { advertisers = [], defaultDomain = '' } = {}) {
  const deduped = dedupeAtcRecords(records);
  records = deduped.records;
  if (!Array.isArray(records) || !records.length) {
    return { ok: false, error: 'no_records', deduped: deduped.deduped };
  }
  const mergedAdvertisers = mergeAdvertiserLists(
    advertisers,
    advertisersFromRecords(records, defaultDomain)
  );
  try {
    const resp = await fetch(`${LOCAL_AGENT}/api/ads`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        records,
        advertisers: mergedAdvertisers,
        default_domain: defaultDomain || undefined
      })
    });
    if (!resp.ok) {
      const text = await resp.text().catch(() => '');
      let detail = text.slice(0, 200);
      try {
        const j = JSON.parse(text);
        detail = j.detail ? String(j.detail) : detail;
      } catch (_) {}
      return { ok: false, error: `HTTP ${resp.status}`, detail };
    }
    const data = await resp.json();
    return { ok: true, ...data, client_deduped: deduped.deduped };
  } catch (err) {
    return { ok: false, error: String(err), client_deduped: deduped.deduped };
  }
}

async function syncCategoriesToAgent(categories) {
  if (!Array.isArray(categories)) {
    return { ok: false, error: 'no_categories' };
  }
  try {
    const resp = await fetch(`${LOCAL_AGENT}/api/extension/categories`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ categories })
    });
    if (!resp.ok) {
      const text = await resp.text().catch(() => '');
      return { ok: false, error: `HTTP ${resp.status}`, detail: text.slice(0, 200) };
    }
    const data = await resp.json();
    notifyAgentDemoPages({ source: 'extension', action: 'categories' }).catch(() => {});
    return { ok: true, ...data };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

async function fetchCategoriesFromAgent() {
  try {
    const resp = await fetch(`${LOCAL_AGENT}/api/extension/categories`);
    if (!resp.ok) {
      return { ok: false, error: `HTTP ${resp.status}` };
    }
    const data = await resp.json();
    return { ok: true, categories: data.categories || [] };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

async function importCapturesToAgent(records) {
  if (!Array.isArray(records) || !records.length) {
    return { ok: false, error: 'no_records' };
  }
  try {
    const resp = await fetch(`${LOCAL_AGENT}/api/products/import`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ records })
    });
    if (!resp.ok) {
      const text = await resp.text().catch(() => '');
      let detail = text.slice(0, 200);
      try {
        const j = JSON.parse(text);
        detail = j.detail ? String(j.detail) : detail;
      } catch (_) {}
      return { ok: false, error: `HTTP ${resp.status}`, detail };
    }
    const data = await resp.json();
    if (data?.ok !== false) {
      notifyAgentDemoPages({ source: 'extension', action: 'import' }).catch(() => {});
    }
    return { ok: true, ...data };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

const CAPTURE_STORAGE_KEY = 'competitor-radar-mvp-v1';

async function deleteCapturesFromAgent(captureIds, { allExtension = false } = {}) {
  try {
    const resp = await fetch(`${LOCAL_AGENT}/api/products/import/delete`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        capture_ids: Array.isArray(captureIds) ? captureIds : [],
        all_extension: !!allExtension
      })
    });
    if (!resp.ok) {
      const text = await resp.text().catch(() => '');
      return { ok: false, error: `HTTP ${resp.status}`, detail: text.slice(0, 200) };
    }
    const data = await resp.json();
    if (data?.ok !== false) {
      notifyAgentDemoPages({ source: 'extension', action: 'delete' }).catch(() => {});
    }
    return { ok: true, ...data };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

function rootDomainFromUrl(url) {
  try {
    const h = new URL(url).hostname.toLowerCase();
    return h.startsWith('www.') ? h.slice(4) : h;
  } catch (_) {
    return '';
  }
}

function captureUrlKey(url) {
  if (!url) return '';
  try {
    const u = new URL(String(url).startsWith('http') ? url : `https://${url}`);
    return `${u.origin}${u.pathname}`.replace(/\/$/, '').toLowerCase();
  } catch (_) {
    return String(url).trim().toLowerCase();
  }
}

async function removeFromLocalStore({ captureIds = [], domains = [], urls = [] } = {}) {
  const ids = new Set((Array.isArray(captureIds) ? captureIds : []).map(String).filter(Boolean));
  const urlSet = new Set((Array.isArray(urls) ? urls : []).map(String).filter(Boolean));
  const domainSet = new Set(
    (Array.isArray(domains) ? domains : [])
      .map(d => String(d || '').toLowerCase().replace(/^www\./, ''))
      .filter(Boolean)
  );
  if (!ids.size && !urlSet.size && !domainSet.size) return { ok: true, removed: 0, monitoredRemoved: 0 };
  try {
    const data = await chrome.storage.local.get(CAPTURE_STORAGE_KEY);
    const raw = data[CAPTURE_STORAGE_KEY];
    if (!raw) return { ok: true, removed: 0, monitoredRemoved: 0 };
    const store = typeof raw === 'string' ? JSON.parse(raw) : raw;
    const before = (store.captures || []).length;
    const monitoredBefore = (store.monitored || []).length;
    (store.captures || []).forEach(c => {
      if (ids.has(String(c.id)) && c.url) urlSet.add(captureUrlKey(c.url));
    });
    const urlKeys = new Set([...urlSet].map(captureUrlKey).filter(Boolean));
    store.captures = (store.captures || []).filter(c => !ids.has(String(c.id)));
    const removed = before - store.captures.length;
    (store.archives || []).forEach(a => {
      a.captureIds = (a.captureIds || []).filter(id => !ids.has(String(id)));
    });
    store.archives = (store.archives || []).filter(a => (a.captureIds || []).length > 0);
    store.visitLogs = (store.visitLogs || []).filter(l => !ids.has(String(l.captureId)));
    store.monitored = (store.monitored || []).filter(m => {
      if (m.url && urlKeys.has(captureUrlKey(m.url))) return false;
      if (m.url && domainSet.size) {
        const d = rootDomainFromUrl(m.url);
        if (d && domainSet.has(d)) return false;
      }
      return true;
    });
    const monitoredRemoved = monitoredBefore - (store.monitored || []).length;
    await chrome.storage.local.set({ [CAPTURE_STORAGE_KEY]: JSON.stringify(store) });
    chrome.runtime.sendMessage({ type: 'store-updated-externally' }).catch(() => {});
    return { ok: true, removed, monitoredRemoved };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

async function removeCapturesFromLocalStore(captureIds) {
  return removeFromLocalStore({ captureIds });
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

function waitForTabComplete(tabId, timeoutMs = 20000) {
  return new Promise(resolve => {
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      chrome.tabs.onUpdated.removeListener(onUpdated);
      resolve();
    };
    const onUpdated = (id, info) => {
      if (id === tabId && info.status === 'complete') finish();
    };
    chrome.tabs.onUpdated.addListener(onUpdated);
    chrome.tabs.get(tabId).then(tab => {
      if (tab?.status === 'complete') finish();
    }).catch(() => finish());
    setTimeout(finish, timeoutMs);
  });
}

function buildAtcDomainUrl(domain, region, platform, dateOpts = {}) {
  const d = String(domain || '').trim().toLowerCase().replace(/^www\./, '');
  const r = String(region || 'US').trim().toUpperCase();
  const u = new URL('https://adstransparency.google.com/');
  u.searchParams.set('region', r);
  u.searchParams.set('domain', d);
  const plat = String(platform || '').trim().toUpperCase();
  if (plat) u.searchParams.set('platform', plat);
  const startDate = dateOpts.startDate || dateOpts.start;
  const endDate = dateOpts.endDate || dateOpts.end;
  if (startDate) u.searchParams.set('start-date', startDate);
  if (endDate) u.searchParams.set('end-date', endDate);
  const fmt = String(dateOpts.format || '').trim().toUpperCase();
  if (fmt) u.searchParams.set('format', fmt);
  return u.toString();
}

async function captureAtcByDomain(domain, region = 'US', platform = '', dateOpts = {}, options = {}) {
  const cleanDomain = String(domain || '').trim().toLowerCase().replace(/^www\./, '');
  if (!cleanDomain) return { ok: false, error: 'missing_domain' };
  const useRpc = options.useRpc !== false;
  const strictFilters = !!options.strictFilters;

  const targetUrl = buildAtcDomainUrl(cleanDomain, region, platform, dateOpts);
  const tabs = await chrome.tabs.query({ url: ['https://adstransparency.google.com/*'] });
  let tab = tabs.find(t => (t.url || '').includes(`domain=${cleanDomain}`));

  if (tab?.id) {
    await chrome.tabs.update(tab.id, { url: targetUrl, active: true });
    await waitForTabComplete(tab.id);
  } else {
    tab = await chrome.tabs.create({ url: targetUrl, active: true });
    await waitForTabComplete(tab.id);
  }

  await waitForAtcContent(tab.id, 1, 35000);
  await sleep(useRpc ? 800 : 2000);
  let data = { ok: false, records: [] };
  if (tab.id) {
    if (useRpc) {
      data = await extractAtcWithFallback(
        tab.id,
        buildAtcRpcOpts(cleanDomain, region, platform, dateOpts, options),
        { maxScrolls: 40, strictFilters }
      );
    } else {
      const { prepared, data: extracted } = await prepareExtractAtcTab(tab.id, { maxScrolls: 40 });
      data = extracted;
      if ((!data.records || !data.records.length)) {
        await sleep(2000);
        const retry = await prepareExtractAtcTab(tab.id, { maxScrolls: 60, aggressive: true });
        data = retry.data;
        if (retry.prepared) data.prepare = retry.prepared;
      } else if (prepared) {
        data.prepare = prepared;
      }
    }
  }
  const imported = await importAdsToAgent(data.records || [], {
    advertisers: data.advertisers || [],
    defaultDomain: cleanDomain
  });
  return finalizeAtcCapture(data, imported, {
    mode: 'single',
    domain: cleanDomain,
    region,
    platform: platform || null,
    useRpc
  });
}

async function discoverAtcAdvertisersFromTab(tabId) {
  try {
    const run = chrome.scripting.executeScript({
      target: { tabId },
      files: ['content/discover-atc-advertisers.js']
    });
    return (await run)?.[0]?.result || { ok: false, advertisers: [] };
  } catch (err) {
    return { ok: false, error: String(err), advertisers: [] };
  }
}

async function openAtcDomainTab(domain, region, platform = '', dateOpts = {}) {
  const cleanDomain = String(domain || '').trim().toLowerCase().replace(/^www\./, '');
  const targetUrl = buildAtcDomainUrl(cleanDomain, region, platform, dateOpts);
  const tabs = await chrome.tabs.query({ url: ['https://adstransparency.google.com/*'] });
  let tab = tabs.find(t => (t.url || '').includes(`domain=${cleanDomain}`));
  if (tab?.id) {
    await chrome.tabs.update(tab.id, { url: targetUrl, active: true });
    await waitForTabComplete(tab.id);
  } else {
    tab = await chrome.tabs.create({ url: targetUrl, active: true });
    await waitForTabComplete(tab.id);
  }
  await sleep(2800);
  return tab;
}

function atcRecordDedupeKey(rec) {
  const adv = String(rec?.advertiser || '').trim().toLowerCase();
  const hash = String(rec?.creative_hash || '').trim();
  if (hash) return `${adv}::h::${hash}`;
  const ext = String(rec?.external_id || '').trim();
  if (ext) {
    const base = ext.split(':')[0];
    if (base) return `${adv}::e::${base}`;
  }
  const lp = String(rec?.landing_page || '').trim().toLowerCase();
  const hl = String(rec?.headline || '').trim().toLowerCase().slice(0, 120);
  return `${adv}::f::${lp}::${hl}`;
}

function dedupeAtcRecords(records) {
  const map = new Map();
  for (const rec of records || []) {
    if (!rec || typeof rec !== 'object') continue;
    const key = atcRecordDedupeKey(rec);
    const prev = map.get(key);
    map.set(key, prev ? { ...prev, ...rec, channel: rec.channel || prev.channel, platform: rec.platform || prev.platform } : rec);
  }
  const out = [...map.values()];
  return { records: out, deduped: Math.max(0, (records?.length || 0) - out.length) };
}

function mergeAtcRecords(target, incoming, seenKeys) {
  let added = 0;
  for (const rec of incoming || []) {
    const key = atcRecordDedupeKey(rec);
    if (seenKeys.has(key)) continue;
    seenKeys.add(key);
    target.push(rec);
    added += 1;
  }
  return added;
}

async function captureAtcBatchByDomain(domain, region = 'US', options = {}) {
  const cleanDomain = String(domain || '').trim().toLowerCase().replace(/^www\./, '');
  if (!cleanDomain) return { ok: false, error: 'missing_domain' };

  const platform = String(options.platform || '').trim().toUpperCase();
  const maxAdvertisers = Math.min(Math.max(options.maxAdvertisers ?? 15, 1), 25);
  const useRpc = options.useRpc !== false;
  const strictFilters = !!options.strictFilters;
  const dateOpts = {
    startDate: options.startDate,
    endDate: options.endDate,
    format: options.format
  };
  const tab = await openAtcDomainTab(cleanDomain, region, platform, dateOpts);
  if (!tab?.id) return { ok: false, error: 'no_tab' };

  await waitForAtcContent(tab.id, 1, 35000);
  await sleep(useRpc ? 800 : 1500);

  if (useRpc) {
    const rpcOpts = buildAtcRpcOpts(cleanDomain, region, platform, dateOpts, {
      maxAdvertisers,
      maxPages: options.maxPages || 30,
      maxRecords: options.maxRecords || 1200,
      pageDelay: options.pageDelay
    });
    const data = await extractAtcWithFallback(tab.id, rpcOpts, { maxScrolls: 45, strictFilters });
    if (data?.records?.length) {
      const imported = await importAdsToAgent(data.records, {
        advertisers: data.advertisers || [],
        defaultDomain: cleanDomain
      });
      const out = finalizeAtcCapture(data, imported, {
        mode: data.mode === 'rpc' ? 'batch_rpc' : 'batch_rpc_fallback_dom',
        domain: cleanDomain,
        region,
        platform: platform || null,
        advertisersFound: data.advertisersFound || 0,
        advertisersProcessed: data.advertisersFound || (data.advertisers?.length || 0),
        useRpc
      });
      return out;
    }
  }

  const domainPrepare = await prepareAtcTab(tab.id);
  const discovered = await discoverAtcAdvertisersFromTab(tab.id);
  let advertisers = Array.isArray(discovered.advertisers) ? discovered.advertisers : [];

  if (!advertisers.length) {
    const single = await captureAtcByDomain(cleanDomain, region, platform, dateOpts, {
      useRpc,
      maxPages: options.maxPages,
      maxRecords: options.maxRecords
    });
    return { ...single, mode: 'single_fallback', note: '未发现广告主链接，已回退单页采集' };
  }

  advertisers = advertisers.slice(0, maxAdvertisers);
  const allRecords = [];
  const seenKeys = new Set();
  const details = [];

  for (let i = 0; i < advertisers.length; i++) {
    const adv = advertisers[i];
    await chrome.tabs.update(tab.id, { url: adv.url, active: true });
    await waitForTabComplete(tab.id);
    await sleep(2200);
    const { prepared: advPrepare, data } = await prepareExtractAtcTab(tab.id, { maxScrolls: 45 });
    const extracted = data.records?.length || 0;
    const merged = mergeAtcRecords(allRecords, data.records, seenKeys);
    details.push({
      index: i + 1,
      id: adv.id,
      name: adv.name,
      url: adv.url,
      extracted,
      merged,
      total: allRecords.length,
      prepare: advPrepare
    });
    await sleep(1200);
  }

  if (!allRecords.length) {
    return {
      ok: false,
      error: 'no_records',
      hint: '批量模式未解析到创意。请确认 ATC 页已加载，或在 Side Panel 用「采集当前页」',
      mode: 'batch',
      domain: cleanDomain,
      region,
      advertisersFound: discovered.count,
      advertisersProcessed: advertisers.length,
      domainPrepare,
      details
    };
  }

  const imported = await importAdsToAgent(allRecords, {
    advertisers,
    defaultDomain: cleanDomain
  });
  return finalizeAtcCapture(
    { ok: true, records: allRecords, mode: 'batch' },
    imported,
    {
      mode: 'batch',
      domain: cleanDomain,
      region,
      platform: platform || null,
      advertisersFound: discovered.count,
      advertisersProcessed: advertisers.length,
      details,
      domainPrepare,
      useRpc
    }
  );
}

/**
 * 解析要采集的目标标签。
 * preferActive=true（默认）：始终优先当前窗口激活的网页标签——Side Panel 打开时用户切换页面必须读「正在看的那页」。
 */
async function resolveTargetTab(options = {}) {
  const preferActive = options.preferActive !== false;
  const fallbackTabId = options.fallbackTabId || null;

  const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });

  if (preferActive && active?.id && isValidContentTab(active)) {
    return active;
  }

  const tryIds = [];
  if (fallbackTabId) tryIds.push(fallbackTabId);

  if (!preferActive) {
    try {
      const { contextualTabId } = await chrome.storage.session.get('contextualTabId');
      if (contextualTabId) tryIds.push(contextualTabId);
    } catch (_) {}
    if (lastValidTabId) tryIds.push(lastValidTabId);
  }

  if (active?.id) tryIds.push(active.id);

  const seen = new Set();
  for (const id of tryIds) {
    if (!id || seen.has(id)) continue;
    seen.add(id);
    try {
      const tab = await chrome.tabs.get(id);
      if (isValidContentTab(tab)) return tab;
    } catch (_) {}
  }

  if (active?.windowId != null) {
    const httpTabs = await chrome.tabs.query({
      windowId: active.windowId,
      url: ['http://*/*', 'https://*/*']
    });
    const productTab = [...httpTabs].reverse().find(t => isProductPageUrl(t.url || ''));
    if (productTab) return productTab;
    if (httpTabs.length) return httpTabs[httpTabs.length - 1];
  }
  return null;
}

async function getTabPageInfo(options = {}) {
  const tab = await resolveTargetTab(options);
  if (!tab) {
    return { title: '', url: '', price: '', platform: 'Other', tabId: null, source: 'none' };
  }

  rememberValidTab(tab);

  let title = tab.title || '';
  let url = tab.url || '';
  let price = '';
  let platform = detectPlatform(url);
  let variant = '';
  let sizes = '';
  let sku = '';
  let optionLabel = '';
  let optionValues = '';
  let variantDetails = [];
  let description = '';
  let reviewSummary = null;
  let reviewItems = [];
  let image = '';
  let categoryHints = [];
  let extractSource = '';
  let confidence = 0;

  const isAtc = isAtcUrl(url);
  const isAgentDemo = isAgentDemoUrl(url);

  if (isAgentDemo) {
    return {
      title: title || '商擎 AI · AI 商业情报控制台',
      url,
      price: '',
      platform: 'Other',
      variant: '', sizes: '', sku: '', optionLabel: '', optionValues: '', variantDetails: [],
      description: '', reviewSummary: null, reviewItems: [], image: '', categoryHints: [],
      extractSource: 'agent-demo',
      confidence: 100,
      domainRegisteredAt: '', domainRegistrantCountry: '', domainRegistrantCountryLabel: '',
      domainCountrySource: '', domainIp: '', domainIps: '', domainLookupDomain: '', domainLookupNote: '',
      isAtc: false,
      isAgentDemo: true,
      tabId: tab.id,
      windowId: tab.windowId,
      favIconUrl: tab.favIconUrl || '',
      source: tab.id === (await chrome.tabs.query({ active: true, lastFocusedWindow: true }))[0]?.id
        ? 'active'
        : 'last-valid'
    };
  }

  const [extracted, domainInfo] = await Promise.all([
    isAtc ? Promise.resolve(null) : extractProductFromTab(tab.id),
    lookupDomainInfo(url).catch(() => emptyDomainInfo())
  ]);
  const domainRegisteredAt = domainInfo?.domainRegisteredAt || '';
  const domainRegistrantCountry = domainInfo?.domainRegistrantCountry || '';
  const domainRegistrantCountryLabel = domainInfo?.domainRegistrantCountryLabel || '';
  const domainCountrySource = domainInfo?.domainCountrySource || '';
  const domainIp = domainInfo?.domainIp || '';
  const domainIps = domainInfo?.domainIps || '';
  const domainLookupDomain = domainInfo?.domainLookupDomain || '';
  const domainLookupNote = domainInfo?.domainLookupNote || '';

  if (extracted) {
    if (extracted.title) title = extracted.title;
    if (extracted.url) url = extracted.url;
    if (extracted.price) price = extracted.price;
    if (extracted.platform && extracted.platform !== 'Other') platform = extracted.platform;
    variant = extracted.variant || '';
    sizes = extracted.sizes || '';
    sku = extracted.sku || '';
    optionLabel = extracted.optionLabel || '';
    optionValues = extracted.optionValues || '';
    variantDetails = Array.isArray(extracted.variantDetails) ? extracted.variantDetails : [];
    description = extracted.description || '';
    reviewSummary = extracted.reviewSummary && typeof extracted.reviewSummary === 'object' ? extracted.reviewSummary : null;
    reviewItems = Array.isArray(extracted.reviewItems) ? extracted.reviewItems : [];
    image = extracted.image || '';
    categoryHints = Array.isArray(extracted.categoryHints) ? extracted.categoryHints : [];
    extractSource = extracted.extractSource || '';
    confidence = extracted.confidence || 0;
  }

  if (isAtc) {
    platform = 'Google Ads Transparency';
    extractSource = 'atc-page';
    confidence = 0;
    try {
      const u = new URL(url);
      const domain = u.searchParams.get('domain') || '';
      const region = u.searchParams.get('region') || u.searchParams.get('country') || '';
      const adv = u.pathname.match(/\/advertiser\/(AR[\w-]+)/);
      if (domain) title = `ATC · ${domain}${region ? ' · ' + region : ''}`;
      else if (adv) title = `ATC · ${adv[1]}`;
      else if (!title) title = 'Google Ads Transparency Center';
    } catch (_) {}
  }

  return {
    title, url, price, platform, variant, sizes, sku, optionLabel, optionValues, variantDetails, description, reviewSummary, reviewItems, image, categoryHints, extractSource, confidence,
    domainRegisteredAt, domainRegistrantCountry, domainRegistrantCountryLabel, domainCountrySource, domainIp, domainIps, domainLookupDomain, domainLookupNote,
    isAtc,
    isAgentDemo: false,
    tabId: tab.id,
    windowId: tab.windowId,
    favIconUrl: tab.favIconUrl || '',
    source: tab.id === (await chrome.tabs.query({ active: true, lastFocusedWindow: true }))[0]?.id
      ? 'active'
      : 'last-valid'
  };
}

async function setupSidePanel() {
  try {
    await chrome.sidePanel.setOptions({ path: 'sidepanel.html', enabled: true });
    await chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true });
  } catch (_) {}
}

async function registerMenus() {
  await chrome.contextMenus.removeAll();
  MENUS.forEach((m) => chrome.contextMenus.create(m));
}

const LOCAL_AGENT = 'http://127.0.0.1:5559';
const AGENT_PAGE_RE = /^https?:\/\/(127\.0\.0\.1|localhost):(5559|8000)\//;

function agentBridgeUrlPatterns() {
  return ['127.0.0.1', 'localhost'].flatMap(h =>
    AGENT_BRIDGE_PORTS.map(p => `http://${h}:${p}/*`)
  );
}

/** 插件写入 Agent 后通知已打开的 mvp-demo 页刷新 P02/P03 */
async function notifyAgentDemoPages(detail = {}) {
  try {
    const tabs = await chrome.tabs.query({ url: agentBridgeUrlPatterns() });
    for (const tab of tabs) {
      if (!tab.id || !isAgentDemoUrl(tab.url)) continue;
      chrome.tabs.sendMessage(tab.id, { type: 'agent-data-changed', ...detail }).catch(() => {});
    }
  } catch (_) {}
}

async function ensureAgentBridge(tabId) {
  if (!tabId) return false;
  try {
    await chrome.scripting.executeScript({
      target: { tabId },
      files: ['content/agent-bridge.js']
    });
    return true;
  } catch (_) {
    return false;
  }
}

async function injectAgentBridgeAllOpenTabs() {
  const tabs = await chrome.tabs.query({ url: agentBridgeUrlPatterns() });
  for (const tab of tabs) {
    if (tab.id && isAgentDemoUrl(tab.url)) await ensureAgentBridge(tab.id);
  }
}

/** 动态注册桥接脚本，扩展 reload 后对新开页更可靠 */
async function registerAgentBridgeContentScript() {
  const spec = {
    id: 'radar-agent-bridge',
    matches: agentBridgeUrlPatterns(),
    js: ['content/agent-bridge.js'],
    runAt: 'document_start',
    persistAcrossSessions: true
  };
  try {
    const existing = await chrome.scripting.getRegisteredContentScripts();
    if (existing.some(s => s.id === spec.id)) {
      await chrome.scripting.updateContentScripts([spec]);
    } else {
      await chrome.scripting.registerContentScripts([spec]);
    }
  } catch (err) {
    console.warn('[商擎 AI] registerAgentBridgeContentScript', err);
  }
}

async function pingLocalAgent() {
  try {
    const version = chrome.runtime.getManifest().version || '';
    await fetch(`${LOCAL_AGENT}/api/extension/heartbeat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ version, extension_id: chrome.runtime.id })
    });
  } catch (_) {}
}

async function ensureAgentBridgeForSender(sender) {
  const senderUrl = sender?.url || sender?.tab?.url || '';
  if (!isAgentDemoUrl(senderUrl)) {
    const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    if (active?.id && isAgentDemoUrl(active.url)) {
      return ensureAgentBridge(active.id);
    }
    return false;
  }
  const matched = await chrome.tabs.query({ url: senderUrl });
  const tabId = matched[0]?.id || sender.tab?.id;
  if (!tabId) return false;
  return ensureAgentBridge(tabId);
}

function startAgentHeartbeat() {
  pingLocalAgent();
  setInterval(pingLocalAgent, 30000);
}

chrome.runtime.onInstalled.addListener(async () => {
  setupSidePanel();
  registerMenus();
  startAgentHeartbeat();
  await registerAgentBridgeContentScript();
  injectAgentBridgeAllOpenTabs();
});

chrome.runtime.onStartup.addListener(async () => {
  setupSidePanel();
  registerMenus();
  startAgentHeartbeat();
  await registerAgentBridgeContentScript();
  injectAgentBridgeAllOpenTabs();
});

registerAgentBridgeContentScript();
startAgentHeartbeat();

chrome.tabs.onActivated.addListener(async ({ tabId }) => {
  try {
    const tab = await chrome.tabs.get(tabId);
    rememberValidTab(tab);
    if (isAgentDemoUrl(tab?.url || '')) {
      ensureAgentBridge(tabId);
    }
    if (isValidContentTab(tab)) {
      await chrome.storage.session.set({ contextualTabId: tab.id }).catch(() => {});
    }
    chrome.runtime.sendMessage({ type: 'tab-changed', tabId, reason: 'activated' }).catch(() => {});
  } catch (_) {}
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.status === 'complete' || changeInfo.url) {
    rememberValidTab(tab);
  }
  if (changeInfo.status === 'complete' && isAgentDemoUrl(tab?.url || '')) {
    ensureAgentBridge(tabId);
  }
  if (changeInfo.url || changeInfo.status === 'complete') {
    chrome.runtime.sendMessage({
      type: 'tab-changed',
      tabId,
      url: changeInfo.url || tab?.url,
      reason: changeInfo.url ? 'url' : 'complete'
    }).catch(() => {});
  }
});

/** 必须在用户手势回调内同步调用 open，不能先 await 其它操作 */
function openSidePanel(windowId, tabId) {
  try {
    if (tabId != null) {
      chrome.sidePanel.open({ tabId }).catch(() => {
        if (windowId != null) chrome.sidePanel.open({ windowId }).catch(() => {});
      });
    } else if (windowId != null) {
      chrome.sidePanel.open({ windowId }).catch(() => {});
    }
  } catch (_) {}
}

function rememberContextTab(tab) {
  rememberValidTab(tab);
  if (tab?.id) {
    chrome.storage.session.set({ contextualTabId: tab.id }).catch(() => {});
  }
}

/* openPanelOnActionClick:true 时由 Chrome 自动打开 Side Panel；
   此处仅记录当前标签，供 Side Panel 读取商品信息 */
chrome.action.onClicked.addListener((tab) => {
  rememberContextTab(tab);
});

function buildPendingCapture(info, tab, overrides = {}) {
  const pageUrl = info.menuItemId === 'radar-save-page'
    ? (tab?.url || '')
    : (info.linkUrl || tab?.url || '');
  let title = tab?.title || '未命名页面';
  let price = '';
  let platform = detectPlatform(pageUrl);

  const pending = {
    type: 'page',
    title,
    url: pageUrl,
    platform,
    price,
    sourceContext: '右键菜单收藏',
    selectionText: info.selectionText || '',
    imageUrl: info.srcUrl || '',
    note: '',
    variant: '',
    sizes: '',
    sku: '',
    optionLabel: '',
    optionValues: '',
    variantDetails: [],
    description: '',
    reviewSummary: null,
    reviewItems: [],
    categoryHints: [],
    extractSource: '',
    confidence: 0,
    enriched: false,
    createdAt: Date.now(),
    ...overrides
  };

  if (info.menuItemId === 'radar-save-selection') {
    pending.type = 'text';
    if (info.selectionText) pending.title = '「' + info.selectionText.slice(0, 46) + '」';
    pending.url = tab?.url || '';
    pending.platform = detectPlatform(tab?.url || '');
    pending.sourceContext = '划选文字 · 右键收藏';
  } else if (info.menuItemId === 'radar-save-image') {
    pending.type = 'image';
    pending.title = (title || tab?.title || '图片') + ' · 图片';
    pending.url = tab?.url || '';
    pending.platform = detectPlatform(tab?.url || '');
    pending.note = info.srcUrl || '';
    pending.sourceContext = '图片右键收藏';
  }

  return pending;
}

function notifyPendingCapture() {
  chrome.runtime.sendMessage({ type: 'pending-capture' }).catch(() => {});
}

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  let pending = buildPendingCapture(info, tab);
  try {
    rememberContextTab(tab);

    if (tab?.windowId != null || tab?.id != null) {
      openSidePanel(tab?.windowId, tab?.id);
    }

    if (tab?.id && isValidContentTab(tab)) {
      const lookupUrl = pending.url || tab.url || '';
      const [extracted, domainInfo] = await Promise.all([
        extractProductFromTab(tab.id),
        lookupDomainInfo(lookupUrl).catch(() => emptyDomainInfo())
      ]);
      pending = {
        ...pending,
        domainRegisteredAt: domainInfo?.domainRegisteredAt || '',
        domainRegistrantCountry: domainInfo?.domainRegistrantCountry || '',
        domainRegistrantCountryLabel: domainInfo?.domainRegistrantCountryLabel || '',
        domainCountrySource: domainInfo?.domainCountrySource || '',
        domainIp: domainInfo?.domainIp || '',
        domainIps: domainInfo?.domainIps || '',
        domainLookupDomain: domainInfo?.domainLookupDomain || '',
        domainLookupNote: domainInfo?.domainLookupNote || ''
      };
      if (extracted) {
        pending = {
          ...pending,
          title: extracted.title || pending.title,
          url: extracted.url || pending.url,
          price: extracted.price || pending.price,
          platform: extracted.platform && extracted.platform !== 'Other' ? extracted.platform : pending.platform,
          variant: extracted.variant || '',
          sizes: extracted.sizes || '',
          sku: extracted.sku || '',
          optionLabel: extracted.optionLabel || '',
          optionValues: extracted.optionValues || '',
          variantDetails: extracted.variantDetails || [],
          description: extracted.description || '',
          reviewSummary: extracted.reviewSummary || null,
          reviewItems: extracted.reviewItems || [],
          image: extracted.image || '',
          categoryHints: extracted.categoryHints || [],
          extractSource: extracted.extractSource || '',
          confidence: extracted.confidence || 0
        };
      }
    }
  } catch (_) {
    /* 提取失败仍用 tab 基础信息 */
  } finally {
    if (pending.url) {
      pending.enriched = true;
      await chrome.storage.session.set({ pendingCapture: pending }).catch(() => {});
      notifyPendingCapture();
    }
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  (async () => {
    switch (msg?.type) {
      case 'get-active-tab': {
        const info = await getTabPageInfo({
          preferActive: msg.preferActive !== false,
          fallbackTabId: msg.fallbackTabId || null
        });
        sendResponse(info);
        break;
      }
      case 'capture-tab': {
        try {
          const tab = await resolveTargetTab({ preferActive: true });
          const windowId = tab?.windowId ?? msg.windowId ?? sender?.tab?.windowId;
          const dataUrl = await chrome.tabs.captureVisibleTab(windowId, { format: 'png' });
          sendResponse({ ok: true, dataUrl });
        } catch (err) {
          sendResponse({ ok: false, error: String(err) });
        }
        break;
      }
      case 'open-tab': {
        await chrome.tabs.create({ url: msg.url, active: msg.active !== false });
        sendResponse({ ok: true });
        break;
      }
      case 'open-urls': {
        const urls = Array.isArray(msg.urls) ? msg.urls : [];
        for (let i = 0; i < urls.length; i++) {
          chrome.tabs.create({ url: urls[i], active: i === 0 });
        }
        sendResponse({ ok: true });
        break;
      }
      case 'extract-atc-ads': {
        try {
          const tab = await resolveTargetTab({ preferActive: true, fallbackTabId: msg.tabId });
          if (!tab?.id || !isAtcUrl(tab.url)) {
            sendResponse({ ok: false, error: 'not_atc_tab', records: [] });
            break;
          }
          const prepared = msg.prepare !== false ? await prepareAtcTab(tab.id) : null;
          const data = await extractAtcFromTab(tab.id);
          if (data?.ok) data.prepare = prepared;
          sendResponse(data);
        } catch (err) {
          sendResponse({ ok: false, error: String(err), records: [] });
        }
        break;
      }
      case 'import-atc-to-agent': {
        const records = Array.isArray(msg.records) ? msg.records : [];
        sendResponse(await importAdsToAgent(records, {
          advertisers: msg.advertisers || [],
          defaultDomain: msg.defaultDomain || msg.domain || ''
        }));
        break;
      }
      case 'import-captures-to-agent': {
        const records = Array.isArray(msg.records) ? msg.records : [];
        sendResponse(await importCapturesToAgent(records));
        break;
      }
      case 'sync-categories-to-agent': {
        sendResponse(await syncCategoriesToAgent(Array.isArray(msg.categories) ? msg.categories : []));
        break;
      }
      case 'fetch-categories-from-agent': {
        sendResponse(await fetchCategoriesFromAgent());
        break;
      }
      case 'harvest-reviews-tab': {
        let tabId = msg.tabId || null;
        if (!tabId && msg.productUrl) {
          const tab = await findTabForProductUrl(msg.productUrl);
          tabId = tab?.id || null;
        }
        if (!tabId) {
          sendResponse({ ok: false, error: 'no_tab', hint: '请先在 Chrome 打开该商品页并保持标签在前台' });
          break;
        }
        sendResponse(await harvestReviewsOnTab(tabId, msg.maxPages || 25));
        break;
      }
      case 'delete-captures-from-agent': {
        const captureIds = Array.isArray(msg.captureIds) ? msg.captureIds : [];
        sendResponse(await deleteCapturesFromAgent(captureIds, { allExtension: !!msg.allExtension }));
        break;
      }
      case 'remove-captures-locally': {
        const captureIds = Array.isArray(msg.captureIds) ? msg.captureIds : [];
        sendResponse(await removeFromLocalStore({ captureIds }));
        break;
      }
      case 'remove-from-local-store': {
        sendResponse(await removeFromLocalStore({
          captureIds: Array.isArray(msg.captureIds) ? msg.captureIds : [],
          domains: Array.isArray(msg.domains) ? msg.domains : [],
          urls: Array.isArray(msg.urls) ? msg.urls : []
        }));
        break;
      }
      case 'capture-atc-by-domain': {
        sendResponse(await captureAtcByDomain(msg.domain, msg.region || 'US', msg.platform || '', {
          startDate: msg.startDate,
          endDate: msg.endDate,
          format: msg.format
        }, {
          useRpc: msg.useRpc !== false,
          maxPages: msg.maxPages,
          maxRecords: msg.maxRecords,
          pageDelay: msg.pageDelay,
          strictFilters: !!msg.strictFilters
        }));
        break;
      }
      case 'capture-atc-batch-by-domain': {
        sendResponse(await captureAtcBatchByDomain(
          msg.domain,
          msg.region || 'US',
          {
            maxAdvertisers: msg.maxAdvertisers,
            platform: msg.platform || '',
            startDate: msg.startDate,
            endDate: msg.endDate,
            format: msg.format,
            useRpc: msg.useRpc !== false,
            maxPages: msg.maxPages,
            maxRecords: msg.maxRecords,
            pageDelay: msg.pageDelay,
            strictFilters: !!msg.strictFilters
          }
        ));
        break;
      }
      case 'ping-bridge': {
        sendResponse({ ok: true, version: chrome.runtime.getManifest().version || '' });
        break;
      }
      case 'ensure-agent-bridge': {
        const tabId = sender.tab?.id;
        const injected = tabId ? await ensureAgentBridge(tabId) : false;
        sendResponse({ ok: injected, version: chrome.runtime.getManifest().version || '' });
        break;
      }
      case 'ping-agent-heartbeat': {
        pingLocalAgent();
        sendResponse({ ok: true });
        break;
      }
      default:
        sendResponse({ ok: false, error: 'unknown message' });
    }
  })();
  return true;
});

/** demo 页无 content script 时，通过 externally_connectable 主动请求注入桥接 */
chrome.runtime.onMessageExternal.addListener((msg, sender, sendResponse) => {
  (async () => {
    try {
      if (msg?.type === 'ping-bridge') {
        sendResponse({ ok: true, version: chrome.runtime.getManifest().version || '' });
        return;
      }
      if (msg?.type === 'ensure-agent-bridge' || msg?.type === 'ensure-agent-bridge-external') {
        const injected = await ensureAgentBridgeForSender(sender);
        sendResponse({ ok: !!injected, version: chrome.runtime.getManifest().version || '' });
        return;
      }
      sendResponse({ ok: false, error: 'unknown message' });
    } catch (err) {
      sendResponse({ ok: false, error: String(err) });
    }
  })();
  return true;
});
