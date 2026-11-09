/**
 * Google Ads Transparency · RPC 采集（SearchService/SearchCreatives）
 * 在 ATC 页面上下文中 fetch，携带浏览器 cookie，支持 cursor 分页拉全量
 */
(function extractAtcRpc() {
  const BASE = 'https://adstransparency.google.com';
  const RPC = BASE + '/anji/_/rpc/';
  const FORMAT = { 1: 'TEXT', 2: 'IMAGE', 3: 'VIDEO' };
  const FORMAT_BY_NAME = { TEXT: 1, IMAGE: 2, VIDEO: 3, text: 1, image: 2, video: 3 };
  const GEO = {
    US: 2840, DE: 2276, FR: 2250, GB: 2826, UA: 2804, CN: 2156, HK: 2344, TW: 2158,
    JP: 2392, KR: 2410, AU: 2036, CA: 2124, MT: 2470, IN: 2356, BR: 2076, IT: 2380,
    ES: 2724, NL: 2528, MX: 2484, PL: 2616, SE: 2752, CH: 2756, AT: 2040, BE: 2056
  };

  function fail(error, extra) {
    return { ok: false, error, records: [], count: 0, mode: 'rpc', ...(extra || {}) };
  }

  function sleep(ms) {
    return new Promise(r => setTimeout(r, ms));
  }

  function hashStr(s) {
    const t = String(s || '');
    let h = 5381;
    for (let i = 0; i < t.length; i++) h = ((h * 33) ^ t.charCodeAt(i)) >>> 0;
    return 'h' + h.toString(16);
  }

  function parseTs(obj) {
    if (obj && typeof obj === 'object' && obj['1'] != null) {
      try {
        return new Date(Number(obj['1']) * 1000).toISOString().slice(0, 10);
      } catch (_) {}
    }
    return '';
  }

  function yyyymmdd(iso) {
    if (!iso) return null;
    const d = iso.replace(/[^\d]/g, '').slice(0, 8);
    return d.length === 8 ? parseInt(d, 10) : null;
  }

  function unescapeHtml(s) {
    const el = document.createElement('textarea');
    el.innerHTML = s;
    return el.value;
  }

  function isGoogleAssetUrl(url) {
    return /google\.com|googlesyndication|gstatic|googleusercontent|tpc\.goog|ggpht/i.test(String(url || ''));
  }

  function normalizeExternalUrl(raw, fallbackDomain) {
    const s = String(raw || '').trim();
    if (!s) return '';
    if (/^https?:\/\//i.test(s)) return isGoogleAssetUrl(s) ? '' : s;
    if (/^[a-z0-9.-]+\.[a-z]{2,}/i.test(s)) return `https://${s.replace(/^www\./, '')}`;
    if (fallbackDomain) return `https://${fallbackDomain.replace(/^www\./, '')}/${s.replace(/^\//, '')}`;
    return '';
  }

  /** 尝试从 TEXT 广告 preview URL 的 base64 参数解码标题/描述/落地页 */
  function decodeSearchPreview(url) {
    if (!url) return null;
    try {
      const u = new URL(url);
      const candidates = [];
      u.searchParams.forEach((v) => candidates.push(v));
      const pathSeg = u.pathname.split('/').pop();
      if (pathSeg && pathSeg.length > 40) candidates.push(pathSeg);
      for (const raw of candidates) {
        if (!raw || raw.length < 16) continue;
        const pad = raw + '='.repeat((4 - raw.length % 4) % 4);
        let json;
        try {
          json = JSON.parse(atob(pad.replace(/-/g, '+').replace(/_/g, '/')));
        } catch (_) { continue; }
        const pick = (obj) => {
          if (!obj || typeof obj !== 'object') return null;
          const headline = obj.headline || obj.title || obj['3'] || obj[3] || '';
          const desc = obj.description || obj.body || obj['4'] || obj[4] || '';
          const dest = obj.destination_url || obj.final_url || obj.url || obj['5'] || obj[5] || '';
          if (headline || desc || dest) return { headline: String(headline), description: String(desc), destination_url: String(dest) };
          return null;
        };
        const direct = pick(json);
        if (direct) return direct;
        if (Array.isArray(json)) {
          for (const row of json) {
            const got = pick(row);
            if (got) return got;
          }
        }
        if (Array.isArray(json?.['1'])) {
          for (const row of json['1']) {
            const got = pick(row);
            if (got) return got;
          }
        }
      }
    } catch (_) {}
    return null;
  }

  function extractPreviewText(prev) {
    const html = prev?.['3']?.['2'] || '';
    if (!html) return { headline: '', body: '' };
    const altM = String(html).match(/alt="([^"]+)"/i);
    const titleM = String(html).match(/title="([^"]+)"/i);
    const textOnly = String(html).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
    return {
      headline: (altM && altM[1]) || (titleM && titleM[1]) || '',
      body: textOnly.slice(0, 240)
    };
  }

  async function atcRpc(method, payload, retries = 3) {
    const body = new URLSearchParams({
      'f.req': JSON.stringify(payload)
    });
    let delay = 800;
    for (let i = 0; i < retries; i++) {
      try {
        const r = await fetch(RPC + method + '?authuser=', {
          method: 'POST',
          credentials: 'include',
          headers: {
            'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8',
            'X-Same-Domain': '1'
          },
          body
        });
        if (r.status === 429 || r.status === 503) {
          await sleep(delay);
          delay *= 2;
          continue;
        }
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const data = await r.json();
        if (typeof data?.['2'] === 'string' && /Exception/i.test(data['2'])) {
          throw new Error(String(data['2']).slice(0, 160));
        }
        return data;
      } catch (e) {
        if (i === retries - 1) throw e;
        await sleep(delay);
        delay *= 2;
      }
    }
    throw new Error('rpc_failed');
  }

  function parseCreative(c, ctx) {
    const prev = c?.['3'] || {};
    let imageUrl = null;
    let previewUrl = null;
    if (prev['3']?.['2']) {
      const m = String(prev['3']['2']).match(/src="([^"]+)"/);
      if (m) imageUrl = unescapeHtml(m[1]);
    }
    if (prev['1']?.['4']) previewUrl = prev['1']['4'];
    const advertiserId = c?.['1'] || '';
    const creativeId = c?.['2'] || '';
    const advertiserName = c?.['12'] || advertiserId;
    const fmt = (FORMAT[c?.['4']] || 'TEXT').toLowerCase();
    const firstShown = parseTs(c?.['6']);
    const lastShown = parseTs(c?.['7']);
    const atcUrl = `${BASE}/advertiser/${advertiserId}/creative/${creativeId}?region=${encodeURIComponent(ctx.region)}`;
    const scopedId = `${creativeId}:${ctx.region}:${ctx.platform || 'ALL'}`;

    let headline = '';
    let body = '';
    let destination = '';
    const decoded = decodeSearchPreview(previewUrl);
    if (decoded) {
      headline = decoded.headline || '';
      body = decoded.description || '';
      destination = normalizeExternalUrl(decoded.destination_url, ctx.domain);
    }
    if (!headline) {
      const fromPreview = extractPreviewText(prev);
      headline = fromPreview.headline;
      if (!body && fromPreview.body) body = fromPreview.body;
    }
    if (!headline) headline = advertiserName;
    if (!body) {
      body = [fmt.toUpperCase(), firstShown && `first ${firstShown}`, lastShown && `last ${lastShown}`].filter(Boolean).join(' · ');
    }

    let landing = destination;
    if (!landing && ctx.domain) landing = `https://${ctx.domain.replace(/^www\./, '')}/`;
    if (!landing || isGoogleAssetUrl(landing)) landing = atcUrl;

    return {
      advertiser: advertiserName,
      advertiser_id: advertiserId,
      landing_page: landing,
      creative_hash: creativeId || hashStr(`${advertiserName}|${landing}|${headline}`),
      external_id: scopedId,
      headline,
      body,
      domain: ctx.domain || '',
      format: fmt,
      channel: ctx.platform || (fmt === 'video' ? 'YOUTUBE' : fmt === 'image' ? 'DISPLAY' : 'SEARCH'),
      platform: ctx.platform || '',
      country: ctx.region,
      region: ctx.region,
      source: 'Google Ads Transparency [rpc]',
      active: true,
      meta: {
        extract: 'rpc',
        advertiserId,
        creativeId,
        imageUrl,
        previewUrl,
        destination_url: destination || null,
        firstShown,
        lastShown,
        atc_url: atcUrl
      }
    };
  }

  async function creativesPage(ctx) {
    const f = {};
    if (ctx.advertiserId) {
      f['13'] = { '1': [ctx.advertiserId] };
    }
    if (ctx.domain) {
      f['12'] = { '1': ctx.domain, '2': true };
    }
    if (ctx.format && FORMAT_BY_NAME[ctx.format]) {
      f['4'] = FORMAT_BY_NAME[ctx.format];
    }
    if (ctx.geoIds?.length) {
      f['8'] = ctx.geoIds;
    }
    if (ctx.startDate) f['6'] = ctx.startDate;
    if (ctx.endDate) f['7'] = ctx.endDate;

    const viewerGeo = GEO[ctx.region] || GEO.US;
    const payload = {
      '2': ctx.pageSize || 40,
      '3': f,
      '7': { '1': 1, '2': 0, '3': viewerGeo }
    };
    if (ctx.cursor) payload['4'] = ctx.cursor;

    const data = await atcRpc('SearchService/SearchCreatives', payload);
    const items = (data['1'] || []).map(c => parseCreative(c, ctx));
    return {
      items,
      cursor: data['2'] || null,
      totalMin: data['4'] != null ? Number(data['4']) : null,
      totalMax: data['5'] != null ? Number(data['5']) : null
    };
  }

  async function searchAdvertisers(query, max = 20) {
    const data = await atcRpc('SearchService/SearchSuggestions', {
      '1': query,
      '2': max,
      '3': 10,
      '5': { '1': 1 }
    });
    const out = [];
    for (const row of data['1'] || []) {
      if (row['1']) {
        const a = row['1'];
        out.push({
          id: a['2'],
          name: a['1'],
          region: a['3']
        });
      }
    }
    return out;
  }

  async function fetchAllCreatives(ctx) {
    const maxPages = ctx.maxPages || 25;
    const maxRecords = ctx.maxRecords || 800;
    const all = [];
    const seen = new Set();
    let cursor = null;
    let pages = 0;

    while (pages < maxPages && all.length < maxRecords) {
      const page = await creativesPage({ ...ctx, cursor });
      for (const rec of page.items) {
        const key = rec.external_id || rec.creative_hash;
        if (seen.has(key)) continue;
        seen.add(key);
        all.push(rec);
      }
      pages += 1;
      if (!page.cursor || page.items.length === 0) break;
      cursor = page.cursor;
      await sleep(ctx.pageDelay || 420);
    }
    return { records: all, pages, totalMin: null, totalMax: null };
  }

  if (!location.hostname.includes('adstransparency.google.com')) {
    return fail('not_atc');
  }

  const opts = window.__atcRpcOpts || {};
  const params = new URLSearchParams(location.search);
  const region = (opts.region || params.get('region') || params.get('country') || 'US').toUpperCase();
  const platform = (opts.platform || params.get('platform') || '').toUpperCase();
  const domain = (opts.domain || params.get('domain') || '').toLowerCase().replace(/^www\./, '');
  const startIso = opts.startDate || params.get('start-date') || '';
  const endIso = opts.endDate || params.get('end-date') || '';
  const format = (opts.format || params.get('format') || '').toUpperCase();
  const advertiserId = opts.advertiserId || (location.pathname.match(/\/advertiser\/(AR[\w-]+)/i) || [])[1] || '';

  const ctx = {
    region,
    platform,
    domain,
    format: format || undefined,
    startDate: yyyymmdd(startIso),
    endDate: yyyymmdd(endIso),
    geoIds: GEO[region] ? [GEO[region]] : undefined,
    advertiserId: advertiserId || undefined,
    maxPages: opts.maxPages || 25,
    maxRecords: opts.maxRecords || 800,
    pageDelay: opts.pageDelay || 420
  };

  return (async () => {
    try {
      let records = [];
      let advertisers = [];

      if (ctx.advertiserId) {
        const res = await fetchAllCreatives(ctx);
        records = res.records;
      } else if (ctx.domain) {
        const res = await fetchAllCreatives(ctx);
        records = res.records;
        if (records.length < 5) {
          advertisers = await searchAdvertisers(ctx.domain, 15);
          for (const adv of advertisers.slice(0, opts.maxAdvertisers || 10)) {
            if (!adv.id) continue;
            const sub = await fetchAllCreatives({ ...ctx, advertiserId: adv.id, domain: undefined });
            records = records.concat(sub.records);
            await sleep(500);
          }
        }
      } else {
        return fail('missing_domain_or_advertiser');
      }

      const dedup = new Map();
      for (const r of records) {
        const k = `${r.advertiser}::${r.external_id}`;
        if (!dedup.has(k)) dedup.set(k, r);
      }
      records = [...dedup.values()];

      return {
        ok: true,
        mode: 'rpc',
        pageType: ctx.advertiserId ? 'advertiser' : 'domain',
        region,
        platform: platform || null,
        domain,
        advertiserId: ctx.advertiserId || null,
        url: location.href,
        records,
        count: records.length,
        advertisersFound: advertisers.length,
        advertisers: advertisers.map(a => ({
          id: a.id,
          name: a.name,
          region: a.region || region,
          domain
        })),
        extractedAt: new Date().toISOString()
      };
    } catch (e) {
      return fail(String(e.message || e), { mode: 'rpc' });
    }
  })();
})();
