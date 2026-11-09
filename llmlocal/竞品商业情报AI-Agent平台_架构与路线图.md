# 竞品商业情报 AI Agent 平台 — 架构与路线图

> **文档用途**：本地部署「Shopify 全店抓取 + Google Ads 竞品广告 + 评论/VOC + 价格 + 商品结构 + 长期变化追踪」的完整架构说明与实施路线。  
> **整理时间**：2026-09-16  
> **本地实现目录**：[`llmlocal/`](llmlocal/)（FastAPI + Ollama + LangGraph + Playwright）  
> **浏览器采集入口**：[`extension/`](extension/)（Chrome 扩展 · 单页采集与 CSV 导出）

---

## 目录

1. [产品定位与核心思想](#1-产品定位与核心思想)
2. [整体架构](#2-整体架构)
3. [技术栈](#3-技术栈)
4. [程序 vs LLM 分工原则](#4-程序-vs-llm-分工原则)
5. [分层系统设计](#5-分层系统设计)
6. [数据模型与历史快照](#6-数据模型与历史快照)
7. [AI Agent 编排](#7-ai-agent-编排)
8. [本地大模型部署策略](#8-本地大模型部署策略)
9. [广告情报：渠道能力与边界](#9-广告情报渠道能力与边界)
10. [一键竞品广告查询流程](#10-一键竞品广告查询流程)
11. [数据可信度分级](#11-数据可信度分级)
12. [产品页面规划（P01–P06）](#12-产品页面规划-p01p06)
13. [版本路线图 V1→V5](#13-版本路线图-v1v5)
14. [本地部署指南](#14-本地部署指南)
15. [与 Chrome 扩展的关系](#15-与-chrome-扩展的关系)
16. [项目壁垒与定位](#16-项目壁垒与定位)
17. [交互界面规划（对标 AIUEBridge）](#17-交互界面规划对标-aiuebridge)
18. [MVP 现状评估](#18-mvp-现状评估)
19. [待补充功能清单与实施优先级](#19-待补充功能清单与实施优先级)
20. [一键安装与 AI 引擎交付策略](#20-一键安装与-ai-引擎交付策略)

---

## 1. 产品定位与核心思想

### 1.1 不是什么

- ❌ 简单的「爬虫 + Ollama + ChatGPT」拼盘  
- ❌ 让大模型直接爬网站、算折扣、统计评论  
- ❌ 承诺获取竞品真实 CPC / 预算 / CTR / ROAS  

### 1.2 是什么

**本地部署的「竞品商业情报 AI Agent 平台」**

```
程序负责：采集、标准化、计算、快照、关联
LLM 负责：理解、归类、关联、推理、生成报告
```

### 1.3 核心数据链（项目壁垒）

```
竞品发现
  → Shopify 全店数据
  → 商品标准化
  → 价格 / Variant / Bundle
  → Reviews / VOC
  → Google Ads（及多平台公开广告库）
  → 历史快照
  → 商品关联
  → AI 推理
  → 市场机会 / 商业报告
```

与 AIUEBridge 同构：**数据/工具层 + 本地模型 + Agent + 自动化**，执行对象从 UE 编辑器换成电商竞品数据。  
交互界面对标与 MVP 缺口详见 [§17–§20](#17-交互界面规划对标-aiuebridge)。

---

## 2. 整体架构

```
                         ┌──────────────────────────┐
                         │       用户 / 管理后台      │
                         │  竞品搜索 / 行业分析 / 报告 │
                         └────────────┬─────────────┘
                                      │
                                      ▼
                    ┌─────────────────────────────┐
                    │       AI 商业情报 Agent       │
                    │  Router / Product / Pricing │
                    │  Review(VOC) / Ads / SEO    │
                    │  Opportunity / Report       │
                    └──────────────┬──────────────┘
                                   │
             ┌─────────────────────┼──────────────────────┐
             │                     │                      │
             ▼                     ▼                      ▼
       ┌──────────┐          ┌──────────┐          ┌──────────┐
       │ Shopify  │          │ Google   │          │ Web/SEO  │
       │ Crawler  │          │ Ads      │          │ Crawler  │
       │          │          │ Collector│          │          │
       └────┬─────┘          └────┬─────┘          └────┬─────┘
            │                     │                     │
            └─────────────────────┼─────────────────────┘
                                  ▼
                    ┌─────────────────────────────┐
                    │       数据标准化层           │
                    │ Product / Variant / Review  │
                    │ Price / Ad / Page / SEO     │
                    └──────────────┬──────────────┘
                                   │
                    ┌──────────────┴──────────────┐
                    ▼                             ▼
             ┌──────────────┐             ┌──────────────┐
             │ PostgreSQL   │             │ pgvector     │
             │ 结构化数据    │             │ 向量检索      │
             └──────────────┘             └──────────────┘
                    │                             │
                    └──────────────┬──────────────┘
                                   ▼
                         ┌──────────────────┐
                         │ Ollama / Local LLM│
                         │ Qwen / Llama 等   │
                         └──────────────────┘
```

---

## 3. 技术栈

| 层 | 推荐技术 | 说明 |
|---|---|---|
| 前端 | Vue 3 + Element Plus + 控制台原型 | 生产：`static/index.html`；演示/架构：`static/mvp-demo.html` |
| 后端 | Python FastAPI | REST API + 任务调度 |
| AI Agent | LangGraph | Router → 条件分支 → 报告（可降级为顺序管线） |
| 本地模型 | Ollama | Qwen2.5 7B 主模型 + 3B 小模型 |
| Embedding | BGE-M3 / Qwen Embedding | 产品/评论/广告相似度、RAG |
| 数据库 | PostgreSQL + pgvector | 结构化 + 向量一体（开发期可用 SQLite） |
| 缓存 / 队列 | Redis | 任务队列、去重缓存 |
| 动态爬虫 | Playwright | Shopify 评论、需 JS 的页面 |
| 静态抓取 | httpx + BeautifulSoup/lxml | products.json、sitemap |
| 定时任务 | Celery / APScheduler | 每日/每周快照 |
| 报告输出 | HTML / Markdown / PDF | P06 报告页 |
| 部署 | Docker Compose | postgres + redis + api |

---

## 4. 程序 vs LLM 分工原则

| 职责 | 负责方 | 示例 |
|---|---|---|
| 爬取原始数据 | **程序** | products.json、ATC 广告快照、评论 HTML |
| 标准化入库 | **程序** | Product / Variant / Ad 表结构 |
| 数值计算 | **程序** | 折扣率、促销比例、活跃天数、持久度评分 |
| 历史 Diff | **程序** | 价格变化、评论增长、广告首末次 |
| 字段抽取（结构化） | **小模型 / 程序** | Review 分类、Feature 字段 JSON |
| 策略归类 | **LLM** | 高价锚定 / 限时促销 / 套装优惠 |
| 痛点聚类与机会 | **LLM** | VOC → 商业机会叙述 |
| 跨源关联推理 | **LLM** | 「P3 跨 5 渠道推广 → 推断为核心爆款」 |
| 报告生成 | **LLM** | 市场进入方案、Markdown 报告 |

**示例：价格分析**

```
程序计算：discount = (999 - 799) / 999 = 20%  → price_discount = 0.20
LLM 判断：属于「中度折扣 + 套装捆绑」策略
```

---

## 5. 分层系统设计

### 5.1 第一层：竞品发现（Competitor Discovery Agent）

**输入示例**

```
我要分析：激光雕刻机 · 美国市场 · Shopify 独立站
```

**流程**

```
用户输入 → Competitor Discovery Agent
    ├─ Google Search
    ├─ Shopify Store 探测
    └─ Web Search / 品牌词
         ↓
    候选竞品集合 → AI 去重/分类 → Competitor DB
```

**输出字段（每个竞品）**

| 字段 | 说明 |
|---|---|
| 品牌 | xTool / ACMER / Ortur … |
| 是否 Shopify | products.json / 主题特征 |
| 产品类别 | 激光雕刻机 |
| 国家/市场 | US |
| 独立站 URL | 官网域名 |
| B2C/B2B | 推断 |
| 产品数量 | 全店 SKU 数 |
| 是否存在公开广告 | Google/Meta/TikTok 证据 |

---

### 5.2 第二层：Shopify 全店采集（核心数据引擎）

**不只抓标题/价格/图片，要建立完整商品结构：**

```
Product
├── product_id, title, handle, url
├── description, vendor, product_type, category, tags
├── images[], created_at, updated_at, status
└── variants[]
      ├── variant_id, sku, price, compare_at_price
      ├── option1/2/3, available, inventory_visible
      └── title
```

**分析维度**

```
产品 → 基础型号 → 功率 → 套装 → 配件 → 价格带
```

**采集方式**

1. `https://{domain}/products.json?limit=250`（分页）
2. Playwright 补抓：评论、需登录/懒加载字段
3. Chrome 扩展单页采集 → CSV → `tools/import_csv.py` 入库

---

### 5.3 第三层：价格分析 Agent

**程序侧（`app/processors/pricing.py`）**

- 折扣率、划线价比例
- 入门/主力/高端价格带分布
- Bundle 阶梯识别
- 促销 SKU 占比

**LLM 侧**

- 价格策略归类：高价锚定 / 中度折扣 / 限时促销 / 套装优惠 / 引流款
- 价格体系叙述

```
                    价格体系
                       │
       ┌───────────────┼──────────────┐
       ▼               ▼              ▼
     入门款            主力款          高端款
      $299             $699           $1299
       │                │               │
       ▼                ▼               ▼
     引流             利润核心          品牌定位
```

---

### 5.4 第四层：Review / VOC Agent

**流程**

```
原始 Review → 程序存储 → LLM 情绪/主题/维度分类 → 痛点聚类 → 统计 → 商业机会
```

**不要只做好评/差评，输出结构化 VOC：**

```json
{
  "sentiment": "negative",
  "topic": "software",
  "subtopic": "usability",
  "severity": 4,
  "customer_type": "beginner",
  "pain_point": "软件学习成本较高",
  "opportunity": "降低软件上手门槛"
}
```

**VOC 主题树示例**

```
VOC
├── 软件（难用 / 功能不足 / Bug）
├── 教程（文档不足 / 新手难上手）
├── 硬件（精度 / 噪音）
├── 售后（响应慢）
└── 物流
```

**统计后可输出**

```
软件问题 31% · 操作复杂 22% · 教程不足 18% · …
→ LLM：「最大机会不是继续降硬件价，而是降低软件学习成本」
```

---

### 5.5 第五层：Google Ads / 多平台广告情报

#### 能拿到的（公开广告证据）

- 广告主、广告素材、文案、图片/视频
- Landing Page、推广商品（部分）
- 部分地区/日期/平台信息
- Transparency Center 展示量区间（因地区而异）

#### 拿不到的（竞品账户级数据）

- ❌ 真实 CPC、预算、CTR、转化率、CPA、ROAS

#### 正确架构定位

```
Google Ads Transparency / Meta Ad Library / TikTok Creative Center …
        ↓
Public Ad Intelligence（公共广告情报）
        ↓
广告历史快照（ad_snapshots）
        ↓
程序计算持久度 → LLM 推断推广策略
```

#### 广告历史追踪（系统关键价值）

```
ad_id, advertiser, creative, product, landing_page
first_seen, last_seen, price, offer, copy
active_days = last_seen - first_seen
```

**持久度评分（推断指标，非官方花费）**

```
Ad Persistence Score =
  活跃天数 + 素材数量 + 重复出现次数 + 价格变化次数 + …
```

---

### 5.6 第六层：跨源商品关联（核心）

**不要把 Shopify / Ads / Review 分开存死，要围绕 Product 关联：**

```
             Competitor
                 │
        ┌────────┼────────┐
        ▼        ▼        ▼
     Shopify    Ads      Reviews
        │        │        │
        └────────┼────────┘
                 ▼
              Product
                 │
       ┌─────────┼─────────┐
       ▼         ▼         ▼
      Price      Ads       VOC
       │         │         │
       └─────────┼─────────┘
                 ▼
          Product Intelligence
```

**商品画像示例（xTool P2S）**

| 维度 | 数据 |
|---|---|
| 商品价格 | $4,999 |
| 广告数量 | 12 |
| 持续广告 | 37 天 |
| 评论数 | 320（+18% 增长） |
| 主要痛点 | 软件/教程 |
| 促销 | Bundle |

---

### 5.7 第七层：Product Intelligence Agent

对每个商品生成标准 JSON 画像：

```json
{
  "product": "Laser Engraver X",
  "positioning": "Professional desktop laser engraver",
  "target_customer": ["small business", "maker", "professional"],
  "price_level": "premium",
  "core_features": ["high power", "large working area", "automatic focus"],
  "selling_points": ["fast engraving", "high precision"],
  "weaknesses": ["software learning curve"],
  "market_position": "high-end"
}
```

---

### 5.8 第八层：Feature Matrix（行业分析表）

| 产品 | 功率 | 工作面积 | 摄像头 | 自动对焦 | 软件 | 价格 |
|---|---|---|---|---|---|---|
| A | 20W | 400×400 | ✓ | ✓ | ★★★ | $699 |
| B | 22W | 450×450 | ✓ | ✓ | ★★★★ | $899 |
| C | 30W | 500×500 | ✓ | ✓ | ★★★★ | $1299 |

```
网页描述 → Feature Extraction（LLM/规则） → 标准字段 → Feature Matrix
```

---

### 5.9 第九层：Opportunity Agent

**输入**：竞品商品 + 价格 + 评论 + 广告 + SEO + 产品结构 + 历史变化  

**输出**：市场机会（示例）

| # | 机会 | 依据 |
|---|---|---|
| 1 | 低价入门市场空白 | 竞品集中在 $699–$999，$299–$499 较少 |
| 2 | 软件体验差异化 | 负面评论 31% 集中在软件操作 |
| 3 | 新手完整套装 Bundle | 广告多推机器+Air Assist，少推新手套装 |

---

## 6. 数据模型与历史快照

### 6.1 PostgreSQL 核心表

```
competitors / stores / products / variants / categories
prices / reviews / ads / ad_snapshots
pages / seo / crawl_tasks / analysis_tasks / reports
embeddings（pgvector：product / review / ad / page）
```

### 6.2 历史快照表（长期追踪价值）

**product_snapshots**

```
product_id, crawl_time, price, compare_at_price,
available, title, description_hash
```

**ad_snapshots**

```
ad_id, crawl_time, creative_hash, landing_page, price, copy_hash
```

**review_snapshots**

```
product_id, crawl_time, review_count, rating_avg
```

**可衍生的变化指标**

- 价格变化曲线
- 评论增长速率
- 广告持续时间 / 素材迭代
- 商品上下架
- 文案/促销变化

---

## 7. AI Agent 编排

```
                         用户问题
                             │
                             ▼
                    ┌─────────────────┐
                    │  Router Agent    │
                    └────────┬────────┘
                             │
     ┌───────────┬───────────┼───────────┬───────────┐
     ▼           ▼           ▼           ▼           ▼
 Product     Pricing      Ads        VOC        SEO
  Agent       Agent      Agent      Agent      Agent
     │           │           │           │           │
     └───────────┴───────────┼───────────┴───────────┘
                             ▼
                    ┌─────────────────┐
                    │ Opportunity Agent│
                    └────────┬────────┘
                             ▼
                    ┌─────────────────┐
                    │  Report Agent    │
                    └────────┬────────┘
                             ▼
                      商业分析报告
```

**实现位置**：`llmlocal/app/agents/graph.py`  
**降级策略**：无 LangGraph 时自动走顺序管线；无 Ollama 时程序侧兜底输出。

---

## 8. 本地大模型部署策略

**不要所有任务都用一个大模型：**

```
                    Ollama
                      │
        ┌─────────────┼─────────────┐
        ▼             ▼             ▼
    小模型           主模型          Embedding
  Qwen 2.5 3B     Qwen 2.5 7B      BGE-M3
        │             │               │
   分类/抽取        商业分析          向量检索
   情绪判断        报告生成          RAG
   JSON 输出        机会推理
```

**推荐模型（开发者手动安装时）**

```bash
ollama pull qwen2.5:7b    # 主模型
ollama pull qwen2.5:3b    # 小模型（可选）
ollama pull bge-m3        # Embedding（可选）
```

> **终端用户交付**：见 [§20 一键安装与 AI 引擎交付策略](#20-一键安装与-ai-引擎交付策略)。面向卖家的 MVP **不应要求**用户自行安装 Ollama、执行 `ollama pull` 或配置模型路径；这些应在首次启动时由安装包/启动脚本自动完成，或在 UI 内一键下载并显示进度。

---

## 9. 广告情报：渠道能力与边界

> **重要**：「平台有广告透明度库」≠「能拿到竞品账户级投放数据」

### 9.1 三档分类

| 档位 | 渠道 | 公开广告 | 账户级数据 |
|---|---|---|---|
| **P0 强** | Google Ads、YouTube、Facebook、Instagram、TikTok | ✅ 素材/文案/落地页/广告主 | ❌ |
| **P1 有限** | Microsoft/Bing、LinkedIn、Pinterest、Reddit、Amazon 搜索广告现象 | ⚠️ 部分 | ❌ |
| **P2 弱** | X、Snapchat、Taboola、Outbrain、Spotify、Apple Search Ads | ⚠️ 很有限 | ❌ |

### 9.2 建议优先级

**第一梯队（海外独立站竞品必做）**

1. Google Ads Transparency Center  
2. YouTube（同 Google 生态）  
3. Meta（Facebook + Instagram Ad Library）  
4. TikTok Creative Center / Ad Library  

**第二梯队（Shopify 竞品扩展）**

- Microsoft Ads、LinkedIn、Pinterest、Reddit、Amazon（商品/搜索广告现象）

### 9.3 系统设计原则

```
❌ 错误：15 个平台 → 全部获取完整投放数据
✅ 正确：公开广告库 + 搜索结果 + 页面素材 → 广告情报统一层 → 本地 LLM 分析
```

---

## 10. 一键竞品广告查询流程

### 10.1 用户操作

```
输入：https://competitor.com
点击：「一键分析竞品广告」
```

### 10.2 系统流程

```
Competitor URL
      ↓
Competitor Agent（域名/品牌/公司/社交账号解析）
      ↓
Advertiser Agent（广告主身份归一）
      ↓
┌─────┬─────┬─────┬─────┐
Google YouTube Meta  TikTok …
      ↓
Ad Normalization → 去重 → Landing Page 匹配 → Shopify Product 匹配
      ↓
Ollama → Ad Intelligence 报告
```

### 10.3 输出示例

| 平台 | 广告数量 | 主要推广产品 | 素材类型 | 主要卖点 |
|---|---|---|---|---|
| Google | 12 | Product A | Search | 低价/性能 |
| YouTube | 5 | Product A | Video | 使用场景 |
| Facebook | 18 | Product A/B | Image/Video | 促销 |
| TikTok | 23 | Product B | Short Video | 快速展示 |

**AI 推断示例（须标注为推断）**

> 基于公开广告证据，Product A 在 5 个渠道均出现，Landing Page 指向 P3，推断 P3 为当前重点推广产品。

### 10.4 历史扫描表达规范

```
❌ 「这个竞品一共投放了 41 个广告」
✅ 「当前公开广告库检索到 41 条广告记录」
```

多次扫描后建立 `first_seen / last_seen`，计算**观察到的广告持续时间**。

---

## 11. 数据可信度分级

| 等级 | 含义 | 示例 |
|---|---|---|
| **A** | 平台直接公开 | Google 广告文案、Meta 素材 |
| **B** | 你的历史采集记录 | ad_snapshots 首末次 |
| **C** | 程序计算 | 活跃天数、跨平台出现频次、折扣率 |
| **D** | LLM 推断 | 「P3 是核心爆款」「建议进入 $599–799 价位」 |

**标注示例**

```
P3
├── Google 广告存在        [A]
├── 广告持续 21 天         [C]
├── 5 平台同时推广         [C]
└── 推断为核心爆款        [D]
```

---

## 12. 产品页面规划（P00–P06）

| 页面 | 内容 | 说明 |
|---|---|---|
| **P00 系统架构** | 分层架构图、演示操作→数据路径映射、层级说明表 | 演示页 `mvp-demo.html` 已实现；生产控制台待合并 |
| **P01 总览** | 竞品数、商品数、均价、促销比例、平均折扣、广告数、高热度产品、主要痛点、市场机会 | API + Vue 已实现；演示页缺「平均折扣」 |
| **P02 竞品** | 品牌、官网、是否 Shopify、商品数、价格区间、品类、国家、广告数、全店采集 | Vue 已实现 CRUD/发现/采集；演示页缺官网/品类/发现 |
| **P03 商品** | 产品、Variant、Bundle、Features、Rating、Reviews、关联广告 | Vue 已实现筛选列表；演示页仅 2 条卡片 |
| **P04 广告** | 广告主、产品、素材、文案、Landing Page、First/Last Seen、Active Days、持久度 | Vue 已实现导入/快照；演示页为平台汇总 mock |
| **P05 VOC** | 正/负面、痛点分布、软件/教程/硬件/售后主题、用户需求、评论样本 | Vue 已实现 AI 分类；演示页缺情感统计 |
| **P06 AI 报告** | 市场概况、竞品排名、价格策略、爆款、广告策略、痛点、空白、进入建议 | Vue 已实现历史列表 + Markdown；演示页缺历史/导出 |

**API 路由（已实现）**：`/api/p01/overview` … `/api/p06/reports`

**页面与交互的关系（目标形态）**

- **P01–P06** = 结构化「结果视图」（表格/卡片/报告），对标 AIUEBridge 右侧「项目浏览器」中的结构化数据展示。  
- **自然语言控制台** = 主操作入口（发送指令 → Agent 执行 → 结果落入 P01–P06 或对话区）。  
- 不应让用户只在 P01–P06 表单间点按钮而缺少「对话 + Agent 日志」主路径。

---

## 13. 版本路线图 V1→V5

| 阶段 | 目标 | 交付物 | 状态（llmlocal） |
|---|---|---|---|
| **V1 数据采集** | Shopify 全店 + 标准化入库 | Playwright + products.json + PostgreSQL/SQLite + CSV 导入 | ✅ |
| **V2 本地 AI** | 单 URL → 商品分析 | Ollama + Product/VOC/Pricing Agent + 画像 JSON | ✅ |
| **V3 广告情报** | 多平台公开广告 + 快照 | ATC/Meta 导入 + ad_snapshots + 持久度评分 + Ads Agent | ✅（导入/CLI） |
| **V4 历史情报** | 每日/每周自动 Diff | product/ad/review snapshots + 趋势 | ✅ 表结构就绪 |
| **V5 商业决策** | 自然语言市场进入方案 | Router → Opportunity → Report | ✅ |

### V5 目标交互示例

**用户输入**

```
我想进入激光雕刻机市场，预算 $1000，帮我找一个切入点。
```

**系统输出**

```
推荐产品：XXX
目标价格：$599–799
目标客户：新手 / 小型工作室
核心卖点：XXX
不要做：XXX
竞品最大痛点：软件学习成本
广告切入：XXX
建议 Bundle：XXX
```

---

## 14. 本地部署指南

### 14.1 环境要求

**终端用户（一键安装 MVP）**

- Windows 10/11 64-bit（首期）
- 无需预装 Python / Ollama / Docker
- 双击 `start.bat` 即可（见 [§20](#20-一键安装与-ai-引擎交付策略)）

**开发者 / Contributors**

- Python 3.11+
- Ollama（可选，无则程序兜底）
- Docker Desktop（可选，用于 PostgreSQL + Redis）
- Node.js（可选，前端开发）

### 14.2 快速启动（开发模式 · SQLite）

```bash
cd llmlocal

python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
copy .env.example .env

# 本地模型（可选）
ollama pull qwen2.5:7b
ollama pull qwen2.5:3b

# 演示数据
python scripts\seed_demo.py

# 启动 API + 静态页
python -m uvicorn api.main:app --host 127.0.0.1 --port 8000 --reload
# 浏览器打开 http://127.0.0.1:8000
```

### 14.3 生产模式（PostgreSQL + pgvector + Redis）

```bash
cd llmlocal
docker compose up -d postgres redis

# .env 配置
# DATABASE_URL=postgresql+psycopg2://llmlocal:llmlocal@127.0.0.1:5432/llmlocal

docker compose up --build   # 全容器部署
```

### 14.4 CLI 常用命令

```bash
# 竞品发现 + 全店采集
python scripts\crawl_cli.py discover --market "laser engraver" --seeds xtool.com,acmer.com
python scripts\crawl_cli.py crawl --domain xtool.com

# 广告快照导入
python scripts\crawl_cli.py ads-import

# AI 市场分析
python scripts\crawl_cli.py analyze --q "激光雕刻机美国市场切入点"

# Chrome 扩展 CSV 导入
python tools\import_csv.py exports.csv --type auto --domain xtool.com
```

### 14.5 广告数据导入说明

Google Ads Transparency Center **无稳定公开 API**。当前推荐路径：

1. 从 ATC / Meta Ad Library 导出或整理 CSV/JSON  
2. 放入 `llmlocal/data/ads/`  
3. 调用 `POST /api/ads/import-dir` 或 CLI `ads-import`  
4. Landing Page URL → 自动关联 Shopify 商品  

未来可接 BigQuery 公开数据集 `google_ads_transparency_center`（EEA 区域）。

---

## 15. 与 Chrome 扩展的关系

| 能力 | Chrome 扩展 (`extension/`) | 本地平台 (`llmlocal/`) |
|---|---|---|
| 使用场景 | 浏览商品页时即时采集 | 全店批量、定时、AI 分析 |
| 数据范围 | 单页：标题/价格/Variant/评论/域名/IP | 全店 + 广告 + 历史 + 报告 |
| 存储 | 浏览器 localStorage | PostgreSQL |
| 衔接方式 | **导出 CSV** → `tools/import_csv.py` | 入库后走 Agent 管线 |

**推荐工作流**

```
日常浏览 → Chrome 扩展采集单页
     ↓
导出 CSV（含价格/Variant/VOC/域名/IP）
     ↓
import_csv.py → llmlocal 数据库
     ↓
定时 crawl + 广告导入 + AI 报告
```

---

## 16. 项目壁垒与定位

**壁垒不是 Ollama，也不是爬虫本身，而是：**

```
                数据
                 ↓
        ┌────────────────┐
        │ Competitor DB  │
        └───────┬────────┘
                ↓
        ┌────────────────┐
        │ Historical DB  │  ← 快照 / Diff / 趋势
        └───────┬────────┘
                ↓
        ┌────────────────┐
        │ Local AI Agent │
        └───────┬────────┘
                ↓
        ┌────────────────┐
        │ Business       │
        │ Intelligence   │
        └────────────────┘
```

**可包装为**

- 本地版：竞品商业情报分析系统（隐私/内网部署）  
- SaaS 版：AI 竞品情报平台（多租户 + 定时监控）  

---

## 17. 交互界面规划（对标 AIUEBridge）

> **参考实现**：[`E:\AIUEBridge\AIUEBridge\mcp_server\static\index.html`](../../AIUEBridge/AIUEBridge/mcp_server/static/index.html)（生产 Web GUI）、[`docs/gui-demo/web-gui-demo.html`](../../AIUEBridge/AIUEBridge/docs/gui-demo/web-gui-demo.html)（离线演示）。  
> 竞品雷达与 AIUEBridge **同构**：`数据/工具层 + 本地模型 + Agent + 自动化`；差异仅在执行对象（UE 编辑器 ↔ 电商竞品数据）。

### 17.1 AIUEBridge 交互模式摘要

| AIUEBridge 区域 | 功能 | 竞品雷达应对等物 |
|---|---|---|
| 左侧 · 连接状态 | UE / Ollama 绿点、自动刷新 | 数据库 / **AI 引擎** / 采集器 / Extension（可选） |
| 左侧 · 快捷指令 | Chip 一键填入并发消息 | 全店采集 / 分析广告 / 生成报告 / 导入 CSV / 竞品发现 |
| 中间 · 自然语言控制台 | 对话历史、Session、欢迎示例 | 「分析 xtool.com」「激光雕刻机美国市场切入点」 |
| 中间 · 工具执行日志 | 展示 Tool/Agent 逐步执行与 JSON 结果 | Router → Product/Pricing/VOC/Ads → Opportunity → Report |
| 右侧 · 项目浏览器 | 文件树 + 代码详情 | 竞品树 → 商品 / 广告 / VOC 详情 |
| 右侧 · AI 模型中心 | 当前/已安装/浏览/pull | **简化为「AI 引擎就绪 + 首次自动下载进度」**（用户不跑 CLI） |
| 右侧 · 内置 Shell | `ollama list` 等 | **MVP 可省略**（一键安装应隐藏基础设施） |

### 17.2 目标控制台布局

```
┌──────────────────────────────────────────────────────────────────┐
│  竞品雷达 AI 控制台                          [本地运行 · 一键启动]  │
├────────────┬─────────────────────────────┬───────────────────────┤
│ 服务状态    │  自然语言控制台（主交互）      │  数据 / 任务           │
│ ● 数据库   │  对话历史 + 欢迎示例           │  Tab: 竞品|商品|报告   │
│ ● AI 引擎  │  Agent 执行日志（可展开）      │  树形浏览 + 详情面板   │
│ ● 采集器   │  输入框 + 快捷 Chip           │  （可选）任务队列      │
│ 架构图入口  │                              │                       │
│ 快捷指令    │                              │                       │
└────────────┴─────────────────────────────┴───────────────────────┘
         P00 架构图 + P01–P13 结构化页：顶栏或左栏入口，非唯一交互方式
```

### 17.3 数据流说明（须在 UI 中可见）

对标 AIUEBridge 左侧「浏览器 → /api/chat → Ollama → UE」说明条，竞品雷达应固定展示：

```
Extension 单页采集 → CSV 导出 → import_csv → Shopify 全店 crawl
     → 广告/VOC 采集 → 标准化入库 → PostgreSQL/pgvector
     → Router Agent → 各子 Agent → Ollama → 商业报告
```

### 17.4 Agent 执行日志（必须可见）

生成报告或执行分析时，UI 应逐步展示（示例）：

```
✓ Router Agent         → 意图：市场进入分析
✓ Product Agent        → 读取 47 商品
✓ Pricing Agent        → 折扣率 22%（程序计算 [C]）
✓ VOC Agent            → 320 评论，软件痛点 31%
✓ Ads Agent            → 5 平台 69 条公开广告记录 [A/C]
✓ Opportunity Agent    → 推断低价切入空间 [D]
✓ Report Agent         → 生成 Markdown 报告
```

`mvp-demo.html` 仅有 Toast + 架构节点高亮；AIUEBridge 式执行日志已在**主控制台**（Console，SSE steps 逐步渲染）交付，演示页仍未提供。

### 17.5 快捷指令 Chip（建议默认集）

| Chip 文案 | 触发的 Agent/管线 |
|---|---|
| 分析 xtool.com 全店 | Shopify Crawler → 标准化 → P02/P03 |
| 一键分析竞品广告 | Google Ads Collector → P04 |
| 激光雕刻机美国市场，预算 $1000 | Router → V5 完整报告 → P06 |
| 导入 Extension CSV | import_csv → 入库 |
| 自动发现竞品 | Competitor Discovery Agent → P02 |

---

## 18. MVP 现状评估

> 评估基准：架构文档全文 + AIUEBridge Web GUI + 「本地一键安装、免配置大模型」产品目标。  
> 评估时间：2026-09-16 ｜ **复核时间：2026-11-09**（按实际代码与控制台页面逐项核对；✅/⚠️/⬜ 均以当前实现为准）

### 18.1 现有前端资产

| 文件 | 定位 | 数据 | 适用场景 |
|---|---|---|---|
| `static/mvp-demo.html` | 静态演示 + 架构图（Mock） | Mock | 离线路演、架构说明；未接本地 API |
| `static/index.html` + `app.js` | Vue3 + Element Plus 生产控制台（P01–P13 + Console + P00） | 真实 API | 日常操作主入口 |
| `extension/` | Chrome Side Panel | localStorage + 直连桥接 | 单页采集（CSV 兜底 / 直连入库） |

### 18.2 完成度矩阵

| 维度 | 架构要求 | mvp-demo | index.html (Vue) | 说明 |
|---|---|---|---|---|
| P00 系统架构图 | ✅ | ✅ | ✅ | 已迁入主控制台「系统架构」页（`P00Arch`），Chip 可跳转 |
| P01–P06 页面骨架 | ✅ | ⚠️ 约 60% | ✅ | 另有 P07 设置、P08 变化事件、P09 VOC 中心、P10 行业、P13 价格趋势 |
| 自然语言主控制台 | ✅ | ❌ | ✅ | `Console` 三栏；多会话（`chat_sessions/chat_messages` 落库）、欢迎语、历史恢复 |
| Agent 执行日志 | ✅ | ❌ | ✅ | 消息 SSE 流式推送 `{agent,status,detail}`，逐步渲染 Router → 子 Agent → Report |
| 服务状态栏 | ✅ | ❌ | ✅ | 左栏 DB / AI 引擎 / 采集器 / Extension / 价格监控；15s 自动刷新（`/api/status`） |
| Extension→CSV→平台 | ✅ | ❌ | ✅ | 控制台 Chip「导入 Extension CSV」→ `POST /api/extension/import-csv` |
| 竞品发现 Agent UI | ✅ | ❌ | ✅ | P02 discover 按钮 + 控制台发现向导（`/api/discover`） |
| V4 历史 Diff/趋势 | ✅ | ❌ | ⚠️ 部分 | P13 价格趋势（`product_snapshots` + `/api/p02/competitors/{id}/price-trends`）已交付；P08 变化事件可处置；评论/广告独立 Diff 页未做 |
| 一键启动 start.bat | ✅ | — | ✅ | venv/依赖/.env/seed/AI 引擎三态检测/uvicorn/开浏览器，端口 5559 |
| AI 引擎免配置 | ✅ | — | ⚠️ 部分 | 三态检测 + 界面内 `/api/ollama/pull` 流式下载 + 程序兜底；仍要求本机已安装 Ollama 服务（未做 Ollama 自带安装包） |

### 18.3 交互场景满足度

| 场景 | 是否满足 | 备注 |
|---|---|---|
| 给投资人/客户看产品形态 | ✅ 满足 | `mvp-demo.html` 可用，主控制台亦可演示 |
| 演示架构与 Agent 数据流 | ✅ 满足 | 主控制台 P00 页 + 控制台顶部数据流条 |
| 产品/研发对齐 P01–P13 字段 | ✅ 基本满足 | P04 广告明细、P05 情感/主题、P13 趋势均已落地 |
| 演示 Extension + 平台闭环 | ✅ 满足 | 数据流条 + CSV 导入弹窗 + 直连入库 |
| 替代真实后台日常操作 | ✅ 满足 | 控制台 + P01–P13 全页面接真实 API |
| 本地一键安装开箱即用 | ⚠️ 部分 | `start.bat` 已覆盖 Python 侧；Ollama 本体仍需用户自行安装 |
| 对标 AIUEBridge 控制台体验 | ✅ 满足 | 三栏布局 + Chat 主区 + Agent 日志 + 状态栏 + 右栏数据树 |

### 18.4 结论

- **`index.html`（主控制台）**：已完成 AIUEBridge 式「自然语言控制台 + Agent 透明 + 三栏数据浏览」，P01–P13 均接真实 API；Chat 会话、执行日志、状态栏、CSV 导入、P00 架构页均已交付。  
- **`mvp-demo.html`**：仍为纯 Mock 演示页，用于离线讲架构；「对接本地 API」开关未实现（§19.2-12）。  
- **剩余缺口**：评论/广告独立 Diff 趋势页、商品→广告下钻、Ollama 自带安装、Redis/Celery 队列状态（均非核心业务链路）。

---

## 19. 待补充功能清单与实施优先级

### 19.1 P0 — 产品形态（必做，对齐 AIUEBridge + 一键安装）

| # | 项 | 说明 | 状态 |
|---|---|---|---|
| 1 | `start.bat` / `start.ps1` 一键启动 | venv + deps + seed + 启动 uvicorn + 打开浏览器；用户零命令行 | ✅ 已交付（`llmlocal/start.bat`，端口 5559） |
| 2 | 首次运行 AI 引擎自动准备 | 检测 Ollama/模型 → UI 内下载进度 →「就绪 / 程序兜底」；**禁止**要求用户 `ollama pull` | ✅ 已交付（三态检测 + `/api/ollama/pull` 流式进度 + 兜底）；Ollama 本体仍需预装 |
| 3 | 自然语言主控制台 | 对话历史、Session、欢迎示例、多轮分析 | ✅ 已交付（Console + `chat_sessions/chat_messages`） |
| 4 | Agent / 工具执行日志 | 逐步展示 Router → 子 Agent → Report | ✅ 已交付（SSE steps） |
| 5 | 左侧服务状态栏 | DB / AI 引擎 / 采集器 / Extension；15s 自动刷新 | ✅ 已交付（含价格监控冷却状态） |
| 6 | 快捷 Chip 指令 | 见 §17.5 | ✅ 已交付（6 个 Chip + welcome 区） |
| 7 | 合并 P00 架构图 | 从 `mvp-demo.html` 迁入主控制台顶栏或 P00 页 | ✅ 已交付（主控制台 P00 页 `P00Arch`） |

### 19.2 P1 — 业务闭环

| # | 项 | 说明 | 状态 |
|---|---|---|---|
| 8 | Extension → CSV → 平台 UI | 拖拽/选择 CSV + `import_csv` API；侧边展示数据流 | ✅ 已交付（`POST /api/extension/import-csv` + 控制台弹窗） |
| 9 | 右侧数据浏览 | 竞品树 → 商品/广告/VOC 详情（对标 AIUEBridge 项目浏览器） | ✅ 已交付（竞品树 → 商品详情；VOC/广告走对应页面） |
| 10 | 竞品发现入口 | NL 或表单：「激光雕刻机 · 美国 · Shopify」 | ✅ 已交付（P02 discover + 控制台发现向导） |
| 11 | V4 变化追踪占位 | 价格/评论/广告 Diff 趋势页或 P01 卡片 | ⚠️ 部分（P13 价格趋势 + P08 变化事件已交付；评论/广告 Diff 页未做） |
| 12 | mvp-demo 对接 API 开关 | 可选「连接本地 API」复用 `index.html` 数据 | ⬜ 待做（演示页仍为纯 Mock） |

### 19.3 P2 — 页面字段与体验补全

| # | 项 | 页面 | 状态 |
|---|---|---|---|
| 13 | 官网、品类、国家、添加/发现 | P02 | Vue ✅ / demo ❌ |
| 14 | 广告主、文案、Landing Page、导入/快照 | P04 | Vue ✅ / demo ❌ |
| 15 | 正/负面统计、AI 分类 | P05 | Vue ✅ / demo ❌ |
| 16 | 历史报告、Markdown 渲染、导出 PDF/HTML | P06 | ✅（`GET /api/reports/{id}/export`，format 支持 md / html / pdf）/ demo ❌ |
| 17 | 平均折扣率 | P01 | Vue ✅ / demo ❌ |
| 18 | 竞品 → 商品 → 广告 下钻导航 | 全局 | ⚠️ 竞品 → 商品已打通；商品 → 广告未做直跳 |
| 19 | Redis/Celery 任务队列状态（可选） | 架构/设置 | ⬜ 待做（当前 APScheduler 内置调度） |

### 19.4 建议实施顺序

```
1. start.bat + 首次 AI 引擎向导     ← 已交付
2. Chat 主控制台 + Agent 日志       ← 已交付
3. 左侧状态栏 + 快捷 Chip           ← 已交付
4. CSV 导入 + 数据流说明条          ← 已交付
5. 合并 mvp-demo 架构图 → 主界面    ← 已交付（P00 页）
6. P01–P06 字段补全 + 下钻导航      ← 字段已补全；商品→广告下钻待做
7. V4 趋势页                        ← P13 价格趋势已交付
```

---

## 20. 一键安装与 AI 引擎交付策略

### 20.1 产品承诺（面向电商卖家）

```
双击 start.bat → 浏览器自动打开控制台 → AI 引擎就绪 → 可直接提问/分析
```

用户**不应**需要：

- 安装 Python、创建 venv、`pip install`
- 单独安装 Ollama 并手动 `ollama pull`
- 编辑 `.env` 中的模型名（除非高级设置）
- 分别运行 `seed_demo.py` 与 `uvicorn`

### 20.2 启动脚本职责（`llmlocal/start.bat` 规划）

```batch
1. 检测/创建 .venv
2. pip install -r requirements.txt（增量）
3. 复制 .env.example → .env（首次）
4. python scripts\seed_demo.py（首次或 --reset）
5. 检测 AI 引擎（见 20.3）→ 未就绪则后台启动/下载
6. python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
7. start http://127.0.0.1:8000
```

可选：将 Ollama 便携版或 `llama-cpp-python` + 默认 GGUF 打入安装包，由启动脚本托管进程。

### 20.3 AI 引擎「黑盒化」

| 用户可见 | 系统内部（不对用户暴露） |
|---|---|
| **AI 引擎：就绪** | Ollama @ 127.0.0.1:11434 + qwen2.5:7b |
| **AI 引擎：下载中 45%** | `ollama pull` 或内置下载器 |
| **AI 引擎：程序兜底模式** | 无 LLM，走 `app/agents` 顺序管线 + 模板报告 |
| 设置页：当前模型名（只读） | `.env` 的 `OLLAMA_MAIN_MODEL` |

**原则**：界面文案用「AI 引擎」，避免让卖家理解 Ollama；开发者文档（§14.2、§8）仍保留 Ollama 细节。

### 20.4 首次运行向导（UI）

1. 欢迎页：「正在准备本地 AI 引擎…」  
2. 进度条：依赖检查 → 演示数据 → 模型下载（若需）  
3. 完成页：展示 3 条示例快捷指令 + 打开控制台  

无模型时**默认进入程序兜底模式**，并提示「完整 AI 分析需完成引擎准备（约 X GB）」。

### 20.5 双路径文档

| 受众 | 入口 | 文档章节 |
|---|---|---|
| **终端用户 / 卖家** | 双击 `start.bat` | §20、README「一键启动」 |
| **开发者** | `pip` + `ollama pull` + `uvicorn` | §14.2、§8、CLI §14.4 |

README 应拆分为「用户一键启动」与「开发者手动安装」两节，避免卖家看到 `ollama pull`。

### 20.6 与 AIUEBridge 的差异（有意简化）

| AIUEBridge | 竞品雷达 MVP |
|---|---|
| 用户需先启动 UE 编辑器 | 无外部编辑器依赖 |
| 右侧 Shell 跑 `ollama list` | **不提供** Shell；模型管理收敛为首次向导 |
| 右侧三 Tab：项目/模型/Shell | 建议两 Tab：**数据浏览** + **AI 引擎状态** |
| 模型浏览/pull 完全开放 | 仅默认模型 + 可选高级设置 |

---

## 附录 A · 项目目录索引

```
竞品雷达/
├── extension/              Chrome 扩展（单页采集）
├── llmlocal/               本地 AI Agent 平台（主实现）
│   ├── api/                FastAPI 入口
│   ├── app/agents/         LangGraph Agent
│   ├── app/crawler/        Shopify / 广告 / 发现
│   ├── app/processors/     价格计算 / 标准化
│   ├── app/services/       P01–P06 查询
│   ├── scripts/            CLI + 种子数据
│   ├── static/
│   │   ├── index.html      Vue3 生产前端（P01–P06 + API）
│   │   └── mvp-demo.html   静态演示（P00 架构 + Mock）
│   ├── start.bat           一键启动（规划，见 §20）
│   └── docker-compose.yml
├── 竞品雷达_功能与交互说明.md      扩展功能文档
└── 竞品商业情报AI-Agent平台_架构与路线图.md   ← 本文档
```

---

## 附录 B · 参考链接

- [Google Ads Transparency Center](https://adstransparency.google.com/)
- [Meta Ad Library](https://www.facebook.com/ads/library/)
- [TikTok Creative Center](https://ads.tiktok.com/business/creativecenter/)
- [ICANN RDAP Response Profile (2024)](https://itp.cdn.icann.org/en/files/registry-operators/rdap-response-profile-21feb24-en.pdf)
- [RFC 9537 — RDAP Redacted Fields](https://datatracker.ietf.org/doc/rfc9537/)

---

*文档维护：架构变更请同步更新 `llmlocal/README.md` 与本文件。交互/MVP 缺口以 §17–§20 为准。*
