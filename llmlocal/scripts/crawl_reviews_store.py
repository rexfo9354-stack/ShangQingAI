"""按店铺域名批量 Playwright 抓取商品评论并入库。

用法：
  python scripts/crawl_reviews_store.py --domain pecron.com
  python scripts/crawl_reviews_store.py --domain pecron.com --max-pages 15 --limit 20
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def main() -> None:
    p = argparse.ArgumentParser(description="批量抓取店铺商品评论")
    p.add_argument("--domain", required=True, help="根域名，如 pecron.com")
    p.add_argument("--max-pages", type=int, default=15, help="每个商品页翻页轮数")
    p.add_argument("--limit", type=int, default=0, help="最多处理商品数，0=全部")
    p.add_argument("--skip-existing", action="store_true", help="跳过已有评论的商品")
    args = p.parse_args()

    from sqlalchemy import func, select

    from app.crawler.shopify import fetch_reviews_playwright
    from app.db import SessionLocal, init_db
    from app.models.competitor import Competitor, Store
    from app.models.product import Product
    from app.models.review import Review

    init_db()
    domain = args.domain.lower().replace("www.", "").strip()

    with SessionLocal() as session:
        comp = session.scalar(select(Competitor).where(Competitor.domain == domain))
        if not comp:
            print(f"未找到竞品 {domain}，请先 POST /api/competitors 或 crawl_cli crawl")
            sys.exit(1)
        store = session.scalar(select(Store).where(Store.competitor_id == comp.id))
        if not store:
            print("无店铺记录")
            sys.exit(1)
        prods = list(session.scalars(
            select(Product).where(Product.store_id == store.id, Product.status == "active").order_by(Product.id)
        ))
        if args.limit:
            prods = prods[: args.limit]

        print(f"Pecron 店铺 {store.url} · 商品 {len(prods)} 个 · max_pages={args.max_pages}")
        total_added = 0
        for i, prod in enumerate(prods, 1):
            if args.skip_existing:
                cnt = int(session.scalar(
                    select(func.count()).select_from(Review).where(Review.product_id == prod.id)
                ) or 0)
                if cnt > 0:
                    print(f"  [{i}/{len(prods)}] #{prod.id} {prod.handle} · 跳过（已有 {cnt} 条）")
                    continue
            print(f"  [{i}/{len(prods)}] #{prod.id} {prod.handle} …", flush=True)
            items = fetch_reviews_playwright(store.url, prod.handle, max_pages=args.max_pages)
            added = 0
            import hashlib

            for it in items:
                content = str(it.get("content") or "").strip()
                if not content:
                    continue
                author = str(it.get("author") or "").strip()
                digest = hashlib.sha1(f"{author}|{content[:240]}".encode()).hexdigest()[:16]
                ext = f"pw-{prod.handle}-{digest}"
                exists = session.scalar(
                    select(Review).where(Review.product_id == prod.id, Review.external_id == ext)
                )
                if exists:
                    continue
                try:
                    rating = max(0, min(5, int(round(float(it.get("rating") or 0)))))
                except (TypeError, ValueError):
                    rating = 0
                session.add(Review(
                    product_id=prod.id,
                    external_id=ext,
                    source=it.get("source", "playwright"),
                    author=author,
                    rating=rating,
                    content=content[:4000],
                    analyzed=False,
                ))
                added += 1
            session.commit()
            total_added += added
            print(f"       +{added} 条（本页解析 {len(items)} 条）")

        print(f"完成 · 本次入库 {total_added} 条评论")


if __name__ == "__main__":
    main()
