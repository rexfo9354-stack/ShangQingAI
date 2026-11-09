# Shopify 竞品雷达 Extension 产品讨论汇总

> 汇总本次关于「Chrome 书签插件 → Shopify 竞品分析工具 → Extension + 本地 Companion App + HTML 报告」的讨论。
>
> 更新时间：2026-09-15

---

## 1. 产品方向演进

最初的产品想法是 Chrome 书签插件「记住为什么」：

- 用户收藏网页时，自动记录收藏上下文、来源和原因。
- 在 Chrome 侧边栏中查看书签及其注释、访问时间线等。
- 目标是解决“我为什么收藏这个网页”的问题。

进一步调研后发现：

- 单纯的“书签 + 原因记录”付费价值较弱。
- 市面上已有 WhyMarked、whybookmarked.in、ai bookmarker、Annot8、Yotes、PageNote、Diigo、histre 等相关产品。
- 单纯做书签管理难以形成明显技术壁垒。
- 用户真正愿意持续付费的价值，更可能来自“把网页内容转化成可搜索、可分析、可持续监控的信息”。

因此产品方向逐渐转向：

> **面向 Shopify 卖家的轻量级竞品情报工具。**

核心价值从“记住为什么收藏”变成：

> **持续盯着竞争对手，并在竞品发生重要变化时告诉用户。**

---

## 2. 当前明确的产品定位

当前范围进一步收窄：

> **只分析 Shopify 商品页面。**

不在 MVP 中支持：

- Amazon
- TikTok Shop
- Walmart
- 多平台统一监控
- 云端大规模爬虫
- AI 深度分析
- 团队协作
- 移动端

整体产品结构：

```text
Chrome Extension
      │
      │ 发现 / 选择 / 查看 / 操作
      ▼
Local Companion App
      │
      │ 定时请求网页 / 抓取 / 保存快照 / 比较变化
      ▼
SQLite
      │
      ▼
Snapshot + Diff
      │
      ▼
Extension / HTML Report
```

其中：

- **Extension**：用户入口和交互层
- **Local Agent / Companion App**：后台监控和抓取引擎
- **SQLite**：本地数据存储
- **Snapshot**：商品历史快照
- **Diff Engine**：变化检测
- **HTML Report**：研究结果的可携带输出

---

# 3. 为什么采用本地 Companion App

Chrome Extension 本身不适合承担长期、稳定的后台网页抓取任务。

因此建议：

```text
Chrome Extension
      ↓ localhost API
Local Agent
      ↓
HTTP crawler
      ↓
Playwright fallback
      ↓
Shopify Adapter
      ↓
SQLite
```

### Local Agent 负责

- 定时任务
- HTTP 请求
- 必要时使用 Playwright
- Shopify 页面解析
- Snapshot 保存
- Diff 比较
- 失败重试
- 任务队列
- 后台运行

### Extension 负责

- 识别当前 Shopify 商品页
- 一键添加监控
- 查看竞品
- 查看变化
- 手动立即检查
- 查看历史
- 生成/导出 HTML 报告
- 用户通知

---

# 4. Shopify 数据模型

建议统一输出：

```ts
interface ProductData {
  url: string
  title: string | null
  price: number | null
  compareAtPrice: number | null
  currency: string | null
  available: boolean | null
  images: string[]
  description: string | null
  variants: Variant[]
  rating: number | null
  reviewCount: number | null
}
```

### MVP 优先字段

1. Price
2. Compare-at Price
3. Stock / Available
4. Title
5. Images
6. Variants

### P1

- Rating
- Review Count
- Description
- SEO 信息

### P2

- Banner
- FAQ
- Shipping
- Returns
- 页面其他营销模块

---

# 5. 变化检测

核心不是“保存了多少商品”，而是：

> **竞品最近发生了什么变化。**

重点检测：

| 类型 | 示例 | 重要性 |
|---|---|---|
| Price | $39.99 → $29.99 | 高 |
| Compare Price | $49.99 → $39.99 | 中 |
| Stock | 缺货 → 有货 | 高 |
| Title | 商品标题变化 | 中 |
| Images | 商品主图变化 | 中 |
| Variants | 新增/删除 Variant | 高 |
| Reviews | Review 数量变化 | 中 |
| Description | 商品描述变化 | 低/中 |

建议把变化分成：

- `HIGH`
- `MEDIUM`
- `LOW`

并区分：

- `CHANGE`
- `FETCH_FAILED`

不要把抓取失败误报成商品变化。

---

# 6. Local Agent 监控策略

建议默认：

- 每 6 小时检查一次
- 可选 6h / 12h / Daily / Manual
- 并发 2–3 个任务
- 失败后指数退避重试
- HTTP 优先
- Playwright 作为 fallback

需要注意：

即使只做 Shopify，也不能保证所有店铺永久稳定。

原因包括：

- 不同 Shopify Theme
- 第三方 App
- 页面结构变化
- Cloudflare / Bot Protection
- Cookie / 登录状态
- 地区差异
- 请求频率限制

所以技术上应采用：

> **Shopify Adapter + 多种数据获取策略**

而不是依赖单一 DOM Selector。

---

# 7. Extension 的核心定位

Extension 不应该变成一个复杂的“爬虫控制台”。

它应该是：

> **用户发现竞品、理解变化、采取行动的入口。**

核心原则：

> **打开竞品页面后，5 秒内知道它最近发生了什么。**

---

# 8. Extension 最值钱的功能

## P0：核心 MVP

### 8.1 Shopify 页面自动识别

用户打开 Shopify 商品页面后，Extension 自动识别：

- 这是 Shopify 商品
- 商品名称
- 当前价格
- 原价
- 库存
- Variant
- 图片
- 其他可获得数据

避免用户手工填写。

---

### 8.2 一键加入监控

页面上直接提供：

> **监控此竞品**

点击后：

```text
当前商品
↓
加入竞品列表
↓
立即获取 Snapshot
↓
开始定时检查
```

目标是做到几乎零配置。

---

### 8.3 当前竞品情报卡

建议 Extension 弹出/侧边栏显示：

```text
┌──────────────────────────────┐
│ Shopify 竞品                  │
│                              │
│ [图片]                       │
│ Wireless Dog Collar          │
│                              │
│ $29.99                       │
│ 原价 $49.99                  │
│                              │
│ ● 有库存                     │
│ 3 个 Variants                │
│                              │
│ 最近变化                     │
│ 🔴 价格下降 25%              │
│ 2 小时前                     │
│                              │
│ [正在监控]                   │
└──────────────────────────────┘
```

这是 Extension 最重要的 UI。

---

### 8.4 页面内直接显示“发生了什么变化”

用户再次打开竞品页面时，不应该自己去找历史记录。

直接告诉他：

```text
最近一次检查

🔴 价格下降 25%
$39.99 → $29.99

🟡 新增 2 个 Variant

🟢 库存恢复

最后检查：2 小时前
```

这是产品真正的价值展示。

---

### 8.5 竞品列表

可以查看：

- 所有竞品
- 当前价格
- 最近变化
- 监控状态
- 最后检查时间
- 标签

例如：

```text
竞品 A    $29.99    🔴 降价 25%
竞品 B    $49.00    🟡 新增 Variant
竞品 C    $19.90    —
竞品 D    $69.00    🟢 补货
```

---

### 8.6 变化列表

单独提供：

> **最近发生的变化**

例如：

```text
今天

🔴 竞品 A
价格下降 25%

🟡 竞品 B
新增 3 个 Variant

🔴 竞品 C
从缺货变为有货
```

这比单纯展示“竞品数量”更有价值。

---

### 8.7 历史 / 时间线

例如：

```text
Sep 15
$29.99

Sep 14
$34.99

Sep 10
$39.99

Sep 01
$39.99
```

第一阶段重点做：

> **价格历史**

后续扩展到：

- 库存历史
- Variant 历史
- 图片变化
- 商品信息变化

---

### 8.8 手动立即检查

虽然系统会自动检查，但用户看到一个竞品后经常会产生：

> “现在到底变没变？”

所以提供：

> **立即检查**

可以触发 Local Agent：

```text
Extension
   ↓
POST /api/check/:id
   ↓
Local Agent
   ↓
抓取 Shopify
   ↓
Snapshot
   ↓
Diff
   ↓
返回结果
```

---

# 9. HTML 输出是值得进入 MVP 的功能

最新讨论明确提出：

> **Extension 输出 HTML 交互界面，并可以输出 HTML 文件。**

这个方向非常值得保留。

原因是 HTML 不只是“导出”，而是：

> **把竞品研究结果变成可以带走的产品。**

---

# 10. Extension 内部 HTML Dashboard

Extension 不应该只是简单列表。

可以拥有一个完整的 HTML Dashboard：

```text
┌─────────────────────────────────────┐
│ Shopify 竞品雷达                     │
├─────────────────────────────────────┤
│                                     │
│ 竞品总数        最近24h变化           │
│   38               7                 │
│                                     │
├─────────────────────────────────────┤
│ 🔴 重要变化                          │
│                                     │
│ 竞品 A                               │
│ $39.99 → $29.99   ↓25%              │
│                                     │
│ 竞品 B                               │
│ 新增 3 个 Variant                    │
│                                     │
├─────────────────────────────────────┤
│ 竞品列表                             │
│                                     │
│ [图片] Product A  $29.99  ●监控中   │
│ [图片] Product B  $49.99  ●监控中   │
│ [图片] Product C  $19.99  ●监控中   │
└─────────────────────────────────────┘
```

---

# 11. 一键导出独立 HTML

用户研究完竞品后：

> **导出竞品报告**

生成：

```text
competitor-product-a.html
```

建议生成**单文件 HTML**：

```text
competitor-report.html
    ├── HTML
    ├── CSS
    ├── JS
    └── 数据
```

尽量做到：

> **不依赖服务器，双击 HTML 即可打开。**

这样用户可以：

- 本地保存
- 发给同事
- 发给客户
- 放到网盘
- 邮件发送
- 二次编辑
- 浏览器直接打开

---

# 12. HTML 竞品报告结构

建议：

```text
Competitor Intelligence Report

1. Product
   - Product Image
   - Product Name
   - Current Price
   - Compare-at Price
   - Stock
   - Variants

2. Price History
   - Interactive Chart

3. Recent Changes
   - Price Changes
   - Stock Changes
   - Variant Changes
   - Image Changes

4. Product Information
   - Description
   - Images
   - Variants
   - Reviews

5. Monitoring
   - First Seen
   - Last Checked
   - Monitoring Status
```

示意：

```text
┌──────────────────────────────────────────┐
│ Competitor Intelligence Report           │
│ Generated: 2026-09-15                    │
├──────────────────────────────────────────┤
│ Product                                  │
│                                          │
│ [IMAGE]  Wireless Dog Collar             │
│          $29.99                          │
│          Compare at $49.99               │
│                                          │
├──────────────────────────────────────────┤
│ Price History                             │
│                                          │
│ $49 ──────┐                              │
│           └──── $39 ── $29               │
│                                          │
├──────────────────────────────────────────┤
│ Changes                                  │
│                                          │
│ 🔴 Price ↓ 25%                           │
│ 🟡 2 new variants                        │
│ 🟢 Stock restored                        │
│                                          │
└──────────────────────────────────────────┘
```

---

# 13. Report Generator

建议从架构上把 HTML 输出设计成独立模块：

```text
Shopify Page
      ↓
ProductData
      ↓
Snapshot
      ↓
Diff
      ↓
Competitor Intelligence
      ↓
Report Generator
      ↓
HTML
```

这样以后可以支持：

```text
导出当前竞品
导出竞品历史
导出多个竞品对比
导出今日变化
导出完整研究报告
```

---

# 14. Extension 功能优先级

## P0

| 功能 | 价值 |
|---|---:|
| Shopify 页面自动识别 | ⭐⭐⭐⭐⭐ |
| 一键加入监控 | ⭐⭐⭐⭐⭐ |
| 当前商品情报卡 | ⭐⭐⭐⭐⭐ |
| 最近变化 | ⭐⭐⭐⭐⭐ |
| 竞品列表 | ⭐⭐⭐⭐ |
| 手动立即检查 | ⭐⭐⭐⭐ |
| 历史记录 | ⭐⭐⭐⭐ |
| **HTML 导出** | ⭐⭐⭐⭐⭐ |

## P1

- 价格历史图
- 变化时间线
- 变化截图
- 标签
- 搜索
- 筛选
- 排序
- CSV 导出
- HTML 报告模板
- 多竞品 HTML 报告

## P2

- AI 变化总结
- AI 竞品分析
- “这个变化意味着什么”
- 竞品周报
- 多竞品对比
- 定价策略分析
- 卖点变化分析

---

# 15. 三个最重要的 Killer Features

如果必须进一步砍功能，只保留三个：

### ① 当前竞品情报卡

打开 Shopify 商品页面：

> **马上看到这个竞品现在是什么状态。**

### ② 一键监控

> **不用配置，点击一下就开始持续观察。**

### ③ 变化提醒 + 时间线

> **不用每天手动访问，系统告诉你它发生了什么变化。**

再加上 HTML 导出，则形成完整闭环：

```text
发现竞品
   ↓
一键监控
   ↓
持续采集
   ↓
发现变化
   ↓
理解变化
   ↓
生成报告
   ↓
HTML 带走
```

---

# 16. 产品价值排序

当前建议把产品价值排序为：

```text
变化监控
   ↓
变化提醒
   ↓
历史趋势
   ↓
竞品研究报告
   ↓
当前页面情报
   ↓
商品采集
   ↓
书签 / 收藏
```

因此：

> **“记住为什么”应该从核心产品概念退到一个具体功能层。**

真正的核心价值是：

> **持续获得竞品变化情报。**

---

# 17. 后续 AI 的位置

目前不建议 MVP 就加入复杂 AI。

第一阶段先解决：

```text
抓得到
↓
存得住
↓
比得出
↓
看得懂
↓
导得走
```

AI 后续再做：

```text
变化
↓
AI 判断
↓
为什么重要
↓
可能意味着什么
↓
建议关注什么
```

例如：

> “该竞品过去 24 小时价格下降 25%，同时新增两个 Variant。结合过去 14 天价格历史，这可能是一次促销活动，而不是长期调价。”

这类能力才是后续 AI 真正有价值的地方。

---

# 18. MVP 技术架构

推荐：

```text
Extension
├── TypeScript
├── WXT / Plasmo
├── React
├── Tailwind
└── Chrome MV3

Local Agent
├── Node.js
├── TypeScript
├── Playwright
├── HTTP crawler
└── SQLite

Communication
└── localhost API
```

核心 API：

```http
POST /api/competitors
POST /api/check/:id
GET  /api/competitors
GET  /api/competitors/:id
GET  /api/changes
GET  /api/status
```

Local API 建议增加随机 Token 认证。

---

# 19. 数据表

MVP 可以保持简单：

```text
competitors
snapshots
changes
crawl_jobs
```

不要一开始保存完整 HTML。

优先保存：

> **Normalized Snapshot**

例如：

```json
{
  "title": "Wireless Dog Collar",
  "price": 29.99,
  "compareAtPrice": 49.99,
  "currency": "USD",
  "available": true,
  "variants": [],
  "images": []
}
```

---

# 20. MVP 开发顺序

### Sprint 1
Shopify crawler

### Sprint 2
Snapshot

### Sprint 3
Diff Engine

### Sprint 4
Local Agent

### Sprint 5
Chrome Extension

### Sprint 6
Notifications + HTML Report

---

# 21. 最终产品形态

当前最清晰的产品定义：

> **Shopify 竞品雷达**
>
> 一个 Chrome Extension + 本地 Companion App，用于持续监控 Shopify 竞品商品页面，并把价格、库存、Variant、商品信息等变化整理成可交互的竞品情报和独立 HTML 报告。

最核心的一句话：

> **打开竞品页面，5 秒知道它最近发生了什么。**

而完整产品闭环是：

```text
Chrome Extension
        │
        │ 发现竞品
        ▼
Local Agent
        │
        │ 定时抓取
        ▼
Snapshot
        │
        │ Diff
        ▼
Changes
        │
        ├──────────────┐
        ▼              ▼
Extension Dashboard   HTML Report
        │              │
        ▼              ▼
  即时查看变化       带走/分享研究结果
```

---

## 22. 当前最重要的产品判断

不要把产品做成：

> “一个更好用的 Shopify 收藏夹。”

而应该做成：

> **“一个会自动盯着竞品的研究工具。”**

用户购买的不是“保存网页”的能力，而是：

> **节省每天手动检查竞品的时间，并及时发现值得关注的变化。**
