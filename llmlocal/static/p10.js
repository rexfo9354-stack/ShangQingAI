/* P10 行业扩展组件（Phase 6–8）
   由 app.js 拆出（前端拆分，2026-11-16）：
   本文件须在 app.js 之前加载——app.js 末尾注册全局组件 P10 时必须已定义。 */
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

