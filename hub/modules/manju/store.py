#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""贾虎 AI 工作台 · 本地漫剧 · 数据访问层。

全部数据在统一库 ``data/hub.db`` 的 ``manju_*`` 表里。
本模块只做读写，不碰 HTTP。
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

_HUB_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(_HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(_HUB_ROOT))

from hub import db  # noqa: E402

MODULE_DIR = Path(__file__).resolve().parent
if str(MODULE_DIR / "engine") not in sys.path:
    sys.path.insert(0, str(MODULE_DIR / "engine"))

from manju import config  # noqa: E402

# ---------------------------------------------------------------- 阶段

STAGE_ORDER = ["script", "storyboard", "assets", "keyframes", "video", "assemble"]

STAGE_NAMES = {
    "script": "生成剧本",
    "storyboard": "生成分镜表",
    "assets": "生成资产层",
    "keyframes": "关键帧出图",
    "video": "视频生成",
    "assemble": "成片装配",
}

#: 流水线阶段（比 STAGE_ORDER 多一个「配音 / 音轨」——**如实标为未完成**）
PIPELINE_ORDER = ["script", "storyboard", "assets", "keyframes", "video",
                   "audio", "assemble"]

PIPELINE_NAMES = {
    "script": "生成剧本",
    "storyboard": "生成分镜表",
    "assets": "生成资产层",
    "keyframes": "关键帧出图",
    "video": "视频生成",
    "audio": "配音 / 音轨",
    "assemble": "成片装配",
}

#: 阶段状态取值
#:   pending 待办 / running 进行中 / ok 成功 / failed 失败
#:   truncated 截断 / degraded 已降级 / unimplemented 未实现
STAGE_STATUSES = ("pending", "running", "ok", "failed", "truncated",
                   "degraded", "unimplemented")

#: 状态 → 界面文案与颜色
STAGE_STATUS_META = {
    "pending": {"name": "待办", "tone": "muted"},
    "running": {"name": "进行中", "tone": "accent"},
    "ok": {"name": "成功", "tone": "ok"},
    "failed": {"name": "失败", "tone": "bad"},
    "truncated": {"name": "截断", "tone": "warn"},
    "degraded": {"name": "已降级", "tone": "warn"},
    "unimplemented": {"name": "未实现", "tone": "muted"},
}


def _loads(text: str | None, default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


# ---------------------------------------------------------------- 项目

def list_projects() -> list[dict[str, Any]]:
    """列出全部项目（含阶段完成情况与产出统计 + 封面 + 成片数）。

    ★★ 2026-12-07 性能修正（原实现是 N+1 查询）：
      原来每个项目跑 4 次 ``db.query_one``（产出数/字节数/镜头数/有剧本）
      + 1 次 ``cover_for``（又是 1 次查询 + 磁盘扫描）。
      10 个项目 = 50 次查询，而 ``hub/db.py`` 的**每次查询都新开一个
      SQLite 连接**（hub.db 有 152MB）→ 单次 ``/api/projects`` 要 2 秒，
      「新建项目」整条链路要 7 秒（用户感知 = 卡住/自动退出）。

    ✓ 现在：所有计数用 **3 条聚合查询**一次拿全（GROUP BY project_id），
      封面走一次查询 + 磁盘检查。
    """
    rows = db.query(
        "SELECT * FROM manju_projects ORDER BY updated_at DESC, id DESC")
    if not rows:
        return []

    ids = [int(r["id"]) for r in rows]
    # ---- 一次把三张表的计数聚合出来（GROUP BY）----
    out_counts = _counts_by_project("manju_outputs", ids)
    shot_counts = _counts_by_project("manju_storyboards", ids)
    script_ids = _project_ids_with("manju_scripts", ids)
    final_counts = _final_counts_by_project(ids)
    # ---- 封面：一次拿全部成片路径，磁盘检查在 Python 里做 ----
    cover_candidates = _cover_candidates(ids)

    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        pid = int(d["id"])
        d["progress"] = _loads(d.get("progress"), {}) or {}
        d["stage_name"] = STAGE_NAMES.get(d.get("stage", ""), d.get("stage", ""))
        c = out_counts.get(pid, (0, 0))
        d["output_count"] = c[0]
        d["output_bytes"] = c[1]
        d["shot_count"] = shot_counts.get(pid, 0)
        d["has_script"] = pid in script_ids
        d["finals_count"] = final_counts.get(pid, 0)
        d["cover"] = _resolve_cover(pid, str(d.get("slug") or ""),
                                   cover_candidates.get(pid, []))
        d["done_stages"] = sum(1 for v in d["progress"].values() if v)
        d["stage_percent"] = round(d["done_stages"] / max(1, len(STAGE_ORDER)) * 100)
        out.append(d)
    return out


def _counts_by_project(table: str, ids: list[int]) -> dict[int, tuple[int, int]]:
    """一次聚合查询拿「每个项目的行数 + 字节数」。

    ★ 只有 ``manju_outputs`` 有 ``size_bytes`` 列；``manju_storyboards``
      没有 → 那里只查行数，字节数记 0。
    """
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    has_bytes = table == "manju_outputs"
    sz_expr = "COALESCE(SUM(size_bytes),0)" if has_bytes else "0"
    sql = (f"SELECT project_id, COUNT(*) n, {sz_expr} sz "
           f"FROM {table} WHERE project_id IN ({ph}) GROUP BY project_id")
    out: dict[int, tuple[int, int]] = {}
    for row in db.query(sql, tuple(ids)):
        out[int(row["project_id"])] = (int(row["n"]), int(row["sz"]))
    return out


def _project_ids_with(table: str, ids: list[int]) -> set[int]:
    """一次查询拿「哪些项目在 table 里有行」。"""
    if not ids:
        return set()
    ph = ",".join("?" * len(ids))
    sql = f"SELECT DISTINCT project_id FROM {table} WHERE project_id IN ({ph})"
    return {int(r["project_id"]) for r in db.query(sql, tuple(ids))}


def _final_counts_by_project(ids: list[int]) -> dict[int, int]:
    """成片/优化片计数（kind IN ('final','optimized')）。"""
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    sql = (f"SELECT project_id, COUNT(*) n FROM manju_outputs "
           f"WHERE project_id IN ({ph}) AND kind IN ('final','optimized') "
           f"GROUP BY project_id")
    return {int(r["project_id"]): int(r["n"]) for r in db.query(sql, tuple(ids))}


def _cover_candidates(ids: list[int]) -> dict[int, list[str]]:
    """一次查询拿每个项目的成片路径（按 id 倒序，保留原优先级）。"""
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    sql = (f"SELECT project_id, path FROM manju_outputs "
           f"WHERE project_id IN ({ph}) "
           f"AND kind IN ('final','optimized') ORDER BY id DESC")
    out: dict[int, list[str]] = {}
    for r in db.query(sql, tuple(ids)):
        out.setdefault(int(r["project_id"]), []).append(str(r["path"] or ""))
    return out


def _resolve_cover(project_id: int, slug: str,
                    candidates: list[str]) -> str:
    """封面解析（磁盘检查部分）—— 与 ``cover_for`` 同一口径。"""
    for op in candidates:
        p = Path(op)
        for cand in (_OUTPUT_DIR / "preview" / f"{p.stem}.jpg",
                     p.with_suffix(".jpg")):
            if cand.exists():
                return str(cand)
    kf = _PROJECTS_DIR / slug / "04_keyframes"
    if kf.exists():
        for f in sorted(kf.glob("*.png")):
            if not f.name.endswith("_last.png"):
                return str(f)
    return ""


# ---------------------------------------------------------------- 项目管理

#: 项目目录里的标准子目录（引擎按这个约定读写）
PROJECT_SUBDIRS = ["01_script", "02_storyboard", "03_assets", "04_keyframes",
                   "05_clips", "06_audio", "07_assembly"]

_PROJECTS_DIR = config.DIRS["projects"]
_OUTPUT_DIR = config.DIRS["output"]


def _slugify(title: str) -> str:
    s = re.sub(r"[\s\\/:*?\"<>|\n\r\t]+", "-", (title or "").strip())
    s = re.sub(r"-{2,}", "-", s).strip("-. ")
    return s[:40] or "未命名项目"


def _unique_slug(base: str) -> str:
    cand, i = base, 2
    while (db.query_one("SELECT 1 FROM manju_projects WHERE slug=?", (cand,))
           or (_PROJECTS_DIR / cand).exists()):
        cand = f"{base}-{i}"
        i += 1
    return cand


def create_project(payload: dict[str, Any]) -> dict[str, Any]:
    """新建项目：写库 + 建目录。返回项目行。

    「新建项目」是这次必须补齐的致命缺陷 —— 一个项目管理界面居然没有新建。
    """
    theme = str(payload.get("theme") or "").strip()
    title = str(payload.get("title") or "").strip() or theme[:24] or "未命名项目"
    if not theme:
        theme = title
    slug = _unique_slug(_slugify(str(payload.get("slug") or title)))
    aspect = payload.get("aspect")
    if aspect not in ("vertical", "horizontal"):
        aspect = "vertical"
    seconds = payload.get("total_seconds")
    try:
        seconds = float(seconds) if seconds not in (None, "") else None
    except (TypeError, ValueError):
        seconds = None
    # ★ 2026-12-06 修复：episode_count 之前直接 int(...)，
    #   传 "x" 这类脏值会抛 ValueError → 整个建项目接口 500（前端只弹「创建失败」）。
    #   现在按「能转就转、转不了就用默认」处理。
    try:
        episode_count = int(payload.get("episode_count") or 1)
    except (TypeError, ValueError):
        episode_count = 1
    if episode_count < 1:
        episode_count = 1
    progress = {k: False for k in STAGE_ORDER}
    root = _PROJECTS_DIR / slug
    try:
        for sub in PROJECT_SUBDIRS:
            (root / sub).mkdir(parents=True, exist_ok=True)
    except OSError as e:
        # 目录建不出来（权限 / 磁盘满）→ 立刻报错，别留下半截项目
        raise RuntimeError(f"项目目录创建失败（{root}）：{e}") from e

    pid = db.execute(
        """INSERT INTO manju_projects
             (slug, title, theme, genre, tone, aspect, total_seconds, status,
              stage, progress, source_root, note, characters, conflict, episode_count)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (slug, title, theme, payload.get("genre") or None,
         payload.get("tone") or None, aspect, seconds, "active", "script",
         json.dumps(progress, ensure_ascii=False), str(root),
         payload.get("note") or None,
         # ★★ 2026-12-04 修复：「主要角色 / 核心冲突」之前**根本没写库**
         #   （表也没这两列）→ 用户在表单里填的内容静默丢失，
         #   引擎 `manju script --characters/--conflict` 只能吃硬编码默认值。
         #   → 表已加列（migration 063），这里真正写入。
         str(payload.get("characters") or payload.get("characters_hint") or "").strip() or None,
         str(payload.get("conflict") or "").strip() or None,
         episode_count))
    # ★★ 2026-12-07 性能修正：原来这里调 ``list_projects()`` ——
    #   为了拿**刚建的那一行**，却把**全部项目**都查了一遍
    #   （每个项目 4 次查询 + 封面磁盘扫描）。
    #   → 「新建项目」接口要 1.4 秒。改成直接按 id 取那一行。
    row = _get_row_by_id(pid)
    if row is None:
        rows = list_projects()
        for p in rows:
            if p["id"] == pid:
                return p
    return row or {"id": pid, "slug": slug, "title": title}


def _get_row_by_id(pid: int) -> dict[str, Any]:
    r = db.query_one("SELECT * FROM manju_projects WHERE id=?", (pid,))
    d = dict(r) if r else {}
    if d:
        d["progress"] = _loads(d.get("progress"), {}) or {}
        d["stage_name"] = STAGE_NAMES.get(d.get("stage", ""), "")
        d["cover"] = cover_for(pid, d.get("slug") or "")
    return d


#: 允许编辑的项目字段
EDITABLE_FIELDS = {"title", "theme", "genre", "tone", "aspect",
                   "total_seconds", "note", "status"}


def update_project(slug: str, fields: dict[str, Any]) -> dict[str, Any]:
    """编辑项目信息（重命名标题 / 改主题题材基调时长画幅 / 备注）。"""
    row = db.query_one("SELECT * FROM manju_projects WHERE slug=?", (slug,))
    if row is None:
        return {"ok": False, "error": f"找不到项目：{slug}"}
    sets, args = [], []
    for k, v in (fields or {}).items():
        if k not in EDITABLE_FIELDS:
            continue
        if k == "aspect" and v not in ("vertical", "horizontal"):
            continue
        if k == "total_seconds":
            try:
                v = float(v) if v not in (None, "") else None
            except (TypeError, ValueError):
                continue
        if isinstance(v, str):
            v = v.strip() or None
        sets.append(f"{k}=?")
        args.append(v)
    if not sets:
        return {"ok": False, "error": "没有可改的字段"}
    db.execute(
        "UPDATE manju_projects SET " + ", ".join(sets) +
        ", updated_at=datetime('now','localtime') WHERE slug=?", (*args, slug))
    # 标题改了 → 同步剧本标题，避免列表和详情两个名字
    if "title" in (fields or {}):
        db.execute("UPDATE manju_scripts SET title=? WHERE project_id=?",
                   (fields["title"], row["id"]))
    return {"ok": True, "project": _get_row_by_id(int(row["id"]))}


def project_counts(slug: str) -> dict[str, Any]:
    """删除/详情用：各类数据条数 + 磁盘占用。"""
    row = db.query_one("SELECT * FROM manju_projects WHERE slug=?", (slug,))
    if row is None:
        return {}
    pid = int(row["id"])

    def _count(sql: str) -> int:
        r = db.query_one(sql, (pid,))
        return int(r["n"]) if r else 0

    out = {
        "scripts": _count("SELECT COUNT(*) n FROM manju_scripts WHERE project_id=?"),
        "shots": _count("SELECT COUNT(*) n FROM manju_storyboards WHERE project_id=?"),
        "assets": _count("SELECT COUNT(*) n FROM manju_assets WHERE project_id=?"),
        "jobs": _count("SELECT COUNT(*) n FROM manju_jobs WHERE project_id=?"),
        "outputs": 0,
        "finals": 0,
        "keyframes": 0,
        "clips": 0,
        "bytes": 0,
    }
    for o in db.query("SELECT kind, path, size_bytes FROM manju_outputs "
                      "WHERE project_id=?", (pid,)):
        out["outputs"] += 1
        if o["kind"] in ("final", "optimized"):
            out["finals"] += 1
        elif o["kind"] == "keyframe":
            out["keyframes"] += 1
        elif o["kind"] == "clip":
            out["clips"] += 1
    out["bytes"] = _tree_bytes(_PROJECTS_DIR / slug)
    out["bytes"] += _output_bytes(pid)
    out["folder"] = str(_PROJECTS_DIR / slug)
    return out


def _tree_bytes(root: Path) -> int:
    total = 0
    try:
        for f in root.rglob("*"):
            if f.is_file():
                try:
                    total += f.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _output_bytes(pid: int) -> int:
    total = 0
    for o in db.query("SELECT path FROM manju_outputs WHERE project_id=? "
                      "AND kind IN ('final','optimized')", (pid,)):
        p = Path(o["path"] or "")
        try:
            if p.exists() and p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


def delete_project(slug: str, delete_files: bool = True) -> dict[str, Any]:
    """删除项目（数据必删，产物文件按参数删）。返回删了什么。"""
    row = db.query_one("SELECT * FROM manju_projects WHERE slug=?", (slug,))
    if row is None:
        return {"ok": False, "error": f"找不到项目：{slug}"}
    pid = int(row["id"])
    counts = project_counts(slug)
    paths_to_remove: list[Path] = []
    if delete_files:
        root = _PROJECTS_DIR / slug
        if root.exists():
            paths_to_remove.append(root)
        for o in db.query("SELECT path, kind FROM manju_outputs WHERE project_id=?",
                          (pid,)):
            if o["kind"] in ("final", "optimized", "preview"):
                p = Path(o["path"] or "")
                if p.exists() and p.is_file():
                    paths_to_remove.append(p)
    freed = 0
    for tbl in ("manju_refs", "manju_truncations", "manju_jobs", "manju_tasks",
                "manju_outputs", "manju_stage_state", "manju_assets",
                "manju_storyboards", "manju_scripts", "manju_runs"):
        try:
            db.execute(f"DELETE FROM {tbl} WHERE project_id=?", (pid,))
        except Exception as e:  # noqa: BLE001 - 表可能还没建
            print(f"[manju] 清理 {tbl} 失败：{e}")
    db.execute("DELETE FROM manju_projects WHERE id=?", (pid,))

    if delete_files:
        for p in paths_to_remove:
            try:
                if p.is_dir():
                    freed += _tree_bytes(p)
                    shutil.rmtree(p, ignore_errors=True)
                elif p.is_file():
                    freed += p.stat().st_size
                    p.unlink()
            except Exception as e:  # noqa: BLE001
                print(f"[manju] 删文件失败 {p}：{e}")
    return {"ok": True, "slug": slug, "title": row["title"],
            "deleted_files": delete_files, "counts": counts,
            "freed_bytes": freed if delete_files else 0}


def cover_for(project_id: int, slug: str) -> str:
    """项目封面：优先成片缩略图，其次第一张关键帧。"""
    # 1) 成片旁边的 .jpg（装配时会出预览图）
    for o in db.query("SELECT path FROM manju_outputs WHERE project_id=? "
                      "AND kind IN ('final','optimized') ORDER BY id DESC", (project_id,)):
        p = Path(o["path"] or "")
        for cand in (_OUTPUT_DIR / "preview" / f"{p.stem}.jpg",
                     p.with_suffix(".jpg")):
            if cand.exists():
                return str(cand)
    # 2) 第一张关键帧
    kf = _PROJECTS_DIR / slug / "04_keyframes"
    if kf.exists():
        for f in sorted(kf.glob("*.png")):
            if not f.name.endswith("_last.png"):
                return str(f)
    return ""


# ---------------------------------------------------------------- 产出同步

def sync_outputs(slug: str) -> int:
    """把磁盘上真实存在的产物登记/补登记进 manju_outputs。

    引擎自己写文件、不写库；不扫一遍的话「成片列表」永远看不到新出的片。
    """
    row = db.query_one("SELECT id, title, aspect FROM manju_projects WHERE slug=?",
                       (slug,))
    if row is None:
        return 0
    pid = int(row["id"])
    aspect = row["aspect"] or "vertical"
    root = _PROJECTS_DIR / slug
    items: list[tuple[Path, str, str, str]] = []   # (path, kind, shot_id, aspect)

    def _scan(sub: str, kind: str, exts: tuple[str, ...]) -> None:
        d = root / sub
        if not d.exists():
            return
        for f in sorted(d.glob("*")):
            if not f.is_file() or f.name.endswith("_last.png") or f.name.endswith("_last.mp4"):
                continue
            if f.suffix.lower() not in exts:
                continue
            items.append((f, kind, f.stem, aspect))

    _scan("04_keyframes", "keyframe", (".png",))
    _scan("05_clips", "clip", (".mp4",))
    _scan("07_assembly", "final", (".mp4",))
    _scan("06_audio", "audio", (".wav", ".m4a", ".mp3", ".mp4"))

    # 输出目录里的成片：文件名 = slug_xxx.mp4 或 title_xxx.mp4
    # 优化/剪辑/预览产物不在这里算「成片」（它们由各自的任务登记 kind=optimized）
    derived_tags = ("_优化_", "_剪辑-", "_预览_", "_导出-")
    for asp in ("vertical", "horizontal"):
        d = _OUTPUT_DIR / asp
        if not d.exists():
            continue
        for f in d.glob("*.mp4"):
            stem = f.stem
            if any(tag in stem for tag in derived_tags):
                continue
            for prefix in {slug, str(row["title"] or "")} - {""}:
                if stem == prefix or stem.startswith(prefix + "_"):
                    items.append((f, "final", "", asp))
                    break

    new = 0
    for path, kind, shot_id, asp in items:
        try:
            size = path.stat().st_size
        except OSError:
            continue
        exists = db.query_one("SELECT id, size_bytes FROM manju_outputs WHERE path=?",
                              (str(path),))
        if exists is None:
            db.execute(
                "INSERT OR IGNORE INTO manju_outputs "
                "(project_id, kind, aspect, shot_id, path, size_bytes, meta) "
                "VALUES (?,?,?,?,?,?,?)",
                (pid, kind, asp, shot_id or None, str(path), size,
                 json.dumps({"synced": True}, ensure_ascii=False)))
            new += 1
        elif int(exists["size_bytes"] or 0) != size:
            db.execute("UPDATE manju_outputs SET size_bytes=? WHERE id=?",
                       (size, exists["id"]))
    return new


def register_output(slug: str, info: dict[str, Any]) -> int:
    """登记一条产出（优化片/剪辑片/导出片）。同一路径只留一条。"""
    row = db.query_one("SELECT id FROM manju_projects WHERE slug=?", (slug,))
    if row is None:
        return 0
    pid = int(row["id"])
    path = str(info.get("path") or "")
    if not path:
        return 0
    meta_txt = json.dumps(info.get("meta") or {}, ensure_ascii=False)
    old = db.query_one("SELECT id FROM manju_outputs WHERE path=?", (path,))
    if old:
        db.execute(
            "UPDATE manju_outputs SET kind=?, aspect=?, shot_id=?, "
            " duration_seconds=?, size_bytes=?, width=?, height=?, meta=? "
            "WHERE id=?",
            (info.get("kind") or "optimized", info.get("aspect"),
             info.get("shot_id"), info.get("duration_seconds"),
             info.get("size_bytes"), info.get("width"), info.get("height"),
             meta_txt, old["id"]))
        return int(old["id"])
    return db.execute(
        "INSERT INTO manju_outputs "
        "(project_id, kind, aspect, shot_id, path, duration_seconds, "
        " size_bytes, width, height, meta) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (pid, info.get("kind") or "optimized", info.get("aspect"),
         info.get("shot_id"), path, info.get("duration_seconds"),
         info.get("size_bytes"), info.get("width"), info.get("height"),
         meta_txt))


def project_outputs(slug: str, kinds: tuple[str, ...] | None = None,                    limit: int = 300) -> list[dict[str, Any]]:
    """某个项目的产出（成片/优化片/片段/关键帧）。"""
    row = db.query_one("SELECT id FROM manju_projects WHERE slug=?", (slug,))
    if row is None:
        return []
    sql = "SELECT * FROM manju_outputs WHERE project_id=?"
    args: list[Any] = [row["id"]]
    if kinds:
        sql += " AND kind IN (" + ",".join("?" * len(kinds)) + ")"
        args += list(kinds)
    sql += " ORDER BY kind, path LIMIT ?"
    args.append(limit)
    out = []
    for r in db.query(sql, args):
        d = dict(r)
        d["meta"] = _loads(d.get("meta"), {}) or {}
        p = Path(d.get("path") or "")
        d["exists"] = p.exists()
        d["filename"] = p.name
        d["size_mb"] = round((d.get("size_bytes") or 0) / 1048576, 2)
        out.append(d)
    return out


def get_project(slug: str) -> dict[str, Any] | None:
    """按 slug 取一个项目。

    ★★ 2026-12-07 性能修正：原来调 ``list_projects()`` 再线性找 ——
      为了找**一个**项目，把**全部**项目都查了一遍（含 4 次聚合查询
      + 每个项目的封面磁盘扫描）。
      → ``/api/pipeline`` 一次要 3.7~11.7 秒，用户感知就是「新建项目
      就自动退出」（按钮卡在「创建中…」7 秒）。
    ✓ 现在：按 slug 直接查库，再补上那几个统计字段。
    """
    row = db.query_one("SELECT * FROM manju_projects WHERE slug=?", (slug,))
    if row is None:
        return None
    d = dict(row)
    pid = int(d["id"])
    d["progress"] = _loads(d.get("progress"), {}) or {}
    d["stage_name"] = STAGE_NAMES.get(d.get("stage", ""), d.get("stage", ""))
    c = _counts_by_project("manju_outputs", [pid]).get(pid, (0, 0))
    d["output_count"] = c[0]
    d["output_bytes"] = c[1]
    d["shot_count"] = _counts_by_project("manju_storyboards", [pid]).get(pid, 0)
    d["has_script"] = pid in _project_ids_with("manju_scripts", [pid])
    d["finals_count"] = _final_counts_by_project([pid]).get(pid, 0)
    d["cover"] = _resolve_cover(pid, str(d.get("slug") or ""),
                               _cover_candidates([pid]).get(pid, []))
    d["done_stages"] = sum(1 for v in d["progress"].values() if v)
    d["stage_percent"] = round(d["done_stages"] / max(1, len(STAGE_ORDER)) * 100)
    return d


def project_detail(slug: str) -> dict[str, Any] | None:
    """项目详情：剧本 + 分镜 + 资产 + 产出。"""
    p = get_project(slug)
    if p is None:
        return None
    pid = p["id"]

    s = db.query_one("SELECT * FROM manju_scripts WHERE project_id=?", (pid,))
    script = None
    if s is not None:
        script = dict(s)
        for k in ("characters", "scenes", "props", "beats"):
            script[k] = _loads(script.get(k), [])
        script["raw"] = _loads(script.get("raw"))

    shots = []
    for r in db.query(
            "SELECT * FROM manju_storyboards WHERE project_id=? "
            "ORDER BY shot_index", (pid,)):
        sd = dict(r)
        # 行 id（自增主键）与镜头 id 是两回事：契约里用的是镜头 id（S01）
        sd["id"] = sd.get("shot_id") or sd.get("id")
        sd["dialogue"] = _loads(sd.get("dialogue"), [])
        sd["characters"] = _loads(sd.get("characters"), [])
        sd["props"] = _loads(sd.get("props"), [])
        sd["is_key_moment"] = bool(sd.get("is_key_moment"))
        shots.append(sd)

    assets = [dict(r) for r in db.query(
        "SELECT * FROM manju_assets WHERE project_id=? ORDER BY kind, name",
        (pid,))]
    for a in assets:
        a["meta"] = _loads(a.get("meta"), {})

    outputs = [dict(r) for r in db.query(
        "SELECT * FROM manju_outputs WHERE project_id=? "
        "ORDER BY kind, path", (pid,))]
    for o in outputs:
        o["meta"] = _loads(o.get("meta"), {})

    runs = [dict(r) for r in db.query(
        "SELECT * FROM manju_runs WHERE project_id=? "
        "ORDER BY started_at DESC LIMIT 50", (pid,))]
    for r in runs:
        r["detail"] = _loads(r.get("detail"), {})

    p["script"] = script
    p["shots"] = shots
    p["assets"] = assets
    p["outputs"] = outputs
    p["runs"] = runs
    # 原始结构（给截断检测与自动修复用 —— 表里存的是打散的列）
    p["script_raw"] = _loads(p["script"]["raw"]) if p.get("script") else None
    p["storyboard_raw"] = _rebuild_storyboard(p, shots)
    return p


def _rebuild_storyboard(p: dict[str, Any],
                         shots: list[dict[str, Any]]) -> dict[str, Any] | None:
    """从库里还原一份完整的 storyboard 结构（与引擎 storyboard.json 同形）。"""
    if not shots:
        return None
    style_guide = p.get("style_guide") or {}
    if not style_guide:
        for s in shots:
            if s.get("style_guide"):
                style_guide = s["style_guide"]
                break
    return {
        "project": p.get("slug", ""),
        "aspect": p.get("aspect", "vertical"),
        "total_seconds": p.get("total_seconds") or 0,
        "style_guide": style_guide if isinstance(style_guide, dict) else {},
        "shots": shots,
    }


# ---------------------------------------------------------------- 阶段状态

def get_stage_states(project_id: int) -> dict[str, dict[str, Any]]:
    """某项目的阶段状态表：{stage: {status, detail, ...}}。"""
    out: dict[str, dict[str, Any]] = {}
    for r in db.query(
            "SELECT * FROM manju_stage_state WHERE project_id=?", (project_id,)):
        d = dict(r)
        d["detail"] = _loads(d.get("detail"), {}) or {}
        d["meta"] = _loads(d.get("meta"), {}) or {}
        out[d["stage"]] = d
    return out


def set_stage_state(project_id: int, stage: str, status: str,
                    detail: dict[str, Any] | None = None,
                    tier: str = "", elapsed: float | None = None,
                    meta: dict[str, Any] | None = None) -> None:
    """写一条阶段状态（upsert）。"""
    detail_txt = json.dumps(detail or {}, ensure_ascii=False)
    meta_txt = json.dumps(meta or {}, ensure_ascii=False)
    db.execute(
        """INSERT INTO manju_stage_state
             (project_id, stage, status, detail, tier, elapsed_seconds, meta,
              updated_at)
           VALUES (?,?,?,?,?,?,?,datetime('now','localtime'))
           ON CONFLICT(project_id, stage) DO UPDATE SET
             status=excluded.status, detail=excluded.detail,
             tier=excluded.tier, elapsed_seconds=excluded.elapsed_seconds,
             meta=excluded.meta,
             updated_at=datetime('now','localtime')""",
        (project_id, stage, status, detail_txt, tier, elapsed, meta_txt))


def stage_states(project_slug: str) -> list[dict[str, Any]]:
    """按流水线顺序返回每个阶段的状态（含未落库阶段的默认状态）。"""
    row = db.query_one("SELECT id FROM manju_projects WHERE slug=?",
                       (project_slug,))
    if row is None:
        return []
    pid = int(row["id"])
    saved = get_stage_states(pid)

    # ★ 2026-11-30：「配音 / 音轨」阶段**已实现**（manju.voice，本机 say），
    #   不再标为 unimplemented。历史上这里写死 {"audio"}，
    #   导致界面上永远显示「未实现」，成片一直是默片。
    unimplemented: set[str] = set()

    out = []
    for stage in PIPELINE_ORDER:
        st = saved.get(stage)
        if st is None:
            status = "unimplemented" if stage in unimplemented else "pending"
            out.append({
                "stage": stage,
                "stage_name": PIPELINE_NAMES.get(stage, stage),
                "status": status,
                "status_name": STAGE_STATUS_META[status]["name"],
                "tone": STAGE_STATUS_META[status]["tone"],
                "detail": {},
                "tier": "",
                "elapsed_seconds": None,
                "truncations": [],
                "truncation_count": 0,
                "error_count": 0,
            })
            continue
        status = st.get("status") or "pending"
        if status not in STAGE_STATUSES:
            status = "pending"
        truncs = list_truncations(pid, stage)
        errs = [t for t in truncs if t.get("severity") == "error"]
        warns = [t for t in truncs if t.get("severity") == "warn"]
        # 状态标注：显式落库优先；截断里有 error 时标成「截断」
        status = status
        if errs and status in ("pending", "ok", "degraded"):
            status = "truncated"
        out.append({
            "stage": stage,
            "stage_name": PIPELINE_NAMES.get(stage, stage),
            "status": status,
            "status_name": STAGE_STATUS_META[status]["name"],
            "tone": STAGE_STATUS_META[status]["tone"],
            "detail": st.get("detail") or {},
            "tier": st.get("tier") or "",
            "elapsed_seconds": st.get("elapsed_seconds"),
            "truncations": truncs,
            "truncation_count": len(truncs),
            "error_count": len(errs),
            "warning_count": len(warns),
        })
    return out


# ---------------------------------------------------------------- 截断

def save_truncations(project_id: int, stage: str,
                     items: list[dict[str, Any]]) -> None:
    """覆盖写某阶段的截断项（**整段原子**）。

    ★ 为什么不能「先 DELETE 再逐条 INSERT」：
      db.execute 每条语句各拿一次锁 → 整段不是原子的。
      两个请求同时进（界面「流水线视图」和「工作流视图」会并发拉
      同一个项目）就会交错成
        A-DELETE → B-DELETE → A-INSERT → B-INSERT
      B 的 INSERT 撞上 A 已插入的同一 (project_id, item_id) →
      UNIQUE constraint failed → 整个接口 500。

    ★ 修法（两处都改，缺一不可）：
      1) 整段用同一把锁 + 同一个连接 + 一次 commit（真正原子）。
      2) 用 INSERT OR REPLACE（对同一 item_id 幂等覆盖，
         顺带修掉「同一批 items 里 item_id 重复」的情况）。
    """
    seen: set[str] = set()
    rows: list[tuple[Any, ...]] = []
    for it in items or []:
        item_id = str(it.get("id", ""))
        if not item_id or item_id in seen:
            continue
        seen.add(item_id)
        rows.append((
            project_id, stage, item_id, it.get("severity", "warn"),
            it.get("target", ""), it.get("title", ""), it.get("detail", ""),
            json.dumps(it.get("actions") or [], ensure_ascii=False),
            it.get("auto_fix", ""),
        ))

    with db._lock:                      # noqa: SLF001 - 与 db.execute 同一把锁
        conn = db._connect()            # noqa: SLF001 - 同一连接走完整个事务
        try:
            conn.execute("DELETE FROM manju_truncations "
                         "WHERE project_id=? AND stage=?", (project_id, stage))
            if rows:
                conn.executemany(
                    "INSERT OR REPLACE INTO manju_truncations "
                    "(project_id, stage, item_id, severity, target, title, "
                    " detail, actions, auto_fix, resolved) "
                    "VALUES (?,?,?,?,?,?,?,?,?,0)", rows)
            conn.commit()
        finally:
            conn.close()


def save_truncations_batch(project_id: int,
                           by_stage: dict[str, list[dict[str, Any]]]
                           ) -> None:
    """★ 一次事务写完**所有阶段**的截断项（2026-12-07 性能修正）。

    原来 ``build_workflow`` 逐阶段调 ``save_truncations`` → 6~7 次
    「开连接 + DELETE + executemany + commit + 关连接」。
    ★ 单次 ``/api/pipeline`` 里这一项就占掉 40% 的时间。

    ✓ 现在：一次开连接、一次 commit，全阶段一起写。
    ★ 原子性比原来**更强**（原来只保证单阶段原子）。

    ★ 并发安全：接口「流水线视图」和「工作流视图」会并发拉同一个项目 ——
      两次调用各自开一把锁、各自一个事务，仍可能交错。
      → 用 ``BEGIN IMMEDIATE`` 拿写锁，第二个事务会等第一个提交。
    """
    if not by_stage:
        return
    seen: set[tuple[str, str]] = set()
    rows: list[tuple[Any, ...]] = []
    stages = list(by_stage.keys())
    for stage in stages:
        for it in by_stage.get(stage) or []:
            item_id = str(it.get("id", ""))
            if not item_id:
                continue
            key = (stage, item_id)
            if key in seen:
                continue
            seen.add(key)
            rows.append((
                project_id, stage, item_id, it.get("severity", "warn"),
                it.get("target", ""), it.get("title", ""), it.get("detail", ""),
                json.dumps(it.get("actions") or [], ensure_ascii=False),
                it.get("auto_fix", ""),
            ))

    with db._lock:                      # noqa: SLF001 - 与 db.execute 同一把锁
        conn = db._connect()            # noqa: SLF001 - 同一连接走完整个事务
        try:
            conn.execute("BEGIN IMMEDIATE")
            for stage in stages:
                conn.execute(
                    "DELETE FROM manju_truncations "
                    "WHERE project_id=? AND stage=?", (project_id, stage))
            if rows:
                conn.executemany(
                    "INSERT OR REPLACE INTO manju_truncations "
                    "(project_id, stage, item_id, severity, target, title, "
                    " detail, actions, auto_fix, resolved) "
                    "VALUES (?,?,?,?,?,?,?,?,?,0)", rows)
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:           # noqa: BLE001
                pass
            raise
        finally:
            conn.close()


def list_truncations(project_id: int, stage: str | None = None,
                     only_unresolved: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM manju_truncations WHERE project_id=?"
    params: list[Any] = [project_id]
    if stage:
        sql += " AND stage=?"
        params.append(stage)
    if only_unresolved:
        sql += " AND resolved=0"
    sql += " ORDER BY CASE severity WHEN 'error' THEN 0 ELSE 1 END, id"
    out = []
    for r in db.query(sql, params):
        d = dict(r)
        d["actions"] = _loads(d.get("actions"), []) or []
        out.append(d)
    return out


def resolve_truncation(project_id: int, item_id: str) -> None:
    db.execute(
        "UPDATE manju_truncations SET resolved=1 "
        "WHERE project_id=? AND item_id=?", (project_id, item_id))


# ---------------------------------------------------------------- 回写

def sync_storyboard(project_slug: str, sb: dict[str, Any]) -> None:
    """把分镜改动回写到 manju_storyboards（自动修复后调用）。"""
    row = db.query_one("SELECT id FROM manju_projects WHERE slug=?",
                       (project_slug,))
    if row is None:
        return
    pid = int(row["id"])
    db.execute("DELETE FROM manju_storyboards WHERE project_id=?", (pid,))
    for i, raw in enumerate(sb.get("shots") or []):
        db.execute(
            """INSERT INTO manju_storyboards
                 (project_id, shot_index, shot_id, duration_seconds, shot_size,
                  camera_angle, camera_move, action, dialogue, characters,
                  scene_id, costume_lock, props, image_prompt, video_prompt,
                  negative_prompt, continuity_from, continuity_mode,
                  is_key_moment, style_guide, source_path)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (pid, i, str(raw.get("id", "")), raw.get("duration_seconds"),
             raw.get("shot_size"), raw.get("camera_angle"), raw.get("camera_move"),
             raw.get("action"),
             json.dumps(raw.get("dialogue") or [], ensure_ascii=False),
             json.dumps(raw.get("characters") or [], ensure_ascii=False),
             raw.get("scene_id"), raw.get("costume_lock"),
             json.dumps(raw.get("props") or [], ensure_ascii=False),
             raw.get("image_prompt"), raw.get("video_prompt"),
             raw.get("negative_prompt"), raw.get("continuity_from"),
             raw.get("continuity_mode"), int(bool(raw.get("is_key_moment"))),
             json.dumps(sb.get("style_guide") or {}, ensure_ascii=False),
             None),
        )
    db.execute("UPDATE manju_projects SET total_seconds=?, updated_at=datetime('now','localtime') "
               "WHERE id=?", (sb.get("total_seconds"), pid))


def sync_script(project_slug: str, sc: dict[str, Any]) -> None:
    """把剧本改动回写到 manju_scripts。"""
    row = db.query_one("SELECT id FROM manju_projects WHERE slug=?",
                       (project_slug,))
    if row is None:
        return
    pid = int(row["id"])
    db.execute(
        """INSERT INTO manju_scripts
             (project_id, title, logline, genre, tone, total_seconds,
              characters, scenes, props, beats, style_guide, raw, source_path)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,NULL)
           ON CONFLICT(project_id) DO UPDATE SET
             title=excluded.title, logline=excluded.logline,
             genre=excluded.genre, tone=excluded.tone,
             total_seconds=excluded.total_seconds,
             characters=excluded.characters, scenes=excluded.scenes,
             props=excluded.props, beats=excluded.beats,
             style_guide=excluded.style_guide, raw=excluded.raw,
             updated_at=datetime('now','localtime')""",
        (pid, sc.get("title"), sc.get("logline"), sc.get("genre"), sc.get("tone"),
         sc.get("total_seconds"),
         json.dumps(sc.get("characters") or [], ensure_ascii=False),
         json.dumps(sc.get("scenes") or [], ensure_ascii=False),
         json.dumps(sc.get("props") or [], ensure_ascii=False),
         json.dumps(sc.get("beats") or [], ensure_ascii=False),
         json.dumps(sc.get("style_guide") or {}, ensure_ascii=False),
         json.dumps(sc, ensure_ascii=False)),
    )


# ---------------------------------------------------------------- 产出

def list_outputs(kind: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    """列出产出（成片/关键帧/片段/预览）。"""
    if kind:
        rows = db.query(
            "SELECT o.*, p.slug, p.title FROM manju_outputs o "
            "LEFT JOIN manju_projects p ON p.id = o.project_id "
            "WHERE o.kind=? ORDER BY o.created_at DESC, o.id DESC LIMIT ?",
            (kind, limit))
    else:
        rows = db.query(
            "SELECT o.*, p.slug, p.title FROM manju_outputs o "
            "LEFT JOIN manju_projects p ON p.id = o.project_id "
            "ORDER BY o.created_at DESC, o.id DESC LIMIT ?", (limit,))
    out = []
    for r in rows:
        d = dict(r)
        d["meta"] = _loads(d.get("meta"), {})
        p = Path(d.get("path") or "")
        d["exists"] = p.exists()
        d["filename"] = p.name
        d["size_mb"] = round((d.get("size_bytes") or 0) / 1048576, 1)
        out.append(d)
    return out


def finals() -> list[dict[str, Any]]:
    """成片列表（可直接播放的那些）。"""
    return list_outputs(kind="final", limit=100)


# ---------------------------------------------------------------- 阶段台账

def stage_status() -> list[dict[str, Any]]:
    """阶段能力台账 —— 已完成 / 未完成如实返回。"""
    rows = db.query(
        "SELECT * FROM manju_stage_status ORDER BY sort_order, id")
    out = []
    for r in rows:
        d = dict(r)
        d["implemented"] = bool(d.get("implemented"))
        d["verified"] = bool(d.get("verified"))
        out.append(d)
    return out


def stage_summary() -> dict[str, Any]:
    rows = stage_status()
    done = [r for r in rows if r["implemented"]]
    todo = [r for r in rows if not r["implemented"]]
    return {
        "total": len(rows),
        "implemented": len(done),
        "unimplemented": len(todo),
        "stages": rows,
        "done_names": [r["name"] for r in done],
        "todo_names": [r["name"] for r in todo],
    }


# ---------------------------------------------------------------- 执行记录

def log_run(step: str, project_slug: str | None = None,
            status: str = "ok", elapsed: float | None = None,
            detail: Any = None, note: str | None = None) -> int:
    """记一条执行流水。"""
    pid = None
    if project_slug:
        row = db.query_one("SELECT id FROM manju_projects WHERE slug=?",
                           (project_slug,))
        if row:
            pid = int(row["id"])
    detail_txt = json.dumps(detail, ensure_ascii=False) if detail is not None else None
    return db.execute(
        """INSERT INTO manju_runs
             (project_id, step, status, finished_at, elapsed_seconds, detail, note)
           VALUES (?,?,?,datetime('now','localtime'),?,?,?)""",
        (pid, step, status, elapsed, detail_txt, note))


def list_runs(limit: int = 50) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT r.*, p.slug FROM manju_runs r "
        "LEFT JOIN manju_projects p ON p.id=r.project_id "
        "ORDER BY r.started_at DESC, r.id DESC LIMIT ?", (limit,))
    out = []
    for r in rows:
        d = dict(r)
        d["detail"] = _loads(d.get("detail"), {})
        out.append(d)
    return out


# ---------------------------------------------------------------- 元信息

def module_meta() -> dict[str, Any]:
    rows = db.query("SELECT key, value FROM manju_meta")
    out: dict[str, Any] = {}
    for r in rows:
        out[r["key"]] = _loads(r["value"], r["value"])
    if not out:
        out = config.hub_info()
    return out


def stats() -> dict[str, Any]:
    p = db.query_one("SELECT COUNT(*) c FROM manju_projects")
    s = db.query_one("SELECT COUNT(*) c FROM manju_scripts")
    sh = db.query_one("SELECT COUNT(*) c FROM manju_storyboards")
    a = db.query_one("SELECT COUNT(*) c FROM manju_assets")
    o = db.query_one(
        "SELECT COUNT(*) c, COALESCE(SUM(size_bytes),0) sz FROM manju_outputs")
    f = db.query_one(
        "SELECT COUNT(*) c FROM manju_outputs WHERE kind='final'")
    r = db.query_one("SELECT COUNT(*) c FROM manju_runs")
    return {
        "projects": int(p["c"]) if p else 0,
        "scripts": int(s["c"]) if s else 0,
        "shots": int(sh["c"]) if sh else 0,
        "assets": int(a["c"]) if a else 0,
        "outputs": int(o["c"]) if o else 0,
        "output_bytes": int(o["sz"]) if o else 0,
        "finals": int(f["c"]) if f else 0,
        "runs": int(r["c"]) if r else 0,
    }
