"""平台快照字段工具：价格可能是数字 / 字符串 / {value,currency} 三种形态。"""

from __future__ import annotations

import re
from typing import Any


def to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        for key in ("value", "amount", "price", "raw"):
            if key in value:
                return to_float(value[key])
        return None
    text = str(value).strip().replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(m.group(0)) if m else None


def first(item: dict, *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in item and item[key] not in (None, "", []):
            return item[key]
    return default


def to_images(*values: Any) -> list[str]:
    out: list[str] = []
    for value in values:
        if not value:
            continue
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, (list, tuple)):
            for v in value:
                if isinstance(v, str):
                    out.append(v)
                elif isinstance(v, dict):
                    url = first(v, "url", "link", "imageUrl")
                    if url:
                        out.append(str(url))
        elif isinstance(value, dict):
            url = first(value, "url", "link", "imageUrl")
            if url:
                out.append(str(url))
    seen: set[str] = set()
    uniq = []
    for u in out:
        if u not in seen:
            seen.add(u)
            uniq.append(u)
    return uniq[:20]


def to_tags(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if v]
    if isinstance(value, str):
        return [t.strip() for t in re.split(r"[,;|]", value) if t.strip()]
    return []
