#!/usr/bin/env python3
"""雪宝 LoRA 迭代流水线：训练 → 定期出图 → 归档对比 → 下一轮

用法：
  # 后台跑完整迭代（训练 6 小时 + 每 2 小时出一批候选）
  python3 iterate.py --config lora_train/config/xuebao_flux_lora.yaml --rounds 3

  # 只出图（用已有 checkpoint）
  python3 iterate.py --only-shoot --weights-dir /Users/jiahu/lora_train/output/xuebao_flux_lora_v1/weights
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
COMFY = os.environ.get("COMFY_URL", "http://127.0.0.1:8188")
COMFY_LORA_DIR = "/Users/jiahu/Documents/AI use/Mod/comfyui/loras"
AITK_DIR = "/tmp/ai-toolkit-main"
TRAIN_PY = "/Users/jiahu/lora_train/trainenv/bin/python"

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
    "wearing a plain white crew-neck top."
)
# 表情两种（虎哥要求：两者都出）
IDENTITY_SMILE = IDENTITY.replace(
    "looking at the camera", "smiling with teeth, looking at the camera"
).replace(
    "wearing a plain white crew-neck top.",
    "smiling with teeth showing her upper teeth, wearing a plain white crew-neck top."
)

SHOTS = [
    ("smile_closed", IDENTITY),
    ("smile_teeth", IDENTITY_SMILE),
]


def log(msg: str):
    print(f"[iterate {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def comfy_alive() -> bool:
    try:
        with urllib.request.urlopen(COMFY + "/system_stats", timeout=10) as r:
            return r.status == 200
    except Exception:
        return False


def start_comfy():
    if comfy_alive():
        return
    subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}",
                    os.path.expanduser("~/Library/LaunchAgents/com.workbuddy.comfyui.plist")],
                   capture_output=True)
    for _ in range(30):
        time.sleep(4)
        if comfy_alive():
            log("ComfyUI 已启动")
            return
    log("⚠️ ComfyUI 启动失败")


def stop_comfy():
    subprocess.run(["launchctl", "unload",
                    os.path.expanduser("~/Library/LaunchAgents/com.workbuddy.comfyui.plist")],
                   capture_output=True)
    subprocess.run(["pkill", "-f", "main.py --listen 127.0.0.1 --port 8188"], capture_output=True)
    log("ComfyUI 已停止（让出内存给训练）")


def run_train(config: str, out_dir: str) -> int:
    cmd = [TRAIN_PY, os.path.join(AITK_DIR, "run.py"), config]
    log(f"启动训练: {' '.join(cmd[1:])}")
    with open("/tmp/train_iterate.log", "w") as lf:
        p = subprocess.Popen(cmd, cwd=AITK_DIR, stdout=lf, stderr=subprocess.STDOUT)
    return p.wait()


def shoot(weights_dir: str, tag: str, outdir: str):
    """用最新 checkpoint 出图"""
    start_comfy()
    wts = sorted(glob.glob(os.path.join(weights_dir, "*.safetensors")))
    if not wts:
        log("没有可用 checkpoint")
        return []
    latest = wts[-1]
    name = os.path.basename(latest)
    dst = os.path.join(COMFY_LORA_DIR, name)
    if not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(latest):
        shutil.copy2(latest, dst)
    log(f"用 checkpoint: {name}")

    made = []
    for shot, prompt in SHOTS:
        out = os.path.join(outdir, f"{tag}_{shot}.png")
        cmd = [sys.executable, os.path.join(BASE, "gen.py"),
               "--prompt", prompt,
               "--lora", name, "--lora-strength", "1.0",
               "--size", "1024x1024", "--steps", "25", "--guidance", "3.5",
               "--out", out]
        log(f"  出图 {shot} ...")
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and os.path.exists(out):
            made.append(out)
        else:
            log(f"  ✗ {shot} 失败: {(r.stderr or r.stdout)[-300:]}")
    return made


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(BASE, "lora_train/config/xuebao_flux_lora.yaml"))
    ap.add_argument("--rounds", type=int, default=3, help="迭代轮数（每轮 = 一次完整训练）")
    ap.add_argument("--only-shoot", action="store_true")
    ap.add_argument("--weights-dir", default="/Users/jiahu/lora_train/output/xuebao_flux_lora_v1/weights")
    ap.add_argument("--outdir", default=os.path.join(BASE, "output/迭代"))
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)

    if args.only_shoot:
        shoot(args.weights_dir, "manual", args.outdir)
        return 0

    for rnd in range(1, args.rounds + 1):
        tag = f"r{rnd}"
        log(f"=== 第 {rnd}/{args.rounds} 轮 ===")
        # 训练（独占内存）
        stop_comfy()
        rc = run_train(args.config, "")
        log(f"训练结束 rc={rc}")
        # 出图
        shoot(args.weights_dir, tag, args.outdir)
        time.sleep(5)

    log("全部轮次完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
