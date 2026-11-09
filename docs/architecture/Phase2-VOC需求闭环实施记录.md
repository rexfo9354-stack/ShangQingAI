# Phase 2 VOC 用户需求闭环实施记录（竞品雷达 V2.0）

> 实施范围：`竞品雷达 V2.0 实施方案` §4 VOC 用户声音与产品需求闭环 + §11 Phase 2 任务与交付清单
> 实施日期：2026-11-01 ｜ 测试：**94 passed**（Phase 2 新增 15 + 8 用例；Phase 0/1/3 回归零破坏）
> 前置：Phase 0 加固、Phase 1 竞品监控闭环（49 用例基线）

---

## 一、闭环全景（数据流）

```
评论采集（Shopify Playwright / 扩展导入 / 手动）
        ▼
评论去重（processors.voc.review_content_key：同商品+归一文本 → 重复行不重复计数）
        ▼
VOC 分析（agents/voc_agent：受控并发 LLM 批 + 失败重试 + 低置信复核 + 规则降级）
        │  行级溯源落库：analysis_source / confidence / analyzed_at / llm_model
        ▼
三级主题体系（§4.4）：一级 8 大类（固定）→ 二级 aspect（现有细分保留）→ 三级 pain（原文不过度归类）
        ▼
主题与痛点聚合（§4.2）→ DemandCandidate 幂等生成（group_key 幂等指纹）
        ▼
需求优先级评分（§4.6 确定性公式，权重可配）
        ▼
人工评审（confirm / reject / archive）→ 产品需求与验证任务
```

## 二、交付清单与证据

| # | 方案任务（§4 / §11 Phase 2） | 实施 | 关键文件 | 验收证据 |
|---|---|---|---|---|
| 1 | **VOC 分析结构统一**（§4.3） | Review 补 7 列：`confidence` / `analysis_source`（llm·rules_fallback·duplicate·legacy）/ `review_language` / `feature_request` / `product_attribute` / `analyzed_at` / `llm_model`；存量库自动补列 | `app/models/review.py` + `app/db.py::_ensure_columns` | 真实库迁移实测；行级溯源用例 |
| 2 | **受控并发**（§4.7） | ThreadPoolExecutor 只并发 LLM 网络调用、DB 仍单线程短连接（防 SQLite 写锁）；批大小 / 并发数 / 重试次数全配置化 | `app/agents/voc_agent.py::_run_batches_concurrent` | `VOC_BATCH_SIZE=10 / VOC_MAX_WORKERS=2 / VOC_MAX_RETRIES=1`（.env.example §4.7 建议口径） |
| 3 | **评论去重**（§4.8） | 重复行继承代表评论结果并标 `analysis_source=duplicate`，聚合一律排除——重复评论不重复计数、不重复消耗 LLM | `processors/voc.py::dedupe_review_rows` + agent 接入 | 去重用例 ×4；aggregate 口径用例 |
| 4 | **低置信复核**（§4.7 #6） | 即将走规则兜底（confidence<阈值）的批自动重跑一轮 LLM | `voc_agent._recheck_low_confidence` | 固定置信先验诚实声明：LLM=0.85 / 兜底=0.2（模型不输出置信字段） |
| 5 | **三级主题体系**（§4.4） | 一级 8 类常量 + CN 名称；二级映射现有 aspect（hardware→产品功能、material→产品质量…）未映射不硬猜归 other；三级 pain 原文归一保留 | `app/processors/voc.py`（新） | 映射用例 + 中心分布用例 |
| 6 | **痛点趋势**（§4.8） | 月度窗口趋势计数（近 6 月）+ 痛点 TOP | `processors/voc.py::monthly_trend` | 窗口边界用例 |
| 7 | **DemandCandidate**（§4.5） | 新表：title/description/category/source_count/affected_product_count/频率·增长·严重·覆盖四分量/demand_score/evidence_ids/rationale(预留给 LLM 解释)/status/reviewed_at；`group_key` 唯一锚定幂等 upsert | `app/models/demand.py`（新） | 真实库已建表 |
| 8 | **需求优先级评分**（§4.6） | 纯函数公式：Frequency×0.30 + Growth×0.25 + Severity×0.25 + Coverage×0.20（0–100，权重可配）；**LLM 只解释不改分**（rationale 字段后补钩子） | `processors/voc.py::demand_score` 等 | 公式边界/权重用例；幂等性用例 |
| 9 | **人工审核**（§4.8） | confirm/reject/archive 三端点；`set_demand_status` 校验合法状态；**重跑只更新计数与证据、绝不动人工结论**；消失的 draft 自动归档（僵尸治理） | `app/services/voc.py`（新） | 「人工 confirmed 重跑不覆盖」专测 |
| 10 | REST API（7 端点） | `GET /api/voc/centers`（主题中心+痛点中心合一）/ `POST /demand-candidates/generate` / 列表 / 详情（证据可回溯到原文）/ confirm / reject / archive | `api/routes/voc.py`（新）+ main 注册 | OpenAPI 实测 7 端点；API 流程用例 ×2 |

配置新增 12 项全部写入 `.env.example`（`Phase 2 VOC` 区块）。

## 三、验证结果

```
pytest tests/ → 64 passed, 5 warnings in 0.92s
  tests/test_phase2_voc.py   15 个用例 ✓（纯函数 8 + 行级溯源 1 + 服务 4 + API 2）
  tests/test_phase1/0/*.py   49 个用例 ✓（回归）
```

**真实库试运行（744 条评论，其中 146 条已分析——存量老数据）：**

- 真实库迁移成功（reviews 7 列自动补齐）；
- 主题中心：一级分布 使用体验 76 / 产品功能 41 / 产品质量 15 / 售后 8 / 价格价值 5；
- 痛点中心：TOP 痛点（「价格偏高」「客服要加收运费」等）+ 6 个月趋势；
- **需求候选生成实测：自动产出 15 个 draft 候选**，TOP3：
  - `[54.62] 产品功能 · hardware`（35 条评论 / 4 商品）
  - `[51.67] 使用体验 · appearance`（28 条 / 8 商品）
  - `[43.09] 使用体验 · comfort`（18 条 / 8 商品）

## 四、诚实边界（未完成 / 需说明项）

| 事项 | 状态 |
|---|---|
| LLM 需求解释（rationale） | **已完成**（收尾阶段）：LLM 解释（`demand_rationale` 提示词）+ 无模型时确定性降级；验证「只解释不改分」 |
| 剩余 598 条未分析评论 | **已完成**：598 条全部 LLM 分析（qwen2.5:3b，60 批，零兜底），库内 744/744 已分析 |
| 语言分布 | **已完成**：`review_language` 全量确定性回填（744 条），已接入 `/api/voc/centers.language_distribution` |
| 需求→验证任务 | 方案 §4.2 流程最后一环（评审后转产品需求/验证任务）只在状态里体现（confirmed），任务单生成属后续 |
| 前端页面 | P08 用户需求中心已上线：主题/痛点/趋势/候选评审/证据抽屉，**新增需求解释展示与生成按钮** |
| Docker 容器 | **已重建并实测**（收尾阶段）：`compose build api scheduler` + `up -d --wait` 四容器全 Healthy；容器内 OpenAPI 实测 Phase 2 端点在线（`/api/demand-candidates`、`/api/voc/centers`） |
| VOC 调度 | **已完成**：并入 scheduler 容器（VOC 分析 + 需求生成两个 job，含 PID 锁与开关） |

## 五、与已交付阶段的衔接

- 复用 Phase 0 的 `commit_with_retry`（写锁重试）与短连接持久化模式；
- `analysis_source=duplicate` 是 Phase 2 新语义，Phase 1 的事件机制不受影响（两套表独立）;
- Phase 3（商业机会闭环）可直接消费 `demand_candidates` 的 demand_score 作为市场需求维度（方案 §5.2「用户痛点集中 → VOC」证据源）。

## 六、Phase 2 收尾（2026-11-01 续）

本节对应推进顺序第 3 步「Phase 2 收尾」，在原有实现上增量补齐，不改动既有表结构与评分口径。

| # | 收尾事项 | 实施 | 关键文件 / 接口 |
|---|---|---|---|
| 1 | **存量溯源回填**（§4.3 / §4.7 #7） | 对「已分析但缺 analysis_source/confidence/analyzed_at/llm_model」的行确定性回填：`legacy` / `0.5` / 回填时刻 / `unknown`；**不重跑 LLM**；`review_language` 按字符口径全量补齐。实测 146 行、744 语言，缺口归零 | `app/services/voc.py::backfill_analysis_provenance` / `GET /api/voc/provenance` · `POST /api/voc/provenance/backfill` |
| 2 | **剩余评论分析**（§4.7） | 复用既有受控并发批（`VOC_BATCH_SIZE/VOC_MAX_WORKERS/VOC_MAX_RETRIES`），新增 `limit` 单批上限与**准确的 pending_left**（分批断点续跑口径）；离线自动降级 rules_fallback + 低置信度 | `app/agents/voc_agent.py::run(limit=…)` / `POST /api/voc/analyze-pending` |
| 3 | **需求 rationale**（§4.6 只解释不改分） | LLM 解释（新提示词 `demand_rationale`，只引用给定事实、禁止改分）；无模型/调用失败时确定性降级（陈述计数与四分量）；单条与批量两个入口，默认只补空 rationale | `app/llm/prompts.py` + `app/services/voc.py::generate_demand_rationale(s)` / `POST /api/demand-candidates/{id}/rationale` · `POST /api/demand-candidates/rationale` |
| 4 | **VOC 定时任务**（§11 Phase 2） | 并入 scheduler 进程（与 price_monitor/backup 同一 PID 锁机制）：`voc_analysis`（默认 60 分钟，单批 200 条）+ `demand_generate`（默认 1440 分钟：生成候选 → 补解释） | `app/services/scheduler.py` + `app/config.py`（`VOC_SCHEDULE_ENABLED / VOC_ANALYZE_MINUTES / VOC_SCHEDULE_LIMIT / DEMAND_GENERATE_MINUTES`） |
| 5 | **页面** | P08 需求详情抽屉新增「需求解释（只解释得分，不改分）」区块与生成/刷新按钮；工具栏新增「补全需求解释」 | `static/app.js` P08 |

### 真实库实跑结果（744 条评论）

```
VOC 分析：classified=598  pending_left=0  llm_matched=598  fallback=0
          model=qwen2.5:3b  batches=60  retries=0  errors=[]
库状态：  total=744  analyzed=744  analysis_source={llm:598, legacy:146}  溯源缺口全为 0
需求候选：generated 19（新增 4 / 更新 15，窗口 30 天，最小样本 2）
          TOP：72.33 使用体验·appearance（240 条）｜59.5 产品质量·material（180 条）
               50.88 使用体验·fit size（87 条）｜43.83 使用体验·comfort（60 条）
Rationale：19/19 生成成功（LLM 19、规则降级 0），评分字段经用例断言未被改动
```

### 测试

```
pytest → 94 passed（Phase 2 新增 8 个收尾用例：tests/test_phase2_closeout.py）
  语言判定 1 / 溯源体检与回填 3 / limit 分批与离线降级 1 / rationale 不改分与幂等 2 / API 1
```

### 诚实边界

- `legacy` 行的 `confidence=0.5` 是「未知先验」而非真实模型置信度，仅用于区分来源，不参与评分；
- rationale 由本地模型生成，未做人工抽检；其正确性依赖 `demand_rationale` 提示词约束（禁止改分/禁止编造）；
- 定时任务运行于 scheduler 进程；本机直跑（`IN_PROCESS_SCHEDULER=true`）时由独立 `python -m app.services.scheduler` 承担，api 进程不重复跑；
- ~~Docker 镜像需重建后才能带上以上新端点与页面~~ → **已重建**（2026-11-04 收尾）：四容器新镜像 Healthy，新端点容器内实测在线。
