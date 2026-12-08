"""本地视频能力探测。

回答用户提出的核心问题：「本地模型单次最长、最清晰的视频生成能力」。

探测维度：引擎 / 分辨率 / 帧数 / 步数 / 首尾帧模式 / 内存与 swap。
产出 capability.json，供引擎换算时长预算。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import config, workflows
from .comfy import ComfyClient

PROBE_IMAGE = Path("/tmp/manju_probe_start.png")


def _swap_gb() -> float:
    try:
        out = subprocess.run(["sysctl", "vm.swapusage"], capture_output=True,
                             text=True, timeout=10).stdout
        used = out.split("used=")[1].split("M")[0].strip()
        return round(float(used) / 1024, 2)
    except Exception:  # noqa: BLE001
        return -1.0


def _ensure_probe_image() -> Path:
    """准备一张干净的人像作为探测首帧。"""
    if PROBE_IMAGE.exists():
        return PROBE_IMAGE
    src = config.COMFY_INPUT / "avatar_clean_bg_0.30.png"
    if src.exists():
        PROBE_IMAGE.write_bytes(src.read_bytes())
        return PROBE_IMAGE
    # 退而求其次：用 ComfyUI input 里任意一张图
    for cand in sorted(config.COMFY_INPUT.glob("*.png")):
        PROBE_IMAGE.write_bytes(cand.read_bytes())
        return PROBE_IMAGE
    raise FileNotFoundError("没有可用于探测的图片")


def probe_case(client: ComfyClient, *, tag: str, width: int, height: int,
               frames: int, steps: int, cfg: float, lora: str | None,
               prompt: str = "the subject slowly turns head to the right, "
                             "hair blown by wind, camera gently pushes in",
               negative: str = config.NEGATIVE_PHOTO,
               timeout: int = 7200) -> dict[str, Any]:
    """跑一格探测，返回实测数据。"""
    img = _ensure_probe_image()
    try:
        name = client.upload_image(img)
    except Exception as e:  # noqa: BLE001
        return {"tag": tag, "ok": False, "error": f"上传失败: {e}"}

    swap_before = _swap_gb()
    wf = workflows.wan_image_to_video(
        name, prompt, negative, width=width, height=height, frames=frames,
        steps=steps, cfg=cfg, lora=lora, prefix=f"manju/probe/{tag}")

    t0 = time.time()
    try:
        pid = client.queue(wf)
    except Exception as e:  # noqa: BLE001
        return {"tag": tag, "ok": False, "error": str(e)}

    try:
        entry = client.wait(pid, timeout=timeout, poll=6)
    except Exception as e:  # noqa: BLE001
        return {"tag": tag, "ok": False, "error": str(e)}

    elapsed = time.time() - t0
    files = client.output_files(entry)
    return {
        "tag": tag, "ok": True,
        "width": width, "height": height,
        "frames": frames, "video_seconds": round(frames / config.FPS, 2),
        "steps": steps, "cfg": cfg,
        "lora": bool(lora),
        "total_seconds": round(elapsed, 1),
        "seconds_per_step": round(elapsed / steps, 1),
        "swap_before_gb": swap_before,
        "swap_after_gb": _swap_gb(),
        "files": [str(f) for f in files],
    }


def probe_all(aspect: str = "vertical", quick: bool = False) -> dict[str, Any]:
    """跑完整探测矩阵。quick=True 只跑最小一格。"""
    client = ComfyClient()
    health = client.health()
    if not health.get("ok"):
        return {"ok": False, "error": "ComfyUI 不可用", "health": health}

    a = config.ASPECTS.get(aspect, config.ASPECTS["vertical"])
    turbo = workflows.WAN_TURBO_LORA

    if quick:
        cases = [dict(tag="quick", width=a.width, height=a.height, frames=49,
                      steps=4, cfg=1.0, lora=turbo)]
    else:
        cases = [
            # 竖屏（优先交付画幅）
            dict(tag="v_480x832_49f_4step_turbo", width=a.width, height=a.height,
                 frames=49, steps=4, cfg=1.0, lora=turbo),
            dict(tag="v_480x832_81f_4step_turbo", width=a.width, height=a.height,
                 frames=81, steps=4, cfg=1.0, lora=turbo),
            dict(tag="v_480x832_121f_4step_turbo", width=a.width, height=a.height,
                 frames=121, steps=4, cfg=1.0, lora=turbo),
            # 原始 8 步作为画质基准
            dict(tag="v_480x832_49f_8step_raw", width=a.width, height=a.height,
                 frames=49, steps=8, cfg=3.5, lora=None),
            # 横屏能力
            dict(tag="h_832x480_81f_4step_turbo", width=832, height=480,
                 frames=81, steps=4, cfg=1.0, lora=turbo),
            # 720p 画质上限
            dict(tag="v_704x1280_81f_4step_turbo", width=704, height=1280,
                 frames=81, steps=4, cfg=1.0, lora=turbo),
        ]

    results = []
    for c in cases:
        print(f"[探测] {c['tag']} …", flush=True)
        r = probe_case(client, **c)
        print(f"  → {r.get('total_seconds', r.get('error'))}s "
              f"({r.get('seconds_per_step','?')}s/步)", flush=True)
        results.append(r)

    ok = [r for r in results if r.get("ok")]
    longest = max(ok, key=lambda r: r["video_seconds"]) if ok else None
    fastest = min(ok, key=lambda r: r["total_seconds"]) if ok else None
    return {
        "ok": bool(ok),
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "machine": _machine_info(),
        "comfyui": health,
        "aspect": aspect,
        "cases": results,
        "longest": longest,
        "fastest": fastest,
        "notes": [
            "fp8 权重在 MPS 上不可用（Undefined type Float8_e4m3fn），量化只能走 GGUF",
            "fp32 与 fp16 在本机速度接近，MPS 的 fp16 是模拟的",
            "跑视频前须卸载 LM Studio 模型并重启 ComfyUI，否则 swap 颠簸拖慢 10 倍",
        ],
    }


def _machine_info() -> dict[str, Any]:
    import platform
    info = {"platform": platform.platform(), "python": platform.python_version()}
    try:
        out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True,
                             text=True, timeout=10).stdout.strip()
        info["ram_gb"] = round(int(out) / 1073741824)
    except Exception:  # noqa: BLE001
        pass
    try:
        out = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
        info["cpu"] = out
    except Exception:  # noqa: BLE001
        pass
    info["swap_gb"] = _swap_gb()
    info["comfy_root"] = str(config.COMFY_ROOT)
    info["models"] = _model_inventory()
    return info


def _model_inventory() -> dict[str, Any]:
    root = config.COMFY_ROOT / "models"
    out: dict[str, Any] = {}
    for sub in ("diffusion_models", "loras", "vae", "text_encoders", "clip",
                "clip_vision", "checkpoints", "upscale_models"):
        d = root / sub
        if not d.exists():
            continue
        files = [f.name for f in d.iterdir()
                 if f.is_file() and f.suffix in (".safetensors", ".gguf", ".pth")]
        if files:
            out[sub] = files
    return out
