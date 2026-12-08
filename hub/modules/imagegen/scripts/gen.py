#!/usr/bin/env python3
"""雪宝 · 4K 真人图生成器（ComfyUI + FLUX.1-dev + FLUX IP-Adapter）

用法：
  # 纯文字路线
  python3 gen.py --prompt "..." --size 1024x1024 --out output/x.png

  # IP-Adapter 锁脸（推荐）
  python3 gen.py --prompt "..." --ref photos/REAL_照片10_车内正面素颜.jpg --ip-scale 0.75 --out output/x.png

  # 加风格 LoRA
  python3 gen.py --prompt "..." --lora super_realism.safetensors --lora-strength 0.5 --out output/x.png

  # 4K 成品（1024 出图 + RealESRGAN 超分）
  python3 gen.py --prompt "..." --size 1024x1024 --upscale 4 --out output/x4k.png
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request

COMFY = os.environ.get("COMFY_URL", "http://127.0.0.1:8188")

DEFAULT_NEG = (
    "illustration, anime, cartoon, drawing, painting, sketch, 3d render, cgi, doll, "
    "mannequin, wax figure, plastic skin, over-smoothed skin, airbrushed, beauty filter, "
    "porcelain skin, heavy makeup, glamorous makeup, dramatic false eyelashes, heavy contouring, "
    "HDR glow, oversaturated, deformed face, distorted eyes, cross-eyed, asymmetrical eyes, "
    "extra limbs, extra fingers, mutated hands, bad anatomy, blurry, lowres, low resolution, "
    "jpeg artifacts, watermark, text, logo, signature, western face, caucasian, blonde hair, "
    "round chubby face, wide face, double chin, sunken cheeks, sharp angular jaw, pointed chin, "
    "thin lips, hooked nose, blue eyes, green eyes"
)

IDENTITY = (
    "a 25-26 years old Chinese woman from Northeast China, RAW authentic photograph, "
    "unretouched skin with visible pores and natural fine texture, minimal natural makeup, "
    "soft oval-oblong face with a narrow jawline and softly rounded chin, defined but gentle "
    "jaw contour, narrow cheeks with a bit of flesh, gentle cheekbones, deep-set almond eyes "
    "with narrow clearly-defined double eyelids, dark brown almost-black irises, natural "
    "straight brows slightly thicker in the middle, low flat nose bridge with a slightly "
    "rounded blunt nose tip, thinner medium lips in a natural muted rose tone, "
    "a small dark mole high on her right eyebrow near the forehead, a small mole just below "
    "the center of her lower lip, a small mole on the left side of her chin, "
    "very long straight jet-black thick hair with natural middle part, a few fine wispy "
    "strands at the forehead, hair falling past the chest, "
    "light warm beige skin tone, calm gentle patient gaze"
)

SAME = (
    "the SAME woman as in the reference photo, identical face, identical facial structure, "
    "identical mole positions, identical age, high facial fidelity, face like a real person"
)


# ────────────────────────── ComfyUI 通信 ──────────────────────────
def api(path: str, payload: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(
        COMFY + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def api_get(path: str, timeout: int = 60) -> dict:
    req = urllib.request.Request(COMFY + path, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def upload_image(path: str) -> str:
    name = os.path.basename(path)
    with open(path, "rb") as f:
        data = f.read()
    boundary = "----DSHBOUND" + str(random.randint(10**8, 10**9))
    body = b"".join([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="image"; filename="{name}"\r\n'.encode(),
        b"Content-Type: application/octet-stream\r\n\r\n",
        data,
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    req = urllib.request.Request(
        COMFY + "/upload/image",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=180) as r:
        out = json.loads(r.read())
    return out.get("name") or out.get("subfolder", "") + "/" + name


def queue_prompt(wf: dict) -> str:
    try:
        out = api("/prompt", {"prompt": wf})
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise RuntimeError("提交失败 " + str(e.code) + ": " + body[:3000]) from None
    if out.get("node_errors"):
        raise RuntimeError("节点错误: " + json.dumps(out["node_errors"], ensure_ascii=False)[:3000])
    return out["prompt_id"]


def wait_history(pid: str, timeout: int = 3600) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        h = api_get("/history/" + pid, timeout=60)
        if pid in h:
            return h[pid]
        time.sleep(3)
    raise TimeoutError("等待出图超时")


def download_output(hist: dict, out_path: str) -> str:
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    for node_out in hist.get("outputs", {}).values():
        for img in node_out.get("images", []):
            url = (
                f"{COMFY}/view?filename={urllib.parse.quote(img['filename'])}"
                f"&subfolder={urllib.parse.quote(img.get('subfolder',''))}"
                f"&type={img.get('type','output')}"
            )
            with urllib.request.urlopen(url, timeout=300) as r:
                data = r.read()
            with open(out_path, "wb") as f:
                f.write(data)
            return out_path
    raise RuntimeError("没有输出图像: " + json.dumps(hist.get("outputs", {}), ensure_ascii=False)[:800])


import urllib.parse  # noqa: E402


# ────────────────────────── 工作流构建 ──────────────────────────
def build_workflow(
    prompt: str,
    neg: str,
    width: int,
    height: int,
    steps: int,
    cfg: float,
    seed: int,
    lora: str | None,
    lora_strength: float,
    ref_image: str | None,
    ip_scale: float,
    upscale: int,
    flux_lora: str | None,
    guidance: float = 3.5,
    uso_image: str | None = None,
    uso_strength: float = 1.0,
) -> dict:
    """FLUX.1-dev (GGUF) 出图工作流；ref_image 非空时挂 x-flux-comfyui 的 IP-Adapter。"""
    nodes: dict = {}
    links: list = []

    def nid() -> str:
        # 注意：不能用 `a, b = nid(), nid()` —— 同一表达式内 len(nodes) 不变，会产生重复 ID
        return str(len(nodes) + 1)

    def add(class_type: str, inputs: dict) -> str:
        """分配唯一 ID 并登记节点（必须先 add 再取下一个 ID）"""
        i = nid()
        nodes[i] = {"class_type": class_type, "inputs": inputs}
        return i

    # --- 官方 checkpoint（自带 CLIP-L + T5 + VAE）---
    n_ckpt = nid()
    nodes[n_ckpt] = {
        "class_type": "CheckpointLoaderSimple",
        "inputs": {"ckpt_name": "flux1-dev-fp8.safetensors"},
    }
    n_clip = nid()
    nodes[n_clip] = {
        "class_type": "DualCLIPLoader",
        "inputs": {
            "clip_name1": "clip_l.safetensors",
            "clip_name2": "t5xxl_fp8_e4m3fn_scaled.safetensors",
            "type": "flux",
            "device": "default",
        },
    }
    n_t1 = add("CLIPTextEncode", {"text": prompt, "clip": [n_clip, 0]})
    n_t2 = add("ConditioningZeroOut", {"conditioning": [n_t1, 0]})

    # --- 模型（来自 checkpoint）---
    n_unet = nid()
    nodes[n_unet] = {
        "class_type": "ModelSamplingFlux",
        "inputs": {
            "model": [n_ckpt, 0],
            "max_shift": 1.15,
            "base_shift": 0.5,
            "width": width,
            "height": height,
        },
    }
    n_vae = nid()
    nodes[n_vae] = {
        "class_type": "VAELoader",
        "inputs": {"vae_name": "ae.safetensors"},
    }

    # --- 可选 LoRA（flux-styles） ---
    model_ref = [n_unet, 0]
    if lora:
        n_lora = nid()
        nodes[n_lora] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": model_ref,
                "lora_name": lora,
                "strength_model": lora_strength,
            },
        }
        model_ref = [n_lora, 0]

    # --- IP-Adapter（x-flux-comfyui）---
    if ref_image:
        n_upload = nid()
        nodes[n_upload] = {
            "class_type": "LoadImage",
            "inputs": {"image": ref_image},
        }
        n_ipload = nid()
        nodes[n_ipload] = {
            "class_type": "LoadFluxIPAdapter",
            "inputs": {
                "ipadatper": "ip-adapter.safetensors",
                "clip_vision": "ViT-H-14_model.safetensors",
                "provider": "CPU",
            },
        }
        n_ipapply = nid()
        nodes[n_ipapply] = {
            "class_type": "ApplyFluxIPAdapter",
            "inputs": {
                "model": model_ref,
                "ip_adapter_flux": [n_ipload, 0],
                "image": [n_upload, 0],
                "ip_scale": ip_scale,
            },
        }
        model_ref = [n_ipapply, 0]

    # --- USO 角色参考（官方 FLUX.1-dev 角色一致性方案）---
    if uso_image:
        n_uso_img = add("LoadImage", {"image": uso_image})
        n_uso_cv = add("CLIPVisionLoader", {"clip_name": "sigclip_vision_patch14_384.safetensors"})
        n_uso_enc = add("CLIPVisionEncode", {"clip_vision": [n_uso_cv, 0], "image": [n_uso_img, 0], "crop": "center"})
        n_uso_patch = add("ModelPatchLoader", {"name": "uso-flux1-projector-v1.safetensors"})
        n_uso_lora = add("LoraLoaderModelOnly", {
            "model": model_ref,
            "lora_name": "uso-flux1-dit-lora-v1.safetensors",
            "strength_model": uso_strength,
        })
        n_uso_apply = add("USOStyleReference", {
            "model": [n_uso_lora, 0],
            "model_patch": [n_uso_patch, 0],
            "clip_vision_output": [n_uso_enc, 0],
        })
        model_ref = [n_uso_apply, 0]

    # --- 采样 ---
    n_empty = nid()
    nodes[n_empty] = {
        "class_type": "EmptySD3LatentImage",
        "inputs": {"width": width, "height": height, "batch_size": 1},
    }
    n_ks = nid()
    nodes[n_ks] = {
        "class_type": "KSampler",
        "inputs": {
            "seed": seed,
            "steps": steps,
            "cfg": cfg,
            "sampler_name": "euler",
            "scheduler": "simple",
            "denoise": 1.0,
            "model": model_ref,
            "positive": [n_t1, 0],
            "negative": [n_t2, 0],
            "latent_image": [n_empty, 0],
        },
    }
    n_dec = nid()
    nodes[n_dec] = {
        "class_type": "VAEDecode",
        "inputs": {"samples": [n_ks, 0], "vae": [n_vae, 0]},
    }

    # --- 可选超分（4K 成品）---
    img_ref = [n_dec, 0]
    if upscale >= 2:
        # ⚠️ RealESRGAN 全图 x4 在 MPS 上极慢（4096² 需 30+ 分钟）。
        #    建议改为「原生大尺寸出图」或「只对脸部裁切区超分」。
        n_up = nid()
        nodes[n_up] = {
            "class_type": "ImageUpscaleWithModel",
            "inputs": {
                "upscale_model": f"RealESRGAN_x{upscale}.pth",
                "image": img_ref,
            },
        }
        img_ref = [n_up, 0]

    n_save = nid()
    nodes[n_save] = {
        "class_type": "SaveImage",
        "inputs": {"filename_prefix": "XB_v1", "images": img_ref},
    }
    return nodes


# ────────────────────────── 入口 ──────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--neg", default=DEFAULT_NEG)
    ap.add_argument("--identity", action="store_true", help="前置身份核心描述")
    ap.add_argument("--same", action="store_true", help="追加 same-as-reference 句")
    ap.add_argument("--size", default="1024x1024")
    ap.add_argument("--steps", type=int, default=25)
    ap.add_argument("--cfg", type=float, default=1.0)
    ap.add_argument("--guidance", type=float, default=3.5, help="FLUX FluxGuidance")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--lora", default=None)
    ap.add_argument("--lora-strength", type=float, default=0.5)
    ap.add_argument("--ref", default=None, help="参考图本地路径（启用 IP-Adapter）")
    ap.add_argument("--ip-scale", type=float, default=0.75)
    ap.add_argument("--uso-image", default=None, help="USO 角色参考图路径")
    ap.add_argument("--uso-strength", type=float, default=1.0, help="USO LoRA 强度")
    ap.add_argument("--upscale", type=int, default=0, help="超分倍数（4 = 出 4K）")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    w, h = (int(x) for x in args.size.lower().split("x"))

    parts = []
    if args.identity:
        parts.append(IDENTITY)
    parts.append(args.prompt)
    if args.same:
        parts.append(SAME)
    full_prompt = ", ".join(parts)

    ref_name = None
    if args.ref:
        ref_name = upload_image(args.ref)
        print(f"[gen] 参考图已上传: {ref_name}", flush=True)

    uso_name = None
    if args.uso_image:
        uso_name = upload_image(args.uso_image)
        print(f"[gen] USO 角色参考图已上传: {uso_name}", flush=True)

    wf = build_workflow(
        full_prompt, args.neg, w, h, args.steps, args.cfg,
        args.seed or random.randint(1, 10**9),
        args.lora, args.lora_strength,
        ref_name, args.ip_scale, args.upscale, None, args.guidance,
        uso_name, args.uso_strength,
    )

    print(f"[gen] {w}x{h} steps={args.steps} cfg={args.cfg} ip={args.ip_scale}", flush=True)
    pid = queue_prompt(wf)
    print(f"[gen] prompt_id={pid}", flush=True)
    hist = wait_history(pid)
    path = download_output(hist, args.out)
    print(f"[gen] 完成 -> {path}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
