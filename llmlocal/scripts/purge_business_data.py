"""清空竞品 / 商品 / 广告 / 评论等业务数据（保留表结构）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import delete, func, select

from app.db import SessionLocal, init_db
from app.models.ad import Ad, AdSnapshot
from app.models.competitor import Category, Competitor, Store
from app.models.product import PriceEvent, Product, ProductSnapshot, Variant
from app.models.review import Review, ReviewSnapshot


def count(session, model) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def main() -> None:
    init_db()
    with SessionLocal() as session:
        before = {
            "competitors": count(session, Competitor),
            "products": count(session, Product),
            "ads": count(session, Ad),
            "reviews": count(session, Review),
        }
        print("清空前:", before)
        if not any(before.values()):
            print("数据库已是空的，无需清理。")
            return

        session.execute(delete(AdSnapshot))
        session.execute(delete(Ad))
        session.execute(delete(ReviewSnapshot))
        session.execute(delete(Review))
        session.execute(delete(ProductSnapshot))
        session.execute(delete(PriceEvent))
        session.execute(delete(Variant))
        session.execute(delete(Product))
        session.execute(delete(Category))
        session.execute(delete(Store))
        session.execute(delete(Competitor))
        session.commit()

        after = {
            "competitors": count(session, Competitor),
            "products": count(session, Product),
            "ads": count(session, Ad),
            "reviews": count(session, Review),
        }
        print("清空后:", after)
        print("完成")


if __name__ == "__main__":
    main()
