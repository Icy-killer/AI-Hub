"""仿手写稿 · 数据存取层。

**所有数据进工作台统一数据库 `hub.db`**，表名前缀 `handwriting_`：

    handwriting_fonts      字体库（个人笔迹字体 + 开源手写体 + 元数据）
    handwriting_templates  稿纸/试卷模板
    handwriting_tasks      填字任务记录（渲染一次 = 一条）
    handwriting_sessions   使用记录

本模块是**唯一**写这些表的地方；其它层（server / tools）只调这里的函数。
"""
from __future__ import annotations

import json
import time
from typing import Any

from hub import db

from . import config


# ---------------------------------------------------------------------------
# 字体库
# ---------------------------------------------------------------------------

def list_fonts(
    *,
    source: str | None = None,
    style: str | None = None,
    keyword: str | None = None,
) -> list[dict[str, Any]]:
    """字体库清单。"""
    sql = "SELECT * FROM handwriting_fonts WHERE 1=1"
    params: list[Any] = []
    if source:
        sql += " AND source=?"
        params.append(source)
    if style:
        sql += " AND style=?"
        params.append(style)
    if keyword:
        sql += " AND (name LIKE ? OR family LIKE ? OR note LIKE ? OR tags LIKE ?)"
        params.extend([f"%{keyword}%"] * 4)
    sql += " ORDER BY (licence='ofl') DESC, style, family"
    return [dict(r) for r in db.query(sql, params)]


def get_font(font_id: int) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM handwriting_fonts WHERE id=?", (font_id,))
    return dict(r) if r else None


def upsert_font(entry: dict[str, Any]) -> int:
    """写入/更新一款字体。返回 id。

    以 ``path`` 为唯一键——同一个文件只登记一次。
    """
    path = entry.get("path") or ""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    row = {
        "path": path,
        "name": entry.get("name") or Path(path).stem,
        "family": entry.get("family") or "",
        "style": entry.get("style") or "",
        "note": entry.get("note") or "",
        "licence": entry.get("licence") or "unknown",
        "source": entry.get("source") or "",
        "source_url": entry.get("source_url") or "",
        "bytes": int(entry.get("bytes") or 0),
        "glyphs": int(entry.get("glyphs") or 0),
        "cjk": int(entry.get("cjk") or 0),
        "tags": entry.get("tags") or "",
        "is_personal": 1 if entry.get("is_personal") else 0,
        "personal": entry.get("personal") or "",
        "photo": entry.get("photo") or "",
        "params": entry.get("params") or "",
        "created_at": now,
        "updated_at": now,
    }
    existing = db.query_one("SELECT id FROM handwriting_fonts WHERE path=?", (path,))
    if existing:
        db.execute(
            "UPDATE handwriting_fonts SET name=:name, family=:family, style=:style,"
            " note=:note, licence=:licence, source=:source, source_url=:source_url,"
            " bytes=:bytes, glyphs=:glyphs, cjk=:cjk, tags=:tags, is_personal=:is_personal,"
            " personal=:personal, photo=:photo, params=:params, updated_at=:updated_at"
            " WHERE path=:path",
            row,
        )
        return int(existing["id"])
    cols = ",".join(row.keys())
    marks = ",".join(":" + k for k in row)
    return db.execute(f"INSERT INTO handwriting_fonts ({cols}) VALUES ({marks})", row)


def delete_font(font_id: int) -> None:
    db.execute("DELETE FROM handwriting_fonts WHERE id=?", (font_id,))


def font_count() -> int:
    r = db.query_one("SELECT COUNT(*) AS n FROM handwriting_fonts")
    return int(r["n"]) if r else 0


# ---------------------------------------------------------------------------
# 模板（稿纸 / 试卷）
# ---------------------------------------------------------------------------

def list_templates(kind: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM handwriting_templates WHERE 1=1"
    params: list[Any] = []
    if kind:
        sql += " AND kind=?"
        params.append(kind)
    sql += " ORDER BY kind, name"
    return [dict(r) for r in db.query(sql, params)]


def upsert_template(entry: dict[str, Any]) -> int:
    path = entry.get("path") or ""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    row = {
        "path": path,
        "name": entry.get("name") or Path(path).stem,
        "kind": entry.get("kind") or "paper",
        "width": int(entry.get("width") or 0),
        "height": int(entry.get("height") or 0),
        "note": entry.get("note") or "",
        "meta": entry.get("meta") or "",
        "created_at": now,
        "updated_at": now,
    }
    existing = db.query_one("SELECT id FROM handwriting_templates WHERE path=?", (path,))
    if existing:
        db.execute(
            "UPDATE handwriting_templates SET name=:name, kind=:kind, width=:width,"
            " height=:height, note=:note, meta=:meta, updated_at=:updated_at WHERE path=:path",
            row,
        )
        return int(existing["id"])
    cols = ",".join(row.keys())
    marks = ",".join(":" + k for k in row)
    return db.execute(f"INSERT INTO handwriting_templates ({cols}) VALUES ({marks})", row)


# ---------------------------------------------------------------------------
# 任务（一次渲染 = 一条）
# ---------------------------------------------------------------------------

def record_task(entry: dict[str, Any]) -> int:
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    row = {
        "ts": now,
        "kind": entry.get("kind") or "render",     # render | pdf | font_build | extract
        "text": entry.get("text") or "",
        "chars": int(entry.get("chars") or 0),
        "font": entry.get("font") or "",
        "paper": entry.get("paper") or "",
        "seed": entry.get("seed"),
        "pages": int(entry.get("pages") or 1),
        "params": entry.get("params") or "",
        "output": entry.get("output") or "",
        "duration_ms": int(entry.get("duration_ms") or 0),
        "status": entry.get("status") or "ok",
        "note": entry.get("note") or "",
    }
    cols = ",".join(row.keys())
    marks = ",".join(":" + k for k in row)
    return db.execute(f"INSERT INTO handwriting_tasks ({cols}) VALUES ({marks})", row)


def list_tasks(limit: int = 50) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in db.query(
            "SELECT * FROM handwriting_tasks ORDER BY id DESC LIMIT ?", (limit,)
        )
    ]


# ---------------------------------------------------------------------------
# 会话（使用记录）
# ---------------------------------------------------------------------------

def open_session(*, agent: str = "user", meta: dict[str, Any] | None = None) -> int:
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    return db.execute(
        "INSERT INTO handwriting_sessions (started_at, ended_at, agent, tasks, meta)"
        " VALUES (?, ?, ?, 0, ?)",
        (now, None, agent, json.dumps(meta or {}, ensure_ascii=False)),
    )


def close_session(session_id: int, *, tasks: int = 0, meta: dict[str, Any] | None = None) -> None:
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    if meta:
        db.execute(
            "UPDATE handwriting_sessions SET ended_at=?, tasks=?, meta=? WHERE id=?",
            (now, tasks, json.dumps(meta, ensure_ascii=False), session_id),
        )
    else:
        db.execute(
            "UPDATE handwriting_sessions SET ended_at=?, tasks=? WHERE id=?",
            (now, tasks, session_id),
        )


def list_sessions(limit: int = 50) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in db.query(
            "SELECT * FROM handwriting_sessions ORDER BY id DESC LIMIT ?", (limit,)
        )
    ]


def stats() -> dict[str, Any]:
    """给 /api/health 与工作台总览用。"""
    out: dict[str, Any] = {}
    for key, sql in (
        ("fonts", "SELECT COUNT(*) AS n FROM handwriting_fonts"),
        ("personal_fonts", "SELECT COUNT(*) AS n FROM handwriting_fonts WHERE is_personal=1"),
        ("templates", "SELECT COUNT(*) AS n FROM handwriting_templates"),
        ("tasks", "SELECT COUNT(*) AS n FROM handwriting_tasks"),
        ("sessions", "SELECT COUNT(*) AS n FROM handwriting_sessions"),
    ):
        r = db.query_one(sql)
        out[key] = int(r["n"]) if r else 0
    return out
