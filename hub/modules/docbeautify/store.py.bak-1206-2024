"""文档美化 · 数据存取层。

统一库 ``data/hub.db``，表前缀 ``docbeautify_``。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from hub import db


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _row(r: Any) -> dict[str, Any]:
    d = dict(r)
    for k in ("source_json", "outline_json", "issues_json", "hits_json",
              "rewrite_json", "palette_json", "layout_json", "font_json"):
        if k in d and isinstance(d.get(k), str) and d[k]:
            try:
                d[k] = json.loads(d[k])
            except (ValueError, TypeError):
                d[k] = {} if k in ("source_json", "outline_json",
                                   "palette_json", "layout_json",
                                   "font_json") else []
        elif k in d and d.get(k) is None:
            d[k] = {} if k in ("source_json", "outline_json", "palette_json",
                               "layout_json", "font_json") else []
    for k in ("ai_used", "ai_fallback", "enabled"):
        if k in d:
            d[k] = bool(d.get(k))
    return d


# ================================================================
# 任务
# ================================================================
def list_tasks(limit: int = 60) -> list[dict[str, Any]]:
    """任务列表（不含大字段，节省带宽）。"""
    rows = db.query(
        "SELECT id, title, source_name, source_ext, source_size, source_kind,"
        " out_format, out_path, out_name, out_size, style_key, audience,"
        " anti_ai, status, error, ai_used, ai_fallback, duration_ms,"
        " created_at, updated_at"
        " FROM docbeautify_tasks ORDER BY id DESC LIMIT ?", (int(limit),))
    return [dict(r) for r in rows]


def get_task(tid: int) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM docbeautify_tasks WHERE id=?", (int(tid),))
    return _row(rows[0]) if rows else None


def create_task(data: dict[str, Any]) -> int:
    now_ = now()
    payload = {
        "title": str(data.get("title") or ""),
        "source_name": str(data.get("source_name") or ""),
        "source_ext": str(data.get("source_ext") or ""),
        "source_path": str(data.get("source_path") or ""),
        "source_size": int(data.get("source_size") or 0),
        "source_kind": str(data.get("source_kind") or ""),
        "out_format": str(data.get("out_format") or "pptx"),
        "out_path": str(data.get("out_path") or ""),
        "out_name": str(data.get("out_name") or ""),
        "out_size": int(data.get("out_size") or 0),
        "style_key": str(data.get("style_key") or "business"),
        "audience": str(data.get("audience") or "leader"),
        "anti_ai": 1 if data.get("anti_ai", True) else 0,
        "source_json": json.dumps(data.get("source_json") or {},
                                  ensure_ascii=False),
        "outline_json": json.dumps(data.get("outline_json") or {},
                                   ensure_ascii=False),
        "status": str(data.get("status") or "pending"),
        "error": str(data.get("error") or ""),
        "ai_used": 1 if data.get("ai_used") else 0,
        "ai_fallback": 1 if data.get("ai_fallback") else 0,
        "duration_ms": int(data.get("duration_ms") or 0),
        "created_at": now_,
        "updated_at": now_,
    }
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO docbeautify_tasks ({cols}) VALUES ({marks})",
               tuple(payload.values()))
    row = db.query_one("SELECT id FROM docbeautify_tasks "
                       "ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def update_task(tid: int, **fields: Any) -> None:
    if not fields:
        return
    for k in ("source_json", "outline_json"):
        if k in fields and not isinstance(fields[k], str):
            fields[k] = json.dumps(fields[k] or {}, ensure_ascii=False)
    fields["updated_at"] = now()
    sets = ", ".join(f"{k}=?" for k in fields)
    db.execute(f"UPDATE docbeautify_tasks SET {sets} WHERE id=?",
               (*fields.values(), int(tid)))


def delete_task(tid: int) -> None:
    db.execute("DELETE FROM docbeautify_reviews WHERE task_id=?", (int(tid),))
    db.execute("DELETE FROM docbeautify_style_scores WHERE task_id=?", (int(tid),))
    db.execute("DELETE FROM docbeautify_tasks WHERE id=?", (int(tid),))


# ================================================================
# AI 检验
# ================================================================
def add_review(tid: int, rec: dict[str, Any]) -> int:
    now_ = now()
    payload = {
        "task_id": int(tid),
        "page_index": int(rec.get("page_index") or 0),
        "page_title": str(rec.get("page_title") or ""),
        "thumb_path": str(rec.get("thumb_path") or ""),
        "shot_path": str(rec.get("shot_path") or ""),
        "status": str(rec.get("status") or "ok"),
        "issues_json": json.dumps(rec.get("issues") or [], ensure_ascii=False),
        "issue_count": len(rec.get("issues") or []),
        "verdict": str(rec.get("verdict") or ""),
        "ai_used": 1 if rec.get("ai_used") else 0,
        "error": str(rec.get("error") or ""),
        "created_at": now_,
    }
    cols = ", ".join(payload)
    marks = ", ".join("?" for _ in payload)
    db.execute(f"INSERT INTO docbeautify_reviews ({cols}) VALUES ({marks})",
               tuple(payload.values()))
    row = db.query_one("SELECT id FROM docbeautify_reviews "
                       "ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def clear_reviews(tid: int) -> None:
    db.execute("DELETE FROM docbeautify_reviews WHERE task_id=?", (int(tid),))


def list_reviews(tid: int) -> list[dict[str, Any]]:
    rows = db.query("SELECT * FROM docbeautify_reviews WHERE task_id=?"
                     " ORDER BY page_index", (int(tid),))
    return [_row(r) for r in rows]


# ================================================================
# AI 味评分
# ================================================================
def add_score(tid: int, score: int, hits: list[dict[str, Any]],
              rewrites: list[dict[str, Any]], report: str) -> int:
    now_ = now()
    db.execute(
        "INSERT INTO docbeautify_style_scores"
        " (task_id, score, hits_json, rewrite_json, report, created_at)"
        " VALUES (?,?,?,?,?,?)",
        (int(tid), int(score),
         json.dumps(hits or [], ensure_ascii=False),
         json.dumps(rewrites or [], ensure_ascii=False),
         str(report or ""), now_))
    row = db.query_one("SELECT id FROM docbeautify_style_scores "
                       "ORDER BY id DESC LIMIT 1")
    return int(row["id"])


def latest_score(tid: int) -> dict[str, Any] | None:
    rows = db.query("SELECT * FROM docbeautify_style_scores WHERE task_id=?"
                    " ORDER BY id DESC LIMIT 1", (int(tid),))
    return _row(rows[0]) if rows else None


# ================================================================
# 风格预设（DB 里可扩展，代码里也有内置）
# ================================================================
def save_style(key: str, name: str, summary: str, audience_hint: str,
               palette: dict[str, Any], layout: dict[str, Any],
               font: dict[str, Any], sort_order: int = 0) -> None:
    now_ = now()
    rows = db.query("SELECT key FROM docbeautify_styles WHERE key=?", (key,))
    if rows:
        db.execute(
            "UPDATE docbeautify_styles SET name=?, summary=?, audience_hint=?,"
            " palette_json=?, layout_json=?, font_json=?, sort_order=?"
            " WHERE key=?",
            (name, summary, audience_hint,
             json.dumps(palette, ensure_ascii=False),
             json.dumps(layout, ensure_ascii=False),
             json.dumps(font, ensure_ascii=False), int(sort_order), key))
        return
    db.execute(
        "INSERT INTO docbeautify_styles"
        " (key, name, summary, audience_hint, palette_json, layout_json,"
        "  font_json, sort_order, enabled, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,1,?)",
        (key, name, summary, audience_hint,
         json.dumps(palette, ensure_ascii=False),
         json.dumps(layout, ensure_ascii=False),
         json.dumps(font, ensure_ascii=False), int(sort_order), now_))


def list_styles_db() -> list[dict[str, Any]]:
    rows = db.query("SELECT * FROM docbeautify_styles WHERE enabled=1"
                     " ORDER BY sort_order, key")
    return [_row(r) for r in rows]
