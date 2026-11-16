"""Phase 2 幂等迁移脚本：市场与站点类型模型。

用法：python scripts/migrate_phase2_market.py
幂等：重跑不会重复插入。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# 确保项目根目录在 sys.path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ.setdefault("DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'llm.db'}")

from app.db import SessionLocal, engine  # noqa: E402
from app.models import (  # noqa: E402
    Market,
    MarketMember,
    WebsiteMarket,
    WebsitePlatform,
    all_models,
)
from sqlalchemy import select  # noqa: E402

# ---------------------------------------------------------------------------
# 种子数据
# ---------------------------------------------------------------------------
MARKET_SEEDS: list[dict] = [
    # code, name, name_en, market_type, iso2, iso3, currency, locale, parent_code
    {
        "code": "US",
        "name": "美国",
        "name_en": "United States",
        "market_type": "country",
        "iso2": "US",
        "iso3": "USA",
        "currency_code": "USD",
        "default_locale": "en",
    },
    {
        "code": "GB",
        "name": "英国",
        "name_en": "United Kingdom",
        "market_type": "country",
        "iso2": "GB",
        "iso3": "GBR",
        "currency_code": "GBP",
        "default_locale": "en",
    },
    {
        "code": "CN",
        "name": "中国",
        "name_en": "China",
        "market_type": "country",
        "iso2": "CN",
        "iso3": "CHN",
        "currency_code": "CNY",
        "default_locale": "zh",
    },
    {
        "code": "EU",
        "name": "欧洲联盟",
        "name_en": "European Union",
        "market_type": "region",
        "iso2": "",
        "iso3": "",
        "currency_code": "EUR",
        "default_locale": "en",
    },
    {
        "code": "GLOBAL",
        "name": "全球",
        "name_en": "Global",
        "market_type": "global",
        "iso2": "",
        "iso3": "",
        "currency_code": "USD",
        "default_locale": "en",
    },
]


# ---------------------------------------------------------------------------
def main() -> int:
    print("==> Phase 2 迁移：市场与站点类型模型")
    print(f"    DB: {engine.url}")

    # 1) 建表（幂等：已存在则跳过）
    from app.models.market import Market, MarketMember, WebsiteMarket, WebsitePlatform

    Market.__table__.create(engine, checkfirst=True)
    MarketMember.__table__.create(engine, checkfirst=True)
    WebsiteMarket.__table__.create(engine, checkfirst=True)
    WebsitePlatform.__table__.create(engine, checkfirst=True)
    print("    4 张表就绪")

    db = SessionLocal()
    try:
        # 2) 种子 market
        existing_codes: set[str] = set(
            db.scalars(select(Market.code)).all()
        )
        inserted = 0
        for seed in MARKET_SEEDS:
            if seed["code"] in existing_codes:
                continue
            market = Market(**seed)
            db.add(market)
            inserted += 1
        db.commit()
        print(f"    markets 种子：新插入 {inserted}，已存在 {len(existing_codes)}")

        # 3) 把 competitors.country 迁移到 website_markets
        from app.models.competitor import Competitor

        markets_by_code: dict[str, Market] = {
            m.code: m for m in db.scalars(select(Market)).all()
        }
        competitors = db.scalars(select(Competitor)).all()

        wm_existing: set[tuple[int, int]] = set(
            (w.website_id, w.market_id)
            for w in db.scalars(select(WebsiteMarket)).all()
        )
        wm_inserted = 0
        for comp in competitors:
            ctry = (comp.country or "").strip().upper()
            if ctry and ctry in markets_by_code:
                market = markets_by_code[ctry]
                if (comp.id, market.id) in wm_existing:
                    continue
                wm = WebsiteMarket(
                    website_id=comp.id,
                    market_id=market.id,
                    coverage_type="primary",
                    evidence=f"competitors.country='{comp.country}'",
                    confidence=0.9,
                    verified_status="verified",
                )
                db.add(wm)
                wm_existing.add((comp.id, market.id))
                wm_inserted += 1
        # 同时给所有 competitor 加一条 GLOBAL 覆盖
        global_market = markets_by_code.get("GLOBAL")
        if global_market:
            for comp in competitors:
                if (comp.id, global_market.id) in wm_existing:
                    continue
                wm = WebsiteMarket(
                    website_id=comp.id,
                    market_id=global_market.id,
                    coverage_type="secondary",
                    evidence="默认全球覆盖",
                    confidence=0.5,
                    verified_status="unverified",
                )
                db.add(wm)
                wm_existing.add((comp.id, global_market.id))
                wm_inserted += 1
        db.commit()
        print(f"    website_markets 种子：新插入 {wm_inserted}")

        # 4) 把 competitors.is_shopify + platform 迁移到 website_platforms
        wp_existing: set[tuple[int, str]] = set(
            (w.website_id, w.platform_code)
            for w in db.scalars(select(WebsitePlatform)).all()
        )
        wp_inserted = 0
        for comp in competitors:
            if comp.is_shopify:
                platform_code = "shopify"
            else:
                p = (comp.platform or "").lower().strip()
                platform_code = p if p and p != "unknown" else "unknown"
            if (comp.id, platform_code) in wp_existing:
                continue
            wp = WebsitePlatform(
                website_id=comp.id,
                platform_code=platform_code,
                detection_method="is_shopify_flag" if comp.is_shopify else "platform_field",
                detection_evidence=f"competitors.is_shopify={comp.is_shopify}, platform='{comp.platform}'",
                confidence=0.9 if comp.is_shopify else 0.5,
                verified_status="verified" if comp.is_shopify else "unverified",
            )
            db.add(wp)
            wp_existing.add((comp.id, platform_code))
            wp_inserted += 1
        db.commit()
        print(f"    website_platforms 种子：新插入 {wp_inserted}")

        # 5) 汇总
        m_count = len(db.scalars(select(Market)).all())
        wm_count = len(db.scalars(select(WebsiteMarket)).all())
        wp_count = len(db.scalars(select(WebsitePlatform)).all())
        print(f"==> Phase 2 迁移完成：markets={m_count}, website_markets={wm_count}, website_platforms={wp_count}")
        return 0

    except Exception as exc:
        db.rollback()
        print(f"ERROR: {exc}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
