# Phase 4 工作流 checkpoint 与人工审批实施记录（竞品雷达 V2.0）

> 实施范围：`竞品雷达 V2.0 实施方案` §8（关键步骤 checkpoint + 人工审批）+ §11 Phase 4
> 实施日期：2026-11-01（基础）/ 2026-11-04（增强）｜ 测试：**150/150 通过**（Phase 4 共 16 用例；Phase 0–3 回归零破坏）
> 前置：Phase 1 竞品事件、Phase 3 商业机会（本阶段不重写 Agent / 采集链路，只插入审批闸门）

---

## 一、设计约束（增量最小改造）

- **不重写**：Opportunity Agent、采集循环、既有 `/api/opportunities/*`、`/api/competitor-events/*` 全部保持原语义；
- **只插 checkpoint**：先选两条最痛链路（机会生成、竞品事件处置），把「计算」与「写入」拆成 prepare / apply 两段；
- **默认直通兼容**：旧接口仍直通；新 `/api/workflows/*` 默认停在 `pending_approval`（`WORKFLOW_APPROVAL_ENABLED=true` 可关）；
- **审批前零写入**：prepare 阶段只读（不建 Opportunity、不改事件状态），驳回不产生任何业务数据。

## 二、闭环全景

```
API / 页面发起（POST /api/workflows/...）
        ▼
WorkflowRun(prepare)  ── 只读预计算 ──▶ preview（候选分数 / 事件证据 / 建议动作）
        ▼                                   │
  ┌──────────────┐                           │
  │ pending_approval │◀────────────────────────┘
  └──────┬───────┘
         │ approve                       │ reject
         ▼                               ▼
   apply：落库（机会幂等 upsert）      不写业务数据
         │ 事件类：置 acknowledged      事件类：置 ignored
         ▼
 WorkflowStep 审计（prepare → approval → apply，含 actor / 时间 / 摘要）
```

## 三、交付清单

| # | 方案任务（§8 / §11 Phase 4） | 实施 | 关键文件 |
|---|---|---|---|
| 1 | checkpoint 持久化 | 新表 `workflow_runs`（workflow / status / params / preview / result / actor / note）+ `workflow_steps`（prepare / approval / apply 步骤审计）；旧库由 `_ensure_columns` 自动补齐 | `app/models/workflow.py`（新） |
| 2 | 机会生成闸门 | 把 `discover_opportunities` 拆为 `preview_opportunities()`（只读预计算）+ `persist_opportunities()`（幂等 upsert），原函数直通组合两者；审批通过才落库 | `app/services/opportunity.py`（改） |
| 3 | 事件处置闸门 | 事件 → 预览（严重度 / 价格变化 / 未确认告警 / 建议动作）→ 通过置 `acknowledged` 并确认告警；驳回置 `ignored` | `app/services/workflow.py`（新） |
| 4 | 通用工作流引擎 | `start_run / approve / reject / run_detail / runs_payload`；prepare 失败落档 `failed` 不崩；非 pending 状态重复审批返回 409（幂等保护） | `app/services/workflow.py` |
| 5 | API | `POST /api/workflows/runs`、`POST /api/workflows/opportunities/generate`、`POST /api/workflows/events/{id}/triage`、`GET /api/workflows/runs`、`GET /api/workflows/runs/{id}`、`POST .../approve`、`POST .../reject` | `api/routes/workflows.py`（新）、`api/main.py`（注册） |
| 6 | 配置 | `WORKFLOW_APPROVAL_ENABLED`（默认 true）、`WORKFLOW_MAX_PREVIEW_ITEMS`（默认 50） | `app/config.py`、`.env.example` |
| 7 | 页面 | 商业机会中心新增「工作流审批」面板（待审批列表 / 预览候选 / 步骤审计 / 通过 / 驳回）；竞品事件页新增「审批处置」按钮 | `static/app.js`（P07 / P09） |

## 四、验收证据

- 单测 `tests/test_phase4_checkpoint.py`（9 用例）：
  1. pending 期间 `Opportunity` 记录数为 0（准备阶段只读）；
  2. 通过后 `created >= 1`，步骤为 `prepare:done | approval:approved | apply:done`；
  3. 驳回后无机会记录，且不可再次审批（`approve/reject` 返回 None）；
  4. `require_approval=false` 直通，保持原行为；
  5. 未知工作流抛 `ValueError`；
  6. 事件审批通过 → 事件 `acknowledged` + 告警 `acknowledged_at` 回填；
  7. 事件驳回 → 事件 `ignored`；
  8. 不存在事件 → run `failed` 且带错误原因（不崩溃）；
  9. 审批队列按状态过滤正确。
- 真实库实测（SQLite 66 个机会候选）：`POST /api/workflows/opportunities/generate` → run#2 `pending_approval`（preview 66 条）→ `approve` → `completed`，`created=4 / updated=62`，机会总数仍 66（幂等），待审批队列归 0。

## 五、边界与后续

- 审批目前是**单用户操作**（无角色/租户；与 Phase 0 RBAC 结论一致），`actor` 为自由文本留痕；
- 审批通过时按**当前数据重新计算**再落库（预览与落库间数据变动极小），未做快照锁定；
- ~~尚未做 checkpoint 的链路：报告生成、Phase 5–8 Connector 采集~~（**2026-11-16 更新，两句均已过时**）：
  - **报告生成**：已由 LangGraph interrupt 实现 HITL——`run_analysis(require_approval=True)` 停在报告确认断点，`resume_analysis(thread_id, approved)` 通过才执行 Report Agent（`app/agents/graph.py`、`POST /api/analyze/resume`），测试 `test_rag_graph_tools.py` 覆盖 pending/reject/approve 三态；
  - **Connector 采集**：已接入本引擎第四条链路 `connector_sync`——prepare 只读列出目标店铺与连接器状态，质量门校验「无店铺 → supplement_data」「连接器未启用 / 未知平台 → prepare failed」，approve 后才执行 `sync_platform/sync_store` 采集写库（`POST /api/workflows/connectors/{platform}/sync`），测试 `test_phase4_checkpoint.py` 新增 6 用例（pending 只读 / approve 执行 / reject 不写 / 质量门 / 未启用 / 未知平台 / 单店参数）。

---

## 六、Phase 4 增强（2026-11-04）

在不改 Agent / 采集链路的前提下，补齐方案 §6.2–§6.3 的四项能力：

| 能力 | 实现 | 位置 |
|---|---|---|
| **统一重试** | `classify_error` 将错误分为 `network / rate_limit / model_timeout / json_parse / database / business`；`_call_with_retry` 按分类重试并写 `step=<prepare/apply>_retry` 审计；业务规则错误不重试 | `app/services/workflow.py` |
| **Conditional Edges** | prepare 后计算 `quality` → `route`（`apply` / `supplement_data`）；不足时 run 直接 `failed`、`current_step=quality_gate`，不进入审批、不落库 | `workflow.py`、`opportunity.py`（preview 增加 `review_coverage`） |
| **证据质量门** | 机会链路：候选为空、平均评论覆盖率 < `WORKFLOW_MIN_EVIDENCE_COVERAGE`、最少证据 < `WORKFLOW_MIN_EVIDENCE_COUNT` 任一不满足即拦截；VOC 链路：待分析数为 0 即拦截 | `workflow.py`、`app/config.py`、`.env.example` |
| **第三条链路：VOC 批量分析** | prepare 只统计待分析/已分析量；approve 后才调用 `voc.analyze_pending_reviews`；新增 `POST /api/workflows/voc/analyze` | `workflow.py`、`api/routes/workflows.py` |

新增配置：

```env
WORKFLOW_MAX_RETRIES=2
WORKFLOW_RETRY_BACKOFF_SECONDS=0.2
WORKFLOW_MIN_EVIDENCE_COVERAGE=0.25
WORKFLOW_MIN_EVIDENCE_COUNT=1
```

新增验收（`tests/test_phase4_checkpoint.py`，共 16 用例，新增 7 条）：

1. 6 类错误分类正确；
2. `prepare` 首次 `TimeoutError` → 自动重试第 2 次成功，留下 `prepare_retry` 审计；
3. 业务错误 `ValueError` 不重试（只调用 1 次，`error_type=business`）；
4. 空候选 → 质量门拦截（`failed`，`route=supplement_data`，零机会落库）；
5. 评论覆盖率不足 → 质量门拦截（理由含「证据不足」）；
6. VOC prepare 只读（不触发分析）→ approve 后才执行 Agent；
7. 无待分析评论 → VOC 质量门拦截，不触发分析。

全量回归：**150 passed**。
