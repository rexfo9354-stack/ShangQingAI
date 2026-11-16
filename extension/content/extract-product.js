/**
 * 商擎 AI · 多策略商品信息提取
 * 不同站点 DOM/JSON 结构差异极大，采用「多源采集 + 置信度合并」而非单一选择器
 */
(async function extractProductInfo() {
  const pageUrl = location.href;
  const urlParams = new URLSearchParams(location.search);

  /** @type {{title:string,url:string,price:string,platform:string,variant:string,sizes:string,sku:string,optionLabel:string,optionValues:string,variantDetails:Array,image:string,description:string,reviewSummary:Object|null,reviewItems:Array,categoryHints:string[],extractSource:string,confidence:number}} */
  const out = {
    title: '',
    url: pageUrl,
    price: '',
    platform: 'Other',
    variant: '',
    sizes: '',
    sku: '',
    optionLabel: '',
    optionValues: '',
    variantDetails: [],
    image: '',
    description: '',
    reviewSummary: null,
    reviewItems: [],
    categoryHints: [],
    extractSource: '',
    confidence: 0
  };

  const candidates = [];
  const categoryHintItems = [];

  function isNoiseCategoryHint(t) {
    if (/[_]/.test(t) && !/[\u4e00-\u9fff]/.test(t)) return true;
    if (/:\s*\d/.test(t) || /\blimit\b/i.test(t)) return true;
    if (/\bexport\b/i.test(t) || /^pricing/i.test(t)) return true;
    if (/^[A-Za-z]{2,6}\s*\d+(\.\d+)?$/.test(t)) return true;
    if (/^[A-Za-z]+\d{2,}$/.test(t) && t.length <= 14) return true;
    return false;
  }

  function addCategoryHint(text, source, weight = 1) {
    const t = String(text || '').trim().replace(/\s+/g, ' ');
    if (!t || t.length < 2 || t.length > 120) return;
    if (/^(home|shop|all products?|products?|catalog)$/i.test(t)) return;
    if (isNoiseCategoryHint(t)) return;
    categoryHintItems.push({ text: t, source, weight });
  }

  function finalizeCategoryHints() {
    const seen = new Set();
    const sorted = [...categoryHintItems].sort((a, b) => b.weight - a.weight);
    const outHints = [];
    for (const item of sorted) {
      const key = item.text.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      outHints.push(item.text);
    }
    return outHints.slice(0, 14);
  }

  function addCandidate(source, fields, confidence) {
    candidates.push({ source, confidence, ...fields });
  }

  /* ---------- 平台识别 ---------- */
  function detectPlatform() {
    const host = location.hostname;
    const html = document.documentElement?.innerHTML?.slice(0, 80000) || '';
    if (/amazon\./i.test(host)) return 'Amazon';
    if (/1688\.com/i.test(host)) return '1688';
    if (/aliexpress/i.test(host)) return 'AliExpress';
    if (/temu\.com/i.test(host)) return 'Temu';
    if (/demandware\.static|\/dw\/image\//i.test(html)) return 'SFCC';
    if (
      typeof window.Shopify !== 'undefined' ||
      /cdn\.shopify\.com|shopify-checkout|Shopify\.theme/i.test(html) ||
      /\/products?\//i.test(pageUrl)
    ) return 'Shopify';
    return 'Other';
  }
  out.platform = detectPlatform();

  /* ---------- 价格归一化（Shopify 常混用「分」与「元」） ---------- */
  function normalizePrice(amount, currency, opts = {}) {
    if (amount == null || amount === '') return '';
    const raw = String(amount).trim();
    if (/[$€£¥]/.test(raw) && /\d/.test(raw)) return raw.replace(/\s+/g, ' ').trim();

    let num = parseFloat(raw.replace(/[^\d.]/g, ''));
    if (isNaN(num)) return '';

    const cur = (currency || 'USD').toUpperCase();
    const sym = { USD: '$', GBP: '£', EUR: '€', CNY: '¥', CNH: '¥' }[cur] || cur + ' ';

    if (opts.cents === true || opts.hintCents) {
      num = num / 100;
    } else if (!raw.includes('.') && Number.isInteger(num)) {
      if (num >= 1000) num = num / 100;
      else if (num >= 500) num = num / 100;
    }

    if (num >= 10000) num = num / 100;

    const formatted = num % 1 === 0 ? num.toFixed(0) : num.toFixed(2);
    return sym + formatted;
  }

  function parsePriceText(txt) {
    if (!txt) return '';
    const t = txt.trim().replace(/\s+/g, ' ');
    if (/^(from\s+)?[$€£¥]\s?[\d,.]+(\s*[-–]\s*[$€£¥]?\s?[\d,.]+)?$/i.test(t)) return t.replace(/^from\s+/i, '');
    const m = t.match(/[$€£¥]\s?[\d,.]+/);
    return m ? m[0] : '';
  }

  function normalizeDescription(raw) {
    if (raw == null || raw === '') return '';
    let s = String(raw).trim();
    if (!s) return '';
    try {
      s = decodeURIComponent(s.replace(/\+/g, ' '));
    } catch (_) {}
    if (/<[a-z][\s\S]*>/i.test(s)) {
      const tmp = document.createElement('div');
      tmp.innerHTML = s;
      s = tmp.textContent || tmp.innerText || '';
    }
    s = s
      .replace(/&nbsp;/gi, ' ')
      .replace(/&amp;/g, '&')
      .replace(/&lt;/g, '<')
      .replace(/&gt;/g, '>')
      .replace(/&quot;/g, '"')
      .replace(/&#39;/g, "'")
      .replace(/\s+/g, ' ')
      .trim();
    if (s.length > 3000) s = s.slice(0, 2997) + '…';
    return s;
  }

  function parseRatingNumber(val) {
    const n = parseFloat(String(val ?? '').replace(/[^\d.]/g, ''));
    if (isNaN(n)) return null;
    return Math.min(5, Math.max(0, n));
  }

  function parseReviewCount(val) {
    const n = parseInt(String(val ?? '').replace(/[^\d]/g, ''), 10);
    return isNaN(n) ? null : n;
  }

  function buildReviewSummary(rating, count) {
    const r = rating != null ? parseRatingNumber(rating) : null;
    const c = count != null ? parseReviewCount(count) : null;
    if (r == null && c == null) return null;
    const parts = [];
    if (r != null) parts.push(`★ ${r.toFixed(1)}`);
    if (c != null) parts.push(`${c}条评价`);
    return { rating: r, count: c, display: parts.join(' · ') };
  }

  function normalizeReviewText(raw) {
    return String(raw || '').replace(/\s+/g, ' ').trim();
  }

  function normalizeReviewItem(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const rating = parseRatingNumber(
      raw.ratingValue ?? raw.rating ?? raw.reviewRating ?? raw.score ?? raw.stars
    );
    const author = normalizeReviewText(
      raw.author?.name || raw.author || raw.reviewer || raw.user || raw.name
    );
    const title = normalizeReviewText(raw.name || raw.title || raw.headline);
    const body = normalizeReviewText(
      raw.reviewBody || raw.description || raw.body || raw.content || raw.text || raw.comment
    );
    const date = normalizeReviewText(raw.datePublished || raw.date || raw.created_at || raw.createdAt);
    if (!body && !title) return null;
    return {
      author: author || '匿名',
      rating,
      title,
      body: body || title,
      date
    };
  }

  function walkJsonLdReviews(node, bag) {
    if (!node || typeof node !== 'object') return;
    if (Array.isArray(node)) {
      node.forEach(n => walkJsonLdReviews(n, bag));
      return;
    }
    const types = Array.isArray(node['@type']) ? node['@type'] : [node['@type']];
    if (types.some(t => /AggregateRating/i.test(t))) {
      bag.summaries.push(buildReviewSummary(
        node.ratingValue ?? node.rating,
        node.reviewCount ?? node.ratingCount
      ));
    }
    if (types.some(t => /^Review$/i.test(t))) {
      const item = normalizeReviewItem(node);
      if (item) bag.items.push(item);
    }
    if (node.aggregateRating) {
      const ar = node.aggregateRating;
      bag.summaries.push(buildReviewSummary(
        ar.ratingValue ?? ar.rating,
        ar.reviewCount ?? ar.ratingCount
      ));
    }
    const reviews = node.review || node.reviews;
    if (reviews) {
      (Array.isArray(reviews) ? reviews : [reviews]).forEach(r => {
        const item = normalizeReviewItem(r);
        if (item) bag.items.push(item);
      });
    }
    Object.values(node).forEach(v => walkJsonLdReviews(v, bag));
  }

  function readDomReviewSummary() {
    const micro = document.querySelector('[itemprop="aggregateRating"]');
    if (micro) {
      const summary = buildReviewSummary(
        micro.querySelector('[itemprop="ratingValue"]')?.getAttribute('content')
          || micro.querySelector('[itemprop="ratingValue"]')?.textContent,
        micro.querySelector('[itemprop="reviewCount"]')?.getAttribute('content')
          || micro.querySelector('[itemprop="reviewCount"]')?.textContent
          || micro.querySelector('[itemprop="ratingCount"]')?.getAttribute('content')
          || micro.querySelector('[itemprop="ratingCount"]')?.textContent
      );
      if (summary) return summary;
    }

    if (/amazon\./i.test(location.hostname)) {
      const ratingEl = document.querySelector('[data-hook="average-star-rating"] .a-offscreen, #acrPopover span.a-size-small.a-color-base');
      const countEl = document.querySelector('[data-hook="total-review-count"], #acrCustomerReviewText');
      const summary = buildReviewSummary(ratingEl?.textContent, countEl?.textContent);
      if (summary) return summary;
    }

    for (const sel of [
      '.yotpo-bottomline .yotpo-stars + .text-m',
      '.yotpo-bottomline .yotpo-review-stars + span',
      '.jdgm-rev-widg__summary .jdgm-rev-widg__summary-stars + .jdgm-rev-widg__summary-text',
      '.stamped-summary-text-1',
      '.okendo-reviews-summary-rating',
      '[class*="product-review" i] [class*="rating" i]',
      '[class*="review-summary" i]'
    ]) {
      const el = document.querySelector(sel);
      const txt = el?.textContent?.trim() || '';
      if (!txt) continue;
      const ratingMatch = txt.match(/(\d+(?:\.\d+)?)\s*(?:out of|\/|stars?|星)/i) || txt.match(/^(\d+(?:\.\d+)?)/);
      const countMatch = txt.match(/(\d[\d,]*)\s*(?:reviews?|ratings?|评价|条)/i);
      const summary = buildReviewSummary(ratingMatch?.[1], countMatch?.[1]);
      if (summary) return summary;
    }

    for (const el of document.querySelectorAll('[aria-label*="star" i], [aria-label*="rating" i], [aria-label*="review" i]')) {
      const aria = el.getAttribute('aria-label') || '';
      const ratingMatch = aria.match(/(\d+(?:\.\d+)?)\s*(?:out of|\/)\s*5/i);
      const countMatch = aria.match(/(\d[\d,]*)\s*(?:reviews?|ratings?)/i);
      const summary = buildReviewSummary(ratingMatch?.[1], countMatch?.[1]);
      if (summary) return summary;
    }

    return null;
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

    document.querySelectorAll('.yotpo-review, .jdgm-rev, .stamped-review, .okendo-review').forEach(el => {
      const item = normalizeReviewItem({
        author: el.querySelector('.yotpo-user-name, .jdgm-rev__author, .author, .review-author')?.textContent,
        ratingValue: el.querySelector('.yotpo-icon-star, .jdgm-rev__rating, [class*="star" i]')?.getAttribute('aria-label')
          || el.querySelector('[data-score]')?.getAttribute('data-score'),
        title: el.querySelector('.yotpo-review-title, .jdgm-rev__title, .review-title')?.textContent,
        reviewBody: el.querySelector('.yotpo-review-content, .jdgm-rev__body, .review-content, .review-body')?.textContent,
        datePublished: el.querySelector('.yotpo-review-date, .jdgm-rev__timestamp, .review-date')?.textContent
      });
      if (item) items.push(item);
    });

    if (/amazon\./i.test(location.hostname)) {
      document.querySelectorAll('[data-hook="review"]').forEach(el => {
        const item = normalizeReviewItem({
          author: el.querySelector('[class*="author"]')?.textContent,
          ratingValue: el.querySelector('[data-hook="review-star-rating"]')?.textContent
            || el.querySelector('i[class*="star"]')?.textContent,
          title: el.querySelector('[data-hook="review-title"]')?.textContent,
          reviewBody: el.querySelector('[data-hook="review-body"]')?.textContent,
          datePublished: el.querySelector('[data-hook="review-date"]')?.textContent
        });
        if (item) items.push(item);
      });
    }

    return items;
  }

  function pickBestReviewSummary(list) {
    let best = null;
    for (const c of list) {
      const summary = c.reviewSummary;
      if (!summary || (summary.rating == null && summary.count == null)) continue;
      const score = c.confidence + (summary.rating != null ? 4 : 0) + (summary.count != null ? 4 : 0);
      if (!best || score > best.score) best = { summary, score, source: c.source, confidence: c.confidence };
    }
    return best;
  }

  function mergeReviewItems(list) {
    const seen = new Set();
    const items = [];
    const sorted = [...list].sort((a, b) => b.confidence - a.confidence);
    for (const c of sorted) {
      for (const item of c.reviewItems || []) {
        const key = `${item.author}|${item.body}`.slice(0, 160).toLowerCase();
        if (seen.has(key)) continue;
        seen.add(key);
        items.push(item);
        if (items.length >= 500) return items;
      }
    }
    return items;
  }

  function dedupeReviewItems(list) {
    const seen = new Set();
    const outItems = [];
    for (const item of list || []) {
      if (!item || typeof item !== 'object') continue;
      const key = `${item.author || ''}|${item.body || item.title || ''}`.slice(0, 160).toLowerCase();
      if (!key.trim() || seen.has(key)) continue;
      seen.add(key);
      outItems.push(item);
    }
    return outItems;
  }

  async function expandReviewLoadMoreButtons(maxRounds) {
    for (let i = 0; i < maxRounds; i++) {
      const selectors = [
        '.jdgm-rev-widg__load-more',
        '.yotpo .yotpo-load-more',
        'button[class*="load-more" i]',
        '[data-load-more-reviews]'
      ];
      let clicked = false;
      for (const sel of selectors) {
        const btn = document.querySelector(sel);
        if (btn && btn.offsetParent !== null && !btn.disabled) {
          btn.click();
          clicked = true;
          break;
        }
      }
      if (!clicked) break;
      await new Promise(r => setTimeout(r, 850));
    }
  }

  function readDomProductDescription() {
    for (const sel of [
      '[itemprop="description"]',
      '.product__description',
      '.product-single__description',
      '#product-description',
      '[data-product-description]',
      '[class*="product-description" i]',
      '[class*="ProductDescription" i]',
      '.product-details__description',
      '.product-info__description'
    ]) {
      const el = document.querySelector(sel);
      const txt = normalizeDescription(el?.textContent || el?.innerHTML || '');
      if (txt.length >= 24) return txt;
    }
    return '';
  }

  function decodeUrlParam(key) {
    const raw = urlParams.get(key);
    if (!raw) return '';
    try {
      return decodeURIComponent(raw.replace(/\+/g, ' ')).trim();
    } catch (_) {
      return raw.replace(/\+/g, ' ').trim();
    }
  }

  function isSizeOptionName(name) {
    return /^(size|sizes|尺码|规格|length|ring size|bracelet size|waist|inseam)$/i.test(String(name || '').trim());
  }

  function isSizeGenderTabLabel(name) {
    return /^(women'?s|men'?s)\s+sizes?$/i.test(String(name || '').trim());
  }

  function isSizeOnlyShopifyOptions(optionDefs) {
    const opts = (optionDefs || []).filter(o => o.name && o.name !== 'Title');
    return opts.length > 0 && opts.every(o => isSizeOptionName(o.name));
  }

  function isNumericSizeValue(val) {
    return /^\d+(\.\d+)?"?$/.test(String(val || '').trim());
  }

  function decodeAllbirdsSizeParam(raw) {
    const s = String(raw || '').trim();
    if (!s) return '';
    if (s.includes('-')) return s.replace(/-/g, '.');
    return s;
  }

  function genderTabToShort(tab) {
    const t = String(tab || '').trim();
    if (/women/i.test(t)) return '女码';
    if (/men/i.test(t)) return '男码';
    return t;
  }

  function formatSizeWithGender(size, genderTab) {
    const sz = String(size || '').trim();
    const g = genderTabToShort(genderTab);
    if (sz && g) return `${sz} · ${g}`;
    return sz || g;
  }

  function extractColorFromTitle(title) {
    const t = String(title || '').trim();
    const dash = t.match(/\s[-–—]\s([^]+)$/);
    return dash ? dash[1].trim() : '';
  }

  function readActiveSizeGenderTabFromDom() {
    const mensLink = [...document.querySelectorAll('a,button')].find(el =>
      isSizeGenderTabLabel(el.textContent?.trim())
    );
    const tabWrap = mensLink?.parentElement;
    if (tabWrap) {
      const active = tabWrap.querySelector('.border-b.border-black');
      const text = active?.textContent?.trim();
      if (isSizeGenderTabLabel(text)) return text;
    }
    for (const el of document.querySelectorAll('.border-b.border-black')) {
      const text = el.textContent?.trim();
      if (isSizeGenderTabLabel(text)) return text;
    }
    return '';
  }

  function readSelectedColorFromDom() {
    for (const btn of document.querySelectorAll('button[aria-label*="swatch" i]')) {
      const ring = btn.querySelector('span');
      if (ring && /shadow-\[0_0_0_1px|ring-black|border-black/.test(ring.className)) {
        const aria = btn.getAttribute('aria-label') || '';
        const m = aria.match(/\s[-–—]\s([^]+?)\s+swatch$/i);
        if (m) return m[1].trim();
      }
    }
    const colorLine = document.querySelector('[class*="color" i]');
    const colorText = colorLine?.textContent?.match(/Color\s+(.+)/i)?.[1]?.trim();
    if (colorText) return colorText.replace(/\(\s*limited edition\s*\)/i, '(Limited Edition)').trim();
    return '';
  }

  function readEmbeddedAllbirdsColor() {
    if (!/allbirds\.com/i.test(location.hostname)) return '';
    for (const s of document.querySelectorAll('script:not([src])')) {
      const txt = s.textContent || '';
      if (!txt.includes('colorName')) continue;
      const m = txt.match(/"colorName"\s*:\s*"([^"]+)"/);
      if (m) {
        try {
          return decodeURIComponent(m[1].replace(/\\u0026/g, '&')).trim();
        } catch (_) {
          return m[1].trim();
        }
      }
    }
    return '';
  }

  function readSelectedSizeFromDom() {
    const allbirdsBtn = document.querySelector('button.btn-size.btn-size--selected, button.btn-size--selected');
    if (allbirdsBtn?.textContent?.trim()) return allbirdsBtn.textContent.trim();

    const urlSize = decodeAllbirdsSizeParam(decodeUrlParam('size'));
    if (urlSize) return urlSize;

    for (const sel of [
      'button[data-testid="product-text-option-button"].border-b-black',
      'button[data-testid="product-text-option-button"].border-b.border-b-black'
    ]) {
      const el = document.querySelector(sel);
      if (el?.textContent?.trim()) return el.textContent.trim();
    }
    for (const btn of document.querySelectorAll('[data-testid="product-text-option-button"]')) {
      if (/border-b-black/.test(btn.className)) {
        const t = btn.textContent?.trim();
        if (t) return t;
      }
    }
    const generic = document.querySelector(
      '[data-option-name="Size" i] [aria-selected="true"], ' +
      'fieldset[name="Size" i] input:checked + label, ' +
      '[class*="size-option" i].selected, [class*="size-option" i][aria-pressed="true"], ' +
      '.product-form__input--pill input[name*="Size" i]:checked + label'
    );
    return generic?.textContent?.trim() || '';
  }

  function optionIndexByName(optionDefs, matcher) {
    const idx = optionDefs.findIndex(o => matcher(o.name || ''));
    return idx >= 0 ? idx + 1 : 0;
  }

  function variantOptionValue(variantObj, optionDefs, matcher) {
    const idx = optionIndexByName(optionDefs, matcher);
    return idx ? (variantObj?.[`option${idx}`] || '') : '';
  }

  function allValuesForOption(optionDefs, matcher) {
    const def = optionDefs.find(o => matcher(o.name || ''));
    return (def?.values || []).filter(v => v && v !== 'Default Title');
  }

  function cleanVariantOptionName(name, productTitle) {
    let n = String(name || '').trim();
    if (!n) return '';
    const title = String(productTitle || '').trim();
    if (title && n.startsWith(title)) {
      n = n.slice(title.length).replace(/^[\s\-–—/]+/, '').trim();
    }
    const dash = n.match(/\s[-–—]\s([^]+)$/);
    if (dash) n = dash[1].trim();
    if (title && n.length > 60 && /^[A-Z0-9][A-Z0-9*+\-\s]+$/i.test(n.split(/\s[-–—/]/).pop() || '')) {
      const tail = n.split(/\s[-–—/]/).pop()?.trim();
      if (tail && tail.length <= 48) n = tail;
    }
    return n;
  }

  function variantDisplayName(v, optionDefs, productTitle) {
    const parts = [v.option1, v.option2, v.option3].filter(x => x && x !== 'Default Title');
    if (parts.length >= 2 && optionDefs?.length) {
      const hasSize = optionDefs.some(o => isSizeOptionName(o.name));
      const hasMat = optionDefs.some(o => /^material$/i.test(o.name || ''));
      if (hasMat || hasSize) return parts.join(' / ');
    }
    if (v.option1 && v.option1 !== 'Default Title') return v.option1;
    return cleanVariantOptionName(v.public_title || v.title || '', productTitle) || v.sku || '';
  }

  function normalizeImageUrl(raw) {
    const s = String(raw || '').trim();
    if (!s) return '';
    if (s.startsWith('//')) return 'https:' + s;
    return s;
  }

  function pickImageSrc(img) {
    if (!img) return '';
    if (typeof img === 'string') return normalizeImageUrl(img);
    return normalizeImageUrl(
      img.src || img.url || img.preview_image?.src || img.featured_image?.src || ''
    );
  }

  function resolveVariantImage(variantObj, product) {
    const featured = variantObj?.featured_image;
    if (featured) {
      const s = pickImageSrc(featured);
      if (s) return s;
    }
    const imgId = variantObj?.image_id;
    if (imgId != null && Array.isArray(product?.images)) {
      const found = product.images.find(im => String(im?.id) === String(imgId));
      const s = pickImageSrc(found);
      if (s) return s;
    }
    return '';
  }

  function readDomVariantImageMap() {
    const byId = new Map();
    const byName = new Map();
    const add = (key, url) => {
      const u = normalizeImageUrl(url);
      if (!key || !u) return;
      const k = String(key).trim();
      if (/^\d+$/.test(k)) byId.set(k, u);
      else byName.set(k.toLowerCase(), u);
    };

    document.querySelectorAll('[data-variant-id]').forEach(el => {
      const vid = el.getAttribute('data-variant-id');
      const img = el.querySelector('img') || (el.tagName === 'IMG' ? el : null);
      if (img?.currentSrc || img?.src) add(vid, img.currentSrc || img.src);
    });

    document.querySelectorAll('input[type="radio"][name*="option"], .variant-input input[type="radio"]').forEach(inp => {
      const vid = inp.value;
      if (!/^\d+$/.test(String(vid || ''))) return;
      const wrap = inp.closest('.variant-input, .selector-wrapper, li, label') || inp.parentElement;
      const img = wrap?.querySelector('img');
      if (img?.src) add(vid, img.currentSrc || img.src);
    });

    document.querySelectorAll('.swatch-element, .color-swatch, [data-option-value], .product-form__input label').forEach(el => {
      const val = el.getAttribute('data-value') || el.getAttribute('data-option-value') || el.getAttribute('title') || el.textContent?.trim();
      const img = el.querySelector('img');
      const bg = el.style?.backgroundImage?.match(/url\(["']?([^"')]+)/)?.[1]
        || el.querySelector('[style*="background-image"]')?.style?.backgroundImage?.match(/url\(["']?([^"')]+)/)?.[1];
      if (val) add(val, img?.currentSrc || img?.src || bg);
    });

    return { byId, byName };
  }

  function attachVariantImages(details, product, domMaps) {
    const dom = domMaps || readDomVariantImageMap();
    return (details || []).map(d => {
      if (d.image) return d;
      let image = resolveVariantImage(
        { featured_image: d.featured_image, image_id: d.image_id },
        product
      );
      if (!image && d.variantId) image = dom.byId.get(String(d.variantId)) || '';
      if (!image && d.name) {
        const key = d.name.toLowerCase();
        image = dom.byName.get(key) || dom.byName.get(key.split('/')[0].trim()) || '';
      }
      return image ? { ...d, image } : d;
    });
  }

  function buildVariantDetails(product) {
    const variants = product.variants || [];
    const optionDefs = product.options || [];
    const productTitle = product.title || '';
    const domMaps = readDomVariantImageMap();
    const rows = variants.map(v => {
      const name = variantDisplayName(v, optionDefs, productTitle);
      if (!name || name === 'Default Title') return null;
      const image = resolveVariantImage(v, product);
      return {
        name,
        sku: String(v.sku || ''),
        price: v.price != null ? normalizePrice(v.price, 'USD', { cents: true }) : '',
        compareAt: v.compare_at_price != null ? normalizePrice(v.compare_at_price, 'USD', { cents: true }) : '',
        variantId: String(v.id || ''),
        image_id: v.image_id,
        image: image || ''
      };
    }).filter(Boolean);
    return attachVariantImages(rows, product, domMaps);
  }

  function buildVariantDetailsFromLd(hasVariant, productTitle) {
    return (hasVariant || []).map(v => {
      const name = v.sku || cleanVariantOptionName(v.name || '', productTitle) || v.size || '';
      if (!name) return null;
      const p = priceFromLd(v);
      const url = String(v.url || v['@id'] || '');
      const vid = url.match(/[?&]variant=(\d+)/)?.[1] || '';
      const image = pickImageSrc(v.image || (Array.isArray(v.image) ? v.image[0] : ''));
      return {
        name,
        sku: String(v.sku || ''),
        price: p.price,
        compareAt: '',
        variantId: vid,
        image
      };
    }).filter(Boolean);
  }

  function extractShopifyOptions(product, variantObj) {
    const optionDefs = Array.isArray(product.options) ? product.options : [];
    const sizeOnly = isSizeOnlyShopifyOptions(optionDefs);
    const variantParts = [];
    let selectedSize = '';
    let sizeLabel = 'Size';
    let allSizeValues = allValuesForOption(optionDefs, isSizeOptionName);
    const genderTab = readActiveSizeGenderTabFromDom();

    for (let i = 0; i < optionDefs.length; i++) {
      const def = optionDefs[i];
      const name = def.name || '';
      const val = variantObj?.[`option${i + 1}`] || '';
      if (isSizeOptionName(name)) {
        sizeLabel = name;
        if (val && val !== 'Default Title') selectedSize = val;
        if (def.values?.length) allSizeValues = def.values.filter(v => v && v !== 'Default Title');
      } else if (name && name !== 'Title' && val && val !== 'Default Title') {
        variantParts.push(val);
      }
    }

    if (Array.isArray(variantObj?.selectedOptions)) {
      variantParts.length = 0;
      allSizeValues = [];
      for (const opt of variantObj.selectedOptions) {
        if (isSizeOptionName(opt.name)) {
          sizeLabel = opt.name || sizeLabel;
          if (opt.value) selectedSize = opt.value;
        } else if (opt.name && opt.name !== 'Title' && opt.value) {
          variantParts.push(opt.value);
        }
      }
      for (const def of optionDefs) {
        if (isSizeOptionName(def.name) && def.values?.length) {
          allSizeValues = def.values.filter(v => v && v !== 'Default Title');
        }
      }
    }

    const urlMaterial = decodeUrlParam('Material') || decodeUrlParam('material');
    const urlStone = decodeUrlParam('Stone') || decodeUrlParam('stone');
    if (urlMaterial || urlStone) {
      variantParts.length = 0;
      if (urlMaterial) variantParts.push(urlMaterial);
      if (urlStone) variantParts.push(urlStone);
    }

    const urlSize = decodeUrlParam('Size') || decodeUrlParam('size') || decodeAllbirdsSizeParam(decodeUrlParam('size'));
    const domSize = readSelectedSizeFromDom();
    if (urlSize) selectedSize = urlSize;
    else if (domSize) selectedSize = domSize;

    const primaryDef = optionDefs.find(o => o.name && o.name !== 'Title' && !isSizeOptionName(o.name));
    if (primaryDef) {
      if (!allSizeValues.length) allSizeValues = (primaryDef.values || []).filter(v => v && v !== 'Default Title');
      if (!isSizeOptionName(primaryDef.name)) sizeLabel = primaryDef.name;
      const idx = optionDefs.indexOf(primaryDef) + 1;
      const cur = variantObj?.[`option${idx}`] || '';
      if (cur && cur !== 'Default Title' && !variantParts.includes(cur)) variantParts.push(cur);
    }

    if (sizeOnly && !variantParts.length) {
      const color = readSelectedColorFromDom() ||
        readEmbeddedAllbirdsColor() ||
        extractColorFromTitle(product?.title || '');
      if (color) variantParts.push(color);
    }

    if (!variantParts.length && variantObj?.option1 && variantObj.option1 !== 'Default Title' && !sizeOnly) {
      variantParts.push(variantObj.option1);
      if (sizeLabel === 'Size' && optionDefs[0]?.name) sizeLabel = optionDefs[0].name;
    }

    const currentOption = variantParts.join(' / ');
    const sizeValue = formatSizeWithGender(selectedSize, genderTab);

    return {
      variant: currentOption,
      sizes: isSizeOptionName(sizeLabel) ? sizeValue : currentOption,
      optionLabel: genderTab || sizeLabel,
      optionValues: allSizeValues.join(', ')
    };
  }

  function pickBestVariantDetails(list) {
    const order = ['theme-variant-json', 'shopify-product-js', 'shopify-json', 'shopify-analytics', 'json-ld-productgroup'];
    for (const source of order) {
      const c = list.find(x => x.source === source && Array.isArray(x.variantDetails) && x.variantDetails.length);
      if (c) return c.variantDetails;
    }
    let best = [];
    let conf = 0;
    for (const c of list) {
      if (Array.isArray(c.variantDetails) && c.variantDetails.length > conf) {
        best = c.variantDetails;
        conf = c.variantDetails.length;
      }
    }
    return best;
  }

  function applySelectedVariantDetails(out) {
    if (!out.variantDetails?.length) return;
    const vid = urlParams.get('variant');
    let cur = null;
    if (vid) {
      cur = out.variantDetails.find(v =>
        String(v.variantId) === vid || String(v.variantId).endsWith(vid)
      );
    }

    const sizeOnlyDetails = out.variantDetails.every(v => isNumericSizeValue(v.name));
    const hasColorVariant = out.variant && !isNumericSizeValue(out.variant);
    const genderTab = readActiveSizeGenderTabFromDom();
    const domSize = readSelectedSizeFromDom();

    if (sizeOnlyDetails && hasColorVariant) {
      if (cur) {
        out.price = cur.price || out.price;
        out.sku = cur.sku || out.sku;
      }
      if (domSize || cur?.name) {
        out.sizes = formatSizeWithGender(domSize || cur.name, genderTab);
      }
      return;
    }

    cur = cur || out.variantDetails.find(v => v.name === out.variant || v.sku === out.variant) || out.variantDetails[0];
    if (!cur) return;

    const shortName = cleanVariantOptionName(cur.name, out.title) || cur.sku || cur.name;
    out.variant = shortName;
    out.price = cur.price || out.price;
    out.sku = cur.sku || out.sku;

    if (isSizeOptionName(out.optionLabel) || isSizeGenderTabLabel(out.optionLabel)) {
      out.sizes = formatSizeWithGender(shortName.split(' / ').pop() || shortName, genderTab);
    } else if (/^option$/i.test(out.optionLabel || '') || out.variantDetails.length > 1) {
      out.sizes = shortName;
      out.optionLabel = out.optionLabel || 'Option';
    }
  }

  function findMatchedLdVariant(productGroup) {
    const variants = productGroup.hasVariant || [];
    if (!variants.length) return null;

    const vid = urlParams.get('variant');
    if (vid) {
      const byId = variants.find(v =>
        String(v['@id'] || '').includes(vid) || String(v.sku || '') === vid
      );
      if (byId) return byId;
    }

    const material = decodeUrlParam('Material') || decodeUrlParam('material');
    const stone = decodeUrlParam('Stone') || decodeUrlParam('stone');
    let size = decodeUrlParam('Size') || decodeUrlParam('size') || readSelectedSizeFromDom();

    if (material || stone) {
      const matched = variants.filter(v => {
        const name = String(v.name || '').toLowerCase();
        const mat = String(v.material || '').toLowerCase();
        const matOk = !material || mat.includes(material.toLowerCase()) || name.includes(material.toLowerCase());
        const stoneOk = !stone || name.includes(stone.toLowerCase());
        return matOk && stoneOk;
      });
      if (matched.length === 1) return matched[0];
      if (matched.length > 1) {
        if (!size && matched[0]?.size) size = matched[0].size;
        if (size) {
          const sized = matched.find(v => String(v.size || '') === size || String(v.name || '').includes(size));
          if (sized) return sized;
        }
        return matched[0];
      }
    }

    return variants[0] || null;
  }

  function variantPartsFromLdName(name) {
    const parts = String(name || '').split('/').map(s => s.trim()).filter(Boolean);
    if (parts.length >= 3) return parts.slice(0, -1);
    if (parts.length === 2) return parts.slice(0, 1);
    return parts;
  }

  /* ---------- JSON-LD ---------- */
  function walkJsonLd(node, products) {
    if (!node) return;
    if (Array.isArray(node)) node.forEach(n => walkJsonLd(n, products));
    else if (typeof node === 'object') {
      const type = node['@type'];
      const types = Array.isArray(type) ? type : [type];
      if (types.some(t => /Product/i.test(t))) products.push(node);
      Object.values(node).forEach(v => walkJsonLd(v, products));
    }
  }

  function priceFromLd(node) {
    if (!node || typeof node !== 'object') return { price: '', variant: '', sizes: [] };
    let price = '';
    let variant = '';
    const sizes = [];

    if (node.price != null) {
      price = normalizePrice(node.price, node.priceCurrency);
    }
    const offers = node.offers;
    const offer = Array.isArray(offers) ? offers[0] : offers;
    if (!price && offer?.price != null) {
      price = normalizePrice(offer.price, offer.priceCurrency || node.priceCurrency);
    }
    if (!price && offer?.lowPrice != null) {
      price = normalizePrice(offer.lowPrice, offer.priceCurrency);
    }
    if (node.size) sizes.push(String(node.size));
    if (node.color) variant = [variant, node.color].filter(Boolean).join(' / ');
    if (node.sku) out.sku = out.sku || String(node.sku);

    if (Array.isArray(node.hasVariant)) {
      const vid = urlParams.get('variant');
      let matched = null;
      for (const v of node.hasVariant) {
        if (v.size) sizes.push(String(v.size));
        const vp = priceFromLd(v);
        if (!price && vp.price) price = vp.price;
        if (vid && (String(v.sku) === vid || String(v['@id'] || '').includes(vid))) matched = v;
      }
      if (matched) {
        const mp = priceFromLd(matched);
        if (mp.price) price = mp.price;
        if (matched.size) variant = [matched.color, matched.size].filter(Boolean).join(' / ');
        else if (matched.color) variant = matched.color;
      }
      if (!variant && node.hasVariant[0]) {
        const v0 = node.hasVariant[0];
        variant = [v0.color, v0.size].filter(Boolean).join(' / ');
      }
    }

    return { price, variant, sizes: [...new Set(sizes)] };
  }

  const ldProducts = [];
  const ldReviewBag = { summaries: [], items: [] };
  document.querySelectorAll('script[type="application/ld+json"]').forEach(s => {
    try {
      const data = JSON.parse(s.textContent);
      walkJsonLd(data, ldProducts);
      walkJsonLdReviews(data, ldReviewBag);
    } catch (_) {}
  });

  const ldSummary = ldReviewBag.summaries.reduce((best, s) => {
    if (!s || (s.rating == null && s.count == null)) return best;
    const score = (s.rating != null ? 2 : 0) + (s.count != null ? 2 : 0);
    const bestScore = best ? (best.rating != null ? 2 : 0) + (best.count != null ? 2 : 0) : -1;
    return score > bestScore ? s : best;
  }, null);
  if (ldSummary || ldReviewBag.items.length) {
    addCandidate('json-ld-reviews', {
      reviewSummary: ldSummary,
      reviewItems: ldReviewBag.items
    }, ldReviewBag.items.length ? 92 : 90);
  }

  function walkCategoryJsonLd(node) {
    if (!node || typeof node !== 'object') return;
    if (Array.isArray(node)) {
      node.forEach(walkCategoryJsonLd);
      return;
    }
    const types = Array.isArray(node['@type']) ? node['@type'] : [node['@type']];
    if (types.some(t => /BreadcrumbList/i.test(t))) {
      (node.itemListElement || []).forEach(item => {
        const name = item?.name || item?.item?.name;
        if (name) addCategoryHint(name, 'breadcrumb-ld', 4);
      });
    }
    if (types.some(t => /Product/i.test(t))) {
      const cats = node.category == null ? [] : (Array.isArray(node.category) ? node.category : [node.category]);
      cats.forEach(c => {
        const name = typeof c === 'string' ? c : (c?.name || '');
        if (name) addCategoryHint(name, 'product-category-ld', 5);
      });
    }
    Object.values(node).forEach(walkCategoryJsonLd);
  }

  document.querySelectorAll('script[type="application/ld+json"]').forEach(s => {
    try { walkCategoryJsonLd(JSON.parse(s.textContent)); } catch (_) {}
  });

  for (const p of ldProducts) {
    const types = Array.isArray(p['@type']) ? p['@type'] : [p['@type']];
    const isGroup = types.some(t => /ProductGroup/i.test(t)) && Array.isArray(p.hasVariant);

    if (isGroup) {
      const matched = findMatchedLdVariant(p);
      const allSizes = [...new Set((p.hasVariant || []).map(v => v.size).filter(Boolean))];
      const urlMaterial = decodeUrlParam('Material') || decodeUrlParam('material');
      const urlStone = decodeUrlParam('Stone') || decodeUrlParam('stone');
      let variantText = [urlMaterial, urlStone].filter(Boolean).join(' / ');
      if (!variantText && matched) {
        variantText = matched.sku || cleanVariantOptionName(matched.name || '', p.name) || '';
      }
      const selectedSize = matched?.size || readSelectedSizeFromDom() || decodeUrlParam('Size') || decodeUrlParam('size') || allSizes[0] || '';
      const mp = matched ? priceFromLd(matched) : priceFromLd(p);
      const ldOptionLabel = allSizes.length ? 'Size' : 'Option';
      addCandidate('json-ld-productgroup', {
        title: p.name || '',
        price: mp.price,
        variant: variantText,
        sizes: ldOptionLabel === 'Size' ? selectedSize : variantText,
        optionLabel: ldOptionLabel,
        optionValues: allSizes.join(', '),
        sku: matched?.sku ? String(matched.sku) : '',
        image: Array.isArray(p.image) ? p.image[0] : (p.image || matched?.image || ''),
        description: normalizeDescription(p.description),
        variantDetails: buildVariantDetailsFromLd(p.hasVariant, p.name || '')
      }, 90);
      continue;
    }

    const { price, variant, sizes } = priceFromLd(p);
    addCandidate('json-ld', {
      title: p.name || '',
      price,
      variant,
      sizes: sizes.join(', '),
      sku: p.sku ? String(p.sku) : '',
      image: Array.isArray(p.image) ? p.image[0] : (p.image || ''),
      description: normalizeDescription(p.description)
    }, 92);
  }

  /* ---------- Shopify 内嵌 JSON ---------- */
  function findSelectedVariant(product) {
    const variants = product.variants || [];
    if (!variants.length) return null;

    const vid = urlParams.get('variant');
    if (vid) {
      const found = variants.find(v =>
        String(v.id) === vid || String(v.id).endsWith(vid) ||
        String(v.id || '').replace(/\D/g, '').endsWith(String(vid).replace(/\D/g, ''))
      );
      if (found) return found;
    }

    const optionDefs = product.options || [];
    const material = decodeUrlParam('Material') || decodeUrlParam('material');
    const stone = decodeUrlParam('Stone') || decodeUrlParam('stone');
    let size = decodeUrlParam('Size') || decodeUrlParam('size') || readSelectedSizeFromDom();

    if (material || stone) {
      let candidates = variants.filter(v => {
        const matchNamed = (param, nameMatcher) => {
          if (!param) return true;
          const idx = optionIndexByName(optionDefs, nameMatcher);
          if (idx) {
            const val = v[`option${idx}`];
            return val && val.toLowerCase() === param.toLowerCase();
          }
          const opts = [v.option1, v.option2, v.option3].filter(Boolean);
          return opts.some(o => o.toLowerCase() === param.toLowerCase());
        };
        return matchNamed(material, n => /^material$/i.test(n)) &&
          matchNamed(stone, n => /^stone$/i.test(n));
      });

      if (candidates.length > 1 && size) {
        const sized = candidates.find(v => {
          const idx = optionIndexByName(optionDefs, isSizeOptionName);
          return idx && String(v[`option${idx}`] || '') === size;
        });
        if (sized) return sized;
      }

      if (candidates.length > 1) {
        const sizeValues = allValuesForOption(optionDefs, isSizeOptionName);
        const defaultSize = sizeValues[0] || '6"';
        const idx = optionIndexByName(optionDefs, isSizeOptionName);
        if (idx) {
          const def = candidates.find(v => String(v[`option${idx}`] || '') === defaultSize);
          if (def) return def;
        }
        return candidates[0];
      }

      if (candidates.length === 1) return candidates[0];
    }

    return variants[0];
  }

  function addShopifyProductCandidate(source, product, confidence) {
    if (!product?.title && !product?.variants?.length) return;
    const variantObj = findSelectedVariant(product);
    const cents = variantObj?.price;
    const price = cents != null ? normalizePrice(cents, 'USD', { cents: true }) : '';
    const { variant, sizes, optionLabel, optionValues } = extractShopifyOptions(product, variantObj);

    if (product.type) addCategoryHint(product.type, 'shopify-type', 5);
    const tags = product.tags;
    if (Array.isArray(tags)) {
      tags.forEach(tag => addCategoryHint(tag, 'shopify-tag', 3));
    } else if (typeof tags === 'string') {
      tags.split(',').forEach(tag => addCategoryHint(tag.trim(), 'shopify-tag', 3));
    }
    if (product.vendor) addCategoryHint(product.vendor, 'shopify-vendor', 2);

    const variantDetails = buildVariantDetails(product);

    addCandidate(source, {
      title: product.title || '',
      price,
      variant,
      sizes,
      sku: variantObj?.sku || '',
      optionLabel,
      optionValues,
      description: normalizeDescription(product.description || product.body_html || product.content || ''),
      variantDetails
    }, confidence);
  }

  function tryShopifyJson() {
    const scripts = document.querySelectorAll(
      'script[type="application/json"][id*="Product" i], script[type="application/json"][data-product-json], ' +
      'script[type="application/json"][id*="product" i], script.pr_variants_json, script.pr_options_json, ' +
      'script.product-variant-json, script.product-options-json, script[data-product-variants]'
    );
    for (const s of scripts) {
      try {
        if (s.classList?.contains('pr_variants_json') || s.matches?.('[data-product-variants]')) {
          const variants = JSON.parse(s.textContent);
          if (!Array.isArray(variants) || !variants.length) continue;
          const optionsScript = document.querySelector('script.pr_options_json, script.product-options-json');
          const options = optionsScript ? JSON.parse(optionsScript.textContent) : [];
          addShopifyProductCandidate('theme-variant-json', { variants, options }, 91);
          continue;
        }
        const data = JSON.parse(s.textContent);
        const product = data.product || data;
        addShopifyProductCandidate('shopify-json', product, 88);
      } catch (_) {}
    }

    const meta = window.ShopifyAnalytics?.meta?.product;
    if (meta) {
      const vid = urlParams.get('variant');
      let v = meta.variants?.[0];
      if (vid && meta.variants) {
        v = meta.variants.find(x => String(x.id) === vid || String(x.id).endsWith(vid)) || v;
      }
      if (v?.price != null) {
        addShopifyProductCandidate('shopify-analytics', {
          title: meta.title || document.title,
          variants: meta.variants,
          options: meta.options
        }, 86);
      }
    }
  }
  tryShopifyJson();

  /* ---------- Shopify product.js（部分主题仅暴露 .js 端点） ---------- */
  function tryShopifyProductJs() {
    const m = pageUrl.match(/\/products\/([^/?#]+)/i);
    if (!m) return;
    try {
      const xhr = new XMLHttpRequest();
      xhr.open('GET', `/products/${m[1]}.js`, false);
      xhr.send(null);
      if (xhr.status >= 200 && xhr.status < 300 && xhr.responseText) {
        const product = JSON.parse(xhr.responseText);
        addShopifyProductCandidate('shopify-product-js', product, 89);
      }
    } catch (_) {}
  }
  tryShopifyProductJs();

  /* ---------- Allbirds：标签页码系 + 颜色 + 尺码网格 ---------- */
  function tryAllbirdsDom() {
    if (!/allbirds\.com/i.test(location.hostname)) return;
    const genderTab = readActiveSizeGenderTabFromDom();
    const color = readSelectedColorFromDom() || readEmbeddedAllbirdsColor();
    const size = readSelectedSizeFromDom();
    const fields = { optionLabel: genderTab || 'Size' };
    if (color) fields.variant = color;
    if (size) fields.sizes = formatSizeWithGender(size, genderTab);
    if (color || size || genderTab) addCandidate('allbirds-dom', fields, 94);
  }
  tryAllbirdsDom();

  /* ---------- Open Graph / Meta ---------- */
  const ogTitle = document.querySelector('meta[property="og:title"]')?.content;
  const ogImage = document.querySelector('meta[property="og:image"]')?.content;
  const ogAmount = document.querySelector('meta[property="og:price:amount"], meta[property="product:price:amount"]')?.content;
  const ogCur = document.querySelector('meta[property="og:price:currency"], meta[property="product:price:currency"]')?.content;
  if (ogTitle || ogAmount) {
    addCandidate('open-graph', {
      title: ogTitle || '',
      price: ogAmount ? normalizePrice(ogAmount, ogCur) : '',
      image: ogImage || ''
    }, 72);
  }

  /* ---------- Microdata itemprop ---------- */
  const itemName = document.querySelector('[itemprop="name"]')?.textContent?.trim();
  const itemPrice = document.querySelector('[itemprop="price"]')?.getAttribute('content')
    || document.querySelector('[itemprop="price"]')?.textContent?.trim();
  if (itemName || itemPrice) {
    addCandidate('microdata', {
      title: itemName || '',
      price: itemPrice ? normalizePrice(itemPrice) : parsePriceText(itemPrice)
    }, 68);
  }

  /* ---------- DOM 启发式（兜底，置信度低） ---------- */
  const priceSelectors = [
    '[data-product-price]',
    '[data-testid*="price" i]',
    '[class*="ProductPrice" i]',
    '[class*="product-price" i]',
    '[class*="Price" i][class*="product" i]',
    '.price-item--regular',
    '.price__regular .price-item',
    '.product__price',
    '.product-single__price',
    '.product-price',
    '.price .money',
    'span[class*="price" i]'
  ];
  let domPrice = '';
  for (const sel of priceSelectors) {
    const nodes = document.querySelectorAll(sel);
    for (const el of nodes) {
      const txt = parsePriceText(el.textContent);
      if (txt && txt.length < 24) { domPrice = txt; break; }
    }
    if (domPrice) break;
  }

  const h1 = document.querySelector(
    'h1.product__title, h1.product-title, h1[class*="product" i], .product-single__title, [data-testid*="product-title" i], main h1, h1'
  );
  const h1Text = h1?.textContent?.trim();
  if (h1Text || domPrice) {
    addCandidate('dom-heuristic', { title: h1Text || '', price: domPrice }, 52);
  }

  /* ---------- URL 参数（Mejuri 等：Material / Stone / Size） ---------- */
  const urlMaterial = decodeUrlParam('Material') || decodeUrlParam('material');
  const urlStone = decodeUrlParam('Stone') || decodeUrlParam('stone');
  const urlSize = decodeUrlParam('Size') || decodeUrlParam('size') || readSelectedSizeFromDom();
  if (urlMaterial || urlStone || urlSize) {
    addCandidate('url-params', {
      variant: [urlMaterial, urlStone].filter(Boolean).join(' / '),
      sizes: urlSize,
      optionLabel: 'Size'
    }, 62);
  }

  /* ---------- 品类线索（面包屑 / 集合 / Meta） ---------- */
  const collectionMatch = pageUrl.match(/\/collections\/([^/?#]+)/i);
  if (collectionMatch) {
    addCategoryHint(collectionMatch[1].replace(/-/g, ' '), 'url-collection', 4);
  }

  document.querySelectorAll(
    '[aria-label*="breadcrumb" i] a, [aria-label*="breadcrumb" i] span, ' +
    '.breadcrumb a, .breadcrumb span, nav.breadcrumb a, ' +
    '[class*="breadcrumb" i] a, [class*="breadcrumb" i] li, ' +
    '#wayfinding-breadcrumbs_feature_div a, .a-breadcrumb a, ' +
    '[data-testid*="breadcrumb" i] a, [data-testid*="breadcrumb" i] span'
  ).forEach(el => {
    const txt = el.textContent?.trim();
    if (txt && txt.length >= 2 && txt.length <= 60) addCategoryHint(txt, 'dom-breadcrumb', 3);
  });

  const metaCat = document.querySelector('meta[property="product:category"], meta[name="product:category"]')?.content;
  if (metaCat) addCategoryHint(metaCat, 'meta-category', 4);

  const ogType = document.querySelector('meta[property="og:type"]')?.content;
  if (ogType && /product/i.test(ogType)) {
    const section = document.querySelector('[itemprop="category"]')?.textContent?.trim();
    if (section) addCategoryHint(section, 'microdata-category', 4);
  }

  /* ---------- document.title 兜底 ---------- */
  if (document.title) {
    addCandidate('document-title', { title: document.title }, 28);
  }

  /* ---------- 页面描述（meta / DOM） ---------- */
  const metaDesc = document.querySelector('meta[name="description"]')?.content;
  const ogDesc = document.querySelector('meta[property="og:description"]')?.content;
  const twitterDesc = document.querySelector('meta[name="twitter:description"]')?.content;
  if (ogDesc) addCandidate('og-description', { description: normalizeDescription(ogDesc) }, 70);
  if (metaDesc && metaDesc !== ogDesc) {
    addCandidate('meta-description', { description: normalizeDescription(metaDesc) }, 72);
  }
  if (twitterDesc && twitterDesc !== ogDesc && twitterDesc !== metaDesc) {
    addCandidate('twitter-description', { description: normalizeDescription(twitterDesc) }, 66);
  }
  const domDesc = readDomProductDescription();
  if (domDesc) addCandidate('dom-description', { description: domDesc }, 58);

  /* ---------- 评价 / Reviews ---------- */
  const domReviewSummary = readDomReviewSummary();
  const domReviewItems = readDomReviewItems();
  if (domReviewSummary || domReviewItems.length) {
    addCandidate('dom-reviews', {
      reviewSummary: domReviewSummary,
      reviewItems: domReviewItems
    }, domReviewItems.length ? 62 : 58);
  }

  /* ---------- 合并：每字段取最高置信度 ---------- */
  const fields = ['title', 'price', 'variant', 'sizes', 'sku', 'optionLabel', 'optionValues', 'image'];
  const usedSources = new Set();
  out.variantDetails = attachVariantImages(pickBestVariantDetails(candidates));

  for (const field of fields) {
    let best = null;
    for (const c of candidates) {
      const val = c[field];
      if (!val || !String(val).trim()) continue;
      if (!best || c.confidence > best.confidence) best = { val: String(val).trim(), confidence: c.confidence, source: c.source };
    }
    if (best) {
      out[field] = best.val;
      usedSources.add(best.source);
      out.confidence = Math.max(out.confidence, best.confidence);
    }
  }

  let bestDesc = null;
  for (const c of candidates) {
    const val = normalizeDescription(c.description);
    if (!val) continue;
    if (!bestDesc || c.confidence > bestDesc.confidence ||
      (c.confidence === bestDesc.confidence && val.length > bestDesc.val.length)) {
      bestDesc = { val, confidence: c.confidence, source: c.source };
    }
  }
  if (bestDesc) {
    out.description = bestDesc.val;
    usedSources.add(bestDesc.source);
    out.confidence = Math.max(out.confidence, bestDesc.confidence);
  }

  const bestReview = pickBestReviewSummary(candidates);
  if (bestReview) {
    out.reviewSummary = bestReview.summary;
    usedSources.add(bestReview.source);
    out.confidence = Math.max(out.confidence, bestReview.confidence);
  }
  out.reviewItems = mergeReviewItems(candidates);
  try {
    await expandReviewLoadMoreButtons(5);
    const domExtra = readDomReviewItems();
    out.reviewItems = dedupeReviewItems([...out.reviewItems, ...domExtra]).slice(0, 500);
  } catch (_) {}

  out.title = out.title.replace(/\s*\|\s*[^|]{2,50}$/u, '').trim();
  out.title = out.title.replace(/\s*[-–—]\s*(Shopify|Gymshark|Skullcandy|MVMT|Bombas|Pela).*$/i, '').trim();

  if (out.title && out.variant && out.variant.length > 40 && out.variant.includes(out.title.slice(0, 24))) {
    out.variant = cleanVariantOptionName(out.variant, out.title);
  }

  applySelectedVariantDetails(out);

  if (/allbirds\.com/i.test(location.hostname)) {
    const genderTab = readActiveSizeGenderTabFromDom();
    const color = readSelectedColorFromDom() || readEmbeddedAllbirdsColor() || extractColorFromTitle(out.title);
    const domSize = readSelectedSizeFromDom();
    if (color && (!out.variant || isNumericSizeValue(out.variant))) out.variant = color;
    if (domSize) out.sizes = formatSizeWithGender(domSize, genderTab);
    if (genderTab) out.optionLabel = genderTab;
  }

  if (!out.variant && urlParams.get('variant')) {
    out.variant = 'variant:' + urlParams.get('variant').slice(0, 16);
  }
  if (!out.sizes && out.optionValues && !out.optionValues.includes(',')) {
    out.sizes = out.optionValues;
  }

  /* 修正：variant 与 sizes 不应同为 Size 值（Mejuri 等多 Option 站） */
  const sizeOnlyPattern = /^\d+(\.\d+)?"?$/;
  if (sizeOnlyPattern.test(out.variant) && out.variant === out.sizes) {
    const mat = decodeUrlParam('Material') || decodeUrlParam('material');
    const stone = decodeUrlParam('Stone') || decodeUrlParam('stone');
    if (mat || stone) {
      out.variant = [mat, stone].filter(Boolean).join(' / ');
      out.optionLabel = out.optionLabel || 'Size';
    }
  }
  if (out.optionValues && out.sizes && out.optionValues.includes(out.sizes) && out.sizes.length <= 6) {
    /* sizes 已是当前选中尺码，保持不变；optionValues 保留全部备选项 */
  } else if (!out.optionValues && out.sizes && out.sizes.includes(',')) {
    out.optionValues = out.sizes;
  }

  out.categoryHints = finalizeCategoryHints();
  out.extractSource = [...usedSources].join(' + ') || 'none';
  if (out.confidence === 0 && document.title) {
    out.title = out.title || document.title;
    out.confidence = 20;
    out.extractSource = 'fallback';
  }

  return out;
})();
