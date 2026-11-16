/* 竞品雷达 AI 平台 · Vue3 + Element Plus 前端 */
const { createApp, ref, reactive, computed, onMounted, watch, nextTick, inject, provide } = Vue;

const api = {
  get: (u) => fetch(u).then((r) => (r.ok ? r.json() : Promise.reject(r.status))),
  post: (u, body = {}) => fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => (r.ok ? r.json() : Promise.reject(r.status))),
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* ---------- 统一筛选底座：URL 深链同步 + 时间区间 + 客户端分页 ---------- */
const _QP = new URLSearchParams(location.search);
const qGet = (k, d = "") => _QP.get(k) ?? d;
const qNum = (k, d = null) => {
  const v = _QP.get(k);
  return v == null || v === "" ? d : Number(v);
};
const qList = (k) => (qGet(k) || "").split(",").filter(Boolean);
/* 写回 URL（replaceState 不触发刷新），便于分享与刷新保留筛选 */
const qSet = (patch) => {
  const u = new URL(location.href);
  Object.entries(patch).forEach(([k, v]) => {
    if (v === "" || v === null || v === undefined) u.searchParams.delete(k);
    else u.searchParams.set(k, v);
  });
  history.replaceState(null, "", u);
};
/** 全局分析范围（行业 code + 市场 code），URL：scope_industry / scope_market */
const SCOPE_INDUSTRY = "scope_industry";
const SCOPE_MARKET = "scope_market";
const scopeQueryString = (scope) => {
  const p = new URLSearchParams();
  if (scope?.industry) p.set("industry", scope.industry);
  if (scope?.market) p.set("market", scope.market);
  const s = p.toString();
  return s ? `?${s}` : "";
};
const inScopeCompetitorSet = async (scope) => {
  const p = new URLSearchParams();
  if (scope?.industry) p.set("industry", scope.industry);
  if (scope?.market) p.set("market", scope.market);
  try {
    const rows = await api.get("/api/p02/competitors" + (p.toString() ? `?${p.toString()}` : ""));
    return new Set((rows || []).map((c) => c.id));
  } catch {
    return null;
  }
};
const rangeStart = (days) => {
  const d = new Date();
  d.setDate(d.getDate() - Math.max(1, Number(days) || 1));
  return d.toISOString().slice(0, 10);
};
const pageSlice = (rows, page, size) => (rows || []).slice((page - 1) * size, page * size);
const SENT_CN = { positive: "正面", negative: "负面", neutral: "中性", unknown: "未标注" };

/* 时间快捷档 + 自定义区间：统一 {days, start, end} 形状，days=0 表示全部/自定义 */
const RangePicker = {
  props: { modelValue: { type: Object, default: () => ({ days: 0, start: "", end: "" }) } },
  emits: ["update:modelValue"],
  setup(props, { emit }) {
    const quick = computed({
      get: () => {
        const v = props.modelValue || {};
        if (v.custom || (v.start && v.end)) return "custom";
        return v.days ? String(v.days) : "all";
      },
      set: (val) => {
        if (val === "custom") emit("update:modelValue", { days: 0, start: "", end: "", custom: true });
        else if (val === "all") emit("update:modelValue", { days: 0, start: "", end: "", custom: false });
        else emit("update:modelValue", { days: Number(val), start: rangeStart(Number(val)), end: "", custom: false });
      },
    });
    const custom = computed({
      get: () => (props.modelValue?.start && props.modelValue?.end ? [props.modelValue.start, props.modelValue.end] : []),
      set: (val) => emit("update:modelValue", { days: 0, start: (val && val[0]) || "", end: (val && val[1]) || "", custom: true }),
    });
    return { quick, custom };
  },
  template: `
    <el-select v-model="quick" style="width:112px">
      <el-option label="全部时间" value="all"/>
      <el-option label="近 7 天" value="7"/>
      <el-option label="近 30 天" value="30"/>
      <el-option label="近 90 天" value="90"/>
      <el-option label="近 365 天" value="365"/>
      <el-option label="自定义" value="custom"/>
    </el-select>
    <el-date-picker v-if="quick==='custom'" v-model="custom" type="daterange" value-format="YYYY-MM-DD"
      start-placeholder="开始" end-placeholder="结束" style="width:250px;margin-left:8px"/>`,
};

/* 已选筛选 chips：一眼看到当前生效条件，可单条移除或全部清空 */
const FilterChips = {
  props: { items: { type: Array, default: () => [] }, total: { type: Number, default: null } },
  emits: ["remove", "clear"],
  template: `
    <div class="filter-chips" v-if="items.length">
      <span class="muted">已筛选</span>
      <el-tag v-for="it in items" :key="it.key" closable size="small" type="info" @close="$emit('remove', it.key)">{{ it.label }}</el-tag>
      <a class="chip-clear" @click="$emit('clear')">清空全部</a>
      <span v-if="total !== null" class="muted">· 命中 {{ total }} 条</span>
    </div>`,
};

const Pager = {
  props: { total: { type: Number, default: 0 }, page: { type: Number, default: 1 }, size: { type: Number, default: 20 }, sizes: { type: Array, default: () => [10, 20, 50] } },
  emits: ["update:page", "update:size"],
  setup(props, { emit }) {
    const onSize = (s) => emit("update:size", s);
    return { onSize };
  },
  template: `
    <div class="pager-bar" v-if="total > size">
      <el-pagination background layout="total, sizes, prev, pager, next" :total="total"
        :current-page="page" :page-size="size" :page-sizes="sizes"
        @update:current-page="v => $emit('update:page', v)" @update:page-size="onSize"/>
    </div>`,
};

/* ---------- 轻量 SVG 图表：柱状图 / 双轴线图（不引入第三方图表库） ---------- */
/* 横向/纵向柱状图。items: [{label, count, share, title?}]，share 为 0-100 百分比（可选） */
const BarChart = {
  props: {
    items: { type: Array, default: () => [] },
    height: { type: Number, default: 220 },
    color: { type: String, default: "var(--neon)" },
    color2: { type: String, default: "var(--cyan)" },
    maxRows: { type: Number, default: 12 },
  },
  setup(props) {
    const chart = computed(() => {
      const rows = (props.items || []).filter((r) => r && (r.count || 0) > 0).slice(0, props.maxRows);
      if (!rows.length) return null;
      const W = 720, padX = 44, padT = 12, padB = 34;
      const H = Math.max(props.height, rows.length ? padT + padB + 60 : props.height);
      const max = Math.max(...rows.map((r) => r.count), 1);
      const iw = W - padX * 2, ih = H - padT - padB;
      const bw = Math.max(10, Math.min(64, (iw / rows.length) * 0.6));
      const step = iw / rows.length;
      const grid = [0, 0.25, 0.5, 0.75, 1].map((f) => ({ y: padT + ih * (1 - f), v: Math.round(max * f) }));
      const bars = rows.map((r, i) => {
        const h = (r.count / max) * ih;
        const x = padX + step * i + (step - bw) / 2;
        return { ...r, x, y: padT + ih - h, w: bw, h, cx: padX + step * i + step / 2 };
      });
      return { W, H, padX, padT, padB, grid, bars, total: rows.reduce((s, r) => s + r.count, 0) };
    });
    return { chart };
  },
  template: `
    <div class="bar-chart" v-if="chart">
      <svg :viewBox="'0 0 ' + chart.W + ' ' + chart.H" preserveAspectRatio="xMidYMid meet">
        <line v-for="(g, gi) in chart.grid" :key="'g' + gi" :x1="chart.padX" :x2="chart.W - chart.padX" :y1="g.y" :y2="g.y" class="grid"/>
        <text v-for="(g, gi) in chart.grid" :key="'gt' + gi" :x="chart.padX - 8" :y="g.y + 4" text-anchor="end" class="axis">{{ g.v }}</text>
        <g v-for="(b, i) in chart.bars" :key="i">
          <rect :x="b.x" :y="b.y" :width="b.w" :height="b.h" rx="3" :fill="color" class="bar-rect">
            <title>{{ b.title || (b.label + '：' + b.count + (b.share != null ? ' · ' + b.share + '%' : '')) }}</title>
          </rect>
          <text :x="b.cx" :y="b.y - 5" text-anchor="middle" class="axis bar-val">{{ b.count }}</text>
          <text :x="b.cx" :y="chart.H - chart.padB + 14" text-anchor="middle" class="axis bar-label">{{ b.label.length > 9 ? b.label.slice(0, 9) + '…' : b.label }}</text>
          <text v-if="b.share != null" :x="b.cx" :y="chart.H - chart.padB + 28" text-anchor="middle" class="axis muted">{{ b.share }}%</text>
        </g>
      </svg>
      <div class="chart-note muted">共 {{ chart.total }} · 悬停柱体查看明细</div>
    </div>
    <div v-else class="muted">暂无可绘图数据。</div>`,
};

/* 双轴线图：左轴 bars（柱状，如商品数），右轴 line（折线，如均价）。items: [{label, bar, line}] */
const DualAxisChart = {
  props: {
    items: { type: Array, default: () => [] },
    height: { type: Number, default: 240 },
    barLabel: { type: String, default: "数量" },
    lineLabel: { type: String, default: "均价" },
    maxRows: { type: Number, default: 12 },
  },
  setup(props) {
    const chart = computed(() => {
      const rows = (props.items || []).filter((r) => r && (r.bar || 0) > 0).slice(0, props.maxRows);
      if (!rows.length) return null;
      const W = 720, padL = 46, padR = 52, padT = 14, padB = 34;
      const H = props.height, iw = W - padL - padR, ih = H - padT - padB;
      const maxBar = Math.max(...rows.map((r) => r.bar), 1);
      const lineVals = rows.map((r) => r.line).filter((v) => v != null);
      const maxLine = lineVals.length ? Math.max(...lineVals) : 0;
      const minLine = lineVals.length ? Math.min(...lineVals) : 0;
      const span = Math.max(maxLine - minLine, 1e-9);
      const step = iw / rows.length;
      const bw = Math.max(10, Math.min(52, step * 0.55));
      const yBar = (v) => padT + ih - (v / maxBar) * ih;
      const yLine = (v) => padT + ih - ((v - minLine) / span) * ih * 0.86 - ih * 0.07;
      const grid = [0, 0.25, 0.5, 0.75, 1].map((f) => ({ y: padT + ih * (1 - f), v: Math.round(maxBar * f) }));
      const bars = rows.map((r, i) => ({ x: padL + step * i + (step - bw) / 2, y: yBar(r.bar), w: bw, h: ih - (yBar(r.bar) - padT), v: r.bar }));
      const pts = rows.map((r, i) => ({ x: padL + step * i + step / 2, y: r.line == null ? null : yLine(r.line), v: r.line, label: r.label }));
      const lineD = pts.filter((p) => p.y !== null).map((p, i) => (i === 0 ? "M" : "L") + p.x.toFixed(1) + " " + p.y.toFixed(1)).join(" ");
      return { W, H, padL, padR, padB, grid, bars, pts, lineD, hasLine: lineVals.length > 0, maxLine, minLine, rows };
    });
    return { chart };
  },
  template: `
    <div class="bar-chart" v-if="chart">
      <svg :viewBox="'0 0 ' + chart.W + ' ' + chart.H" preserveAspectRatio="xMidYMid meet">
        <line v-for="(g, gi) in chart.grid" :key="'g' + gi" :x1="chart.padL" :x2="chart.W - chart.padR" :y1="g.y" :y2="g.y" class="grid"/>
        <text v-for="(g, gi) in chart.grid" :key="'gt' + gi" :x="chart.padL - 8" :y="g.y + 4" text-anchor="end" class="axis">{{ g.v }}</text>
        <g v-for="(b, i) in chart.bars" :key="'b' + i">
          <rect :x="b.x" :y="b.y" :width="b.w" :height="b.h" rx="3" fill="var(--neon)" opacity="0.85" class="bar-rect">
            <title>{{ chart.rows[i].label }}：{{ b.v }}</title>
          </rect>
          <text :x="b.x + b.w / 2" :y="b.y - 5" text-anchor="middle" class="axis bar-val">{{ b.v }}</text>
          <text :x="b.x + b.w / 2" :y="chart.H - chart.padB + 15" text-anchor="middle" class="axis bar-label">{{ chart.rows[i].label.length > 9 ? chart.rows[i].label.slice(0, 9) + '…' : chart.rows[i].label }}</text>
        </g>
        <template v-if="chart.hasLine">
          <path :d="chart.lineD" fill="none" stroke="var(--cyan)" stroke-width="2"/>
          <circle v-for="(p, i) in chart.pts.filter(p => p.y !== null)" :key="'p' + i" :cx="p.x" :cy="p.y" r="3" fill="var(--cyan)">
            <title>{{ p.label }}：{{ p.v }}</title>
          </circle>
          <text :x="chart.W - chart.padR + 8" :y="chart.padL" class="axis" fill="var(--cyan)">{{ chart.maxLine }}</text>
          <text :x="chart.W - chart.padR + 8" :y="chart.H - chart.padB" class="axis" fill="var(--cyan)">{{ chart.minLine }}</text>
        </template>
      </svg>
      <div class="legend">
        <span><span class="lg" style="background:var(--neon)"></span>{{ barLabel }}</span>
        <span v-if="chart.hasLine"><span class="lg" style="background:var(--cyan)"></span>{{ lineLabel }}</span>
      </div>
    </div>
    <div v-else class="muted">暂无可绘图数据。</div>`,
};


/* 明细 JSON 渲染：把 AI 回复里的 JSON 代码块转成表格，原始 JSON 折叠保留 */
const _esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const _cellText = (v) => {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "object") {
    const s = JSON.stringify(v);
    return s.length > 80 ? s.slice(0, 80) + "…" : s;
  }
  return String(v);
};
const _tryJson = (raw) => {
  const t = String(raw || "").trim();
  if (!t || !/^[[{]/.test(t)) return null;
  try {
    const d = JSON.parse(t);
    return d && typeof d === "object" ? d : null;
  } catch { return null; }
};
const _jsonTable = (rows, maxRows = 200) => {
  if (!Array.isArray(rows) || !rows.length) return '<div class="json-empty">空数组</div>';
  const cols = [];
  rows.forEach((r) => { if (r && typeof r === "object" && !Array.isArray(r)) Object.keys(r).forEach((k) => { if (!cols.includes(k)) cols.push(k); }); });
  if (!cols.length) return `<div class="json-chips">${rows.map((r) => `<code>${_esc(_cellText(r))}</code>`).join("")}</div>`;
  const shown = rows.slice(0, maxRows);
  const head = cols.map((c) => `<th>${_esc(c)}</th>`).join("");
  const body = shown.map((r) => `<tr>${cols.map((c) => {
    const v = r ? r[c] : undefined;
    const cls = typeof v === "number" ? ' class="num"' : "";
    return `<td${cls}>${_esc(_cellText(v))}</td>`;
  }).join("")}</tr>`).join("");
  const more = rows.length > shown.length
    ? `<div class="json-more">共 ${rows.length} 行，表格仅展示前 ${shown.length} 行，完整数据见下方原始 JSON</div>` : "";
  return `<div class="json-table-wrap"><table class="json-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>${more}`;
};
const _jsonView = (data) => {
  if (Array.isArray(data)) return _jsonTable(data);
  if (!data || typeof data !== "object") return `<pre>${_esc(JSON.stringify(data, null, 2))}</pre>`;
  const scalars = [];
  const arrays = [];
  Object.entries(data).forEach(([k, v]) => {
    if (Array.isArray(v) && v.some((x) => x && typeof x === "object")) arrays.push([k, v]);
    else scalars.push([k, v]);
  });
  let html = "";
  if (scalars.length) {
    html += `<div class="json-table-wrap"><table class="json-table kv"><tbody>${scalars.map(([k, v]) =>
      `<tr><th>${_esc(k)}</th><td>${_esc(_cellText(v))}</td></tr>`).join("")}</tbody></table></div>`;
  }
  arrays.forEach(([k, arr]) => { html += `<div class="json-caption">${_esc(k)} · ${arr.length} 条</div>${_jsonTable(arr)}`; });
  return html || '<div class="json-empty">空对象</div>';
};
const _jsonBlock = (data, raw) =>
  `<div class="json-block">${_jsonView(data)}<details class="json-raw"><summary>查看原始 JSON（${raw.length} 字符）</summary><pre><code>${_esc(raw)}</code></pre></details></div>`;
const _enhanceJson = (html) => {
  if (!html || !/<pre>|<p>/.test(html)) return html;
  const doc = new DOMParser().parseFromString(`<div id="__r">${html}</div>`, "text/html");
  doc.querySelectorAll("pre > code").forEach((code) => {
    const data = _tryJson(code.textContent);
    if (!data) return;
    const holder = doc.createElement("div");
    holder.innerHTML = _jsonBlock(data, code.textContent);
    code.closest("pre").replaceWith(holder.firstElementChild);
  });
  // 模型未用代码块、直接输出大段 JSON 时，同样转表格
  doc.querySelectorAll("p").forEach((p) => {
    const raw = p.textContent.trim();
    if (raw.length < 200) return;
    const data = _tryJson(raw);
    if (!data) return;
    const holder = doc.createElement("div");
    holder.innerHTML = _jsonBlock(data, raw);
    p.replaceWith(holder.firstElementChild);
  });
  return doc.getElementById("__r").innerHTML;
};
const renderMarkdown = (text) => {
  const t = String(text || "");
  const whole = _tryJson(t);
  if (whole) return _jsonBlock(whole, t);
  return _enhanceJson(marked.parse(t));
};

/* 站点类型细分：用于发现向导多选；cap 标注当前采集能力 */
const SITE_TYPE_GROUPS = [
  {
    key: "independent",
    label: "独立站 · 可全店采集",
    desc: "开放商品接口，支持商品/价格/分类/库存全量同步",
    items: [{ code: "shopify", label: "Shopify", cap: "products.json" }],
  },
  {
    key: "independent_other",
    label: "独立站 · 页面抓取",
    desc: "可识别建站平台，当前需按页面抓取或扩展采集",
    items: [
      { code: "woocommerce", label: "WooCommerce", cap: "页面" },
      { code: "bigcommerce", label: "BigCommerce", cap: "页面" },
      { code: "magento", label: "Magento / Adobe Commerce", cap: "页面" },
      { code: "shopline", label: "SHOPLINE", cap: "页面" },
      { code: "shoplazza", label: "SHOPLAZZA", cap: "页面" },
      { code: "shopware", label: "Shopware", cap: "页面" },
      { code: "squarespace", label: "Squarespace", cap: "页面" },
      { code: "wix", label: "Wix", cap: "页面" },
      { code: "prestashop", label: "PrestaShop", cap: "页面" },
      { code: "opencart", label: "OpenCart", cap: "页面" },
    ],
  },
  {
    key: "marketplace",
    label: "平台店铺 · 需 API 凭证",
    desc: "需在「采集质量」里配置凭证，当前默认关闭",
    items: [
      { code: "amazon", label: "Amazon", cap: "凭证" },
      { code: "ebay", label: "eBay", cap: "凭证" },
      { code: "walmart", label: "Walmart", cap: "凭证" },
      { code: "etsy", label: "Etsy", cap: "凭证" },
      { code: "aliexpress", label: "AliExpress", cap: "凭证" },
      { code: "temu", label: "Temu", cap: "凭证" },
    ],
  },
  {
    key: "other",
    label: "其他类型",
    desc: "无法识别平台时归入未知；B2B 批发站需单独配置",
    items: [
      { code: "unknown", label: "未知 / 自建站" },
      { code: "independent", label: "全部独立站", cap: "不限平台" },
      { code: "marketplace", label: "全部平台店铺", cap: "不限平台" },
    ],
  },
];


const SITE_TYPE_LABELS = {};
SITE_TYPE_GROUPS.forEach((g) => g.items.forEach((i) => { SITE_TYPE_LABELS[i.code] = i.label; }));

const PRESET_SEEDS = [
  { group: "激光雕刻 / 3D 打印", items: [
    { label: "xTool", domain: "xtool.com" }, { label: "Ortur", domain: "ortur.net" },
    { label: "ACMer", domain: "acmer.com" }, { label: "Atomstack", domain: "atomstack.com" },
    { label: "Creality", domain: "creality.com" },
  ] },
  { group: "服装鞋履", items: [
    { label: "Tecovas", domain: "tecovas.com" }, { label: "Allbirds", domain: "allbirds.com" },
    { label: "Everlane", domain: "everlane.com" }, { label: "Gymshark", domain: "gymshark.com" },
    { label: "Fashion Nova", domain: "fashionnova.com" },
  ] },
  { group: "家居生活", items: [
    { label: "Ruggable", domain: "ruggable.com" }, { label: "Brooklinen", domain: "brooklinen.com" },
    { label: "Article", domain: "article.com" }, { label: "Burrow", domain: "burrow.com" },
  ] },
  { group: "美妆个护", items: [
    { label: "Glossier", domain: "glossier.com" }, { label: "Fenty Beauty", domain: "fentybeauty.com" },
    { label: "The Ordinary", domain: "theordinary.com" }, { label: "Tower 28", domain: "tower28beauty.com" },
  ] },
  { group: "户外运动", items: [
    { label: "Patagonia", domain: "patagonia.com" }, { label: "REI", domain: "rei.com" },
    { label: "Alo Yoga", domain: "aloyoga.com" }, { label: "Vuori", domain: "vuoriclothing.com" },
  ] },
  { group: "3C / 小家电", items: [
    { label: "Anker", domain: "anker.com" }, { label: "Wyze", domain: "wyze.com" },
    { label: "Nomad", domain: "nomadgoods.com" }, { label: "Twelve South", domain: "twelvesouth.com" },
  ] },
  { group: "宠物", items: [
    { label: "BarkBox", domain: "barkbox.com" }, { label: "Wild One", domain: "wildone.com" },
    { label: "Maxbone", domain: "maxbone.com" }, { label: "Chewy", domain: "chewy.com" },
  ] },
  { group: "食品饮料", items: [
    { label: "Liquid Death", domain: "liquiddeath.com" }, { label: "Death Wish Coffee", domain: "deathwishcoffee.com" },
    { label: "Olipop", domain: "drinkolipop.com" }, { label: "Magic Spoon", domain: "magicspoon.com" },
  ] },
  { group: "珠宝配饰", items: [
    { label: "Mejuri", domain: "mejuri.com" }, { label: "Gorjana", domain: "gorjana.com" },
    { label: "BaubleBar", domain: "baublebar.com" }, { label: "Alex and Ani", domain: "alexandani.com" },
  ] },
];

/* ---------- 工作台：P07/P08/P09 待办合一 ---------- */
const Desk = {
  setup() {
    const globalScope = inject("globalScope");
    const loading = ref(false);
    const counts = ref({ events: 0, demands: 0, opportunities: 0, workflows: 0 });
    const events = ref([]);
    const demands = ref([]);
    const opportunities = ref([]);
    const workflows = ref([]);
    const scopeSites = ref(0);
    const go = (v) => window.dispatchEvent(new CustomEvent("goto-view", { detail: { view: v } }));
    const evLabel = { PRICE_DOWN: "降价", PRICE_UP: "涨价", PRODUCT_NEW: "新上架", PRODUCT_CHANGE: "商品变化", PRODUCT_DELISTED: "下架" };
    const load = async () => {
      loading.value = true;
      try {
        const ids = await inScopeCompetitorSet(globalScope);
        const compQs = scopeQueryString(globalScope).replace(/^\?/, "");
        const compUrl = "/api/p02/competitors" + (compQs ? `?${compQs}` : "");
        const [comps, evRaw, dem, opp, runs] = await Promise.all([
          api.get(compUrl).catch(() => []),
          api.get("/api/competitor-events?status=open&severity=critical,high&sort=severity&order=desc&limit=300"),
          api.get("/api/demand-candidates?status=draft&sort=score&order=desc"),
          api.get("/api/opportunities?status=draft&sort=score&order=desc"),
          api.get("/api/workflows/runs?status=pending_approval").catch(() => ({ items: [] })),
        ]);
        scopeSites.value = (comps || []).length;
        const filterScope = (row) => {
          if (!ids || !ids.size) return true;
          const cid = row.competitor_id;
          return cid == null || ids.has(cid);
        };
        const evAll = (evRaw || []).filter(filterScope);
        const demAll = ((dem && dem.items) || []).filter(filterScope);
        const oppAll = ((opp && opp.items) || []).filter(filterScope);
        events.value = evAll.slice(0, 10);
        demands.value = demAll.slice(0, 8);
        opportunities.value = oppAll.slice(0, 8);
        workflows.value = (runs && runs.items) || [];
        counts.value = {
          events: evAll.length,
          demands: demAll.length,
          opportunities: oppAll.length,
          workflows: workflows.value.length,
        };
      } finally {
        loading.value = false;
      }
    };
    const scopeTip = computed(() => {
      const parts = [];
      if (globalScope.industry) parts.push(globalScope.industry);
      if (globalScope.market) parts.push(globalScope.market);
      if (!parts.length) return `全库 · ${scopeSites.value} 个竞品站点`;
      return `当前范围 · ${parts.join(" / ")} · ${scopeSites.value} 个站点`;
    });
    onMounted(load);
    watch(() => [globalScope.industry, globalScope.market], load);
    return { loading, counts, events, demands, opportunities, workflows, scopeTip, go, evLabel, SEVERITY_COLOR };
  },
  template: `
  <div v-loading="loading">
    <h2 class="page-title">工作台</h2>
    <div class="page-sub">待办驱动 · 监控事件 → 用户需求 → 商业机会 · {{ scopeTip }}</div>
    <div class="stat-grid desk-kpis">
      <div class="stat-card clickable" @click="go('p07')">
        <div class="label">待处理事件</div><div class="num">{{ counts.events }}</div>
        <div class="sub">严重度 critical / high · 未处理</div>
      </div>
      <div class="stat-card clickable" @click="go('p08')">
        <div class="label">待评审需求</div><div class="num">{{ counts.demands }}</div>
        <div class="sub">状态 draft</div>
      </div>
      <div class="stat-card clickable" @click="go('p09')">
        <div class="label">待评审机会</div><div class="num">{{ counts.opportunities }}</div>
        <div class="sub">状态 draft</div>
      </div>
      <div class="stat-card clickable" @click="go('p09')">
        <div class="label">工作流审批</div><div class="num">{{ counts.workflows }}</div>
        <div class="sub">机会生成待人工确认</div>
      </div>
    </div>
    <div class="desk-split">
      <div class="panel">
        <div class="desk-panel-head"><h3>竞品监控事件</h3><el-button size="small" text type="primary" @click="go('p07')">全部 →</el-button></div>
        <el-table :data="events" size="small" empty-text="暂无待办事件">
          <el-table-column label="严重度" width="88">
            <template #default="{ row }"><span :style="{ color: SEVERITY_COLOR[row.severity] || '#8b97a8' }">{{ row.severity }}</span></template>
          </el-table-column>
          <el-table-column label="类型" width="88"><template #default="{ row }">{{ evLabel[row.event_type] || row.event_type }}</template></el-table-column>
          <el-table-column prop="change_summary" label="摘要" show-overflow-tooltip/>
          <el-table-column prop="detected_at" label="时间" width="108">
            <template #default="{ row }"><span class="muted">{{ (row.detected_at || '').slice(0, 10) }}</span></template>
          </el-table-column>
        </el-table>
      </div>
      <div class="panel">
        <div class="desk-panel-head"><h3>用户需求</h3><el-button size="small" text type="primary" @click="go('p08')">全部 →</el-button></div>
        <el-table :data="demands" size="small" empty-text="暂无 draft 需求 · 可在需求中心生成">
          <el-table-column prop="title" label="需求" show-overflow-tooltip/>
          <el-table-column prop="demand_score" label="分" width="56" align="right"/>
          <el-table-column prop="category" label="主题" width="100"/>
        </el-table>
      </div>
      <div class="panel">
        <div class="desk-panel-head"><h3>商业机会</h3><el-button size="small" text type="primary" @click="go('p09')">全部 →</el-button></div>
        <el-table :data="opportunities" size="small" empty-text="暂无 draft 机会 · 可在机会中心生成">
          <el-table-column prop="title" label="机会" show-overflow-tooltip/>
          <el-table-column prop="total_score" label="分" width="56" align="right"/>
          <el-table-column prop="category" label="类目" width="100"/>
        </el-table>
      </div>
    </div>
    <div class="panel" v-if="workflows.length">
      <div class="desk-panel-head"><h3>工作流待审批</h3></div>
      <el-table :data="workflows" size="small">
        <el-table-column prop="id" label="ID" width="64"/>
        <el-table-column prop="workflow_type" label="类型" width="140"/>
        <el-table-column prop="status" label="状态" width="120"/>
        <el-table-column prop="created_at" label="创建" width="120">
          <template #default="{ row }"><span class="muted">{{ (row.created_at || '').slice(0, 10) }}</span></template>
        </el-table-column>
      </el-table>
    </div>
    <div class="desk-quick">
      <span class="muted">快捷入口</span>
      <el-button size="small" @click="go('p01')">总览</el-button>
      <el-button size="small" @click="go('p02')">竞品采集</el-button>
      <el-button size="small" @click="go('p05')">VOC</el-button>
      <el-button size="small" @click="go('p13')">趋势</el-button>
      <el-button size="small" @click="go('console')">AI 控制台</el-button>
    </div>
  </div>`,
};

const Main = {
  setup() {
    // 深链：?view=p01 直达指定页面（desk/console/p00..p13）
    const _v = new URLSearchParams(location.search).get("view");
    const _views = new Set(["desk", "console", "p00", "p01", "p02", "p03", "p04", "p05", "p06", "p07", "p08", "p09", "p10", "p11", "p12", "p13"]);
    const view = ref(_views.has(_v) ? _v : "desk");
    const status = ref({ db: false, ollama: false, ollama_models: [], extension: {}, price_monitor: {} });

    const globalScope = reactive({
      industry: qGet(SCOPE_INDUSTRY) || "",
      market: qGet(SCOPE_MARKET) || "",
    });
    watch(
      () => [globalScope.industry, globalScope.market],
      () => qSet({ [SCOPE_INDUSTRY]: globalScope.industry, [SCOPE_MARKET]: globalScope.market }),
    );
    const resetGlobalScope = () => {
      globalScope.industry = "";
      globalScope.market = "";
    };
    const showGlobalScope = computed(() => !["console", "p00", "p10", "p11", "p12"].includes(view.value));
    provide("globalScope", globalScope);

    const refreshStatus = () => api.get("/api/status").then((d) => (status.value = d)).catch(() => {});
    onMounted(() => { refreshStatus(); setInterval(refreshStatus, 15000); });
    watch(view, (v) => qSet({ view: v === "desk" ? "" : v }));

    // §19.3 报告会话绑定：P06 点击「会话」→ 跳控制台并打开对应会话
    window.addEventListener("open-chat-session", (e) => { window.__pendingChatSession = e.detail && e.detail.id; view.value = "console"; });
    // 页面间跳转（如商品工作台「新建分析任务」→ 竞品页）
    window.addEventListener("goto-view", (e) => {
      const v = e.detail && e.detail.view;
      if (v && _views.has(v)) view.value = v;
    });

    // §20.3 AI 引擎三态：就绪 / 缺模型（可界面内下载）/ 程序兜底
    const engineLamp = computed(() => (status.value.ollama && status.value.active_model ? "ok" : status.value.ollama ? "warn" : "bad"));
    const engineText = computed(() => {
      const s = status.value;
      if (s.llm_provider === "openai") return s.active_model ? `云端 · ${s.active_model}` : "云端未配置 Key";
      if (s.ollama && s.active_model) return `就绪 · ${s.active_model}`;
      if (s.ollama) return "缺默认模型";
      return "程序兜底模式";
    });
    const crawlerLamp = computed(() => {
      const pm = status.value.price_monitor || {};
      if (pm.last_ok === false) return "bad";
      return pm.interval_minutes ? "ok" : "warn";
    });
    const crawlerText = computed(() => {
      const pm = status.value.price_monitor || {};
      if (pm.last_ok === false) return "监测异常";
      return pm.interval_minutes ? `价格监测 ${pm.interval_minutes}min` : "未排程";
    });
    const extLamp = computed(() => (status.value.extension?.connected ? "ok" : "warn"));
    const extText = computed(() => {
      const e = status.value.extension || {};
      return e.connected ? `在线 ${e.version || ""}` : "未连接";
    });

    return {
      view, status, refreshStatus, engineLamp, engineText, crawlerLamp, crawlerText, extLamp, extText,
      globalScope, showGlobalScope, resetGlobalScope,
    };
  },
  template: `
  <div class="layout">
    <div class="sidebar">
      <div class="brand">
        <span class="logo-badge">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
            <circle cx="12" cy="12" r="10" stroke="#ccff00" stroke-width="2"/>
            <path d="M12 7 L15 13 L12 11 L9 13 Z" fill="#ccff00"/>
            <circle cx="12" cy="12" r="3" fill="#ccff00" opacity=".35"/>
          </svg>
        </span>
        <div class="brand-text">
          <div class="brand-cn">商擎 AI</div>
          <div class="brand-en">BIZENGINE</div>
        </div>
      </div>
      <el-menu :default-active="view" class="menu menu-grouped" @select="v => view = v">
        <el-menu-item index="desk"><el-icon><HomeFilled/></el-icon>工作台</el-menu-item>
        <el-menu-item index="console"><el-icon><ChatLineSquare/></el-icon>AI 控制台</el-menu-item>
        <el-menu-item-group><template #title>数据底座</template>
          <el-menu-item index="p02"><el-icon><OfficeBuilding/></el-icon>竞品</el-menu-item>
          <el-menu-item index="p03"><el-icon><Goods/></el-icon>商品</el-menu-item>
          <el-menu-item index="p04"><el-icon><DataLine/></el-icon>广告</el-menu-item>
          <el-menu-item index="p05"><el-icon><ChatDotRound/></el-icon>VOC 评论</el-menu-item>
        </el-menu-item-group>
        <el-menu-item-group><template #title>监控洞察</template>
          <el-menu-item index="p01"><el-icon><Odometer/></el-icon>总览</el-menu-item>
          <el-menu-item index="p07"><el-icon><Bell/></el-icon>竞品监控事件</el-menu-item>
          <el-menu-item index="p13"><el-icon><Histogram/></el-icon>趋势分析</el-menu-item>
        </el-menu-item-group>
        <el-menu-item-group><template #title>决策输出</template>
          <el-menu-item index="p08"><el-icon><Aim/></el-icon>用户需求中心</el-menu-item>
          <el-menu-item index="p09"><el-icon><TrendCharts/></el-icon>商业机会中心</el-menu-item>
          <el-menu-item index="p06"><el-icon><Document/></el-icon>AI 市场报告</el-menu-item>
        </el-menu-item-group>
        <el-menu-item-group><template #title>行业扩展</template>
          <el-menu-item index="p10"><el-icon><Monitor/></el-icon>SaaS 情报</el-menu-item>
          <el-menu-item index="p11"><el-icon><Platform/></el-icon>App / 插件</el-menu-item>
          <el-menu-item index="p12"><el-icon><Box/></el-icon>B2B 工业品</el-menu-item>
        </el-menu-item-group>
        <el-menu-item-group><template #title>系统</template>
          <el-menu-item index="p00"><el-icon><Share/></el-icon>系统架构</el-menu-item>
        </el-menu-item-group>
      </el-menu>
      <div class="statusbar">
        <div class="row"><span class="lamp" :class="status.db ? 'ok' : 'bad'"></span> 数据库</div>
        <div class="row"><span class="lamp" :class="engineLamp"></span> AI 引擎 · {{ engineText }}</div>
        <div class="row"><span class="lamp" :class="crawlerLamp"></span> 采集器 · {{ crawlerText }}</div>
        <div class="row"><span class="lamp" :class="extLamp"></span> Extension · {{ extText }}</div>
        <div class="row muted">商品 {{ status.products || 0 }} · 评论 {{ status.reviews || 0 }} · 广告 {{ status.ads || 0 }}</div>
        <el-button size="small" text @click="refreshStatus">刷新状态</el-button>
      </div>
    </div>
    <div class="main">
      <div v-if="showGlobalScope" class="main-scope-wrap">
        <ScopeBar v-model:industry="globalScope.industry" v-model:market="globalScope.market"
          show-reset @reset="resetGlobalScope"/>
        <span class="muted main-scope-tip">全局分析范围 · 总览 / 竞品 / 工作台等待办随范围联动</span>
      </div>
      <Desk v-if="view === 'desk'"/>
      <Console v-else-if="view === 'console'" :status="status" @navigate="v => view = v" @refresh-status="refreshStatus"/>
      <P00Arch v-else-if="view === 'p00'" @navigate="v => view = v"/>
      <P01 v-else-if="view === 'p01'"/>
      <P02 v-else-if="view === 'p02'"/>
      <P03 v-else-if="view === 'p03'"/>
      <P04 v-else-if="view === 'p04'"/>
      <P05 v-else-if="view === 'p05'"/>
      <P07 v-else-if="view === 'p07'"/>
      <P08 v-else-if="view === 'p08'"/>
      <P09 v-else-if="view === 'p09'"/>
      <P13 v-else-if="view === 'p13'"/>
      <P06 v-else-if="view === 'p06'"/>
      <P10 v-else-if="view === 'p10'" industry="saas"/>
      <P10 v-else-if="view === 'p11'" industry="app"/>
      <P10 v-else-if="view === 'p12'" industry="b2b"/>
    </div>
  </div>`,
};

/* ---------- 分析范围栏（Phase 5 · 行业/市场服务端过滤） ---------- */
const ScopeBar = {
  props: {
    industry: { type: String, default: "" },
    market: { type: String, default: "" },
    showReset: { type: Boolean, default: false },
    scopeHint: { type: String, default: "" },
  },
  emits: ["update:industry", "update:market", "reset"],
  setup(props, { expose }) {
    const industries = ref([]);
    const markets = ref([]);
    onMounted(() => {
      api.get("/api/v1/industries")
        .then((d) => (industries.value = (Array.isArray(d) ? d : d.items || []).filter((i) => i.status === "active")))
        .catch(() => {});
      api.get("/api/v1/markets?status=active")
        .then((d) => (markets.value = Array.isArray(d) ? d : d.items || []))
        .catch(() => {});
    });
    const industryId = (code) => (industries.value.find((i) => i.code === code) || {}).id ?? null;
    const marketId = (code) => (markets.value.find((m) => m.code === code) || {}).id ?? null;
    expose({ industries, markets, industryId, marketId });
    return { industries, markets };
  },
  template: `
  <div class="scope-bar">
    <span class="scope-label">分析范围</span>
    <el-select :model-value="industry" placeholder="全部行业" clearable size="small" style="width:150px"
      @update:model-value="v => $emit('update:industry', v || '')">
      <el-option v-for="i in industries" :key="i.id" :label="i.name" :value="i.code"/>
    </el-select>
    <el-select :model-value="market" placeholder="全部市场" clearable size="small" style="width:170px"
      @update:model-value="v => $emit('update:market', v || '')">
      <el-option v-for="m in markets" :key="m.id" :label="m.name + ' · ' + m.code" :value="m.code"/>
    </el-select>
    <span v-if="scopeHint" class="scope-hint muted">{{ scopeHint }}</span>
    <span v-else-if="industry || market" class="muted" style="font-size:12px">已启用服务端过滤</span>
    <div class="scope-spacer"></div>
    <el-button v-if="showReset" size="small" text @click="$emit('reset')">重置筛选</el-button>
  </div>`,
};

/* ---------- P01 总览 ---------- */
const P01 = {
  setup() {
    const globalScope = inject("globalScope");
    const loading = ref(false);
    const data = ref({
      competitors: 0, products: 0, stores: 0, ads: 0, reviews: 0,
      avg_price: 0, promo_ratio_pct: 0, avg_discount_pct: 0,
      hot_products: [], competitor_top: [], top_pain_points: [],
      topic_distribution: {}, voc_summary: {}, snapshot_stats: null, opportunities: {}, filters: {},
    });
    const scopeHint = computed(() => {
      const f = data.value.filters || {};
      const parts = [];
      if (f.industry_label || f.industry) parts.push(f.industry_label || f.industry);
      if (f.market_label || f.market) parts.push(f.market_label || f.market);
      if (!parts.length) return "全库 · 未限制行业/市场";
      return `当前口径：${parts.join(" · ")}（竞品 ${data.value.competitors} · 商品 ${data.value.products}）`;
    });
    const vocMeta = computed(() => {
      const v = data.value.voc_summary || {};
      const pos = v.sentiment?.positive || v.sentiment?.Positive || 0;
      const neg = v.sentiment?.negative || v.sentiment?.Negative || 0;
      const analyzed = v.analyzed_unique || 0;
      if (!analyzed) return "范围内暂无已分析评论";
      return `已分析 ${analyzed} 条 · 正面 ${pos} · 负面 ${neg}`;
    });
    const gotoP02 = () => window.dispatchEvent(new CustomEvent("goto-view", { detail: { view: "p02" } }));
    const fmtSnapshotDate = (iso) => {
      if (!iso) return "—";
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
      return `快照 ${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    };
    const load = async () => {
      loading.value = true;
      try {
        const d = await api.get("/api/p01/overview" + scopeQueryString(globalScope));
        data.value = d;
      } catch { /* keep previous */ }
      finally { loading.value = false; }
    };
    onMounted(load);
    watch(() => [globalScope.industry, globalScope.market], load);
    return {
      loading, data, scopeHint, vocMeta, gotoP02, fmtSnapshotDate,
    };
  },
  template: `
  <div v-loading="loading">
    <h2 class="page-title">总览</h2>
    <div class="page-sub">按顶栏「行业 → 市场」收敛指标 · {{ scopeHint }}</div>

    <div class="p01-section-label">市场覆盖</div>
    <div class="stat-grid p01-kpis">
      <div class="stat-card p01-kpi">
        <div class="label">竞品站点</div><div class="num">{{ data.competitors }}</div>
        <div class="sub">已采集 {{ data.collected_sites || 0 }} · Shopify {{ data.shopify_sites || 0 }}</div>
      </div>
      <div class="stat-card p01-kpi">
        <div class="label">店铺 / 渠道</div><div class="num">{{ data.stores }}</div>
        <div class="sub">多店铺竞品按 store 计数</div>
      </div>
      <div class="stat-card p01-kpi">
        <div class="label">商品（active）</div><div class="num">{{ data.products.toLocaleString() }}</div>
        <div class="sub" v-if="data.snapshot_stats">标价 {{ data.snapshot_stats.priced_product_count?.toLocaleString() }} · 有评 {{ data.snapshot_stats.reviewed_product_count?.toLocaleString() }}</div>
        <div class="sub" v-else>快照未生成 · 可运行统计校准</div>
      </div>
      <div class="stat-card p01-kpi">
        <div class="label">评论样本</div><div class="num">{{ (data.reviews || 0).toLocaleString() }}</div>
        <div class="sub">{{ vocMeta }}</div>
      </div>
      <div class="stat-card p01-kpi">
        <div class="label">活跃广告</div><div class="num">{{ data.ads }}</div>
        <div class="sub">按竞品关联计数</div>
      </div>
    </div>

    <div class="p01-section-label">价格与促销</div>
    <div class="stat-grid p01-kpis p01-kpis-compact">
      <div class="stat-card p01-kpi">
        <div class="label">平均价格</div><div class="num">\${{ data.avg_price }}</div>
      </div>
      <div class="stat-card p01-kpi">
        <div class="label">促销占比</div><div class="num">{{ data.promo_ratio_pct }}%</div>
      </div>
      <div class="stat-card p01-kpi">
        <div class="label">平均折扣</div><div class="num">{{ data.avg_discount_pct }}%</div>
      </div>
      <div class="stat-card p01-kpi" v-if="data.snapshot_stats">
        <div class="label">标准品类映射</div>
        <div class="num" style="font-size:20px">{{ data.snapshot_stats.mapped_category_pct }}%</div>
        <div class="sub">已映射 {{ data.snapshot_stats.mapped_category_count }} / {{ data.snapshot_stats.site_category_count }} 站类 · {{ fmtSnapshotDate(data.snapshot_stats.data_as_of) }}</div>
      </div>
    </div>

    <div class="p01-split">
      <div class="panel">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
          <h3 style="margin:0">竞品覆盖 TOP</h3>
          <el-button size="small" text type="primary" @click="gotoP02">查看全部 →</el-button>
        </div>
        <el-table :data="data.competitor_top || []" size="small" empty-text="暂无竞品 · 请先在「竞品」页添加">
          <el-table-column prop="name" label="品牌" min-width="120"/>
          <el-table-column prop="market_label" label="市场" width="100"/>
          <el-table-column prop="product_count" label="商品" width="72" align="right"/>
          <el-table-column label="占比" width="88" align="right">
            <template #default="{ row }">{{ row.share_pct }}%</template>
          </el-table-column>
          <el-table-column prop="ads_count" label="广告" width="64" align="right"/>
          <el-table-column label="平台" width="88">
            <template #default="{ row }">{{ row.is_shopify ? 'Shopify' : '其他' }}</template>
          </el-table-column>
        </el-table>
      </div>
      <div class="panel">
        <h3>高热度产品</h3>
        <p class="muted" style="margin:-4px 0 10px;font-size:12px">评论 + 快照变动 · 范围内 TOP 8</p>
        <el-table :data="data.hot_products" size="small" empty-text="暂无热品 · 需采集评论与多期快照">
          <el-table-column prop="competitor" label="品牌" width="120"/>
          <el-table-column prop="product" label="产品" show-overflow-tooltip/>
          <el-table-column prop="price" label="价格" width="88"><template #default="{row}">\${{ row.price }}</template></el-table-column>
          <el-table-column prop="review_count" label="评论" width="72" align="right"/>
        </el-table>
      </div>
    </div>

    <div class="panel">
      <h3>主要痛点（VOC 主题分布）</h3>
      <p class="muted" style="margin:-4px 0 10px;font-size:12px">{{ vocMeta }} · 汇总当前筛选范围内全部竞品</p>
      <template v-if="Object.keys(data.topic_distribution || {}).length">
        <div v-for="(v,k) in data.topic_distribution" :key="k" style="margin:8px 0">
          <div style="display:flex;justify-content:space-between"><span>{{ k || '其他' }}</span><span>{{ v }}%</span></div>
          <el-progress :percentage="Math.min(100, v)" :show-text="false" color="#00e5ff"/>
        </div>
      </template>
      <div v-else class="muted">暂无已打标评论 · 可在「VOC 中心」批量分析。</div>
      <div style="margin-top:10px">
        <template v-if="data.top_pain_points && data.top_pain_points.length">
          <el-tag v-for="p in data.top_pain_points" :key="p.pain" effect="dark" style="margin:2px">{{ p.pain }} <span v-if="p.count" class="muted">({{ p.count }})</span></el-tag>
        </template>
      </div>
    </div>
    <div class="panel"><h3>市场机会速览</h3>
      <div class="muted" style="white-space:pre-wrap;line-height:1.6">{{ data.opportunities?.whitespace || '请先在「AI 市场报告」生成报告。' }}</div>
    </div>
  </div>`,
};

/* ---------- P02 竞品 ---------- */
const P02 = {
  setup() {
    const rows = ref([]);
    const loading = ref(false);
    const form = reactive({ name: "", domain: "", industry: "" });
    const globalScope = inject("globalScope");
    const fPlatform = ref("");
    const fCrawl = ref("");
    const keyword = ref("");
    const selectedId = ref(null);
    const tab = ref("overview");
    const detail = ref(null);
    const detailLoading = ref(false);
    const addVisible = ref(false);
    const industries = ref([]);
    const markets = ref([]);

    const crawlStatus = (r) => (r.product_count > 0 || r.last_crawl_at ? "collected" : (r.is_shopify ? "pending" : "unsupported"));
    const filtered = computed(() => rows.value.filter((r) => {
      if (fPlatform.value && (r.platform || "unknown") !== fPlatform.value) return false;
      if (fCrawl.value && crawlStatus(r) !== fCrawl.value) return false;
      const kw = keyword.value.trim().toLowerCase();
      if (kw) {
        const hay = `${r.name || ""} ${r.domain || ""} ${r.industry || ""}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    }));
    const groups = computed(() => {
      const map = new Map();
      for (const r of filtered.value) {
        const label = r.market_label || "未标注市场";
        if (!map.has(label)) map.set(label, []);
        map.get(label).push(r);
      }
      const order = ["美国", "英国 / 欧洲", "欧洲"];
      return [...map.entries()]
        .sort((a, b) => {
          const ia = order.indexOf(a[0]);
          const ib = order.indexOf(b[0]);
          return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib) || a[0].localeCompare(b[0]);
        })
        .map(([label, items]) => ({ label, items: items.slice().sort((x, y) => (y.product_count || 0) - (x.product_count || 0)) }));
    });
    const kpis = computed(() => {
      const list = filtered.value;
      const byPlatform = {};
      list.forEach((r) => {
        const k = r.platform_label || "unknown";
        byPlatform[k] = (byPlatform[k] || 0) + 1;
      });
      const known = list.filter((r) => (r.platform || "unknown") !== "unknown").length;
      const withCrawl = list.filter((r) => r.last_crawl_at);
      const avgDays = withCrawl.length
        ? withCrawl.reduce((s, r) => s + (Date.now() - new Date(r.last_crawl_at).getTime()) / 86400000, 0) / withCrawl.length
        : null;
      return {
        total: list.length,
        collected: list.filter((r) => crawlStatus(r) === "collected").length,
        pending: list.filter((r) => crawlStatus(r) === "pending").length,
        platformText: Object.entries(byPlatform).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k} ${v}`).join(" · ") || "暂无",
        platformCoverage: list.length ? Math.round((known / list.length) * 100) : 0,
        products: list.reduce((s, r) => s + (r.product_count || 0), 0),
        ads: list.reduce((s, r) => s + (r.ads_count || 0), 0),
        avgDays: avgDays === null ? null : Math.round(avgDays * 10) / 10,
      };
    });
    const platformClass = (r) => {
      const p = ((r && r.platform) || "unknown").toLowerCase();
      if (p === "shopify") return "shopify";
      return p === "unknown" ? "unknown" : "other";
    };
    const fmtPrice = (v) => (v === null || v === undefined ? "暂无数据" : `$${Number(v).toLocaleString()}`);
    const fmtDate = (iso) => {
      if (!iso) return "—";
      const d = new Date(iso);
      const p = (n) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
    };
    const alertOf = (r) => {
      if (r.last_crawl_at) {
        const days = Math.floor((Date.now() - new Date(r.last_crawl_at).getTime()) / 86400000);
        if (days >= 7) return `${days} 天未更新`;
      }
      if (!r.price_range) return "价格区间未获取";
      if ((r.product_count || 0) < 5 && (r.review_count || 0) > 0) return "评论为主 · 商品数偏低";
      return "";
    };
    const select = (id) => {
      selectedId.value = id;
      detailLoading.value = true;
      detail.value = null;
      api.get(`/api/p02/competitors/${id}/detail`)
        .then((d) => (detail.value = d))
        .catch(() => ElMessage.error("详情加载失败"))
        .finally(() => (detailLoading.value = false));
    };
    const reloadDetail = () => { if (selectedId.value) select(selectedId.value); };
    const catRows = computed(() => ((detail.value && detail.value.categories) || []).slice(0, 20));
    const resetFilters = () => {
      fPlatform.value = ""; fCrawl.value = ""; keyword.value = "";
    };
    const gotoView = (v) => window.dispatchEvent(new CustomEvent("goto-view", { detail: { view: v } }));

    const load = () => {
      loading.value = true;
      api.get("/api/p02/competitors" + scopeQueryString(globalScope))
        .then((d) => {
          rows.value = Array.isArray(d) ? d : [];
          if (!rows.value.some((r) => r.id === selectedId.value)) {
            const first = filtered.value[0];
            if (first) select(first.id);
            else { selectedId.value = null; detail.value = null; }
          }
        })
        .finally(() => (loading.value = false));
    };

    // 分类映射：手动创建（待审核）+ 批量批准高置信
    const mapDialog = reactive({ visible: false, category: null, industries: [], categories: [], industryId: null, categoryId: null, saving: false });
    const openMap = async (row) => {
      Object.assign(mapDialog, { visible: true, category: row, industries: [], categories: [], industryId: null, categoryId: null, saving: false });
      try {
        const d = await api.get("/api/v1/industries");
        mapDialog.industries = (Array.isArray(d) ? d : d.items || []).filter((i) => i.status === "active");
      } catch { ElMessage.error("行业库加载失败"); }
    };
    const loadIndCats = async (industryId) => {
      mapDialog.categoryId = null;
      mapDialog.categories = [];
      if (!industryId) return;
      try {
        const tree = await api.get(`/api/v1/industries/${industryId}/categories`);
        const flat = [];
        const walk = (nodes, depth) => (nodes || []).forEach((n) => {
          flat.push({ id: n.id, name: `${"　".repeat(depth)}${n.name}`, code: n.code });
          walk(n.children, depth + 1);
        });
        walk(tree, 0);
        mapDialog.categories = flat;
      } catch { ElMessage.error("标准品类加载失败"); }
    };
    const saveMap = async () => {
      if (!mapDialog.category || !mapDialog.categoryId) return;
      mapDialog.saving = true;
      try {
        await api.post("/api/v1/category-mappings", {
          website_category_id: mapDialog.category.category_id,
          industry_category_id: mapDialog.categoryId,
          mapping_type: "manual",
          confidence: 1.0,
        });
        ElMessage.success("已创建映射（待审核）");
        mapDialog.visible = false;
        reloadDetail();
      } catch (e) {
        ElMessage.error(e === 409 ? "该分类已存在映射" : "创建映射失败");
      } finally { mapDialog.saving = false; }
    };
    const autoApprove = async () => {
      try {
        const r = await api.post("/api/v1/category-mappings/auto-approve", {});
        ElMessage.success(`已自动批准 ${r.approved || 0} 条高置信映射`);
        reloadDetail();
      } catch { ElMessage.error("批量处理失败"); }
    };
    const add = async () => {
      if (!form.domain) return;
      await api.post("/api/competitors", form);
      ElMessage.success("已添加竞品");
      form.name = ""; form.domain = ""; form.industry = "";
      addVisible.value = false;
      load();
    };
    const crawling = reactive({}); // 正在采集的行：{ [id]: true }
    const crawl = async (id, withReviews = false) => {
      if (crawling[id]) return;
      crawling[id] = true;
      const qs = withReviews ? "?fetch_reviews=true&review_max_pages=15" : "";
      ElMessage.info(withReviews ? "已开始全店+评论采集，耗时较长，请勿重复点击…" : "已开始采集，非 Shopify 站点按分类页 / 站点地图抓取，请勿重复点击…");
      try {
        const resp = await fetch(`/api/competitors/${id}/crawl${qs}`, { method: "POST" });
        if (!resp.ok) {
          let detail = "";
          try { const j = await resp.json(); detail = (j && (j.detail || j.error)) || ""; } catch {}
          throw new Error(detail || `请求失败（HTTP ${resp.status}）`);
        }
        const r = await resp.json();
        const results = (r && r.results) || {};
        let upserted = 0, failed = 0;
        const hints = [];
        Object.values(results).forEach((v) => {
          if (!v || typeof v !== "object") return;
          upserted += v.upserted || 0;
          failed += v.failed || 0;
          if (v.hint) hints.push(v.hint);
        });
        const text = [`写入/更新 ${upserted} 个商品`];
        if (failed) text.push(`失败 ${failed} 个`);
        if (hints.length) text.push(hints[0]);
        (failed ? ElMessage.warning : ElMessage.success)(`采集完成：${text.join(" · ")}`);
        load();
      } catch (e) {
        ElMessage.error(`采集失败：${(e && e.message) || e}`);
      } finally {
        crawling[id] = false;
      }
    };
    const discover = async () => {
      const market = window.prompt("市场关键词（如 laser engraver），可留空：") || "";
      await api.post("/api/competitors/discover", { market, seeds: [] }).then((d) => { ElMessage.success(`发现 ${d.found.length} 个竞品`); });
      load();
    };
    const connectors = ref([]);
    const connectorsLoading = ref(false);
    const connectorsUpdated = ref("");
    const syncingPlatform = ref("");
    const syncResult = reactive({ visible: false, platform: "", label: "", stores: 0, upserted: 0, failed: 0, hint: "", results: [] });

    const loadConnectors = () => {
      connectorsLoading.value = true;
      return api.get("/api/connectors").then((d) => {
        connectors.value = d.connectors;
        connectorsUpdated.value = new Date().toLocaleTimeString();
      }).catch(() => ElMessage.error("连接器状态加载失败，请检查服务是否运行")).finally(() => {
        connectorsLoading.value = false;
      });
    };

    const syncAll = async (row) => {
      if (syncingPlatform.value) return;
      try {
        await ElMessageBox.confirm(
          `将同步「${row.label}」平台下全部店铺，采集期间请勿关闭页面。是否继续？`,
          "同步确认", { type: "warning", confirmButtonText: "开始同步", cancelButtonText: "取消" },
        );
      } catch { return; }
      syncingPlatform.value = row.platform;
      try {
        const r = await api.post(`/api/connectors/${row.platform}/sync-all`, { max_products: 0 });
        Object.assign(syncResult, {
          visible: true, platform: r.platform, label: row.label,
          stores: r.stores, upserted: r.upserted, failed: r.failed, hint: r.hint || "", results: r.results || [],
        });
        const failedTip = r.failed ? `，失败 ${r.failed}` : "";
        (r.ok ? ElMessage.success : ElMessage.warning)(
          `${row.label}：${r.stores} 家店铺，写入/更新 ${r.upserted} 个商品${failedTip}`,
        );
        await Promise.all([load(), loadConnectors()]);
      } catch (e) {
        const hint = e === 400 ? "连接器未启用或暂无可用数据，请先在 .env 开启并准备快照"
          : e === 404 ? "店铺不存在" : "同步失败，请查看服务端日志";
        ElMessage.error(`${row.label}：${hint}`);
      } finally {
        syncingPlatform.value = "";
      }
    };

    const credFields = {
      amazon: [
        { key: "CONNECTOR_AMAZON_ENABLED", label: "启用连接器", type: "switch" },
        { key: "AMAZON_PAAPI_ACCESS_KEY", label: "Access Key", secret: true },
        { key: "AMAZON_PAAPI_SECRET_KEY", label: "Secret Key", secret: true },
        { key: "AMAZON_PARTNER_TAG", label: "Partner Tag" },
        { key: "AMAZON_PAAPI_HOST", label: "API Host", placeholder: "webservices.amazon.com" },
        { key: "AMAZON_PAAPI_REGION", label: "Region", placeholder: "us-east-1" },
      ],
      ebay: [
        { key: "CONNECTOR_EBAY_ENABLED", label: "启用连接器", type: "switch" },
        { key: "EBAY_CLIENT_ID", label: "Client ID", secret: true },
        { key: "EBAY_CLIENT_SECRET", label: "Client Secret", secret: true },
        { key: "EBAY_MARKETPLACE_ID", label: "Marketplace ID", placeholder: "EBAY_US" },
      ],
      walmart: [
        { key: "CONNECTOR_WALMART_ENABLED", label: "启用连接器", type: "switch" },
        { key: "WALMART_CONSUMER_ID", label: "Consumer ID", secret: true },
        { key: "WALMART_PRIVATE_KEY", label: "Private Key", secret: true },
      ],
    };
    const credDialog = reactive({
      visible: false, platform: "", label: "", fields: [], values: {}, hints: {}, saving: false,
    });

    const openCred = async (row) => {
      const fields = credFields[row.platform] || [];
      if (!fields.length) return;
      try {
        const env = await api.get("/api/p07/platform/env");
        const values = {};
        const hints = {};
        for (const f of fields) {
          hints[f.key] = (env.fields[f.key] || {}).hint || f.placeholder || "";
          values[f.key] = f.type === "switch" ? !!row.enabled : "";
        }
        Object.assign(credDialog, {
          visible: true, platform: row.platform, label: row.label, fields, values, hints, saving: false,
        });
      } catch { ElMessage.error("读取凭证状态失败"); }
    };

    const saveCred = async () => {
      if (!credDialog.platform || credDialog.saving) return;
      const updates = {};
      for (const f of credDialog.fields) {
        if (f.type === "switch") updates[f.key] = credDialog.values[f.key] ? "true" : "false";
        else {
          const v = (credDialog.values[f.key] || "").trim();
          if (v) updates[f.key] = v;
        }
      }
      credDialog.saving = true;
      try {
        const r = await api.post("/api/p07/platform/env", { updates });
        ElMessage.success(`已保存 ${r.applied.length} 项配置，已热加载`);
        credDialog.visible = false;
        await loadConnectors();
      } catch { ElMessage.error("保存失败，请查看服务端日志"); }
      finally { credDialog.saving = false; }
    };

    const statusType = (s) => ({ live: 'success', offline: 'warning', disabled: 'info', needs_credentials: 'danger', feed_missing: 'warning' }[s] || 'info');
    const statusText = (s) => ({ live: '在线可用', offline: '离线快照', disabled: '已关闭', needs_credentials: '缺凭证', feed_missing: '缺快照' }[s] || s);
    const quality = ref({ totals: {}, platforms: [] });
    const qualityLoading = ref(false);
    const qualityVisible = ref(false);
    const loadQuality = async () => {
      qualityVisible.value = true;
      qualityLoading.value = true;
      try { quality.value = await api.get("/api/connectors/quality"); }
      catch { ElMessage.error("数据质量加载失败"); }
      finally { qualityLoading.value = false; }
    };
    onMounted(() => {
      load();
      loadConnectors();
      api.get("/api/v1/industries")
        .then((d) => (industries.value = (Array.isArray(d) ? d : d.items || []).filter((i) => i.status === "active")))
        .catch(() => {});
      api.get("/api/v1/markets?status=active")
        .then((d) => (markets.value = Array.isArray(d) ? d : d.items || []))
        .catch(() => {});
    });
    watch(() => [globalScope.industry, globalScope.market], load);
    return {
      rows, loading, form, add, crawl, crawling, discover, connectors, connectorsLoading, connectorsUpdated,
      syncingPlatform, syncResult, loadConnectors, syncAll, statusType, statusText,
      credDialog, openCred, saveCred, quality, qualityLoading, qualityVisible, loadQuality,
      fPlatform, fCrawl, keyword, filtered, groups, kpis, industries, markets,
      selectedId, select, detail, detailLoading, tab, reloadDetail, resetFilters, gotoView, catRows,
      platformClass, fmtPrice, fmtDate, alertOf, addVisible,
      mapDialog, openMap, loadIndCat: loadIndCats, saveMap, autoApprove,
    };
  },
  template: `
  <div>
    <h2 class="page-title">竞品</h2>
    <div class="page-sub">从「行业 → 市场 → 竞品」逐层收敛 · 左侧选择竞品，右侧查看数据资产与采集健康度</div>

    <div class="scope-bar p02-scopebar">
      <span class="scope-label">站点筛选</span>
      <el-select v-model="fPlatform" placeholder="全部平台" clearable size="small" style="width:130px">
        <el-option label="Shopify" value="shopify"/>
        <el-option label="未知 / 待确认" value="unknown"/>
      </el-select>
      <el-select v-model="fCrawl" placeholder="全部采集状态" clearable size="small" style="width:150px">
        <el-option label="已采集" value="collected"/>
        <el-option label="待采集" value="pending"/>
        <el-option label="非 Shopify" value="unsupported"/>
      </el-select>
      <el-input v-model="keyword" placeholder="搜索品牌 / 域名" size="small" clearable style="width:180px"/>
      <el-button size="small" text @click="resetFilters">重置筛选</el-button>
      <div class="scope-spacer"></div>
      <el-button size="small" type="primary" @click="addVisible = true">＋ 添加竞品</el-button>
      <el-button size="small" @click="discover">自动发现</el-button>
    </div>

    <div class="stat-grid p02-kpis">
      <div class="stat-card p02-kpi">
        <div class="label">竞品总数</div><div class="num">{{ kpis.total }}</div>
        <div class="sub">已采集 {{ kpis.collected }} · 待采集 {{ kpis.pending }}</div>
      </div>
      <div class="stat-card p02-kpi">
        <div class="label">平台分布</div><div class="num" style="font-size:18px">{{ kpis.platformText }}</div>
        <div class="sub">平台识别覆盖率 {{ kpis.platformCoverage }}%</div>
      </div>
      <div class="stat-card p02-kpi">
        <div class="label">覆盖商品总量</div><div class="num">{{ kpis.products.toLocaleString() }}</div>
        <div class="sub">仅统计 status=active</div>
      </div>
      <div class="stat-card p02-kpi">
        <div class="label">广告素材</div><div class="num">{{ kpis.ads }}</div>
        <div class="sub">按竞品关联广告计数</div>
      </div>
      <div class="stat-card p02-kpi">
        <div class="label">平均更新时效</div>
        <div class="num">{{ kpis.avgDays === null ? '暂无数据' : kpis.avgDays + ' 天' }}</div>
        <div class="sub">已采集站点最近一次同步距今</div>
      </div>
    </div>

    <div class="p02-split">
      <div class="panel p02-list" v-loading="loading">
        <div class="p02-list-head">竞品列表 <span class="muted">{{ filtered.length }} 个站点</span></div>
        <div class="p02-groups">
          <template v-for="g in groups" :key="g.label">
            <div class="p02-group">{{ g.label }}<span>{{ g.items.length }}</span></div>
            <div v-for="r in g.items" :key="r.id" class="site-item" :class="{ sel: r.id === selectedId }" @click="select(r.id)">
              <div class="t">
                <b>{{ r.domain || r.name }}</b>
                <span class="tag" :class="platformClass(r)">{{ r.platform_label }}</span>
                <span class="tag live" v-if="r.product_count > 0">live</span>
              </div>
              <div class="m">{{ r.product_count }} 商品 · {{ r.category_count }} 分类 · {{ r.last_crawl_at ? '同步于 ' + fmtDate(r.last_crawl_at) : '未采集' }}</div>
              <div class="m" v-if="alertOf(r)"><span class="tag warn">{{ alertOf(r) }}</span></div>
            </div>
          </template>
          <div v-if="!filtered.length" class="muted" style="padding:12px 4px">暂无匹配竞品，可调整筛选或添加竞品。</div>
        </div>
      </div>

      <div class="panel p02-detail" v-loading="detailLoading">
        <template v-if="detail">
          <div class="detail-head">
            <div style="min-width:0">
              <h3>{{ detail.site.domain || detail.site.name }}</h3>
              <div class="detail-meta">
                <span class="tag" :class="platformClass(detail.site)">{{ detail.site.platform_label }}</span>
                <span class="tag live" v-if="detail.site.stores">live</span>
                <span class="muted">{{ detail.site.market_label }} · {{ detail.site.industry || '行业未标注' }} · {{ detail.site.last_crawl_at ? '最近采集 ' + fmtDate(detail.site.last_crawl_at) : '尚未采集' }} · {{ detail.site.stores }} 个店铺</span>
              </div>
            </div>
            <div class="detail-actions">
              <el-button size="small" type="primary" :loading="crawling[detail.site.id]" @click="crawl(detail.site.id)">采集全店</el-button>
              <el-link :href="detail.site.homepage_url" target="_blank" type="info">官网 ↗</el-link>
            </div>
          </div>

          <div class="tabs">
            <button :class="{ on: tab === 'overview' }" @click="tab = 'overview'">站点概览</button>
            <button :class="{ on: tab === 'cat' }" @click="tab = 'cat'">分类结构
              <span class="tab-badge">覆盖 {{ detail.coverage.coverage_pct }}%</span>
            </button>
            <button :class="{ on: tab === 'price' }" @click="tab = 'price'">商品与价格带</button>
            <button :class="{ on: tab === 'ads' }" @click="tab = 'ads'">广告概览</button>
            <button :class="{ on: tab === 'crawl' }" @click="tab = 'crawl'">采集质量</button>
          </div>

          <div class="tabpane on" v-if="tab === 'overview'">
            <div class="p02-mini-grid">
              <div class="p02-mini"><div class="label">公开商品规模</div><div class="v">{{ detail.overview.products.toLocaleString() }}</div></div>
              <div class="p02-mini"><div class="label">价格区间</div><div class="v" style="font-size:15px">{{ detail.overview.price_min === null ? '暂无数据' : fmtPrice(detail.overview.price_min) + ' – ' + fmtPrice(detail.overview.price_max) }}</div></div>
              <div class="p02-mini"><div class="label">广告素材</div><div class="v">{{ detail.overview.ads }}</div></div>
              <div class="p02-mini"><div class="label">评论样本</div><div class="v">{{ detail.overview.reviews.toLocaleString() }}<span class="sub" v-if="detail.overview.rating_avg"> · {{ detail.overview.rating_avg }}★</span></div></div>
            </div>
            <dual-axis-chart v-if="detail.main_categories && detail.main_categories.length"
              :items="detail.main_categories.map(c => ({ label: c.name, bar: c.products, line: c.price_avg }))"
              bar-label="商品数" line-label="均价" :height="230"/>
            <table class="mini-table">
              <thead><tr><th>主要品类</th><th class="num">商品数</th><th class="num">占比</th><th class="num">均价</th></tr></thead>
              <tbody>
                <tr v-for="c in detail.main_categories" :key="c.name">
                  <td>{{ c.name }}<span class="muted" v-if="c.mapped_name"> → {{ c.mapped_name }}</span></td>
                  <td class="num">{{ c.products }}</td>
                  <td class="num">{{ c.share }}%</td>
                  <td class="num">{{ c.price_avg === null ? '暂无数据' : fmtPrice(c.price_avg) }}</td>
                </tr>
                <tr v-if="!detail.main_categories.length"><td colspan="4" class="muted">暂无分类数据</td></tr>
              </tbody>
            </table>
            <div class="note">未获取字段统一显示「暂无数据」，不使用 0 代替。</div>
          </div>

          <div class="tabpane on" v-if="tab === 'cat'">
            <div class="p02-cat-summary">
              <span>商品 <b>{{ detail.coverage.products }}</b></span>
              <span>分类 <b>{{ detail.coverage.categories }}</b></span>
              <span>标准品类覆盖 <b>{{ detail.coverage.coverage_pct }}%</b></span>
              <span>未映射商品 <b>{{ detail.coverage.unmapped_products }}</b></span>
            </div>
            <table class="mini-table">
              <thead><tr><th>网站原始分类</th><th class="num">已入库商品</th><th>占比</th><th class="num">均价</th><th>标准品类映射</th><th>操作</th></tr></thead>
              <tbody>
                <tr v-for="c in catRows" :key="c.name">
                  <td>{{ c.name }}</td>
                  <td class="num">{{ c.products }}</td>
                  <td style="min-width:110px">
                    <div class="bar-row"><div class="bar" :style="{ width: Math.min(100, c.share) + '%' }"></div><span class="pct">{{ c.share }}%</span></div>
                  </td>
                  <td class="num">{{ c.price_avg === null ? '暂无数据' : fmtPrice(c.price_avg) }}</td>
                  <td>
                    <span v-if="c.mapped_name" class="tag pos">{{ c.mapped_name }} ✓</span>
                    <span v-else class="tag hollow">待映射</span>
                  </td>
                  <td>
                    <el-button size="small" text type="primary" @click="gotoView('p03')">看商品</el-button>
                    <el-button v-if="!c.mapped_name && c.category_id" size="small" text @click="openMap(c)">映射</el-button>
                  </td>
                </tr>
                <tr v-if="!detail.categories.length"><td colspan="6" class="muted">暂无分类数据，请先采集该站点。</td></tr>
                <tr v-if="detail.coverage.unmapped_products > 0">
                  <td colspan="2"><b>未映射桶（合并显示）</b></td>
                  <td colspan="3" class="muted">共 {{ detail.coverage.unmapped_products }} 个商品未归入标准品类，建议优先扩充同义词库后批量重跑映射。</td>
                  <td><el-button size="small" text type="warning" @click="autoApprove">批量处理</el-button></td>
                </tr>
              </tbody>
            </table>
            <div class="note">映射来源：category_mappings（approved / auto_approved）。未通过审核的映射不计入覆盖率。当前仅展示商品数前 20 个分类，共 {{ detail.categories.length }} 个。</div>
          </div>

          <div class="tabpane on" v-if="tab === 'price'">
            <bar-chart v-if="detail.price_bands && detail.price_bands.length" :items="detail.price_bands" :height="240"/>
            <div class="p02-band" v-for="b in detail.price_bands" :key="b.key" style="margin-top:4px">
              <span class="band-label">{{ b.label }}</span>
              <div class="bar-row"><div class="bar" :style="{ width: Math.min(100, b.share) + '%' }"></div><span class="pct">{{ b.count }} · {{ b.share }}%</span></div>
            </div>
            <div v-if="!detail.price_bands.length" class="muted">暂无已标价商品。</div>
            <div class="note">价格带按已入库商品价格分桶，共 {{ detail.priced_products }} 个已标价商品。</div>
            <el-button size="small" type="primary" text @click="gotoView('p03')">进入商品分析工作台（P03）→</el-button>
          </div>

          <div class="tabpane on" v-if="tab === 'ads'">
            <div class="p02-mini-grid">
              <div class="p02-mini"><div class="label">素材数</div><div class="v">{{ detail.ads.total }}</div></div>
              <div class="p02-mini"><div class="label">活跃占比</div><div class="v">{{ detail.ads.active_pct === null ? '暂无数据' : detail.ads.active_pct + '%' }}</div></div>
              <div class="p02-mini"><div class="label">投放地区</div><div class="v" style="font-size:15px">{{ detail.ads.countries.length ? detail.ads.countries.join(' · ') : '暂无数据' }}</div></div>
              <div class="p02-mini"><div class="label">平均持久度</div><div class="v">{{ detail.ads.avg_persistence_days === null ? '暂无数据' : detail.ads.avg_persistence_days + ' 天' }}</div></div>
            </div>
            <el-button size="small" type="primary" text @click="gotoView('p04')">查看素材明细 →</el-button>
          </div>

          <div class="tabpane on" v-if="tab === 'crawl'">
    <div class="panel">
      <div style="display:flex;align-items:center;justify-content:space-between">
        <h3 style="margin:0">数据源连接器（Phase 5–8 · 平台独立采集频率）</h3>
        <div style="display:flex;align-items:center;gap:8px">
          <span class="muted" v-if="connectorsUpdated">更新于 {{ connectorsUpdated }}</span>
          <el-button size="small" :loading="connectorsLoading" @click="loadConnectors">刷新状态</el-button>
          <el-button size="small" plain @click="loadQuality">数据质量</el-button>
        </div>
      </div>
      <el-table :data="connectors" v-loading="connectorsLoading" size="small" style="margin-top:10px">
        <el-table-column label="平台" width="110"><template #default="{row}">{{ row.label }}</template></el-table-column>
        <el-table-column label="状态" width="130"><template #default="{row}">
          <el-tag size="small" :type="statusType(row.status)">{{ statusText(row.status) }}</el-tag>
        </template></el-table-column>
        <el-table-column label="采集频率" width="110"><template #default="{row}">
          <span v-if="row.crawl_interval_minutes">{{ row.crawl_interval_minutes }} 分钟</span>
          <span v-else class="muted">未排程</span>
        </template></el-table-column>
        <el-table-column label="在线通道" width="100"><template #default="{row}">{{ row.live_supported ? '支持' : '—' }}</template></el-table-column>
        <el-table-column label="凭证" width="90"><template #default="{row}">{{ row.requires_credentials ? (row.credentials_configured ? '已配置' : '缺失') : '不需要' }}</template></el-table-column>
        <el-table-column prop="note" label="说明" min-width="260"><template #default="{row}"><span class="muted">{{ row.note }}</span></template></el-table-column>
        <el-table-column label="操作" width="230"><template #default="{row}">
          <el-button v-if="row.requires_credentials" size="small" text @click="openCred(row)">配置</el-button>
          <el-button size="small" type="primary" text
            :disabled="!row.enabled || !!syncingPlatform"
            :loading="syncingPlatform === row.platform"
            @click="syncAll(row)">同步全部店铺</el-button>
        </template></el-table-column>
      </el-table>
      <div class="muted" style="margin-top:8px">
        状态：live 在线可用 / offline 离线快照 / needs_credentials 缺凭证 / feed_missing 缺快照 / disabled 已关闭。
        采集频率由 CRAWL_SCHEDULE_&lt;PLATFORM&gt;_MINUTES 控制，关闭的平台不会被调度。
        Amazon / eBay / Walmart 可点「配置」录入凭证与开关，保存后立即热加载。
      </div>
    </div>
          </div>
        </template>
        <div v-else class="muted" style="padding:24px 4px">请选择左侧竞品查看详情，或先采集该站点。</div>
      </div>
    </div>

    <el-dialog v-model="addVisible" title="添加竞品" width="460px">
      <el-form label-width="70px">
        <el-form-item label="名称"><el-input v-model="form.name" placeholder="xTool"/></el-form-item>
        <el-form-item label="域名"><el-input v-model="form.domain" placeholder="xtool.com"/></el-form-item>
        <el-form-item label="行业"><el-input v-model="form.industry" placeholder="激光雕刻机"/></el-form-item>
      </el-form>
      <div class="muted">添加后可点「自动发现」批量补充候选竞品；采集请用右侧详情的「采集全店」。</div>
      <template #footer>
        <el-button @click="addVisible = false">取消</el-button>
        <el-button type="primary" @click="add">添加</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="mapDialog.visible" title="分类映射" width="480px">
      <div class="muted" style="margin-bottom:10px">
        网站原始分类：<b>{{ mapDialog.category && mapDialog.category.name }}</b>
        （{{ mapDialog.category && mapDialog.category.products }} 个商品）
      </div>
      <el-form label-width="90px">
        <el-form-item label="行业">
          <el-select v-model="mapDialog.industryId" placeholder="选择行业" style="width:100%" @change="loadIndCat">
            <el-option v-for="i in mapDialog.industries" :key="i.id" :label="i.name" :value="i.id"/>
          </el-select>
        </el-form-item>
        <el-form-item label="标准品类">
          <el-select v-model="mapDialog.categoryId" placeholder="先选择行业" filterable style="width:100%">
            <el-option v-for="c in mapDialog.categories" :key="c.id" :label="c.name" :value="c.id"/>
          </el-select>
        </el-form-item>
      </el-form>
      <div class="muted">创建的映射为 pending 状态，需在审核流程中批准后才计入覆盖率。</div>
      <template #footer>
        <el-button @click="mapDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="mapDialog.saving" @click="saveMap">创建映射</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="qualityVisible" title="数据质量监控" size="60%">
      <div class="muted" style="margin-bottom:10px">
        商品 {{ quality.totals.products || 0 }} · 缺价格 {{ quality.totals.missing_price || 0 }} ·
        缺关联键 {{ quality.totals.missing_cross_platform_key || 0 }} · 陈旧平台 {{ (quality.totals.stale_platforms || []).join('、') || '无' }}
      </div>
      <el-table :data="quality.platforms" v-loading="qualityLoading" size="small">
        <el-table-column prop="platform" label="平台" width="100"/>
        <el-table-column prop="products" label="商品" width="70"/>
        <el-table-column prop="missing_price" label="缺价格" width="80"/>
        <el-table-column prop="missing_title" label="缺标题" width="80"/>
        <el-table-column prop="missing_cross_platform_key" label="缺关联键" width="90"/>
        <el-table-column prop="quality_score" label="质量分" width="90"/>
        <el-table-column label="最近采集" width="170"><template #default="{row}">
          <span class="muted">{{ row.last_crawl_at ? new Date(row.last_crawl_at).toLocaleString() : '未采集' }}</span>
        </template></el-table-column>
        <el-table-column label="提示" min-width="180"><template #default="{row}">
          <el-tag v-for="a in row.alerts" :key="a" size="small" type="warning" style="margin:2px">{{ a }}</el-tag>
        </template></el-table-column>
      </el-table>
    </el-drawer>

    <el-dialog v-model="syncResult.visible" :title="syncResult.label + ' 同步结果'" width="680px">
      <div style="display:flex;gap:24px;margin-bottom:12px">
        <span>店铺 <b>{{ syncResult.stores }}</b></span>
        <span>成功 <b>{{ syncResult.results.filter(r => r.ok).length }}</b></span>
        <span>失败 <b>{{ syncResult.failed }}</b></span>
        <span>写入/更新 <b>{{ syncResult.upserted }}</b> 个商品</span>
      </div>
      <el-table :data="syncResult.results" size="small" max-height="340">
        <el-table-column prop="store_id" label="店铺 ID" width="80"/>
        <el-table-column prop="url" label="地址" min-width="220"/>
        <el-table-column label="结果" width="90"><template #default="{row}">
          <el-tag size="small" :type="row.ok ? 'success' : 'danger'">{{ row.ok ? '成功' : '失败' }}</el-tag>
        </template></el-table-column>
        <el-table-column prop="upserted" label="商品数" width="90"/>
        <el-table-column label="原因" min-width="160"><template #default="{row}">
          <span class="muted">{{ row.error || row.hint || '—' }}</span>
        </template></el-table-column>
      </el-table>
      <div v-if="syncResult.hint" class="muted" style="margin-top:10px">提示：{{ syncResult.hint }}</div>
      <template #footer><el-button @click="syncResult.visible = false">关闭</el-button></template>
    </el-dialog>

    <el-dialog v-model="credDialog.visible" :title="credDialog.label + ' 连接器配置'" width="520px">
      <el-form label-width="140px">
        <el-form-item v-for="f in credDialog.fields" :key="f.key" :label="f.label">
          <el-switch v-if="f.type === 'switch'" v-model="credDialog.values[f.key]"/>
          <el-input v-else v-model="credDialog.values[f.key]" :type="f.secret ? 'password' : 'text'" show-password
            :placeholder="credDialog.hints[f.key] || '未配置，粘贴后保存'"/>
        </el-form-item>
      </el-form>
      <div class="muted">密钥写入 llmlocal/.env 并热加载；留空表示不修改已有值。表单只显示掩码，不会回传明文。</div>
      <template #footer>
        <el-button @click="credDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="credDialog.saving" @click="saveCred">保存并热加载</el-button>
      </template>
    </el-dialog>
  </div>`,
};

/* ---------- P03 商品 ---------- */
const P03 = {
  setup() {
    const rows = ref([]);
    const loading = ref(false);
    const sites = ref([]);
    const siteLoading = ref(false);
    const selectedSiteId = ref(null);
    const siteCatalog = ref(null);
    const siteCatalogLoading = ref(false);
    const detailTab = ref("categories");
    const siteProducts = ref([]);
    const siteProductsLoading = ref(false);
    const siteCategory = ref("");
    /* 顶部筛选：行业 / 市场 / 站点类型 / 采集状态 */
    const fIndustry = ref("");
    const fMarket = ref("");
    const fPlatform = ref("");
    const fStatus = ref("");
    /* 跨站行情筛选 */
    const mCategory = ref("");
    const mPrice = ref("");
    const mSort = ref("recent");
    const industryOptions = computed(() => [...new Set(sites.value.map((s) => s.industry).filter(Boolean))]);
    const marketOptions = computed(() => [...new Set(sites.value.map((s) => s.market_label).filter(Boolean))]);
    const statusTag = (s) => ({ collected: "success", pending: "warning", unsupported: "info" }[s] || "info");
    const filteredSites = computed(() => sites.value.filter((s) => {
      if (fIndustry.value && s.industry !== fIndustry.value) return false;
      if (fMarket.value && s.market_label !== fMarket.value) return false;
      if (fPlatform.value && s.site_type !== fPlatform.value) return false;
      if (fStatus.value && s.status_label !== fStatus.value) return false;
      return true;
    }));
    const kpi = computed(() => {
      const list = filteredSites.value;
      const collected = list.filter((s) => s.status === "collected").length;
      return {
        sites: list.length,
        categories: list.reduce((n, s) => n + (s.categories || 0), 0),
        products: list.reduce((n, s) => n + (s.products || 0), 0),
        collected,
        coverage: list.length ? Math.round((collected / list.length) * 1000) / 10 : 0,
      };
    });
    const resetFilters = () => {
      fIndustry.value = "";
      fMarket.value = "";
      fPlatform.value = "";
      fStatus.value = "";
    };
    const gotoCompetitors = () => window.dispatchEvent(new CustomEvent("goto-view", { detail: { view: "p02" } }));
    const loadAllProducts = () => {
      loading.value = true;
      api.get("/api/p03/products")
        .then((d) => (rows.value = d || []))
        .catch(() => ElMessage.error("商品列表加载失败"))
        .finally(() => (loading.value = false));
    };
    const selectSite = async (row) => {
      selectedSiteId.value = row.id;
      siteCatalogLoading.value = true;
      siteProductsLoading.value = true;
      siteCategory.value = "";
      try {
        const [cat, prods] = await Promise.all([
          api.get(`/api/p03/sites/${row.id}/catalog`),
          api.get(`/api/p03/products?competitor_id=${row.id}`),
        ]);
        siteCatalog.value = cat;
        siteProducts.value = prods || [];
      } catch { ElMessage.error("站点目录加载失败"); }
      finally { siteCatalogLoading.value = false; siteProductsLoading.value = false; }
    };
    const loadSites = () => {
      siteLoading.value = true;
      return api.get("/api/p03/sites")
        .then((d) => {
          sites.value = d.items || [];
          if (!selectedSiteId.value) {
            const first = sites.value.find((s) => s.status === "collected") || sites.value[0];
            if (first) selectSite(first);
          }
        })
        .catch(() => ElMessage.error("网站状态加载失败"))
        .finally(() => (siteLoading.value = false));
    };
    const inCategory = (p, name) => {
      if (!name) return true;
      if ((p.product_type || "").trim() === name) return true;
      try {
        const list = JSON.parse(p.crawl_collections || "[]");
        return Array.isArray(list) && list.includes(name);
      } catch { return false; }
    };
    const siteFilteredProducts = computed(() =>
      siteCategory.value ? siteProducts.value.filter((p) => inCategory(p, siteCategory.value)) : siteProducts.value);
    const siteShownProducts = computed(() => siteFilteredProducts.value.slice(0, 200));
    const focusCategory = (c) => { siteCategory.value = c.name; detailTab.value = "products"; };
    const qualityRows = computed(() => {
      const q = siteCatalog.value && siteCatalog.value.quality;
      if (!q) return [];
      return [
        { name: "标题完整率", value: q.title_pct },
        { name: "价格完整率", value: q.price_pct },
        { name: "分类覆盖率", value: q.category_pct },
        { name: "评论覆盖率", value: q.review_pct },
        { name: "变体覆盖率", value: q.variant_pct },
      ];
    });
    const allCategories = computed(() =>
      [...new Set(rows.value.map((p) => (p.product_type || "").trim()).filter(Boolean))].sort());
    const marketRows = computed(() => {
      let list = rows.value;
      if (mCategory.value) list = list.filter((p) => (p.product_type || "").trim() === mCategory.value);
      if (mPrice.value) {
        const [lo, hi] = mPrice.value.split("-").map(Number);
        list = list.filter((p) => p.price >= lo && p.price < hi);
      }
      const sorted = list.slice();
      if (mSort.value === "price_asc") sorted.sort((a, b) => a.price - b.price);
      else if (mSort.value === "reviews") sorted.sort((a, b) => (b.reviews_count || 0) - (a.reviews_count || 0));
      else sorted.sort((a, b) => String(b.last_seen || "").localeCompare(String(a.last_seen || "")));
      return sorted;
    });
    const marketShown = computed(() => marketRows.value.slice(0, 200));
    const curSymbol = (market) => (String(market || "").indexOf("美国") === 0 ? "$" : "£");
    const money = (v, market) => (v == null || Number(v) <= 0 ? "暂无数据" : curSymbol(market) + Number(v).toFixed(2));
    const moneyByCode = (v, code) => {
      if (v == null || Number(v) <= 0) return "暂无数据";
      const sym = { GBP: "£", EUR: "€", CNY: "¥" }[String(code || "").toUpperCase()] || "$";
      return sym + Number(v).toFixed(2);
    };
    const fmt = (iso) => (iso ? String(iso).replace("T", " ").slice(0, 16) : "暂无数据");

    /* 跨平台关联 */
    const xp = ref([]);
    const xpLoading = ref(false);
    const xpVisible = ref(false);
    const xpMeta = ref({ count: 0, products_linked: 0, platform_pairs: {} });
    const loadCrossPlatform = async () => {
      xpVisible.value = true;
      xpLoading.value = true;
      try {
        const d = await api.get("/api/products/cross-platform?min_platforms=2&limit=100");
        xp.value = d.groups || [];
        xpMeta.value = d;
      } catch { ElMessage.error("跨平台关联加载失败"); }
      finally { xpLoading.value = false; }
    };
    /* 商品详情抽屉：价格走势 / 变体 / 广告 / 评论画像与评价正文 */
    const detailVisible = ref(false);
    const detailLoading = ref(false);
    const detail = ref(null);
    const current = ref(null);
    const reviews = ref([]);
    const reviewTotal = ref(0);
    const reviewLoading = ref(false);
    const openDetail = async (row) => {
      detailVisible.value = true;
      detailLoading.value = true;
      detail.value = null;
      current.value = row;
      reviews.value = [];
      reviewTotal.value = 0;
      try {
        const d = await api.get(`/api/products/${row.id}?review_items_limit=10`);
        detail.value = d;
        reviews.value = (d.reviews && d.reviews.items) || [];
        reviewTotal.value = (d.reviews && d.reviews.total) || 0;
      } catch { ElMessage.error("商品详情加载失败"); }
      finally { detailLoading.value = false; }
    };
    const moreReviews = async () => {
      if (!detail.value || reviewLoading.value) return;
      reviewLoading.value = true;
      try {
        const pid = detail.value.product.id;
        const d = await api.get(`/api/products/${pid}/reviews?limit=50&offset=${reviews.value.length}`);
        reviews.value = reviews.value.concat(d.items || []);
        reviewTotal.value = d.total || reviewTotal.value;
      } catch { ElMessage.error("评价加载失败"); }
      finally { reviewLoading.value = false; }
    };
    const sentimentTag = (s) => ({ positive: "success", negative: "danger", neutral: "info" }[s] || "info");
    onMounted(() => { loadSites(); loadAllProducts(); });
    return {
      rows, loading, sites, siteLoading, selectedSiteId, siteCatalog, siteCatalogLoading, detailTab,
      siteProducts, siteProductsLoading, siteCategory, siteFilteredProducts, siteShownProducts,
      fIndustry, fMarket, fPlatform, fStatus, industryOptions, marketOptions, statusTag,
      filteredSites, kpi, resetFilters, gotoCompetitors, loadSites, loadAllProducts, selectSite,
      focusCategory, qualityRows, allCategories, marketRows, marketShown, mCategory, mPrice, mSort,
      money, moneyByCode, fmt,
      xp, xpLoading, xpVisible, xpMeta, loadCrossPlatform,
      detailVisible, detailLoading, detail, current, reviews, reviewTotal, reviewLoading,
      openDetail, moreReviews, sentimentTag,
    };
  },
  template: `
  <div>
    <div class="p03-head">
      <div>
        <h2 class="page-title">商品分析工作台</h2>
        <div class="page-sub">从行业与市场出发，按「站点 → 分类 → 商品」逐层收敛；未获取字段统一显示「暂无数据」，不用 0 代替。</div>
      </div>
      <el-button type="primary" @click="gotoCompetitors">＋ 新建分析任务</el-button>
    </div>

    <div class="panel p03-filter-bar">
      <div class="p03-filter">
        <label>行业 / 品类</label>
        <el-select v-model="fIndustry" clearable placeholder="全部行业" size="small">
          <el-option v-for="x in industryOptions" :key="x" :label="x" :value="x"/>
        </el-select>
      </div>
      <div class="p03-filter">
        <label>目标市场</label>
        <el-select v-model="fMarket" clearable placeholder="全部市场" size="small">
          <el-option v-for="x in marketOptions" :key="x" :label="x" :value="x"/>
        </el-select>
      </div>
      <div class="p03-filter">
        <label>站点类型</label>
        <el-select v-model="fPlatform" clearable placeholder="全部类型" size="small">
          <el-option label="Shopify 独立站" value="Shopify 独立站"/>
          <el-option label="非 Shopify" value="非 Shopify"/>
        </el-select>
      </div>
      <div class="p03-filter">
        <label>采集状态</label>
        <el-select v-model="fStatus" clearable placeholder="全部状态" size="small">
          <el-option label="已采集" value="已采集"/>
          <el-option label="未采集" value="未采集"/>
          <el-option label="非 Shopify" value="非 Shopify"/>
        </el-select>
      </div>
      <el-button size="small" plain @click="resetFilters">重置筛选</el-button>
    </div>

    <div class="stat-grid p03-kpi">
      <div class="stat-card"><div class="label">匹配站点</div><div class="num">{{ kpi.sites }}</div><div class="sub">共 {{ sites.length }} 个站点</div></div>
      <div class="stat-card"><div class="label">已识别分类</div><div class="num">{{ kpi.categories }}</div><div class="sub">已采集站点的分类合计</div></div>
      <div class="stat-card"><div class="label">已入库商品</div><div class="num">{{ kpi.products }}</div><div class="sub">active 商品</div></div>
      <div class="stat-card"><div class="label">采集覆盖率</div><div class="num">{{ kpi.coverage }}%</div><div class="sub">{{ kpi.collected }} / {{ kpi.sites }} 已采集</div></div>
    </div>

    <div class="panel">
      <div class="sec-head">
        <h3>① 匹配站点</h3>
        <span class="muted">按筛选条件收敛；点「查看分类」进入下方站点分类结构</span>
      </div>
      <el-table :data="filteredSites" v-loading="siteLoading" size="small" max-height="320" highlight-current-row @row-click="selectSite">
        <el-table-column label="站点" min-width="200">
          <template #default="scope">
            <div>{{ scope.row.domain }}</div>
            <div class="muted" style="font-size:11px">{{ scope.row.industry || '未标注行业' }}</div>
          </template>
        </el-table-column>
        <el-table-column label="国家 / 市场" width="120">
          <template #default="scope">{{ scope.row.market_label }}</template>
        </el-table-column>
        <el-table-column label="平台识别" width="120">
          <template #default="scope">
            <el-tag size="small" effect="plain" :type="scope.row.is_shopify ? 'success' : 'info'">{{ scope.row.platform_label }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="公开商品规模" width="110">
          <template #default="scope"><span class="muted">暂无数据</span></template>
        </el-table-column>
        <el-table-column prop="products" label="已采集商品" width="100"/>
        <el-table-column label="分类数" width="110">
          <template #default="scope">
            <span>{{ scope.row.categories }}</span>
            <span class="muted" style="font-size:11px"> {{ scope.row.category_source === 'collections' ? '分类目录' : scope.row.category_source === 'product_type' ? '商品类型' : '' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="采集状态" width="100">
          <template #default="scope">
            <el-tag size="small" :type="statusTag(scope.row.status)">{{ scope.row.status_label }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="scope">
            <el-button text type="primary" size="small" @click.stop="selectSite(scope.row)">查看分类 →</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="p03-split">
      <div class="panel p03-sites">
        <div class="sec-head"><h3>② 站点列表</h3><span class="muted">{{ filteredSites.length }} 个</span></div>
        <div v-if="!filteredSites.length" class="empty-note">没有符合筛选的站点，请重置筛选。</div>
        <div v-for="s in filteredSites" :key="s.id" class="site-row" :class="{ on: s.id === selectedSiteId }" @click="selectSite(s)">
          <div class="site-row-main"><b>{{ s.domain }}</b><span class="muted">{{ s.market_label }}</span></div>
          <div class="site-row-meta">
            <el-tag size="small" :type="statusTag(s.status)">{{ s.status_label }}</el-tag>
            <span class="muted">{{ s.products }} 商品 · {{ s.categories }} 分类</span>
          </div>
        </div>
      </div>

      <div class="panel p03-detail" v-loading="siteCatalogLoading">
        <div class="sec-head">
          <h3>③ 网站分类结构</h3>
          <span class="muted">{{ siteCatalog ? siteCatalog.site.domain : '未选择站点' }}</span>
          <el-tag v-if="siteCatalog" size="small" effect="plain">{{ siteCatalog.category_source_label }}</el-tag>
        </div>
        <div v-if="!siteCatalog" class="empty-note">选择左侧站点查看分类结构。</div>
        <template v-else>
          <div class="p03-site-meta">
            <span>商品 <b>{{ siteCatalog.site.products }}</b></span>
            <span>分类 <b>{{ siteCatalog.site.categories }}</b></span>
            <span>覆盖 <b>{{ siteCatalog.site.category_coverage }}%</b></span>
            <span>未分类 <b>{{ siteCatalog.site.untyped }}</b></span>
            <span>最近采集 <b>{{ fmt(siteCatalog.site.last_crawl_at) }}</b></span>
          </div>
          <div v-if="siteCatalog.categories.length" class="cat-grid">
            <div v-for="c in siteCatalog.categories.slice(0, 8)" :key="c.name" class="cat-card" @click="focusCategory(c)">
              <div class="cat-name">{{ c.name }}</div>
              <div class="cat-num">{{ c.products }}<small> 商品</small></div>
              <div class="cat-bar"><i :style="{ width: Math.min(100, c.share) + '%' }"></i></div>
              <div class="cat-meta">{{ c.share }}% · 均价 {{ money(c.price_avg, siteCatalog.site.market_label) }}</div>
            </div>
          </div>
          <el-tabs v-model="detailTab">
            <el-tab-pane :label="'分类明细 · ' + siteCatalog.categories.length" name="categories">
              <div class="muted" style="margin-bottom:6px">{{ siteCatalog.category_source_label }} · 已入库商品数按商品分类目录回填统计，目录商品数取站点分类元数据；价格仅统计已入库商品，点击行可筛选商品</div>
              <el-empty v-if="!siteCatalog.categories.length" description="该站没有分类数据：可能未采集，或商品缺少分类信息"/>
              <el-table v-else :data="siteCatalog.categories" size="small" max-height="420" highlight-current-row @row-click="focusCategory">
                <el-table-column prop="name" label="网站原始分类" min-width="210"/>
                <el-table-column label="已入库商品" width="110" sortable>
                  <template #default="scope">{{ scope.row.matched_products }}</template>
                </el-table-column>
                <el-table-column label="目录商品数" width="110">
                  <template #default="scope">
                    <span v-if="scope.row.count_source === 'catalog'">{{ scope.row.products }}</span>
                    <span v-else class="muted">暂无数据</span>
                  </template>
                </el-table-column>
                <el-table-column label="占比" width="150">
                  <template #default="scope">
                    <el-progress :percentage="Math.min(100, scope.row.share)" :stroke-width="8" :show-text="false" color="#ccff00"/>
                    <span class="muted" style="font-size:11px">{{ scope.row.share }}%</span>
                  </template>
                </el-table-column>
                <el-table-column label="均价" width="120">
                  <template #default="scope">{{ money(scope.row.price_avg, siteCatalog.site.market_label) }}</template>
                </el-table-column>
                <el-table-column label="价格带" min-width="170">
                  <template #default="scope">
                    <span v-if="scope.row.price_min != null">{{ money(scope.row.price_min, siteCatalog.site.market_label) }} – {{ money(scope.row.price_max, siteCatalog.site.market_label) }}</span>
                    <span v-else class="muted">暂无数据</span>
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="90">
                  <template #default="scope">
                    <el-button text type="primary" size="small" @click.stop="focusCategory(scope.row)">看商品</el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>
            <el-tab-pane :label="'商品列表 · ' + siteFilteredProducts.length" name="products">
              <div class="p03-inline-filters">
                <el-select v-model="siteCategory" clearable placeholder="全部分类" size="small" style="width:220px">
                  <el-option v-for="c in siteCatalog.categories" :key="c.name" :label="c.name" :value="c.name"/>
                </el-select>
                <span class="muted">共 {{ siteFilteredProducts.length }} 个，表格最多显示 200 条</span>
              </div>
              <el-table :data="siteShownProducts" v-loading="siteProductsLoading" size="small" max-height="420">
                <el-table-column prop="title" label="商品" min-width="220"/>
                <el-table-column label="分类" width="150">
                  <template #default="scope">{{ scope.row.product_type || '暂无数据' }}</template>
                </el-table-column>
                <el-table-column label="价格" width="100">
                  <template #default="scope">{{ moneyByCode(scope.row.price, scope.row.currency) }}</template>
                </el-table-column>
                <el-table-column prop="variant_count" label="变体" width="70"/>
                <el-table-column label="评分" width="70">
                  <template #default="scope">{{ scope.row.rating != null ? scope.row.rating : '暂无数据' }}</template>
                </el-table-column>
                <el-table-column prop="reviews_count" label="评论" width="70"/>
                <el-table-column label="采集时间" width="140">
                  <template #default="scope">{{ fmt(scope.row.last_seen) }}</template>
                </el-table-column>
                <el-table-column label="操作" width="80">
                  <template #default="scope">
                    <el-button text type="primary" size="small" @click.stop="openDetail(scope.row)">详情</el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>
            <el-tab-pane label="采集质量" name="quality">
              <div class="muted" style="margin-bottom:8px;font-size:12px">按该站 active 商品统计；「评论覆盖率」指有评论的商品占比。未采集时全部为空。</div>
              <el-empty v-if="!qualityRows.length" description="该站未采集，暂无质量指标"/>
              <el-table v-else :data="qualityRows" size="small">
                <el-table-column prop="name" label="指标" width="160"/>
                <el-table-column label="完整率" width="220">
                  <template #default="scope">
                    <el-progress :percentage="scope.row.value" :stroke-width="10" :color="scope.row.value >= 80 ? '#ccff00' : scope.row.value >= 50 ? '#e3b341' : '#ff2d78'"/>
                  </template>
                </el-table-column>
                <el-table-column label="口径" min-width="200">
                  <template #default="scope">
                    <span class="muted">{{ scope.row.name === '评论覆盖率' ? '有评论商品 / 全部商品' : '字段非空商品 / 全部商品' }}</span>
                  </template>
                </el-table-column>
              </el-table>
              <div v-if="siteCatalog.quality.last_seen" class="muted" style="margin-top:8px;font-size:12px">最近一次商品更新时间：{{ fmt(siteCatalog.quality.last_seen) }}</div>
            </el-tab-pane>
          </el-tabs>
        </template>
      </div>
    </div>

    <div class="panel">
      <div class="sec-head">
        <h3>④ 跨站商品行情</h3>
        <span class="muted">全站商品合并视图 · {{ marketRows.length }} 条命中 / 共 {{ rows.length }} 条入库</span>
      </div>
      <div class="p03-inline-filters">
        <el-select v-model="mCategory" clearable filterable placeholder="全部品类" size="small" style="width:200px">
          <el-option v-for="c in allCategories" :key="c" :label="c" :value="c"/>
        </el-select>
        <el-select v-model="mPrice" clearable placeholder="全部价格" size="small" style="width:150px">
          <el-option label="0 – 50" value="0-50"/>
          <el-option label="50 – 150" value="50-150"/>
          <el-option label="150 – 500" value="150-500"/>
          <el-option label="500 以上" value="500-999999"/>
        </el-select>
        <el-select v-model="mSort" size="small" style="width:160px">
          <el-option label="最近采集优先" value="recent"/>
          <el-option label="价格从低到高" value="price_asc"/>
          <el-option label="评论数优先" value="reviews"/>
        </el-select>
        <el-button size="small" plain @click="loadCrossPlatform">跨平台关联</el-button>
      </div>
      <el-table :data="marketShown" v-loading="loading" size="small" max-height="520">
        <el-table-column prop="title" label="商品" min-width="240"/>
        <el-table-column label="来源站点" width="170">
          <template #default="scope">{{ scope.row.domain || scope.row.competitor || '暂无数据' }}</template>
        </el-table-column>
        <el-table-column label="分类" width="150">
          <template #default="scope">{{ scope.row.product_type || '暂无数据' }}</template>
        </el-table-column>
        <el-table-column label="价格" width="110">
          <template #default="scope">
            <span>{{ moneyByCode(scope.row.price, scope.row.currency) }}</span>
            <span v-if="scope.row.discount_pct" style="color:#3fb950;margin-left:4px">-{{ scope.row.discount_pct }}%</span>
          </template>
        </el-table-column>
        <el-table-column label="销量" width="100">
          <template #default="scope"><span class="muted">暂无数据</span></template>
        </el-table-column>
        <el-table-column label="评分" width="70">
          <template #default="scope">{{ scope.row.rating != null ? scope.row.rating : '暂无数据' }}</template>
        </el-table-column>
        <el-table-column prop="reviews_count" label="评论数" width="80"/>
        <el-table-column prop="variant_count" label="变体数" width="80"/>
        <el-table-column label="采集时间" width="140">
          <template #default="scope">{{ fmt(scope.row.last_seen) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="80">
          <template #default="scope">
            <el-button size="small" type="primary" text @click="openDetail(scope.row)">详情</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="marketRows.length > marketShown.length" class="muted" style="margin-top:8px;font-size:12px">
        共 {{ marketRows.length }} 条，仅显示前 200 条；可用上方筛选缩小范围。
      </div>
    </div>

    <div class="data-note">
      数据口径：Shopify 站点经 products.json 全店采集，分类取站点 collections 并回填商品归属；
      非 Shopify 站点经「首页分类页 / 站点地图 + JSON-LD」采集，单轮默认上限 200 个商品，可在采集时调整商品上限。
      「公开商品规模」「销量」平台不公开，统一显示暂无数据；标准品类映射尚未建立，分类列展示站点原始分类名。
    </div>

    <el-drawer v-model="xpVisible" title="跨平台同款商品" size="65%">
      <div class="muted" style="margin-bottom:10px">
        已关联 {{ xpMeta.count }} 组 / {{ xpMeta.products_linked }} 个商品；按标题归一化确定性关联。
      </div>
      <el-empty v-if="!xpLoading && !xp.length" description="当前没有跨平台同款商品：需至少两个平台采集到相同标题；接入 Amazon/eBay/Walmart 后自动生成。"/>
      <el-table v-else :data="xp" v-loading="xpLoading" size="small">
        <el-table-column prop="title" label="商品" min-width="220"/>
        <el-table-column prop="platform_count" label="平台数" width="80"/>
        <el-table-column label="平台" width="170">
          <template #default="scope">
            <el-tag v-for="p in scope.row.platforms" :key="p" size="small" style="margin:2px">{{ p }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="平台价格（中位）" min-width="220">
          <template #default="scope">
            <el-tag v-for="(v, k) in scope.row.price_by_platform" :key="k" size="small" effect="plain" style="margin:2px">
              {{ k }} {{ moneyByCode(v.median, k) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="price_spread_pct" label="价差" width="90">
          <template #default="scope">
            <span :style="{ color: scope.row.price_spread_pct > 20 ? '#f85149' : '#8b97a8' }">
              {{ scope.row.price_spread_pct != null ? scope.row.price_spread_pct + '%' : '-' }}
            </span>
          </template>
        </el-table-column>
      </el-table>
    </el-drawer>

    <el-drawer v-model="detailVisible" title="商品详情 · 销量 / 评价 / 价格" size="62%">
      <div v-loading="detailLoading">
        <template v-if="detail">
          <el-descriptions :column="3" border size="small">
            <el-descriptions-item label="商品" :span="2">{{ detail.product.title }}</el-descriptions-item>
            <el-descriptions-item label="品牌">{{ detail.competitor || '暂无数据' }}</el-descriptions-item>
            <el-descriptions-item label="售价">{{ moneyByCode(detail.product.price, detail.product.currency) }}</el-descriptions-item>
            <el-descriptions-item label="原价">{{ detail.product.compare_at_price != null ? moneyByCode(detail.product.compare_at_price, detail.product.currency) : '暂无数据' }}</el-descriptions-item>
            <el-descriptions-item label="折扣"><span v-if="detail.discount">-{{ detail.discount }}%</span><span v-else>暂无数据</span></el-descriptions-item>
            <el-descriptions-item label="销量" :span="2">
              <el-tag size="small" type="info">平台未公开</el-tag>
              <span class="muted" style="margin-left:8px">Shopify products.json 不含成交数据；评论数与评论趋势可作活跃度代理</span>
            </el-descriptions-item>
            <el-descriptions-item label="广告">{{ detail.ad_count }} 条</el-descriptions-item>
            <el-descriptions-item label="评分">{{ current && current.rating != null ? current.rating : '暂无数据' }}</el-descriptions-item>
            <el-descriptions-item label="评论">{{ reviewTotal }} 条（已分析 {{ detail.reviews.analyzed_count }}）</el-descriptions-item>
            <el-descriptions-item label="变体">{{ detail.variants.length }} 个</el-descriptions-item>
            <el-descriptions-item label="商品页" :span="3">
              <el-link :href="detail.product.url" target="_blank" type="primary">{{ detail.product.url }}</el-link>
            </el-descriptions-item>
          </el-descriptions>

          <div class="json-caption" style="margin-top:14px">价格走势（{{ detail.price_history.length }} 个价格点）</div>
          <el-table v-if="detail.price_history.length" :data="detail.price_history.slice(-10)" size="small" max-height="180">
            <el-table-column label="时间" width="180">
              <template #default="scope">{{ scope.row.at ? new Date(scope.row.at).toLocaleString() : '暂无数据' }}</template>
            </el-table-column>
            <el-table-column label="价格" width="120">
              <template #default="scope">{{ moneyByCode(scope.row.price, detail.product.currency) }}</template>
            </el-table-column>
            <el-table-column label="原价" width="120">
              <template #default="scope">{{ scope.row.compare_at != null ? moneyByCode(scope.row.compare_at, detail.product.currency) : '暂无数据' }}</template>
            </el-table-column>
          </el-table>
          <div v-else class="muted">暂无价格快照（先做一次采集或价格同步）。</div>

          <div class="json-caption" style="margin-top:14px">评论画像</div>
          <div class="chips" style="margin-bottom:6px">
            <el-tag size="small" type="success">正面 {{ detail.reviews.sentiment.positive || 0 }}</el-tag>
            <el-tag size="small" type="info">中性 {{ detail.reviews.sentiment.neutral || 0 }}</el-tag>
            <el-tag size="small" type="danger">负面 {{ detail.reviews.sentiment.negative || 0 }}</el-tag>
          </div>
          <div v-if="(detail.reviews.top_pain_points || []).length" style="margin-bottom:6px">
            <span class="muted">主要痛点：</span>
            <el-tag v-for="p in detail.reviews.top_pain_points" :key="p[0]" size="small" effect="plain" style="margin:2px">{{ p[0] }} ×{{ p[1] }}</el-tag>
          </div>
          <div v-else class="muted" style="margin-bottom:6px">暂无 VOC 痛点（评论尚未分析）。</div>

          <div class="json-caption" style="margin-top:14px">评价（{{ reviews.length }}/{{ reviewTotal }}）</div>
          <el-empty v-if="!reviews.length" description="暂无评价数据：可在竞品页用「全店+评论」采集，或用扩展收藏商品页。"/>
          <div v-for="r in reviews" :key="r.id" style="border-bottom:1px dashed #2a3444;padding:8px 0">
            <div style="display:flex;align-items:center;gap:8px">
              <b>{{ r.author || '匿名' }}</b>
              <el-rate :model-value="r.rating" disabled size="small"/>
              <el-tag v-if="r.sentiment" size="small" :type="sentimentTag(r.sentiment)">{{ r.sentiment }}</el-tag>
              <span class="muted">{{ r.review_date ? new Date(r.review_date).toLocaleDateString() : '' }}</span>
            </div>
            <div v-if="r.title" style="margin-top:2px">{{ r.title }}</div>
            <div class="muted" style="margin-top:2px;white-space:pre-wrap">{{ r.content }}</div>
            <div v-if="r.pain_point" class="muted" style="margin-top:2px">痛点：{{ r.pain_point }}</div>
          </div>
          <el-button v-if="reviews.length < reviewTotal" size="small" :loading="reviewLoading" style="margin-top:10px" @click="moreReviews">加载更多评价</el-button>
        </template>
      </div>
    </el-drawer>
  </div>`,
};

/* ---------- P04 广告 ---------- */
const P04 = {
  setup() {
    const rows = ref([]);
    const loading = ref(false);
    const summary = ref({
      total: 0, active: 0, active_pct: 0,
      by_channel: [], by_country: [], by_format: [],
      channel_options: [], competitor_options: [],
    });
    const filters = reactive({ competitor_id: null, channel: "", fmt: "", country: "", active_only: false });
    const platforms = ref([]);
    const fetchDialog = reactive({ visible: false, platform: "", label: "", query: "", country: "US", limit: 25, loading: false, result: null });

    const load = async () => {
      loading.value = true;
      try {
        const qs = new URLSearchParams();
        if (filters.competitor_id) qs.set("competitor_id", filters.competitor_id);
        if (filters.channel) qs.set("channel", filters.channel);
        if (filters.fmt) qs.set("fmt", filters.fmt);
        if (filters.country) qs.set("country", filters.country);
        if (filters.active_only) qs.set("active_only", "true");
        const [ads, sum] = await Promise.all([
          api.get("/api/p04/ads" + (qs.toString() ? "?" + qs.toString() : "")),
          api.get("/api/p04/ads/summary" + (qs.toString() ? "?" + qs.toString() : "")),
        ]);
        rows.value = ads;
        summary.value = sum;
      } finally {
        loading.value = false;
      }
    };

    const loadPlatforms = () => api.get("/api/ads/platforms").then((d) => (platforms.value = d)).catch(() => {});

    const resetFilters = () => {
      filters.competitor_id = null;
      filters.channel = "";
      filters.fmt = "";
      filters.country = "";
      filters.active_only = false;
      load();
    };

    const openFetch = (p) => {
      fetchDialog.visible = true;
      fetchDialog.platform = p.platform;
      fetchDialog.label = p.label;
      fetchDialog.query = "";
      fetchDialog.country = "US";
      fetchDialog.limit = 25;
      fetchDialog.loading = false;
      fetchDialog.result = null;
    };

    const doFetch = async () => {
      if (!fetchDialog.query.trim()) {
        ElMessage.warning("请输入搜索关键词");
        return;
      }
      fetchDialog.loading = true;
      fetchDialog.result = null;
      try {
        const r = await api.post(`/api/ads/fetch/${fetchDialog.platform}`, {
          query: fetchDialog.query,
          country: fetchDialog.country,
          limit: fetchDialog.limit,
        });
        fetchDialog.result = r;
        if (r.error) {
          ElMessage.error(r.error);
        } else {
          ElMessage.success(`${fetchDialog.label}：新增 ${r.imported || 0} 条（总 ${r.records || 0}）`);
          fetchDialog.visible = false;
          load();
        }
      } finally {
        fetchDialog.loading = false;
      }
    };

    const doSnapshot = () => api.post("/api/ads/snapshot").then((r) => { ElMessage.success(`快照完成：${r.snapshots} 条`); load(); });
    const importDir = () => api.post("/api/ads/import-dir").then((d) => { ElMessage.success(`导入 ${d.imported} 条`); load(); });

    onMounted(() => { load(); loadPlatforms(); });
    return { rows, loading, summary, filters, platforms, fetchDialog, load, resetFilters, loadPlatforms, openFetch, doFetch, doSnapshot, importDir };
  },
  template: `
  <div>
    <h2 class="page-title">多平台广告情报中心</h2>

    <!-- KPI 看板 -->
    <div class="stat-grid" v-if="summary.total">
      <div class="stat-card"><div class="label">广告总数</div><div class="num">{{ summary.total }}</div></div>
      <div class="stat-card"><div class="label">活跃广告</div><div class="num">{{ summary.active }}</div><div class="sub">占比 {{ summary.active_pct }}%</div></div>
      <div class="stat-card" v-if="summary.by_channel.length"><div class="label">主力渠道</div><div class="num" style="font-size:18px">{{ summary.by_channel[0].label }}</div><div class="sub">{{ summary.by_channel[0].count }} 条</div></div>
      <div class="stat-card" v-if="summary.by_country.length"><div class="label">主力地区</div><div class="num">{{ summary.by_country[0].code }}</div><div class="sub">{{ summary.by_country[0].count }} 条</div></div>
    </div>
    <div v-if="!summary.total" class="muted" style="padding:12px 4px">暂无广告数据，可通过下方采集面板从多平台拉取，或导入 data/ads 目录。</div>

    <!-- 采集面板 -->
    <div class="panel" style="margin-top:12px">
      <h3 style="margin-top:0">多平台采集 <span class="muted" style="font-weight:400">· 无凭证平台会显示为未配置（诚实跳过）</span></h3>
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <div v-for="p in platforms" :key="p.platform" class="panel" style="margin:0;padding:10px 14px;min-width:220px;background:var(--surface-muted)">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
            <div><b>{{ p.label }}</b></div>
            <el-tag v-if="p.configured" type="success" size="small">已配置</el-tag>
            <el-tag v-else type="info" size="small" effect="plain">未配置</el-tag>
          </div>
          <div class="muted" style="font-size:11px;margin-bottom:8px">{{ p.hint || p.channel }}</div>
          <el-button size="small" type="primary" :disabled="!p.configured" @click="openFetch(p)">采集</el-button>
        </div>
      </div>
      <div style="margin-top:10px">
        <el-button size="small" @click="doSnapshot">写入快照</el-button>
        <el-button size="small" @click="importDir">导入 data/ads 目录</el-button>
        <el-button size="small" @click="load; loadPlatforms">刷新</el-button>
      </div>
    </div>

    <!-- 筛选器 -->
    <div class="panel" style="margin-top:12px">
      <div style="display:flex;gap:12px;flex-wrap:wrap;align-items:center">
        <el-select v-model="filters.competitor_id" placeholder="全部竞品" clearable style="width:200px" @change="load">
          <el-option v-for="c in summary.competitor_options" :key="c.id" :label="c.name + '（' + c.count + '）'" :value="c.id"/>
        </el-select>
        <el-select v-model="filters.channel" placeholder="全部渠道" clearable style="width:160px" @change="load">
          <el-option v-for="c in summary.channel_options" :key="c.code" :label="c.label" :value="c.code"/>
        </el-select>
        <el-select v-model="filters.fmt" placeholder="全部格式" clearable style="width:140px" @change="load">
          <el-option v-for="f in summary.by_format" :key="f.code" :label="f.label" :value="f.code"/>
        </el-select>
        <el-select v-model="filters.country" placeholder="全部地区" clearable style="width:120px" @change="load">
          <el-option v-for="c in summary.country_options" :key="c" :label="c" :value="c"/>
        </el-select>
        <el-checkbox v-model="filters.active_only" @change="load">仅活跃</el-checkbox>
        <el-button size="small" @click="resetFilters">清除筛选</el-button>
      </div>
    </div>

    <!-- 渠道分布小条 -->
    <div v-if="summary.by_channel.length > 1" class="panel" style="margin-top:12px">
      <h3 style="margin-top:0">渠道分布</h3>
      <div style="display:flex;gap:20px;flex-wrap:wrap">
        <div v-for="b in summary.by_channel" :key="b.code" style="min-width:160px">
          <div style="display:flex;justify-content:space-between"><span>{{ b.label }}</span><span>{{ b.count }}</span></div>
          <el-progress :percentage="summary.total ? Math.round(b.count / summary.total * 100) : 0" :show-text="false" :stroke-width="8"/>
        </div>
      </div>
    </div>

    <!-- 表格 -->
    <div class="panel" style="margin-top:12px">
      <h3 style="margin-top:0">广告素材列表 <span class="muted">（{{ rows.length }} 条 · 按持久度排序）</span></h3>
      <el-table :data="rows" v-loading="loading" size="small">
        <el-table-column prop="advertiser_display" label="广告主" width="160">
          <template #default="scope">
            <div>{{ scope.row.advertiser_display }}</div>
            <div v-if="scope.row.advertiser_display !== scope.row.domain" class="muted" style="font-size:11px">[domain] {{ scope.row.domain }}</div>
          </template>
        </el-table-column>
        <el-table-column prop="product_display" label="产品 / 标题" min-width="200">
          <template #default="scope">
            <div>{{ scope.row.product_display || scope.row.headline || '(none)' }}</div>
            <div v-if="scope.row.offer" class="muted" style="font-size:11px">🎁 {{ scope.row.offer }}</div>
          </template>
        </el-table-column>
        <el-table-column label="渠道" width="110">
          <template #default="scope">
            <el-tag size="small" effect="plain">{{ scope.row.channel_label }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="格式" width="90">
          <template #default="scope">
            <el-tag size="small" effect="plain">{{ scope.row.format_label }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="country" label="地区" width="80" />
        <el-table-column label="活跃" width="85">
          <template #default="scope">
            <span>{{ scope.row.active_days || 0 }}天</span>
          </template>
        </el-table-column>
        <el-table-column label="热度" width="140">
          <template #default="scope">
            <el-progress :percentage="scope.row.persistence_score" :show-text="true" :stroke-width="6" style="width:120px"/>
          </template>
        </el-table-column>
        <el-table-column prop="snapshots" label="快照" width="65" />
        <el-table-column label="落地页" min-width="180">
          <template #default="scope">
            <el-link v-if="scope.row.landing_page" :href="scope.row.landing_page" target="_blank" type="primary" :title="scope.row.landing_page">
              {{ scope.row.landing_page.length > 50 ? scope.row.landing_page.slice(0, 50) + '…' : scope.row.landing_page }}
            </el-link>
            <span v-else class="muted">-</span>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 采集对话框 -->
    <el-dialog v-model="fetchDialog.visible" :title="'从 ' + fetchDialog.label + ' 采集'" width="480px" destroy-on-close>
      <el-form :model="fetchDialog" label-width="80px" size="small">
        <el-form-item label="关键词"><el-input v-model="fetchDialog.query" placeholder="激光雕刻机 / laser cutter / 美容仪" autofocus/></el-form-item>
        <el-form-item label="国家"><el-input v-model="fetchDialog.country" placeholder="US / GB / DE" style="width:180px"/></el-form-item>
        <el-form-item label="上限"><el-input-number v-model="fetchDialog.limit" :min="5" :max="100" :step="5"/></el-form-item>
      </el-form>
      <div v-if="fetchDialog.result" style="margin-top:8px;padding:8px 12px;background:var(--surface-muted);border-radius:6px">
        <div v-if="fetchDialog.result.error" style="color:#d29922">{{ fetchDialog.result.error }}</div>
        <div v-else>
          渠道 {{ fetchDialog.result.channel }} · 新增 {{ fetchDialog.result.imported }} / 共 {{ fetchDialog.result.records }} · 来源 {{ fetchDialog.result.source }}
        </div>
        <div v-if="fetchDialog.result.hint" class="muted" style="font-size:11px;margin-top:4px">{{ fetchDialog.result.hint }}</div>
      </div>
      <template #footer>
        <el-button @click="fetchDialog.visible = false">取消</el-button>
        <el-button type="primary" :loading="fetchDialog.loading" @click="doFetch">开始采集</el-button>
      </template>
    </el-dialog>
  </div>`,
};

/* ---------- P05 VOC ---------- */
const P05 = {
  setup() {
    const data = ref({
      sentiment: {}, topic_distribution: {}, top_pain_points: [], samples: [], buckets: {},
      samples_total: 0, facets: { sites: [], categories: [], products: [] }, scope: {},
    });
    const loading = ref(false);
    const siteId = ref(qNum("p5_site"));
    const category = ref(qGet("p5_cat"));
    const productId = ref(qNum("p5_product"));
    const facets = ref({ sites: [], categories: [], products: [] });
    const sentimentBase = ref({});
    const sentiments = ref(qList("p5_sent"));
    const ratingBand = ref(qGet("p5_band"));
    const keyword = ref(qGet("p5_q"));
    const sort = ref(qGet("p5_sort", "review_date") || "review_date");
    const order = ref(qGet("p5_order", "desc") || "desc");
    const range = ref({ days: qNum("p5_days", 0), start: qGet("p5_start"), end: qGet("p5_end") });
    const page = ref(qNum("p5_p", 1));
    const size = ref(qNum("p5_size", 20));
    const BANDS = [
      { v: "none", label: "未评分（0 星）", min: 0, max: 0 },
      { v: "low", label: "低分 1–2 星", min: 1, max: 2 },
      { v: "mid", label: "中评 3 星", min: 3, max: 3 },
      { v: "high", label: "好评 4–5 星", min: 4, max: 5 },
    ];
    const band = computed(() => BANDS.find((b) => b.v === ratingBand.value));
    const SEV_COLOR = { critical: "#f85149", high: "#d29922", medium: "#4f8cff", low: "#8b97a8" };
    const currentProduct = computed(() => (facets.value.products || []).find((p) => p.id === productId.value));
    const scopeLabel = computed(() => {
      const parts = [
        data.value.scope?.site_label || "全部网站",
        data.value.scope?.category_label || "全部分类",
      ];
      if (productId.value) parts.push(currentProduct.value?.title || "已选产品");
      return parts.join(" / ");
    });
    const chips = computed(() => {
      const out = [];
      if (siteId.value) out.push({ key: "site", label: "网站：" + ((facets.value.sites || []).find((s) => s.id === siteId.value)?.name || siteId.value) });
      if (category.value) out.push({ key: "cat", label: "分类：" + category.value });
      if (productId.value) out.push({ key: "product", label: "产品：" + (currentProduct.value?.title || productId.value) });
      if (sentiments.value.length) out.push({ key: "sent", label: "情感：" + sentiments.value.map((s) => SENT_CN[s] || s).join(" / ") });
      if (band.value) out.push({ key: "band", label: "星级：" + band.value.label });
      if (keyword.value.trim()) out.push({ key: "q", label: "关键词：" + keyword.value.trim() });
      if (range.value.start || range.value.end) out.push({ key: "range", label: "日期：" + (range.value.start || "…") + " ~ " + (range.value.end || "今天") });
      return out;
    });
    const buildParams = () => {
      const params = new URLSearchParams();
      if (siteId.value) params.set("competitor_id", siteId.value);
      if (category.value) params.set("category", category.value);
      if (productId.value) params.set("product_id", productId.value);
      if (sentiments.value.length) params.set("sentiment", sentiments.value.join(","));
      if (band.value) { params.set("min_rating", band.value.min); params.set("max_rating", band.value.max); }
      if (keyword.value.trim()) params.set("q", keyword.value.trim());
      if (range.value.start) params.set("start", range.value.start);
      if (range.value.end) params.set("end", range.value.end);
      params.set("sort", sort.value);
      params.set("order", order.value);
      params.set("limit", size.value);
      params.set("offset", (page.value - 1) * size.value);
      return params;
    };
    const syncUrl = () => qSet({
      p5_site: siteId.value, p5_cat: category.value, p5_product: productId.value,
      p5_sent: sentiments.value.join(","), p5_band: ratingBand.value, p5_q: keyword.value.trim(),
      p5_sort: sort.value, p5_order: order.value, p5_days: range.value.days || "",
      p5_start: range.value.start ? range.value.start : "", p5_end: range.value.end ? range.value.end : "",
      p5_p: page.value > 1 ? page.value : "", p5_size: size.value !== 20 ? size.value : "",
    });
    const load = async () => {
      loading.value = true;
      try {
        const d = await api.get("/api/p05/voc?" + buildParams().toString());
        data.value = d;
        sentimentBase.value = d.sentiment || {};
        /* 情感筛选生效时，另取「不含情感条件」的情感分布，卡片不会互相归零 */
        if (sentiments.value.length) {
          const baseParams = buildParams();
          baseParams.delete("sentiment");
          api.get("/api/p05/voc?" + baseParams.toString())
            .then((b) => (sentimentBase.value = b.sentiment || {}))
            .catch(() => {});
        }
        facets.value = d.facets || { sites: [], categories: [], products: [] };
        if (category.value && !(facets.value.categories || []).some((c) => c.name === category.value)) {
          category.value = "";
        }
        if (productId.value && !(facets.value.products || []).some((p) => p.id === productId.value)) {
          productId.value = null;
        }
      } finally {
        loading.value = false;
      }
    };
    /* 任一条件变化：回到第一页 → 同步 URL → 重新查询 */
    const apply = () => { page.value = 1; syncUrl(); load(); };
    const onSiteChange = () => { category.value = ""; productId.value = null; apply(); };
    const onCategoryChange = () => { productId.value = null; apply(); };
    const onFilterChange = () => apply();
    const toggleOrder = () => { order.value = order.value === "desc" ? "asc" : "desc"; apply(); };
    const onSortChange = ({ prop, order: o }) => {
      if (o) { sort.value = prop; order.value = o === "ascending" ? "asc" : "desc"; }
      else { sort.value = "review_date"; order.value = "desc"; }
      apply();
    };
    const toggleSentiment = (s) => {
      const i = sentiments.value.indexOf(s);
      if (i >= 0) sentiments.value.splice(i, 1); else sentiments.value.push(s);
      apply();
    };
    const removeChip = (key) => {
      if (key === "site") { siteId.value = null; category.value = ""; productId.value = null; }
      else if (key === "cat") { category.value = ""; productId.value = null; }
      else if (key === "product") productId.value = null;
      else if (key === "sent") sentiments.value = [];
      else if (key === "band") ratingBand.value = "";
      else if (key === "q") keyword.value = "";
      else if (key === "range") range.value = { days: 0, start: "", end: "" };
      apply();
    };
    const resetScope = () => {
      siteId.value = null; category.value = ""; productId.value = null;
      sentiments.value = []; ratingBand.value = ""; keyword.value = "";
      range.value = { days: 0, start: "", end: "" };
      sort.value = "review_date"; order.value = "desc";
      apply();
    };
    const setPage = (v) => { page.value = v; syncUrl(); load(); };
    const setSize = (v) => { size.value = v; page.value = 1; syncUrl(); load(); };
    const detailDrawer = ref(true);
    const painBars = computed(() => {
      const pts = data.value.top_pain_points || [];
      const max = Math.max(1, ...pts.map((p) => p.count || 0));
      return pts.slice(0, 15).map((p) => ({
        pain: p.pain || "—",
        count: p.count || 0,
        pct: Math.round(((p.count || 0) / max) * 100),
      }));
    });
    const detailDrawerTitle = computed(
      () => `评论明细（${data.value.samples_total || 0} 条 · 当前第 ${page.value} 页）`,
    );
    const analyze = async () => {
      const r = await api.post("/api/reviews/analyze");
      ElMessage.success(`已分类 ${r.classified} 条待分析评论`);
      load();
    };
    onMounted(load);
    return {
      data, loading, load, analyze, siteId, category, productId, facets, scopeLabel, sentimentBase,
      onSiteChange, onCategoryChange, resetScope, BANDS, band, ratingBand, keyword,
      sentiments, toggleSentiment, chips, removeChip, apply, onFilterChange, sort, order,
      toggleOrder, onSortChange, range, page, size, setPage, setSize, SENT_CN, SEV_COLOR,
      detailDrawer, painBars, detailDrawerTitle,
    };
  },
  template: `
  <div class="p05-page">
    <h2 class="page-title">VOC 评论分析</h2>
    <div style="margin-bottom:12px;display:flex;flex-wrap:wrap;align-items:center;gap:8px">
      <el-button type="primary" @click="analyze">AI 分类待分析评论</el-button>
      <el-button @click="load">刷新</el-button>
      <el-button type="primary" plain @click="detailDrawer = true">评论明细（{{ data.samples_total || 0 }}）</el-button>
      <span class="muted">汇总与右侧明细同口径 · 点击情感卡片下钻</span>
    </div>
    <div class="panel">
      <h3>筛选条件（网站 → 分类 → 产品 + 情感/星级/日期/关键词）</h3>
      <div class="filter-bar">
        <el-select v-model="siteId" placeholder="全部网站" clearable style="width:200px" @change="onSiteChange">
          <el-option v-for="s in facets.sites" :key="s.id" :label="s.name + '（' + s.reviews + '）'" :value="s.id"/>
        </el-select>
        <el-select v-model="category" placeholder="全部分类" clearable filterable style="width:210px" :disabled="!facets.categories.length" @change="onCategoryChange">
          <el-option v-for="c in facets.categories" :key="c.name" :label="c.name + '（' + c.reviews + '）'" :value="c.name"/>
        </el-select>
        <el-select v-model="productId" placeholder="全部产品" clearable filterable style="width:240px" :disabled="!facets.products.length" @change="apply">
          <el-option v-for="p in facets.products" :key="p.id" :label="(p.title || ('商品 #' + p.id)) + '（' + p.reviews + '）'" :value="p.id"/>
        </el-select>
        <range-picker v-model="range" @update:model-value="onFilterChange"/>
        <el-select v-model="ratingBand" placeholder="星级" clearable style="width:132px" @change="onFilterChange">
          <el-option v-for="b in BANDS" :key="b.v" :label="b.label" :value="b.v"/>
        </el-select>
        <el-input v-model="keyword" placeholder="关键词：评论内容 / 标题" clearable style="width:200px" @change="onFilterChange" @keyup.enter="onFilterChange"/>
        <el-select v-model="sort" style="width:120px" @change="onFilterChange">
          <el-option label="按日期" value="review_date"/>
          <el-option label="按评分" value="rating"/>
          <el-option label="按严重度" value="severity"/>
        </el-select>
        <el-button size="small" @click="toggleOrder">{{ order === 'desc' ? '降序 ↓' : '升序 ↑' }}</el-button>
      </div>
      <filter-chips :items="chips" :total="data.samples_total" @remove="removeChip" @clear="resetScope"/>
      <div class="muted" style="margin-top:6px;font-size:12px">当前范围：{{ scopeLabel }}</div>
    </div>
    <div class="stat-grid">
      <div class="stat-card clickable" :class="{active: sentiments.includes('positive')}" @click="toggleSentiment('positive')">
        <div class="label">正面</div><div class="num" style="color:#3fb950">{{ sentimentBase.positive || 0 }}</div>
      </div>
      <div class="stat-card clickable" :class="{active: sentiments.includes('negative')}" @click="toggleSentiment('negative')">
        <div class="label">负面</div><div class="num" style="color:#f85149">{{ sentimentBase.negative || 0 }}</div>
      </div>
      <div class="stat-card clickable" :class="{active: sentiments.includes('neutral')}" @click="toggleSentiment('neutral')">
        <div class="label">中性</div><div class="num">{{ sentimentBase.neutral || 0 }}</div>
      </div>
      <div class="stat-card"><div class="label">符合条件评论</div><div class="num">{{ data.samples_total || 0 }}</div></div>
    </div>
    <div class="panel"><h3>痛点主题分布（%）</h3>
      <div style="display:flex;flex-wrap:wrap;gap:20px">
        <div v-for="(v,k) in data.topic_distribution" :key="k" style="min-width:180px">
          <div style="display:flex;justify-content:space-between"><span>{{ k || '其他' }}</span><span>{{ v }}%</span></div>
          <el-progress :percentage="v" :show-text="false" :stroke-width="8" color="#d29922"/>
        </div>
      </div>
      <div v-if="!Object.keys(data.topic_distribution || {}).length" class="muted">当前筛选下暂无已分析主题。</div>
    </div>
    <div class="panel">
      <h3>痛点 TOP <span class="muted" style="font-weight:400;font-size:12px">出现次数 · 柱状对比</span></h3>
      <div v-if="painBars.length" class="p05-pain-chart">
        <div v-for="(p, idx) in painBars" :key="p.pain + idx" class="p05-pain-row">
          <span class="p05-pain-rank">{{ idx + 1 }}</span>
          <span class="p05-pain-label" :title="p.pain">{{ p.pain }}</span>
          <div class="p05-pain-track"><div class="p05-pain-fill" :style="{ width: p.pct + '%' }"/></div>
          <span class="p05-pain-val">{{ p.count }}</span>
        </div>
      </div>
      <div v-else class="muted">当前筛选下暂无已标注痛点。</div>
    </div>

    <el-drawer v-model="detailDrawer" :title="detailDrawerTitle" direction="rtl" size="58%" class="p05-detail-drawer">
      <div class="p05-drawer-toolbar">
        <el-select v-model="sort" style="width:120px" size="small" @change="onFilterChange">
          <el-option label="按日期" value="review_date"/>
          <el-option label="按评分" value="rating"/>
          <el-option label="按严重度" value="severity"/>
        </el-select>
        <el-button size="small" @click="toggleOrder">{{ order === 'desc' ? '降序 ↓' : '升序 ↑' }}</el-button>
      </div>
      <el-table :data="data.samples" size="small" v-loading="loading" @sort-change="onSortChange" max-height="calc(100vh - 220px)">
        <el-table-column prop="review_date" label="日期" width="112" sortable="custom">
          <template #default="{row}"><span class="muted">{{ (row.review_date||'').slice(0,10) || '暂无数据' }}</span></template>
        </el-table-column>
        <el-table-column prop="rating" label="评分" width="72" sortable="custom">
          <template #default="{row}">{{ row.rating || '—' }}</template>
        </el-table-column>
        <el-table-column label="情感" width="86"><template #default="{row}">
          <el-tag v-if="row.sentiment" :type="row.sentiment==='positive'?'success':row.sentiment==='negative'?'danger':'info'" size="small">{{ SENT_CN[row.sentiment] || row.sentiment }}</el-tag>
          <span v-else class="muted">—</span>
        </template></el-table-column>
        <el-table-column prop="severity" label="严重度" width="88" sortable="custom">
          <template #default="{row}"><span :style="{color: SEV_COLOR[row.severity] || '#8b97a8'}">{{ row.severity || '—' }}</span></template>
        </el-table-column>
        <el-table-column label="站点" width="130">
          <template #default="{row}">
            <div>{{ row.site_name || row.domain || '—' }}</div>
            <div v-if="row.domain && row.domain !== row.site_name" class="muted" style="font-size:11px">{{ row.domain }}</div>
          </template>
        </el-table-column>
        <el-table-column label="产品" min-width="140">
          <template #default="{row}">
            <div>{{ row.product_title || '—' }}</div>
            <div v-if="row.category" class="muted" style="font-size:11px">{{ row.category }}</div>
          </template>
        </el-table-column>
        <el-table-column label="内容" min-width="200"><template #default="{row}">{{ row.content || '—' }}</template></el-table-column>
        <el-table-column label="主题" width="88"><template #default="{row}">{{ row.topic || '—' }}</template></el-table-column>
        <el-table-column label="痛点" width="120"><template #default="{row}">{{ row.pain_point || '—' }}</template></el-table-column>
      </el-table>
      <pager :total="data.samples_total || 0" :page="page" :size="size" @update:page="setPage" @update:size="setSize"/>
    </el-drawer>
  </div>`,
};

/* ---------- P07 竞品监控事件（Phase 1）---------- */
const SEVERITY_COLOR = { critical: '#f85149', high: '#d29922', medium: '#4f8cff', low: '#8b97a8' };
const EVENT_LABEL = {
  PRICE_DOWN: { text: '降价', type: 'danger' },
  PRICE_UP: { text: '涨价', type: 'warning' },
  PRODUCT_NEW: { text: '新上架', type: 'success' },
  PRODUCT_CHANGE: { text: '商品变化', type: 'primary' },
  PRODUCT_DELISTED: { text: '下架', type: 'info' },
};
const P07 = {
  setup() {
    const events = ref([]);
    const alerts = ref([]);
    const loading = ref(false);
    const allTypes = Object.keys(EVENT_LABEL);
    const types = ref(qList("p7_etype"));
    const severities = ref(qList("p7_sev"));
    /* 后端默认 status=open；空字符串表示全部状态 */
    const status = ref(qGet("p7_status", "open"));
    const keyword = ref(qGet("p7_q"));
    const range = ref({ days: qNum("p7_days", 0), start: qGet("p7_start"), end: qGet("p7_end") });
    const sort = ref(qGet("p7_sort", "detected_at") || "detected_at");
    const order = ref(qGet("p7_order", "desc") || "desc");
    const page = ref(1);
    const size = ref(qNum("p7_size", 20));
    const selection = ref([]);
    const countBase = ref([]);
    const rows = computed(() => pageSlice(events.value, page.value, size.value));
    const severityCounts = computed(() => {
      const c = { critical: 0, high: 0, medium: 0, low: 0 };
      countBase.value.forEach((e) => { c[e.severity] = (c[e.severity] || 0) + 1; });
      return c;
    });
    const chips = computed(() => {
      const out = [];
      if (types.value.length) out.push({ key: "etype", label: "事件：" + types.value.map((t) => EVENT_LABEL[t]?.text || t).join(" / ") });
      if (severities.value.length) out.push({ key: "sev", label: "严重度：" + severities.value.join(" / ") });
      if (status.value) out.push({ key: "status", label: "状态：" + ({ open: "未处理", acknowledged: "已确认", ignored: "已忽略" }[status.value] || status.value) });
      if (keyword.value.trim()) out.push({ key: "q", label: "关键词：" + keyword.value.trim() });
      if (range.value.start || range.value.end) out.push({ key: "range", label: "日期：" + (range.value.start || "…") + " ~ " + (range.value.end || "今天") });
      return out;
    });
    const syncUrl = () => qSet({
      p7_etype: types.value.join(","), p7_sev: severities.value.join(","), p7_status: status.value,
      p7_q: keyword.value.trim(), p7_sort: sort.value, p7_order: order.value, p7_size: size.value !== 20 ? size.value : "",
      p7_days: range.value.days || "", p7_start: range.value.start, p7_end: range.value.end,
    });
    const load = () => {
      loading.value = true;
      const qs = new URLSearchParams();
      if (types.value.length) qs.set("event_type", types.value.join(","));
      if (severities.value.length) qs.set("severity", severities.value.join(","));
      if (status.value) qs.set("status", status.value);
      if (keyword.value.trim()) qs.set("q", keyword.value.trim());
      if (range.value.start) qs.set("start", range.value.start);
      if (range.value.end) qs.set("end", range.value.end);
      qs.set("sort", sort.value);
      qs.set("order", order.value);
      qs.set("limit", "500");
      api.get("/api/competitor-events?" + qs.toString()).then((d) => (events.value = d)).finally(() => (loading.value = false));
      /* 严重度计数使用「不含严重度条件」的同范围数据，避免点选后其余卡片归零 */
      const countQs = new URLSearchParams(qs.toString());
      countQs.delete("severity");
      api.get("/api/competitor-events?" + countQs.toString()).then((d) => (countBase.value = d)).catch(() => {});
      api.get("/api/alerts?only_unacknowledged=true&limit=50").then((d) => (alerts.value = d)).catch(() => {});
    };
    const apply = () => { page.value = 1; syncUrl(); load(); };
    const toggleOrder = () => { order.value = order.value === "desc" ? "asc" : "desc"; apply(); };
    const quickHigh = () => { severities.value = ["critical", "high"]; status.value = "open"; apply(); };
    const toggleSeverity = (s) => {
      const i = severities.value.indexOf(s);
      if (i >= 0) severities.value.splice(i, 1); else severities.value.push(s);
      apply();
    };
    const removeChip = (key) => {
      if (key === "etype") types.value = [];
      else if (key === "sev") severities.value = [];
      else if (key === "status") status.value = "";
      else if (key === "q") keyword.value = "";
      else if (key === "range") range.value = { days: 0, start: "", end: "" };
      apply();
    };
    const resetFilters = () => {
      types.value = []; severities.value = []; status.value = "open"; keyword.value = "";
      range.value = { days: 0, start: "", end: "" }; sort.value = "detected_at"; order.value = "desc";
      apply();
    };
    const onSelection = (rowsSel) => { selection.value = rowsSel; };
    const batchAck = async () => {
      const targets = selection.value.filter((e) => e.status === "open");
      if (!targets.length) return ElMessage.warning("所选事件中没有未处理项");
      await Promise.all(targets.map((e) => api.post(`/api/competitor-events/${e.id}/acknowledge`)));
      ElMessage.success(`已批量确认 ${targets.length} 条事件`);
      selection.value = [];
      load();
    };
    const ack = (id) => api.post(`/api/competitor-events/${id}/acknowledge`).then(load);
    const ignore = (id) => api.post(`/api/competitor-events/${id}/ignore`).then(load);
    const ackAlert = (id) => api.post(`/api/alerts/${id}/acknowledge`).then(load);
    const triage = (id) => api.post(`/api/workflows/events/${id}/triage`).then((r) => {
      ElMessage.success(r.status === 'pending_approval' ? '已发起审批（机会中心 → 工作流审批）' : '已直通处置');
      load();
    }).catch(() => ElMessage.error('发起审批失败'));
    const evLabel = (t) => (EVENT_LABEL[t] ? EVENT_LABEL[t].text : t);
    const evType = (t) => (EVENT_LABEL[t] ? EVENT_LABEL[t].type : 'info');
    onMounted(load);
    return {
      events, rows, alerts, loading, types, severities, status, keyword, range, sort, order,
      page, size, selection, allTypes, severityCounts, chips, load, apply, toggleOrder, quickHigh,
      toggleSeverity, removeChip, resetFilters, onSelection, batchAck, ack, ignore, ackAlert, triage,
      evLabel, evType, SEVERITY_COLOR, EVENT_LABEL,
      setPage: (v) => { page.value = v; },
      setSize: (v) => { size.value = v; page.value = 1; },
    };
  },
  template: `
  <div>
    <h2 class="page-title">竞品监控事件</h2>
    <div class="panel">
      <h3>筛选条件（多选类型/严重度 + 状态 + 时间 + 关键词）</h3>
      <div class="filter-bar">
        <el-select v-model="types" multiple collapse-tags collapse-tags-tooltip clearable placeholder="事件类型（可多选）" style="width:220px" @change="apply">
          <el-option v-for="(v,k) in EVENT_LABEL" :key="k" :label="v.text" :value="k"/>
        </el-select>
        <el-select v-model="severities" multiple collapse-tags clearable placeholder="严重度（可多选）" style="width:190px" @change="apply">
          <el-option v-for="s in ['critical','high','medium','low']" :key="s" :label="s" :value="s"/>
        </el-select>
        <el-select v-model="status" placeholder="状态" style="width:140px" @change="apply">
          <el-option label="未处理(open)" value="open"/>
          <el-option label="已确认" value="acknowledged"/>
          <el-option label="已忽略" value="ignored"/>
          <el-option label="全部状态" value=""/>
        </el-select>
        <range-picker v-model="range" @update:model-value="apply"/>
        <el-input v-model="keyword" placeholder="搜索变化摘要" clearable style="width:190px" @change="apply" @keyup.enter="apply"/>
        <el-select v-model="sort" style="width:132px" @change="apply">
          <el-option label="按检测时间" value="detected_at"/>
          <el-option label="按严重度" value="severity"/>
          <el-option label="按事件类型" value="event_type"/>
        </el-select>
        <el-button size="small" @click="toggleOrder">{{ order === 'desc' ? '降序 ↓' : '升序 ↑' }}</el-button>
        <el-button size="small" type="warning" plain @click="quickHigh">高优先</el-button>
      </div>
      <filter-chips :items="chips" :total="events.length" @remove="removeChip" @clear="resetFilters"/>
    </div>
    <div class="stat-grid">
      <div class="stat-card clickable" :class="{active: severities.includes('critical')}" @click="toggleSeverity('critical')"><div class="label">Critical</div><div class="num" style="color:#f85149">{{ severityCounts.critical }}</div></div>
      <div class="stat-card clickable" :class="{active: severities.includes('high')}" @click="toggleSeverity('high')"><div class="label">High</div><div class="num" style="color:#d29922">{{ severityCounts.high }}</div></div>
      <div class="stat-card clickable" :class="{active: severities.includes('medium')}" @click="toggleSeverity('medium')"><div class="label">Medium</div><div class="num" style="color:#4f8cff">{{ severityCounts.medium }}</div></div>
      <div class="stat-card clickable" :class="{active: severities.includes('low')}" @click="toggleSeverity('low')"><div class="label">Low</div><div class="num" style="color:#8b97a8">{{ severityCounts.low }}</div></div>
    </div>
    <div class="panel">
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px">
        <h3 style="margin:0">事件列表（{{ events.length }} 条）</h3>
        <div>
          <el-button size="small" :disabled="!selection.length" @click="batchAck">批量确认（{{ selection.length }}）</el-button>
          <el-button size="small" @click="load">刷新</el-button>
        </div>
      </div>
      <el-table :data="rows" v-loading="loading" size="small" @selection-change="onSelection">
        <el-table-column type="selection" width="42"/>
        <el-table-column prop="detected_at" label="检测时间" width="160"><template #default="{row}"><span class="muted">{{ (row.detected_at||'').slice(0,19).replace('T',' ') }}</span></template></el-table-column>
        <el-table-column label="竞品" width="150"><template #default="{row}">{{ row.competitor_name || ('#' + row.competitor_id) }}</template></el-table-column>
        <el-table-column prop="event_type" label="事件" width="110"><template #default="{row}"><el-tag size="small" :type="evType(row.event_type)">{{ evLabel(row.event_type) }}</el-tag></template></el-table-column>
        <el-table-column prop="severity" label="严重度" width="100"><template #default="{row}"><span :style="{color: SEVERITY_COLOR[row.severity], fontWeight:'600'}">{{ row.severity }}</span></template></el-table-column>
        <el-table-column label="商品" min-width="180"><template #default="{row}">
          <div>{{ row.product_title || '—' }}</div>
          <div v-if="row.product_id" class="muted" style="font-size:11px">商品 #{{ row.product_id }}</div>
        </template></el-table-column>
        <el-table-column prop="change_summary" label="变化摘要" min-width="260" show-overflow-tooltip/>
        <el-table-column label="状态" width="90"><template #default="{row}">
          <el-tag size="small" :type="row.status==='open'?'warning':row.status==='acknowledged'?'success':'info'">{{ row.status }}</el-tag>
        </template></el-table-column>
        <el-table-column label="操作" width="200">
          <template #default="{row}">
            <el-button size="small" type="primary" text @click="ack(row.id)">确认</el-button>
            <el-button size="small" text @click="ignore(row.id)">忽略</el-button>
            <el-button size="small" type="warning" text @click="triage(row.id)">审批处置</el-button>
          </template>
        </el-table-column>
      </el-table>
      <pager :total="events.length" :page="page" :size="size" @update:page="setPage" @update:size="setSize"/>
    </div>
    <div class="panel"><h3>未确认告警（{{ alerts.length }}）· <span class="muted">推送通道暂未接入，站内展示</span></h3>
      <el-table :data="alerts" size="small">
        <el-table-column prop="created_at" label="时间" width="170"><template #default="{row}"><span class="muted">{{ (row.created_at||'').slice(0,19).replace('T',' ') }}</span></template></el-table-column>
        <el-table-column prop="alert_level" label="级别" width="90"><template #default="{row}"><span :style="{color: SEVERITY_COLOR[row.alert_level], fontWeight:'600'}">{{ row.alert_level }}</span></template></el-table-column>
        <el-table-column prop="title" label="告警" min-width="300"/>
        <el-table-column prop="event_id" label="事件" width="80"/>
        <el-table-column label="操作" width="110"><template #default="{row}">
          <el-button size="small" type="primary" text @click="ackAlert(row.id)">确认</el-button>
        </template></el-table-column>
      </el-table>
    </div>
  </div>`,
};

/* ---------- P08 用户需求中心（Phase 2）---------- */
const P08 = {
  setup() {
    const centers = ref({ total_reviews: 0, analyzed_unique: 0, duplicate_excluded: 0, major_topic_distribution: {}, major_topic_system: {}, top_pain_points: [], pain_trends: {}, features_requested: [] });
    const items = ref([]);
    const detail = ref(null);
    const loading = ref(false);
    const detailLoading = ref(false);
    const statusCounts = ref({});
    const categoryCounts = ref({});
    const status = ref(qGet("p8_status", ""));
    const category = ref(qGet("p8_cat"));
    const scoreBand = ref(qGet("p8_band"));
    const keyword = ref(qGet("p8_q"));
    const sort = ref(qGet("p8_sort", "score") || "score");
    const order = ref(qGet("p8_order", "desc") || "desc");
    const page = ref(1);
    const size = ref(qNum("p8_size", 20));
    const BANDS = [
      { v: "high", label: "高需求 ≥60", min: 60, max: null },
      { v: "mid", label: "中需求 40–59", min: 40, max: 59 },
      { v: "low", label: "低需求 <40", min: null, max: 39 },
    ];
    const band = computed(() => BANDS.find((b) => b.v === scoreBand.value));
    const rows = computed(() => pageSlice(items.value, page.value, size.value));
    const majorCN = (k) => (centers.value.major_topic_system && centers.value.major_topic_system[k]) || k;
    const loadCenters = () => api.get('/api/voc/centers').then((d) => (centers.value = d)).catch(() => {});
    const loadItems = () => {
      loading.value = true;
      const qs = new URLSearchParams();
      if (status.value) qs.set("status", status.value);
      if (category.value) qs.set("category", category.value);
      if (band.value?.min != null) qs.set("min_score", band.value.min);
      if (band.value?.max != null) qs.set("max_score", band.value.max);
      if (keyword.value.trim()) qs.set("q", keyword.value.trim());
      qs.set("sort", sort.value);
      qs.set("order", order.value);
      api.get('/api/demand-candidates?' + qs.toString()).then((d) => {
        items.value = d.items || [];
        statusCounts.value = d.status_counts || {};
        categoryCounts.value = d.category_counts || {};
      }).finally(() => (loading.value = false));
    };
    const syncUrl = () => qSet({
      p8_status: status.value, p8_cat: category.value, p8_band: scoreBand.value, p8_q: keyword.value.trim(),
      p8_sort: sort.value, p8_order: order.value, p8_size: size.value !== 20 ? size.value : "",
    });
    const apply = () => { page.value = 1; syncUrl(); loadItems(); };
    const chips = computed(() => {
      const out = [];
      if (status.value) out.push({ key: "status", label: "状态：" + status.value });
      if (category.value) out.push({ key: "cat", label: "类别：" + majorCN(category.value) });
      if (band.value) out.push({ key: "band", label: "评分：" + band.value.label });
      if (keyword.value.trim()) out.push({ key: "q", label: "关键词：" + keyword.value.trim() });
      return out;
    });
    const removeChip = (key) => {
      if (key === "status") status.value = "";
      else if (key === "cat") category.value = "";
      else if (key === "band") scoreBand.value = "";
      else if (key === "q") keyword.value = "";
      apply();
    };
    const resetFilters = () => {
      status.value = ""; category.value = ""; scoreBand.value = ""; keyword.value = "";
      sort.value = "score"; order.value = "desc"; apply();
    };
    const toggleOrder = () => { order.value = order.value === "desc" ? "asc" : "desc"; apply(); };
    const generate = () => api.post('/api/demand-candidates/generate').then((r) => {
      ElMessage.success(`需求候选：新增 ${r.created}，更新 ${r.updated}（窗口 ${r.window_days} 天）`);
      loadItems();
    });
    const openDetail = (row) => {
      detailLoading.value = true;
      detail.value = { ...row, evidence: [] };
      api.get('/api/demand-candidates/' + row.id).then((d) => (detail.value = d)).finally(() => (detailLoading.value = false));
    };
    const setStatus = (row, s) => api.post(`/api/demand-candidates/${row.id}/${s}`).then(() => { loadItems(); if (detail.value && detail.value.id === row.id) assignStatus(row.id, s); });
    const assignStatus = (id, s) => { detail.value.status = s; };
    const genRationale = (row) => api.post(`/api/demand-candidates/${row.id}/rationale`).then((r) => {
      ElMessage.success(`解释已生成（来源：${r.source}）`);
      if (detail.value && detail.value.id === row.id) detail.value.rationale = r.rationale;
    });
    const genRationaleAll = () => api.post('/api/demand-candidates/rationale').then((r) => {
      ElMessage.success(`已补 ${r.generated} 条解释（LLM ${r.llm} / 规则 ${r.rules_fallback}）`);
      loadItems();
    });
    onMounted(() => { loadCenters(); loadItems(); });
    return {
      centers, items, rows, detail, loading, detailLoading, majorCN, loadItems, loadCenters, generate,
      openDetail, setStatus, genRationale, genRationaleAll, statusCounts, categoryCounts, status,
      category, scoreBand, keyword, sort, order, page, size, band, BANDS, chips, apply, removeChip,
      resetFilters, toggleOrder,
      setPage: (v) => { page.value = v; },
      setSize: (v) => { size.value = v; page.value = 1; },
    };
  },
  template: `
  <div>
    <h2 class="page-title">用户需求中心</h2>
    <div style="margin-bottom:12px">
      <el-button type="primary" @click="generate">从评论生成需求候选（幂等）</el-button>
      <el-button @click="genRationaleAll">补全需求解释（不补评分）</el-button>
      <el-button @click="loadCenters(); loadItems()">刷新</el-button>
    </div>
    <div class="panel">
      <h3>筛选条件（状态 / 类别 / 需求分区间 / 关键词）</h3>
      <div class="filter-bar">
        <el-select v-model="status" placeholder="全部状态" clearable style="width:150px" @change="apply">
          <el-option label="draft（待评审）" value="draft"/>
          <el-option label="confirmed（已确认）" value="confirmed"/>
          <el-option label="rejected（已驳回）" value="rejected"/>
          <el-option label="archived（已归档）" value="archived"/>
        </el-select>
        <el-select v-model="category" placeholder="全部类别" clearable filterable style="width:180px" @change="apply">
          <el-option v-for="(v,k) in categoryCounts" :key="k" :label="majorCN(k) + '（' + v + '）'" :value="k"/>
        </el-select>
        <el-select v-model="scoreBand" placeholder="需求分区间" clearable style="width:160px" @change="apply">
          <el-option v-for="b in BANDS" :key="b.v" :label="b.label" :value="b.v"/>
        </el-select>
        <el-input v-model="keyword" placeholder="搜索需求标题 / 描述" clearable style="width:220px" @change="apply" @keyup.enter="apply"/>
        <el-select v-model="sort" style="width:140px" @change="apply">
          <el-option label="按需求分" value="score"/>
          <el-option label="按评论数" value="reviews"/>
          <el-option label="按涉及商品" value="products"/>
        </el-select>
        <el-button size="small" @click="toggleOrder">{{ order === 'desc' ? '降序 ↓' : '升序 ↑' }}</el-button>
      </div>
      <filter-chips :items="chips" :total="items.length" @remove="removeChip" @clear="resetFilters"/>
    </div>
    <div class="stat-grid">
      <div class="stat-card clickable" :class="{active: !status}" @click="status=''; apply()"><div class="label">全部候选</div><div class="num">{{ Object.values(statusCounts).reduce((a,b)=>a+b,0) }}</div></div>
      <div class="stat-card clickable" :class="{active: status==='draft'}" @click="status='draft'; apply()"><div class="label">待评审 draft</div><div class="num">{{ statusCounts.draft || 0 }}</div></div>
      <div class="stat-card clickable" :class="{active: status==='confirmed'}" @click="status='confirmed'; apply()"><div class="label">已确认</div><div class="num" style="color:#3fb950">{{ statusCounts.confirmed || 0 }}</div></div>
      <div class="stat-card clickable" :class="{active: status==='rejected'}" @click="status='rejected'; apply()"><div class="label">已驳回</div><div class="num" style="color:#f85149">{{ statusCounts.rejected || 0 }}</div></div>
    </div>
    <div class="stat-grid">
      <div class="stat-card"><div class="label">已分析评论（去重后）</div><div class="num">{{ centers.analyzed_unique }}</div></div>
      <div class="stat-card"><div class="label">评论总数</div><div class="num">{{ centers.total_reviews }}</div></div>
      <div class="stat-card"><div class="label">重复评论剔除</div><div class="num">{{ centers.duplicate_excluded }}</div></div>
      <div class="stat-card"><div class="label">当前筛选命中</div><div class="num">{{ items.length }}</div></div>
    </div>
    <div class="panel"><h3>一级主题分布（§4.4 三级主题体系）</h3>
      <div v-for="(v,k) in centers.major_topic_distribution" :key="k" style="margin:8px 0">
        <div style="display:flex;justify-content:space-between"><span>{{ majorCN(k) }}</span><span>{{ v }}</span></div>
        <el-progress :percentage="centers.analyzed_unique ? Math.round(v / centers.analyzed_unique * 100) : 0" :show-text="false" color="#4f8cff"/>
      </div>
    </div>
    <div class="panel"><h3>痛点 TOP 与近 6 个月趋势</h3>
      <el-table :data="centers.top_pain_points" size="small">
        <el-table-column prop="pain" label="痛点" min-width="220"/>
        <el-table-column prop="count" label="提及次数" width="100"/>
        <el-table-column label="月度趋势" min-width="240"><template #default="{row}">
          <el-tag v-for="(c,m) in (centers.pain_trends[row.pain]||{})" :key="m" size="small" effect="plain" style="margin:2px">{{ m }}:{{ c }}</el-tag>
          <span v-if="!(centers.pain_trends[row.pain]&&Object.keys(centers.pain_trends[row.pain]).length)" class="muted">期内无日期可统计</span>
        </template></el-table-column>
      </el-table>
    </div>
    <div class="panel"><h3>功能需求（feature_request）</h3>
      <div v-if="centers.features_requested.length">
        <el-tag v-for="f in centers.features_requested" :key="f.request" style="margin:3px" effect="plain">{{ f.request }} ×{{ f.count }}</el-tag>
      </div>
      <div v-else class="muted">暂无（评论分析产出 feature_request 后展示）</div>
    </div>
    <div class="panel"><h3>需求候选列表（{{ items.length }} 条 · 确定性评分 0–100，人工评审）</h3>
      <el-table :data="rows" v-loading="loading" size="small" @row-click="openDetail" style="cursor:pointer">
        <el-table-column prop="demand_score" label="需求分" width="110"><template #default="{row}">
          <el-progress :percentage="Math.round(row.demand_score)" :stroke-width="10" :color="row.demand_score >= 60 ? '#3fb950' : row.demand_score >= 40 ? '#d29922' : '#8b97a8'"/>
        </template></el-table-column>
        <el-table-column prop="title" label="需求" min-width="220"/>
        <el-table-column label="类别" width="110"><template #default="{row}">{{ majorCN(row.category) }}</template></el-table-column>
        <el-table-column prop="source_count" label="评论数" width="80"/>
        <el-table-column prop="affected_product_count" label="涉及商品" width="90"/>
        <el-table-column label="状态" width="100"><template #default="{row}">
          <el-tag size="small" :type="row.status==='confirmed'?'success':row.status==='rejected'?'danger':row.status==='archived'?'info':'warning'">{{ row.status }}</el-tag>
        </template></el-table-column>
        <el-table-column label="评审" width="180"><template #default="{row}">
          <el-button size="small" type="success" text @click.stop="setStatus(row,'confirm')">确认</el-button>
          <el-button size="small" type="danger" text @click.stop="setStatus(row,'reject')">驳回</el-button>
          <el-button size="small" text @click.stop="setStatus(row,'archive')">归档</el-button>
        </template></el-table-column>
      </el-table>
      <pager :total="items.length" :page="page" :size="size" @update:page="setPage" @update:size="setSize"/>
      <div class="muted" style="margin-top:8px">点击行查看证据（可追溯到原始评论）；评分公式：Frequency×0.30 + Growth×0.25 + Severity×0.25 + Coverage×0.20（LLM 仅解释不改分）</div>
    </div>
    <el-drawer :model-value="!!detail" size="46%" @close="detail=null">
      <h3 style="margin-top:0">{{ detail && detail.title }}</h3>
      <div v-if="detail" v-loading="detailLoading">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="需求分"><b>{{ detail.demand_score }}</b></el-descriptions-item>
          <el-descriptions-item label="状态">{{ detail.status }}</el-descriptions-item>
          <el-descriptions-item label="出现频率">{{ (detail.frequency_score ?? '-') }}</el-descriptions-item>
          <el-descriptions-item label="增长趋势">{{ (detail.growth_score ?? '-') }}</el-descriptions-item>
          <el-descriptions-item label="严重程度">{{ (detail.severity_score ?? '-') }}</el-descriptions-item>
          <el-descriptions-item label="市场覆盖">{{ (detail.coverage_score ?? '-') }}</el-descriptions-item>
        </el-descriptions>
        <p class="muted">{{ detail.description }}</p>
        <div class="panel" style="margin:12px 0">
          <div style="display:flex;justify-content:space-between;align-items:center">
            <h4 style="margin:0">需求解释（只解释得分，不改分）</h4>
            <el-button size="small" text type="primary" @click="genRationale(detail)">生成/刷新</el-button>
          </div>
          <p v-if="detail.rationale">{{ detail.rationale }}</p>
          <p v-else class="muted">暂无解释，点击「生成/刷新」或工具栏「补全需求解释」。</p>
        </div>
        <h4>评论证据（{{ (detail.evidence||[]).length }}）</h4>
        <el-table :data="detail.evidence" size="small">
          <el-table-column prop="rating" label="评分" width="60"/>
          <el-table-column prop="sentiment" label="情感" width="90"><template #default="{row}"><el-tag :type="row.sentiment==='positive'?'success':row.sentiment==='negative'?'danger':'info'" size="small">{{ row.sentiment }}</el-tag></template></el-table-column>
          <el-table-column prop="content" label="内容" min-width="200"><template #default="{row}">{{ row.content }}</template></el-table-column>
          <el-table-column prop="review_date" label="日期" width="110"><template #default="{row}"><span class="muted">{{ (row.review_date||'').slice(0,10) }}</span></template></el-table-column>
        </el-table>
        <div v-if="detail.evidence_truncated" class="muted">仅展示前 20 条证据，完整 {{ detail.source_count }} 条见 API。</div>
      </div>
    </el-drawer>
  </div>`,
};

/* ---------- P09 商业机会中心（Phase 3）---------- */
const P09 = {
  setup() {
    const items = ref([]);
    const loading = ref(false);
    const detail = ref(null);
    const drawer = ref(false);
    const report = ref(null);
    const form = reactive({ expected_units: null, selling_price: null, unit_cost_ratio: null, ad_cost_per_unit: null });
    const runs = ref([]);
    const runDetail = ref(null);
    // §5.8 验证实验：列表 / 新建 / 结果回填
    const experiments = ref([]);
    const expForm = reactive({ hypothesis: '', metric: '', target_value: null, notes: '' });
    const finishForm = reactive({ id: null, actual_value: null, result: 'passed', notes: '' });
    const loadExperiments = () => {
      if (!detail.value) return;
      api.get(`/api/opportunities/${detail.value.id}/experiments`)
        .then((d) => (experiments.value = d.items || [])).catch(() => (experiments.value = []));
    };
    const addExperiment = () => {
      if (!detail.value || !expForm.hypothesis.trim()) return ElMessage.warning('请填写验证假设');
      const payload = { hypothesis: expForm.hypothesis, metric: expForm.metric, notes: expForm.notes };
      if (expForm.target_value !== null && expForm.target_value !== '') payload.target_value = Number(expForm.target_value);
      api.post(`/api/opportunities/${detail.value.id}/experiments`, payload).then(() => {
        ElMessage.success('已新建验证实验');
        expForm.hypothesis = ''; expForm.metric = ''; expForm.target_value = null; expForm.notes = '';
        loadExperiments();
      }).catch(() => ElMessage.error('新建失败'));
    };
    const openFinish = (row) => Object.assign(finishForm, {
      id: row.id, actual_value: row.actual_value,
      result: row.result === 'running' ? 'passed' : row.result, notes: row.notes || '',
    });
    const finishExperiment = () => {
      if (!finishForm.id) return;
      const payload = { result: finishForm.result, notes: finishForm.notes || null };
      if (finishForm.actual_value !== null && finishForm.actual_value !== '') payload.actual_value = Number(finishForm.actual_value);
      api.post(`/api/experiments/${finishForm.id}/finish`, payload).then(() => {
        ElMessage.success('实验结果已回填');
        finishForm.id = null;
        loadExperiments();
      }).catch(() => ElMessage.error('回填失败'));
    };
    const resultTag = (r) => (r === 'passed' ? 'success' : r === 'failed' ? 'danger' : r === 'running' ? 'warning' : 'info');

    const loadRuns = (status = 'pending_approval') => api.get('/api/workflows/runs' + (status ? '?status=' + status : '')).then((d) => (runs.value = d.items)).catch(() => {});
    const openRun = (row) => api.get('/api/workflows/runs/' + row.id).then((d) => (runDetail.value = d)).catch(() => {});
    const startRun = () => api.post('/api/workflows/opportunities/generate').then((r) => {
      if (r.status === 'pending_approval') ElMessage.success('已生成审批预览，等待人工审批');
      else ElMessage.success(`直通执行：新增 ${r.result?.created ?? 0}，更新 ${r.result?.updated ?? 0}`);
      loadRuns(); loadItems();
    }).catch(() => ElMessage.error('启动失败（若无可分析数据会停在预览）'));
    const decideRun = (row, action) => api.post(`/api/workflows/runs/${row.id}/${action}`, { actor: 'console', note: '' }).then(() => {
      ElMessage.success(action === 'approve' ? '已通过并执行' : '已驳回（未写业务数据）');
      runDetail.value = null; loadRuns(); loadItems();
    }).catch(() => ElMessage.error('仅待审批状态可操作'));

    const statusCounts = ref({});
    const categoryCounts = ref({});
    const status = ref(qGet("p9_status", ""));
    const category = ref(qGet("p9_cat"));
    const scoreBand = ref(qGet("p9_band"));
    const confBand = ref(qGet("p9_conf"));
    const keyword = ref(qGet("p9_q"));
    const sort = ref(qGet("p9_sort", "score") || "score");
    const order = ref(qGet("p9_order", "desc") || "desc");
    const page = ref(1);
    const size = ref(qNum("p9_size", 20));
    const BANDS = [
      { v: "high", label: "机会分 ≥70", min: 70 },
      { v: "mid", label: "机会分 50–69", min: 50, max: 69 },
      { v: "low", label: "机会分 <50", max: 49 },
    ];
    const CONFS = [{ v: "high", label: "置信度 ≥60%", min: 0.6 }];
    const band = computed(() => BANDS.find((b) => b.v === scoreBand.value));
    const conf = computed(() => CONFS.find((c) => c.v === confBand.value));
    const rows = computed(() => pageSlice(items.value, page.value, size.value));
    const loadItems = () => {
      loading.value = true;
      const qs = new URLSearchParams();
      if (status.value) qs.set("status", status.value);
      if (category.value) qs.set("category", category.value);
      if (band.value?.min != null) qs.set("min_score", band.value.min);
      if (band.value?.max != null) qs.set("max_score", band.value.max);
      if (conf.value?.min != null) qs.set("min_confidence", conf.value.min);
      if (keyword.value.trim()) qs.set("q", keyword.value.trim());
      qs.set("sort", sort.value);
      qs.set("order", order.value);
      api.get('/api/opportunities?' + qs.toString())
        .then((d) => {
          items.value = d.items || [];
          statusCounts.value = d.status_counts || {};
          categoryCounts.value = d.category_counts || {};
        }).finally(() => (loading.value = false));
    };
    const syncUrl = () => qSet({
      p9_status: status.value, p9_cat: category.value, p9_band: scoreBand.value, p9_conf: confBand.value,
      p9_q: keyword.value.trim(), p9_sort: sort.value, p9_order: order.value, p9_size: size.value !== 20 ? size.value : "",
    });
    const apply = () => { page.value = 1; syncUrl(); loadItems(); };
    const toggleOrder = () => { order.value = order.value === "desc" ? "asc" : "desc"; apply(); };
    const chips = computed(() => {
      const out = [];
      if (status.value) out.push({ key: "status", label: "状态：" + status.value });
      if (category.value) out.push({ key: "cat", label: "类目：" + category.value });
      if (band.value) out.push({ key: "band", label: band.value.label });
      if (conf.value) out.push({ key: "conf", label: conf.value.label });
      if (keyword.value.trim()) out.push({ key: "q", label: "关键词：" + keyword.value.trim() });
      return out;
    });
    const removeChip = (key) => {
      if (key === "status") status.value = "";
      else if (key === "cat") category.value = "";
      else if (key === "band") scoreBand.value = "";
      else if (key === "conf") confBand.value = "";
      else if (key === "q") keyword.value = "";
      apply();
    };
    const resetFilters = () => {
      status.value = ""; category.value = ""; scoreBand.value = ""; confBand.value = ""; keyword.value = "";
      sort.value = "score"; order.value = "desc"; apply();
    };
    const generate = () => api.post('/api/opportunities/generate').then((r) => {
      ElMessage.success(`机会候选：新增 ${r.created}，更新 ${r.updated}，归档 ${r.archived_zombie_drafts}`);
      loadItems();
    }).catch(() => ElMessage.error('生成失败（请确认已有商品/需求候选数据）'));
    const openDetail = (row) => {
      report.value = null;
      api.get('/api/opportunities/' + row.id).then((d) => {
        detail.value = d;
        drawer.value = true;
        const a = d.assumptions || {};
        form.expected_units = a.expected_units ?? null;
        form.selling_price = a.selling_price ?? null;
        form.unit_cost_ratio = a.unit_cost_ratio ?? null;
        form.ad_cost_per_unit = a.ad_cost_per_unit ?? null;
        loadExperiments();
      });
    };
    const setStatus = (row, status) => api.post(`/api/opportunities/${row.id}/review`, { status })
      .then(() => { ElMessage.success('已更新评审状态'); loadItems(); if (detail.value && detail.value.id === row.id) detail.value.status = status; });
    const loadReport = () => api.get(`/api/opportunities/${detail.value.id}/report`).then((d) => (report.value = d));
    const evaluate = () => {
      const payload = {};
      for (const [k, v] of Object.entries(form)) if (v !== null && v !== '') payload[k] = Number(v);
      api.post(`/api/opportunities/${detail.value.id}/evaluate`, payload).then((d) => {
        detail.value.economics = d.economics;
        detail.value.total_score = d.total_score;
        detail.value.data_coverage = d.data_coverage;
        detail.value.confidence = d.confidence;
        ElMessage.success('测算假设已更新并重算');
        loadItems();
      });
    };
    const scoreColor = (v) => (v >= 70 ? '#3fb950' : v >= 50 ? '#d29922' : '#8b97a8');
    const pct = (v) => Math.round((v || 0) * 100);
    onMounted(() => { loadItems(); loadRuns(); });
    return { items, rows, loading, detail, drawer, report, form, runs, runDetail, experiments, expForm, finishForm,
      loadItems, loadRuns, openRun, startRun, decideRun, generate, openDetail, setStatus, loadReport, evaluate,
      loadExperiments, addExperiment, openFinish, finishExperiment, resultTag, scoreColor, pct,
      statusCounts, categoryCounts, status, category, scoreBand, confBand, keyword, sort, order, page, size,
      band, conf, BANDS, CONFS, chips, apply, removeChip, resetFilters, toggleOrder,
      setPage: (v) => { page.value = v; },
      setSize: (v) => { size.value = v; page.value = 1; } };
  },
  template: `
  <div>
    <h2 class="page-title">商业机会中心</h2>
    <div style="margin-bottom:12px">
      <el-button type="primary" @click="generate">从多源信号生成机会候选（幂等）</el-button>
      <el-button @click="loadItems">刷新</el-button>
    </div>
    <div class="panel">
      <h3>筛选条件（状态 / 类目 / 机会分 / 置信度 / 关键词）</h3>
      <div class="filter-bar">
        <el-select v-model="status" placeholder="全部状态" clearable style="width:150px" @change="apply">
          <el-option label="draft（待评审）" value="draft"/>
          <el-option label="confirmed（已确认）" value="confirmed"/>
          <el-option label="validated（已验证）" value="validated"/>
          <el-option label="rejected（已驳回）" value="rejected"/>
          <el-option label="archived（已归档）" value="archived"/>
        </el-select>
        <el-select v-model="category" placeholder="全部类目" clearable filterable style="width:170px" @change="apply">
          <el-option v-for="(v,k) in categoryCounts" :key="k" :label="k + '（' + v + '）'" :value="k"/>
        </el-select>
        <el-select v-model="scoreBand" placeholder="机会分区间" clearable style="width:160px" @change="apply">
          <el-option v-for="b in BANDS" :key="b.v" :label="b.label" :value="b.v"/>
        </el-select>
        <el-select v-model="confBand" placeholder="置信度" clearable style="width:160px" @change="apply">
          <el-option v-for="c in CONFS" :key="c.v" :label="c.label" :value="c.v"/>
        </el-select>
        <el-input v-model="keyword" placeholder="搜索机会标题 / 说明" clearable style="width:220px" @change="apply" @keyup.enter="apply"/>
        <el-select v-model="sort" style="width:140px" @change="apply">
          <el-option label="按机会分" value="score"/>
          <el-option label="按置信度" value="confidence"/>
          <el-option label="按证据数" value="evidence"/>
        </el-select>
        <el-button size="small" @click="toggleOrder">{{ order === 'desc' ? '降序 ↓' : '升序 ↑' }}</el-button>
      </div>
      <filter-chips :items="chips" :total="items.length" @remove="removeChip" @clear="resetFilters"/>
    </div>
    <div class="stat-grid">
      <div class="stat-card clickable" :class="{active: !status}" @click="status=''; apply()"><div class="label">全部候选</div><div class="num">{{ Object.values(statusCounts).reduce((a,b)=>a+b,0) }}</div></div>
      <div class="stat-card clickable" :class="{active: status==='draft'}" @click="status='draft'; apply()"><div class="label">待评审 draft</div><div class="num">{{ statusCounts.draft || 0 }}</div></div>
      <div class="stat-card clickable" :class="{active: status==='confirmed'}" @click="status='confirmed'; apply()"><div class="label">已确认</div><div class="num" style="color:#3fb950">{{ statusCounts.confirmed || 0 }}</div></div>
      <div class="stat-card clickable" :class="{active: confBand==='high'}" @click="confBand = confBand==='high' ? '' : 'high'; apply()"><div class="label">高置信（≥60%）</div><div class="num">{{ items.filter(i => i.confidence >= 0.6).length }}</div></div>
    </div>
    <div class="panel"><h3>工作流审批（Phase 4 · 关键步骤 checkpoint，通过才落库）</h3>
      <div style="margin-bottom:8px">
        <el-button size="small" type="warning" @click="startRun">机会生成 → 停在审批（只读预览）</el-button>
        <el-button size="small" @click="loadRuns()">待审批</el-button>
        <el-button size="small" @click="loadRuns('')">全部运行</el-button>
      </div>
      <el-table :data="runs" size="small" @row-click="openRun" style="cursor:pointer">
        <el-table-column prop="id" label="#" width="60"/>
        <el-table-column label="工作流" width="200"><template #default="{row}">{{ row.workflow }}</template></el-table-column>
        <el-table-column label="预览摘要" min-width="240"><template #default="{row}">{{ row.preview.summary || row.result.error || '—' }}</template></el-table-column>
        <el-table-column label="状态" width="130"><template #default="{row}">
          <el-tag size="small" :type="row.status==='completed'?'success':row.status==='rejected'?'danger':row.status==='failed'?'danger':'warning'">{{ row.status }}</el-tag>
        </template></el-table-column>
        <el-table-column label="时间" width="160"><template #default="{row}"><span class="muted">{{ (row.created_at||'').slice(0,19).replace('T',' ') }}</span></template></el-table-column>
        <el-table-column label="审批" width="160"><template #default="{row}">
          <template v-if="row.status==='pending_approval'">
            <el-button size="small" type="success" text @click.stop="decideRun(row,'approve')">通过</el-button>
            <el-button size="small" type="danger" text @click.stop="decideRun(row,'reject')">驳回</el-button>
          </template>
          <span v-else class="muted">—</span>
        </template></el-table-column>
      </el-table>
      <div v-if="runDetail" class="panel" style="margin-top:10px">
        <div style="display:flex;justify-content:space-between;align-items:center">
          <h4 style="margin:0">运行 #{{ runDetail.id }} · {{ runDetail.status }}</h4>
          <el-button size="small" text @click="runDetail=null">关闭</el-button>
        </div>
        <p class="muted">{{ runDetail.preview.summary }}</p>
        <el-table v-if="(runDetail.preview.items||[]).length" :data="runDetail.preview.items" size="small" max-height="240">
          <el-table-column prop="title" label="候选机会" min-width="200"/>
          <el-table-column prop="total_score" label="机会分" width="90"/>
          <el-table-column label="置信度" width="90"><template #default="{row}">{{ pct(row.confidence) }}%</template></el-table-column>
          <el-table-column prop="evidence_count" label="证据" width="70"/>
        </el-table>
        <el-table :data="runDetail.steps" size="small" style="margin-top:8px">
          <el-table-column prop="step" label="步骤" width="100"/>
          <el-table-column prop="status" label="状态" width="120"/>
          <el-table-column prop="summary" label="说明" min-width="240"/>
        </el-table>
      </div>
      <div class="muted" style="margin-top:8px">准备阶段只读（不写机会表）；通过后才执行落库，驳回不产生任何业务写入。旧接口「从多源信号生成机会候选」保持直通。</div>
    </div>
    <div class="panel"><h3>机会列表（{{ items.length }} 条 · 确定性评分 0–100 · 缺失分项按可用权重归一）</h3>
      <el-table :data="rows" v-loading="loading" size="small" @row-click="openDetail" style="cursor:pointer">
        <el-table-column label="机会分" width="110"><template #default="{row}">
          <el-progress :percentage="Math.round(row.total_score)" :stroke-width="10" :color="scoreColor(row.total_score)"/>
        </template></el-table-column>
        <el-table-column prop="title" label="机会" min-width="220"/>
        <el-table-column prop="category" label="类目" width="130"/>
        <el-table-column label="数据覆盖" width="90"><template #default="{row}">{{ pct(row.data_coverage) }}%</template></el-table-column>
        <el-table-column label="置信度" width="90"><template #default="{row}">{{ pct(row.confidence) }}%</template></el-table-column>
        <el-table-column prop="evidence_count" label="证据" width="70"/>
        <el-table-column label="状态" width="100"><template #default="{row}">
          <el-tag size="small" :type="row.status==='confirmed'?'success':row.status==='rejected'?'danger':row.status==='validated'?'success':row.status==='archived'?'info':'warning'">{{ row.status }}</el-tag>
        </template></el-table-column>
        <el-table-column label="评审" width="230"><template #default="{row}">
          <el-button size="small" type="primary" text @click.stop="openDetail(row)">详情</el-button>
          <el-button size="small" type="success" text @click.stop="setStatus(row,'confirmed')">确认</el-button>
          <el-button size="small" type="danger" text @click.stop="setStatus(row,'rejected')">驳回</el-button>
          <el-button size="small" text @click.stop="setStatus(row,'testing')">验证中</el-button>
        </template></el-table-column>
      </el-table>
      <pager :total="items.length" :page="page" :size="size" @update:page="setPage" @update:size="setSize"/>
      <div class="muted" style="margin-top:8px">评分：Demand×0.25 + Pain×0.20 + Competition×0.15 + PriceSpace×0.15 + Trend×0.10 + Profitability×0.15；缺失分项不记零，但会降低覆盖率与置信度。</div>
    </div>
    <el-drawer v-model="drawer" size="52%" @close="detail=null; report=null">
      <h3 style="margin-top:0">{{ detail && detail.title }}</h3>
      <div v-if="detail">
        <el-descriptions :column="3" border size="small">
          <el-descriptions-item label="机会分"><b>{{ detail.total_score }}</b></el-descriptions-item>
          <el-descriptions-item label="数据覆盖">{{ pct(detail.data_coverage) }}%</el-descriptions-item>
          <el-descriptions-item label="置信度">{{ pct(detail.confidence) }}%</el-descriptions-item>
          <el-descriptions-item label="市场需求">{{ detail.market_demand_score ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="用户痛点">{{ detail.pain_point_score ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="竞争环境">{{ detail.competition_score ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="价格空间">{{ detail.price_space_score ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="趋势信号">{{ detail.trend_score ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="盈利潜力">{{ detail.profitability_score ?? '—' }}</el-descriptions-item>
        </el-descriptions>
        <p class="muted">{{ detail.description }}</p>
        <el-alert v-if="(detail.missing_data||[]).length" type="warning" :closable="false" show-icon
          :title="'缺失分项：' + detail.missing_data.join('、') + '（评分按可用权重归一，勿据此精确比较）'"/>

        <h4>商业测算（§5.6）</h4>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px">
          <el-input-number v-model="form.expected_units" :min="0" :step="10" size="small" placeholder="预期销量"/>
          <el-input-number v-model="form.selling_price" :min="0" :step="1" size="small" placeholder="售价"/>
          <el-input-number v-model="form.unit_cost_ratio" :min="0" :max="1" :step="0.05" size="small" placeholder="成本占比"/>
          <el-input-number v-model="form.ad_cost_per_unit" :min="0" :step="1" size="small" placeholder="单件广告成本"/>
          <el-button size="small" type="primary" @click="evaluate">按新假设重算</el-button>
        </div>
        <el-table v-if="detail.economics && detail.economics.ok" :data="[
            {k:'收入', v: detail.economics.outputs.revenue},
            {k:'毛利', v: detail.economics.outputs.gross_profit},
            {k:'毛利率', v: (detail.economics.outputs.gross_margin === null ? '—' : (detail.economics.outputs.gross_margin * 100).toFixed(1) + '%')},
            {k:'贡献利润', v: detail.economics.outputs.contribution_profit},
            {k:'盈亏平衡销量', v: detail.economics.outputs.breakeven_units ?? '—'}]" size="small">
          <el-table-column prop="k" label="项目" width="150"/>
          <el-table-column prop="v" label="数值"/>
        </el-table>
        <div v-else class="muted">测算缺少售价/销量输入。</div>

        <h4>证据（{{ detail.evidence_count }} 条 · 可追溯）</h4>
        <div style="margin-bottom:6px">
          <el-tag v-for="(v,k) in detail.evidence_summary" :key="k" v-show="v" size="small" effect="plain" style="margin:2px">{{ k }} {{ v }}</el-tag>
        </div>
        <el-table :data="detail.evidence" size="small" max-height="260">
          <el-table-column prop="evidence_type" label="类型" width="140"/>
          <el-table-column prop="raw_reference" label="原始引用" min-width="220"/>
          <el-table-column label="观测时间" width="120"><template #default="{row}"><span class="muted">{{ (row.observed_at||'').slice(0,10) }}</span></template></el-table-column>
          <el-table-column label="可信度" width="80"><template #default="{row}">{{ row.confidence ?? '—' }}</template></el-table-column>
        </el-table>

        <h4>验证实验（{{ experiments.length }} 个 · §5.8）</h4>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px">
          <el-input v-model="expForm.hypothesis" size="small" placeholder="验证假设（必填）" style="width:240px"/>
          <el-input v-model="expForm.metric" size="small" placeholder="指标名（如转化率）" style="width:160px"/>
          <el-input-number v-model="expForm.target_value" :min="0" :step="1" size="small" placeholder="目标值"/>
          <el-button size="small" type="primary" @click="addExperiment">新建实验</el-button>
        </div>
        <el-table :data="experiments" size="small" max-height="220">
          <el-table-column prop="hypothesis" label="假设" min-width="180" show-overflow-tooltip/>
          <el-table-column prop="metric" label="指标" width="110"/>
          <el-table-column label="目标/实测" width="120"><template #default="{row}">{{ row.target_value ?? '—' }} / {{ row.actual_value ?? '—' }}</template></el-table-column>
          <el-table-column label="结果" width="100"><template #default="{row}">
            <el-tag size="small" :type="resultTag(row.result)">{{ row.result }}</el-tag>
          </template></el-table-column>
          <el-table-column label="回填" width="80"><template #default="{row}">
            <el-button size="small" text @click="openFinish(row)">回填</el-button>
          </template></el-table-column>
        </el-table>
        <div v-if="finishForm.id" class="panel" style="margin-top:8px">
          <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
            <b>回填实验 #{{ finishForm.id }}</b>
            <el-input-number v-model="finishForm.actual_value" :min="0" :step="1" size="small" placeholder="实测值"/>
            <el-select v-model="finishForm.result" size="small" style="width:130px">
              <el-option label="passed" value="passed"/>
              <el-option label="failed" value="failed"/>
              <el-option label="inconclusive" value="inconclusive"/>
            </el-select>
            <el-input v-model="finishForm.notes" size="small" placeholder="备注" style="width:200px"/>
            <el-button size="small" type="primary" @click="finishExperiment">提交结果</el-button>
            <el-button size="small" text @click="finishForm.id = null">取消</el-button>
          </div>
        </div>
        <div v-else class="muted">点表格「回填」录入实测值并选择 passed / failed / inconclusive。</div>

        <div style="margin-top:10px">
          <el-button size="small" @click="loadReport">生成机会报告（§5.7 12 段）</el-button>
        </div>
        <div v-if="report" class="panel" style="margin-top:10px">
          <el-descriptions :column="2" border size="small">
            <el-descriptions-item label="主要竞品">{{ (report.main_competitors||[]).join('、') || '—' }}</el-descriptions-item>
            <el-descriptions-item label="价格区间">{{ report.price_range ? (report.price_range.min + '–' + report.price_range.max + '（中位 ' + report.price_range.median + '）') : '—' }}</el-descriptions-item>
            <el-descriptions-item label="竞争环境">竞品 {{ report.competition_environment.competitor_count }} · 商品 {{ report.competition_environment.product_count }} · 折扣占比 {{ pct(report.competition_environment.discounted_share) }}%</el-descriptions-item>
            <el-descriptions-item label="证据来源">{{ Object.entries(report.evidence_sources||{}).filter(([,v]) => v).map(([k,v]) => k + ':' + v).join('、') || '—' }}</el-descriptions-item>
          </el-descriptions>
          <h4>用户痛点</h4>
          <div v-if="(report.top_pain_points||[]).length">
            <el-tag v-for="p in report.top_pain_points" :key="p.pain" size="small" effect="plain" style="margin:2px">{{ p.pain }} ×{{ p.count }}</el-tag>
          </div>
          <div v-else class="muted">暂无已分析评论痛点</div>
          <h4>潜在产品方向</h4>
          <div v-if="(report.product_directions||[]).length">
            <el-tag v-for="d in report.product_directions" :key="d.direction" size="small" style="margin:2px">{{ d.direction }} ×{{ d.count }}</el-tag>
          </div>
          <div v-else class="muted">暂无</div>
          <h4>关键风险</h4>
          <ul><li v-for="r in report.key_risks" :key="r">{{ r }}</li></ul>
          <h4>建议验证方式</h4>
          <p class="muted">{{ report.suggested_validation }}</p>
        </div>
      </div>
    </el-drawer>
  </div>`,
};

/* ---------- P06 AI 市场报告 ---------- */
const P06 = {
  setup() {
    const reports = ref([]);
    const current = ref(null);
    const html = computed(() => current.value ? renderMarkdown(current.value.content_md || "# （无内容）") : "");
    const question = ref("我想进入激光雕刻机市场，预算 $1000，帮我找一个切入点。");
    const asking = ref(false);
    const keyword = ref(qGet("p6_q"));
    const range = ref({ days: qNum("p6_days", 0), start: qGet("p6_start"), end: qGet("p6_end") });
    const page = ref(1);
    const size = ref(qNum("p6_size", 10));
    const rows = computed(() => pageSlice(reports.value, page.value, size.value));
    const loadList = () => {
      const p = new URLSearchParams({ limit: "200" });
      if (keyword.value.trim()) p.set("q", keyword.value.trim());
      if (range.value.start) p.set("start", range.value.start);
      if (range.value.end) p.set("end", range.value.end);
      api.get("/api/p06/reports?" + p.toString()).then((d) => {
        reports.value = d;
        if (current.value && !d.some((r) => r.id === current.value.id)) current.value = d[0] || null;
        if (!current.value && d.length) select(d[0]);
      });
    };
    const apply = () => {
      page.value = 1;
      qSet({
        p6_q: keyword.value.trim(), p6_days: range.value.days || "",
        p6_start: range.value.start, p6_end: range.value.end, p6_size: size.value !== 10 ? size.value : "",
      });
      loadList();
    };
    const select = (r) => (current.value = r);
    const ask = async () => {
      asking.value = true;
      try {
        const r = await api.post("/api/analyze", { question: question.value });
        ElMessage.success(`已生成报告（${r.mode || 'pipeline'}）`);
        await loadList();
      } finally { asking.value = false; }
    };
    // §19.3 报告会话绑定：跳控制台打开来源会话
    const openSession = (sid) => window.dispatchEvent(new CustomEvent("open-chat-session", { detail: { id: sid } }));
    // 导出走 blob 下载：避免 window.open 的空白页闪现，失败时能给出真实错误提示
    const exportReport = async (fmt) => {
      if (!current.value) return;
      try {
        const resp = await fetch(`/api/reports/${current.value.id}/export?format=${fmt}`);
        if (!resp.ok) throw new Error(String(resp.status));
        const blob = await resp.blob();
        const cd = resp.headers.get('content-disposition') || '';
        const m = cd.match(/filename\*=UTF-8''([^;]+)|filename="([^"]+)"/);
        const name = decodeURIComponent((m && (m[1] || m[2])) || `report-${current.value.id}.${fmt}`);
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = name; a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        ElMessage.success(`已导出 ${name}`);
      } catch (e) {
        ElMessage.error(`导出失败：${e.message}`);
      }
    };
    onMounted(loadList);
    return { reports, rows, current, html, question, asking, select, ask, openSession, exportReport,
      keyword, range, page, size, apply, loadList,
      setPage: (v) => { page.value = v; },
      setSize: (v) => { size.value = v; page.value = 1; } };
  },
  template: `
  <div>
    <h2 class="page-title">AI 市场报告</h2>
    <div class="panel">
      <h3>自然语言问一个商业问题</h3>
      <div class="chat-input">
        <el-input v-model="question" type="textarea" :rows="2" placeholder="例如：我想进入激光雕刻机市场，预算 \$1000，帮我找切入点"/>
        <el-button type="primary" :loading="asking" @click="ask" style="align-self:flex-end">生成报告</el-button>
      </div>
    </div>
    <div style="display:flex;gap:16px">
      <el-card style="width:330px;flex-shrink:0">
        <template #header>历史报告（{{ reports.length }}）</template>
        <div class="filter-bar" style="margin-bottom:8px">
          <el-input v-model="keyword" placeholder="搜索标题 / 正文" clearable size="small" @change="apply" @keyup.enter="apply"/>
          <range-picker v-model="range" @update:model-value="apply"/>
        </div>
        <el-menu>
          <el-menu-item v-for="r in rows" :key="r.id" index="r.id" @click="select(r)">
            <el-icon><Document/></el-icon>
            <div style="min-width:0;flex:1">
              <div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ r.title }}</div>
              <div class="muted" style="font-size:11px">{{ (r.created_at || '').slice(0, 16).replace('T', ' ') }} · {{ r.type }}</div>
            </div>
            <span v-if="r.chat_session_id" class="sess-link" title="打开来源会话" @click.stop="openSession(r.chat_session_id)">#{{ r.chat_session_id }}</span>
          </el-menu-item>
        </el-menu>
        <div v-if="!reports.length" class="muted" style="padding:8px 0">没有符合条件的报告。</div>
        <pager :total="reports.length" :page="page" :size="size" :sizes="[10, 20, 50]" @update:page="setPage" @update:size="setSize"/>
      </el-card>
      <div class="panel bg-markdown" style="flex:1">
        <div v-if="current" style="display:flex;justify-content:flex-end;gap:8px;margin-bottom:8px">
          <el-button size="small" @click="exportReport('md')">导出 MD</el-button>
          <el-button size="small" type="primary" plain @click="exportReport('html')">导出 HTML</el-button>
          <el-button size="small" type="danger" plain @click="exportReport('pdf')">导出 PDF</el-button>
        </div>
        <div v-html="html"></div>
      </div>
    </div>
  </div>`,
};

/* ---------- AI 控制台（§17 三栏布局 · 自然语言主交互） ---------- */
const Console = {
  props: { status: { type: Object, default: () => ({}) } },
  emits: ["navigate", "refresh-status"],
  setup(props, { emit }) {
    const messages = ref([]);
    const input = ref("");
    const asking = ref(false);
    const listEl = ref(null);

    const scrollBottom = () => nextTick(() => { if (listEl.value) listEl.value.scrollTop = listEl.value.scrollHeight; });
    const pushMsg = (m) => { messages.value.push(m); scrollBottom(); };
    const renderMd = (t) => renderMarkdown(t);

    // §19.2 会话持久化：服务端多会话（chat_sessions / chat_messages）
    const sessions = ref([]);
    const current = ref(null);
    const refreshSessions = () => api.get("/api/chat/sessions").then((d) => (sessions.value = d || [])).catch(() => {});
    const switchSession = async (sid) => {
      if (!sid) return;
      current.value = sid;
      try {
        const rows = await api.get(`/api/chat/sessions/${sid}/messages`);
        messages.value = rows.map((r) => ({ role: r.role, text: r.text, steps: r.steps || [], error: r.error, ts: r.created_at }));
      } catch { messages.value = []; }
      scrollBottom();
    };
    const newSession = async () => {
      const s = await api.post("/api/chat/sessions", {});
      await refreshSessions();
      await switchSession(s.id);
    };
    const removeSession = async () => {
      if (!current.value) return;
      await fetch(`/api/chat/sessions/${current.value}`, { method: "DELETE" }).catch(() => {});
      await refreshSessions();
      if (sessions.value.length) await switchSession(sessions.value[0].id);
      else await newSession();
    };
    const initSessions = async () => {
      await refreshSessions();
      const preferred = window.__pendingChatSession;
      window.__pendingChatSession = null;
      if (preferred && sessions.value.some((s) => s.id === preferred)) { await switchSession(preferred); return; }
      if (sessions.value.length) await switchSession(sessions.value[0].id);
      else await newSession();
    };
    // 快捷指令/CSV 产生的消息也落库（一问一答成对保存）
    const saveMsg = (m) => {
      if (!current.value) return;
      api.post(`/api/chat/sessions/${current.value}/messages`, {
        role: m.role, text: m.text || "", steps: m.steps || [], intent: m.intent || "", error: !!m.error,
      }).then(() => refreshSessions()).catch(() => {});
    };

    const newAssistant = () => {
      const msg = reactive({ role: "assistant", text: "", steps: [], running: true, error: false, ts: Date.now() });
      messages.value.push(msg);
      scrollBottom();
      return msg;
    };
    const addStep = async (msg, agent, detail) => {
      msg.steps.push({ agent, status: "ok", detail });
      scrollBottom();
      await sleep(200);
    };

    const ask = (text) => {
      const q = (text ?? input.value).trim();
      if (!q || asking.value) return;
      input.value = "";
      pushMsg({ role: "user", text: q, ts: Date.now() });
      asking.value = true;
      const msg = newAssistant();
      const finish = () => { msg.running = false; asking.value = false; refreshSessions(); scrollBottom(); };
      // §17.4 SSE 真流式：step 事件到达即渲染；session 事件回传服务端会话 id
      const es = new EventSource(`/api/analyze/stream?q=${encodeURIComponent(q)}&session_id=${current.value || ""}&approve=${confirmReport.value ? 1 : 0}`);
      es.addEventListener("session", (e) => {
        try {
          const d = JSON.parse(e.data);
          if (d.id && d.id !== current.value) { current.value = d.id; refreshSessions(); }
        } catch {}
      });
      es.addEventListener("step", (e) => {
        try { msg.steps.push(JSON.parse(e.data)); scrollBottom(); } catch {}
      });
      es.addEventListener("token", (e) => {
        try { msg.text += JSON.parse(e.data).text || ""; scrollBottom(); } catch {}
      });
      es.addEventListener("approval", (e) => {
        try {
          const d = JSON.parse(e.data);
          msg.pending = true;
          msg.threadId = d.thread_id;
          msg.text = "报告生成前需要确认。检索已完成，通过后才会写入报告。";
        } catch { msg.text = "等待确认。"; }
        es.close(); finish();
      });
      es.addEventListener("answer", (e) => {
        try { msg.text = JSON.parse(e.data).answer_md || "（无结果）"; } catch { msg.text = "（无结果）"; }
        es.close(); finish();
      });
      es.addEventListener("failed", (e) => {
        let d = "执行失败";
        try { d = JSON.parse(e.data).detail || d; } catch {}
        msg.error = true; msg.text = `分析失败：${d}`;
        es.close(); finish();
      });
      es.onerror = () => {
        if (!msg.text) { msg.error = true; msg.text = "连接中断：请检查服务状态后重试。"; }
        es.close(); finish();
      };
    };

    const crawlXtool = async () => {
      if (asking.value) return;
      const um = { role: "user", text: "分析 xtool.com 全店", ts: Date.now() };
      pushMsg(um);
      asking.value = true;
      const msg = newAssistant();
      try {
        await addStep(msg, "Competitor", "定位竞品 xtool.com");
        const comps = await api.get("/api/competitors");
        let comp = (comps || []).find((c) => (c.domain || "").includes("xtool.com"));
        if (comp) await addStep(msg, "Competitor", `已存在 #${comp.id} ${comp.name}`);
        else {
          comp = await api.post("/api/competitors", { name: "xTool", domain: "xtool.com", industry: "激光雕刻机" });
          await addStep(msg, "Competitor", `已创建 #${comp.id} ${comp.name}`);
        }
        await addStep(msg, "Shopify Crawler", "开始全店采集（products.json 分页 → 标准化入库）…");
        await api.post(`/api/competitors/${comp.id}/crawl`);
        await addStep(msg, "Shopify Crawler", "采集已提交 → P02 竞品 / P03 商品 可查看");
        msg.text = `已触发 **${comp.name}** 全店采集。\n\n- 「竞品」页查看店铺状态\n- 「商品」页查看标准化商品结构\n\n完成后可继续问：「分析 xtool 的价格策略」。`;
      } catch {
        msg.error = true;
        msg.text = "采集触发失败：请确认服务已启动、网络可访问目标站点。";
      } finally {
        msg.running = false; asking.value = false;
        saveMsg(um); saveMsg(msg);
        scrollBottom();
      }
    };

    // §19.2 竞品发现向导（5 步表单）：行业 → 市场 → 站点类型 → 种子 → 确认执行
    const wiz = reactive({
      visible: false, step: 0, industry: "激光雕刻机", region: "美国", siteTypes: [],
      seeds: "", running: false, found: [], failed: [], selected: [], crawling: false,
      keyword: "", suggesting: false, candidates: [], suggestInfo: "",
    });
    const industryOptions = ref([]);
    const siteTypeLabel = computed(() =>
      wiz.siteTypes.length ? wiz.siteTypes.map((c) => SITE_TYPE_LABELS[c] || c).join(" / ") : "全部类型"
    );
    const wizMarket = computed(() =>
      [wiz.industry.trim(), wiz.region !== "全球" ? wiz.region : "",
        wiz.siteTypes.length === 1 && wiz.siteTypes[0] === "shopify" ? "Shopify" : ""].filter(Boolean).join(" ")
    );
    // 行业改动后同步检索关键词（仅当用户未自定义关键词），避免第 4 步仍沿用打开向导时的旧行业
    watch(() => wiz.industry, (val, old) => {
      if (!wiz.keyword.trim() || wiz.keyword === old) wiz.keyword = val;
    });
    const openWizard = () => {
      Object.assign(wiz, { visible: true, step: 0, running: false, found: [], failed: [], selected: [], crawling: false,
        keyword: wiz.industry || "", suggesting: false, candidates: [], suggestInfo: "" });
      if (!industryOptions.value.length) {
        api.get("/api/v1/industries")
          .then((d) => (industryOptions.value = (Array.isArray(d) ? d : d.items || []).filter((i) => i.status === "active")))
          .catch(() => {});
      }
    };
    const wizNext = () => { if (wiz.step < 4) wiz.step += 1; };
    const wizPrev = () => { if (wiz.step > 0) wiz.step -= 1; };
    const _seedList = () => wiz.seeds.split(/[\s,，;；]+/).map((s) => s.trim()).filter(Boolean);
    const seedCount = computed(() => _seedList().length);
    const seedAdded = (domain) => _seedList().some((s) => s.toLowerCase() === domain.toLowerCase());
    const addPresetSeed = (domain) => {
      if (!domain) return;
      const list = _seedList();
      const i = list.findIndex((s) => s.toLowerCase() === domain.toLowerCase());
      if (i >= 0) list.splice(i, 1); else list.push(domain);
      wiz.seeds = list.join(", ");
    };
    const suggestSites = async () => {
      const kw = (wiz.keyword || wiz.industry || "").trim();
      if (!kw) { ElMessage.warning("请先输入中文或英文关键词"); return; }
      wiz.suggesting = true; wiz.candidates = []; wiz.suggestInfo = "";
      try {
        const r = await api.post("/api/discovery/suggest", {
          keyword: kw,
          market: wiz.region,
          site_type: wiz.siteTypes.length ? wiz.siteTypes.join(",") : "all",
        });
        if (!r.ok) { wiz.suggestInfo = r.error || "检索失败"; return; }
        const t = r.translated || {};
        const terms = [t.category_en, ...(t.synonyms || []), ...Object.values(t.local_terms || {})].filter(Boolean);
        wiz.candidates = r.candidates || [];
        const st = r.stats || {};
        const stages = [
          `${r.queries.length} 条查询`, `原始 ${st.raw || 0}`, `去重 ${st.unique || 0} 域名`,
          `过滤 ${st.blocked || 0} 个平台/媒体域`,
        ];
        if (st.article) stages.push(`文章反查 ${st.article}`);
        stages.push(`探测 ${st.probed || 0}`);
        wiz.suggestInfo = `译文：${terms.join(" / ") || "—"}；${stages.join(" · ")} → 保留 ${wiz.candidates.length} 个候选`
          + (st.relaxed ? "（已放宽评分阈值，含推测项）" : "")
          + (wiz.candidates.length ? "" : "（可换关键词、放宽站点类型，或直接手动填种子）");
      } catch (e) {
        wiz.suggestInfo = "检索请求失败：" + e;
      } finally {
        wiz.suggesting = false;
      }
    };
    const toggleCand = (id) => {
      const i = wiz.selected.indexOf(id);
      if (i >= 0) wiz.selected.splice(i, 1); else wiz.selected.push(id);
    };
    const wizRun = async () => {
      if (wiz.running) return;
      wiz.running = true; wiz.found = []; wiz.failed = [];
      const um = { role: "user", text: `竞品发现向导：${wizMarket.value}`, ts: Date.now() };
      pushMsg(um);
      asking.value = true;
      const msg = newAssistant();
      try {
        await addStep(msg, "Discovery Agent", `按「${wizMarket.value}」扫描候选竞品…`);
        const seedsArr = wiz.seeds.split(/[\s,，;；]+/).map((s) => s.trim()).filter(Boolean);
        const r = await api.post("/api/competitors/discover", { market: wizMarket.value, seeds: seedsArr });
        wiz.found = r.found || [];
        wiz.failed = r.failed || [];
        wiz.selected = wiz.found.map((c) => c.id);
        await addStep(msg, "Discovery Agent", `发现 ${wiz.found.length} 个候选竞品（失败 ${wiz.failed.length}${(r.merged || []).length ? `，子域归并 ${r.merged.length}` : ""}）`);
        msg.text = wiz.found.length
          ? `**发现 ${wiz.found.length} 个候选竞品：**\n\n` + wiz.found.slice(0, 10).map((c) => `- ${c.name || c.domain}（${c.domain}）`).join("\n") + "\n\n已写入「竞品」页；在向导中勾选可一键触发全店采集。"
          : "本轮未发现新竞品：可换关键词，或在「竞品」页手动添加。";
      } catch {
        msg.error = true;
        msg.text = "竞品发现失败：请查看服务端日志。";
      } finally {
        msg.running = false; asking.value = false; wiz.running = false;
        saveMsg(um); saveMsg(msg);
        loadSide();
        scrollBottom();
      }
    };
    const wizCrawl = async () => {
      if (wiz.crawling || !wiz.selected.length) return;
      wiz.crawling = true;
      const um = { role: "user", text: `向导采集 ${wiz.selected.length} 个竞品`, ts: Date.now() };
      pushMsg(um);
      asking.value = true;
      const msg = newAssistant();
      const okList = [];
      const badList = [];
      try {
        for (const id of wiz.selected) {
          const c = wiz.found.find((x) => x.id === id);
          const name = (c && c.domain) || "#" + id;
          await addStep(msg, "Shopify Crawler", `${name} 全店采集中…`);
          try {
            const resp = await fetch(`/api/competitors/${id}/crawl`, { method: "POST" });
            if (!resp.ok) {
              let detail = "";
              try { const j = await resp.json(); detail = (j && (j.detail || j.error)) || ""; } catch {}
              throw { status: resp.status, detail: detail || "请求被拒绝" };
            }
            const r = await resp.json();
            const results = (r && r.results) || {};
            let failed = 0;
            Object.values(results).forEach((v) => { failed += (v && v.failed) || 0; });
            if (failed) badList.push(`${name}：${failed} 个商品落库失败（详见服务端日志）`);
            else okList.push(name);
          } catch (e) {
            const status = (e && e.status) || (typeof e === "number" ? e : 0);
            const detail = (e && e.detail) || (e && e.message) || "网络异常";
            badList.push(`${name}：${status ? status + " " : ""}${detail}`);
          }
        }
        if (badList.length) {
          msg.error = true;
          msg.text = `全店采集完成 ${okList.length} 个，异常 ${badList.length} 个：\n- ${badList.join("\n- ")}`;
        } else {
          msg.text = `已对 **${okList.length}** 个竞品完成全店采集 → 「竞品」/「商品」页查看。`;
        }
        wiz.visible = false;
      } finally {
        msg.running = false; asking.value = false; wiz.crawling = false;
        saveMsg(um); saveMsg(msg);
        loadSide();
        scrollBottom();
      }
    };

    const csvDialog = reactive({ visible: false, domain: "", importing: false });
    const onCsvFile = (e) => {
      const f = e.target.files && e.target.files[0];
      if (!f) return;
      const reader = new FileReader();
      reader.onload = async () => {
        csvDialog.importing = true;
        try {
          const r = await api.post("/api/extension/import-csv", { filename: f.name, content: String(reader.result || ""), domain: csvDialog.domain || null });
          const n = r.imported ?? r.upserted ?? 0;
          ElMessage.success(`导入成功：${r.kind} ${n} 条`);
          csvDialog.visible = false;
          const doneMsg = { role: "assistant", text: `**CSV 导入完成**\n\n- 文件：${f.name}\n- 识别类型：${r.kind}\n- 入库：${n} 条`, steps: [{ agent: "import_csv", status: "ok", detail: `${r.kind} → 标准化入库 ${n} 条` }], ts: Date.now() };
          pushMsg(doneMsg);
          saveMsg(doneMsg);
          loadSide();
        } catch {
          ElMessage.error("导入失败：无法识别 CSV 类型或内容为空（支持 products / reviews / competitors / ads 表头）");
        } finally {
          csvDialog.importing = false;
          e.target.value = "";
        }
      };
      reader.readAsText(f);
    };

    const chips = [
      { label: "分析 xtool.com 全店", action: crawlXtool },
      { label: "一键分析竞品广告", action: () => ask("分析竞品的广告投放策略与主推商品") },
      { label: "激光雕刻机美国市场，预算 $1000", action: () => ask("我想进入激光雕刻机市场，预算 $1000，帮我找一个切入点。") },
      { label: "导入 Extension CSV", action: () => { csvDialog.visible = true; } },
      { label: "自动发现竞品", action: openWizard },
      { label: "查 SaaS 竞品情报", action: () => ask("查一下 SaaS 行业情报，有哪些值得关注的产品？") },
    ];

    // §20.3 AI 引擎状态（三态）+ 界面内模型下载（§20.4 最小向导）
    const pull = reactive({ downloading: false, pct: 0, error: "" });
    const engine = computed(() => {
      const s = props.status || {};
      if (s.llm_provider === "openai") {
        return s.active_model
          ? { state: "ready", label: `AI 引擎：云端 · ${s.active_model}` }
          : { state: "need_key", label: "AI 引擎：云端模式（未配置 OPENAI_API_KEY）" };
      }
      if (s.ollama && s.active_model) return { state: "ready", label: `AI 引擎：就绪（${s.active_model}）` };
      if (pull.downloading) return { state: "downloading", label: `AI 引擎：下载中 ${pull.pct}%` };
      if (s.ollama) return { state: "need_model", label: "AI 引擎：缺默认模型" };
      return { state: "fallback", label: "AI 引擎：程序兜底模式（未检测到本地模型服务）" };
    });
    const startPull = async () => {
      if (pull.downloading) return;
      const model = props.status?.ollama_detail?.configured_model || "qwen2.5:7b";
      pull.downloading = true; pull.pct = 0; pull.error = "";
      try {
        const resp = await fetch("/api/ollama/pull", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model }) });
        if (!resp.ok || !resp.body) throw new Error("pull failed");
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buf = "";
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          const lines = buf.split("\n");
          buf = lines.pop() || "";
          for (const line of lines) {
            if (!line.trim()) continue;
            try {
              const j = JSON.parse(line);
              if (j.total) pull.pct = Math.min(99, Math.round(((j.completed || 0) / j.total) * 100));
            } catch {}
          }
        }
        pull.pct = 100;
        ElMessage.success("AI 引擎模型已就绪");
        emit("refresh-status");
      } catch {
        pull.error = "下载失败：请确认本地模型服务（Ollama）已启动后重试；当前继续使用程序兜底模式。";
      } finally {
        pull.downloading = false;
      }
    };

    // 右侧数据浏览（§17.2 右栏 · §19.2-9 竞品树 → 商品 → 详情下钻）
    const side = reactive({ tab: "tree", reports: [] });
    // §19.3 语义搜索（Embedding 检索）
    const sem = reactive({ q: "", results: [], loading: false, building: false, note: "", done: false, hybrid: true });
    const confirmReport = ref(false);
    const decideReport = async (msg, approved) => {
      if (!msg.threadId) return;
      msg.running = true; msg.pending = false;
      try {
        const r = await api.post("/api/analyze/resume", { thread_id: msg.threadId, approved });
        msg.steps = r.steps || msg.steps;
        msg.text = r.answer_md || (approved ? "（无结果）" : "已驳回，未写入报告。");
      } catch (e) {
        msg.error = true;
        msg.text = `确认失败：${e.message || e}`;
      } finally { msg.running = false; scrollBottom(); }
    };
    const semSearch = async () => {
      if (!sem.q.trim()) return;
      sem.loading = true; sem.done = false; sem.note = "";
      try {
        const path = sem.hybrid ? "/api/search/hybrid" : "/api/search/semantic";
        const d = await api.get(`${path}?q=${encodeURIComponent(sem.q.trim())}`);
        if (d.available === false) { sem.note = d.detail || "向量引擎不可用（云端模式或未拉取 bge-m3）"; sem.results = []; }
        else { sem.results = d.results || []; sem.note = `${d.engine || "vector"} · 索引 ${d.indexed || 0} 条${d.model ? " · " + d.model : ""}`; }
      } catch { sem.note = "搜索失败"; }
      finally { sem.loading = false; sem.done = true; }
    };
    const semBuild = async () => {
      sem.building = true; sem.note = "";
      try {
        const d = await api.post("/api/search/embed");
        const rag = await api.post("/api/search/rag/index");
        const vecNote = d.available === false ? (d.detail || "实体向量不可用") : `实体向量 ${d.embedded} 条`;
        const ragNote = rag.available === false ? `片段已切分，向量未写入：${rag.detail || ""}` : `片段向量 ${rag.embedded || 0} 条`;
        sem.note = `${vecNote}；${ragNote}`;
      } catch { sem.note = "构建失败"; }
      finally { sem.building = false; }
    };
    const semOpen = (r) => emit("navigate", r.kind === "product" ? "p03" : "p05");
    const treeKey = ref(0);
    const detail = ref(null);
    const treeProps = { label: "label", isLeaf: "leaf" };
    const loadNode = (node, resolve) => {
      if (node.level === 0) {
        api.get("/api/p02/competitors")
          .then((d) => resolve((d || []).map((c) => ({
            label: `${c.name} · ${c.domain}`, type: "competitor", id: c.id, leaf: false,
          }))))
          .catch(() => resolve([]));
        return;
      }
      if (node.data && node.data.type === "competitor") {
        api.get(`/api/p03/products?competitor_id=${node.data.id}`)
          .then((d) => resolve((d || []).map((p, i) => ({
            label: p.title, type: "product", data: p, leaf: true,
            id: p.id != null ? `p-${p.id}` : `t-${node.data.id}-${i}`,
          }))))
          .catch(() => resolve([]));
        return;
      }
      resolve([]);
    };
    const onNodeClick = (data) => {
      if (data.type === "product") detail.value = data.data;
    };
    const loadSide = () => {
      api.get("/api/p06/reports").then((d) => (side.reports = (d || []).slice(0, 30))).catch(() => {});
      treeKey.value += 1; // 强制重渲懒加载树（采集/导入后刷新）
    };
    onMounted(() => { loadSide(); initSessions(); });

    return {
      messages, input, asking, listEl, renderMd, ask, chips, confirmReport, decideReport,
      csvDialog, onCsvFile, engine, pull, startPull, side, loadSide,
      treeKey, treeProps, loadNode, onNodeClick, detail,
      sem, semSearch, semBuild, semOpen,
      sessions, current, switchSession, newSession, removeSession,
      wiz, wizMarket, openWizard, wizNext, wizPrev, wizRun, wizCrawl, toggleCand,
      PRESET_SEEDS, seedAdded, addPresetSeed, suggestSites,
      SITE_TYPE_GROUPS, siteTypeLabel, seedCount, industryOptions,
    };
  },
  template: `
  <div class="console">
    <div class="flow-strip">
      <span>Extension 采集</span>→<span>直连同步入库（商品 / 评论 / 广告）</span>→<span>Shopify 全店 crawl</span>→<span>标准化</span>→<span>Router Agent</span>→<span>各子 Agent</span>→<span>AI 引擎</span>→<span>商业报告</span><span class="muted">（CSV 为离线兜底）</span>
    </div>
    <div class="console-cols">
      <div class="chat-col panel">
        <div class="chat-head">
          <h3>自然语言控制台</h3>
          <div class="session-bar">
            <el-select :model-value="current" size="small" style="width:160px" placeholder="会话" @change="switchSession">
              <el-option v-for="s in sessions" :key="s.id" :value="s.id" :label="s.title + '（' + s.message_count + '）'"/>
            </el-select>
            <el-button size="small" text @click="newSession">新会话</el-button>
            <el-button size="small" text @click="removeSession" v-if="sessions.length">删除</el-button>
          </div>
        </div>
        <div v-if="engine.state !== 'ready'" class="engine-card">
          <div class="engine-line"><b>{{ engine.label }}</b></div>
          <el-progress v-if="pull.downloading" :percentage="pull.pct" :stroke-width="8" style="margin:8px 0"/>
          <div class="engine-actions">
            <el-button v-if="engine.state === 'need_model'" size="small" type="primary" :loading="pull.downloading" @click="startPull">下载默认模型（一次性，约数 GB）</el-button>
            <span v-if="engine.state === 'need_key'" class="muted">在 .env 配置 OPENAI_API_KEY / OPENAI_MODEL 后重启生效；当前走程序兜底管线。</span>
            <span v-if="engine.state === 'fallback'" class="muted">无本地模型时走程序兜底管线 + 模板报告；启动本地模型服务后点「刷新状态」自动识别。</span>
            <span v-if="pull.error" class="err">{{ pull.error }}</span>
          </div>
        </div>
        <div class="chat-list" ref="listEl">
          <div v-if="!messages.length" class="welcome">
            <div class="hello">
              <div style="font-size:18px;font-weight:900;color:var(--neon);margin-bottom:4px;letter-spacing:.5px">商擎 AI · BIZENGINE</div>
              <div style="font-size:11px;color:var(--muted);letter-spacing:1.4px;margin-bottom:10px">AI-POWERED BUSINESS INTELLIGENCE PLATFORM</div>
              <div style="font-size:13px;color:var(--text);margin-bottom:4px">洞察市场 · 发现机会 · 驱动增长</div>
              <div style="font-size:12px;color:var(--muted)">让商业情报成为增长决策的引擎。直接提问，或点下方快捷指令开始：</div>
            </div>
            <div class="chips">
              <span class="chip" v-for="c in chips" :key="c.label" @click="c.action">{{ c.label }}</span>
            </div>
          </div>
          <div v-for="(m, i) in messages" :key="i" class="msg" :class="m.role">
            <div class="bubble">
              <div v-if="m.steps && m.steps.length" class="steps">
                <div v-for="(s, j) in m.steps" :key="j" class="step">
                  <span class="tick">✓</span><span class="agent">{{ s.agent }}</span><span class="detail muted">→ {{ s.detail }}</span>
                </div>
              </div>
              <div v-if="m.running && !m.text" class="muted running">执行中…</div>
              <div v-if="m.text" class="md bg-markdown" :class="{ err: m.error }" v-html="renderMd(m.text)"></div>
              <div v-if="m.pending" style="display:flex;gap:8px;margin-top:8px">
                <el-button size="small" type="primary" @click="decideReport(m, true)">通过并生成报告</el-button>
                <el-button size="small" @click="decideReport(m, false)">驳回</el-button>
              </div>
            </div>
          </div>
        </div>
        <div class="chips-bar">
          <span class="chip" v-for="c in chips" :key="c.label" @click="c.action">{{ c.label }}</span>
        </div>
        <div class="chat-input">
          <el-input v-model="input" type="textarea" :rows="2" placeholder="例如：分析 xtool 的价格策略 / 激光雕刻机美国市场切入点" @keyup.enter.exact.prevent="ask()"/>
          <el-checkbox v-model="confirmReport">报告先确认</el-checkbox>
          <el-button type="primary" :loading="asking" @click="ask()" style="align-self:flex-end">发送</el-button>
        </div>
      </div>
      <div class="data-col panel">
        <el-tabs v-model="side.tab">
          <el-tab-pane label="数据树" name="tree">
            <div class="muted tree-hint">竞品 → 商品，点击商品看详情</div>
            <el-tree :key="treeKey" :props="treeProps" :load="loadNode" lazy node-key="id"
              :expand-on-click-node="true" @node-click="onNodeClick">
              <template #default="{ data }">
                <span class="tree-node">
                  <el-icon v-if="data.type === 'competitor'"><OfficeBuilding/></el-icon>
                  <el-icon v-else><Goods/></el-icon>
                  <span class="tree-label">{{ data.label }}</span>
                </span>
              </template>
            </el-tree>
            <div v-if="detail" class="tree-detail">
              <div class="td-head">
                <b>{{ detail.title }}</b>
                <el-button size="small" text @click="detail = null">×</el-button>
              </div>
              <div class="muted">\${{ detail.price }}<span v-if="detail.discount_pct" style="color:var(--green)"> -{{ detail.discount_pct }}%</span>
                · 评分 {{ detail.rating ?? '-' }} · 评论 {{ detail.reviews_count }} · 广告 {{ detail.ads_count }}</div>
              <div class="muted">变体/套餐 {{ detail.variant_count }} · {{ detail.competitor }}</div>
              <div v-if="(detail.bundle_ladder || []).length" class="td-bundles">
                <el-tag v-for="v in detail.bundle_ladder.slice(0, 3)" :key="v.title" size="small" effect="plain" style="margin:2px">{{ v.title }} \${{ v.price }}</el-tag>
              </div>
              <div class="td-actions">
                <el-button size="small" text type="primary" @click="$emit('navigate', 'p03')">商品</el-button>
                <el-button size="small" text type="primary" @click="$emit('navigate', 'p04')">广告</el-button>
                <el-button size="small" text type="primary" @click="$emit('navigate', 'p05')">VOC</el-button>
              </div>
            </div>
          </el-tab-pane>
          <el-tab-pane label="语义搜索" name="search">
            <div class="sem-box">
              <el-input v-model="sem.q" size="small" placeholder="如：软件难上手 / 入门低价雕刻机" @keyup.enter="semSearch">
                <template #append><el-button size="small" :loading="sem.loading" @click="semSearch">搜索</el-button></template>
              </el-input>
              <div class="sem-bar">
                <el-checkbox v-model="sem.hybrid" size="small">混合检索</el-checkbox>
                <el-button text size="small" :loading="sem.building" @click="semBuild">构建/更新向量</el-button>
                <span v-if="sem.note" class="muted sem-note">{{ sem.note }}</span>
              </div>
              <div v-for="r in sem.results" :key="r.kind + '-' + r.id" class="sem-item" @click="semOpen(r)">
                <div class="sem-head">
                  <span class="chip-type" :class="r.kind">{{ {product:'商品', review:'评论', ad:'广告', report:'报告'}[r.kind] || r.kind }}</span>
                  <span class="sem-title">{{ r.title }}</span>
                  <span class="sem-score">{{ r.score }}</span>
                </div>
                <div class="sem-snippet">{{ r.snippet }}</div>
              </div>
              <div v-if="sem.done && !sem.results.length && !sem.note" class="side-empty">无结果：先「构建向量」，或换个说法</div>
            </div>
          </el-tab-pane>
          <el-tab-pane label="报告" name="reports">
            <div v-if="!side.reports.length" class="muted">暂无报告：在控制台提问即可生成。</div>
            <div v-for="r in side.reports" :key="r.id" class="side-item" @click="$emit('navigate', 'p06')">
              <b>{{ r.title }}</b>
            </div>
            <div class="side-more" @click="$emit('navigate', 'p06')">查看全部 →</div>
          </el-tab-pane>
        </el-tabs>
      </div>
    </div>
    <el-dialog v-model="csvDialog.visible" title="导入 Extension CSV" width="500px">
      <div class="muted" style="margin-bottom:10px">在线时推荐在扩展侧点「同步到 Agent」直连入库（免 CSV）；本页导入为离线兜底，自动识别 products / reviews / competitors / ads 表头</div>
      <el-form label-width="90px">
        <el-form-item label="CSV 文件"><input type="file" accept=".csv" @change="onCsvFile"/></el-form-item>
        <el-form-item label="归属域名"><el-input v-model="csvDialog.domain" placeholder="products/reviews 需填，如 xtool.com"/></el-form-item>
      </el-form>
      <div v-if="csvDialog.importing" class="muted">导入中…</div>
    </el-dialog>

    <el-dialog v-model="wiz.visible" title="竞品发现向导" width="560px">
      <el-steps :active="wiz.step" finish-status="success" style="margin-bottom:16px">
        <el-step title="行业"/><el-step title="市场"/><el-step title="站点类型"/><el-step title="种子"/><el-step title="执行"/>
      </el-steps>
      <div class="wiz-body">
        <div v-if="wiz.step === 0">
          <div class="wiz-tip muted">要分析哪个行业 / 品类？可从标准行业库选择，也可直接输入新品类。</div>
          <el-select v-model="wiz.industry" filterable allow-create default-first-option
                     placeholder="如：激光雕刻机 / 宠物用品" style="width:100%">
            <el-option v-for="i in industryOptions" :key="i.id" :label="i.name" :value="i.name"/>
          </el-select>
        </div>
        <div v-else-if="wiz.step === 1">
          <div class="wiz-tip muted">目标市场（国家 / 地区）？</div>
          <label class="wiz-radio"><input type="radio" value="美国" v-model="wiz.region"/> 美国</label>
          <label class="wiz-radio"><input type="radio" value="欧洲" v-model="wiz.region"/> 欧洲</label>
          <label class="wiz-radio"><input type="radio" value="东南亚" v-model="wiz.region"/> 东南亚</label>
          <label class="wiz-radio"><input type="radio" value="全球" v-model="wiz.region"/> 全球</label>
        </div>
        <div v-else-if="wiz.step === 2">
          <div class="wiz-tip muted">优先探测哪类站点？可多选；一个都不选 = 全部类型。</div>
          <div class="wiz-type-groups">
            <div v-for="g in SITE_TYPE_GROUPS" :key="g.key" class="wiz-type-group">
              <div class="wiz-type-title">{{ g.label }}<span class="muted">{{ g.desc }}</span></div>
              <div class="wiz-type-chips">
                <label v-for="t in g.items" :key="g.key + '-' + t.code" class="wiz-chip wiz-type-chip"
                       :class="{ added: wiz.siteTypes.includes(t.code) }">
                  <input type="checkbox" :value="t.code" v-model="wiz.siteTypes"/>{{ t.label }}
                  <small v-if="t.cap">{{ t.cap }}</small>
                </label>
              </div>
            </div>
          </div>
          <div class="wiz-type-foot">
            <span class="muted">已选：{{ siteTypeLabel }}</span>
            <el-button size="small" text @click="wiz.siteTypes = []">全部类型</el-button>
          </div>
        </div>
        <div v-else-if="wiz.step === 3">
          <div class="wiz-suggest">
            <el-input v-model="wiz.keyword" placeholder="输入中文关键词自动翻译检索，如：宠物烘焙零食" clearable
                      @keyup.enter="suggestSites"/>
            <el-button type="primary" :loading="wiz.suggesting" @click="suggestSites">全网搜索</el-button>
          </div>
          <div v-if="wiz.suggestInfo" class="wiz-tip muted">{{ wiz.suggestInfo }}</div>
          <div v-if="wiz.candidates.length" class="wiz-preset-chips wiz-candidate-list">
            <span v-for="c in wiz.candidates" :key="c.domain" class="wiz-chip"
                  :class="{ added: seedAdded(c.domain) }" :title="(c.reasons || []).join(' / ') + '｜' + (c.title || '')"
                  @click="addPresetSeed(c.domain)">{{ c.domain }}<small>{{ c.platform }} · {{ c.score }}分{{ c.is_guess ? ' · 推测' : '' }}</small></span>
          </div>
          <div class="wiz-tip muted">可选：填入已知竞品域名作为种子（逗号 / 换行分隔）；不确定时从上方检索结果或下方备选点击加入。</div>
          <el-input v-model="wiz.seeds" type="textarea" :rows="3" placeholder="xtool.com, ortur.net"/>
          <div class="wiz-seed-count muted">已选 {{ seedCount }} 个种子<span v-if="seedCount"> · 再次点击已选标签可移除</span></div>
          <div class="wiz-presets">
            <div class="wiz-preset-scroll">
              <div v-for="g in PRESET_SEEDS" :key="g.group" class="wiz-preset-group">
                <div class="wiz-preset-title">{{ g.group }}</div>
                <div class="wiz-preset-chips">
                  <span v-for="s in g.items" :key="s.domain" class="wiz-chip"
                        :class="{ added: seedAdded(s.domain) }" :title="s.domain"
                        @click="addPresetSeed(s.domain)">{{ s.label }}<small>{{ s.domain }}</small></span>
                </div>
              </div>
            </div>
            <div class="wiz-tip muted">备选仅为各行业常见独立站示例，用于快速试跑；请按真实竞品调整。</div>
          </div>
        </div>
        <div v-else>
          <div class="wiz-tip muted">确认条件并执行：</div>
          <div class="wiz-summary">行业 <b>{{ wiz.industry || '（未填）' }}</b> · 市场 <b>{{ wiz.region }}</b> · 站点 <b>{{ siteTypeLabel }}</b> · 种子 <b>{{ seedCount ? seedCount + ' 个' : '无' }}</b></div>
          <div class="wiz-tip muted">执行时会按行业 + 市场生成检索词，最多探测 12 个候选域名；站点类型用于过滤识别结果。</div>
          <el-button type="primary" :loading="wiz.running" :disabled="!wiz.industry.trim()" @click="wizRun">开始发现</el-button>
          <div v-if="wiz.found.length" class="wiz-results">
            <div class="muted" style="margin:12px 0 6px">发现 {{ wiz.found.length }} 个候选（勾选后可触发全店采集）：</div>
            <div v-for="c in wiz.found" :key="c.id" class="wiz-cand">
              <label><input type="checkbox" :checked="wiz.selected.includes(c.id)" @change="toggleCand(c.id)"/>
                <b>{{ c.name || c.domain }}</b> <span class="muted">· {{ c.domain }} · 商品 {{ c.product_count ? c.product_count : '未采集' }}</span></label>
            </div>
            <el-button type="primary" size="small" style="margin-top:10px" :loading="wiz.crawling" :disabled="!wiz.selected.length" @click="wizCrawl">对勾选（{{ wiz.selected.length }}）触发全店采集</el-button>
          </div>
          <div v-if="wiz.failed.length" class="muted" style="margin-top:8px">失败 {{ wiz.failed.length }} 个域名（已跳过，详见服务端日志）</div>
        </div>
      </div>
      <template #footer>
        <el-button @click="wizPrev" :disabled="wiz.step === 0">上一步</el-button>
        <el-button v-if="wiz.step < 4" type="primary" @click="wizNext" :disabled="wiz.step === 0 && !wiz.industry.trim()">下一步</el-button>
        <el-button @click="wiz.visible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>`,
};

/* ---------- P13 价格趋势（V4，§19.2-6：product_snapshots 可视化） ---------- */
const P13 = {
  setup() {
    const competitors = ref([]);
    const cid = ref(null);
    const tab = ref(qGet("p13_tab", "price") || "price");
    const cids = ref(qList("p13_cids").map(Number).filter(Boolean));
    const range = ref({ days: qNum("p13_days", 90), start: qGet("p13_start"), end: qGet("p13_end") });
    const data = ref(null);
    const review = ref(null);
    const ads = ref(null);
    const reviewSeries = ref([]);
    const adSeries = ref([]);
    const loading = ref(false);
    const selId = ref(null);
    const COLORS = ['#4e6ef2', '#d29922', '#3fb950'];

    const load = async () => {
      if (!cid.value) { data.value = null; return; }
      loading.value = true;
      try {
        data.value = await api.get(`/api/p02/competitors/${cid.value}/price-trends`);
        selId.value = (data.value.products || [])[0]?.id ?? null;
      } catch { data.value = null; }
      finally { loading.value = false; }
    };

    const nameOf = (id) => (competitors.value.find((c) => c.id === id)?.name || ('#' + id));
    const trendQuery = (id, base) => {
      const p = new URLSearchParams({ competitor_id: id, days: range.value.days || 90 });
      if (range.value.start) p.set("start", range.value.start);
      if (range.value.end) p.set("end", range.value.end);
      return "/api/trends/" + base + "?" + p.toString();
    };

    const loadReview = async () => {
      const ids = cids.value.length ? cids.value : (cid.value ? [cid.value] : []);
      if (!ids.length) { reviewSeries.value = []; review.value = null; return; }
      loading.value = true;
      try {
        const res = await Promise.all(ids.map((id) => api.get(trendQuery(id, "reviews")).catch(() => null)));
        reviewSeries.value = res.map((d, i) => ({
          id: ids[i], name: nameOf(ids[i]), points: (d && d.points) || [], product_count: (d && d.product_count) || 0,
        }));
        review.value = { product_count: reviewSeries.value.reduce((a, s) => a + s.product_count, 0) };
      } finally { loading.value = false; }
    };

    const loadAds = async () => {
      const ids = cids.value.length ? cids.value : (cid.value ? [cid.value] : []);
      if (!ids.length) { adSeries.value = []; ads.value = null; return; }
      loading.value = true;
      try {
        const res = await Promise.all(ids.map((id) => api.get(trendQuery(id, "ads")).catch(() => null)));
        adSeries.value = res.map((d, i) => ({
          id: ids[i], name: nameOf(ids[i]), points: (d && d.points) || [], ad_count: (d && d.ad_count) || 0,
        }));
        ads.value = { ad_count: adSeries.value.reduce((a, s) => a + s.ad_count, 0) };
      } finally { loading.value = false; }
    };

    const loadTrend = () => (tab.value === 'price' ? load() : tab.value === 'reviews' ? loadReview() : loadAds());
    const syncUrl = () => qSet({
      p13_tab: tab.value, p13_cids: cids.value.join(","),
      p13_days: range.value.days || "", p13_start: range.value.start, p13_end: range.value.end,
    });
    const onTabChange = () => { syncUrl(); loadTrend(); };
    const onCidsChange = () => { syncUrl(); loadTrend(); };
    const onRangeChange = () => { syncUrl(); loadTrend(); };

    const sel = computed(() => ((data.value && data.value.products) || []).find((p) => p.id === selId.value) || null);

    const chart = computed(() => {
      const hist = (sel.value && sel.value.price_history) || [];
      const pts = hist.filter((p) => p.price != null && p.at).map((p) => ({ ...p, t: Date.parse(p.at) }));
      if (!pts.length) return null;
      const W = 620, H = 260, padX = 56, padY = 24;
      const prices = pts.map((p) => p.price);
      const cmpVals = pts.filter((p) => p.compare_at != null).map((p) => p.compare_at);
      const min = Math.min(...prices, ...cmpVals);
      const max = Math.max(...prices, ...cmpVals);
      const span = max - min || 1;
      const t0 = pts[0].t, t1 = pts[pts.length - 1].t, tspan = t1 - t0 || 1;
      const x = (t) => padX + ((W - padX * 2) * (t - t0)) / tspan;
      const y = (v) => H - padY - ((H - padY * 2) * (v - min)) / span;
      const line = pts.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.price).toFixed(1)}`).join(" ");
      const cmpPts = pts.filter((p) => p.compare_at != null);
      const cmpLine = cmpPts.length > 1
        ? cmpPts.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.compare_at).toFixed(1)}`).join(" ")
        : "";
      const fmt = (v) => (Math.abs(v) >= 1000 ? Math.round(v) : Math.round(v * 100) / 100);
      const grid = [min, (min + max) / 2, max].map((v) => ({ v: fmt(v), y: y(v) }));
      return { W, H, padX, padY, pts, x, y, line, cmpLine, grid, first: pts[0], last: pts[pts.length - 1] };
    });

    /* 多竞品叠加：同一指标、共用 Y 轴，最多 3 条序列 */
    const buildOverlay = (series, key) => {
      const datasets = (series || []).map((s) => ({
        name: s.name,
        pts: (s.points || []).filter((p) => p.date && p[key] != null).map((p) => ({ date: p.date, v: p[key] })),
      })).filter((s) => s.pts.length);
      if (!datasets.length) return null;
      const W = 620, H = 240, padX = 50, padY = 22;
      const allDates = [...new Set(datasets.flatMap((s) => s.pts.map((p) => p.date)))].sort();
      const vals = datasets.flatMap((s) => s.pts.map((p) => p.v));
      let min = Math.min(...vals), max = Math.max(...vals);
      if (min === max) { min -= 1; max += 1; }
      const t0 = Date.parse(allDates[0]), t1 = Date.parse(allDates[allDates.length - 1]), tspan = t1 - t0 || 1;
      const x = (d) => padX + ((W - padX * 2) * (Date.parse(d) - t0)) / tspan;
      const y = (v) => H - padY - ((H - padY * 2) * (v - min)) / (max - min);
      const lines = datasets.map((s, i) => ({
        name: s.name,
        color: COLORS[i % COLORS.length],
        d: s.pts.map((p, j) => `${j ? 'L' : 'M'}${x(p.date).toFixed(1)},${y(p.v).toFixed(1)}`).join(' '),
      }));
      return {
        W, H, padX, padY, lines, datasets,
        grid: [min, (min + max) / 2, max].map((v) => ({ v: Math.round(v * 100) / 100, y: y(v) })),
        first: allDates[0], last: allDates[allDates.length - 1],
      };
    };

    const reviewChart = computed(() => buildOverlay(reviewSeries.value, 'review_count'));
    const adChart = computed(() => buildOverlay(adSeries.value, 'ads'));
    const reviewSummary = computed(() => (reviewSeries.value || []).map((s) => {
      const pts = (s.points || []).filter((p) => p.review_count != null);
      const last = pts[pts.length - 1] || {};
      return { name: s.name, days: pts.length, last: last.review_count ?? '—', rating: last.avg_rating ?? '—', products: last.products ?? '—' };
    }));
    const adsSummary = computed(() => (adSeries.value || []).map((s) => {
      const pts = (s.points || []).filter((p) => p.ads != null);
      const last = pts[pts.length - 1] || {};
      return { name: s.name, days: pts.length, ads: last.ads ?? '—', new_ads: last.new_ads ?? '—', cumulative: last.cumulative_ads ?? '—' };
    }));
    const coolingCount = computed(() => {
      const stores = (data.value && data.value.price_monitor && data.value.price_monitor.stores) || [];
      return stores.filter((s) => (s.cooldown_remaining_seconds || 0) > 0).length;
    });

    onMounted(async () => {
      competitors.value = await api.get("/api/p02/competitors").catch(() => []);
      if (competitors.value.length) {
        cid.value = competitors.value[0].id;
        if (!cids.value.length) cids.value = [competitors.value[0].id];
        await loadTrend();
      }
    });
    watch(cid, () => { if (tab.value === 'price') load(); });

    return { competitors, cid, cids, tab, range, data, review, ads, loading, selId, sel, chart, reviewChart, adChart,
      reviewSummary, adsSummary, reviewSeries, adSeries, coolingCount, load, loadTrend, onTabChange, onCidsChange, onRangeChange };
  },
  template: `
  <div>
    <h2 class="page-title">趋势分析</h2>
    <div class="panel">
      <el-radio-group v-model="tab" size="small" @change="onTabChange">
        <el-radio-button label="price">价格</el-radio-button>
        <el-radio-button label="reviews">评论</el-radio-button>
        <el-radio-button label="ads">广告</el-radio-button>
      </el-radio-group>
      <div class="trend-bar" style="margin-top:10px">
        <el-select v-if="tab === 'price'" v-model="cid" placeholder="选择竞品" style="width:280px">
          <el-option v-for="c in competitors" :key="c.id" :value="c.id" :label="c.name + ' · ' + c.domain"/>
        </el-select>
        <el-select v-else v-model="cids" multiple collapse-tags collapse-tags-tooltip placeholder="选择竞品（最多 3 个叠加）" style="width:380px" @change="onCidsChange">
          <el-option v-for="c in competitors" :key="c.id" :value="c.id" :label="c.name + ' · ' + c.domain" :disabled="cids.length >= 3 && !cids.includes(c.id)"/>
        </el-select>
        <range-picker v-if="tab !== 'price'" v-model="range" @update:model-value="onRangeChange"/>
        <template v-if="tab === 'price' && data">
          <span class="muted">商品 {{ data.product_count }} · 有变动 {{ data.changed_count }} · 价格监测 {{ data.price_monitor?.interval_min ?? '-' }} 分钟<span v-if="coolingCount"> · 限流冷却 {{ coolingCount }} 店</span></span>
        </template>
        <span v-else-if="tab === 'reviews' && review" class="muted">已选 {{ reviewSeries.length }} 个竞品 · 商品 {{ review.product_count }} · 日期 {{ reviewChart ? reviewChart.first + ' ~ ' + reviewChart.last : '—' }}</span>
        <span v-else-if="tab === 'ads' && ads" class="muted">已选 {{ adSeries.length }} 个竞品 · 窗口内广告 {{ ads.ad_count }} 条</span>
        <el-button size="small" text @click="loadTrend">刷新</el-button>
      </div>
    </div>
    <div v-if="loading" class="panel muted">加载中…</div>

    <template v-else-if="tab === 'price'">
      <div v-if="data && data.products.length" class="trend-grid">
        <div class="panel trend-list">
          <el-table :data="data.products" size="small" highlight-current-row @current-change="r => r && (selId = r.id)">
            <el-table-column prop="title" label="商品" show-overflow-tooltip/>
            <el-table-column label="现价" width="90"><template #default="{row}">\${{ row.price }}</template></el-table-column>
            <el-table-column label="变动" width="100"><template #default="{row}">
              <span :class="'delta-' + row.price_direction">{{ row.price_direction === 'up' ? '↑' : (row.price_direction === 'down' ? '↓' : '→') }} {{ row.price_delta > 0 ? '+' : '' }}{{ row.price_delta }}</span>
            </template></el-table-column>
            <el-table-column prop="price_points" label="点数" width="64"/>
          </el-table>
        </div>
        <div class="panel trend-detail" v-if="sel">
          <div class="td-title"><b>{{ sel.title }}</b><a v-if="sel.url" :href="sel.url" target="_blank" class="muted">↗</a></div>
          <div class="muted">当前 \${{ sel.price }}<span v-if="sel.compare_at_price"> · 划线 \${{ sel.compare_at_price }}</span> · {{ sel.price_points }} 个采样点 · 首 \${{ sel.first_price }} → 前次 \${{ sel.previous_price }}</div>
          <svg v-if="chart" :viewBox="'0 0 ' + chart.W + ' ' + chart.H" class="trend-chart">
            <line v-for="(g, gi) in chart.grid" :key="'g' + gi" :x1="chart.padX" :x2="chart.W - chart.padX" :y1="g.y" :y2="g.y" class="grid"/>
            <text v-for="(g, gi) in chart.grid" :key="'gt' + gi" :x="6" :y="g.y + 4" class="axis">\${{ g.v }}</text>
            <path v-if="chart.cmpLine" :d="chart.cmpLine" class="cmp"/>
            <path :d="chart.line" class="price"/>
            <circle v-for="(p, i) in chart.pts" :key="i" :cx="chart.x(p.t)" :cy="chart.y(p.price)" r="3" class="dot"/>
            <text :x="chart.padX" :y="chart.H - 6" class="axis">{{ (chart.first.at || '').slice(0, 10) }}</text>
            <text :x="chart.W - chart.padX" :y="chart.H - 6" text-anchor="end" class="axis">{{ (chart.last.at || '').slice(0, 10) }}</text>
          </svg>
          <div v-else class="muted" style="margin-top:10px">该商品暂无历史快照：等待价格监测 / 插件同步产生数据点。</div>
          <div class="legend"><span class="lg price"></span>价格 <span class="lg cmp"></span>划线价</div>
        </div>
      </div>
      <div v-else-if="data" class="panel muted">该竞品暂无商品数据：先触发全店采集。</div>
      <div v-else class="panel muted">请选择竞品。</div>
    </template>

    <template v-else-if="tab === 'reviews'">
      <div v-if="reviewChart" class="panel">
        <svg :viewBox="'0 0 ' + reviewChart.W + ' ' + reviewChart.H" class="trend-chart">
          <line v-for="(g, gi) in reviewChart.grid" :key="'rg' + gi" :x1="reviewChart.padX" :x2="reviewChart.W - reviewChart.padX" :y1="g.y" :y2="g.y" class="grid"/>
          <text v-for="(g, gi) in reviewChart.grid" :key="'rgt' + gi" :x="6" :y="g.y + 4" class="axis">{{ g.v }}</text>
          <path v-for="(ln, li) in reviewChart.lines" :key="'rl' + li" :d="ln.d" fill="none" :stroke="ln.color" stroke-width="2"/>
          <text :x="reviewChart.padX" :y="reviewChart.H - 6" class="axis">{{ reviewChart.first }}</text>
          <text :x="reviewChart.W - reviewChart.padX" :y="reviewChart.H - 6" text-anchor="end" class="axis">{{ reviewChart.last }}</text>
        </svg>
        <div class="legend">
          <span v-for="(ln, li) in reviewChart.lines" :key="'rl' + li" style="margin-right:14px">
            <span class="lg" :style="{background: ln.color}"></span>{{ ln.name }}
          </span>
        </div>
        <el-table :data="reviewSummary" size="small">
          <el-table-column prop="name" label="竞品" min-width="160"/>
          <el-table-column prop="days" label="采样天数" width="100"/>
          <el-table-column prop="last" label="最新评论数" width="110"/>
          <el-table-column prop="rating" label="最新平均评分" width="120"/>
          <el-table-column prop="products" label="覆盖商品" width="100"/>
        </el-table>
      </div>
      <div v-else-if="review" class="panel muted">暂无评论快照：VOC 定时任务产生数据后展示。</div>
      <div v-else class="panel muted">请选择竞品。</div>
    </template>

    <template v-else>
      <div v-if="adChart" class="panel">
        <svg :viewBox="'0 0 ' + adChart.W + ' ' + adChart.H" class="trend-chart">
          <line v-for="(g, gi) in adChart.grid" :key="'ag' + gi" :x1="adChart.padX" :x2="adChart.W - adChart.padX" :y1="g.y" :y2="g.y" class="grid"/>
          <text v-for="(g, gi) in adChart.grid" :key="'agt' + gi" :x="6" :y="g.y + 4" class="axis">{{ g.v }}</text>
          <path v-for="(ln, li) in adChart.lines" :key="'al' + li" :d="ln.d" fill="none" :stroke="ln.color" stroke-width="2"/>
          <text :x="adChart.padX" :y="adChart.H - 6" class="axis">{{ adChart.first }}</text>
          <text :x="adChart.W - adChart.padX" :y="adChart.H - 6" text-anchor="end" class="axis">{{ adChart.last }}</text>
        </svg>
        <div class="legend">
          <span v-for="(ln, li) in adChart.lines" :key="'al' + li" style="margin-right:14px">
            <span class="lg" :style="{background: ln.color}"></span>{{ ln.name }}
          </span>
        </div>
        <el-table :data="adsSummary" size="small">
          <el-table-column prop="name" label="竞品" min-width="160"/>
          <el-table-column prop="days" label="采样天数" width="100"/>
          <el-table-column prop="ads" label="最新在投" width="100"/>
          <el-table-column prop="new_ads" label="最新新增" width="100"/>
          <el-table-column prop="cumulative" label="窗口累计" width="100"/>
        </el-table>
      </div>
      <div v-else-if="ads" class="panel muted">暂无广告快照：导入 ATC CSV 或配置 Meta Ad Library 后产生数据点。</div>
      <div v-else class="panel muted">请选择竞品。</div>
    </template>
  </div>`,
};

/* ---------- P00 系统架构（自 mvp-demo 迁入主控制台，§19.1-7） ---------- */
const ARCH_HTML = `
  <div class="arch-layer"><div class="arch-box ui"><b>用户 / 管理后台</b><small>竞品搜索 / 行业分析 / 报告</small>
    <div class="chips"><span class="chip" data-goto="p01">P01 总览</span><span class="chip" data-goto="p03">P03 商品</span><span class="chip" data-goto="p04">P04 广告</span><span class="chip" data-goto="p06">P06 报告</span></div></div></div>
  <div class="arch-arrow">▼</div>
  <div class="arch-layer"><div class="arch-box agent"><b>AI 商业情报 Agent</b><small>Router / Product / Pricing / VOC / Ads / Report</small></div></div>
  <div class="arch-arrow">▼</div>
  <div class="arch-layer">
    <div class="arch-box"><b>Shopify</b><small>Crawler</small></div>
    <div class="arch-box"><b>Google Ads</b><small>Collector</small></div>
    <div class="arch-box"><b>Web/SEO</b><small>Crawler</small></div>
    <div class="arch-box"><b>Extension</b><small>单页采集 → CSV</small></div>
  </div>
  <div class="arch-arrow">▼</div>
  <div class="arch-layer"><div class="arch-box std"><b>数据标准化层</b><small>Product / Variant / Review / Price / Ad</small></div></div>
  <div class="arch-arrow">▼</div>
  <div class="arch-layer">
    <div class="arch-box"><b>SQLite / PostgreSQL</b></div>
    <div class="arch-box"><b>pgvector</b></div>
  </div>
  <div class="arch-arrow">▼</div>
  <div class="arch-layer"><div class="arch-box"><b>AI 引擎</b><small>Local LLM（黑盒：就绪 / 下载中 / 程序兜底）</small></div></div>`;

const P00Arch = {
  emits: ["navigate"],
  setup(props, { emit }) {
    const onClick = (e) => {
      const t = e.target.closest("[data-goto]");
      if (t) emit("navigate", t.dataset.goto);
    };
    return { ARCH_HTML, onClick };
  },
  template: `
  <div>
    <h2 class="page-title">P00 · 系统架构</h2>
    <div class="panel arch-wrap" @click="onClick">
      <h3>分层架构 · 点击 Chip 跳转对应页面</h3>
      <div class="arch-diagram" v-html="ARCH_HTML"></div>
    </div>
    <div class="panel">
      <h3>数据流（§17.3）</h3>
      <div class="flow-strip">
        <span>Extension 采集</span>→<span>直连同步入库（商品 / 评论 / 广告）</span>→<span>Shopify 全店 crawl</span>→<span>标准化</span>→<span>Router Agent</span>→<span>各子 Agent</span>→<span>AI 引擎</span>→<span>商业报告</span><span class="muted">（CSV 为离线兜底）</span>
      </div>
    </div>
  </div>`,
};

const { ElMessage, ElMessageBox } = ElementPlus;
const app = createApp(Main);
/* ---------- P10 行业扩展（Phase 6–8 骨架） ---------- */
const P10 = {
  props: { industry: { type: String, default: 'saas' } },
  setup(props) {
    const meta = ref({ label: '', description: '', focus: [], fields: [], phase: '', status: 'skeleton' });
    const items = ref([]);
    const loading = ref(false);
    const syncing = ref(false);
    const q = ref(qGet("p10_q"));
    const categorySel = ref(qList("p10_cat"));
    const sort = ref(qGet("p10_sort", "popularity") || "popularity");
    const order = ref(qGet("p10_order", "desc") || "desc");
    const linked = ref(qGet("p10_linked", ""));
    const page = ref(1);
    const size = ref(qNum("p10_size", 20));
    const categories = ref([]);
    const pageData = ref({ total: 0, limit: 20, offset: 0, linked_count: 0, categories: [] });
    const detail = ref(null);
    const syncUrl = () => qSet({
      p10_q: q.value.trim(), p10_cat: categorySel.value.join(","), p10_sort: sort.value, p10_order: order.value,
      p10_linked: linked.value, p10_size: size.value !== 20 ? size.value : "",
    });
    const load = async () => {
      loading.value = true;
      try {
        const p = new URLSearchParams({
          limit: String(size.value),
          offset: String((page.value - 1) * size.value),
          sort: sort.value,
          order: order.value,
        });
        if (q.value.trim()) p.set("q", q.value.trim());
        if (categorySel.value.length) p.set("category", categorySel.value.join(","));
        if (linked.value) p.set("linked", linked.value);
        const [s, list] = await Promise.all([
          api.get('/api/industry/summary'),
          api.get(`/api/industry/${props.industry}?` + p.toString()),
        ]);
        const found = (s.industries || []).find((x) => x.industry === props.industry) || {};
        meta.value = { ...(list.industry || {}), ...found };
        items.value = list.items || [];
        pageData.value = list;
        categories.value = list.categories || [];
      } catch { ElMessage.error('行业数据加载失败'); }
      finally { loading.value = false; }
    };
    const apply = () => { page.value = 1; syncUrl(); load(); };
    const toggleOrder = () => { order.value = order.value === "desc" ? "asc" : "desc"; apply(); };
    const chips = computed(() => {
      const out = [];
      if (q.value.trim()) out.push({ key: "q", label: "关键词：" + q.value.trim() });
      if (categorySel.value.length) out.push({ key: "cat", label: "品类：" + categorySel.value.join(" / ") });
      if (linked.value) out.push({ key: "linked", label: linked.value === "linked" ? "仅已关联竞品" : "仅未关联" });
      return out;
    });
    const removeChip = (key) => {
      if (key === "q") q.value = "";
      else if (key === "cat") categorySel.value = [];
      else if (key === "linked") linked.value = "";
      apply();
    };
    const resetFilters = () => {
      q.value = ""; categorySel.value = []; linked.value = "";
      sort.value = "popularity"; order.value = "desc"; apply();
    };
    const setPage = (v) => { page.value = v; load(); };
    const setSize = (v) => { size.value = v; page.value = 1; syncUrl(); load(); };
    const sync = async () => {
      syncing.value = true;
      try {
        const r = await api.post(`/api/industry/${props.industry}/sync`, {});
        if (r.synced > 0) ElMessage.success(`同步完成：新增/更新 ${r.synced} 条，累计 ${r.total} 条`);
        else ElMessage.warning(r.hint || '无可同步数据源');
        await load();
      } catch (e) { ElMessage.error(e?.detail || '同步失败'); }
      finally { syncing.value = false; }
    };
    const metaEntries = (row) => Object.entries(row?.metadata || {}).map(([k, v]) => ({ k, v: Array.isArray(v) ? v.join(' / ') : String(v) }));
    // 行业实体 × 竞品关联：打开详情即拉全量（含 competitor 对比块），候选仅建议、人工确认后落库
    const compDetail = ref(null);
    const matchList = ref(null);
    const linking = ref(false);
    const openDetail = (row) => {
      detail.value = row;
      matchList.value = null;
      api.get(`/api/industry/${props.industry}/${row.id}`).then((d) => (compDetail.value = d)).catch(() => (compDetail.value = null));
    };
    const closeDetail = () => { detail.value = null; compDetail.value = null; matchList.value = null; };
    const findMatches = async () => {
      try { matchList.value = (await api.get(`/api/industry/${props.industry}/${detail.value.id}/match`)).candidates || []; }
      catch { ElMessage.error('匹配失败'); }
    };
    const linkTo = async (competitorId) => {
      linking.value = true;
      try {
        const d = await api.post(`/api/industry/${props.industry}/${detail.value.id}/link`, { competitor_id: competitorId });
        compDetail.value = d;
        matchList.value = null;
        ElMessage.success(competitorId ? `已关联竞品：${d.competitor?.name || ''}` : '已解除关联');
        await load();
      } catch (e) { ElMessage.error(e?.detail || '操作失败'); }
      finally { linking.value = false; }
    };
    const fmtPrice = (min, max, cur) => (min == null && max == null ? '-' : `${cur || 'USD'} ${min ?? '-'} ~ ${max ?? '-'}`);
    const openUrl = (u) => { if (u) window.open(u, '_blank'); };
    onMounted(load);
    return { meta, items, loading, syncing, q, pageData, detail, load, sync, metaEntries, compDetail, matchList, linking, openDetail, closeDetail, findMatches, linkTo, fmtPrice, openUrl,
      categorySel, categories, sort, order, linked, page, size, apply, toggleOrder, chips, removeChip, resetFilters, setPage, setSize };
  },
  template: `
  <div>
    <h2 class="page-title">{{ meta.label || '行业扩展' }}</h2>
    <el-alert :type="meta.status === 'active' ? 'success' : 'info'" :closable="false" show-icon
      :title="(meta.phase || '') + ' · ' + (meta.description || '')"
      :description="meta.status === 'active' ? '数据来源：' + ((meta.sources || []).map(s => s.name + '×' + s.count).join('，') || '-') + (meta.last_sync ? '；最近同步 ' + meta.last_sync.slice(0, 16).replace('T', ' ') : '') : '骨架状态：点击「同步数据」从快照 feed / 官方 API 采集首批数据'"/>
    <div class="panel" style="margin:12px 0">
      <h3>筛选条件（关键词 / 品类多选 / 关联状态 / 排序）</h3>
      <div class="filter-bar">
        <el-input v-model="q" placeholder="搜索名称 / 厂商 / 品类" style="width:240px" clearable @change="apply" @keyup.enter="apply"/>
        <el-select v-model="categorySel" multiple collapse-tags collapse-tags-tooltip clearable placeholder="全部品类（可多选）" style="width:230px" :disabled="!categories.length" @change="apply">
          <el-option v-for="c in categories" :key="c" :label="c" :value="c"/>
        </el-select>
        <el-select v-model="linked" placeholder="关联状态" clearable style="width:150px" @change="apply">
          <el-option label="全部" value=""/>
          <el-option label="仅已关联竞品" value="linked"/>
          <el-option label="仅未关联" value="unlinked"/>
        </el-select>
        <el-select v-model="sort" style="width:140px" @change="apply">
          <el-option label="按热度" value="popularity"/>
          <el-option label="按评分" value="rating"/>
          <el-option label="按评论/下载" value="reviews"/>
          <el-option label="按价格" value="price"/>
          <el-option label="按名称" value="name"/>
        </el-select>
        <el-button size="small" @click="toggleOrder">{{ order === 'desc' ? '降序 ↓' : '升序 ↑' }}</el-button>
        <el-button type="primary" @click="apply">查询</el-button>
        <el-button type="success" :loading="syncing" @click="sync">同步数据</el-button>
        <el-tag v-for="f in (meta.focus || [])" :key="f" size="small" effect="plain">{{ f }}</el-tag>
      </div>
      <filter-chips :items="chips" :total="pageData.total" @remove="removeChip" @clear="resetFilters"/>
    </div>
    <div class="stat-grid">
      <div class="stat-card"><div class="label">实体数（全量）</div><div class="num">{{ meta.total || 0 }}</div></div>
      <div class="stat-card"><div class="label">当前筛选命中</div><div class="num">{{ pageData.total || 0 }}</div></div>
      <div class="stat-card clickable" :class="{active: linked==='linked'}" @click="linked = linked==='linked' ? '' : 'linked'; apply()"><div class="label">已关联竞品</div><div class="num" style="color:#3fb950">{{ pageData.linked_count || 0 }}</div></div>
      <div class="stat-card"><div class="label">厂商数 / 平均评分</div><div class="num">{{ meta.vendor_count || 0 }} <span style="font-size:13px" class="muted">/ {{ meta.avg_rating != null ? meta.avg_rating : '-' }}</span></div></div>
    </div>
    <el-empty v-if="!loading && !items.length" description="没有符合条件的数据：清空筛选，或点击「同步数据」采集首批情报"/>
    <el-table v-else :data="items" v-loading="loading" size="small" @row-click="openDetail" highlight-current-row style="cursor:pointer">
      <el-table-column prop="name" label="名称" min-width="220">
        <template #default="{row}"><span>{{ row.name }}</span></template>
      </el-table-column>
      <el-table-column prop="vendor" label="厂商" width="150"/>
      <el-table-column prop="category" label="品类" width="150"/>
      <el-table-column label="定价" min-width="150"><template #default="{row}">
        <span v-if="row.price_min || row.price_max">{{ row.currency }} {{ row.price_min != null ? row.price_min : '-' }} ~ {{ row.price_max != null ? row.price_max : '-' }}</span>
        <span v-else class="muted">{{ row.pricing_model || '-' }}</span>
      </template></el-table-column>
      <el-table-column prop="rating" label="评分" width="70"><template #default="{row}">{{ row.rating != null ? row.rating : '-' }}</template></el-table-column>
      <el-table-column prop="review_count" label="评论/下载" width="90"/>
      <el-table-column prop="popularity" label="热度" width="80"><template #default="{row}">{{ row.popularity != null ? row.popularity : '-' }}</template></el-table-column>
      <el-table-column label="竞品关联" width="100"><template #default="{row}">
        <el-tag v-if="row.competitor_id" size="small" type="success">已关联</el-tag>
        <span v-else class="muted">未关联</span>
      </template></el-table-column>
      <el-table-column prop="source" label="来源" width="150"/>
      <el-table-column label="操作" width="110" fixed="right">
        <template #default="{row}">
          <el-button v-if="row.url" size="small" link type="primary" @click.stop="openUrl(row.url)">官网</el-button>
          <el-button size="small" link type="primary" @click.stop="openDetail(row)">详情</el-button>
        </template>
      </el-table-column>
    </el-table>
    <pager :total="pageData.total || 0" :page="page" :size="size" :sizes="[20, 50, 100]" @update:page="setPage" @update:size="setSize"/>
    <el-drawer :model-value="!!detail" :title="detail ? detail.name : ''" size="460px" @update:model-value="(v) => { if (!v) closeDetail(); }" @close="closeDetail">
      <template v-if="detail">
        <p class="muted">{{ detail.description || '（无描述）' }}</p>
        <el-descriptions :column="1" border size="small" style="margin-top:12px">
          <el-descriptions-item label="厂商">{{ detail.vendor || '-' }}</el-descriptions-item>
          <el-descriptions-item label="品类">{{ detail.category || '-' }} / {{ detail.subcategory || '-' }}</el-descriptions-item>
          <el-descriptions-item label="定价模式">{{ detail.pricing_model || '-' }}</el-descriptions-item>
          <el-descriptions-item label="价格区间">{{ detail.currency }} {{ detail.price_min ?? '-' }} ~ {{ detail.price_max ?? '-' }}</el-descriptions-item>
          <el-descriptions-item label="评分 / 评论量">{{ detail.rating ?? '-' }} / {{ detail.review_count }}</el-descriptions-item>
          <el-descriptions-item label="热度">{{ detail.popularity ?? '-' }}</el-descriptions-item>
          <el-descriptions-item label="来源">{{ detail.source }}</el-descriptions-item>
          <el-descriptions-item label="最近同步">{{ (detail.last_seen || '').slice(0, 16).replace('T', ' ') }}</el-descriptions-item>
        </el-descriptions>
        <h4 style="margin:16px 0 8px">竞品关联</h4>
        <template v-if="compDetail && compDetail.competitor">
          <el-alert type="success" :closable="false" show-icon
            :title="'已关联：' + compDetail.competitor.name + '（' + (compDetail.competitor.domain || '-') + '）'"/>
          <el-table :data="[
              { k: '价格区间', ind: fmtPrice(detail.price_min, detail.price_max, detail.currency), comp: fmtPrice(compDetail.competitor.comparison.price_min, compDetail.competitor.comparison.price_max, detail.currency) + (compDetail.competitor.comparison.price_avg != null ? '（均价 ' + compDetail.competitor.comparison.price_avg + '）' : '') },
              { k: '评分', ind: detail.rating ?? '-', comp: compDetail.competitor.comparison.review_avg ?? '-' },
              { k: '评论量', ind: detail.review_count, comp: compDetail.competitor.comparison.review_count },
              { k: '热度 / 商品数', ind: detail.popularity ?? '-', comp: compDetail.competitor.comparison.product_count },
              { k: '广告素材数', ind: '—', comp: compDetail.competitor.comparison.ad_count },
            ]" size="small" border style="margin-top:8px">
            <el-table-column prop="k" label="对比项" width="110"/>
            <el-table-column prop="ind" label="行业情报" min-width="120"/>
            <el-table-column prop="comp" label="竞品库内监控" min-width="150"/>
          </el-table>
          <el-button size="small" type="danger" plain :loading="linking" style="margin-top:8px" @click="linkTo(null)">解除关联</el-button>
        </template>
        <template v-else>
          <el-button size="small" type="primary" plain :disabled="!detail" @click="findMatches">匹配竞品</el-button>
          <div v-if="matchList && !matchList.length" class="muted" style="margin-top:8px">库内竞品中未找到相似名称/厂商，可先添加竞品监控。</div>
          <el-table v-else-if="matchList" :data="matchList" size="small" border style="margin-top:8px">
            <el-table-column prop="name" label="竞品" min-width="110"/>
            <el-table-column prop="domain" label="域名" min-width="110"/>
            <el-table-column prop="score" label="匹配分" width="70"/>
            <el-table-column prop="reason" label="依据" min-width="120"/>
            <el-table-column label="操作" width="80"><template #default="{row}">
              <el-button size="small" type="primary" link :loading="linking" @click="linkTo(row.competitor_id)">关联</el-button>
            </template></el-table-column>
          </el-table>
        </template>
        <h4 style="margin:16px 0 8px">扩展情报</h4>
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item v-for="e in metaEntries(detail)" :key="e.k" :label="e.k">{{ e.v }}</el-descriptions-item>
        </el-descriptions>
        <el-link v-if="detail.url" :href="detail.url" target="_blank" type="primary" style="margin-top:12px">访问官网 ↗</el-link>
      </template>
    </el-drawer>
    <div class="muted" style="margin-top:10px">共 {{ pageData.total || 0 }} 条；采集遵循合规分层（快照 feed + 官方 API），不接支付/商店审核。</div>
  </div>`,
};

for (const [k, v] of Object.entries(ElementPlusIconsVue)) app.component(k, v);
for (const [k, v] of Object.entries({ ScopeBar, Desk, P01, P02, P03, P04, P05, P06, P07, P08, P09, P10, P13, Console, P00Arch, RangePicker, FilterChips, Pager, BarChart, DualAxisChart })) app.component(k, v);
app.use(ElementPlus);
app.mount("#app");