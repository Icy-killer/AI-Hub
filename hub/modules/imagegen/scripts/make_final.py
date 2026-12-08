#!/usr/bin/env python3
"""雪宝 · 完整成品流水线

出图 → 局部重绘（双眼皮）→ 程序化加痣 → 4K 超分 → 自动量化验收

用法：
  python3 make_final.py --scene twintails --4k
  python3 make_final.py --scene studio --moles "brow:1,chin:1,cheek_l:1" --4k
  python3 make_final.py --scene studio --no-inpaint --no-moles
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
CV = "/Users/jiahu/WorkBuddy/2026-10-26-08-36-38/ai-image/ComfyUI/.venv/bin/python"
OUT = f"{BASE}/output/final"


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", default="twintails")
    ap.add_argument("--lora", default="xuebao_best.safetensors")
    ap.add_argument("--strength", type=float, default=1.0)
    ap.add_argument("--seed", type=int, default=111)
    ap.add_argument("--4k", action="store_true", dest="fourk")
    ap.add_argument("--no-inpaint", action="store_true")
    ap.add_argument("--no-moles", action="store_true")
    ap.add_argument("--moles", default="brow:1,chin:1,cheek_l:1")
    ap.add_argument("--mole-scale", type=float, default=0.8)
    ap.add_argument("--mole-depth", type=float, default=0.6)
    ap.add_argument("--denoise", type=float, default=0.9)
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    base = f"{OUT}/{args.scene}_{args.seed}"
    step1 = f"{base}_01_base.png"
    step2 = f"{base}_02_eyes.png"
    step3 = f"{base}_03_moles.png"
    final = f"{base}_final.png"

    # ── 1. 出图 ──
    print("▶ 1/4 出图 …")
    r = sh([sys.executable, f"{BASE}/出图.py", "--scene", args.scene,
            "--lora-strength", str(args.strength), "--seed", str(args.seed),
            "--out", step1])
    if not os.path.exists(step1):
        print("  ✗ 出图失败:", (r.stderr or "")[-300:]); return 1
    print("  ✓", os.path.basename(step1))

    # ── 2. 眼皮局部重绘（双眼皮）──
    cur = step1
    if not args.no_inpaint:
        print("▶ 2/4 眼皮重绘（双眼皮）…")
        r = sh([CV, f"{BASE}/inpaint_face.py", "--in", step1, "--mask", "eyes",
                "--out", step2, "--lora", args.lora, "--denoise", str(args.denoise),
                "--seed", str(args.seed + 1),
                "--prompt", "a close-up of a young chinese woman's eyes, dark brown iris, "
                            "a distinct double eyelid crease folded above the upper eyelid, "
                            "natural eyelashes, smooth natural skin with fine pores, soft studio light"])
        if os.path.exists(step2):
            cur = step2
            print("  ✓", os.path.basename(step2))
        else:
            print("  ⚠ 重绘失败，保留原图:", (r.stderr or "")[-200:])

    # ── 3. 程序化加痣 ──
    if not args.no_moles:
        print("▶ 3/4 加痣 …")
        r = sh([CV, f"{BASE}/add_moles.py", "--in", cur, "--out", step3,
                "--moles", args.moles, "--scale", str(args.mole_scale),
                "--depth", str(args.mole_depth)])
        if os.path.exists(step3):
            cur = step3
            print("  ✓", os.path.basename(step3))
        else:
            print("  ⚠ 加痣失败:", (r.stderr or "")[-200:])

    # ── 4. 4K 超分 ──
    if args.fourk:
        print("▶ 4/4 4K 超分 …")
        r = sh([sys.executable, f"{BASE}/upscale_face.py", "--in", cur,
                "--out", final, "--model", "RealESRGAN_x2.pth", "--target", "4096"])
        if os.path.exists(final):
            print("  ✓", os.path.basename(final))
        else:
            print("  ⚠ 超分失败:", (r.stderr or "")[-200:]); final = cur
    else:
        shutil.copy(cur, final)

    print(f"\n✅ 成品: {final}")

    # ── 量化验收 ──
    print("\n▶ 量化验收（vs 真人基准）")
    r = sh([CV, f"{BASE}/face_quant.py", "--json", final])
    try:
        d = json.loads(r.stdout)[0]
        real = {"chin_roundness": (0.268, 0.509), "jaw_to_cheek": (0.675, 0.874),
                "mouth_width": (0.308, 0.467), "lower_lip_thick": (0.036, 0.067),
                "ea_trait_index": (0.733, 0.973), "mouth_corner_y": (-0.442, 0.186),
                "nose_width": (0.254, 0.334)}
        for k, (lo, hi) in real.items():
            v = d.get(k)
            if v is None:
                continue
            ok = lo <= v <= hi
            print(f"  {'✅' if ok else '⛔'} {k:<20} {v:>8.4f}   真人[{lo:.3f},{hi:.3f}]")
    except Exception as e:
        print("  验收失败:", e)
    return 0


if __name__ == "__main__":
    import json
    sys.exit(main())
