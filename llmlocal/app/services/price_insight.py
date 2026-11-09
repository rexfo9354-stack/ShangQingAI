"""商品价格时间线：ProductSnapshot / PriceEvent 合并与变动检测。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.product import PriceEvent, Product, ProductSnapshot


def product_price_timeline(session: Session, product_id: int) -> list[dict]:
    """返回按时间排序的价格点（优先 ProductSnapshot，每次插件同步/抓取均记录）。"""
    snaps = session.scalars(
        select(ProductSnapshot)
        .where(ProductSnapshot.product_id == product_id)
        .order_by(ProductSnapshot.crawl_time)
    ).all()
    if snaps:
        return [
            {
                "at": s.crawl_time.isoformat() if s.crawl_time else None,
                "price": s.price,
                "compare_at": s.compare_at_price,
            }
            for s in snaps
        ]
    events = session.scalars(
        select(PriceEvent)
        .where(PriceEvent.product_id == product_id)
        .order_by(PriceEvent.observed_at)
    ).all()
    return [
        {
            "at": e.observed_at.isoformat() if e.observed_at else None,
            "price": e.price,
            "compare_at": e.compare_at_price,
        }
        for e in events
    ]


def product_price_change(timeline: list[dict], current_price: float | None = None) -> dict:
    """基于时间线计算是否变动及涨跌幅度。"""
    if not timeline:
        curr = current_price
        return {
            "price_changed": False,
            "price_delta": 0.0,
            "price_direction": "flat",
            "price_points": 0,
            "first_price": curr,
            "previous_price": curr,
        }

    prices = [float(p["price"]) for p in timeline if p.get("price") is not None]
    unique = len({round(p, 2) for p in prices})
    prev = float(timeline[-2]["price"]) if len(timeline) >= 2 else float(timeline[0]["price"])
    curr = float(current_price) if current_price is not None else float(timeline[-1]["price"])
    delta = round(curr - prev, 2)
    changed = unique > 1 or abs(delta) > 0.004
    direction = "up" if delta > 0.004 else ("down" if delta < -0.004 else "flat")
    return {
        "price_changed": changed,
        "price_delta": delta,
        "price_direction": direction,
        "price_points": len(timeline),
        "first_price": float(timeline[0]["price"]),
        "previous_price": prev,
    }


def competitor_price_trends(session: Session, competitor_id: int) -> dict:
    """竞品下各商品（按 handle 去重）的价格走势与变动摘要。"""
    from app.models.competitor import Store

    prods = session.scalars(
        select(Product)
        .where(
            Product.status == "active",
            Product.store_id.in_(select(Store.id).where(Store.competitor_id == competitor_id)),
        )
        .order_by(Product.handle, Product.id)
    ).all()

    by_handle: dict[str, Product] = {}
    for p in prods:
        key = (p.handle or str(p.id)).lower()
        if key not in by_handle:
            by_handle[key] = p

    items: list[dict] = []
    for p in by_handle.values():
        timeline = product_price_timeline(session, p.id)
        change = product_price_change(timeline, p.price)
        items.append({
            "id": p.id,
            "title": p.title,
            "handle": p.handle,
            "url": p.url,
            "price": p.price,
            "compare_at_price": p.compare_at_price,
            "price_history": timeline,
            **change,
        })

    items.sort(key=lambda x: (not x["price_changed"], -abs(x["price_delta"] or 0), x["title"]))
    from app.services.price_monitor import monitor_state

    return {
        "competitor_id": competitor_id,
        "product_count": len(items),
        "changed_count": sum(1 for i in items if i["price_changed"]),
        "products": items,
        "price_monitor": monitor_state(),
    }
