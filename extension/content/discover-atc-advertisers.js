/**
 * 发现当前 ATC 页面上所有广告主 /advertiser/AR… 链接
 */
(function discoverAtcAdvertisers() {
  if (!location.hostname.includes('adstransparency.google.com')) {
    return { ok: false, error: 'not_atc', advertisers: [] };
  }

  const params = new URLSearchParams(location.search);
  const region = (params.get('region') || params.get('country') || 'US').toUpperCase();
  const platform = (params.get('platform') || '').toUpperCase();
  const domain = (params.get('domain') || '').toLowerCase().replace(/^www\./, '');
  const seen = new Map();

  function cleanName(text) {
    return String(text || '')
      .replace(/\s*·?\s*Verified\s*$/i, '')
      .replace(/\s*已验证\s*$/i, '')
      .replace(/\s+/g, ' ')
      .trim();
  }

  document.querySelectorAll('a[href*="/advertiser/"]').forEach((a) => {
    const m = a.href.match(/\/advertiser\/(AR[\w-]+)/i);
    if (!m) return;
    const id = m[1];
    if (seen.has(id)) return;
    let name = cleanName(a.textContent);
    if (!name || name.length > 120 || /^AR[\w-]+$/i.test(name)) {
      const card = a.closest('[class*="card"], [role="listitem"], [class*="creative"], mat-card') || a.parentElement;
      const lines = (card?.innerText || '').split('\n').map(l => l.trim()).filter(Boolean);
      name = lines.find(l => l.length > 2 && !/verified|last shown|first shown/i.test(l)) || name || id;
      name = cleanName(name);
    }
    const u = new URL(`https://adstransparency.google.com/advertiser/${id}`);
    u.searchParams.set('region', region);
    if (platform) u.searchParams.set('platform', platform);
    seen.set(id, { id, name: name || id, url: u.toString(), region, platform: platform || null });
  });

  const advertisers = [...seen.values()];
  return {
    ok: true,
    domain,
    region,
    platform: platform || null,
    url: location.href,
    count: advertisers.length,
    advertisers
  };
})();
