#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""贾虎 AI 工作台 · 本地漫剧 · **统一参考素材机制**。

用户要求：「生图和漫剧有类似的工作流、脚本，图文，模型选择」，
并且「**参考**」这两个字被单独点名了 —— 每个环节都要能挂参考图。

## 设计：只做一套「参考素材」，两边共用

参考素材 = 图片 + **用途标注** + 可选绑定对象。

用途（``kind``）：
  - ``character`` 角色锚点 —— 锁脸/锁人物一致性（IP-Adapter 主力）
  - ``style``     风格参考 —— 定画面调子
  - ``scene``     场景参考 —— 定环境
  - ``composition`` 构图参考 —— 定取景

## 关键点：角色**只有一份**，不搞两套

漫剧的角色锚点**直接复用本地生图模块的角色库**
（``imagegen_characters`` / ``imagegen_character_refs``）。
漫剧这边不再另建角色表，只在「项目 → 角色」这一层做**绑定**：
把某个 imagegen 角色绑到本项目的某个角色 id 上（C01 等）。

这样：
  - 雪宝只维护一套母版图
  - 漫剧关键帧出图时直接拿生图模块的锚点图做 IP-Adapter 参考
  - 生图界面看到的角色，漫剧也能直接选

数据落在 ``manju_refs`` 表（**新增**，不动 imagegen 的表）。
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

_HUB_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(_HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(_HUB_ROOT))

from hub import db  # noqa: E402

from . import paths  # noqa: E402

# ---------------------------------------------------------------- 用途

REF_KINDS: dict[str, dict[str, str]] = {
    "character": {"name": "角色锚点", "desc": "锁人物长相，跨镜一致性的主力"},
    "style": {"name": "风格参考", "desc": "定画面的影调与质感"},
    "scene": {"name": "场景参考", "desc": "定环境与空间关系"},
    "composition": {"name": "构图参考", "desc": "定取景与人物位置"},
}

#: 用途 → 在出图链路里的挂载点
#:   ipadapter = 走 IP-Adapter 参考注入（锁脸/锁风格）
#:   none      = 只作人工参考，不进模型
REF_USE = {
    "character": "ipadapter",
    "style": "ipadapter",
    "scene": "none",
    "composition": "none",
}


# ---------------------------------------------------------------- 存储

def add_ref(project_id: int, ref: dict[str, Any]) -> int:
    """登记一条参考素材。"""
    return db.execute(
        "INSERT INTO manju_refs "
        "(project_id, kind, name, file_path, source, character_id, "
        " bind_target, note, meta) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (
            project_id,
            ref.get("kind", "character"),
            ref.get("name", ""),
            ref.get("file_path", ""),
            ref.get("source", "manual"),
            ref.get("character_id", ""),
            ref.get("bind_target", ""),
            ref.get("note", ""),
            json.dumps(ref.get("meta", {}), ensure_ascii=False),
        ),
    )


def update_ref(ref_id: int, **fields: Any) -> None:
    """改一条参考素材（只允许白名单字段）。"""
    allowed = {"kind", "name", "file_path", "source", "character_id",
               "bind_target", "note"}
    sets, params = [], []
    for k, v in fields.items():
        if k not in allowed:
            continue
        sets.append(f"{k}=?")
        params.append(v)
    if not sets:
        return
    params.append(ref_id)
    db.execute(f"UPDATE manju_refs SET {', '.join(sets)} WHERE id=?", params)


def delete_ref(ref_id: int) -> None:
    db.execute("DELETE FROM manju_refs WHERE id=?", (ref_id,))


def list_refs(project_id: int) -> list[dict[str, Any]]:
    out = []
    for r in db.query(
            "SELECT * FROM manju_refs WHERE project_id=? ORDER BY kind, id",
            (project_id,)):
        d = dict(r)
        try:
            d["meta"] = json.loads(d.get("meta") or "{}")
        except json.JSONDecodeError:
            d["meta"] = {}
        d["kind_name"] = REF_KINDS.get(d.get("kind"), {}).get("name", d.get("kind"))
        d["kind_desc"] = REF_KINDS.get(d.get("kind"), {}).get("desc", "")
        d["use"] = REF_USE.get(d.get("kind"), "none")
        p = Path(d.get("file_path") or "")
        d["exists"] = bool(d.get("file_path")) and p.exists()
        d["filename"] = p.name if d.get("file_path") else ""
        d["preview_url"] = _media_url(d.get("file_path"))
        out.append(d)
    return out


def _media_url(file_path: str) -> str:
    """绝对路径 → /media/ URL（斜杠只留一个）。"""
    if not file_path:
        return ""
    return "/media/" + str(file_path).lstrip("/")


def refs_by_kind(project_id: int, kind: str) -> list[dict[str, Any]]:
    return [r for r in list_refs(project_id) if r.get("kind") == kind]


# ---------------------------------------------------------------- 角色复用

def list_shared_characters() -> list[dict[str, Any]]:
    """列出**本地生图模块**的角色库（漫剧直接复用，不另建）。

    读 imagegen 的表；若表不存在则返回空列表（生图模块还没迁移过）。
    """
    try:
        rows = db.query(
            "SELECT id, name, display_name, description, prompt_core, "
            "       lora_file, lora_strength, ref_strategy, ip_scale, extra "
            "FROM imagegen_characters ORDER BY id")
    except Exception:  # noqa: BLE001 - 表还没建
        return []
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["extra"] = json.loads(d.get("extra") or "{}")
        except json.JSONDecodeError:
            d["extra"] = {}
        d["ref_count"] = db.query_one(
            "SELECT COUNT(*) c FROM imagegen_character_refs WHERE character_id=?",
            (d["id"],))["c"]
        d["primary_ref"] = primary_shared_ref(d["id"])
        out.append(d)
    return out


def primary_shared_ref(character_id: str) -> dict[str, Any] | None:
    """生图角色库里的主参考图（漫剧拿它做 IP-Adapter 输入）。"""
    try:
        r = db.query_one(
            "SELECT * FROM imagegen_character_refs WHERE character_id=? "
            "ORDER BY is_primary DESC, id LIMIT 1", (character_id,))
    except Exception:  # noqa: BLE001
        return None
    if not r:
        return None
    d = dict(r)
    p = Path(d.get("file_path") or "")
    d["exists"] = p.exists()
    d["filename"] = p.name
    d["preview_url"] = _media_url(d.get("file_path"))
    return d


def list_shared_refs(character_id: str) -> list[dict[str, Any]]:
    try:
        rows = db.query(
            "SELECT * FROM imagegen_character_refs WHERE character_id=? "
            "ORDER BY is_primary DESC, id", (character_id,))
    except Exception:  # noqa: BLE001
        return []
    out = []
    for r in rows:
        d = dict(r)
        p = Path(d.get("file_path") or "")
        d["exists"] = p.exists()
        d["filename"] = p.name
        d["preview_url"] = _media_url(d.get("file_path"))
        out.append(d)
    return out


def bind_shared_character(project_id: int, character_id: str,
                          local_char_id: str,
                          note: str = "") -> int:
    """把生图模块的角色绑定到本项目的某个角色 id 上。

    绑定后会：
      1. 在 ``manju_refs`` 里落一条 ``kind=character`` 的参考素材
      2. 自动把生图角色库的主参考图一起挂上（所以关键帧出图能直接锁脸）

    这样漫剧**不存角色图**，只存「指向生图角色库」的引用。
    """
    ch = next((c for c in list_shared_characters()
               if c["id"] == character_id), None)
    if ch is None:
        raise ValueError(f"生图模块里没有这个角色：{character_id}")

    ref_id = add_ref(project_id, {
        "kind": "character",
        "name": ch.get("display_name") or ch.get("name") or character_id,
        "file_path": (ch.get("primary_ref") or {}).get("file_path", ""),
        "source": "imagegen",
        "character_id": character_id,
        "bind_target": local_char_id,
        "note": note or f"复用本地生图角色库：{character_id}",
        "meta": {"ref_strategy": ch.get("ref_strategy", "lora"),
                 "ip_scale": ch.get("ip_scale", 0.75)},
    })

    # 生图角色库里的其它参考图也一并挂上（可选参考）
    for extra in list_shared_refs(character_id):
        if not extra.get("file_path") or not extra.get("exists"):
            continue
        if extra.get("is_primary"):
            continue
        add_ref(project_id, {
            "kind": "character",
            "name": f"{ch.get('name') or character_id} · {extra.get('name','')}",
            "file_path": extra["file_path"],
            "source": "imagegen",
            "character_id": character_id,
            "bind_target": local_char_id,
            "note": extra.get("note", ""),
            "meta": {"role": extra.get("kind", "")},
        })
    return ref_id


# ---------------------------------------------------------------- 取用

def anchor_for_character(project_id: int, local_char_id: str) -> Path | None:
    """取一个角色的锚点图路径（关键帧出图当 IP-Adapter 参考）。

    优先级：
      1. 手动登记的 character 参考（bind_target 匹配）
      2. 绑定到生图角色库的参考
    """
    for r in list_refs(project_id):
        if r.get("kind") != "character":
            continue
        if r.get("bind_target") != local_char_id:
            continue
        fp = r.get("file_path") or ""
        if fp and Path(fp).exists():
            return Path(fp)
    return None


def anchors_for_shot(project_id: int, characters: list[str]) -> list[Path]:
    """给一个镜头挑参考图。

    只取**第一个出场角色**的锚点 —— IP-Adapter 对单主体最稳，
    多张参考图反而互相污染（与引擎 images.pick_reference_anchor 一致）。
    """
    for cid in characters or []:
        p = anchor_for_character(project_id, str(cid))
        if p:
            return [p]
    return []


def style_refs(project_id: int) -> list[Path]:
    out = []
    for r in list_refs(project_id):
        if r.get("kind") != "style":
            continue
        fp = r.get("file_path") or ""
        if fp and Path(fp).exists():
            out.append(Path(fp))
    return out


def scene_refs(project_id: int) -> list[Path]:
    out = []
    for r in list_refs(project_id):
        if r.get("kind") != "scene":
            continue
        fp = r.get("file_path") or ""
        if fp and Path(fp).exists():
            out.append(Path(fp))
    return out


# ---------------------------------------------------------------- 上传

def stage_upload(project_id: int, src: Path, kind: str = "character",
                 name: str = "", note: str = "") -> dict[str, Any]:
    """把上传/选中的图复制到项目素材目录并登记。

    复制而不是软链 —— 项目目录要能整体搬走。
    """
    dest_dir = paths.PROJECTS_DIR / "shared_refs" / str(project_id) / kind
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if dest.exists():
        dest.unlink()
    shutil.copy2(src, dest)
    rid = add_ref(project_id, {
        "kind": kind, "name": name or src.stem, "file_path": str(dest),
        "source": "upload", "note": note,
    })
    return {"id": rid, "file_path": str(dest), "filename": dest.name}


def import_from_imagegen(project_id: int, character_id: str,
                         local_char_id: str = "") -> dict[str, Any]:
    """一键把生图模块的角色搬进漫剧项目（复用，不复制数据）。"""
    n = bind_shared_character(project_id, character_id, local_char_id,
                              note=f"从本地生图角色库绑定：{character_id}")
    return {"ok": True, "ref_id": n, "character_id": character_id}


# ---------------------------------------------------------------- 概览

def ref_overview(project_id: int) -> dict[str, Any]:
    """参考素材总览（界面顶部的角标用）。"""
    refs = list_refs(project_id)
    counts: dict[str, int] = {}
    for r in refs:
        counts[r.get("kind", "character")] = counts.get(r.get("kind", "character"), 0) + 1
    missing = [r for r in refs if not r.get("exists")]
    return {
        "total": len(refs),
        "counts": counts,
        "by_kind": {k: len(refs_by_kind(project_id, k)) for k in REF_KINDS},
        "missing_files": len(missing),
        "shared_characters": len(list_shared_characters()),
    }
