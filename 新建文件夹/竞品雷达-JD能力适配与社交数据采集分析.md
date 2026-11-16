# 竞品雷达 · JD 能力适配与社交媒体数据采集分析

> 日期：2026-11-10
> 背景：基于某业务系统搭建岗 JD，评估其能力项与竞品雷达的适配度，同时分析 TikTok 等社交媒体数据采集方案

---

## 第一部分 · JD 能力项适配分析

### 1.1 JD 核心交付目标

1. 搭建"线索捕获 → 智能分配 → 即时跟进 → 数据看板"的业务系统，流程自动流转，自研/开源系统为底座做二次开发
2. 把 AI 用在业务环节：多语言翻译、意向识别、首次响应、跟进提醒、客户档案沉淀
3. 和运营一起定规则：什么算高意向、怎么评分、客户分给谁
4. 保障多账号运营的安全与合规
5. 做出老板和运营爱看的看板

### 1.2 JD 候选人画像

- 能独立前后端交付（Node.js / Python 任选 + 常见前端框架 + PostgreSQL / MySQL）
- 从 0 做过业务系统，讲得清背景、决策和结果
- 会用开源项目二次开发，文档不全知道怎么推进
- 对 AI 落地有真实认知，不吹"全自动"也不只会翻译，听得懂业务能拆模糊需求
- 加分项：CRM/SCRM/客服/营销自动化、直播/短视频/跨境电商、国际通讯平台开放能力与合规、数据可视化（Metabase / Grafana）

### 1.3 逐项适配对比

竞品雷达定位是"竞品商业情报 AI-Agent 平台"——业务域（线索销售 vs 竞品调研）完全不同，但工程底座和 AI 用法高度重叠。

| JD 能力项 | 竞品雷达现状 | 可采用程度 | 说明 |
|---|---|---|---|
| 开源系统为底座二次开发 | ✅ 已是。FastAPI + SQLAlchemy + APScheduler + 静态 Vue | **完全吻合** | 项目硬约束：兼容式补列、不推倒重写、配置开关控制 |
| AI 落到业务环节（翻译/识别/提醒/沉淀） | ⚠️ 有雏形。VOC 做痛点识别、LLM Agent 做报告、工作流审批，但主动触发类还没 | **高**：VOC + Alert + 调度器 拼起来就是这个能力 | 调度器需增加"智能跟进"定时扫描，Alert 增加非采集触发源 |
| 和运营一起定规则（意向评分/分配） | ❌ 无"分配"概念，只有 opportunity.demand_score 和 workflow 人工审批 | **中高**：规则引擎先内置，用户自定义评分权重做 P2 | 现有 demand_score 是硬编码分项，加上 weight 配置就是规则系统 |
| 多账号安全合规 | ❌ 单用户、无账号体系 | **中**：多租户 P0 补账号系统 → P1 加配额与审计 → P2 加 IP 白名单/会话控制 | 是未来架构的前置，合规意识直接指导实现 |
| 老板爱看的看板 | ⚠️ P01-P07 七个 Tab 静态看板，实时 SQL | **中**：加缓存层（Redis/物化视图）+ 订阅推送（周报/异常告警邮件/webhook） | 当前数据量小实时查询够用，但"订阅"能力值得提前规划 |
| 前后端交付全栈 | ✅ Python + 静态 Vue + SQLite/PG | **完全吻合** | 硬约束：前端新功能优先复用现有后端 API |
| 从 0 做业务系统经验 | ✅ Phase 0-8 从零搭建 | **经验可直接迁移** | 项目记忆里有完整的决策链记录，复盘价值大 |
| AI 落地不吹全自动 | ✅ 工作流必须人工审批、行业实体必须 link 确认、LLM 返回做消毒层 | **已经做到** | 占位符消毒层、意图路由关键词仲裁、坏文件不致命都是这条的体现 |
| CRM/SCRM/客服/营销自动化加分 | ❌ 业务域不匹配 | **业务域不匹配** | 但机会→转化闭环可复用营销自动化知识 |
| 直播短视频/跨境电商加分 | ❌ 当前只覆盖 Shopify + Meta + Google Ads | **高**：TikTok 等社交媒体是竞品主战场（下面展开） | 路线图已规划 TikTok Creative Center |
| 数据可视化 Metabase/Grafana | ⚠️ 纯手写前端静态看板 | **中**：数据量大时 Grafana 接 PG 做时序指标比手写香 | 当前静态看板够用；上 SaaS + 大量快照后 Grafana 是低成本选项 |

### 1.4 小结

JD 的**工程方法论可直接迁移**，业务域（线索捕获 vs 竞品情报）不匹配但 AI 落地认知、合规意识、从 0 交付经验高度吻合。JD 里"主动推送、规则引擎、多账号合规、看板订阅"这四条能力补上后，竞品雷达的产品完整性会上一个台阶。

---

## 第二部分 · TikTok 等社交媒体数据采集方案

### 2.1 现有能力盘点

| 能力 | 状态 | 代码位置 |
|---|---|---|
| Meta Ad Library（Meta 广告库） | ✅ 已实现，写 Ad 表 + ExternalSignal | `app/integrations/meta_ads.py` |
| YouTube Data API → ExternalSignal | ✅ 已实现，输出 ContentDemand + Keyword | `app/integrations/youtube.py` |
| Google Ads Transparency Center | ✅ 已实现（Serper / SerpAPI） | ads_collector.py + .env.example SERPER |
| TikTok 广告 | 📝 路线图有规划，代码零实现 | 架构与路线图.md |
| TikTok 自然内容（For You / 话题 / Creator） | ❌ 未规划也未实现 | — |
| Facebook / Instagram 自然内容 | ❌ 未实现 | — |
| Twitter / X | ❌ 未实现 | — |
| 抖音 / 小红书 / B站（国内） | ❌ 未实现 | — |

现有集成统一模式：`integrations/<platform>.py` 返回标准字典列表 → 可选写 `Ad` / `Product` / `Review` 等领域表 + 必写 `ExternalSignal`（统一信号池）。TikTok 等新集成完全遵循此模式，风险最低。

### 2.2 TikTok 采集：分三层，合规性天差地别

```
┌─────────────────────────────────────────────────────────────┐
│ Layer 1: 广告层（合规度 ★★★★★，推荐先做）                       │
│                                                             │
│  TikTok Creative Center → 公开创意素材、落地页、广告主信息       │
│  TikTok Marketing API    → 需要开发者资质 + 白名单审批            │
│                                                             │
│  写入目标：ads 表（format=video, channel=tiktok）              │
│  ExternalSignal（signal_type=ContentDemand, source=tiktok_ads） │
├─────────────────────────────────────────────────────────────┤
│ Layer 2: 自然内容层（合规度 ★★☆☆☆，谨慎做）                      │
│                                                             │
│  TikTok Content API / Research API → 需要 Partner 申请          │
│  公开网页爬取（浏览器指纹 / Playwright）                         │
│                                                             │
│  写入目标：reviews-like 复用现有 reviews 表加 channel='tiktok'  │
│  ExternalSignal（signal_type=PainPoint/Keyword/DemandSignal） │
├─────────────────────────────────────────────────────────────┤
│ Layer 3: Creator/KOL 层（合规度 ★★★☆☆，成本高）                  │
│                                                             │
│  TikTok Creator Marketplace API → 仅限品牌方/代理商使用          │
│                                                             │
│  写入目标：新建 creators 表 + creator_snapshots                 │
└─────────────────────────────────────────────────────────────┘
```

### 2.3 各层详细方案

#### Layer 1：TikTok Creative Center（立即能做）

这是竞品雷达路线图里明确规划的"P0 强"能力，和已实现的 Meta Ad Library 完全对称，**改动量最小、合规性最高、业务价值最直接**。

| 项 | 详情 |
|---|---|
| 数据源 | `https://ads.tiktok.com/business/creativecenter/` |
| 获取方式 | Creative Center 无公开 API，走 Serper / SerpAPI / Apify 等第三方代理，或 HTTPX + 自定义 UA 直接爬（Shopify 已验证可行） |
| 关键数据 | creative_id、advertiser、landing_page、headline、video_url、country、first_seen/last_seen |
| 写入 | `ads` 表（`channel='tiktok'`，`format='video'`）+ `ad_snapshots` |
| 模型改动 | **零改动**。现有 Ad 表的 channel 字段已预留 tiktok，format='video' 也已存在 |
| 风险 | TikTok 广告库爬取比 Shopify 更严格，可能需要代理出口（已有 CRAWLER_PROXY_URL 配置） |

**实现骨架**（与 meta_ads.py 对称，约 80 行）：

```python
# app/integrations/tiktok_ads.py（新文件）
def fetch_tiktok_creative_center(query, country="US", limit=25):
    # 1. 读配置：SERPER / SERPAPI / 直接爬三选一，无凭证时诚实跳过
    # 2. 调用 Creative Center 搜索接口（或 Serper 代理）
    # 3. 返回 list[dict]：creative_id, advertiser, landing_page, headline, video_url, country
    # 4. import_ads() 写 ads 表（复用现有 ads_collector）
    # 5. 同步写 ExternalSignal（ContentDemand + Keyword）
    # 6. 单源失败容错跳过，不中断整轮
```

#### Layer 2：TikTok 自然内容（需要新表 + 合规判断）

竞品雷达当前没有"社交媒体帖子"领域模型。VOC 的 reviews 表对应电商评论，TikTok 自然内容语义不同：有 Creator、有话题、有播放量/点赞量、有传播链路。

**两种做法对比：**

| 做法 | 改动 | 适用场景 |
|---|---|---|
| 直接塞进 reviews 表 | 加一列 `channel='tiktok'`，`source='tiktok'`，复用现有 sentiment / topic 分析 | 快速验证，低改动 |
| 新建 social_posts 表 | id、platform、creator_id、creator_name、post_id、title、body、video_url、topic_tags、likes、views、comments、shares、country、posted_at、analyzed、sentiment、topic、dedupe_key | 长期可扩展，不污染评论模型 |

**建议先塞进 reviews 表验证**，跑通 VOC 分析后再考虑是否独立建表——符合"增量改造、配置开关控制"的硬约束。

**获取方式**：TikTok Content API 是 B 端 Partner 专属，个人开发者申请不到权限；公开爬取需要浏览器指纹（Playwright + stealth），反爬非常严格。当前 requirements.txt 只有 httpx，**引入 Playwright 成本不低**。预算充足可走 BrightData / Apify 代理。

#### Layer 3：Creator / KOL 层（暂缓）

Creator 市场数据（粉丝量、合作价格、合作过哪些品牌、历史视频表现）对竞品雷达是增强项而非核心项，且合规要求最高（TikTok Creator Marketplace 只对品牌方开放）。等广告层 + 自然内容层跑通后再评估。

### 2.4 其他社交媒体快速评估

| 平台 | 推荐优先级 | 理由 |
|---|---|---|
| Instagram / Facebook 自然内容 | 中 | Meta 已有 Ad Library 集成，补充自然内容走同一套 OAuth 体系最顺 |
| Twitter / X | 中低 | 开发者 API v2 订阅费贵（Basic $100/月），免费层极受限；但 X 是跨境电商"舆情预警"的高频阵地 |
| 小红书 / 抖音 | 低 | 国内平台不在当前"Shopify 跨境电商"主战场 |
| **YouTube Shorts** | **高** | 和已有 YouTube Data API 集成完全复用，只需加 `kind='shorts'` 过滤 |

### 2.5 落地路线图

按"新增定时任务需在调度器中显式注册、无凭证时诚实跳过"的约定：

| 阶段 | 内容 | 改动量 | 前置依赖 |
|---|---|---|---|
| **P0（广告层）** | 新增 `app/integrations/tiktok_ads.py`，走 Serper/SERPAPI 代理搜索 Creative Center，复用 ads 表 + ExternalSignal | 约 80 行代码 + 配置项 | 无 |
| **P1（调度器注册）** | APScheduler 加可选任务，无凭证自动跳过 | 约 20 行调度器代码 | P0 |
| **P2（自然内容层，可选）** | 引入 Playwright + stealth，或走 Apify 代理；先塞进 reviews 表验证 | 改 requirements + 新 crawler 文件 | P0 跑通后 |
| **P3（扩展支持）** | TikTok 视频广告落地页如果是 Shopify 域名，桥接到现有 competitors/products 表自动发现竞品 | 零改动，现有 Ad → Product 反查逻辑已写好 | P0 + ads 表落地页匹配 |

### 2.6 合规提醒

截图 JD 提到"多账号安全与合规"，这条在 TikTok 采集上必须重视：

- TikTok Creative Center **公开可访问、无账号即可爬取**，但 IP 指纹会被识别；
- 走第三方 API（Serper / Apify）需确认服务条款是否允许商业用途；
- 自然内容爬取涉及 ToS 违反风险，且 TikTok 有严格的设备指纹系统，封禁后恢复困难——**强烈建议优先走广告层**，自然内容层做降级；
- 爬虫 UA 必须用透明标识（`python-httpx`），不能用浏览器 UA（Shopify 已验证浏览器 UA 会被限流）。

### 2.7 扩展价值：TikTok → Shopify 自动桥接

TikTok Creative Center 返回的 landing_page 如果是 Shopify 域名，可以**直接桥接到已有的 competitors / products 表**：

```
TikTok Creative Center
    │
    │ landing_page = https://www.some-brand.com/products/xxx
    ▼
域名提取 + Shopify 检测
    │
    ▼
competitors.discover 自动创建竞品（或关联到已存在的竞品）
    │
    ▼
触发 Shopify 采集 → products.json / sitemap / suggest → 完整商品入库
```

这条链路实现后，TikTok 广告采集能**自动发现竞品并触发完整商品采集**，是跨模块的增效闭环。

---

## 附录 · 竞品雷达现有社交媒体集成清单

| 集成 | 类型 | 写入目标 | 文件 |
|---|---|---|---|
| Meta Ad Library | 广告 | ads 表 + ExternalSignal | `app/integrations/meta_ads.py` |
| YouTube Data API | 内容搜索 | ExternalSignal（ContentDemand + Keyword） | `app/integrations/youtube.py` |
| Google Ads Transparency | 广告 | ads 表（Serper / SerpAPI 代理） | `app/crawler/ads_collector.py` |
| **TikTok Creative Center** | 广告 | **待实现** | 建议新增 `app/integrations/tiktok_ads.py` |
| TikTok 自然内容 | 内容 | **待实现** | 建议复用 reviews 表加 channel 字段 |
| Twitter / X | 内容 / 舆情 | **待实现** | — |

**统一写入模式**：新 integrations 文件 → 复用 `ads_collector.import_ads()` 或 `capture_import.py` 写入领域表 → 必写 `ExternalSignal` 统一信号池 → 调度器注册可选定时任务。
