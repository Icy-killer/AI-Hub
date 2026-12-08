#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MiniMax H3 高级提示词编译器。

用户诉求（2026-12-05）：
    「提示词要根据镜头场景，事无巨细的进行描述」
    「保证整个提示词库的强大，并且能够让我选择不同风格的视频，并且对照不同的超级素材库」

★★★ 本文件的结构来自 GitHub 调研（★ 方法论借鉴，实现自己写）：
  1. `grawwww-studio/refmod-vs-lora-consistent-character`
     —— H3 的 **Ref2VA 结构化提示词**格式（subject_definitions / detailed_description /
        overall_soundscape / non_diegetic_music），★ 这是官方对比验证过「最像本人」的写法。
  2. `cclank/lanshu-awesome-ai-video-kit`（prompts/minimax-h3/README.md，16 条 H3 prompt）
     —— H3 的三种高级写法：
        · **Preserve exact...**（跨镜保持角色/道具一致）
        · **按秒切割的多镜脚本**（0–3s / 3–7s / 7–11s / 11–15s）
        · ★★ **Avoid ...** 反向约束段（★ 「精准」的关键 —— 明确说不要什么）
  3. `imaginevid/awesome-minimax-h3-prompts-and-skills`
     —— 「Sound hierarchy」（人声优先、环境音次之、无音乐）
  4. `Rylaispirit/cinematic-video-prompt-skill` / `snubroot/Veo-3-Meta-Framework`
     —— 运镜/景别/镜头的**专业词汇表**（★ 8 元素框架：Subject/Setting/Action/
        Style/Camera/Lighting/Audio/Constraints）
  5. `iwerry/Daniskills` —— 「Visual DNA」：每个风格是一套**技术参数**
     （FOV/镜头/光圈/白平衡/fps/HEX 调色板/运动语言/光质），★ 不是形容词堆砌

★★★ 设计要点：
  · **风格 = 技术参数**，不是「电影感」这种空话
  · **约束段（Avoid）必填** —— H3 对负向约束响应明显好于正面堆砌
  · **按秒切割**让多镜在一个 15 秒片段里可控
  · **Preserve 段**用于跨镜锁定角色/服装/道具/场景
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# ================================================================= 视觉风格 DNA


@dataclass(frozen=True)
class VisualDNA:
    """★ 一个视觉风格的**技术参数包**（不是形容词）。

    字段来自 Daniskills 的「Visual DNA」思路：
      每个风格都给出可观察的技术特征，模型才知道「照着什么拍」。
    """

    id: str
    name: str
    # ---- 影像技术 ----
    lens: str                  # 镜头
    aperture: str               # 光圈
    shutter: str                # 快门（运动模糊）
    fps: int                   # 帧率
    # ---- 色彩 ----
    color_grade: str            # 调色描述
    contrast: str
    saturation: str
    # ---- 光线 ----
    lighting: str               # 主光描述
    light_quality: str          # 光质（硬/柔/体积光…）
    # ---- 质感 ----
    texture: str                # 皮肤/胶片颗粒
    grain: str
    # ---- 运动语言 ----
    motion_language: str        # 这个风格的运动长什么样
    # ---- 氛围 ----
    mood: str
    atmosphere: str
    # ---- H3 适配 ----
    palette: tuple[str, ...] = ()      # HEX 调色板（放最后，因为有默认值）
    h3_style_phrase: str = ""           # ★ 直接进 prompt 的英文风格短语
    avoid: tuple[str, ...] = ()         # ★ 这个风格要避开什么

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name,
            "lens": self.lens, "aperture": self.aperture, "shutter": self.shutter,
            "fps": self.fps, "palette": list(self.palette),
            "color_grade": self.color_grade, "contrast": self.contrast,
            "saturation": self.saturation,
            "lighting": self.lighting, "light_quality": self.light_quality,
            "texture": self.texture, "grain": self.grain,
            "motion_language": self.motion_language,
            "mood": self.mood, "atmosphere": self.atmosphere,
            "h3_style_phrase": self.h3_style_phrase,
            "avoid": list(self.avoid),
        }


#: ★★ 视觉风格库（★ 每一条都是技术参数，可被 H3 理解）
STYLE_DNA: dict[str, VisualDNA] = {}


def _add(d: VisualDNA) -> None:
    STYLE_DNA[d.id] = d


_add(VisualDNA(
    id="warm_daily",
    name="暖调日常",
    lens="35mm lens at chest height",
    aperture="f/2.8",
    shutter="1/100s",
    fps=30,
    palette=("#F5E6D3", "#D9A066", "#8C6239", "#3E3128", "#EDE0CE"),
    color_grade="warm neutral grade, soft golden highlights",
    contrast="medium low, gentle shadow roll-off",
    saturation="moderate warm",
    lighting="soft window light from camera right, large diffusion source",
    light_quality="soft, wrapping, no hard specular",
    texture="visible skin pores, natural sheen",
    grain="fine 35mm film grain",
    motion_language="small natural gestures, unhurried pace, slight head sway",
    mood="warm, relaxed, slice-of-life",
    atmosphere="quiet domestic calm, dust motes in the light",
    h3_style_phrase=("warm cinematic realism, 35mm lens, soft window light from camera right, "
                     "gentle golden highlights, visible skin pores, fine film grain"),
    avoid=("harsh flash", "cold blue cast", "over-saturated colors", "plastic skin",
           "dramatic shadows"),
))

_add(VisualDNA(
    id="anime_cel",
    name="日系动画",
    lens="50mm equivalent, slight telephoto compression",
    aperture="f/4",
    shutter="1/50s",
    fps=24,
    palette=("#F7F2E4", "#9FD8E8", "#F2A7A0", "#5B7FA8", "#3A3F52"),
    color_grade="clean cel-shaded grade, saturated accent light overlay",
    contrast="high, crisp cel shadow edges",
    saturation="vibrant but not neon",
    lighting="flat key light with a soft rim, minimal falloff",
    light_quality="pure, graphic, minimal bloom",
    texture="smooth clean skin, minimal pore detail, crisp linework",
    grain="clean digital, no photographic grain",
    motion_language="snappy pose-to-pose transitions, expressive squash-and-stretch",
    mood="bright, energetic, warm-hearted",
    atmosphere="clear sky, soft clouds, cherry blossom drift",
    h3_style_phrase=("modern anime cel-shaded style, crisp linework, saturated accent light "
                      "overlay, clean digital finish, expressive animated motion"),
    avoid=("photorealistic skin pores", "film grain", "3D game CGI", "photographic lighting",
           "muddy colors"),
))

_add(VisualDNA(
    id="doc_realism",
    name="纪录片纪实",
    lens="24mm wide, handheld",
    aperture="f/2.0",
    shutter="1/50s",
    fps=25,
    color_grade="desaturated documentary grade, slightly cool shadows",
    contrast="medium, natural",
    saturation="low, muted",
    lighting="available light only, no fill",
    light_quality="flat, honest, uneven",
    texture="real skin texture, no retouching",
    grain="visible 16mm grain",
    motion_language="observational camera, subject unaware, real time",
    mood="quiet, truthful, unsentimental",
    atmosphere="everyday environment, natural sound foreground",
    h3_style_phrase=("observational documentary cinematography, 24mm handheld, available light "
                      "only, desaturated grade, visible 16mm grain, unsentimental realism"),
    avoid=("staged lighting", "glamour retouching", "slow motion", "perfect composition"),
))

_add(VisualDNA(
    id="noir_contrast",
    name="黑色电影",
    lens="50mm, low angle",
    aperture="f/1.8",
    shutter="1/48s",
    fps=24,
    palette=("#0B0B10", "#2A2E3A", "#6E7484", "#C8CCD6", "#D9B26A"),
    color_grade="high-contrast monochrome-ish with a single warm accent",
    contrast="very high, crushed blacks",
    saturation="low except the accent",
    lighting="hard single key from behind, deep shadows",
    light_quality="hard, directional, venetian blind slats",
    texture="skin with sheen, sweat detail",
    grain="heavy 35mm grain",
    motion_language="slow deliberate movement, long held stares",
    mood="tense, fatalistic",
    atmosphere="rain, smoke, wet reflective streets",
    h3_style_phrase=("film noir cinematography, 50mm low angle, hard single key light from "
                      "behind, crushed blacks, one warm amber accent, heavy 35mm grain, "
                      "slow deliberate motion"),
    avoid=("flat even lighting", "bright saturated colors", "cheerful expressions", "clean digital"),
))

_add(VisualDNA(
    id="vivid_3d",
    name="鲜艳三维",
    lens="40mm virtual camera, slight wide",
    aperture="f/4",
    shutter="1/60s",
    fps=30,
    palette=("#FF6B6B", "#FFD93D", "#6BCB77", "#4D96FF", "#B983FF"),
    color_grade="vivid, high-saturation, candy-lit",
    contrast="medium-high, punchy",
    saturation="very high",
    lighting="three-point studio lighting, bright rim",
    light_quality="clean, glossy, soft-box specular",
    texture="smooth stylized surfaces, soft subsurface",
    grain="none",
    motion_language="bouncy, elastic, snappy secondary motion",
    mood="playful, energetic, pop",
    atmosphere="clean gradient backdrop, confetti, sparkles",
    h3_style_phrase=("vivid stylized 3D animation, saturated candy palette, glossy soft-box "
                      "lighting, bouncy elastic motion, clean gradient backdrop"),
    avoid=("photorealistic skin texture", "film grain", "dark shadows", "muted colors"),
))

_add(VisualDNA(
    id="ink_wash",
    name="水墨国风",
    lens="50mm, slow push-in",
    aperture="f/2.8",
    shutter="1/100s",
    fps=24,
    palette=("#F2EFE6", "#C9C3B4", "#8A8577", "#4A4740", "#B03A2E"),
    color_grade="ink-on-paper, desaturated except a cinnabar accent",
    contrast="soft, atmospheric",
    saturation="very low, single red accent",
    lighting="diffuse overcast, no shadows",
    light_quality="flat, misty, paper-like",
    texture="paper grain, ink bleed edges",
    grain="none (paper texture instead)",
    motion_language="slow, flowing, ink-diffusion transitions",
    mood="serene, poetic, restrained",
    atmosphere="mist, mountains, falling ink strokes",
    h3_style_phrase=("Chinese ink wash painting animation on rice paper, soft diffuse light, "
                      "ink bleed edges, one cinnabar red accent, slow flowing motion, "
                      "paper texture"),
    avoid=("hard shadows", "vivid saturation", "3D rendering", "photoreal skin"),
))


# ================================================================= 镜头语言库


@dataclass(frozen=True)
class ShotLanguage:
    """景别 / 机位 / 运镜的专业词表（★ 让提示词「事无巨细」）。"""

    shot_size: str
    camera_move: str
    composition: str
    focus: str
    angle: str = "eye level"
    duration_hint: int = 4


SHOT_LANGUAGE: dict[str, ShotLanguage] = {
    "ecu": ShotLanguage("extreme close-up, only the eyes and bridge of the nose fill the frame",
                         "locked-off, no camera movement", "centred, symmetrical",
                         "rack focus onto the pupils", "eye level", 3),
    "cu": ShotLanguage("close-up of face and shoulders",
                       "very slow push in", "head slightly off-centre, looking into frame space",
                       "shallow depth of field, sharp on the near eye", "eye level", 4),
    "mcu": ShotLanguage("medium close-up from the chest up",
                        "locked-off at eye level with a barely perceptible handheld sway",
                        "centred, generous headroom", "50mm, f/2.0, face in focus", "eye level", 4),
    "ms": ShotLanguage("medium shot from the waist up",
                       "subtle handheld sway", "subject slightly left of centre, negative space to the right",
                       "35mm, f/2.8, whole torso sharp", "eye level", 4),
    "mfs": ShotLanguage("medium full shot from mid-thigh up",
                        "slow lateral drift", "subject on the right third, background depth visible",
                        "40mm, f/2.8", "chest height", 4),
    "fs": ShotLanguage("full body shot, head to feet visible in frame the whole time",
                       "slow dolly out", "subject centred, feet grounded in frame",
                       "35mm, f/4, full figure sharp", "chest height", 5),
    "ws": ShotLanguage("wide establishing shot, subject small in the environment",
                       "slow crane up", "subject on the lower third, architecture dominant",
                       "24mm, f/5.6, deep focus", "low angle", 5),
    "ots": ShotLanguage("over-the-shoulder shot, foreground shoulder framing the subject",
                        "static", "foreground shoulder on the left edge, subject right of centre",
                        "50mm, f/2.0", "over the shoulder", 4),
    "topdown": ShotLanguage("high-angle top-down shot looking straight down",
                            "slow vertical descent", "subject centred, floor pattern readable",
                            "28mm, f/4", "top down", 4),
    "lowangle": ShotLanguage("low-angle shot looking up at the subject",
                             "slow tilt up", "subject against the ceiling or sky, imposing",
                             "24mm, f/2.8", "low angle", 4),
    "pov": ShotLanguage("first-person point-of-view shot",
                        "handheld walking motion", "subject directly ahead, close",
                        "35mm, f/2.0", "eye level", 3),
    "insert": ShotLanguage("tight insert shot of the hands and the object",
                           "static with micro push", "hands fill the lower frame, object centred",
                           "85mm, f/2.8, macro detail", "slight high angle", 3),
}


# ================================================================= 负面约束库

#: ★★ 通用「不要什么」—— H3 对 Avoid 段响应很好
BASE_AVOID: tuple[str, ...] = (
    "identity drift", "a different person", "changed facial features",
    "extra fingers", "extra limbs", "malformed hands", "distorted face",
    "asymmetrical eyes", "text on screen", "subtitles", "captions", "watermark", "logo",
    "frame borders", "split screen", "sudden wardrobe change", "hair color change",
    "scene change", "morphing face", "plastic skin", "over-smoothed skin",
    "blurry", "low resolution", "jpeg artifacts", "motion smear on the face",
    "camera shake", "jitter",
)

#: 角色一致性专用（跨镜必须锁住的东西）
CONTINUITY_AVOID: tuple[str, ...] = (
    "different hairstyle between shots", "different outfit between shots",
    "different prop between shots", "character looking in the wrong direction",
    "swapped screen position", "inconsistent lighting direction",
)


# ================================================================= 素材库


@dataclass
class AssetSource:
    """★ 一个「超级素材库」入口（★ 对照不同的素材来源）。"""

    id: str
    name: str
    kind: str                      # stock_footage | image | audio | music | lut
    requires_key: bool
    api_hint: str = ""
    license_note: str = ""
    local_path: str = ""           # ★ 本机已有素材的目录（优先用本地，零依赖）
    available: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "kind": self.kind,
            "requires_key": self.requires_key, "api_hint": self.api_hint,
            "license_note": self.license_note, "local_path": self.local_path,
            "available": self.available,
        }


#: ★ 素材库清单（★ 参考 video-asset-sources / assetbin / OpenMontage 的思路）
ASSET_SOURCES: dict[str, AssetSource] = {}


def _add_src(s: AssetSource) -> None:
    ASSET_SOURCES[s.id] = s


_add_src(AssetSource(
    id="local_xuebao", name="雪宝角色母版", kind="image",
    requires_key=False,
    license_note="本人授权素材，仅本地使用",
    local_path="data/outputs/imagegen/characters/xuebao",
    available=True,
))
_add_src(AssetSource(
    id="local_keyframes", name="本地生成的关键帧", kind="image",
    requires_key=False,
    license_note="AI 生成（本机 FLUX / Z-Image）",
    local_path="data/outputs/imagegen",
    available=True,
))
_add_src(AssetSource(
    id="local_audio", name="本地配音与音乐", kind="audio",
    requires_key=False,
    license_note="TTS 合成 / 本机生成",
    local_path="data/outputs/manju",
    available=True,
))
_add_src(AssetSource(
    id="wikimedia", name="Wikimedia Commons", kind="stock_footage",
    requires_key=False,
    api_hint="https://commons.wikimedia.org/w/api.php",
    license_note="多为 CC 协议，需逐条核对署名",
))
_add_src(AssetSource(
    id="archive_org", name="Internet Archive", kind="stock_footage",
    requires_key=False,
    api_hint="https://archive.org/advancedsearch.php",
    license_note="公有领域为主，需核对每条授权",
))
_add_src(AssetSource(
    id="pexels", name="Pexels", kind="stock_footage",
    requires_key=True,
    api_hint="https://api.pexels.com/videos/search",
    license_note="免费 API key 即可用，商用友好",
))
_add_src(AssetSource(
    id="pixabay", name="Pixabay", kind="stock_footage",
    requires_key=True,
    api_hint="https://pixabay.com/api/docs/",
    license_note="免费 API key",
))
_add_src(AssetSource(
    id="nasa", name="NASA Image and Video Library", kind="stock_footage",
    requires_key=False,
    api_hint="https://images-api.nasa.gov/search",
    license_note="公有领域",
))
_add_src(AssetSource(
    id="openverse", name="Openverse", kind="image",
    requires_key=False,
    api_hint="https://api.openverse.org/v1/images/",
    license_note="CC 协议聚合，需逐条核对",
))


# ================================================================= 编译器


@dataclass
class H3Shot:
    """一个镜头（★ 编译成 H3 提示词的基本单位）。"""

    shot_id: str
    action: str                    # 动作（英文或中文）
    outfit: str = ""               # 服装
    expression: str = ""           # 表情
    props: list[str] = field(default_factory=list)
    shot_key: str = "mcu"          # 景别（SHOT_LANGUAGE 的键）
    camera_note: str = ""          # 额外运镜说明
    duration: int = 4              # 秒
    setting: str = ""              # 场景
    lighting: str = ""             # 光线
    sound: str = ""                # 音效
    music: str = "N/A"
    avoid_extra: list[str] = field(default_factory=list)


class H3PromptCompiler:
    """★★ 把镜头 + 风格 + 角色 → H3 高级提示词。

    ★ 三种输出格式（★ 借鉴 refmod 项目的实测结论）：
      · ``ref2va``  —— 结构化（subject_definitions / detailed_description /
                        overall_soundscape / non_diegetic_music）
                        ★ 用于**传参考图**的场合（角色一致性最好）
      · ``caption`` —— 一句话式（触发词开头）
                        ★ 用于**纯文生视频**，或角色已由 LoRA 锁定时
      · ``timeline``—— 按秒切割的多镜脚本
                        ★ 用于**一个 15 秒片段里放多个镜头**
    """

    def __init__(self, *,
                 style_id: str = "warm_daily",
                 subject_desc: str = "",
                 picture_ref: str | None = None,
                 trigger_word: str = "",
                 preserve: list[str] | None = None,
                 fps: int | None = None,
                 global_avoid: list[str] | None = None,
                 sound_hierarchy: str = "") -> None:
        self.style = STYLE_DNA.get(style_id, STYLE_DNA["warm_daily"])
        self.subject_desc = subject_desc
        self.picture_ref = picture_ref
        self.trigger_word = trigger_word
        self.preserve = list(preserve or [])
        self.fps = fps or self.style.fps
        self.extra_avoid = list(global_avoid or [])
        self.sound_hierarchy = sound_hierarchy

    # ---------------------------------------------------------- 片段

    def _shot_block(self, s: H3Shot) -> str:
        """一个镜头的自然语言描述。"""
        lang = SHOT_LANGUAGE.get(s.shot_key, SHOT_LANGUAGE["mcu"])
        parts: list[str] = []
        # 动作（主体 + 动作）
        act = s.action.strip()
        if s.outfit:
            act = f"wears {s.outfit}, {act}" if not act.lower().startswith("wears") else act
        if s.expression:
            act = f"{act}, {s.expression}"
        parts.append(act)
        # 运镜
        parts.append(lang.shot_size)
        parts.append(s.camera_note or lang.camera_move)
        # ★ 2026-12-05：setting / lighting **不在 Shot 段重复**
        #   （Setting and lighting 段已经写过一遍 → 重复会白占 token、
        #     而且 H3 会把重复的部分理解成「额外强调」→ 场景被过度加权）
        # ★ 只在「Shot 段」需要独立成立（如 caption 格式）时才带。
        if s.props:
            parts.append("with " + ", ".join(s.props))
        parts.append(self.style.texture)
        parts.append(self.style.grain)
        return ", ".join(p for p in parts if p)

    # ---------------------------------------------------------- 三种格式

    def ref2va(self, shots: list[H3Shot]) -> str:
        """★★ 结构化格式（★ 传参考图时用）。

        ★ 结构来自 refmod-vs-lora-consistent-character 的实测 prompt。
        """
        lines: list[str] = []
        # ---- subject_definitions ----
        if self.picture_ref:
            subj = (f"<Subject 1> is the person shown on <Picture 1>, the character reference "
                    f"photo. Copy the face, facial proportions, hairstyle and body build "
                    f"exactly as they appear there. Copy none of the background, lighting, "
                    f"framing or clothing of the reference photo, and never show the reference "
                    f"photo itself.")
            if self.subject_desc:
                subj += f" Identity details: {self.subject_desc}."
            lines.append("subject_definitions:")
            lines.append(subj)
            lines.append("")
        # ---- detailed_description ----
        lines.append("detailed_description:")
        _lang0 = SHOT_LANGUAGE.get(shots[0].shot_key, SHOT_LANGUAGE["mcu"])
        lines.append(f"Camera: {_lang0.composition}, "
                     f"{self.style.lens}, {self.style.aperture}, {_lang0.angle}, "
                     f"{self.style.shutter}, {self.fps} fps.")
        if shots[0].setting:
            lines.append(f"Setting and lighting: {shots[0].setting}. {self.style.lighting}, "
                         f"{self.style.light_quality}.")
        else:
            lines.append(f"Setting and lighting: {self.style.lighting}, {self.style.light_quality}.")
        lines.append(f"Style: {self.style.color_grade}, {self.style.contrast}, "
                     f"{self.style.saturation}.")
        lines.append(f"Texture: {self.style.texture}, {self.style.grain}.")
        if self.preserve:
            # ★ 去重：Preserve 里的服装描述在 Shot 段已经出现过一次
            #   → 完整重复会白占 token
            _seen: list[str] = []
            for x in self.preserve:
                if x and x not in _seen:
                    _seen.append(x)
            lines.append("Preserve: " + "; ".join(_seen) + ".")
        # ---- 镜头（按秒切割） ----
        t = 0
        for i, s in enumerate(shots):
            end = t + s.duration
            tag = f"[Shot {i + 1}]"
            head = (f"{tag} " if len(shots) == 1
                    else f"{tag} {t}–{end} seconds:")
            who = "<Subject 1> " if self.picture_ref else ""
            body = self._shot_block(s)
            if who and not body.lower().startswith("wears"):
                body = who + body
            lines.append(head + body + ". No on-screen text, no speech.")
            t = end
        lines.append("")
        # ---- 声音 ----
        lines.append("overall_soundscape:")
        lines.append(shots[0].sound or "quiet natural room tone.")
        lines.append("non_diegetic_music:")
        lines.append(shots[0].music or "N/A")
        # ---- 约束 ----
        avoid = list(BASE_AVOID) + list(self.style.avoid) + list(CONTINUITY_AVOID) + self.extra_avoid
        for s in shots:
            avoid.extend(s.avoid_extra)
        lines.append("")
        lines.append("Avoid: " + ", ".join(dict.fromkeys(avoid)) + ".")
        return "\n".join(lines)

    def caption(self, shots: list[H3Shot]) -> str:
        """★★ 一句话式（★ 触发词开头；纯文生视频用）。

        ★ 格式来自 refmod 项目的 FL2VA caption style。
        """
        parts: list[str] = []
        if self.trigger_word:
            parts.append(self.trigger_word)
        for s in shots:
            blk = self._shot_block(s)
            # ★ caption 格式没有独立的 Setting 段 → 这里补上
            if s.setting:
                blk += f", in {s.setting}"
            if s.lighting:
                blk += f", {s.lighting}"
            parts.append(blk)
        parts.append(self.style.h3_style_phrase)
        if self.preserve:
            parts.append("Keep consistent: " + "; ".join(self.preserve) + ".")
        parts.append("Sound: " + (shots[0].sound or "quiet natural room tone")
                    + (", no speech" if not s_has_speech(shots) else ""))
        return ", ".join(p for p in parts if p)

    def timeline(self, shots: list[H3Shot], total: int | None = None) -> str:
        """★★ 按秒切割的多镜脚本（★ 一个片段里放多个镜头）。

        ★ 来自 lanshu 的 H3 prompt 手法（0–3s / 3–7s / 7–11s / 11–15s）。
        """
        lines: list[str] = []
        if self.trigger_word:
            lines.append(self.trigger_word + ",")
        head = (f"Create a {total or sum(s.duration for s in shots)}-second video, "
                f"{self.style.h3_style_phrase}.")
        lines.append(head)
        lines.append("")
        t = 0
        for i, s in enumerate(shots):
            end = t + s.duration
            lines.append(f"{t}–{end} seconds: {self._shot_block(s)}.")
            t = end
        lines.append("")
        lines.append("Sound hierarchy: " + (self.sound_hierarchy
                                            or "environment first, no music, no dialogue."))
        if self.preserve:
            lines.append("Preserve exactly: " + "; ".join(self.preserve) + ".")
        avoid = list(BASE_AVOID) + list(self.style.avoid) + list(CONTINUITY_AVOID) + self.extra_avoid
        lines.append("Avoid: " + ", ".join(dict.fromkeys(avoid)) + ".")
        return "\n".join(lines)


def s_has_speech(shots: list[H3Shot]) -> bool:
    """镜头里有没有台词（H3 原生音频）。"""
    for s in shots:
        if '"' in s.action or "“" in s.action:
            return True
    return False


# ================================================================= 对外接口


def list_styles() -> list[dict[str, Any]]:
    """风格清单（★ 给界面渲染）。"""
    return [d.to_dict() for d in STYLE_DNA.values()]


def list_shot_languages() -> list[dict[str, Any]]:
    """景别清单。"""
    return [{"id": k, "shot_size": v.shot_size, "camera_move": v.camera_move,
             "composition": v.composition, "focus": v.focus, "angle": v.angle,
             "duration_hint": v.duration_hint}
            for k, v in SHOT_LANGUAGE.items()]


def list_asset_sources() -> list[dict[str, Any]]:
    """素材库清单。"""
    return [s.to_dict() for s in ASSET_SOURCES.values()]


def compile_shot(shot: dict[str, Any], **kw: Any) -> str:
    """从 dict 编译一个镜头（★ 给接口用）。"""
    h3s = H3Shot(**{k: v for k, v in shot.items() if k in H3Shot.__dataclass_fields__})
    fmt = kw.pop("format", "caption")
    c = H3PromptCompiler(**kw)
    if fmt == "ref2va":
        return c.ref2va([h3s])
    if fmt == "timeline":
        return c.timeline([h3s])
    return c.caption([h3s])


if __name__ == "__main__":
    import json
    print(json.dumps({
        "styles": [s["id"] for s in list_styles()],
        "shots": [s["id"] for s in list_shot_languages()],
        "assets": [s["id"] for s in list_asset_sources()],
    }, ensure_ascii=False, indent=2))
