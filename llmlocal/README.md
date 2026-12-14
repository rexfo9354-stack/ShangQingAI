# 商擎AI · 本地竞品商业情报 AI Agent 平台

> 完整架构与 V1→V5 路线图见：[../竞品商业情报AI-Agent平台_架构与路线图.md](../竞品商业情报AI-Agent平台_架构与路线图.md)

本地部署的「程序采集计算 + 本地大模型理解推理」竞品情报系统。不是"爬虫 + Ollama 聊天"拼盘，而是数据链驱动：

```
竞品发现 → Shopify 全店数据 → 商品标准化 → 价格 → Reviews/VOC
        → Google Ads 快照 → 历史变化 → 商品关联 → AI 推理 → 市场机会
```

核心原则（准确性优先）：

```
程序 → 获取事实       程序 → 计算指标       LLM → 理解事实
LLM → 发现关系        LLM → 做商业分析     LLM → 生成报告
```

## 架构

```
                        用户 / 管理后台
             竞品搜索 / 行业分析 / 报告（Vue3 + Element Plus）
                              │
                              ▼
                     AI 商业情报 Agent（LangGraph）
     Router → Product / Pricing / Review(VOC) / Ads / SEO / Opportunity / Report
                              │
          ┌───────────────────┼───────────────────┐
          ▼                   ▼                   ▼
   Shopify Crawler      Ads Collector         Web/SEO Crawler
          │                   │                   │
          └───────────────────┼───────────────────┘
                              ▼
                      数据标准化层 Product/Variant/Price/Ad/Page
                              │
              ┌───────────────┼───────────────┐
              ▼               ▼               ▼
       SQLite / PostgreSQL   Ollama(Qwen)    pvvector(可选)
        + 历史快照表           + BGE-M3 嵌入
```

## MVP 交互演示（无需后端）

双击或在浏览器打开：

**[`static/mvp-demo.html`](static/mvp-demo.html)**

AI 平台 P01–P06（总览/竞品/商品/广告/VOC/报告）  
演示数据：xTool 激光雕刻机竞品场景 · 支持「加载演示数据」「一键分析广告」「生成 AI 报告」

## 快速开始

```bash
cd llmlocal

# 1) 环境
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # 按需改 DATABASE_URL / OLLAMA_MAIN_MODEL

# 2) 本地模型
ollama pull qwen2.5:7b          # 主模型（商业分析/报告）
ollama pull qwen2.5:3b          # 小模型（分类/抽取，可选）
ollama pull bge-m3              # Embedding（可选）

# 3) 种子演示数据（xTool：7 商品 / 11 评论 / 4 广告 + 快照历史）
python scripts\seed_demo.py

# 4) 启动
python -m uvicorn api.main:app --host 127.0.0.1 --port 5559 --reload
# 打开 http://127.0.0.1:5559/static/mvp-demo.html
```

没有 Ollama 也能跑：所有 Agent 都有「程序侧兜底」输出，只是少了 LLM 点评。

## 6 个页面

| 页面 | 路由 | 内容 |
|---|---|---|
| P01 总览 | `/api/p01/overview` | 竞品/商品/广告/均价/促销比/热品/痛点/机会速览 |
| P02 竞品 | `/api/p02/competitors` | 品牌、平台、Shopify判定、商品数、价格区间、品类、广告数 |
| P03 商品 | `/api/p03/products` | 商品、Variant、Bundle 阶梯、评分、评论、广告 |
| P04 广告 | `/api/p04/ads` | 广告主、产品、素材、落地页、First/Last Seen、**持久度热度** |
| P05 VOC | `/api/p05/voc` | 正面/负面/中性、主题分布、痛点 TOP、评论样本 |
| P06 AI 报告 | `/api/p06/reports` | 自然语言提问 → Router → 报告（Markdown） |

## 关键设计

### 1. 程序算指标，LLM 只定性
- `app/processors/pricing.py`：折扣率、套餐阶梯、价格带、促销率——纯函数。
- `app/processors/normalize.py`：`products.json` → 标准化 Product/Variant。
- LLM 只负责：策略归类、痛点归类、机会发现、报告措辞。

### 2. 历史快照 = 长期价值
- `product_snapshots`：价格/上下架/文案变化。
- `ad_snapshots`：广告首末次展示、素材/文案/价格变化 → **持久度评分**：
  `活跃天数 + 快照数 + 素材数 + 价格变化`（推断指标，非官方花费）。

### 3. 广告数据边界（诚实标注）
Google Ads Transparency Center **无官方 API**。系统定位为「公共广告情报 + 历史快照」：
- **获取**：广告主/素材/文案/Landing Page/部分日期/展示量区间；
- **不获取**：CPC/预算/CTR/CPA/ROAS；
- **入库方式**：把 ATC 手动导出的快照放进 `data/ads/*.csv|json`，调 `POST /api/ads/import-dir`；
  Landing URL host 可喂给 Shopify 爬虫闭环。未来可接 BigQuery 公开数据集 `google_ads_transparency_center`（EEA）。

### 4. Agent 编排
`app/agents/graph.py`：配置 `USE_LANGGRAPH=true` 走 LangGraph（Router → 条件分支 → 报告），
无 LangGraph 环境自动退化为顺序管线。所有节点都是纯 Python 函数，LLM 只做 JSON 结构化输出。

## CLI

```bash
python scripts\crawl_cli.py discover --market "laser engraver" --seeds xtool.com,acmer.com
python scripts\crawl_cli.py crawl     --domain xtool.com
python scripts\crawl_cli.py ads-import
python scripts\crawl_cli.py analyze   --q "激光雕刻机美国市场切入点"
```

## CSV 导入（扩展导出或第三方数据）

```bash
python tools\import_csv.py file.csv --type auto --domain xtool.com
# --type: auto/products/reviews/competitors/ads（按表头自动识别）
```

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/p01…p06/…` | 六个页面数据 |
| GET | `/api/status` `/api/config` | 状态 / 配置 |
| POST | `/api/competitors` `…/discover` `…/{id}/crawl` `…/{id}/assess` | 竞品增/发现/采集/复核 |
| GET/POST | `/api/products` `/api/products/{id}` | 商品列表 / 情报画像（价格历史+广告+评论趋势） |
| GET/POST | `/api/reviews` `/api/reviews/analyze` `/api/reviews/fetch/{id}` | VOC 查询 / AI 分类 / Playwright 抓评论 |
| GET/POST | `/api/ads` `/api/ads/snapshot` `/api/ads/import-dir` | 广告列表 / 快照 / 目录导入 |
| POST | `/api/analyze` `/api/agents/run` | 自然语言分析 / 单 Agent 触发 |
| GET/POST | `/api/tasks` | 采集任务 |

## Docker Compose（PostgreSQL + pgvector + Redis）

```bash
docker compose up -d postgres redis
# 然后 .env 里设：DATABASE_URL=postgresql+psycopg2://llmlocal:llmlocal@127.0.0.1:5432/llmlocal
# 全容器：docker compose up --build
```

## 目录结构

```
llmlocal/
├── api/            FastAPI（main + routes/dashboard|competitors|products|reviews|ads|agents|tasks）
├── app/
│   ├── config.py   .env 统一配置
│   ├── db.py       SQLite 默认 / PostgreSQL 可选
│   ├── models/     17 张表（competitors…embeddings）
│   ├── llm/        Ollama 客户端 + 全部 Agent 提示词
│   ├── crawler/    Shopify store / 竞品发现 / ATC 广告导入
│   ├── processors/ 价格与标准化（纯计算）
│   ├── services/   P01–P06 查询、商品情报画像、调度器
│   └── agents/     Router + 7 个 Agent + LangGraph
├── scripts/        seed_demo.py / crawl_cli.py
├── tools/          import_csv.py
├── static/         Vue3 + Element Plus（6 页面）
├── tests/          test_pricing.py
├── data/           llm.db / ads 导入目录
└── docker-compose.yml / Dockerfile
```

## V1→V5 落地状态

| 阶段 | 内容 | 状态 |
|---|---|---|
| V1 采集 | Shopify 全店（products.json+Playwright）/ CSV / 标准化入库 | ✅ |
| V2 本地 AI | Ollama + Product/VOC/Pricing Agent + 画像JSON | ✅ |
| V3 广告 | ATC 导入 + 快照 + 持久度评分 + Ads Agent | ✅（手动/CLI 导入） |
| V4 历史情报 | 快照 Diff + 趋势（价格/评论/广告） | ✅ 数据结构就绪，CLI 调度 |
| V5 商业决策 | Router → Opportunity → Report 自然语言问答 | ✅ |

> 与 AIUEBridge 同构：`数据/工具层 + 本地模型 + Agent + 自动化`，只是执行对象从 UE 编辑器换成竞品电商数据。