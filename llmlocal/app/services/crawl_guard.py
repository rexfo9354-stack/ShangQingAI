"""采集占位表：记录正在全店采集的店铺，供价格监测跳过。

SQLite 单写者：若价格监测与全店采集同时 upsert 同一批商品，会出现
`UNIQUE constraint failed: products.store_id, products.external_id`
与 `database is locked`。同一进程内用内存集合互斥即可消除该竞态。
"""

from __future__ import annotations

import threading

_LOCK = threading.Lock()
_ACTIVE: set[int] = set()


def mark_crawling(store_id: int) -> None:
    with _LOCK:
        _ACTIVE.add(int(store_id))


def try_mark_crawling(store_id: int) -> bool:
    """原子占位：成功返回 True；该店铺已在采集则返回 False（用于拒绝重复提交）。"""
    with _LOCK:
        key = int(store_id)
        if key in _ACTIVE:
            return False
        _ACTIVE.add(key)
        return True


def clear_crawling(store_id: int) -> None:
    with _LOCK:
        _ACTIVE.discard(int(store_id))


def is_crawling(store_id: int) -> bool:
    with _LOCK:
        return int(store_id) in _ACTIVE
