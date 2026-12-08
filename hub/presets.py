#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""贾虎 AI 工作台 · **共享档位定义**（本地生图 / 本地漫剧共用）。

用户不要看「Z-Image Turbo 8 步」「FLUX 25 步」这种技术参数，
只想知道「大概要等多久」「出来是什么质量」。

★★ 2026-12-07 用户明确要求：「**我就是要一高一低两档的**」
   ⇒ 出图档位从三档（极速/标准/极高标准）**收敛成两档**：

       低档 swift  ~2 分钟/张    预览级    Z-Image Turbo 8 步
       高档 high   ~8 分钟/张    成稿级    FLUX.1-dev F16 GGUF 25 步

   ★ 高档的**硬要求**：人物出图**必须**强制启用
     「身份 LoRA + 触发词 + 参考图 + 分层提示词 + anti-drift 负面」
     —— 不给用户「关掉一致性」的选项（见 ``character_consistency`` 字段）。
   ★ 低档**也保留**人物一致性（程度可低），不能完全放弃。

界面上只显示「档位名 + 预估时间 + 质量说明」；
底层模型/步数折叠在「技术详情」里（``tech`` 字段）。

预估时间**来自本机实测**，不是拍脑袋：
  - Z-Image 1024²  ≈ 198 秒
  - FLUX 25 步 1024² ≈ 456 秒
  - FLUX F16 GGUF 768² ≈ 227 秒（标准档 FP8 184 秒），锐度约 1.23 倍
  - 关键帧 832×1200 ≈ 5 分钟/张
  - 视频 4 分钟/镜（Wan2.2 4 步 Turbo，832×480）

⚠️ 本文件是**纯数据 + 纯函数**，不 import 任何模块，
这样「本地生图」和「本地漫剧」都能安全引用，不会互相牵扯。
"""
from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------- 档位定义

#: ★★ 人物一致性档（用户诉求：「人物出图要严格对照一致」）
#:
#:   "high"  → 强制全套身份机制，**不接受请求层关掉**
#:   "basic" → 保留参考图 + 触发词，但强度可降（草稿档）
#:
#: ★ 为什么做成「档位的一部分」而不是独立开关：
#:   上一轮实测里，用户一旦能关掉参考图/LoRA，就会生成出「不像」的人物，
#:   然后问「为什么不像」。⇒ 一致性是**档位的承诺**，不是可选项。
CHARACTER_CONSISTENCY = {
    "high": {
        "level": "high",
        "label": "人物一致性：高",
        # ★ 强制项：高档**必须**全部开启
        "force_lora": True,
        "force_trigger_word": True,
        "force_ref_image": True,
        "force_layered_prompt": True,
        "force_anti_drift_negative": True,
        "ip_scale": 0.65,
        "lora_strength": 1.0,
        "uso_strength": 0.0,
    },
    "basic": {
        "level": "basic",
        "label": "人物一致性：基础",
        "force_lora": True,
        "force_trigger_word": True,
        "force_ref_image": False,   # ★ 低档允许不传参考图（省时间）
        "force_layered_prompt": True,
        "force_anti_drift_negative": True,
        "ip_scale": 0.60,
        "lora_strength": 1.0,
        "uso_strength": 0.0,
    },
}

#: 出图档位（本地生图 · 文生图/专人专图/修图/工作流 与 漫剧关键帧共用）
#:
#: ★★ 2026-12-07：**只有两档**（swift / high）。用户原话「我就是要一高一低两档的」。
#:   原来的 standard / ultra 保留在 ``LEGACY_IMAGE_TIERS`` 里**仅供回退**，
#:   但**不再出现在界面下拉里**。
IMAGE_TIERS: dict[str, dict[str, Any]] = {
    "swift": {
        "id": "swift",
        "name": "低档",
        "minutes": 2,
        "minutes_max": 4,
        "time_label": "约 2 分钟/张",
        "quality": "预览",
        "quality_desc": "快、便宜。够看构图和光影，细节会糊，不适合直接交付",
        "engine": "zimage",
        "steps": 8,
        "cfg": 4.0,
        "model_id": "unet:z_image_turbo_int8_convrot.safetensors",
        "model_label": "Z-Image Turbo（8 步蒸馏）",
        "license": "Apache-2.0 · 可商用",
        "weight_dtype": "default",
        "supports_ref": True,
        "note": "本机实测 1024² 约 198 秒",
        "width": 1024,
        "height": 1024,
        # ★ 人物一致性：低档也有（基础级），但允许不传参考图
        "character_consistency": "basic",
        "consistency_label": "人物一致性：基础",
    },
    "high": {
        "id": "high",
        "name": "高档",
        "minutes": 8,
        "minutes_max": 12,
        "time_label": "约 8 分钟/张",
        "quality": "成稿",
        "quality_desc": "清晰、人物严格对照一致。正式出图、人物立绘与封面用这一档",
        # ★★ 最高质量档 = FLUX.1-dev **F16 GGUF**（本机实际装了 22.7GB 的
        #   flux1-dev-F16.gguf，走 UnetLoaderGGUF）
        #   ★ 原来指向的 flux1-dev-fp16.safetensors **本机根本没装** → 静默降级
        "engine": "flux_f16",
        "steps": 25,
        "cfg": 1.0,
        "model_id": "unet:flux1-dev-F16.gguf",
        "model_label": "FLUX.1-dev F16 GGUF（25 步 · 22.7GB）",
        "license": "非商用权重 · 商用请切 Z-Image",
        "supports_ref": True,
        "note": "本机实测 768² 约 227 秒（标准档 184 秒）；锐度约 1.23 倍",
        # ★★ 高分辨率：用户诉求「图片我甚至需要做到 4K 高清的」
        #   —— 但 FLUX 的**有效细节**在 1024~1536 就饱和了，
        #   再往上只是插值变大。所以高档给 1408×1984（竖版人物）
        #   / 1536×1536（方图），再靠后期放大补到 4K。
        "width": 1536,
        "height": 1536,
        "upscale_to": 4096,          # ★ 出图后放大到 4K
        # ★★ 人物一致性：**高档的硬要求**
        "character_consistency": "high",
        "consistency_label": "人物一致性：高",
    },
}

#: ★ 旧的三档定义 —— **保留但不再展示**（回退用）
LEGACY_IMAGE_TIERS: dict[str, dict[str, Any]] = {
    "standard": {
        "id": "standard",
        "name": "标准",
        "minutes": 4,
        "minutes_max": 6,
        "time_label": "约 3 分钟/张",
        "quality": "成稿",
        "quality_desc": "写实细节到位，日常交付用这一档",
        "engine": "flux",
        "steps": 24,
        "cfg": 1.0,
        "model_id": "checkpoint:flux1-dev-fp8.safetensors",
        "model_label": "FLUX.1-dev FP8（24 步）",
        "license": "非商用权重 · 商用请切 Z-Image",
        "supports_ref": True,
        "note": "本机实测 25 步 1024² 约 456 秒",
        "width": 1024,
        "height": 1024,
        "character_consistency": "basic",
        "consistency_label": "人物一致性：基础",
        "legacy": True,
    },
    "ultra": {
        "id": "ultra",
        "name": "极高标准",
        "minutes": 4,
        "minutes_max": 6,
        "time_label": "约 4 分钟/张",
        "quality": "电影级",
        "quality_desc": "最高保真，适合封面与主视觉",
        "engine": "flux_f16",
        "steps": 25,
        "cfg": 1.0,
        "model_id": "unet:flux1-dev-F16.gguf",
        "model_label": "FLUX.1-dev F16 GGUF（25 步 · 22.7GB）",
        "license": "非商用权重 · 商用请切 Z-Image",
        "supports_ref": True,
        "note": "本机实测 768² 约 227 秒",
        "width": 1024,
        "height": 1024,
        "character_consistency": "high",
        "consistency_label": "人物一致性：高",
        "legacy": True,
    },
}

#: 视频档位（漫剧镜头专用）
VIDEO_TIERS: dict[str, dict[str, Any]] = {
    "swift": {
        "id": "swift",
        "name": "极速",
        "minutes": 2,
        "minutes_max": 3,
        "time_label": "约 2 分钟/镜",
        "quality": "预览",
        "quality_desc": "动作到位，细节有涂抹感，先看节奏",
        "engine": "comfy_wan",
        "steps": 4,
        "cfg": 1.0,
        "sampler": "uni_pc",
        "scheduler": "simple",
        "lora": "LoRAs/Wan22-Turbo/Wan22_TI2V_5B_Turbo_lora_rank_64_fp16.safetensors",
        "lora_strength": 1.0,
        "width": 832,
        "height": 480,
        "model_id": "unet:wan2.2_ti2v_5B_fp16.safetensors",
        "model_label": "Wan2.2 TI2V-5B + Turbo 4 步 LoRA",
        "license": "Apache-2.0 · 可商用",
        "note": "实测约 187 秒/步 × 4 步",
        "supports_audio": False,
    },
    "standard": {
        "id": "standard",
        "name": "标准",
        "minutes": 4,
        "minutes_max": 6,
        "time_label": "约 4 分钟/镜",
        "quality": "成稿",
        "quality_desc": "镜头质感应付，画面干净",
        "engine": "comfy_wan",
        "steps": 4,
        "cfg": 1.0,
        "sampler": "uni_pc",
        "scheduler": "simple",
        "lora": "LoRAs/Wan22-Turbo/Wan22_TI2V_5B_Turbo_lora_rank_64_fp16.safetensors",
        "lora_strength": 1.0,
        "width": 1280,
        "height": 704,
        "model_id": "unet:wan2.2_ti2v_5B_fp16.safetensors",
        "model_label": "Wan2.2 TI2V-5B + Turbo 4 步 LoRA · 720p",
        "license": "Apache-2.0 · 可商用",
        "note": "720p，耗时约为极速档 1.8 倍",
        "supports_audio": False,
    },
    # ★★★ 2026-12-05：新增「极高标准」档 = **MiniMax H3**
    #   用户诉求：「快速视频、**minimax H3 的极高标准视频**」
    #   ★ H3 是**云端 API**（不是本地权重），实测 768P/4 秒 → **82~94 秒出片**，
    #     产物**带原生音轨**（本地 Wan2.2 没有声音）。
    #   ★ 原 ultra 档是「Wan2.2 8 步原始采样」（25 分钟/镜、832x480）——
    #     既慢又是低分辨率，实际不如 H3 → 降级成「高画质」档保留给纯本地场景。
    "high": {
        "id": "high",
        "name": "高画质",
        "minutes": 25,
        "minutes_max": 40,
        "time_label": "约 25 分钟/镜",
        "quality": "电影级",
        "quality_desc": "纯本地 8 步原始采样，运动最自然，无云端依赖",
        "engine": "comfy_wan",
        "steps": 8,
        "cfg": 3.5,
        "sampler": "uni_pc",
        "scheduler": "simple",
        "lora": None,
        "lora_strength": 1.0,
        "width": 832,
        "height": 480,
        "model_id": "unet:wan2.2_ti2v_5B_fp16.safetensors",
        "model_label": "Wan2.2 TI2V-5B · 8 步原始采样",
        "license": "Apache-2.0 · 可商用",
        "note": "8 步 × 187 秒/步 ≈ 25 分钟/镜",
        "supports_audio": False,
    },
    "ultra": {
        "id": "ultra",
        "name": "极高标准",
        "minutes": 2,
        "minutes_max": 4,
        "time_label": "约 1.5 分钟/镜",
        "quality": "电影级",
        "quality_desc": "**MiniMax H3** · 最高画质 2K + **原生音频**，需联网与 API Key",
        # ★★ 云端 H3（实测可用：hub/h3_video.py）
        "engine": "minimax_h3",
        "model": "MiniMax-H3",
        "resolution": "2K",
        "duration": 5,
        "ratio": "adaptive",
        "generate_audio": True,
        "steps": 0,
        "cfg": 0.0,
        "width": 0,
        "height": 0,
        "model_id": "minimax:MiniMax-H3",
        "model_label": "MiniMax H3（云端 · 2K · 原生音频）",
        "license": "按量计费（MiniMax 开放平台积分）",
        "supports_audio": True,
        "needs_cloud": True,
        "note": "实测 768P/4 秒 ≈ 82~94 秒出片；2K 更慢",
    },
}

#: 各环节默认档位
#: ★★ 2026-12-07：出图默认档 = **高档**（人物严格一致是产品的核心承诺）
DEFAULT_IMAGE_TIER = "high"
DEFAULT_VIDEO_TIER = "standard"
#: 视频的「极高标准」档（MiniMax H3）
VIDEO_ULTRA_TIER = "ultra"
#: 视频的「纯本地高画质」档（Wan2.2 8 步）
VIDEO_LOCAL_HIGH_TIER = "high"

#: 环节 → 用哪套档位
TIER_KINDS = ("image", "video")


# ---------------------------------------------------------------- 工具

def _copy(tier: dict[str, Any]) -> dict[str, Any]:
    """深拷贝一层，避免调用方改到全局定义。"""
    out = dict(tier)
    out["tech"] = {
        "engine": tier.get("engine", ""),
        "steps": tier.get("steps", 0),
        "cfg": tier.get("cfg", 1.0),
        "model_id": tier.get("model_id", ""),
        "model_label": tier.get("model_label", ""),
        "license": tier.get("license", ""),
        "sampler": tier.get("sampler", ""),
        "scheduler": tier.get("scheduler", ""),
        "lora": tier.get("lora") or "",
        "width": tier.get("width", 0),
        "height": tier.get("height", 0),
        "note": tier.get("note", ""),
        # ★★ 人物一致性（2026-12-07）
        "character_consistency": tier.get("character_consistency", "basic"),
        "consistency_label": tier.get("consistency_label", ""),
        "upscale_to": tier.get("upscale_to", 0),
    }
    return out


def tiers(kind: str = "image", include_legacy: bool = False) -> list[dict[str, Any]]:
    """列出某类档位（界面直接渲染这个）。

    ★★ 2026-12-07：出图档位**只有两档**（低档 swift / 高档 high）。
       旧的 standard / ultra 收进 ``LEGACY_IMAGE_TIERS``，
       **默认不展示**（``include_legacy=True`` 才给出来，供回退用）。
    """
    table = VIDEO_TIERS if kind == "video" else IMAGE_TIERS
    out = [_copy(t) for t in table.values()]
    if kind == "image" and include_legacy:
        out.extend(_copy(t) for t in LEGACY_IMAGE_TIERS.values())
    return out


def get_tier(tier_id: str, kind: str = "image") -> dict[str, Any] | None:
    """按 id 取档位；未知 id 返回 None。

    ★ 出图档位会**连带查 legacy 表** —— 这样旧链接/旧脚本里的
      "standard" / "ultra" 仍能解析到（只是不在界面下拉里出现）。
    """
    table = VIDEO_TIERS if kind == "video" else IMAGE_TIERS
    t = table.get(tier_id)
    if t is None and kind == "image":
        t = LEGACY_IMAGE_TIERS.get(tier_id)
    return _copy(t) if t else None


def resolve_tier(tier_id: str | None, kind: str = "image",
                 default: str | None = None) -> dict[str, Any]:
    """取档位并做降级兜底：未知 id → 默认档；缺权重 → 上游指定的降级目标。"""
    table = VIDEO_TIERS if kind == "video" else IMAGE_TIERS
    fallback = default or (DEFAULT_VIDEO_TIER if kind == "video"
                           else DEFAULT_IMAGE_TIER)
    t = table.get(tier_id or "")
    legacy_hit = False
    if t is None and kind == "image":
        t = LEGACY_IMAGE_TIERS.get(tier_id or "")
        legacy_hit = t is not None
    if t is None:
        t = table.get(fallback)
    if t is None:
        # 极端兜底：取第一个
        t = next(iter(table.values()))
    out = _copy(t)
    out["requested"] = tier_id or ""
    if tier_id and tier_id != out["id"] and not legacy_hit:
        out["degraded"] = True
        out["degraded_reason"] = f"未知档位「{tier_id}」，已回退到「{out['name']}」"
    elif legacy_hit:
        # ★ 旧档位（standard/ultra）现在**不是**界面档位了，
        #   但仍然能跑 —— 标注一下，避免界面把它当成正式档位渲染。
        out["legacy"] = True
        out["degraded_reason"] = f"旧档位「{tier_id}」，仍可用但界面已不再提供"
    return out


def consistency_for(tier: dict[str, Any]) -> dict[str, Any]:
    """取档位对应的**人物一致性策略**。

    ★ 高档 = high（强制全套身份机制）；低档 = basic（保留但不强制参考图）。
    ★ 界面与后端都读这个，保证「界面显示的」和「实际跑的」是同一套。
    """
    key = tier.get("character_consistency") or "basic"
    return dict(CHARACTER_CONSISTENCY.get(key)
                or CHARACTER_CONSISTENCY["basic"])


def tier_label(tier: dict[str, Any]) -> str:
    """一行摘要：档位名 + 预估时间 + 质量。"""
    return f"{tier.get('name', '')} · {tier.get('time_label', '')} · {tier.get('quality', '')}"


def estimate_minutes(tier: dict[str, Any], count: int = 1) -> float:
    """一批任务的预估耗时（分钟）。"""
    return round(float(tier.get("minutes", 0)) * max(1, count), 1)


def image_tier_payload() -> dict[str, Any]:
    """给界面用的出图档位包（含默认档与全部档位）。"""
    return {
        "kind": "image",
        "default": DEFAULT_IMAGE_TIER,
        "tiers": tiers("image"),
    }


def video_tier_payload() -> dict[str, Any]:
    """给界面用的视频档位包。"""
    return {
        "kind": "video",
        "default": DEFAULT_VIDEO_TIER,
        "tiers": tiers("video"),
    }


def all_payload() -> dict[str, Any]:
    """两类档位一起给。"""
    return {
        "image": image_tier_payload(),
        "video": video_tier_payload(),
    }
