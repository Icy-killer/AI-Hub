#!/usr/bin/env python3
"""训练监控：定期检查进度，有新 checkpoint 就用 ComfyUI 出图归档

用法：
  python3 watch_train.py --interval 900      # 每 15 分钟检查一次
  python3 watch_train.py --once              # 只检查一次
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
COMFY = "http://127.0.0.1:8188"
COMFY_LORA_DIR = "/Users/jiahu/Documents/AI use/Mod/comfyui/loras"
WEIGHTS = "/Users/jiahu/lora_train/output/xuebao_flux_lora_v1"
LOG = "/tmp/train_6h3.log"
OUT = os.path.join(BASE, "output/迭代")

IDENTITY = (
    "Studio portrait photograph of the SAME woman as in the reference photo. "
    "Keep her face exactly as it appears in the reference photo - same features, same nose, "
    "same age, same slim youthful build. Do not change her face, do not make her older, "
    "do not make her fuller. "
    "Her hair is dark brown-black, parted to one side, thick and voluminous at the roots, "
    "with a few loose wispy strands at the forehead, falling past the shoulders. "
    "Medium close-up portrait from the chest up, generous empty space above the head, face centred. "
    "Plain light grey seamless studio background, soft even studio lighting, "
    "85mm portrait lens, natural skin texture with fine pores, sharp focus on the eyes, "
    "wearing a plain white crew-neck top. "
    "Her expression is calm and neutral, her lips gently closed, no smile."
)
IDENTITY_TEETH = IDENTITY.replace(
    "wearing a plain white crew-neck top.",
    "She smiles with her teeth showing, a soft closed-lip smile that lifts her cheeks "
    "slightly while her eyes stay narrow and relaxed, the upper lids still low over her eyes. "
    "wearing a plain white crew-neck top."
)


def log(m):
    print(f"[watch {time.strftime('%H:%M:%S')}] {m}", flush=True)


def progress() -> tuple[int, int, float | None]:
    if not os.path.exists(LOG):
        return 0, 0, None
    txt = open(LOG, errors="ignore").read()
    m = re.findall(r"(\d+)/(\d+) \[", txt)
    step = total = 0
    if m:
        step, total = int(m[-1][0]), int(m[-1][1])
    losses = re.findall(r"loss: ([0-9.e+-]+)", txt)
    lo = float(losses[-1]) if losses else None
    return step, total, lo


def comfy_alive() -> bool:
    try:
        with urllib.request.urlopen(COMFY + "/system_stats", timeout=8) as r:
            return r.status == 200
    except Exception:
        return False


def start_comfy():
    if comfy_alive():
        return True
    subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}",
                    os.path.expanduser("~/Library/LaunchAgents/com.workbuddy.comfyui.plist")],
                   capture_output=True)
    for _ in range(30):
        time.sleep(4)
        if comfy_alive():
            return True
    return False


def shoot(wt: str, tag: str):
    name = os.path.basename(wt)
    dst = os.path.join(COMFY_LORA_DIR, name)
    if not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(wt):
        shutil.copy2(wt, dst)
    made = []
    for shot, prompt in (("closed", IDENTITY), ("teeth", IDENTITY_TEETH)):
        out = os.path.join(OUT, f"{tag}_{shot}.png")
        cmd = [sys.executable, os.path.join(BASE, "gen.py"), "--prompt", prompt,
               "--lora", name, "--lora-strength", "1.0",
               "--size", "1024x1024", "--steps", "25", "--guidance", "3.5", "--out", out]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and os.path.exists(out):
            made.append(out)
            log(f"  ✓ {os.path.basename(out)}")
        else:
            log(f"  ✗ {shot}: {(r.stderr or '')[-200:]}")
    return made


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=int, default=900)
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    done: set[str] = set()

    while True:
        step, total, lo = progress()
        log(f"进度 {step}/{total}  loss={lo}")
        wts = sorted(glob.glob(os.path.join(WEIGHTS, "*.safetensors")))
        new = [w for w in wts if w not in done]
        if new and step > 0:
            latest = new[-1]
            tag = "ck" + re.sub(r"\D", "", os.path.basename(latest).split("_")[-1].split(".")[0])
            log(f"新 checkpoint: {os.path.basename(latest)} → 出图")
            if start_comfy():
                shoot(latest, tag)
            done.update(new)
        if args.once:
            return 0
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
