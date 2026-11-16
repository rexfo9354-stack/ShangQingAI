/* ===== 商擎 AI · Side Panel 逻辑 ===== */
const STORAGE_KEY = 'competitor-radar-mvp-v1';
const UNCategorized_ID = 'cat-uncategorized';
const DEFAULT_CATEGORIES = [
  { id: 'cat-pet', name: '宠物用品', emoji: '🐾', order: 0 },
  { id: 'cat-home', name: '家居生活', emoji: '🏠', order: 1 },
  { id: 'cat-digital', name: '3C 数码', emoji: '📱', order: 2 },
  { id: 'cat-fashion', name: '服饰配件', emoji: '👕', order: 3 },
  { id: UNCategorized_ID, name: '未分类', emoji: '📂', order: 99 }
];
const FALLBACK_PAGE = {
  title: 'Wireless Dog Collar — GPS Pro',
  url: 'https://pawtech.myshopify.com/products/wireless-dog-collar-gps',
  platform: 'Shopify',
  price: '$29.99'
};

let store = migrateStore({ captures: [], archives: [], visitLogs: [], categories: [], monitored: [] });
let currentTab = {
  title: '', url: '', platform: 'Other', price: '', variant: '', sizes: '', sku: '',
  optionLabel: '', optionValues: '', variantDetails: [], description: '',
  reviewSummary: null, reviewItems: [], image: '', categoryHints: [], extractSource: '', confidence: 0,
  domainRegisteredAt: '', domainRegistrantCountry: '', domainRegistrantCountryLabel: '',
  domainCountrySource: '', domainIp: '', domainIps: '', domainLookupDomain: '', domainLookupNote: '',
  isAtc: false, tabId: null, source: 'none'
};
let lastAtcExtract = null;

const CATEGORY_KEYWORDS = {
  'cat-pet': ['pet', 'dog', 'cat', 'collar', 'harness', 'feeder', 'leash', 'paw', 'animal', '宠物', '猫', '狗', '牵引', '项圈', '猫粮', '狗粮'],
  'cat-home': ['home', 'kitchen', 'decor', 'furniture', 'bedding', 'candle', 'living', 'bath', '家居', '厨房', '家具', '装饰', '卧室', '收纳'],
  'cat-digital': ['phone', 'earphone', 'headphone', 'charger', 'usb', 'speaker', 'audio', 'buds', 'wireless', 'bluetooth', 'electronics', 'tech', '数码', '耳机', '充电', '电子', 'crusher', 'skullcandy', 'buds'],
  'cat-fashion': ['shirt', 'dress', 'bag', 'watch', 'apparel', 'clothing', 'legging', 'wear', 'tee', 'top', 'shorts', 'hoodie', 'joggers', 'sneaker', 'shoes', 'shoe', 'canvas', 'sock', 'accessories', 'sunglasses', 'gymshark', 'bombas', 'mvmt', 'allbirds', '服饰', '服装', '包', '健身', '运动', 'men', 'women', 'fitness', 'activewear']
};
let pendingType = 'page';
let pendingImage = null;
let pendingScreenshot = null;
let selectedArchiveId = null;
let selectedCategoryId = 'all';
let collapsedCategories = new Set();
/** 导出 HTML 时勾选的品类 id（仅在「全部」分组视图下） */
let exportCategorySelection = new Set();
const isExt = typeof chrome !== 'undefined' && !!(chrome.runtime && chrome.runtime.id);

/* ===== Chrome API 封装 ===== */
async function sendMsg(type, payload) {
  if (!isExt) return null;
  try {
    return await chrome.runtime.sendMessage({ type, ...(payload || {}) });
  } catch (_) {
    return null;
  }
}
let tabRefreshTimer = null;
let tabLoading = false;

function renderCtxBarLoading() {
  const titleEl = document.getElementById('ctxTitle');
  const urlEl = document.getElementById('ctxUrl');
  const hint = document.getElementById('ctxHint');
  const bar = document.getElementById('ctxBar');
  if (titleEl) titleEl.innerHTML = '<span class="spin"></span> 正在同步当前标签…';
  if (urlEl) urlEl.textContent = '读取产品标题、价格、变体、域名信息中';
  const domainEl = document.getElementById('ctxDomainInfo');
  if (domainEl) domainEl.textContent = '';
  if (hint) {
    hint.textContent = '切换浏览器标签 / 跳转商品页后会自动触发';
    hint.style.color = 'var(--cyan)';
  }
  if (bar) bar.style.borderColor = 'rgba(0,229,255,.4)';
}

async function getActiveTab() {
  if (tabLoading) return;
  tabLoading = true;
  renderCtxBarLoading();
  try {
    const res = await sendMsg('get-active-tab', { preferActive: true });
    if (res && res.url && isValidPageUrl(res.url)) {
      currentTab = {
        title: res.title || '未命名页面',
        url: res.url,
        platform: res.platform && res.platform !== 'Other' ? res.platform : detectPlatform(res.url),
        price: res.price || '',
        variant: res.variant || '',
        sizes: res.sizes || '',
        sku: res.sku || '',
        optionLabel: res.optionLabel || '',
        optionValues: res.optionValues || '',
        variantDetails: Array.isArray(res.variantDetails) ? res.variantDetails : [],
        description: res.description || '',
        reviewSummary: res.reviewSummary && typeof res.reviewSummary === 'object' ? res.reviewSummary : null,
        reviewItems: Array.isArray(res.reviewItems) ? res.reviewItems : [],
        image: res.image || '',
        categoryHints: Array.isArray(res.categoryHints) ? res.categoryHints : [],
        extractSource: res.extractSource || '',
        confidence: res.confidence || 0,
        domainRegisteredAt: res.domainRegisteredAt || '',
        domainRegistrantCountry: res.domainRegistrantCountry || '',
        domainRegistrantCountryLabel: res.domainRegistrantCountryLabel || '',
        domainCountrySource: res.domainCountrySource || '',
        domainIp: res.domainIp || '',
        domainIps: res.domainIps || '',
        domainLookupDomain: res.domainLookupDomain || '',
        domainLookupNote: res.domainLookupNote || '',
        isAtc: !!res.isAtc,
        isAgentDemo: !!res.isAgentDemo,
        tabId: res.tabId || null,
        source: res.source || 'active'
      };
    } else if (res?.url && !isValidPageUrl(res.url)) {
      currentTab = { title: '', url: '', platform: 'Other', price: '', variant: '', sizes: '', sku: '', optionLabel: '', optionValues: '', variantDetails: [], description: '', reviewSummary: null, reviewItems: [], image: '', categoryHints: [], extractSource: '', confidence: 0, domainRegisteredAt: '', domainRegistrantCountry: '', domainRegistrantCountryLabel: '', domainCountrySource: '', domainIp: '', domainIps: '', domainLookupDomain: '', domainLookupNote: '', isAtc: false, tabId: null, source: 'invalid' };
    } else if (!isExt) {
      currentTab = { ...FALLBACK_PAGE, price: FALLBACK_PAGE.price, categoryHints: ['pet', 'collar', 'gps'], domainRegisteredAt: '', domainRegistrantCountry: '', domainRegistrantCountryLabel: '', domainCountrySource: '', domainIp: '', domainIps: '', domainLookupDomain: '', domainLookupNote: '', isAtc: false, tabId: null, source: 'fallback' };
    } else {
      currentTab = { title: '', url: '', platform: 'Other', price: '', variant: '', sizes: '', sku: '', optionLabel: '', optionValues: '', variantDetails: [], description: '', reviewSummary: null, reviewItems: [], image: '', categoryHints: [], extractSource: '', confidence: 0, domainRegisteredAt: '', domainRegistrantCountry: '', domainRegistrantCountryLabel: '', domainCountrySource: '', domainIp: '', domainIps: '', domainLookupDomain: '', domainLookupNote: '', isAtc: false, tabId: null, source: 'none' };
    }
    await refreshAgentDemoTab();
    renderCtxBar();
    renderAdDetectView();
    updateAdsNav();
    maybeAutoSwitchAdsTab();
  } finally {
    tabLoading = false;
  }
}
function isValidPageUrl(url) {
  return typeof url === 'string' && (url.startsWith('http://') || url.startsWith('https://'));
}
function isAtcUrl(url) {
  return typeof url === 'string' && /adstransparency\.google\.com/i.test(url);
}

function rootDomainFromUrl(url) {
  if (!url) return '';
  try {
    const host = new URL(url.startsWith('http') ? url : `https://${url}`).hostname.toLowerCase();
    return host.startsWith('www.') ? host.slice(4) : host;
  } catch (_) {
    return '';
  }
}

/** 采集 / 雷达 URL 等价比较（忽略 query、末尾斜杠） */
function captureUrlKey(url) {
  if (!url) return '';
  try {
    const u = new URL(url.startsWith('http') ? url : `https://${url}`);
    return `${u.origin}${u.pathname}`.replace(/\/$/, '').toLowerCase();
  } catch (_) {
    return String(url).trim().toLowerCase();
  }
}

function removeMonitoredForCapture(capture) {
  if (!capture?.url) return 0;
  const key = captureUrlKey(capture.url);
  const before = (store.monitored || []).length;
  store.monitored = (store.monitored || []).filter(m => captureUrlKey(m.url) !== key);
  const removed = before - store.monitored.length;
  if (selectedMonitorId && !(store.monitored || []).some(m => m.id === selectedMonitorId)) {
    selectedMonitorId = store.monitored[0]?.id || null;
  }
  return removed;
}
const AGENT_DEMO_TAB_PATTERNS = [
  'http://127.0.0.1:5559/*',
  'http://localhost:5559/*',
  'http://127.0.0.1:8000/*',
  'http://localhost:8000/*'
];

function isAgentDemoUrl(url) {
  try {
    const u = new URL(url);
    const local = u.hostname === '127.0.0.1' || u.hostname === 'localhost';
    return local && (u.port === '5559' || u.port === '8000') && /mvp-demo\.html/i.test(u.pathname);
  } catch (_) {
    return false;
  }
}

/** 主控制台首页（根路径 / index.html）同样视为本地 Agent 控制台 */
function isLocalConsoleUrl(url) {
  try {
    const u = new URL(url);
    const local = u.hostname === '127.0.0.1' || u.hostname === 'localhost';
    if (!local || (u.port !== '5559' && u.port !== '8000')) return false;
    return /^\/(index\.html)?$/i.test(u.pathname);
  } catch (_) {
    return false;
  }
}

function isAgentConsoleUrl(url) {
  return isAgentDemoUrl(url) || isLocalConsoleUrl(url);
}

/** 任意窗口里已打开的 Agent demo 标签（不必是当前激活页） */
let agentDemoTab = null;

async function refreshAgentDemoTab() {
  if (!isExt) {
    agentDemoTab = isAgentConsoleUrl(currentTab.url)
      ? { tabId: currentTab.tabId, url: currentTab.url, title: currentTab.title, isActive: true }
      : null;
    return agentDemoTab;
  }
  try {
    const tabs = await chrome.tabs.query({ url: AGENT_DEMO_TAB_PATTERNS });
    const hit = tabs.find(t => isAgentConsoleUrl(t.url));
    const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    agentDemoTab = hit
      ? {
          tabId: hit.id,
          url: hit.url || '',
          title: hit.title || '商擎 AI · AI 商业情报控制台',
          isActive: hit.id === active?.id
        }
      : null;
  } catch (_) {
    agentDemoTab = null;
  }
  return agentDemoTab;
}

function getAgentDemoContext() {
  if (currentTab.isAgentDemo || isAgentConsoleUrl(currentTab.url)) {
    return {
      tabId: currentTab.tabId,
      url: currentTab.url,
      title: currentTab.title,
      isActive: true,
      source: 'active'
    };
  }
  if (agentDemoTab?.url) {
    return { ...agentDemoTab, source: 'background' };
  }
  return null;
}
function parseAtcContext(url) {
  try {
    const u = new URL(url);
    const region = u.searchParams.get('region') || u.searchParams.get('country') || '—';
    const platform = u.searchParams.get('platform') || '';
    const domain = u.searchParams.get('domain') || '—';
    const adv = u.pathname.match(/\/advertiser\/(AR[\w-]+)/);
    return { region, platform, domain, advertiserId: adv ? adv[1] : '' };
  } catch (_) {
    return { region: '—', platform: '', domain: '—', advertiserId: '' };
  }
}
function hasAgentDemoAvailable() {
  return !!getAgentDemoContext();
}

function isOnAtcTab() {
  return !!(currentTab.url && isAtcUrl(currentTab.url) && !isAgentDemoUrl(currentTab.url));
}

function updateAdsNav() {
  const navBtn = document.getElementById('navAdDetect');
  const show = isOnAtcTab() || hasAgentDemoAvailable();
  if (navBtn) navBtn.hidden = !show;
  if (!show) {
    const adView = document.getElementById('view-ad-detect');
    if (adView?.classList.contains('on')) switchView('collect');
  }
}

function maybeAutoSwitchAdsTab() {
  const settingsOn = document.getElementById('view-settings')?.classList.contains('on');
  if (settingsOn) return;
  const adViewOn = document.getElementById('view-ad-detect')?.classList.contains('on');
  if (isOnAtcTab()) {
    if (!adViewOn) switchView('ad-detect');
    return;
  }
  const showingAtcInAd = adViewOn && document.getElementById('adAtcCtxBar')?.style.display !== 'none';
  if (showingAtcInAd && !isAgentConsoleUrl(currentTab.url) && !currentTab.isAgentDemo) {
    switchView('collect');
  }
}

function renderAdDetectView() {
  const onAtc = isOnAtcTab();
  const onAgentDemo = hasAgentDemoAvailable() && (currentTab.isAgentDemo || isAgentConsoleUrl(currentTab.url));
  const adAtcCtx = document.getElementById('adAtcCtxBar');
  const atcPanel = document.getElementById('atcPanel');
  const agentCtx = document.getElementById('adDetectCtxBar');
  const focusBtn = document.getElementById('btnFocusAgentDemo');

  if (onAtc) {
    if (adAtcCtx) adAtcCtx.style.display = 'block';
    if (atcPanel) atcPanel.style.display = 'block';
    if (agentCtx) agentCtx.style.display = 'none';
    if (focusBtn) focusBtn.style.display = 'none';
    renderCtxBarContent('adAtc');
    renderAtcPanel();
    return;
  }

  if (adAtcCtx) adAtcCtx.style.display = 'none';
  if (atcPanel) atcPanel.style.display = 'none';

  const ctx = getAgentDemoContext();
  if (!onAgentDemo || !agentCtx || !ctx) {
    if (agentCtx) agentCtx.style.display = 'none';
    if (focusBtn) focusBtn.style.display = 'none';
    return;
  }

  agentCtx.style.display = 'block';
  document.getElementById('adDetectTitle').textContent = ctx.title || '商擎 AI · AI 商业情报控制台';
  document.getElementById('adDetectUrl').textContent = `Other\n${ctx.url || ''}`;
  const onActiveDemo = ctx.source === 'active' || ctx.isActive;
  const hint = document.getElementById('adDetectHint');
  if (hint) {
    const isDemo = isAgentDemoUrl(ctx.url || '');
    hint.textContent = isDemo
      ? (onActiveDemo
        ? '本地 Agent 控制台 · 请在本页点击「采集」（非商品页）'
        : '控制台已在其他标签打开 · 请切换到该标签后点击「采集」')
      : (onActiveDemo
        ? '已检测到本地控制台：广告快照请在「广告」页导入/写入；如需采集 ATC，请打开 Google Ads Transparency 广告主页再回到本面板'
        : '控制台已在其他标签打开 · 请切到该标签的「广告」页，或打开 Google Ads Transparency 广告主页采集');
    hint.style.color = 'var(--cyan)';
  }
  if (focusBtn) focusBtn.style.display = onActiveDemo ? 'none' : 'block';
  agentCtx.style.borderColor = 'rgba(168,85,247,.35)';
}

function renderAtcPanel() {
  const meta = document.getElementById('atcMeta');
  const result = document.getElementById('atcResult');
  if (!isOnAtcTab()) {
    if (result) { result.textContent = ''; result.className = 'atc-result'; }
    return;
  }
  const ctx = parseAtcContext(currentTab.url);
  const parts = [
    ctx.domain !== '—' ? `domain=${ctx.domain}` : null,
    ctx.advertiserId ? `advertiser=${ctx.advertiserId}` : null,
    `region=${ctx.region}`,
    ctx.platform ? `platform=${ctx.platform}` : null,
    currentTab.title ? currentTab.title.slice(0, 48) : null
  ].filter(Boolean);
  if (meta) meta.textContent = parts.join(' · ') || currentTab.url;
  const batchBtn = document.getElementById('btnCaptureAtcBatch');
  if (batchBtn) {
    batchBtn.style.display = ctx.domain && ctx.domain !== '—' ? 'block' : 'none';
  }
}
function setAtcResult(text, ok) {
  const el = document.getElementById('atcResult');
  if (!el) return;
  el.textContent = text;
  el.className = 'atc-result' + (ok === true ? ' ok' : ok === false ? ' err' : '');
}
async function captureAtcAdsBatch() {
  const ctx = parseAtcContext(currentTab.url);
  const domain = ctx.domain && ctx.domain !== '—' ? ctx.domain : '';
  if (!domain) {
    toast('请在带 domain= 的 ATC 域名页使用批量采集');
    setAtcResult('需要 URL 含 domain=pecron.com 这类参数', false);
    return;
  }
  const btn = document.getElementById('btnCaptureAtcBatch');
  const orig = btn?.textContent;
  if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spin"></span> 批量采集中…'; }
  setAtcResult(`批量模式 · ${domain} · 逐个广告主…`);
  try {
    const result = await sendMsg('capture-atc-batch-by-domain', {
      domain,
      region: ctx.region !== '—' ? ctx.region : 'US',
      platform: ctx.platform || '',
      maxAdvertisers: 15
    });
    if (!result?.ok) {
      setAtcResult(result?.error || '批量采集失败', false);
      toast('批量采集失败');
      return;
    }
    const lines = (result.details || []).slice(0, 6).map(d =>
      `${d.name}: +${d.merged}`
    ).join(' · ');
    setAtcResult(
      `✓ ${result.advertisersProcessed} 个广告主 · ${result.count} 条 · +${result.added} / ~${result.updated}\n${lines}`,
      true
    );
    toast(`✓ 批量 ${result.advertisersProcessed} 广告主`);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = orig || '📡 批量：逐个广告主采集'; }
  }
}

async function captureAtcAds() {
  const btn = document.getElementById('btnCaptureAtc');
  if (!currentTab.url || !isAtcUrl(currentTab.url)) {
    toast('请先打开 Google Ads Transparency 页面');
    return;
  }
  const orig = btn?.textContent;
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = '<span class="spin"></span> 采集中…';
  }
  setAtcResult('正在解析当前页 DOM…');
  try {
    const extracted = await sendMsg('extract-atc-ads', { tabId: currentTab.tabId });
    if (!extracted?.ok) {
      const err = extracted?.error || 'extract_failed';
      setAtcResult(`采集失败：${err}。请确认在 ATC 页面且已加载完成。`, false);
      toast('ATC 采集失败');
      return;
    }
    lastAtcExtract = extracted;
    const n = extracted.count || extracted.records?.length || 0;
    if (!n) {
      setAtcResult('未发现广告块。请滚动加载更多，或进入广告主详情页后再试。', false);
      toast('未发现可见广告');
      return;
    }
    setAtcResult(`已解析 ${n} 条 · 正在同步至 Agent…`);
    const imported = await sendMsg('import-atc-to-agent', { records: extracted.records });
    if (!imported?.ok) {
      setAtcResult(`解析 ${n} 条，但 Agent 同步失败：${imported?.error || '连接失败'}。请确认 127.0.0.1:5559 已启动。`, false);
      toast('Agent 未连接');
      return;
    }
    const added = imported.added ?? 0;
    const updated = imported.updated ?? 0;
    setAtcResult(`✓ 同步完成：新增 ${added} · 更新 ${updated} · 共 ${n} 条（${extracted.pageType || 'atc'}）`, true);
    toast(`✓ ATC 广告已入库 +${added} / ~${updated}`);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = orig || '📡 一键采集广告 → Agent';
    }
  }
}
async function captureTab() {
  const res = await sendMsg('capture-tab');
  if (res && res.ok) return res.dataUrl;
  return null;
}
async function openTab(url, active = true) {
  if (!url) return;
  const res = await sendMsg('open-tab', { url, active });
  if (!res && !isExt && typeof window !== 'undefined' && window.open) {
    window.open(url, '_blank');
  }
}
async function openUrls(urls) {
  if (!urls.length) return;
  await sendMsg('open-urls', { urls });
}

/* ===== 数据层（chrome.storage.local 为主，Side Panel 更稳定） ===== */
function emptyStore() {
  return migrateStore({ captures: [], archives: [], visitLogs: [], categories: [], monitored: [] });
}
async function loadStoreAsync() {
  if (isExt && chrome.storage?.local) {
    try {
      const result = await chrome.storage.local.get(STORAGE_KEY);
      const raw = result[STORAGE_KEY];
      if (raw) {
        const data = typeof raw === 'string' ? JSON.parse(raw) : raw;
        return migrateStore(data);
      }
    } catch (_) {}
  }
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) return migrateStore(JSON.parse(raw));
  } catch (_) {}
  return emptyStore();
}
function migrateStore(data) {
  if (!data.categories?.length) {
    data.categories = DEFAULT_CATEGORIES.map(c => ({ ...c, createdAt: new Date().toISOString() }));
  } else if (!data.categories.find(c => c.id === UNCategorized_ID)) {
    data.categories.push({ id: UNCategorized_ID, name: '未分类', emoji: '📂', order: 99, createdAt: new Date().toISOString() });
  }
  data.captures = data.captures || [];
  data.archives = (data.archives || []).map(a => ({
    ...a,
    categoryId: a.categoryId || guessCategory(a.name || '')
  }));
  data.visitLogs = data.visitLogs || [];
  data.monitored = data.monitored || [];
  data.categories.sort((a, b) => (a.order ?? 50) - (b.order ?? 50));
  return data;
}
function saveStore() {
  const payload = JSON.stringify(store);
  try { localStorage.setItem(STORAGE_KEY, payload); } catch (_) {}
  if (isExt && chrome.storage?.local) {
    chrome.storage.local.set({ [STORAGE_KEY]: payload }).catch(() => {});
  }
  updateStats();
}
async function reloadStoreFromDisk() {
  store = await loadStoreAsync();
  updateStats();
  renderRecentCaptures();
  renderCategoryBar();
  renderArchives();
  renderRadar();
  renderAlertsFeed();
  renderReport();
}
function uid() { return Date.now().toString(36) + Math.random().toString(36).slice(2, 7); }
function getCategory(id) {
  return store.categories.find(c => c.id === id) || store.categories.find(c => c.id === UNCategorized_ID);
}
function getArchiveCategoryLabel(archiveId) {
  const ar = store.archives.find(x => x.id === archiveId);
  if (!ar) return '';
  const cat = getCategory(ar.categoryId);
  return cat ? `${cat.emoji} ${cat.name}` : '';
}
function countArchivesInCategory(catId) {
  return store.archives.filter(a => (a.categoryId || UNCategorized_ID) === catId).length;
}
function getCategoryKeywords(cat) {
  const builtin = CATEGORY_KEYWORDS[cat.id];
  if (builtin) return [...new Set([cat.name, ...builtin])];
  return [...new Set([cat.name, ...String(cat.name).split(/[\s/、·]+/).filter(Boolean)])];
}

function buildCategoryCorpus(ctx) {
  const title = String(ctx.title || '');
  const url = String(ctx.url || '');
  const hints = Array.isArray(ctx.categoryHints) ? ctx.categoryHints : [];
  const collection = decodeURIComponent((url.match(/\/collections\/([^/?#]+)/i)?.[1] || '').replace(/-/g, ' '));
  return {
    text: [title, collection, ...hints].filter(Boolean).join(' ').toLowerCase(),
    hints
  };
}

function scoreCategory(cat, corpus, hints) {
  let score = 0;
  const reasons = [];
  const keywords = getCategoryKeywords(cat).map(k => k.toLowerCase());

  for (const kw of keywords) {
    if (kw.length < 2) continue;
    if (corpus.includes(kw)) {
      score += kw.length >= 4 ? 12 : 6;
      reasons.push(kw);
    }
  }

  const catName = cat.name.toLowerCase();
  for (const hint of hints) {
    const h = String(hint).toLowerCase();
    if (!h) continue;
    if (h.includes(catName) || catName.includes(h)) {
      score += 28;
      reasons.push(hint);
      continue;
    }
    for (const kw of keywords) {
      if (kw.length < 2) continue;
      if (h.includes(kw) || kw.includes(h)) {
        score += 16;
        reasons.push(hint);
        break;
      }
    }
  }

  return { score, reasons: [...new Set(reasons)].slice(0, 3) };
}

const SKIP_PAGE_CATEGORY = /^(home|shop|all products?|products?|catalog|main|index|search|cart|checkout|account|sign in|login|back|menu)$/i;

/** 页面英文/混合类目 → 中文品类目录名（用于一键新建） */
const PAGE_CATEGORY_RULES = [
  { name: '便携式电源站', emoji: '🔋', test: t => /portable power station|power station|solar generator|portable power|储能|便携电源|移动电源站|generator.*power/i.test(t) },
  { name: '美妆个护', emoji: '💄', test: t => /beauty|skincare|skin scent|fragrance|perfume|makeup|cosmetic|体香|香氛|护肤|美妆/i.test(t) },
  { name: '珠宝首饰', emoji: '💎', test: t => /jewelry|bracelet|necklace|earring|ring|tennis bracelet|手链|项链|戒指|首饰/i.test(t) },
  { name: '服饰配件', emoji: '👕', test: t => /apparel|clothing|legging|activewear|gymwear|服饰|服装|运动服/i.test(t) },
  { name: '3C 数码', emoji: '📱', test: t => /headphone|earbud|speaker|charger|electronics|耳机|音响|充电/i.test(t) },
  { name: '宠物用品', emoji: '🐾', test: t => /pet|dog|cat|collar|harness|宠物|猫|狗/i.test(t) },
  { name: '家居生活', emoji: '🏠', test: t => /home|kitchen|decor|furniture|家居|厨房|家具/i.test(t) }
];

function resolvePrimaryPageCategory(hints, title, url) {
  const corpus = [title, url, ...(hints || [])].join(' ').toLowerCase();
  for (const rule of PAGE_CATEGORY_RULES) {
    if (rule.test(corpus)) return { name: rule.name, emoji: rule.emoji };
  }
  return null;
}

function normalizePageCategoryName(raw) {
  return String(raw || '').trim()
    .replace(/\s+/g, ' ')
    .replace(/^[^\w\u4e00-\u9fff]+|[^\w\u4e00-\u9fff]+$/g, '')
    .split(' ')
    .map(w => {
      if (/^[A-Z]{2,}$/.test(w)) return w;
      if (/[\u4e00-\u9fff]/.test(w)) return w;
      return w.charAt(0).toUpperCase() + w.slice(1).toLowerCase();
    })
    .join(' ');
}

function isValidPageCategoryName(name) {
  if (!name || name.length < 2 || name.length > 40) return false;
  return !SKIP_PAGE_CATEGORY.test(name);
}

function findCategoryByName(name) {
  const key = String(name || '').trim().toLowerCase();
  if (!key) return null;
  return store.categories.find(c => c.name.toLowerCase() === key) || null;
}

function hintCoveredByExistingCategory(name, ranked) {
  const key = name.toLowerCase();
  if (findCategoryByName(name)) return true;
  return ranked.some(r => {
    const catKey = r.name.toLowerCase();
    if (catKey === key || catKey.includes(key) || key.includes(catKey)) return true;
    return r.reasons.some(reason => {
      const rk = reason.toLowerCase();
      return rk === key || rk.includes(key) || key.includes(rk);
    });
  });
}

function derivePageCategoryOptions(hints, ranked, ctx) {
  const options = [];
  const primary = resolvePrimaryPageCategory(hints, ctx?.title || '', ctx?.url || '');
  if (primary && !findCategoryByName(primary.name)) {
    options.push({ name: primary.name, raw: primary.name, emoji: primary.emoji, isPrimary: true });
  }
  /* 不再把面包屑/标签等原始 hint 做成「+ 新建」芯片（易误抽 Pricing_export、Limit: 20 等噪声） */
  return options;
}

function pickCategoryEmoji(name) {
  const t = String(name || '').toLowerCase();
  if (/pet|dog|cat|collar|宠物|狗|猫/.test(t)) return '🐾';
  if (/home|kitchen|decor|家居|厨房|家具/.test(t)) return '🏠';
  if (/phone|headphone|audio|earphone|speaker|数码|耳机|电子|tech/.test(t)) return '📱';
  if (/shirt|dress|bag|wear|apparel|top|legging|sock|服饰|服装|健身|运动|men|women/.test(t)) return '👕';
  if (/sport|outdoor|运动|户外/.test(t)) return '🏃';
  if (/beauty|skin|化妆|美容/.test(t)) return '💄';
  if (/food|snack|食品|drink/.test(t)) return '🍎';
  if (/power|generator|储能|电源|battery/i.test(t)) return '🔋';
  return '📁';
}

function categoriesForAgentPayload() {
  return store.categories
    .filter(c => c.id !== UNCategorized_ID)
    .map(c => ({ id: c.id, name: c.name, emoji: c.emoji, order: c.order ?? 50 }));
}

async function pushCategoriesToAgent({ quiet = false } = {}) {
  const res = await sendMsg('sync-categories-to-agent', { categories: categoriesForAgentPayload() });
  if (!res?.ok && !quiet) toast(`品类未同步 Agent：${res?.error || '请启动 127.0.0.1:5559'}`);
  return res;
}

async function mergeCategoriesFromAgent() {
  const res = await sendMsg('fetch-categories-from-agent', {});
  if (!res?.ok || !Array.isArray(res.categories)) return res;
  let changed = false;
  for (const r of res.categories) {
    const name = String(r.name || '').trim();
    if (!name || name === '未分类') continue;
    let cat = (r.id && store.categories.find(c => c.id === r.id)) || findCategoryByName(name);
    if (!cat) {
      cat = {
        id: r.id || uid(),
        name,
        emoji: r.emoji || pickCategoryEmoji(name),
        order: r.order ?? store.categories.length,
        createdAt: new Date().toISOString()
      };
      store.categories.splice(store.categories.length - 1, 0, cat);
      changed = true;
    } else {
      if (r.emoji && cat.emoji !== r.emoji) { cat.emoji = r.emoji; changed = true; }
      if (typeof r.order === 'number' && cat.order !== r.order) { cat.order = r.order; changed = true; }
    }
  }
  if (changed) {
    store.categories.sort((a, b) => (a.order ?? 50) - (b.order ?? 50));
    saveStore();
    renderCategoryBar();
    renderArchives();
  }
  return res;
}

function promptCustomCategory() {
  const name = prompt('自定义品类名称', '');
  if (!name?.trim()) return;
  const trimmed = normalizePageCategoryName(name);
  if (!isValidPageCategoryName(trimmed)) {
    toast('品类名称无效');
    return;
  }
  adoptPageCategory(trimmed, pickCategoryEmoji(trimmed));
}

function adoptPageCategory(name, emoji) {
  const trimmed = normalizePageCategoryName(name);
  if (!isValidPageCategoryName(trimmed)) {
    toast('品类名称无效');
    return null;
  }

  let cat = findCategoryByName(trimmed);
  let created = false;
  if (!cat) {
    cat = {
      id: uid(),
      name: trimmed,
      emoji: emoji || pickCategoryEmoji(trimmed),
      order: store.categories.length,
      createdAt: new Date().toISOString()
    };
    store.categories.splice(store.categories.length - 1, 0, cat);
    saveStore();
    renderCategoryBar();
    created = true;
    pushCategoriesToAgent({ quiet: true });
    toast('✓ 已添加品类「' + trimmed + '」· 已同步 Agent');
  }

  refreshCategorySelect(cat.id);
  refreshCategorySuggestions(undefined, cat.id);
  if (!created) toast('✓ 已归入「' + trimmed + '」');
  return cat.id;
}

function suggestCategories(ctx) {
  const { text, hints } = buildCategoryCorpus(ctx);
  const ranked = store.categories
    .filter(c => c.id !== UNCategorized_ID)
    .map(cat => {
      const { score, reasons } = scoreCategory(cat, text, hints);
      return { ...cat, score, reasons };
    })
    .filter(c => c.score > 0)
    .sort((a, b) => b.score - a.score);

  const pageOptions = derivePageCategoryOptions(hints, ranked, ctx);
  const primaryPageCategory = resolvePrimaryPageCategory(hints, ctx.title || '', ctx.url || '');
  const existingPrimary = primaryPageCategory ? findCategoryByName(primaryPageCategory.name) : null;

  let bestId = ranked[0]?.id || UNCategorized_ID;
  if (existingPrimary) {
    bestId = existingPrimary.id;
  } else if (primaryPageCategory && !findCategoryByName(primaryPageCategory.name)) {
    bestId = UNCategorized_ID;
  }

  return { ranked, pageOptions, primaryPageCategory, pageLabels: hints.slice(0, 6), bestId };
}

function guessCategory(title, categoryHints = []) {
  return suggestCategories({ title, categoryHints, url: '' }).bestId;
}

function buildCategoryContext(preset = {}) {
  return {
    title: preset?.title ?? document.getElementById('fTitle')?.value ?? currentTab.title ?? '',
    url: preset?.url ?? document.getElementById('fUrl')?.value ?? currentTab.url ?? '',
    categoryHints: preset?.categoryHints ?? currentTab.categoryHints ?? []
  };
}

function renderPageCategoryChip(o, selectedId) {
  const existing = findCategoryByName(o.name);
  if (existing) {
    return `<button type="button" class="cat-chip suggest ${existing.id === selectedId ? 'on' : ''}" data-action="pick-category" data-id="${existing.id}" title="页面类目（已在品类目录中）">${existing.emoji} ${esc(existing.name)}</button>`;
  }
  const tag = o.isPrimary ? '+ 归类到此' : '+ 新建';
  const cls = o.isPrimary ? 'new-cat primary-cat' : 'new-cat';
  const tip = o.isPrimary ? '来自页面品类，点击创建并归入此品类' : '来自页面类目，点击添加至下拉框';
  return `<button type="button" class="cat-chip suggest ${cls}" data-action="pick-page-category" data-name="${esc(o.name)}" data-emoji="${esc(o.emoji)}" title="${tip}">${o.emoji} ${esc(o.name)}<span class="chip-tag">${tag}</span></button>`;
}

function renderCategorySuggestionChips(ranked, pageOptions, selectedId) {
  const el = document.getElementById('fCategorySuggestions');
  if (!el) return;
  let html = '';

  const primaryOpts = pageOptions.filter(o => o.isPrimary);

  if (primaryOpts.length) {
    html += primaryOpts.map(o => renderPageCategoryChip(o, selectedId)).join('');
  }
  if (ranked.length) {
    html += ranked.slice(0, 3).map(c => {
      const tip = c.reasons.length ? `匹配：${c.reasons.join(' · ')}` : '根据页面信息推荐';
      return `<button type="button" class="cat-chip suggest ${c.id === selectedId ? 'on' : ''}" data-action="pick-category" data-id="${c.id}" title="${esc(tip)}">${c.emoji} ${esc(c.name)}</button>`;
    }).join('');
  }
  html += `<button type="button" class="cat-chip suggest add" data-action="prompt-custom-category" title="手动输入品类并同步至 Agent / P03">＋ 自定义</button>`;
  if (!html) {
    html = '<span class="cat-page-hints muted">未识别到页面分类，将根据标题关键词推荐</span>';
  }
  el.innerHTML = html;
}

function refreshCategorySuggestions(preset, selectedId) {
  const ctx = buildCategoryContext(preset);
  const { ranked, pageOptions, bestId } = suggestCategories(ctx);
  const pick = selectedId || bestId;
  refreshCategorySelect(pick);
  renderCategorySuggestionChips(ranked, pageOptions, pick);
  return { ranked, pageOptions, bestId: pick };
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
function isProductPageUrl(url) {
  if (!isValidPageUrl(url)) return false;
  if (/\/products?\//i.test(url)) return true;
  if (/\/\d{5,}\.html(?:\?|$)/i.test(url)) return true;
  return false;
}
function fmtTime(iso) {
  const d = new Date(iso);
  return d.toLocaleString('zh-CN', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}
function typeTag(type) {
  return { page: ['tag-page', '页面'], text: ['tag-text', '文字'], image: ['tag-image', '图片'], screenshot: ['tag-shot', '截图'] }[type] || ['tag-page', '页面'];
}
function typeIcon(type) {
  return { page: '📄', text: '✂️', image: '🖼️', screenshot: '📸' }[type] || '📄';
}

function captureThumbSrc(c) {
  return c.imageData || c.productImage || c.image || '';
}

function renderCaptureThumb(c) {
  const src = captureThumbSrc(c);
  if (!src) {
    return `<div class="cap-thumb cap-thumb-fallback" aria-hidden="true">${typeIcon(c.type)}</div>`;
  }
  return `<div class="cap-thumb"><img src="${esc(src)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.style.display='none';this.nextElementSibling.style.display='flex'"><span class="cap-thumb-fallback cap-thumb-fallback-inline">${typeIcon(c.type)}</span></div>`;
}

function renderArchiveThumb(archive, caps) {
  const cap = caps.find(c => captureThumbSrc(c)) || null;
  if (cap) return renderCaptureThumb(cap);
  return `<div class="cap-thumb cap-thumb-fallback arch-thumb-emoji" aria-hidden="true">${archive.emoji || '📦'}</div>`;
}

function esc(s) {
  return String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
function escAttr(s) {
  return esc(s).replace(/'/g, '&#39;');
}

function formatDomainRegisteredDate(iso) {
  if (!iso) return '';
  try {
    const d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso).slice(0, 10);
    return d.toLocaleDateString('zh-CN');
  } catch (_) {
    return String(iso).slice(0, 10);
  }
}

function renderDomainInfoText(data) {
  const parts = [];
  if (data?.domainRegisteredAt) parts.push(`上线 ${formatDomainRegisteredDate(data.domainRegisteredAt)}`);
  if (data?.domainRegistrantCountryLabel) parts.push(`注册 ${data.domainRegistrantCountryLabel}`);
  const ipText = data?.domainIps || data?.domainIp;
  if (ipText) parts.push(`IP ${ipText}`);
  const line = parts.join(' · ');
  if (line && data?.domainLookupDomain) return `${line} · ${data.domainLookupDomain}`;
  if (line) return line;
  return data?.domainLookupNote || '';
}

function fillDomainInfoFields(data) {
  const regEl = document.getElementById('fDomainRegistered');
  const countryEl = document.getElementById('fDomainCountry');
  if (regEl) {
    regEl.value = data?.domainRegisteredAt
      ? formatDomainRegisteredDate(data.domainRegisteredAt)
      : (data?.domainLookupNote || '');
  }
  if (countryEl) {
    countryEl.value = data?.domainRegistrantCountryLabel
      || (data?.domainCountrySource === 'privacy' ? '隐私保护' : '')
      || (data?.domainLookupNote?.includes('隐私') ? '隐私保护' : '');
  }
  const ipEl = document.getElementById('fDomainIp');
  if (ipEl) ipEl.value = data?.domainIps || data?.domainIp || '';
}
function exportLink(url, label) {
  const u = String(url ?? '').trim();
  if (!u) return esc(label || '—');
  const text = label || u;
  return `<a href="${escAttr(u)}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>`;
}
function pickEmoji(t) {
  if (/dog|pet|collar/i.test(t)) return '🐕';
  if (/cat|feeder/i.test(t)) return '🐱';
  if (/headphone|audio/i.test(t)) return '🎧';
  if (/charger|usb/i.test(t)) return '🔌';
  return '📦';
}

function normalizeProductPath(url) {
  try {
    const u = new URL(url);
    return (u.origin + u.pathname).toLowerCase().replace(/\/+$/, '');
  } catch (_) {
    return String(url || '').split('?')[0].split('#')[0].toLowerCase();
  }
}

function extractVariantIdFromUrl(url) {
  try {
    return new URL(url).searchParams.get('variant') || '';
  } catch (_) {
    return '';
  }
}

function buildCaptureFingerprint(data) {
  const path = normalizeProductPath(data.url);
  if (!path) return '';
  const vid = extractVariantIdFromUrl(data.url);
  if (vid) return `${path}#v=${vid}`;
  const sku = String(data.sku || '').trim().toLowerCase();
  if (sku) return `${path}#sku=${sku}`;
  const model = String(data.variant || data.optionValue || '').trim().toLowerCase();
  const size = String(data.sizes || '').trim().toLowerCase();
  if (model && size && model !== size) return `${path}#${model}#${size}`;
  if (model) return `${path}#${model}`;
  if (size) return `${path}#size=${size}`;
  return path;
}

function findDuplicateCapture(data, excludeId) {
  if (!data?.url) return null;
  const fp = buildCaptureFingerprint(data);
  if (!fp) return null;
  return store.captures.find(c => c.id !== excludeId && buildCaptureFingerprint(c) === fp) || null;
}

function getFormCaptureDraft() {
  return {
    url: document.getElementById('fUrl')?.value.trim() || currentTab.url || '',
    variant: document.getElementById('fVariant')?.value.trim() || '',
    sizes: document.getElementById('fSizes')?.value.trim() || '',
    sku: currentTab.sku || '',
    optionValue: document.getElementById('fVariant')?.value.trim() || ''
  };
}

function getCurrentTabCaptureDraft() {
  return {
    url: currentTab.url || '',
    variant: currentTab.variant || '',
    sizes: currentTab.sizes || '',
    sku: currentTab.sku || '',
    optionValue: currentTab.variant || ''
  };
}

function updateDuplicateIndicator(draft) {
  const dup = draft?.url ? findDuplicateCapture(draft) : null;
  const live = document.querySelector('.live');
  const ctxBar = document.getElementById('ctxBar');
  const dupWarn = document.getElementById('duplicateWarn');
  const submitBtn = document.querySelector('[data-action="submit-capture"]');
  const liveCount = document.getElementById('liveCount');

  if (dup) {
    live?.classList.add('duplicate-alert');
    ctxBar?.classList.add('duplicate-alert');
    if (dupWarn) {
      dupWarn.style.display = 'block';
      const spec = [dup.variant, dup.sizes].filter(Boolean).join(' · ') || '相同规格';
      dupWarn.innerHTML = `⚠ 已收藏过相同型号/尺寸（${esc(spec)}）· ${fmtTime(dup.createdAt)} · 无需重复添加`;
    }
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = '已收藏 · 请勿重复添加';
      submitBtn.classList.add('disabled');
    }
    if (liveCount) {
      if (!liveCount.dataset.baseText) liveCount.dataset.baseText = store.captures.length + ' 收藏';
      liveCount.textContent = '重复提醒';
    }
  } else {
    live?.classList.remove('duplicate-alert');
    ctxBar?.classList.remove('duplicate-alert');
    if (dupWarn) dupWarn.style.display = 'none';
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.textContent = '✓ 确认收藏';
      submitBtn.classList.remove('disabled');
    }
    if (liveCount) {
      liveCount.textContent = liveCount.dataset.baseText || (store.captures.length + ' 收藏');
      delete liveCount.dataset.baseText;
    }
  }
  return dup;
}

function updateStats() {
  const n = store.captures.length;
  const liveCount = document.getElementById('liveCount');
  const isDupAlert = document.querySelector('.live.duplicate-alert');
  if (liveCount && !isDupAlert) liveCount.textContent = n + ' 收藏';
  else if (liveCount && isDupAlert) liveCount.dataset.baseText = n + ' 收藏';
  const sa = document.getElementById('statArchives');
  const su = document.getElementById('statUrls');
  const sv = document.getElementById('statVisits');
  if (sa) sa.textContent = store.archives.length;
  if (su) su.textContent = store.captures.length;
  if (sv) sv.textContent = store.visitLogs.length;
  const st = document.getElementById('statTotal');
  if (st) st.textContent = (store.monitored || []).length;
}

/* ===== 当前页面上下文 ===== */
const CTX_BAR_IDS = {
  collect: { bar: 'ctxBar', title: 'ctxTitle', url: 'ctxUrl', domain: 'ctxDomainInfo', hint: 'ctxHint' },
  adAtc: { bar: 'adAtcCtxBar', title: 'adAtcTitle', url: 'adAtcUrl', domain: 'adAtcDomainInfo', hint: 'adAtcHint' }
};

function renderCtxBarContent(scope) {
  const ids = CTX_BAR_IDS[scope];
  if (!ids) return;
  const titleEl = document.getElementById(ids.title);
  const urlEl = document.getElementById(ids.url);
  const bar = document.getElementById(ids.bar);
  const hint = document.getElementById(ids.hint);
  const domainEl = document.getElementById(ids.domain);
  if (!titleEl || !urlEl) return;

  if (!currentTab.url) {
    titleEl.textContent = '— 未检测到页面 —';
    urlEl.textContent = scope === 'collect'
      ? '请切换到商品页或 Google Ads Transparency，再打开 Side Panel'
      : '请切换到 Google Ads Transparency 页面';
    if (domainEl) domainEl.textContent = '';
    if (bar) bar.style.borderColor = 'rgba(255,45,120,.35)';
    if (hint) hint.textContent = '';
    if (scope === 'collect') updateDuplicateIndicator(null);
    return;
  }

  titleEl.textContent = currentTab.title || '未命名页面';
  const pricePart = currentTab.price ? ` · ${currentTab.price}` : '';
  const fieldLabels = resolveCaptureFieldLabels({
    optionLabel: currentTab.optionLabel,
    variantDetails: currentTab.variantDetails,
    url: currentTab.url,
    title: currentTab.title,
    categoryHints: currentTab.categoryHints,
    variant: currentTab.variant
  });
  const varPart = currentTab.variant ? ` · ${fieldLabels.variantLabel} ${currentTab.variant}` : '';
  const sizePart = currentTab.sizes && fieldLabels.showSizes
    ? ` · ${fieldLabels.sizesLabel} ${currentTab.sizes.slice(0, 40)}${currentTab.sizes.length > 40 ? '…' : ''}`
    : '';
  const reviewPart = currentTab.reviewSummary?.display ? ` · ${currentTab.reviewSummary.display}` : '';
  const srcNote = currentTab.source === 'last-valid' ? '（已自动切换到最近浏览的商品页）' : '';
  const onAgentDemo = hasAgentDemoAvailable() && (currentTab.isAgentDemo || isAgentConsoleUrl(currentTab.url));
  const onAtc = !onAgentDemo && (currentTab.isAtc || isAtcUrl(currentTab.url));
  if (bar) bar.style.display = (scope === 'collect' && onAgentDemo) ? 'none' : 'block';
  const conf = currentTab.confidence || 0;
  const confLabel = onAgentDemo
    ? '本地 Agent 控制台 · 请切换到「广告」标签'
    : onAtc
      ? (scope === 'adAtc'
        ? '广告情报页 · 请用下方「一键采集广告」'
        : '广告情报页 · 请切换到左侧「广告」标签采集')
      : (conf >= 80 ? '识别可靠' : conf >= 50 ? '部分识别' : conf > 0 ? '识别较弱，请核对' : '');
  urlEl.textContent = onAtc
    ? `${currentTab.platform}${srcNote}\n${currentTab.url}`
    : `${currentTab.platform}${pricePart}${varPart}${sizePart}${reviewPart}${srcNote}\n${currentTab.url}`;
  if (domainEl) {
    const domainText = renderDomainInfoText(currentTab);
    domainEl.textContent = domainText;
    domainEl.className = 'ctx-domain' + (domainText && !currentTab.domainRegisteredAt ? ' muted' : '');
  }
  if (bar) {
    bar.style.borderColor = onAgentDemo
      ? 'rgba(168,85,247,.35)'
      : (onAtc ? 'rgba(0,229,255,.35)' : (conf >= 50 ? 'rgba(0,229,255,.28)' : 'rgba(255,200,0,.35)'));
  }
  const catSuggest = currentTab.title || currentTab.categoryHints?.length
    ? suggestCategories({ title: currentTab.title, url: currentTab.url, categoryHints: currentTab.categoryHints || [] })
    : null;
  const catLabel = catSuggest?.primaryPageCategory && !findCategoryByName(catSuggest.primaryPageCategory.name)
    ? `页面品类：${catSuggest.primaryPageCategory.emoji} ${catSuggest.primaryPageCategory.name}（点击归类）`
    : (catSuggest?.ranked?.[0]
      ? `建议品类：${catSuggest.ranked[0].emoji} ${catSuggest.ranked[0].name}`
      : (catSuggest?.pageOptions?.[0]
        ? `页面类目：${catSuggest.pageOptions[0].name}（可新建）`
        : (currentTab.categoryHints?.length ? `页面类目：${currentTab.categoryHints.slice(0, 3).join(' › ')}` : '')));

  const dup = scope === 'collect' ? updateDuplicateIndicator(getCurrentTabCaptureDraft()) : null;
  const dupLabel = dup ? '⚠ 相同型号/尺寸已收藏' : '';
  const domainNote = currentTab.domainLookupNote && currentTab.domainCountrySource === 'privacy'
    ? currentTab.domainLookupNote
    : '';

  if (hint) {
    const srcLabel = (onAtc || onAgentDemo)
      ? ''
      : (currentTab.extractSource && currentTab.extractSource !== 'atc-page' ? `来源: ${currentTab.extractSource}` : '');
    hint.textContent = [dupLabel, srcNote, confLabel, (onAtc || onAgentDemo) ? null : catLabel, domainNote, srcLabel].filter(Boolean).join(' · ');
    hint.style.color = dup ? 'var(--alert)' : (onAgentDemo || onAtc || conf >= 50 ? 'var(--cyan)' : 'var(--alert)');
  }
}

function renderCtxBar() {
  renderCtxBarContent('collect');
}

function isSizeOptionLabel(label) {
  return /^(size|sizes|尺码|规格|length|ring size|bracelet size|women'?s sizes|men'?s sizes)$/i.test(String(label || '').trim());
}

function mapOptionLabel(name) {
  const key = String(name || '').trim().toLowerCase();
  const MAP = {
    size: '尺码', sizes: '尺码', 尺码: '尺码', 规格: '规格',
    "women's sizes": '女码', "men's sizes": '男码',
    color: '颜色', colour: '颜色', 颜色: '颜色',
    material: '材质', stone: '宝石', option: '型号',
    style: '款式', length: '长度', width: '宽度'
  };
  if (MAP[key]) return MAP[key];
  if (/[\u4e00-\u9fff]/.test(String(name || ''))) return String(name).trim();
  if (!name || key === 'title') return '';
  return String(name).trim();
}

function resolveCaptureFieldLabels(ctx) {
  const optionLabel = String(ctx.optionLabel || '').trim();
  const optLower = optionLabel.toLowerCase();
  const url = ctx.url || '';
  const title = ctx.title || '';
  const hints = ctx.categoryHints || [];
  const variantDetails = ctx.variantDetails || [];
  const variantRaw = ctx.variant || '';

  const catCtx = suggestCategories({ title, url, categoryHints: hints });
  const categoryName = catCtx.primaryPageCategory?.name || catCtx.ranked[0]?.name || resolvePrimaryPageCategory(hints, title, url)?.name || '';

  const hasMatStone = /material=|stone=/i.test(url) || (/gold|silver|diamond|sapphire/i.test(variantRaw) && categoryName === '珠宝首饰');
  const isBundle = variantDetails.length > 1 && !isSizeOptionLabel(optionLabel);

  let variantLabel = '变体';
  let sizesLabel = '尺码';
  let showSizes = true;

  if (isBundle || optLower === 'option' || categoryName === '便携式电源站') {
    variantLabel = '型号';
    showSizes = false;
  } else if (hasMatStone || optLower === 'material' || categoryName === '珠宝首饰') {
    variantLabel = '材质';
    sizesLabel = '尺码';
  } else if (optLower === 'color' || optLower === 'colour') {
    variantLabel = '颜色';
    sizesLabel = '尺码';
  } else if (optLower === 'stone') {
    variantLabel = '宝石';
    sizesLabel = '尺码';
  } else if (isSizeOptionLabel(optionLabel)) {
    variantLabel = /women'?s sizes|men'?s sizes/i.test(optionLabel) ? '颜色' : '变体';
    sizesLabel = mapOptionLabel(optionLabel) || '尺码';
  } else if (categoryName === '3C 数码') {
    variantLabel = '颜色';
    sizesLabel = '规格';
  } else if (categoryName === '服饰配件') {
    variantLabel = '颜色';
    sizesLabel = '尺码';
  } else if (categoryName === '家居生活') {
    variantLabel = '规格';
    sizesLabel = '尺码';
  } else if (optionLabel && optionLabel !== 'Title') {
    const mapped = mapOptionLabel(optionLabel);
    variantLabel = mapped || '变体';
    sizesLabel = isSizeOptionLabel(optionLabel) ? '尺码' : '规格';
  }

  if (isBundle) {
    variantLabel = mapOptionLabel(optionLabel) || '型号';
    showSizes = false;
  }

  return { variantLabel, sizesLabel, showSizes, specListLabel: '型号价格' };
}

function applyCaptureFieldLabels(ctx) {
  const labels = resolveCaptureFieldLabels(ctx);
  const fVarLabel = document.getElementById('fVariantLabel');
  const fSizeLabel = document.getElementById('fSizesLabel');
  const fSpecLabel = document.getElementById('fSpecPriceLabel');
  const fVarRow = document.getElementById('fVariant')?.closest('.field');
  const fSizeRow = document.getElementById('fSizesField');

  if (fVarLabel) fVarLabel.textContent = labels.variantLabel;
  if (fSizeLabel) fSizeLabel.textContent = labels.sizesLabel;
  if (fSpecLabel) {
    let hint = fSpecLabel.querySelector('.label-hint');
    if (!hint) {
      hint = document.createElement('span');
      hint.className = 'label-hint';
      hint.textContent = '导出时每行一个规格';
    }
    fSpecLabel.textContent = labels.specListLabel + ' ';
    fSpecLabel.appendChild(hint);
  }
  if (fVarRow) fVarRow.style.display = '';
  if (fSizeRow) fSizeRow.style.display = labels.showSizes ? '' : 'none';
  return labels;
}

/* ===== 采集表单 ===== */
async function openSaveModal(type, preset) {
  if (type === 'page' && !preset && isExt) {
    toast('正在读取当前页面…');
    await getActiveTab();
    if (!currentTab.url) {
      toast('请切换到商品页后再收藏（当前标签无效）');
      return;
    }
  }

  pendingType = type;
  pendingImage = preset?.imageData || null;
  pendingScreenshot = null;

  const titles = { page: '解析并保存商品', text: '保存划选文字', image: '保存图片', screenshot: '保存截图' };
  document.getElementById('modalTitle').textContent = titles[type] || '收藏到选品库';

  if (preset?.image) currentTab = { ...currentTab, image: preset.image };
  else if (preset?.imageUrl && type === 'image') currentTab = { ...currentTab, image: preset.imageUrl };

  const t = preset?.title || (type === 'text' ? '「GPS tracking collar for dogs」' : (currentTab.title || (!isExt ? FALLBACK_PAGE.title : '')));
  const u = preset?.url || currentTab.url || (!isExt ? FALLBACK_PAGE.url : '');
  const p = preset?.platform || (currentTab.platform !== 'Other' ? currentTab.platform : detectPlatform(u));
  const priceRaw = preset?.price || currentTab.price || '';
  const variantDetails = preset?.variantDetails || currentTab.variantDetails || [];
  const optionLabel = preset?.optionLabel || currentTab.optionLabel || '';
  let variantRaw = preset?.variant || currentTab.variant || '';
  if (variantRaw.length > 48 && variantDetails.length && (preset?.url || u)) {
    try {
      const vid = new URL(preset?.url || u).searchParams.get('variant');
      const matched = vid && variantDetails.find(v => String(v.variantId) === vid || String(v.variantId).endsWith(vid));
      if (matched) variantRaw = matched.name;
    } catch (_) {}
  }
  const sizesRaw = isSizeOptionLabel(optionLabel)
    ? (preset?.sizes || currentTab.sizes || '')
    : '';

  document.getElementById('fTitle').value = t;
  document.getElementById('fUrl').value = u;
  fillDomainInfoFields({
    domainRegisteredAt: preset?.domainRegisteredAt || currentTab.domainRegisteredAt,
    domainRegistrantCountryLabel: preset?.domainRegistrantCountryLabel || currentTab.domainRegistrantCountryLabel,
    domainCountrySource: preset?.domainCountrySource || currentTab.domainCountrySource,
    domainIp: preset?.domainIp || currentTab.domainIp,
    domainIps: preset?.domainIps || currentTab.domainIps,
    domainLookupDomain: preset?.domainLookupDomain || currentTab.domainLookupDomain,
    domainLookupNote: preset?.domainLookupNote || currentTab.domainLookupNote
  });
  document.getElementById('fPlatform').value = p !== 'Other' ? p : (currentTab.platform && currentTab.platform !== 'Other' ? currentTab.platform : FALLBACK_PAGE.platform);
  document.getElementById('fPrice').value = priceRaw;
  const fVar = document.getElementById('fVariant');
  const fSize = document.getElementById('fSizes');
  if (fVar) fVar.value = variantRaw;
  if (fSize) fSize.value = sizesRaw;
  const fDesc = document.getElementById('fDescription');
  const descRaw = preset?.description || currentTab.description || '';
  if (fDesc) fDesc.value = descRaw;
  const fDescField = document.getElementById('fDescriptionField');
  if (fDescField) fDescField.style.display = descRaw ? '' : 'none';
  const reviewSummary = preset?.reviewSummary || currentTab.reviewSummary || null;
  const reviewItems = preset?.reviewItems || currentTab.reviewItems || [];
  const fReviewRating = document.getElementById('fReviewRating');
  const fReviewCount = document.getElementById('fReviewCount');
  if (fReviewRating) {
    fReviewRating.value = reviewSummary?.rating != null
      ? `${Number(reviewSummary.rating).toFixed(1)}★`
      : '';
  }
  if (fReviewCount) {
    fReviewCount.value = reviewSummary?.count != null ? String(reviewSummary.count) : '';
  }
  renderReviewList(reviewItems);
  applyCaptureFieldLabels({
    optionLabel,
    variantDetails,
    url: u,
    title: t,
    categoryHints: preset?.categoryHints || currentTab.categoryHints || [],
    variant: variantRaw
  });
  renderSpecPriceList(variantDetails, variantRaw);
  const exportOnlyEl = document.getElementById('fExportCurrentVariant');
  if (exportOnlyEl) {
    exportOnlyEl.checked = preset?.exportCurrentVariantOnly ?? false;
  }
  document.getElementById('fSource').value = preset?.sourceContext || (type === 'text' ? '划选文字 · 右键收藏' : '右键菜单收藏');
  document.getElementById('fNote').value = preset?.note || (type === 'image' && preset?.imageUrl ? '图片地址：' + preset.imageUrl : '');

  refreshCategorySuggestions({
    title: t,
    url: u,
    categoryHints: preset?.categoryHints || currentTab.categoryHints || []
  });
  document.getElementById('saveModal').classList.add('show');
  const dup = updateDuplicateIndicator(getFormCaptureDraft());
  const conf = preset?.confidence ?? currentTab.confidence ?? 0;
  if (dup) toast('⚠ 相同型号/尺寸已收藏，无需重复添加');
  else if (conf > 0 && conf < 50) toast('⚠ 自动识别不完整，请核对价格/产品标题');
  else if (!priceRaw && t) toast('未识别到价格，请手动填写');
}
function closeSaveModal() {
  document.getElementById('saveModal').classList.remove('show');
  updateDuplicateIndicator(getCurrentTabCaptureDraft());
}
function refreshCategorySelect(selectedId) {
  const sel = document.getElementById('fCategory');
  sel.innerHTML = store.categories.map(c =>
    `<option value="${c.id}" ${c.id === selectedId ? 'selected' : ''}>${c.emoji} ${esc(c.name)}</option>`
  ).join('');
}
function formatReviewItemsExport(items) {
  return (Array.isArray(items) ? items : []).slice(0, 5).map(item => {
    const stars = item.rating != null ? `${item.rating}★` : '';
    const head = [item.author, stars].filter(Boolean).join(' ');
    const text = String(item.body || item.title || '').slice(0, 120);
    return head ? `${head}: ${text}` : text;
  }).filter(Boolean).join(' | ');
}

function renderReviewList(items) {
  const wrap = document.getElementById('fReviewField');
  const list = document.getElementById('fReviewList');
  if (!wrap || !list) return;
  const rows = Array.isArray(items) ? items : [];
  const hasSummary = !!(
    document.getElementById('fReviewRating')?.value.trim()
    || document.getElementById('fReviewCount')?.value.trim()
  );
  if (!hasSummary && !rows.length) {
    wrap.style.display = 'none';
    list.innerHTML = '';
    return;
  }
  wrap.style.display = '';
  if (!rows.length) {
    list.innerHTML = '<div class="review-empty">已读取评分汇总，页面未加载详细评价内容</div>';
    return;
  }
  list.innerHTML = rows.map(item => {
    const stars = item.rating != null ? `<span class="review-stars">${'★'.repeat(Math.round(item.rating))}${'☆'.repeat(Math.max(0, 5 - Math.round(item.rating)))}</span>` : '';
    const meta = [item.author, item.date].filter(Boolean).join(' · ');
    const title = item.title && item.title !== item.body ? `<div class="review-title">${esc(item.title)}</div>` : '';
    return `<div class="review-row">${stars}<div class="review-body"><div class="review-meta">${esc(meta)}</div>${title}<div class="review-text">${esc(item.body || item.title || '')}</div></div></div>`;
  }).join('');
  const hint = document.getElementById('fReviewCountHint');
  if (hint) {
    hint.textContent = rows.length
      ? `已读取 ${rows.length} 条评价正文 · 收藏后写入 Agent（最多 500 条/次）`
      : '';
  }
}

function renderSpecPriceList(details, selectedName) {
  const wrap = document.getElementById('fSpecPriceField');
  const list = document.getElementById('fSpecPriceList');
  const exportWrap = document.getElementById('fExportCurrentVariantWrap');
  if (!wrap || !list) return;
  const items = Array.isArray(details) ? details : [];
  if (items.length <= 1) {
    wrap.style.display = 'none';
    list.innerHTML = '';
    if (exportWrap) exportWrap.style.display = 'none';
    return;
  }
  wrap.style.display = '';
  if (exportWrap) exportWrap.style.display = '';
  const sel = selectedName || document.getElementById('fVariant')?.value || currentTab.variant || '';
  list.innerHTML = items.map(d => {
    const on = sel && (sel === d.name || d.name.includes(sel) || sel.includes(d.name));
    const was = d.compareAt ? `<span class="spec-was">${esc(d.compareAt)}</span>` : '';
    const thumb = d.image
      ? `<span class="spec-thumb"><img src="${escAttr(d.image)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.parentElement.classList.add('spec-thumb-fallback')"></span>`
      : `<span class="spec-thumb spec-thumb-fallback" aria-hidden="true">▣</span>`;
    return `<div class="spec-price-row ${on ? 'on' : ''}">${thumb}<span class="spec-name">${esc(d.name)}</span><span class="spec-price">${esc(d.price)}</span>${was}</div>`;
  }).join('');
}

async function submitCapture() {
  const title = document.getElementById('fTitle').value.trim() || '未命名';
  const url = document.getElementById('fUrl').value.trim() || (currentTab.url || FALLBACK_PAGE.url);
  const draft = {
    url,
    variant: document.getElementById('fVariant')?.value.trim() || '',
    sizes: document.getElementById('fSizes')?.value.trim() || '',
    sku: currentTab.sku || '',
    optionValue: document.getElementById('fVariant')?.value.trim() || ''
  };
  const dup = findDuplicateCapture(draft);
  if (dup) {
    updateDuplicateIndicator(draft);
    toast('⚠ 相同型号/尺寸已收藏，无需重复添加');
    return;
  }

  if (pendingScreenshot) {
    pendingImage = pendingScreenshot;
    pendingScreenshot = null;
  }
  const cap = {
    id: uid(), type: pendingType, title, url,
    siteDomain: rootDomainFromUrl(url),
    platform: document.getElementById('fPlatform').value,
    priceAtCapture: document.getElementById('fPrice').value.trim(),
    variant: document.getElementById('fVariant')?.value.trim() || '',
    sizes: document.getElementById('fSizes')?.value.trim() || '',
    optionLabel: currentTab.optionLabel || '',
    optionValue: document.getElementById('fVariant')?.value.trim() || '',
    optionValues: document.getElementById('fSizes')?.value.trim() || '',
    sku: currentTab.sku || '',
    variantDetails: Array.isArray(currentTab.variantDetails) ? currentTab.variantDetails : [],
    exportCurrentVariantOnly: !!document.getElementById('fExportCurrentVariant')?.checked,
    description: document.getElementById('fDescription')?.value.trim() || '',
    reviewSummary: currentTab.reviewSummary || null,
    reviewItems: Array.isArray(currentTab.reviewItems) ? currentTab.reviewItems : [],
    domainRegisteredAt: currentTab.domainRegisteredAt || '',
    domainRegistrantCountry: currentTab.domainRegistrantCountry || '',
    domainRegistrantCountryLabel: currentTab.domainRegistrantCountryLabel || '',
    domainCountrySource: currentTab.domainCountrySource || '',
    domainIp: currentTab.domainIp || '',
    domainIps: currentTab.domainIps || '',
    domainLookupDomain: currentTab.domainLookupDomain || '',
    sourceContext: document.getElementById('fSource').value.trim(),
    note: document.getElementById('fNote').value.trim(),
    productImage: (() => {
      if (pendingImage) return '';
      if (currentTab.image) return currentTab.image;
      if (pendingType === 'image') {
        const note = document.getElementById('fNote')?.value.trim() || '';
        const m = note.match(/^图片地址：(\S+)/);
        if (m) return m[1];
      }
      return '';
    })(),
    imageData: pendingImage || null,
    archiveId: null,
    createdAt: new Date().toISOString(),
    lastVisitedAt: null
  };
  const categoryId = document.getElementById('fCategory').value || guessCategory(title, currentTab.categoryHints || []);
  const cat = getCategory(categoryId);
  cap.categoryId = categoryId;
  cap.categoryName = cat?.name && cat.id !== UNCategorized_ID ? cat.name : '';
  const arch = {
    id: uid(), name: title.slice(0, 40), emoji: pickEmoji(title),
    categoryId, captureIds: [cap.id], createdAt: cap.createdAt
  };
  store.archives.unshift(arch);
  cap.archiveId = arch.id;
  store.captures.unshift(cap);
  saveStore();
  closeSaveModal();
  renderRecentCaptures();
  renderCategoryBar();
  renderArchives();
  toast('✓ 已收藏 · 正在写入 Agent…');
  const synced = await syncCaptureToAgent(cap, { quiet: true });
  if (synced.ok) {
    const verb = synced.added ? '已入库' : '已更新';
    toast(`✓ ${verb} · ${title.slice(0, 24)} · P02/P03 可见`);
  } else {
    toast(`✓ 已收藏（本地）· Agent 未连接，请启动 start.bat 后点「同步 Agent ↑」`);
  }
  const pastePreview = document.getElementById('pastePreview');
  const pasteHint = document.getElementById('pasteHint');
  if (pastePreview) pastePreview.innerHTML = '';
  if (pasteHint) pasteHint.style.display = '';
}

/* ===== 粘贴截图 ===== */
function focusPasteZone() {
  document.getElementById('pasteZone').focus();
  document.getElementById('pasteZone').classList.add('active');
  toast('请按 Ctrl+V 粘贴截图');
}
function onPaste(e) {
  const items = e.clipboardData?.items;
  if (!items) return;
  for (const item of items) {
    if (item.type.startsWith('image/')) {
      e.preventDefault();
      const blob = item.getAsFile();
      const reader = new FileReader();
      reader.onload = () => {
        pendingImage = reader.result;
        document.getElementById('pasteHint').style.display = 'none';
        document.getElementById('pastePreview').innerHTML = `<img src="${reader.result}" alt="paste">`;
        openSaveModal('screenshot', { imageData: reader.result });
      };
      reader.readAsDataURL(blob);
      return;
    }
  }
}
function capturePageScreenshot() {
  toast('正在截取页面…');
  Promise.resolve(isExt ? getActiveTab() : null).then(() => captureTab()).then(dataUrl => {
    document.getElementById('toastMsg').textContent = dataUrl ? '✓ 截取完成' : '⚠ 截取失败（请重试）';
    pendingScreenshot = dataUrl;
    document.getElementById('modalTitle').textContent = '保存页面截图';
    document.getElementById('fTitle').value = (currentTab.title || FALLBACK_PAGE.title) + ' · 截图';
    document.getElementById('fUrl').value = currentTab.url || FALLBACK_PAGE.url;
    document.getElementById('fPlatform').value = currentTab.platform !== 'Other' ? currentTab.platform : 'Shopify';
    document.getElementById('fPrice').value = document.getElementById('fPrice').value || '';
    document.getElementById('fSource').value = 'Side Panel 页面截图按钮';
    document.getElementById('fNote').value = '';
    refreshCategorySuggestions();
    document.getElementById('saveModal').classList.add('show');
    setTimeout(() => document.getElementById('toast').classList.remove('show'), 1400);
  });
}

/* ===== 最近采集 / 档案 ===== */
function renderRecentCaptures() {
  const el = document.getElementById('recentCaptures');
  const countEl = document.getElementById('recentCapturesCount');
  if (!store.captures.length) {
    if (countEl) countEl.textContent = '';
    el.innerHTML = '<div class="empty"><div class="e-ico">📥</div>还没有采集记录<br><small style="font-size:9px;margin-top:4px;display:block">在商品页点击「解析并保存当前商品」，或右键「收藏此页面到商擎 AI」</small></div>';
    return;
  }
  if (countEl) countEl.textContent = `(${store.captures.length})`;
  el.innerHTML = store.captures.map(c => {
    const [cls, lbl] = typeTag(c.type);
    const catLabel = getArchiveCategoryLabel(c.archiveId);
    const inRadar = isCaptureInRadar(c);
    return `<div class="cap-item" data-action="show-capture-detail" data-id="${c.id}">
      ${renderCaptureThumb(c)}
      <div class="cap-main">
        <div class="cap-title">${esc(c.title)}</div>
        <div class="cap-meta">${esc(c.platform)} · ${fmtTime(c.createdAt)}${c.priceAtCapture ? ' · ' + esc(c.priceAtCapture) : ''}${c.variant ? ' · ' + esc(c.variant) : ''}${c.sizes ? ' · ' + esc(c.sizes) : ''}${catLabel ? ' · ' + esc(catLabel) : ''}</div>
        ${c.note ? `<div class="cap-note">💬 ${esc(c.note)}</div>` : ''}
      </div>
      <div class="cap-actions">
        <span class="cap-tag ${cls}">${lbl}</span>
        <button type="button" class="cap-radar-btn ${inRadar ? 'on' : ''}" data-action="add-capture-to-radar" data-id="${c.id}" title="${inRadar ? '已在商擎 AI' : '加入商擎 AI'}" aria-label="加入商擎 AI">📡</button>
        <button type="button" class="cap-delete-btn" data-action="delete-capture" data-id="${c.id}" title="删除采集" aria-label="删除采集">🗑</button>
      </div>
    </div>`;
  }).join('');
}

async function deleteCapture(captureId, options = {}) {
  const c = store.captures.find(x => x.id === captureId);
  if (!c) return false;
  if (!options.skipConfirm) {
    const label = (c.title || c.url || '此采集').slice(0, 40);
    if (!confirm(`确定删除「${label}」？\n\n将从最近采集、商擎 AI、Agent（P02/P03）及 demo 页一并移除。`)) return false;
  }
  const agentRes = await deleteCaptureFromAgent(captureId, { quiet: true });
  const archId = c.archiveId;
  const radarRemoved = removeMonitoredForCapture(c);
  store.captures = store.captures.filter(x => x.id !== captureId);
  store.visitLogs = (store.visitLogs || []).filter(l => l.captureId !== captureId);
  if (archId) {
    const arch = store.archives.find(a => a.id === archId);
    if (arch) {
      arch.captureIds = arch.captureIds.filter(id => id !== captureId);
      if (!arch.captureIds.length) {
        store.archives = store.archives.filter(a => a.id !== archId);
        if (selectedArchiveId === archId) selectedArchiveId = null;
      }
    }
  }
  saveStore();
  updateStats();
  renderRecentCaptures();
  renderCategoryBar();
  renderArchives();
  renderRadar();
  const radarNote = radarRemoved ? ` · 雷达-${radarRemoved}` : '';
  toast(agentRes.ok
    ? `✓ 已删除 · 本地 + 雷达 + demo${agentRes.deleted ? '' : '（库中无记录）'}${radarNote}`
    : `✓ 已删除（本地 + 雷达${radarNote}）· Agent 未连接`);
  return true;
}

function isCaptureInRadar(capture) {
  if (!capture?.url) return false;
  const key = captureUrlKey(capture.url);
  return (store.monitored || []).some(m => captureUrlKey(m.url) === key);
}

async function addCaptureToRadar(captureId, options = {}) {
  const c = store.captures.find(x => x.id === captureId);
  if (!c) return false;
  addToMonitored({
    title: c.title,
    url: c.url,
    platform: c.platform,
    price: c.priceAtCapture,
    variant: c.variant
  }, { ...options, silent: true });
  const synced = await syncCaptureToAgent(c, { quiet: true });
  toast(synced.ok ? '✓ 已加入商擎 AI · 已入库 P02/P03' : '✓ 已加入雷达 · Agent 未连接');
  return true;
}

function addToMonitored(data, options = {}) {
  const { switchToRadar = true, refreshRecent = false, silent = false } = options;
  if (!data?.url) {
    if (!silent) toast('无法读取商品 URL');
    return false;
  }
  store.monitored = store.monitored || [];
  const urlKey = captureUrlKey(data.url);
  if (store.monitored.some(m => captureUrlKey(m.url) === urlKey)) {
    if (!silent) toast('该页面已在商擎 AI');
    if (switchToRadar) switchView('radar');
    if (refreshRecent) renderRecentCaptures();
    return false;
  }
  const item = {
    id: uid(),
    emoji: pickEmoji(data.title),
    name: (data.title || '未命名').slice(0, 60),
    price: data.price || '—',
    url: data.url,
    platform: data.platform || 'Other',
    meta: '待检查 · 6h',
    badge: 'b-none', badgeTxt: '无变化', cls: '',
    t: 't1', variants: data.variant || '—', stock: '—',
    history: [], dates: [],
    createdAt: new Date().toISOString()
  };
  store.monitored.unshift(item);
  selectedMonitorId = item.id;
  saveStore();
  renderRadar();
  if (refreshRecent) renderRecentCaptures();
  if (switchToRadar) switchView('radar');
  if (!silent) toast('✓ 已加入商擎 AI');
  return true;
}
function showCaptureDetail(id) {
  const c = store.captures.find(x => x.id === id);
  if (!c?.archiveId) return;
  switchView('archive');
  selectedArchiveId = c.archiveId;
  renderArchives();
  openArchiveDetailModal(c.archiveId);
}

function renderCategoryBar() {
  const bar = document.getElementById('categoryBar');
  if (!bar) return;
  if (selectedCategoryId !== 'all' && !countArchivesInCategory(selectedCategoryId)) {
    selectedCategoryId = 'all';
  }
  const total = store.archives.length;
  let html = `<div class="cat-chip ${selectedCategoryId === 'all' ? 'on' : ''}" data-action="filter-category" data-cat="all">
    📋 全部 <span class="cnt">${total}</span></div>`;
  store.categories.forEach(c => {
    const n = countArchivesInCategory(c.id);
    if (n === 0) return;
    html += `<div class="cat-chip ${selectedCategoryId === c.id ? 'on' : ''}" data-action="filter-category" data-cat="${c.id}">
      ${c.emoji} ${esc(c.name)} <span class="cnt">${n}</span></div>`;
  });
  bar.innerHTML = html;
}
function filterCategory(id) {
  selectedCategoryId = id;
  selectedArchiveId = null;
  closeArchiveDetailModal();
  renderCategoryBar();
  renderArchives();
}
function toggleCategoryFolder(id) {
  if (collapsedCategories.has(id)) collapsedCategories.delete(id);
  else collapsedCategories.add(id);
  renderArchives();
}
let categoryManageEditId = null;
let categoryManageDeleteId = null;

function openCategoryManage() {
  categoryManageEditId = null;
  categoryManageDeleteId = null;
  renderCategoryManageList();
  document.getElementById('categoryModal').classList.add('show');
  requestAnimationFrame(() => document.getElementById('newCatName')?.focus());
}
function closeCategoryManage() {
  categoryManageEditId = null;
  categoryManageDeleteId = null;
  document.getElementById('categoryModal').classList.remove('show');
}
function renderCategoryManageList() {
  const el = document.getElementById('categoryManageList');
  if (!el) return;
  const custom = store.categories.filter(c => c.id !== UNCategorized_ID);
  const rows = custom.map(c => {
    const n = countArchivesInCategory(c.id);
    if (categoryManageEditId === c.id) {
      return `<div class="cat-manage-row cat-manage-row--edit" data-cat-id="${esc(c.id)}">
        <input class="cat-manage-emoji-inp" maxlength="4" value="${esc(c.emoji)}" data-cat-edit-emoji="${esc(c.id)}" aria-label="图标">
        <input class="cat-manage-name-inp" value="${esc(c.name)}" data-cat-edit-name="${esc(c.id)}" aria-label="品类名称">
        <button type="button" class="btn-xs-inline primary" data-action="save-category-edit" data-id="${esc(c.id)}">保存</button>
        <button type="button" class="btn-xs-inline" data-action="cancel-category-edit">取消</button>
      </div>`;
    }
    if (categoryManageDeleteId === c.id) {
      const hint = n ? `${n} 个档案将移入「未分类」` : '该品类下暂无档案';
      return `<div class="cat-manage-row cat-manage-row--danger">
        <div class="cat-manage-danger-msg">确认删除「${esc(c.name)}」？${esc(hint)}</div>
        <button type="button" class="btn-xs-inline danger" data-action="confirm-delete-category" data-id="${esc(c.id)}">删除</button>
        <button type="button" class="btn-xs-inline" data-action="cancel-delete-category">取消</button>
      </div>`;
    }
    return `<div class="cat-manage-row">
      <span class="cat-ico">${c.emoji}</span>
      <span class="cat-name">${esc(c.name)} <span style="color:var(--txt-dim);font-weight:400">(${n})</span></span>
      <span class="cat-manage-actions">
        <button type="button" title="编辑" data-action="start-category-edit" data-id="${esc(c.id)}">✏️</button>
        <button type="button" class="cat-manage-btn-danger" title="删除" data-action="delete-category" data-id="${esc(c.id)}">🗑</button>
      </span>
    </div>`;
  }).join('');
  const unc = getCategory(UNCategorized_ID);
  const uncN = countArchivesInCategory(UNCategorized_ID);
  const uncFoot = unc
    ? `<div class="cat-manage-unc">${unc.emoji} ${esc(unc.name)} · 系统保留 · 当前 ${uncN} 个档案（不可删除）</div>`
    : '';
  el.innerHTML = (rows || '<div class="empty" style="padding:16px">暂无品类 · 上方添加第一个</div>') + uncFoot;
  if (categoryManageEditId) {
    const nameInp = el.querySelector(`[data-cat-edit-name="${CSS.escape(categoryManageEditId)}"]`);
    nameInp?.focus();
    nameInp?.select();
  }
}
function startCategoryEdit(id) {
  const c = getCategory(id);
  if (!c || id === UNCategorized_ID) return;
  categoryManageDeleteId = null;
  categoryManageEditId = id;
  renderCategoryManageList();
}
function cancelCategoryEdit() {
  categoryManageEditId = null;
  renderCategoryManageList();
}
function saveCategoryEdit(id) {
  const c = getCategory(id);
  if (!c || id === UNCategorized_ID) return;
  const row = document.querySelector(`.cat-manage-row--edit[data-cat-id="${CSS.escape(id)}"]`);
  const emoji = row?.querySelector('[data-cat-edit-emoji]')?.value.trim() || c.emoji;
  const name = row?.querySelector('[data-cat-edit-name]')?.value.trim() || '';
  if (!name) { toast('请输入品类名称'); return; }
  if (store.categories.some(x => x.id !== id && x.name === name)) { toast('品类名称已存在'); return; }
  c.name = name;
  c.emoji = emoji || '📁';
  categoryManageEditId = null;
  saveStore();
  renderCategoryManageList();
  renderCategoryBar();
  renderArchives();
  if (document.getElementById('saveModal')?.classList.contains('show')) {
    refreshCategorySelect(c.id);
    refreshCategorySuggestions(undefined, c.id);
  }
  pushCategoriesToAgent({ quiet: true });
  toast('✓ 已更新「' + c.name + '」 · 已同步 Agent');
}
function startDeleteCategory(id) {
  if (id === UNCategorized_ID) return;
  categoryManageEditId = null;
  categoryManageDeleteId = id;
  renderCategoryManageList();
}
function cancelDeleteCategory() {
  categoryManageDeleteId = null;
  renderCategoryManageList();
}
function createCategory() {
  const name = document.getElementById('newCatName').value.trim();
  const emoji = document.getElementById('newCatEmoji').value.trim() || '📁';
  if (!name) { toast('请输入品类名称'); return; }
  if (store.categories.some(c => c.name === name)) { toast('品类名称已存在'); return; }
  const cat = { id: uid(), name, emoji, order: store.categories.length, createdAt: new Date().toISOString() };
  store.categories.splice(store.categories.length - 1, 0, cat);
  saveStore();
  document.getElementById('newCatName').value = '';
  document.getElementById('newCatEmoji').value = '';
  renderCategoryManageList();
  renderCategoryBar();
  renderArchives();
  if (document.getElementById('saveModal')?.classList.contains('show')) {
    refreshCategorySuggestions(undefined, cat.id);
  }
  pushCategoriesToAgent({ quiet: true });
  toast('✓ 已添加品类「' + name + '」 · 已同步 Agent');
}
function confirmDeleteCategory(id) {
  if (id === UNCategorized_ID) return;
  const c = getCategory(id);
  if (!c) return;
  store.archives.forEach(a => { if (a.categoryId === id) a.categoryId = UNCategorized_ID; });
  store.categories = store.categories.filter(x => x.id !== id);
  if (selectedCategoryId === id) selectedCategoryId = 'all';
  categoryManageDeleteId = null;
  saveStore();
  renderCategoryManageList();
  renderCategoryBar();
  renderArchives();
  pushCategoriesToAgent({ quiet: true });
  toast('✓ 已删除「' + c.name + '」 · 已同步 Agent');
}
function moveArchiveToCategory(archId, catId) {
  const a = store.archives.find(x => x.id === archId);
  if (!a || !getCategory(catId)) return;
  a.categoryId = catId;
  saveStore();
  renderCategoryBar();
  renderArchives();
  toast('✓ 已移至「' + getCategory(catId).name + '」');
}

function renderArchiveCard(a) {
  const caps = a.captureIds.map(id => store.captures.find(c => c.id === id)).filter(Boolean);
  const cat = getCategory(a.categoryId);
  const catBadge = selectedCategoryId === 'all' ? '' : `<span class="cat-badge">${cat.emoji} ${esc(cat.name)}</span>`;
  const onCls = a.id === selectedArchiveId ? 'on' : '';
  return `<div class="arch-card ${onCls}" data-action="select-archive" data-id="${a.id}">
    <div class="arch-head">
      ${renderArchiveThumb(a, caps)}
      <div class="arch-name-wrap">
        <div class="arch-name">${esc(a.name)}${catBadge}</div>
        <span class="arch-count">${caps.length} 来源</span>
      </div>
      <div class="arch-row-actions">
        <button type="button" class="btn btn-primary btn-row" data-action="open-all-urls" data-id="${a.id}">打开页面</button>
      </div>
    </div>
  </div>`;
}

function renderArchives() {
  const list = document.getElementById('archiveList');
  if (!store.archives.length) {
    list.innerHTML = '<div class="empty"><div class="e-ico">📁</div>暂无竞品档案<br><small style="font-size:9px;margin-top:4px;display:block">采集后会自动创建，同竞品可跨站聚合</small></div>';
    syncArchiveDetailModal();
    return;
  }
  if (selectedCategoryId === 'all') {
    const catsWithItems = store.categories.filter(c => countArchivesInCategory(c.id) > 0);
    list.innerHTML = catsWithItems.map(c => {
      const items = store.archives.filter(a => (a.categoryId || UNCategorized_ID) === c.id);
      const collapsed = collapsedCategories.has(c.id);
      const exportChecked = exportCategorySelection.has(c.id) ? 'checked' : '';
      return `<div class="cat-folder ${collapsed ? 'collapsed' : ''}">
        <div class="cat-folder-head">
          <input type="checkbox" class="cat-export-cb" title="导出 HTML 时包含该品类" ${exportChecked} data-action="toggle-export-category" data-cat="${c.id}">
          <div class="cat-folder-head-main" data-action="toggle-category-folder" data-cat="${c.id}">
            <span class="cat-ico">${c.emoji}</span>
            <span class="cat-name">${esc(c.name)}</span>
            <span class="cat-num">${items.length} 个竞品</span>
            <span class="cat-arrow">▼</span>
          </div>
        </div>
        <div class="cat-folder-body">${items.map(renderArchiveCard).join('')}</div>
      </div>`;
    }).join('');
  } else {
    const items = store.archives.filter(a => (a.categoryId || UNCategorized_ID) === selectedCategoryId);
    list.innerHTML = items.length
      ? items.map(renderArchiveCard).join('')
      : '<div class="empty"><div class="e-ico">📂</div>该品类下暂无竞品<br><small style="font-size:9px;margin-top:4px;display:block">采集时可选择品类，或移动已有档案</small></div>';
  }
  syncArchiveDetailModal();
}
function selectArchive(id) {
  selectedArchiveId = id;
  renderArchives();
  openArchiveDetailModal(id);
}
function closeArchiveDetailModal() {
  document.getElementById('archiveDetailModal')?.classList.remove('show');
}
function syncArchiveDetailModal() {
  const modal = document.getElementById('archiveDetailModal');
  if (!modal?.classList.contains('show')) return;
  if (!selectedArchiveId || !store.archives.some(a => a.id === selectedArchiveId)) {
    closeArchiveDetailModal();
    return;
  }
  fillArchiveDetailModal(selectedArchiveId);
}
function openArchiveDetailModal(archId) {
  const a = store.archives.find(x => x.id === archId);
  if (!a) return;
  selectedArchiveId = archId;
  fillArchiveDetailModal(archId);
  document.getElementById('archiveDetailModal')?.classList.add('show');
}
function archiveDetailField(label, value, opts = {}) {
  if (value == null || value === '') return '';
  const vCls = [
    opts.mono ? 'arch-kv-v-mono' : '',
    opts.pre ? 'arch-kv-pre radar-scroll' : ''
  ].filter(Boolean).join(' ');
  const inner = opts.html ? value : esc(String(value));
  return `<div class="arch-kv"><span class="arch-kv-k">${esc(label)}</span><span class="arch-kv-v ${vCls}">${inner}</span></div>`;
}
function renderArchiveReviewBlock(c) {
  const summary = c.reviewSummary;
  const rows = Array.isArray(c.reviewItems) ? c.reviewItems : [];
  const summaryLine = summary?.display
    || (summary?.rating != null ? `${Number(summary.rating).toFixed(1)}★ · ${summary.count ?? rows.length} 条` : '');
  if (!summaryLine && !rows.length) return '';
  const listHtml = rows.length
    ? `<div class="review-list radar-scroll">${rows.map(item => {
        const stars = item.rating != null
          ? `<span class="review-stars">${'★'.repeat(Math.round(item.rating))}${'☆'.repeat(Math.max(0, 5 - Math.round(item.rating)))}</span>`
          : '';
        const meta = [item.author, item.date].filter(Boolean).join(' · ');
        const title = item.title && item.title !== item.body ? `<div class="review-title">${esc(item.title)}</div>` : '';
        return `<div class="review-row">${stars}<div class="review-body"><div class="review-meta">${esc(meta)}</div>${title}<div class="review-text">${esc(item.body || item.title || '')}</div></div></div>`;
      }).join('')}</div>`
    : '<div class="review-empty" style="font-size:9px;color:var(--txt-dim)">仅有评分汇总，无评价正文</div>';
  const summaryHtml = summaryLine
    ? `<div class="review-summary-head"><span class="arch-kv-k">评价汇总</span><span class="review-summary-val">${esc(summaryLine)}</span></div>`
    : '';
  return `<div class="arch-review-block">${summaryHtml}${listHtml}</div>`;
}
function renderArchiveSpecBlock(c) {
  const items = Array.isArray(c.variantDetails) ? c.variantDetails : [];
  if (!items.length) return '';
  const rows = items.map(d => `<tr>
    <td>${esc(d.name || '—')}</td>
    <td>${esc(d.price || '—')}</td>
    <td>${esc(d.compareAt || '—')}</td>
    <td>${d.sku ? esc(d.sku) : '—'}</td>
  </tr>`).join('');
  return `<div class="arch-kv"><span class="arch-kv-k">型号价格</span><span class="arch-kv-v">
    <table class="arch-spec-table"><tr><th>型号</th><th>价格</th><th>原价</th><th>SKU</th></tr>${rows}</table>
  </span></div>`;
}
function renderArchiveCaptureSection(c, index, total) {
  const headLabel = total > 1
    ? `来源 ${index + 1} / ${total} · ${esc(c.platform || '其他')}`
    : esc(c.platform || '采集数据');
  let img = '';
  if (c.productImage) {
    img = `<div class="arch-cap-img"><img src="${escAttr(c.productImage)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.parentElement.style.display='none'"></div>`;
  } else if (c.imageData) {
    img = `<div class="arch-cap-img"><img src="${escAttr(c.imageData)}" alt=""></div>`;
  }
  const urlHtml = c.url
    ? `<a href="#" class="arch-url-link" data-action="open-capture-url" data-url="${escAttr(c.url)}">${esc(c.url)}</a>`
    : '';
  const domainLine = [
    c.domainRegisteredAt ? `上线 ${formatDomainRegisteredDate(c.domainRegisteredAt) || c.domainRegisteredAt}` : '',
    c.domainRegistrantCountryLabel || c.domainRegistrantCountry || '',
    c.domainIps || c.domainIp || '',
    c.domainLookupDomain || c.siteDomain || ''
  ].filter(Boolean).join(' · ');
  const reviewCount = Array.isArray(c.reviewItems) ? c.reviewItems.length : 0;
  return `<section class="arch-cap-section">
    <div class="arch-cap-head">${headLabel}</div>
    ${img}
    ${archiveDetailField('标题', c.title)}
    ${urlHtml ? archiveDetailField('URL', urlHtml, { html: true, mono: true }) : ''}
    ${archiveDetailField('采集类型', c.type)}
    ${archiveDetailField('采集时间', fmtTime(c.createdAt))}
    ${archiveDetailField('价格', c.priceAtCapture)}
    ${archiveDetailField('变体', c.variant || c.optionValue)}
    ${archiveDetailField(c.optionLabel || '尺码', c.sizes || c.optionValues)}
    ${archiveDetailField('SKU', c.sku, { mono: true })}
    ${archiveDetailField('描述', c.description, { pre: true })}
    ${renderArchiveSpecBlock(c)}
    ${renderArchiveReviewBlock(c)}
    ${reviewCount ? archiveDetailField('评价条数', String(reviewCount)) : ''}
    ${domainLine ? archiveDetailField('域名信息', domainLine, { mono: true }) : ''}
    ${archiveDetailField('来源上下文', c.sourceContext)}
    ${archiveDetailField('批注', c.note, { pre: true })}
    ${archiveDetailField('品类', c.categoryName || getArchiveCategoryLabel(c.archiveId))}
    ${c.lastVisitedAt ? archiveDetailField('最近回访', fmtTime(c.lastVisitedAt)) : ''}
    <div class="arch-cap-actions">
      ${c.url ? `<button type="button" class="btn btn-ghost" data-action="open-capture-url" data-url="${escAttr(c.url)}">打开链接</button>` : ''}
      <button type="button" class="btn btn-ghost" data-action="revisit-capture" data-id="${c.id}">回访</button>
      <button type="button" class="btn btn-ghost" style="color:var(--alert)" data-action="delete-capture" data-id="${c.id}">删除来源</button>
    </div>
  </section>`;
}
function fillArchiveDetailModal(archId) {
  const a = store.archives.find(x => x.id === archId);
  const body = document.getElementById('archiveDetailModalBody');
  const titleEl = document.getElementById('archiveDetailModalTitle');
  if (!a || !body) return;
  const caps = a.captureIds.map(id => store.captures.find(c => c.id === id)).filter(Boolean);
  const logs = store.visitLogs.filter(l => caps.some(c => c.id === l.captureId)).slice(0, 8);
  const cat = getCategory(a.categoryId);
  const catOptions = store.categories.map(c =>
    `<option value="${c.id}" ${c.id === (a.categoryId || UNCategorized_ID) ? 'selected' : ''}>${c.emoji} ${esc(c.name)}</option>`
  ).join('');
  if (titleEl) titleEl.textContent = '竞品档案 · ' + (a.name || '未命名').slice(0, 36);
  body.innerHTML = `
    <div class="arch-modal-hero">
      <span class="arch-modal-emoji">${a.emoji || '📦'}</span>
      <div class="arch-modal-hero-text">
        <h4>${esc(a.name)}</h4>
        <div class="arch-modal-meta">${caps.length} 个来源 · ${esc(cat?.name || '未分类')} · 创建于 ${fmtTime(a.createdAt)}</div>
      </div>
    </div>
    <div class="field" style="margin:0">
      <label style="font-size:9px;color:var(--txt-dim);display:block;margin-bottom:4px">所属品类</label>
      <select data-action="move-category" data-id="${archId}" style="width:100%;background:rgba(10,14,39,.75);color:#fff;border:1px solid var(--border);border-radius:9px;padding:7px 10px;font-size:11px">
        ${catOptions}
      </select>
    </div>
    ${caps.map((c, i) => renderArchiveCaptureSection(c, i, caps.length)).join('')}
    ${logs.length ? `<div class="sec-head" style="margin:4px 0 0"><span class="sec-title">回访日志</span></div>
      <div class="log-timeline">${logs.map(l => `
        <div class="log-item">
          <div class="log-time">${fmtTime(l.visitedAt)} · ${esc(l.platform)}</div>
          <div class="log-body">上次存：<em>${esc(l.noteThen || '无批注')}</em></div>
          ${l.priceThen ? `<div class="log-diff">${esc(l.priceThen)} → ${esc(l.priceNow)} ${l.priceThen !== l.priceNow ? '(有变化)' : '(无变化)'}</div>` : ''}
        </div>`).join('')}</div>` : ''}
    <div class="arch-modal-foot">
      <button type="button" class="btn btn-primary" data-action="open-all-urls" data-id="${archId}">打开页面</button>
      <button type="button" class="btn btn-ghost" data-action="export-archive-html" data-id="${archId}">导出 HTML</button>
    </div>`;
}
function openAllUrls(archId) {
  const a = store.archives.find(x => x.id === archId);
  if (!a) return;
  const caps = a.captureIds.map(id => store.captures.find(c => c.id === id)).filter(Boolean);
  const urls = caps.map(c => c.url).filter(Boolean);
  if (!urls.length) { toast('档案中没有可打开的 URL'); return; }
  openUrls(urls);
  toast('将打开 ' + urls.length + ' 个标签页');
}

/* ===== 回访日志 ===== */
function simulateRevisit(capture) {
  const priceNow = mockPriceChange(capture.priceAtCapture);
  const log = {
    id: uid(), captureId: capture.id, url: capture.url,
    platform: capture.platform, noteThen: capture.note,
    sourceThen: capture.sourceContext,
    priceThen: capture.priceAtCapture || '—',
    priceNow, visitedAt: new Date().toISOString()
  };
  store.visitLogs.unshift(log);
  capture.lastVisitedAt = log.visitedAt;
  saveStore();
  showRevisitBanner(capture, log);
  syncArchiveDetailModal();
}
function simulateRevisitById(id) {
  const c = store.captures.find(x => x.id === id);
  if (c) simulateRevisit(c);
}
function mockPriceChange(price) {
  if (!price) return '—';
  const num = parseFloat(price.replace(/[^0-9.]/g, ''));
  if (isNaN(num)) return price;
  const delta = (Math.random() > 0.5 ? -1 : 1) * (Math.random() * 5 + 1);
  const newP = Math.max(0.01, num + delta);
  return price.includes('$') ? '$' + newP.toFixed(2) : '¥' + newP.toFixed(2);
}
function showRevisitBanner(capture, log) {
  const card = document.getElementById('revisitCard');
  if (!card) return;
  card.style.display = 'block';
  document.getElementById('rvWhy').innerHTML = capture.note
    ? `「${esc(capture.note)}」`
    : '<span style="color:var(--txt-dim)">（采集时未填写批注）</span>';
  document.getElementById('rvSrc').innerHTML = capture.sourceContext
    ? `来源：${esc(capture.sourceContext)} · 采集价 ${esc(log.priceThen)} → 现价 ${esc(log.priceNow)}`
    : `采集价 ${esc(log.priceThen)} → 现价 ${esc(log.priceNow)}`;
  toast('🔁 回访日志已记录');
}

/* ===== 导出 ===== */
function buildArchiveExportSection(a) {
  const caps = a.captureIds.map(id => store.captures.find(c => c.id === id)).filter(Boolean);
  const cat = getCategory(a.categoryId);
  return `<section style="margin-bottom:28px">
<h2 style="font-size:17px;margin:0 0 8px">${a.emoji || '📦'} ${esc(a.name)}</h2>
<p style="margin:0 0 10px;color:#666;font-size:13px">品类：${esc(cat?.emoji || '')} ${esc(cat?.name || '未分类')} · ${caps.length} 个来源</p>
${caps[0]?.note ? `<div class="note"><b>为什么存：</b>${esc(caps[0].note)}</div>` : ''}
${caps[0]?.sourceContext ? `<div class="note"><b>来源上下文：</b>${esc(caps[0].sourceContext)}</div>` : ''}
<table><tr><th>平台</th><th>URL</th><th>价格</th><th>采集时间</th></tr>
${caps.map(c => `<tr><td>${esc(c.platform || '—')}</td><td><a href="${escAttr(c.url || '#')}">${esc(c.url || '—')}</a></td><td>${esc(c.priceAtCapture || '—')}</td><td>${esc(fmtTime(c.createdAt))}</td></tr>`).join('')}
</table></section>`;
}
function exportArchiveHtml(archId) {
  const a = store.archives.find(x => x.id === archId);
  if (!a) return;
  const html = `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><title>${esc(a.name)} · 竞品档案</title>
<style>body{font-family:system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 20px;color:#222}
h1{font-size:20px}table{width:100%;border-collapse:collapse;margin:16px 0}td,th{border:1px solid #ddd;padding:8px;text-align:left;font-size:13px}
.note{background:#f5f5f5;padding:12px;border-radius:8px;margin:12px 0;font-size:13px}</style></head><body>
<h1>${a.emoji || '📦'} ${esc(a.name)}</h1>
<p>导出时间：${new Date().toLocaleString('zh-CN')}</p>
${buildArchiveExportSection(a)}
</body></html>`;
  downloadBlob(html, `archive-${a.name.slice(0, 20).replace(/\s/g, '-')}.html`, 'text/html');
  toast('✓ HTML 档案已下载');
}
function exportCategoriesArchiveHtml(catIds) {
  const ids = [...new Set(catIds)];
  const blocks = [];
  let archiveCount = 0;
  ids.forEach(catId => {
    const cat = getCategory(catId);
    if (!cat) return;
    const archives = store.archives.filter(a => (a.categoryId || UNCategorized_ID) === catId);
    if (!archives.length) return;
    archiveCount += archives.length;
    blocks.push(`<section style="margin-bottom:36px;padding-bottom:24px;border-bottom:2px solid #eee">
<h1 style="font-size:22px;margin:0 0 16px">${cat.emoji} ${esc(cat.name)}</h1>
${archives.map(buildArchiveExportSection).join('')}
</section>`);
  });
  if (!blocks.length) {
    toast('所选品类下暂无竞品档案');
    return;
  }
  const html = `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><title>竞品档案 · 品类导出</title>
<style>body{font-family:system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 20px;color:#222}
table{width:100%;border-collapse:collapse;margin:16px 0}td,th{border:1px solid #ddd;padding:8px;text-align:left;font-size:13px}
.note{background:#f5f5f5;padding:12px;border-radius:8px;margin:12px 0;font-size:13px}</style></head><body>
<p style="color:#666;font-size:13px">导出时间：${new Date().toLocaleString('zh-CN')} · ${ids.length} 个品类 · ${archiveCount} 个竞品</p>
${blocks.join('')}
</body></html>`;
  const label = ids.length === 1
    ? (getCategory(ids[0])?.name || 'category').slice(0, 16)
    : `${ids.length}-categories`;
  downloadBlob(html, `archives-${label.replace(/\s/g, '-')}.html`, 'text/html');
  toast(`✓ 已导出 ${archiveCount} 个竞品 · ${ids.length} 个品类`);
}
function exportReport() {
  const now = new Date();
  const exportTime = now.toLocaleString('zh-CN');
  const dateLabel = now.toLocaleDateString('zh-CN');

  const reportTableStyle = 'width:100%;border-collapse:collapse;margin:12px 0 20px;font-size:13px';
  const reportCellStyle = 'border:1px solid #ddd;padding:8px;text-align:left;vertical-align:top';
  const reportHeadStyle = reportCellStyle + ';background:#f5f5f5;font-weight:700';

  const archivesHtml = store.archives.length
    ? store.archives.map(a => {
        const caps = a.captureIds.map(id => store.captures.find(c => c.id === id)).filter(Boolean);
        const rows = caps.map(c => `<tr>
          <td style="${reportCellStyle}">${exportLink(c.url, c.title || c.url || '—')}</td>
          <td style="${reportCellStyle}">${esc(c.platform || '—')}</td>
          <td style="${reportCellStyle}">${esc(c.priceAtCapture || '—')}</td>
          <td style="${reportCellStyle};word-break:break-all">${exportLink(c.url, c.url || '—')}</td>
          <td style="${reportCellStyle}">${esc(fmtTime(c.createdAt))}</td>
        </tr>`).join('');
        return `<section style="margin-bottom:24px">
          <h2 style="font-size:18px;margin:0 0 6px">${esc(a.emoji || '📦')} ${esc(a.name)}</h2>
          <p style="margin:0 0 8px;color:#666;font-size:13px">${caps.length} 个来源 · 品类：${esc(getCategory(a.categoryId)?.name || '未分类')}</p>
          <table style="${reportTableStyle}">
            <tr>
              <th style="${reportHeadStyle}">产品标题</th>
              <th style="${reportHeadStyle}">平台</th>
              <th style="${reportHeadStyle}">价格</th>
              <th style="${reportHeadStyle}">产品地址</th>
              <th style="${reportHeadStyle}">采集时间</th>
            </tr>
            ${rows || `<tr><td style="${reportCellStyle}" colspan="5">暂无采集</td></tr>`}
          </table>
        </section>`;
      }).join('')
    : '<p style="color:#666">暂无档案数据</p>';

  const monitored = getMonitored();
  const monitoredHtml = monitored.length
    ? `<section style="margin-top:28px">
        <h2 style="font-size:18px;margin:0 0 10px">商擎 AI 监控</h2>
        <table style="${reportTableStyle}">
          <tr>
            <th style="${reportHeadStyle}">产品</th>
            <th style="${reportHeadStyle}">平台</th>
            <th style="${reportHeadStyle}">价格</th>
            <th style="${reportHeadStyle}">产品地址</th>
            <th style="${reportHeadStyle}">加入时间</th>
          </tr>
          ${monitored.map(m => `<tr>
            <td style="${reportCellStyle}">${exportLink(m.url, m.name || m.url || '—')}</td>
            <td style="${reportCellStyle}">${esc(m.platform || '—')}</td>
            <td style="${reportCellStyle}">${esc(m.price || '—')}</td>
            <td style="${reportCellStyle};word-break:break-all">${exportLink(m.url, m.url || '—')}</td>
            <td style="${reportCellStyle}">${esc(fmtTime(m.createdAt))}</td>
          </tr>`).join('')}
        </table>
      </section>`
    : '';

  const html = `<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8"><title>竞品情报周报</title>
<style>
body{font-family:system-ui,sans-serif;max-width:820px;margin:40px auto;padding:0 20px;color:#222;line-height:1.5}
h1{color:#ccff00;background:#0a0e27;padding:20px;border-radius:12px;font-size:22px}
a{color:#2563eb;text-decoration:underline;word-break:break-all}
a:hover{color:#1d4ed8}
.meta{color:#666;font-size:13px;margin:8px 0 20px}
</style></head><body>
<h1>竞品情报周报 · ${esc(dateLabel)}</h1>
<p class="meta">导出时间：${esc(exportTime)} · 档案 ${store.archives.length} 个 · 监控 ${monitored.length} 个</p>
${archivesHtml}
${monitoredHtml}
</body></html>`;
  downloadBlob(html, 'competitor-report.html', 'text/html');
  toast('✓ competitor-report.html 已下载');
}
function downloadBlob(content, filename, mime) {
  const blob = new Blob([content], { type: mime + ';charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

function csvCell(value) {
  const s = String(value ?? '');
  if (/[",\r\n]/.test(s)) return '"' + s.replace(/"/g, '""') + '"';
  return s;
}

function captureTypeLabel(type) {
  return { page: '页面', text: '文字', image: '图片', screenshot: '截图' }[type] || type || '页面';
}

function getCaptureArchiveName(capture) {
  const arch = store.archives.find(a => a.id === capture.archiveId);
  return arch ? `${arch.emoji} ${arch.name}` : '';
}

function getCaptureCategoryName(capture) {
  const arch = store.archives.find(a => a.id === capture.archiveId);
  if (!arch) return '未分类';
  const cat = getCategory(arch.categoryId);
  return cat ? `${cat.emoji} ${cat.name}` : '未分类';
}

function formatExportTime(iso) {
  if (!iso) return '';
  return new Date(iso).toLocaleString('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit'
  });
}

function buildVariantUrl(baseUrl, variantId) {
  if (!baseUrl || !variantId) return baseUrl || '';
  try {
    const u = new URL(baseUrl);
    u.searchParams.set('variant', variantId);
    return u.toString();
  } catch (_) {
    return baseUrl;
  }
}

function findMatchedVariantDetail(c) {
  const details = Array.isArray(c.variantDetails) ? c.variantDetails : [];
  if (!details.length) return null;
  const sel = String(c.variant || c.optionValue || '').trim();
  if (sel) {
    const matched = details.find(d =>
      d.name === sel || d.name.includes(sel) || sel.includes(d.name)
    );
    if (matched) return matched;
    try {
      const vid = new URL(c.url).searchParams.get('variant');
      if (vid) {
        const byId = details.find(d =>
          String(d.variantId) === vid || String(d.variantId).endsWith(vid)
        );
        if (byId) return byId;
      }
    } catch (_) {}
  }
  return details[0];
}

function buildCaptureExportRow(c, d) {
  const useDetail = d && typeof d === 'object';
  return [
    c.title,
    useDetail ? d.name : (c.variant || c.optionValue || ''),
    useDetail ? (d.sku || '') : (c.sku || ''),
    useDetail ? (d.price || '') : (c.priceAtCapture || ''),
    useDetail ? (d.compareAt || '') : (c.compareAtPrice || ''),
    useDetail ? buildVariantUrl(c.url, d.variantId) : c.url,
    c.platform,
    formatDomainRegisteredDate(c.domainRegisteredAt),
    c.domainRegistrantCountryLabel || c.domainRegistrantCountry || '',
    c.domainIps || c.domainIp || '',
    c.domainLookupDomain || '',
    c.optionLabel || (useDetail ? 'Option' : ''),
    useDetail ? d.name : (c.optionValue || c.variant || ''),
    c.sizes || '',
    c.description || '',
    c.reviewSummary?.rating ?? '',
    c.reviewSummary?.count ?? '',
    c.reviewSummary?.display || '',
    formatReviewItemsExport(c.reviewItems),
    c.sourceContext || '',
    c.note,
    getCaptureCategoryName(c),
    getCaptureArchiveName(c),
    captureTypeLabel(c.type),
    formatExportTime(c.createdAt),
    c.imageData ? '是' : '否'
  ];
}

function expandCaptureExportRows(c) {
  const details = Array.isArray(c.variantDetails) ? c.variantDetails : [];
  if (c.exportCurrentVariantOnly && details.length > 1) {
    return [buildCaptureExportRow(c, findMatchedVariantDetail(c))];
  }
  if (details.length <= 1) {
    return [buildCaptureExportRow(c, null)];
  }
  return details.map(d => buildCaptureExportRow(c, d));
}

function captureForAgent(c) {
  const { imageData, ...rest } = c;
  return rest;
}

/** 入库：型号价格 list 每行一个规格；每条记录携带完整 variantDetails 供 Bundle 阶梯回显 */
function capturesForAgentImport(c) {
  const base = captureForAgent(c);
  const details = Array.isArray(base.variantDetails)
    ? base.variantDetails.filter(d => d && typeof d === 'object')
    : [];
  if (details.length <= 1) return [base];
  return details.map((d, i) => ({
    ...base,
    id: `${c.id}::${d.variantId || encodeURIComponent(d.name || String(i))}`,
    url: buildVariantUrl(base.url, d.variantId) || base.url,
    priceAtCapture: d.price || base.priceAtCapture,
    compareAtPrice: d.compareAt || base.compareAtPrice,
    variant: d.name || base.variant,
    sku: d.sku || base.sku,
    productImage: d.image || base.productImage || base.image || '',
    variantDetails: details
  }));
}

async function syncCaptureToAgent(cap, { quiet = false } = {}) {
  const res = await sendMsg('import-captures-to-agent', { records: capturesForAgentImport(cap) });
  if (!res?.ok) {
    if (!quiet) toast(`Agent 未入库：${res?.error || '请启动 start.bat (5559)'}`);
    return { ok: false, error: res?.error };
  }
  const synced = (res.synced || [])[0];
  if (synced?.product_id) {
    cap.agentSynced = true;
    cap.agentProductId = synced.product_id;
    saveStore();
  }
  return { ok: true, added: res.added ?? 0, updated: res.updated ?? 0, productId: synced?.product_id };
}

async function deleteCaptureFromAgent(captureId, { quiet = false } = {}) {
  const res = await sendMsg('delete-captures-from-agent', { captureIds: [captureId] });
  if (!res?.ok) {
    if (!quiet) toast(`Agent 未删除：${res?.error || '请启动 start.bat (5559)'}`);
    return { ok: false, error: res?.error };
  }
  return { ok: true, deleted: res.deleted ?? 0 };
}

async function clearAgentExtensionProducts() {
  return sendMsg('delete-captures-from-agent', { allExtension: true });
}

async function syncCapturesToAgent() {
  if (!store.captures.length) {
    toast('暂无采集记录可同步');
    return;
  }
  toast('正在同步到 Agent…');
  const res = await sendMsg('import-captures-to-agent', {
    records: store.captures.flatMap(capturesForAgentImport)
  });
  if (!res?.ok) {
    toast(`同步失败：${res?.error || '连接失败'} · 请确认 127.0.0.1:5559 已启动`);
    return;
  }
  const added = res.added ?? 0;
  const updated = res.updated ?? 0;
  const skipped = res.skipped ?? 0;
  toast(`✓ 已同步 · 新增 ${added} · 更新 ${updated}${skipped ? ` · 跳过 ${skipped}` : ''}`);
}

function exportCapturesCsv() {
  if (!store.captures.length) {
    toast('暂无采集记录可导出');
    return;
  }

  const headers = [
    '产品标题', '型号', 'SKU', '采集时价格', '划线原价', 'URL', '平台', '网站上线日期', '注册国家', '网站IP', '查询域名', '选项名称', '当前选项', '尺码',
    '页面描述', '评分', '评价数', '评价摘要', '评价摘录', '来源上下文', '批注', '品类目录', '归入竞品档案', '采集类型', '采集时间', '含图片'
  ];

  const rows = store.captures.flatMap(c => expandCaptureExportRows(c));

  const csv = '\uFEFF' + [headers, ...rows]
    .map(row => row.map(csvCell).join(','))
    .join('\r\n');

  const date = new Date().toISOString().slice(0, 10);
  downloadBlob(csv, `商擎 AI-采集记录-${date}.csv`, 'text/csv');
  const specCount = rows.length;
  toast(`✓ 已导出 ${specCount} 行（${store.captures.length} 条采集）`);
}
async function clearAllData() {
  if (!confirm('确定清空所有本地采集、档案和回访日志？\n\n同时将删除 Agent 中来自插件的商品记录。')) return;
  await clearAgentExtensionProducts();
  store = emptyStore();
  localStorage.removeItem(STORAGE_KEY);
  if (isExt && chrome.storage?.local) chrome.storage.local.remove(STORAGE_KEY).catch(() => {});
  selectedArchiveId = null;
  selectedCategoryId = 'all';
  collapsedCategories.clear();
  exportCategorySelection.clear();
  saveStore();
  updateStats();
  renderRecentCaptures();
  renderCategoryBar();
  renderArchives();
  renderRadar();
  renderAlertsFeed();
  renderReport();
  document.getElementById('revisitCard').style.display = 'none';
  toast('✓ 已清空本地 + Agent 插件商品');
}

/* ===== 雷达（用户数据，默认可空） ===== */
let selectedMonitorId = null;

function getMonitored() {
  return store.monitored || [];
}
function getSelectedMonitor() {
  const list = getMonitored();
  return list.find(c => c.id === selectedMonitorId) || list[0] || null;
}

function renderRadar() {
  const list = getMonitored();
  document.getElementById('statTotal').textContent = list.length;
  const hot = document.getElementById('statHot');
  const cool = document.getElementById('statCool');
  if (hot) hot.textContent = '0';
  if (cool) cool.textContent = '0';

  const alertEl = document.getElementById('radarAlert');
  if (alertEl) alertEl.style.display = 'none';

  const focusPanel = document.getElementById('focusPanel');
  const listEl = document.getElementById('compList');

  if (!list.length) {
    selectedMonitorId = null;
    if (focusPanel) focusPanel.style.display = 'none';
    listEl.innerHTML = '<div class="empty"><div class="e-ico">📡</div>暂无监控竞品<br><small style="font-size:9px;margin-top:4px;display:block">在商品页点击「＋ 监控当前页面」加入列表</small></div>';
    const chart = document.getElementById('mainChart');
    if (chart) chart.innerHTML = '';
    return;
  }

  if (!selectedMonitorId || !list.find(m => m.id === selectedMonitorId)) {
    selectedMonitorId = list[0].id;
  }

  listEl.innerHTML = list.map(c => `
    <div class="comp ${c.cls || ''} ${c.id === selectedMonitorId ? 'selected' : ''}" data-action="select-comp" data-id="${c.id}">
      <div class="comp-row">
        <div class="thumb ${c.t || 't1'}">${c.emoji || '📦'}</div>
        <div class="comp-main">
          <div class="comp-name">${esc(c.name)}</div>
          <div class="comp-meta">${esc(c.meta || '待检查')}</div>
        </div>
        <div class="comp-right">
          <div class="comp-price">${esc(c.price || '—')}</div>
          <span class="badge ${c.badge || 'b-none'}">${esc(c.badgeTxt || '无变化')}</span>
        </div>
      </div>
    </div>`).join('');

  if (focusPanel) focusPanel.style.display = '';
  const sel = getSelectedMonitor();
  if (sel) selectComp(sel);
}

function selectComp(c) {
  if (!c) return;
  selectedMonitorId = c.id;
  document.querySelectorAll('.comp').forEach(el => el.classList.toggle('selected', el.dataset.id === c.id));
  document.getElementById('focusEmoji').textContent = c.emoji || '📦';
  document.getElementById('focusEmoji').className = 'thumb ' + (c.t || 't1');
  document.getElementById('focusName').textContent = c.name || '—';
  document.getElementById('focusMeta').textContent = (c.meta || '待检查') + ' · 最后检查';
  document.getElementById('focusPrice').innerHTML = (c.price || '—') + (c.old ? ` <s style="color:var(--txt-dim);font-weight:400">${c.old}</s>` : '');
  document.getElementById('focusStock').textContent = c.stock || '—';
  document.getElementById('focusVariants').textContent = c.variants || '—';
  const fs = document.getElementById('focusFirstSeen');
  if (fs) fs.textContent = c.createdAt ? fmtTime(c.createdAt).split(' ')[0] : '—';
  drawChart(document.getElementById('mainChart'), c, 90);
}

function drawChart(svg, c, h) {
  if (!svg || !c) return;
  const vals = c.history || [];
  if (!vals.length) {
    svg.innerHTML = '<text x="50%" y="50%" fill="rgba(255,255,255,.35)" font-size="10" text-anchor="middle" dominant-baseline="middle">暂无价格历史 · 首次检查后生成</text>';
    return;
  }
  const w = 440, pad = 8;
  const max = Math.max(...vals) * 1.06, min = Math.min(...vals) * 0.94;
  const px = i => pad + i * (w - pad * 2) / (vals.length - 1);
  const py = v => h - 12 - ((v - min) / (max - min)) * (h - 28);
  const pts = vals.map((v, i) => [px(i), py(v)]);
  const line = 'M' + pts.map(p => p[0].toFixed(1) + ',' + p[1].toFixed(1)).join(' L');
  const area = line + ` L${px(vals.length - 1)},${h - 4} L${px(0)},${h - 4} Z`;
  let dots = '';
  pts.forEach((p, i) => {
    dots += `<circle cx="${p[0]}" cy="${p[1]}" r="8" fill="transparent" data-i="${i}" class="hit" style="cursor:crosshair"/>
      <circle cx="${p[0]}" cy="${p[1]}" r="${i === pts.length - 1 ? 3 : 2}" fill="${i === pts.length - 1 ? '#ccff00' : 'rgba(255,255,255,.3)'}" style="pointer-events:none"/>`;
  });
  svg.innerHTML = `
    <defs>
      <linearGradient id="ag${c.id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#ff2d78" stop-opacity=".3"/><stop offset="100%" stop-color="#ff2d78" stop-opacity="0"/></linearGradient>
      <linearGradient id="lg${c.id}" x1="0" y1="0" x2="1" y2="0"><stop offset="0%" stop-color="#ff2d78"/><stop offset="100%" stop-color="#ccff00"/></linearGradient>
    </defs>
    <path d="${area}" fill="url(#ag${c.id})"/>
    <path d="${line}" fill="none" stroke="url(#lg${c.id})" stroke-width="2" stroke-linecap="round"/>
    ${dots}
    <text x="${w - pad}" y="${h - 2}" fill="#ccff00" font-size="10" font-family="monospace" text-anchor="end" font-weight="bold">${c.price}</text>`;
  svg.querySelectorAll('.hit').forEach(dot => {
    dot.addEventListener('mousemove', e => {
      const r = svg.getBoundingClientRect();
      const i = +dot.dataset.i;
      const tip = document.getElementById('chartTip');
      tip.style.opacity = 1;
      tip.style.left = (e.clientX - r.left) + 'px';
      tip.style.top = (e.clientY - r.top) + 'px';
      tip.innerHTML = `${c.dates[i]} · <b>$${vals[i].toFixed(2)}</b>`;
    });
    dot.addEventListener('mouseleave', () => { document.getElementById('chartTip').style.opacity = 0; });
  });
}

const FEED_EMPTY = '<div class="empty" style="padding:16px">暂无变化提醒<br><small style="font-size:9px;margin-top:4px;display:block">添加监控后，价格/库存变化会显示在这里</small></div>';

function renderAlertsFeed() {
  const today = document.getElementById('feedToday');
  const yesterday = document.getElementById('feedYesterday');
  if (today) today.innerHTML = FEED_EMPTY;
  if (yesterday) yesterday.innerHTML = '';
  const at = document.getElementById('alertToday');
  const as = document.getElementById('alertSuccess');
  const an = document.getElementById('alertNext');
  if (at) at.textContent = '0';
  if (as) as.textContent = getMonitored().length ? '—' : '—';
  if (an) an.textContent = '—';
}

function renderReport() {
  const now = new Date();
  const weekNum = Math.ceil((now - new Date(now.getFullYear(), 0, 1)) / (7 * 864e5));
  const week = 'WEEK ' + weekNum;
  document.getElementById('reportWeek').textContent = store.archives.length ? week : '—';
  document.getElementById('reportSub').textContent = store.archives.length
    ? `竞品情报周报 · ${now.getFullYear()} 年第 ${weekNum} 周`
    : '暂无档案数据 · 收藏竞品后自动生成';
  const rowsEl = document.getElementById('reportRows');
  if (!store.archives.length) {
    rowsEl.innerHTML = '<div class="empty" style="padding:16px">暂无报告内容<br><small style="font-size:9px;margin-top:4px;display:block">在「采集」中收藏竞品后，可在此导出周报</small></div>';
    return;
  }
  rowsEl.innerHTML = store.archives.map(a => {
    const caps = a.captureIds.map(id => store.captures.find(c => c.id === id)).filter(Boolean);
    const price = caps[0]?.priceAtCapture || '—';
    return `<div class="report-row"><span>${a.emoji || '📦'} ${esc(a.name)}</span><span class="pill">${esc(price)} · ${caps.length} 来源</span></div>`;
  }).join('');
}

async function switchView(v) {
  if (v === 'ad-detect') {
    await refreshAgentDemoTab();
    if (!hasAgentDemoAvailable() && !isOnAtcTab()) {
      toast('请打开 Google Ads Transparency 广告主页，或本地控制台首页（127.0.0.1:5559）');
      v = 'collect';
    }
  }
  document.querySelectorAll('.view').forEach(x => x.classList.remove('on'));
  document.getElementById('view-' + v).classList.add('on');
  document.querySelectorAll('.nav-item').forEach(n => n.classList.toggle('on', n.dataset.v === v));
  document.getElementById('btnHeaderSettings')?.classList.toggle('on', v === 'settings');
  document.querySelector('.content').scrollTop = 0;
  if (v === 'collect') renderRecentCaptures();
  if (v === 'ad-detect') renderAdDetectView();
  if (v === 'archive') renderArchives();
  if (v === 'radar') renderRadar();
  if (v === 'alerts') renderAlertsFeed();
  if (v === 'report') renderReport();
}

/* ===== 事件分发（data-action） ===== */
const actions = {
  'open-save-modal': el => { openSaveModal(el.dataset.type); },
  'refresh-current-tab': () => getActiveTab().then(() => {
    const title = (currentTab.title || '').slice(0, 24);
    toast(currentTab.url ? '✓ 已同步：' + title : '未检测到页面');
    if (document.getElementById('view-ad-detect')?.classList.contains('on')) renderAdDetectView();
  }),
  'focus-agent-demo-tab': async () => {
    await refreshAgentDemoTab();
    const ctx = getAgentDemoContext();
    if (!ctx?.tabId) {
      toast('未找到 Agent 控制台标签');
      return;
    }
    await chrome.tabs.update(ctx.tabId, { active: true });
    toast('已切换到 Agent 控制台');
    await getActiveTab();
    renderAdDetectView();
  },
  'capture-atc-ads': () => captureAtcAds(),
  'capture-atc-batch': () => captureAtcAdsBatch(),
  'switch-view': el => switchView(el.dataset.view),
  'open-category-manage': () => openCategoryManage(),
  'export-selected-archive-html': () => {
    const catIds = [...exportCategorySelection];
    if (catIds.length) {
      exportCategoriesArchiveHtml(catIds);
      return;
    }
    if (!selectedArchiveId) {
      toast('请勾选要导出的品类，或点击一条竞品后再导出');
      return;
    }
    exportArchiveHtml(selectedArchiveId);
  },
  'toggle-export-category': (el, e) => {
    e?.stopPropagation();
    const id = el.dataset.cat;
    if (!id) return;
    if (el.checked) exportCategorySelection.add(id);
    else exportCategorySelection.delete(id);
  },
  'open-tab-radar': () => { const m = getSelectedMonitor(); if (m?.url) openTab(m.url); else toast('暂无监控页面'); },
  'check-now': el => checkNow(el),
  'export-report': () => exportReport(),
  'sync-captures-to-agent': () => syncCapturesToAgent(),
  'export-captures-csv': () => exportCapturesCsv(),
  'monitor-current': () => monitorCurrent(),
  'toast-compare': () => toast('多竞品对比视图（PV2）'),
  'flip-toggle': el => flip(el, el.dataset.name),
  'clear-all-data': () => clearAllData(),
  'close-save-modal': () => closeSaveModal(),
  'submit-capture': () => submitCapture(),
  'pick-category': el => {
    const id = el.dataset.id;
    if (!id) return;
    refreshCategorySelect(id);
    document.querySelectorAll('#fCategorySuggestions .cat-chip.suggest').forEach(chip => {
      chip.classList.toggle('on', chip.dataset.id === id);
    });
  },
  'pick-page-category': el => {
    adoptPageCategory(el.dataset.name, el.dataset.emoji);
  },
  'prompt-custom-category': () => promptCustomCategory(),
  'close-category-manage': () => closeCategoryManage(),
  'close-archive-detail-modal': () => closeArchiveDetailModal(),
  'open-capture-url': (el, e) => { e?.preventDefault(); e?.stopPropagation(); openTab(el.dataset.url); },
  'create-category': () => createCategory(),
  'show-capture-detail': el => showCaptureDetail(el.dataset.id),
  'add-capture-to-radar': (el, e) => {
    e?.stopPropagation();
    addCaptureToRadar(el.dataset.id, { refreshRecent: true });
  },
  'delete-capture': (el, e) => {
    e?.stopPropagation();
    deleteCapture(el.dataset.id);
  },
  'filter-category': el => filterCategory(el.dataset.cat),
  'toggle-category-folder': el => toggleCategoryFolder(el.dataset.cat),
  'select-archive': el => selectArchive(el.dataset.id),
  'select-comp': el => { const m = getMonitored().find(c => c.id === el.dataset.id); if (m) selectComp(m); },
  'start-category-edit': el => startCategoryEdit(el.dataset.id),
  'save-category-edit': el => saveCategoryEdit(el.dataset.id),
  'cancel-category-edit': () => cancelCategoryEdit(),
  'delete-category': el => startDeleteCategory(el.dataset.id),
  'confirm-delete-category': el => confirmDeleteCategory(el.dataset.id),
  'cancel-delete-category': () => cancelDeleteCategory(),
  'revisit-capture': (el, e) => { e?.stopPropagation(); simulateRevisitById(el.dataset.id); },
  'open-all-urls': (el, e) => { e?.stopPropagation(); openAllUrls(el.dataset.id); },
  'export-archive-html': (el, e) => { e?.stopPropagation(); exportArchiveHtml(el.dataset.id); }
};

document.addEventListener('click', (e) => {
  const el = e.target.closest('[data-action]');
  if (!el) return;
  const fn = actions[el.dataset.action];
  if (fn) fn(el, e);
});

document.addEventListener('change', (e) => {
  const el = e.target;
  if (el.dataset.action === 'move-category') {
    moveArchiveToCategory(el.dataset.id, el.value);
  } else if (el.id === 'freqSelect') {
    toast('频率已更新: ' + el.value);
  }
});

function checkNow(btn) {
  const orig = btn.textContent;
  btn.innerHTML = '<span class="spin"></span> 检查中';
  btn.disabled = true;
  setTimeout(() => {
    btn.textContent = '✓ 无新变化';
    toast('Snapshot 已更新 · 无变化');
    setTimeout(() => { btn.textContent = orig; btn.disabled = false; }, 1600);
  }, 1400);
}

function buildMinimalCaptureFromTab(tab = currentTab) {
  return {
    id: uid(),
    type: 'product',
    title: tab.title || '未命名',
    url: tab.url,
    siteDomain: rootDomainFromUrl(tab.url),
    platform: tab.platform || 'Other',
    priceAtCapture: tab.price || '',
    variant: tab.variant || '',
    sku: tab.sku || '',
    variantDetails: Array.isArray(tab.variantDetails) ? tab.variantDetails : [],
    createdAt: new Date().toISOString()
  };
}

async function monitorCurrent() {
  toast('正在识别商品页…');
  await getActiveTab();
  if (!currentTab.url) {
    toast('请先打开商品页再添加监控');
    return;
  }
  const data = {
    title: currentTab.title,
    url: currentTab.url,
    platform: currentTab.platform,
    price: currentTab.price,
    variant: currentTab.variant
  };
  const existed = (store.monitored || []).some(m => m.url === data.url);
  addToMonitored(data, { silent: existed });
  const cap = store.captures.find(c => c.url === data.url) || buildMinimalCaptureFromTab();
  const synced = await syncCaptureToAgent(cap, { quiet: true });
  if (synced.ok) {
    toast(existed ? '✓ 已在雷达 · 已同步 P02/P03' : '✓ 已加入商擎 AI · 已同步 P02/P03');
  } else if (!existed) {
    toast('✓ 已加入商擎 AI · Agent 未连接');
  }
}
function flip(el, name) {
  el.classList.toggle('on');
  toast(name + (el.classList.contains('on') ? ' 已开启' : ' 已关闭'));
}

let toastTimer;
function toast(msg) {
  const t = document.getElementById('toast');
  document.getElementById('toastMsg').textContent = msg;
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 2200);
}

/* ===== 右键菜单待收藏数据 ===== */
let pendingCaptureLock = false;

async function handlePendingCapture() {
  if (!isExt || pendingCaptureLock) return false;
  try {
    const { pendingCapture } = await chrome.storage.session.get('pendingCapture');
    if (!pendingCapture) return false;

    pendingCaptureLock = true;
    const payload = {
      title: pendingCapture.title,
      url: pendingCapture.url,
      platform: pendingCapture.platform,
      sourceContext: pendingCapture.sourceContext,
      note: pendingCapture.note,
      imageUrl: pendingCapture.imageUrl,
      price: pendingCapture.price,
      variant: pendingCapture.variant,
      sizes: pendingCapture.sizes,
      description: pendingCapture.description,
      reviewSummary: pendingCapture.reviewSummary || null,
      reviewItems: pendingCapture.reviewItems || [],
      image: pendingCapture.image || '',
      categoryHints: pendingCapture.categoryHints || [],
      confidence: pendingCapture.confidence,
      domainRegisteredAt: pendingCapture.domainRegisteredAt || '',
      domainRegistrantCountry: pendingCapture.domainRegistrantCountry || '',
      domainRegistrantCountryLabel: pendingCapture.domainRegistrantCountryLabel || '',
      domainCountrySource: pendingCapture.domainCountrySource || '',
      domainIp: pendingCapture.domainIp || '',
      domainIps: pendingCapture.domainIps || '',
      domainLookupDomain: pendingCapture.domainLookupDomain || '',
      domainLookupNote: pendingCapture.domainLookupNote || ''
    };

    if (!payload.url) {
      await chrome.storage.session.remove('pendingCapture');
      toast('无法读取页面 URL，请用扩展图标打开 Side Panel 后重试');
      return false;
    }

    /* 等待 background 提取完商品信息后再弹窗（避免空白表单） */
    if (!pendingCapture.enriched) {
      pendingCaptureLock = false;
      return false;
    }

    await openSaveModal(pendingCapture.type || 'page', payload);
    await chrome.storage.session.remove('pendingCapture');
    switchView('collect');
    toast('已填入商品信息，请确认收藏');
    return true;
  } catch (_) {
    return false;
  } finally {
    pendingCaptureLock = false;
  }
}

function schedulePendingCaptureCheck() {
  handlePendingCapture();
  [100, 300, 600, 1200, 2500].forEach(ms => setTimeout(() => handlePendingCapture(), ms));
}

/** 切换标签 / SPA 跳转时防抖刷新（Side Panel 保持打开也会自动同步） */
function scheduleTabRefresh() {
  clearTimeout(tabRefreshTimer);
  tabRefreshTimer = setTimeout(() => getActiveTab(), 120);
}

/* ===== 初始化 ===== */
async function init() {
  if (isExt && chrome.runtime?.onMessage) {
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg?.type === 'store-updated-externally') reloadStoreFromDisk();
    });
  }
  store = await loadStoreAsync();
  if (store.captures.length) saveStore();
  await mergeCategoriesFromAgent();
  await pushCategoriesToAgent({ quiet: true });
  const pasteZone = document.getElementById('pasteZone');
  if (pasteZone) {
    pasteZone.addEventListener('paste', onPaste);
    pasteZone.addEventListener('blur', () => pasteZone.classList.remove('active'));
  }
  document.getElementById('fCategory').addEventListener('change', () => {
    const id = document.getElementById('fCategory').value;
    document.querySelectorAll('#fCategorySuggestions .cat-chip.suggest').forEach(chip => {
      chip.classList.toggle('on', chip.dataset.id === id);
    });
  });
  document.getElementById('fTitle').addEventListener('input', () => refreshCategorySuggestions());
  document.getElementById('fVariant')?.addEventListener('input', () => {
    if (!document.getElementById('saveModal')?.classList.contains('show')) return;
    renderSpecPriceList(currentTab.variantDetails, document.getElementById('fVariant')?.value.trim());
    updateDuplicateIndicator(getFormCaptureDraft());
  });
  ['fSizes', 'fUrl'].forEach(id => {
    document.getElementById(id)?.addEventListener('input', () => {
      if (document.getElementById('saveModal')?.classList.contains('show')) {
        updateDuplicateIndicator(getFormCaptureDraft());
      }
    });
  });

  const saveModal = document.getElementById('saveModal');
  const catModal = document.getElementById('categoryModal');
  saveModal.addEventListener('click', e => { if (e.target === saveModal) closeSaveModal(); });
  catModal.addEventListener('click', e => { if (e.target === catModal) closeCategoryManage(); });
  document.getElementById('newCatName')?.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); createCategory(); }
  });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if (catModal?.classList.contains('show')) closeCategoryManage();
  });

  document.querySelectorAll('.nav-item').forEach(n => n.addEventListener('click', () => {
    switchView(n.dataset.v);
  }));

  updateStats();
  renderRecentCaptures();
  renderCategoryBar();
  renderArchives();
  renderRadar();
  renderAlertsFeed();
  renderReport();

  getActiveTab();
  schedulePendingCaptureCheck();

  if (isExt) {
    chrome.runtime.onMessage.addListener(msg => {
      if (msg?.type === 'tab-changed') scheduleTabRefresh();
      if (msg?.type === 'pending-capture') schedulePendingCaptureCheck();
    });
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === 'session' && changes.pendingCapture?.newValue) {
        schedulePendingCaptureCheck();
      }
    });
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') {
        reloadStoreFromDisk();
        scheduleTabRefresh();
        schedulePendingCaptureCheck();
      }
    });
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === 'local' && changes[STORAGE_KEY]) reloadStoreFromDisk();
    });
  }
}

document.addEventListener('DOMContentLoaded', init);