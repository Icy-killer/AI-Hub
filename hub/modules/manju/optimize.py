#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""贾虎 AI 工作台 · 本地漫剧 · **视频优化 / 剪辑重拼 / 平台导出**。

用户原话：「视频优化也没有，差得远」「无法做剪辑任务下放」。

## 三件事

1. ``optimize`` —— 单支成片的**后期处理**：
   分辨率 / 帧率 / 编码器 / 码率，亮度 / 对比度 / 饱和度 / 锐化，音频保留 / 标准化 / 静音。

2. ``recut`` —— **剪辑重拼**：按分镜把一段段镜头重新接起来，
   可选转场（切 / 闪黑 / 叠化 / 左滑 / 上滑 / 圆形展开）、逐镜掐头去尾、
   变速调节奏、限制总时长。这是「剪辑任务下放」真正派下去的东西。

3. ``export`` —— 按平台预设导出：本地存档 / B 站 1080p / 抖音竖屏 / 视频号 / 小红书。

**音频如实说明**：配音 / 音轨阶段还没实现，所以这里只能「保留原音、音量标准化、
静音、补一条静音轨」，不假装能配音。

所有耗时操作都通过 ``-progress pipe:1`` 上报真实百分比，任务队列里能看到进度。
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from . import jobs, paths, store

from manju import media as mmedia  # noqa: E402 - engine 已在 paths 里进 sys.path

# ---------------------------------------------------------------- 预设

#: 分辨率档（竖屏 / 横屏各自一套，宁可明确也不猜）
RESOLUTIONS = [
    {"id": "keep", "name": "保持原分辨率", "vertical": [0, 0], "horizontal": [0, 0]},
    {"id": "1080p", "name": "1080P（长边 1920）", "vertical": [1080, 1920],
     "horizontal": [1920, 1080]},
    {"id": "720p", "name": "720P（长边 1280）", "vertical": [720, 1280],
     "horizontal": [1280, 720]},
    {"id": "540p", "name": "540P（草稿，出得快）", "vertical": [540, 960],
     "horizontal": [960, 540]},
    {"id": "square", "name": "1:1 方屏", "vertical": [1080, 1080],
     "horizontal": [1080, 1080]},
]

FPS_OPTIONS = [{"id": "keep", "name": "保持原帧率"}, {"id": "24", "name": "24 fps"},
               {"id": "25", "name": "25 fps"}, {"id": "30", "name": "30 fps"},
               {"id": "50", "name": "50 fps"}, {"id": "60", "name": "60 fps"}]

CODECS = [{"id": "h264", "name": "H.264（兼容最好）"},
          {"id": "h265", "name": "H.265（同画质更小）"}]

#: 转场
TRANSITIONS = [
    {"id": "none", "name": "硬切", "desc": "不加转场，节奏最紧"},
    {"id": "fade", "name": "闪黑", "desc": "每镜首尾淡入淡出黑场"},
    {"id": "dissolve", "name": "叠化", "desc": "两镜交叉溶解"},
    {"id": "wipeleft", "name": "左滑擦除", "desc": "像翻页一样左推"},
    {"id": "slideup", "name": "上推", "desc": "下一镜从下往上推入"},
    {"id": "circleopen", "name": "圆形展开", "desc": "圆形从中心展开"},
]

#: 平台导出预设（竖屏/横屏各自的尺寸；0 = 保持原样）
EXPORT_PRESETS = [
    {
        "id": "archive", "name": "本地存档", "badge": "无损优先",
        "desc": "原分辨率 · H.264 CRF 18 · 音频直通，留作母版",
        "vertical": [0, 0], "horizontal": [0, 0], "fps": "keep",
        "codec": "h264", "crf": 18, "audio": "keep", "maxrate": "",
    },
    {
        "id": "bilibili", "name": "B站 1080p", "badge": "投稿推荐",
        "desc": "1080P · 30fps · CRF 20 · 码率上限 6M · faststart",
        "vertical": [1080, 1920], "horizontal": [1920, 1080], "fps": "30",
        "codec": "h264", "crf": 20, "audio": "normalize", "maxrate": "6M",
    },
    {
        "id": "douyin", "name": "抖音竖屏", "badge": "竖屏",
        "desc": "1080×1920 · 30fps · CRF 23 · 码率上限 8M",
        "vertical": [1080, 1920], "horizontal": [1920, 1080], "fps": "30",
        "codec": "h264", "crf": 23, "audio": "normalize", "maxrate": "8M",
    },
    {
        "id": "shipinhao", "name": "视频号", "badge": "微信",
        "desc": "1080P · 30fps · CRF 22 · 音频标准化",
        "vertical": [1080, 1920], "horizontal": [1920, 1080], "fps": "30",
        "codec": "h264", "crf": 22, "audio": "normalize", "maxrate": "6M",
    },
    {
        "id": "xiaohongshu", "name": "小红书", "badge": "手机端",
        "desc": "1080×1920 · 30fps · CRF 23 · 体积均衡",
        "vertical": [1080, 1920], "horizontal": [1080, 1080], "fps": "30",
        "codec": "h264", "crf": 23, "audio": "normalize", "maxrate": "5M",
    },
]

#: 音频处理
AUDIO_MODES = [
    {"id": "keep", "name": "保留原音", "desc": "直通，不重编码"},
    {"id": "normalize", "name": "音量标准化", "desc": "loudnorm，平台响度 -16 LUFS"},
    {"id": "dialog", "name": "混入配音", "desc": "把 06_audio/dialog.wav 混进成片（配音阶段产出）"},
    {"id": "mute", "name": "静音", "desc": "去掉音轨（纯画面）"},
    {"id": "silent", "name": "补静音轨", "desc": "给没有音轨的片段补一条静音（配音就位前占位）"},
]

#: 配音 / 音轨阶段（2026-11-30 已实现：本机 macOS `say` 逐句合成 + 字幕对位）
AUDIO_UNIMPLEMENTED = {
    "implemented": True,
    "name": "配音 / 音轨",
    "note": "用本机 macOS `say` 给每个角色分音色，逐句合成并按字幕时间轴对位，"
            "产出 06_audio/dialog.wav；成片装配时会自动混进去。"
            "可用音色以实测为准（Tingting / Sinji / Meijia）。",
    "engine": "macos-say",
    "voices": ["Tingting", "Sinji", "Meijia"],
}


def presets_payload() -> dict[str, Any]:
    """界面渲染参数面板用。"""
    return {
        "resolutions": RESOLUTIONS,
        "fps": FPS_OPTIONS,
        "codecs": CODECS,
        "transitions": TRANSITIONS,
        "audio_modes": AUDIO_MODES,
        "export_presets": EXPORT_PRESETS,
        "audio_unimplemented": AUDIO_UNIMPLEMENTED,
        "limits": {
            "brightness": [-0.3, 0.3, 0.01],
            "contrast": [0.7, 1.5, 0.01],
            "saturation": [0.5, 1.8, 0.01],
            "sharpen": [0.0, 1.5, 0.05],
            "speed": [0.5, 2.0, 0.05],
        },
    }


# ---------------------------------------------------------------- 探测

def probe_file(path: str | Path) -> dict[str, Any]:
    """取一个媒体文件的规格（拿不到就给空，不抛）。"""
    p = Path(str(path))
    if not p.exists():
        return {"exists": False, "path": str(p)}
    out: dict[str, Any] = {"exists": True, "path": str(p),
                           "name": p.name,
                           "size_mb": round(p.stat().st_size / 1048576, 2)}
    try:
        info = mmedia.video_info(p)
        out.update({k: info.get(k) for k in
                    ("width", "height", "fps", "duration", "has_audio")})
        raw = mmedia.probe(p)
        fmt = raw.get("format") or {}
        out["bitrate_mbps"] = round(float(fmt.get("bit_rate") or 0) / 1e6, 2)
        v = next((s for s in raw.get("streams", [])
                  if s.get("codec_type") == "video"), {})
        out["vcodec"] = v.get("codec_name") or ""
        out["pix_fmt"] = v.get("pix_fmt") or ""
        a = next((s for s in raw.get("streams", [])
                  if s.get("codec_type") == "audio"), None)
        out["acodec"] = (a or {}).get("codec_name") or ""
    except Exception as e:  # noqa: BLE001
        out["error"] = str(e)[:300]
    return out


# ---------------------------------------------------------------- ffmpeg 执行

def _run_ffmpeg(args: list[str], total_seconds: float, ctx: jobs.Ctx,
                label: str = "") -> dict[str, Any]:
    """跑 ffmpeg，按 ``-progress pipe:1`` 上报真实百分比。"""
    cmd = [mmedia.FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
           "-progress", "pipe:1", "-nostats", *args]
    t0 = time.time()
    # stderr 落临时文件：既不会写满管道死锁，失败时还能把尾巴给人看
    err_path = paths.OUTPUT_DIR / ".last_ffmpeg.log"
    try:
        err_path.parent.mkdir(parents=True, exist_ok=True)
        err_f = err_path.open("w", encoding="utf-8", errors="replace")
    except OSError:
        err_f = None
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                                stderr=err_f if err_f else subprocess.PIPE,
                                text=True, bufsize=1)
    except OSError as e:
        if err_f:
            err_f.close()
        return {"ok": False, "error": f"无法启动 ffmpeg：{e}"}
    ctx.register_proc(proc)
    last_pct = 0.0
    try:
        for line in (proc.stdout or []):
            if ctx.cancelled:
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
                break
            line = line.strip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k in ("out_time_us", "out_time_ms") and total_seconds > 0:
                try:
                    secs = float(v) / 1e6
                except ValueError:
                    continue
                pct = max(0.0, min(0.995, secs / total_seconds))
                if pct - last_pct >= 0.01:
                    last_pct = pct
                    ctx.progress(pct, f"{label}{int(pct * 100)}% · 已用 {int(time.time() - t0)}s")
    finally:
        try:
            proc.wait(timeout=1200)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
        err = ""
        if err_f:
            try:
                err_f.close()
                err = err_path.read_text(encoding="utf-8", errors="replace")[-2000:]
            except OSError:
                err = ""
        try:
            proc.stdout.close()  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001
            pass

    if ctx.cancelled:
        return {"ok": False, "cancelled": True, "error": "已取消"}
    if proc.returncode != 0:
        return {"ok": False, "error": (err or f"ffmpeg 退出码 {proc.returncode}")[-1500:]}
    ctx.progress(1.0, f"{label}完成")
    return {"ok": True, "elapsed": round(time.time() - t0, 1)}


def _vf_resolution(opts: dict[str, Any], info: dict[str, Any]) -> list[str]:
    filters: list[str] = []
    w = int(opts.get("width") or 0)
    h = int(opts.get("height") or 0)
    if w > 0 and h > 0:
        filters.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease")
        filters.append(f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black")
    fps = str(opts.get("fps") or "keep")
    if fps not in ("", "keep"):
        filters.append(f"fps={fps}")
    return filters


def _vf_color(opts: dict[str, Any]) -> list[str]:
    out: list[str] = []
    b = float(opts.get("brightness") or 0)
    c = float(opts.get("contrast") or 1)
    s = float(opts.get("saturation") or 1)
    if abs(b) > 1e-6 or abs(c - 1) > 1e-6 or abs(s - 1) > 1e-6:
        out.append(f"eq=brightness={b:.3f}:contrast={c:.3f}:saturation={s:.3f}")
    sharp = float(opts.get("sharpen") or 0)
    if sharp > 1e-6:
        out.append(f"unsharp=5:5:{sharp:.2f}:5:5:0")
    return out


def _encode_args(opts: dict[str, Any]) -> list[str]:
    codec = str(opts.get("codec") or "h264")
    crf = int(opts.get("crf") or 20)
    args: list[str] = []
    if codec == "h265":
        args += ["-c:v", "libx265", "-preset", "medium", "-crf", str(crf),
                 "-tag:v", "hvc1", "-pix_fmt", "yuv420p"]
    else:
        args += ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
                 "-pix_fmt", "yuv420p"]
    maxrate = str(opts.get("maxrate") or "")
    if maxrate:
        args += ["-maxrate", maxrate, "-bufsize", maxrate]
    return args


def _audio_args(opts: dict[str, Any], info: dict[str, Any]) -> list[str]:
    mode = str(opts.get("audio") or "keep")
    has_audio = bool(info.get("has_audio"))
    if mode == "mute":
        return ["-an"]
    # ★ 配音：把 06_audio/dialog.wav 混进成片（2026-11-30 新增）
    if mode == "dialog":
        track = opts.get("dialog_track") or ""
        if track and Path(str(track)).exists():
            return ["-i", str(track),
                    "-filter_complex",
                    "[1:a]volume=1.0[d];[0:a:0]volume=0.15[o];"
                    "[d][o]amix=inputs=2:dropout_transition=0:normalize=0[aout]",
                    "-map", "0:v", "-map", "[aout]",
                    "-c:a", "aac", "-b:a", "192k"]
        # 没有音轨文件 → 退化成静音轨，别让整条任务失败
        return ["-f", "lavfi", "-t", str(info.get("duration") or 1),
                "-i", "anullsrc=r=48000:cl=stereo",
                "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "128k"]
    if mode == "normalize" or (mode == "keep" and not has_audio):
        return ["-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
                "-c:a", "aac", "-b:a", "192k"]
    if mode == "silent":
        return ["-c:a", "copy"] if has_audio else ["-c:a", "aac", "-b:a", "128k"]
    # keep
    return ["-c:a", "copy"] if has_audio else ["-c:a", "aac", "-b:a", "128k"]


def _resolve_dims(opts: dict[str, Any], aspect: str) -> tuple[int, int]:
    rid = str(opts.get("resolution") or "keep")
    for r in RESOLUTIONS:
        if r["id"] == rid:
            dims = r["vertical"] if aspect == "vertical" else r["horizontal"]
            return int(dims[0]), int(dims[1])
    return 0, 0


def _apply_preset(opts: dict[str, Any], preset_id: str,
                  aspect: str) -> dict[str, Any]:
    """把平台预设合并进参数（显式给的参数优先）。"""
    p = next((x for x in EXPORT_PRESETS if x["id"] == preset_id), None)
    if p is None:
        return opts
    dims = p["vertical"] if aspect == "vertical" else p["horizontal"]
    out = dict(opts)
    out.setdefault("width", int(dims[0]))
    out.setdefault("height", int(dims[1]))
    out.setdefault("fps", p["fps"])
    out.setdefault("codec", p["codec"])
    out.setdefault("crf", p["crf"])
    out.setdefault("audio", p["audio"])
    out.setdefault("maxrate", p["maxrate"])
    out["preset"] = p["id"]
    out["preset_name"] = p["name"]
    return out


def _output_path(slug: str, tag: str, aspect: str, suffix: str = "mp4") -> Path:
    # 预览是草稿，单独放 preview/，不污染交付目录
    sub = ("preview" if tag.startswith("预览")
           else ("vertical" if aspect == "vertical" else "horizontal"))
    d = paths.OUTPUT_DIR / sub
    d.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    return d / f"{slug}_{tag}_{ts}.{suffix}"


def _drop_partial(path: Path) -> None:
    """失败/取消时删掉半成品，别让用户看到打不开的片子。"""
    try:
        if path.exists() and path.stat().st_size > 0:
            path.unlink()
    except OSError:
        pass


def _register_output(slug: str, path: Path, kind: str,
                     meta: dict[str, Any], aspect: str,
                     duration: float | None = None,
                     width: int | None = None,
                     height: int | None = None,
                     shot_id: str = "") -> None:
    store.register_output(slug, {
        "kind": kind, "aspect": aspect, "shot_id": shot_id or None,
        "path": str(path), "duration_seconds": duration,
        "size_bytes": path.stat().st_size if path.exists() else 0,
        "width": width, "height": height, "meta": meta,
    })


# ---------------------------------------------------------------- optimize

def optimize_handler(job: dict[str, Any], ctx: jobs.Ctx) -> dict[str, Any]:
    """单支成片后期处理（也可只出 8 秒预览）。"""
    params = job["params"] or {}
    slug = job["slug"]
    aspect = params.get("aspect") or "vertical"
    src = Path(str(params.get("source") or ""))
    if not src.exists():
        return {"ok": False, "note": f"源文件不存在：{src}"}

    info = probe_file(src)
    if info.get("error"):
        return {"ok": False, "note": f"读不了源文件：{info['error']}"}

    if params.get("preset"):
        params = _apply_preset(params, str(params["preset"]), aspect)

    w, h = (int(params.get("width") or 0), int(params.get("height") or 0))
    if not w or not h:
        w, h = _resolve_dims({"resolution": params.get("resolution")}, aspect)
    opts = {**params, "width": w, "height": h}

    preview = bool(params.get("preview"))
    preset_name = str(params.get("preset_name") or "")
    tag = ("预览" if preview else
           (f"导出-{preset_name}" if preset_name else "优化"))
    filters = _vf_resolution(opts, info) + _vf_color(opts)
    if preview:
        filters.append("scale=-2:540")
    duration = float(info.get("duration") or 0)
    total = min(8.0, duration) if preview else duration

    out = _output_path(slug, tag, aspect)
    args: list[str] = ["-i", str(src)]
    if not info.get("has_audio") and str(opts.get("audio")) not in ("mute",):
        args += ["-f", "lavfi", "-i",
                 "anullsrc=channel_layout=stereo:sample_rate=48000"]
        args += ["-map", "0:v:0", "-map", "1:a:0", "-shortest"]
    else:
        args += ["-map", "0:v:0", "-map", "0:a:0?"]
    if filters:
        args += ["-vf", ",".join(filters)]
    args += _encode_args(opts)
    args += _audio_args(opts, info)
    args += ["-movflags", "+faststart"]
    if preview:
        args += ["-t", f"{total:.2f}"]
    args += [str(out)]

    ctx.progress(0.0, "开始转码…")
    res = _run_ffmpeg(args, total, ctx, label="转码 ")
    if not res.get("ok"):
        _drop_partial(out)
        return {"ok": False, "cancelled": bool(res.get("cancelled")),
                "note": res.get("error") or "转码失败"}

    out_info = probe_file(out)
    result = {
        "output": str(out), "output_name": out.name,
        "preview": preview,
        "source": {k: info.get(k) for k in
                   ("name", "width", "height", "fps", "duration", "size_mb",
                    "bitrate_mbps", "vcodec")},
        "output_info": {k: out_info.get(k) for k in
                        ("name", "width", "height", "fps", "duration", "size_mb",
                         "bitrate_mbps", "vcodec")},
        "options": {k: v for k, v in opts.items() if v not in (None, "", [])},
        "elapsed": res.get("elapsed"),
    }
    if not preview:
        _register_output(slug, out, "optimized",
                         {"op": "optimize", **result}, aspect,
                         out_info.get("duration"),
                         out_info.get("width"), out_info.get("height"))
    return {"ok": True, "note": ("预览已生成：" if preview else "优化完成：") + out.name,
            "result": result}


# ---------------------------------------------------------------- recut

def _clip_for(slug: str, shot_id: str) -> Path | None:
    p = paths.PROJECTS_DIR / slug / "05_clips" / f"{shot_id}.mp4"
    return p if p.exists() else None


def recut_handler(job: dict[str, Any], ctx: jobs.Ctx) -> dict[str, Any]:
    """剪辑重拼：按分镜把镜头接起来，可加转场/掐头去尾/变速。"""
    params = job["params"] or {}
    slug = job["slug"]
    aspect = params.get("aspect") or "vertical"

    detail = store.project_detail(slug) or {}
    shots = detail.get("shots") or []
    want: list[dict[str, Any]] = params.get("shots") or []
    if not want:
        want = [{"id": str(s.get("id"))} for s in shots]
    # 用户没勾任何镜 → 排在剪辑任务里报错，比默默出个空片好
    segs: list[dict[str, Any]] = []
    for item in want:
        sid = str(item.get("id") or "")
        clip = _clip_for(slug, sid)
        if clip is None:
            continue
        info = probe_file(clip)
        if not info.get("duration"):
            continue
        segs.append({"id": sid, "path": clip, "info": info,
                     "trim_head": float(item.get("trim_head") or 0),
                     "trim_tail": float(item.get("trim_tail") or 0),
                     "speed": max(0.25, float(item.get("speed") or 1.0))})
    if not segs:
        return {"ok": False, "note": "没有可用的镜头片段（先跑「视频生成」）"}

    if params.get("preset"):
        params = _apply_preset(params, str(params["preset"]), aspect)
    w = int(params.get("width") or 0)
    h = int(params.get("height") or 0)
    if not w or not h:
        w, h = _resolve_dims({"resolution": params.get("resolution")},
                             aspect)
    if not w or not h:
        first = shots[0] if shots else {}
        w = int(first.get("width") or 0) or (1080 if aspect == "vertical" else 1920)
        h = 1920 if aspect == "vertical" else 1080
    fps = str(params.get("fps") or "keep")
    if fps == "keep":
        fps = str(round(float(segs[0]["info"].get("fps") or 30)))
    transition = str(params.get("transition") or "none")
    tsec = float(params.get("transition_seconds") or 0.4)
    target = float(params.get("target_seconds") or 0)

    # 每段的有效时长（掐头去尾 + 变速）
    durs: list[float] = []
    for s in segs:
        d = float(s["info"].get("duration") or 0) - s["trim_head"] - s["trim_tail"]
        d = max(0.2, d) / s["speed"]
        durs.append(round(d, 3))
    total_dur = sum(durs)

    # 总时长上限 → 从尾部裁
    if target > 0 and total_dur > target:
        keep, acc = [], 0.0
        for s, d in zip(segs, durs):
            if acc + d >= target:
                rest = max(0.3, target - acc)
                keep.append((s, rest))
                break
            keep.append((s, d))
            acc += d
        segs = [k[0] for k in keep]
        durs = [round(k[1], 3) for k in keep]

    filters: list[str] = []
    for i, (s, d) in enumerate(zip(segs, durs)):
        vf = []
        start = s["trim_head"]
        end = start + d * s["speed"]
        vf.append(f"trim=start={start:.3f}:end={end:.3f}")
        vf.append("setpts=PTS-STARTPTS")
        if abs(s["speed"] - 1) > 1e-3:
            vf.append(f"setpts=PTS/{s['speed']:.4f}")
        vf.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease")
        vf.append(f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black")
        vf.append(f"fps={fps}")
        vf.append("format=yuv420p")
        filters.append(f"[{i}:v]" + ",".join(vf) + f"[v{i}]")

    if transition == "none":
        filters.append("".join(f"[v{i}]" for i in range(len(segs))) +
                       f"concat=n={len(segs)}:v=1:a=0[vo]")
        total = sum(durs)
    elif transition == "fade":
        # 每段首尾淡入淡出再硬接（最稳，长片也不会炸）
        seg_filters = []
        for i, d in enumerate(durs):
            fade = min(0.25, d / 4)
            seg_filters.append(
                f"[v{i}]fade=t=in:st=0:d={fade:.3f},"
                f"fade=t=out:st={max(0.0, d - fade):.3f}:d={fade:.3f}[f{i}]")
        filters += seg_filters
        filters.append("".join(f"[f{i}]" for i in range(len(segs))) +
                       f"concat=n={len(segs)}:v=1:a=0[vo]")
        total = sum(durs)
    else:
        t = min(tsec, min(durs) / 3)
        cur = "[v0]"
        acc = durs[0]
        for i in range(1, len(segs)):
            out_label = "[vo]" if i == len(segs) - 1 else f"[x{i}]"
            filters.append(
                f"{cur}[v{i}]xfade=transition={transition}:"
                f"duration={t:.3f}:offset={max(0.0, acc - t):.3f}{out_label}")
            acc = acc + durs[i] - t
            cur = out_label
        total = acc

    out = _output_path(slug, f"剪辑-{transition}", aspect)
    args: list[str] = []
    for s in segs:
        args += ["-i", str(s["path"])]
    args += ["-f", "lavfi", "-i",
             "anullsrc=channel_layout=stereo:sample_rate=48000"]
    args += ["-filter_complex", ";".join(filters),
             "-map", "[vo]", "-map", f"{len(segs)}:a:0", "-shortest"]
    args += _encode_args(params)
    args += ["-c:a", "aac", "-b:a", "128k"]
    args += ["-movflags", "+faststart", str(out)]

    ctx.progress(0.0, f"开始重拼 {len(segs)} 个镜头…")
    res = _run_ffmpeg(args, total, ctx, label=f"重拼 {len(segs)} 镜 ")
    if not res.get("ok"):
        _drop_partial(out)
        if transition not in ("none", "fade") and not res.get("cancelled"):
            # 转场失败 → 退回闪黑重试一次，别让用户拿到一个空结果
            ctx.note("转场合成失败，已退回「闪黑」重试")
            params2 = dict(params)
            params2["transition"] = "fade"
            job2 = {**job, "params": params2}
            return recut_handler(job2, ctx)
        return {"ok": False, "cancelled": bool(res.get("cancelled")),
                "note": res.get("error") or "重拼失败"}

    out_info = probe_file(out)
    result = {
        "output": str(out), "output_name": out.name,
        "shots": [s["id"] for s in segs],
        "shot_count": len(segs),
        "transition": transition,
        "transition_name": next((t["name"] for t in TRANSITIONS
                                 if t["id"] == transition), transition),
        "output_info": {k: out_info.get(k) for k in
                        ("name", "width", "height", "fps", "duration", "size_mb",
                         "bitrate_mbps", "vcodec")},
        "total_seconds": round(total, 2),
        "elapsed": res.get("elapsed"),
    }
    _register_output(slug, out, "optimized",
                     {"op": "recut", **result}, aspect,
                     out_info.get("duration"),
                     out_info.get("width"), out_info.get("height"))
    return {"ok": True, "note": f"剪辑完成：{out.name}（{result['shot_count']} 镜 · {total:.1f}s）",
            "result": result}


# ---------------------------------------------------------------- export

def export_handler(job: dict[str, Any], ctx: jobs.Ctx) -> dict[str, Any]:
    """按平台预设导出（本质是一次带预设参数的 optimize）。"""
    params = dict(job["params"] or {})
    preset = str(params.get("preset") or "bilibili")
    params["preset"] = preset
    params.pop("preview", None)
    job2 = {**job, "params": params}
    res = optimize_handler(job2, ctx)
    if res.get("ok"):
        p = next((x for x in EXPORT_PRESETS if x["id"] == preset), {})
        res["note"] = f"已按「{p.get('name', preset)}」导出：{Path(res['result']['output']).name}"
        if res.get("result"):
            res["result"]["export_preset"] = preset
            res["result"]["export_preset_name"] = p.get("name", preset)
    return res


#: 注册给任务队列
HANDLERS: dict[str, Callable[[dict[str, Any], jobs.Ctx], dict[str, Any]]] = {
    "optimize": optimize_handler,
    "recut": recut_handler,
    "export": export_handler,
}
