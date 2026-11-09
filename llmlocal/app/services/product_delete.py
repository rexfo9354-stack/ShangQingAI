"""商品深度删除（含关联表）。"""

from __future__ import annotations

import time

from sqlalchemy import delete, or_, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db import commit_with_retry

from app.models.ad import Ad
from app.models.event import CompetitorEvent
from app.models.product import PriceEvent, Product, ProductSnapshot, Variant
from app.models.review import Review, ReviewSnapshot


def _run_delete_product(session: Session, product_id: int) -> bool:
    prod = session.get(Product, product_id)
    if not prod:
        return False

    for ad in session.scalars(select(Ad).where(Ad.product_id == product_id)).all():
        ad.product_id = None
        ad.product_guess = ""
    # 监控事件保留历史，仅解绑商品引用（避免 FK 约束失败）
    for ev in session.scalars(select(CompetitorEvent).where(CompetitorEvent.product_id == product_id)).all():
        ev.product_id = None

    session.execute(delete(ReviewSnapshot).where(ReviewSnapshot.product_id == product_id))
    session.execute(delete(Review).where(Review.product_id == product_id))
    session.execute(delete(ProductSnapshot).where(ProductSnapshot.product_id == product_id))

    variant_ids = list(session.scalars(select(Variant.id).where(Variant.product_id == product_id)).all())
    pe_q = delete(PriceEvent).where(PriceEvent.product_id == product_id)
    if variant_ids:
        pe_q = delete(PriceEvent).where(or_(PriceEvent.product_id == product_id, PriceEvent.variant_id.in_(variant_ids)))
    session.execute(pe_q)
    session.execute(delete(Variant).where(Variant.product_id == product_id))
    session.delete(prod)
    return True


def delete_product_deep(session: Session, product_id: int) -> bool:
    """深度删除商品；SQLite 锁库时自动 rollback 并重试。"""
    last: Exception | None = None
    for attempt in range(12):
        try:
            if _run_delete_product(session, product_id):
                return True
            return False
        except OperationalError as exc:
            last = exc
            session.rollback()
            msg = str(exc).lower()
            if "locked" not in msg and "busy" not in msg:
                raise
            time.sleep(min(2.5, 0.15 * (attempt + 1)))
    if last:
        raise last
    return False
