/**
 * ATC 页预处理：点击 See all ads + 滚动懒加载全部创意
 * 可选配置：window.__atcPrepareOpts = { maxScrolls, scrollDelay, targetCreatives }
 */
(async function prepareAtcPageRun() {
  const opts = window.__atcPrepareOpts || {};
  const scrollDelay = opts.scrollDelay ?? 650;
  const actions = [];

  function sleep(ms) {
    return new Promise(r => setTimeout(r, ms));
  }

  function countCreatives() {
    return document.querySelectorAll('a[href*="/creative/"]').length;
  }

  function parseExpectedAdCount() {
    const text = document.body?.innerText || '';
    const patterns = [
      /~\s*([\d,]+)\s*ads?\b/i,
      /([\d,]+)\s*ads?\s*found/i,
      /共\s*([\d,]+)\s*条广告/,
      /([\d,]+)\s*条广告/
    ];
    for (const re of patterns) {
      const m = text.match(re);
      if (m) {
        const n = parseInt(m[1].replace(/,/g, ''), 10);
        if (n > 0) return n;
      }
    }
    return 0;
  }

  function findScrollRoot() {
    const candidates = [
      document.querySelector('main'),
      document.querySelector('[role="main"]'),
      document.querySelector('.scroll-container'),
      document.documentElement
    ];
    const all = document.querySelectorAll('div, section');
    for (const el of all) {
      const st = getComputedStyle(el);
      const oy = st.overflowY;
      if ((oy === 'auto' || oy === 'scroll') && el.scrollHeight > el.clientHeight + 80) {
        candidates.push(el);
      }
    }
    let best = document.scrollingElement || document.body;
    let bestDelta = 0;
    for (const el of candidates) {
      if (!el) continue;
      const delta = el.scrollHeight - el.clientHeight;
      if (delta > bestDelta) {
        bestDelta = delta;
        best = el;
      }
    }
    return best;
  }

  function scrollRootToBottom(root) {
    if (root === document.body || root === document.documentElement || root === document.scrollingElement) {
      window.scrollTo({ top: document.body.scrollHeight, behavior: 'auto' });
    } else {
      root.scrollTop = root.scrollHeight;
      root.dispatchEvent(new Event('scroll', { bubbles: true }));
    }
  }

  function isVisible(el) {
    if (!el) return false;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const st = getComputedStyle(el);
    return st.visibility !== 'hidden' && st.display !== 'none' && st.opacity !== '0';
  }

  function findSeeAllAdsButton() {
    const patterns = [
      /^see all ads$/i,
      /see all ads/i,
      /view all ads/i,
      /show all ads/i,
      /all ads/i,
      /查看所有广告/,
      /查看全部广告/,
      /查看所有/,
      /全部广告/,
      /toutes les annonces/i,
      /alle anzeigen/i,
      /todos los anuncios/i
    ];
    const nodes = document.querySelectorAll(
      'button, a, [role="button"], span, div, material-button, .mdc-button'
    );
    for (const re of patterns) {
      for (const el of nodes) {
        const t = (el.textContent || '').trim();
        const aria = (el.getAttribute('aria-label') || '').trim();
        const label = t.length <= 80 ? t : '';
        if ((label && re.test(label)) || (aria && re.test(aria))) {
          if (isVisible(el)) return el;
        }
      }
    }
    return null;
  }

  async function clickSeeAllAds() {
    const btn = findSeeAllAdsButton();
    if (!btn) return false;
    try {
      btn.scrollIntoView({ block: 'center', behavior: 'auto' });
      await sleep(400);
      btn.click();
      actions.push('clicked_see_all_ads');
      await sleep(2200);
      return true;
    } catch (_) {
      actions.push('see_all_click_failed');
      return false;
    }
  }

  let expected = opts.targetCreatives || parseExpectedAdCount();
  let maxScrolls = opts.maxScrolls ?? Math.min(80, Math.max(20, Math.ceil((expected || 40) / 3)));
  if (opts.aggressive) maxScrolls = Math.max(maxScrolls, 60);

  await sleep(800);
  const clicked1 = await clickSeeAllAds();
  if (!clicked1) actions.push('see_all_not_found');

  expected = expected || parseExpectedAdCount();
  const scrollRoot = findScrollRoot();
  actions.push(`scroll_root:${scrollRoot.tagName || 'body'}`);

  let lastCount = countCreatives();
  let lastHeight = scrollRoot.scrollHeight || document.body.scrollHeight;
  let staleScroll = 0;
  let staleCount = 0;

  for (let i = 0; i < maxScrolls; i++) {
    scrollRootToBottom(scrollRoot);
    await sleep(scrollDelay);

    const count = countCreatives();
    const h = scrollRoot.scrollHeight || document.body.scrollHeight;

    if (count > lastCount) {
      staleCount = 0;
      lastCount = count;
      actions.push(`creatives_${count}`);
    } else {
      staleCount += 1;
    }

    if (h <= lastHeight + 15) {
      staleScroll += 1;
    } else {
      staleScroll = 0;
      lastHeight = h;
    }

    if (expected > 0 && count >= expected) {
      actions.push(`target_reached:${count}/${expected}`);
      break;
    }

    if (staleScroll >= 4 && staleCount >= 3) {
      if (i < maxScrolls - 5) {
        const clicked = await clickSeeAllAds();
        if (clicked) {
          staleScroll = 0;
          staleCount = 0;
          continue;
        }
      }
      actions.push(`scroll_done_stale:creatives=${count}`);
      break;
    }

    if (i > 0 && i % 8 === 0) {
      await clickSeeAllAds();
    }

    actions.push(`scroll_${i + 1}`);
  }

  window.scrollTo({ top: 0, behavior: 'auto' });

  const finalCount = countCreatives();
  return {
    ok: true,
    actions,
    creativeLinks: finalCount,
    advertiserLinks: document.querySelectorAll('a[href*="/advertiser/"]').length,
    adCountHint: String(parseExpectedAdCount() || expected || ''),
    expectedAds: expected,
    scrollHeight: document.body.scrollHeight,
    maxScrollsUsed: maxScrolls
  };
})();
