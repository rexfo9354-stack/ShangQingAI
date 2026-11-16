"""Phase 4 统计快照全量校准（§8.4 定时全量校准入口）。

用法：python scripts/refresh_stats_snapshot.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'llm.db'}")

from app.db import SessionLocal  # noqa: E402
from app.services.stats_snapshot import refresh_all  # noqa: E402


def main() -> int:
    db = SessionLocal()
    try:
        result = refresh_all(db)
        print("==> 统计快照刷新完成")
        for k, v in result.items():
            print(f"    {k}: {v}")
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
