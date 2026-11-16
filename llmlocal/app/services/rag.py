"""RAG：切分、向量化、关键词 + 向量混合检索、覆盖率重排。

向量不可用时只走关键词腿，并在返回里标明 engine，不把空向量当成命中。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.llm import get_llm
from app.llm.ollama_client import LLMUnavailable
from app.models.ad import Ad
from app.models.product import Product
from app.models.rag import RagChunk
from app.models.review import Review
from app.models.web import Embedding, Report
from app.services.embeddings import _cosine

_CHUNK = 320
_OVERLAP = 48
_RRF_K = 60


def chunk_text(text: str, size: int = _CHUNK, overlap: int = _OVERLAP) -> list[str]:
    """按窗口切分。短文本保持一块；相邻块保留 overlap 个字符。"""
    compact = re.sub(r"\s+", " ", text or "").strip()
    if not compact:
        return []
    if len(compact) <= size:
        return [compact]
    step = max(1, size - overlap)
    out: list[str] = []
    i = 0
    while i < len(compact):
        out.append(compact[i:i + size])
        if i + size >= len(compact):
            break
        i += step
    return out


def tokenize(text: str) -> list[str]:
    raw = (text or "").lower()
    words = re.findall(r"[a-z0-9]+", raw)
    cjk = re.findall(r"[\u4e00-\u9fff]", raw)
    bigrams = [a + b for a, b in zip(cjk, cjk[1:])]
    return words + cjk + bigrams


def keyword_score(query: str, text: str) -> float:
    q = tokenize(query)
    if not q:
        return 0.0
    doc = tokenize(text)
    if not doc:
        return 0.0
    freq: dict[str, int] = {}
    for tok in doc:
        freq[tok] = freq.get(tok, 0) + 1
    hit = sum(freq.get(tok, 0) for tok in q)
    return hit / (len(q) + 0.5 * len(doc) ** 0.5)


def _coverage(query: str, text: str) -> float:
    q = tokenize(query)
    if not q:
        return 0.0
    blob = text or ""
    hit = sum(1 for tok in q if tok and tok in blob.lower())
    return hit / len(q)


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


@dataclass
class _Hit:
    key: str
    parent_type: str
    parent_id: int
    text: str
    chunk_id: int | None = None


def _parent_rows(db: Session, limit: int) -> list[tuple[str, int, str]]:
    rows: list[tuple[str, int, str]] = []
    for p in db.scalars(select(Product).order_by(Product.id.desc()).limit(limit)).all():
        rows.append(("product", p.id, f"{p.title} {p.product_type or ''} {p.description or ''}".strip()))
    for r in db.scalars(select(Review).order_by(Review.id.desc()).limit(limit)).all():
        rows.append(("review", r.id, f"{r.title or ''} {r.content or ''} {r.pain_point or ''}".strip()))
    for a in db.scalars(select(Ad).order_by(Ad.id.desc()).limit(limit)).all():
        rows.append(("ad", a.id, f"{a.headline or ''} {a.body or ''}".strip()))
    for rep in db.scalars(select(Report).order_by(Report.id.desc()).limit(limit)).all():
        rows.append(("report", rep.id, f"{rep.title or ''} {(rep.content_md or '')[:1500]}".strip()))
    return rows


def ensure_chunks(db: Session, limit: int = 80) -> dict:
    """把商品、评论、广告、报告切分入库。正文哈希不变则跳过。"""
    written = 0
    skipped = 0
    for kind, pid, text in _parent_rows(db, limit):
        parts = chunk_text(text)
        digest = _hash(text)
        existing = db.scalars(
            select(RagChunk).where(RagChunk.parent_type == kind, RagChunk.parent_id == pid)
        ).all()
        if existing and all(c.text_hash == digest for c in existing) and len(existing) == len(parts):
            skipped += 1
            continue
        old_ids = [c.id for c in existing]
        if old_ids:
            db.query(Embedding).filter(
                Embedding.entity_type == "chunk", Embedding.entity_id.in_(old_ids)
            ).delete(synchronize_session=False)
            for c in existing:
                db.delete(c)
            db.flush()
        for i, part in enumerate(parts):
            db.add(RagChunk(parent_type=kind, parent_id=pid, chunk_index=i, text_hash=digest, text=part))
            written += 1
    db.commit()
    return {"chunks_written": written, "parents_skipped": skipped}


def embed_chunks(db: Session, limit: int = 64) -> dict:
    """为尚未向量化的片段调用 embedding。模型不可用时保留已切分文本。"""
    ensure_chunks(db, limit=limit)
    pending = db.scalars(select(RagChunk).order_by(RagChunk.id).limit(max(limit * 4, limit))).all()
    have = set(db.scalars(select(Embedding.entity_id).where(Embedding.entity_type == "chunk")).all())
    todo = [c for c in pending if c.id not in have][:limit]
    if not todo:
        return {"available": True, "embedded": 0}
    try:
        vectors = get_llm().embed([c.text[:800] for c in todo])
    except LLMUnavailable as exc:
        return {"available": False, "embedded": 0, "detail": str(exc)}
    model = getattr(get_llm(), "embed_model", None) or "bge-m3"
    for chunk, vec in zip(todo, vectors):
        db.add(Embedding(
            entity_type="chunk", entity_id=chunk.id, model=model,
            vector_json=json.dumps(vec), dim=len(vec),
        ))
    db.commit()
    return {"available": True, "embedded": len(todo), "model": model}


def _stored_hits(db: Session) -> list[_Hit]:
    rows = db.scalars(select(RagChunk).order_by(RagChunk.id.desc()).limit(2000)).all()
    return [_Hit(key=f"c{c.id}", parent_type=c.parent_type, parent_id=c.parent_id, text=c.text, chunk_id=c.id) for c in rows]


def _live_hits(db: Session, limit: int = 80) -> list[_Hit]:
    hits: list[_Hit] = []
    for kind, pid, text in _parent_rows(db, limit):
        for i, part in enumerate(chunk_text(text)[:3]):
            hits.append(_Hit(key=f"{kind}:{pid}:{i}", parent_type=kind, parent_id=pid, text=part))
    return hits


def _rrf(lists: list[list[_Hit]]) -> dict[str, float]:
    scores: dict[str, float] = {}
    for ranked in lists:
        for rank, hit in enumerate(ranked, start=1):
            scores[hit.key] = scores.get(hit.key, 0.0) + 1.0 / (_RRF_K + rank)
    return scores


def hybrid_search(db: Session, query: str, limit: int = 8) -> dict:
    """关键词排名与向量排名做 RRF，再用查询词覆盖率重排。"""
    hits = _stored_hits(db) or _live_hits(db)
    if not hits:
        return {"available": True, "engine": "keyword", "indexed": 0, "results": []}
    by_key = {h.key: h for h in hits}
    kw_ranked = sorted(hits, key=lambda h: keyword_score(query, h.text), reverse=True)
    kw_ranked = [h for h in kw_ranked if keyword_score(query, h.text) > 0][:30]

    vec_ranked: list[_Hit] = []
    engine = "keyword"
    chunk_ids = [h.chunk_id for h in hits if h.chunk_id]
    if chunk_ids:
        try:
            qvec = get_llm().embed([query.strip()[:800]])[0]
            embs = db.scalars(select(Embedding).where(
                Embedding.entity_type == "chunk", Embedding.entity_id.in_(chunk_ids)
            )).all()
            vec_by_id = {e.entity_id: json.loads(e.vector_json or "[]") for e in embs}
            scored = []
            for h in hits:
                vec = vec_by_id.get(h.chunk_id or -1)
                if not vec:
                    continue
                scored.append((_cosine(qvec, vec), h))
            scored.sort(key=lambda x: x[0], reverse=True)
            vec_ranked = [h for s, h in scored if s > 0][:30]
            if vec_ranked:
                engine = "hybrid"
        except LLMUnavailable:
            engine = "keyword"

    lists = [lst for lst in (kw_ranked, vec_ranked) if lst]
    fused = _rrf(lists) if lists else {}
    if not fused and kw_ranked:
        fused = _rrf([kw_ranked])
    ranked_keys = sorted(fused, key=lambda k: fused[k], reverse=True)[: max(limit * 3, limit)]
    peak = max((fused[k] for k in ranked_keys), default=1.0) or 1.0
    rows = []
    for key in ranked_keys:
        hit = by_key[key]
        rrf_n = fused[key] / peak
        score = round(0.75 * rrf_n + 0.25 * _coverage(query, hit.text), 4)
        rows.append({
            "kind": hit.parent_type,
            "id": hit.parent_id,
            "title": hit.text[:40],
            "snippet": hit.text[:160],
            "score": score,
        })
    rows.sort(key=lambda r: r["score"], reverse=True)
    return {"available": True, "engine": engine, "indexed": len(hits), "results": rows[:limit]}
