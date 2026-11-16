"""Phase 4 统计快照服务（方案文档 §8.3 / §8.4）。

统计口径（§8.2）：
- product_count: 商品实体数（不含变体）
- active_product_count: status=active 的商品数
- priced_product_count: price>0 的商品数
- reviewed_product_count: 有评论明细的商品数
- collected_review_count: 系统实际采集的评论条数

每次 refresh 追加一批快照（snapshot_at 相同），查询取最新批次。
calculation_version 标识统计口径版本，口径变更后可识别历史数据版本。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.competitor import Category, Competitor, Store
from app.models.mapping import CategoryMapping
from app.models.market import WebsiteMarket
from app.models.product import Product
from app.models.review import Review
from app.models.stats import (
    MarketCategoryStatSnapshot,
    ProductCategoryRelation,
    WebsiteCategoryStatSnapshot,
    WebsiteStatSnapshot,
)

CALCULATION_VERSION = "1.0"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def sync_relation_industry_ids(session: Session) -> int:
    """把已审核映射的标准品类回填到有效关系（CategoryMappingApproved 事件后的补偿）。

    返回更新条数。
    """
    mappings = session.scalars(
        select(CategoryMapping).where(
            CategoryMapping.review_status.in_(["approved", "auto_approved"])
        )
    ).all()
    map_by_cat: dict[int, tuple[int | None, int]] = {
        m.website_category_id: (m.industry_category_id, m.id) for m in mappings
    }
    if not map_by_cat:
        return 0

    updated = 0
    relations = session.scalars(
        select(ProductCategoryRelation).where(ProductCategoryRelation.valid_to.is_(None))
    ).all()
    for r in relations:
        target = map_by_cat.get(r.website_category_id)
        if target and (r.industry_category_id != target[0] or r.mapping_id != target[1]):
            r.industry_category_id, r.mapping_id = target
            updated += 1
    if updated:
        session.commit()
    return updated


def refresh_website_category_stats(session: Session, snapshot_at: datetime) -> int:
    """网站 × 网站分类 统计快照。返回写入行数。"""
    # 关系 + 商品明细取回后 Python 侧聚合（小数据量下最稳，避免 SQLite iif 兼容问题）
    rel_rows = session.execute(
        select(
            ProductCategoryRelation.website_category_id,
            Category.store_id,
            Product.id,
            Product.status,
            Product.price,
            Product.currency,
        )
        .join(Category, Category.id == ProductCategoryRelation.website_category_id)
        .join(Product, Product.id == ProductCategoryRelation.product_id)
        .where(ProductCategoryRelation.valid_to.is_(None))
    ).all()

    # website_id = store 所属 competitor
    comp_by_store: dict[int, int] = {
        s.id: s.competitor_id for s in session.scalars(select(Store)).all()
    }

    # 每商品评论数
    review_by_product: dict[int, int] = dict(
        session.execute(
            select(Review.product_id, func.count()).group_by(Review.product_id)
        ).all()
    )

    # 聚合：key = website_category_id
    agg: dict[int, dict] = {}
    for _wcid, _store_id, pid, status, price, currency in rel_rows:
        a = agg.setdefault(
            _wcid,
            {"products": set(), "active": set(), "priced": set(), "reviewed": set(),
             "prices": [], "currencies": {}},
        )
        a["products"].add(pid)
        if status == "active":
            a["active"].add(pid)
        if price and price > 0:
            a["priced"].add(pid)
            a["prices"].append(float(price))
            a["currencies"][currency or ""] = a["currencies"].get(currency or "", 0) + 1
        if review_by_product.get(pid):
            a["reviewed"].add(pid)

    # website_category_id → industry_category_id（取关系上的冗余值）
    ind_by_cat: dict[int, int | None] = {}
    for r in session.scalars(
        select(ProductCategoryRelation).where(ProductCategoryRelation.valid_to.is_(None))
    ).all():
        ind_by_cat.setdefault(r.website_category_id, r.industry_category_id)

    # website_category → website（经 store → competitor）
    cat_website: dict[int, int] = {}
    for c in session.scalars(select(Category)).all():
        w = comp_by_store.get(c.store_id)
        if w:
            cat_website[c.id] = w

    # 分类级评论总数（collected_review_count）
    written = 0
    for wcid, a in agg.items():
        website_id = cat_website.get(wcid)
        if website_id is None:
            continue
        prices = a["prices"]
        session.add(
            WebsiteCategoryStatSnapshot(
                website_id=website_id,
                website_category_id=wcid,
                industry_category_id=ind_by_cat.get(wcid),
                product_count=len(a["products"]),
                active_product_count=len(a["active"]),
                priced_product_count=len(a["priced"]),
                reviewed_product_count=len(a["reviewed"]),
                collected_review_count=sum(
                    review_by_product.get(pid, 0) for pid in a["products"]
                ),
                price_min=round(min(prices), 2) if prices else None,
                price_max=round(max(prices), 2) if prices else None,
                price_avg=round(sum(prices) / len(prices), 2) if prices else None,
                currency_distribution_json=str(a["currencies"]).replace("'", '"'),
                snapshot_at=snapshot_at,
                calculation_version=CALCULATION_VERSION,
            )
        )
        written += 1
    session.commit()
    return written


def refresh_website_stats(session: Session, snapshot_at: datetime) -> int:
    """网站级统计快照。返回写入行数。"""
    comp_by_store: dict[int, int] = {
        s.id: s.competitor_id for s in session.scalars(select(Store)).all()
    }
    stores_by_comp: dict[int, list[int]] = {}
    for sid, cid in comp_by_store.items():
        stores_by_comp.setdefault(cid, []).append(sid)

    cats_by_store: dict[int, int] = dict(
        session.execute(select(Category.store_id, func.count()).group_by(Category.store_id)).all()
    )

    # 已审核映射数（按 website 分类 → store → competitor）
    mapped_rows = session.execute(
        select(Category.store_id, func.count(func.distinct(CategoryMapping.website_category_id)))
        .join(Category, Category.id == CategoryMapping.website_category_id)
        .where(CategoryMapping.review_status.in_(["approved", "auto_approved"]))
        .group_by(Category.store_id)
    ).all()
    mapped_by_store: dict[int, int] = {sid: int(n) for sid, n in mapped_rows}

    # 商品统计（按 store）
    from sqlalchemy import case

    prod_rows = session.execute(
        select(
            Product.store_id,
            func.count(),
            func.sum(case((Product.status == "active", 1), else_=0)),
            func.sum(case((Product.price > 0, 1), else_=0)),
            func.max(Product.last_seen),
        ).group_by(Product.store_id)
    ).all()

    reviewed_by_store_rows = session.execute(
        select(Product.store_id, func.count(func.distinct(Review.product_id)))
        .join(Review, Review.product_id == Product.id)
        .group_by(Product.store_id)
    ).all()
    reviewed_by_store: dict[int, int] = {sid: int(n) for sid, n in reviewed_by_store_rows}

    # 组装 per website
    prod_by_store = {
        sid: (int(total or 0), int(active or 0), int(priced or 0), last_seen)
        for sid, total, active, priced, last_seen in prod_rows
    }

    written = 0
    for comp in session.scalars(select(Competitor)).all():
        store_ids = stores_by_comp.get(comp.id, [])
        site_cat = sum(cats_by_store.get(sid, 0) for sid in store_ids)
        mapped = sum(mapped_by_store.get(sid, 0) for sid in store_ids)
        total = sum(prod_by_store.get(sid, (0, 0, 0, None))[0] for sid in store_ids)
        active = sum(prod_by_store.get(sid, (0, 0, 0, None))[1] for sid in store_ids)
        priced = sum(prod_by_store.get(sid, (0, 0, 0, None))[2] for sid in store_ids)
        reviewed = sum(reviewed_by_store.get(sid, 0) for sid in store_ids)
        last_ing = max(
            (prod_by_store.get(sid, (0, 0, 0, None))[3] for sid in store_ids if prod_by_store.get(sid)),
            default=None,
        )
        session.add(
            WebsiteStatSnapshot(
                website_id=comp.id,
                site_category_count=site_cat,
                mapped_category_count=mapped,
                unmapped_category_count=site_cat - mapped,
                product_count=total,
                active_product_count=active,
                priced_product_count=priced,
                reviewed_product_count=reviewed,
                last_successful_ingestion_at=last_ing,
                snapshot_at=snapshot_at,
                calculation_version=CALCULATION_VERSION,
            )
        )
        written += 1
    session.commit()
    return written


def refresh_market_category_stats(session: Session, snapshot_at: datetime) -> int:
    """市场 × 标准品类 统计快照。返回写入行数。"""
    # website → markets（排除 rejected）
    wm_rows = session.execute(
        select(WebsiteMarket.website_id, WebsiteMarket.market_id).where(
            WebsiteMarket.verified_status != "rejected"
        )
    ).all()
    markets_by_website: dict[int, set[int]] = {}
    for wid, mid in wm_rows:
        markets_by_website.setdefault(wid, set()).add(mid)

    # 有效关系：website_category → website + industry_category
    comp_by_store: dict[int, int] = {
        s.id: s.competitor_id for s in session.scalars(select(Store)).all()
    }
    cat_website: dict[int, int] = {}
    for c in session.scalars(select(Category)).all():
        w = comp_by_store.get(c.store_id)
        if w:
            cat_website[c.id] = w

    rel_rows = session.execute(
        select(
            ProductCategoryRelation.website_category_id,
            ProductCategoryRelation.industry_category_id,
            Product.id,
            Product.status,
        )
        .join(Product, Product.id == ProductCategoryRelation.product_id)
        .where(ProductCategoryRelation.valid_to.is_(None))
    ).all()

    # key = (market_id, industry_category_id or None)
    agg: dict[tuple[int, int | None], dict] = {}
    website_seen: dict[tuple[int, int | None], set[int]] = {}
    for wcid, ind_id, pid, status in rel_rows:
        website_id = cat_website.get(wcid)
        if website_id is None:
            continue
        for mid in markets_by_website.get(website_id, ()):
            key = (mid, ind_id)
            a = agg.setdefault(key, {"products": set(), "active": set(), "cats": set()})
            a["products"].add(pid)
            if status == "active":
                a["active"].add(pid)
            a["cats"].add(wcid)
            website_seen.setdefault(key, set()).add(website_id)

    written = 0
    for (mid, ind_id), a in agg.items():
        session.add(
            MarketCategoryStatSnapshot(
                market_id=mid,
                industry_category_id=ind_id,
                site_type_code="all",
                website_count=len(website_seen.get((mid, ind_id), set())),
                site_category_count=len(a["cats"]),
                product_count=len(a["products"]),
                active_product_count=len(a["active"]),
                snapshot_at=snapshot_at,
                calculation_version=CALCULATION_VERSION,
            )
        )
        written += 1
    session.commit()
    return written


def refresh_all(session: Session) -> dict:
    """全量校准（§8.4）：同步映射 → 依次生成 3 类快照。"""
    snapshot_at = _utcnow()
    synced = sync_relation_industry_ids(session)
    n1 = refresh_website_category_stats(session, snapshot_at)
    n2 = refresh_website_stats(session, snapshot_at)
    n3 = refresh_market_category_stats(session, snapshot_at)
    return {
        "snapshot_at": snapshot_at.isoformat(),
        "calculation_version": CALCULATION_VERSION,
        "relations_synced": synced,
        "website_category_rows": n1,
        "website_rows": n2,
        "market_category_rows": n3,
    }


def latest_snapshot_at(session: Session) -> datetime | None:
    """最新一批快照时间（3 表取最大）。"""
    vals = []
    for model in (WebsiteCategoryStatSnapshot, WebsiteStatSnapshot, MarketCategoryStatSnapshot):
        v = session.scalar(select(func.max(model.snapshot_at)))
        if v:
            vals.append(v)
    return max(vals) if vals else None
