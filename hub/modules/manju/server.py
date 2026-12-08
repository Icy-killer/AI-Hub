#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""贾虎 AI 工作台 · 本地漫剧 · 服务端。

一个进程同时提供：
  - JSON API（项目、成片、阶段台账、阶段检查）
  - 标签页 Web UI（项目 / 成片 / 阶段状态）

数据全在工作台统一库 ``data/hub.db``（表前缀 ``manju_``）。
LLM 走 ``hub.ai``（剧本/分镜生成）。扩散/视频模型归「本地生图」模块管，
这边只登记路径与调用状态。

用法：
    python3 server.py --port 8917
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

# 允许以脚本方式直接跑：把 AI-Hub 加到 sys.path
_HUB_ROOT = Path(__file__).resolve().parent.parent.parent.parent
if str(_HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(_HUB_ROOT))

from hub import db  # noqa: E402

# 既能 `python -m hub.modules.manju.server`，也能 `python server.py`（工作台
# supervisor 用后者启动）。脚本方式下没有包上下文，相对导入会失败。
try:
    from . import (doctor, jobs, optimize, paths, refs, repair, store,
                   truncation)  # noqa: E402
    from hub import presets  # noqa: E402
except ImportError:  # pragma: no cover - 脚本直跑
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from hub.modules.manju import (doctor, jobs, optimize, paths, refs,  # noqa: E402
                                   repair, store, truncation)
    from hub import presets  # noqa: E402

PORT = 8917
HOST = "127.0.0.1"
STARTED_AT = time.time()

# 允许通过 /media/ 播放的根目录（产物所在）
MEDIA_ROOTS = [paths.OUTPUT_DIR, paths.PROJECTS_DIR, paths.MODELS_DIR]

# 本地生图模块的产出目录 —— 漫剧复用它的角色母版图，必须能访问
try:
    from hub.modules.imagegen import paths as imagegen_paths  # noqa: E402
    MEDIA_ROOTS.append(imagegen_paths.OUTPUT_DIR)
except Exception:  # noqa: BLE001 - 生图模块还没装
    pass

# 工作台统一数据目录（data/outputs 之类）
try:
    from hub import paths as hub_paths  # noqa: E402
    MEDIA_ROOTS.append(hub_paths.DATA_DIR)
except Exception:  # noqa: BLE001
    pass


# ---------------------------------------------------------------- 工具

def _json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")


def _project_row(slug: str) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM manju_projects WHERE slug=?", (slug,))
    return dict(r) if r else None


def _existing_units_map(slug: str, stage: str) -> dict[str, dict[str, Any]]:
    """已产出的单元 → {width,height,seconds,...}（供截断检测比对）。"""
    out: dict[str, dict[str, Any]] = {}
    for uid, p in repair.existing_units(slug, stage).items():
        info: dict[str, Any] = {"path": str(p)}
        if p.exists():
            try:
                info["size_bytes"] = p.stat().st_size
            except OSError:
                pass
        if p.suffix.lower() == ".png":
            info.update(_png_size(p))
        out[uid] = info
    return out


def _png_size(p: Path) -> dict[str, int]:
    """读 PNG 尺寸（不引第三方库）。"""
    try:
        with p.open("rb") as f:
            head = f.read(26)
        if len(head) >= 24 and head[:8] == b"\x89PNG\r\n\x1a\n":
            w = int.from_bytes(head[16:20], "big")
            h = int.from_bytes(head[20:24], "big")
            return {"width": w, "height": h}
    except (OSError, ValueError):
        pass
    return {}


def _clip_info_map(slug: str) -> dict[str, dict[str, Any]]:
    """已产出的视频片段 → {seconds, path}。"""
    out: dict[str, dict[str, Any]] = {}
    for uid, p in repair.existing_units(slug, "video").items():
        info: dict[str, Any] = {"path": str(p)}
        try:
            out[uid] = {**info, "seconds": _probe_seconds(p)}
        except Exception:  # noqa: BLE001
            out[uid] = info
    return out


def _probe_seconds(p: Path) -> float:
    """用 ffprobe 取时长（失败返回 0）。"""
    import subprocess
    from .engine.manju import media as manju_media  # type: ignore
    ff = getattr(manju_media, "FFPROBE", None) or "ffprobe"
    try:
        r = subprocess.run(
            [ff, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(p)],
            capture_output=True, text=True, timeout=30)
        return round(float((r.stdout or "0").strip() or 0), 2)
    except Exception:  # noqa: BLE001
        return 0.0


# ---------------------------------------------------------------- 生图联动

#: 本地生图模块的服务地址（同一个工作台里跑着）
IMAGEGEN_BASE = "http://127.0.0.1:8916"


def _imagegen_get(path: str, timeout: int = 8) -> dict[str, Any]:
    """问生图模块要一个 JSON（风格列表 / 模型列表）。失败返回空 dict。"""
    import urllib.request
    url = IMAGEGEN_BASE + path
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:      # noqa: BLE001 - 生图模块没起不该拖垮漫剧
        return {"ok": False, "error": str(e)}


def _imagegen_post(path: str, body: dict[str, Any],
                   timeout: int = 20) -> dict[str, Any]:
    """给生图模块提交一个 JSON 任务。"""
    import urllib.request
    url = IMAGEGEN_BASE + path
    data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "error": str(e)}


#: 主流水线阶段 —— 直接用 store.PIPELINE_ORDER（含 audio 配音阶段，7 个）
#: ★ 与界面进度条一一对应，别在这里另造一套（两套必然对不上）。
PIPELINE_MAIN = list(store.PIPELINE_ORDER)

#: 阶段 → 产物目录（引擎约定）
STAGE_SUBDIR = {
    "script": "01_script", "storyboard": "02_storyboard",
    "assets": "03_assets", "keyframes": "04_keyframes",
    "video": "05_clips", "audio": "06_audio", "assemble": "07_assembly",
}


def build_pipeline(slug: str) -> dict[str, Any]:
    """★ 流水线可视化专用视图 —— 一次拿全 6 个阶段的状态与产物。

    与 ``build_workflow`` 的区别：那个偏「截断检测 + 修复」，
    这个偏「让人一眼看懂进度到哪了、每个阶段产出是什么」。
    """
    wf = build_workflow(slug)
    if not wf:
        return {}
    detail = store.project_detail(slug) or {}
    proj = wf.get("project") or {}
    root = Path(str(proj.get("source_root") or (paths.PROJECTS_DIR / slug)))
    shots = detail.get("shots") or []

    stage_by = {s["stage"]: s for s in (wf.get("stages") or [])}
    outputs = detail.get("outputs") or []

    # ---- 每个阶段的产物（从磁盘 + 库两处取）----
    artifacts: dict[str, list[dict[str, Any]]] = {}
    for stage in PIPELINE_MAIN:
        items: list[dict[str, Any]] = []
        sub = STAGE_SUBDIR.get(stage)
        if sub:
            d = root / sub
            if d.exists():
                # 一层子目录也要扫（角色锚点在 03_assets/characters/）
                files: list[Path] = []
                for p in sorted(d.iterdir()):
                    if p.is_file():
                        files.append(p)
                    elif p.is_dir():
                        files.extend(sorted(x for x in p.rglob("*") if x.is_file()))
                for p in files:
                    items.append({
                        "name": p.name,
                        "rel": str(p.relative_to(d)),
                        "path": str(p),
                        "size": p.stat().st_size,
                        "kind": _artifact_kind(p),
                        "url": "/media/" + urllib.parse.quote(str(p)),
                    })
        # 库里登记的产物（引擎跑完会 register_output）
        for o in outputs:
            if o.get("kind") in (stage, f"{stage}_preview"):
                op = str(o.get("path") or "")
                items.append({
                    "name": Path(op).name,
                    "rel": Path(op).name,
                    "path": op,
                    "size": o.get("size_bytes") or 0,
                    "kind": o.get("kind"),
                    "url": "/media/" + urllib.parse.quote(op),
                })
        # 去重（同名只留一条）
        seen: set[str] = set()
        uniq: list[dict[str, Any]] = []
        for it in items:
            if it["name"] in seen:
                continue
            seen.add(it["name"])
            uniq.append(it)
        artifacts[stage] = uniq

    # ---- 每阶段摘要：状态 / 耗时 / 产物数 / 预览 ----
    stages: list[dict[str, Any]] = []
    for stage in PIPELINE_MAIN:
        st = stage_by.get(stage) or {}
        arts = artifacts.get(stage) or []
        total = len(shots) if stage in ("keyframes", "video") else None
        if total:
            done = sum(1 for s in shots
                       if stage == "keyframes" and s.get("id")
                       and any(a["name"].startswith(str(s.get("id")))
                               for a in arts))
        else:
            done = len(arts) or None
        stages.append({
            "stage": stage,
            "stage_name": store.PIPELINE_NAMES.get(stage, stage),
            "status": st.get("status") or "pending",
            "status_name": (store.STAGE_STATUS_META.get(
                st.get("status") or "pending", {}) or {}).get("name", "待办"),
            "tone": (store.STAGE_STATUS_META.get(
                st.get("status") or "pending", {}) or {}).get("tone", "muted"),
            "elapsed": st.get("elapsed_seconds"),
            "artifact_count": len(arts),
            "done": done,
            "total": total,
            "artifacts": arts,
            "preview": _stage_preview(stage, arts, shots),
            "error_count": st.get("error_count") or 0,
            "warning_count": st.get("warning_count") or 0,
            "truncation_count": st.get("truncation_count") or 0,
            "tier": st.get("tier") or "",
        })

    # ---- 角色锚点（assets 阶段产物，供生图当参考图）----
    anchors: list[dict[str, Any]] = []
    adir = root / "03_assets" / "characters"
    if adir.exists():
        for p in sorted(adir.glob("*.png")):
            anchors.append({
                "name": p.stem,
                "path": str(p),
                "url": "/media/" + urllib.parse.quote(str(p)),
            })

    return {
        "project": {
            "id": proj.get("id"), "slug": slug,
            "title": proj.get("title") or slug,
            "theme": proj.get("theme"),
            "aspect": proj.get("aspect") or "vertical",
            "total_seconds": proj.get("total_seconds"),
            "source_root": str(root),
        },
        "stages": stages,
        "progress": wf.get("progress") or {},
        "badges": wf.get("badges") or {},
        "counts": wf.get("counts") or {},
        "anchors": anchors,
        "shots": _shots_payload(slug, detail),
        "script": detail.get("script"),
        "script_raw": detail.get("script_raw"),
        "storyboard_raw": detail.get("storyboard_raw"),
        "jobs": jobs.list_jobs(slug, limit=30),
    }


def _artifact_kind(p: Path) -> str:
    """按扩展名猜产物类型。"""
    ext = p.suffix.lower()
    if ext in (".png", ".jpg", ".jpeg", ".webp"):
        return "image"
    if ext in (".mp4", ".mov", ".mkv", ".webm"):
        return "video"
    if ext in (".json", ".md"):
        return "text"
    if ext in (".wav", ".mp3", ".m4a"):
        return "audio"
    return "file"


def _stage_preview(stage: str, arts: list[dict[str, Any]],
                   shots: list[dict[str, Any]]) -> str:
    """每阶段给一张代表图（界面直接当缩略图）。"""
    if not arts:
        return ""
    if stage == "keyframes":
        for s in shots:
            sid = str(s.get("id") or "")
            for a in arts:
                if a["name"].startswith(sid):
                    return a["url"]
        return arts[0]["url"]
    if stage == "assets":
        for a in arts:
            if a["kind"] == "image":
                return a["url"]
    if stage == "video":
        for a in arts:
            if a["kind"] == "video":
                return a["url"]
    if stage == "assemble":
        for a in arts:
            if a["kind"] == "video":
                return a["url"]
    for a in arts:
        if a["kind"] == "image":
            return a["url"]
    return arts[0]["url"]


def build_workflow(slug: str) -> dict[str, Any]:
    """组装一个项目的**完整工作流视图** —— 界面一次拿全。

    这是「和生图共用一套交互」的核心：左边阶段，右边产出，
    每个阶段带：状态、档位、参考素材、截断、修复入口。
    """
    row = _project_row(slug)
    if row is None:
        return {}
    pid = int(row["id"])
    detail = store.project_detail(slug) or {}

    script_raw = detail.get("script_raw") or {}
    sb_raw = detail.get("storyboard_raw") or {}
    shots = sb_raw.get("shots") or []

    kf = _existing_units_map(slug, "keyframes")
    clips = _clip_info_map(slug)

    # ---- 截断检测（全流程一次跑完） ----
    tr = truncation.check_all(
        script=script_raw,
        storyboard=sb_raw,
        keyframes=kf,
        clips=clips,
        aspect=row.get("aspect") or "vertical",
        target_seconds=float(row.get("total_seconds") or 60.0),
    )
    # 落库（供角标计数与历史）
    # ★ 2026-12-07 性能修正：原来逐阶段调 save_truncations（6~7 次
    #   「开连接 + DELETE + INSERT + commit」），这一项就占掉
    #   /api/pipeline 约 40% 的时间 → 改成一次事务写完所有阶段。
    _trunc_by_stage = {st: tr["by_stage"].get(st, [])
                       for st in ("script", "storyboard", "assets",
                                  "keyframes", "video", "assemble")}
    store.save_truncations_batch(pid, _trunc_by_stage)

    # ---- 阶段状态 ----
    stages = store.stage_states(slug)
    stage_by = {s["stage"]: s for s in stages}

    # 把截断结果合并进阶段状态
    for s in stages:
        items = tr["by_stage"].get(s["stage"], [])
        s["truncations"] = items
        s["truncation_count"] = len(items)
        s["error_count"] = sum(1 for i in items if i["severity"] == "error")
        s["warning_count"] = sum(1 for i in items if i["severity"] == "warn")
        # 阶段状态：**按磁盘真实产出**推断（比历史落库的状态可信）。
        # 以前只在 pending 时推断，结果「5/5 张图了还显示已降级」这种脏状态
        # 会一直留在界面上。
        # ★★ 2026-12-04 修复：script / storyboard / assets 三个阶段
        #   之前**完全没有推断逻辑** → 明明剧本已经生成（含 14 个节拍），
        #   界面仍显示「待办 / 0/7 阶段完成」。
        #   → 按各自产物是否存在来判定。
        if s["stage"] == "script":
            has_script = bool(detail.get("script"))
            if has_script and s["status"] in ("pending", "degraded"):
                s["status"] = "ok"
                s["detail"] = {"beats": len((detail.get("script") or {})
                                            .get("beats") or [])}
            elif not has_script and s["status"] == "ok":
                s["status"] = "pending"
                s["detail"] = {}
        elif s["stage"] == "storyboard":
            has_sb = bool(detail.get("storyboard_raw") or
                          detail.get("storyboard"))
            if has_sb and s["status"] in ("pending", "degraded"):
                s["status"] = "ok"
                s["detail"] = {"shots": detail.get("shot_count") or 0}
            elif not has_sb and s["status"] == "ok":
                s["status"] = "pending"
                s["detail"] = {}
        elif s["stage"] == "assets":
            has_assets = bool(detail.get("assets"))
            if has_assets and s["status"] in ("pending", "degraded"):
                s["status"] = "ok"
                s["detail"] = {}
            elif not has_assets and s["status"] == "ok":
                s["status"] = "pending"
                s["detail"] = {}
        elif s["stage"] in ("keyframes", "video"):
            total = len(shots)
            have = len(kf if s["stage"] == "keyframes" else clips)
            if total and have >= total:
                if s["status"] in ("pending", "degraded", "ok"):
                    s["status"] = "ok"
                    s["detail"] = {"done": have, "total": total}
            elif have:
                if s["status"] in ("pending", "ok"):
                    s["status"] = "degraded"
                    s["detail"] = {"done": have, "total": total}
            elif s["status"] in ("ok", "degraded"):
                s["status"] = "pending"
                s["detail"] = {}
        elif s["stage"] == "assemble" and s["status"] == "pending":
            finals = [o for o in detail.get("outputs", [])
                      if o.get("kind") == "final"]
            s["status"] = "ok" if finals else "pending"
        # 截断里有 error 时，阶段标成「截断」（除非已经失败）
        if s["error_count"] and s["status"] in ("pending", "ok", "degraded"):
            s["status"] = "truncated"
        s["status_name"] = store.STAGE_STATUS_META.get(
            s["status"], {"name": s["status"]})["name"]
        s["tone"] = store.STAGE_STATUS_META.get(
            s["status"], {"tone": "muted"})["tone"]

    # ---- 参考素材 ----
    ref_list = refs.list_refs(pid)
    ref_over = refs.ref_overview(pid)

    # ---- 档位 ----
    image_tier = presets.resolve_tier(
        (stage_by.get("keyframes") or {}).get("tier") or "",
        "image")
    video_tier = presets.resolve_tier(
        (stage_by.get("video") or {}).get("tier") or "",
        "video")

    # ---- 角标计数 ----
    badges = {
        "truncated": sum(s.get("error_count", 0) for s in stages),
        "warnings": sum(s.get("warning_count", 0) for s in stages),
        "failed": sum(1 for s in stages if s["status"] == "failed"),
        "degraded": sum(1 for s in stages if s["status"] == "degraded"),
        "pending": sum(1 for s in stages if s["status"] == "pending"),
        "unimplemented": sum(1 for s in stages
                             if s["status"] == "unimplemented"),
    }

    # ---- 把推断出的状态落库（让 store.stage_states 与界面一致） ----
    for s in stages:
        if s["status"] in ("pending", "ok", "degraded", "truncated"):
            store.set_stage_state(
                pid, s["stage"], s["status"],
                detail=s.get("detail") or {},
                tier=s.get("tier") or "",
                elapsed=s.get("elapsed_seconds"),
            )

    # ---- 顶部进度（卡在哪） ----
    order = store.PIPELINE_ORDER
    done_stages = [s for s in stages if s["status"] == "ok"]
    stuck = None
    for s in stages:
        if s["status"] in ("failed", "truncated", "running", "degraded"):
            stuck = s
            break
    if stuck is None:
        for s in stages:
            if s["status"] == "pending":
                stuck = s
                break

    progress = {
        "total": len(order),
        "ok": len(done_stages),
        "percent": round(len(done_stages) / max(1, len(order)) * 100),
        "current_stage": (stuck or {}).get("stage", ""),
        "current_stage_name": (stuck or {}).get("stage_name", ""),
        "current_status": (stuck or {}).get("status", ""),
        "stages": [{"stage": s["stage"], "status": s["status"]}
                    for s in stages],
    }

    return {
        "project": {
            "id": pid, "slug": slug, "title": row.get("title") or slug,
            "theme": row.get("theme"), "aspect": row.get("aspect"),
            "total_seconds": row.get("total_seconds"),
            "stage": row.get("stage"), "status": row.get("status"),
            "source_root": row.get("source_root"),
        },
        "stages": stages,
        "progress": progress,
        "badges": badges,
        "truncations": tr,
        "tiers": {
            "image": image_tier,
            "video": video_tier,
            "image_options": presets.tiers("image"),
            "video_options": presets.tiers("video"),
        },
        "refs": {
            "items": ref_list,
            "overview": ref_over,
            "kinds": refs.REF_KINDS,
            "shared_characters": refs.list_shared_characters(),
        },
        "counts": {
            "shots": len(shots),
            "keyframes": len(kf),
            "clips": len(clips),
            "outputs": len(detail.get("outputs", [])),
        },
        "repair": repair.repair_plan(slug),
    }


def _shots_payload(slug: str, detail: dict[str, Any]) -> list[dict[str, Any]]:
    """分镜摘要 + 关键帧/片段是否已产出（界面的分镜网格与批量派发用）。"""
    shots = detail.get("shots") or []
    kf = repair.existing_units(slug, "keyframes")
    clips = repair.existing_units(slug, "video")
    out: list[dict[str, Any]] = []
    for s in shots:
        sid = str(s.get("id") or "")
        out.append({
            "id": sid,
            "index": s.get("shot_index"),
            "duration": s.get("duration_seconds"),
            "shot_size": s.get("shot_size"),
            "camera_angle": s.get("camera_angle"),
            "camera_move": s.get("camera_move"),
            "action": s.get("action"),
            "dialogue": s.get("dialogue") or [],
            "characters": s.get("characters") or [],
            "line_count": len(s.get("dialogue") or []),
            "image_prompt": s.get("image_prompt") or "",
            "video_prompt": s.get("video_prompt") or "",
            "is_key_moment": bool(s.get("is_key_moment")),
            "keyframe": str(kf[sid]) if sid in kf else "",
            "clip": str(clips[sid]) if sid in clips else "",
        })
    return out


def build_workspace(slug: str) -> dict[str, Any]:
    """一个项目的**全部界面数据**（一次请求拿全，切项目不再拼多次）。"""
    store.sync_outputs(slug)
    wf = build_workflow(slug)
    if not wf:
        return {}
    detail = store.project_detail(slug) or {}
    script = detail.get("script") or {}
    return {
        "workflow": wf,
        "project": wf.get("project") or {},
        "shots": _shots_payload(slug, detail),
        "script": {
            "title": script.get("title"),
            "logline": script.get("logline"),
            "genre": script.get("genre"),
            "tone": script.get("tone"),
            "characters": script.get("characters") or [],
            "scenes": script.get("scenes") or [],
            "beats": script.get("beats") or [],
            "total_seconds": script.get("total_seconds"),
        } if script else None,
        "outputs": store.project_outputs(
            slug, ("final", "optimized", "clip", "keyframe", "preview")),
        "jobs": jobs.list_jobs(slug, limit=60),
        "job_stats": jobs.stats(slug),
        "optimize": optimize.presets_payload(),
        "ledger": store.stage_summary(),
        "projects": store.list_projects(),
        "stats": store.stats(),
        "counts": wf.get("counts") or {},
    }


def _check_handler(job: dict[str, Any], ctx: jobs.Ctx) -> dict[str, Any]:
    """截断复检：重算截断项并落库（不产出文件，几秒就完）。"""
    slug = job.get("slug") or ""
    ctx.progress(None, "重算剧本 / 分镜 / 关键帧 / 片段…")
    wf = build_workflow(slug)
    if not wf:
        return {"ok": False, "note": f"找不到项目：{slug}"}
    tr = wf.get("truncations") or {}
    errs = int(tr.get("errors") or 0)
    warns = int(tr.get("warnings") or 0)
    return {"ok": True,
            "note": f"复检完成：{errs} 处错误 · {warns} 处提醒",
            "result": {"errors": errs, "warnings": warns,
                       "items": len(tr.get("items") or [])}}


def _validate_job(body: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """把界面来的派发请求校验成规范的任务参数。返回 (spec, error)。"""
    kind = str(body.get("kind") or "run")
    if kind not in jobs.KINDS:
        return {}, f"未知任务种类：{kind}"
    slug = str(body.get("slug") or "")
    if not slug or store.get_project(slug) is None:
        return {}, f"找不到项目：{slug}"
    stage = str(body.get("stage") or "")
    params = body.get("params") or {}
    if not isinstance(params, dict):
        params = {}
    units = body.get("units") or []
    if isinstance(units, str):
        units = [x for x in units.split(",") if x]
    if kind == "run":
        if stage not in repair.STAGES:
            return {}, f"未知阶段：{stage}"
    if kind in ("optimize", "export"):
        src = str(params.get("source") or "")
        if not src or not Path(src).exists():
            return {}, "请先选一支源片（或文件已被删掉）"
    if kind == "recut":
        pass  # 缺片段时由执行器给出明确失败原因
    return {
        "kind": kind, "slug": slug, "stage": stage,
        "units": [str(u) for u in units],
        "params": params,
        "priority": int(body.get("priority") or 1),
        "title": str(body.get("title") or ""),
    }, ""


def _enqueue_spec(spec: dict[str, Any]) -> dict[str, Any]:
    res = jobs.enqueue(spec["kind"], slug=spec["slug"], stage=spec["stage"],
                       units=spec["units"], params=spec["params"],
                       title=spec["title"], priority=spec["priority"])
    return res


def _safe_media_path(raw: str) -> Path | None:
    """把 URL 路径解析成允许访问的绝对路径，防目录穿越。"""
    if not raw:
        return None
    try:
        p = Path(raw).expanduser().resolve()
    except (OSError, RuntimeError):
        return None
    for root in MEDIA_ROOTS:
        try:
            root_r = root.resolve()
        except (OSError, RuntimeError):
            continue
        try:
            p.relative_to(root_r)
        except ValueError:
            continue
        if p.exists() and p.is_file():
            return p
    return None


def _range_of(header: str | None, size: int) -> tuple[int, int, bool]:
    """解析 Range 头，返回 (start, end, partial)。不合法就当整段。"""
    if not header or not header.startswith("bytes="):
        return 0, size - 1, False
    raw = header[len("bytes="):].split(",")[0].strip()
    try:
        if raw.startswith("-"):
            n = int(raw[1:])
            start = max(0, size - n)
            return start, size - 1, True
        if "-" in raw:
            a, b = raw.split("-", 1)
            start = int(a) if a else 0
            end = int(b) if b else size - 1
            start = max(0, min(start, size - 1))
            end = max(start, min(end, size - 1))
            return start, end, True
    except ValueError:
        pass
    return 0, size - 1, False


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "ManjuHub/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        # 安静一点：只记非 200
        try:
            code = args[1] if len(args) > 1 else ""
            if str(code).startswith("2"):
                return
        except Exception:  # noqa: BLE001
            pass
        sys.stderr.write("[manju] " + (fmt % args) + "\n")

    # ---- 基础响应 ----

    def _send(self, code: int, body: bytes,
              ctype: str = "application/json; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, obj: Any, code: int = 200) -> None:
        self._send(code, _json_bytes(obj))

    def _send_file(self, f: Path, ctype: str) -> None:
        """发文件，**支持 Range**（视频拖动进度条 / preload=metadata 都靠它）。"""
        try:
            size = f.stat().st_size
        except OSError:
            self._json({"error": "文件读不到"}, 404)
            return
        start, end, partial = _range_of(self.headers.get("Range"), size)
        length = max(0, end - start + 1)
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "public, max-age=300")
        self.end_headers()
        try:
            with f.open("rb") as fh:
                fh.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = fh.read(min(262144, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _body(self) -> dict[str, Any]:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    # ---- 静态资源（v5 视觉层：css / js / 背景大图） ----
    _MIME = {
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp",
        ".svg": "image/svg+xml", ".ico": "image/x-icon",
    }

    def _serve_static(self, path: str) -> bool:
        """从模块 web/ 目录提供静态文件（/v5-core.css、/assets/* 等）。"""
        web_root = (Path(__file__).resolve().parent / "web").resolve()
        if path in ("/v5-core.css", "/v5-flat.css", "/v5-runtime.js",
                    "/v5-tokens.css", "/v5-themes.css",
                    "/v5-theme.js", "/v5-particles.js", "/v5-icons.js",
                    # ★ 2026-12-05 统一动效层（进度条纹 / 按下涟漪 / 状态脉冲）
                    "/v5-motion.css", "/v5-motion.js",
                    "/v5-motion-boot.js",
                    "/manju-pipeline.js"):
            rel = path.lstrip("/")
        elif path.startswith("/assets/"):
            rel = path.lstrip("/")
        else:
            return False
        full = (web_root / rel).resolve()
        try:
            full.relative_to(web_root)
        except ValueError:
            return False
        if not full.is_file():
            return False
        ctype = self._MIME.get(full.suffix.lower(), "application/octet-stream")
        self._send(200, full.read_bytes(), ctype)
        return True

    # ---- GET ----

    def do_GET(self) -> None:      # noqa: N802
        p = urllib.parse.urlparse(self.path)
        path = p.path
        q = urllib.parse.parse_qs(p.query)

        try:
            if path in ("/", "/index.html"):
                ui = paths.TEMPLATES_DIR / "index.html"
                if not ui.exists():
                    self._json({"error": "UI 模板缺失"}, 500)
                    return
                self._send(200, ui.read_bytes(), "text/html; charset=utf-8")
                return

            if path in ("/v5-core.css", "/v5-flat.css", "/v5-runtime.js",
                        "/v5-tokens.css", "/v5-themes.css",
                        "/v5-theme.js", "/v5-particles.js", "/v5-icons.js",
                        "/v5-motion.css", "/v5-motion.js",
                        "/v5-motion-boot.js",
                        "/manju-pipeline.js") or path.startswith("/assets/"):
                # v5 视觉层静态资源
                if self._serve_static(path):
                    return
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return

            if path == "/favicon.ico":
                # 内联 SVG 图标（避免浏览器控制台的 404 噪音）
                body = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
                        "<rect x='3' y='6' width='26' height='20' rx='3' fill='none' "
                        "stroke='#C8791F' stroke-width='2'/>"
                        "<path d='M3 12h26' stroke='#C8791F' stroke-width='2'/>"
                        "<path d='M10 6v6M22 6v6' stroke='#C8791F' stroke-width='2' "
                        "stroke-linecap='round'/></svg>").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "image/svg+xml")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/health":
                self._json({
                    "ok": True,
                    "app": "manju",
                    "name": "本地漫剧",
                    "uptime_s": int(time.time() - STARTED_AT),
                    "data": store.stats(),
                    "stages": store.stage_summary(),
                    "jobs": jobs.stats(),
                })
                return

            if path == "/api/projects":
                self._json({"projects": store.list_projects()})
                return

            if path == "/api/project":
                slug = q.get("slug", [""])[0]
                detail = store.project_detail(slug)
                if detail is None:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                self._json(detail)
                return

            if path == "/api/outputs":
                kind = q.get("kind", [None])[0]
                limit = int(q.get("limit", ["200"])[0])
                self._json({"outputs": store.list_outputs(kind, limit)})
                return

            if path == "/api/finals":
                self._json({"finals": store.finals()})
                return

            if path == "/api/stages":
                self._json(store.stage_summary())
                return

            if path == "/api/runs":
                limit = int(q.get("limit", ["50"])[0])
                self._json({"runs": store.list_runs(limit)})
                return

            if path == "/api/stats":
                self._json(store.stats())
                return

            if path == "/api/meta":
                self._json(store.module_meta())
                return

            # ---- 档位（时间 × 质量） ----
            if path == "/api/tiers":
                self._json(presets.all_payload())
                return

            # ---- ★★ H3 提示词库（2026-12-06）
            #   视觉风格（Visual DNA）+ 景别词表 + 素材库清单
            #   ★ 用户诉求：「保证整个提示词库的强大，并且能够让我选择不同风格的视频，
            #     并且对照不同的超级素材库」
            if path == "/api/prompt-library":
                from hub.modules.manju.engine.manju import h3_prompts as _hp
                self._json({
                    "styles": _hp.list_styles(),
                    "shot_languages": _hp.list_shot_languages(),
                    "asset_sources": _hp.list_asset_sources(),
                    "base_avoid": list(_hp.BASE_AVOID),
                    "continuity_avoid": list(_hp.CONTINUITY_AVOID),
                    "formats": [
                        {"id": "ref2va", "name": "结构化（传参考图）",
                         "desc": "H3 的 Ref2VA 格式：subject_definitions / detailed_description / "
                                 "overall_soundscape / Avoid —— 官方对比验证过最准"},
                        {"id": "caption", "name": "一句话式（文生视频）",
                         "desc": "触发词开头的 caption 式，适合纯文生视频"},
                        {"id": "timeline", "name": "按秒多镜",
                         "desc": "一个片段里放多个镜头（0–3s / 3–7s / …）"},
                    ],
                    "default_style": "warm_daily",
                })
                return

            # ---- 完整工作流（阶段 + 产出 + 截断 + 档位 + 参考） ----
            if path == "/api/workflow":
                slug = q.get("slug", [""])[0]
                data = build_workflow(slug)
                if not data:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                self._json(data)
                return

            # ---- ★ 流水线可视化（6 阶段状态 + 产物 + 预览） ----
            if path == "/api/pipeline":
                slug = q.get("slug", [""])[0]
                data = build_pipeline(slug)
                if not data:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                self._json(data)
                return

            # ---- ★ 生图联动：风格 LoRA 列表（给关键帧阶段选） ----
            if path == "/api/imagegen/styles":
                d = _imagegen_get("/api/styles")
                self._json(d if d.get("ok") is not False else
                           {"ok": False, "styles": [], "error": d.get("error")})
                return

            # ---- ★ 生图联动：模型 / 引擎档位 ----
            if path == "/api/imagegen/models":
                d = _imagegen_get("/api/models")
                self._json(d if d.get("ok") is not False else
                           {"ok": False, "models": [], "error": d.get("error")})
                return

            # ---- 一个项目的全部界面数据（新 UI 主力接口） ----
            if path == "/api/workspace":
                slug = q.get("slug", [""])[0]
                data = build_workspace(slug)
                if not data:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                self._json(data)
                return

            # ---- 任务队列 ----
            if path == "/api/jobs":
                slug = q.get("slug", [None])[0] or None
                limit = int(q.get("limit", ["80"])[0])
                status = q.get("status", [None])[0] or None
                self._json({
                    "jobs": jobs.list_jobs(slug, limit=limit, status=status),
                    "stats": jobs.stats(slug),
                    "stats_all": jobs.stats(None),
                    "kinds": jobs.KINDS,
                    "status_meta": jobs.STATUS_META,
                })
                return

            if path == "/api/jobs/one":
                jid = int(q.get("id", ["0"])[0])
                job = jobs.get_job(jid)
                if not job:
                    self._json({"error": "任务不存在"}, 404)
                    return
                self._json(job)
                return

            # ---- 视频优化 / 剪辑 / 导出 的参数与预设 ----
            if path == "/api/optimize/presets":
                self._json(optimize.presets_payload())
                return

            # ---- 媒体规格（优化面板的对比表） ----
            if path == "/api/media/info":
                raw = q.get("path", [""])[0]
                f = _safe_media_path(raw)
                if f is None:
                    self._json({"error": "文件不存在或不允许访问"}, 404)
                    return
                self._json(optimize.probe_file(f))
                return

            # ---- 删除前的「会删掉什么」 ----
            if path == "/api/project/counts":
                slug = q.get("slug", [""])[0]
                if store.get_project(slug) is None:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                self._json(store.project_counts(slug))
                return

            # ---- 截断检测（单独跑一次） ----
            if path == "/api/truncations":
                slug = q.get("slug", [""])[0]
                data = build_workflow(slug)
                if not data:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                self._json(data.get("truncations", {}))
                return

            # ---- 参考素材 ----
            if path == "/api/refs":
                slug = q.get("slug", [""])[0]
                row = _project_row(slug)
                if row is None:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                pid = int(row["id"])
                self._json({
                    "items": refs.list_refs(pid),
                    "overview": refs.ref_overview(pid),
                    "kinds": refs.REF_KINDS,
                    "shared_characters": refs.list_shared_characters(),
                })
                return

            # ---- 生图模块的角色库（漫剧复用） ----
            if path == "/api/shared/characters":
                chars = refs.list_shared_characters()
                for c in chars:
                    c["refs"] = refs.list_shared_refs(c["id"])
                self._json({"characters": chars})
                return

            # ---- 修复计划（可续跑哪些） ----
            if path == "/api/repair/plan":
                slug = q.get("slug", [""])[0]
                self._json(repair.repair_plan(slug))
                return

            # ---- 任务记录 ----
            if path == "/api/tasks":
                slug = q.get("slug", [None])[0]
                limit = int(q.get("limit", ["60"])[0])
                self._json({"tasks": repair.list_tasks(slug, limit)})
                return

            if path == "/api/doctor":
                # 阶段检查（原 manju_doctor 的能力）
                result = doctor.check()
                store.log_run("doctor", status="ok" if result["ok"] else "failed",
                              elapsed=(result.get("env") or {}).get("_elapsed"),
                              detail={"checks": result["checks"]})
                self._json(result)
                return

            # 媒体文件（成片/关键帧/参考图）
            if path.startswith("/media/"):
                raw = urllib.parse.unquote(path[len("/media/"):])
                # 两种形态都支持：
                #   /media//Users/x/y.png  → 绝对路径（/Users/x/y.png）
                #   /media/output/x.png   → 相对 MEDIA_ROOT
                # 前缀 "/" 表示绝对路径；否则按 MEDIA_ROOT 逐个拼
                if path[len("/media/"):].startswith("/"):
                    candidates = ["/" + raw.lstrip("/")]
                else:
                    candidates = [str(r / raw) for r in MEDIA_ROOTS]
                f = None
                for c in candidates:
                    f = _safe_media_path(c)
                    if f is not None:
                        break
                if f is None:
                    self._json({"error": "文件不存在或不允许访问"}, 404)
                    return
                ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
                self._send_file(f, ctype)
                return

            self._json({"error": "没有这个接口", "path": path}, 404)
        except Exception as e:      # noqa: BLE001
            traceback.print_exc()
            self._json({"error": str(e)}, 500)

    # ---- POST ----

    def do_POST(self) -> None:     # noqa: N802
        p = urllib.parse.urlparse(self.path)
        path = p.path
        try:
            # ---- 新建项目 ----
            if path == "/api/projects/create":
                body = self._body()
                if not (body.get("theme") or body.get("title")):
                    self._json({"error": "至少要有「主题」或「标题」"}, 400)
                    return
                proj = store.create_project(body)
                auto = bool(body.get("auto_script"))
                out: dict[str, Any] = {"ok": True, "project": proj}
                if auto:
                    out["job"] = jobs.enqueue(
                        "run", slug=proj["slug"], stage="script",
                        params={"aspect": proj.get("aspect") or "vertical"},
                        title="生成剧本")
                self._json(out)
                return

            # ---- ★ 新建项目（界面入口） ----
            # 已在下方 /api/projects/create 实现，这里只做参数预处理：
            # 允许带 characters / conflict（主角设定），
            # 并把 aspect 规整成 vertical / horizontal。
            if path == "/api/project/create":
                body = self._body()
                title = str(body.get("title") or "").strip()
                theme = str(body.get("theme") or "").strip()
                if not (title or theme):
                    self._json({"error": "至少要填「标题」或「主题」"}, 400)
                    return
                body["title"] = title or theme[:24]
                body["theme"] = theme or title
                if body.get("aspect") not in ("vertical", "horizontal"):
                    body["aspect"] = "vertical"
                # 主角设定 → 引擎的 characters 提示词
                chars = str(body.get("characters") or "").strip()
                if chars:
                    body["characters_hint"] = chars
                proj = store.create_project(body)
                out: dict[str, Any] = {"ok": True, "project": proj}
                auto = bool(body.get("auto_script"))
                if auto:
                    out["job"] = jobs.enqueue(
                        "run", slug=proj["slug"], stage="script",
                        params={"aspect": proj.get("aspect") or "vertical",
                                "characters": chars,
                                "conflict": str(body.get("conflict") or ""),
                                "genre": str(body.get("genre") or ""),
                                "tone": str(body.get("tone") or ""),
                                "total_seconds": proj.get("total_seconds") or 60},
                        title="生成剧本")
                self._json(out)
                return

            # ---- ★ 生图联动：用生图模块出关键帧 ----
            # body: {slug, shot_id, prompt, tier, style_id, ref_path, width, height}
            # → 走生图模块的异步 job（POST /api/generate/job），返回 job_id 供轮询。
            if path == "/api/imagegen/generate":
                body = self._body()
                slug = str(body.get("slug") or "")
                prompt = str(body.get("prompt") or "").strip()
                if not prompt:
                    self._json({"error": "提示词不能为空"}, 400)
                    return
                if slug and store.get_project(slug) is None:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                tier = str(body.get("tier") or "swift")
                spec = presets.resolve_tier(tier, "image")
                req: dict[str, Any] = {
                    "mode": "t2i",
                    "prompt": prompt,
                    "negative": str(body.get("negative") or ""),
                    "style_id": str(body.get("style_id") or ""),
                    "steps": int(spec.get("steps") or 8),
                    "cfg": float(spec.get("cfg") or 1.0),
                    "seed": int(body.get("seed") or 0),
                }
                w = int(body.get("width") or 832)
                h = int(body.get("height") or 1200)
                req["width"] = w
                req["height"] = h
                ref = str(body.get("ref_path") or "").strip()
                if ref and Path(ref).exists():
                    req["image_path"] = ref
                    req["use_ref"] = True
                d = _imagegen_post("/api/generate/job", req)
                if not d.get("ok"):
                    self._json({"ok": False,
                                "error": d.get("error") or "生图模块没有响应"},
                               502)
                    return
                self._json({
                    "ok": True,
                    "job_id": d.get("job_id"),
                    "tier": tier,
                    "tier_name": spec.get("name"),
                    "time_label": spec.get("time_label"),
                    "shot_id": str(body.get("shot_id") or ""),
                    "slug": slug,
                })
                return

            # ---- ★ 生图联动：查生图任务状态 ----
            if path == "/api/imagegen/job":
                jid = str((self._body() or {}).get("job_id")
                          or q.get("job_id", [""])[0] or "")
                if not jid:
                    self._json({"error": "缺少 job_id"}, 400)
                    return
                d = _imagegen_get(f"/api/job?id={urllib.parse.quote(jid)}")
                self._json(d)
                return

            # ---- 编辑项目信息（重命名 / 改题材基调时长画幅） ----
            if path == "/api/project/update":
                body = self._body()
                slug = str(body.pop("slug", "") or "")
                if not slug:
                    self._json({"error": "缺少 slug"}, 400)
                    return
                res = store.update_project(slug, body)
                self._json(res, 200 if res.get("ok") else 400)
                return

            # ---- 删除项目（身体里带 delete_files 决定删不删产物） ----
            if path == "/api/project/delete":
                body = self._body()
                slug = str(body.get("slug") or "")
                for j in jobs.list_jobs(slug, limit=200):
                    if j["status"] in ("queued", "running"):
                        jobs.cancel(int(j["id"]))
                res = store.delete_project(
                    slug, delete_files=bool(body.get("delete_files", True)))
                self._json(res, 200 if res.get("ok") else 404)
                return

            # ---- 派发任务（单个或批量） ----
            if path == "/api/jobs/enqueue":
                body = self._body()
                specs = body.get("jobs") if isinstance(body.get("jobs"), list) \
                    else [body]
                results = []
                for raw in specs:
                    if not isinstance(raw, dict):
                        continue
                    spec, err = _validate_job(raw)
                    if err:
                        results.append({"ok": False, "error": err})
                        continue
                    results.append(_enqueue_spec(spec))
                ok = sum(1 for r in results if r.get("ok"))
                self._json({"ok": ok > 0, "queued": ok,
                            "results": results,
                            "job_stats": jobs.stats(
                                str(body.get("slug") or "") or None)})
                return

            if path in ("/api/jobs/cancel", "/api/jobs/retry"):
                body = self._body()
                jid = int(body.get("id") or 0)
                res = (jobs.cancel(jid) if path.endswith("cancel")
                       else jobs.retry(jid))
                self._json(res, 200 if res.get("ok") else 400)
                return

            if path == "/api/jobs/clear":
                body = self._body()
                slug = str(body.get("slug") or "") or None
                n = jobs.clear_finished(slug)
                self._json({"ok": True, "removed": n,
                            "stats": jobs.stats(slug)})
                return

            if path == "/api/jobs/priority":
                body = self._body()
                res = jobs.set_priority(int(body.get("id") or 0),
                                        int(body.get("priority") or 1))
                self._json(res)
                return

            if path == "/api/doctor":
                result = doctor.check()
                store.log_run("doctor", status="ok" if result["ok"] else "failed",
                              elapsed=(result.get("env") or {}).get("_elapsed"),
                              detail={"checks": result["checks"]})
                self._json(result)
                return

            # ---- 修复并重跑（只重跑那一个环节/单元） ----
            if path == "/api/repair/run":
                body = self._body()
                slug = str(body.get("slug") or "")
                stage = str(body.get("stage") or "")
                only = body.get("only") or None
                if isinstance(only, str):
                    only = [x for x in only.split(",") if x] or None
                result = repair.run_stage(
                    slug, stage, only=only,
                    force=bool(body.get("force")),
                    tier=str(body.get("tier") or ""),
                    aspect=str(body.get("aspect") or ""),
                    max_retry=int(body.get("max_retry") or repair.MAX_RETRY),
                )
                self._json(result)
                return

            # ---- 自动修复动作（截断项的可操作处理） ----
            if path == "/api/repair/autofix":
                body = self._body()
                result = repair.auto_fix(
                    str(body.get("slug") or ""),
                    str(body.get("action") or ""),
                    target=str(body.get("target") or ""),
                    arg=body.get("arg"),
                    stage=str(body.get("stage") or ""),
                )
                self._json(result)
                return

            # ---- 参考素材：绑定生图角色库 ----
            if path == "/api/refs/bind":
                body = self._body()
                slug = str(body.get("slug") or "")
                row = _project_row(slug)
                if row is None:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                result = refs.import_from_imagegen(
                    int(row["id"]),
                    str(body.get("character_id") or ""),
                    str(body.get("bind_target") or ""),
                )
                self._json(result)
                return

            # ---- 参考素材：新增/更新/删除 ----
            if path in ("/api/refs/add", "/api/refs/update", "/api/refs/delete"):
                body = self._body()
                slug = str(body.get("slug") or "")
                row = _project_row(slug)
                if row is None:
                    self._json({"error": f"找不到项目：{slug}"}, 404)
                    return
                pid = int(row["id"])
                if path == "/api/refs/add":
                    rid = refs.add_ref(pid, body)
                    self._json({"ok": True, "id": rid,
                                "items": refs.list_refs(pid)})
                    return
                if path == "/api/refs/update":
                    refs.update_ref(int(body.get("id") or 0), **body)
                    self._json({"ok": True, "items": refs.list_refs(pid)})
                    return
                refs.delete_ref(int(body.get("id") or 0))
                self._json({"ok": True, "items": refs.list_refs(pid)})
                return

            # ---- 标记截断已处理 ----
            if path == "/api/truncations/resolve":
                body = self._body()
                row = _project_row(str(body.get("slug") or ""))
                if row is None:
                    self._json({"error": "找不到项目"}, 404)
                    return
                store.resolve_truncation(int(row["id"]),
                                         str(body.get("item_id") or ""))
                self._json({"ok": True})
                return

            self._json({"error": "没有这个接口", "path": path}, 404)
        except Exception as e:      # noqa: BLE001
            traceback.print_exc()
            self._json({"error": str(e)}, 500)


# ---------------------------------------------------------------- main

def _ensure_own_tables() -> None:
    """兜底：确保本模块的表存在（全局迁移失败时用）。"""
    hub = paths.MODULE_DIR.parent.parent
    for name in ("020_manju.sql", "030_manju_workflow.sql", "050_manju_jobs.sql"):
        sql_file = hub / "migrations" / name
        if not sql_file.exists():
            continue
        try:
            db.execute(sql_file.read_text(encoding="utf-8"))
        except Exception as e:      # noqa: BLE001
            print(f"[manju] ⚠️ 建表失败（{name}）：{e}")


def main() -> int:
    ap = argparse.ArgumentParser(description="本地漫剧服务")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--host", default=HOST)
    args = ap.parse_args()

    try:
        db.migrate(verbose=False)
    except Exception as e:      # noqa: BLE001
        print(f"[manju] ⚠️  迁移未全部完成（不影响漫剧）：{e}")
        _ensure_own_tables()
    # 迁移兜底：新库/迁移失败也要有 manju_jobs，否则队列写不进去
    try:
        db.execute(
            "CREATE TABLE IF NOT EXISTS manju_jobs ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " project_id INTEGER, kind TEXT NOT NULL DEFAULT 'run',"
            " stage TEXT, title TEXT, units TEXT, params TEXT,"
            " priority INTEGER NOT NULL DEFAULT 1,"
            " status TEXT NOT NULL DEFAULT 'queued', progress REAL,"
            " progress_text TEXT, note TEXT, result TEXT,"
            " attempts INTEGER NOT NULL DEFAULT 0, elapsed_seconds REAL,"
            " created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),"
            " started_at TEXT, finished_at TEXT)")
    except Exception as e:      # noqa: BLE001
        print(f"[manju] ⚠️  任务队列表建表失败：{e}")

    # 任务队列：注册「截断复检」与「优化 / 剪辑 / 导出」执行器后启动
    jobs.RUNNER.handlers.update({"check": _check_handler, **optimize.HANDLERS})
    jobs.RUNNER.start()

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    # 工作台 supervisor 把日志写进文件，不加 flush 会看不到启动行
    print(f"[manju] 本地漫剧服务已启动 → http://{args.host}:{args.port}", flush=True)
    print(f"[manju] 模块目录 {paths.MODULE_DIR}", flush=True)
    print(f"[manju] 运行数据根 {paths.RUNTIME_ROOT}", flush=True)
    print(f"[manju] 数据在统一库 hub.db（manju_* 表）", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
