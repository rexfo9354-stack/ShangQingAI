# 商擎 AI（BIZENGINE）业务系统 · 页面架构与能力分析

> 分析对象：`llmlocal`（FastAPI 后端 + Vue3 单页前端）与 `extension`（Chrome MV3 浏览器扩展）
> 生成日期：2026-11-10
> 分析范围：前端页面结构、后端 API 能力、数据模型分层、业务闭环、成熟度与风险

---

## 一、系统总览

### 1.1 技术栈

| 层级 | 技术选型 | 说明 |
|---|---|---|
| 前端 | Vue 3（global 构建）+ Element Plus + marked | 单 HTML + 单 `app.js`，无构建工具、无 npm 依赖，CDN 本地化到 `static/vendor/` |
| 后端 | FastAPI + SQLAlchemy 2.0（Mapped/mapped_column） | 同步 Session，Pydantic 校验 |
| 存储 | SQLite（WAL 模式） | 单文件 `data/llm.db`，`PRAGMA cache_size=-32000`、`temp_store=MEMORY` |
| AI | 本地 Ollama + 可选云端 | `/api/ollama/*` 管理模型库；Agent 编排在 `agents` / `chat` 路由 |
| 采集 | 浏览器扩展（MV3 Side Panel）+ 直连同步 + CSV 兜底 | 扩展通过 `/api/extension/*` 与本地 Agent 通信 |
| 报告 | Markdown + PDF 导出 | `report_pdf.py` |

### 1.2 运行形态

- 单进程服务：`python -m uvicorn api.main:app --host 127.0.0.1 --port 5559`（**无 `--reload`**，改后端需重启）
- 静态资源禁用缓存（`no_cache_static` 中间件），避免旧 `app.js` 白屏
- 可选 Token 鉴权：`cfg.api_auth_token` 非空时，`/api/**` 须带 `Authorization: Bearer <token>` 或 `X-Api-Token`；为空时对 `127.0.0.1` 回环访问放行，公网/局域网须携带 Token

### 1.3 当前数据规模

| 域 | 表 | 行数 |
|---|---|---|
| 竞品与站点 | competitors / stores | 11 / 11 |
| 网站原生分类 | categories | 495 |
| 商品 | products / variants | 6,002 / 27,978 |
| 价格 | prices | 10,335 |
| 评论 | reviews / review_snapshots | 744 / 20,265 |
| 商品快照 | product_snapshots | 15,746 |
| 行业标准库（Phase 1） | industries / industry_categories / category_synonyms / category_attributes | 2 / 36 / 83 / 13 |
| 市场（Phase 2） | markets / website_markets / website_platforms | 5 / 16 / 11 |
| 分类映射（Phase 3） | category_mappings | 13（全部 auto_approved） |
| 商品-分类关系（Phase 4） | product_category_relations | 3,595（有效） |
| 统计快照（Phase 4） | website_category_stat_snapshot / website_stat_snapshot / market_category_stat_snapshot | 74 / 11 / 2（每批） |

---

## 二、前端页面架构

### 2.1 布局与路由机制

- 布局：左侧固定菜单（品牌区 + 15 个菜单项 + 底部状态）＋ 顶栏（运行状态、刷新）＋ 主视图 `<div class="main">`
- **路由不是 vue-router，而是 `view` 响应式状态 + URL hash**；主视图用 `v-if / v-else-if` 链式渲染，共 15 个分支
- 组件注册：`app.component()` 批量注册 `ScopeBar / P01…P13 / Console / P00Arch`
- 视觉：深色底 + 霓虹绿/青强调色，`.page-title`、`.panel`、`.stat-grid` 为统一版式原子类

### 2.2 页面清单

| view | 组件 | 页面标题 | 核心接口 | 能力要点 |
|---|---|---|---|---|
| `console` | Console | AI 控制台 | `/api/chat/sessions*`、`/api/analyze`、`/api/competitors`、`/api/discovery/suggest`、`/api/competitors/discover`、`/api/extension/import-csv`、`/api/search/embed`、`/api/p06/reports` | 多会话持久化、多 Agent 编排、Markdown 渲染、步骤（steps）回放、内嵌竞品创建/发现/CSV 导入向导、语义检索 |
| `p00` | P00Arch | P00 · 系统架构 | 无（静态 `ARCH_HTML`） | 分层架构图（Chip 可点击跳转）+ 数据流条带（§17.3） |
| `p01` | P01 | 总览 | `/api/p01/overview?industry=&market=` | KPI 卡（竞品/商品/广告/均价/促销占比/折扣）+ 热销商品 + 痛点 Top + 话题分布；**ScopeBar 行业/市场服务端过滤** |
| `p02` | P02 | 竞品 | `/api/p02/competitors?industry=&market=`、`/api/competitors`、`/api/competitors/discover`、`/api/connectors*` | 竞品列表/新建/自动发现、平台连接检测与质量分、目录抽屉、ScopeBar 过滤 |
| `p03` | P03 | 商品分析工作台 | `/api/p03/products`、`/api/p03/sites`、`/api/p03/sites/{id}/catalog`、`/api/products/cross-platform` | 从「行业 → 市场 → 站点 → 分类 → 商品」逐层收敛；分类分组三级回退（标准品类 → 站点分类 → product_type）；跨平台同款比对；未获取字段显示「暂无数据」 |
| `p04` | P04 | 广告（Google Ads Transparency 快照） | `/api/p04/ads`、`/api/ads/snapshot`、`/api/ads/import-dir` | 广告快照、批量导入、按竞品查看 |
| `p05` | P05 | VOC 评论分析 | `/api/p05/voc`、`/api/reviews/analyze`、`/api/voc/*` | 评论聚合与情感/主题分析、待分析队列、来源溯源（provenance） |
| `p06` | P06 | AI 市场报告 | `/api/p06/reports`、`/api/analyze` | 报告列表 + 选择 + Markdown 渲染 + 追问式生成 |
| `p07` | P07 | 竞品监控事件 | `/api/competitor-events`、`/acknowledge`、`/ignore`、`/api/workflows/events/{id}/triage`、`/api/p07/platform/env` | 事件流（价格/上新/广告变动）、处置（已读/忽略/分诊）、平台环境配置写入 |
| `p08` | P08 | 用户需求中心 | `/api/demand-candidates`、`/generate`、`/{id}/rationale`、`/{id}/confirm|reject|archive` | 需求候选生成 → 理由生成 → 确认/拒绝/归档，形成需求池 |
| `p09` | P09 | 商业机会中心 | `/api/opportunities*`（generate/evaluate/review/report/experiments）、`/api/workflows/runs*` | 机会生成 → 评分评估 → 评审 → 证据链 → 报告 → 实验跟踪；含工作流审批（pending_approval → approve/reject） |
| `p10` | P10（industry=`saas`） | SaaS 情报 | `/api/industry/summary`、`/api/industry/{industry}`、`/sync`、`/{id}/match`、`/link` | 行业实体目录、外部抓取同步、竞品实体匹配与关联（P10 行业扩展） |
| `p11` | P10（industry=`app`） | App / 插件市场 | 同上 | 同一组件的 **app** 行业实例（骨架态 `status=skeleton`） |
| `p12` | P10（industry=`b2b`） | B2B 工业品 | 同上 | 同一组件的 **b2b** 行业实例（骨架态 `status=skeleton`） |
| `p13` | P13 | 趋势分析 | `/api/trends/reviews`、`/api/trends/ads` | 按竞品 × 时间窗的评论量与广告投放趋势曲线 |

### 2.3 关键组件与复用

- **ScopeBar（Phase 5 新增）**：行业/市场双下拉，选项实时取自 `/api/v1/industries`、`/api/v1/markets?status=active`；选择即改写 query 并触发服务端过滤，P01/P02 共用
- **P10 单一组件三实例**：`industry` 作为 prop，`saas/app/b2b` 三个菜单项复用同一行业面板，降低重复实现
- **Console 嵌入式向导**：竞品发现、CSV 导入、报告跳转都在控制台内完成，形成"对话即操作"的入口

---

## 三、后端 API 能力矩阵

### 3.1 传统 `/api` 域（业务功能）

| 域 | 路由文件 | 关键端点 | 能力 |
|---|---|---|---|
| 仪表盘 | `dashboard.py` | `/api/p01/overview`、`/p02/competitors`、`/p03/products`、`/p03/sites`、`/p03/sites/{id}/catalog`、`/p04/ads`、`/p05/voc`、`/p06/reports`、`/p07/platform/env` | 各页面聚合查询（已支持 industry/market 过滤） |
| 竞品 | `competitors.py` | `GET/POST /api/competitors`、`POST /api/competitors/discover` | 竞品 CRUD 与基于种子/关键词的自动发现 |
| 连接器 | `connectors.py` | `/api/connectors`、`/quality`、`/{platform}/verify`、`/detect`、`/{platform}/sync`、`/sync-all` | 平台识别、连通性校验、数据质量分、增量同步 |
| 商品 | `products.py` | `/api/products`、`/import`、`/cross-platform`、`/{id}`、`/{id}/reviews`、`/{id}/keywords` | 商品列表/导入/删除、跨平台配对、评论与关键词 |
| 评论 | `reviews.py` | `/api/reviews`、`/pending`、`/analyze`、`/products/{id}/reviews/import`、`/reviews/fetch/{id}` | 评论待办、批量 AI 分析、抓取与导入 |
| 广告 | `ads.py` | `/api/ads`、`/snapshot`、`/import-dir` | 广告快照落库、目录批量导入 |
| VOC | `voc.py` | `/api/voc/centers`、`/voc/provenance`、`/analyze-pending`、`/demand-candidates/*` | 评论中心聚合、溯源补全、需求候选全生命周期（生成/理由/确认/拒绝/归档） |
| 机会 | `opportunities.py` | `/api/opportunities`、`/generate`、`/{id}/evidence`、`/report`、`/evaluate`、`/review`、`/experiments` | 机会生成、证据链、评分、评审、报告、实验 |
| 工作流 | `workflows.py` | `/api/workflows`、`/runs`、`/runs/{id}`、`/runs/{id}/{action}`、`/opportunities/generate`、`/events/{id}/triage` | 流程编排与人工审批闸门 |
| 事件/告警 | `events.py` | `/api/competitor-events`、`/{id}/acknowledge`、`/ignore`、`/api/alerts` | 竞品变动事件与告警处置 |
| 行业扩展 | `industry.py` | `/api/industry/summary`、`/{industry}`、`/{industry}/{id}`、`/sync`、`/{id}/match`、`/{id}/link` | 行业实体目录、外部抓取、竞品实体匹配关联（SaaS/App/B2B） |
| 扩展对接 | `extension.py` | `/api/extension/heartbeat`、`/categories`、`/import-csv` | 扩展心跳、分类下发、CSV 入库 |
| AI/检索 | `agents.py`、`chat.py`、`search.py`、`ollama.py`、`tasks.py` | `/api/chat/sessions*`、`/api/analyze`、`/api/search/semantic`、`/search/embed`、`/api/ollama/*`、`/api/tasks/{type}` | 会话持久化、Agent 编排、语义/向量检索、模型库管理、后台任务 |
| 运维 | `admin.py` | `/api/stats`、`/purge/{bucket}`、`/export/{table}`、`/ads/*`、`/competitors`、`/products`、`/reviews` | 数据规模统计、分桶清理、表导出、批量删除 |

### 3.2 标准化 `/api/v1` 域（Phase 1–5 新增）

| 域 | 路由文件 | 关键端点 | 能力 |
|---|---|---|---|
| 行业品类标准库 | `v1_industry.py` | `/api/v1/industries`、`/{id}/categories`、`/categories/{id}`、`/categories/{id}/synonyms`、`/categories/{id}/attributes`、`/category-matches?q=` | 行业/品类树（物化路径 + level）、同义词（locale × synonym_type）、属性字典、**同义词精确/归一化匹配候选** |
| 市场 | `v1_market.py` | `/api/v1/markets`、`/website-markets`、`/website-platforms` | 市场（country/region/global）、区域成员、站点覆盖关系（含证据/置信度/核验态）、站点平台识别（含检测方法与证据） |
| 分类映射 | `v1_mapping.py` | `/api/v1/category-mappings`、`/stats`、`/auto-approve`、`/{id}/approve`、`/{id}/reject` | 网站原生分类 → 标准品类映射，审核状态机（pending → auto_approved/approved/rejected）、覆盖率统计 |
| 统计 | `v1_stats.py` | `POST /api/v1/stats/refresh`、`/stats/overview`、`/stats/websites`、`/stats/categories`、`/stats/website-categories` | 统计快照全量校准；所有响带 `data_as_of / calculation_version / count_semantics / is_estimated / source_coverage` 口径元信息 |

### 3.3 横切能力

| 能力 | 实现 | 说明 |
|---|---|---|
| 鉴权 | `_auth_gate` 中间件 | 可选 Token；未配置时仅回环放行 |
| CORS | `CORSMiddleware` | 便于扩展与本地页面通信 |
| 静态缓存 | `no_cache_static` | `/static` 与首页强制 `no-store` |
| 页面挂载 | `StaticFiles` | `/static` 目录 + 首页返回 `index.html` |
| 统计口径 | `stats_snapshot.py` | 追加式快照、`calculation_version=1.0`、映射变更补偿同步 |
| 数据质量 | `data_quality.py` / `connectors/quality` | 连接器维度质量评分 |

---

## 四、数据模型分层（详见 `app/models/`）

### 4.1 采集层（原始事实）

`competitors` → `stores` → `categories` / `products` / `variants` / `prices` / `product_snapshots`
`reviews` / `review_snapshots`、`ads` / 广告快照、`web.py`（页面/SEO）、`external_signal`

### 4.2 标准化层（Phase 1–3）

| 表 | 归属 | 作用 |
|---|---|---|
| `industries` | Phase 1 | 行业（motorcycle / outdoor） |
| `industry_categories` | Phase 1 | 品类树（parent_id / code / path / level / schema_version / status） |
| `category_synonyms` | Phase 1 | 同义词（locale + synonym_type：alias/translation/abbreviation/spelling_variant） |
| `category_attributes` | Phase 1 | 品类属性字典（数据类型/单位/必填/可筛选） |
| `markets` / `market_members` | Phase 2 | 国家/区域/全球市场与成员关系 |
| `website_markets` | Phase 2 | 站点 × 市场覆盖（coverage_type / evidence / confidence / verified_status） |
| `website_platforms` | Phase 2 | 站点 × 平台（检测方法/证据/置信度/首次与最近检测时间） |
| `category_mappings` | Phase 3 | 网站原生分类 → 标准品类（映射类型/方法/置信度/审核态/证据） |
| `categories` 扩展字段 | Phase 3 | `normalized_name / source_type / source_record_id / first_seen_at / last_seen_at / status` |

### 4.3 关系与统计层（Phase 4）

- `product_category_relations`：商品 ↔ 网站分类 ↔ 标准品类，含 `valid_from / valid_to`（软失效）与 `mapping_id` 溯源
- `website_category_stat_snapshot`：网站 × 分类的 商品数/活跃数/有价数/有评论数/评论量/价格带
- `website_stat_snapshot`：网站级 分类覆盖、商品规模、最近成功入库时间
- `market_category_stat_snapshot`：市场 × 标准品类 × 站点类型的聚合规模

### 4.4 洞察与决策层

`demand_candidates`（需求池）、`opportunities` / `opportunity_experiments`（机会与实验）、`workflow_runs` / `workflow_steps`（流程与审批）、`reports`、`competitor_events` / `alerts`、`chat_sessions` / `chat_messages`、`industry_entities`（行业实体）

### 4.5 关键设计约定

- **SQLite INTEGER 自增主键**，不使用 UUID
- 删除策略：优先 `status` 停用（`active / disabled / merged`），必要才物理删除
- 幂等迁移：建表 `checkfirst=True`、`ALTER` 前 `PRAGMA table_info` 检查、`INSERT` 前按业务唯一键查重

---

## 五、端到端业务闭环

```
Extension 采集（ATC / 商品页 / 选中文字 / 图片）
        │  /api/extension/heartbeat · import-csv（离线兜底）
        ▼
直连同步入库（connectors → products / reviews / ads）
        │
        ▼
标准化（Phase 1-3）
  category-matches 候选 → category_mappings 审核 → 标准品类对齐
  competitors.country → website_markets；is_shopify → website_platforms
        │
        ▼
关系与统计（Phase 4）
  product_category_relations（crawl_collections → 关系）
  stats/refresh → 3 类快照（website_category / website / market_category）
        │
        ├──► P03 商品工作台（行业 → 市场 → 站点 → 分类 → 商品）
        ├──► P05 VOC（评论 → 情感/主题 → demand_candidates 需求池）
        └──► P07 事件流（价格/上新/广告变动 → alerts）
                        │
                        ▼
            P08 需求中心 → P09 机会中心（评分/证据/实验/审批）
                        │
                        ▼
                 P06 AI 市场报告（Markdown / PDF）
```

---

## 六、能力成熟度评估

评分标准：L1 概念验证 / L2 可用 / L3 稳定 / L4 规模化 / L5 平台化

| 能力域 | 现状 | 成熟度 | 主要缺口 |
|---|---|---|---|
| 数据采集 | 扩展 + 直连 + CSV 三通道，指纹池抗拦截 | L3 | 非 Shopify 站点抓取覆盖率有限；RSC/SPA 页面依赖扩展 |
| 品类标准化 | 36 个标准品类、83 条同义词、映射审核闭环 | L2 | 仅摩托车 5 大一级品类；495 个网站分类中仅 13 条映射（覆盖 2.6%） |
| 市场建模 | 5 个市场、站点覆盖关系含证据与置信度 | L2 | 站点覆盖以 `competitors.country` 单值推导，缺实测信号（语言/货币/物流页） |
| 统计口径 | 快照追加式、口径元信息完整、可重算 | L3 | 快照**无定时调度**（需手动 `POST /stats/refresh` 或脚本）；无历史对比视图 |
| 商品分析 | 三级下钻 + 跨平台比对 + 价格带 | L3 | 标准品类分组依赖映射审核；未映射商品落"未映射桶" |
| VOC 分析 | 评论分析 + 需求候选全生命周期 | L3 | 评论样本量小（744 条），结论代表性有限 |
| 机会与决策 | 生成/评分/证据/实验/审批完整链路 | L2 | 机会规则与权重缺可配置化；实验结论未回流校准 |
| AI 控制台 | 多会话持久化 + 多 Agent + 语义检索 | L3 | Agent 失败重试与成本可观测性偏弱 |
| 行业扩展（P10/P11/P12） | 单组件三实例，目录/匹配/关联可用 | L1–L2 | `saas/app/b2b` 为空骨架（`status=skeleton`），实体数据未填充 |
| 运维与治理 | 分桶清理、导出、质量分、可选 Token | L2 | 无审计日志、无角色权限、无备份轮转确认 |

---

## 七、架构风险与改进建议

### 7.1 风险

1. **单进程 + SQLite 写锁**：并发抓取与统计刷新会争抢写锁；商品量到 5 万级后实时聚合将明显变慢（现有快照机制是正确方向）
2. **前端单体 `app.js`**（约 2,900 行、15 个组件同文件）：无构建、无模块化，改动冲突与回归成本高
3. **映射覆盖率极低**（2.6%）：标准品类统计目前几乎全是"未映射桶"，P03 标准分组能力事实上未激活
4. **统计快照无调度**：`stats_snapshot.py` 已具备全量校准能力，但未接入定时任务，数据新鲜度依赖人工
5. **鉴权默认关闭**：未配置 `api_auth_token` 时任何本机进程均可读写全库
6. **P11/P12 为骨架页**：菜单已暴露但无数据，容易造成"能力已上线"的误判

### 7.2 建议（按投入产出排序）

| 优先级 | 建议 | 预期收益 |
|---|---|---|
| P0 | 把 `stats/refresh` 挂到 `scheduler`（每日/每次同步后触发） | 统计数据自动保鲜，P01/P03 不再显示过期口径 |
| P0 | 扩充同义词库并对 495 个网站分类批量重跑映射 + 人工抽检 | 映射覆盖率从 2.6% 提升到可用区间，激活标准品类统计 |
| P1 | 站点市场/平台识别接入实测信号（hreflang、货币、运费页） | `website_markets` 从"字段推导"升级为"证据驱动" |
| P1 | 前端按页面拆分 `static/pages/*.js`（ES module，仍免构建） | 降低 `app.js` 冲突面与回归风险 |
| P2 | 为 `/api/v1` 增加 OpenAPI 文档导出与契约测试 | 扩展与外部系统集成更稳 |
| P2 | 增加操作审计表（谁在何时改了映射/机会状态） | 满足多人协作与追溯 |
| P3 | P11/P12 明确标注"规划中"或补齐实体种子数据 | 避免能力误判 |

---

## 八、附录：关键文件索引

| 类别 | 路径 |
|---|---|
| 前端入口 | `llmlocal/static/index.html` |
| 前端主逻辑 | `llmlocal/static/app.js`（15 个页面组件 + ScopeBar） |
| 前端样式 | `llmlocal/static/style.css` |
| API 装配 | `llmlocal/api/main.py`（22 个 router + 鉴权/静态/缓存中间件） |
| 页面聚合服务 | `llmlocal/app/services/dashboard.py` |
| 统计快照服务 | `llmlocal/app/services/stats_snapshot.py` |
| 标准库路由 | `llmlocal/api/routes/v1_industry.py` / `v1_market.py` / `v1_mapping.py` / `v1_stats.py` |
| 数据模型 | `llmlocal/app/models/`（industry_std / market / mapping / stats / competitor / product / review / ad / event / opportunity / workflow / demand / chat …） |
| 迁移脚本 | `llmlocal/scripts/migrate_phase1_industry_std.py`、`migrate_phase2_market.py`、`migrate_phase3_mapping.py`、`migrate_phase4_relations.py`、`refresh_stats_snapshot.py` |
| 浏览器扩展 | `extension/manifest.json`、`sidepanel.js`、`background.js`、`content/extract-product.js` |
| 测试 | `llmlocal/tests/test_phase{1..5}_*.py`（合计 35 个 Phase 用例） |

---

*本文档基于源码与数据库现状静态分析生成；数据规模为分析时点快照。*
