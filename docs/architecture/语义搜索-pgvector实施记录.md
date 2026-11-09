# 语义搜索与 pgvector 实施记录（竞品雷达）

> 范围：bge-m3 向量构建 + 商品/评论语义检索；SQLite 本地可用，PostgreSQL 自动升级 pgvector（路线图 §19.3）
> 记录整理：2026-11-09 ｜ 状态：已交付（双存储路径 + 控制台入口 + 9 个向量专项用例）

---

## 一、设计目标

1. **零依赖起步**：默认 SQLite 不要求用户安装 pgvector，检索仍可用；
2. **切换即增强**：`DATABASE_URL` 换成 PostgreSQL 后，首次检索自动升级为 pgvector（扩展 → vector 列 → 回填 → HNSW 索引），无需手工 DDL；
3. **诚实降级**：没有本地 Embedding 引擎（Ollama / bge-m3）或扩展不可用时，接口返回 `available=false` 与原因，不静默返回空结果。

## 二、存储双路径

| 方言 | 写 | 读 | 说明 |
|---|---|---|---|
| SQLite | `embeddings.vector_json`（JSON 文本） | Python 余弦全量排序 | 本地数据量级足够精确，零扩展依赖 |
| PostgreSQL | 同时写 `vector_json` 与 `vector` 列 | `vector <=> query` 距离排序 + HNSW 索引 | `CREATE EXTENSION IF NOT EXISTS vector` 幂等；DDL 失败回退 Python 路径 |

- 向量维度取自库内已有记录（缺省 1024，对应 bge-m3）；查询向量维度与 `vector` 列不一致时自动回退。
- 升级结果按 engine 缓存（`_pg_ready`），同一进程只探测一次。
- 嵌入模型由 `config.ollama_embed_model` 决定（默认 `bge-m3`）。

## 三、关键文件与接口

| 层 | 文件 | 职责 |
|---|---|---|
| 服务 | [embeddings.py](file:///e:/项目/竞品雷达/llmlocal/app/services/embeddings.py) | `ensure_embeddings` 幂等补建；`semantic_search` 双引擎检索；`upgrade_to_pgvector` 幂等升级 |
| 接口 | [search.py](file:///e:/项目/竞品雷达/llmlocal/api/routes/search.py) | `GET /api/search/semantic?q=&limit=`；`POST /api/search/embed?limit=` |
| 模型 | [web.py](file:///e:/项目/竞品雷达/llmlocal/app/models/web.py#L92) | `embeddings`（entity_type/entity_id/model/dim/vector_json；PG 下 `vector` 列由升级 DDL 追加，不映射进 ORM） |
| 前端 | [app.js](file:///e:/项目/竞品雷达/llmlocal/static/app.js#L1376-L1396) | 控制台右栏语义搜索：输入 → 结果列表 → 点击跳 P03/P05；「构建索引」按钮 |

### 检索口径

- 索引实体：`product`（标题/类型/标签/描述）与 `review`（标题/正文），按 `entity_type + entity_id + model` 去重，重复执行只补缺失项。
- 结果混合返回，字段含 `kind` / `id` / `score` / `title` / `snippet`；商品附带所属竞品，评论附带 `product_id`。
- 查询文本截断 800 字符；`limit` 1–30；`score <= 0` 的结果不返回。

## 四、降级与边界

| 场景 | 行为 |
|---|---|
| Ollama 不可用 / 未拉取 bge-m3 | `available=false` + `detail`，控制台显示提示，不抛 500 |
| PostgreSQL 无 vector 扩展或权限不足 | 记录 warning，回退 Python 余弦，检索继续 |
| 维度不一致（换模型后） | 该次查询走 Python 路径，避免 SQL 类型错误 |
| 模型更换 | 旧模型向量保留但按 `model` 过滤，不会混排 |

## 五、验证

| 用例 | 覆盖点 |
|---|---|
| `test_ensure_embeddings_idempotent` | 补建数量、维度落库、重复执行 0 新增 |
| `test_semantic_search_ranks_and_hydrates` | 排序正确、商品/评论回填字段 |
| `test_degrades_when_engine_missing` | 引擎缺失时 `available=false` |
| `test_upgrade_skips_on_sqlite` / `test_upgrade_ddl_and_backfill_on_pg` / `test_upgrade_failure_degrades_honestly` | SQLite 跳过、PG DDL+回填、失败降级 |
| `test_write_path_syncs_vector_column` / `test_search_uses_pgvector_engine` / `test_search_falls_back_when_dim_mismatch` | PG 写路径、`<=>` 检索、维度不一致回退 |

运行方式：

```powershell
llmlocal\.venv\Scripts\python.exe -m pytest llmlocal\tests\test_semantic_search.py llmlocal\tests\test_pgvector.py -q
```
