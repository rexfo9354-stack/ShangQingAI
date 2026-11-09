# xTool 竞品连线分析：Google Ads Transparency Center → 广告 → Landing Page → Shopify 产品

> 日期：2026-09-15
> 目标：把「广告情报」和「Shopify 产品采集」串成闭环，作为竞品雷达扩展的下一步数据源。
> 验证状态：ATC 为纯前端 JS 应用，无法直接抓取值；以下为已验证的操作路径 + 2026-09 公开的官网/经销商定价数据（非 ATC 实拍）。

---

## 1. Google Ads Transparency Center 操作手册（以 xTool / xtool.com 为例）

ATC 入口：https://adstransparency.google.com/（免费，无需登录，搜索仅需域名或已验证广告主名）

| 步骤 | 操作 | 预期结果 / 用途 |
|---|---|---|
| 1 | 搜框输入 `xtool.com`（搜**域名**而非品牌名） | 抓到所有挂靠该域名的广告账户，含地区店/经销商/代理商带国家旗标 |
| 2 | 国家默认 United States，看 Search / Shopping / YouTube / Display 的 Text / Image / Video | US 广告卡**只显示 last-shown 日期**（无法判断投放时长） |
| 3 | **切到 Germany / France / 任一 EEA 国家**，重新打开同一批广告 | 多出 `first-shown 日期`、`展示量区间`、`人群定向摘要`、`主题标签` —— 情报价值最高的视图 |
| 4 | 广告详情 → "See more ads by this advertiser" | 从一条广告横向展开整个账户素材库 |
| 5 | 详情页看 **landing URL host** | 拿到该广告落地域名（xtool.com / xtool.eu / au.xtool.com…），喂给扩展的 Shopify 爬虫 |
| 6 | 对比「last 7 days」与「3–4 个月前」区间框的截图 | 两套结果的重叠创意 = **连投 90 天以上的长期赢家广告**，值得抄素材 |

> xTool 属跨境大卖，正常是已验证主体（深圳实体/经销商代理）。若搜不到，试 `xtool.eu`、`au.xtool.com` 等子域名。

## 2. 竞品广告数据表：xTool 全产品线（2026-09 公开定价）

| 产品 | 类型 | Landing Page（官网） | 官网价区间(USD) | 套餐阶梯 | 广告卖点复述 | 推广阶段判断 |
|---|---|---|---|---|---|---|
| M2 Color Craft | 彩色激光+CMYK | xtool.com/products/xtool-m2 | $599 / $749 / $939（10W）；20W 各档+$400 | Standalone / Color Print&Cut / Deluxe | "第一台桌面彩色激光"、"$599 入门"、打印+切割+雕刻三合一 | 新品期（2026-05 发布），最可能砸量 |
| S1 40W | 封闭式二极管 | xtool.com/products/xtool-s1-laser-cutter | $1,699–1,999 | 20W/40W × Basic/Rotary/Deluxe/All-in-One | "40W 一刀切 18mm"、"同级最强性价比" | 2025 起主力走量款，长期连投 |
| F1 Ultra | 20W 光纤+二极管双激光 | xtool.com/products/xtool-f1-ultra | 单机 $2,999；+Conveyor $3,449；Deluxe $4,659 | Standalone / +Conveyor / Deluxe | "Amazon 双激光销量第一"、"摆摊神器" | 长期赢家素材，金属/珠宝刻印 |
| P2S 55W | CO2 激光切割 | xtool.com/products/xtool-p2-55w | ~$3,999（经销商促销 $2,999） | Standalone $2,799 / Versatile $3,969 / All-in-One $4,869（DTG PRO） | "桌面 CO2 旗舰"、"一刀切 20mm 亚克力" | 正在大力推，EU 端 €4,405–8,519 |
| P3 80W | 工业级 CO2 | xtool.com/products/xtool-p3 | $6,999；顶配组合 $10,459 | 单机→空净+旋转+输送带+移动台 | "进入工业市场"、"36×18 寸台面、1200mm/s" | 2025 新品，媒体测评集中在 2026 |
| F2 / F2 Ultra / F2 Ultra UV | 便携双激光 / MOPA 光纤 / UV | xtool.com/products | F2 ~$1,499；F2 Ultra $4,999；Ultra UV ~$4,299 | Standalone / +Conveyor / Deluxe | "MOPA 60W+40W"、"玻璃 3D 内雕" | 面向金属生产，细分投放 |
| P+F Ultimate Duo | 组合套件（P2S+F1/F2） | xtool.com/products/ultimate-productive-business-duo | 依组合；EU 端 €7,490–8,519 | Productive / Business / Ultimate | "3 激光处理一切材料" | 典型抬客单价组合 |

## 3. 从数据确认的竞品打法

1. **套餐阶梯 = 抬价机器**：每型号都走 `单机 → 加配件 → 详细套餐 → 旗舰套餐` 四档。P2S 从 $2,799 拉到 $4,869（+74%）；P3 从 $6,999 到 $10,459（+49%）。配件（旋转轴 RA2 Pro $269、输送带、AP2 空净、灭火套装 $189）被绑进 "Bundle" 定价。
2. **软件锁客**：全系绑 xTool Studio（XCS），M2 的 CMYK 工作流仅自家软件可用、LightBurn 不兼容；墨盒 $99/个——软件生态抬复购。
3. **广告矩阵 = 型号 × 场景**：同一套素材打摆摊/Etsy 卖家/小生意/教育，S1、F1 Ultra、P2S 均配教育版页面（如 xtool.com/products/xtool-p2-for-education）→ 学校/教师是稳定投放人群。

## 4. 自动化抓取可行性（扩展下一步）

- **ATC 无官方 API**；唯一规模化程序化入口是 Google 公开 BigQuery 数据集 `google_ads_transparency_center`（仅 EEA 区播放素材的统计）。
- ATC 详情页含 **landing URL host** → 可作为扩展 Shopify 爬虫的种子，建立 `广告 → 落地页 → 商品采集 → 变化监控` 闭环。
- 社区已有无头浏览器方案（如 Apify "google-ads-transparency-scraper"）按 domain/advertiserId 批量导出 CSV——可行性已验证，注意 Google 条款与低频抓取。

## 结论

xTool 广告投放大概率集中在 **M2（新品冲量）+ S1（走量）+ P2S/P3（利润款）** 三线并打。值得长期监控的不是单条素材，而是**各型号的 Bundle 阶梯 + Landing Page 结构**——这两项正好能被竞品雷达扩展标准化采集。