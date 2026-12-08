"""贾虎 AI 工作台 · 统一数据层。

设计原则：
  - **新模块的数据进 hub.db**，按模块前缀分表（plant_*、ai_*、hub_*）
  - **老库不迁移**：AI-Trader 继续用自己的 ai_trader.db，工作台只读聚合
  - **迁移机制**：`migrations/NNN_name.sql` 顺序执行，已执行的记录在
    `hub_schema_migrations` 表，不会重复跑

SQLite 特性：
  - WAL 模式（读写并发不互斥）
  - foreign_keys ON
  - busy_timeout 5s（避免多进程写冲突直接抛错）
"""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Sequence

from . import paths

_lock = threading.RLock()

SCHEMA_MIGRATIONS = """
CREATE TABLE IF NOT EXISTS hub_schema_migrations (
    name        TEXT PRIMARY KEY,
    applied_at  TEXT NOT NULL,
    checksum    TEXT NOT NULL
)
"""

SCHEMA_SETTINGS = """
CREATE TABLE IF NOT EXISTS hub_settings (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL
)
"""

SCHEMA_EVENTS = """
CREATE TABLE IF NOT EXISTS hub_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    level       TEXT NOT NULL DEFAULT 'info',
    category    TEXT NOT NULL DEFAULT 'system',
    message     TEXT NOT NULL,
    detail      TEXT,
    app_id      TEXT
)
"""

SCHEMA_BACKUPS = """
CREATE TABLE IF NOT EXISTS hub_backups (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    filename    TEXT NOT NULL,
    size_bytes  INTEGER NOT NULL DEFAULT 0,
    files       INTEGER NOT NULL DEFAULT 0,
    kind        TEXT NOT NULL DEFAULT 'manual',
    note        TEXT
)
"""

# 内置表：迁移脚本只管业务表
BUILTIN_SCHEMA = {
    "hub_schema_migrations": SCHEMA_MIGRATIONS,
    "hub_settings": SCHEMA_SETTINGS,
    "hub_events": SCHEMA_EVENTS,
    "hub_backups": SCHEMA_BACKUPS,
}


def _connect() -> sqlite3.Connection:
    paths.ensure_dirs()
    conn = sqlite3.connect(
        str(paths.DATA_DIR / "hub.db"),
        timeout=10.0,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def get_conn() -> sqlite3.Connection:
    """取一个连接。调用方负责 close()。

    线程安全：sqlite3 连接本身不是线程安全的，所以用一把锁串行化写操作，
    并允许跨线程复用（check_same_thread=False）。
    """
    return _connect()


# ---------------------------------------------------------------- 基础操作

def query(sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
    conn = _connect()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def query_one(sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
    rows = query(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: Sequence[Any] = ()) -> int:
    """执行写操作，返回 lastrowid。"""
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(sql, params)
            conn.commit()
            return cur.lastrowid or 0
        finally:
            conn.close()


def execute_many(sql: str, seq: Iterable[Sequence[Any]]) -> None:
    with _lock:
        conn = _connect()
        try:
            conn.executemany(sql, seq)
            conn.commit()
        finally:
            conn.close()


def table_exists(name: str) -> bool:
    r = query_one(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    )
    return r is not None


# ---------------------------------------------------------------- 迁移

def _applied_migrations() -> dict[str, str]:
    rows = query("SELECT name, checksum FROM hub_schema_migrations")
    return {r["name"]: r["checksum"] for r in rows}


def _checksum(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def migrate(verbose: bool = True) -> list[str]:
    """执行所有未应用的迁移。返回本次应用的迁移名列表。

    - 内置表（hub_*）在这里直接建，不走迁移文件
    - 迁移文件命名 `NNN_name.sql`，按文件名排序执行
    - 已执行的跳过；同名文件内容变了会记 warning（不自动重跑，避免破坏数据）
    """
    paths.ensure_dirs()

    # 1. 内置表
    with _lock:
        conn = _connect()
        try:
            for sql in BUILTIN_SCHEMA.values():
                conn.execute(sql)
            conn.commit()
        finally:
            conn.close()

    # 2. 迁移文件
    applied = _applied_migrations()
    done: list[str] = []
    mig_dir = paths.MIGRATIONS_DIR
    if not mig_dir.exists():
        return done

    files = sorted(mig_dir.glob("*.sql"))
    for f in files:
        name = f.name
        body = f.read_text(encoding="utf-8")
        ck = _checksum(body)
        if name in applied:
            if applied[name] != ck:
                if verbose:
                    print(f"[migrate] ⚠️  {name} 内容已变（不自动重跑，已有数据不冒险）")
            continue
        with _lock:
            conn = _connect()
            try:
                conn.executescript(body)
                conn.execute(
                    "INSERT INTO hub_schema_migrations (name, applied_at, checksum) "
                    "VALUES (?, datetime('now'), ?)",
                    (name, ck),
                )
                conn.commit()
            except sqlite3.Error as e:
                conn.rollback()
                raise RuntimeError(f"迁移 {name} 执行失败：{e}") from e
            finally:
                conn.close()
        done.append(name)
        if verbose:
            print(f"[migrate] ✅ {name}")

    return done


# ---------------------------------------------------------------- 设置

def get_setting(key: str, default: Any = None) -> Any:
    import json
    try:
        r = query_one("SELECT value FROM hub_settings WHERE key=?", (key,))
    except Exception:
        # ★ 表还没建（★ ★ 桌面版首次启动时，★ ★ 导入配置的时机可能早于建表）★★
        return default
    if r is None:
        return default
    try:
        return json.loads(r["value"])
    except json.JSONDecodeError:
        return default


def set_setting(key: str, value: Any) -> None:
    import json
    execute(
        "INSERT INTO hub_settings (key, value, updated_at) VALUES (?, ?, datetime('now')) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, json.dumps(value, ensure_ascii=False)),
    )


def all_settings() -> dict[str, Any]:
    import json
    out: dict[str, Any] = {}
    for r in query("SELECT key, value FROM hub_settings"):
        try:
            out[r["key"]] = json.loads(r["value"])
        except json.JSONDecodeError:
            continue
    return out


# ---------------------------------------------------------------- 事件

def log_event(
    message: str,
    *,
    level: str = "info",
    category: str = "system",
    detail: str | None = None,
    app_id: str | None = None,
) -> None:
    """记一条事件流水。永不抛错——日志失败不该影响主流程。"""
    try:
        execute(
            "INSERT INTO hub_events (ts, level, category, message, detail, app_id) "
            "VALUES (datetime('now','localtime'), ?, ?, ?, ?, ?)",
            (level, category, message, detail, app_id),
        )
    except sqlite3.Error:
        pass


def recent_events(limit: int = 50, app_id: str | None = None) -> list[dict[str, Any]]:
    if app_id:
        rows = query(
            "SELECT * FROM hub_events WHERE app_id=? ORDER BY id DESC LIMIT ?",
            (app_id, limit),
        )
    else:
        rows = query("SELECT * FROM hub_events ORDER BY id DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- 只读聚合外部库

def read_only_conn(db_path: str | Path) -> sqlite3.Connection | None:
    """以只读模式打开一个外部 SQLite 库（用于聚合老库，绝不误写）。

    用 file: URI + mode=ro，物理上杜绝写入。
    """
    p = Path(db_path).expanduser()
    if not p.exists():
        return None
    try:
        uri = f"file:{p}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.Error:
        return None


def wait_for_db(path: Path, timeout: float = 5.0) -> bool:
    """等 SQLite 文件出现（有些服务是异步建库的）。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if path.exists():
            return True
        time.sleep(0.2)
    return False
