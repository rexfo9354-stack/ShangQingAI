# 商擎AI · Web 端（本地 Agent 控制台）

> 入口：`http://127.0.0.1:5559/static/mvp-demo.html`  
> 代码：`llmlocal/static/mvp-demo.html` + `llmlocal/api/` + `llmlocal/app/`  
> 启动：`llmlocal/start.bat`（uvicorn @ **5559**，须用项目 `.venv`）

---

## 1. 解决的问题

| 痛点 | Web 端方案 |
|------|------------|
| 竞品数据分散在浏览器收藏、表格、人工记忆 | 统一入库 SQLite，P01–P06 一页总览 |
| 价格变动难追溯 | `ProductSnapshot` / `PriceEvent` 时间线 + P03/P02 ECharts 走势 |
| 广告情报与商品/竞品割裂 | P04 广告 + P02 竞品 + P03 商品关联展示 |
| 大模型分析不可控、易幻觉 | **程序算指标 + LLM 只输出 JSON**；Ollama 离线时规则兜底 |
| 插件采集与后台数据不同步 | `agent-bridge` + `agent-data-changed` 双向刷新；扩展删/增同步 DB |

---

## 2. 技术架构

### 2.1 总览

```
┌─────────────────────────────────────────────────────────────┐
│  mvp-demo.html（单页 · 产品中台 / 广告中台 / 服务中台）        │
│  ECharts · agentFetchJson · postMessage ↔ 扩展               │
└───────────────────────────┬─────────────────────────────────┘
                            │ HTTP /api/*
┌───────────────────────────▼─────────────────────────────────┐
│  FastAPI（api/main.py）端口 5559                               │
│  dashboard · products · competitors · ads · agents · ollama  │
└───────────────────────────┬─────────────────────────────────┘
                            │
        ┌───────────────────┼───────────────────┐
        ▼                   ▼                   ▼
  app/services/*      app/crawler/*         app/agents/*
  dashboard/insight   shopify/capture_import  keyword/product/…
  price_insight       ads_collector           graph + prompts
        │                   │
        └─────────┬─────────┘
                  ▼
           SQLite llmlocal/data/llm.db
                  │
                  ▼
           Ollama @ 127.0.0.1:11434（可选，默认 qwen2.5:7b）
```

### 2.2 分层职责

| 层 | 目录 | 职责 |
|----|------|------|
| 展示 | `static/mvp-demo.html` | P01–P06 UI、采集器配置、AI 模型页、DB 管理 |
| API | `api/routes/*.py` | REST 接口、CORS、静态资源 no-cache |
| 业务 | `app/services/` | 页面聚合查询、价格洞察、管理删库 |
| 采集 | `app/crawler/` | Shopify 全店、扩展 import、ATC 广告入库 |
| 智能 | `app/agents/` + `app/llm/` | Agent JSON 调用、Prompt、Ollama 客户端 |
| 模型 | `app/models/` | Competitor / Store / Product / Ad / Review … |

### 2.3 数据流（与插件）

```
扩展 POST /api/products/import
  → capture_import.import_captures
  → shopify.upsert_product（Product + Variant + ProductSnapshot + PriceEvent）
  → background notifyAgentDemoPages
  → agent-bridge.js → mvp-demo loadAppData()
```

删除对称：`POST /api/products/import/delete` + demo 侧 `notifyExtensionLocalRemove`。

---

## 3. 功能实现（页面与 API）

### 3.1 产品中台

| 页面 | 菜单名 | 主要 API | 功能要点 |
|------|--------|----------|----------|
| **P01** | 竞品概览 | `GET /api/p01/overview` | 竞品/商品/广告数、均价、热品、痛点速览 |
| **P03** | 商品库 | `GET /api/p03/products` | 按主网址筛选；详情 `GET /api/products/{id}` |
| **P02** | 竞品监测 | `GET /api/p02/competitors` | 侧栏竞品列表；详情含广告情报 + **商品价格监测** |
| **P05** | VOC | `GET /api/p05/voc` | 评论情感、主题、痛点 |
| **P06** | AI 报告 | `POST /api/analyze`、`GET /api/p06/reports` | 自然语言 → Router → 多 Agent → Markdown |
| **P07** | 产品机会平台 | `GET /api/p07/platform`、`GET /api/p07/platform/integrations`、`POST /api/p07/platform/fetch`、`POST /api/p07/platform/analyze` | 混合架构 · 8 类数据源 · 外部 API 拉取入库 · 统一 Signal（含 ContentDemand）· Ollama 仅解读 |

**P07 外部拉取（`.env` 配密钥后可用）**

- `POST /api/p07/platform/fetch` body：`{ "query": "portable power station", "geo": "US", "sources": ["google_serp","google_trends","reddit","youtube","meta_ad_library"] }`
- Serper 或 SerpAPI → `Keyword` + `DemandSignal`；pytrends → `DemandSignal`；Reddit → `PainPoint` + `ContentDemand`；YouTube → `ContentDemand` + `Keyword`；Meta Ad Library → `ads` 表（`channel=meta`）+ 摘要信号
- 环境变量见 `llmlocal/.env.example`（`SERPER_API_KEY` / `SERPAPI_API_KEY`、`YOUTUBE_API_KEY`、`REDDIT_*`、`META_*`、`POP_DEFAULT_GEO`）

**P03 商品详情（插件同步商品）**

- 头部：主图左置 + 标题/元信息/标签  
- **商品描述**、**投放关键词 [AI]**（`POST /api/products/{id}/keywords`）  
- KPI：现价 / 折扣 / 评论 / 关联广告  
- **价格走势**：仅当 `price_history.length >= 2` 时展示 ECharts（现价 + 原价虚线）  
- 变体表、评论洞察、关联广告、采集元数据  

**P02 商品价格监测**

- `GET /api/p02/competitors/{id}/price-trends`  
- 按 `handle` 去重商品列表；点击行切换 ECharts 走势  
- 列表字段：`price_changed`、`price_delta`、`price_points`  

**P02 竞品操作**

- 删除竞品：`deleteCompetitorEntry` → Admin API，同步清理商品/广告  
- 侧栏搜索、P01 紧凑表跳转 P02  

### 3.2 广告中台

| 页面 | 功能 |
|------|------|
| **P04 广告情报** | 竞品侧栏 + 平台 Tab；投放概览 ECharts；关键词展示（ATC 无真实关键词时为占位池） |
| **cfg-crawl 采集器** | 依赖 **扩展桥** 触发 ATC RPC/DOM 采集；域名与 P04 竞品列表联动 |

扩展入库广告：`POST /api/ads`（background `importAdsToAgent`）。

### 3.3 服务中台

- **系统架构**（P00）：架构图高亮  
- **cfg-ai**：Ollama 状态、模型拉取/加载、`/api/ollama/*`  
- **cfg-crawl / cfg-atc**：采集参数（平台分组、分格式扫描、组间间隔等，由扩展执行）  
- **DB 管理**：竞品/商品/广告表维护（Admin routes）  

### 3.4 AI 与 Agent

| Agent | 触发 | 说明 |
|-------|------|------|
| `keywords` | P03「提炼关键词」 | 四类投放词；Ollama JSON；离线规则兜底 |
| `product` / `pricing` / `voc` / `ads` / `seo` / `opportunity` / `report` | `POST /api/agents/run` 或 `/api/analyze` | 见 `app/llm/prompts.py` |

配置：`OLLAMA_MAIN_MODEL`（默认 `qwen2.5:7b`）、`LLM_ENABLED`。

### 3.5 价格洞察（程序侧）

- 实现：`app/services/price_insight.py`  
- 时间线优先 **ProductSnapshot**（每次插件同步一条），无快照则用 **PriceEvent**  
- 变动检测：唯一价格点或末两次差值 > $0.004  
- **非后台自动爬价**：无定时任务时，只有「再次同步/全店 crawl」才会新增点  

可选调度：`app/services/scheduler.py`（`SCHEDULER_ENABLED=true` 独立进程，**start.bat 不启动**）。

---

## 4. 关键前端机制

| 机制 | 说明 |
|------|------|
| `loadAppData()` | 并行拉 P01/P02/P03，渲染各页 |
| `p03DetailCache` / `p02PriceCache` | 详情与价格趋势会话缓存 |
| `refreshFromExtensionSync` | 监听 `agent-data-changed` 防抖刷新 |
| `notifyExtensionLocalRemove` | Demo 删商品/竞品时通知扩展清 local store |
| `agentFetchJson` | 统一请求 `127.0.0.1:5559` |
| ECharts | 平台广告柱线图、P04 概览、P02/P03 价格折线 |

---

## 5. 部署与约束

| 项 | 说明 |
|----|------|
| 端口 | **5559** 为扩展桥接唯一推荐端口；8000 仅兼容 |
| 数据库 | 默认 SQLite `data/llm.db`；Docker Compose 可选 Postgres/Redis |
| 静态缓存 | Middleware 对 `/static` 强制 no-store |
| 诚实边界 | ATC 无官方 API；无 CPC/预算；广告关键词非 Google 真实投放词 |

---

## 6. 相关文件索引

| 用途 | 路径 |
|------|------|
| 主 UI | `llmlocal/static/mvp-demo.html` |
| 启动 | `llmlocal/start.bat` |
| API 入口 | `llmlocal/api/main.py` |
| 扩展入库 | `llmlocal/app/crawler/capture_import.py` |
| 商品 upsert | `llmlocal/app/crawler/shopify.py` |
| 价格服务 | `llmlocal/app/services/price_insight.py` |
| 关键词 Agent | `llmlocal/app/agents/keyword_agent.py` |
| 架构长文 | `llmlocal/竞品商业情报AI-Agent平台_架构与路线图.md` |

---

## 7. 与插件端协作

详见 [`插件端-竞品雷达扩展.md`](./插件端-竞品雷达扩展.md)。

- 扩展 → Agent：商品/广告 import、删除  
- Agent → 扩展：数据变更广播、Demo 删库反向清理  
- Demo → 扩展：`agent-bridge` 发起 ATC 采集等（需扩展已加载且 SW 存活）
