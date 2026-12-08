"""电脑清洁管家 · 数据访问层。

所有读写都走工作台统一库 ``~/AI-Hub/data/hub.db`` 的 ``pcc_*`` 表
（模块迁移规范 · 铁律二：本模块不持有自己的数据库文件）。

迁移文件：``hub/migrations/067_pccleaner.sql``
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Iterable

from hub import db


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _rows(sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in db.query(sql, tuple(params))]


def _row(sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
    r = db.query_one(sql, tuple(params))
    return dict(r) if r else None


def _loads(text: Any, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


# ================================================================
# 扫描
# ================================================================
def create_scan(scan_id: str, mode: str = "full", max_files: int = 0,
                max_seconds: int = 0, os_name: str = "", os_version: str = "",
                arch: str = "") -> int:
    return db.execute(
        "INSERT INTO pcc_scans (scan_id, status, phase, percent, mode, "
        "max_files, max_seconds, os_name, os_version, arch, "
        "started_at, updated_at) "
        "VALUES (?, 'running', 'init', 0, ?, ?, ?, ?, ?, ?, ?, ?)",
        (scan_id, mode, max_files, max_seconds, os_name, os_version, arch,
         now(), now()),
    )


def update_scan(scan_id: str, **fields: Any) -> None:
    if not fields:
        return
    if "stats_json" in fields and not isinstance(fields["stats_json"], str):
        fields["stats_json"] = json.dumps(fields["stats_json"], ensure_ascii=False)
    fields["updated_at"] = now()
    cols = ", ".join(f"{k}=?" for k in fields)
    db.execute(
        f"UPDATE pcc_scans SET {cols} WHERE scan_id=?",
        tuple(fields.values()) + (scan_id,),
    )


def get_scan(scan_id: str) -> dict[str, Any] | None:
    r = _row("SELECT * FROM pcc_scans WHERE scan_id=?", (scan_id,))
    if r:
        r["stats"] = _loads(r.pop("stats_json", None), {})
    return r


def latest_scan(mode: str = "") -> dict[str, Any] | None:
    sql = "SELECT * FROM pcc_scans"
    params: tuple[Any, ...] = ()
    if mode:
        sql += " WHERE mode=?"
        params = (mode,)
    sql += " ORDER BY id DESC LIMIT 1"
    r = _row(sql, params)
    if r:
        r["stats"] = _loads(r.pop("stats_json", None), {})
    return r


def list_scans(limit: int = 30) -> list[dict[str, Any]]:
    rows = _rows("SELECT * FROM pcc_scans ORDER BY id DESC LIMIT ?", (limit,))
    for r in rows:
        r["stats"] = _loads(r.pop("stats_json", None), {})
    return rows


# ================================================================
# 项目
# ================================================================
ITEM_FIELDS = (
    "kind", "item_key", "name", "path", "size_bytes", "file_count",
    "risk", "category", "vendor", "source", "detail_json",
)


def add_items(scan_id: str, items: list[dict[str, Any]]) -> int:
    if not items:
        return 0
    n = 0
    for it in items:
        payload = {k: it.get(k) for k in ITEM_FIELDS}
        if payload["size_bytes"] is None:
            payload["size_bytes"] = 0
        if payload["file_count"] is None:
            payload["file_count"] = 0
        payload["risk"] = payload["risk"] or "manual"
        payload["size_bytes"] = int(payload["size_bytes"])
        payload["file_count"] = int(payload["file_count"])
        if payload["detail_json"] is not None and not isinstance(
                payload["detail_json"], str):
            payload["detail_json"] = json.dumps(payload["detail_json"],
                                                 ensure_ascii=False)
        cols = ", ".join(ITEM_FIELDS)
        ph = ", ".join(["?"] * len(ITEM_FIELDS))
        db.execute(
            f"INSERT INTO pcc_items (scan_id, {cols}, created_at) "
            f"VALUES (?, {ph}, ?)",
            (scan_id,) + tuple(payload[k] for k in ITEM_FIELDS) + (now(),),
        )
        n += 1
    return n


def list_items(scan_id: str, kind: str = "", risk: str = "",
               limit: int = 5000) -> list[dict[str, Any]]:
    sql = "SELECT * FROM pcc_items WHERE scan_id=?"
    params: list[Any] = [scan_id]
    if kind:
        sql += " AND kind=?"
        params.append(kind)
    if risk:
        sql += " AND risk=?"
        params.append(risk)
    sql += " ORDER BY size_bytes DESC, id ASC LIMIT ?"
    params.append(limit)
    rows = _rows(sql, tuple(params))
    for r in rows:
        r["detail"] = _loads(r.pop("detail_json", None), {})
    return rows


def get_item(scan_id: str, item_key: str) -> dict[str, Any] | None:
    r = _row("SELECT * FROM pcc_items WHERE scan_id=? AND item_key=?",
             (scan_id, item_key))
    if r:
        r["detail"] = _loads(r.pop("detail_json", None), {})
    return r


def find_items(scan_id: str, item_keys: list[str]) -> list[dict[str, Any]]:
    if not item_keys:
        return []
    out: list[dict[str, Any]] = []
    for key in item_keys:
        r = get_item(scan_id, key)
        if r:
            out.append(r)
    return out


def clear_scan_items(scan_id: str) -> None:
    db.execute("DELETE FROM pcc_items WHERE scan_id=?", (scan_id,))


# ================================================================
# AI 建议
# ================================================================
def save_advice(scan_id: str, rows: list[dict[str, Any]]) -> int:
    if not rows:
        return 0
    db.execute("DELETE FROM pcc_advice WHERE scan_id=?", (scan_id,))
    n = 0
    for r in rows:
        db.execute(
            "INSERT INTO pcc_advice (scan_id, item_key, kind, action, reason, "
            "confidence, ai_model, rule_fallback, ai_error, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (scan_id, r.get("item_key", ""), r.get("kind", ""),
             r.get("action", "unknown"), r.get("reason", ""),
             float(r.get("confidence") or 0), r.get("ai_model", ""),
             1 if r.get("rule_fallback") else 0, r.get("ai_error", ""),
             now()),
        )
        n += 1
    return n


def list_advice(scan_id: str) -> list[dict[str, Any]]:
    return _rows("SELECT * FROM pcc_advice WHERE scan_id=?", (scan_id,))


# ================================================================
# 清理动作日志
# ================================================================
def log_action(action_id: str, **fields: Any) -> int:
    cols = ("action_id", "scan_id", "item_key", "kind", "name", "path",
            "dry_run", "status", "size_before", "size_after", "is_trash",
            "error")
    payload = {k: fields.get(k) for k in cols}
    payload["action_id"] = action_id
    payload["scan_id"] = payload["scan_id"] or ""
    payload["item_key"] = payload["item_key"] or ""
    payload["kind"] = payload["kind"] or "junk"
    payload["name"] = payload["name"] or ""
    payload["path"] = payload["path"] or ""
    payload["dry_run"] = 1 if payload["dry_run"] else 0
    payload["status"] = payload["status"] or "planned"
    payload["size_before"] = int(payload["size_before"] or 0)
    payload["size_after"] = int(payload["size_after"] or 0)
    payload["is_trash"] = 1 if payload["is_trash"] else 0
    payload["error"] = payload["error"] or ""
    ph = ", ".join(["?"] * len(cols))
    return db.execute(
        f"INSERT INTO pcc_actions ({', '.join(cols)}, created_at) "
        f"VALUES ({ph}, ?)",
        tuple(payload[c] for c in cols) + (now(),),
    )


def list_actions(limit: int = 100) -> list[dict[str, Any]]:
    return _rows("SELECT * FROM pcc_actions ORDER BY id DESC LIMIT ?", (limit,))


def actions_summary() -> dict[str, Any]:
    row = _row(
        "SELECT COUNT(*) AS total, "
        "COALESCE(SUM(CASE WHEN status='deleted' THEN 1 ELSE 0 END),0) AS deleted, "
        "COALESCE(SUM(CASE WHEN dry_run=1 THEN 1 ELSE 0 END),0) AS dry_runs, "
        "COALESCE(SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END),0) AS failed, "
        "COALESCE(SUM(CASE WHEN status='deleted' THEN size_after ELSE 0 END),0) "
        "AS freed_bytes FROM pcc_actions"
    )
    return row or {}


def table_ready() -> bool:
    try:
        return db.table_exists("pcc_items") and db.table_exists("pcc_scans")
    except sqlite3.Error:
        return False
