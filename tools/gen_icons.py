#!/usr/bin/env python3
"""贾虎 AI 工作台 · 图标批量生成器。

走本机 ComfyUI (FLUX.1-dev FP8) 出应用图标。
生成后统一裁成方形、缩放到多档尺寸，落到 AI-Hub/assets/icons/。

用法：
    python3 tools/gen_icons.py                # 生成全部
    python3 tools/gen_icons.py trader plant   # 只生成指定的
    python3 tools/gen_icons.py --sizes 256,512,1024
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "assets" / "icons"
COMFY = "http://127.0.0.1:8188"

# ComfyUI 实机的模型（从 /object_info 查到的真实可用值）
MODELS = {
    "ckpt": "flux1-dev-fp8.safetensors",
    "clip1": "clip_l.safetensors",
    "clip2": "t5-v1_1-xxl-encoder-Q4_K_M.gguf",
    "vae": "flux1-dev-vae.safetensors",
    "zimage": "z_image_turbo_int8_convrot.safetensors",
    "qwen": "qwen_3_4b_fp8_mixed.safetensors",
}

# ---- 图标定义 ----
# prompt 必须写出：主体 + 风格 + 配色 + 构图。FLUX 对英文提示词最敏感。
ICONS: dict[str, dict] = {
    "trader": {
        "name": "虎量化",
        "prompt": (
            "app icon, a stylized tiger head in low-poly faceted geometric art, "
            "warm amber gold faceted triangular planes, "
            "centered symmetrical composition, flat vector illustration, "
            "crisp clean edges, premium tech branding, "
            "isolated subject on a pure white background, "
            "no background plate, no rounded square frame, no border, "
            "just the tiger head shape floating alone"
        ),
    },
    "meeting": {
        "name": "会议纪要",
        "prompt": (
            "app icon, a modern microphone and sound waveform symbol combined, "
            "minimal geometric line art, soft teal and mint green on dark charcoal, "
            "clean centered composition, flat vector, crisp edges, "
            "professional audio software branding, square icon"
        ),
    },
    "news": {
        "name": "新闻日报",
        "prompt": (
            "app icon, a folded newspaper and a stylized globe combined, "
            "minimal flat vector illustration, cream white and deep red, "
            "dark slate background, centered composition, clean crisp edges, "
            "editorial branding, square icon"
        ),
    },
    "fortune": {
        "name": "玄枢运势",
        "prompt": (
            "app icon, an elegant celestial compass or astrolabe symbol, "
            "minimal geometric art, gold and deep purple gradient, "
            "dark navy background, centered symmetrical composition, "
            "flat vector illustration, mystical refined branding, square icon"
        ),
    },
    "handwriting": {
        "name": "手写字迹",
        "prompt": (
            "app icon, a fountain pen nib writing a flowing calligraphic stroke, "
            "minimal flat vector illustration, warm indigo blue and cream, "
            "light background, centered composition, clean crisp edges, "
            "refined stationery branding, square icon"
        ),
    },
    "console": {
        "name": "AI 生成控制台",
        "prompt": (
            "app icon, an abstract generative AI creation symbol, glowing "
            "prismatic gradient orb made of overlapping translucent geometric "
            "shapes, cyan magenta and violet, dark background, centered, "
            "modern tech branding, square icon"
        ),
    },
    "comfyui": {
        "name": "ComfyUI 引擎",
        "prompt": (
            "app icon, interconnected glowing nodes and flowing connection lines "
            "forming a neural graph, electric blue and cyan on near black, "
            "centered composition, flat modern tech illustration, square icon"
        ),
    },
    "xuebao": {
        "name": "雪宝",
        "prompt": (
            "app icon, a stylized portrait bust of a young person with snow-white "
            "hair, minimal geometric low-poly avatar, pale ice blue and white, "
            "deep navy background, centered composition, clean crisp edges, "
            "character branding, square icon"
        ),
    },
    "manju": {
        "name": "AI 漫剧",
        "prompt": (
            "app icon, a film clapperboard combined with a play triangle, "
            "minimal flat vector illustration, warm orange and deep red, "
            "dark charcoal background, centered composition, crisp edges, "
            "film production branding, square icon"
        ),
    },
    "lmstudio": {
        "name": "本地模型",
        "prompt": (
            "app icon, a stylized human brain formed from circuit traces and "
            "glowing neural pathways, minimal geometric art, violet and cyan, "
            "dark background, centered symmetrical composition, AI branding, "
            "square icon"
        ),
    },
    "plant": {
        "name": "植物养护",
        "prompt": (
            "app icon, a single elegant monstera leaf in a minimal ceramic pot, "
            "soft sage green and cream white, warm light beige background, "
            "centered composition, clean flat vector illustration, "
            "refined botanical branding, square icon"
        ),
    },
    "games": {
        "name": "老游戏工程",
        "prompt": (
            "app icon, a retro pixel-art game joystick and cartridge, "
            "8-bit arcade style, neon magenta and cyan on dark background, "
            "centered composition, nostalgic gaming branding, square icon"
        ),
    },
    "sku": {
        "name": "SKU 调研",
        "prompt": (
            "app icon, an elegant bar chart and data grid combined, "
            "minimal flat vector illustration, deep blue and copper orange, "
            "centered composition, clean crisp edges, business analytics branding, "
            "isolated subject on a pure white background, "
            "no background plate, no rounded square frame, no border"
        ),
    },
    "modifier": {
        "name": "修改器搜索",
        "prompt": (
            "app icon, a magnifying glass over a game controller, "
            "minimal flat vector illustration, lime green and charcoal, "
            "dark background, centered composition, crisp edges, square icon"
        ),
    },
    "steam": {
        "name": "Steam 限免",
        "prompt": (
            "app icon, a circular steam-powered gear emblem, minimal flat vector, "
            "steel blue and teal on dark navy, centered composition, "
            "clean crisp edges, gaming platform branding, square icon"
        ),
    },
    "modifier_search": {
        "name": "游戏修改器",
        "prompt": (
            "app icon, a game controller with a wrench overlay, minimal flat "
            "vector, green and dark slate, centered, crisp edges, square icon"
        ),
    },
}


def post_json(url: str, payload: dict, timeout: float = 30.0) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def get_json(url: str, timeout: float = 30.0) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def build_workflow(prompt: str, seed: int, prefix: str,
                   width: int = 1024, height: int = 1024, steps: int = 8,
                   fast: bool = True) -> dict:
    """构造 ComfyUI 工作流。

    fast=True  → Z-Image Turbo（8 步，快，图标够用）
    fast=False → FLUX.1-dev FP8（24 步，慢，质量更高）
    """
    if fast:
        return {
            "1": {"class_type": "UNETLoader",
                  "inputs": {"unet_name": MODELS["zimage"],
                             "weight_dtype": "default"}},
            "2": {"class_type": "CLIPLoader",
                  "inputs": {"clip_name": MODELS["qwen"], "type": "wan"}},
            "3": {"class_type": "VAELoader",
                  "inputs": {"vae_name": "ae.safetensors"}},
            "4": {"class_type": "CLIPTextEncode",
                  "inputs": {"text": prompt, "clip": ["2", 0]}},
            "5": {"class_type": "CLIPTextEncode",
                  "inputs": {"text": "", "clip": ["2", 0]}},
            "6": {"class_type": "EmptySD3LatentImage",
                  "inputs": {"width": width, "height": height, "batch_size": 1}},
            "7": {"class_type": "KSampler",
                  "inputs": {"seed": seed, "steps": steps, "cfg": 1.0,
                             "sampler_name": "euler", "scheduler": "simple",
                             "denoise": 1.0, "model": ["1", 0],
                             "positive": ["4", 0], "negative": ["5", 0],
                             "latent_image": ["6", 0]}},
            "8": {"class_type": "VAEDecode",
                  "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
            "9": {"class_type": "SaveImage",
                  "inputs": {"filename_prefix": prefix, "images": ["8", 0]}},
        }

    return {
        "1": {"class_type": "CheckpointLoaderSimple",
              "inputs": {"ckpt_name": MODELS["ckpt"]}},
        "2": {"class_type": "DualCLIPLoaderGGUF",
              "inputs": {"clip_name1": MODELS["clip1"], "clip_name2": MODELS["clip2"],
                         "type": "flux"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": MODELS["vae"]}},
        "4": {"class_type": "CLIPTextEncode",
              "inputs": {"text": prompt, "clip": ["2", 0]}},
        "5": {"class_type": "CLIPTextEncode",
              "inputs": {"text": "", "clip": ["2", 0]}},
        "6": {"class_type": "EmptySD3LatentImage",
              "inputs": {"width": width, "height": height, "batch_size": 1}},
        "7": {"class_type": "KSampler",
              "inputs": {"seed": seed, "steps": steps, "cfg": 1.0,
                         "sampler_name": "euler", "scheduler": "simple",
                         "denoise": 1.0, "model": ["1", 0],
                         "positive": ["4", 0], "negative": ["5", 0],
                         "latent_image": ["6", 0]}},
        "8": {"class_type": "VAEDecode",
              "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage",
              "inputs": {"filename_prefix": prefix, "images": ["8", 0]}},
    }


def wait_for(prompt_id: str, timeout: float = 600.0) -> dict | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            h = get_json(f"{COMFY}/history/{prompt_id}")
            if prompt_id in h:
                out = h[prompt_id].get("outputs", {})
                for node_out in out.values():
                    for img in node_out.get("images", []):
                        return img
                return None
        except Exception:
            pass
        time.sleep(1.5)
    return None


def resize(src: Path, stem: str, sizes: list[int]) -> list[Path]:
    """裁方 + 缩放多档。产出 <stem>.png（1024）、<stem>_512.png、<stem>_256.png…"""
    from PIL import Image
    out = []
    with Image.open(src) as im:
        im = im.convert("RGB")
        # 居中裁成正方形
        w, h = im.size
        side = min(w, h)
        im = im.crop(((w - side) // 2, (h - side) // 2,
                      (w - side) // 2 + side, (h - side) // 2 + side))
        for s in sorted(sizes, reverse=True):
            p = src.with_name(f"{stem}_{s}.png")
            im.resize((s, s), Image.LANCZOS).save(p, "PNG", optimize=True)
            out.append(p)
    return out


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sizes = [1024, 512, 256, 128]
    fast = True
    steps = 8
    for a in sys.argv[1:]:
        if a.startswith("--sizes="):
            sizes = [int(x) for x in a.split("=", 1)[1].split(",")]
        elif a == "--hd":
            fast = False
            steps = 24
        elif a.startswith("--steps="):
            steps = int(a.split("=", 1)[1])

    ICON_DIR.mkdir(parents=True, exist_ok=True)

    # 确认 ComfyUI 活着
    try:
        get_json(f"{COMFY}/system_stats")
    except Exception as e:
        print(f"❌ ComfyUI 连不上：{e}")
        print(f"   先启动：~/AI-Hub/bin/hubctl start comfyui")
        return 1

    targets = {k: v for k, v in ICONS.items() if not args or k in args}
    if not targets:
        print("没有匹配的目标")
        return 1

    client_id = str(uuid.uuid4())
    mode = "Z-Image Turbo" if fast else "FLUX.1-dev"
    print(f"模型：{mode} · {steps} 步 · 尺寸 1024×1024")
    print(f"目标 {len(targets)} 个图标\n")

    for i, (key, spec) in enumerate(targets.items()):
        prefix = f"aihub_icon/{key}"
        seed = 20261125 + i * 137
        print(f"[{i+1}/{len(targets)}] {key} ({spec['name']}) …", flush=True)
        try:
            r = post_json(f"{COMFY}/prompt",
                          {"prompt": build_workflow(spec["prompt"], seed, prefix,
                                                    steps=steps, fast=fast),
                           "client_id": client_id})
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            print(f"   ❌ 提交失败 HTTP {e.code}: {body[:400]}")
            continue

        pid = r.get("prompt_id")
        if not pid:
            print(f"   ❌ 没拿到 prompt_id: {r}")
            continue

        t0 = time.time()
        img = wait_for(pid)
        if not img:
            print("   ❌ 超时或没有产出")
            continue

        subfolder = img.get("subfolder", "")
        fname = img["filename"]
        url = f"{COMFY}/view?filename={fname}&subfolder={subfolder}&type=output"
        with urllib.request.urlopen(url, timeout=60) as resp:
            data = resp.read()
        raw = ICON_DIR / f"{key}_raw.png"
        raw.write_bytes(data)
        print(f"   ✅ {raw.name} ({len(data)//1024} KB, {int(time.time()-t0)}s)", flush=True)

        try:
            made = resize(raw, key, sizes)
            # 主文件（1024）另存一份无后缀的正式名
            for p in made:
                print(f"      → {p.name}")
            if made:
                final = ICON_DIR / f"{key}.png"
                if final.exists():
                    final.unlink()
                made[0].rename(final)
                print(f"      → {final.name}（正式）")
        except Exception as e:
            print(f"   ⚠️  缩放失败：{e}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
