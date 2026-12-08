"""成片装配：拼接 → 字幕 → 混音 → 画幅适配 → 交付。

交付目录：output/vertical（手机端，默认）与 output/horizontal（电脑端）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from . import config, media
from .schema import Shot

# 中文语速（字/秒）
CHARS_PER_SECOND = 4.1


@dataclass
class AssemblyResult:
    video: Path
    srt: Path
    duration: float
    width: int
    height: int
    meta: dict[str, Any]


def build_cues(shots: Sequence[Shot], clips: Sequence[Any],
               min_duration: float = 1.4,
               gap: float = 0.25) -> list[dict[str, Any]]:
    """按分镜时长铺字幕时间轴。

    ⚠️ 上一集字幕叠在一起变成乱码，根因是**相邻字幕没有时间间隔**。
    这里做三件事：
    1. 字幕之间强制留 gap 秒间隔
    2. 字幕时长不越出本镜头
    3. 长句按标点折行，避免一行太长
    """
    cues: list[dict[str, Any]] = []
    t = 0.0
    for i, shot in enumerate(shots):
        dur = float(clips[i].seconds) if i < len(clips) else shot.duration
        start = t
        end = t + dur
        t = end

        lines = shot.get("dialogue") or []
        if not lines:
            continue
        est = 0.0
        for d in lines:
            est += max(min_duration, len(d.get("line", "")) / CHARS_PER_SECOND)
        scale = 1.0
        if est > dur * 0.88:
            scale = (dur * 0.88) / est

        ct = start + (dur - est * scale) / 2
        for d in lines:
            text = d.get("line", "").strip()
            if not text:
                continue
            span = max(min_duration, len(text) / CHARS_PER_SECOND) * scale
            c_end = min(ct + span, end - 0.05)
            if c_end - ct < 0.6:
                c_end = min(ct + 0.8, end - 0.05)
            cues.append({"start": round(ct, 3), "end": round(c_end, 3),
                         "text": _wrap_cn(text)})
            ct = c_end + gap
            if ct >= end - 0.2:
                break

    # 去重叠：每条起点 >= 上一条终点 + 短间隔
    fixed: list[dict[str, Any]] = []
    for c in cues:
        if fixed:
            prev_end = fixed[-1]["end"]
            if c["start"] < prev_end + 0.08:
                c["start"] = round(prev_end + 0.08, 3)
                if c["end"] <= c["start"]:
                    c["end"] = round(c["start"] + 0.8, 3)
        fixed.append(c)
    return fixed


def _wrap_cn(text: str, width: int = 14) -> str:
    """中文长句折行（优先在标点处断，其次按字数）。"""
    if len(text) <= width:
        return text
    for i in range(len(text) - 1, max(0, len(text) - width - 4), -1):
        if text[i] in "，。！？；：、,.!?;":
            return text[:i + 1] + "\n" + text[i + 1:]
    return text[:width] + "\n" + text[width:]


def assemble(project: str,
             shots: Sequence[Shot],
             clips: Sequence[Any],
             aspect: str = "vertical",
             crossfade: float = 0.3,
             dialog: Path | None = None,
             bgm: Path | None = None,
             out_dir: Path | None = None) -> AssemblyResult:
    """把片段装配成最终成片。"""
    proj = config.project_dir(project)
    asm_dir = proj / "07_assembly"
    asm_dir.mkdir(parents=True, exist_ok=True)

    parts = [c.path for c in clips]
    merged = asm_dir / f"{project}_{aspect}_merged.mp4"
    media.concat(parts, merged, reencode=True, crossfade=crossfade)

    # 字幕
    cues = build_cues(shots, clips)
    srt = asm_dir / f"{project}_{aspect}.srt"
    media.write_srt(cues, srt)

    with_sub = asm_dir / f"{project}_{aspect}_sub.mp4"
    try:
        media.burn_subtitles(merged, srt, with_sub)
    except media.MediaError:
        with_sub = merged

    # 混音
    final_stage = with_sub
    if dialog or bgm:
        try:
            final_stage = media.mix_audio(with_sub, dialog, bgm,
                                          asm_dir / f"{project}_{aspect}_mix.mp4")
        except media.MediaError:
            final_stage = with_sub

    # 画幅适配
    w, h = config.DELIVERY.get(aspect, (1080, 1920))
    target = out_dir or (config.OUT_VERTICAL if aspect == "vertical"
                         else config.OUT_HORIZONTAL)
    target.mkdir(parents=True, exist_ok=True)
    final = target / f"{project}_{aspect}.mp4"
    media.scale_to(final_stage, final, w, h)

    info = media.video_info(final)
    return AssemblyResult(
        video=final, srt=srt, duration=info["duration"],
        width=info["width"], height=info["height"],
        meta={"clips": len(parts), "cues": len(cues), "aspect": aspect,
              "crossfade": crossfade},
    )


def make_preview(video: Path, out_dir: Path | None = None,
                 name: str = "cover.jpg") -> Path:
    """封面：取第一帧。"""
    out_dir = out_dir or config.OUT_PREVIEW
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / name
    media.ffmpeg(["-i", str(video), "-vf", "select=eq(n\\,0)", "-vsync", "0",
                  "-frames:v", "1", "-q:v", "2", str(out)])
    return out
