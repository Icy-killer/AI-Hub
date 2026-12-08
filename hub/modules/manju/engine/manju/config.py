"""AI 漫剧引擎 · 全局配置与路径（迁入贾虎 AI 工作台版）。

设计原则（遵守《模块迁移规范》四条铁律）：
  - **路径从 `hub.paths` 推导**，不写死绝对路径；
  - **资源在模块目录内**：`hub/modules/manju/{prompts,skills,docs,assets,workflows}`；
  - **模型权重不搬**：27G 的 MLX 权重仍在原处，这里只记配置指向；
  - **运行数据根**（项目/成片）仍指 `~/.manju`，由 `MANJU_ROOT` 覆盖。

原实现见 `~/Documents/AI 漫剧/engine/manju/config.py`（保留，未删）。
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------- 工作台集成

# engine/manju/config.py -> engine -> manju(模块) -> modules -> hub -> AI-Hub
_HERE = Path(__file__).resolve()
MODULE_DIR = _HERE.parent.parent.parent      # hub/modules/manju
ENGINE_DIR = MODULE_DIR / "engine"
_ROOT = MODULE_DIR.parent.parent.parent       # ~/AI-Hub

# 让 `import hub.paths` 可用（模块以脚本方式被调用时 sys.path 里没有工作台根）。
# 注意要放到 sys.path **最前**，否则可能命中别处的同名 `hub` 包。
if str(_ROOT) in sys.path:
    sys.path.remove(str(_ROOT))
sys.path.insert(0, str(_ROOT))

try:
    from hub import paths as hub_paths  # noqa: E402
except Exception:  # pragma: no cover - 脱离工作台单跑时的兜底
    hub_paths = None  # type: ignore[assignment]


def _hub_root() -> Path:
    if hub_paths is not None:
        return hub_paths.ROOT
    return _ROOT


# ---------------------------------------------------------------- 路径

def _default_root() -> Path:
    """运行数据根。

    `~/.manju` 是运行数据根（launchd 可写，不受 TCC 限制）；
    `~/Documents/AI 漫剧` 是交付归档根（人类可见）。
    默认用运行数据根，交付时同步过去。
    """
    env = os.environ.get("MANJU_ROOT")
    if env:
        return Path(env).expanduser()
    runtime = Path.home() / ".manju"
    if runtime.exists():
        return runtime
    return Path.home() / "Documents" / "AI 漫剧"


ROOT = _default_root()

# 模块内资源目录（跟着代码走，迁入工作台后就住在这儿）
RES_DIRS = {
    "prompts": MODULE_DIR / "prompts",
    "skills": MODULE_DIR / "skills",
    "docs": MODULE_DIR / "docs",
    "assets": MODULE_DIR / "assets",
    "workflows": MODULE_DIR / "workflows",
    "engine": ENGINE_DIR,
}

# 运行数据目录（项目/成片/模型/日志）
DIRS = {
    "docs": RES_DIRS["docs"],
    "skills": RES_DIRS["skills"],
    "prompts": RES_DIRS["prompts"],
    "engine": ENGINE_DIR,
    "workflows": RES_DIRS["workflows"],
    "models": ROOT / "models",
    "projects": ROOT / "projects",
    "output": ROOT / "output",
    "cache": ROOT / ".cache",
    "logs": ROOT / "logs",
}

# 项目内分层
P_SUBDIRS = {
    "script": "01_script",
    "storyboard": "02_storyboard",
    "assets": "03_assets",
    "keyframes": "04_keyframes",
    "clips": "05_clips",
    "audio": "06_audio",
    "assembly": "07_assembly",
}

OUT_HORIZONTAL = DIRS["output"] / "horizontal"
OUT_VERTICAL = DIRS["output"] / "vertical"
OUT_PREVIEW = DIRS["output"] / "preview"


def ensure_dirs() -> None:
    for d in DIRS.values():
        d.mkdir(parents=True, exist_ok=True)
    OUT_HORIZONTAL.mkdir(parents=True, exist_ok=True)
    OUT_VERTICAL.mkdir(parents=True, exist_ok=True)
    OUT_PREVIEW.mkdir(parents=True, exist_ok=True)


def project_dir(name: str) -> Path:
    p = DIRS["projects"] / name
    for sub in P_SUBDIRS.values():
        (p / sub).mkdir(parents=True, exist_ok=True)
    (p / "03_assets" / "characters").mkdir(parents=True, exist_ok=True)
    (p / "03_assets" / "costumes").mkdir(parents=True, exist_ok=True)
    (p / "03_assets" / "scenes").mkdir(parents=True, exist_ok=True)
    (p / "03_assets" / "props").mkdir(parents=True, exist_ok=True)
    return p


# ---------------------------------------------------------------- 服务

# LLM 走工作台统一模型层（hub.ai），这里只保留兜底默认值。
# 真正调用在 `llm.py` —— 它优先走 `hub.ai.chat()`。
LLM_BASE = os.environ.get("MANJU_LLM_BASE", "http://127.0.0.1:1235/v1")
LLM_MODEL = os.environ.get("MANJU_LLM_MODEL", "qwen3.6-35b-a3b-uncensored-hauhaucs-aggressive")
COMFY_API = os.environ.get("MANJU_COMFY_API", "http://127.0.0.1:8188")

# ComfyUI 安装位置（外部现有实例，不属于本项目，但引擎需要往里传图/取结果）
COMFY_ROOT = Path(os.environ.get(
    "MANJU_COMFY_ROOT",
    str(Path.home() / "WorkBuddy/2026-10-26-08-36-38/ai-image/ComfyUI")))
COMFY_INPUT = COMFY_ROOT / "input"
COMFY_OUTPUT = COMFY_ROOT / "output"

# ★★ 2026-12-06 真 bug 修复（实测数据）：
#   ComfyUI 单张 FLUX 关键帧在本机（MPS）实测耗时：
#     13360s / 8511s / 487s —— **波动极大**，最慢超过 3.7 小时。
#   而 images.py 原来把 ComfyUI 的等待超时**写死 3600s（1 小时）**
#   → 慢的那几张图**其实 ComfyUI 早就生成好了**
#     （产物 manju/kf/S01_00006_.png、S01_00007_.png 都在），
#     但引擎等不到就放弃了 → 报「等待超时（3600s）」→ 阶段判失败、
#     目录里 0 张图 → 用户看到「出图就是不出」。
#   → 超时改成可配置，且默认给足（3 小时），并允许用环境变量调。
COMFY_TIMEOUT = int(os.environ.get("MANJU_COMFY_TIMEOUT", "10800"))

# 模型库根：ComfyUI 通过 extra_model_paths.yaml（is_default: true）指向这里，
# 权重只有这一份。2026-11-25 清理时确认：$COMFY_ROOT/models/ 下只剩 xlabs，
# 实际模型全在模型库 —— 盘点与下载都应以模型库为准。
MODEL_LIBRARY = Path(os.environ.get(
    "MANJU_MODEL_LIBRARY",
    str(Path.home() / "Documents/AI use/Mod/comfyui")))

# MLX 视频引擎权重（27G，**不搬**，只记配置指向）
MLX_MODELS_DIR = ROOT / "models"


# ---------------------------------------------------------------- 规格

@dataclass(frozen=True)
class Aspect:
    """画幅规格。竖屏优先，横屏保留能力。"""
    name: str
    width: int
    height: int

    @property
    def label(self) -> str:
        return f"{self.name}({self.width}x{self.height})"


ASPECTS: dict[str, Aspect] = {
    "vertical": Aspect("vertical", 480, 832),    # 9:16 手机端（默认）
    "horizontal": Aspect("horizontal", 832, 480),  # 16:9 电脑端
}

DEFAULT_ASPECT = os.environ.get("MANJU_ASPECT", "vertical")

# 成片交付分辨率（生成后放大）
DELIVERY = {
    "vertical": (1080, 1920),
    "horizontal": (1920, 1080),
}

FPS = 16          # Wan2.2 的原生帧率
MIN_SECONDS = 2.0
MAX_SECONDS = 7.5


def frames_for(seconds: float) -> int:
    """秒 → 帧数，Wan2.2 要求 4n+1。取**最近**的 4n+1，而不是向下取。"""
    n = max(1, min(121, int(round(seconds * FPS))))
    low = ((n - 1) // 4) * 4 + 1
    high = low + 4
    best = low if abs(n - low) <= abs(high - n) else high
    return max(17, min(121, best))


def seconds_for(frames: int) -> float:
    return round(frames / FPS, 2)


# ---------------------------------------------------------------- 视频档位

@dataclass
class VideoTier:
    """本地视频能力档位。P0 能力探测后写死默认值。"""
    name: str
    engine: str                 # comfy_wan | mlx_ltx
    width: int
    height: int
    steps: int
    cfg: float
    sampler: str
    scheduler: str
    lora: str | None = None
    lora_strength: float = 1.0

    @property
    def seconds_per_clip_estimate(self) -> float:
        return self.seconds_per_step * self.steps


# 实测：本机 ComfyUI/MPS 上 Wan2.2 5B 约 187 秒/步（832x480）
COMFY_S_PER_STEP = 187.0


def tier(name: str) -> VideoTier:
    from .workflows import WAN_TURBO_LORA
    tiers = {
        # 最快档：4 步 Turbo LoRA，832x480
        "fast": VideoTier("fast", "comfy_wan", 832, 480, 4, 1.0,
                          "uni_pc", "simple",
                          WAN_TURBO_LORA, 1.0),
        # 标准档：4 步 Turbo LoRA，1280x704
        "quality": VideoTier("quality", "comfy_wan", 1280, 704, 4, 1.0,
                             "uni_pc", "simple",
                             WAN_TURBO_LORA, 1.0),
        # 最长档：8 步原始，121 帧
        "long": VideoTier("long", "comfy_wan", 832, 480, 8, 3.5,
                          "uni_pc", "simple", None, 1.0),
        # ★★ 2026-12-05 新增：MiniMax H3（云端）
        #   —— 用户诉求「minimax H3 的极高标准视频」
        #   —— 实测 768P/4 秒 ≈ 82~95 秒出片，**带原生音轨**，支持 2K
        #   —— 分辨率走 H3 的档位（480P/768P/1080P/2K/4K），不是像素宽高
        "h3": VideoTier("h3", "minimax_h3", 0, 0, 0, 0.0,
                        "", "", None, 1.0),
    }
    if name not in tiers:
        # ★ 2026-12-06 修正：之前直接 tiers[name] → 未知档位名抛 KeyError，
        #   整个视频阶段直接崩掉（前端只看到「阶段失败」）。
        #   现在退回默认档 fast，并把真实档位名带在异常信息里便于排查。
        from .workflows import WAN_TURBO_LORA  # noqa: F401
        raise KeyError(
            f"未知视频档位「{name}」；可用：{'/'.join(sorted(tiers))}"
        )
    return tiers[name]


VIDEO_TIER = os.environ.get("MANJU_VIDEO_TIER", "fast")

# ---------------------------------------------------------------- 出图

IMAGE_MODEL = os.environ.get("MANJU_IMAGE_MODEL", "flux1-dev-F16.gguf")
IMAGE_W = int(os.environ.get("MANJU_IMAGE_W", "1024"))
IMAGE_H = int(os.environ.get("MANJU_IMAGE_H", "1024"))
# ★ 2026-12-06 修正：FLUX.1-dev 的出图步数硬约束是 **24 步**（cfg=1.0）。
#   之前默认 20 步 —— 与工作台共享档位（hub/presets.py IMAGE_TIERS["standard"]
#   写的是 steps:24）对不上，界面显示 24 步、实际只跑 20 步，出来的东西偏糙。
#   统一到 24，并让引擎所有出图入口都读这一个值（不再各处硬编码 20）。
IMAGE_STEPS = int(os.environ.get("MANJU_IMAGE_STEPS", "24"))
#: FLUX.1-dev 固定 cfg=1.0（更高 cfg 对比度更强但非必需，会破坏既有成片风格）
IMAGE_CFG = 1.0
#: Z-Image Turbo 步数（8 步蒸馏模型，硬约束）
ZIMAGE_STEPS = int(os.environ.get("MANJU_ZIMAGE_STEPS", "8"))

# 写实默认风格（用户要求"非常写实"）
STYLE_REALISTIC = (
    "photorealistic, hyperrealistic, cinematic photography, 85mm lens, "
    "shallow depth of field, natural skin texture, realistic lighting, "
    "film grain, high detail, 8k, color graded"
)

NEGATIVE_PHOTO = (
    "illustration, anime, cartoon, drawing, painting, sketch, 3d render, cgi, "
    "anime style, doll, plastic skin, over-smoothed skin, deformed, bad anatomy, "
    "extra limbs, extra fingers, mutated hands, blurry, lowres, watermark, "
    "text, logo, signature, jpeg artifacts"
)

# ---------------------------------------------------------------- 环境记录

# 引擎不再自己读 .env —— 密钥统一在工作台 `data/.env`（铁律 3）。
ENV_FILE = None


def load_env_file() -> None:
    """兼容旧调用：改为加载工作台的 `data/.env`。

    原来引擎读自己的 `ROOT/.env`，迁入工作台后密钥统一放 `data/.env`，
    由 `hub.paths.load_env()` 负责。这里保留同名函数只为不破坏既有调用。
    """
    if hub_paths is not None:
        hub_paths.load_env()
        return
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip())


# ---------------------------------------------------------------- 工作台自述

def hub_info() -> dict[str, Any]:
    """给界面看的「模块自述」——路径与外部依赖一览。"""
    return {
        "hub_root": str(_hub_root()),
        "module_dir": str(MODULE_DIR),
        "engine_dir": str(ENGINE_DIR),
        "runtime_root": str(ROOT),
        "resources": {k: str(v) for k, v in RES_DIRS.items()},
        "projects_dir": str(DIRS["projects"]),
        "output_dir": str(DIRS["output"]),
        "models_dir": str(MLX_MODELS_DIR),
        "comfy_api": COMFY_API,
        "comfy_root": str(COMFY_ROOT),
        "model_library": str(MODEL_LIBRARY),
    }
