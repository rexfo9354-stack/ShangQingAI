"""Phase 0 快照跳写与备份轮转：计算层纯函数单测（零 LLM · 不依赖网络）。"""

from datetime import datetime, timedelta, timezone

from app.processors.snapshot import should_write_snapshot
from app.services.backup import prune_backups

NOW = datetime.now(timezone.utc)
LAST_OK = {
    "crawl_time": NOW - timedelta(minutes=5),
    "price": 49.99,
    "compare_at_price": 99.99,
    "available": True,
    "title_hash": "aabb",
    "description_hash": "ccdd",
}


def _same_as_last(**overrides):
    d = dict(LAST_OK)
    d.update(overrides)
    return d


def test_first_snapshot_always_written():
    write, reason = should_write_snapshot(
        last_snapshot=None, title_hash="aabb", description_hash="ccdd",
        price=49.99, compare_at_price=99.99, available=True, now=NOW,
    )
    assert write is True and reason == "first_snapshot"


def test_unchanged_content_skips_write():
    write, reason = should_write_snapshot(
        last_snapshot=_same_as_last(), title_hash="aabb", description_hash="ccdd",
        price=49.99, compare_at_price=99.99, available=True, now=NOW,
    )
    assert write is False and reason == "unchanged_skip"


def test_price_change_writes():
    write, reason = should_write_snapshot(
        last_snapshot=_same_as_last(), title_hash="aabb", description_hash="ccdd",
        price=39.99, compare_at_price=99.99, available=True, now=NOW,
    )
    assert write is True and reason == "content_changed"


def test_irrelevant_change_still_skips():
    """可比字段只限 title/desc/price/compare/available：last 里多余字段不影响判断。"""
    write, reason = should_write_snapshot(
        last_snapshot=_same_as_last(noise="whatever"), title_hash="aabb", description_hash="ccdd",
        price=49.99, compare_at_price=99.99, available=True, now=NOW,
    )
    assert write is False and reason == "unchanged_skip"


def test_none_vs_zero_compare_at_treated_equal():
    write, reason = should_write_snapshot(
        last_snapshot=_same_as_last(compare_at_price=None), title_hash="aabb", description_hash="ccdd",
        price=49.99, compare_at_price=0, available=True, now=NOW,
    )
    assert write is False and reason == "unchanged_skip"


def test_periodic_full_snapshot_kicks_in():
    old = _same_as_last(crawl_time=NOW - timedelta(days=31))
    write, reason = should_write_snapshot(
        last_snapshot=old, title_hash="aabb", description_hash="ccdd",
        price=49.99, compare_at_price=99.99, available=True, now=NOW, periodic_days=30,
    )
    assert write is True and reason == "periodic_full"


def test_detection_disabled_writes_every_time():
    write, reason = should_write_snapshot(
        last_snapshot=_same_as_last(), title_hash="aabb", description_hash="ccdd",
        price=49.99, compare_at_price=99.99, available=True, now=NOW,
        skip_unchanged=False,
    )
    assert write is True and reason == "detection_disabled"


def test_description_change_writes():
    write, reason = should_write_snapshot(
        last_snapshot=_same_as_last(), title_hash="aabb", description_hash="eeff",
        price=49.99, compare_at_price=99.99, available=True, now=NOW,
    )
    assert write is True and reason == "content_changed"


# ---------------------------------------------------------------------------
# backup / prune_backups
# ---------------------------------------------------------------------------

def test_prune_backups_removes_only_expired(tmp_path):
    import time as _t
    from pathlib import Path

    old = tmp_path / "llm_backup_20200101_000000.db"
    fresh = tmp_path / "llm_backup_20990101_000000.db"
    unrelated = tmp_path / "unrelated.db"
    for f in (old, fresh, unrelated):
        f.write_bytes(b"x")
    # 把 old 的 mtime 推到 20 天前
    past = (datetime.now(timezone.utc) - timedelta(days=20)).timestamp()
    import os
    os.utime(old, (past, past))

    removed = prune_backups(tmp_path, retention_days=14)

    assert removed == 1
    assert not old.exists()          # 过期备份被清
    assert fresh.exists()            # 未过期保留
    assert unrelated.exists()        # 非备份文件不碰


def test_prune_backups_on_missing_dir(tmp_path):
    # 目录不存在 → 0 删除，不抛异常
    assert prune_backups(tmp_path / "nope", retention_days=7) == 0


def test_prune_backups_includes_pg_dumps(tmp_path):
    """PostgreSQL 备份（.sql / .sql.gz）同样要纳入轮转。"""
    import os

    stale = tmp_path / "llm_backup_20200101_000000.sql.gz"
    stale_sql = tmp_path / "llm_backup_20200101_000000.sql"
    for f in (stale, stale_sql):
        f.write_bytes(b"x")
    past = (datetime.now(timezone.utc) - timedelta(days=20)).timestamp()
    for f in (stale, stale_sql):
        os.utime(f, (past, past))
    assert prune_backups(tmp_path, retention_days=14) == 2


def test_sqlite_drill_roundtrip(tmp_path):
    """备份 → 还原到临时库 → 行数比对（生产库不受影响）。"""
    import dataclasses
    import sqlite3

    from app.config import get_config
    from app.services.backup import run_drill

    src = tmp_path / "src.db"
    con = sqlite3.connect(str(src))
    with con:
        con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        con.executemany("INSERT INTO t (v) VALUES (?)", [("a",), ("b",), ("c",)])
    con.close()

    cfg = dataclasses.replace(
        get_config(),
        database_url=f"sqlite:///{src}",
        backup_dir=str(tmp_path / "backups"),
        backup_retention_days=1,
    )
    out = run_drill(cfg)

    assert out["ok"] is True
    assert out["diff"] == {"missing_tables": [], "mismatch": {}}
    assert out["tables"]["t"] == 3
