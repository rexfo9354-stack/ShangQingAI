"""Phase 1 幂等迁移：行业品类标准库 4 张表 + 摩托车配件行业种子数据。

重复运行安全：
- SQLAlchemy create_all 对已存在的表自动跳过
- 种子写入用 INSERT OR IGNORE，以 industry.code / category.code / (synonym, locale) 唯一约束去重
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import all_models  # noqa: E402  # noqa: F401  ensure all imported
from app.models.industry_std import (  # noqa: E402
    CategoryAttribute,
    CategorySynonym,
    Industry,
    IndustryCategory,
)


# ---------------------------------------------------------------------------
# 1. 行业根节点
# ---------------------------------------------------------------------------
INDUSTRIES = [
    {
        "code": "motorcycle",
        "name": "摩托车及配件",
        "name_en": "Motorcycles & Parts",
        "description": "摩托车整车、配件、骑行装备、维修保养",
    },
    {
        "code": "outdoor",
        "name": "运动与户外",
        "name_en": "Sports & Outdoors",
        "description": "户外运动装备、露营、骑行等",
    },
]


# ---------------------------------------------------------------------------
# 2. 标准品类树 —— 摩托车及配件
#    结构用 (parent_code, code, name, name_en, slug) 表达；parent_code=None 为 root 子级
# ---------------------------------------------------------------------------
MOTORCYCLE_TREE: list[tuple[str | None, str, str, str, str, str]] = [
    # parent_code, code, name, name_en, slug, description
    # --- 1.1 摩托车整车 ---
    ("motorcycle", "mc_complete", "摩托车整车", "Complete Motorcycles", "complete-motorcycles", "成品摩托车整车"),
    ("mc_complete", "mc_sport", "跑车", "Sport Bikes", "sport-bikes", ""),
    ("mc_complete", "mc_adventure", "探险车", "Adventure Bikes", "adventure-bikes", ""),
    ("mc_complete", "mc_cruiser", "巡航车", "Cruisers", "cruisers", ""),
    ("mc_complete", "mc_naked", "街车", "Naked Bikes", "naked-bikes", ""),

    # --- 1.2 摩托车配件 ---
    ("motorcycle", "mc_parts", "摩托车配件", "Motorcycle Parts", "motorcycle-parts", ""),
    ("mc_parts", "mc_engine", "发动机与传动", "Engine & Drivetrain", "engine-drivetrain", ""),
    ("mc_parts", "mc_braking", "制动系统", "Braking System", "braking-system", ""),
    ("mc_parts", "mc_body", "车身与外观", "Body & Exterior", "body-exterior", ""),
    ("mc_parts", "mc_electronics", "车载电子", "Vehicle Electronics", "vehicle-electronics", ""),
    ("mc_parts", "mc_wheels", "轮胎与车轮", "Tires & Wheels", "tires-wheels", ""),
    ("mc_parts", "mc_lighting", "灯具与照明", "Lighting", "lighting", ""),
    ("mc_parts", "mc_chassis", "车架与悬挂", "Chassis & Suspension", "chassis-suspension", ""),

    # --- 1.3 骑行装备（核心品类，实际采集到的网站分类重点覆盖） ---
    ("motorcycle", "mc_gear", "骑行装备", "Riding Gear", "riding-gear", ""),
    ("mc_gear", "mc_helmet", "头盔", "Helmets", "helmets", "骑行安全头盔"),
    ("mc_gear", "mc_helmet_spare", "头盔配件", "Helmet Spares", "helmet-spares", "衬垫、面罩、扣具等"),
    ("mc_gear", "mc_jacket", "骑行服", "Motorcycle Jackets", "motorcycle-jackets", "含纺织、皮革、越野服"),
    ("mc_gear", "mc_trousers", "骑行裤", "Motorcycle Trousers", "motorcycle-trousers", ""),
    ("mc_gear", "mc_gloves", "手套", "Motorcycle Gloves", "motorcycle-gloves", ""),
    ("mc_gear", "mc_boots", "骑行靴", "Motorcycle Boots", "motorcycle-boots", ""),
    ("mc_gear", "mc_body_armour", "护具", "Body Armour", "body-armour", "护肘/护膝/护胸/护甲"),
    ("mc_gear", "mc_balaclava", "面罩与颈部", "Balaclava & Neck Tubes", "balaclava-neck-tubes", ""),
    ("mc_gear", "mc_base_layer", "内层与保暖", "Base Layers", "base-layers", ""),
    ("mc_gear", "mc_rain", "雨衣雨具", "Rain Gear", "rain-gear", ""),
    ("mc_gear", "mc_eyewear", "骑行眼镜", "Riding Eyewear", "riding-eyewear", ""),

    # --- 1.4 储物与行李 ---
    ("motorcycle", "mc_luggage", "储物与行李", "Luggage & Storage", "luggage-storage", ""),
    ("mc_luggage", "mc_topbox", "尾箱", "Top Boxes", "top-boxes", ""),
    ("mc_luggage", "mc_pannier", "边箱", "Panniers / Side Cases", "panniers", ""),
    ("mc_luggage", "mc_tankbag", "油箱包", "Tank Bags", "tank-bags", ""),
    ("mc_luggage", "mc_rucksack", "骑行背包", "Motorcycle Rucksacks", "motorcycle-rucksacks", ""),
    ("mc_luggage", "mc_tailbag", "后座包", "Tail Bags", "tail-bags", ""),
    ("mc_luggage", "mc_accessory", "行李配件", "Luggage Accessories", "luggage-accessories", "锁、带、支架等"),

    # --- 1.5 维修与保养 ---
    ("motorcycle", "mc_maintenance", "维修与保养", "Maintenance & Tools", "maintenance-tools", ""),
    ("mc_maintenance", "mc_oil", "机油与润滑剂", "Oils & Lubricants", "oils-lubricants", ""),
    ("mc_maintenance", "mc_tools", "工具", "Tools", "tools", ""),
    ("mc_maintenance", "mc_chain", "链条与传动保养", "Chain Care", "chain-care", ""),
]


# ---------------------------------------------------------------------------
# 3. 同义词 —— 每条 (code, locale, synonym, synonym_type, source)
#    覆盖文档 §3.4 示例 + 实际采集到的 11 个网站分类常见别名
# ---------------------------------------------------------------------------
SYNONYMS: list[tuple[str, str, str, str, str]] = [
    # --- 头盔系列 ---
    ("mc_helmet", "en", "Motorcycle Helmet", "translation", "seed"),
    ("mc_helmet", "en", "Helmets", "alias", "seed"),
    ("mc_helmet", "en", "Crash Helmet", "alias", "seed"),
    ("mc_helmet", "en", "Full Face Helmet", "alias", "seed"),
    ("mc_helmet", "en", "Open Face Helmet", "alias", "seed"),
    ("mc_helmet", "en", "Flip Up Helmet", "alias", "seed"),
    ("mc_helmet", "en", "Motocross Helmet", "alias", "seed"),
    ("mc_helmet", "zh", "摩托车头盔", "translation", "seed"),
    ("mc_helmet_spare", "en", "Helmet Spares", "alias", "seed"),
    ("mc_helmet_spare", "en", "Helmet Accessories", "alias", "seed"),
    ("mc_helmet_spare", "en", "Helmet Visors", "alias", "seed"),
    ("mc_helmet_spare", "en", "Helmet Pins", "alias", "seed"),
    ("mc_helmet_spare", "en", "Visors & Inserts", "alias", "seed"),

    # --- 制动 ---
    ("mc_braking", "en", "Brake System", "alias", "seed"),
    ("mc_braking", "en", "Brake Pads", "alias", "seed"),
    ("mc_braking", "en", "Brake Disc", "alias", "seed"),
    ("mc_braking", "en", "Brake Rotor", "alias", "seed"),
    ("mc_braking", "en", "Brakes", "abbreviation", "seed"),
    ("mc_braking", "zh", "制动系统", "translation", "seed"),

    # --- 行李 ---
    ("mc_topbox", "en", "Top Box", "alias", "seed"),
    ("mc_topbox", "en", "Top Case", "alias", "seed"),
    ("mc_topbox", "en", "Pannier Box", "alias", "seed"),
    ("mc_pannier", "en", "Panniers", "alias", "seed"),
    ("mc_pannier", "en", "Side Cases", "alias", "seed"),
    ("mc_pannier", "en", "Side Boxes", "alias", "seed"),
    ("mc_pannier", "en", "Motorcycle Luggage", "alias", "seed"),
    ("mc_tankbag", "en", "Tank Bags", "alias", "seed"),
    ("mc_tankbag", "en", "Tank Backpack", "alias", "seed"),
    ("mc_rucksack", "en", "Motorcycle Rucksack", "alias", "seed"),
    ("mc_rucksack", "en", "Motorcycle Backpack", "alias", "seed"),
    ("mc_rucksack", "en", "Rucksacks", "alias", "seed"),
    ("mc_tailbag", "en", "Tail Bags", "alias", "seed"),
    ("mc_tailbag", "en", "Seat Bags", "alias", "seed"),

    # --- 骑行服 ---
    ("mc_jacket", "en", "Motorcycle Jacket", "alias", "seed"),
    ("mc_jacket", "en", "Motorcycle Clothing", "alias", "seed"),
    ("mc_jacket", "en", "Motorcycle Textile Clothing", "alias", "seed"),
    ("mc_jacket", "en", "Motorcycle Leather Clothing", "alias", "seed"),
    ("mc_jacket", "en", "Jackets", "alias", "seed"),
    ("mc_jacket", "zh", "骑行服", "translation", "seed"),
    ("mc_trousers", "en", "Motorcycle Trousers", "alias", "seed"),
    ("mc_trousers", "en", "Motorcycle Pants", "alias", "seed"),
    ("mc_trousers", "en", "Trousers", "alias", "seed"),
    ("mc_gloves", "en", "Motorcycle Gloves", "alias", "seed"),
    ("mc_gloves", "en", "Gloves", "alias", "seed"),
    ("mc_gloves", "en", "Motorcycle Textile Gloves", "alias", "seed"),
    ("mc_gloves", "en", "Motorcycle Leather Gloves", "alias", "seed"),
    ("mc_boots", "en", "Motorcycle Boots", "alias", "seed"),
    ("mc_boots", "en", "Biker Boots", "alias", "seed"),
    ("mc_boots", "en", "Boots & Shoes", "alias", "seed"),
    ("mc_boots", "en", "Short Boots", "alias", "seed"),
    ("mc_body_armour", "en", "Body Armour", "alias", "seed"),
    ("mc_body_armour", "en", "Protection", "alias", "seed"),
    ("mc_body_armour", "en", "Protective Clothing", "alias", "seed"),
    ("mc_balaclava", "en", "Balaclava", "alias", "seed"),
    ("mc_balaclava", "en", "Neck Tubes", "alias", "seed"),
    ("mc_balaclava", "en", "Face Masks", "alias", "seed"),
    ("mc_balaclava", "en", "Balaclava Neck Tubes & Face Masks", "alias", "seed"),
    ("mc_base_layer", "en", "Base Layers", "alias", "seed"),

    # --- 配件与装饰 ---
    ("mc_body", "en", "Bodywork", "alias", "seed"),
    ("mc_body", "en", "Bodywork Fairings", "alias", "seed"),
    ("mc_body", "en", "Motorcycle Fairings", "alias", "seed"),
    ("mc_electronics", "en", "Vehicle Electronics", "alias", "seed"),
    ("mc_electronics", "en", "Motorcycle Accessories", "alias", "seed"),
    ("mc_electronics", "en", "All Other Motorcycle Accessories", "alias", "seed"),
    ("mc_electronics", "en", "Mobile Accessories", "alias", "seed"),
    ("mc_electronics", "en", "Device Holder & Mounts", "alias", "seed"),
    ("mc_lighting", "en", "Lighting", "alias", "seed"),
    ("mc_lighting", "en", "LED Lights", "alias", "seed"),

    # --- 引擎与维修 ---
    ("mc_engine", "en", "Engine Parts", "alias", "seed"),
    ("mc_engine", "en", "Motorcycle Engine", "alias", "seed"),
    ("mc_maintenance", "en", "Maintenance", "alias", "seed"),
    ("mc_maintenance", "en", "Motorcycle Care", "alias", "seed"),
    ("mc_chain", "en", "Chain Care", "alias", "seed"),
    ("mc_chain", "en", "Chains & Sprockets", "alias", "seed"),
    ("mc_tools", "en", "Tools", "alias", "seed"),
    ("mc_tools", "en", "Garage Tools", "alias", "seed"),

    # --- 整车 ---
    ("mc_complete", "en", "Motorcycles", "alias", "seed"),
    ("mc_complete", "zh", "摩托车整车", "translation", "seed"),

    # --- 越野细分 ---
    ("mc_sport", "en", "Sport", "alias", "seed"),
    ("mc_sport", "en", "Supersport", "alias", "seed"),
    ("mc_adventure", "en", "Adventure", "alias", "seed"),
    ("mc_adventure", "en", "Dual Sport", "alias", "seed"),
    ("mc_adventure", "en", "Touring", "alias", "seed"),
]


# ---------------------------------------------------------------------------
# 4. 属性定义（Phase 1 只存定义，不强校验）
# ---------------------------------------------------------------------------
ATTRIBUTES: list[tuple[str, str, str, str, bool, bool]] = [
    # (category_code, attribute_code, name, data_type, is_required, is_filterable)
    ("mc_helmet", "helmet_size", "头盔尺码", "enum", True, True),
    ("mc_helmet", "helmet_standard", "认证标准", "enum", False, True),  # ECE / DOT / Snell
    ("mc_helmet", "helmet_material", "材质", "enum", False, True),
    ("mc_helmet", "helmet_type", "头盔类型", "enum", True, True),  # full / open / flip / motocross
    ("mc_boots", "boots_size", "靴子尺码", "enum", True, True),
    ("mc_boots", "boots_type", "靴子类型", "enum", False, True),  # touring / motocross / short
    ("mc_gloves", "gloves_size", "手套尺码", "enum", True, True),
    ("mc_jacket", "jacket_size", "夹克尺码", "enum", True, True),
    ("mc_jacket", "jacket_material", "材质", "enum", False, True),  # textile / leather
    ("mc_braking", "brake_type", "制动类型", "enum", False, True),  # disc / drum
    ("mc_topbox", "topbox_capacity", "容量", "number", True, True),
    ("mc_rucksack", "rucksack_capacity", "容量", "number", True, True),
    ("mc_pannier", "pannier_capacity", "容量", "number", True, True),
]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower()).strip()


def migrate() -> dict:
    t0 = time.perf_counter()
    stats = {"industries": 0, "categories": 0, "synonyms": 0, "attributes": 0}

    # 1) 建表（create_all 对已存在表跳过）
    Base.metadata.create_all(engine)

    db = SessionLocal()
    try:
        # 2) 写行业根节点
        industries_by_code: dict[str, Industry] = {}
        for d in INDUSTRIES:
            ind = db.query(Industry).filter(Industry.code == d["code"]).one_or_none()
            if ind is None:
                ind = Industry(**d)
                db.add(ind)
                db.flush()
                stats["industries"] += 1
            industries_by_code[d["code"]] = ind

        # 3) 写品类树
        #    第一遍：只写 industry_id + parent_code=None 的 root level
        #    第二遍：按 code→id 映射补齐 parent_id（需要两级插入）
        # 约定：每条元组 (parent_code 或 "motorcycle", code, name, name_en, slug, desc)
        # dict 用真正的 category code（第二列）做 key
        tree_code_to_parent_code: dict[str, str | None] = {}
        tree_code_to_row: dict[str, tuple] = {}
        for row in MOTORCYCLE_TREE:
            parent_code = row[0]
            code = row[1]
            tree_code_to_parent_code[code] = parent_code if parent_code != "motorcycle" else None
            tree_code_to_row[code] = row

        industry_obj = industries_by_code["motorcycle"]

        category_by_code: dict[str, IndustryCategory] = {}
        # 先写 parent=None 的 level=1，再补 level>=2
        for code, parent_code in tree_code_to_parent_code.items():
            cat = db.query(IndustryCategory).filter(
                IndustryCategory.industry_id == industry_obj.id,
                IndustryCategory.code == code,
            ).one_or_none()
            if cat is not None:
                category_by_code[code] = cat
                continue
            cat = IndustryCategory(
                industry_id=industry_obj.id,
                parent_id=None,  # 先写，第二轮补
                code=code,
                name=tree_code_to_row[code][2],
                name_en=tree_code_to_row[code][3],
                slug=tree_code_to_row[code][4],
                level=1,
                description=tree_code_to_row[code][5],
                sort_order=list(tree_code_to_row).index(code),
            )
            db.add(cat)
            db.flush()
            category_by_code[code] = cat
            stats["categories"] += 1

        # 第二轮：补 parent_id + level + path
        code_ids: dict[str, int] = {c.code: c.id for c in category_by_code.values()}
        for cat in category_by_code.values():
            parent_code = tree_code_to_parent_code[cat.code]
            if parent_code and parent_code in code_ids:
                cat.parent_id = code_ids[parent_code]
                parent = category_by_code[parent_code]
                cat.level = parent.level + 1
                cat.path = f"{parent.path}/{cat.id}" if parent.path else f"{parent.id}/{cat.id}"
            else:
                cat.level = 1
                cat.path = str(cat.id)

        # 4) 写同义词
        for cat_code, locale, syn, stype, src in SYNONYMS:
            cat = category_by_code.get(cat_code)
            if cat is None:
                continue
            exists = (
                db.query(CategorySynonym)
                .filter(
                    CategorySynonym.category_id == cat.id,
                    CategorySynonym.locale == locale,
                    CategorySynonym.synonym == syn,
                )
                .one_or_none()
            )
            if exists is None:
                db.add(
                    CategorySynonym(
                        category_id=cat.id,
                        locale=locale,
                        synonym=syn,
                        normalized_synonym=_norm(syn),
                        synonym_type=stype,
                        source=src,
                    )
                )
                stats["synonyms"] += 1

        # 5) 写属性
        for cat_code, attr_code, name, dtype, req, filt in ATTRIBUTES:
            cat = category_by_code.get(cat_code)
            if cat is None:
                continue
            exists = (
                db.query(CategoryAttribute)
                .filter(
                    CategoryAttribute.category_id == cat.id,
                    CategoryAttribute.attribute_code == attr_code,
                )
                .one_or_none()
            )
            if exists is None:
                db.add(
                    CategoryAttribute(
                        category_id=cat.id,
                        attribute_code=attr_code,
                        name=name,
                        data_type=dtype,
                        is_required=req,
                        is_filterable=filt,
                    )
                )
                stats["attributes"] += 1

        db.commit()
    finally:
        db.close()

    stats["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return stats


if __name__ == "__main__":
    s = migrate()
    print("Phase 1 迁移完成：")
    for k, v in s.items():
        print(f"  {k}: {v}")
