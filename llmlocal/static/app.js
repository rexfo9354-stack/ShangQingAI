/* 竞品雷达 AI 平台 · Vue3 + Element Plus 前端 */
const { createApp, ref, reactive, computed, onMounted, watch, nextTick } = Vue;

const api = {
  get: (u) => fetch(u).then((r) => (r.ok ? r.json() : Promise.reject(r.status))),
  post: (u, body = {}) => fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => (r.ok ? r.json() : Promise.reject(r.status))),
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const Main = {
  setup() {
    // 深链：?view=p01 直达指定页面（console/p00..p13），便于文档引用与分享
    const _v = new URLSearchParams(location.search).get("view");
    const _views = new Set(["console", "p00", "p01", "p02", "p03", "p04", "p05", "p06", "p07", "p08", "p09", "p10", "p11", "p12", "p13"]);
    const view = ref(_views.has(_v) ? _v : "console");
    const status = ref({ db: false, ollama: false, ollama_models: [], extension: {}, price_monitor: {} });

    const refreshStatus = () => api.get("/api/status").then((d) => (status.value = d)).catch(() => {});
    onMounted(() => { refreshStatus(); setInterval(refreshStatus, 15000); });

    // §19.3 报告会话绑定：P06 点击「会话」→ 跳控制台并打开对应会话
    window.addEventListener("open-chat-session", (e) => { window.__pendingChatSession = e.detail && e.detail.id; view.value = "console"; });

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

    return { view, status, refreshStatus, engineLamp, engineText, crawlerLamp, crawlerText, extLamp, extText };
  },
  template: `
  <div class="layout">
    <div class="sidebar">
      <div class="brand"><span class="dot"></span>竞品雷达 AI</div>
      <el-menu :default-active="view" class="menu" @select="v => view = v">
        <el-menu-item index="console"><el-icon><ChatLineSquare/></el-icon>AI 控制台</el-menu-item>
        <el-menu-item index="p00"><el-icon><Share/></el-icon>系统架构</el-menu-item>
        <el-menu-item index="p01"><el-icon><Odometer/></el-icon>总览</el-menu-item>
        <el-menu-item index="p02"><el-icon><OfficeBuilding/></el-icon>竞品</el-menu-item>
        <el-menu-item index="p03"><el-icon><Goods/></el-icon>商品</el-menu-item>
        <el-menu-item index="p04"><el-icon><DataLine/></el-icon>广告</el-menu-item>
        <el-menu-item index="p05"><el-icon><ChatDotRound/></el-icon>VOC 评论</el-menu-item>
        <el-menu-item index="p07"><el-icon><Bell/></el-icon>竞品监控事件</el-menu-item>
        <el-menu-item index="p08"><el-icon><Aim/></el-icon>用户需求中心</el-menu-item>
        <el-menu-item index="p09"><el-icon><TrendCharts/></el-icon>商业机会中心</el-menu-item>
        <el-menu-item index="p13"><el-icon><Histogram/></el-icon>趋势分析</el-menu-item>
        <el-menu-item index="p06"><el-icon><Document/></el-icon>AI 市场报告</el-menu-item>
        <el-menu-item index="p10"><el-icon><Monitor/></el-icon>SaaS 情报</el-menu-item>
        <el-menu-item index="p11"><el-icon><Platform/></el-icon>App / 插件市场</el-menu-item>
        <el-menu-item index="p12"><el-icon><Box/></el-icon>B2B 工业品</el-menu-item>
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
      <Console v-if="view === 'console'" :status="status" @navigate="v => view = v" @refresh-status="refreshStatus"/>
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

/* ---------- P01 总览 ---------- */
const P01 = {
  setup() {
    const data = ref({ competitors: 0, products: 0, ads: 0, avg_price: 0, promo_ratio_pct: 0, avg_discount_pct: 0, hot_products: [], top_pain_points: [], topic_distribution: {}, opportunities: {} });
    onMounted(() => api.get("/api/p01/overview").then((d) => (data.value = d)).catch(() => {}));
    return { data };
  },
  template: `
  <div>
    <h2 class="page-title">总览</h2>
    <div class="stat-grid">
      <div class="stat-card"><div class="label">竞品</div><div class="num">{{ data.competitors }}</div></div>
      <div class="stat-card"><div class="label">商品</div><div class="num">{{ data.products }}</div></div>
      <div class="stat-card"><div class="label">活跃广告</div><div class="num">{{ data.ads }}</div></div>
      <div class="stat-card"><div class="label">平均价格</div><div class="num">\${{ data.avg_price }}</div></div>
      <div class="stat-card"><div class="label">促销占比</div><div class="num">{{ data.promo_ratio_pct }}%</div></div>
      <div class="stat-card"><div class="label">平均折扣</div><div class="num">{{ data.avg_discount_pct }}%</div></div>
    </div>
    <div class="panel"><h3>高热度产品</h3>
      <el-table :data="data.hot_products" size="small">
        <el-table-column prop="competitor" label="品牌" width="140"/>
        <el-table-column prop="product" label="产品"/>
        <el-table-column prop="price" label="价格" width="100"><template #default="{row}">\${{ row.price }}</template></el-table-column>
        <el-table-column prop="review_count" label="评论" width="90"/>
      </el-table>
    </div>
    <div class="panel"><h3>主要痛点（VOC 主题分布）</h3>
      <div v-for="(v,k) in data.topic_distribution" :key="k" style="margin:8px 0">
        <div style="display:flex;justify-content:space-between"><span>{{ k || '其他' }}</span><span>{{ v }}%</span></div>
        <el-progress :percentage="v" :show-text="false" :color="'#4f8cff'"/>
      </div>
      <div class="muted" style="margin-top:10px">
        <template v-if="data.top_pain_points && data.top_pain_points.length">
          <el-tag v-for="p in data.top_pain_points" :key="p.pain" effect="dark" style="margin:2px">{{ p.pain }}</el-tag>
        </template>
        <template v-else>暂无评论数据。</template>
      </div>
    </div>
    <div class="panel"><h3>市场机会速览</h3>
      <div class="muted">{{ data.opportunities?.whitespace || '请先在「AI 市场报告」生成报告。' }}</div>
    </div>
  </div>`,
};

/* ---------- P02 竞品 ---------- */
const P02 = {
  setup() {
    const rows = ref([]);
    const loading = ref(false);
    const form = reactive({ name: "", domain: "", industry: "" });
    const load = () => { loading.value = true; api.get("/api/p02/competitors").then((d) => (rows.value = d)).finally(() => (loading.value = false)); };
    const add = async () => {
      if (!form.domain) return;
      await api.post("/api/competitors", form);
      form.name = ""; form.domain = ""; form.industry = "";
      load();
    };
    const crawl = (id, withReviews = false) => {
      const qs = withReviews ? "?fetch_reviews=true&review_max_pages=15" : "";
      return api.post(`/api/competitors/${id}/crawl${qs}`).then(() => {
        ElMessage.success(withReviews ? "全店+评论采集中（耗时较长）" : "采集队列已提交");
        setTimeout(load, 2500);
      });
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
    onMounted(() => { load(); loadConnectors(); });
    return {
      rows, loading, form, add, crawl, discover, connectors, connectorsLoading, connectorsUpdated,
      syncingPlatform, syncResult, loadConnectors, syncAll, statusType, statusText,
      credDialog, openCred, saveCred, quality, qualityLoading, qualityVisible, loadQuality,
    };
  },
  template: `
  <div>
    <h2 class="page-title">竞品</h2>
    <el-form inline>
      <el-form-item label="名称"><el-input v-model="form.name" placeholder="xTool" style="width:140px"/></el-form-item>
      <el-form-item label="域名"><el-input v-model="form.domain" placeholder="xtool.com" style="width:180px"/></el-form-item>
      <el-form-item label="行业"><el-input v-model="form.industry" placeholder="激光雕刻机" style="width:150px"/></el-form-item>
      <el-button type="primary" @click="add">+ 添加竞品</el-button>
      <el-button @click="discover">自动发现</el-button>
      <el-button @click="load">刷新</el-button>
    </el-form>
    <el-table :data="rows" v-loading="loading" size="small">
      <el-table-column prop="name" label="品牌" width="130"/>
      <el-table-column prop="domain" label="域名" width="160"/>
      <el-table-column prop="country" label="国家" width="70"/>
      <el-table-column prop="platform" label="平台" width="100"><template #default="{row}"><el-tag :type="row.is_shopify ? 'primary' : 'info'" size="small">{{ row.platform }}</el-tag></template></el-table-column>
      <el-table-column prop="product_count" label="商品数" width="80"/>
      <el-table-column label="价格区间" width="120"><template #default="{row}">\${{row.price_range[0]}}–\${{row.price_range[1]}}</template></el-table-column>
      <el-table-column prop="main_categories" label="主要品类" min-width="160"><template #default="{row}"><span class="muted">{{ (row.main_categories||[]).join('，') }}</span></template></el-table-column>
      <el-table-column prop="ads_count" label="广告" width="70"/>
      <el-table-column label="操作" width="150">
        <template #default="{row}">
          <el-button size="small" type="primary" text @click="crawl(row.id)">采集全店</el-button>
          <el-link :href="row.homepage_url" target="_blank" type="info">官网</el-link>
        </template>
      </el-table-column>
    </el-table>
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
    const competitors = ref([]);
    const sel = ref(null);
    const load = () => {
      loading.value = true;
      const qs = sel.value ? `?competitor_id=${sel.value}` : "";
      api.get("/api/p03/products" + qs).then((d) => (rows.value = d)).finally(() => (loading.value = false));
    };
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
    onMounted(() => { api.get("/api/competitors").then((d) => (competitors.value = d)); load(); });
    watch(sel, load);
    return { rows, loading, competitors, sel, xp, xpLoading, xpVisible, xpMeta, loadCrossPlatform };
  },
  template: `
  <div>
    <h2 class="page-title">商品</h2>
    <div style="margin-bottom:12px">
      <el-select v-model="sel" clearable placeholder="全部竞品" style="width:200px">
        <el-option v-for="c in competitors" :key="c.id" :label="c.name" :value="c.id"/>
      </el-select>
      <el-button style="margin-left:10px" @click="load">刷新</el-button>
      <el-button type="primary" plain style="margin-left:10px" @click="loadCrossPlatform">跨平台关联</el-button>
    </div>
    <el-drawer v-model="xpVisible" title="跨平台同款商品" size="65%">
      <div class="muted" style="margin-bottom:10px">
        已关联 {{ xpMeta.count }} 组 / {{ xpMeta.products_linked }} 个商品；按标题归一化确定性关联。
      </div>
      <el-empty v-if="!xpLoading && !xp.length" description="当前没有跨平台同款商品：需至少两个平台采集到相同标题；接入 Amazon/eBay/Walmart 后自动生成。"/>
      <el-table v-else :data="xp" v-loading="xpLoading" size="small">
        <el-table-column prop="title" label="商品" min-width="220"/>
        <el-table-column prop="platform_count" label="平台数" width="80"/>
        <el-table-column label="平台" width="170"><template #default="{row}">
          <el-tag v-for="p in row.platforms" :key="p" size="small" style="margin:2px">{{ p }}</el-tag>
        </template></el-table-column>
        <el-table-column label="平台价格（中位）" min-width="220"><template #default="{row}">
          <el-tag v-for="(v, k) in row.price_by_platform" :key="k" size="small" effect="plain" style="margin:2px">
            {{ k }} \${{ v.median != null ? v.median : '-' }}
          </el-tag>
        </template></el-table-column>
        <el-table-column prop="price_spread_pct" label="价差" width="90"><template #default="{row}">
          <span :style="{ color: row.price_spread_pct > 20 ? '#f85149' : '#8b97a8' }">
            {{ row.price_spread_pct != null ? row.price_spread_pct + '%' : '-' }}
          </span>
        </template></el-table-column>
      </el-table>
    </el-drawer>
    <el-table :data="rows" v-loading="loading" size="small">
      <el-table-column prop="competitor" label="品牌" width="110"/>
      <el-table-column prop="title" label="产品" min-width="220"/>
      <el-table-column prop="price" label="价格" width="90"><template #default="{row}"><span>\${{ row.price }}</span><span v-if="row.discount_pct" style="color:#3fb950;margin-left:4px">-{{ row.discount_pct }}%</span></template></el-table-column>
      <el-table-column prop="variant_count" label="变体/套餐" width="90"/>
      <el-table-column label="套餐阶梯" min-width="180"><template #default="{row}">
        <el-tag v-for="v in (row.bundle_ladder||[]).slice(0,3)" :key="v.title" size="small" effect="plain" style="margin:2px">{{ v.title }} \${{ v.price }}</el-tag>
      </template></el-table-column>
      <el-table-column prop="rating" label="评分" width="70"/>
      <el-table-column prop="reviews_count" label="评论" width="70"/>
      <el-table-column prop="ads_count" label="广告" width="70"/>
    </el-table>
  </div>`,
};

/* ---------- P04 广告 ---------- */
const P04 = {
  setup() {
    const rows = ref([]);
    const loading = ref(false);
    const load = () => { loading.value = true; api.get("/api/p04/ads").then((d) => (rows.value = d)).finally(() => (loading.value = false)); };
    const doSnapshot = () => api.post("/api/ads/snapshot").then(() => { ElMessage.success("快照完成"); load(); });
    const importDir = () => api.post("/api/ads/import-dir").then((d) => { ElMessage.success(`导入 ${d.imported} 条`); load(); });
    onMounted(load);
    return { rows, loading, load, doSnapshot, importDir };
  },
  template: `
  <div>
    <h2 class="page-title">广告（Google Ads Transparency 快照）</h2>
    <div style="margin-bottom:12px">
      <el-button type="primary" @click="doSnapshot">写入快照</el-button>
      <el-button @click="importDir">导入 data/ads 目录</el-button>
      <el-button @click="load">刷新</el-button>
      <span class="muted" style="margin-left:10px">持久度 = 活跃天数 + 素材数 + 快照数 + 价格变化（推断指标，非官方花费）</span>
    </div>
    <el-table :data="rows" v-loading="loading" size="small">
      <el-table-column prop="advertiser" label="广告主" width="140"/>
      <el-table-column prop="product_guess" label="产品" width="120"/>
      <el-table-column prop="headline" label="标题" min-width="200"><template #default="{row}"><span class="muted">{{ row.headline }}</span></template></el-table-column>
      <el-table-column prop="channel" label="渠道" width="90"/>
      <el-table-column prop="format" label="格式" width="80"/>
      <el-table-column prop="price" label="价格" width="80"><template #default="{row}">{{ row.price ? '$' + row.price : '-' }}</template></el-table-column>
      <el-table-column prop="active_days" label="活跃天数" width="80"/>
      <el-table-column label="热度" width="140"><template #default="{row}">
        <el-progress :percentage="row.persistence_score" :show-text="true" :color="row.persistence_score >= 70 ? '#3fb950' : row.persistence_score >= 40 ? '#d29922' : '#8b97a8'"/>
      </template></el-table-column>
      <el-table-column prop="landing_page" label="落地页" min-width="180"><template #default="{row}"><el-link :href="row.landing_page" target="_blank" type="primary">{{ row.landing_page }}</el-link></template></el-table-column>
    </el-table>
  </div>`,
};

/* ---------- P05 VOC ---------- */
const P05 = {
  setup() {
    const data = ref({ sentiment: {}, topic_distribution: {}, top_pain_points: [], samples: [], buckets: {} });
    const loading = ref(false);
    const load = () => { loading.value = true; api.get("/api/p05/voc").then((d) => (data.value = d)).finally(() => (loading.value = false)); };
    const analyze = async () => {
      const r = await api.post("/api/reviews/analyze");
      ElMessage.success(`已分类 ${r.classified} 条待分析评论`);
      load();
    };
    onMounted(load);
    return { data, loading, load, analyze };
  },
  template: `
  <div>
    <h2 class="page-title">VOC 评论分析</h2>
    <div style="margin-bottom:12px">
      <el-button type="primary" @click="analyze">AI 分类待分析评论</el-button>
      <el-button @click="load">刷新</el-button>
    </div>
    <div class="stat-grid">
      <div class="stat-card"><div class="label">正面</div><div class="num" style="color:#3fb950">{{ data.sentiment.positive || 0 }}</div></div>
      <div class="stat-card"><div class="label">负面</div><div class="num" style="color:#f85149">{{ data.sentiment.negative || 0 }}</div></div>
      <div class="stat-card"><div class="label">中性</div><div class="num">{{ data.sentiment.neutral || 0 }}</div></div>
      <div class="stat-card"><div class="label">评论总数</div><div class="num">{{ data.total_reviews || 0 }}</div></div>
    </div>
    <div class="panel"><h3>痛点主题分布（%）</h3>
      <div style="display:flex;flex-wrap:wrap;gap:20px">
        <div v-for="(v,k) in data.topic_distribution" :key="k" style="min-width:180px">
          <div style="display:flex;justify-content:space-between"><span>{{ k || '其他' }}</span><span>{{ v }}%</span></div>
          <el-progress :percentage="v" :show-text="false" :stroke-width="8" color="#d29922"/>
        </div>
      </div>
    </div>
    <div class="panel"><h3>痛点 TOP</h3>
      <el-table :data="data.top_pain_points" size="small">
        <el-table-column prop="pain" label="痛点"/>
        <el-table-column prop="count" label="出现次数" width="110"/>
      </el-table>
    </div>
    <div class="panel"><h3>评论样本</h3>
      <el-table :data="data.samples" size="small">
        <el-table-column prop="rating" label="评分" width="70"/>
        <el-table-column prop="sentiment" label="情感" width="90"><template #default="{row}"><el-tag :type="row.sentiment==='positive'?'success':row.sentiment==='negative'?'danger':'info'" size="small">{{ row.sentiment }}</el-tag></template></el-table-column>
        <el-table-column prop="content" label="内容" min-width="300"/>
        <el-table-column prop="topic" label="主题" width="90"/>
        <el-table-column prop="pain_point" label="痛点" width="160"/>
      </el-table>
    </div>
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
    const filters = reactive({ event_type: '', severity: '', status: 'open' });
    const load = () => {
      loading.value = true;
      const qs = new URLSearchParams();
      if (filters.event_type) qs.set('event_type', filters.event_type);
      if (filters.severity) qs.set('severity', filters.severity);
      if (filters.status) qs.set('status', filters.status);
      qs.set('limit', '100');
      api.get('/api/competitor-events?' + qs.toString()).then((d) => (events.value = d)).finally(() => (loading.value = false));
      api.get('/api/alerts?only_unacknowledged=true&limit=50').then((d) => (alerts.value = d)).catch(() => {});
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
    return { events, alerts, loading, filters, load, ack, ignore, ackAlert, triage, evLabel, evType, SEVERITY_COLOR, EVENT_LABEL };
  },
  template: `
  <div>
    <h2 class="page-title">竞品监控事件</h2>
    <div style="margin-bottom:12px">
      <el-select v-model="filters.event_type" clearable placeholder="事件类型" style="width:140px">
        <el-option v-for="(v,k) in EVENT_LABEL" :label="v.text" :value="k"/>
      </el-select>
      <el-select v-model="filters.severity" clearable placeholder="严重度" style="width:120px;margin-left:8px">
        <el-option v-for="s in ['critical','high','medium','low']" :label="s" :value="s"/>
      </el-select>
      <el-select v-model="filters.status" clearable placeholder="状态" style="width:140px;margin-left:8px">
        <el-option label="未处理(open)" value="open"/>
        <el-option label="已确认" value="acknowledged"/>
        <el-option label="已忽略" value="ignored"/>
      </el-select>
      <el-button @click="load" style="margin-left:8px">刷新</el-button>
    </div>
    <el-table :data="events" v-loading="loading" size="small">
      <el-table-column prop="detected_at" label="检测时间" width="170"><template #default="{row}"><span class="muted">{{ (row.detected_at||'').slice(0,19).replace('T',' ') }}</span></template></el-table-column>
      <el-table-column prop="event_type" label="事件" width="110"><template #default="{row}"><el-tag size="small" :type="evType(row.event_type)">{{ evLabel(row.event_type) }}</el-tag></template></el-table-column>
      <el-table-column prop="severity" label="严重度" width="100"><template #default="{row}"><span :style="{color: SEVERITY_COLOR[row.severity], fontWeight:'600'}">{{ row.severity }}</span></template></el-table-column>
      <el-table-column prop="change_summary" label="变化摘要" min-width="300"/>
      <el-table-column prop="product_id" label="商品ID" width="90"/>
      <el-table-column label="操作" width="200">
        <template #default="{row}">
          <el-button size="small" type="primary" text @click="ack(row.id)">确认</el-button>
          <el-button size="small" text @click="ignore(row.id)">忽略</el-button>
          <el-button size="small" type="warning" text @click="triage(row.id)">审批处置</el-button>
        </template>
      </el-table-column>
    </el-table>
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
    const majorCN = (k) => (centers.value.major_topic_system && centers.value.major_topic_system[k]) || k;
    const loadCenters = () => api.get('/api/voc/centers').then((d) => (centers.value = d)).catch(() => {});
    const loadItems = (status = '') => {
      loading.value = true;
      api.get('/api/demand-candidates' + (status ? '?status=' + status : '')).then((d) => (items.value = d.items)).finally(() => (loading.value = false));
    };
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
    return { centers, items, detail, loading, detailLoading, majorCN, loadItems, loadCenters, generate, openDetail, setStatus, genRationale, genRationaleAll };
  },
  template: `
  <div>
    <h2 class="page-title">用户需求中心</h2>
    <div style="margin-bottom:12px">
      <el-button type="primary" @click="generate">从评论生成需求候选（幂等）</el-button>
      <el-button @click="genRationaleAll">补全需求解释（不补评分）</el-button>
      <el-button @click="loadItems()">全部状态</el-button>
      <el-button @click="loadItems('draft')">仅 draft</el-button>
      <el-button @click="loadCenters(); loadItems()">刷新</el-button>
    </div>
    <div class="stat-grid">
      <div class="stat-card"><div class="label">已分析评论（去重后）</div><div class="num">{{ centers.analyzed_unique }}</div></div>
      <div class="stat-card"><div class="label">评论总数</div><div class="num">{{ centers.total_reviews }}</div></div>
      <div class="stat-card"><div class="label">重复评论剔除</div><div class="num">{{ centers.duplicate_excluded }}</div></div>
      <div class="stat-card"><div class="label">需求候选</div><div class="num">{{ items.length }}</div></div>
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
    <div class="panel"><h3>需求候选列表（确定性评分 0–100，人工评审）</h3>
      <el-table :data="items" v-loading="loading" size="small" @row-click="openDetail" style="cursor:pointer">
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

    const loadItems = (status = '') => {
      loading.value = true;
      api.get('/api/opportunities' + (status ? '?status=' + status : ''))
        .then((d) => (items.value = d.items)).finally(() => (loading.value = false));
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
    return { items, loading, detail, drawer, report, form, runs, runDetail, experiments, expForm, finishForm,
      loadItems, loadRuns, openRun, startRun, decideRun, generate, openDetail, setStatus, loadReport, evaluate,
      loadExperiments, addExperiment, openFinish, finishExperiment, resultTag, scoreColor, pct };
  },
  template: `
  <div>
    <h2 class="page-title">商业机会中心</h2>
    <div style="margin-bottom:12px">
      <el-button type="primary" @click="generate">从多源信号生成机会候选（幂等）</el-button>
      <el-button @click="loadItems()">全部状态</el-button>
      <el-button @click="loadItems('draft')">仅 draft</el-button>
      <el-button @click="loadItems('confirmed')">已确认</el-button>
    </div>
    <div class="stat-grid">
      <div class="stat-card"><div class="label">机会候选</div><div class="num">{{ items.length }}</div></div>
      <div class="stat-card"><div class="label">高置信（≥0.6）</div><div class="num">{{ items.filter(i => i.confidence >= 0.6).length }}</div></div>
      <div class="stat-card"><div class="label">已确认</div><div class="num">{{ items.filter(i => i.status === 'confirmed').length }}</div></div>
      <div class="stat-card"><div class="label">有缺数据</div><div class="num">{{ items.filter(i => i.confidence < 0.6).length }}</div></div>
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
    <div class="panel"><h3>机会列表（确定性评分 0–100 · 缺失分项按可用权重归一）</h3>
      <el-table :data="items" v-loading="loading" size="small" @row-click="openDetail" style="cursor:pointer">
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
    const html = computed(() => current.value ? marked.parse(current.value.content_md || "# （无内容）") : "");
    const question = ref("我想进入激光雕刻机市场，预算 $1000，帮我找一个切入点。");
    const asking = ref(false);
    const loadList = () => api.get("/api/p06/reports").then((d) => { reports.value = d; if (!current.value && d.length) select(d[0]); });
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
    return { reports, current, html, question, asking, select, ask, openSession, exportReport };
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
      <el-card style="width:280px;flex-shrink:0">
        <template #header>历史报告</template>
        <el-menu>
          <el-menu-item v-for="r in reports" :key="r.id" index="r.id" @click="select(r)">
            <el-icon><Document/></el-icon>{{ r.title.slice(0, 22) }}<span v-if="r.chat_session_id" class="sess-link" title="打开来源会话" @click.stop="openSession(r.chat_session_id)">#{{ r.chat_session_id }}</span>
          </el-menu-item>
        </el-menu>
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
    const renderMd = (t) => marked.parse(t || "");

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
      const es = new EventSource(`/api/analyze/stream?q=${encodeURIComponent(q)}&session_id=${current.value || ""}`);
      es.addEventListener("session", (e) => {
        try {
          const d = JSON.parse(e.data);
          if (d.id && d.id !== current.value) { current.value = d.id; refreshSessions(); }
        } catch {}
      });
      es.addEventListener("step", (e) => {
        try { msg.steps.push(JSON.parse(e.data)); scrollBottom(); } catch {}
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
      visible: false, step: 0, industry: "激光雕刻机", region: "美国", siteType: "shopify",
      seeds: "", running: false, found: [], failed: [], selected: [], crawling: false,
    });
    const wizMarket = computed(() =>
      [wiz.industry.trim(), wiz.region !== "全球" ? wiz.region : "", wiz.siteType === "shopify" ? "Shopify" : ""].filter(Boolean).join(" ")
    );
    const openWizard = () => {
      Object.assign(wiz, { visible: true, step: 0, running: false, found: [], failed: [], selected: [], crawling: false });
    };
    const wizNext = () => { if (wiz.step < 4) wiz.step += 1; };
    const wizPrev = () => { if (wiz.step > 0) wiz.step -= 1; };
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
        await addStep(msg, "Discovery Agent", `发现 ${wiz.found.length} 个候选竞品（失败 ${wiz.failed.length}）`);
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
      try {
        for (const id of wiz.selected) {
          const c = wiz.found.find((x) => x.id === id);
          await addStep(msg, "Shopify Crawler", `${(c && c.domain) || "#" + id} 全店采集中…`);
          await api.post(`/api/competitors/${id}/crawl`);
        }
        msg.text = `已对 **${wiz.selected.length}** 个竞品触发全店采集 → 「竞品」/「商品」页查看。`;
        wiz.visible = false;
      } catch {
        msg.error = true; msg.text = "批量采集部分失败：请查看服务端日志。";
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
    const sem = reactive({ q: "", results: [], loading: false, building: false, note: "", done: false });
    const semSearch = async () => {
      if (!sem.q.trim()) return;
      sem.loading = true; sem.done = false; sem.note = "";
      try {
        const d = await api.get(`/api/search/semantic?q=${encodeURIComponent(sem.q.trim())}`);
        if (d.available === false) { sem.note = d.detail || "向量引擎不可用（云端模式或未拉取 bge-m3）"; sem.results = []; }
        else { sem.results = d.results || []; sem.note = `索引 ${d.indexed || 0} 条 · ${d.model}`; }
      } catch { sem.note = "搜索失败"; }
      finally { sem.loading = false; sem.done = true; }
    };
    const semBuild = async () => {
      sem.building = true; sem.note = "";
      try {
        const d = await api.post("/api/search/embed");
        sem.note = d.available === false ? (d.detail || "向量引擎不可用") : `已构建 ${d.embedded} 条向量（${d.model}）`;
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
      messages, input, asking, listEl, renderMd, ask, chips,
      csvDialog, onCsvFile, engine, pull, startPull, side, loadSide,
      treeKey, treeProps, loadNode, onNodeClick, detail,
      sem, semSearch, semBuild, semOpen,
      sessions, current, switchSession, newSession, removeSession,
      wiz, wizMarket, openWizard, wizNext, wizPrev, wizRun, wizCrawl, toggleCand,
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
            <div class="hello">你好，我是竞品雷达 AI。直接问商业问题，或点下方快捷指令开始：</div>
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
            </div>
          </div>
        </div>
        <div class="chips-bar">
          <span class="chip" v-for="c in chips" :key="c.label" @click="c.action">{{ c.label }}</span>
        </div>
        <div class="chat-input">
          <el-input v-model="input" type="textarea" :rows="2" placeholder="例如：分析 xtool 的价格策略 / 激光雕刻机美国市场切入点" @keyup.enter.exact.prevent="ask()"/>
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
                <el-button text size="small" :loading="sem.building" @click="semBuild">构建/更新向量</el-button>
                <span v-if="sem.note" class="muted sem-note">{{ sem.note }}</span>
              </div>
              <div v-for="r in sem.results" :key="r.kind + '-' + r.id" class="sem-item" @click="semOpen(r)">
                <div class="sem-head">
                  <span class="chip-type" :class="r.kind">{{ r.kind === 'product' ? '商品' : '评论' }}</span>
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
          <div class="wiz-tip muted">要分析哪个行业 / 品类？</div>
          <el-input v-model="wiz.industry" placeholder="如：激光雕刻机 / 宠物用品"/>
        </div>
        <div v-else-if="wiz.step === 1">
          <div class="wiz-tip muted">目标市场（国家 / 地区）？</div>
          <label class="wiz-radio"><input type="radio" value="美国" v-model="wiz.region"/> 美国</label>
          <label class="wiz-radio"><input type="radio" value="欧洲" v-model="wiz.region"/> 欧洲</label>
          <label class="wiz-radio"><input type="radio" value="东南亚" v-model="wiz.region"/> 东南亚</label>
          <label class="wiz-radio"><input type="radio" value="全球" v-model="wiz.region"/> 全球</label>
        </div>
        <div v-else-if="wiz.step === 2">
          <div class="wiz-tip muted">优先探测哪类站点？</div>
          <label class="wiz-radio"><input type="radio" value="shopify" v-model="wiz.siteType"/> Shopify 独立站（products.json 全店采集）</label>
          <label class="wiz-radio"><input type="radio" value="all" v-model="wiz.siteType"/> 全部类型</label>
        </div>
        <div v-else-if="wiz.step === 3">
          <div class="wiz-tip muted">可选：填入已知竞品域名作为种子（逗号 / 换行分隔）</div>
          <el-input v-model="wiz.seeds" type="textarea" :rows="3" placeholder="xtool.com, ortur.net"/>
        </div>
        <div v-else>
          <div class="wiz-tip muted">确认条件并执行：</div>
          <div class="wiz-summary">行业 <b>{{ wiz.industry || '（未填）' }}</b> · 市场 <b>{{ wiz.region }}</b> · 站点 <b>{{ wiz.siteType === 'shopify' ? 'Shopify 独立站' : '全部' }}</b> · 种子 <b>{{ wiz.seeds ? '有' : '无' }}</b></div>
          <el-button type="primary" :loading="wiz.running" :disabled="!wiz.industry.trim()" @click="wizRun">开始发现</el-button>
          <div v-if="wiz.found.length" class="wiz-results">
            <div class="muted" style="margin:12px 0 6px">发现 {{ wiz.found.length }} 个候选（勾选后可触发全店采集）：</div>
            <div v-for="c in wiz.found" :key="c.id" class="wiz-cand">
              <label><input type="checkbox" :checked="wiz.selected.includes(c.id)" @change="toggleCand(c.id)"/>
                <b>{{ c.name || c.domain }}</b> <span class="muted">· {{ c.domain }} · 商品 {{ c.product_count ?? '-' }}</span></label>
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
    const tab = ref('price');
    const days = ref(90);
    const data = ref(null);
    const review = ref(null);
    const ads = ref(null);
    const loading = ref(false);
    const selId = ref(null);

    const load = async () => {
      if (!cid.value) { data.value = null; return; }
      loading.value = true;
      try {
        data.value = await api.get(`/api/p02/competitors/${cid.value}/price-trends`);
        selId.value = (data.value.products || [])[0]?.id ?? null;
      } catch { data.value = null; }
      finally { loading.value = false; }
    };

    const loadReview = async () => {
      if (!cid.value) { review.value = null; return; }
      loading.value = true;
      try {
        review.value = await api.get(`/api/trends/reviews?competitor_id=${cid.value}&days=${days.value}`);
      } catch { review.value = null; }
      finally { loading.value = false; }
    };

    const loadAds = async () => {
      if (!cid.value) { ads.value = null; return; }
      loading.value = true;
      try {
        ads.value = await api.get(`/api/trends/ads?competitor_id=${cid.value}&days=${days.value}`);
      } catch { ads.value = null; }
      finally { loading.value = false; }
    };

    const loadTrend = () => (tab.value === 'price' ? load() : tab.value === 'reviews' ? loadReview() : loadAds());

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

    // 评论 / 广告趋势：复用同一折线绘制（多序列共用 Y 轴）
    const buildSeriesChart = (rows, keys) => {
      rows = (rows || []).filter((r) => r.date && keys.some((k) => r[k] != null));
      if (!rows.length) return null;
      const W = 620, H = 240, padX = 50, padY = 22;
      const vals = rows.flatMap((r) => keys.map((k) => r[k]).filter((v) => v != null));
      let min = Math.min(...vals), max = Math.max(...vals);
      if (min === max) { min -= 1; max += 1; }
      const fmt = (v) => (Math.abs(v) >= 1000 ? Math.round(v) : Math.round(v * 100) / 100);
      const t0 = Date.parse(rows[0].date), t1 = Date.parse(rows[rows.length - 1].date), tspan = t1 - t0 || 1;
      const x = (t) => padX + ((W - padX * 2) * (t - t0)) / tspan;
      const y = (v) => H - padY - ((H - padY * 2) * (v - min)) / (max - min);
      const lines = {};
      for (const k of keys) {
        const pts = rows.filter((r) => r[k] != null).map((r) => ({ t: Date.parse(r.date), v: r[k] }));
        lines[k] = pts.length
          ? pts.map((p, i) => `${i ? 'L' : 'M'}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(' ')
          : null;
      }
      const pts = rows.map((r) => ({ ...r, t: Date.parse(r.date) }));
      return { W, H, padX, padY, pts, x, y, lines,
        grid: [min, (min + max) / 2, max].map((v) => ({ v: fmt(v), y: y(v) })),
        first: rows[0], last: rows[rows.length - 1] };
    };

    const reviewChart = computed(() => buildSeriesChart(review.value && review.value.points, ['review_count']));
    const adChart = computed(() => buildSeriesChart(ads.value && ads.value.points, ['ads', 'new_ads']));
    const coolingCount = computed(() => {
      const stores = (data.value && data.value.price_monitor && data.value.price_monitor.stores) || [];
      return stores.filter((s) => (s.cooldown_remaining_seconds || 0) > 0).length;
    });

    onMounted(async () => {
      competitors.value = await api.get("/api/p02/competitors").catch(() => []);
      if (competitors.value.length) { cid.value = competitors.value[0].id; await loadTrend(); }
    });
    watch(cid, loadTrend);

    return { competitors, cid, tab, days, data, review, ads, loading, selId, sel, chart, reviewChart, adChart,
      coolingCount, load, loadTrend, buildSeriesChart };
  },
  template: `
  <div>
    <h2 class="page-title">趋势分析</h2>
    <div class="panel">
      <el-radio-group v-model="tab" size="small" @change="loadTrend">
        <el-radio-button label="price">价格</el-radio-button>
        <el-radio-button label="reviews">评论</el-radio-button>
        <el-radio-button label="ads">广告</el-radio-button>
      </el-radio-group>
      <div class="trend-bar" style="margin-top:10px">
        <el-select v-model="cid" placeholder="选择竞品" style="width:280px">
          <el-option v-for="c in competitors" :key="c.id" :value="c.id" :label="c.name + ' · ' + c.domain"/>
        </el-select>
        <el-select v-if="tab !== 'price'" v-model="days" style="width:120px" @change="loadTrend">
          <el-option :value="30" label="近 30 天"/>
          <el-option :value="90" label="近 90 天"/>
          <el-option :value="180" label="近 180 天"/>
          <el-option :value="365" label="近 365 天"/>
        </el-select>
        <template v-if="tab === 'price' && data">
          <span class="muted">商品 {{ data.product_count }} · 有变动 {{ data.changed_count }} · 价格监测 {{ data.price_monitor?.interval_min ?? '-' }} 分钟<span v-if="coolingCount"> · 限流冷却 {{ coolingCount }} 店</span></span>
        </template>
        <span v-else-if="tab === 'reviews' && review" class="muted">商品 {{ review.product_count }} · 采样 {{ review.points.length }} 天</span>
        <span v-else-if="tab === 'ads' && ads" class="muted">窗口内广告 {{ ads.ad_count }} 条 · 采样 {{ ads.points.length }} 天</span>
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
      <div v-if="review && review.points.length" class="panel">
        <svg v-if="reviewChart" :viewBox="'0 0 ' + reviewChart.W + ' ' + reviewChart.H" class="trend-chart">
          <line v-for="(g, gi) in reviewChart.grid" :key="'rg' + gi" :x1="reviewChart.padX" :x2="reviewChart.W - reviewChart.padX" :y1="g.y" :y2="g.y" class="grid"/>
          <text v-for="(g, gi) in reviewChart.grid" :key="'rgt' + gi" :x="6" :y="g.y + 4" class="axis">{{ g.v }}</text>
          <path :d="reviewChart.lines.review_count" class="price"/>
          <circle v-for="(p, i) in reviewChart.pts" :key="i" :cx="reviewChart.x(p.t)" :cy="reviewChart.y(p.review_count)" r="3" class="dot"/>
          <text :x="reviewChart.padX" :y="reviewChart.H - 6" class="axis">{{ reviewChart.first.date }}</text>
          <text :x="reviewChart.W - reviewChart.padX" :y="reviewChart.H - 6" text-anchor="end" class="axis">{{ reviewChart.last.date }}</text>
        </svg>
        <div class="legend"><span class="lg price"></span>评论数（同日同商品取最新快照）</div>
        <el-table :data="review.points" size="small" max-height="220">
          <el-table-column prop="date" label="日期" width="110"/>
          <el-table-column prop="review_count" label="评论数" width="100"/>
          <el-table-column label="平均评分" width="100"><template #default="{row}">{{ row.avg_rating ?? '—' }}</template></el-table-column>
          <el-table-column prop="products" label="商品数" width="80"/>
        </el-table>
      </div>
      <div v-else-if="review" class="panel muted">暂无评论快照：VOC 定时任务产生数据后展示。</div>
      <div v-else class="panel muted">请选择竞品。</div>
    </template>

    <template v-else>
      <div v-if="ads && ads.points.length" class="panel">
        <svg v-if="adChart" :viewBox="'0 0 ' + adChart.W + ' ' + adChart.H" class="trend-chart">
          <line v-for="(g, gi) in adChart.grid" :key="'ag' + gi" :x1="adChart.padX" :x2="adChart.W - adChart.padX" :y1="g.y" :y2="g.y" class="grid"/>
          <text v-for="(g, gi) in adChart.grid" :key="'agt' + gi" :x="6" :y="g.y + 4" class="axis">{{ g.v }}</text>
          <path :d="adChart.lines.ads" fill="none" stroke="#4e6ef2" stroke-width="2"/>
          <path v-if="adChart.lines.new_ads" :d="adChart.lines.new_ads" fill="none" stroke="#d29922" stroke-width="2" stroke-dasharray="4 3"/>
          <circle v-for="(p, i) in adChart.pts" :key="i" :cx="adChart.x(p.t)" :cy="adChart.y(p.ads)" r="3" class="dot"/>
          <text :x="adChart.padX" :y="adChart.H - 6" class="axis">{{ adChart.first.date }}</text>
          <text :x="adChart.W - adChart.padX" :y="adChart.H - 6" text-anchor="end" class="axis">{{ adChart.last.date }}</text>
        </svg>
        <div class="legend"><span class="lg price"></span>在投广告 <span class="lg cmp"></span>当日新增</div>
        <el-table :data="ads.points" size="small" max-height="220">
          <el-table-column prop="date" label="日期" width="110"/>
          <el-table-column prop="ads" label="在投" width="80"/>
          <el-table-column prop="new_ads" label="新增" width="80"/>
          <el-table-column prop="cumulative_ads" label="窗口内累计" width="110"/>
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
    const q = ref('');
    const pageData = ref({ total: 0, limit: 100, offset: 0 });
    const detail = ref(null);
    const load = async () => {
      loading.value = true;
      try {
        const [s, list] = await Promise.all([
          api.get('/api/industry/summary'),
          api.get(`/api/industry/${props.industry}?limit=100&q=${encodeURIComponent(q.value)}`),
        ]);
        const found = (s.industries || []).find((x) => x.industry === props.industry) || {};
        meta.value = { ...(list.industry || {}), ...found };
        items.value = list.items || [];
        pageData.value = list;
      } catch { ElMessage.error('行业数据加载失败'); }
      finally { loading.value = false; }
    };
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
    return { meta, items, loading, syncing, q, pageData, detail, load, sync, metaEntries, compDetail, matchList, linking, openDetail, closeDetail, findMatches, linkTo, fmtPrice, openUrl };
  },
  template: `
  <div>
    <h2 class="page-title">{{ meta.label || '行业扩展' }}</h2>
    <el-alert :type="meta.status === 'active' ? 'success' : 'info'" :closable="false" show-icon
      :title="(meta.phase || '') + ' · ' + (meta.description || '')"
      :description="meta.status === 'active' ? '数据来源：' + ((meta.sources || []).map(s => s.name + '×' + s.count).join('，') || '-') + (meta.last_sync ? '；最近同步 ' + meta.last_sync.slice(0, 16).replace('T', ' ') : '') : '骨架状态：点击「同步数据」从快照 feed / 官方 API 采集首批数据'"/>
    <div style="margin:12px 0;display:flex;gap:8px;align-items:center">
      <el-input v-model="q" placeholder="搜索名称 / 厂商 / 品类" style="width:240px" clearable @keyup.enter="load"/>
      <el-button type="primary" @click="load">查询</el-button>
      <el-button type="success" :loading="syncing" @click="sync">同步数据</el-button>
      <el-tag v-for="f in (meta.focus || [])" :key="f" size="small" effect="plain">{{ f }}</el-tag>
    </div>
    <div class="stat-grid">
      <div class="stat-card"><div class="label">实体数</div><div class="num">{{ meta.total || 0 }}</div></div>
      <div class="stat-card"><div class="label">厂商数</div><div class="num">{{ meta.vendor_count || 0 }}</div></div>
      <div class="stat-card"><div class="label">平均评分</div><div class="num">{{ meta.avg_rating != null ? meta.avg_rating : '-' }}</div></div>
      <div class="stat-card"><div class="label">状态</div><div class="num">{{ meta.status === 'active' ? '已接入' : '骨架' }}</div></div>
    </div>
    <el-empty v-if="!loading && !items.length" description="尚无数据：点击「同步数据」采集首批情报"/>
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
      <el-table-column prop="source" label="来源" width="160"/>
      <el-table-column label="操作" width="110" fixed="right">
        <template #default="{row}">
          <el-button v-if="row.url" size="small" link type="primary" @click.stop="openUrl(row.url)">官网</el-button>
          <el-button size="small" link type="primary" @click.stop="openDetail(row)">详情</el-button>
        </template>
      </el-table-column>
    </el-table>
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
for (const [k, v] of Object.entries({ P01, P02, P03, P04, P05, P06, P07, P08, P09, P10, P13, Console, P00Arch })) app.component(k, v);
app.use(ElementPlus);
app.mount("#app");