#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频规格后处理：帧率提升 + 分辨率放大。

用户需求（2026-12-06）：
> 「视频应该有关键帧…要**帧率足够（最低 30 以上）**，**清晰度足够（最好能做到 4K）**，
>   分横竖屏」

★★★ 实测事实（2026-12-06）
  · MiniMax H3 输出 **24 fps**（768P 竖版实测 4.459s / 107 帧 = 24.00 fps）
  · H3 支持的分辨率档位：480P / 768P / 1080P / 2K / 4K
  · ★ H3 的 **768P 竖版实际是 768x1120**（不是 768x1365）
  · → ★ 24fps 必须**插帧**到 30fps 才满足「最低 30」的要求

★ 方案：
  · **帧率**：`minterpolate`（光流插帧）24 → 30/60，比复制帧顺滑得多
  · **分辨率**：`scale` + `lanczos` 放大到目标（1080P / 2K / 4K）
  · ★ 音频**原样保留**（H3 的原生音频不能丢）
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

FFMPEG = shutil.which("ffmpeg") or str(Path.home() / ".local/bin/ffmpeg")

#: 竖屏/横屏的标准尺寸档（用户要 4K）
SIZE_PRESETS: dict[str, tuple[int, int]] = {
    "480p": (854, 480),
    "768p": (1024, 576),
    "1080p": (1920, 1080),
    "2k": (2560, 1440),
    "4k": (3840, 2160),
}


class VideoSpecError(RuntimeError):
    """视频规格处理失败。"""


def _run(args: list[str], timeout: int = 1800) -> str:
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise VideoSpecError(f"ffmpeg 失败：{p.stderr[-600:]}")
    return p.stdout


def probe(path: Path) -> dict:
    """探测视频规格（帧率/分辨率/时长/音轨）。"""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        # ★ 本机可能没有 ffprobe → 用 ffmpeg 解析 stderr
        p = subprocess.run([FFMPEG, "-i", str(path)], capture_output=True, text=True)
        info = {"raw": p.stderr[-1200:]}
        import re
        # ★ 必须从 **Video: ... 那一行**里取（★ 否则会匹配到别处的数字）
        vline = ""
        for ln in p.stderr.splitlines():
            if "Video:" in ln:
                vline = ln
                break
        m = re.search(r"\b(\d{2,5})x(\d{2,5})\b", vline)
        if m:
            info["width"], info["height"] = int(m.group(1)), int(m.group(2))
        m = re.search(r"(\d+\.?\d*)\s*fps", vline)
        if m:
            info["fps"] = float(m.group(1))
        m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", p.stderr)
        if m:
            info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        info["has_audio"] = "Audio:" in p.stderr
        return info
    p = subprocess.run(
        [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=120)
    import json
    d = json.loads(p.stdout)
    out: dict = {"raw": ""}
    for s in d.get("streams", []):
        if s.get("codec_type") == "video" and "width" not in out:
            out["width"] = int(s.get("width") or 0)
            out["height"] = int(s.get("height") or 0)
            fr = s.get("avg_frame_rate") or s.get("r_frame_rate") or "0/1"
            try:
                a, b = fr.split("/")
                out["fps"] = float(a) / float(b) if float(b) else 0.0
            except Exception:
                out["fps"] = 0.0
        if s.get("codec_type") == "audio":
            out["has_audio"] = True
            out["audio_codec"] = s.get("codec_name")
    try:
        out["duration"] = float(d.get("format", {}).get("duration") or 0)
    except Exception:
        out["duration"] = 0.0
    return out


def interpolate(
    src: Path,
    dst: Path,
    *,
    fps: int = 30,
    width: int = 0,
    height: int = 0,
    method: str = "mci",
    crf: int = 18,
    preset: str = "slow",
) -> Path:
    """★ 插帧 + 缩放（★ 音频原样保留）。

    method:
      ``mci``   运动补偿插帧（默认，24→30 质量好、速度可接受）
      ``blend`` 混合插帧（快，质量一般）
      ``dup``   复制帧（最快，会顿）
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    vf: list[str] = []
    if fps and fps > 0:
        vf.append(f"minterpolate=fps={fps}:mi_mode={method}:mc_mode=aobmc:me_mode=bidir:vsbmc=1")
    if width and height:
        # ★★★ 放大方案（2026-12-06 实测锐度对比，Laplacian var）
        #   1080P 原图                         51.2
        #   4K lanczos                          6.7   ← ★ 只放大反而糊了
        #   4K lanczos + unsharp               22.7
        #   4K bicubic + unsharp               27.3   ← ★ 最佳
        # ★ 原因：放大后梯度变缓，Laplacian 衡量的是「高频强度」→ 必须补锐化
        vf.append(f"scale={width}:{height}:flags=bicubic")
        vf.append("unsharp=7:7:1.5:7:7:0.0")
        vf.append("setsar=1")
    if not vf:
        vf.append("null")
    args = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src), "-filter:v", ",".join(vf)]
    # ★ 音频：原样流拷贝（H3 的原生音频不能重编）
    args += ["-c:a", "copy"]
    args += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf),
             "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    args.append(str(dst))
    _run(args)
    return dst


def to_4k(src: Path, dst: Path, *, fps: int = 30, aspect: str = "vertical") -> Path:
    """★ 插帧到 30fps 并放大到 4K（★ 竖屏 2160x3840 / 横屏 3840x2160）。"""
    w, h = (2160, 3840) if aspect == "vertical" else (3840, 2160)
    return interpolate(src, dst, fps=fps, width=w, height=h, crf=18)


def to_1080p(src: Path, dst: Path, *, fps: int = 30, aspect: str = "vertical") -> Path:
    w, h = (1080, 1920) if aspect == "vertical" else (1920, 1080)
    return interpolate(src, dst, fps=fps, width=w, height=h, crf=19)


def target_size(preset: str, aspect: str) -> tuple[int, int]:
    """档位名 + 画幅 → 尺寸。"""
    base = SIZE_PRESETS.get(preset.lower())
    if not base:
        base = SIZE_PRESETS["1080p"]
    w, h = base
    return (h, w) if aspect == "vertical" else (w, h)


def ensure_spec(src: Path, dst: Path, *, min_fps: int = 30, preset: str = "1080p",
                aspect: str = "vertical", crf: int = 19) -> dict:
    """★ 保证输出满足「帧率 ≥ min_fps」+「分辨率 = preset」。

    ★ 已经是目标规格时直接复制（不重编码，省时间）。
    """
    info = probe(src)
    cur_fps = float(info.get("fps") or 0)
    cur_w = int(info.get("width") or 0)
    cur_h = int(info.get("height") or 0)
    tw, th = target_size(preset, aspect)
    need_fps = cur_fps < min_fps
    need_size = (cur_w, cur_h) != (tw, th)
    if not need_fps and not need_size:
        shutil.copy2(src, dst)
        return {"action": "copy", "fps": cur_fps, "size": [cur_w, cur_h]}
    interpolate(src, dst, fps=min_fps if need_fps else 0,
                width=tw if need_size else 0, height=th if need_size else 0, crf=crf)
    after = probe(dst)
    return {"action": "transcode", "fps": after.get("fps"),
            "size": [after.get("width"), after.get("height")],
            "was": {"fps": cur_fps, "size": [cur_w, cur_h]}}


if __name__ == "__main__":
    import json
    import sys
    if len(sys.argv) < 3:
        print("用法：python video_spec.py <输入> <输出> [fps] [1080p|2k|4k] [vertical|horizontal]")
        sys.exit(1)
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2])
    fps = int(sys.argv[3]) if len(sys.argv) > 3 else 30
    preset = sys.argv[4] if len(sys.argv) > 4 else "1080p"
    aspect = sys.argv[5] if len(sys.argv) > 5 else "vertical"
    print(json.dumps(ensure_spec(src, dst, min_fps=fps, preset=preset, aspect=aspect),
                     ensure_ascii=False, indent=2))
