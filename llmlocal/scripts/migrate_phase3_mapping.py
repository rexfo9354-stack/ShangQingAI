"""Phase 3 幂等迁移：网站原生分类补字段 + category_mappings + 自动映射种子。

用法：python scripts/migrate_phase3_mapping.py
幂等：重跑不会重复 ALTER TABLE / CREATE TABLE / INSERT。
"""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'llm.db'}")

from app.db import SessionLocal, engine  # noqa: E402
from app.models.competitor import Category  # noqa: E402
from app.models.industry_std import IndustryCategory, CategorySynonym  # noqa: E402
from app.models.mapping import CategoryMapping  # noqa: E402
from sqlalchemy import select, text  # noqa: E402


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def _has_column(conn, table: str, column: str) -> bool:
    cur = conn.execute(text(f"PRAGMA table_info({table})"))
    return any(row[1] == column for row in cur.fetchall())


def _norm(s: str) -> str:
    """归一化：小写+去非字母数字。"""
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


# ---------------------------------------------------------------------------
def main() -> int:
    print("==> Phase 3 迁移：分类补字段 + 自动映射")
    print(f"    DB: {engine.url}")

    # --- Step 1: ALTER categories 表 ---
    with engine.begin() as conn:
        col_defs = [
            ("normalized_name", "VARCHAR(200) DEFAULT ''"),
            ("source_type", "VARCHAR(30) DEFAULT 'crawl'"),
            ("source_record_id", "VARCHAR(80) DEFAULT ''"),
            ("first_seen_at", "DATETIME"),
            ("last_seen_at", "DATETIME"),
            ("status", "VARCHAR(20) DEFAULT 'active'"),
        ]
        added = 0
        for col_name, col_sql in col_defs:
            if not _has_column(conn, "categories", col_name):
                conn.execute(text(f"ALTER TABLE categories ADD COLUMN {col_name} {col_sql}"))
                added += 1
        print(f"    categories ALTER: 新增列 {added}，已存在跳过")

        # normalized_name 索引
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_categories_norm ON categories(normalized_name)"
        ))

    # --- Step 2: 建 category_mappings 表 ---
    CategoryMapping.__table__.create(engine, checkfirst=True)
    print("    category_mappings 表就绪")

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)

        # --- Step 3: 回填 categories ---
        cats = db.scalars(select(Category)).all()
        updated_norm = 0
        for c in cats:
            if not c.normalized_name:
                c.normalized_name = _norm(c.name)
                c.source_type = "crawl"
                updated_norm += 1
        if updated_norm:
            db.commit()
            print(f"    categories.normalized_name 回填 {updated_norm} 行")
        else:
            print("    categories.normalized_name 均已就绪")

        # --- Step 4: 自动映射 ---
        ind_cats = db.scalars(select(IndustryCategory).where(
            IndustryCategory.status == "active"
        )).all()
        syns = db.scalars(select(CategorySynonym)).all()

        syns_by_cat: dict[int, list[CategorySynonym]] = {}
        for s in syns:
            syns_by_cat.setdefault(s.category_id, []).append(s)

        # 已存在的映射
        existing_pairs: set[tuple[int, int]] = set(
            (m.website_category_id, m.industry_category_id)
            for m in db.scalars(select(CategoryMapping)).all()
        )

        inserted_map = 0
        skipped_no_match = 0

        for cat in cats:
            if not cat.normalized_name:
                continue
            q_norm = cat.normalized_name
            q_lower = (cat.name or "").lower()

            candidates: list[tuple[int, str, float, str]] = []
            # (industry_category_id, mapping_type, confidence, evidence)

            # 1) 标准品类 name 精确
            for ic in ind_cats:
                if ic.name.lower() == q_lower:
                    candidates.append((ic.id, "exact_match", 1.0, f"name='{ic.name}' 精确"))
                elif _norm(ic.name) == q_norm and ic.name != cat.name:
                    candidates.append((ic.id, "exact_match", 0.9, f"name='{ic.name}' 归一化匹配"))

            # 2) 同义词精确
            for ic in ind_cats:
                for syn in syns_by_cat.get(ic.id, []):
                    if syn.synonym.lower() == q_lower:
                        candidates.append((
                            ic.id, "synonym_match", 1.0,
                            f"synonym='{syn.synonym}' (type={syn.synonym_type}) 精确",
                        ))
                    elif syn.normalized_synonym and syn.normalized_synonym == q_norm:
                        candidates.append((
                            ic.id, "synonym_match", 0.95,
                            f"synonym='{syn.synonym}' 归一化",
                        ))

            # 3) 关键词路径匹配（分类 path 各段关键词）
            for ic in ind_cats:
                # 检查标准品类 name 是否出现在网站分类 name 中
                if ic.name.lower() in q_lower and ic.name.lower() != q_lower:
                    # 避免同义词已覆盖的重复
                    already = any(c[0] == ic.id for c in candidates)
                    if not already:
                        candidates.append((
                            ic.id, "keyword_path", 0.7,
                            f"网站分类包含 '{ic.name}' 关键词",
                        ))

            # 去重取最高 confidence
            best: dict[int, tuple[int, str, float, str]] = {}
            for cand in candidates:
                ic_id, mtype, conf, ev = cand
                if ic_id not in best or conf > best[ic_id][2]:
                    best[ic_id] = cand

            if not best:
                skipped_no_match += 1
                continue

            for ic_id, (_, mtype, conf, ev) in best.items():
                pair = (cat.id, ic_id)
                if pair in existing_pairs:
                    continue
                # 自动批准规则
                if conf >= 0.9:
                    review_status = "auto_approved"
                else:
                    review_status = "pending"

                cm = CategoryMapping(
                    website_category_id=cat.id,
                    industry_category_id=ic_id,
                    mapping_type=mtype,
                    mapping_method=f"auto_migrate_{mtype}",
                    confidence=conf,
                    review_status=review_status,
                    evidence=ev,
                )
                db.add(cm)
                existing_pairs.add(pair)
                inserted_map += 1

        db.commit()
        print(f"    自动映射：新插入 {inserted_map}，无匹配跳过 {skipped_no_match}")

        # --- 汇总 ---
        m_count = len(db.scalars(select(CategoryMapping)).all())
        approved = len(db.scalars(select(CategoryMapping).where(
            CategoryMapping.review_status.in_(["auto_approved", "approved"])
        )).all())
        pending = len(db.scalars(select(CategoryMapping).where(
            CategoryMapping.review_status == "pending"
        )).all())
        print(f"==> Phase 3 迁移完成：category_mappings={m_count}（approved={approved}, pending={pending}）")
        return 0

    except Exception as exc:
        db.rollback()
        print(f"ERROR: {exc}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
