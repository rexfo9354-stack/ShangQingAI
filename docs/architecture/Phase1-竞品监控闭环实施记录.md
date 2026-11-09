# Phase 1 竞品监控闭环实施记录（竞品雷达 V2.0）

> 实施范围：`竞品雷达 V2.0 实施方案` §3 竞品监控与变化预警闭环 + §10.1 事件/告警 API + §11 Phase 1 交付清单
> 实施日期：2026-11-01 ｜ 测试：**49/49 通过**（Phase 1 新增 18 用例；Phase 0 的 22 + 存量 9 回归零破坏）
> 前置：Phase 0 已交付 6,200 条"只含真实变化点"的干净快照基线——本阶段的差异检测直接以它为地基。

---

## 一、闭环全景（数据流）

```
采集（shopify.py upsert_product / sync_shopify_store_prices）
        │  两条路径均汇入 _maybe_write_snapshot ← Phase 0 钩子点，单点覆盖
        ▼
快照跳写决策（Phase 0 纯函数 should_write_snapshot）
        │  内容无变化 → 不写快照、不产事件（写放大已死）
        ▼
变化事件记录（services/competitor_events.record_snapshot_events）
        │  旧快照 vs 新快照逐字段差分（确定性、零 LLM）
        │  同窗去重（EVENT_DEDUP_HOURS=72）→ 防重复事件刷表（§3.7 验收 2）
        ▼
L3 计算层纯函数（processors/events.py）
        │  事件类型 / 严重度分级 / 确定性摘要 —— 全部可单测、可追溯（铁律）
        ▼
两张新表：competitor_events（事件） + alerts（达到阈值的告警）
        ▼
REST API（6 端点）：列表 / 详情 / ack / ignore / 告警列表 / 告警 ack
```

## 二、交付清单与证据

| # | 方案任务（§3 / §11 Phase 1） | 实施 | 关键文件 | 验收证据 |
|---|---|---|---|---|
| 1 | 事件与告警数据模型 | `CompetitorEvent`（类型/旧新值/幅度%/确定性摘要/严重度/状态/去重键）+ `Alert`（事件外键/级/title/content/确认时间）；`delivery_status` 诚实置 `pending`（暂无推送通道） | `app/models/event.py`（新） | 真实库 `init_db` 已建表（0 行干净起点） |
| 2 | 差异计算纯函数（§3.4/§3.5） | `change_pct` / `classify_price_change` / `price_change_severity`（阈值可配 30/15/5%）/ `snapshot_change_events` / `build_change_summary` / `severity_meets` | `app/processors/events.py`（新） | 6 个纯函数用例：幅度、方向、分级边界（30/15/5 恰过线）、摘要恒定、事件序稳定 |
| 3 | 事件落库服务 | 去重窗（同竞品+商品+类型+同摘要的 open 事件 72h 内不重复生成）；告警仅在 `ALERT_MIN_SEVERITY`（默认 medium）及以上生成；首采静默（存量 ≥5 商品的店铺首采不批量 PRODUCT_NEW，防 46k 行噪声）；**不 commit**（与采集方共享事务） | `app/services/competitor_events.py`（新） | 10 个服务用例：去重窗内 3 连采集仅 1 事件 / 73h 后允许再记 / ack 后允许再记 / 静默与放行 / medium 降档不告警 / 不 commit 回滚即空 |
| 4 | 采集层接入（零业务判断） | `_maybe_write_snapshot` 写快照后调用 `record_snapshot_events`， prev_* 全部来自现有 last 快照行；try/except 包裹——**事件故障绝不打断采集**（§3.7「Agent 故障不影响变化计算」同族验收） | `app/crawler/shopify.py`（+钩子） | 钩子在两条采集路径共同出口处；店铺归属缺失时跳过并告警日志 |
| 5 | REST API（§10.1） | `GET /api/competitor-events`（6 个过滤参数）/ `GET /{id}`（含关联告警）/ `POST /{id}/acknowledge` / `POST /{id}/ignore` / `GET /api/alerts`（join 事件 + 仅未确认）/ `POST /api/alerts/{id}/acknowledge` | `api/routes/events.py`（新）+ `api/main.py` 注册 | OpenAPI 实测 6 端点全注册；2 个 API 用例（ack 联动告警确认时间 / 过滤 / 404） |
| 6 | 配置（6 项，已写入 `.env.example`） | `ALERT_MIN_SEVERITY=medium` / `EVENT_DEDUP_HOURS=72` / `PRICE_SEVERITY_{CRITICAL,HIGH,MEDIUM}_PCT=30/15/5` / `EVENTS_QUIET_FIRST_SYNC=true` | `app/config.py` | 阈值降档用例（ALERT_MIN_SEVERITY=high 时 medium 事件不告警） |

## 三、验证结果

```
pytest tests/ → 49 passed, 5 warnings in 0.73s
  tests/test_phase1_events.py    18 个用例 ✓（纯函数 6 + 服务 10 + API 2）
  tests/test_phase0_*.py         22 个用例 ✓（回归）
  tests/test_pricing/web.py       9 个用例 ✓（回归）
```

真实库冒烟：`competitor_events` / `alerts` 两表已创建；API 路由 import + OpenAPI 生成通过。

## 四、事件口径（重要，防止后续误读）

| 事件 | 触发条件 | 默认严重度 | 会告警吗 |
|---|---|---|---|
| `PRICE_DOWN` / `PRICE_UP` | 有效基准价下幅度 >0.05%（<0.05% 视为采集噪声丢弃） | 幅度 ≥30% critical / ≥15% high / ≥5% medium / 其余 low | ≥medium 会 |
| `PRODUCT_NEW` | 商品首次出现快照 | low | 否（low 低于 medium） |
| `PRODUCT_CHANGE` | 标题或描述 hash 变化 | medium | 会 |
| `PRODUCT_DELISTED` | 上次有货 → 本次无货 | medium | 会 |

- 摘要为**确定性生成**（价格数字+百分比进模板），无 LLM 参与——追溯口径与事件本身同源。
- 去重键 = `类型|商品|摘要hash`，与状态 open 绑定：**事件被 ack/ignore 后同窗变化允许再记**（用户已处理过旧结论）。
- 周期性全量快照（`periodic_full`）不产事件——内容未变，只是保活心跳。

## 五、诚实边界（未完成 / 需说明项）

| 事项 | 状态 |
|---|---|
| Agent 变化解释 | 未实施——方案 §3.6 允许事件推理后补；当前事件全部确定性，LLM 解释是纯增益项。后续可在事件详情页按需拉 Agent 分析 |
| 告警推送通道 | `delivery_status=pending`：站内可见，无邮件/webhook 推送（本就无基础设施，诚实标注） |
| 前端事件页 | **已交付**（收尾阶段）：P07 竞品监控事件页（`static/app.js`）——事件类型/严重度/状态过滤、确认/忽略操作、未确认告警面板（告警确认联动） |
| Docker 容器内代码 | **已重建并实测**（收尾阶段）：`docker compose build api scheduler` + `up -d --wait` 四容器全 Healthy；容器内 OpenAPI 实测 Phase 1 端点在线（`/api/competitor-events` 返回空数组，事件从下一轮真实采集开始累积，符合设计） |
| 存量回填 | 未对 6,200 条历史快照回溯生成事件——无"当时是否被看到"的语义，且历史基线已被清理压缩；事件从本次部署后的下一次真实变化开始累积 |
| 价格竞争/告警规则升级（§3.9） | Phase 1 基本盘完成；多竞品价格对照等增强属后续迭代 |

## 六、与 Phase 0 的衔接

- 差异检测读的是**最新一条快照行**（Phase 0 清理后每商品的剩余行都是真实变化点，首条+变化点+最新条），首次接入店铺自动走"首采静默"，不会重演 46k PRODUCT_NEW 噪声;
- `_maybe_write_snapshot` 同时是 Phase 0 跳写与 Phase 1 事件的单点闸口——未来 Phase 2 VOC / Phase 3 机会若需快照事件，也在此扩展，不再新开采集旁路。
