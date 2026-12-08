#!/usr/bin/env python3
"""4K 成品生成：1024 出图 → 整图 RealESRGAN x4

用法：
  python3 upscale_face.py --in output/x.png --out output/x_4k.png
  python3 upscale_face.py --in output/x.png --out output/x_4k.png --model RealESRGAN_x2.pth

⚠️ 耗时提示：1024 → 4096 的 RealESRGAN x4 在本机 MPS 上约 25–40 分钟。
   要更快：用 --model RealESRGAN_x2.pth（→2048），或直接把 FLUX 出图尺寸提到 2048 再 LANCZOS 到 4096。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid

COMFY = os.environ.get("COMFY_URL", "http://127.0.0.1:8188")
CV_PY = "/Users/jiahu/WorkBuddy/2026-10-26-08-36-38/ai-image/ComfyUI/.venv/bin/python"


def post(path: str, payload: dict, timeout: int = 120) -> dict:
    req = urllib.request.Request(
        COMFY + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def get(path: str, timeout: int = 60) -> dict:
    with urllib.request.urlopen(COMFY + path, timeout=timeout) as r:
        return json.loads(r.read())


def upload(path: str) -> str:
    name = os.path.basename(path)
    with open(path, "rb") as f:
        data = f.read()
    boundary = "----UP" + uuid.uuid4().hex[:12]
    body = b"".join([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="image"; filename="{name}"\r\n'.encode(),
        b"Content-Type: application/octet-stream\r\n\r\n",
        data,
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    req = urllib.request.Request(
        COMFY + "/upload/image", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        up = json.loads(r.read())
    return up.get("name") or name


def upscale(path: str, model: str) -> str:
    img = upload(path)
    wf = {
        "1": {"class_type": "LoadImage", "inputs": {"image": img}},
        "2": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": model}},
        "3": {"class_type": "ImageUpscaleWithModel",
              "inputs": {"upscale_model": ["2", 0], "image": ["1", 0]}},
        "4": {"class_type": "SaveImage",
              "inputs": {"filename_prefix": "upsc", "images": ["3", 0]}},
    }
    pid = post("/prompt", {"prompt": wf})["prompt_id"]
    print(f"[upscale] prompt_id={pid} 等待完成（可能 25–40 分钟）…", flush=True)
    t0 = time.time()
    while time.time() - t0 < 7200:
        h = get("/history/" + pid)
        if pid in h:
            for o in h[pid].get("outputs", {}).values():
                for im in o.get("images", []):
                    return f"{im.get('subfolder','')}/{im['filename']}".lstrip("/")
            raise RuntimeError("超分没有输出")
        time.sleep(5)
    raise TimeoutError("超分超时")


def download(name: str, out: str) -> None:
    url = (f"{COMFY}/view?filename={urllib.parse.quote(os.path.basename(name))}"
           f"&subfolder={urllib.parse.quote(os.path.dirname(name))}&type=output")
    with urllib.request.urlopen(url, timeout=600) as resp:
        data = resp.read()
    open(out, "wb").write(data)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="inp", required=True)
    ap.add_argument("--out", dest="out", required=True)
    ap.add_argument("--model", default="RealESRGAN_x4.pth")
    ap.add_argument("--target", type=int, default=0, help=">0 时额外 LANCZOS 到该边长")
    args = ap.parse_args()

    if not os.path.exists(args.inp):
        print("输入不存在:", args.inp, file=sys.stderr)
        return 1

    name = upscale(args.inp, args.model)
    print("[upscale] 完成:", name, flush=True)
    download(name, args.out)

    if args.target:
        code = f'''
from PIL import Image
im = Image.open({args.out!r}).convert("RGB")
im = im.resize(({args.target}, {args.target}), Image.LANCZOS)
im.save({args.out!r})
print("resized to", im.size)
'''
        r = subprocess.run([CV_PY, "-c", code], capture_output=True, text=True)
        print(r.stdout.strip() or r.stderr[-300:])

    code2 = f'''
from PIL import Image
im = Image.open({args.out!r})
print("最终尺寸:", im.size)
'''
    subprocess.run([CV_PY, "-c", code2])
    return 0


if __name__ == "__main__":
    sys.exit(main())
