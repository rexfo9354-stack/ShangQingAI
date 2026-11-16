"""Phase 1 行业品类标准库 RESTful API —— /api/v1/industries · categories · synonyms · attributes"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models.industry_std import (
    CategoryAttribute,
    CategorySynonym,
    Industry,
    IndustryCategory,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic 模型（输入/输出）
# ---------------------------------------------------------------------------
class IndustryOut(BaseModel):
    id: int
    code: str
    name: str
    name_en: str = ""
    description: str = ""
    status: str = "active"

    class Config:
        from_attributes = True


class IndustryIn(BaseModel):
    code: str
    name: str
    name_en: str = ""
    description: str = ""


class CategoryOut(BaseModel):
    id: int
    industry_id: int
    parent_id: int | None = None
    code: str
    name: str
    name_en: str = ""
    slug: str = ""
    level: int
    path: str = ""
    description: str = ""
    status: str = "active"
    sort_order: int = 0

    class Config:
        from_attributes = True


class CategoryTreeNode(CategoryOut):
    children: list["CategoryTreeNode"] = []


# 延迟声明自引用类型
CategoryTreeNode.update_forward_refs()


class CategoryIn(BaseModel):
    industry_id: int
    parent_id: int | None = None
    code: str
    name: str
    name_en: str = ""
    slug: str = ""
    description: str = ""


class CategoryUpdate(BaseModel):
    name: str | None = None
    name_en: str | None = None
    slug: str | None = None
    description: str | None = None
    status: str | None = None
    parent_id: int | None = None


class SynonymOut(BaseModel):
    id: int
    category_id: int
    locale: str
    synonym: str
    normalized_synonym: str = ""
    synonym_type: str = "alias"
    source: str = "seed"

    class Config:
        from_attributes = True


class SynonymIn(BaseModel):
    category_id: int
    locale: str = "en"
    synonym: str
    synonym_type: str = "alias"
    source: str = "api"


class AttributeOut(BaseModel):
    id: int
    category_id: int
    attribute_code: str
    name: str
    data_type: str = "string"
    unit: str = ""
    is_required: bool = False
    is_filterable: bool = True

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Industries
# ---------------------------------------------------------------------------
@router.get("/industries", response_model=list[IndustryOut])
def list_industries(status: str | None = Query(None), db: Session = Depends(get_db)):
    stmt = select(Industry)
    if status:
        stmt = stmt.where(Industry.status == status)
    return db.scalars(stmt.order_by(Industry.id)).all()


@router.get("/industries/{industry_id}", response_model=IndustryOut)
def get_industry(industry_id: int, db: Session = Depends(get_db)):
    ind = db.get(Industry, industry_id)
    if ind is None:
        raise HTTPException(404, f"industry {industry_id} not found")
    return ind


@router.post("/industries", response_model=IndustryOut, status_code=201)
def create_industry(body: IndustryIn, db: Session = Depends(get_db)):
    existing = db.scalar(select(Industry).where(Industry.code == body.code))
    if existing:
        raise HTTPException(409, f"industry code '{body.code}' already exists")
    ind = Industry(**body.model_dump())
    db.add(ind)
    db.commit()
    db.refresh(ind)
    return ind


# ---------------------------------------------------------------------------
# Categories · flat 与 tree 两种返回
# ---------------------------------------------------------------------------
def _build_tree(cats: list[IndustryCategory]) -> list[CategoryTreeNode]:
    by_id: dict[int, CategoryTreeNode] = {}
    roots: list[CategoryTreeNode] = []
    for c in cats:
        node = CategoryTreeNode.model_validate(c)
        node.children = []
        by_id[node.id] = node
    for c in cats:
        node = by_id[c.id]
        if c.parent_id and c.parent_id in by_id:
            by_id[c.parent_id].children.append(node)
        else:
            roots.append(node)
    # 每个层级按 sort_order + id 稳定排序
    def _sort(nodes: list[CategoryTreeNode]):
        nodes.sort(key=lambda n: (n.sort_order, n.id))
        for n in nodes:
            _sort(n.children)

    _sort(roots)
    return roots


@router.get("/industries/{industry_id}/categories", response_model=list[CategoryTreeNode])
def list_industry_categories(
    industry_id: int,
    tree: bool = Query(True, description="true→树状返回，false→扁平列表"),
    db: Session = Depends(get_db),
):
    ind = db.get(Industry, industry_id)
    if ind is None:
        raise HTTPException(404, f"industry {industry_id} not found")
    cats = db.scalars(
        select(IndustryCategory).where(IndustryCategory.industry_id == industry_id)
    ).all()
    if not tree:
        return [CategoryTreeNode.model_validate(c) for c in cats]
    return _build_tree(cats)


@router.get("/categories/{category_id}", response_model=CategoryOut)
def get_category(category_id: int, db: Session = Depends(get_db)):
    cat = db.get(IndustryCategory, category_id)
    if cat is None:
        raise HTTPException(404, f"category {category_id} not found")
    return cat


@router.post("/categories", response_model=CategoryOut, status_code=201)
def create_category(body: CategoryIn, db: Session = Depends(get_db)):
    ind = db.get(Industry, body.industry_id)
    if ind is None:
        raise HTTPException(400, f"industry {body.industry_id} not found")
    existing = db.scalar(
        select(IndustryCategory).where(
            IndustryCategory.industry_id == body.industry_id,
            IndustryCategory.code == body.code,
        )
    )
    if existing is not None:
        raise HTTPException(409, f"category code '{body.code}' already in industry")
    cat = IndustryCategory(level=1, path="", **body.model_dump())
    db.add(cat)
    db.commit()
    db.refresh(cat)
    # 若有 parent 自动补 level + path
    if body.parent_id:
        parent = db.get(IndustryCategory, body.parent_id)
        if parent and parent.industry_id == body.industry_id:
            cat.level = parent.level + 1
            cat.path = f"{parent.path}/{cat.id}" if parent.path else f"{parent.id}/{cat.id}"
            db.commit()
            db.refresh(cat)
    else:
        cat.path = str(cat.id)
        db.commit()
        db.refresh(cat)
    return cat


@router.put("/categories/{category_id}", response_model=CategoryOut)
def update_category(category_id: int, body: CategoryUpdate, db: Session = Depends(get_db)):
    cat = db.get(IndustryCategory, category_id)
    if cat is None:
        raise HTTPException(404, f"category {category_id} not found")
    for field in ("name", "name_en", "slug", "description", "status", "parent_id"):
        new_val = getattr(body, field)
        if new_val is not None:
            setattr(cat, field, new_val)
    db.commit()
    db.refresh(cat)
    return cat


# ---------------------------------------------------------------------------
# Synonyms
# ---------------------------------------------------------------------------
@router.get("/categories/{category_id}/synonyms", response_model=list[SynonymOut])
def list_synonyms(category_id: int, db: Session = Depends(get_db)):
    cat = db.get(IndustryCategory, category_id)
    if cat is None:
        raise HTTPException(404, f"category {category_id} not found")
    return db.scalars(
        select(CategorySynonym)
        .where(CategorySynonym.category_id == category_id)
        .order_by(CategorySynonym.locale, CategorySynonym.synonym)
    ).all()


@router.post("/categories/{category_id}/synonyms", response_model=SynonymOut, status_code=201)
def create_synonym(category_id: int, body: SynonymIn, db: Session = Depends(get_db)):
    cat = db.get(IndustryCategory, category_id)
    if cat is None:
        raise HTTPException(404, f"category {category_id} not found")
    body.category_id = category_id
    norm = (body.synonym or "").lower().strip()
    existing = db.scalar(
        select(CategorySynonym).where(
            CategorySynonym.category_id == category_id,
            CategorySynonym.locale == body.locale,
            CategorySynonym.synonym == body.synonym,
        )
    )
    if existing:
        raise HTTPException(409, "synonym already exists")
    syn = CategorySynonym(normalized_synonym=norm, **body.model_dump())
    db.add(syn)
    db.commit()
    db.refresh(syn)
    return syn


@router.delete("/categories/synonyms/{synonym_id}", status_code=204)
def delete_synonym(synonym_id: int, db: Session = Depends(get_db)):
    syn = db.get(CategorySynonym, synonym_id)
    if syn is None:
        raise HTTPException(404, f"synonym {synonym_id} not found")
    db.delete(syn)
    db.commit()


# ---------------------------------------------------------------------------
# Attributes
# ---------------------------------------------------------------------------
@router.get("/categories/{category_id}/attributes", response_model=list[AttributeOut])
def list_attributes(category_id: int, db: Session = Depends(get_db)):
    cat = db.get(IndustryCategory, category_id)
    if cat is None:
        raise HTTPException(404, f"category {category_id} not found")
    return db.scalars(
        select(CategoryAttribute)
        .where(CategoryAttribute.category_id == category_id)
        .order_by(CategoryAttribute.attribute_code)
    ).all()


# ---------------------------------------------------------------------------
# 工具：按同义词查找标准品类（Phase 3 自动映射的核心能力先暴露出来）
# ---------------------------------------------------------------------------
class CategoryMatchOut(BaseModel):
    category_id: int
    category_name: str
    category_code: str
    industry_id: int
    match_type: str  # exact / normalized / partial
    matched_synonym: str
    confidence: float


@router.get("/categories/match", response_model=list[CategoryMatchOut], include_in_schema=False)
@router.get("/category-matches", response_model=list[CategoryMatchOut])
def match_category(
    q: str = Query(..., min_length=1, description="要匹配的网站原生分类名，如 'Brake Pads'"),
    industry_id: int | None = Query(None, description="限定行业（可选）"),
    db: Session = Depends(get_db),
):
    """给定一个原始分类名，返回按同义词精确/归一化匹配到的标准品类。

    Phase 3 自动映射流程（§5.4）用这个端点作为候选生成基础。
    """
    import re

    def _norm(s: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", (s or "").lower())

    q_norm = _norm(q)
    cats = db.scalars(select(IndustryCategory)).all()
    results: list[CategoryMatchOut] = []

    # 1) 标准品类自身 name 精确 / 归一化
    for c in cats:
        if industry_id is not None and c.industry_id != industry_id:
            continue
        if c.name.lower() == q.lower():
            results.append(
                CategoryMatchOut(
                    category_id=c.id,
                    category_name=c.name,
                    category_code=c.code,
                    industry_id=c.industry_id,
                    match_type="exact",
                    matched_synonym=c.name,
                    confidence=1.0,
                )
            )
        elif _norm(c.name) == q_norm and c.name != q:
            results.append(
                CategoryMatchOut(
                    category_id=c.id,
                    category_name=c.name,
                    category_code=c.code,
                    industry_id=c.industry_id,
                    match_type="normalized",
                    matched_synonym=c.name,
                    confidence=0.9,
                )
            )

    # 2) 同义词精确 / 归一化
    syns = db.scalars(select(CategorySynonym)).all()
    for s in syns:
        cat = next((c for c in cats if c.id == s.category_id), None)
        if cat is None:
            continue
        if industry_id is not None and cat.industry_id != industry_id:
            continue
        if s.synonym.lower() == q.lower():
            results.append(
                CategoryMatchOut(
                    category_id=cat.id,
                    category_name=cat.name,
                    category_code=cat.code,
                    industry_id=cat.industry_id,
                    match_type="exact",
                    matched_synonym=s.synonym,
                    confidence=1.0,
                )
            )
        elif s.normalized_synonym and s.normalized_synonym == q_norm:
            results.append(
                CategoryMatchOut(
                    category_id=cat.id,
                    category_name=cat.name,
                    category_code=cat.code,
                    industry_id=cat.industry_id,
                    match_type="normalized",
                    matched_synonym=s.synonym,
                    confidence=0.95,
                )
            )

    # 去重（同 category_id 同 match_type 取最高 confidence）
    seen: dict[tuple[int, str], CategoryMatchOut] = {}
    for r in results:
        key = (r.category_id, r.match_type)
        if key not in seen or r.confidence > seen[key].confidence:
            seen[key] = r
    # 同 category_id 不同 match_type 时保留 confidence 最高的那条
    best_by_cat: dict[int, CategoryMatchOut] = {}
    for r in seen.values():
        existing = best_by_cat.get(r.category_id)
        if existing is None or r.confidence > existing.confidence:
            best_by_cat[r.category_id] = r
    return sorted(best_by_cat.values(), key=lambda r: -r.confidence)
