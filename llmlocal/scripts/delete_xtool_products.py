"""删除数据库中含 xTool/xtool 关键字的商品及相关数据。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import delete, or_, select

from app.db import SessionLocal, init_db
from app.models.ad import Ad
from app.models.product import PriceEvent, Product, ProductSnapshot, Variant
from app.models.review import Review, ReviewSnapshot


def xtool_product_filter():
    kw = "%xtool%"
    return or_(
        Product.title.ilike(kw),
        Product.vendor.ilike(kw),
        Product.handle.ilike(kw),
        Product.url.ilike(kw),
        Product.description.ilike(kw),
    )


def main() -> None:
    init_db()
    with SessionLocal() as session:
        products = list(session.scalars(select(Product).where(xtool_product_filter())).all())
        if not products:
            print("未找到含 xTool 关键字的商品")
            return

        ids = [p.id for p in products]
        print(f"将删除 {len(ids)} 个商品:")
        for p in products:
            print(f"  - [{p.id}] {p.title} (vendor={p.vendor})")

        # 解除广告关联
        ads = list(session.scalars(select(Ad).where(Ad.product_id.in_(ids))).all())
        for ad in ads:
            ad.product_id = None
            ad.product_guess = ""
        if ads:
            print(f"  解除 {len(ads)} 条广告的商品关联")

        # 评论快照
        rs = session.execute(delete(ReviewSnapshot).where(ReviewSnapshot.product_id.in_(ids)))
        print(f"  删除评论快照 {rs.rowcount or 0} 条")

        # 评论
        rv = session.execute(delete(Review).where(Review.product_id.in_(ids)))
        print(f"  删除评论 {rv.rowcount or 0} 条")

        # 商品快照
        ps = session.execute(delete(ProductSnapshot).where(ProductSnapshot.product_id.in_(ids)))
        print(f"  删除商品快照 {ps.rowcount or 0} 条")

        variant_ids = list(session.scalars(select(Variant.id).where(Variant.product_id.in_(ids))).all())

        # 价格历史
        pe_q = delete(PriceEvent).where(PriceEvent.product_id.in_(ids))
        if variant_ids:
            pe_q = delete(PriceEvent).where(or_(PriceEvent.product_id.in_(ids), PriceEvent.variant_id.in_(variant_ids)))
        pe = session.execute(pe_q)
        print(f"  删除价格记录 {pe.rowcount or 0} 条")

        # 变体
        vt = session.execute(delete(Variant).where(Variant.product_id.in_(ids)))
        print(f"  删除变体 {vt.rowcount or 0} 条")

        # 商品
        pd = session.execute(delete(Product).where(Product.id.in_(ids)))
        print(f"  删除商品 {pd.rowcount or 0} 条")

        session.commit()
        print("完成")


if __name__ == "__main__":
    main()
