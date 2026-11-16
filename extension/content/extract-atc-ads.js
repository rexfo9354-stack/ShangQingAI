/**
 * Google Ads Transparency Center · DOM 广告采集
 * 在真人浏览器中解析当前可见页面，不依赖 Angular 动态 class（如 _ngcontent-*）
 */
(function extractAtcAds() {
  const ATC = 'adstransparency.google.com';

  function fail(error, extra) {
    return { ok: false, error, records: [], count: 0, ...(extra || {}) };
  }

  if (!location.hostname.includes(ATC)) {
    return fail('not_atc');
  }

  const params = new URLSearchParams(location.search);
  const region = (params.get('region') || params.get('country') || 'US').toUpperCase();
  const platformParam = (params.get('platform') || '').toUpperCase();
  const domainParam = (params.get('domain') || '').toLowerCase().replace(/^www\./, '');

  function scopeKey(creativeId) {
    return `${creativeId}:${region}:${platformParam || 'ALL'}`;
  }
  const pathAdv = location.pathname.match(/\/advertiser\/(AR[\w-]+)/);
  const advertiserIdFromPath = pathAdv ? pathAdv[1] : '';

  const seen = new Set();
  const records = [];

  function hashStr(s) {
    const t = String(s || '');
    let h = 5381;
    for (let i = 0; i < t.length; i++) h = ((h * 33) ^ t.charCodeAt(i)) >>> 0;
    return 'h' + h.toString(16);
  }

  function normDomain(host) {
    return String(host || '').toLowerCase().replace(/^www\./, '');
  }

  function domainFromUrl(url) {
    try {
      return normDomain(new URL(url).hostname);
    } catch (_) {
      return domainParam || '';
    }
  }

  function pickExternalLanding(root, fallbackDomain) {
    if (!root) root = document;
    const links = root.querySelectorAll('a[href^="http"]');
    const candidates = [];
    for (const a of links) {
      const href = a.href;
      if (/adstransparency\.google\.com/i.test(href)) continue;
      if (/google\.com\/(?:url|aclk|search)/i.test(href)) continue;
      if (/youtube\.com\/watch/i.test(href)) continue;
      candidates.push(href);
    }
    // 优先商品页/集合页，避免整站首页导致无法解析主推商品
    const product = candidates.find((h) => /\/products\//i.test(h));
    if (product) return product;
    const collection = candidates.find((h) => /\/collections\//i.test(h));
    if (collection) return collection;
    if (candidates.length) return candidates[0];
    if (fallbackDomain) return `https://${fallbackDomain.replace(/^www\./, '')}/`;
    return '';
  }

  function isNoiseLine(line) {
    return /^(verified|verification|已验证|已驗證)$/i.test(String(line || '').trim());
  }

  function inferAdvertiserName(root) {
    const scope = root || document;
    const advA = scope.querySelector('a[href*="/advertiser/"]');
    if (advA) {
      const t = advA.textContent.trim();
      if (t && t.length < 120) return t;
      const m = advA.href.match(/\/advertiser\/(AR[\w-]+)/);
      if (m) return m[1];
    }
    const h = scope.querySelector('h1, h2, [role="heading"]');
    if (h) {
      const t = h.textContent.trim();
      if (t && t.length < 120 && !/transparency|google ads/i.test(t)) return t;
    }
    if (advertiserIdFromPath) return advertiserIdFromPath;
    if (domainParam) return domainParam;
    const title = document.title.replace(/\s*[-|·].*$/, '').trim();
    return title || 'Unknown Advertiser';
  }

  function inferFormat(text, href) {
    const t = `${text} ${href}`.toLowerCase();
    if (/video|youtube|yt\.be/.test(t)) return 'video';
    if (/image|display|banner/.test(t)) return 'image';
    if (/shopping/.test(t)) return 'shopping';
    return 'text';
  }

  function parseDates(text) {
    const out = { first: '', last: '', days: 0 };
    const lastM = text.match(/last\s*shown[:\s]*([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2})/i);
    const firstM = text.match(/first\s*shown[:\s]*([A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{4}-\d{2}-\d{2})/i);
    if (lastM) out.last = lastM[1];
    if (firstM) out.first = firstM[1];
    const impM = text.match(/([\d,.]+)\s*[-–]\s*([\d,.]+)\s*impressions/i);
    if (impM) {
      out.impressions_low = parseInt(impM[1].replace(/,/g, ''), 10) || 0;
      out.impressions_high = parseInt(impM[2].replace(/,/g, ''), 10) || 0;
    }
    return out;
  }

  function addRecord(rec) {
    const advertiser = String(rec.advertiser || '').trim();
    let landing = String(rec.landing_page || '').trim();
    if (!advertiser) return;
    if (!landing) {
      if (rec.advertiser_id) {
        landing = `https://adstransparency.google.com/advertiser/${rec.advertiser_id}?region=${encodeURIComponent(region)}`;
      } else if (domainParam) {
        landing = `https://${domainParam}/`;
      } else {
        landing = location.href;
      }
    }
    const creativeHash = rec.creative_hash || hashStr(`${advertiser}|${landing}|${rec.headline || ''}|${rec.body || ''}`);
    const externalId = rec.external_id || creativeHash;
    const key = `${advertiser}::${externalId}`;
    if (seen.has(key)) return;
    seen.add(key);
    const plat = rec.platform || platformParam || rec.channel || '';
    const advertiserId = rec.advertiser_id || rec.meta?.advertiserId || '';
    records.push({
      advertiser,
      advertiser_id: advertiserId,
      landing_page: landing,
      creative_hash: creativeHash,
      external_id: externalId,
      headline: rec.headline || '',
      body: rec.body || '',
      domain: rec.domain || domainFromUrl(landing) || domainParam,
      format: rec.format || 'text',
      channel: plat || rec.channel || 'SEARCH',
      platform: plat,
      country: rec.country || region,
      region: rec.region || region,
      product_guess: rec.product_guess || '',
      offer: rec.offer || '',
      impressions_low: rec.impressions_low || 0,
      impressions_high: rec.impressions_high || 0,
      source: 'Google Ads Transparency [extension]',
      active: true,
      meta: { ...(rec.meta || {}), ...(advertiserId ? { advertiserId } : {}) }
    });
  }

  function cardRoot(el) {
    return el.closest(
      '[class*="creative"], [class*="Creative"], [class*="card"], [class*="Card"], ' +
      '[class*="report"], [class*="Report"], mat-card, [role="listitem"], [role="article"]'
    ) || el.parentElement?.parentElement || el;
  }

  /* ---------- 1. 创意详情链接 /creative/ ---------- */
  document.querySelectorAll('a[href*="/creative/"]').forEach((a) => {
    const href = a.href;
    const crMatch = href.match(/creative\/(CR[\w-]+)/i);
    const creativeId = crMatch ? crMatch[1] : hashStr(href);
    const scopedId = scopeKey(creativeId);
    const root = cardRoot(a);
    const text = (root.innerText || a.innerText || '').trim();
    const lines = text.split('\n').map((l) => l.trim()).filter((l) => l && !isNoiseLine(l));
    const headline = lines.find((l) => l.length > 3 && !/^last shown|^first shown/i.test(l)) || lines[0] || '';
    const body = lines.filter((l) => l !== headline).slice(0, 5).join(' · ');
    const dates = parseDates(text);
    const advLink = root.querySelector('a[href*="/advertiser/"]') || document.querySelector('a[href*="/advertiser/"]');
    const advId = advLink?.href.match(/\/advertiser\/(AR[\w-]+)/i)?.[1] || advertiserIdFromPath;

    addRecord({
      advertiser: inferAdvertiserName(root),
      advertiser_id: advId,
      landing_page: pickExternalLanding(root, domainParam),
      creative_hash: creativeId,
      external_id: scopedId,
      platform: platformParam,
      region,
      headline,
      body,
      format: inferFormat(text, href),
      channel: platformParam || inferFormat(text, href),
      ...dates,
      meta: { atc_url: href, extract: 'creative-link', region, platform: platformParam }
    });
  });

  /* ---------- 2. 广告主报告块 tfaaReport* ---------- */
  document.querySelectorAll('[class*="tfaaReport"], .tfaaReportVerified').forEach((block) => {
    const text = (block.innerText || '').trim();
    if (!text || text.length < 4) return;
    const advA = block.querySelector('a[href*="/advertiser/"]') || block.closest('a[href*="/advertiser/"]');
    const advId = advA?.href.match(/\/advertiser\/(AR[\w-]+)/i)?.[1] || '';
    const lines = text.split('\n').map((l) => l.trim()).filter(Boolean);
    const nameLine = lines.find((l) => !/^\d+\s*ads?$/i.test(l) && !/^verified$/i.test(l) && l.length > 1) || lines[0];
    const adCountM = text.match(/([\d,]+)\s*ads?\b/i);
    const dates = parseDates(text);

    addRecord({
      advertiser: nameLine || inferAdvertiserName(block),
      advertiser_id: advId,
      landing_page: advA ? advA.href : (advId ? `https://adstransparency.google.com/advertiser/${advId}?region=${encodeURIComponent(region)}` : pickExternalLanding(block, domainParam)),
      creative_hash: hashStr(`report:${advId || nameLine}:${text.slice(0, 200)}`),
      external_id: advId ? `report:${advId}` : hashStr(`report:${nameLine}`),
      headline: nameLine,
      body: adCountM ? `${adCountM[1]} ads · ${region}${platformParam ? ' · ' + platformParam : ''}` : text.slice(0, 240),
      format: 'report',
      platform: platformParam,
      region,
      channel: platformParam || 'report',
      ...dates,
      meta: { extract: 'tfaaReport', ad_count: adCountM ? adCountM[1] : null, region, platform: platformParam }
    });
  });

  /* ---------- 3. 广告主页 /advertiser/AR… 上的可见素材块（无 /creative/ 链接时） ---------- */
  if (advertiserIdFromPath && records.length === 0) {
    const advName = inferAdvertiserName(document);
    document.querySelectorAll('[role="listitem"], [class*="creative"], [class*="Creative"]').forEach((node, idx) => {
      const text = (node.innerText || '').trim();
      if (!text || text.length < 8) return;
      if (/^last shown|^first shown|^format|^platform/i.test(text)) return;
      const lines = text.split('\n').map((l) => l.trim()).filter((l) => l && !isNoiseLine(l));
      if (!lines.length) return;
      const headline = lines[0] || '';
      const body = lines.slice(1, 4).join(' · ');
      addRecord({
        advertiser: advName,
        advertiser_id: advertiserIdFromPath,
        landing_page: pickExternalLanding(node, domainParam),
        creative_hash: hashStr(`${advertiserIdFromPath}:${idx}:${headline}:${body}`),
        external_id: `${advertiserIdFromPath}:block:${idx}`,
        headline,
        body,
        format: inferFormat(text, ''),
        ...parseDates(text),
        meta: { extract: 'advertiser-block' }
      });
    });
  }

  let pageType = 'search';
  if (advertiserIdFromPath) pageType = 'advertiser';
  else if (domainParam) pageType = 'domain';
  if (location.pathname.includes('/creative/')) pageType = 'creative';

  return {
    ok: true,
    pageType,
    region,
    platform: platformParam || null,
    domain: domainParam,
    advertiserId: advertiserIdFromPath,
    url: location.href,
    title: document.title,
    records,
    count: records.length,
    extractedAt: new Date().toISOString()
  };
})();
