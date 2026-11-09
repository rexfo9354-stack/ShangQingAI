"""数据库备份 / 恢复 / 演练 + 轮转清理（Phase 0 · V2.0 实施方案 §9.5）。

- SQLite：sqlite3 online backup API（服务运行中可安全备份，含 WAL 数据）；
- PostgreSQL：调用 pg_dump 输出可读 SQL（镜像内需 postgresql-client）；
- 保留策略：按文件修改时间清理超过 BACKUP_RETENTION_DAYS 的备份；
- 恢复与演练：`--restore` 还原到目标库，`--drill` 备份→还原到临时库→比对行数。

用法：
    python -m app.services.backup                # 备份一次
    python -m app.services.backup --restore F    # 从备份文件恢复
    python -m app.services.backup --drill        # 备份 + 恢复演练（不改动生产库）
"""

from __future__ import annotations

import gzip
import logging
import os
import shutil
import sqlite3
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.config import get_config

log = logging.getLogger(__name__)

_SCHEDULER = None
_BACKUP_PREFIX = "llm_backup_"
_PG_BACKUP_SUFFIXES = (".sql", ".sql.gz")


# ---------------------------------------------------------------- 路径 / 引擎判断
def _is_sqlite(database_url: str) -> bool:
    return database_url.startswith("sqlite")


def _is_postgres(database_url: str) -> bool:
    return database_url.startswith("postgresql") or database_url.startswith("postgres")


def _parse_sqlite_path(database_url: str) -> Path | None:
    if not _is_sqlite(database_url):
        return None
    raw = database_url.split("sqlite:///")[-1]
    if not raw:
        return None
    return Path(raw)


def _pg_conn(database_url: str) -> dict[str, str]:
    """把 SQLAlchemy URL 拆成 pg_dump/psql 需要的连接参数（不回显密码）。"""
    from sqlalchemy.engine import make_url

    u = make_url(database_url)
    return {
        "host": u.host or "localhost",
        "port": str(u.port or 5432),
        "user": u.username or "postgres",
        "password": u.password or "",
        "dbname": u.database or "postgres",
    }


def _pg_env(conn: dict[str, str]) -> dict[str, str]:
    env = dict(os.environ)
    if conn["password"]:
        env["PGPASSWORD"] = conn["password"]
    return env


# ---------------------------------------------------------------- SQLite 备份 / 恢复
def _backup_sqlite(src: Path, out_dir: Path) -> dict[str, Any]:
    if not src.exists():
        return {"ok": False, "reason": f"源库不存在: {src.name}"}
    dst = out_dir / f"{_BACKUP_PREFIX}{_stamp()}.db"
    try:
        con = sqlite3.connect(str(src))
        try:
            dest = sqlite3.connect(str(dst))
            try:
                with dest:
                    con.backup(dest)
            finally:
                dest.close()
        finally:
            con.close()
    except sqlite3.Error as exc:
        _safe_unlink(dst)
        return {"ok": False, "reason": f"备份失败: {exc}"}
    return {"ok": True, "file": str(dst), "size_bytes": dst.stat().st_size}


def _restore_sqlite(archive: Path, target: Path) -> dict[str, Any]:
    if not archive.exists():
        return {"ok": False, "reason": "备份文件不存在"}
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        src = sqlite3.connect(str(archive))
        try:
            dst = sqlite3.connect(str(target))
            try:
                with dst:
                    src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
    except sqlite3.Error as exc:
        return {"ok": False, "reason": f"恢复失败: {exc}"}
    return {"ok": True, "target": str(target), "tables": _sqlite_counts(target)}


def _sqlite_counts(path: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    try:
        con = sqlite3.connect(str(path))
        try:
            names = [
                r[0]
                for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            ]
            for name in names:
                counts[name] = con.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error as exc:
        log.warning("读取 SQLite 行数失败: %s", exc)
    return counts


# ---------------------------------------------------------------- PostgreSQL 备份 / 恢复
def _pg_dump(conn: dict[str, str], out_dir: Path) -> dict[str, Any]:
    binary = shutil.which("pg_dump")
    if not binary:
        return {"ok": False, "reason": "未找到 pg_dump（镜像需安装 postgresql-client）"}
    dst = out_dir / f"{_BACKUP_PREFIX}{_stamp()}.sql.gz"
    cmd = [
        binary, "--no-owner", "--no-privileges", "--clean", "--if-exists",
        "-h", conn["host"], "-p", conn["port"], "-U", conn["user"], "-d", conn["dbname"],
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, env=_pg_env(conn), timeout=1800,
        )
        if proc.returncode != 0:
            _safe_unlink(dst)
            return {"ok": False, "reason": f"pg_dump 失败: {proc.stderr.decode('utf-8', 'ignore')[:300]}"}
        with gzip.open(dst, "wb") as fh:
            fh.write(proc.stdout)
    except (subprocess.SubprocessError, OSError) as exc:
        _safe_unlink(dst)
        return {"ok": False, "reason": f"pg_dump 执行异常: {exc}"}
    return {"ok": True, "file": str(dst), "size_bytes": dst.stat().st_size}


def _psql(conn: dict[str, str], *, dbname: str | None = None, sql: str | None = None,
          sql_file: Path | None = None) -> subprocess.CompletedProcess:
    binary = shutil.which("psql")
    if not binary:
        raise FileNotFoundError("未找到 psql（镜像需安装 postgresql-client）")
    cmd = [
        binary, "-v", "ON_ERROR_STOP=1", "-t", "-A", "-q",
        "-h", conn["host"], "-p", conn["port"], "-U", conn["user"],
        "-d", dbname or conn["dbname"],
    ]
    if sql_file is not None:
        cmd += ["-f", str(sql_file)]
    else:
        cmd += ["-c", sql or ""]
    return subprocess.run(cmd, capture_output=True, env=_pg_env(conn), timeout=1800)


def _pg_table_names(conn: dict[str, str], *, dbname: str | None = None) -> list[str]:
    proc = _psql(conn, dbname=dbname, sql="SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")
    if proc.returncode != 0:
        return []
    return [line.strip() for line in proc.stdout.decode("utf-8", "ignore").splitlines() if line.strip()]


def _pg_counts(conn: dict[str, str], *, dbname: str | None = None) -> dict[str, int]:
    tables = _pg_table_names(conn, dbname=dbname)
    if not tables:
        return {}
    sql = " UNION ALL ".join(f"SELECT '{t}', count(*) FROM \"{t}\"" for t in tables)
    proc = _psql(conn, dbname=dbname, sql=sql)
    counts: dict[str, int] = {}
    if proc.returncode != 0:
        log.warning("读取 PG 行数失败: %s", proc.stderr.decode("utf-8", "ignore")[:200])
        return counts
    for line in proc.stdout.decode("utf-8", "ignore").splitlines():
        name, _, value = line.partition("|")
        if name and value.strip().isdigit():
            counts[name] = int(value)
    return counts


def _restore_postgres(archive: Path, conn: dict[str, str], *, dbname: str | None = None) -> dict[str, Any]:
    if not archive.exists():
        return {"ok": False, "reason": "备份文件不存在"}
    tmp: Path | None = None
    try:
        tmp = _filtered_sql(archive)
        proc = _psql(conn, dbname=dbname, sql_file=tmp)
        if proc.returncode != 0:
            return {"ok": False, "reason": f"psql 恢复失败: {proc.stderr.decode('utf-8', 'ignore')[:300]}"}
    except (FileNotFoundError, OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "reason": f"恢复执行异常: {exc}"}
    finally:
        if tmp is not None:
            _safe_unlink(tmp)
    return {"ok": True, "target": dbname or conn["dbname"], "tables": _pg_counts(conn, dbname=dbname)}


# 高版本 pg_dump 会写入服务端尚不认识的会话参数，恢复前剔除，保证跨版本可还原
_UNSUPPORTED_SET_PREFIXES = ("SET transaction_timeout",)


def _filtered_sql(archive: Path) -> Path:
    """解压（如需）并剔除目标服务端不支持的 SET 语句，返回可被 psql 直接执行的临时文件。"""
    tmp = archive.parent / f"_restore_{uuid.uuid4().hex[:8]}.sql"
    opener = gzip.open if archive.suffix == ".gz" else open
    with opener(archive, "rt", encoding="utf-8", errors="ignore") as src, \
            open(tmp, "w", encoding="utf-8") as dst:
        for line in src:
            if line.strip().startswith(_UNSUPPORTED_SET_PREFIXES):
                continue
            dst.write(line)
    return tmp


# ---------------------------------------------------------------- 统一入口
def run_backup(reason: str = "scheduled", cfg: Any | None = None) -> dict[str, Any]:
    """执行一次备份 + 轮转清理。返回结果字典（不抛出，供调度与 CLI 复用）。"""
    cfg = cfg or get_config()
    out_dir = Path(cfg.backup_dir)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "reason": f"备份目录不可用: {exc}"}

    if _is_sqlite(cfg.database_url):
        src = _parse_sqlite_path(cfg.database_url)
        if src is None:
            return {"ok": False, "reason": "无法解析 SQLite 路径"}
        result = _backup_sqlite(src, out_dir)
    elif _is_postgres(cfg.database_url):
        try:
            result = _pg_dump(_pg_conn(cfg.database_url), out_dir)
        except Exception as exc:  # noqa: BLE001  连接串异常不应打断调度
            return {"ok": False, "reason": f"PostgreSQL 备份异常: {exc}"}
    else:
        return {"ok": False, "reason": "DATABASE_URL 既非 SQLite 也非 PostgreSQL"}

    if not result.get("ok"):
        log.warning("备份失败(%s): %s", reason, result.get("reason"))
        return result

    pruned = prune_backups(out_dir, cfg.backup_retention_days)
    log.info("备份完成(%s) -> %s (%.1f MB)；清理过期备份 %s 个",
             reason, Path(result["file"]).name, result["size_bytes"] / 1048576, pruned)
    result["pruned"] = pruned
    return result


def run_drill(cfg: Any | None = None) -> dict[str, Any]:
    """备份 → 还原到临时目标 → 比对表/行数。生产库不受影响。"""
    cfg = cfg or get_config()
    backup = run_backup("drill", cfg)
    if not backup.get("ok"):
        return {"ok": False, "stage": "backup", **backup}

    archive = Path(backup["file"])
    if _is_sqlite(cfg.database_url):
        src = _parse_sqlite_path(cfg.database_url)
        tmp_target = Path(cfg.backup_dir) / f"drill_{uuid.uuid4().hex[:8]}.db"
        restored = _restore_sqlite(archive, tmp_target)
        if restored.get("ok"):
            src_counts = _sqlite_counts(src) if src and src.exists() else {}
            diff = _compare_counts(src_counts, restored.get("tables", {}))
            restored["diff"] = diff
            restored["ok"] = _diff_ok(diff)
        _safe_unlink(tmp_target)
        return {"ok": restored.get("ok", False), "stage": "restore", **restored}

    if _is_postgres(cfg.database_url):
        conn = _pg_conn(cfg.database_url)
        drill_db = f"llmlocal_drill_{uuid.uuid4().hex[:8]}"
        try:
            create = _psql(conn, dbname="postgres", sql=f'CREATE DATABASE "{drill_db}"')
            if create.returncode != 0:
                return {"ok": False, "stage": "create", "reason": create.stderr.decode("utf-8", "ignore")[:300]}
            restored = _restore_postgres(archive, conn, dbname=drill_db)
            if restored.get("ok"):
                diff = _compare_counts(_pg_counts(conn), restored.get("tables", {}))
                restored["diff"] = diff
                restored["ok"] = _diff_ok(diff)
            return {"ok": restored.get("ok", False), "stage": "restore", **restored}
        finally:
            _psql(conn, dbname="postgres", sql=f'DROP DATABASE IF EXISTS "{drill_db}"')

    return {"ok": False, "reason": "DATABASE_URL 既非 SQLite 也非 PostgreSQL"}


def _compare_counts(source: dict[str, int], restored: dict[str, int]) -> dict[str, Any]:
    missing = sorted(set(source) - set(restored))
    mismatch = {
        t: {"source": source[t], "restored": restored[t]}
        for t in sorted(set(source) & set(restored))
        if source[t] != restored[t]
    }
    return {"missing_tables": missing, "mismatch": mismatch}


def _diff_ok(diff: dict[str, Any]) -> bool:
    return not diff.get("missing_tables") and not diff.get("mismatch")


def restore_backup(archive: str | Path, cfg: Any | None = None) -> dict[str, Any]:
    """从备份文件恢复到 DATABASE_URL 指向的库（生产操作，调用方需自行停写）。"""
    cfg = cfg or get_config()
    archive = Path(archive)
    if _is_sqlite(cfg.database_url):
        target = _parse_sqlite_path(cfg.database_url)
        if target is None:
            return {"ok": False, "reason": "无法解析 SQLite 路径"}
        return _restore_sqlite(archive, target)
    if _is_postgres(cfg.database_url):
        return _restore_postgres(archive, _pg_conn(cfg.database_url))
    return {"ok": False, "reason": "DATABASE_URL 既非 SQLite 也非 PostgreSQL"}


def prune_backups(out_dir: Path, retention_days: int) -> int:
    """清理过期备份文件（纯文件操作，可单测）。返回删除数量。"""
    now = datetime.now(timezone.utc)
    removed = 0
    for p in out_dir.glob(f"{_BACKUP_PREFIX}*"):
        if p.is_dir() or not p.name.endswith((".db", *_PG_BACKUP_SUFFIXES)):
            continue
        try:
            mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
        except OSError:
            continue
        if (now - mtime) > timedelta(days=max(1, int(retention_days))):
            try:
                p.unlink()
                removed += 1
            except OSError as exc:
                log.warning("备份清理失败 %s: %s", p.name, exc)
    return removed


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def _safe_unlink(p: Path) -> None:
    try:
        p.unlink()
    except OSError:
        pass


def start_backup_scheduler() -> None:
    global _SCHEDULER
    cfg = get_config()
    if not cfg.backup_enabled:
        log.info("BACKUP_ENABLED=false，数据库备份调度未启动")
        return
    if _SCHEDULER is not None:
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        from apscheduler.triggers.interval import IntervalTrigger
    except ImportError:
        log.warning("未安装 APScheduler，备份调度未启动")
        return

    _SCHEDULER = BackgroundScheduler(timezone="UTC")
    _SCHEDULER.add_job(
        lambda: run_backup("scheduled"),
        IntervalTrigger(minutes=max(10, int(cfg.backup_interval_minutes))),
        id="db_backup",
        max_instances=1,
        coalesce=True,
    )
    _SCHEDULER.start()
    log.info("数据库备份调度已启动 · 每 %s 分钟 -> %s", cfg.backup_interval_minutes, cfg.backup_dir)


def stop_backup_scheduler() -> None:
    global _SCHEDULER
    if _SCHEDULER:
        _SCHEDULER.shutdown(wait=False)
        _SCHEDULER = None


if __name__ == "__main__":
    import argparse
    import json
    import logging as _logging

    _logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description="数据库备份 / 恢复 / 演练")
    parser.add_argument("--restore", metavar="FILE", help="从备份文件恢复到当前 DATABASE_URL")
    parser.add_argument("--drill", action="store_true", help="备份 + 恢复演练（不改动生产库）")
    args = parser.parse_args()

    if args.restore:
        out = restore_backup(args.restore)
    elif args.drill:
        out = run_drill()
    else:
        out = run_backup("manual")
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
