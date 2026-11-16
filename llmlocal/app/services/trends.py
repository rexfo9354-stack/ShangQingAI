"""趋势聚合：评论快照（review_snapshots）/ 广告快照（ad_snapshots）。

按自然日归并（同一天同一实体取最新一条），输出可直接绘折线的序列，
供 P13 趋势页复用价格折线组件（§19.2-6）。
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ad import Ad, AdSnapshot
from app.models.competitor import Store
from app.models.product import Product
from app.models.review import ReviewSnapshot


def _since(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=max(1, min(int(days), 365)))


def _window(days: int, start: str | None, end: str | None) -> tuple[datetime, datetime | None]:
    """时间窗口：自定义区间优先，否则回退近 N 天（保持原有默认行为）。"""
    since = _since(days)
    until = None
    if start:
        try:
            parsed = datetime.fromisoformat(start)
            since = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    if end:
        try:
            parsed = datetime.fromisoformat(end)
            until = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
            if len(end.strip()) <= 10:
                until = until + timedelta(days=1) - timedelta(microseconds=1)
        except ValueError:
            pass
    return since, until


def review_trends(
    db: Session,
    competitor_id: int | None = None,
    product_id: int | None = None,
    days: int = 90,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    since, until = _window(days, start, end)
    stmt = select(ReviewSnapshot).where(ReviewSnapshot.crawl_time >= since)
    if until is not None:
        stmt = stmt.where(ReviewSnapshot.crawl_time <= until)
    if product_id:
        stmt = stmt.where(ReviewSnapshot.product_id == product_id)
    elif competitor_id:
        pid_stmt = (
            select(Product.id).join(Store, Product.store_id == Store.id).where(Store.competitor_id == competitor_id)
        )
        stmt = stmt.where(ReviewSnapshot.product_id.in_(pid_stmt))
    rows = db.scalars(stmt.order_by(ReviewSnapshot.crawl_time)).all()

    # 同一天同一商品只保留最后一次快照，避免日内重复累加
    latest: dict[tuple[str, int], ReviewSnapshot] = {}
    for row in rows:
        latest[(str(row.crawl_time)[:10], row.product_id)] = row

    by_day: dict[str, list[ReviewSnapshot]] = defaultdict(list)
    for (day, _pid), row in latest.items():
        by_day[day].append(row)

    points = []
    for day in sorted(by_day):
        snaps = by_day[day]
        ratings = [s.avg_rating for s in snaps if s.avg_rating]
        points.append({
            "date": day,
            "review_count": sum(int(s.review_count or 0) for s in snaps),
            "avg_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
            "products": len(snaps),
        })
    return {
        "competitor_id": competitor_id,
        "product_id": product_id,
        "days": days,
        "points": points,
        "product_count": len({pid for _d, pid in latest}),
    }


def ad_trends(
    db: Session,
    competitor_id: int | None = None,
    days: int = 90,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    since, until = _window(days, start, end)
    stmt = select(AdSnapshot, Ad).join(Ad, AdSnapshot.ad_id == Ad.id).where(AdSnapshot.crawl_time >= since)
    if until is not None:
        stmt = stmt.where(AdSnapshot.crawl_time <= until)
    if competitor_id:
        stmt = stmt.where(Ad.competitor_id == competitor_id)
    rows = db.execute(stmt.order_by(AdSnapshot.crawl_time)).all()

    # 同一天同一广告保留最后一次快照
    latest: dict[tuple[str, int], AdSnapshot] = {}
    for snap, _ad in rows:
        latest[(str(snap.crawl_time)[:10], snap.ad_id)] = snap

    by_day: dict[str, set[int]] = defaultdict(set)
    for (day, ad_id) in latest:
        by_day[day].add(ad_id)

    # 当日新出现广告（first_seen 落在该日）
    first_seen_day: dict[int, str] = {}
    ad_ids = {ad_id for _d, ad_id in latest}
    if ad_ids:
        for ad_id, first_seen in db.execute(
            select(Ad.id, Ad.first_seen).where(Ad.id.in_(ad_ids))
        ).all():
            if first_seen:
                first_seen_day[ad_id] = str(first_seen)[:10]

    points = []
    seen: set[int] = set()
    for day in sorted(by_day):
        ads_today = by_day[day]
        new_ids = {i for i in ads_today if first_seen_day.get(i) == day}
        seen |= ads_today
        points.append({
            "date": day,
            "ads": len(ads_today),
            "new_ads": len(new_ids),
            "cumulative_ads": len(seen),
        })
    return {"competitor_id": competitor_id, "days": days, "points": points, "ad_count": len(ad_ids)}
