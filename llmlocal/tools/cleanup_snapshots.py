"""历史快照清理（Phase 0 写放大治理 · 存量数据归档）。

背景：ProductSnapshot 原实现为每次采集无条件插入（crawler/shopify.py L632 已修复为差异跳写），
存量 46.5 万行中绝大多数是内容无变化的冗余快照。本脚本做一次性治理：

1) 先执行一次完整备份（复用 app.services.backup.run_backup）；
2) 每个商品只保留：首个快照 + 相对上一条保留快照有内容变化的快照 + 最新一条；
3) 被删除的行先写入 snapshot_archive 归档表（同结构 + archived_at），再从原表删除。

默认 dry-run 只统计不改库；加 --apply 才执行。
用法（llmlocal 目录下）：
    python -m tools.cleanup_snapshots          # 预览统计
    python -m tools.cleanup_snapshots --apply  # 实际清理（先自动备份）
"""

from __future__ import annotations

import argparse
import logging
from datetime import datetime, timezone

from sqlalchemy import select, text

from app.db import SessionLocal, init_db
from app.models.product import ProductSnapshot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

# 参与变化的字段（与运行时跳写逻辑 app/processors/snapshot.py 保持同一口径）
_SNAPSHOT_FIELDS = ("title_hash", "description_hash", "price", "compare_at_price", "available")


def _fingerprint(row: ProductSnapshot) -> tuple:
    return tuple(getattr(row, f) for f in _SNAPSHOT_FIELDS)


def compute_keep_ids(rows: list[ProductSnapshot]) -> tuple[list[int], list[int]]:
    """纯逻辑：给定某商品按时间升序的快照行，返回 (keep_ids, drop_ids)。可单测。"""
    if not rows:
        return [], []
    keep: list[int] = []
    drop: list[int] = []
    last_fp = None
    for i, row in enumerate(rows):
        fp = _fingerprint(row)
        is_first = i == 0
        is_last = i == len(rows) - 1
        if is_first or is_last or (last_fp is not None and fp != last_fp):
            keep.append(row.id)
            last_fp = fp
        else:
            drop.append(row.id)
    # 边界修复：全部相同快照 → "首条"进入 keep，其余最后一条也已通过 is_last 进入 keep
    return keep, drop


def main(apply: bool) -> None:
    init_db()
    if apply:
        from app.services.backup import run_backup

        result = run_backup("pre-cleanup")
        if not result.get("ok"):
            log.error("备份未成功（%s），中止清理", result.get("reason"))
            return
        log.info("清理前备份: %s", result["file"])

    with SessionLocal() as session:
        # 归档表（幂等建表）
        is_sqlite = session.bind.dialect.name == "sqlite"
        session.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS snapshot_archive (
                    id INTEGER PRIMARY KEY,
                    product_id INTEGER,
                    crawl_time DATETIME,
                    price REAL,
                    compare_at_price REAL,
                    available BOOLEAN,
                    title_hash VARCHAR(50),
                    description_hash VARCHAR(50),
                    variant_count INTEGER,
                    archived_at DATETIME
                )
                """
            )
        )
        session.flush()

        product_ids = session.scalars(select(ProductSnapshot.product_id).distinct()).all()
        total_keep = total_drop = 0
        now = datetime.now(timezone.utc)
        for pid in product_ids:
            rows = session.scalars(
                select(ProductSnapshot)
                .where(ProductSnapshot.product_id == pid)
                .order_by(ProductSnapshot.id.asc())
            ).all()
            keep_ids, drop_ids = compute_keep_ids(rows)
            total_keep += len(keep_ids)
            total_drop += len(drop_ids)
            if apply and drop_ids:
                for rid in drop_ids:
                    row = next(r for r in rows if r.id == rid)
                    session.execute(
                        text(
                            """
                            INSERT INTO snapshot_archive
                            (id, product_id, crawl_time, price, compare_at_price, available, title_hash, description_hash, variant_count, archived_at)
                            VALUES (:id, :product_id, :crawl_time, :price, :compare_at_price, :available, :title_hash, :description_hash, :variant_count, :archived_at)
                            """
                        ),
                        dict(
                            id=row.id, product_id=row.product_id, crawl_time=row.crawl_time,
                            price=row.price, compare_at_price=row.compare_at_price,
                            available=row.available, title_hash=row.title_hash,
                            description_hash=row.description_hash, variant_count=getattr(row, "variant_count", None),
                            archived_at=now,
                        ),
                    )
                session.execute(
                    ProductSnapshot.__table__.delete().where(ProductSnapshot.id.in_(drop_ids))
                )
        if apply:
            session.commit()
            log.info("✅ 清理完成：保留 %s 条，归档并删除 %s 条（详情见 snapshot_archive 表）", total_keep, total_drop)
        else:
            session.rollback()
            log.info("🔍 dry-run 预览：将保留 %s 条，归档并删除 %s 条；确认无误后加 --apply 执行", total_keep, total_drop)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="历史快照清理")
    parser.add_argument("--apply", action="store_true", help="实际执行（默认 dry-run）")
    args = parser.parse_args()
    main(apply=args.apply)
