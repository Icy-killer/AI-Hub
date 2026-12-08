"""MLX 视频引擎适配层（Apple Silicon 原生）。

两个候选引擎：
- `Blaizzy/mlx-video` + Wan2.2 TI2V-5B MLX q8：I2V，比 ComfyUI/MPS 快约 6 倍
- `dgrauet/ltx-2-mlx` + ltx-2.3-mlx-q4：**唯一原生支持首尾帧双控（FLF2V）**

与 ComfyUI 路线（`video.py`）接口一致：
    gen = MLXVideoGenerator(...)
    clip = gen.generate_clip(shot, keyframe, out_dir, start_frame=..., end_frame=...)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import config, media
from .schema import Shot


def _runtime_root() -> Path:
    return Path(os.environ.get("MANJU_ROOT", str(Path.home() / ".manju")))


@dataclass
class MLXEngineInfo:
    name: str
    repo: str
    model_dir: Path
    required_files: list[str]
    cli: str

    @property
    def available(self) -> bool:
        if not self.model_dir.exists():
            return False
        return all((self.model_dir / f).exists() for f in self.required_files)

    @property
    def missing(self) -> list[str]:
        return [f for f in self.required_files if not (self.model_dir / f).exists()]


def wan_mlx_info() -> MLXEngineInfo:
    """Wan2.2 MLX engine.

    The local copy was removed on 2026-11-19: it shipped without a VAE, so it
    could never decode frames, and the ComfyUI fp16 build (9.3 GiB) already
    covers the fast tier. The repo is kept here so the engine can be restored
    on demand, together with the missing vae.safetensors.
    """
    root = _runtime_root()
    return MLXEngineInfo(
        name="Wan2.2-TI2V-5B-MLX",
        repo="Anes1032/Wan2.2-TI2V-5B-mlx-q8",
        model_dir=root / "models" / "Wan2.2-TI2V-5B-mlx-q8",
        required_files=["model.safetensors", "t5_encoder.safetensors", "vae.safetensors"],
        cli="python -m mlx_video.models.wan_2.generate",
    )


def ltx_mlx_info() -> MLXEngineInfo:
    root = _runtime_root()
    return MLXEngineInfo(
        name="LTX-2.3-MLX",
        repo="dgrauet/ltx-2.3-mlx-q4",
        model_dir=root / "models" / "ltx-2.3-mlx-q4",
        required_files=["transformer-distilled.safetensors", "connector.safetensors",
                       "vae_decoder.safetensors", "vae_encoder.safetensors",
                       "tokenizer.json"],
        cli="ltx-2-mlx generate",
    )


def _mlx_venv() -> Path:
    """MLX 引擎的 Python 环境。

    `ltx-2-mlx` 装在 `~/.manju/models/ltx-2-mlx/.venv`（源码 uv venv），
    `mlx-video` 另装一个 venv。
    """
    root = _runtime_root()
    for cand in (root / "models" / "ltx-2-mlx" / ".venv" / "bin" / "python",
                 root / "models" / "mlx-video" / ".venv" / "bin" / "python"):
        if cand.exists():
            return cand
    return Path("/usr/bin/python3")


def _gemma_dir() -> Path | None:
    """本地 Gemma 3 12B（LTX 的文本编码器）目录。

    ltx-2-mlx 的 --gemma 默认是 HF repo id，离线/内网时会去连 Hub 超时。
    本地副本在 HF 缓存目录里（由 download_supervisor 下载、assemble_gemma 合并）。
    找不到就返回 None，让 CLI 用默认值。
    """
    cands = [
        Path(os.path.expanduser(
            "~/.cache/huggingface/hub/models--mlx-community--gemma-3-12b-it-4bit")),
        _runtime_root() / "models" / "gemma-3-12b-it-4bit",
    ]
    for c in cands:
        if (c / "model-00001-of-00002.safetensors").exists():
            return c
    return None


class MLXVideoGenerator:
    """MLX 视频生成器。接口与 `video.VideoGenerator` 对齐。"""

    def __init__(self, engine: str = "ltx", aspect: str = "vertical",
                 tier_name: str | None = None) -> None:
        self.engine = engine
        self.aspect = aspect
        self.info = ltx_mlx_info() if engine == "ltx" else wan_mlx_info()
        self.tier = config.tier(tier_name or config.VIDEO_TIER)

    # ------------------------------------------------------------ 规格

    def resolution(self) -> tuple[int, int]:
        """LTX-2.3 的原生工作分辨率 768×512（横）/ 512×768（竖）。"""
        if self.engine == "ltx":
            return (512, 768) if self.aspect == "vertical" else (768, 512)
        return (704, 1280) if self.aspect == "vertical" else (1280, 704)

    def frames_for(self, seconds: float) -> int:
        if self.engine == "ltx":
            # LTX 要求 8n+1
            n = max(9, min(257, int(round(seconds * 24))))
            n = ((n - 1) // 8) * 8 + 1
            return n
        return config.frames_for(seconds)

    # ------------------------------------------------------------ 生成

    def generate_clip(self, shot: Shot, keyframe: Path, out_dir: Path,
                      start_frame: Path | None = None,
                      end_frame: Path | None = None,
                      negative: str = "") -> Any:
        from .video import ClipResult
        out_dir.mkdir(parents=True, exist_ok=True)
        if not self.info.available:
            raise RuntimeError(
                f"{self.info.name} 权重不完整，缺：{', '.join(self.info.missing)}")

        w, h = self.resolution()
        frames = self.frames_for(shot.duration)
        prompt = shot.video_prompt or shot.get("action", "")
        dest = out_dir / f"{shot.id}.mp4"

        cmd = self._build_cmd(prompt, keyframe, start_frame, end_frame,
                              w, h, frames, dest)
        print(f"  MLX 命令: {' '.join(cmd[:8])} …", flush=True)

        t0 = time.time()
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
        elapsed = time.time() - t0
        if proc.returncode != 0 or not dest.exists():
            raise RuntimeError(
                f"{self.info.name} 生成失败：\n{(proc.stderr or '')[-1500:]}")

        last_png = out_dir / f"{shot.id}_last.png"
        try:
            media.extract_last_frame(dest, last_png)
        except Exception:  # noqa: BLE001
            last_png = None  # type: ignore[assignment]

        return ClipResult(
            shot_id=shot.id, path=dest, frames=frames,
            seconds=round(frames / (24 if self.engine == "ltx" else config.FPS), 2),
            seconds_taken=round(elapsed, 1),
            last_frame_path=last_png if last_png and last_png.exists() else None,
            meta={"engine": self.info.name, "width": w, "height": h,
                  "frames": frames},
        )

    def _build_cmd(self, prompt: str, keyframe: Path,
                   start_frame: Path | None, end_frame: Path | None,
                   w: int, h: int, frames: int, dest: Path) -> list[str]:
        py = str(_mlx_venv())

        if self.engine == "ltx":
            # ltx-2-mlx 的参数名是 --model（不是 --model-dir）—— 2026-11-25 实测修正。
            # 之前写成 --model-dir 会直接报 "unrecognized arguments"，LTX 链路从未跑通。
            cmd = [py, "-m", "ltx_pipelines_mlx.cli", "generate",
                   "--model", str(self.info.model_dir),
                   "--prompt", prompt,
                   "-H", str(h), "-W", str(w),
                   "-f", str(frames), "--frame-rate", "24",
                   "--distilled", "-o", str(dest)]
            # 文本编码器必须指本地 Gemma 目录：CLI 默认是 HF repo id
            # ("mlx-community/gemma-3-12b-it-4bit")，离线时会去连 Hub 超时。
            gemma = _gemma_dir()
            if gemma:
                cmd += ["--gemma", str(gemma)]
            # 首帧（接上一镜尾帧 → 无缝）
            if start_frame:
                cmd += ["--image", str(start_frame), "0", "1.0"]
            # 尾帧（双端锁 → 关键剧情镜）
            if end_frame:
                cmd += ["--image", str(end_frame), "last", "1.0"]
            return cmd

        # Wan2.2 MLX
        cmd = [py, "-m", "mlx_video.models.wan_2.generate",
               "--model-dir", str(self.info.model_dir),
               "--prompt", prompt,
               "--width", str(w), "--height", str(h),
               "--num-frames", str(frames),
               "--steps", "4", "--guide-scale", "1",
               "--output-path", str(dest)]
        if start_frame:
            cmd += ["--image", str(start_frame)]
        return cmd


def engine_status() -> dict[str, Any]:
    """两个 MLX 引擎的就绪状态。"""
    out = {}
    for key, fn in (("wan_mlx", wan_mlx_info), ("ltx_mlx", ltx_mlx_info)):
        info = fn()
        size = 0.0
        if info.model_dir.exists():
            for f in info.model_dir.rglob("*"):
                if f.is_file() and ".cache" not in f.parts:
                    size += f.stat().st_size
        out[key] = {
            "name": info.name,
            "repo": info.repo,
            "available": info.available,
            "missing": info.missing,
            "have_gb": round(size / 1e9, 2),
            "model_dir": str(info.model_dir),
            "cli": info.cli,
        }
    out["mlx_python"] = str(_mlx_venv())
    out["mlx_python_exists"] = _mlx_venv().exists()
    return out
