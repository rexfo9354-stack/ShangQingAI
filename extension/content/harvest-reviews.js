/**
 * 在当前商品页尽可能拉取全部可见/翻页评论（由 background 注入执行）
 */
(async function harvestPaginatedReviews() {
  const maxPages = Math.min(Math.max(Number(window.__harvestReviewMaxPages) || 25, 1), 40);

  function parseRatingNumber(val) {
    const m = String(val ?? '').match(/(\d+(?:\.\d+)?)/);
    if (!m) return null;
    const n = parseFloat(m[1]);
    if (Number.isNaN(n)) return null;
    return Math.min(5, Math.max(0, n));
  }

  function normalizeReviewItem(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const rating = parseRatingNumber(raw.ratingValue ?? raw.rating);
    const author = String(raw.author?.name || raw.author || '匿名').trim().slice(0, 120);
    const title = String(raw.title || raw.name || '').trim();
    const body = String(raw.reviewBody || raw.body || raw.content || raw.text || '').trim();
    if (!body && !title) return null;
    return {
      author: author || '匿名',
      rating,
      title,
      body: body || title,
      date: String(raw.datePublished || raw.date || '').trim()
    };
  }

  function readDomReviewItems() {
    const items = [];
    document.querySelectorAll('[itemprop="review"]').forEach(el => {
      const item = normalizeReviewItem({
        author: el.querySelector('[itemprop="author"]')?.textContent,
        ratingValue: el.querySelector('[itemprop="ratingValue"]')?.getAttribute('content')
          || el.querySelector('[itemprop="ratingValue"]')?.textContent,
        name: el.querySelector('[itemprop="name"]')?.textContent,
        reviewBody: el.querySelector('[itemprop="reviewBody"]')?.textContent,
        datePublished: el.querySelector('[itemprop="datePublished"]')?.getAttribute('content')
          || el.querySelector('[itemprop="datePublished"]')?.textContent
      });
      if (item) items.push(item);
    });
    document.querySelectorAll('.yotpo-review, .jdgm-rev, .stamped-review, .okendo-review, [data-hook="review"]').forEach(el => {
      const item = normalizeReviewItem({
        author: el.querySelector('.yotpo-user-name, .jdgm-rev__author, .review-author, [class*="author"]')?.textContent,
        ratingValue: el.querySelector('[data-score]')?.getAttribute('data-score')
          || el.querySelector('.jdgm-rev__rating')?.getAttribute('data-score'),
        title: el.querySelector('.yotpo-review-title, .jdgm-rev__title, [data-hook="review-title"]')?.textContent,
        reviewBody: el.querySelector('.yotpo-review-content, .jdgm-rev__body, .review-content, [data-hook="review-body"]')?.textContent,
        datePublished: el.querySelector('.yotpo-review-date, .jdgm-rev__timestamp, [data-hook="review-date"]')?.textContent
      });
      if (item) items.push(item);
    });
    return items;
  }

  async function clickLoadMore() {
    const sels = [
      '.jdgm-rev-widg__load-more',
      '.yotpo .yotpo-load-more',
      '[data-load-more-reviews]',
      'button[class*="load-more" i]'
    ];
    for (const sel of sels) {
      const btn = document.querySelector(sel);
      if (btn && btn.offsetParent !== null && !btn.disabled) {
        btn.click();
        await new Promise(r => setTimeout(r, 900));
        return true;
      }
    }
    return false;
  }

  async function clickNextPage() {
    const sels = [
      'a.jdgm-paginate__next:not(.jdgm-disabled)',
      '.yotpo .yotpo-page-element:not(.yotpo-active)',
      'a[rel="next"]',
      'li.a-last:not(.a-disabled) a',
      '.pagination__next a:not([aria-disabled="true"])',
      'button[aria-label*="Next" i]:not([disabled])',
      'a[aria-label*="Next" i]'
    ];
    for (const sel of sels) {
      const el = document.querySelector(sel);
      if (el && el.offsetParent !== null && !el.classList.contains('disabled')) {
        el.click();
        await new Promise(r => setTimeout(r, 1100));
        return true;
      }
    }
    return false;
  }

  const seen = new Set();
  const merged = [];
  const addBatch = (rows) => {
    for (const item of rows) {
      const key = `${item.author}|${item.body}`.slice(0, 200).toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      merged.push(item);
    }
  };

  let staleRounds = 0;
  for (let page = 0; page < maxPages; page++) {
    const before = merged.length;
    for (let i = 0; i < 8; i++) {
      addBatch(readDomReviewItems());
      const loaded = await clickLoadMore();
      if (!loaded) break;
    }
    addBatch(readDomReviewItems());
    window.scrollTo(0, document.body.scrollHeight);
    await new Promise(r => setTimeout(r, 500));

    if (merged.length === before) staleRounds += 1;
    else staleRounds = 0;

    if (page < maxPages - 1) {
      const next = await clickNextPage();
      if (!next) break;
    }
    if (staleRounds >= 2) break;
    if (merged.length >= 800) break;
  }

  let ratingSum = 0;
  let ratingN = 0;
  merged.forEach(r => {
    if (r.rating != null) { ratingSum += r.rating; ratingN += 1; }
  });

  return {
    ok: true,
    url: location.href,
    count: merged.length,
    reviewItems: merged.slice(0, 800),
    reviewSummary: ratingN
      ? { rating: ratingSum / ratingN, count: merged.length, display: `★ ${(ratingSum / ratingN).toFixed(1)} · ${merged.length}条评价` }
      : (merged.length ? { count: merged.length, display: `${merged.length}条评价` } : null)
  };
})();
