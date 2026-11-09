# Market Intelligence 多行业数据源接入与采集架构设计

> 文档版本：1.0  
> 编制日期：2026-11-01  
> 适用项目：现有 Competitor Radar / Shopify 竞品雷达  
> 目标：在不推翻现有系统的前提下，将单一 Shopify 场景演进为覆盖跨境电商、SaaS、App/插件、B2B 工业品的多行业商业情报平台。  
> 技术主线：FastAPI + LangChain + LangGraph + PostgreSQL（建议迁移目标）+ 可插拔 Data Connector。

---

## 0. 执行摘要与架构决策

### 0.1 总体决策

本项目采用**统一数据接入平台 + 通用商业事实层 + 行业适配包 + LangGraph 业务工作流**的架构。

不为每个平台单独建设一套采集系统，也不把所有行业字段塞进一张大而全的 Product 表。平台、行业和数据类型之间通过 Connector、Canonical Schema 和行业规则包解耦。

四类业务的建设优先级：

| 优先级 | 行业 | 覆盖范围 | 建议定位 |
|---|---|---|---|
| P1 | 跨境电商全平台情报 | Shopify、Amazon、eBay、Walmart | 当前核心业务，先做 |
| P2 | SaaS 产品竞争情报 | G2、Capterra、TrustRadius、Product Hunt、官网、社区 | 验证跨行业复用能力 |
| P3 | App / 插件市场情报 | Chrome Web Store、Apple App Store、Google Play、Shopify App Store | 以应用、版本、评论、功能为核心 |
| P4 | B2B 工业品市场情报 | Thomasnet、GlobalSpec、制造商官网、技术文档、RFQ/招标 | 高专业度扩展，最后实施 |

### 0.2 必须坚持的原则

1. **官方 API 优先**：优先采用平台正式 API、授权 OAuth、官方导出或签约数据服务。
2. **授权边界明确**：自有账户经营数据、公开市场数据、第三方授权数据必须分开。
3. **不假设能获取竞品真实销量**：没有明确授权或可信交易数据来源时，只能输出估算值或代理指标，必须标注 `estimated`。
4. **来源可追溯**：每条事实保留来源、采集时间、原始数据引用、许可范围和质量信息。
5. **采集与分析分离**：Connector 只负责获取和标准化，不负责生成商业结论；Agent 不直接绕过数据层访问网站。
6. **确定性计算优先**：价格变化、增长率、评分、聚合和置信度计算由 Python 业务服务完成，LLM 负责语义理解、归纳和解释。
7. **渐进改造**：保留现有 Shopify、FastAPI、数据库和 P01–P07 功能，先做代码审计和适配，不直接推翻重写。
8. **遵守平台条款和数据许可**：公开可见不等于允许批量抓取、长期保存、再分发或用于模型训练。

### 0.3 本文档中的数据可用性等级

| 等级 | 含义 | 典型例子 |
|---|---|---|
| A：官方 API / 已授权 | 平台官方 API 且已获得对应权限 | Shopify 商家授权 Admin API、Amazon SP-API、eBay OAuth API |
| B：公开可访问 | 网站公开展示，但仍需遵守条款、robots、版权和访问限制 | 公开商品页、价格页、产品更新日志 |
| C：第三方许可 | 由数据供应商提供，需签约、订阅或核验再分发权 | 市场销量估算、行业数据库、评论数据服务 |
| D：企业内部数据 | 用户上传或连接的自有业务数据 | 店铺订单、广告账户报表、CRM、RFQ |
| E：推断数据 | 由模型或统计方法推导，不是来源直接提供的事实 | 竞品销量估算、市场规模推断、机会评分 |

每个 Connector 必须在 Source Registry 中声明等级、授权状态和允许用途。

---

## 1. 目标架构

### 1.1 逻辑架构

```mermaid
flowchart TB
    A[数据源目录 Source Registry] --> B[Connector 接入层]
    B --> B1[Marketplace Connectors]
    B --> B2[SaaS Connectors]
    B --> B3[App Store Connectors]
    B --> B4[B2B Connectors]
    B --> B5[Public Signal Connectors]
    B1 --> C[采集执行与调度层]
    B2 --> C
    B3 --> C
    B4 --> C
    B5 --> C
    C --> D[原始数据层 Raw / Object Storage]
    D --> E[解析、清洗、去重、实体匹配]
    E --> F[统一商业事实层 Canonical Facts]
    F --> G[行业适配层 Industry Packs]
    G --> H[业务服务与确定性计算]
    H --> I[LangChain Tools]
    I --> J[LangGraph Workflows]
    J --> K[分析工作台 / 报告 / 机会池 / 告警]
    F --> L[审计、质量、数据血缘]
    J --> L
```

### 1.2 分层职责

| 层 | 主要职责 | 不应该做的事 |
|---|---|---|
| Source Registry | 登记来源、权限、许可、配额、健康状态 | 不执行采集 |
| Connector | 调用 API、读取授权文件或合规公开数据；输出标准原始记录 | 不做机会评分 |
| Ingestion Runtime | 调度、限流、重试、断点续传、死信处理 | 不写行业分析结论 |
| Raw Data | 保存原始响应、文件、网页快照及哈希 | 不直接给 Agent 任意检索 |
| Normalization | 字段映射、币种/时间/单位规范化、去重 | 不伪造缺失字段 |
| Entity Resolution | 跨平台商品、品牌、公司、软件、型号匹配 | 不把相似商品自动认定为同一 SKU |
| Canonical Facts | 统一实体、价格、评价、功能、市场事件等事实 | 不承载所有行业特有字段 |
| Industry Pack | 行业字段、指标、分类、规则和评分模板 | 不复制整套通用基础设施 |
| Business Services | 确定性指标、评分、趋势、统计计算 | 不依赖 LLM 输出数字 |
| LangChain / LangGraph | 工具调用、任务规划、分析协作、人工审核和恢复 | 不直接抓取平台或持有长期 API 密钥 |
| UI / API | 数据源配置、采集任务、分析结果、证据追溯 | 不暴露跨租户原始凭证 |

### 1.3 建议部署方式

第一阶段维持模块化单体，不急于微服务化：

- FastAPI：管理 API、任务创建、查询和权限。
- Worker：执行采集任务、解析任务和工作流任务；可先与 API 同仓库独立进程运行。
- Scheduler：统一调度入口，避免 API 与 Worker 各自启动重复调度器。
- PostgreSQL：事务数据、任务状态、标准化事实和 LangGraph checkpoint。
- 对象存储：原始 JSON、HTML、PDF、图片、报告；本地开发可先使用文件存储或 MinIO。
- Redis：在并发任务、队列、分布式限流有实际需求时引入，不作为第一阶段硬依赖。
- LangGraph：负责业务工作流，不代替任务队列和采集调度器。

---

## 2. 四类行业数据源地图

## 2.1 P1：跨境电商全平台情报

### 2.1.1 Shopify

| 数据域 | 推荐来源 / 方式 | 可采字段示例 | 访问等级与限制 |
|---|---|---|---|
| 自有店铺商品 | Shopify GraphQL Admin API（商家授权） | Product、Variant、SKU、库存、价格、商品状态 | A；按商家授予的 scopes 访问 |
| 自有店铺订单与销售 | Admin API / 官方报表 | 订单、行项目、退款、销售数据 | A；涉及受保护客户数据时需额外权限和合规审查 |
| 公开店铺展示数据 | 公开 storefront 页面；Storefront API 在适用授权场景使用 | 标题、描述、图片、公开价格、变体 | B/A；Storefront API 不是任意竞品店铺的通用后台 API |
| 商品评论 | 店铺公开评论组件、评论服务授权 API | 评分、评论文本、时间 | B/C；需识别评论供应商及展示许可 |
| 促销与页面变化 | 公开页面定期观察 | 折扣、价格、商品上下架、页面文案 | B；遵守网站条款和合理访问频率 |
| 广告情报 | Meta Ad Library、Google Ads Transparency Center | 可公开查询的广告素材、广告主、投放时间等 | B；广告库的 API 范围并不等于全部商业广告的完整历史 |
| 搜索需求 | Google Ads Keyword Planning、Google Trends | 关键词建议、历史指标、趋势指数 | A/B；关键词规划 API 需要 Google Ads API 访问权限；Trends 指数不是绝对搜索量 |

官方入口：
- Shopify APIs 总览：https://shopify.dev/docs/apps/build/apis
- Shopify Admin API scopes：https://shopify.dev/docs/api/usage/access-scopes
- Shopify Storefront API：https://shopify.dev/docs/api/storefront/latest
- Meta Ad Library API：https://www.facebook.com/ads/library/api/
- Google Ads Keyword Planning：https://developers.google.com/google-ads/api/docs/keyword-planning/overview

**实施要求：** 现有 Shopify Connector 作为第一个参考实现。将“商家授权数据”和“公开竞品观察数据”拆为不同 connector / credential profile，禁止将竞品公开页面数据伪装成 Admin API 数据。

### 2.1.2 Amazon

| 数据域 | 推荐来源 / 方式 | 可采字段示例 | 访问等级与限制 |
|---|---|---|---|
| 商品目录 | Selling Partner API - Catalog Items | ASIN、标题、品牌、类目、属性、图片、变体、部分排名字段 | A；SP-API 授权、角色和 marketplace 范围受限 |
| 自有 Listing | Listings Items / Product Type Definitions | SKU、商品属性、刊登状态、类目要求 | A；卖家授权 |
| 自有订单、库存、结算 | SP-API Orders、Inventory、Finances、Reports 等 | 自有经营数据 | A；不能用于读取任意竞争对手订单 |
| 自有广告 | Amazon Ads API | 自有广告活动、关键词、展示、点击、花费等 | A；广告账户授权及相应权限 |
| 公开商品页面 | 公开商品详情页或合规数据供应商 | 可见标题、价格、评分、评论摘要、配送展示 | B/C；不得将公开展示数据等同真实销量 |
| 销量 / 市场份额 | 合规第三方数据服务或自建估算模型 | 估算销量、估算收入、需求趋势 | C/E；必须标记估算方法、时间范围和置信度 |

官方入口：
- SP-API：https://developer-docs.amazon.com/sp-api/
- SP-API Product Listings Guide：https://developer-docs.amazon.com/sp-api/lang-en_EN/docs/manage-product-listings-guide
- Amazon Selling Partner API：https://sell.amazon.com/developers

**关键限制：** SP-API 是面向卖家/供应商授权业务数据和目录工作流的 API，不是公开查询所有竞品真实销量、订单和利润的接口。Catalog Items 中可见的目录字段也不代表销售事实。

### 2.1.3 eBay

| 数据域 | 推荐来源 / 方式 | 可采字段示例 | 访问等级与限制 |
|---|---|---|---|
| 在售商品搜索 | Buy Browse API | 商品标题、价格、图片、卖家、商品位置、配送/退货摘要、商品标识 | A；应用访问令牌和 API 配额 |
| 商品详情与变体 | Browse API item / item group | 商品详情、变体、兼容性等 | A |
| 自有刊登 | Sell Inventory API 等 | 自有 SKU、Offer、库存、刊登信息 | A；卖家 OAuth |
| 自有订单与履约 | Sell Fulfillment API | 已完成 checkout 的订单和履约信息 | A；卖家 OAuth；不是全站订单数据 |
| 成交市场信号 | eBay 官方可用报告/授权数据产品或第三方许可服务 | 成交价格、成交量等（视产品和权限） | A/C；逐项核实产品可用性 |
| 公开页面 | eBay 页面 | 可见在售价格、商品信息 | B；在售数量不等于销量 |

官方入口：
- Browse API：https://developer.ebay.com/develop/api/buy/browse_api
- Browse API Reference：https://developer.ebay.com/api-docs/buy/browse_api
- Sell Fulfillment API：https://developer.ebay.com/develop/api/sell/fulfillment_api
- eBay Developers：https://developer.ebay.com/

### 2.1.4 Walmart Marketplace

| 数据域 | 推荐来源 / 方式 | 可采字段示例 | 访问等级与限制 |
|---|---|---|---|
| 自有商品目录 | Walmart Marketplace APIs | 自有 SKU、商品状态、商品属性 | A；Marketplace 账户授权 |
| 自有订单、库存、价格 | Marketplace APIs | 自有订单、库存、价格和履约数据 | A |
| 价格洞察 | Pricing Insights API | 自有商品当前价格、Buy Box、竞争价格、价格竞争力等 | A；文档描述以 Marketplace 自有商品为查询对象，不应推断为全站竞品价格库 |
| 自有广告 | Walmart Connect API | 授权广告账户数据 | A；单独权限和账户接入 |
| 公开商品页 | Walmart 商品页 | 公开商品信息、可见价格、评价摘要 | B；需单独验证采集和再分发许可 |
| 销量估算 | 授权第三方数据或统计模型 | 估算需求、市场规模 | C/E |

官方入口：
- Walmart Developer Portal：https://developer.walmart.com/
- Pricing Insights Guide：https://developer.walmart.com/us-marketplace/docs/get-pricing-insights
- Pricing Insights Reference：https://developer.walmart.com/us-marketplace/reference/pricinginsights
- Marketplace API Workflows：https://marketplacelearn.walmart.com/guides/Getting%20started/APIs%20and%20integrated%20solutions/api-workflows

### 2.1.5 跨平台统一商品分析

统一商品事实建议包含：

- 商品标识：`entity_id`、`platform`、`external_id`、`gtin`、`brand`、`mpn`、`asin`、`sku`（按可用性保存）。
- 商品内容：标题、描述、类目路径、属性、图片引用、变体。
- 价格事实：当前价格、划线价、促销价、币种、税费/运费是否包含、观察时间。
- 评价事实：评分、评论数、评论文本引用、评论时间、语言。
- 市场信号：搜索热度、排名、广告活动、促销事件。
- 交易事实：仅保存经授权的自有店铺交易数据，和公开竞品数据分开。

跨平台匹配优先级：
1. GTIN / UPC / EAN / ISBN 等全球商品标识（核验适用性）。
2. 品牌 + MPN / 型号。
3. 标准化标题 + 关键属性 + 图片相似度。
4. 人工确认。
5. LLM 只能提供候选匹配理由，不能单独将两个商品合并。

---

## 2.2 P2：SaaS 产品竞争情报

### 2.2.1 数据源矩阵

| 来源 | 数据类型 | 适合获取 | 接入方式 / 限制 |
|---|---|---|---|
| SaaS 官方网站 | 产品、定位、功能、套餐、定价 | 功能列表、定价档位、限制、目标客户 | 公开页面 / 授权；页面结构会变化 |
| G2 | 软件产品、分类、评论 | 产品档案、类别、评论数据 | G2 官方 API；具体访问范围、商业用途和费用需申请核实 |
| Capterra | 产品目录、分类、评价 | 评价、产品比较、分类信息 | 公开页面或商业授权；本设计不假定存在可自由使用的全量公共 API |
| TrustRadius | 软件产品、评论 | 用户评价、优缺点、使用场景 | 公开页面或许可数据服务；需核验访问和再利用权 |
| Product Hunt | 新产品发布、产品介绍、社区反馈 | 新产品、标签、发布动态 | 官方 API / 授权接入；核实当前 API 条款与字段 |
| Reddit | 讨论、问题、替代品建议 | 用户痛点、功能需求、竞品替代讨论 | Reddit Data API；商业使用、再分发和 AI 训练有明确限制，需取得适用授权 |
| GitHub | 开源项目、Issue、Release、README | 技术生态、功能请求、版本活动 | GitHub REST/GraphQL API；遵守 API 条款和仓库许可 |
| 官方 Changelog / Docs | 版本、功能、集成、API | 功能新增/移除、集成能力 | 公开页面；建立定期快照和差异检测 |
| Google Ads Keyword Planning | 关键词需求 | 关键词建议、历史搜索指标、预测 | Google Ads API 授权和配额约束 |
| YouTube | 评测视频、频道、评论 | 产品评测主题和用户讨论 | YouTube Data API；配额、评论可用性和条款约束 |

官方入口：
- G2 API：https://documentation.g2.com/docs/g2-api
- G2 Market Intelligence：https://documentation.g2.com/docs/market-intelligence
- Reddit Data API Terms：https://redditinc.com/policies/data-api-terms
- GitHub REST API：https://docs.github.com/en/rest
- YouTube Data API Search：https://developers.google.com/youtube/v3/docs/search/list
- Google Ads Keyword Planning：https://developers.google.com/google-ads/api/docs/keyword-planning/overview

### 2.2.2 SaaS 专用数据模型

通用 `Entity` 之下增加 SaaS 行业扩展：

- `software_product`：软件产品、官网、厂商、产品状态。
- `software_vendor`：厂商主体、规模区间（有可靠来源时）、地区。
- `software_category`：行业分类、子分类。
- `feature`：功能定义、功能分类、证据来源。
- `product_feature`：产品与功能的支持关系、支持等级、证据时间。
- `pricing_plan`：套餐、计费单位、价格、计费周期、限制。
- `integration`：集成平台、API、插件和连接器。
- `release_event`：版本、发布时间、更新说明。
- `review_fact`：评分、评论、评论时间、角色/公司规模（来源提供时）。

### 2.2.3 SaaS 关键分析任务

1. 产品定位和目标客户对比。
2. 套餐与定价模型对比（按席位、用量、功能、合同等）。
3. 功能矩阵与功能差距识别。
4. 用户评论主题聚类和痛点提取。
5. 替代品与迁移原因分析。
6. Changelog 变化监控。
7. 产品机会评估：痛点频率、严重程度、付费意愿证据、竞争覆盖、开发复杂度。

注意：用户评论中的“很多人需要”不能直接推导市场规模；应结合评论样本量、来源偏差、搜索需求和客户访谈验证。

---

## 2.3 P3：App / 插件市场情报

### 2.3.1 数据源矩阵

| 平台 | 公开可观察信息 | 官方 API 的主要边界 | 推荐接入策略 |
|---|---|---|---|
| Chrome Web Store | 扩展名称、描述、开发者、版本展示、评分/评论展示（依页面可用性） | Chrome Web Store API 提供应用/扩展数据及开发者管理能力；不能默认有完整全市场评论历史 API | 官方 API 能力核实 + 合规公开页面观察 + 授权数据服务 |
| Apple App Store | App 页面、类别、价格、版本记录、公开评分/评论展示 | App Store Connect API 的 Customer Reviews 能力主要用于开发者管理自己应用的评论 | 自有 App 用 App Store Connect API；竞品数据需公开页面或许可服务 |
| Google Play | 应用详情、评分、评论、版本信息（依页面展示） | Google Play Developer API reviews 用于开发者访问自己应用评论及回复 | 自有 App 使用官方 API；竞品评论需许可来源或合规公开观察 |
| Shopify App Store | 应用详情、开发者、功能、定价、评价展示 | Shopify API 不等于 App Store 全市场评论 API | 官方公开页面/授权数据服务；按应用和评论来源留存证据 |

官方入口：
- Chrome Web Store API：https://developer.chrome.com/docs/webstore/api/reference/rest
- Chrome Web Store API 使用说明：https://developer.chrome.com/docs/webstore/using-api
- App Store Connect API：https://developer.apple.com/documentation/appstoreconnectapi/
- Google Play Developer API Reviews：https://developers.google.com/android-publisher/api-ref/rest/v3/reviews
- Shopify API：https://shopify.dev/docs/api

### 2.3.2 App / 插件专用数据模型

- `app_product`：应用标识、平台、开发者、应用 URL、类别。
- `app_version`：版本号、发布时间、更新说明。
- `app_rating_snapshot`：评分、评分数量、观察时间。
- `app_review`：评论内容引用、评分、语言、时间、开发者回复。
- `app_feature`：应用功能和功能分类。
- `app_pricing_plan`：免费/付费/订阅/内购/套餐信息。
- `app_dependency`：与其他应用、平台、API 的依赖关系。
- `app_competitor_relation`：同类、替代、集成或互补关系。

### 2.3.3 重点分析任务

- 应用排名和评分变化监控。
- 版本更新频率和功能演进分析。
- 差评主题、崩溃/兼容性/隐私问题识别。
- 用户功能请求与竞品功能覆盖比较。
- 付费转化机会和定价模型比较。
- 新插件机会：需求强度 × 竞品缺口 × 技术可行性 × 商业可行性。

---

## 2.4 P4：B2B 工业品市场情报

### 2.4.1 数据源矩阵

| 来源 | 数据类型 | 可采内容 | 接入方式 / 限制 |
|---|---|---|---|
| Thomasnet | 北美工业供应商、制造商和产品目录 | 企业档案、产品类别、制造能力、供应商线索 | 公开目录用于发现线索；不能假定有开放全量 API 或任意批量再分发许可 |
| GlobalSpec | 工程产品、技术资料和供应商信息 | 产品参数、技术文档、制造商信息 | 官方商业数据服务或合规页面访问；具体 API/许可需商务核实 |
| 制造商官网 | 产品目录、规格书、证书、手册 | 型号、材料、尺寸、性能、接口、认证 | 公开页面和 PDF；需保留文档版本和来源 |
| Alibaba.com / Made-in-China | 供应商和产品目录 | 供应商、产品、报价线索、MOQ（展示时） | 平台规则、账号权限和商业许可约束；报价信息需标注有效期 |
| 政府采购 / 招标平台 | RFQ、招标公告、中标公告 | 采购标的、规格、数量、地区、截止日期、预算（若公开） | 官方开放数据/API/公告页面；逐个国家和平台核实许可 |
| 企业采购文件 | 内部 RFQ、报价单、采购合同 | 真实采购需求、报价、交期、供应商 | 企业上传或系统授权，属于敏感商业数据 |
| 认证机构/公开目录 | 质量和行业资质 | ISO、行业认证、证书有效期（视数据库） | 官方查询渠道或授权数据服务；不能只凭官网自述认定认证有效 |

参考入口：
- Thomasnet Supplier Search：https://www.thomasnet.com/suppliers
- GlobalSpec：https://www.globalspec.com/
- Alibaba.com：https://www.alibaba.com/
- Made-in-China：https://www.made-in-china.com/

**重要说明：** Thomasnet 和 GlobalSpec 在本设计中首先视为供应商/技术资料发现来源，而不是已确认开放、可无限量调用的公共 API。若需要商业规模化接入，应向平台核实 API、数据许可、缓存、再分发和商业使用条件。

### 2.4.2 B2B 专用数据模型

- `industrial_product`：产品型号、品牌、制造商、产品类别。
- `technical_parameter`：参数名、标准单位、数值、范围、测试条件。
- `technical_document`：PDF/规格书/手册、版本、发布日期、哈希。
- `supplier`：供应商主体、地区、业务类型、制造能力。
- `supplier_capability`：工艺、材料、设备、认证、产能（证据支持时）。
- `certification_fact`：认证机构、证书编号、范围、有效期、验证状态。
- `rfq`：采购需求、数量、规格、地区、截止日期、预算（若提供）。
- `quotation`：报价、币种、MOQ、交期、贸易条款、有效期。
- `lead_time_fact`：交期事实及来源。
- `compatibility_relation`：产品替代、兼容、配套关系。

### 2.4.3 技术参数标准化要求

B2B 不能只依赖 LLM 抽取参数。应建立：

1. 参数字典：如额定电压、测量范围、精度、防护等级、工作温度。
2. 单位标准：SI 优先，保留原始单位和转换记录。
3. 条件上下文：测试温度、压力、负载、测量条件等。
4. 数值类型：单值、区间、枚举、文本、等级。
5. 证据位置：PDF 页码、表格/段落、原始文件哈希。
6. 人工复核：关键安全、性能和认证参数必须人工确认。

---

## 3. 跨行业公共数据源

这些来源可以被多个行业复用，但每个来源的 API 权限、许可和数据用途必须独立配置。

| 数据源 | 适用行业 | 可提供的信号 | 主要限制 |
|---|---|---|---|
| Meta Ad Library | 电商、SaaS、App | 公开广告素材、广告主、投放时间等 | API 适用广告类别/地区受限；不是完整商业广告分析 API |
| Google Ads Transparency Center | 电商、SaaS、App、B2B | 公开广告主与广告素材线索 | 公开查询能力不等于可任意批量导出 |
| Google Ads Keyword Planning | 四类行业 | 关键词建议、历史搜索指标、预测 | 需要 Google Ads API 权限；配额较严；数据有刷新周期 |
| Google Trends | 四类行业 | 相对搜索兴趣、地域和时间趋势 | 指数不是绝对搜索量；应记录地区、时间窗和查询词 |
| Reddit Data API | 电商、SaaS、App、B2B | 社区讨论、痛点、替代方案 | 商业使用可能需要单独协议；用户内容用于 AI 训练需明确权利许可 |
| YouTube Data API | 电商、SaaS、App、B2B | 视频、频道、发布时间、标题、描述等 | 配额、评论访问和使用条款限制；播放量不代表销量 |
| GitHub API | SaaS、开发者工具、App | 仓库、Issue、Release、活动 | 仓库许可证、API 条款和用户内容权利需分别处理 |

官方入口：
- Meta Ad Library API：https://www.facebook.com/ads/library/api/
- Google Ads Keyword Planning：https://developers.google.com/google-ads/api/docs/keyword-planning/overview
- Reddit Data API Terms：https://redditinc.com/policies/data-api-terms
- YouTube Data API Search：https://developers.google.com/youtube/v3/docs/search/list
- GitHub REST API：https://docs.github.com/en/rest

**Reddit 特别约束：** Reddit Data API Terms 明确约束商业使用、用户内容、再分发和 AI 模型训练。不能默认把采集的 Reddit 内容用于训练模型或转售数据。上线前必须由法务/合规负责人确认具体用例和协议。

---

## 4. Connector 接入规范

### 4.1 Connector 标准接口

每个 Connector 应实现统一接口，建议采用 Python Protocol / ABC：

```python
from typing import Protocol, Iterable
from pydantic import BaseModel

class ConnectorConfig(BaseModel):
    source_id: str
    tenant_id: str | None = None
    credential_ref: str | None = None
    settings: dict = {}

class FetchRequest(BaseModel):
    entity_type: str
    query: dict = {}
    cursor: str | None = None
    since: str | None = None
    limit: int = 100

class SourceRecord(BaseModel):
    source_id: str
    source_type: str
    external_id: str | None = None
    entity_type: str
    record_type: str
    observed_at: str
    collected_at: str
    source_url: str | None = None
    raw_payload_ref: str | None = None
    payload: dict
    license_ref: str | None = None

class Connector(Protocol):
    def validate_config(self, config: ConnectorConfig) -> None: ...
    def health_check(self, config: ConnectorConfig) -> dict: ...
    def fetch(self, config: ConnectorConfig, request: FetchRequest) -> Iterable[SourceRecord]: ...
```

生产实现还必须提供：
- `get_capabilities()`：支持的数据实体、字段和操作。
- `get_rate_limit_policy()`：速率限制与并发限制。
- `get_data_retention_policy()`：数据保留与删除要求。
- `get_license_requirements()`：许可、署名、再分发限制。
- `normalize()`：转换为 Canonical Schema。
- `checkpoint()` / cursor：分页和增量同步状态。
- `close()`：释放连接资源。

### 4.2 Connector 命名

```text
connectors/
  base/
    protocol.py
    models.py
    errors.py
    registry.py
  marketplaces/
    shopify/
    amazon_sp_api/
    ebay_browse/
    ebay_sell/
    walmart_marketplace/
  saas/
    g2/
    capterra/
    trustradius/
    product_hunt/
    github/
  app_stores/
    chrome_web_store/
    app_store_connect/
    google_play/
    shopify_app_store/
  b2b/
    thomasnet/
    globalspec/
    manufacturer_site/
    procurement_portal/
  signals/
    meta_ad_library/
    google_ads/
    google_trends/
    reddit/
    youtube/
```

没有可用官方 API 的来源，不得为了目录整齐而伪造 API Connector。应明确实现为 `public_web_observer`、`licensed_provider` 或 `manual_import`，并在 Source Registry 中标明访问方式。

### 4.3 统一采集记录

建议每条采集记录至少包含：

```json
{
  "record_id": "uuid",
  "tenant_id": "tenant_123",
  "source_id": "amazon_catalog",
  "source_type": "official_api",
  "access_scope": "authorized_account",
  "industry": "ecommerce",
  "entity_type": "product",
  "record_type": "product_snapshot",
  "external_id": "ASIN_OR_SOURCE_ID",
  "source_url": "https://example.invalid/item",
  "observed_at": "2026-11-01T10:00:00Z",
  "collected_at": "2026-11-01T10:01:00Z",
  "raw_payload_ref": "object://raw/...",
  "payload_hash": "sha256:...",
  "license_ref": "license_record_id",
  "quality_status": "validated",
  "is_estimated": false,
  "estimation_method": null
}
```

示例中的域名和标识仅为格式占位符，不代表真实数据。

---

## 5. 统一商业数据模型

### 5.1 核心实体与事实

建议建立通用实体和事实表，行业特有字段使用扩展表或 JSONB（必须有 schema_version 和校验规则）。

| 模型 | 作用 | 例子 |
|---|---|---|
| `entity` | 被分析的主体 | 商品、软件、App、工业产品、供应商 |
| `entity_identifier` | 外部平台标识 | ASIN、GTIN、App ID、域名、型号 |
| `organization` | 品牌、厂商、卖家、供应商 | 品牌方、SaaS 厂商 |
| `competitor_relation` | 竞争、替代、互补、同类关系 | 商品竞品、软件替代品 |
| `offering` | 可销售/提供的产品、套餐或服务 | SKU、SaaS 套餐、工业型号 |
| `price_fact` | 某时点价格事实 | 商品价格、订阅价、报价 |
| `review_fact` | 评价和反馈事实 | 商品评论、软件评论、App 评论 |
| `feature_fact` | 功能/能力事实 | SaaS 功能、App 功能、设备能力 |
| `market_fact` | 市场指标 | 搜索趋势、需求估算、类目排名 |
| `marketing_fact` | 广告和营销事实 | 广告素材、投放观察、关键词 |
| `release_event` | 版本和产品变化 | App 版本、SaaS Changelog |
| `procurement_fact` | 采购和供应链事实 | RFQ、报价、MOQ、交期 |
| `evidence` | 事实或结论的证据 | URL、API 响应、PDF 页码 |
| `opportunity` | 机会评估结果 | 选品机会、软件功能机会 |

### 5.2 核心字段约束

所有事实表建议具备：

- `id`
- `tenant_id`（平台内部数据隔离字段）
- `entity_id`
- `source_id`
- `source_record_id`
- `observed_at`
- `collected_at`
- `valid_from` / `valid_to`（适用时）
- `confidence`
- `quality_status`
- `is_estimated`
- `estimation_method`
- `license_ref`
- `created_at`

### 5.3 价格事实规范

价格不可只存一个 `price`：

```json
{
  "amount": "49.99",
  "currency": "USD",
  "price_type": "sale",
  "billing_period": null,
  "unit": "item",
  "tax_included": null,
  "shipping_included": null,
  "minimum_quantity": null,
  "valid_from": null,
  "valid_to": null,
  "observed_at": "2026-11-01T10:00:00Z",
  "source_id": "source_x"
}
```

SaaS 价格需额外保存计费周期、席位/用量单位、套餐限制、合同期限。B2B 报价需保存 MOQ、交期、贸易条款、报价有效期和技术规格匹配状态。

### 5.4 评论事实规范

- 原文、翻译、摘要分开存储。
- 记录来源平台、原始评论 ID、评分、语言、发布时间、采集时间。
- 记录是否为验证购买/验证用户（只有来源明确提供时）。
- 主题标签和情感分类是模型派生结果，必须关联模型版本和分析时间。
- 按来源许可执行保留、删除和再分发限制。

---

## 6. 数据采集与处理流水线

### 6.1 标准流程

```mermaid
flowchart TD
    A[创建采集任务] --> B[检查来源状态与授权]
    B --> C{授权有效?}
    C -- 否 --> X[阻止任务并提示重新授权]
    C -- 是 --> D[限流与调度]
    D --> E[调用 Connector]
    E --> F{成功?}
    F -- 否 --> G[分类错误 / 重试 / 死信]
    G --> E
    F -- 是 --> H[保存原始响应和哈希]
    H --> I[解析与 Schema 校验]
    I --> J[标准化 / 单位币种转换]
    J --> K[去重 / 实体匹配]
    K --> L[生成 Canonical Facts]
    L --> M[质量评分和血缘登记]
    M --> N[触发行业工作流]
```

### 6.2 调度策略

| 数据类型 | 推荐频率 | 说明 |
|---|---|---|
| 商品价格和库存观察 | 依来源允许的频率按小时/每日 | 高频采集需核对平台限制和业务价值 |
| 商品目录与详情 | 每日/每周或变更触发 | 对稳定字段减少重复请求 |
| 评论新增 | 每日/每周 | 只同步新增或更新记录 |
| SaaS 定价页 | 每日/每周 | 保存快照并做差异比较 |
| Changelog / App 版本 | 每日 | 适合事件触发 |
| 搜索趋势 | 每周/月 | 注意来源数据更新周期 |
| 工业技术文档 | 新文档发现或按月巡检 | 保存版本和哈希 |
| RFQ / 招标 | 按公告截止时间和平台更新周期 | 记录截止时间、地区和采购状态 |

频率不是平台承诺值。实际频率必须受 API 配额、服务条款、供应商合同、网站负载和用户配置共同约束。

### 6.3 幂等、去重和增量

- API 分页使用 `cursor` / `nextToken`，不要自行推测页码。
- 每个任务保存 `checkpoint`，支持失败恢复。
- 原始记录使用 `source_id + external_id + source_updated_at` 或内容哈希实现幂等。
- 价格、评分、库存等变化型数据必须保留时间序列快照，不能只覆盖最新值。
- 原始文件以 SHA-256 去重，保留 `first_seen_at` 和 `last_seen_at`。
- 对实体合并提供可撤销机制和人工审计记录。

### 6.4 错误分类

| 错误 | 处理 |
|---|---|
| 401 / 403 | 停止重试；标记授权失效或权限不足 |
| 404 | 按来源语义判断是否下架/删除；保留事件记录 |
| 429 | 遵循 Retry-After 和平台限流策略，指数退避 |
| 5xx / 网络超时 | 有上限的指数退避和抖动 |
| Schema 变化 | 隔离记录、告警、保留原始响应，不静默丢字段 |
| 许可/授权过期 | 阻止后续采集和受限数据使用，执行相应删除/保留政策 |
| 数据质量异常 | 进入 quarantine，不进入正式事实表 |

---

## 7. 数据质量、可信度与证据链

### 7.1 质量维度

1. 完整性：必需字段是否存在。
2. 准确性：是否通过格式、范围和来源校验。
3. 时效性：采集时间距当前时间。
4. 一致性：同一实体不同来源是否冲突。
5. 来源可信度：官方 API、授权服务、公开页面、推断模型。
6. 可追溯性：是否存在原始记录和证据。
7. 许可状态：是否允许当前用途。

### 7.2 事实与估算必须区分

建议采用以下数据标签：

- `observed`：来源直接观察到。
- `authorized`：来自已授权账户。
- `licensed`：来自已许可第三方。
- `estimated`：统计或模型估算。
- `inferred`：规则或模型推断。
- `user_provided`：用户上传或录入。

例如：
- 公开商品页展示价格：`observed`。
- 商家授权订单销售额：`authorized`。
- 第三方 Amazon 月销量估算：`estimated`。
- 根据搜索热度推断需求增长：`inferred`。

禁止把 `estimated_sales` 写入 `actual_sales` 字段。

### 7.3 证据链结构

每个 Agent 结论必须引用一个或多个 evidence：

```json
{
  "claim_id": "claim_uuid",
  "claim": "该细分品类价格竞争正在加剧",
  "evidence": [
    {
      "source_record_id": "record_uuid",
      "field": "price",
      "observed_at": "2026-11-01T10:00:00Z",
      "source_url": "https://example.invalid/source"
    }
  ],
  "method": "price_trend_analysis_v1",
  "confidence": 0.82,
  "limitations": ["样本仅覆盖已监测商品"]
}
```

置信度应由可解释的确定性规则计算，LLM 不得凭空给出高置信度数字。

---

## 8. LangChain / LangGraph 与数据接入层的边界

### 8.1 责任边界

- Connector：获取数据。
- Ingestion Service：运行任务并保存结果。
- Domain Service：查询标准化事实和执行确定性计算。
- LangChain Tool：以受控参数调用 Domain Service。
- LangGraph：编排分析步骤、条件分支、人工审批和重试。
- Agent：解释证据、提出假设、生成分析结论。

**Agent 不应直接持有平台 API 密钥，也不应把任意 URL 作为工具参数进行无限制抓取。**

### 8.2 建议的 Tools

```text
search_entities
get_entity_profile
get_competitor_set
get_price_history
get_review_samples
get_review_topic_summary
get_feature_matrix
get_market_trend
get_ad_observations
get_supplier_profile
get_technical_specs
get_rfq_matches
calculate_market_metrics
calculate_opportunity_score
build_evidence_bundle
create_validation_task
```

所有 Tool 必须：
- 使用 Pydantic 输入/输出 Schema。
- 从认证上下文注入 `tenant_id`，不信任模型传入的 tenant_id。
- 校验用户权限、来源许可和数据范围。
- 设置超时、最大返回量和成本预算。
- 返回来源 ID 和 evidence 引用。
- 不允许模型直接执行 SQL。

### 8.3 建议的行业工作流

**E-commerce Opportunity Graph**
1. 解析用户市场和品类目标。
2. 获取跨平台商品与竞品集合。
3. 获取价格、评价、关键词和广告信号。
4. VOC 聚类和需求识别。
5. 计算市场指标和机会评分。
6. 证据审查与数据缺口识别。
7. 人工确认。
8. 生成选品机会报告和验证任务。

**SaaS Opportunity Graph**
1. 识别软件品类和竞品。
2. 抽取产品功能与套餐。
3. 汇总评论、社区和 Changelog。
4. 建立功能矩阵。
5. 识别用户痛点和功能缺口。
6. 评估需求、竞争和开发复杂度。
7. 输出产品机会和验证任务。

**App Intelligence Graph**
1. 识别应用类别和竞品。
2. 采集版本、评分、评论和定价快照。
3. 分析评分/评论趋势。
4. 提取功能请求和质量问题。
5. 对比竞品功能覆盖。
6. 生成插件机会和优先级。

**B2B Intelligence Graph**
1. 解析产品类别、参数和采购需求。
2. 发现供应商与制造商。
3. 抽取产品目录和技术文档。
4. 标准化单位、参数和认证。
5. 匹配 RFQ 与供应商能力。
6. 比较报价、MOQ、交期和技术适配。
7. 人工审核关键参数。
8. 输出供应商/产品机会报告。

---

## 9. 安全、合规和数据治理

### 9.1 凭证管理

- API Key、OAuth Refresh Token、Client Secret 不得写入普通业务表明文。
- 使用环境变量仅作为开发环境过渡；生产使用 Secret Manager / Vault 或加密凭证存储。
- 凭证按租户、平台、授权账户隔离。
- 支持授权撤销、轮换和过期告警。
- 日志必须脱敏，禁止输出 Authorization Header、Cookie、Token。

### 9.2 多租户隔离

- 由认证层确定 tenant，不接受 Agent 自行指定租户。
- Repository 层所有租户数据查询强制带租户过滤。
- PostgreSQL 可进一步使用 Row-Level Security。
- 原始文件存储路径包含租户隔离命名空间，并通过后端鉴权访问。
- Connector 凭证按租户隔离；公共来源和账户授权来源分开。

### 9.3 许可与保留策略

每个来源必须记录：
- 服务条款 URL 和版本/核验日期。
- 授权主体和授权范围。
- 允许的用途：内部分析、客户展示、导出、再分发、AI 摘要、模型训练。
- 数据保留期限。
- 删除/更正请求流程。
- 是否需要署名或来源链接。
- 是否允许跨客户复用缓存。

默认策略：**未经明确许可，不用于模型训练、不向第三方转售原始内容、不跨租户共享来源受限数据。**

### 9.4 数据使用审批

新增数据源上线前，必须完成：
1. 官方 API / 条款核验。
2. 商业用途核验。
3. 数据保留和删除核验。
4. 再分发与客户展示核验。
5. 个人信息与敏感数据评估。
6. API 配额、成本和可用性评估。
7. Source Owner 审批。

---

## 10. 数据库与项目目录建议

### 10.1 数据库新增/演进方向

不要求一次性创建全部表。建议按阶段迁移：

```text
source_registry
source_credentials_ref
source_license
connector_capability
ingestion_job
ingestion_run
ingestion_checkpoint
raw_record
normalized_record
entity
entity_identifier
organization
competitor_relation
offering
price_fact
review_fact
feature_fact
market_fact
marketing_fact
release_event
supplier
technical_parameter
technical_document
rfq
quotation
evidence
data_quality_issue
opportunity
opportunity_evidence
```

现有表应先做字段映射和复用审计，避免重复建表。`source_credentials_ref` 只存凭证引用和元数据，不存明文密钥。

### 10.2 推荐代码目录

```text
app/
  api/
    routes/
      sources.py
      connectors.py
      ingestion_jobs.py
      entities.py
      facts.py
      opportunities.py

  connectors/
    base/
      protocol.py
      models.py
      registry.py
      errors.py
    marketplaces/
      shopify/
      amazon_sp_api/
      ebay_browse/
      ebay_sell/
      walmart_marketplace/
    saas/
      g2/
      capterra/
      trustradius/
      product_hunt/
      github/
    app_stores/
      chrome_web_store/
      app_store_connect/
      google_play/
      shopify_app_store/
    b2b/
      thomasnet/
      globalspec/
      manufacturer_site/
      procurement_portal/
    signals/
      meta_ad_library/
      google_ads/
      google_trends/
      reddit/
      youtube/

  ingestion/
    scheduler.py
    runner.py
    checkpoint.py
    rate_limiter.py
    retry.py
    deduplication.py
    raw_storage.py

  domain/
    entities/
    facts/
    evidence/
    industry_packs/
      ecommerce/
      saas/
      app_intelligence/
      b2b_industrial/

  services/
    entity_resolution.py
    normalization.py
    data_quality.py
    pricing.py
    market_metrics.py
    opportunity_scoring.py

  tools/
    entity_tools.py
    market_tools.py
    voc_tools.py
    pricing_tools.py
    evidence_tools.py
    opportunity_tools.py

  workflows/
    ecommerce_opportunity/
    saas_opportunity/
    app_intelligence/
    b2b_supplier_intelligence/

  repositories/
  models/
  schemas/
  core/
```

---

## 11. 实施路线与优先级

### Phase 0：现状审计与风险清理

**目标：** 不改业务行为，先确认现有系统真实结构。

- 审计现有 Shopify Connector、采集任务、数据表和 API。
- 建立现有字段到 Canonical Schema 的映射表。
- 识别哪些字段来自官方 API、网页观察、第三方服务或推断。
- 核查 API Key、OAuth、日志和租户隔离。
- 统一调度器，避免重复任务。
- 输出迁移计划和兼容性测试。

验收：形成真实代码映射、数据源清单、字段映射和风险清单。

### Phase 1：跨境电商 Connector 标准化

**目标：** 保护现有 Shopify 资产，建立统一采集规范。

建议顺序：
1. Shopify 现有 Connector 改造为标准接口。
2. Amazon Catalog Items（先只做目录/商品信息）。
3. eBay Browse API（先做公开在售商品搜索）。
4. Walmart Marketplace（先做已授权账户商品和 Pricing Insights 能力评估）。
5. 公共价格快照与商品实体匹配。
6. 统一来源证据和质量标签。

第一阶段暂不承诺获取竞品真实销量。销量估算作为独立的第三方/估算能力，后续评估。

验收：
- 四个平台 Connector 使用同一接口。
- 同一类数据映射到统一 schema。
- 分页、限流、重试、checkpoint 和错误日志有效。
- 能区分公开观察数据和账户授权数据。
- 能输出跨平台商品对比和价格时间序列。

### Phase 2：公共市场信号 + SaaS 情报

- 接入 Google Ads Keyword Planning（有权限后）。
- 接入 Google Trends（先验证稳定、合规的获取方式）。
- 接入 G2 API（完成商业权限确认）。
- 评估 Capterra / TrustRadius 数据许可。
- 接入官网定价页、功能页和 Changelog 观察。
- 将 VOC、Pricing、Feature Analysis 迁移为行业无关服务。

验收：能对一个 SaaS 类别生成竞品功能矩阵、套餐对比、用户痛点和证据链。

### Phase 3：App / 插件情报

- Chrome Web Store：先验证 API 可用字段和公开展示数据范围。
- Apple：App Store Connect 仅接入授权开发者自己的 App 数据。
- Google Play：官方 Reviews API 先用于授权开发者自己的应用。
- Shopify App Store：公开页面观察和授权数据服务评估。
- 统一 App、Version、Review、Feature 数据模型。

验收：能够生成应用版本变化、评分趋势、评论痛点和功能缺口分析。

### Phase 4：B2B 工业品情报

- 先选一个具体垂直品类作为试点，不做全工业品泛化。
- 接入供应商目录和制造商官网。
- 建立该品类参数字典、单位换算和技术文档解析。
- 引入 RFQ、报价单和采购文件上传。
- 增加参数证据定位和人工审核。

验收：对一个品类实现供应商发现、产品参数对比、RFQ 匹配和供应商候选报告。

### 推荐的 MVP 数据源组合

第一轮只实现：
1. Shopify（现有）
2. Amazon SP-API Catalog Items（授权完成后）
3. eBay Browse API
4. Walmart Marketplace（先完成授权和字段能力验证）
5. Google Ads Keyword Planning（有 API 权限后）
6. G2 API（商业使用权限核验后）

不要第一轮同时接入所有社区、广告和第三方数据供应商。

---

## 12. Cursor / Codex 等 AI 编码工具执行规范

### 12.1 执行模式

必须采用：

**审计 → 设计 → 小步实现 → 测试 → 验收 → 下一任务**

不允许一次性重写项目。

### 12.2 AI 编码工具必须遵守的约束

1. 先阅读现有项目目录、依赖、数据库模型、API 路由、采集模块和测试。
2. 输出“现有实现 → 目标模块”的逐文件映射。
3. 不得假设文档中提到的模块已经存在；必须以仓库实际代码为准。
4. 不得删除或重命名现有 API、数据库字段、前端页面，除非先提供兼容迁移方案并获得批准。
5. 不得直接将现有 Shopify 数据结构整体替换成通用 Entity；先做映射和兼容层。
6. 新 Connector 必须实现统一接口和 Pydantic Schema。
7. 不得把 API Key、Cookie、Refresh Token 写入源码、测试快照或日志。
8. 不得绕过 API 配额、验证码、登录、付费墙或访问控制。
9. 不得将公开页面可见信息标记为官方 API 数据。
10. 不得将销量估算写成真实销量。
11. 所有事实必须保留来源和采集时间。
12. 所有多租户数据查询必须由后端注入并强制过滤 tenant_id。
13. Agent 不得直接执行任意 SQL 或自由访问任意 URL。
14. LLM 不负责价格、增长率、评分等精确数值计算。
15. 每次改动必须有单元测试；Connector 需有 mock 测试，不得在 CI 中依赖真实平台账号。
16. 任何 schema 迁移必须包含 upgrade/downgrade 或明确不可逆说明。
17. 保留现有 P01–P07 功能，建立回归测试。
18. 不确定的 API 能力必须标记 `待核实`，不得自行编造 endpoint、字段或权限。

### 12.3 建议给 Cursor 的首轮任务提示词

```text
你现在负责对现有 Competitor Radar 项目实施多行业 Market Intelligence
数据源接入架构。当前项目首先服务 Shopify 场景，目标按顺序扩展：
跨境电商（Shopify/Amazon/eBay/Walmart）、
SaaS、App/插件、B2B 工业品。

本轮只进行只读代码审计和架构映射，不修改任何代码。

请完成：
1. 扫描项目目录、依赖、配置、API、数据库模型、采集任务、Agent、
   LangGraph 工作流、前端页面和测试。
2. 列出现有所有数据源及其真实接入方式。
3. 将现有数据表字段映射到本文档的 Canonical Schema。
4. 标记现有功能中哪些是官方 API、公开网页观察、第三方数据、
   用户上传或模型推断。
5. 找出可以复用的 Connector、采集调度、清洗、去重、价格监控、
   VOC、广告、SEO 和机会评分模块。
6. 输出新增模块与现有模块的逐文件映射。
7. 输出数据库迁移建议，但不要执行迁移。
8. 输出 P0 安全风险、授权风险、租户隔离风险和 API 配额风险。
9. 输出 Phase 1 最小改造任务清单、依赖关系、测试方案和回滚方案。

硬性约束：
- 不修改代码、不删除文件、不改数据库。
- 不假设文档中的目标目录已经存在。
- 不虚构 API endpoint、权限、字段和数据可用性。
- 对未知能力标记“待核实”。
- 不把竞品销量估算当作真实销量。
- 保留现有 Shopify 功能和 P01–P07 兼容性。
- 结论必须引用具体文件路径、类名、函数名和表名。

最终交付：
A. CURRENT_STATE_AUDIT.md
B. CONNECTOR_MAPPING.md
C. CANONICAL_SCHEMA_MAPPING.md
D. PHASE1_IMPLEMENTATION_PLAN.md
E. RISKS_AND_OPEN_QUESTIONS.md
```

### 12.4 Phase 1 后续开发任务模板

每次只交给 AI 一个可验收任务：

```text
任务：将现有 Shopify Connector 适配统一 Connector Protocol。

开始前：
- 阅读审计文档和现有实现。
- 列出准备修改的文件。
- 说明兼容性风险。

实施要求：
- 保留原有 API 和业务行为。
- 新增 Pydantic 输入/输出模型。
- 增加授权检查、分页、限流、重试和 checkpoint。
- 保留 raw payload 和 source provenance。
- 增加 mock 单元测试和回归测试。
- 不接入其他平台，不扩展无关功能。

完成后：
- 列出变更文件。
- 给出测试命令和测试结果。
- 说明未覆盖场景。
- 给出回滚方式。
- 等待人工验收后再进入下一任务。
```

---

## 13. 验收标准

### 13.1 Connector 验收

- [ ] 有能力清单和访问等级声明。
- [ ] 配置校验和健康检查可用。
- [ ] 认证失败不会无限重试。
- [ ] 支持分页、增量同步和 checkpoint。
- [ ] 支持限流、退避、超时和取消。
- [ ] 原始响应可追溯，敏感信息已脱敏。
- [ ] Schema 变化会隔离并告警。
- [ ] 有 mock 测试和至少一组真实授权环境验收记录。
- [ ] 明确数据许可、保留、展示和再分发限制。

### 13.2 统一数据层验收

- [ ] 公开数据、授权数据、第三方数据、估算数据有明确标签。
- [ ] 商品/软件/App/工业品不会被错误压成相同业务字段。
- [ ] 价格保存币种、计费周期、观察时间和价格类型。
- [ ] 评价保留来源和原始标识。
- [ ] 每条事实都能追溯至 source record。
- [ ] 跨平台实体匹配支持人工审核和撤销。
- [ ] 多租户隔离测试通过。

### 13.3 Agent / Workflow 验收

- [ ] Agent 只通过受控 Tools 查询数据。
- [ ] Tool 输出有 Pydantic Schema。
- [ ] 结论包含证据引用和数据限制。
- [ ] 估算结论明确标记 estimated。
- [ ] 关键决策支持人工审批。
- [ ] 工作流失败可恢复、可重试、可审计。
- [ ] 不因 LLM 输出改变确定性业务指标。

---

## 14. 风险与待核实事项

以下项目不能在未获得平台确认前视为已具备：

1. Amazon SP-API 对具体卖家/应用的角色、字段和 marketplace 权限。
2. Amazon 竞品销量、市场份额和评论批量数据的合法来源。
3. eBay 成交数据的可用官方产品、权限和商业使用范围。
4. Walmart Pricing Insights 的具体账户资格、可见字段及其对自有商品范围的限制。
5. Shopify App Store 全市场评论和排名数据的正式接口/再分发许可。
6. Capterra、TrustRadius、Product Hunt 的 API 可用性、配额和商业授权。
7. Chrome Web Store API 是否覆盖目标所需的公开评论历史字段。
8. Apple App Store Connect 与 Google Play Developer API 对自有应用和竞品应用的权限差异。
9. Reddit 数据用于商业产品、客户展示、缓存、再分发和 AI 分析的合同要求。
10. Thomasnet / GlobalSpec 是否提供满足目标字段和商业用途的授权数据产品。
11. 各国政府采购平台的 API、数据许可、个人信息和跨境传输要求。

每项待核实事项应建立 owner、核实日期、证据 URL、结论和下一次复核时间。

---

## 15. 官方参考链接

以下链接作为接入设计的官方起点。平台接口会版本迭代，开发前必须重新核对版本、权限、配额和条款。

### 跨境电商
- Shopify APIs：https://shopify.dev/docs/apps/build/apis
- Shopify Access Scopes：https://shopify.dev/docs/api/usage/access-scopes
- Shopify Storefront API：https://shopify.dev/docs/api/storefront/latest
- Amazon SP-API：https://developer-docs.amazon.com/sp-api/
- Amazon Product Listings Guide：https://developer-docs.amazon.com/sp-api/lang-en_EN/docs/manage-product-listings-guide
- eBay Browse API：https://developer.ebay.com/develop/api/buy/browse_api
- eBay Browse Reference：https://developer.ebay.com/api-docs/buy/browse_api
- eBay Fulfillment API：https://developer.ebay.com/develop/api/sell/fulfillment_api
- Walmart Developer：https://developer.walmart.com/
- Walmart Pricing Insights：https://developer.walmart.com/us-marketplace/docs/get-pricing-insights

### SaaS
- G2 API：https://documentation.g2.com/docs/g2-api
- G2 Market Intelligence：https://documentation.g2.com/docs/market-intelligence
- Capterra：https://www.capterra.com/
- TrustRadius：https://www.trustradius.com/
- Product Hunt：https://www.producthunt.com/
- GitHub REST API：https://docs.github.com/en/rest

### App / 插件
- Chrome Web Store API：https://developer.chrome.com/docs/webstore/api/reference/rest
- App Store Connect API：https://developer.apple.com/documentation/appstoreconnectapi/
- Google Play Reviews API：https://developers.google.com/android-publisher/api-ref/rest/v3/reviews
- Shopify API：https://shopify.dev/docs/api

### 公共信号与 B2B
- Meta Ad Library API：https://www.facebook.com/ads/library/api/
- Google Ads Keyword Planning：https://developers.google.com/google-ads/api/docs/keyword-planning/overview
- Reddit Data API Terms：https://redditinc.com/policies/data-api-terms
- YouTube Data API Search：https://developers.google.com/youtube/v3/docs/search/list
- Thomasnet Supplier Search：https://www.thomasnet.com/suppliers
- GlobalSpec：https://www.globalspec.com/
- Alibaba.com：https://www.alibaba.com/
- Made-in-China：https://www.made-in-china.com/

---

## 16. 最终架构结论

本项目不应从“Shopify 竞品爬虫”直接跳成“所有行业万能爬虫”，而应按以下路径演进：

1. **先标准化现有 Shopify 数据接入**，建立真实可运行的 Connector 规范。
2. **再扩展 Amazon、eBay、Walmart**，以跨平台商品、价格和评价事实验证统一模型。
3. **将 VOC、定价、竞品、证据和机会评估沉淀为通用业务能力**。
4. **用 SaaS 场景验证跨行业抽象**，补充功能、套餐和版本数据模型。
5. **用 App/插件场景验证应用、版本、评分和评论模型**。
6. **最后进入 B2B 工业品**，通过参数字典、技术文档、供应商和 RFQ 模型形成专业化能力。

最终形成：

**多源 Connector → 统一商业事实层 → 行业规则包 → LangChain Tools → LangGraph 工作流 → 机会发现与验证闭环。**

这是在保留现有代码资产的同时，风险最低、可逐步验收、最适合 Cursor / Codex 等 AI 编码工具协同实施的演进路线。
