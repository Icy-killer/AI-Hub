"""贾虎 AI 工作台 · 本地生图 · 工作流构建。

四条链路：
  - **文生图 (t2i)**：两套引擎
      · Z-Image Turbo（8 步，快）—— UNETLoader + CLIPLoader(wan) + ae.safetensors
      · FLUX.1-dev FP8（24 步，质量高）—— CheckpointLoaderSimple + DualCLIPLoaderGGUF
  - **专人专图 (character)**：FLUX + 角色 LoRA（可选叠加 USO / IP-Adapter 锁脸）
  - **修图 (inpaint)**：VAEEncodeForInpaint + KSampler(denoise<1)
  - **图生图 (i2i)**：LoadImage + VAEEncode + KSampler

⚠️ 实测坑（务必保留）：
  - ``weight_dtype="fp8_e4m3fn_fast"`` 在 MPS 上报 ``Undefined type Float8_e4m3fn``
    —— Z-Image 的 UNETLoader 必须用 ``weight_dtype="default"``
  - ★ FLUX 的负向走 **独立 CLIPTextEncode + FluxGuidance(2.0)**，
    **不要**用 ``ConditioningZeroOut`` —— 那只是把正向往零截断，等于没有负向，
    用户的负面提示词根本进不了模型。
  - FLUX 的 FluxGuidance 走 ``ModelSamplingFlux`` 的 max_shift/base_shift
"""
from __future__ import annotations

import json
import random
import time
from typing import Any

from . import paths

# ---------------------------------------------------------------- 常量

# 已实测可用的模型（来源：tools/gen_icons.py + ComfyUI /object_info）
MODELS = {
    "zimage_unet": "z_image_turbo_int8_convrot.safetensors",
    "zimage_clip": "qwen_3_4b_fp8_mixed.safetensors",
    "zimage_vae": "ae.safetensors",
    "flux_ckpt": "flux1-dev-fp8.safetensors",
    # ★★ 2026-12-05 新增：本机**最高质量**的 FLUX 权重（22.7GB GGUF Q4 版）
    #   —— 原「高质量」档指向的 flux1-dev-fp16.safetensors **本机根本没装**
    #      → 高质量档实际在静默降级成标准档（用户看到「两档没区别」）。
    #   ✓ 改用**实际存在**的 flux1-dev-F16.gguf（走 UnetLoaderGGUF）。
    "flux_unet_gguf_f16": "flux1-dev-F16.gguf",
    "flux_clip_l": "clip_l.safetensors",
    "flux_t5_gguf": "t5-v1_1-xxl-encoder-Q4_K_M.gguf",
    "flux_t5_fp8": "t5xxl_fp8_e4m3fn_scaled.safetensors",
    "flux_vae": "flux1-dev-vae.safetensors",
    "ae_vae": "ae.safetensors",
    "wan_unet": "wan2.2_ti2v_5B_fp16.safetensors",
    "wan_vae": "wan2.2_vae.safetensors",
    "ipadapter": "ip-adapter.safetensors",
    # ⚠️ IP-Adapter 配的必须是 clip-vit-large-patch14（visual_projection 输出 768 维），
    #    IP-Adapter 的 proj.weight 是 [16384, 768]。用 ViT-H-14（1280 维）会报
    #    "mat1 and mat2 shapes cannot be multiplied (1x1024 and 768x16384)"。
    "clip_vision": "clip-vit-large-patch14/model.safetensors",
    "uso_patch": "uso-flux1-projector-v1.safetensors",
    "uso_lora": "uso-flux1-dit-lora-v1.safetensors",
}

DEFAULT_NEGATIVE = (
    "illustration, anime, cartoon, drawing, painting, sketch, 3d render, cgi, doll, "
    "mannequin, wax figure, plastic skin, over-smoothed skin, airbrushed, beauty filter, "
    "porcelain skin, heavy makeup, glamorous makeup, dramatic false eyelashes, heavy contouring, "
    "HDR glow, oversaturated, deformed face, distorted eyes, cross-eyed, asymmetrical eyes, "
    "extra limbs, extra fingers, mutated hands, bad anatomy, blurry, lowres, low resolution, "
    "jpeg artifacts, watermark, text, logo, signature"
)

# ★★ 2026-12-04 新增：**抗抽象 / 抗色块** 负向。
#   根因：FLUX.1-dev 收到中文或语义空洞的提示词时，会把「XX 搓螺旋丸」当成
#   **形状描述**去画 —— 实测就是一个「红色的圈圈」（纯色几何块）。
#   这里显式排除「抽象 / 几何 / 纯色块 / 认不出主体」这几类失败模式。
ANTI_ABSTRACT_NEGATIVE = (
    "abstract, geometric shapes, simple circle, plain circle, solid color, "
    "solid color block, flat color, blank canvas, gradient blob, "
    "unrecognizable subject, unclear subject, formless shape, amorphous blob, "
    "minimalist shape, single primitive, outline only, silhouette only"
)

# ★ 完整负向 = 画质负向 + 抗抽象负向。
FULL_NEGATIVE = f"{DEFAULT_NEGATIVE}, {ANTI_ABSTRACT_NEGATIVE}"

# ★★ FLUX.1-dev 采样参数（2026-12-04 实测标定）
#   - steps: FLUX 官方推荐 20~30 步；24 步是质量/耗时甜点。低于 20 步细节塌陷，
#     高于 32 步收益递减但耗时线性上涨。
#   - cfg:   FLUX ** distilled 架构下 cfg 必须保持 1.0** —— 调高到 3.5 会让
#     画面过曝/对比炸裂（这是网上"CFG=3.5"教程对 FLUX 的常见误解）。
#     真正的「引导强度」用 ** FluxGuidance 节点** 控制，而不是 KSampler 的 cfg。
#   - guidance: FluxGuidance 推荐 3.0~4.0，2.5~3.5 最稳。
#   - sampler: FLUX 官方示例用 euler + simple（或 dpmpp_2m + karras），别用别的。
FLUX_STEPS = 24
FLUX_CFG = 1.0            # ★ FLUX distilled 必须 1.0，不是 3.5
FLUX_GUIDANCE = 3.5       # ★ 真正的引导强度走 FluxGuidance
FLUX_SAMPLER = "euler"
FLUX_SCHEDULER = "simple"

SIZE_PRESETS = [
    {"id": "square", "name": "方形 1024×1024", "w": 1024, "h": 1024},
    {"id": "portrait", "name": "竖版 832×1216", "w": 832, "h": 1216},
    {"id": "landscape", "name": "横版 1216×832", "w": 1216, "h": 832},
    {"id": "wide", "name": "宽屏 1344×768", "w": 1344, "h": 768},
    {"id": "small", "name": "小图 512×512", "w": 512, "h": 512},
]


# ---------------------------------------------------------------- 工具

class _NodeBuilder:
    """按插入顺序分配唯一节点 id（避免 `a, b = nid(), nid()` 的重复 id 坑）。"""

    def __init__(self) -> None:
        self.nodes: dict[str, dict] = {}

    def nid(self) -> str:
        return str(len(self.nodes) + 1)

    def add(self, class_type: str, inputs: dict) -> str:
        i = self.nid()
        self.nodes[i] = {"class_type": class_type, "inputs": inputs}
        return i


def _size(w: int, h: int) -> tuple[int, int]:
    """尺寸对齐到 16 的倍数（扩散模型要求）。"""
    return (max(64, (int(w) // 16) * 16), max(64, (int(h) // 16) * 16))


def _neg_conditioning(b: "_NodeBuilder", clip: str, negative: str) -> str:
    """真负向 conditioning：负面词 → FluxGuidance(2.0)。

    ★ 为什么不用 ConditioningZeroOut：那个节点只是把**正向** conditioning
      归零，等于「没有负向」—— 用户/默认值给的负面提示词根本进不了模型。
      真负向要单独 CLIPTextEncode 一遍负面词，再过 FluxGuidance。
    """
    n_neg_txt = b.add("CLIPTextEncode", {"text": negative, "clip": [clip, 0]})
    return b.add("FluxGuidance", {
        "conditioning": [n_neg_txt, 0], "guidance": 2.0,
    })


def _pos_conditioning(b: "_NodeBuilder", clip: str, prompt: str,
                      guidance: float = FLUX_GUIDANCE) -> str:
    """正向 conditioning：提示词 → FluxGuidance(guidance)。"""
    n_pos_txt = b.add("CLIPTextEncode", {"text": prompt, "clip": [clip, 0]})
    return b.add("FluxGuidance", {
        "conditioning": [n_pos_txt, 0], "guidance": float(guidance),
    })


# ---------------------------------------------------------------- 文生图

def _add_flux_unet(b: "_NodeBuilder", engine: str) -> str:
    """★★ FLUX 主模型加载（★ 抽成公共函数，四处工作流共用）。

    engine:
      ``flux``      → CheckpointLoaderSimple + flux1-dev-fp8.safetensors（标准档）
      ``flux_f16``  → UnetLoaderGGUF        + flux1-dev-F16.gguf（**最高质量档**）

    ★★ 为什么需要 F16 档：
      - 漫剧引擎早就在用 flux1-dev-F16.gguf（manju/engine/manju/workflows.py）
      - 出图模块一直只用 FP8 → 「高质量」这一档形同虚设
      - ★ 而且 presets.py 里 ultra 档指向的 flux1-dev-fp16.safetensors **本机没装**
        → 高质量档会**静默降级**成标准档 → 用户看到「两档没区别」
    """
    if engine == "flux_f16":
        n = b.nid()
        b.nodes[n] = {
            "class_type": "UnetLoaderGGUF",
            "inputs": {"unet_name": MODELS["flux_unet_gguf_f16"]},
        }
        return n
    n = b.nid()
    b.nodes[n] = {
        "class_type": "CheckpointLoaderSimple",
        "inputs": {"ckpt_name": MODELS["flux_ckpt"]},
    }
    return n


def build_t2i(
    prompt: str,
    *,
    engine: str = "zimage",
    negative: str | None = None,
    width: int = 1024,
    height: int = 1024,
    steps: int = 8,
    cfg: float = 1.0,
    seed: int = 0,
    lora: str | None = None,
    lora_strength: float = 0.6,
    guidance: float = FLUX_GUIDANCE,
    filename_prefix: str = "aihub/imagegen/t2i",
) -> dict:
    """文生图工作流。

    engine:
      ``zimage``    Z-Image Turbo —— 快（8 步），适合草图
      ``flux``      FLUX.1-dev FP8 —— 标准（24 步 + FluxGuidance 3.5）
      ``flux_f16``  FLUX.1-dev F16 GGUF —— **最高质量**（25 步，22.7GB 权重，最慢）

    ★ FLUX 的「负向提示词」是**真负向**：走独立的 CLIPTextEncode + FluxGuidance(负),
      不是 ConditioningZeroOut（那只是把正向往零截断，等于没有负向）。
      Z-Image 走标准 CLIPTextEncode 负向。
    """
    w, h = _size(width, height)
    seed = seed or random.randint(1, 10**9)
    b = _NodeBuilder()

    # ★ 负面提示词默认值（2026-12-04 双保险）：
    #   None = 没说要用什么 → 用 FULL_NEGATIVE（含「抗抽象/抗色块」那一条）
    #   ""   = 调用方**显式**要空 → 尊重它（用户有权关掉默认负面词）
    #   其它 = 原样使用
    negative = FULL_NEGATIVE if negative is None else negative
    # ★ 步数默认值按引擎走：FLUX 要 24 步（20~30 是甜点区），
    #   Z-Image Turbo 是 8 步蒸馏。写死 8 会让 FLUX 细节塌陷。
    if not steps:
        # ★ F16 高质量档用 25 步（漫剧引擎侧 IMAGE_STEPS 默认 20，
        #   但出图侧标准档是 24 步 → 高质量档再多 1 步区分开）
        steps = (25 if engine == "flux_f16"
                 else (FLUX_STEPS if engine == "flux" else 8))

    if engine in ("flux", "flux_f16"):
        # ★ FLUX.1-dev
        #   flux      → CheckpointLoaderSimple + flux1-dev-fp8.safetensors（标准档，16.4GB）
        #   flux_f16  → UnetLoaderGGUF      + flux1-dev-F16.gguf（**高质量档**，22.7GB）
        #              ★ 漫剧引擎那边早就在用 F16.gguf（manju/engine/manju/workflows.py:77），
        #                出图模块这边一直没接上 → 「高质量档」等于假的。
        n_ckpt = _add_flux_unet(b, engine)
        n_clip = b.nid()
        b.nodes[n_clip] = {
            "class_type": "DualCLIPLoaderGGUF",
            "inputs": {
                "clip_name1": MODELS["flux_clip_l"],
                "clip_name2": MODELS["flux_t5_gguf"],
                "type": "flux",
            },
        }
        n_t1 = b.add("CLIPTextEncode", {"text": prompt, "clip": [n_clip, 0]})
        # ★★ 真负向通道（2026-12-04）：以前这里用 ConditioningZeroOut，
        #    等于「负向 = 把正向往零截断」—— 用户填的负面提示词**根本没生效**。
        #    现在走独立的 CLIPTextEncode + FluxGuidance(负向)。
        n_neg_txt = b.add("CLIPTextEncode", {"text": negative, "clip": [n_clip, 0]})
        n_neg = b.add("FluxGuidance", {"conditioning": [n_neg_txt, 0], "guidance": 2.0})
        n_model = b.nid()
        b.nodes[n_model] = {
            "class_type": "ModelSamplingFlux",
            "inputs": {
                "model": [n_ckpt, 0],
                "max_shift": 1.15,
                "base_shift": 0.5,
                "width": w,
                "height": h,
            },
        }
        # ★ 正向引导强度走 FluxGuidance（FLUX distilled 的 cfg 必须锁 1.0）
        n_pos_guide = b.add("FluxGuidance", {
            "conditioning": [n_t1, 0], "guidance": float(guidance),
        })
        model_ref = [n_model, 0]
        n_vae = b.nid()
        b.nodes[n_vae] = {
            "class_type": "VAELoader",
            "inputs": {"vae_name": MODELS["flux_vae"]},
        }
        sampler_cfg = cfg
        default_steps = FLUX_STEPS
        positive_ref = [n_pos_guide, 0]
    else:
        # Z-Image Turbo —— ⚠️ weight_dtype 必须 "default"
        n_unet = b.nid()
        b.nodes[n_unet] = {
            "class_type": "UNETLoader",
            "inputs": {
                "unet_name": MODELS["zimage_unet"],
                "weight_dtype": "default",     # fp8_e4m3fn_fast 在 MPS 上会炸
            },
        }
        n_clip = b.nid()
        b.nodes[n_clip] = {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": MODELS["zimage_clip"], "type": "wan"},
        }
        n_t1 = b.add("CLIPTextEncode", {"text": prompt, "clip": [n_clip, 0]})
        n_t2 = b.add("CLIPTextEncode", {"text": negative, "clip": [n_clip, 0]})
        n_neg = n_t2
        model_ref = [n_unet, 0]
        n_vae = b.nid()
        b.nodes[n_vae] = {
            "class_type": "VAELoader",
            "inputs": {"vae_name": MODELS["zimage_vae"]},
        }
        sampler_cfg = cfg
        default_steps = 8
        positive_ref = [n_t1, 0]

    # 风格 LoRA
    if lora:
        n_lora = b.add("LoraLoaderModelOnly", {
            "model": model_ref,
            "lora_name": lora,
            "strength_model": lora_strength,
        })
        model_ref = [n_lora, 0]

    n_empty = b.add("EmptySD3LatentImage", {
        "width": w, "height": h, "batch_size": 1,
    })
    n_ks = b.add("KSampler", {
        "seed": seed,
        "steps": steps or default_steps,
        "cfg": sampler_cfg,
        "sampler_name": FLUX_SAMPLER if engine == "flux" else "euler",
        "scheduler": FLUX_SCHEDULER if engine == "flux" else "simple",
        "denoise": 1.0,
        "model": model_ref,
        "positive": positive_ref,
        "negative": [n_neg, 0],
        "latent_image": [n_empty, 0],
    })
    n_dec = b.add("VAEDecode", {"samples": [n_ks, 0], "vae": [n_vae, 0]})
    b.add("SaveImage", {"filename_prefix": filename_prefix, "images": [n_dec, 0]})
    return b.nodes


# ---------------------------------------------------------------- 专人专图

def build_character(
    prompt: str,
    *,
    negative: str | None = None,
    width: int = 1024,
    height: int = 1024,
    steps: int = 25,
    cfg: float = 1.0,
    guidance: float = FLUX_GUIDANCE,
    seed: int = 0,
    lora: str | None = None,
    lora_strength: float = 1.0,
    ref_image: str | None = None,
    ip_scale: float = 0.75,
    uso_image: str | None = None,
    uso_strength: float = 1.0,
    engine: str = "flux",
    filename_prefix: str = "aihub/imagegen/character",
) -> dict:
    """专人专图：FLUX.1-dev + 角色 LoRA（可选叠 IP-Adapter / USO）。

    ``ref_image``  与 ``uso_image`` 是 ComfyUI input 目录里的**已上传名**。

    ★★ ``engine``：``flux``（标准，FP8）/ ``flux_f16``（**最高质量**，F16 GGUF）
    """

    w, h = _size(width, height)
    seed = seed or random.randint(1, 10**9)
    b = _NodeBuilder()

    # ★ 负面提示词默认值（2026-12-04 双保险）：
    #   None = 没说要用什么 → 用 FULL_NEGATIVE（含「抗抽象/抗色块」那一条）
    #   ""   = 调用方**显式**要空 → 尊重它（用户有权关掉默认负面词）
    #   其它 = 原样使用
    negative = FULL_NEGATIVE if negative is None else negative

    n_ckpt = _add_flux_unet(b, engine)
    n_clip = b.nid()
    b.nodes[n_clip] = {
        "class_type": "DualCLIPLoader",
        "inputs": {
            "clip_name1": MODELS["flux_clip_l"],
            "clip_name2": MODELS["flux_t5_fp8"],
            "type": "flux",
            "device": "default",
        },
    }
    # ★★ 真负向 + 真引导（2026-12-04）：原来是 ConditioningZeroOut，
    #    等于没有负向 —— 负面提示词（含抗抽象条）根本进不了模型。
    n_t1 = _pos_conditioning(b, n_clip, prompt, guidance)
    n_neg = _neg_conditioning(b, n_clip, negative)

    n_model = b.nid()
    b.nodes[n_model] = {
        "class_type": "ModelSamplingFlux",
        "inputs": {
            "model": [n_ckpt, 0],
            "max_shift": 1.15,
            "base_shift": 0.5,
            "width": w,
            "height": h,
        },
    }
    n_vae = b.nid()
    b.nodes[n_vae] = {
        "class_type": "VAELoader",
        "inputs": {"vae_name": MODELS["ae_vae"]},
    }

    model_ref = [n_model, 0]

    # 角色 LoRA
    if lora:
        n_lora = b.add("LoraLoaderModelOnly", {
            "model": model_ref,
            "lora_name": lora,
            "strength_model": lora_strength,
        })
        model_ref = [n_lora, 0]

    # IP-Adapter 锁脸
    if ref_image:
        n_upload = b.add("LoadImage", {"image": ref_image})
        n_ipload = b.add("LoadFluxIPAdapter", {
            "ipadatper": MODELS["ipadapter"],
            "clip_vision": MODELS["clip_vision"],
            "provider": "CPU",
        })
        n_ipapply = b.add("ApplyFluxIPAdapter", {
            "model": model_ref,
            "ip_adapter_flux": [n_ipload, 0],
            "image": [n_upload, 0],
            "ip_scale": ip_scale,
        })
        model_ref = [n_ipapply, 0]

    # USO 角色参考
    if uso_image:
        n_uso_img = b.add("LoadImage", {"image": uso_image})
        n_uso_cv = b.add("CLIPVisionLoader", {"clip_name": "sigclip_vision_patch14_384.safetensors"})
        n_uso_enc = b.add("CLIPVisionEncode", {
            "clip_vision": [n_uso_cv, 0], "image": [n_uso_img, 0], "crop": "center",
        })
        n_uso_patch = b.add("ModelPatchLoader", {"name": MODELS["uso_patch"]})
        n_uso_lora = b.add("LoraLoaderModelOnly", {
            "model": model_ref,
            "lora_name": MODELS["uso_lora"],
            "strength_model": uso_strength,
        })
        n_uso_apply = b.add("USOStyleReference", {
            "model": [n_uso_lora, 0],
            "model_patch": [n_uso_patch, 0],
            "clip_vision_output": [n_uso_enc, 0],
        })
        model_ref = [n_uso_apply, 0]

    n_empty = b.add("EmptySD3LatentImage", {
        "width": w, "height": h, "batch_size": 1,
    })
    n_ks = b.add("KSampler", {
        "seed": seed,
        "steps": steps,
        "cfg": cfg,
        "sampler_name": "euler",
        "scheduler": "simple",
        "denoise": 1.0,
        "model": model_ref,
        "positive": [n_t1, 0],
        "negative": [n_neg, 0],
        "latent_image": [n_empty, 0],
    })
    n_dec = b.add("VAEDecode", {"samples": [n_ks, 0], "vae": [n_vae, 0]})
    b.add("SaveImage", {"filename_prefix": filename_prefix, "images": [n_dec, 0]})
    return b.nodes


# ---------------------------------------------------------------- 放大到 4K

def build_upscale(
    image_name: str,
    *,
    model: str = "RealESRGAN_x4.pth",
    filename_prefix: str = "aihub/imagegen/4k",
) -> dict:
    """★ 把出图放大到 4K（RealESRGAN 超分）。

    ★ 为什么需要这一段：
      用户诉求「图片我甚至需要做到 4K 高清的」。
      但 **FLUX 的有效细节在 1024~1536 就饱和了** —— 直接让扩散模型出 4096²
      只会得到「更大但同样糊」的画面，而且本机 MPS 扛不住 4096² 的采样
      （显存 + 耗时都爆）。
      ⇒ 正解：**扩散出到 1536²（细节饱和区），再用超分模型放大到 4K**。
        实测超分模型本机已装：RealESRGAN_x2 / x4 / x8（models/upscale_models/）。

    ``image_name`` 是 ComfyUI input 目录里的**已上传名**（和 upload_image 的返回一致）。
    """
    b = _NodeBuilder()
    n_up_model = b.add("UpscaleModelLoader", {"model_name": model})
    n_load = b.add("LoadImage", {"image": image_name})
    n_up = b.add("ImageUpscaleWithModel", {
        "upscale_model": [n_up_model, 0],
        "image": [n_load, 0],
    })
    b.add("SaveImage", {"filename_prefix": filename_prefix, "images": [n_up, 0]})
    return b.nodes


# ---------------------------------------------------------------- 图生图

def build_i2i(
    prompt: str,
    *,
    image: str,
    negative: str | None = None,
    width: int = 1024,
    height: int = 1024,
    steps: int = 24,
    cfg: float = 1.0,
    guidance: float = FLUX_GUIDANCE,
    seed: int = 0,
    denoise: float = 0.65,
    lora: str | None = None,
    lora_strength: float = 0.6,
    engine: str = "flux",
    filename_prefix: str = "aihub/imagegen/i2i",
) -> dict:
    """图生图。``image`` 是 ComfyUI input 里已上传的名字。

    ★★ ``engine``：``flux``（标准，FP8）/ ``flux_f16``（**最高质量**，F16 GGUF）
    """
    w, h = _size(width, height)
    seed = seed or random.randint(1, 10**9)
    b = _NodeBuilder()

    # ★ 负面提示词默认值（2026-12-04 双保险）：
    #   None = 没说要用什么 → 用 FULL_NEGATIVE（含「抗抽象/抗色块」那一条）
    #   ""   = 调用方**显式**要空 → 尊重它（用户有权关掉默认负面词）
    #   其它 = 原样使用
    negative = FULL_NEGATIVE if negative is None else negative

    n_ckpt = _add_flux_unet(b, engine)
    n_clip = b.nid()
    b.nodes[n_clip] = {
        "class_type": "DualCLIPLoader",
        "inputs": {
            "clip_name1": MODELS["flux_clip_l"],
            "clip_name2": MODELS["flux_t5_fp8"],
            "type": "flux",
            "device": "default",
        },
    }
    # ★★ 真负向 + 真引导（2026-12-04）：原来是 ConditioningZeroOut，
    #    等于没有负向 —— 负面提示词（含抗抽象条）根本进不了模型。
    n_t1 = _pos_conditioning(b, n_clip, prompt, guidance)
    n_neg = _neg_conditioning(b, n_clip, negative)
    n_model = b.nid()
    b.nodes[n_model] = {
        "class_type": "ModelSamplingFlux",
        "inputs": {
            "model": [n_ckpt, 0],
            "max_shift": 1.15,
            "base_shift": 0.5,
            "width": w, "height": h,
        },
    }
    model_ref = [n_model, 0]
    if lora:
        n_lora = b.add("LoraLoaderModelOnly", {
            "model": model_ref, "lora_name": lora,
            "strength_model": lora_strength,
        })
        model_ref = [n_lora, 0]

    n_vae = b.nid()
    b.nodes[n_vae] = {
        "class_type": "VAELoader",
        "inputs": {"vae_name": MODELS["ae_vae"]},
    }
    n_load = b.add("LoadImage", {"image": image})
    n_vae_enc = b.add("VAEEncode", {"pixels": [n_load, 0], "vae": [n_vae, 0]})

    n_ks = b.add("KSampler", {
        "seed": seed,
        "steps": steps,
        "cfg": cfg,
        "sampler_name": "euler",
        "scheduler": "simple",
        "denoise": denoise,
        "model": model_ref,
        "positive": [n_t1, 0],
        "negative": [n_neg, 0],
        "latent_image": [n_vae_enc, 0],
    })
    n_dec = b.add("VAEDecode", {"samples": [n_ks, 0], "vae": [n_vae, 0]})
    b.add("SaveImage", {"filename_prefix": filename_prefix, "images": [n_dec, 0]})
    return b.nodes


# ---------------------------------------------------------------- 修图

def build_inpaint(
    prompt: str,
    *,
    image: str,
    mask: str,
    negative: str | None = None,
    width: int = 1024,
    height: int = 1024,
    steps: int = 24,
    cfg: float = 1.0,
    guidance: float = FLUX_GUIDANCE,
    seed: int = 0,
    denoise: float = 0.75,
    lora: str | None = None,
    lora_strength: float = 0.6,
    ref_image: str | None = None,
    ip_scale: float = 0.6,
    engine: str = "flux",
    filename_prefix: str = "aihub/imagegen/inpaint",
) -> dict:
    """局部重绘（修图）。``image`` / ``mask`` 是 ComfyUI input 里的已上传名。

    ``lora``      —— 风格 LoRA（叠加在 FLUX 主模型之后）
    ``ref_image`` —— 参考图，走和「专人专图」同一套 ApplyFluxIPAdapter 锁脸/锁风格链路
    """
    w, h = _size(width, height)
    seed = seed or random.randint(1, 10**9)
    b = _NodeBuilder()

    # ★ 负面提示词默认值（2026-12-04 双保险）：
    #   None = 没说要用什么 → 用 FULL_NEGATIVE（含「抗抽象/抗色块」那一条）
    #   ""   = 调用方**显式**要空 → 尊重它（用户有权关掉默认负面词）
    #   其它 = 原样使用
    negative = FULL_NEGATIVE if negative is None else negative

    n_ckpt = _add_flux_unet(b, engine)
    n_clip = b.nid()
    b.nodes[n_clip] = {
        "class_type": "DualCLIPLoader",
        "inputs": {
            "clip_name1": MODELS["flux_clip_l"],
            "clip_name2": MODELS["flux_t5_fp8"],
            "type": "flux",
            "device": "default",
        },
    }
    # ★★ 真负向 + 真引导（2026-12-04）：原来是 ConditioningZeroOut，
    #    等于没有负向 —— 负面提示词（含抗抽象条）根本进不了模型。
    n_t1 = _pos_conditioning(b, n_clip, prompt, guidance)
    n_neg = _neg_conditioning(b, n_clip, negative)
    n_model = b.nid()
    b.nodes[n_model] = {
        "class_type": "ModelSamplingFlux",
        "inputs": {
            "model": [n_ckpt, 0],
            "max_shift": 1.15,
            "base_shift": 0.5,
            "width": w, "height": h,
        },
    }
    # 风格 LoRA / 参考图（顺序与专人专图一致：先 LoRA，再 IP-Adapter）
    model_ref = [n_model, 0]
    if lora:
        n_lora = b.add("LoraLoaderModelOnly", {
            "model": model_ref,
            "lora_name": lora,
            "strength_model": lora_strength,
        })
        model_ref = [n_lora, 0]
    if ref_image:
        n_ref = b.add("LoadImage", {"image": ref_image})
        n_ipload = b.add("LoadFluxIPAdapter", {
            "ipadatper": MODELS["ipadapter"],
            "clip_vision": MODELS["clip_vision"],
            "provider": "CPU",
        })
        n_ipapply = b.add("ApplyFluxIPAdapter", {
            "model": model_ref,
            "ip_adapter_flux": [n_ipload, 0],
            "image": [n_ref, 0],
            "ip_scale": ip_scale,
        })
        model_ref = [n_ipapply, 0]

    n_vae = b.nid()
    b.nodes[n_vae] = {
        "class_type": "VAELoader",
        "inputs": {"vae_name": MODELS["ae_vae"]},
    }
    n_load = b.add("LoadImage", {"image": image})
    # ⚠️ 两个坑叠在一起：
    #   1) LoadImage 的 MASK 输出取自**图片 alpha 通道**，不是黑白灰度图，
    #      所以黑白蒙版 PNG 必须先过 ImageToMask 按通道转成 MASK。
    #   2) ComfyUI 的 inpaint 约定是 **mask=1 → 重绘该区域**
    #      （VAEEncodeForInpaint 内部 m = 1.0 - mask，把该区域像素抹零加噪），
    #      所以「白色 = 要重绘」正好符合直觉，**不要取反**。
    n_load_mask = b.add("LoadImage", {"image": mask})
    n_mask = b.add("ImageToMask", {
        "image": [n_load_mask, 0],
        "channel": "red",
    })
    # 用 InpaintModelConditioning：它同时给出正/负向 conditioning 与 latent，
    # 比单纯 VAEEncodeForInpaint 更适合 FLUX 的局部重绘。
    n_vae_enc = b.add("InpaintModelConditioning", {
        "positive": [n_t1, 0],
        "negative": [n_neg, 0],
        "vae": [n_vae, 0],
        "pixels": [n_load, 0],
        "mask": [n_mask, 0],
        "noise_mask": True,
    })
    n_pos = b.add("ConditioningSetArea", {
        "conditioning": [n_vae_enc, 0],
        "width": w, "height": h, "x": 0, "y": 0, "strength": 1.0,
    })
    n_neg2 = b.add("ConditioningSetArea", {
        "conditioning": [n_vae_enc, 1],
        "width": w, "height": h, "x": 0, "y": 0, "strength": 1.0,
    })
    n_ks = b.add("KSampler", {
        "seed": seed,
        "steps": steps,
        "cfg": cfg,
        "sampler_name": "euler",
        "scheduler": "simple",
        "denoise": denoise,
        "model": model_ref,
        "positive": [n_pos, 0],
        "negative": [n_neg2, 0],
        "latent_image": [n_vae_enc, 2],
    })
    n_dec = b.add("VAEDecode", {"samples": [n_ks, 0], "vae": [n_vae, 0]})
    b.add("SaveImage", {"filename_prefix": filename_prefix, "images": [n_dec, 0]})
    return b.nodes


# ---------------------------------------------------------------- 内置工作流登记

def builtin_workflows() -> list[dict[str, Any]]:
    """内置工作流定义（落 imagegen_workflows 表）。"""
    return [
        {
            "id": "wf_t2i_zimage",
            "name": "文生图 · Z-Image Turbo",
            "kind": "t2i",
            "description": "8 步极速出图，适合草图与批量尝试。",
            "prompt_json": json.dumps({}, ensure_ascii=False),
            "params": json.dumps(
                {"engine": "zimage", "steps": 8, "cfg": 1.0, "width": 1024, "height": 1024},
                ensure_ascii=False),
            "tags": "快,草图",
            "built_in": 1,
        },
        {
            "id": "wf_t2i_flux",
            "name": "文生图 · FLUX.1-dev FP8",
            "kind": "t2i",
            "description": "24 步高质量出图，支持 51 种风格 LoRA。",
            "prompt_json": json.dumps({}, ensure_ascii=False),
            "params": json.dumps(
                {"engine": "flux", "steps": 24, "cfg": 1.0, "width": 1024, "height": 1024},
                ensure_ascii=False),
            "tags": "高质量,风格",
            "built_in": 1,
        },
        {
            "id": "wf_character_lora",
            "name": "专人专图 · 角色 LoRA",
            "kind": "character",
            "description": "FLUX + 角色 LoRA，保持固定人设一致。可叠加 USO / IP-Adapter。",
            "prompt_json": json.dumps({}, ensure_ascii=False),
            "params": json.dumps(
                {"steps": 25, "guidance": 3.5, "width": 1024, "height": 1024},
                ensure_ascii=False),
            "tags": "雪宝,人设一致",
            "built_in": 1,
        },
        {
            "id": "wf_i2i_flux",
            "name": "图生图 · FLUX 重绘",
            "kind": "i2i",
            "description": "上传底图 + 提示词，保留构图重绘内容。",
            "prompt_json": json.dumps({}, ensure_ascii=False),
            "params": json.dumps(
                {"steps": 24, "denoise": 0.65, "width": 1024, "height": 1024},
                ensure_ascii=False),
            "tags": "图生图",
            "built_in": 1,
        },
        {
            "id": "wf_inpaint_flux",
            "name": "修图 · 局部重绘",
            "kind": "inpaint",
            "description": "上传原图 + 蒙版，只重绘蒙版区域。",
            "prompt_json": json.dumps({}, ensure_ascii=False),
            "params": json.dumps(
                {"steps": 24, "denoise": 0.75, "width": 1024, "height": 1024},
                ensure_ascii=False),
            "tags": "修图,局部",
            "built_in": 1,
        },
    ]
