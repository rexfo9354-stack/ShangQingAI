"""扩展品类目录读写。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.extension_category import ExtensionCategory


def list_extension_categories(session: Session) -> list[dict]:
    rows = session.scalars(
        select(ExtensionCategory).order_by(ExtensionCategory.sort_order, ExtensionCategory.name)
    ).all()
    return [r.as_dict() for r in rows]


def replace_extension_categories(session: Session, items: list[dict]) -> dict:
    """以扩展上报列表为准全量同步（按 ext_id upsert，移除未出现的项）。"""
    normalized: list[dict] = []
    seen_ids: set[str] = set()
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        if not name or name == "未分类":
            continue
        ext_id = str(raw.get("id") or raw.get("ext_id") or "").strip()
        if not ext_id:
            ext_id = f"name-{name.lower()[:120]}"
        if ext_id in seen_ids:
            continue
        seen_ids.add(ext_id)
        emoji = str(raw.get("emoji") or "📁").strip() or "📁"
        try:
            order = int(raw.get("order") if raw.get("order") is not None else raw.get("sort_order") or 50)
        except (TypeError, ValueError):
            order = 50
        normalized.append({"ext_id": ext_id, "name": name, "emoji": emoji[:16], "sort_order": order})

    existing = {r.ext_id: r for r in session.scalars(select(ExtensionCategory)).all()}
    keep: set[str] = set()
    upserted = 0
    for item in normalized:
        keep.add(item["ext_id"])
        row = existing.get(item["ext_id"])
        if row is None:
            row = ExtensionCategory(
                ext_id=item["ext_id"],
                name=item["name"],
                emoji=item["emoji"],
                sort_order=item["sort_order"],
            )
            session.add(row)
            upserted += 1
        else:
            row.name = item["name"]
            row.emoji = item["emoji"]
            row.sort_order = item["sort_order"]
            upserted += 1

    removed = 0
    for ext_id, row in existing.items():
        if ext_id not in keep:
            session.delete(row)
            removed += 1

    session.commit()
    return {"ok": True, "count": len(normalized), "upserted": upserted, "removed": removed}
