"""CSV 导入器：把扩展/第三方导出的 CSV 标准化入库。

支持表格（按表头自动识别）：
- products: title, handle, price, compare_at_price, url, product_id, sku ...
- competitors: name, domain, homepage_url, industry, country ...
- reviews: product_id/title, rating, content, author, date ...
- ads: advertiser, landing_page, creative_hash, headline, body, price ...

用法：python tools/import_csv.py path/to/file.csv --type auto --domain xtool.com
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PRODUCT_HINTS = ("title", "price", "compare_at", "handle")
REVIEW_HINTS = ("rating", "content", "review", "body")
COMPETITOR_HINTS = ("domain", "name", "homepage")
ADS_HINTS = ("landing_page", "creative", "advertiser")


def sniff(headers: list[str]) -> str:
    h = {x.lower() for x in headers}
    if h & {"handle", "product_type", "variant"} or ("title" in h and "price" in h and "url" in h):
        return "products"
    if h & {"rating", "content", "review"} or "rating" in h and "author" in h:
        return "reviews"
    if "domain" in h and ("homepage" in h or "name" in h):
        return "competitors"
    if "landing_page" in h or "creative" in h:
        return "ads"
    return "unknown"


def import_csv(path: str, kind: str, domain: str | None) -> dict:
    from app.db import SessionLocal, init_db
    from app.crawler.ads_collector import import_ads
    from app.crawler.discovery import assess_domain
    from app.crawler.shopify import upsert_product
    from app.models.competitor import Competitor, Store
    from app.models.product import Product
    from app.models.review import Review
    from app.processors.normalize import normalize_product

    init_db()
    with open(path, encoding="utf-8-sig", newline="") as fp:
        rows = list(csv.DictReader(fp))
    if not rows:
        return {"error": "空文件"}

    headers = list(rows[0].keys())
    if kind == "auto":
        kind = sniff(headers)

    with SessionLocal() as session:
        if kind == "competitors":
            count = 0
            for r in rows:
                domain_raw = r.get("domain") or (r.get("homepage_url", "").split("//")[-1].split("/")[0])
                if not domain_raw:
                    continue
                country = r.get("country", "")
                comp = assess_domain(session, domain_raw, r.get("industry", ""))
                if country:
                    comp.country = country
                comp.b2b = bool(r.get("b2b", "").lower() in ("1", "true", "yes"))
                count += 1
            session.commit()
            return {"kind": kind, "imported": count}

        # 定位目标店铺（默认新建占位竞品）
        store = None
        if domain:
            comp = session.query(Competitor).filter_by(domain=domain.lower()).first()
            if comp is None:
                comp = Competitor(name=domain, domain=domain, homepage_url=f"https://{domain}",
                                  platform="shopify", is_shopify=True)
                session.add(comp)
                session.flush()
            store = comp.stores[0] if comp.stores else Store(competitor_id=comp.id, url=f"https://{domain}", source="csv")
            session.add(store)
            session.flush()

        if kind == "products":
            count = 0
            base = store.url.rstrip("/") if store else ""
            for r in rows:
                raw = {
                    "id": r.get("product_id", r.get("id", "")),
                    "handle": r.get("handle", ""),
                    "title": r.get("title", ""),
                    "body_html": r.get("description", ""),
                    "vendor": r.get("vendor", ""),
                    "product_type": r.get("product_type", ""),
                    "tags": r.get("tags", ""),
                    "price": r.get("price", 0),
                    "compare_at_price": r.get("compare_at_price", None) or None,
                    "created_at": r.get("created_at"),
                    "updated_at": r.get("updated_at"),
                    "images": [{"src": x} for x in (r.get("images", "") or "").split("|") if x],
                }
                norm = normalize_product(raw, base or f"https://{domain}", r.get("currency", "USD"))
                upsert_product(session, store, norm)
                count += 1
            session.commit()
            return {"kind": kind, "imported": count}

        if kind == "reviews":
            count = 0
            for r in rows:
                prod_ref = r.get("product_id") or r.get("product")
                prod = None
                if prod_ref and prod_ref.isdigit():
                    prod = session.get(Product, int(prod_ref))
                elif prod_ref:
                    prod = session.query(Product).filter_by(handle=str(prod_ref)).first() or session.query(Product).filter(Product.title.ilike(f"%{prod_ref}%")).first()
                if not prod:
                    continue
                try:
                    rating = int(float(r.get("rating", 0) or 0))
                except ValueError:
                    rating = 0
                external = str(r.get("review_id", r.get("external_id", f"csv-{count}")))
                session.add(Review(product_id=prod.id, external_id=external, source="csv",
                                   author=r.get("author", ""), rating=rating,
                                   title=r.get("title", ""), content=r.get("content", r.get("body", "")),
                                   sentiment="", analyzed=False, country=r.get("country", "")))
                count += 1
            session.commit()
            return {"kind": kind, "imported": count}

        if kind == "ads":
            result = import_ads(session, rows)
            return {"kind": kind, **result}

    return {"error": f"无法识别 CSV 类型（{kind}）。表头检测: {headers}"}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("file", help="CSV 路径")
    p.add_argument("--type", default="auto", choices=["auto", "products", "reviews", "competitors", "ads"])
    p.add_argument("--domain", default=None, help="归属竞品域名（products/reviews 需要）")
    args = p.parse_args()
    print(import_csv(args.file, args.type, args.domain))


if __name__ == "__main__":
    main()