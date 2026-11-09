"""通过本地 Agent HTTP 批量抓取评论（避免直连 SQLite 路径问题）。

用法（需 Agent 已启动 @5559）：
  python scripts/crawl_reviews_via_api.py --domain pecron.com
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:5559"


def api(method: str, path: str, body: dict | None = None, timeout: int = 600) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--domain", required=True)
    p.add_argument("--max-pages", type=int, default=15)
    p.add_argument("--limit", type=int, default=0)
    args = p.parse_args()
    domain = args.domain.lower().replace("www.", "")

    prods = api("GET", "/api/p03/products")
    scoped = [x for x in prods if domain in (x.get("domain") or "").lower() or domain in (x.get("store") or "").lower()]
    if args.limit:
        scoped = scoped[: args.limit]
    print(f"域名 {domain} · 商品 {len(scoped)} 个")
    total_fetched = 0
    for i, row in enumerate(scoped, 1):
        pid = row["id"]
        handle = row.get("handle") or ""
        print(f"[{i}/{len(scoped)}] product #{pid} {handle} …", flush=True)
        try:
            out = api("POST", f"/api/reviews/fetch/{pid}?max_pages={args.max_pages}", timeout=900)
            f = int(out.get("fetched") or 0)
            total_fetched += f
            print(f"  +{f} · 库内共 {out.get('total', '—')}")
        except urllib.error.HTTPError as e:
            print(f"  HTTP {e.code}: {e.read().decode()[:200]}")
        except Exception as e:
            print(f"  失败: {e}")
        time.sleep(0.5)
    print(f"完成 · 本次新增约 {total_fetched} 条")


if __name__ == "__main__":
    main()
