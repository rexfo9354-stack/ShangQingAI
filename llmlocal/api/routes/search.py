"""§19.3 语义搜索（Embedding 检索）：向量构建与查询。"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.services import embeddings as emb_svc
from app.services import rag as rag_svc

router = APIRouter()


@router.get("/search/semantic")
def semantic(q: str = Query(..., min_length=1), limit: int = Query(10, ge=1, le=30),
             db: Session = Depends(get_db)):
    return emb_svc.semantic_search(db, q, limit=limit)


@router.post("/search/embed")
def build(limit: int = Query(200, ge=1, le=2000), db: Session = Depends(get_db)):
    return emb_svc.ensure_embeddings(db, limit=limit)


@router.get("/search/hybrid")
def hybrid(q: str = Query(..., min_length=1), limit: int = Query(8, ge=1, le=30), db: Session = Depends(get_db)):
    return rag_svc.hybrid_search(db, q, limit=limit)


@router.post("/search/rag/index")
def rag_index(limit: int = Query(80, ge=1, le=500), db: Session = Depends(get_db)):
    chunks = rag_svc.ensure_chunks(db, limit=limit)
    vectors = rag_svc.embed_chunks(db, limit=limit)
    return {**chunks, **vectors}
