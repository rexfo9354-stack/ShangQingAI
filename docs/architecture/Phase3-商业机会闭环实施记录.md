# Phase 3 商业机会闭环实施记录（竞品雷达 V2.0）

> 实施范围：`竞品雷达 V2.0 实施方案` §2.2 Evidence Service + §5 商业机会发现/评分/测算/报告 + §10.1 API + §11 Phase 3
> 实施日期：2026-11-01 ｜ 测试：**86/86 通过**（Phase 3 新增 16 用例 + 通用补列 4 用例；Phase 0/1/2 的 66 个用例回归零破坏）
> 前置：Phase 0 加固、Phase 1 竞品监控、Phase 2 VOC 需求闭环（`demand_candidates` 为本阶段输入）

---

## 一、闭环全景（数据流）

```
既有数据（零新增采集）：
  商品 / 价格快照 / 竞品事件 / 广告 / VOC 评论 / external_signals / demand_candidates
        ▼
Evidence Service（§2.2）：跨 6 张表汇聚为统一证据条目
  evidence_type / source_type / source_id / raw_reference / observed_at / confidence
        ▼
题材双路发现：① 类目供给路（category:*）② VOC 需求路（demand:*）
        ▼
确定性评分（§5.5，L3 纯函数，可复算、无 LLM）
  Demand .25 + Pain .20 + Competition .15 + PriceSpace .15 + Trend .10 + Profitability .15
  缺失分项 → 不记 0 分，按可用权重归一 + 输出 data_coverage / confidence / missing_data
        ▼
商业测算（§5.6）：Revenue / Gross Profit / Gross Margin / Contribution Profit / breakeven_units
  每个输入标注来源：actual（库里实测）/ user_input（人工填）/ assumption（默认假设）
        ▼
人工评审（draft → confirmed / rejected / testing / validated / archived）
        ▼
验证实验（OpportunityExperiment）→ 结论回写 profitability_score 并重算总分
```

## 二、交付清单与证据

| # | 方案任务（§2.2 / §5 / §11 Phase 3） | 实施 | 关键文件 | 验收证据 |
|---|---|---|---|---|
| 1 | **Evidence Service**（§2.2） | 不建物理表：`collect_evidence()` 从 CompetitorEvent / PriceEvent / Review / Ad / ExternalSignal / DemandCandidate 汇聚，统一 8 类 `evidence_type`，按 `observed_at` 倒序；`summarize()` 给类型计数 | `app/services/evidence.py`（新） | 机会详情/报告复用同一实现；证据条目含 `source_id` 可回溯原文 |
| 2 | **Opportunity 模型**（§5.1） | 新表 `opportunities`（`group_key` 唯一锚点）+ `opportunity_experiments`；六个分项分数均允许 NULL（表达"无数据"而非 0） | `app/models/opportunity.py`（新） | 真实库建表；PG/SQLite 通用补列已验证 |
| 3 | **确定性评分**（§5.5） | 纯函数：`market_demand_score`（分位归一）/ `pain_point_score`（严重度×频次×覆盖）/ `competition_score`（竞品数·商品数·折扣占比，饱和阈值可配）/ `price_space_score`（≥3 个价格才计算）/ `trend_score`（无信号返回 None）/ `profitability_score`；`total_score()` 按可用权重归一，返回 `coverage / missing / effective_weights` | `app/processors/opportunity.py`（新，L3 不依赖 LLM） | 16 用例：归一/缺失、竞争单调性、价格带需 3 个价、趋势 None、置信双因子 |
| 4 | **置信度**（§5.2） | `confidence = f(coverage, evidence_count)`，证据饱和阈值 12 条；低覆盖即低置信，不做"看起来很高"的伪精确 | `processors/opportunity.py::confidence_from` | 覆盖率 0.9 / 置信 0.9 的真实库实测值 |
| 5 | **商业测算**（§5.6） | `economics()`：贡献利润 = 毛利 − 单件广告成本；`breakeven_units` 用毛利/件；输入来源逐项标注 actual/user_input/assumption；`suggest_assumptions()` 用类目中位价给默认售价 | `processors/opportunity.py` | 用例：5000 收入 / 3000 毛利 / 0.6 毛利率 / 1450 贡献利润 |
| 6 | **幂等发现**（§5.3） | `discover_opportunities()`：类目供给 + 需求候选双路 → 全局 max 归一 → `group_key` upsert；**人工评审过（非 draft）的只更新分数与证据，不改结论**；消失的 draft 自动 `archived` | `app/services/opportunity.py`（新） | 幂等用例（重跑 created=0）+「confirmed 不被覆盖」用例 |
| 7 | **机会报告**（§5.7） | 12 段结构化报告：结论 / 市场与竞争 / 价格带 / 痛点 / 产品方向 / 评分解释 / 测算 / 证据来源 / 风险 / 验证建议等 | `services/opportunity.py::opportunity_report` | 报告 12 段齐全（真实数据实测） |
| 8 | **REST API**（§10.1） | 9 端点：`GET /api/opportunities`、`POST /generate`、`GET /{id}`、`GET /{id}/evidence`、`GET /{id}/report`、`POST /{id}/evaluate`、`POST /{id}/review`、`GET|POST /{id}/experiments`、`POST /api/experiments/{id}/finish` | `api/routes/opportunities.py`（新）+ `api/main.py` 注册 | 容器内 / 本地均 200；非法状态 400 |
| 9 | **前端 P09**（§10.2 页面 P10） | 「商业机会中心」：统计卡 / 状态筛选 / 幂等生成 / 列表（进度条评分、覆盖率、置信度、证据数）/ 详情抽屉（六分项、缺失项警示、测算输入与重算、economics 表、证据表）/ 报告 / 评审按钮 | `static/app.js`（P09，新增约 170 行） | 浏览器实测：62 条机会渲染、点「详情」抽屉打开、9 个分项 + 5 张表 + 证据原始引用可见 |
| 10 | **配置化**（§5.5 权重） | 6 个权重 + 类目最小商品数 + 竞争饱和数全部进 `get_config()`（`OPPORTUNITY_*`） | `app/config.py` | 权重调整不改变公式结构 |

## 三、验证结果

```
pytest → 86 passed, 5 warnings in 3.50s
  tests/test_phase3_opportunity.py      16 用例（评分/测算/发现/评审/报告/实验）
  tests/test_db_migration.py             4 用例（通用补列/索引/幂等/NOT NULL 回退）
  tests/test_phase0_snapshot_backup.py  +2 用例（PG dump 纳入轮转 / SQLite 演练往返）
  其余 Phase 0/1/2 用例                  66 个回归零破坏
```

真实库（本地 SQLite，62 个候选）实测：

| 机会 | 机会分 | 覆盖 | 置信 | 说明 |
|---|---|---|---|---|
| `category:Boots` | 72.04 | 0.90 | 0.90 | 227 商品 / 1 竞品 / 66 条已分析评论；缺趋势信号 |
| `demand:product_feature\|hardware` | 64.26 | 1.00 | 1.00 | 需求路，六分项齐全 |

风险项按诚实原则输出：`以下分项缺数据，评分依据不完整：趋势信号`（不补零、不猜值）。

## 四、使用说明（用户侧动作）

```bash
# 生成/刷新机会候选（幂等，可重复执行）
curl -X POST http://127.0.0.1:5559/api/opportunities/generate

# 只看高置信 + 已确认
curl "http://127.0.0.1:5559/api/opportunities?status=confirmed"

# 修改测算假设并重算（只接受显式字段，未传字段保持原值）
curl -X POST http://127.0.0.1:5559/api/opportunities/1/evaluate \
  -H "Content-Type: application/json" \
  -d '{"selling_price": 199, "expected_units": 300, "unit_cost_ratio": 0.45}'

# 人工评审（draft → confirmed/rejected/testing/validated/archived）
curl -X POST http://127.0.0.1:5559/api/opportunities/1/review \
  -H "Content-Type: application/json" -d '{"status":"confirmed"}'
```

页面入口：「商业机会中心」（P09）→ 点行内「详情」打开抽屉。

## 五、诚实边界

| 事项 | 状态 |
|---|---|
| 趋势分（Trend） | 现库无可用时序信号，返回 NULL 并计入缺失；待 Phase 5–8 接入更多数据源后自然补齐 |
| `profitability_score` 初值 | 无实测毛利时用默认假设（售价取类目中位、成本占比 0.4、广告成本 2 元/件）并标 `assumption`；**需人工在抽屉里改一次才是真实测算** |
| 报告 LLM 解释 | 12 段报告全部由确定性数据拼装，未接 LLM 文案润色（方案允许；LLM 只解释不改分的铁律下，先保证可复算） |
| 机会合并 | 类目路与需求路各自独立成条，未做"同款机会"跨源合并（避免误合并导致分数虚高） |
| 实验闭环 | 实验可记录 passed/failed/inconclusive 并回写收益分，但无自动到期提醒（VOC 定时任务同等缺失，见 Phase 2 边界） |

## 六、与方案的对照关系

- §2.2 明确要求"证据不建独立表、从现有表汇聚" —— 本实现严格遵循，Opportunity 只存 `evidence_ids` 引用。
- §5.5/§5.6 的"确定性可复算"是竞价雷达的计算层铁律：本阶段所有分数与测算均为 L3 纯函数，同输入必同输出（幂等用例直接断言 `g1 == g2`）。
- §16"明确不做"被遵守：未重写 Agent、未新增 Agent、未接入新数据源、未改 19 表既有结构（仅新增 2 张表）。
