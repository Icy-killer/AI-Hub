"""贾虎 AI 工作台 · 本地生图模块 · 路径与配置。

所有路径**配置化**：默认指向真实位置，但都可以用环境变量覆盖。
模块内部**不写死绝对路径**。

环境变量：
    IMAGEGEN_COMFY_API      ComfyUI 地址（默认 http://127.0.0.1:8188）
    IMAGEGEN_COMFY_HOME     ComfyUI 安装目录
    IMAGEGEN_MODEL_ROOT     真实模型根目录（checkpoints/unet/vae/clip/loras …）
    IMAGEGEN_OUTPUT_DIR     出图落盘目录
    IMAGEGEN_XUEBAO_HOME    雪宝原项目目录（用于导入母版图）
    IMAGEGEN_STYLE_DIR      风格 LoRA 目录
"""
from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# 模块自身位置：~/AI-Hub/hub/modules/imagegen/
# ---------------------------------------------------------------------------
MODULE_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = MODULE_DIR / "scripts"
ASSETS_DIR = MODULE_DIR / "assets"
TEMPLATES_DIR = MODULE_DIR / "templates"

# 工作台根（hub.modules.imagegen.paths -> hub.modules.imagegen -> hub.modules
#          -> hub -> AI-Hub）
HUB_ROOT = MODULE_DIR.parent.parent.parent

# ---------------------------------------------------------------------------
# 外部依赖位置（配置化，可被环境变量覆盖）
# ---------------------------------------------------------------------------
COMFY_API = os.environ.get("IMAGEGEN_COMFY_API", "http://127.0.0.1:8188").rstrip("/")

COMFY_HOME = Path(
    os.environ.get(
        "IMAGEGEN_COMFY_HOME",
        "~/WorkBuddy/2026-10-26-08-36-38/ai-image/ComfyUI",
    )
).expanduser()

# ★ 真实模型库（ComfyUI 通过 extra_model_paths.yaml 指到这里）
MODEL_ROOT = Path(
    os.environ.get(
        "IMAGEGEN_MODEL_ROOT",
        "~/Documents/AI use/Mod/comfyui",
    )
).expanduser()

# 风格 LoRA 目录
STYLE_DIR = Path(
    os.environ.get(
        "IMAGEGEN_STYLE_DIR",
        str(MODEL_ROOT / "loras" / "flux-styles"),
    )
).expanduser()

# 出图落盘目录（工作台自己管，不写进 ComfyUI 的 output）
OUTPUT_DIR = Path(
    os.environ.get("IMAGEGEN_OUTPUT_DIR", str(HUB_ROOT / "data" / "outputs" / "imagegen"))
).expanduser()

# 雪宝原项目目录（导入母版图用）
XUEBAO_HOME = Path(
    os.environ.get(
        "IMAGEGEN_XUEBAO_HOME",
        "~/Documents/deepseek-harness/娱乐/雪宝形象标准",
    )
).expanduser()

# ---------------------------------------------------------------------------
# ComfyUI 的模型分类 → 工作台的 kind
# ---------------------------------------------------------------------------
# ComfyUI 节点名 → (object_info 里的枚举键, 工作台 kind)
COMFY_NODES: dict[str, tuple[str, str]] = {
    "CheckpointLoaderSimple": ("ckpt_name", "checkpoint"),
    "UNETLoader": ("unet_name", "unet"),
    "UnetLoaderGGUF": ("unet_name", "unet"),
    "DiffusionModelLoader": ("model_name", "diffusion_model"),
    "CLIPLoader": ("clip_name", "clip"),
    "CLIPLoaderGGUF": ("clip_name", "clip"),
    "DualCLIPLoader": ("clip_name2", "clip"),
    "DualCLIPLoaderGGUF": ("clip_name2", "clip"),
    "TripleCLIPLoader": ("clip_name3", "clip"),
    "QuadrupleCLIPLoader": ("clip_name4", "clip"),
    "TextEncodeQwenImageEdit": ("qwen_clip_name", "text_encoder"),
    "VAELoader": ("vae_name", "vae"),
    "LoraLoader": ("lora_name", "lora"),
    "LoraLoaderModelOnly": ("lora_name", "lora"),
    "CLIPVisionLoader": ("clip_name", "clip_vision"),
    "ControlNetLoader": ("control_net_name", "controlnet"),
    "LoadFluxIPAdapter": ("ipadatper", "ipadapter"),
    "IPAdapterModelLoader": ("model_name", "ipadapter"),
    "ModelPatchLoader": ("name", "model_patch"),
    "UpscaleModelLoader": ("model_name", "upscale"),
}

# 模型目录 → 工作台 kind（扫盘时用）
DIR_KIND: dict[str, str] = {
    "checkpoints": "checkpoint",
    "unet": "unet",
    "diffusion_models": "diffusion_model",
    "clip": "clip",
    "text_encoders": "text_encoder",
    "vae": "vae",
    "loras": "lora",
    "embeddings": "embedding",
    "clip_vision": "clip_vision",
    "controlnet": "controlnet",
    "ipadapter": "ipadapter",
    "ipadapter-flux": "ipadapter",
    "model_patches": "model_patch",
    "upscale_models": "upscale",
}

# 已知的「必需但工作流没配」的模型 → 缺失告警
REQUIRED_FOR_ENGINES: list[dict[str, str]] = [
    {"engine": "z_image_turbo", "kind": "unet",
     "filename": "z_image_turbo_int8_convrot.safetensors",
     "note": "Z-Image Turbo 文生图引擎的 UNet"},
    {"engine": "z_image_turbo", "kind": "clip",
     "filename": "qwen_3_4b_fp8_mixed.safetensors",
     "note": "Z-Image Turbo 的文本编码器"},
    {"engine": "z_image_turbo", "kind": "vae",
     "filename": "ae.safetensors",
     "note": "Z-Image Turbo 的 VAE"},
    {"engine": "flux1_dev", "kind": "checkpoint",
     "filename": "flux1-dev-fp8.safetensors",
     "note": "FLUX.1-dev FP8 主模型"},
    {"engine": "flux1_dev", "kind": "clip",
     "filename": "clip_l.safetensors",
     "note": "FLUX 的 CLIP-L"},
    {"engine": "flux1_dev", "kind": "clip",
     "filename": "t5xxl_fp8_e4m3fn_scaled.safetensors",
     "note": "FLUX 的 T5-XXL 文本编码器"},
    {"engine": "flux1_dev", "kind": "vae",
     "filename": "ae.safetensors",
     "note": "FLUX 的 VAE"},
    {"engine": "wan2_2", "kind": "unet",
     "filename": "wan2.2_ti2v_5B_fp16.safetensors",
     "note": "Wan2.2 TI2V 视频模型"},
    {"engine": "wan2_2", "kind": "vae",
     "filename": "wan2.2_vae.safetensors",
     "note": "Wan2.2 的 VAE"},
    {"engine": "character_lora", "kind": "lora",
     "filename": "xuebao_best.safetensors",
     "note": "雪宝角色 LoRA"},
    {"engine": "ipadapter", "kind": "ipadapter",
     "filename": "ip-adapter.safetensors",
     "note": "FLUX IP-Adapter 锁脸（须是 proj.weight 单 Linear 结构）"},
    {"engine": "ipadapter", "kind": "clip_vision",
     "filename": "clip-vit-large-patch14/model.safetensors",
     "note": "IP-Adapter 的视觉编码器（必须输出 768 维，不能用 ViT-H-14 的 1280 维）"},
    {"engine": "uso", "kind": "model_patch",
     "filename": "uso-flux1-projector-v1.safetensors",
     "note": "USO 角色一致性投影器"},
    {"engine": "uso", "kind": "lora",
     "filename": "uso-flux1-dit-lora-v1.safetensors",
     "note": "USO 角色一致性 LoRA"},
]


def ensure_dirs() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def comfy_url(path: str) -> str:
    """拼 ComfyUI 完整 URL。"""
    return f"{COMFY_API}/{path.lstrip('/')}"
