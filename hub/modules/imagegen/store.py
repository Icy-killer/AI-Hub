"""贾虎 AI 工作台 · 本地生图 · 数据层。

数据全部进工作台统一库 ``data/hub.db``，表名带 ``imagegen_`` 前缀。
不另开第二个数据库文件。
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from hub import db

from . import paths, workflows


# ---------------------------------------------------------------- 模型

def save_models(models: list[dict[str, Any]]) -> int:
    """把盘点结果写进 imagegen_models（按 id 覆盖）。"""
    rows = [
        (
            m["id"], m["name"], m["kind"], m["filename"], m.get("path", ""),
            int(m.get("size_bytes", 0)), ",".join(m.get("supports") or []),
            m.get("status", "unverified"), m.get("note", ""), m.get("last_checked", ""),
        )
        for m in models
    ]
    db.execute_many(
        "INSERT INTO imagegen_models "
        "(id, name, kind, filename, path, size_bytes, supports, status, note, last_checked) "
        "VALUES (?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET "
        "name=excluded.name, kind=excluded.kind, filename=excluded.filename, "
        "path=excluded.path, size_bytes=excluded.size_bytes, supports=excluded.supports, "
        "status=excluded.status, note=excluded.note, last_checked=excluded.last_checked",
        rows,
    )
    return len(rows)


def list_models(status: str | None = None, kind: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM imagegen_models WHERE 1=1"
    params: list[Any] = []
    if status:
        sql += " AND status=?"
        params.append(status)
    if kind:
        sql += " AND kind=?"
        params.append(kind)
    sql += " ORDER BY kind, filename"
    return [dict(r) for r in db.query(sql, params)]


def get_model(model_id: str) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM imagegen_models WHERE id=?", (model_id,))
    return dict(r) if r else None


def models_by_status() -> dict[str, int]:
    out = {"ok": 0, "unverified": 0, "missing": 0}
    for r in db.query("SELECT status, COUNT(*) c FROM imagegen_models GROUP BY status"):
        out[r["status"]] = r["c"]
    return out


# ---------------------------------------------------------------- 风格

def save_styles(styles: list[dict[str, Any]]) -> int:
    rows = [
        (
            s["id"], s["name"], s.get("en_name", ""), s.get("note", ""),
            s.get("lora_file", ""), int(s.get("available", 1)), int(s.get("sort_order", 0)),
        )
        for s in styles
    ]
    db.execute_many(
        "INSERT INTO imagegen_styles "
        "(id, name, en_name, note, lora_file, available, sort_order) "
        "VALUES (?,?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET "
        "name=excluded.name, en_name=excluded.en_name, note=excluded.note, "
        "lora_file=excluded.lora_file, available=excluded.available, "
        "sort_order=excluded.sort_order",
        rows,
    )
    return len(rows)


def list_styles(only_available: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM imagegen_styles"
    if only_available:
        sql += " WHERE available=1"
    sql += " ORDER BY sort_order, id"
    return [dict(r) for r in db.query(sql)]


def get_style(style_id: str) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM imagegen_styles WHERE id=?", (style_id,))
    return dict(r) if r else None


# ---------------------------------------------------------------- 工作流

def save_workflows(wfs: list[dict[str, Any]]) -> int:
    rows = [
        (
            w["id"], w["name"], w.get("kind", "t2i"), w.get("description", ""),
            w.get("prompt_json", "{}"), w.get("params", "{}"),
            w.get("tags", ""), int(w.get("built_in", 0)),
        )
        for w in wfs
    ]
    db.execute_many(
        "INSERT INTO imagegen_workflows "
        "(id, name, kind, description, prompt_json, params, tags, built_in) "
        "VALUES (?,?,?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET "
        "name=excluded.name, kind=excluded.kind, description=excluded.description, "
        "prompt_json=excluded.prompt_json, params=excluded.params, "
        "tags=excluded.tags, built_in=excluded.built_in",
        rows,
    )
    return len(rows)


def list_workflows() -> list[dict[str, Any]]:
    out = []
    for r in db.query("SELECT * FROM imagegen_workflows ORDER BY kind, id"):
        d = dict(r)
        try:
            d["params"] = json.loads(d.get("params") or "{}")
        except json.JSONDecodeError:
            d["params"] = {}
        out.append(d)
    return out


# ---------------------------------------------------------------- 出图记录

def add_output(rec: dict[str, Any]) -> int:
    return db.execute(
        "INSERT INTO imagegen_outputs "
        "(mode, prompt, negative, model_id, style_id, character_id, workflow_id, seed, "
        " width, height, steps, file_path, file_name, preview_url, size_bytes, duration_ms, status, error, extra) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            rec.get("mode", "t2i"), rec.get("prompt", ""), rec.get("negative", ""),
            rec.get("model_id", ""), rec.get("style_id", ""), rec.get("character_id", ""),
            rec.get("workflow_id", ""), int(rec.get("seed", 0)),
            int(rec.get("width", 1024)), int(rec.get("height", 1024)), int(rec.get("steps", 0)),
            rec.get("file_path", ""), rec.get("file_name", ""), rec.get("preview_url", ""),
            int(rec.get("size_bytes", 0)), int(rec.get("duration_ms", 0)),
            rec.get("status", "ok"), rec.get("error", ""),
            json.dumps(rec.get("extra") or {}, ensure_ascii=False),
        ),
    )


def get_output(out_id: int) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM imagegen_outputs WHERE id=?", (int(out_id),))
    if not r:
        return None
    d = dict(r)
    try:
        d["extra"] = json.loads(d.get("extra") or "{}")
    except (json.JSONDecodeError, TypeError):
        d["extra"] = {}
    return d


def delete_output(out_id: int) -> dict[str, Any]:
    """删一条出图记录（连同磁盘文件）。"""
    rec = get_output(out_id)
    if not rec:
        raise ValueError(f"找不到出图记录：{out_id}")
    db.execute("DELETE FROM imagegen_outputs WHERE id=?", (int(out_id),))
    removed: list[str] = []
    for key in ("file_path",):
        p = Path(str(rec.get(key) or ""))
        if p.exists() and p.is_file():
            try:
                p.unlink()
                removed.append(str(p))
            except OSError:
                pass
    return {"ok": True, "id": int(out_id), "removed_files": removed}


def list_outputs(limit: int = 60, mode: str | None = None,
                 character_id: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT * FROM imagegen_outputs WHERE 1=1"
    params: list[Any] = []
    if mode:
        sql += " AND mode=?"
        params.append(mode)
    if character_id:
        sql += " AND character_id=?"
        params.append(character_id)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    out = []
    for r in db.query(sql, params):
        d = dict(r)
        try:
            d["extra"] = json.loads(d.get("extra") or "{}")
        except (json.JSONDecodeError, TypeError):
            d["extra"] = {}
        # ★★ 2026-12-07：★ **过滤掉文件已丢失的记录**
        #   ★ 实测 135 条里 17 条的 file_path 指向的文件已不在磁盘上
        #   （★ 大概是清理脚本删了文件但 DB 没同步）→ ★ 前端会显示破图 + 控制台 404。
        #   ★ 这里**按实际存在与否过滤**，★ 列表里不再出现破图。
        fp = d.get("file_path") or ""
        if fp and not Path(fp).exists():
            continue
        out.append(d)
    return out


def prune_missing_outputs() -> int:
    """★ 清理「文件已丢失」的输出记录（★ 2026-12-07 新增）。

    ★ 返回被清理的条数。★ 建议在服务启动时跑一次（★ 幂等）。
    """
    from pathlib import Path as _P
    dead: list[int] = []
    for r in db.query("SELECT id, file_path FROM imagegen_outputs"):
        fp = (r["file_path"] or "")
        if fp and not _P(fp).exists():
            dead.append(int(r["id"]))
    for oid in dead:
        try:
            db.execute("DELETE FROM imagegen_outputs WHERE id=?", (oid,))
        except Exception:      # noqa: BLE001
            continue
    return len(dead)


def output_stats() -> dict[str, Any]:
    total = db.query_one("SELECT COUNT(*) c FROM imagegen_outputs")["c"]
    ok = db.query_one("SELECT COUNT(*) c FROM imagegen_outputs WHERE status='ok'")["c"]
    by_mode = {
        r["mode"]: r["c"]
        for r in db.query("SELECT mode, COUNT(*) c FROM imagegen_outputs GROUP BY mode")
    }
    return {"total": total, "ok": ok, "failed": total - ok, "by_mode": by_mode}


# ---------------------------------------------------------------- 角色

# 角色档案的 JSON 字段（存 TEXT，读出来解成 Python 结构）
_CHAR_JSON_FIELDS = {
    "extra": dict,     # {scenes:{...}, hair_variants:{...}, expression:{...}}
    "outfits": list,   # [{id, name, prompt}]
    "locks": list,     # ["不能改变的五官特征", ...]
}


def _decode_character(d: dict[str, Any]) -> dict[str, Any]:
    """把角色行的 JSON 字段解出来。"""
    for field, want in _CHAR_JSON_FIELDS.items():
        raw = d.get(field)
        try:
            val = json.loads(raw or ("{}" if want is dict else "[]"))
        except (json.JSONDecodeError, TypeError):
            val = {} if want is dict else []
        if not isinstance(val, want):
            val = {} if want is dict else []
        d[field] = val
    d["is_builtin"] = int(d.get("is_builtin") or 0)
    return d


def save_character(ch: dict[str, Any]) -> None:
    """写角色档案（按 id 覆盖）。"""
    db.execute(
        "INSERT INTO imagegen_characters "
        "(id, name, display_name, description, prompt_core, negative, lora_file, "
        " lora_strength, ref_strategy, ip_scale, source_path, extra, "
        " face_features, outfits, locks, notes, is_builtin, status, gender) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET "
        "name=excluded.name, display_name=excluded.display_name, "
        "description=excluded.description, prompt_core=excluded.prompt_core, "
        "negative=excluded.negative, lora_file=excluded.lora_file, "
        "lora_strength=excluded.lora_strength, ref_strategy=excluded.ref_strategy, "
        "ip_scale=excluded.ip_scale, source_path=excluded.source_path, extra=excluded.extra, "
        "face_features=excluded.face_features, outfits=excluded.outfits, "
        "locks=excluded.locks, notes=excluded.notes, is_builtin=excluded.is_builtin, "
        "status=excluded.status, gender=excluded.gender, "
        "updated_at=datetime('now','localtime')",
        (
            ch["id"], ch["name"], ch.get("display_name", ""), ch.get("description", ""),
            ch.get("prompt_core", ""), ch.get("negative", ""), ch.get("lora_file", ""),
            float(ch.get("lora_strength", 1.0)), ch.get("ref_strategy", "lora"),
            float(ch.get("ip_scale", 0.75)), ch.get("source_path", ""),
            json.dumps(ch.get("extra", {}), ensure_ascii=False),
            ch.get("face_features", ""),
            json.dumps(ch.get("outfits", []), ensure_ascii=False),
            json.dumps(ch.get("locks", []), ensure_ascii=False),
            ch.get("notes", ""),
            int(ch.get("is_builtin", 0)),
            ch.get("status", "active"),
            ch.get("gender", "neutral"),
        ),
    )


def get_character(cid: str) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM imagegen_characters WHERE id=?", (cid,))
    if not r:
        return None
    return _decode_character(dict(r))


def list_characters() -> list[dict[str, Any]]:
    out = []
    for r in db.query("SELECT * FROM imagegen_characters ORDER BY is_builtin DESC, id"):
        d = _decode_character(dict(r))
        d["refs"] = list_character_refs(d["id"])
        d["output_count"] = db.query_one(
            "SELECT COUNT(*) c FROM imagegen_outputs WHERE character_id=?",
            (d["id"],),
        )["c"]
        d["run_count"] = db.query_one(
            "SELECT COUNT(*) c FROM imagegen_character_runs WHERE character_id=?",
            (d["id"],),
        )["c"]
        # 预览图用主参考
        d["preview_url"] = next(
            (x["preview_url"] for x in d["refs"] if x["is_primary"]), ""
        ) or next((x["preview_url"] for x in d["refs"]), "")
        out.append(d)
    return out


def delete_character(cid: str) -> dict[str, Any]:
    """删除角色，返回级联影响统计（供前端二次确认）。"""
    ch = get_character(cid)
    if not ch:
        raise ValueError(f"找不到角色：{cid}")
    refs = list_character_refs(cid)
    outputs = db.query_one(
        "SELECT COUNT(*) c FROM imagegen_outputs WHERE character_id=?", (cid,)
    )["c"]
    runs = db.query_one(
        "SELECT COUNT(*) c FROM imagegen_character_runs WHERE character_id=?", (cid,)
    )["c"]
    db.execute("DELETE FROM imagegen_character_refs WHERE character_id=?", (cid,))
    db.execute("DELETE FROM imagegen_character_runs WHERE character_id=?", (cid,))
    # 出图记录**不删**：图是用户的作品，删角色不该顺手删图。
    # 只把归属摘掉，免得统计口径里还挂着一个不存在的角色。
    db.execute("UPDATE imagegen_outputs SET character_id='' WHERE character_id=?", (cid,))
    db.execute("DELETE FROM imagegen_characters WHERE id=?", (cid,))
    return {
        "ok": True,
        "id": cid,
        "name": ch.get("display_name") or ch.get("name"),
        "removed_refs": len(refs),
        "removed_outputs": outputs,        # 实际是「摘掉归属」的条数，不删文件
        "detached_outputs": outputs,
        "removed_runs": runs,
        "ref_paths": [r["file_path"] for r in refs],
    }


def character_impact(cid: str) -> dict[str, Any]:
    """只算影响，不删（前端二次确认用）。"""
    ch = get_character(cid)
    if not ch:
        raise ValueError(f"找不到角色：{cid}")
    return {
        "id": cid,
        "name": ch.get("display_name") or ch.get("name"),
        "is_builtin": bool(ch.get("is_builtin")),
        "ref_count": len(list_character_refs(cid)),
        "output_count": db.query_one(
            "SELECT COUNT(*) c FROM imagegen_outputs WHERE character_id=?", (cid,)
        )["c"],
        "run_count": db.query_one(
            "SELECT COUNT(*) c FROM imagegen_character_runs WHERE character_id=?", (cid,)
        )["c"],
    }


# ---------------------------------------------------------------- 角色参考图

def add_character_ref(character_id: str, ref: dict[str, Any]) -> int:
    nxt = db.query_one(
        "SELECT COALESCE(MAX(sort_order), 0) + 1 n FROM imagegen_character_refs "
        "WHERE character_id=?", (character_id,)
    )["n"]
    return db.execute(
        "INSERT INTO imagegen_character_refs "
        "(character_id, name, file_path, preview_url, kind, note, is_primary, weight, sort_order) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (
            character_id, ref.get("name", ""), ref.get("file_path", ""),
            ref.get("preview_url", ""), ref.get("kind", "master"),
            ref.get("note", ""), int(ref.get("is_primary", 0)),
            float(ref.get("weight", 1.0)), int(ref.get("sort_order", nxt)),
        ),
    )


def list_character_refs(character_id: str) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in db.query(
            "SELECT * FROM imagegen_character_refs WHERE character_id=? "
            "ORDER BY is_primary DESC, sort_order, id",
            (character_id,),
        )
    ]


def get_character_ref(ref_id: int) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM imagegen_character_refs WHERE id=?", (ref_id,))
    return dict(r) if r else None


def set_primary_ref(character_id: str, ref_id: int) -> None:
    """设主参考（同一角色下只有一个 is_primary=1）。"""
    db.execute(
        "UPDATE imagegen_character_refs SET is_primary=0 WHERE character_id=?",
        (character_id,),
    )
    db.execute(
        "UPDATE imagegen_character_refs SET is_primary=1 WHERE id=? AND character_id=?",
        (ref_id, character_id),
    )


def delete_character_ref(ref_id: int) -> dict[str, Any]:
    ref = get_character_ref(ref_id)
    if not ref:
        raise ValueError(f"找不到参考图：{ref_id}")
    db.execute("DELETE FROM imagegen_character_refs WHERE id=?", (ref_id,))
    # 删掉主参考后，把剩下的第一张提为主参考
    if int(ref.get("is_primary") or 0):
        rest = list_character_refs(ref["character_id"])
        if rest:
            set_primary_ref(ref["character_id"], rest[0]["id"])
    return {"ok": True, "id": ref_id, "file_path": ref.get("file_path", "")}


def update_character_ref(ref_id: int, patch: dict[str, Any]) -> dict[str, Any]:
    """改参考图的名称/类型/备注/权重。"""
    ref = get_character_ref(ref_id)
    if not ref:
        raise ValueError(f"找不到参考图：{ref_id}")
    name = patch.get("name", ref["name"])
    kind = patch.get("kind", ref["kind"])
    note = patch.get("note", ref["note"])
    weight = float(patch.get("weight", ref.get("weight") or 1.0))
    db.execute(
        "UPDATE imagegen_character_refs SET name=?, kind=?, note=?, weight=? WHERE id=?",
        (name, kind, note, weight, ref_id),
    )
    if patch.get("is_primary"):
        set_primary_ref(ref["character_id"], ref_id)
    return get_character_ref(ref_id) or {}


# ---------------------------------------------------------------- 角色出图记录

def add_character_run(rec: dict[str, Any]) -> int:
    return db.execute(
        "INSERT INTO imagegen_character_runs "
        "(character_id, scene, prompt, ref_ids, ref_names, output_id, file_path, "
        " seed, duration_ms, status) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            rec.get("character_id", ""), rec.get("scene", ""), rec.get("prompt", ""),
            json.dumps(rec.get("ref_ids", []), ensure_ascii=False),
            json.dumps(rec.get("ref_names", []), ensure_ascii=False),
            int(rec.get("output_id", 0)), rec.get("file_path", ""),
            int(rec.get("seed", 0)), int(rec.get("duration_ms", 0)),
            rec.get("status", "ok"),
        ),
    )


def list_character_runs(character_id: str, limit: int = 30) -> list[dict[str, Any]]:
    out = []
    for r in db.query(
        "SELECT * FROM imagegen_character_runs WHERE character_id=? "
        "ORDER BY id DESC LIMIT ?", (character_id, limit)
    ):
        d = dict(r)
        for f in ("ref_ids", "ref_names"):
            try:
                d[f] = json.loads(d.get(f) or "[]")
            except json.JSONDecodeError:
                d[f] = []
        out.append(d)
    return out


def primary_ref(character_id: str) -> dict[str, Any] | None:
    r = db.query_one(
        "SELECT * FROM imagegen_character_refs WHERE character_id=? "
        "ORDER BY is_primary DESC, sort_order, id LIMIT 1",
        (character_id,),
    )
    return dict(r) if r else None
