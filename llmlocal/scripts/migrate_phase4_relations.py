"""Phase 4 幂等迁移：product_category_relations 建表 + 从 crawl_collections 回填。

用法：python scripts/migrate_phase4_relations.py
幂等：重跑不重复建表、不重复回填（以有效关系唯一性判断）。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'llm.db'}")

from sqlalchemy import select  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.models.competitor import Category  # noqa: E402
from app.models.product import Product  # noqa: E402
from app.models.mapping import CategoryMapping  # noqa: E402
from app.models.stats import ProductCategoryRelation  # noqa: E402


def _parse_collections(raw: str | None) -> list[str]:
    try:
        names = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(names, list):
        return []
    return [str(n).strip() for n in names if str(n).strip()]


def main() -> int:
    print("==> Phase 4 迁移：商品-品类关系")
    print(f"    DB: {engine.url}")

    # 1) 建表
    from app.models.stats import (
        MarketCategoryStatSnapshot,
        WebsiteCategoryStatSnapshot,
        WebsiteStatSnapshot,
    )

    ProductCategoryRelation.__table__.create(engine, checkfirst=True)
    WebsiteCategoryStatSnapshot.__table__.create(engine, checkfirst=True)
    WebsiteStatSnapshot.__table__.create(engine, checkfirst=True)
    MarketCategoryStatSnapshot.__table__.create(engine, checkfirst=True)
    print("    4 张表就绪")

    db = SessionLocal()
    try:
        # 2) 已有有效关系集合（幂等）
        existing: set[tuple[int, int]] = set(
            (r.product_id, r.website_category_id)
            for r in db.scalars(
                select(ProductCategoryRelation).where(ProductCategoryRelation.valid_to.is_(None))
            ).all()
        )

        # 3) 已审核映射：website_category_id → (industry_category_id, mapping_id)
        mappings = db.scalars(
            select(CategoryMapping).where(
                CategoryMapping.review_status.in_(["approved", "auto_approved"])
            )
        ).all()
        map_by_cat: dict[int, tuple[int | None, int]] = {
            m.website_category_id: (m.industry_category_id, m.id) for m in mappings
        }

        # 4) store_id → {分类名: Category}
        cats = db.scalars(select(Category)).all()
        cats_by_store: dict[int, dict[str, Category]] = {}
        for c in cats:
            name = (c.name or "").strip()
            if name:
                cats_by_store.setdefault(c.store_id, {})[name] = c

        # 5) 遍历商品回填
        products = db.scalars(select(Product)).all()
        inserted = 0
        no_cat_products = 0
        for p in products:
            names = _parse_collections(p.crawl_collections)
            if not names:
                continue
            store_cats = cats_by_store.get(p.store_id, {})
            matched_any = False
            for name in names:
                cat = store_cats.get(name)
                if cat is None:
                    continue
                matched_any = True
                pair = (p.id, cat.id)
                if pair in existing:
                    continue
                ind_cat_id, mapping_id = map_by_cat.get(cat.id, (None, None))
                db.add(
                    ProductCategoryRelation(
                        product_id=p.id,
                        website_category_id=cat.id,
                        industry_category_id=ind_cat_id,
                        relation_source="crawl_collections",
                        mapping_id=mapping_id,
                        confidence=1.0,
                    )
                )
                existing.add(pair)
                inserted += 1
            if not matched_any:
                no_cat_products += 1

        db.commit()
        print(f"    关系回填：新插入 {inserted}，无匹配分类商品 {no_cat_products}")

        total = len(
            db.scalars(
                select(ProductCategoryRelation).where(ProductCategoryRelation.valid_to.is_(None))
            ).all()
        )
        with_ind = sum(
            1
            for r in db.scalars(
                select(ProductCategoryRelation).where(ProductCategoryRelation.valid_to.is_(None))
            ).all()
            if r.industry_category_id
        )
        print(f"==> Phase 4 迁移完成：有效关系 {total} 条（含标准品类 {with_ind} 条）")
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
