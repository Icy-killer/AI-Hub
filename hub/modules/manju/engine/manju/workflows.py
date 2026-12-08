"""ComfyUI 工作流构造（API format）。

节点接线针对本机 ComfyUI 0.43.0 校验：
  - Wan2.2 的 VAE 是 16× 空间压缩 / 48 通道 latent，
    **必须**用 `Wan22ImageToVideoLatent`；用 `WanImageToVideo`（8×/16ch，Wan2.1 语义）
    会导致输出尺寸翻倍且首帧条件失效——模型完全无视关键帧，另起一个场景。
  - SaveVideo 需要 CreateVideo 产出的 VIDEO。
  - FLUX 必须用 UnetLoaderGGUF + DualCLIPLoaderGGUF（CLIPLoader 不认 flux）。
"""
from __future__ import annotations

import time
from typing import Any

# ---------------------------------------------------------------- 常量

FLUX_UNET = "flux1-dev-F16.gguf"
FLUX_CLIP1 = "clip_l.safetensors"
FLUX_CLIP2 = "t5-v1_1-xxl-encoder-Q4_K_M.gguf"
FLUX_VAE = "flux1-dev-vae.safetensors"

ZIMAGE_UNET = "z_image_turbo_int8_convrot.safetensors"
ZIMAGE_CLIP = "qwen_3_4b_fp8_mixed.safetensors"
ZIMAGE_VAE = "ae.safetensors"

# Wan2.2 TI2V-5B（48ch / 16× 空间）
WAN_UNET = "wan2.2_ti2v_5B_fp16.safetensors"
WAN_CLIP = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
WAN_VAE = "wan2.2_vae.safetensors"
WAN_CLIP_VISION = "clip_vision_h.safetensors"
# ComfyUI 的 LoRA 节点要的是「相对 loras/ 的路径」。本机文件实际在
# loras/LoRAs/Wan22-Turbo/ 下，缺了目录前缀工作流会被 HTTP 400 拒绝
# （Value not in list）。两个前缀形式 ComfyUI 都能认，这里用与磁盘一致的。
WAN_TURBO_LORA = "LoRAs/Wan22-Turbo/Wan22_TI2V_5B_Turbo_lora_rank_64_fp16.safetensors"

# IP-Adapter（角色一致性）
IPADAPTER_CLIP_VISION = "sigclip_vision_patch14_384.safetensors"
IPADAPTER_WEIGHT = "ip_adapter.safetensors"

# Wan2.1 生态（16ch / 8× 空间），仅作对照与兜底
WAN21_UNET = "wan2.1_i2v_480p_14B_fp8_scaled.safetensors"
WAN21_VAE = "wan_2.1_vae.safetensors"


def _seed() -> int:
    return int(time.time() * 1000) % 2_000_000_000


def _video_tail(prefix: str) -> dict[str, Any]:
    return {
        "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["3", 0]}},
        "12": {"class_type": "CreateVideo", "inputs": {"images": ["11", 0], "fps": 16}},
        "13": {"class_type": "SaveVideo", "inputs": {
            "filename_prefix": prefix, "format": "auto", "video": ["12", 0]}},
    }


# ---------------------------------------------------------------- 出图

def flux_text_to_image(prompt: str,
                       negative: str = "",
                       width: int = 1024,
                       height: int = 1024,
                       steps: int = 24,
                       seed: int | None = None,
                       prefix: str = "manju/img",
                       reference_image: str | None = None,
                       ipadapter_weight: float = 0.75,
                       clip_vision_name: str = "sigclip_vision_patch14_384.safetensors"
                       ) -> dict[str, Any]:
    """FLUX.1-dev 文生图。写实风格主力。

    reference_image 非空时走 IP-Adapter 参考图注入——这是跨镜角色一致性的关键：
    把角色锚点作为参考图，出图时人物特征被钉住，而不是靠文字描述碰运气。
    """
    n: dict[str, Any] = {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": FLUX_UNET}},
        "2": {"class_type": "DualCLIPLoaderGGUF", "inputs": {
            "clip_name1": FLUX_CLIP1, "clip_name2": FLUX_CLIP2, "type": "flux"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": FLUX_VAE}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["2", 0]}},
        "6": {"class_type": "EmptySD3LatentImage", "inputs": {
            "width": width, "height": height, "batch_size": 1}},
        "7": {"class_type": "KSampler", "inputs": {
            "seed": seed if seed is not None else _seed(),
            # FLUX.1-dev 在 cfg 1.0 下实测可出正常画面（2026-11-21 验证）；
            # 更高 cfg（3.5）对比度更强但并非必需，保持现状以免影响既有成片。
            "steps": steps, "cfg": 1.0,
            "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0,
            "model": ["1", 0], "positive": ["4", 0],
            "negative": ["5", 0], "latent_image": ["6", 0]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {
            "filename_prefix": prefix, "images": ["8", 0]}},
    }
    if reference_image:
        # IP-Adapter：UnifiedLoader 取权重，Advanced 注入参考图
        n["20"] = {"class_type": "IPAdapterUnifiedLoader", "inputs": {
            "model": ["1", 0], "preset": "PLUS (high strength)"}}
        n["21"] = {"class_type": "LoadImage", "inputs": {"image": reference_image}}
        n["22"] = {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": clip_vision_name}}
        n["23"] = {"class_type": "IPAdapterAdvanced", "inputs": {
            "model": ["20", 0], "ipadapter": ["20", 1], "image": ["21", 0],
            "weight": ipadapter_weight, "weight_type": "linear",
            "combine_embeds": "concat", "start_at": 0.0, "end_at": 1.0,
            "embeds_scaling": "V only", "clip_vision": ["22", 0]}}
        n["7"]["inputs"]["model"] = ["23", 0]
    return n


def zimage_text_to_image(prompt: str,
                         negative: str = "",
                         width: int = 1024,
                         height: int = 1024,
                         steps: int = 8,
                         seed: int | None = None,
                         prefix: str = "manju/img") -> dict[str, Any]:
    """Z-Image Turbo（Apache-2.0，商用安全路线）。"""
    return {
        "1": {"class_type": "UNETLoader", "inputs": {
            "unet_name": ZIMAGE_UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": ZIMAGE_CLIP, "type": "qwen_image"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": ZIMAGE_VAE}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["2", 0]}},
        "6": {"class_type": "EmptySD3LatentImage", "inputs": {
            "width": width, "height": height, "batch_size": 1}},
        "7": {"class_type": "KSampler", "inputs": {
            "seed": seed if seed is not None else _seed(),
            "steps": steps, "cfg": 4.0,
            "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0,
            "model": ["1", 0], "positive": ["4", 0],
            "negative": ["5", 0], "latent_image": ["6", 0]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {
            "filename_prefix": prefix, "images": ["8", 0]}},
    }


# ---------------------------------------------------------------- 视频

def wan_image_to_video(start_image_name: str,
                       prompt: str,
                       negative: str = "",
                       width: int = 480,
                       height: int = 832,
                       frames: int = 49,
                       steps: int = 4,
                       cfg: float = 1.0,
                       sampler: str = "uni_pc",
                       scheduler: str = "simple",
                       lora: str | None = None,
                       lora_strength: float = 1.0,
                       seed: int | None = None,
                       prefix: str = "manju/clip") -> dict[str, Any]:
    """Wan2.2 TI2V-5B 图生视频。

    ⚠️ 必须用 `Wan22ImageToVideoLatent`，不能用 `WanImageToVideo`：
       Wan2.2 的 VAE 是 16× 空间压缩 + 48 通道 latent，而 WanImageToVideo
       建的是 8× / 16 通道（Wan2.1 语义）。用错节点的后果是
       **输出尺寸翻倍 + 首帧条件完全失效**（模型无视关键帧，另起场景）。

    prompt 只写"要加什么运动"，绝不重述画面——否则模型会重建画面导致角色跑偏。
    lora 传入 Turbo 4 步蒸馏权重可把 8 步压到 4 步（时长减半）。
    """
    n: dict[str, Any] = {
        "1": {"class_type": "UNETLoader", "inputs": {
            "unet_name": WAN_UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": WAN_CLIP, "type": "wan"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": WAN_VAE}},
        "5": {"class_type": "LoadImage", "inputs": {"image": start_image_name}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["2", 0]}},
        "9": {"class_type": "Wan22ImageToVideoLatent", "inputs": {
            "vae": ["3", 0],
            "width": width, "height": height, "length": frames, "batch_size": 1,
            "start_image": ["5", 0]}},
        "10": {"class_type": "KSampler", "inputs": {
            "seed": seed if seed is not None else _seed(),
            "steps": steps, "cfg": cfg,
            "sampler_name": sampler, "scheduler": scheduler, "denoise": 1.0,
            "model": ["1", 0], "positive": ["6", 0],
            "negative": ["7", 0], "latent_image": ["9", 0]}},
    }
    n.update(_video_tail(prefix))
    if lora:
        n["14"] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "lora_name": lora, "strength_model": lora_strength, "model": ["1", 0]}}
        n["10"]["inputs"]["model"] = ["14", 0]
    return n


def wan21_image_to_video(start_image_name: str,
                         prompt: str,
                         negative: str = "",
                         width: int = 832,
                         height: int = 480,
                         frames: int = 81,
                         steps: int = 20,
                         cfg: float = 3.5,
                         sampler: str = "uni_pc",
                         scheduler: str = "simple",
                         lora: str | None = None,
                         lora_strength: float = 1.0,
                         seed: int | None = None,
                         prefix: str = "manju/clip") -> dict[str, Any]:
    """Wan2.1 生态的 I2V（8× 空间压缩 / 16 通道 latent）。

    与 Wan2.2 不通用。留作对照与兜底。
    """
    n: dict[str, Any] = {
        "1": {"class_type": "UNETLoader", "inputs": {
            "unet_name": WAN21_UNET, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": WAN_CLIP, "type": "wan"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": WAN21_VAE}},
        "4": {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": WAN_CLIP_VISION}},
        "5": {"class_type": "LoadImage", "inputs": {"image": start_image_name}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["2", 0]}},
        "8": {"class_type": "CLIPVisionEncode", "inputs": {
            "clip_vision": ["4", 0], "image": ["5", 0], "crop": "center"}},
        "9": {"class_type": "WanImageToVideo", "inputs": {
            "positive": ["6", 0], "negative": ["7", 0], "vae": ["3", 0],
            "width": width, "height": height, "length": frames, "batch_size": 1,
            "clip_vision_output": ["8", 0], "start_image": ["5", 0]}},
        "10": {"class_type": "KSampler", "inputs": {
            "seed": seed if seed is not None else _seed(),
            "steps": steps, "cfg": cfg,
            "sampler_name": sampler, "scheduler": scheduler, "denoise": 1.0,
            "model": ["1", 0], "positive": ["9", 0],
            "negative": ["9", 1], "latent_image": ["9", 2]}},
    }
    n.update(_video_tail(prefix))
    if lora:
        n["14"] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "lora_name": lora, "strength_model": lora_strength, "model": ["1", 0]}}
        n["10"]["inputs"]["model"] = ["14", 0]
    return n


def wan_first_last_frame_to_video(start_image_name: str,
                                  end_image_name: str,
                                  prompt: str,
                                  negative: str = "",
                                  width: int = 832,
                                  height: int = 480,
                                  frames: int = 49,
                                  steps: int = 4,
                                  cfg: float = 1.0,
                                  sampler: str = "uni_pc",
                                  scheduler: str = "simple",
                                  lora: str | None = None,
                                  lora_strength: float = 1.0,
                                  seed: int | None = None,
                                  prefix: str = "manju/flf") -> dict[str, Any]:
    """首尾帧双控（Wan2.1 底模的原生 FLF2V）。

    对 Wan2.2 TI2V-5B（48ch latent）不适用，需要 stduhpf 的
    Wan22FirstLastFrameToVideoLatent 节点；本函数留给 Wan2.1 生态与兜底。
    """
    n = wan21_image_to_video(
        start_image_name, prompt, negative, width, height, frames,
        steps, cfg, sampler, scheduler, lora, lora_strength, seed, prefix)
    n["15"] = {"class_type": "LoadImage", "inputs": {"image": end_image_name}}
    n["16"] = {"class_type": "CLIPVisionEncode", "inputs": {
        "clip_vision": ["4", 0], "image": ["15", 0], "crop": "center"}}
    n["9"] = {"class_type": "WanFirstLastFrameToVideo", "inputs": {
        "positive": ["6", 0], "negative": ["7", 0], "vae": ["3", 0],
        "width": width, "height": height, "length": frames, "batch_size": 1,
        "clip_vision_start_image": ["8", 0], "clip_vision_end_image": ["16", 0],
        "start_image": ["5", 0], "end_image": ["15", 0]}}
    return n
