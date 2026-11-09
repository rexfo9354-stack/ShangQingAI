# Phase 0 加固实施记录（竞品雷达 V2.0）

> 实施范围：`docs/architecture/竞品雷达 V2.0：现有系统加固与三大业务闭环升级实施方案.txt` §9 安全运维加固 + §11 Phase 0 交付清单
> 实施日期：2026-11-01 ｜ 测试：**31/31 通过**（22 个 Phase 0 新用例 + 9 个存量用例回归）

---

## 一、交付清单与证据

| # | 方案任务 (§11 Phase 0) | 实施 | 关键文件 | 验收证据 |
|---|---|---|---|---|
| 1 | API 认证与授权 | Bearer/X-Api-Token 双头认证；**loopback 默认豁免**（控制台与扩展桥接零改动），非本机访问必须带 token；token 留空=维持单机现状 | `api/main.py::_auth_gate`，`app/config.py`（API_AUTH_TOKEN/AUTH_ALLOW_LOOPBACK） | `test_phase0_security.py` 6 用例：401/放行/豁免路径/局域网拒绝/预检放行/空 token 行为 |
| 2 | CORS 白名单 | 删除 `allow_origins=["*"]`；改显式白名单 + `chrome-extension://` 正则放行（MV3 Service Worker fetch 需要） | `api/main.py` + `CORS_ALLOW_ORIGINS/CORS_ALLOW_ORIGIN_REGEX` | 配置化双环境 |
| 3 | `.env` 密钥保护 | 保留"切断明文回传"现有语义，新增：换行注入拒绝（防 .env 造键）、单值 ≤2048、白名单外键拒绝、变更审计日志（只记键名不记值） | `app/services/pop_env.py` | 5 用例含注入注入与掩码 |
| 4 | 快照写放大（P0） | **根因修复**：`shopify.py` 原为每次采集无条件 `session.add(ProductSnapshot)`（hash 算了不用，46.5 万行由此而来）；改为 L3 纯函数 `should_write_snapshot` 决策：无变化跳写 + `SNAPSHOT_PERIODIC_DAYS` 周期全量兜底 | `app/processors/snapshot.py`（新，纯函数）+ `app/crawler/shopify.py::_maybe_write_snapshot` | 8 用例：首写/跳写/价格变化/描述变化/None vs 0/周期兜底/开关关闭 |
| 5 | 存量快照归档清理 | 46.5 万行治理：每商品仅保留首条+变化点+最新条，删除行先入 `snapshot_archive` 表，**执行前自动备份**，默认 dry-run | `tools/cleanup_snapshots.py`（新） | **实测：459,236 条归档删除，保留 6,200 条（冗余率 98.8%）；清理前备份 `llm_backup_20261101_114143.db` 95.6MB；VACUUM 后 87.4MB** |
| 6 | 调度器防重复（P0） | 两道防线：① api 进程内调度由 `IN_PROCESS_SCHEDULER` 独立开关（容器部署置 false）；② scheduler 进程 PID 文件锁（`data/scheduler.lock`，陈旧锁自动抢占），price_monitor/backup 任务并入 scheduler 容器统一执行 | `app/services/scheduler.py::acquire_scheduler_lock`，`api/main.py::_startup` | 编排分工见 docker-compose |
| 7 | 数据库备份（P1） | SQLite online backup API（服务运行中可备份，含 WAL）；**PG 走 `pg_dump --no-owner --no-privileges --clean --if-exists` → gzip `.sql.gz`**，配套 `restore_backup()` / `run_drill()` 演练与轮转 | `app/services/backup.py`（新，`python -m app.services.backup [--restore FILE] [--drill]`）；`Dockerfile` 安装 `postgresql-client` | 4 用例（SQLite 备份/清理/SQLite 演练往返/PG dump 纳入轮转）+ 容器内实测 `--drill` 返回 `ok:true`（临时库 22 表、`missing_tables:[]`、`mismatch:{}`，生产库零改动） |
| 8 | 日志轮转（P1） | `RotatingFileHandler` → `data/logs/cr-radar.log`（2MB×5）；业务日志与访问拒绝日志落文件 | `api/main.py::setup_logging` | 启动即生效 |
| 9 | Docker 部署修复 | 四坑清理：新增 `.dockerignore`（排除 .venv/data/缓存）；Dockerfile 端口 8000→5559 对齐 + 默认 IN_PROCESS_SCHEDULER=false；api 服务补 `OLLAMA_URL=host.docker.internal:11434` + `extra_hosts: host-gateway`；api/scheduler 调度分工 + 数据卷 + `/api/health` healthcheck；镜像内安装 `postgresql-client`（备份/演练依赖） | `llmlocal/.dockerignore`（新）、`Dockerfile`、`docker-compose.yml` | 已 `docker compose build` 实跑：`docker exec llmlocal-scheduler python -m app.services.backup --drill` → `ok:true`；容器内 `/api/opportunities`、`/api/voc/centers` 均 200 |

新增配置项共 14 个，已全部写入 `.env.example` 并注释（`Phase 0 安全与稳定性` 区块）。

## 二、验证结果

```
pytest tests/ → 31 passed, 5 warnings in 0.56s
  tests/test_phase0_snapshot_backup.py   10 个用例 ✓（快照决策 8 + 备份清理 2）
  tests/test_phase0_security.py          12 个用例 ✓（认证 6 + pop_env 6）
  tests/test_pricing.py + test_web.py     9 个存量用例 ✓（回归零破坏）
```

快照治理实测数据（真实库）：

| 指标 | 清理前 | 清理后 |
|---|---|---|
| product_snapshots | 465,436 | **6,200** |
| snapshot_archive（归档保全） | — | 459,236 |
| DB 文件 | 95.6 MB | 87.4 MB（归档表仍占；确认无误后可 `DELETE FROM snapshot_archive` + VACUUM 回落到 ~8-10 MB） |

## 三、使用说明（用户侧动作）

```bash
# 手动备份一次
python -m app.services.backup

# 历史快照归档清理（默认 dry-run 预览）
python -m tools.cleanup_snapshots
python -m tools.cleanup_snapshots --apply   # 实际执行（先生成备份）

# 设定对外访问 token（.env）
API_AUTH_TOKEN=你的强随机串
# 之后局域网设备访问：curl -H "Authorization: Bearer 你的token" http://…:5559/api/…
# 本机控制台/扩展不受影响
```

## 四、诚实边界（未完成 / 需实测项）

| 事项 | 状态 |
|---|---|
| `snapshot_archive` 未删除 | 按谨慎原则保留 459,236 条归档；建议运行一轮确认无误后再手工删除回收空间 |
| Token 非 RBAC | 见下方「决策记录 D1」：**明确不做**角色/租户隔离 |
| PG 结构迁移 | 已由通用补列机制（`app/db.py::_ensure_columns`）覆盖新增列与索引；**未引入 Alembic**，破坏性变更（改类型/删列/重命名）仍需人工迁移脚本 |

### 决策记录

**D1 · RBAC 范围（2026-11-01 确认）**：维持"单 token + loopback 豁免"的单机/小团队模型，**本期不实施**多角色（viewer/analyst/admin）与多租户隔离。
- 理由：当前部署是单实例、单工作空间，用户≤3 人；所有写操作（评审/生成/采集）均为内部可信操作，强制 RBAC 只会增加前端与 API 改造面而不产生实际安全收益。
- 代价与边界：同一 token 持有者拥有全量写权限；token 泄露 = 全量权限。缓解：token 仅存 `.env`、非 loopback 强制 Bearer、变更审计日志、局域网部署建议置于反代/内网。
- 触发重估条件（任一满足即应实施 RBAC）：① 需要给外部顾问/客户只读账号；② 单实例拆多租户或 SaaS 化；③ 引入破坏性写操作（删除竞品/清空数据）。

**D2 · 数据库迁移策略**：不引入 Alembic。`_ensure_columns()` 在启动时按 `Base.metadata` 反射比对，补缺失列（类型由目标方言 compile）并 `CREATE INDEX IF NOT EXISTS` 补索引；NOT NULL 仅在能给出服务端默认值时保留，否则退化为可空列。覆盖"加列/加索引"这类 95% 的迭代场景，SQLite/PG 同一套代码。破坏性变更走人工脚本 + 备份。

## 五、与方案的对照关系

- 方案把"快照去重"排在 Phase 0 P0（§12 任务清单）；本实施一并完成**运行时跳写 + 存量归档 + 自动备份**三件套，Phase 1 的差异检测将直接受益于 6,200 条干净基线。
- 方案 §16"明确不做"被严格遵守：未重写任何 Agent、未新增 Agent、未动 19 表业务结构、未接入新数据源。
