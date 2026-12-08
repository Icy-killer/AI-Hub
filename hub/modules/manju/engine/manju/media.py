"""ffmpeg / ffprobe 封装：抽帧、拼接、字幕、混音、画幅适配。

本机 ffmpeg 7.1.1 已带 libx264 / libx265 / libass / libfdk-free aac。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Sequence

FFMPEG = shutil.which("ffmpeg") or "/Users/jiahu/.local/bin/ffmpeg"
# 本机没有系统 ffprobe（只有 ffmpeg），随引擎自带一份二进制
_FFPROBE_CANDIDATES = [
    shutil.which("ffprobe"),
    str(Path(__file__).resolve().parent.parent / "bin" / "ffprobe"),
    "/Users/jiahu/.local/bin/ffprobe",
]
FFPROBE = next((p for p in _FFPROBE_CANDIDATES if p and Path(p).exists()),
                "/Users/jiahu/.local/bin/ffprobe")


class MediaError(RuntimeError):
    pass


def run(args: Sequence[str], timeout: int = 3600) -> str:
    """执行 ffmpeg/ffprobe，失败时抛出带 stderr 的异常。"""
    cmd = list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        tail = (p.stderr or "")[-2000:]
        raise MediaError(f"命令失败：{' '.join(cmd[:6])} …\n{tail}")
    return p.stdout


def ffmpeg(args: Sequence[str], timeout: int = 3600) -> str:
    return run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error", *args], timeout)


def probe(path: Path) -> dict:
    out = run([FFPROBE, "-v", "error", "-print_format", "json",
               "-show_format", "-show_streams", str(path)], timeout=120)
    return json.loads(out)


def duration(path: Path) -> float:
    d = probe(path)
    try:
        return float(d["format"]["duration"])
    except (KeyError, ValueError):
        for s in d.get("streams", []):
            if s.get("duration"):
                return float(s["duration"])
    return 0.0


def video_info(path: Path) -> dict:
    d = probe(path)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), None)
    w = h = 0
    if v:
        w = int(v.get("width", 0) or 0)
        h = int(v.get("height", 0) or 0)
    fps = 0.0
    fr = v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1"
    try:
        num, den = fr.split("/")
        fps = float(num) / float(den) if float(den) else 0.0
    except (ValueError, ZeroDivisionError):
        fps = 0.0
    frames = int(v.get("nb_frames") or 0)
    return {
        "width": w, "height": h, "fps": round(fps, 3),
        "duration": round(duration(path), 3),
        "frames": frames,
        "has_audio": a is not None,
    }


# ---------------------------------------------------------------- 抽帧

def extract_last_frame(video: Path, out_png: Path) -> Path:
    """抽最后一帧 —— 无缝衔接链的核心。

    A 视频的最后一帧 → B 的 start_image，逐像素一致。

    主用「按帧号取」：`-sseof` 依赖关键帧定位，在部分编码上会取不到帧。
    """
    out_png.parent.mkdir(parents=True, exist_ok=True)
    info = video_info(video)
    total = int(info.get("frames") or 0)
    if not total:
        total = max(1, int(round(info["fps"] * info["duration"])))
    ffmpeg(["-i", str(video), "-vf", f"select=eq(n\\,{max(0, total - 1)})",
            "-vsync", "0", "-frames:v", "1", "-q:v", "1", str(out_png)])
    if not out_png.exists() or out_png.stat().st_size == 0:
        # 兜底：按时间轴取尾部
        ffmpeg(["-sseof", "-0.2", "-i", str(video), "-update", "1",
                "-q:v", "1", str(out_png)])
    return out_png


def extract_frame(video: Path, index: int, out_png: Path) -> Path:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(["-i", str(video), "-vf", f"select=eq(n\\,{index})",
            "-vsync", "0", "-frames:v", "1", "-q:v", "1", str(out_png)])
    return out_png


def extract_first_frame(video: Path, out_png: Path) -> Path:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg(["-i", str(video), "-vf", "select=eq(n\\,0)",
            "-vsync", "0", "-frames:v", "1", str(out_png)])
    return out_png


# ---------------------------------------------------------------- 拼接

def concat(parts: Sequence[Path], out: Path, reencode: bool = True,
           crossfade: float = 0.0) -> Path:
    """顺序拼接。

    crossfade>0 时用 xfade 做相邻镜头 0.3s 交叉淡化（兜底掩盖 1~2 帧漂移）。
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    parts = [Path(p) for p in parts if Path(p).exists()]
    if not parts:
        raise MediaError("没有可拼接的片段")
    if len(parts) == 1:
        shutil.copy2(parts[0], out)
        return out

    if crossfade <= 0:
        lst = out.with_suffix(".concat.txt")
        lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts),
                       encoding="utf-8")
        if reencode:
            ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst),
                    "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                    str(out)])
        else:
            ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst),
                    "-c", "copy", str(out)])
        return out

    # xfade 链式交叉淡化
    # ★ 2026-11-30 修「片段尺寸不一致 → 拼不出来」：
    #   xfade 要求所有输入的尺寸**完全一致**，否则报
    #   "First input link main parameters (size 512x768) do not match ... (480x832)"
    #   → ffmpeg -22 退出，一条成片都出不来。
    #   现实里片段常来自不同批次的生成（分辨率不同），所以先统一缩放。
    target_w = target_h = 0
    for p in parts:
        i = video_info(p)
        if i.get("width"):
            target_w, target_h = int(i["width"]), int(i["height"])
            break
    scale_filter = ""
    if target_w and target_h:
        # ★ 结尾**不能带逗号**：filter 串最后多一个逗号，
        #   ffmpeg 会把空串当成一个 filter 名 → "No such filter: ''" → 整条命令挂掉。
        scale_filter = (f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
                        f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,"
                        f"setsar=1,fps=24,format=yuv420p")

    inputs: list[str] = []
    for p in parts:
        inputs += ["-i", str(p)]
    filters = []
    # 第 0 路也要统一尺寸 —— 否则 xfade 的第一条腿还是原尺寸
    cur = "[v0]"
    filters.append(f"[0:v]{scale_filter}[v0]")
    offset = 0.0
    durs = [duration(p) for p in parts]
    for i in range(1, len(parts)):
        offset += durs[i - 1] - crossfade
        label = f"[v{i}]"
        # 每路输入先统一尺寸/帧率/像素格式，再进 xfade
        filters.append(f"[{i}:v]{scale_filter}[xi{i}]")
        filters.append(
            f"{cur}[xi{i}]xfade=transition=fade:duration={crossfade}:offset={offset:.3f}{label}")
        cur = label
    # 音频：直接拼接（若片段无音轨则不处理）
    has_audio = any(video_info(p)["has_audio"] for p in parts)
    ffmpeg([*inputs, "-filter_complex", ";".join(filters),
            "-map", cur, "-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-pix_fmt", "yuv420p", str(out)])
    if has_audio:
        pass  # 混音在 assemble 阶段统一处理
    return out


# ---------------------------------------------------------------- 字幕

def srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(cues: Sequence[dict], out: Path) -> Path:
    """cues: [{start, end, text}]"""
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for i, c in enumerate(cues, 1):
        lines.append(str(i))
        lines.append(f"{srt_time(c['start'])} --> {srt_time(c['end'])}")
        lines.append(c.get("text", ""))
        lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def burn_subtitles(video: Path, srt: Path, out: Path,
                   font: str = "Songti SC",
                   font_size: int = 0,
                   margin_v: int = 0,
                   line_spacing: int = 10) -> Path:
    """烧录字幕。

    竖屏要点（上一集踩过的坑：字幕叠在一起变成乱码）：
    - MarginV 要够大，避开底部 UI（点赞/评论/关注栏）
    - 字号按画面高度算，竖屏 ~3%，横屏 ~4.2%
    - 加半透明黑底(BorderStyle=3)，任何背景下都清晰
    - LineSpacing 给多行字幕留行距，否则行间粘连
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    info = video_info(video)
    h = info.get("height") or 1920
    w = info.get("width") or 1080
    vertical = h > w
    fs = font_size or int(h * (0.030 if vertical else 0.042))
    mv = margin_v or (int(h * 0.14) if vertical else int(h * 0.05))
    style = (f"FontName={font},FontSize={fs},"
             f"PrimaryColour=&H00FFFFFF,OutlineColour=&HB8000000,"
             f"BackColour=&H90000000,BorderStyle=3,"
             f"Outline=2,Shadow=0,Alignment=2,"
             f"MarginV={mv},MarginL={int(w*0.06)},MarginR={int(w*0.06)},"
             f"LineSpacing={line_spacing}")
    vf = f"subtitles='{srt}':force_style='{style}'"
    ffmpeg(["-i", str(video), "-vf", vf, "-c:v", "libx264", "-preset", "medium",
            "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy", str(out)])
    return out


# ---------------------------------------------------------------- 音频

def silence(path: Path, seconds: float) -> Path:
    out = path.with_name(path.stem + "_silence.mp4")
    ffmpeg(["-f", "lavfi", "-i", f"anullsrc=r=44100:cl=stereo",
            "-t", f"{seconds:.3f}", "-c:v", "copy", "-c:a", "aac", str(out)])
    return out


def mix_audio(video: Path, dialog: Path | None, bgm: Path | None,
              out: Path, bgm_db: float = -20.0, orig_db: float = -6.0) -> Path:
    """对白 0dB / BGM -20dB / 原声轨 -6dB 混合。

    ★ 2026-11-30 修「配音一混就炸」：
      原来用 ``amix=duration=longest``，对白轨往往比成片短得多
      （只有几十秒 vs 成片两分钟），amix 在短轨结束时会
      **reinitializing filters** → ffmpeg 直接报 -22 退出，一个成片都出不来。

      改成：
        1. 每条输入先 ``apad`` 补静音，再用 ``atrim`` 裁到**成片时长**
        2. ``amix=duration=first`` —— 以第一条（视频原声/对白）为准，
           输出长度严格等于成片长度
        3. 最后 ``-shortest`` 兜底
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    vdur = video_info(video).get("duration") or 0.0
    inputs = ["-i", str(video)]
    filters: list[str] = []
    labels: list[str] = []
    idx = 1
    # 统一补齐到成片长度（-1 = 无限补，atrim 再裁）
    pad = f"apad,atrim=0:{vdur:.3f}" if vdur > 0 else "apad"

    if dialog and dialog.exists():
        inputs += ["-i", str(dialog)]
        filters.append(f"[{idx}:a]volume=1.0,{pad}[d]")
        labels.append("[d]")
        idx += 1
    if bgm and bgm.exists():
        inputs += ["-i", str(bgm)]
        filters.append(f"[{idx}:a]volume={bgm_db}d,{pad}[b]")
        labels.append("[b]")
        idx += 1
    if video_info(video)["has_audio"]:
        filters.append(f"[0:a]volume={orig_db}d,{pad}[o]")
        labels.append("[o]")

    if not labels:
        # 没有任何音频输入 → 补一条等长静音轨（保证成片始终有音频流）
        filters.append(f"[0:v]anullsrc=r=48000:cl=stereo,"
                       + (f"atrim=0:{vdur:.3f}" if vdur > 0 else "atrim=0:600")
                       + "[m]")
        ffmpeg([*inputs, "-filter_complex", ";".join(filters),
                "-map", "0:v", "-map", "[m]", "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)])
        return out

    filters.append("".join(labels) +
                   f"amix=inputs={len(labels)}:duration=first:normalize=0[m]")
    ffmpeg([*inputs, "-filter_complex", ";".join(filters),
            "-map", "0:v", "-map", "[m]", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)])
    return out


# ---------------------------------------------------------------- 画幅

def scale_to(video: Path, out: Path, width: int, height: int,
             method: str = "lanczos") -> Path:
    """放大到交付分辨率并输出**浏览器可直接播放**的文件。

    交付规格（踩过坑，别改）：
    - H.264 **Main** profile（High profile 在部分网页预览组件里放不出来）
    - yuv420p、`-movflags +faststart`（moov 前置才能流式播放）
    - 带一条 AAC 音轨（有些预览组件要求有音轨；无音轨时补静音）
    - `setsar=1` 修正方形像素
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    vf = (f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags={method},"
          f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
          f"setsar=1")
    has_audio = video_info(video)["has_audio"]
    args: list[str] = ["-i", str(video)]
    if not has_audio:
        args += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    args += ["-vf", vf, "-map", "0:v"]
    args += ["-map", "0:a" if has_audio else "1:a", "-shortest"]
    args += ["-c:v", "libx264", "-profile:v", "main", "-level", "4.0",
             "-preset", "medium", "-crf", "18",
             "-pix_fmt", "yuv420p", "-movflags", "+faststart",
             "-c:a", "aac", "-b:a", "192k", "-ac", "2"]
    args.append(str(out))
    ffmpeg(args)
    return out
