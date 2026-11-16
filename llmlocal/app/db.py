"""SQLAlchemy 引擎 / 会话 / 基类。默认 SQLite，可切 PostgreSQL。"""

from __future__ import annotations

import logging
import time

from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_config

log = logging.getLogger(__name__)

_cfg = get_config()
_db_url = _cfg.database_url

_engine_kwargs: dict = {"pool_pre_ping": True}
if _db_url.startswith("sqlite"):
    # timeout：等待锁的秒数；全店采集 + 定时任务并发写库时需要
    _engine_kwargs["connect_args"] = {"check_same_thread": False, "timeout": 60}

engine = create_engine(_db_url, **_engine_kwargs)

if _db_url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=60000")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        # 32MB 页缓存（负号是页数×1024），SQLite 默认约 8MB
        cursor.execute("PRAGMA cache_size=-32000")
        cursor.execute("PRAGMA temp_store=MEMORY")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


# 补列默认值覆盖：仅 Python 端 default 表达不了的语义（JSON 文本等）
_DEFAULT_OVERRIDES: dict[tuple[str, str], str] = {
    ("products", "crawl_collections"): "'[]'",
}


def _server_default_sql(col) -> str | None:
    """NOT NULL 补列必须带服务端默认值，否则 PostgreSQL / SQLite 拒绝建列。"""
    key = (col.table.name, col.name)
    if key in _DEFAULT_OVERRIDES:
        return _DEFAULT_OVERRIDES[key]
    if col.nullable:
        return None
    try:
        py_type = col.type.python_type
    except NotImplementedError:
        return None
    if py_type is bool:
        return "FALSE"
    if py_type in (int, float):
        return "0"
    if py_type is str:
        return "''"
    return None


def _ensure_columns(target_engine=None) -> None:
    """通用轻量迁移：按模型元数据为已存在的旧表补齐缺失列与索引。

    SQLite / PostgreSQL 通用：列类型由目标方言编译，NOT NULL 列自动带默认值，
    对已有数据行安全回填。新增模型列后无需写 DDL 脚本，重启即可对齐。
    """
    from sqlalchemy import inspect, text

    engine_ = target_engine or engine
    insp = inspect(engine_)
    existing_tables = set(insp.get_table_names())
    dialect = engine_.dialect
    added: list[str] = []

    with engine_.begin() as conn:
        for table_name, table in Base.metadata.tables.items():
            if table_name not in existing_tables:
                continue
            existing_cols = {c["name"] for c in insp.get_columns(table_name)}
            for col in table.columns:
                if col.name in existing_cols:
                    continue
                ddl = f"ALTER TABLE {table_name} ADD COLUMN {col.name} {col.type.compile(dialect=dialect)}"
                # NOT NULL 仅在能给出默认值时保留：否则 SQLite/PG 无法为旧行回填
                default = _server_default_sql(col)
                if not col.nullable and default:
                    ddl += f" NOT NULL DEFAULT {default}"
                elif default:
                    ddl += f" DEFAULT {default}"
                conn.execute(text(ddl))
                added.append(f"{table_name}.{col.name}")

            # 补列对应的索引同步（如 ads.advertiser_id）
            existing_idx = {i["name"] for i in insp.get_indexes(table_name)}
            for col in table.columns:
                index_name = f"ix_{table_name}_{col.name}"
                if not col.index or index_name in existing_idx:
                    continue
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS {index_name} ON {table_name} ({col.name})"))

    if added:
        log.info("轻量迁移补列 %s 个：%s", len(added), ", ".join(added))


def init_db() -> None:
    """建表（幂等）+ 旧表补列。"""
    from app.models import all_models  # noqa: F401  触发模型注册
    Base.metadata.create_all(bind=engine)
    _ensure_columns()


def get_db() -> Session:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def commit_with_retry(session: Session, *, attempts: int = 12, replay=None) -> None:
    """SQLite 并发写时重试 commit。

    rollback 会丢弃待提交对象，因此重试必须配合 replay 重建数据；
    未提供 replay 时遇到锁立即抛出，交由调用方按失败记账，避免「提交成功但什么都没写」。
    """
    last: Exception | None = None
    for i in range(max(1, attempts)):
        try:
            session.commit()
            return
        except OperationalError as exc:
            last = exc
            session.rollback()
            msg = str(exc).lower()
            if "locked" not in msg and "busy" not in msg:
                raise
            if replay is None:
                raise
            replay()
            time.sleep(min(2.5, 0.15 * (i + 1)))
    if last:
        raise last
