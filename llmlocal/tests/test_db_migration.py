"""通用轻量迁移（旧库补列）：SQLite 下验证补列、默认值回填、索引补齐与幂等。"""

from sqlalchemy import create_engine, inspect, text

from app.db import _ensure_columns
from app.models import all_models  # noqa: F401  触发模型注册

PHASE2_REVIEW_COLS = {
    "confidence",
    "analysis_source",
    "review_language",
    "feature_request",
    "product_attribute",
    "analyzed_at",
    "llm_model",
}


def _legacy_engine(tmp_path):
    """构造只有旧版表结构的库（含数据行），模拟线上 PostgreSQL 补列前的状态。"""
    eng = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with eng.begin() as conn:
        conn.execute(text(
            "CREATE TABLE reviews (id INTEGER PRIMARY KEY, product_id INTEGER, "
            "external_id VARCHAR(120), rating INTEGER)"
        ))
        conn.execute(text("INSERT INTO reviews (product_id, external_id, rating) VALUES (1, 'r1', 5)"))
        conn.execute(text(
            "CREATE TABLE ads (id INTEGER PRIMARY KEY, competitor_id INTEGER, "
            "headline VARCHAR(300))"
        ))
        conn.execute(text("INSERT INTO ads (competitor_id, headline) VALUES (1, 'h1')"))
    return eng


def test_adds_missing_phase2_review_columns(tmp_path):
    eng = _legacy_engine(tmp_path)
    _ensure_columns(eng)
    cols = {c["name"] for c in inspect(eng).get_columns("reviews")}
    assert PHASE2_REVIEW_COLS <= cols


def test_not_null_columns_backfilled_for_existing_rows(tmp_path):
    eng = _legacy_engine(tmp_path)
    _ensure_columns(eng)
    with eng.connect() as conn:
        row = conn.execute(text(
            "SELECT analysis_source, llm_model, analyzed FROM reviews WHERE external_id = 'r1'"
        )).one()
    # NOT NULL 补列带服务端默认值，旧行被安全回填而非报错
    assert row[0] == "" and row[1] == "" and row[2] == 0


def test_creates_index_for_added_column(tmp_path):
    eng = _legacy_engine(tmp_path)
    _ensure_columns(eng)
    idx = {i["name"] for i in inspect(eng).get_indexes("ads")}
    assert "ix_ads_advertiser_id" in idx


def test_migration_is_idempotent(tmp_path):
    eng = _legacy_engine(tmp_path)
    _ensure_columns(eng)
    before = {c["name"] for c in inspect(eng).get_columns("reviews")}
    _ensure_columns(eng)  # 二次执行不得报错、不得重复补列
    assert {c["name"] for c in inspect(eng).get_columns("reviews")} == before
