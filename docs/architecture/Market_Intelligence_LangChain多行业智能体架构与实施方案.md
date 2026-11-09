# Market Intelligence：基于 LangChain / LangGraph 的多行业智能体架构与业务落地方案

> **文档目的**：汇总并结构化回答三个问题：  
> 1. 如何分析现有 Market Intelligence 数据接入架构，并设计 LangChain 智能体系统解决真实业务问题？  
> 2. 在“不要一次性改造全部系统”的原则下，如何规划实施路线？  
> 3. 当前以 Shopify 应用为起点，还能扩展到哪些行业和业务场景？  
>
> **版本**：1.0  
> **整理日期**：2026-11-01  
> **定位**：产品架构 + 技术架构 + 业务场景 + 分阶段实施方案

---

## 1. 核心结论

当前项目不应简单地从一个 Shopify 竞品分析工具，扩展成一个“可以抓取所有网站”的通用爬虫，也不应一开始就建设多个互相独立的行业 Agent。

更合理的方向是：

**以 Shopify 现有能力为第一个可运行的行业应用，逐步沉淀通用数据接入、统一商业事实、证据管理、业务分析服务和 Agent 工作流；再通过行业适配包扩展到其他市场。**

目标架构：

```mermaid
flowchart TB
    A[多行业数据源] --> B[Source Registry 数据源目录]
    B --> C[Connector 接入层]
    C --> D[采集调度与执行]
    D --> E[Raw 原始数据]
    E --> F[清洗 / 标准化 / 去重 / 实体匹配]
    F --> G[Canonical Facts 统一商业事实]
    G --> H[Industry Packs 行业适配包]
    H --> I[确定性业务服务]
    I --> J[LangChain Tools]
    J --> K[LangGraph Agent Workflows]
    K --> L[分析工作台 / 报告 / 告警 / 机会池]
    G --> M[数据质量 / 证据 / 血缘 / 审计]
    K --> M
```

核心设计原则：

1. **数据接入与智能分析分离**：Connector 负责取数，业务服务负责计算，Agent 负责组织任务和解释结果。
2. **先通用、后行业化**：实体、价格、评价、功能、证据、机会等能力尽量复用；行业特有属性放入 Industry Pack。
3. **确定性计算优先**：利润率、趋势、评分、统计值由代码计算，不能让 LLM 凭语言生成数字。
4. **证据驱动**：每个重要结论都能追溯到来源、时间、原始记录和计算过程。
5. **人工审核兜底**：高影响决策、低置信度匹配、供应商资格、价格调整等场景保留人工审批。
6. **渐进式演进**：保留 Shopify 已有功能和代码资产，按阶段扩展，不进行无依据的大规模重写。

---

## 2. 对现有数据接入架构的分析

### 2.1 原架构的价值

现有《Market Intelligence 多行业数据源接入与采集架构设计》已经明确了正确的分层方向：

- Source Registry：登记数据源、权限、许可、配额和健康状态。
- Connector：连接官方 API、授权账户、许可数据服务或合规公开数据。
- Ingestion Runtime：调度、限流、重试、断点续传和失败处理。
- Raw Data：保留原始响应、文件、页面快照及哈希。
- Normalization / Entity Resolution：标准化字段、币种、时间、单位，执行去重和实体匹配。
- Canonical Facts：形成统一实体、价格、评价、功能、市场事件等事实。
- Industry Pack：承载行业字段、指标、分类和规则。
- Business Services：执行可复现的指标、评分和统计计算。
- LangChain / LangGraph：调用受控工具、规划多步骤任务、处理分析和人工审批。
- UI / API：呈现数据源配置、任务、报告、证据和机会。

这套架构最大的意义是：**把“采集什么数据”和“如何根据数据做业务决策”解耦。** 未来增加 Amazon 或 SaaS 时，不必复制一套全新的分析平台。

### 2.2 需要特别坚持的边界

| 组件 | 应负责 | 不应负责 |
|---|---|---|
| Connector | API 调用、授权校验、字段映射、分页和原始记录输出 | 竞品机会评分、商业结论 |
| Ingestion Runtime | 调度、限流、重试、断点、死信队列 | 行业判断 |
| Canonical Facts | 保存标准化后的事实及来源 | 将推断包装成事实 |
| Industry Pack | 行业专属字段、规则和指标 | 复制通用基础设施 |
| Business Services | 利润、趋势、评分、聚合、匹配 | 依赖 LLM 生成关键数值 |
| LangChain Tools | 为 Agent 提供类型明确、权限受控的业务能力 | 任意 SQL、任意 URL 抓取、直接管理长期密钥 |
| LangGraph | 工作流状态、步骤编排、重试、人工审核和恢复 | 替代后端业务系统 |
| 人工审核 | 审核关键证据和高影响动作 | 代替全部自动化步骤 |

### 2.3 数据可信度必须分级

建议所有来源和事实保留数据等级：

| 等级 | 含义 | 示例 |
|---|---|---|
| A：官方 API / 已授权 | 平台官方 API，已取得对应权限 | Shopify 商家授权 Admin API |
| B：公开可访问 | 页面公开展示，但仍需遵守条款、robots、版权及访问限制 | 公开商品详情页 |
| C：第三方许可 | 已签约或订阅的数据供应商 | 市场销量估算数据 |
| D：企业内部 | 用户上传或授权连接的内部数据 | 订单、CRM、广告账户报表 |
| E：推断数据 | 由统计或模型推导，不是来源直接提供的事实 | 竞品销量估算、机会评分 |

每条事实至少保留：`source_id`、`source_type`、`observed_at`、`retrieved_at`、`license_status`、`confidence`、`raw_record_id`。

**不能把竞品销量估算写成真实销量；不能把公开页面可见价格写成成交价格；不能把相似商品自动认定为同一个 SKU。**

---

## 3. LangChain / LangGraph 智能体总体设计

### 3.1 不建议采用“一个 Agent 管所有事情”

不建议让一个通用 Agent 自由浏览网站、抓取数据、计算利润、判断机会、修改数据库。这样的系统难以控制权限、成本、可追溯性和结果稳定性。

建议采用：

- **LangChain**：封装业务工具、结构化输入输出、检索、模型调用。
- **LangGraph**：编排有状态的多步骤工作流，支持条件分支、重试、人工审核、暂停和恢复。
- **普通 Python 服务**：负责确定性计算、数据校验、权限、持久化和业务规则。
- **现有后端与数据库**：继续作为业务事实和系统状态的权威来源。

### 3.2 Agent 角色划分

Agent 不一定要对应独立微服务。初期可以是同一应用中的不同节点或子图。

| Agent / 节点 | 输入 | 核心任务 | 输出 |
|---|---|---|---|
| Orchestrator / Supervisor | 用户目标、租户上下文 | 识别意图、拆解任务、选择工作流 | 结构化任务计划 |
| Research Agent | 品类、竞品、目标市场 | 调用数据检索工具、收集证据 | 研究材料和来源列表 |
| VOC Agent | 评论、评价、社区反馈 | 主题聚类、痛点、需求和情绪分析 | VOC 主题及证据 |
| Product / Feature Agent | 商品或软件信息 | 功能抽取、产品对比、缺口分析 | 功能矩阵 |
| Pricing Agent | 价格、成本、费率、竞品价格 | 调用确定性计算服务、识别价格变化 | 价格分析和利润测算 |
| Opportunity Agent | 市场事实、VOC、竞争情况 | 按规则评估需求、竞争、可行性 | 机会评分及解释 |
| Evidence / QA Agent | 所有分析结果 | 检查证据完整性、冲突和置信度 | 质量报告 |
| Report Agent | 已审核分析结果 | 生成面向业务人员的报告和行动建议 | 报告、任务清单 |
| Human Review Node | 低置信度或高影响动作 | 等待人工确认、修正或驳回 | 审批结果 |

**建议先实现一个 Supervisor + 3 个业务子流程（Research、Analysis、Report），不要在第一期就拆成十几个独立 Agent。**

### 3.3 Agent 工具设计

Agent 只能调用后端明确暴露的工具。工具名称应体现业务动作，而不是底层数据库表。

建议工具：

```text
search_competitors(market, category, keywords)
get_product_profile(entity_id)
get_price_history(entity_id, date_range)
get_review_evidence(entity_id, filters)
cluster_voc(entity_ids, date_range)
compare_features(entity_ids)
calculate_unit_economics(product_id, cost_inputs)
calculate_opportunity_score(opportunity_inputs)
get_source_evidence(fact_ids)
create_research_job(scope, objective)
request_human_review(review_payload)
generate_market_report(report_scope)
```

工具的基本要求：

- 使用 Pydantic 定义输入和输出。
- 每个工具都执行租户权限检查。
- 对数据范围、日期范围、结果数量设置上限。
- 返回数据引用和证据 ID，而不是只返回一段自然语言。
- 对写操作使用幂等键、审计日志和审批策略。
- Agent 不接触平台 API 密钥，不直接执行任意 SQL。

### 3.4 LangGraph 工作流示意

```mermaid
flowchart TD
    A[用户提出业务目标] --> B[意图识别与任务拆解]
    B --> C[检查数据源权限与覆盖率]
    C --> D{数据是否足够}
    D -- 否 --> E[创建采集任务 / 标记数据缺口]
    E --> F[采集与标准化]
    D -- 是 --> G[Research 研究]
    F --> G
    G --> H[VOC / 功能 / 价格分析]
    H --> I[确定性指标与机会评分]
    I --> J[证据与质量检查]
    J --> K{是否需要人工审核}
    K -- 是 --> L[人工审核 / 修正]
    K -- 否 --> M[生成报告与行动建议]
    L --> M
    M --> N[保存机会 / 创建任务 / 告警]
```

工作流应保存状态，例如：

```python
class MarketResearchState(TypedDict):
    tenant_id: str
    user_goal: str
    industry: str
    market_scope: dict
    entity_ids: list[str]
    source_coverage: dict
    evidence_ids: list[str]
    analysis_results: dict
    opportunity_candidates: list[dict]
    quality_issues: list[dict]
    approval_status: str
    report_id: str | None
```

`tenant_id` 应由认证与后端上下文注入，不允许模型自行决定租户身份。

---

## 4. 让 Agent 解决真实业务问题：从功能到闭环

Agent 的价值不在于“会聊天”，而在于把原来需要人工跨平台查找、整理、比较和判断的工作，变成可追溯、可执行的业务流程。

### 4.1 Shopify 跨境电商：选品机会发现

**业务问题**：运营人员不知道某个细分品类是否值得进入，也难以同时分析竞品价格、评论痛点、广告和需求趋势。

工作流：

1. 用户输入目标市场、品类、预算和毛利要求。
2. Research Agent 获取 Shopify 竞品、公开商品信息、关键词和广告信号。
3. VOC Agent 对评论和公开反馈进行主题聚类。
4. Product Agent 对比产品卖点、规格和功能差异。
5. Pricing Service 计算售价区间、成本、平台费用、物流和毛利。
6. Opportunity Service 按需求、竞争强度、利润空间、差异化和证据质量评分。
7. Evidence Agent 检查每项结论的来源和样本量。
8. 输出机会列表、风险、证据、验证实验和人工审核项。

输出示例：

- 机会名称和目标客群。
- 用户痛点及原始评论证据。
- 竞品价格区间和产品差异。
- 预计售价、成本假设和毛利敏感性。
- 需求信号、竞争风险和数据缺口。
- 下一步验证任务：访谈、广告测试、落地页测试或小批量采购。

### 4.2 Shopify：竞品监控与价格预警

**业务问题**：竞品频繁调整价格、产品、促销和页面信息，运营人员无法持续人工监控。

工作流：

1. 按监控清单定期执行数据采集。
2. 对比本次与上次快照，识别价格、商品、促销、库存展示和内容变化。
3. 过滤无意义页面变化。
4. 结合自身成本与定价规则，计算潜在影响。
5. 生成变化摘要和告警。
6. 对涉及自身价格调整的动作，先给出建议并要求审批，不自动改价。

输出：变化事件、变化前后证据、影响分析、建议动作和处理状态。

### 4.3 Shopify：VOC 驱动产品改进

**业务问题**：评论很多，但团队不知道哪些问题最值得优先解决。

工作流：

1. 汇总授权来源或合规获取的评论和客服反馈。
2. 去重、语言识别、主题聚类。
3. 抽取问题、期望功能、使用场景和情绪。
4. 统计频率、严重程度、近期增长和样本覆盖。
5. 关联产品功能和竞品解决方案。
6. 输出产品改进 Backlog，并附原始证据。

输出：痛点排名、典型原话、受影响用户群、竞品解决方式、建议优先级。

### 4.4 Shopify：广告与市场信号分析

**业务问题**：团队不知道哪些细分需求正在升温，广告创意和产品卖点应如何调整。

工作流：

1. 获取已授权广告账户数据和许可范围内的公开广告信号。
2. 归纳广告主题、创意角度、产品卖点和落地页主张。
3. 结合关键词趋势、站内表现和 VOC 证据。
4. 找出高频卖点、内容空白和潜在细分市场。
5. 生成创意测试建议和实验计划。

不能把广告数量直接等同于销量，也不能仅凭广告持续时间断言广告盈利。

### 4.5 B2B：供应商与 RFQ 匹配

**业务问题**：采购人员收到需求后，需要从大量供应商目录和技术文档中筛选符合规格、认证、MOQ 和交期的候选供应商。

工作流：

1. 解析 RFQ 的产品类别、参数、单位、认证、数量和交期。
2. 发现供应商并采集目录、技术文档和资质信息。
3. 将单位和参数标准化。
4. 先用确定性规则筛选硬性条件，再由 Agent 总结适配差异。
5. 比较报价、MOQ、交期、认证和技术风险。
6. 对关键参数和供应商资质进行人工复核。
7. 输出候选供应商短名单和询价任务。

### 4.6 SaaS：产品竞争与功能机会

**业务问题**：产品团队不知道竞品功能、套餐和用户差评中，哪些差距值得开发。

工作流：

1. 识别 SaaS 品类、目标用户和竞品。
2. 收集产品页面、套餐、功能、更新日志和许可范围内的评论。
3. 构建功能矩阵和套餐对比。
4. 对评论进行痛点聚类，提取迁移原因和未满足需求。
5. 结合竞品覆盖、用户证据、开发复杂度和付费意愿线索评估机会。
6. 输出产品路线图建议和待验证假设。

---

## 5. Shopify 之外的行业与场景扩展

建议按业务模型相似度和数据可得性逐步扩展，而不是同时接入所有平台。

### 5.1 优先级总览

| 优先级 | 行业场景 | 典型用户 | 核心业务问题 | 与 Shopify 能力复用程度 |
|---|---|---|---|---|
| P1 | 跨境电商多平台：Amazon、eBay、Walmart | 品牌商、卖家、选品团队 | 跨平台竞品、价格、评价、需求和利润分析 | 很高 |
| P2 | SaaS 产品竞争情报 | SaaS 创业团队、产品经理、投资研究 | 功能差距、套餐对比、用户痛点、替代品分析 | 高 |
| P3 | App / 插件市场情报 | App 开发者、插件团队、增长团队 | 评分评论、版本变化、功能需求和市场机会 | 高 |
| P4 | B2B 工业品市场情报 | 制造商、分销商、采购和销售团队 | 供应商发现、参数匹配、RFQ 和报价比较 | 中等，需扩展领域模型 |

### 5.2 P1：跨境电商多平台

目标平台：

- Shopify
- Amazon
- eBay
- Walmart Marketplace

可以复用的能力：

- 商品实体和跨平台匹配。
- 价格快照与价格趋势。
- 评论与 VOC 分析。
- 品牌和竞品关系。
- 关键词、广告和需求信号。
- 利润计算与机会评分。
- 证据追溯和报告。

需要补充的平台差异：

- Marketplace、站点、币种、配送和类目体系。
- 平台商品 ID、变体、卖家和 Listing 模型。
- 自有卖家授权数据与公开竞品观察数据的边界。
- 平台特有的排名、价格、广告和库存字段。

重要限制：

- Amazon SP-API 不能被当作任意竞争对手真实订单和销量查询接口。
- eBay 卖家履约 API 的订单范围是授权卖家的订单，不是全站交易数据库。
- Walmart Pricing Insights 的适用对象和字段范围应按账户权限核实，不能直接推断为全站竞品价格库。
- 公开在售数量、排名或评论变化不能直接等同于销量。

### 5.3 P2：SaaS 产品竞争情报

数据来源方向：

- G2、Capterra、TrustRadius 等评价和目录平台（先核实 API、商业授权和再分发范围）。
- Product Hunt。
- GitHub REST API。
- SaaS 官方产品页、价格页、功能页、Changelog。
- 合规可用的社区与用户反馈数据。

新增核心实体：

```text
software_product
software_vendor
software_category
feature
feature_support
pricing_plan
pricing_metric
release_event
integration
review
customer_segment
migration_reason
```

典型产品能力：

1. SaaS 产品和竞品发现。
2. 套餐和价格模型对比。
3. 功能矩阵自动生成。
4. 用户评论主题和痛点分析。
5. Changelog 变化监控。
6. 替代品和迁移原因分析。
7. 产品机会优先级评估。

### 5.4 P3：App / 插件市场情报

目标市场：

- Chrome Web Store。
- Apple App Store。
- Google Play。
- Shopify App Store。

新增核心实体：

```text
app
app_publisher
app_category
app_version
app_rating_snapshot
app_review
app_feature
app_price
app_release_event
```

典型产品能力：

1. 应用类别和竞品监控。
2. 评分、评论和版本趋势。
3. 用户功能请求和质量问题识别。
4. 竞品功能覆盖对比。
5. 定价和订阅策略比较。
6. 插件机会和优先级评估。

重要限制：

- Apple App Store Connect API 的客户评论能力主要面向开发者自己的应用。
- Google Play Developer API 的评论访问主要面向开发者自己的应用。
- Chrome Web Store API 的字段和全市场评论覆盖范围需要按实际接口核实。
- Shopify API 不等于 Shopify App Store 全市场评论 API。
- 竞品评论历史和排名数据可能需要合规公开观察或第三方许可数据。

### 5.5 P4：B2B 工业品市场情报

目标数据源方向：

- Thomasnet。
- GlobalSpec。
- Alibaba.com。
- Made-in-China。
- 制造商官网、产品目录和技术文档。
- 政府采购、招标和企业 RFQ 数据源。

新增核心实体：

```text
manufacturer
supplier
industrial_product
product_model
technical_parameter
technical_document
certification
rfq
quotation
minimum_order_quantity
lead_time
supplier_capability
```

典型产品能力：

1. 供应商和制造商发现。
2. 产品目录与技术参数抽取。
3. 参数、单位和认证标准化。
4. RFQ 与供应商能力匹配。
5. MOQ、交期和报价比较。
6. 供应商风险和证据审核。
7. 采购机会和销售线索发现。

该领域与电商的差异较大，必须增加技术参数字典、单位换算、认证体系、供应商资质和 RFQ 工作流，不应仅复用商品价格和评论模型。

---

## 6. 通用数据模型与行业适配

### 6.1 通用层

建议优先沉淀以下通用模型：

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
evidence
data_quality_issue
opportunity
opportunity_evidence
```

### 6.2 行业扩展层

行业专有模型不应强行塞进通用表：

- 电商：`marketplace_listing`、`product_variant`、`seller_offer`、`shipping_offer`。
- SaaS：`pricing_plan`、`pricing_metric`、`feature_support`、`integration`。
- App：`app_version`、`rating_snapshot`、`subscription_offer`。
- B2B：`technical_parameter`、`certification`、`supplier_capability`、`rfq`、`quotation`。

### 6.3 证据模型

任何 Agent 的关键结论都应能关联证据：

```text
Evidence
- evidence_id
- tenant_id
- source_id
- source_record_id
- entity_id
- fact_type
- observed_at
- retrieved_at
- source_url
- excerpt_or_snapshot_ref
- license_status
- confidence
- verification_status
```

Agent 输出中应包含 `evidence_ids`，而不是只生成不可核验的自然语言结论。

---

## 7. “不要一次性改造全部系统”的实施路线

这是整个项目最重要的交付策略。**先证明现有 Shopify 系统可复用，再扩展连接器和行业模型；不要以多行业为理由重写现有系统。**

### Phase 0：现状审计与基线冻结

**目标**：明确现有 Shopify 项目真实具备什么能力，避免重复开发。

工作：

1. 梳理现有目录、模块、数据库表和 API。
2. 盘点 Shopify 数据采集流程、授权、定时任务和错误处理。
3. 盘点现有竞品、价格、评价、VOC、功能差距和机会评分功能。
4. 将现有能力映射到目标分层。
5. 记录缺失、重复、技术债和风险。
6. 建立关键流程的回归测试基线。

交付物：

- `CURRENT_STATE_AUDIT.md`
- `CONNECTOR_MAPPING.md`
- `CANONICAL_SCHEMA_MAPPING.md`
- `FEATURE_REGRESSION_CHECKLIST.md`
- `PHASE1_IMPLEMENTATION_PLAN.md`

验收标准：

- 每个现有功能都能定位到代码模块和数据表。
- 明确哪些功能必须保留。
- 没有在审计阶段进行破坏性重构。

### Phase 1：标准化 Shopify Connector

**目标**：把现有 Shopify 接入改造成后续平台可复用的参考实现。

工作：

1. 定义统一 Connector 接口。
2. 将商家授权数据与公开竞品观察数据分开。
3. 统一分页、限流、重试、日志和错误分类。
4. 增加原始记录和采集运行记录。
5. 为关键字段增加来源、采集时间和授权信息。
6. 维持现有 Shopify 页面和业务功能不变。

交付物：

- Connector 基类与 Shopify Connector。
- Source Registry 最小实现。
- Ingestion Job / Run / Checkpoint 最小实现。
- Shopify 数据映射文档。
- 自动化测试。

验收标准：

- 旧有 Shopify 核心流程通过回归测试。
- 同一任务重复执行不会产生重复事实。
- 采集失败可以定位、重试和恢复。
- 授权数据和公开观察数据可以区分。

### Phase 2：统一事实层与证据体系

**目标**：让现有 Shopify 分析建立在统一、可追溯的数据结构上。

工作：

1. 盘点现有 Product、Competitor、Price、Review 等表。
2. 优先复用现有表，必要时增量迁移。
3. 建立统一实体 ID 和外部 ID 映射。
4. 增加 Evidence 和数据质量记录。
5. 为价格、评论和功能事实增加时间与来源字段。
6. 对估算数据增加方法、置信度和等级。

验收标准：

- 重要分析结论可以回溯到原始来源。
- 事实与推断有明确区分。
- 旧页面和 API 不因数据模型调整而失效。

### Phase 3：LangChain Tools + LangGraph 工作流

**目标**：让 Agent 使用真实业务工具完成端到端任务。

先实现三个工作流：

1. 竞品研究与监控。
2. VOC 痛点分析。
3. 选品机会评估与报告。

实施顺序：

1. 先把已有后端业务能力封装为工具。
2. 为每个工具定义 Pydantic schema 和权限检查。
3. 用 LangGraph 编排固定流程。
4. 加入证据校验和人工审核节点。
5. 将 Agent 输出保存为结构化结果。
6. 建立工作流运行日志、成本和成功率监控。

验收标准：

- Agent 可以完成明确的业务任务，而不是只聊天。
- 关键数值来自业务服务。
- 每项重要结论包含证据或明确标记为假设。
- 工作流失败可恢复，人工审批可暂停和继续。

### Phase 4：接入 Amazon / eBay / Walmart

**目标**：验证统一商品、价格和评价模型的跨平台适用性。

建议一次只接一个平台：

1. 先接 Amazon 目录与授权卖家数据中实际可用的字段。
2. 再接 eBay Browse 商品搜索。
3. 再评估 Walmart Marketplace API 与 Pricing Insights。
4. 每个平台单独完成权限、配额、商业用途和字段核验。
5. 通过适配器映射到统一事实层。

验收标准：

- 不同平台的商品可统一检索和对比。
- 保留平台原始 ID 和站点信息。
- 竞品估算数据不混入真实订单事实。
- 数据缺失不会被 Agent 编造填补。

### Phase 5：扩展 SaaS Intelligence

**目标**：验证平台从“商品市场”扩展到“软件产品市场”的能力。

新增：

- SaaS 产品、供应商、功能、套餐和更新日志模型。
- 功能矩阵。
- 评论与用户痛点分析。
- SaaS 产品机会工作流。

先选一个明确的软件细分品类做 MVP，不要同时覆盖所有 SaaS 品类。

### Phase 6：扩展 App / 插件 Intelligence

**目标**：复用 SaaS 功能和 VOC 能力，增加 App 版本、评分和评论趋势。

新增：

- App / Publisher / Version / Rating Snapshot。
- 版本更新监控。
- 评论趋势和功能请求分析。
- 插件市场机会评估。

### Phase 7：进入 B2B 工业品

**目标**：构建技术参数和采购匹配能力。

新增：

- 参数字典和单位换算。
- 认证和技术文档解析。
- Supplier / Manufacturer。
- RFQ / Quotation。
- 供应商适配和风险审核工作流。

B2B 应作为独立行业包建设，不要为了追求统一而把复杂参数模型压缩成通用商品属性。

---

## 8. 建议的产品路线图与商业化路径

| 阶段 | 产品形态 | 主要付费价值 | 建议客户 |
|---|---|---|---|
| Shopify MVP | Shopify 竞品情报与机会分析 | 节省研究时间、发现机会、监控竞品 | Shopify 商家、品牌运营团队 |
| 多平台电商 | 跨平台 Market Intelligence | 统一看竞品、价格、评价和市场变化 | 跨境品牌、卖家、选品团队 |
| SaaS Intelligence | SaaS 竞争与产品情报 | 功能差距、用户痛点、产品路线图 | SaaS 创业公司、产品团队 |
| App Intelligence | App / 插件市场情报 | 版本、评分、评论和功能机会 | App 开发商、插件团队 |
| B2B Intelligence | 供应商与采购情报 | 供应商发现、RFQ 匹配、报价对比 | 制造商、采购商、分销商 |

建议先把 Shopify MVP 做到稳定、可收费、可持续使用，再以相邻市场扩张。每个新行业都应先找到一个愿意付费的高频业务问题，而不是仅以“能接入多少数据源”衡量产品价值。

---

## 9. 技术实现建议

### 9.1 推荐的初期部署形态

优先采用模块化单体 + 独立 Worker，而不是一开始就微服务化：

```text
backend/
  api/
  auth/
  domain/
  repositories/
  services/
  connectors/
    base.py
    shopify/
    amazon/
    ebay/
    walmart/
  ingestion/
  canonical/
  industry_packs/
    ecommerce/
    saas/
    app/
    b2b/
  agent_tools/
  workflows/
    ecommerce_research/
    voc_analysis/
    opportunity_assessment/
  evidence/
  reporting/
  tests/

worker/
  scheduled_jobs/
  ingestion_jobs/
  workflow_jobs/

docs/
  architecture/
  data_sources/
  implementation/
```

可选基础设施：

- FastAPI：API 层。
- PostgreSQL：业务数据、任务状态和事实数据。
- 对象存储：原始响应、文件和快照。
- Redis：需要时用于队列、缓存或限流。
- Worker：执行采集和长任务。
- LangChain：工具封装。
- LangGraph：有状态工作流。
- Secret Manager / Vault：生产凭证管理。

### 9.2 数据库演进原则

- 不要求一次性创建所有规划表。
- 先审计并复用现有 Shopify 表。
- 新表以兼容现有业务为前提，采用增量迁移。
- 对大体量原始响应使用对象存储，数据库保存引用、哈希和元数据。
- 统一保存时间、币种、单位、来源和租户字段。
- 对租户数据执行强制隔离。

### 9.3 安全和合规

新增数据源前必须核验：

1. 官方 API、授权主体和权限范围。
2. 商业用途是否允许。
3. 客户展示、导出和再分发是否允许。
4. 数据保留、删除和更正要求。
5. 个人信息与跨境传输要求。
6. API 配额、成本和服务可用性。
7. 数据供应商合同限制。

API Token、OAuth Refresh Token 和 Client Secret 不得明文写入普通业务表或日志。未经明确许可，不得将受限原始内容用于模型训练、跨租户共享或对外转售。

---

## 10. 用 Cursor / Codex 实施时的约束

不要直接让编码 Agent “按新架构重写整个项目”。建议分成审计、设计、单点实现、回归验证四个阶段。

### 10.1 第一条指令：只读审计

```text
请先完整阅读当前项目，不要修改任何代码或数据库。

目标：将现有 Shopify 竞品分析项目映射到
《Market Intelligence 多行业数据源接入与采集架构设计》。

请完成：
1. 梳理目录结构、技术栈、入口、模块和主要依赖。
2. 梳理 Shopify OAuth、API 调用、数据采集、定时任务和错误处理。
3. 梳理 Product、Competitor、Price、Review、VOC、Feature、Opportunity 等数据模型。
4. 梳理现有页面、API 和用户实际工作流。
5. 将现有模块映射到 Source Registry、Connector、Ingestion、
   Canonical Facts、Industry Pack、Business Services、Agent Tools、
   LangGraph Workflows。
6. 标记可以复用、需要适配、确实缺失和存在风险的部分。
7. 找出重复实现和可能影响现有功能的重构风险。

输出：
- CURRENT_STATE_AUDIT.md
- CONNECTOR_MAPPING.md
- CANONICAL_SCHEMA_MAPPING.md
- FEATURE_REGRESSION_CHECKLIST.md
- PHASE1_IMPLEMENTATION_PLAN.md

要求：
- 不修改代码。
- 不创建新数据库表。
- 不假设不存在的 API 或数据字段。
- 每个判断尽量引用真实文件路径、类名、函数名和表名。
- 不要为了匹配目标架构而强行重写现有模块。
```

### 10.2 后续每个任务的实施模板

```text
本次只实施一个明确的小任务：<任务名称>

实施前：
1. 阅读现有相关代码和测试。
2. 说明计划修改的文件及原因。
3. 说明对现有 Shopify 功能的影响。
4. 列出需要新增或修改的数据结构。

实施要求：
1. 最小改动，优先复用现有代码。
2. 保持 API 和页面兼容，除非任务明确要求变更。
3. 不虚构平台 API、字段和权限。
4. 凭证不得写入代码、普通数据表或日志。
5. 增加单元测试和必要的集成测试。
6. 不顺手重构无关模块。

完成后：
1. 运行相关测试。
2. 汇报修改文件和关键实现。
3. 汇报测试结果。
4. 列出未完成项、风险和下一步。
```

---

## 11. 关键指标：如何判断 Agent 真正创造了业务价值

不要只统计 Agent 调用了多少次模型或生成了多少份报告。建议按业务结果衡量：

| 维度 | 指标 | 目标含义 |
|---|---|---|
| 效率 | 完成一次竞品研究所需时间 | 是否减少人工研究时间 |
| 数据质量 | 事实来源覆盖率、证据完整率 | 结论是否可验证 |
| 稳定性 | Connector 成功率、任务恢复率 | 数据是否持续可用 |
| 分析质量 | 人工审核通过率、误报率 | Agent 结果是否可信 |
| 商业价值 | 被采纳的机会数、实验转化率 | 是否影响实际决策 |
| 产品使用 | 周活跃团队、重复使用率 | 是否形成日常工作流 |
| 成本 | 每个完成任务的模型与数据成本 | 是否具备可持续毛利 |

建议先建立基线，再设定目标值；没有现有基线时，不要随意承诺准确率或 ROI 数字。

---

## 12. 主要风险与控制措施

| 风险 | 可能后果 | 控制措施 |
|---|---|---|
| 过早多 Agent 化 | 系统复杂、调试困难、成本上升 | 先固定工作流，再按瓶颈拆分 |
| 过早微服务化 | 运维和部署成本高 | 模块化单体 + Worker 起步 |
| 数据源权限误判 | API 不可用或违反条款 | Source Registry + 上线前授权核验 |
| 估算值冒充事实 | 商业决策失真 | 事实等级、方法、置信度和证据 |
| 跨平台实体错误匹配 | 价格和评论分析错误 | 匹配置信度、人工复核 |
| LLM 计算关键指标 | 数值不稳定 | 确定性服务计算 |
| Agent 越权操作 | 数据泄露或误操作 | 后端权限校验、只读默认、人工审批 |
| 一次性重构 | 现有 Shopify 功能回归 | 分阶段迁移、自动化回归测试 |
| 供应商/评论数据许可不清 | 商业化和再分发风险 | 记录合同、用途和保留策略 |

---

## 13. 最终建议：从一个可收费的 Shopify 闭环开始

第一阶段不要追求“多行业平台”这个宏大目标。建议把产品收敛到三个可衡量的 Shopify 业务闭环：

1. **竞品监控**：持续发现竞品变化，生成有证据的告警。
2. **VOC 分析**：从评论中识别真实痛点，输出可执行产品改进建议。
3. **选品机会评估**：把竞品、价格、需求、用户痛点和成本假设整合成机会报告。

当这三个闭环稳定后：

- 先扩展 Amazon、eBay、Walmart，验证跨平台商品与价格模型。
- 再扩展 SaaS，验证功能、套餐、评论和版本模型。
- 再扩展 App / 插件，验证评分、版本和评论趋势。
- 最后扩展 B2B 工业品，建设参数、认证、供应商和 RFQ 专业模型。

**最终产品不是一个“万能爬虫”或“聊天机器人”，而是一个以可信商业数据为基础、以业务工作流为核心、以 Agent 为任务执行与分析界面的 Market Intelligence 平台。**

建议当前立刻启动的工作只有一项：对现有 Shopify 代码库进行只读审计，形成真实的现状映射和 Phase 1 改造计划。在审计结果出来之前，不应直接重构数据库、替换现有采集系统或大规模引入多 Agent 架构。
