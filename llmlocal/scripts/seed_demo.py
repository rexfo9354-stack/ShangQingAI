"""种子演示数据：基于 xTool 公开调研，让 P01–P06 开箱即有内容。

用法：python scripts/seed_demo.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionLocal, init_db  # noqa: E402
from app.models.ad import Ad, AdSnapshot  # noqa: E402
from app.models.competitor import Competitor, Store  # noqa: E402
from app.models.product import PriceEvent, Product, Variant  # noqa: E402
from app.models.product import ProductSnapshot  # noqa: E402
from app.models.review import Review, ReviewSnapshot  # noqa: E402


def _p(session, store, ext, handle, title, ptype, price, compare, variants, tags=None, desc=""):
    now = datetime.now(timezone.utc)
    prod = Product(store_id=store.id, external_id=ext, handle=handle, title=title,
                   url=f"{store.url}/products/{handle}", description=desc, vendor="xTool",
                   product_type=ptype, tags=json.dumps(tags or [], ensure_ascii=False),
                   images="[]", options="[]", price=price, compare_at_price=compare,
                   currency="USD", status="active", first_seen=now - timedelta(days=90), last_seen=now)
    session.add(prod)
    session.flush()
    for i, v in enumerate(variants):
        session.add(Variant(product_id=prod.id, external_id=f"{ext}-v{i}", title=v[0], sku=f"SKU-{handle}-{i}",
                            price=v[1], compare_at_price=v[2], option1=v[0], available=True,
                            first_seen=now - timedelta(days=90), last_seen=now, position=i + 1))
        if v[2]:
            session.add(PriceEvent(product_id=prod.id, price=v[1], compare_at_price=v[2], observed_at=now - timedelta(days=30)))
    session.add(PriceEvent(product_id=prod.id, price=price, compare_at_price=compare, observed_at=now))
    return prod


def seed() -> None:
    init_db()
    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        if session.query(Competitor).count() > 0:
            print("已有数据，跳过种子。")
            return

        comp = Competitor(name="xTool", domain="xtool.com", homepage_url="https://xtool.com",
                          country="US", platform="shopify", is_shopify=True, industry="激光雕刻机",
                          b2b=False, product_count=7, has_google_ads=True, status="active",
                          notes="Makeblock 系桌面激光龙头", discovered_at=now - timedelta(days=90))
        session.add(comp)
        session.flush()
        store = Store(competitor_id=comp.id, url="https://xtool.com", currency="USD",
                      locale="en", source="discover", last_crawl_at=now - timedelta(days=7))
        session.add(store)
        session.flush()

        # 产品（官方价 + 变体阶梯，来自 2026-09 公开数据）
        p2s = _p(session, store, "3001", "p2s", "xTool P2S 55W CO2 Laser Cutter", "CO2 激光切割机", 3969, 4869,
                 [("Standalone", 2799, 3199), ("Versatile Bundle", 3969, 4369), ("All-in-1 Bundle", 4869, 5199)],
                 tags=["co2", "flagship"], desc="桌面 CO2 旗舰，55W，一刀切 20mm 亚克力。")
        p3 = _p(session, store, "3002", "p3", "xTool P3 80W Industrial Laser", "工业 CO2", 6999, 10459,
                [("Standalone", 6999, 7999), ("Ultimate Combo", 10459, 11459)],
                tags=["industrial"], desc="80W，36x18 寸台面，1200mm/s，进入工业市场的第一台。")
        f1u = _p(session, store, "3003", "f1-ultra", "xTool F1 Ultra Dual Laser", "光纤+二极管双激光", 3449, 4659,
                 [("Standalone", 2999, 3299), ("+Conveyor", 3449, 3799), ("Deluxe", 4659, 4999)],
                 tags=["portable", "fiber"], desc="20W 光纤 + 双二极管，金属/珠宝刻印，摆摊神器。")
        s1 = _p(session, store, "3004", "s1", "xTool S1 40W Laser Cutter", "封闭式二极管", 1899, 2099,
                [("40W Basic", 1899, 2099), ("40W Rotary", 1999, 2199), ("40W All-in-One", 2599, 2799)],
                tags=["diode", "safe"], desc="40W，一刀切 18mm 樱桃木，教育友好。")
        m2 = _p(session, store, "3005", "m2", "xTool M2 Color Craft Laser", "彩色激光+CMYK", 749, 939,
                [("M2 10W", 599, 649), ("M2 10W Color Print", 749, 799), ("M2 20W Deluxe", 1239, 1339)],
                tags=["color", "new", "entry"], desc="第一台桌面彩色激光：打印+切割+雕刻三合一。")
        f2u = _p(session, store, "3006", "f2-ultra", "xTool F2 Ultra 60W MOPA", "MOPA 光纤", 4299, 4999,
                 [("Standalone", 4299, 4799), ("Deluxe", 5299, 5799)],
                 tags=["fiber", "metal"], desc="60W MOPA + 40W 二极管，面向金属生产。")
        duo = _p(session, store, "3007", "ultimate-duo", "xTool P2S+F1 Ultimate Duo", "组合套件", 7490, 8519,
                 [("Productive Duo", 7490, 8190), ("Business Duo (F1 Ultra)", 8519, 9219)],
                 tags=["bundle"], desc="多激光组合，一套覆盖所有材料。")

        session.commit()

        # 评论（真实英文风格 + 中文痛点分类示意）
        reviews = [
            (p2s.id, "John M.", 4, "Solid machine, but software takes time to learn.", "software"),
            (p2s.id, "Lisa K.", 2, "Software is horrible and really ruins the experience.", "software"),
            (p2s.id, "Tom W.", 3, "Seriously lacking in instructions. Manual is thin.", "guide"),
            (p2s.id, "Ana R.", 5, "Cutting quality is amazing, best purchase.", "hardware"),
            (p3.id, "Mark D.", 4, "Very powerful, but replaced parts are expensive.", "after_sale"),
            (f1u.id, "Sara L.", 5, "Great for engraving jewelry on the go.", "hardware"),
            (f1u.id, "Ken B.", 2, "Air assist tube broke after two weeks.", "hardware"),
            (s1.id, "Nina P.", 5, "Perfect for my small business, so safe.", "hardware"),
            (s1.id, "Roy G.", 3, "Setup guide could be clearer for beginners.", "guide"),
            (m2.id, "Eve T.", 4, "Color printing is cool, ink is expensive though.", "price"),
            (m2.id, "Hank O.", 5, "Easy to use, great for crafters.", "software"),
        ]
        for pid, author, rating, content, topic in reviews:
            session.add(Review(product_id=pid, external_id=f"seed-{author}", source="import",
                               author=author, rating=rating, content=content, topic=topic,
                               sentiment=("positive" if rating >= 4 else "negative" if rating <= 2 else "neutral"),
                               analyzed=True))
        # 评论数 / 评分历史（趋势数据）
        for pid, base_count in ((p2s.id, 260), (p3.id, 40), (f1u.id, 300), (s1.id, 180), (m2.id, 90), (f2u.id, 60), (duo.id, 25)):
            for wk, mult in ((8, 0.82), (6, 0.9), (4, 0.96), (2, 1.0)):
                session.add(ReviewSnapshot(product_id=pid, crawl_time=now - timedelta(weeks=wk),
                                           review_count=int(base_count * mult), avg_rating=round(4.0 + 0.3 * mult, 2)))
        # 商品近 60 天价格快照
        for prod in (p2s, p3, f1u, s1, m2, f2u, duo):
            for wk, mult in ((8, 1.05), (6, 1.02), (4, 1.0), (2, 0.98)):
                session.add(ProductSnapshot(product_id=prod.id, crawl_time=now - timedelta(weeks=wk),
                                            price=round(prod.price * mult, 2),
                                            compare_at_price=round((prod.compare_at_price or prod.price) * 1.05, 2),
                                            available=True))
        session.commit()

        # 广告：xTool 长期投放（含快照历史）
        ads = [
            ("xtool-ads-001", "xTool Official", "F1 Ultra", "text", "search", "US", "https://xtool.com/products/f1-ultra", "F1 Ultra Dual Laser", "No.1 selling fiber & diode dual laser on Amazon", 3449, "Free shipping + 10% off"),
            ("xtool-ads-002", "xTool Official", "P2S", "image", "display", "US", "https://xtool.com/products/p2s", "Meet the P2S", "Desktop CO2 flagship, cuts 20mm acrylic in one pass", 3969, "Bundle up to save"),
            ("xtool-ads-003", "xTool Official", "M2", "video", "youtube", "US", "https://xtool.com/products/m2", "First desktop color laser", "Print + cut + engrave with CMYK", 749, "Launch $499 off"),
            ("xtool-ads-004", "xTool Official", "P3", "image", "display", "US", "https://xtool.com/products/p3", "Industrial power, desktop size", "80W enters the workshop", 6999, "Pre-order bundle"),
        ]
        for external_id, advertiser, product, fmt, channel, country, landing, headline, body, price, offer in ads:
            comp_id = comp.id
            ad = Ad(external_id=external_id, advertiser=advertiser, competitor_id=comp_id,
                    product_guess=product, format=fmt, channel=channel, country=country,
                    landing_page=landing, headline=headline, body=body, price=price, offer=offer,
                    active=True, first_seen=now - timedelta(days=60), last_seen=now,
                    creative_hash=f"chash-{external_id}", copy_hash=f"copyhash-{external_id}",
                    impressions_low=10000, impressions_high=50000)
            session.add(ad)
            session.flush()
            for k in (50, 40, 30, 20, 10, 2):
                session.add(AdSnapshot(ad_id=ad.id, crawl_time=now - timedelta(days=k),
                                       creative_hash=ad.creative_hash, copy_hash=ad.copy_hash,
                                       landing_page=landing, price=price, offer=offer))
        session.commit()
        print("种子数据完成：")
        print("  竞品 1（xTool），商品 7，评论 11，广告 4（各 6 条快照历史）")
        print("  启动服务：uvicorn api.main:app --reload  然后打开 http://127.0.0.1:5559")


if __name__ == "__main__":
    seed()