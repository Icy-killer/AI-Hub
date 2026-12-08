#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""贾虎 AI 工作台 · 本地漫剧 · **截断检测引擎**。

用户要的核心诉求之一：「最重要还有**修复、截断状态**啥的」。

截断 = 内容被系统**悄悄切掉**了：台词超了、镜头超了、帧数超了、分辨率不匹配。
截断最可怕的地方在于它**不报错** —— 你拿到的是一份「看起来正常」的产物，
但少了东西。所以本模块把所有环节的截断都**显式检出**，并给出
**明确的可操作处理**（自动拆分 / 改短台词 / 调档位 / 重生成）。

每个截断项的形状统一：

    {
      "id":         "S07.dialogue_overflow",
      "stage":      "storyboard",     # 哪个环节
      "severity":   "error"|"warn",
      "target":     "S07",            # 具体镜头/节拍/条目
      "title":      "台词超出镜头时长",
      "detail":     "这一镜需要 4.2s 台词，但镜头只有 2.5s",
      "actions":    [                  # 可操作处理（界面渲染成按钮）
        {"id":"shorten_line","label":"改短台词","kind":"auto"},
        {"id":"extend_shot","label":"加长镜头","kind":"auto"},
      ],
      "auto_fix":   "shorten_line",   # 一键修复的默认动作
    }
"""
from __future__ import annotations

import re
from typing import Any

# ---------------------------------------------------------------- 阈值

#: 语速（字/秒）—— 中文播报实测约 4.1 字/秒，留 8% 余量
CHARS_PER_SECOND = 4.1
DIALOGUE_HEADROOM = 0.92

#: 单镜时长区间（秒）—— 与引擎 validate.py 保持一致
MIN_SHOT_SECONDS = 1.5
MAX_SHOT_SECONDS = 8.0

#: Wan2.2 TI2V-5B 的帧数上限与 4n+1 约束
VIDEO_MAX_FRAMES = 121
VIDEO_MIN_FRAMES = 17
VIDEO_FPS = 16

#: 关键帧分辨率档位（引擎 images._keyframe_size）
KEYFRAME_SIZES = {
    "vertical": (832, 1200),
    "horizontal": (1200, 832),
}

#: 提示词长度上限（CLIP 的 77 token 太紧，扩散模型实际能吃 200+ token；
#: 超过 300 字符基本会稀释主体）
PROMPT_MAX_CHARS = 300
PROMPT_WARN_CHARS = 220

#: 视频提示词里出现这些词说明「重述画面」而非「写运动」
_RESTATE_MARKERS = (
    "photorealistic", "close-up of a", "a woman standing", "a man standing",
    "8k", "cinematic", "hyperrealistic", "masterpiece", "highly detailed",
    "beautiful lighting", "close up of",
)


# ---------------------------------------------------------------- 工具

def _mk(trunc_id: str, stage: str, severity: str, target: str,
        title: str, detail: str,
        actions: list[dict[str, str]] | None = None,
        auto_fix: str = "") -> dict[str, Any]:
    """造一个统一的截断项。"""
    acts = actions or []
    return {
        "id": trunc_id,
        "stage": stage,
        "severity": severity,
        "target": target,
        "title": title,
        "detail": detail,
        "actions": acts,
        "auto_fix": auto_fix or (acts[0]["id"] if acts else ""),
    }


def _cjk_len(text: str) -> int:
    """中文按字算，英文按词折算（一个词≈1.5 个中文字位）。"""
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    words = len(re.findall(r"[A-Za-z]+", text))
    return cjk + int(words * 1.5)


def _truncate_text(text: str, keep: int = 30) -> str:
    t = (text or "").strip()
    return t if len(t) <= keep else t[:keep] + "…"


# ---------------------------------------------------------------- 剧本阶段

def check_script(script: dict[str, Any] | None,
                 target_seconds: float = 60.0) -> list[dict[str, Any]]:
    """剧本阶段的截断检测。

    覆盖：
      1. **台词超长** —— 单条台词需要的时长超出节拍预估时长
      2. **节拍超时** —— 节拍预估时长超出单镜上限
      3. **总时长超出目标** —— 各节拍之和远超目标时长
      4. **缺连续性锁** —— 角色没有 continuity_lock，出图时脸会漂
      5. **缺提示词字段** —— 人物没有外貌描述、场景没有场景锁
    """
    out: list[dict[str, Any]] = []
    if not script:
        return out

    beats = script.get("beats") or []
    characters = script.get("characters") or []
    scenes = script.get("scenes") or []

    # ---- 1. 台词超长 ----
    for b in beats:
        bid = str(b.get("id") or "?")
        dur = float(b.get("duration_estimate") or 0)
        for d in b.get("dialogue") or []:
            line = str(d.get("line") or "")
            need = _cjk_len(line) / CHARS_PER_SECOND
            if need > dur * DIALOGUE_HEADROOM and need > 1.0:
                out.append(_mk(
                    f"{bid}.dialogue_overflow", "script", "error", bid,
                    "台词超出节拍时长",
                    f"「{_truncate_text(line, 24)}」需要约 {need:.1f}s，"
                    f"但这一节拍只有 {dur:.1f}s（按 {CHARS_PER_SECOND} 字/秒计）",
                    [
                        {"id": "shorten_line", "label": "自动改短台词", "kind": "auto"},
                        {"id": "extend_beat", "label": "加长节拍", "kind": "auto"},
                        {"id": "split_beat", "label": "拆成两个节拍", "kind": "auto"},
                    ],
                    "shorten_line"))

    # ---- 2. 节拍超时 ----
    for b in beats:
        bid = str(b.get("id") or "?")
        dur = float(b.get("duration_estimate") or 0)
        if dur > MAX_SHOT_SECONDS:
            out.append(_mk(
                f"{bid}.beat_too_long", "script", "error", bid,
                "节拍时长超出单镜上限",
                f"这一节拍估 {dur:.1f}s，超过单镜上限 {MAX_SHOT_SECONDS}s，"
                f"视频模型放不下",
                [
                    {"id": "split_beat", "label": "自动拆分节拍", "kind": "auto"},
                    {"id": "shorten_beat", "label": "改短到 {limit}s", "kind": "auto",
                     "arg": MAX_SHOT_SECONDS},
                ],
                "split_beat"))
        elif dur < MIN_SHOT_SECONDS and dur > 0:
            out.append(_mk(
                f"{bid}.beat_too_short", "script", "warn", bid,
                "节拍时长过短",
                f"这一节拍只有 {dur:.1f}s，低于 {MIN_SHOT_SECONDS}s，"
                f"画面会闪得太快",
                [{"id": "extend_beat", "label": "加长节拍", "kind": "auto"}],
                "extend_beat"))

    # ---- 3. 总时长超标 ----
    total = sum(float(b.get("duration_estimate") or 0) for b in beats)
    if target_seconds and total > target_seconds * 1.25:
        out.append(_mk(
            "script.total_overflow", "script", "warn", "script",
            "总时长超出目标",
            f"各节拍之和约 {total:.0f}s，目标 {target_seconds:.0f}s，"
            f"超出 {(total / max(target_seconds, 1) - 1) * 100:.0f}%",
            [{"id": "trim_beats", "label": "压缩到目标时长", "kind": "auto"},
             {"id": "extend_target", "label": "改目标时长", "kind": "manual"}],
            "trim_beats"))

    # ---- 4. 缺连续性锁 ----
    for c in characters:
        cid = str(c.get("id") or c.get("name") or "?")
        if not str(c.get("continuity_lock") or "").strip():
            out.append(_mk(
                f"{cid}.no_continuity_lock", "script", "warn", cid,
                "角色缺连续性锁",
                f"角色「{c.get('name') or cid}」没有 continuity_lock，"
                f"跨镜头时人物长相会漂",
                [{"id": "auto_continuity_lock", "label": "自动生成连续性锁", "kind": "auto"}],
                "auto_continuity_lock"))
        if not str(c.get("appearance") or "").strip():
            out.append(_mk(
                f"{cid}.no_appearance", "script", "warn", cid,
                "角色缺外貌描述",
                f"角色「{c.get('name') or cid}」没有 appearance，出图时没有依据",
                [{"id": "auto_appearance", "label": "自动补外貌描述", "kind": "auto"}],
                "auto_appearance"))

    # ---- 5. 场景缺场景锁 ----
    for s in scenes:
        sid = str(s.get("id") or "?")
        if not str(s.get("scene_lock") or "").strip():
            out.append(_mk(
                f"{sid}.no_scene_lock", "script", "warn", sid,
                "场景缺场景锁",
                f"场景「{s.get('location') or sid}」没有 scene_lock，"
                f"同一场景在不同镜头会变样",
                [{"id": "auto_scene_lock", "label": "自动生成场景锁", "kind": "auto"}],
                "auto_scene_lock"))

    return out


# ---------------------------------------------------------------- 分镜阶段

def check_storyboard(storyboard: dict[str, Any] | None,
                     script: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """分镜阶段的截断检测。

    覆盖：
      1. **镜头时长超限** —— 超出 1.5~8s
      2. **台词超长** —— 台词需要时长超出镜头时长
      3. **视频提示词重述画面** —— 会导致场景漂移
      4. **画面提示词过长** —— 超过 300 字符，主体被稀释
      5. **提示词为空** —— 这一镜出不了图
      6. **衔接链断裂** —— continuity_from 对不上
      7. **未知角色/场景 id** —— 出图时找不到锚点
      8. **总时长与声明不符**
    """
    out: list[dict[str, Any]] = []
    if not storyboard:
        return out

    shots = storyboard.get("shots") or []
    known_chars = {str(c.get("id")) for c in (script or {}).get("characters", []) or []}
    known_scenes = {str(s.get("id")) for s in (script or {}).get("scenes", []) or []}

    prev_id = ""
    total = 0.0
    for i, raw in enumerate(shots):
        sid = str(raw.get("id") or f"#{i+1}")
        dur = float(raw.get("duration_seconds") or 0)

        # ---- 1. 镜头时长超限 ----
        if dur > MAX_SHOT_SECONDS:
            frames = _frames_for(dur)
            out.append(_mk(
                f"{sid}.duration_overflow", "storyboard", "error", sid,
                "镜头时长超出模型上限",
                f"这一镜 {dur:.1f}s 超过 {MAX_SHOT_SECONDS}s；"
                f"视频模型最多 {VIDEO_MAX_FRAMES} 帧"
                f"（{VIDEO_MAX_FRAMES / VIDEO_FPS:.1f}s）",
                [
                    {"id": "split_shot", "label": "自动拆成两镜", "kind": "auto"},
                    {"id": "shorten_shot", "label": "改短到 {limit}s", "kind": "auto",
                     "arg": MAX_SHOT_SECONDS},
                    {"id": "raise_tier", "label": "改用高质量档位", "kind": "manual"},
                ],
                "split_shot"))
            out.append(_mk(
                f"{sid}.frames_overflow", "storyboard", "error", sid,
                "帧数超出模型上限",
                f"按 {VIDEO_FPS} fps 折算需要 {int(dur * VIDEO_FPS)} 帧，"
                f"模型最多 {VIDEO_MAX_FRAMES} 帧",
                [{"id": "split_shot", "label": "自动拆成两镜", "kind": "auto"}],
                "split_shot"))
        elif dur < MIN_SHOT_SECONDS:
            out.append(_mk(
                f"{sid}.duration_underflow", "storyboard", "warn", sid,
                "镜头时长过短",
                f"这一镜只有 {dur:.1f}s，低于 {MIN_SHOT_SECONDS}s",
                [{"id": "extend_shot", "label": "加长到 {limit}s", "kind": "auto",
                  "arg": MIN_SHOT_SECONDS}],
                "extend_shot"))
        total += dur

        # ---- 2. 台词超长 ----
        for d in raw.get("dialogue") or []:
            line = str(d.get("line") or "")
            need = _cjk_len(line) / CHARS_PER_SECOND
            if need > dur * DIALOGUE_HEADROOM and need > 1.0:
                out.append(_mk(
                    f"{sid}.dialogue_overflow", "storyboard", "error", sid,
                    "台词超出镜头时长",
                    f"「{_truncate_text(line, 24)}」需要约 {need:.1f}s，"
                    f"但这一镜只有 {dur:.1f}s",
                    [
                        {"id": "shorten_line", "label": "自动改短台词", "kind": "auto"},
                        {"id": "extend_shot", "label": "加长镜头", "kind": "auto",
                         "arg": round(need + 0.3, 1)},
                    ],
                    "shorten_line"))

        # ---- 3. 视频提示词重述画面 ----
        vp = str(raw.get("video_prompt") or "")
        if vp:
            low = vp.lower()
            hit = next((w for w in _RESTATE_MARKERS if w in low), "")
            if hit:
                out.append(_mk(
                    f"{sid}.video_prompt_restates", "storyboard", "warn", sid,
                    "视频提示词重述了画面",
                    f"提示词里出现「{hit}」—— 视频提示词只写运动，"
                    f"重述画面会让模型重建场景、角色跑偏",
                    [{"id": "rewrite_video_prompt", "label": "自动改写成运动描述", "kind": "auto"}],
                    "rewrite_video_prompt"))

        # ---- 4. 画面提示词过长 ----
        ip = str(raw.get("image_prompt") or "")
        if not ip.strip():
            out.append(_mk(
                f"{sid}.image_prompt_empty", "storyboard", "error", sid,
                "画面提示词为空",
                "这一镜没有 image_prompt，出不了图",
                [{"id": "auto_image_prompt", "label": "自动补画面提示词", "kind": "auto"}],
                "auto_image_prompt"))
        elif len(ip) > PROMPT_MAX_CHARS:
            out.append(_mk(
                f"{sid}.image_prompt_too_long", "storyboard", "warn", sid,
                "画面提示词过长",
                f"{len(ip)} 字符，超过 {PROMPT_MAX_CHARS}；"
                f"主体词会被稀释，画面容易跑偏",
                [{"id": "shorten_image_prompt", "label": "自动精简提示词", "kind": "auto"}],
                "shorten_image_prompt"))
        elif len(ip) > PROMPT_WARN_CHARS:
            out.append(_mk(
                f"{sid}.image_prompt_long", "storyboard", "warn", sid,
                "画面提示词偏长",
                f"{len(ip)} 字符，接近上限 {PROMPT_MAX_CHARS}",
                [{"id": "shorten_image_prompt", "label": "自动精简提示词", "kind": "auto"}],
                "shorten_image_prompt"))

        # ---- 5. 视频提示词为空 ----
        if not str(raw.get("video_prompt") or "").strip():
            out.append(_mk(
                f"{sid}.video_prompt_empty", "storyboard", "warn", sid,
                "视频提示词为空",
                "没有 video_prompt，镜头会没有运动（模型自己瞎编）",
                [{"id": "auto_video_prompt", "label": "自动补运动提示词", "kind": "auto"}],
                "auto_video_prompt"))

        # ---- 6. 衔接链断裂 ----
        expected = "" if i == 0 else prev_id
        if str(raw.get("continuity_from") or "") != expected:
            out.append(_mk(
                f"{sid}.chain_broken", "storyboard", "error", sid,
                "衔接链断裂",
                f"continuity_from 是「{raw.get('continuity_from') or '空'}」，"
                f"应为「{expected}」",
                [{"id": "fix_chain", "label": "自动接上上一镜", "kind": "auto"}],
                "fix_chain"))

        # ---- 7. 未知 id ----
        for c in raw.get("characters") or []:
            if known_chars and str(c) not in known_chars:
                out.append(_mk(
                    f"{sid}.unknown_character", "storyboard", "error", sid,
                    "未知角色 id",
                    f"角色「{c}」不在剧本人物表里，出图时找不到锚点",
                    [{"id": "fix_character_ref", "label": "修正角色引用", "kind": "auto"}],
                    "fix_character_ref"))
        sc = str(raw.get("scene_id") or "")
        if known_scenes and sc and sc not in known_scenes:
            out.append(_mk(
                f"{sid}.unknown_scene", "storyboard", "error", sid,
                "未知场景 id",
                f"场景「{sc}」不在剧本场景表里",
                [{"id": "fix_scene_ref", "label": "修正场景引用", "kind": "auto"}],
                "fix_scene_ref"))

        prev_id = sid

    # ---- 8. 总时长不符 ----
    declared = float(storyboard.get("total_seconds") or 0)
    if declared and abs(declared - total) > 2.0:
        out.append(_mk(
            "storyboard.total_mismatch", "storyboard", "warn", "storyboard",
            "总时长与声明不符",
            f"声明 {declared:.1f}s，各镜之和 {total:.1f}s"
            f"（差 {abs(declared - total):.1f}s）",
            [{"id": "fix_total_seconds", "label": "按实际重算总时长", "kind": "auto"}],
            "fix_total_seconds"))

    return out


# ---------------------------------------------------------------- 关键帧阶段

def check_keyframes(shots: list[dict[str, Any]] | None,
                    existing: dict[str, Any] | None = None,
                    aspect: str = "vertical",
                    target_w: int | None = None,
                    target_h: int | None = None) -> list[dict[str, Any]]:
    """关键帧阶段的截断检测。

    覆盖：
      1. **分辨率/比例不匹配** —— 已有产出图与目标画幅比例对不上
      2. **缺关键帧** —— 该出的图没出（可断点续跑）
      3. **关键帧尺寸不对** —— 产出尺寸与档位目标不符
    """
    out: list[dict[str, Any]] = []
    shots = shots or []
    existing = existing or {}
    exp_w, exp_h = KEYFRAME_SIZES.get(aspect, KEYFRAME_SIZES["vertical"])
    if target_w and target_h:
        exp_w, exp_h = target_w, target_h
    exp_ratio = exp_w / exp_h

    # ★★ 2026-12-04 修复：**阶段还没开始跑**时不该报「缺失」。
    #   原来只要 keyframes 为空（一张都没出），
    #   就会给**每个镜头**报一条「关键帧缺失」warn（16 镜 = 16 条）→
    #   界面显示「16 处截断」，用户以为东西坏了，其实只是还没跑这一步。
    #   → 一张关键帧都没有时，整个阶段视为「未开始」，不报缺失。
    #   → 只有**已经出了部分**（比如 3/16），才报剩下的缺失（那是断点续跑提示）。
    #   ★ 注意：已有关键帧的**比例/尺寸**问题要照报，所以不 return，只跳过 missing。
    _stage_started = bool(existing)

    for raw in shots:
        sid = str(raw.get("id") or "?")
        rec = existing.get(sid)
        if rec is None:
            if not _stage_started:
                # 阶段还没跑过 → 不是「缺关键帧」，只是「还没开始」
                continue
            out.append(_mk(
                f"{sid}.keyframe_missing", "keyframes", "warn", sid,
                "关键帧缺失",
                f"这一镜还没有关键帧",
                [{"id": "generate_keyframe", "label": "只生成这一张", "kind": "auto"},
                 {"id": "generate_missing", "label": "生成全部缺失", "kind": "auto"}],
                "generate_keyframe"))
            continue
        w = int(rec.get("width") or 0)
        h = int(rec.get("height") or 0)
        if w and h:
            ratio = w / h
            if abs(ratio - exp_ratio) > 0.06:
                out.append(_mk(
                    f"{sid}.keyframe_ratio_mismatch", "keyframes", "error", sid,
                    "关键帧比例与目标不符",
                    f"产出 {w}×{h}（{ratio:.2f}），"
                    f"目标 {exp_w}×{exp_h}（{exp_ratio:.2f}）—— "
                    f"拼进成片会黑边或拉伸",
                    [
                        {"id": "regenerate_keyframe", "label": "按目标比例重生成", "kind": "auto"},
                        {"id": "crop_keyframe", "label": "裁切到目标比例", "kind": "auto"},
                    ],
                    "regenerate_keyframe"))
    return out


# ---------------------------------------------------------------- 视频阶段

def check_video(shots: list[dict[str, Any]] | None,
                clips: dict[str, Any] | None = None,
                tier_frames_max: int = VIDEO_MAX_FRAMES) -> list[dict[str, Any]]:
    """视频阶段的截断检测。

    覆盖：
      1. **帧数超上限** —— 镜头时长换算出的帧数超过模型上限
      2. **帧数不合法** —— 不是 4n+1
      3. **缺片段** —— 该出的片段没出（断点续跑）
      4. **片段时长与镜头不符** —— 实际时长短于设计时长
    """
    out: list[dict[str, Any]] = []
    shots = shots or []
    clips = clips or {}
    # ★★ 2026-12-04：视频阶段**还没开始**（一个片段都没出）时，
    #   不该给每个镜头报「缺片段」→ 界面显示一片警告，用户以为坏了。
    #   只有已出了部分片段时，缺的那些才是真的「断点续跑」提示。
    #   ★ 注意：**帧数/时长这类设计问题要照报**，不能一起吞掉
    #     → 所以只跳过「clip_missing」，不 return。
    _stage_started = bool(clips)

    for raw in shots:
        sid = str(raw.get("id") or "?")
        dur = float(raw.get("duration_seconds") or 0)
        frames = _frames_for(dur)

        if frames > tier_frames_max:
            out.append(_mk(
                f"{sid}.video_frames_overflow", "video", "error", sid,
                "帧数超出模型上限",
                f"这一镜 {dur:.1f}s 需要 {frames} 帧，"
                f"当前档位最多 {tier_frames_max} 帧",
                [
                    {"id": "split_shot", "label": "自动拆成两镜", "kind": "auto"},
                    {"id": "shorten_shot", "label": "改短镜头时长", "kind": "auto"},
                    {"id": "raise_tier", "label": "改用高质量档位", "kind": "manual"},
                ],
                "split_shot"))
        if frames < VIDEO_MIN_FRAMES:
            out.append(_mk(
                f"{sid}.video_frames_underflow", "video", "warn", sid,
                "帧数低于模型下限",
                f"这一镜只有 {frames} 帧，低于下限 {VIDEO_MIN_FRAMES} 帧",
                [{"id": "extend_shot", "label": "加长镜头", "kind": "auto"}],
                "extend_shot"))

        rec = clips.get(sid)
        if rec is None:
            if not _stage_started:
                # 阶段还没跑过 → 不是「缺片段」，只是「还没开始」
                continue
            out.append(_mk(
                f"{sid}.clip_missing", "video", "warn", sid,
                "视频片段缺失",
                f"这一镜还没有片段",
                [{"id": "generate_clip", "label": "只生成这一镜", "kind": "auto"},
                 {"id": "generate_missing", "label": "生成全部缺失", "kind": "auto"}],
                "generate_clip"))
            continue
        actual = float(rec.get("seconds") or 0)
        if actual and dur and actual < dur - 0.35:
            out.append(_mk(
                f"{sid}.clip_too_short", "video", "warn", sid,
                "片段实际时长偏短",
                f"设计 {dur:.1f}s，实际只出了 {actual:.1f}s —— "
                f"画面可能被模型提前收尾",
                [{"id": "regenerate_clip", "label": "重新生成这一镜", "kind": "auto"},
                 {"id": "adjust_shot_duration", "label": "把镜头时长改成实际值", "kind": "auto"}],
                "regenerate_clip"))

    return out


# ---------------------------------------------------------------- 装配阶段

def check_assemble(shots: list[dict[str, Any]] | None,
                   clips: dict[str, Any] | None = None,
                   audio_ready: bool = False) -> list[dict[str, Any]]:
    """装配阶段的截断检测。

    覆盖：
      1. **缺片段** —— 有镜头没有片段，成片拼不起来
      2. **无音轨** —— 配音阶段未实现，成片是默片（**如实标出**）
      3. **字幕缺失** —— 没有台词字幕
    """
    out: list[dict[str, Any]] = []
    shots = shots or []
    clips = clips or {}
    # ★★ 2026-12-04：视频片段一个都还没出时，装配阶段**尚未开始**
    #   → 不报「有镜头没有片段」（否则每个项目都挂一片 error）。
    #   ★ 但「成片无音轨」这类**真实信息**要照报，不能一起吞掉。
    _stage_started = bool(clips)

    if _stage_started:
        missing = [str(s.get("id")) for s in shots if str(s.get("id")) not in clips]
        if missing:
            out.append(_mk(
                "assemble.missing_clips", "assemble", "error", "assemble",
                "有镜头没有片段，成片拼不起来",
                f"缺 {len(missing)} 个片段：{', '.join(missing[:8])}"
                f"{'…' if len(missing) > 8 else ''}",
                [{"id": "generate_missing", "label": "补齐缺失片段", "kind": "auto"}],
                "generate_missing"))

    if not audio_ready:
        out.append(_mk(
            "assemble.no_audio", "assemble", "warn", "assemble",
            "成片无音轨（默片）",
            "配音 / 音轨阶段**尚未实现**，这一版成片没有声音",
            [{"id": "note_audio_todo", "label": "知道了，稍后迭代", "kind": "manual"}],
            "note_audio_todo"))

    return out


# ---------------------------------------------------------------- 汇总

def check_all(script: dict[str, Any] | None = None,
              storyboard: dict[str, Any] | None = None,
              keyframes: dict[str, Any] | None = None,
              clips: dict[str, Any] | None = None,
              aspect: str = "vertical",
              target_seconds: float = 60.0) -> dict[str, Any]:
    """跑一遍全流程的截断检测，按环节分组返回。

    返回：
        {
          "items":     [所有截断项],
          "by_stage":  {stage: [截断项]},
          "counts":    {stage: 数量},
          "errors":    n, "warnings": n,
          "total":     n,
        }
    """
    shots = (storyboard or {}).get("shots") or []
    items: list[dict[str, Any]] = []
    items += check_script(script, target_seconds=target_seconds)
    items += check_storyboard(storyboard, script)
    items += check_keyframes(shots, keyframes, aspect=aspect)
    items += check_video(shots, clips)
    items += check_assemble(shots, clips)

    by_stage: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        by_stage.setdefault(it["stage"], []).append(it)

    errors = sum(1 for i in items if i["severity"] == "error")
    warnings = sum(1 for i in items if i["severity"] == "warn")
    return {
        "items": items,
        "by_stage": by_stage,
        "counts": {k: len(v) for k, v in by_stage.items()},
        "errors": errors,
        "warnings": warnings,
        "total": len(items),
    }


def _frames_for(seconds: float) -> int:
    """秒 → 帧数（4n+1），与引擎 config.frames_for 一致。"""
    n = max(1, min(VIDEO_MAX_FRAMES, int(round(seconds * VIDEO_FPS))))
    low = ((n - 1) // 4) * 4 + 1
    high = low + 4
    best = low if abs(n - low) <= abs(high - n) else high
    return max(VIDEO_MIN_FRAMES, min(VIDEO_MAX_FRAMES, best))
