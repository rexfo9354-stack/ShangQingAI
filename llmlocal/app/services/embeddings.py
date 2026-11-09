"""§19.3 Embedding 检索：bge-m3 向量构建 + 语义搜索。

存储与相似度按方言分层：
- SQLite：embeddings.vector_json 文本列 + Python 余弦（本地数据量级足够精确）；
- PostgreSQL：首次使用时幂等升级为 pgvector（CREATE EXTENSION → vector 列 → 回填 → HNSW 索引），
  写路径同步写 vector 列，检索走 `<=>` 余弦距离排序；扩展不可用时诚实回退 Python 路径。
云端 provider 未启用 embedding 时诚实降级（available=False），不静默报错。
"""

from __future__ import annotations

import json
import logging
import math

from sqlalchemy import bindparam, select, text
from sqlalchemy.orm import Session

from app.config import get_config
from app.llm import get_llm
from app.llm.ollama_client import LLMUnavailable
from app.models.competitor import Competitor, Store
from app.models.product import Product
from app.models.review import Review
from app.models.web import Embedding

log = logging.getLogger(__name__)

_pg_ready: dict[int, int | None] = {}   # engine id → vector 列维度（None=不可用/非 PG）


def _is_pg(db: Session) -> bool:
    return db.bind is not None and db.bind.dialect.name == "postgresql"


def upgrade_to_pgvector(db: Session, default_dim: int = 1024) -> dict:
    """PG 专属幂等升级：vector 扩展 + vector(dim) 列 + 回填 + HNSW 余弦索引。

    SQLite 或任一 DDL 失败时安全降级（返回 upgraded=False），不影响 vector_json 主路径。
    """
    if not _is_pg(db):
        return {"upgraded": False, "reason": "sqlite"}
    key = id(db.bind)
    if key in _pg_ready:
        return {"upgraded": _pg_ready[key] is not None, "dim": _pg_ready[key], "cached": True}
    dim: int | None = None
    try:
        db.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        col = db.execute(text(
            "SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
            "JOIN pg_class c ON c.oid = a.attrelid "
            "WHERE c.relname = 'embeddings' AND a.attname = 'vector' AND a.attnum > 0"
        )).scalar()
        if col is None:
            dim = db.scalar(select(Embedding.dim).where(Embedding.dim > 0)
                            .order_by(Embedding.id.desc()).limit(1)) or default_dim
            db.execute(text(f"ALTER TABLE embeddings ADD COLUMN vector vector({dim})"))
        else:                                   # 已存在：解析 vector(1024) 的维度
            dim = int(col[len("vector("):-1]) if col.startswith("vector(") else default_dim
        db.execute(text(
            "UPDATE embeddings SET vector = vector_json::vector "
            "WHERE vector IS NULL AND dim = :dim AND vector_json LIKE '[%'"
        ), {"dim": dim})
        db.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_embeddings_vector_hnsw "
            "ON embeddings USING hnsw (vector vector_cosine_ops)"
        ))
        db.commit()
    except Exception as exc:                    # 扩展缺失/权限不足等：诚实降级
        log.warning("pgvector 升级失败，回退 Python 余弦：%s", exc)
        db.rollback()
        dim = None
    _pg_ready[key] = dim
    return {"upgraded": dim is not None, "dim": dim}


def _vector_dim(db: Session) -> int | None:
    """返回可用 vector 列维度；不可用返回 None（首次调用时触发幂等升级）。"""
    if not _is_pg(db):
        return None
    key = id(db.bind)
    if key not in _pg_ready:
        upgrade_to_pgvector(db)
    return _pg_ready.get(key)


def _vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.8g}" for x in vec) + "]"


def _embed_model() -> str:
    return get_config().ollama_embed_model  # 默认 bge-m3


def _product_text(p: Product) -> str:
    try:
        tags = " ".join(json.loads(p.tags or "[]"))[:200]
    except (ValueError, TypeError):
        tags = ""
    return f"{p.title} {p.product_type or ''} {tags}".strip()[:800]


def _review_text(r: Review) -> str:
    return f"{r.title or ''} {r.content or ''}".strip()[:800]


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _ensure_for(db: Session, model_cls, kind: str, model: str, text_fn, limit: int) -> int:
    if limit <= 0:
        return 0
    # 反连接取「尚无该模型向量」的行：按 id 正序推进，保证全量补建不因窗口固定而停滞
    embedded_ids = select(Embedding.entity_id).where(
        Embedding.entity_type == kind, Embedding.model == model
    )
    todo = db.scalars(
        select(model_cls)
        .where(model_cls.id.not_in(embedded_ids))
        .order_by(model_cls.id)
        .limit(limit)
    ).all()
    if not todo:
        return 0
    vectors = get_llm().embed([text_fn(r) for r in todo])
    vdim = _vector_dim(db)                                  # PG + pgvector 可用时同步写 vector 列
    for row, vec in zip(todo, vectors):
        emb = Embedding(entity_type=kind, entity_id=row.id, model=model,
                        vector_json=json.dumps(vec), dim=len(vec))
        db.add(emb)
        db.flush()
        if vdim and len(vec) == vdim:
            db.execute(text("UPDATE embeddings SET vector = CAST(:v AS vector) WHERE id = :id"),
                       {"v": _vector_literal(vec), "id": emb.id})
    db.commit()
    return len(todo)


def ensure_embeddings(db: Session, kinds=("product", "review"), limit: int = 200) -> dict:
    """为缺向量的实体补建 embedding（幂等，按 entity+model 去重）。"""
    model = _embed_model()
    try:
        embedded = 0
        if "product" in kinds:
            embedded += _ensure_for(db, Product, "product", model, _product_text, limit)
        if "review" in kinds:
            embedded += _ensure_for(db, Review, "review", model, _review_text, max(limit - embedded, 0))
        return {"available": True, "embedded": embedded, "model": model}
    except LLMUnavailable as exc:
        return {"available": False, "embedded": 0, "model": model, "detail": str(exc)}


def _hydrate(db: Session, score: float, e: Embedding) -> dict:
    base = {"kind": e.entity_type, "id": e.entity_id, "score": round(score, 4)}
    if e.entity_type == "product":
        p = db.get(Product, e.entity_id)
        if not p:
            return {**base, "title": "（已删除商品）", "snippet": ""}
        store = db.get(Store, p.store_id) if p.store_id else None
        comp = db.get(Competitor, store.competitor_id) if store else None
        return {**base, "title": p.title,
                "snippet": f"${p.price or 0} · {comp.name if comp else ''}",
                "competitor_id": comp.id if comp else None}
    r = db.get(Review, e.entity_id)
    if not r:
        return {**base, "title": "（已删除评论）", "snippet": ""}
    return {**base, "title": (r.title or (r.content or "")[:40]),
            "snippet": f"{r.rating}★ · {(r.content or '')[:80]}",
            "product_id": r.product_id}


def semantic_search(db: Session, query: str, kinds=("product", "review"), limit: int = 10) -> dict:
    """向量语义搜索：query 与索引余弦相似度排序，返回商品/评论混合结果。

    PG + pgvector 可用时走 `<=>` 距离 + HNSW 索引；否则 Python 余弦全量排序。
    """
    model = _embed_model()
    try:
        qvec = get_llm().embed([query.strip()[:800]])[0]
    except LLMUnavailable as exc:
        return {"available": False, "model": model, "detail": str(exc), "results": []}
    vdim = _vector_dim(db)
    if vdim and len(qvec) == vdim:
        stmt = text(
            "SELECT id, entity_type, entity_id, 1 - (vector <=> CAST(:q AS vector)) AS score "
            "FROM embeddings WHERE entity_type IN :kinds AND model = :model AND vector IS NOT NULL "
            "ORDER BY vector <=> CAST(:q AS vector) LIMIT :lim"
        ).bindparams(bindparam("kinds", expanding=True))
        rows = db.execute(stmt, {"q": _vector_literal(qvec), "kinds": list(kinds),
                                 "model": model, "lim": max(1, limit)}).mappings().all()
        total = db.scalar(text("SELECT count(*) FROM embeddings WHERE model = :m"), {"m": model}) or 0
        return {"available": True, "model": model, "indexed": total, "engine": "pgvector",
                "results": [_hydrate(db, float(r["score"]),
                                     Embedding(id=r["id"], entity_type=r["entity_type"],
                                               entity_id=r["entity_id"]))
                            for r in rows if r["score"] and r["score"] > 0]}
    rows = db.scalars(select(Embedding).where(Embedding.entity_type.in_(kinds), Embedding.model == model)).all()
    scored = [(s, e) for e in rows if (s := _cosine(qvec, json.loads(e.vector_json or "[]"))) > 0]
    scored.sort(key=lambda x: x[0], reverse=True)
    return {"available": True, "model": model, "indexed": len(rows),
            "engine": "python",
            "results": [_hydrate(db, s, e) for s, e in scored[:limit]]}
