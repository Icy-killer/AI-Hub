#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地漫剧模块 · 历史数据入库。

把原项目（`~/.manju/projects`、`~/.manju/output`）里的项目、剧本、分镜、
资产、产出登记进工作台统一库 `data/hub.db` 的 `manju_*` 表。

**产物文件本身不搬**（300M+ 的视频），库里只存绝对路径。

用法：
    ~/AI-Hub/.venv/bin/python hub/modules/manju/scripts/import_legacy.py
    ~/AI-Hub/.venv/bin/python hub/modules/manju/scripts/import_legacy.py --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# 让 `import hub.db` 可用
# scripts/import_legacy.py -> scripts -> manju -> modules -> hub -> AI-Hub
_HUB_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
if str(_HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(_HUB_ROOT))

from hub import db  # noqa: E402

MODULE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(MODULE_DIR / "engine"))

from manju import config  # noqa: E402

# 阶段台账：**如实**记录「实现了没有」「有没有实测证据」。
# 这是本次迁移的核心诉求 —— 半成品如实标出，不硬凑。
STAGE_LEDGER: list[dict[str, Any]] = [
    {
        "step": "script", "name": "生成剧本", "implemented": 1, "verified": 1,
        "engine_entry": "manju.cli script",
        "evidence": "主题→15 节拍/60s/3 人物，实测 66 秒（docs/09）",
        "known_gaps": "剧本/分镜生成走工作台统一模型层；旧引擎直连 LM Studio 仍作兜底",
        "sort_order": 1,
    },
    {
        "step": "storyboard", "name": "生成分镜表", "implemented": 1, "verified": 1,
        "engine_entry": "manju.cli storyboard",
        "evidence": "15 镜/60.0s，校验器 0 错，实测 116 秒（docs/09）",
        "known_gaps": "无",
        "sort_order": 2,
    },
    {
        "step": "validate", "name": "分镜校验", "implemented": 1, "verified": 1,
        "engine_entry": "manju.validate",
        "evidence": "断链/未知 ID/台词超时/视频提示词重述画面 全部能拦（docs/09）",
        "known_gaps": "无",
        "sort_order": 3,
    },
    {
        "step": "assets", "name": "生成资产层", "implemented": 1, "verified": 1,
        "engine_entry": "manju.cli assets",
        "evidence": "风格圣经+人物锚点+服装锁+场景锁+道具锁，实测 107 秒（docs/09）",
        "known_gaps": "跨镜脸不是同一个人（IP-Adapter 权重缺 1–2GB，docs/09 五）",
        "sort_order": 4,
    },
    {
        "step": "keyframes", "name": "关键帧出图", "implemented": 1, "verified": 1,
        "engine_entry": "manju.cli keyframes",
        "evidence": "FLUX.1-dev，832×1200 竖屏，约 5 分钟/张（docs/09）",
        "known_gaps": "FLUX.1-dev 非商用，上红果前必须换 Apache-2.0 的 Z-Image",
        "sort_order": 5,
    },
    {
        "step": "video", "name": "视频生成", "implemented": 1, "verified": 1,
        "engine_entry": "manju.cli video",
        "evidence": "Wan2.2 TI2V-5B + Turbo LoRA，480×832/49帧，约 4 分钟/镜（docs/09）",
        "known_gaps": "单镜 4–5 分钟；MLX 权重未下完，切引擎可压到 1/6",
        "sort_order": 6,
    },
    {
        "step": "continuity", "name": "无缝衔接机制", "implemented": 1, "verified": 1,
        "engine_entry": "manju.video / manju.workflows",
        "evidence": "剪辑点/连续镜按镜头判定；连续镜实测 PSNR 30–35 dB（docs/09）",
        "known_gaps": "无",
        "sort_order": 7,
    },
    {
        "step": "assemble", "name": "成片装配", "implemented": 1, "verified": 1,
        "engine_entry": "manju.cli assemble",
        "evidence": "480×832 → 1080×1920，字幕时间轴正确，浏览器可直接播（docs/09）",
        "known_gaps": "无配音 —— 成片是默片，未接 TTS",
        "sort_order": 8,
    },
    {
        "step": "audio", "name": "配音 / 音轨", "implemented": 0, "verified": 0,
        "engine_entry": "（未实现）",
        "evidence": "无",
        "known_gaps": "docs/09 五：建议接 GPT-SoVITS（MIT）本地 TTS；"
                     "06_audio 目录已建但从未产出内容",
        "sort_order": 9,
    },
    {
        "step": "mlx_engine", "name": "MLX 视频引擎（加速）", "implemented": 0, "verified": 0,
        "engine_entry": "manju.videogen_mlx（适配层已写，未接完）",
        "evidence": "无",
        "known_gaps": "27G 权重未下完（ltx-2.3-mlx-q4 ≈27G / Wan2.2-mlx-q8 19.6G，"
                     "已下 8.0G）；模型下完才能跑",
        "sort_order": 10,
    },
    {
        "step": "dsh_plugin", "name": "DSH 插件（manju_* 工具）", "implemented": 1, "verified": 1,
        "engine_entry": "hub/modules/manju/plugin/index.js",
        "evidence": "application: applied，8 个 manju_* 工具 + 7 个 skill 生效（docs/09）",
        "known_gaps": "插件代码已迁入工作台，profile 的 link 仍指向原路径，需重装",
        "sort_order": 11,
    },
    {
        "step": "probe", "name": "能力探测（probe）", "implemented": 1, "verified": 1,
        "engine_entry": "manju.cli probe",
        "evidence": "capability.json 已产出（docs/capability.json）",
        "known_gaps": "完整探测矩阵要跑 6 格视频生成，耗时长",
        "sort_order": 12,
    },
]

# ---------------------------------------------------------------- 计数助手

_SUFFIX_BY_KIND = {
    "keyframe": (".png", ".jpg", ".jpeg"),
    "clip": (".mp4",),
    "final": (".mp4", ".srt"),
    "audio": (".wav", ".mp3", ".m4a", ".aac"),
}

_P_SUBDIR_KIND = (
    ("04_keyframes", "keyframe"),
    ("05_clips", "clip"),
    ("07_assembly", "final"),
    ("06_audio", "audio"),
)


def _normalize_aspect(raw: Any) -> str:
    """画幅归一：只认 vertical / horizontal。其余写法按宽高比推断。"""
    s = str(raw or "").strip().lower()
    if s in ("vertical", "portrait", "竖屏"):
        return "vertical"
    if s in ("horizontal", "landscape", "横屏"):
        return "horizontal"
    if "/" in s:
        try:
            w, _, h = s.partition("/")
            if float(w) < float(h):
                return "vertical"
            return "horizontal"
        except ValueError:
            pass
    return "vertical"


def _count_project_outputs(pdir: Path) -> int:
    """项目目录下将被登记为产出的文件数。"""
    n = 0
    for sub, kind in _P_SUBDIR_KIND:
        d = pdir / sub
        if not d.exists():
            continue
        for f in d.iterdir():
            if f.is_file() and f.suffix.lower() in _SUFFIX_BY_KIND[kind]:
                n += 1
    return n


def _count_assets(pdir: Path) -> int:
    """项目目录下会被登记为资产的条目数。"""
    n = 0
    assets_dir = pdir / "03_assets"
    if not assets_dir.exists():
        return 0
    for json_file in assets_dir.rglob("*.json"):
        data = _read_json(json_file)
        if not isinstance(data, dict):
            continue
        for items in data.values():
            n += len(items) if isinstance(items, list) else 1
    refs = assets_dir / "references"
    if refs.exists():
        n += sum(1 for f in refs.iterdir() if f.is_file())
    return n


# ---------------------------------------------------------------- 工具

def _read_json(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _dump(obj: Any) -> str | None:
    if obj is None:
        return None
    return json.dumps(obj, ensure_ascii=False)


def _size(p: Path) -> int:
    try:
        return p.stat().st_size
    except OSError:
        return 0


def _video_meta(p: Path) -> dict[str, Any]:
    """用引擎自带的 ffprobe 读时长/分辨率（引擎不带 ffprobe 时返回空）。"""
    probe = config.ENGINE_DIR / "bin" / "ffprobe"
    if not probe.exists():
        return {}
    import subprocess
    try:
        out = subprocess.run(
            [str(probe), "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", str(p)],
            capture_output=True, text=True, timeout=30).stdout
        data = json.loads(out)
    except Exception:  # noqa: BLE001
        return {}
    dur = 0.0
    w = h = 0
    for st in data.get("streams", []):
        if st.get("codec_type") == "video":
            w = int(st.get("width") or 0)
            h = int(st.get("height") or 0)
            dur = float(st.get("duration") or 0)
            break
    if not dur:
        try:
            dur = float(data.get("format", {}).get("duration") or 0)
        except (TypeError, ValueError):
            dur = 0.0
    return {"duration": round(dur, 2), "width": w, "height": h}


# ---------------------------------------------------------------- 导入

def import_projects(dry_run: bool = False) -> dict[str, int]:
    """扫描 `projects/` 下的每个项目，登记入库。"""
    stats = {"projects": 0, "scripts": 0, "shots": 0, "assets": 0, "outputs": 0, "runs": 0}
    proj_root = config.DIRS["projects"]
    if not proj_root.exists():
        return stats

    for pdir in sorted(p for p in proj_root.iterdir() if p.is_dir()):
        slug = pdir.name
        script_file = pdir / "01_script" / "script.json"
        sb_file = pdir / "02_storyboard" / "storyboard.json"
        script = _read_json(script_file) if script_file.exists() else None
        sb = _read_json(sb_file) if sb_file.exists() else None

        # 阶段完成情况
        progress = {
            "script": script is not None,
            "storyboard": sb is not None,
            "assets": (pdir / "03_assets").exists() and any(
                (pdir / "03_assets").rglob("*.json")),
            "keyframes": any((pdir / "04_keyframes").glob("*.png")) if (
                pdir / "04_keyframes").exists() else False,
            "video": any((pdir / "05_clips").glob("*.mp4")) if (
                pdir / "05_clips").exists() else False,
            "audio": any((pdir / "06_audio").glob("*")) if (
                pdir / "06_audio").exists() else False,
            "assemble": any((pdir / "07_assembly").glob("*.mp4")) if (
                pdir / "07_assembly").exists() else False,
        }
        # 当前阶段 = 第一个没做完的；全做完 = done
        order = ["script", "storyboard", "assets", "keyframes", "video", "assemble"]
        stage = "done"
        for s in order:
            if not progress.get(s):
                stage = s
                break

        title = ""
        theme = ""
        genre = None
        tone = None
        total_seconds = None
        aspect = "vertical"
        if isinstance(sb, dict):
            title = str(sb.get("title") or "") or title
            aspect = _normalize_aspect(sb.get("aspect"))
            try:
                total_seconds = float(sb.get("total_seconds") or 0) or None
            except (TypeError, ValueError):
                total_seconds = None
        if isinstance(script, dict):
            title = title or str(script.get("title") or "")
            theme = str(script.get("theme") or script.get("logline") or "")
            genre = script.get("genre")
            tone = script.get("tone")
            try:
                total_seconds = total_seconds or float(
                    script.get("total_seconds") or 0) or None
            except (TypeError, ValueError):
                pass

        if not title:
            title = slug
        if not theme:
            theme = title

        if dry_run:
            stats["projects"] += 1
            stats["scripts"] += 1 if script else 0
            stats["shots"] += len((sb or {}).get("shots", []) or [])
            stats["assets"] += _count_assets(pdir)
            stats["outputs"] += _count_project_outputs(pdir)
            continue

        pid = db.execute(
            """INSERT INTO manju_projects
                 (slug, title, theme, genre, tone, aspect, total_seconds,
                  status, stage, progress, source_root, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,'active',?,?,?,datetime('now','localtime'),
                       datetime('now','localtime'))
               ON CONFLICT(slug) DO UPDATE SET
                 title=excluded.title, theme=excluded.theme, genre=excluded.genre,
                 tone=excluded.tone, aspect=excluded.aspect,
                 total_seconds=excluded.total_seconds, stage=excluded.stage,
                 progress=excluded.progress, source_root=excluded.source_root,
                 updated_at=datetime('now','localtime')""",
            (slug, title, theme, genre, tone, aspect, total_seconds, stage,
             _dump(progress), str(pdir)))
        row = db.query_one("SELECT id FROM manju_projects WHERE slug=?", (slug,))
        proj_id = int(row["id"])
        stats["projects"] += 1

        # ---- 剧本 ----
        if script is not None:
            db.execute(
                """INSERT INTO manju_scripts
                     (project_id, title, logline, genre, tone, total_seconds,
                      characters, scenes, props, beats, raw, source_path,
                      created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,
                           datetime('now','localtime'),datetime('now','localtime'))
                   ON CONFLICT(project_id) DO UPDATE SET
                     title=excluded.title, logline=excluded.logline,
                     genre=excluded.genre, tone=excluded.tone,
                     total_seconds=excluded.total_seconds,
                     characters=excluded.characters, scenes=excluded.scenes,
                     props=excluded.props, beats=excluded.beats,
                     raw=excluded.raw, source_path=excluded.source_path,
                     updated_at=datetime('now','localtime')""",
                (proj_id,
                 str(script.get("title") or title),
                 script.get("logline"),
                 script.get("genre"), script.get("tone"),
                 script.get("total_seconds"),
                 _dump(script.get("characters")), _dump(script.get("scenes")),
                 _dump(script.get("props")), _dump(script.get("beats")),
                 _dump(script), str(script_file)))
            stats["scripts"] += 1

        # ---- 分镜 ----
        if isinstance(sb, dict) and sb.get("shots"):
            db.execute("DELETE FROM manju_storyboards WHERE project_id=?", (proj_id,))
            style_guide = sb.get("style_guide")
            rows = []
            for i, shot in enumerate(sb["shots"]):
                if not isinstance(shot, dict):
                    continue
                rows.append((
                    proj_id, i, str(shot.get("id") or f"S{i+1:02d}"),
                    shot.get("duration_seconds"), shot.get("shot_size"),
                    shot.get("camera_angle"), shot.get("camera_move"),
                    shot.get("action"), _dump(shot.get("dialogue")),
                    _dump(shot.get("characters")), shot.get("scene_id"),
                    shot.get("costume_lock"), _dump(shot.get("props")),
                    shot.get("image_prompt"), shot.get("video_prompt"),
                    shot.get("negative_prompt"), shot.get("continuity_from"),
                    shot.get("continuity_mode"),
                    1 if shot.get("is_key_moment") else 0,
                    _dump(style_guide), str(sb_file),
                ))
            db.execute_many(
                """INSERT INTO manju_storyboards
                     (project_id, shot_index, shot_id, duration_seconds, shot_size,
                      camera_angle, camera_move, action, dialogue, characters,
                      scene_id, costume_lock, props, image_prompt, video_prompt,
                      negative_prompt, continuity_from, continuity_mode,
                      is_key_moment, style_guide, source_path)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
            stats["shots"] += len(rows)

        # ---- 资产 ----
        assets_dir = pdir / "03_assets"
        asset_rows: list[tuple] = []
        if assets_dir.exists():
            for json_file in assets_dir.rglob("*.json"):
                data = _read_json(json_file)
                if not isinstance(data, dict):
                    continue
                kind_map = {
                    "characters": "character", "costumes": "costume",
                    "scenes": "scene", "props": "prop",
                }
                kind = kind_map.get(json_file.parent.name, "style")
                for key, items in data.items():
                    seq = items if isinstance(items, list) else [items]
                    for it in seq:
                        if not isinstance(it, dict):
                            continue
                        asset_rows.append((
                            proj_id, kind, str(it.get("id") or key),
                            it.get("name"), it.get("role"),
                            it.get("appearance") or it.get("description")
                            or it.get("location"),
                            it.get("continuity_lock") or it.get("scene_lock")
                            or it.get("prop_lock"),
                            it.get("voice_tone"), str(json_file),
                            _dump({k: v for k, v in it.items()
                                   if k not in ("id", "name", "role", "appearance",
                                                "description", "location",
                                                "continuity_lock", "scene_lock",
                                                "prop_lock", "voice_tone")}),
                        ))
            # 参考图目录
            refs = assets_dir / "references"
            if refs.exists():
                for f in sorted(refs.iterdir()):
                    if f.is_file():
                        asset_rows.append((
                            proj_id, "reference", None, f.name, None, None, None,
                            None, str(f), _dump({"size": _size(f)}),
                        ))
        if asset_rows:
            db.execute("DELETE FROM manju_assets WHERE project_id=?", (proj_id,))
            db.execute_many(
                """INSERT OR IGNORE INTO manju_assets
                     (project_id, kind, asset_id, name, role, description, lock,
                      voice_tone, file_path, meta)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""", asset_rows)
            stats["assets"] += len(asset_rows)

        # ---- 产出（关键帧 / 片段 / 装配件）----
        out_rows: list[tuple] = []
        for sub, kind in _P_SUBDIR_KIND:
            d = pdir / sub
            if not d.exists():
                continue
            for f in sorted(d.iterdir()):
                if not f.is_file():
                    continue
                if f.suffix.lower() not in _SUFFIX_BY_KIND[kind]:
                    continue
                suf = f.suffix.lower()
                # 字幕单独归类，不算成片
                real_kind = "subtitle" if suf == ".srt" else kind
                meta = _video_meta(f) if suf == ".mp4" else {}
                shot_id = f.stem if kind in ("keyframe", "clip") else None
                out_rows.append((
                    proj_id, real_kind, "vertical", shot_id, str(f),
                    meta.get("duration"), _size(f),
                    meta.get("width"), meta.get("height"),
                    _dump(meta) if meta else None,
                ))
        if out_rows:
            db.execute("DELETE FROM manju_outputs WHERE project_id=? AND kind IN "
                       "('keyframe','clip','final','audio','subtitle')", (proj_id,))
            db.execute_many(
                """INSERT INTO manju_outputs
                     (project_id, kind, aspect, shot_id, path, duration_seconds,
                      size_bytes, width, height, meta)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(path) DO UPDATE SET
                     project_id=excluded.project_id, kind=excluded.kind,
                     aspect=excluded.aspect, shot_id=excluded.shot_id,
                     duration_seconds=excluded.duration_seconds,
                     size_bytes=excluded.size_bytes, width=excluded.width,
                     height=excluded.height, meta=excluded.meta""", out_rows)
            stats["outputs"] += len(out_rows)

    return stats


def import_finals(dry_run: bool = False) -> dict[str, int]:
    """把 `output/` 下的成片登记入库（可能不属于任何已登记项目）。"""
    stats = {"outputs": 0}
    out_root = config.DIRS["output"]
    if not out_root.exists():
        return stats

    for aspect_dir in sorted(out_root.iterdir()):
        if not aspect_dir.is_dir():
            continue
        aspect = "vertical" if aspect_dir.name == "vertical" else (
            "horizontal" if aspect_dir.name == "horizontal" else "preview")
        for f in sorted(aspect_dir.iterdir()):
            if not f.is_file():
                continue
            kind = {
                ".mp4": "final" if aspect != "preview" else "preview",
                ".jpg": "preview", ".jpeg": "preview",
                ".png": "preview", ".gif": "preview", ".webm": "preview",
                ".srt": "subtitle",
            }.get(f.suffix.lower())
            if kind is None:
                continue
            if dry_run:
                stats["outputs"] += 1
                continue

            # 归属项目：文件名去掉后缀后匹配 slug
            stem = f.stem
            for suf in ("_vertical", "_horizontal", "_rebuild", "_merged", "_sub"):
                if stem.endswith(suf):
                    stem = stem[: -len(suf)]
                    break
            row = db.query_one("SELECT id FROM manju_projects WHERE slug=?", (stem,))
            proj_id = int(row["id"]) if row else None
            meta = _video_meta(f) if f.suffix.lower() == ".mp4" else {}
            db.execute(
                """INSERT INTO manju_outputs
                     (project_id, kind, aspect, path, duration_seconds, size_bytes,
                      width, height, meta)
                   VALUES (?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(path) DO UPDATE SET
                     project_id=excluded.project_id, kind=excluded.kind,
                     aspect=excluded.aspect,
                     duration_seconds=excluded.duration_seconds,
                     size_bytes=excluded.size_bytes, width=excluded.width,
                     height=excluded.height, meta=excluded.meta""",
                (proj_id, kind, aspect, str(f), meta.get("duration"), _size(f),
                 meta.get("width"), meta.get("height"),
                 _dump(meta) if meta else None))
            stats["outputs"] += 1
    return stats


def import_stage_ledger(dry_run: bool = False) -> int:
    """写入阶段能力台账 —— 已完成/未完成如实记录。"""
    if dry_run:
        return len(STAGE_LEDGER)
    for s in STAGE_LEDGER:
        db.execute(
            """INSERT INTO manju_stage_status
                 (step, name, implemented, verified, engine_entry, evidence,
                  known_gaps, sort_order)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(step) DO UPDATE SET
                 name=excluded.name, implemented=excluded.implemented,
                 verified=excluded.verified, engine_entry=excluded.engine_entry,
                 evidence=excluded.evidence, known_gaps=excluded.known_gaps,
                 sort_order=excluded.sort_order""",
            (s["step"], s["name"], s["implemented"], s["verified"],
             s["engine_entry"], s["evidence"], s["known_gaps"], s["sort_order"]))
    return len(STAGE_LEDGER)


def import_meta(dry_run: bool = False) -> int:
    """写入模块自述（路径与外部依赖）。"""
    info = config.hub_info()
    if dry_run:
        return len(info)
    for k, v in info.items():
        db.execute(
            """INSERT INTO manju_meta (key, value, updated_at)
               VALUES (?,?,datetime('now','localtime'))
               ON CONFLICT(key) DO UPDATE SET
                 value=excluded.value, updated_at=datetime('now','localtime')""",
            (str(k), json.dumps(v, ensure_ascii=False)))
    return len(info)


def main() -> int:
    ap = argparse.ArgumentParser(description="本地漫剧历史数据入库")
    ap.add_argument("--dry-run", action="store_true", help="只统计不写库")
    args = ap.parse_args()

    # 只保证**本模块**的表在。其它模块的迁移失败不应挡住漫剧入库
    # （迁移目录是共享的，别的模块脚本坏了与漫剧无关）。
    _ensure_manju_schema()

    p = import_projects(args.dry_run)
    f = import_finals(args.dry_run)
    n_stage = import_stage_ledger(args.dry_run)
    n_meta = import_meta(args.dry_run)

    print("=== 本地漫剧数据导入 ===")
    print(f"项目      : {p['projects']}")
    print(f"剧本      : {p['scripts']}")
    print(f"分镜镜头  : {p['shots']}")
    print(f"资产      : {p['assets']}")
    print(f"产出(项目): {p['outputs']}")
    print(f"产出(成片): {f['outputs']}")
    print(f"阶段台账  : {n_stage}")
    print(f"模块元信息: {n_meta}")
    return 0


def _ensure_manju_schema() -> None:
    """确保 manju_* 表存在。已迁移过则什么都不做。"""
    if not db.table_exists("manju_projects"):
        mig = _HUB_ROOT / "hub" / "migrations" / "020_manju.sql"
        if not mig.exists():
            raise RuntimeError(f"找不到迁移脚本：{mig}")
        body = mig.read_text(encoding="utf-8")
        conn = db.get_conn()
        try:
            conn.executescript(body)
            conn.commit()
        finally:
            conn.close()

    # 产出路径唯一（导入脚本要能重复跑）。老库上迁移已应用过，补建索引。
    conn = db.get_conn()
    try:
        dupes = conn.execute(
            "SELECT path FROM manju_outputs GROUP BY path HAVING COUNT(*)>1"
        ).fetchall()
        if dupes:
            conn.execute(
                "DELETE FROM manju_outputs WHERE id NOT IN "
                "(SELECT MIN(id) FROM manju_outputs GROUP BY path)")
            conn.commit()
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_manju_outputs_path "
            "ON manju_outputs (path)")
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
