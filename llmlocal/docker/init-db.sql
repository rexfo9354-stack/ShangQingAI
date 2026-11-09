-- pgvector 扩展（§19.3）：为后续 Embedding 向量检索提供 vector 类型与 ivfflat/hnsw 索引
-- 仅在 db 容器首次初始化空数据卷时执行
CREATE EXTENSION IF NOT EXISTS vector;
