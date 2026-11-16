# Phase 5–8 平台 Connector 实施记录（竞品雷达 V2.0）

> 实施范围：`竞品雷达 V2.0 实施方案` §7 多平台接入 + §11 Phase 5–8
> 实施日期：2026-11-03（基础）/ 2026-11-04（Phase 5 增强 + Phase 6–8 骨架）｜ 测试：**150/150 通过**
> 接入顺序：**Shopify → Amazon → eBay → Walmart**（与方案一致，Shopify 在线、其余离线快照优先）

---

## 一、设计

统一 `Connector` 抽象（[base.py](file:///e:/项目/竞品雷达/llmlocal/app/crawler/connectors/base.py)），每个平台只实现三件事：

1. `detect(url)` —— 平台识别；
2. `item_to_normalized(item)` —— 平台字段 → 与 `processors.normalize` 同构的商品 dict；
3. `sync(session, store)` —— 复用 `upsert_product` 统一落库。

因此所有平台自动获得：商品幂等 upsert、价格事件、快照写放大治理、竞品变化事件、评论数快照、竞品 `platform/product_count` 回填。**没有为任何平台复制一套写入逻辑。**

合规与降级：
- Shopify 保持既有 `products.json` 在线采集（零凭证、行为不变）；
- Amazon / eBay / Walmart **不做未授权 HTML 抓取**，优先官方 API（凭证位已预留），无凭证时读取离线快照 `CONNECTOR_FEED_DIR/<platform>/<domain>.json`；
- 没开开关 / 没快照 / 没凭证时返回结构化原因，不抛异常、不写库。

## 二、连接器矩阵

| 平台 | 模块 | 在线通道 | 凭证（状态检测） | 离线降级 | 默认开关 |
|---|---|---|---|---|---|
| Shopify | `shopify_connector.py` | products.json 全店 + Playwright 评论（委托既有 `crawl_shopify_store`） | 不需要 | — | **开** |
| Amazon | `amazon_connector.py` | **PA-API v5 SearchItems（SigV4，已接）** | `AMAZON_PAAPI_ACCESS_KEY/SECRET_KEY`、`AMAZON_PARTNER_TAG` | JSON 快照（ASIN / price / list_price / brand / images） | 关 |
| eBay | `ebay_connector.py` | **Browse API（OAuth client_credentials，已接）** | `EBAY_CLIENT_ID/SECRET` | JSON 快照（itemId / price{value,currency} / was_price / seller） | 关 |
| Walmart | `walmart_connector.py` | **Affiliate API（token + search，已接）** | `WALMART_CONSUMER_ID/PRIVATE_KEY` | JSON 快照（item_id / salePrice / msrp / brand） | 关 |

状态取值：`live`（在线可用）/ `offline`（走快照）/ `needs_credentials`（缺凭证且无快照）/ `feed_missing`（有凭证但无快照）/ `disabled`（开关关闭）。

### 在线通道细节

- **Amazon PA-API v5**：`POST https://{AMAZON_PAAPI_HOST}/paapi5/searchitems`，AWS SigV4（`service=ProductAdvertisingAPI`，默认 `us-east-1`）；检索词取自店铺 URL（`k` / `keywords` / `/stores/<name>` / 路径尾段）；签名与实际发送载荷逐字节一致（`raw_body`），凭证缺失或请求失败自动回落快照。
- **eBay Browse API**：`POST /identity/v1/oauth2/token`（client_credentials）→ `GET /buy/browse/v1/item_summary/search`；检索词取自 `_nkw` / `q` / `/str/<seller>`；`X-EBAY-C-MARKETPLACE-ID` 由 `EBAY_MARKETPLACE_ID` 控制；失败回落快照。
- **Walmart Affiliate API**：`POST /api-proxy/service/affil/product/v2/token`（Basic `consumer_id:private_key`，token 缓存至过期前 60s）→ `GET /api-proxy/service/affil/product/v2/search`（`WM_SEC.ACCESS_TOKEN`、`query`、`numItems`）；检索词取自 `q` / `query` / `keyword` / 路径 slug；失败或空结果回落快照。
- 三者在线结果统一经 `item_to_normalized` / PA-API 映射进入同一落库链路。

### 凭证录入（管理面板）

- P02「竞品」页连接器表格的 Amazon / eBay / Walmart 行新增「配置」按钮：弹窗内录入开关与凭证，保存走既有 `POST /api/p07/platform/env`；
- 写入白名单已扩展 `CONNECTOR_AMAZON_ENABLED` / `CONNECTOR_EBAY_ENABLED` / `CONNECTOR_WALMART_ENABLED` / `AMAZON_PAAPI_*` / `EBAY_CLIENT_ID|SECRET|MARKETPLACE_ID` / `WALMART_CONSUMER_ID|PRIVATE_KEY`；
- 保存后调用 `reload_config()` 热加载，连接器状态即时从 `disabled/needs_credentials` 变为 `live`，无需重启；
- 表单只返回掩码（`••••` + 末 4 位），留空表示不修改；换行注入、超长值仍被拒绝。

## 三、API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/connectors?store_url=` | 四个连接器状态（含配置开关、凭证、快照可用性、原因） |
| GET | `/api/connectors/detect?url=` | 按网址识别平台（Shopify 兜底 HTTP 探测） |
| POST | `/api/connectors/{platform}/sync` | `{store_id, max_products}`：执行同步并返回 upserted/failed/active_products |
| POST | `/api/connectors/{platform}/sync-all` | `{max_products}`：同步该平台全部店铺（管理面板按钮，单店失败不影响其它店铺） |
| GET | `/api/connectors/quality?stale_hours=48` | 按平台的数据质量：缺失价格/标题/关联键、最近采集、陈旧标记、质量分 |
| GET | `/api/products/cross-platform?min_platforms=2&limit=200&category=` | 跨平台同款商品分组、平台中位价、价差 |

### Phase 5 增强（2026-11-04）

- **商品跨平台关联**：`Product` 新增 `platform` / `cross_platform_key`（旧库自动补列）；采集落库时按 `platform` 与标题归一化键回填（`canonical_key`：小写、去停用词、前 6 词）。只读分组接口按 key 聚合，返回各平台中位价、价差与商品明细；商品页新增「跨平台关联」抽屉。
- **Walmart 在线**：Affiliate API 已接入（见上），凭证齐备且 URL 含检索词时走在线，否则离线快照；P02 新增 Walmart 凭证配置项。
- **数据质量监控**：新增只读 `data_quality` 服务与 `/api/connectors/quality`，P02 新增「数据质量」抽屉。
- 新增测试 `tests/test_phase5_cross_platform.py`（11 用例）：key 归一化、跨平台分组/价差、`min_platforms` 过滤、缺失字段与陈旧平台统计、Walmart URL 解析/在线路径/异常降级。

既有 `/api/competitors/{id}/crawl`、`/price-sync`、调度任务仍走 Shopify 直通，不受影响。

## 三-A、管理面板与平台级调度

- **管理面板**（`static/app.js` P02「竞品」页底部）：四平台状态（live/offline/needs_credentials/feed_missing/disabled）、采集频率、在线通道、凭证、说明，以及「同步全部店铺」按钮（关闭的平台禁用）。
- **平台级调度**（`app/services/scheduler.py` + `app/services/connector_sync.py`）：
  - 每个平台一个独立 APScheduler job：`crawl_stores_shopify` / `_amazon` / `_ebay` / `_walmart`；
  - 频率：`CRAWL_SCHEDULE_<PLATFORM>_MINUTES`，未设置时回落 `CRAWL_SCHEDULE_MINUTES`；`<=0` 不排程；连接器关闭时不排程；
  - 店铺归属：`competitor.platform` 为 amazon/ebay/walmart 归对应平台，其余（shopify / woocommerce / 空 / manual）沿用 Shopify 兼容路径；
  - `job_crawl_all_stores` 保留为 CLI 入口，内部按平台计划逐个执行。

## 四、离线快照格式

```json
// data/connector_feeds/amazon/<domain>.json
{"products": [
  {"asin": "B0A1", "title": "Laser Engraver", "price": 299, "list_price": 379,
   "brand": "Acme", "category": "Laser Engravers", "images": ["https://img/a1.jpg"]}
]}
```

- eBay：`{"items": [{ "itemId": "...", "price": {"value": 89.99, "currency": "USD"}, "was_price": 129.99, ... }]}`
- Walmart：直接数组 `[{ "item_id": "W1", "name": "...", "salePrice": "129.00", "msrp": "199.00", ... }]`
- 文件名支持 `<domain>.json`（含点域名）与下划线写法，兜底 `products.json`。

## 五、验收

- `tests/test_phase5_connectors.py`（9 用例）：
  1. 注册表顺序严格为 shopify → amazon → ebay → walmart；
  2. URL 识别三平台正确；
  3. 状态机覆盖 disabled / needs_credentials / offline；
  4. Amazon 快照：价格/划线价/品牌/类目/URL 归一化，缺价格条目跳过（failed=0）；
  5. eBay：`price` 为 `{value,currency}` 时正确取价与币种；
  6. Walmart：`salePrice` 字符串 + `msrp` 正确解析；
  7. 关闭状态 sync 返回 `connector_disabled` 且零写入；
  8. 开启但无快照返回 `no_data` + 快照路径提示；
  9. Shopify Connector 正确委托既有 `crawl_shopify_store`（参数透传）；
  10. eBay Browse API 在线路径（OAuth → search → 价格/卖家/类目归一化）；
  11. eBay API 异常自动回落快照；
  12. Amazon PA-API 签名头格式 + 在线路径映射（价格/划线价/品牌/类目）；
  13. Amazon 凭证缺失时走快照。
- `tests/test_phase5_connectors_schedule.py`（14 用例）：店铺平台归类（含 Shopify 兼容兜底）、采集计划受开关/间隔控制、全关时无排程、平台批量同步聚合、单店失败隔离、sync-all 路由回归（不再 500）、`/api/connectors` 返回 `crawl_interval_minutes`、采集 UA 默认/覆盖/客户端生效、无数据时 hint 透传、凭证就绪后 Amazon 状态转 `live`。
- `tests/test_phase0_security.py` 新增 2 用例：连接器凭证在白名单内可写入 `.env`、环境表单包含连接器键。
- 浏览器实测：P02「竞品」页数据源连接器面板显示 4 行，Shopify=live/1440 分钟且按钮可用，其余三平台 disabled 且按钮禁用，控制台无报错。
- Shopify 全量同步实测：3 家店铺 / 2804 个商品 / 0 失败。踩坑：冒充 Chrome 的 UA 会被 Shopify 返回 `429 local_rate_limited`，改为如实标识 `CompetitorRadar/1.0` 后恢复；默认 UA 与 `.env.example` 已同步修正，并新增 4 个单测覆盖。
- 真实服务实测：`GET /api/connectors` 返回 4 个平台状态；`/api/connectors/detect?url=https://www.ebay.com/itm/123` 返回 `ebay`。

## 六、边界

- Amazon / eBay / Walmart 在线通道已接入但**未用真实凭证做联网验收**（单测以 HTTP 打桩覆盖签名、检索与降级）；真实密钥仍待录入（页面：竞品 → 数据源连接器 → 配置）；
- 离线快照不包含评论与广告数据，评论闭环仍只从 Shopify/Extension 进入；
- 管理面板目前只提供「同步全部店铺」，未提供单店选择/编辑连接器配置（配置仍走 `.env`）；
- 调度为固定间隔（APScheduler IntervalTrigger），不支持 cron 表达式与错峰窗口。

---

## 七、Phase 6–8 起步（2026-11-04）

按方案「先最小模型 + 只读入口，不接支付/商店审核」原则落地骨架：

| 业务线 | 导航入口 | Phase | 最小模型字段 |
|---|---|---|---|
| SaaS 情报 | P10 / `p10` | Phase 6 | `pricing_model / price_min / price_max / rating / review_count` |
| App / 插件市场 | P11 / `p11` | Phase 7 | `category / rating / review_count / popularity / metadata.store` |
| B2B 工业品 | P12 / `p12` | Phase 8 | `vendor / price_min / price_max / metadata.moq / metadata.certifications` |

- 模型：`industry_entities`（`app/models/industry.py`），`industry` 区分三类业务，公共字段 + `extra_data(JSON)` 承载平台差异字段，`(industry, source, external_id)` 唯一；
- 读服务：`app/services/industry.py`（`summary / page / detail`），只读、无写入、无采集 Agent；
- API：`GET /api/industry/summary`、`GET /api/industry/{industry}`、`GET /api/industry/{industry}/{id}`；
- 页面：导航新增「SaaS 情报 / App·插件市场 / B2B 工业品」，共用 P10 只读组件（搜索、统计、表格、空态说明）；
- 验收：`tests/test_phase6_8_industry.py`（5 用例）覆盖汇总、搜索/品类过滤、详情、未知行业 404、只读 API；
- 边界：三业务线的采集、写库、支付、商店审核均未接入；后续按 Phase 6–8 方案逐条补充，现有表结构无需重建。
  - **2026-11-16 更新**：上句「采集、写库未接入」已部分过时——`app/services/industry_ingest.py` 已落地离线快照 feed + 官方 API 通道（Product Hunt GraphQL 需 token、iTunes Search、App Store 排行榜 RSS、UN Comtrade，全部免未授权抓取），`sync_industry()` 按 `(industry, source, external_id)` 幂等 upsert 写入 `industry_entities`，并有 `tests/test_phase6_8_ingest.py` 覆盖；本轮新增 `fetch_appstore_top`（Apple 官方排行榜 RSS，rank 入 metadata）并真实接口实测 200。支付、商店审核按「先最小模型 + 只读入口」方案原则仍未接入。

全量回归：**150 passed**。
