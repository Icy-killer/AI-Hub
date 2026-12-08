#!/usr/bin/env python3
"""局部重绘工具：只重画指定区域（如眼皮、痣位置）

用法：
  python3 inpaint_face.py --in 图.png --mask "eyes" --out 结果.png --lora xuebao_best.safetensors
  python3 inpaint_face.py --in 图.png --mask "eyes,nose" --out 结果.png --seed 42

支持的 mask 区域：
  eyes    双眼（含上睑及褶皱区）
  brow    眉毛
  nose    鼻子
  mouth   嘴
  moles   痣（按真人基准位置自动打点）
  left_eye / right_eye
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

import numpy as np
from PIL import Image

BASE = os.path.dirname(os.path.abspath(__file__))
COMFY = "http://127.0.0.1:8188"
COMFY_ROOT = "/Users/jiahu/WorkBuddy/2026-10-26-08-36-38/ai-image/ComfyUI"
FLUX = "/Users/jiahu/Documents/AI use/Mod/comfyui/checkpoints/flux1-dev-fp8.safetensors"
T5 = "/Users/jiahu/Documents/AI use/Mod/comfyui/text_encoders/t5xxl_fp8_e4m3fn_scaled.safetensors"
CLIP_L = "/Users/jiahu/Documents/AI use/Mod/comfyui/clip/clip_l.safetensors"
VAE = "/Users/jiahu/Documents/AI use/Mod/comfyui/vae/ae.safetensors"

# MediaPipe 关键点索引
IDX = {
    "eye_l": [33, 133, 160, 158, 153, 144, 145, 163, 7, 33, 246, 161, 160, 159, 158, 157],
    "eye_r": [362, 263, 387, 385, 386, 374, 373, 390, 249, 362, 398, 388, 387, 386, 385, 384],
    "brow_l": [70, 63, 105, 66, 107],
    "brow_r": [300, 293, 334, 296, 336],
    "nose": [168, 6, 197, 195, 5, 4, 1, 19, 94, 2, 98, 327, 129, 358, 49, 279],
    "mouth": [61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291, 409, 270, 269, 267, 0, 37, 39, 40, 185],
    # 真人基准痣位（相对脸框）：右眉心 (+0.19,0.29) / 下巴左 (-0.15,0.72) / 右颊 (+0.29,0.35)
}


def face_points(path):
    """用 MediaPipe 取关键点，返回像素坐标"""
    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import vision
    from mediapipe.tasks.python.core.base_options import BaseOptions

    lm = vision.FaceLandmarker.create_from_options(
        vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=os.path.expanduser("~/.mediapipe/models/face_landmarker.task")),
            running_mode=vision.RunningMode.IMAGE, num_faces=1))
    img = cv2.imread(path)
    h, w = img.shape[:2]
    mpimg = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    res = lm.detect(mpimg)
    if not res.face_landmarks:
        return None
    L = res.face_landmarks[0]
    P = np.array([[p.x * w, p.y * h] for p in L], float)
    xs = [p.x * w for p in L]
    ys = [p.y * h for p in L]
    return P, min(xs), max(xs), min(ys), max(ys), w, h


def build_mask(path, regions, out_mask, expand=1.35):
    P, x0, x1, y0, y1, w, h = face_points(path)
    if P is None:
        raise RuntimeError("未检出人脸")
    fw = x1 - x0
    mask = np.zeros((h, w), np.uint8)
    import cv2
    ALIAS = {"eyes": ["eye_l", "eye_r"], "eye": ["eye_l", "eye_r"],
             "brow": ["brow_l", "brow_r"], "left_eye": ["eye_l"], "right_eye": ["eye_r"]}
    for r in regions:
        r = r.strip()
        keys = ALIAS.get(r, [r])
        if r == "moles":
            spots = [(0.19, 0.29), (-0.15, 0.72), (0.29, 0.35), (-0.30, 0.34)]
            for rx, ry in spots:
                cx = (x0 + x1) / 2 + rx * fw
                cy = y0 + ry * (y1 - y0)
                rr = max(6, int(fw * 0.035))
                cv2.circle(mask, (int(cx), int(cy)), rr, 255, -1)
            continue
        for kk in keys:
            if kk not in IDX:
                continue
            pts = P[IDX[kk]].astype(np.int32)
            cx, cy = pts[:, 0].mean(), pts[:, 1].mean()
            # 放大遮罩以便重绘整个眼皮褶皱区
            sx = (pts[:, 0].max() - pts[:, 0].min()) * expand
            sy = (pts[:, 1].max() - pts[:, 1].min()) * expand * 1.8
            l = max(0, int(cx - sx)); rr = min(w, int(cx + sx))
            t = max(0, int(cy - sy)); b = min(h, int(cy + sy))
            cv2.rectangle(mask, (l, t), (rr, b), 255, -1)
    # 羽化
    mask = cv2.GaussianBlur(mask, (0, 0), max(3, int(fw * 0.012)))
    Image.fromarray(mask).save(out_mask)
    return out_mask


def q(prompt, neg, seed, steps, guidance, lora, lora_strength, mask_path, img_path, denoise):
    """构造 FLUX inpaint 图（照 gen.py 的加载方式）"""
    G = {}

    def add(cls, inputs):
        k = str(len(G) + 1)
        G[k] = {"class_type": cls, "inputs": inputs}
        return k

    # checkpoint（自带 CLIP-L + VAE）
    ckpt = add("CheckpointLoaderSimple", {"ckpt_name": "flux1-dev-fp8.safetensors"})
    clip = add("DualCLIPLoader", {
        "clip_name1": "clip_l.safetensors",
        "clip_name2": "t5xxl_fp8_e4m3fn_scaled.safetensors",
        "type": "flux", "device": "default"})
    vae = add("VAELoader", {"vae_name": "ae.safetensors"})

    t_pos = add("CLIPTextEncode", {"text": prompt, "clip": [clip, 0]})
    t_neg = add("CLIPTextEncode", {"text": neg, "clip": [clip, 0]})

    img = add("LoadImage", {"image": img_path})
    msk = add("LoadImage", {"image": mask_path})
    mask = add("ImageToMask", {"image": [msk, 0], "channel": "red"})

    latent = add("VAEEncodeForInpaint", {
        "pixels": [img, 0], "vae": [vae, 0], "mask": [mask, 0], "grow_mask_by": 16})

    model_ref = [ckpt, 0]
    if lora:
        n_lora = add("LoraLoaderModelOnly", {
            "lora_name": lora, "strength_model": lora_strength, "model": model_ref})
        model_ref = [n_lora, 0]

    ms = add("ModelSamplingFlux", {
        "max_shift": 1.15, "base_shift": 0.5, "width": 1024, "height": 1024, "model": model_ref})
    ks = add("KSampler", {
        "seed": seed, "steps": steps, "cfg": guidance, "sampler_name": "euler",
        "scheduler": "simple", "denoise": denoise,
        "model": [ms, 0], "positive": [t_pos, 0], "negative": [t_neg, 0],
        "latent_image": [latent, 0]})
    dec = add("VAEDecode", {"samples": [ks, 0], "vae": [vae, 0]})
    add("SaveImage", {"images": [dec, 0], "filename_prefix": "inpaint"})
    return G


def post(path, data):
    req = urllib.request.Request(COMFY + path, data=json.dumps(data).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read())


def upload(path):
    name = os.path.basename(path)
    data = open(path, "rb").read()
    boundary = "----X" + "0"*8
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(COMFY + "/upload/image", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    r = json.loads(urllib.request.urlopen(req, timeout=120).read())
    return r.get("name", name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--mask", required=True, help="逗号分隔：eyes,brow,nose,mouth,moles")
    ap.add_argument("--out", required=True)
    ap.add_argument("--lora", default="xuebao_best.safetensors")
    ap.add_argument("--lora-strength", type=float, default=1.0)
    ap.add_argument("--prompt", default=None)
    ap.add_argument("--neg", default="blurry, deformed, extra limbs, watermark, text, low quality, cartoon, 3d render")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--steps", type=int, default=25)
    ap.add_argument("--guidance", type=float, default=3.5)
    ap.add_argument("--denoise", type=float, default=0.55)
    ap.add_argument("--size", default="1024x1024")
    args = ap.parse_args()

    regions = [r for r in args.mask.split(",") if r.strip()]
    mask_path = "/tmp/inpaint_mask.png"
    build_mask(args.inp, regions, mask_path)
    print(f"[mask] {regions} -> {mask_path}")

    up_img = upload(args.inp)
    up_mask = upload(mask_path)

    prompt = args.prompt or (
        "Studio portrait photograph of the SAME woman as in the reference photo. "
        "Her eyes are dark brown with a visible double eyelid crease folded above the upper lid. "
        "A small mole on her face. Natural skin texture with fine pores, sharp focus on the eyes.")

    graph = q(prompt, args.neg, args.seed, args.steps, args.guidance,
              args.lora, args.lora_strength, up_mask, up_img, args.denoise)
    r = post("/prompt", {"prompt": graph})
    pid = r["prompt_id"]
    print(f"[inpaint] prompt_id={pid}")

    import time
    for _ in range(600):
        time.sleep(2)
        h = json.loads(urllib.request.urlopen(COMFY + f"/history/{pid}", timeout=30).read())
        if pid in h:
            out = h[pid]["outputs"]
            for k, v in out.items():
                for fn in v.get("images", []):
                    # 直接从 ComfyUI output 目录读（view 接口在本机会返回缓存）
                    sub = fn.get("subfolder", "")
                    src = os.path.join(COMFY_ROOT, "output", sub, fn["filename"])
                    if os.path.exists(src):
                        import shutil
                        shutil.copy(src, args.out)
                    else:
                        url = f"{COMFY}/view?filename={fn['filename']}&subfolder={sub}&type=output&t={time.time()}"
                        data = urllib.request.urlopen(url, timeout=120).read()
                        open(args.out, "wb").write(data)
                    print(f"[inpaint] 完成 -> {args.out}  (源: {src})")
                    return 0
    print("超时"); return 1


if __name__ == "__main__":
    sys.exit(main())
