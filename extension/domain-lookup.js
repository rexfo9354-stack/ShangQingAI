/* 域名 RDAP 查询：注册日期、注册国家 */

const DOMAIN_LOOKUP_CACHE = new Map();
const CACHE_TTL_MS = 24 * 60 * 60 * 1000;

const COUNTRY_NAMES_ZH = {
  US: '美国', CN: '中国', HK: '中国香港', TW: '中国台湾', MO: '中国澳门',
  GB: '英国', UK: '英国', DE: '德国', FR: '法国', IT: '意大利', ES: '西班牙',
  NL: '荷兰', BE: '比利时', CH: '瑞士', AT: '奥地利', SE: '瑞典', NO: '挪威',
  DK: '丹麦', FI: '芬兰', PL: '波兰', CZ: '捷克', PT: '葡萄牙', IE: '爱尔兰',
  JP: '日本', KR: '韩国', SG: '新加坡', MY: '马来西亚', TH: '泰国', VN: '越南',
  ID: '印度尼西亚', PH: '菲律宾', IN: '印度', AU: '澳大利亚', NZ: '新西兰',
  CA: '加拿大', MX: '墨西哥', BR: '巴西', AR: '阿根廷', CL: '智利',
  RU: '俄罗斯', UA: '乌克兰', TR: '土耳其', IL: '以色列', AE: '阿联酋',
  SA: '沙特阿拉伯', ZA: '南非', EG: '埃及', IS: '冰岛', LU: '卢森堡',
  CY: '塞浦路斯', MT: '马耳他', EE: '爱沙尼亚', LV: '拉脱维亚', LT: '立陶宛',
  RO: '罗马尼亚', BG: '保加利亚', HU: '匈牙利', GR: '希腊', SK: '斯洛伐克',
  SI: '斯洛文尼亚', HR: '克罗地亚', RS: '塞尔维亚', PA: '巴拿马', VG: '英属维尔京群岛',
  KY: '开曼群岛', SC: '塞舌尔', MU: '毛里求斯'
};

const COUNTRY_NAME_TO_CODE = {
  'UNITED STATES': 'US', 'UNITED STATES OF AMERICA': 'US', USA: 'US',
  CHINA: 'CN', 'HONG KONG': 'HK', TAIWAN: 'TW', 'UNITED KINGDOM': 'GB',
  GERMANY: 'DE', FRANCE: 'FR', CANADA: 'CA', AUSTRALIA: 'AU', JAPAN: 'JP',
  SINGAPORE: 'SG', NETHERLANDS: 'NL', IRELAND: 'IE', SWITZERLAND: 'CH'
};

const TWO_PART_TLDS = new Set([
  'co.uk', 'org.uk', 'me.uk', 'com.cn', 'net.cn', 'org.cn', 'co.jp', 'ne.jp', 'or.jp',
  'com.au', 'net.au', 'org.au', 'co.nz', 'com.br', 'com.mx', 'com.tw', 'com.hk',
  'com.sg', 'co.kr', 'com.tr', 'co.in', 'com.ar', 'co.za', 'com.co'
]);

const FETCH_HEADERS = {
  Accept: 'application/rdap+json, application/json',
  'User-Agent': 'Mozilla/5.0 (compatible; CompetitorRadar/1.3.1; RDAP lookup)'
};

function emptyDomainInfo() {
  return {
    domainRegisteredAt: '',
    domainRegistrantCountry: '',
    domainRegistrantCountryLabel: '',
    domainCountrySource: '',
    domainIp: '',
    domainIps: '',
    domainLookupDomain: '',
    domainLookupNote: ''
  };
}

function isRedactedValue(val) {
  if (val == null || val === '') return true;
  const s = String(val).trim().toUpperCase();
  return /REDACTED|NOT DISCLOSED|DATA PROTECT|GDPR|PRIVACY|STATUTORY|WITHHELD|UNAVAILABLE|CONFIDENTIAL|^\*+$/.test(s);
}

function normalizeCountryCode(raw) {
  const s = String(raw ?? '').trim();
  if (!s || isRedactedValue(s)) return '';
  if (/^[A-Za-z]{2}$/.test(s)) return s.toUpperCase();
  const mapped = COUNTRY_NAME_TO_CODE[s.toUpperCase().replace(/\./g, '')];
  if (mapped) return mapped;
  const letters = s.replace(/[^A-Za-z]/g, '').toUpperCase();
  if (letters.length === 2) return letters;
  return '';
}

function countryLabel(code, source = '') {
  const c = normalizeCountryCode(code);
  if (!c) return '';
  const name = COUNTRY_NAMES_ZH[c] || c;
  if (source === 'registrar') return `${name}（注册商）`;
  if (source === 'hosting') return `${name}（站点托管）`;
  return name;
}

function toRegistrableDomain(host) {
  const parts = host.split('.').filter(Boolean);
  if (parts.length <= 2) return host;
  const last2 = parts.slice(-2).join('.');
  const last3 = parts.slice(-3).join('.');
  if (TWO_PART_TLDS.has(last2)) return last3;
  const sld = parts[parts.length - 2];
  if (parts.length >= 3 && ['co', 'com', 'net', 'org', 'gov', 'ac', 'edu', 'ne', 'or'].includes(sld)) {
    return last3;
  }
  return last2;
}

function extractLookupDomain(url) {
  try {
    const host = new URL(url).hostname.toLowerCase().replace(/^www\./, '');
    if (!host || host === 'localhost' || /^\d+\.\d+\.\d+\.\d+$/.test(host)) return null;
    if (host.endsWith('.myshopify.com') && host !== 'myshopify.com') {
      return { skip: true, reason: 'Shopify 子域名无法查询独立注册信息' };
    }
    return { domain: toRegistrableDomain(host) };
  } catch (_) {
    return null;
  }
}

function findVcardValue(vcardArray, keys) {
  const items = Array.isArray(vcardArray?.[1]) ? vcardArray[1] : [];
  const wanted = new Set(keys.map(k => k.toLowerCase()));
  for (const item of items) {
    if (!Array.isArray(item)) continue;
    const key = String(item[0] || '').toLowerCase();
    if (!wanted.has(key)) continue;
    const val = item[3];
    if (Array.isArray(val)) {
      const cc = val[6] || val[5] || val[val.length - 1];
      if (cc && !isRedactedValue(cc)) return String(cc).trim();
    } else if (val != null && !isRedactedValue(val)) {
      return String(val).trim();
    }
  }
  return '';
}

function entityCountry(entity) {
  if (!entity) return '';
  if (entity.country && !isRedactedValue(entity.country)) {
    return normalizeCountryCode(entity.country);
  }
  const fromVcard = findVcardValue(entity.vcardArray, ['country', 'country-name', 'adr']);
  return normalizeCountryCode(fromVcard);
}

function collectEntitiesByRole(entities, role, out = [], depth = 0) {
  if (!Array.isArray(entities) || depth > 5) return out;
  for (const entity of entities) {
    if ((entity?.roles || []).includes(role)) out.push(entity);
    if (entity?.entities?.length) collectEntitiesByRole(entity.entities, role, out, depth + 1);
  }
  return out;
}

function isRegistrantCountryRedacted(data) {
  const redacted = data?.redacted;
  if (!Array.isArray(redacted)) return false;
  return redacted.some(item => /registrant country/i.test(String(item?.name?.description || '')));
}

function isRegistrantEntityRedacted(entity) {
  const remarks = (entity?.remarks || []).flatMap(r => r.description || []);
  if (remarks.some(d => /redact|privacy|protect|gdpr/i.test(String(d)))) return true;
  const fn = findVcardValue(entity?.vcardArray, ['fn', 'org']);
  if (isRedactedValue(fn)) return true;
  const cc = findVcardValue(entity?.vcardArray, ['country', 'country-name']);
  if (cc && isRedactedValue(cc)) return true;
  return false;
}

function parseRegistrationDate(events) {
  if (!Array.isArray(events)) return '';
  const reg = events.find(e => e?.eventAction === 'registration');
  return reg?.eventDate || '';
}

function resolveCountryFromRdap(data) {
  const registrants = collectEntitiesByRole(data?.entities, 'registrant');
  let privacyRedacted = isRegistrantCountryRedacted(data);

  for (const entity of registrants) {
    if (isRegistrantEntityRedacted(entity)) {
      privacyRedacted = true;
      continue;
    }
    const cc = entityCountry(entity);
    if (cc) return { country: cc, source: 'registrant', privacyRedacted: false };
  }

  if (privacyRedacted || registrants.length) {
    return { country: '', source: 'privacy', privacyRedacted: true };
  }

  const registrars = collectEntitiesByRole(data?.entities, 'registrar');
  for (const entity of registrars) {
    const cc = entityCountry(entity);
    if (cc) return { country: cc, source: 'registrar', privacyRedacted: false };
  }

  const admin = collectEntitiesByRole(data?.entities, 'administrative');
  for (const entity of admin) {
    const cc = entityCountry(entity);
    if (cc) return { country: cc, source: 'registrar', privacyRedacted: false };
  }

  return { country: '', source: '', privacyRedacted: false };
}

function parseRdap(data, domain) {
  if (!data || typeof data !== 'object') {
    return { ...emptyDomainInfo(), domainLookupDomain: domain, domainLookupNote: '未查询到 RDAP 数据' };
  }

  const registeredAt = parseRegistrationDate(data.events);
  const countryInfo = resolveCountryFromRdap(data);
  let note = '';

  if (countryInfo.privacyRedacted && !countryInfo.country) {
    note = '注册人国家未公开（WHOIS 隐私保护 / GDPR，.com 等域名常见）';
  } else if (countryInfo.source === 'registrar') {
    note = '注册人国家未公开，显示注册商所在国（仅供参考）';
  }

  const label = countryInfo.privacyRedacted && !countryInfo.country
    ? '隐私保护'
    : countryLabel(countryInfo.country, countryInfo.source);

  return {
    domainRegisteredAt: registeredAt,
    domainRegistrantCountry: countryInfo.country,
    domainRegistrantCountryLabel: label,
    domainCountrySource: countryInfo.source,
    domainLookupDomain: domain,
    domainLookupNote: note
  };
}

async function fetchJson(url, timeoutMs = 8000) {
  const res = await fetch(url, {
    headers: FETCH_HEADERS,
    signal: AbortSignal.timeout(timeoutMs)
  });
  if (!res.ok) return null;
  return res.json();
}

async function fetchRdap(domain) {
  const tld = domain.split('.').pop()?.toLowerCase();
  const urls = [];
  if (tld === 'com' || tld === 'net') {
    urls.push(`https://rdap.verisign.com/${tld}/v1/domain/${encodeURIComponent(domain)}`);
  }
  if (tld === 'org') {
    urls.push(`https://rdap.publicinterestregistry.org/rdap/domain/${encodeURIComponent(domain)}`);
  }
  urls.push(`https://rdap.org/domain/${encodeURIComponent(domain)}`);

  for (const url of urls) {
    try {
      const data = await fetchJson(url, 8000);
      if (data?.ldhName || data?.events || data?.entities) return data;
    } catch (_) {}
  }
  return null;
}

async function fetchWaybackFirstSeen(domain) {
  const q = `https://web.archive.org/cdx/search/cdx?url=${encodeURIComponent(domain)}&output=json&fl=timestamp&limit=1&collapse=digest`;
  const data = await fetchJson(q, 6000);
  if (!Array.isArray(data) || data.length < 2 || !Array.isArray(data[1])) return '';
  const ts = String(data[1][0] || '');
  if (ts.length < 8) return '';
  return `${ts.slice(0, 4)}-${ts.slice(4, 6)}-${ts.slice(6, 8)}T00:00:00Z`;
}

async function resolveDomainAddresses(domain) {
  const ipv4 = [];
  const ipv6 = [];
  try {
    const a = await fetchJson(`https://dns.google/resolve?name=${encodeURIComponent(domain)}&type=A`, 5000);
    for (const ans of a?.Answer || []) {
      if (ans.type === 1 && ans.data && /^\d+\.\d+\.\d+\.\d+$/.test(ans.data) && !ipv4.includes(ans.data)) {
        ipv4.push(ans.data);
      }
    }
  } catch (_) {}
  try {
    const aaaa = await fetchJson(`https://dns.google/resolve?name=${encodeURIComponent(domain)}&type=AAAA`, 4000);
    for (const ans of aaaa?.Answer || []) {
      if (ans.type === 28 && ans.data && !ipv6.includes(ans.data)) ipv6.push(ans.data);
    }
  } catch (_) {}
  return { ipv4, ipv6, ip: ipv4[0] || '' };
}

async function fetchHostingCountryByIp(ip) {
  if (!ip || !/^\d+\.\d+\.\d+\.\d+$/.test(ip)) return '';
  const geo = await fetchJson(`https://ipwho.is/${encodeURIComponent(ip)}`, 5000);
  if (geo?.success === false) return '';
  return normalizeCountryCode(geo?.country_code || geo?.country || '');
}

async function lookupDomainInfo(url) {
  const extracted = extractLookupDomain(url);
  if (!extracted) return emptyDomainInfo();
  if (extracted.skip) {
    return { ...emptyDomainInfo(), domainLookupNote: extracted.reason };
  }

  const domain = extracted.domain;
  const cached = DOMAIN_LOOKUP_CACHE.get(domain);
  if (cached && Date.now() - cached.at < CACHE_TTL_MS) return cached.data;

  try {
    const [rdapData, dnsInfo] = await Promise.all([
      fetchRdap(domain),
      resolveDomainAddresses(domain).catch(() => ({ ipv4: [], ipv6: [], ip: '' }))
    ]);

    let result = parseRdap(rdapData, domain);
    const allIps = [...(dnsInfo.ipv4 || []), ...(dnsInfo.ipv6 || [])];
    result.domainIp = dnsInfo.ip || '';
    result.domainIps = allIps.join(', ');

    if (!result.domainRegisteredAt) {
      const firstSeen = await fetchWaybackFirstSeen(domain).catch(() => '');
      if (firstSeen) {
        result.domainRegisteredAt = firstSeen;
        result.domainLookupNote = result.domainLookupNote || '上线日期来自 Wayback 首次收录（近似值）';
      }
    }

    if (!result.domainRegistrantCountry && result.domainCountrySource === 'privacy') {
      result.domainRegistrantCountryLabel = '隐私保护';
    } else if (!result.domainRegistrantCountry) {
      const hosting = await fetchHostingCountryByIp(result.domainIp).catch(() => '');
      if (hosting) {
        result.domainRegistrantCountry = hosting;
        result.domainRegistrantCountryLabel = countryLabel(hosting, 'hosting');
        result.domainCountrySource = 'hosting';
        result.domainLookupNote = result.domainLookupNote || '注册国未公开，显示网站服务器所在国（仅供参考）';
      }
    }

    if (!result.domainIp && !result.domainRegisteredAt && !result.domainRegistrantCountryLabel && !result.domainLookupNote) {
      result.domainLookupNote = '未查询到域名注册信息';
    } else if (!result.domainIp && !result.domainLookupNote) {
      result.domainLookupNote = result.domainLookupNote || '未能解析 DNS A/AAAA 记录';
    }

    DOMAIN_LOOKUP_CACHE.set(domain, { at: Date.now(), data: result });
    return result;
  } catch (_) {
    return { ...emptyDomainInfo(), domainLookupDomain: domain, domainLookupNote: '域名查询超时或失败' };
  }
}
