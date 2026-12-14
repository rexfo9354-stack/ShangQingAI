"""商擎AI 命令行工具：发现竞品 / 采集店铺 / 导入广告 / 运行分析。

用法：
  python scripts/crawl_cli.py discover --market "laser engraver" --seeds xtool.com,acmer.com
  python scripts/crawl_cli.py crawl --domain xtool.com
  python scripts/crawl_cli.py ads-import --dir data/ads
  python scripts/crawl_cli.py analyze --q "激光雕刻机美国市场切入点"
  python scripts/crawl_cli.py seed
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _session():
    from app.db import SessionLocal, init_db
    init_db()
    return SessionLocal()


def cmd_discover(args) -> None:
    from app.crawler.discovery import discover
    with _session() as s:
        result = discover(s, market_query=args.market, seeds=args.seeds)
    for c in result["found"]:
        print(f"  ✓ {c['name']}  platform={c['platform']} shopify={c['is_shopify']}")
    if result["failed"]:
        print(f"  失败 {len(result['failed'])} 个：{result['failed']}")


def cmd_crawl(args) -> None:
    from app.crawler.shopify import crawl_shopify_store
    from app.models.competitor import Competitor
    with _session() as s:
        comp = s.query(Competitor).filter_by(domain=args.domain.lower()).first()
        if not comp:
            print(f"未找到竞品 {args.domain}，先运行 discover（或 /api/competitors 添加）。")
            return
        for store in comp.stores:
            print(f"采集 {store.url} ...")
            print(crawl_shopify_store(s, store))


def cmd_ads_import(args) -> None:
    from app.crawler.ads_collector import import_ads_from_dir
    with _session() as s:
        print(import_ads_from_dir(s, args.dir))


def cmd_seo(args) -> None:
    from app.crawler.web import crawl_competitor_seo
    from app.models.competitor import Competitor
    with _session() as s:
        comp = s.query(Competitor).filter_by(domain=args.domain.lower()).first()
        if not comp:
            print(f"未找到竞品 {args.domain}，先运行 discover（或 /api/competitors 添加）。")
            return
        print(f"采集 {comp.name} 的 Web/SEO 数据 ...")
        print(crawl_competitor_seo(s, comp.id, limit=args.limit))


def cmd_analyze(args) -> None:
    from app.agents.graph import run_analysis
    with _session() as s:
        print(run_analysis(s, args.q).get("answer_md", ""))


def cmd_seed(args) -> None:
    from scripts.seed_demo import seed
    seed()


def main() -> None:
    p = argparse.ArgumentParser(description="商擎AI CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("discover", help="竞品发现")
    d.add_argument("--market", default="")
    d.add_argument("--seeds", default="")
    d.set_defaults(func=cmd_discover)

    c = sub.add_parser("crawl", help="采集店铺")
    c.add_argument("--domain", required=True)
    c.set_defaults(func=cmd_crawl)

    se = sub.add_parser("seo", help="采集竞品 Web/SEO 数据")
    se.add_argument("--domain", required=True)
    se.add_argument("--limit", type=int, default=10)
    se.set_defaults(func=cmd_seo)

    a = sub.add_parser("ads-import", help="导入 ATC 广告快照")
    a.add_argument("--dir", default=None)
    a.set_defaults(func=cmd_ads_import)

    an = sub.add_parser("analyze", help="自然语言分析")
    an.add_argument("--q", required=True)
    an.set_defaults(func=cmd_analyze)

    s = sub.add_parser("seed", help="写入种子演示数据")
    s.set_defaults(func=cmd_seed)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()