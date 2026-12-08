#!/usr/bin/env python3
"""批量评估：每个 LoRA 出 N 张图，取指标均值与真人基准比对

用法：
  python3 batch_eval.py --loras xuebao_r9c50 xuebao_r10 --seeds 111 222 333
  python3 batch_eval.py --loras xuebao_r9c50 --seeds 111 --prompt-file /tmp/p.txt
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as st
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
CV = "/Users/jiahu/WorkBuddy/2026-10-26-08-36-38/ai-image/ComfyUI/.venv/bin/python"
OUT = f"{BASE}/output/eval"

# 真人基准（21 张原照实测）
REAL = {
    "chin_w": 0.5999, "chin_roundness": 0.3701, "jaw_over_cheek": 0.8077,
    "mouth_width": 0.4221, "hair_curl": 0.5847,
    "hair_edge_wave_R": 0.0728, "hair_edge_wave_L": 0.0287,
    "ea_trait_index": 0.8160, "mouth_corner_y": -0.2580, "cupid_bow": -0.3420,
    "jaw_to_cheek": 0.7710, "eye_L_aspect": 0.3580, "thirds_mid": 0.3900,
    "lip_thickness_ratio": 3.3060, "ratio_five_eyes": 2.2260,
}

HAIR_PROMPT = (
    "Her hair is long and dark brown-black, parted to one side, not thick but fine, "
    "falling past her shoulders in one or two large loose waves, the waves beginning from "
    "the mid-length and growing wider toward the ends, the roots lying flat and straight "
    "against her head, the ends curling outward in a broad soft arc. "
)

DEFAULT_PROMPT = (
    "Studio portrait photograph of the SAME woman as in the reference photo. "
    "Keep her face exactly as it appears in the reference photo - same features, same nose, "
    "same age, same slim youthful build. Do not change her face, do not make her older, "
    "do not make her fuller. "
    + HAIR_PROMPT +
    "A medium shot, she is centred and her head occupies only a small part of the frame, "
    "generous empty space above her head and around her shoulders, the camera at a normal distance. "
    "Plain light grey seamless studio background, soft even studio lighting, 85mm portrait lens, "
    "natural skin texture with fine pores, sharp focus on the eyes, wearing a plain white crew-neck top. "
    "Her expression is calm and neutral, her lips gently closed, no smile."
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loras", nargs="+", required=True)
    ap.add_argument("--seeds", nargs="+", type=int, default=[111, 222, 333])
    ap.add_argument("--prompt", default=None)
    ap.add_argument("--prompt-file", default=None)
    ap.add_argument("--size", default="1024x1024")
    ap.add_argument("--no-gen", action="store_true", help="只评估已有图")
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    prompt = args.prompt or DEFAULT_PROMPT
    if args.prompt_file:
        prompt = open(args.prompt_file).read().strip()

    files = []
    for lora in args.loras:
        for seed in args.seeds:
            out = f"{OUT}/{lora}_{seed}.png"
            if not os.path.exists(out) and not args.no_gen:
                cmd = [sys.executable, f"{BASE}/gen.py", "--prompt", prompt,
                       "--lora", f"{lora}.safetensors", "--lora-strength", "1.0",
                       "--seed", str(seed), "--size", args.size,
                       "--steps", "25", "--guidance", "3.5", "--out", out]
                r = subprocess.run(cmd, capture_output=True, text=True)
                if r.returncode != 0 or not os.path.exists(out):
                    print(f"  ✗ {lora} s{seed}: {(r.stderr or '')[-160:]}")
                    continue
            if os.path.exists(out):
                files.append((lora, out))

    if not files:
        print("无图可评估"); return 1

    # 测量
    r = subprocess.run([CV, f"{BASE}/extra_metrics.py"] + [f for _, f in files],
                       capture_output=True, text=True)
    ex = {}
    for l in r.stdout.splitlines():
        try:
            d = json.loads(l); ex[d["file"]] = d
        except Exception:
            pass
    r2 = subprocess.run([CV, f"{BASE}/face_quant.py", "--json"] + [f for _, f in files],
                        capture_output=True, text=True)
    fq = {}
    for l in r2.stdout.splitlines():
        pass
    try:
        for d in json.loads(r2.stdout):
            fq[os.path.basename(d["_file"])] = d
    except Exception:
        pass

    # 汇总
    grp = {}
    for lora, f in files:
        grp.setdefault(lora, []).append((os.path.basename(f), ex.get(os.path.basename(f), {}), fq.get(os.path.basename(f), {})))

    ks = [k for k in REAL]
    print(f"\n{'指标':<20}{'真人':>9}", end="")
    for w in grp: print(f"{w:>20}", end="")
    print("\n" + "-"*(29+20*len(grp)))
    for k in ks:
        print(f"{k:<20}{REAL[k]:>9.4f}", end="")
        for w in grp:
            v = [d.get(k) for _, d, _ in grp[w] if k in d]
            if v: print(f"{st.mean(v):>12.4f}±{st.stdev(v) if len(v)>1 else 0:.3f}", end="")
            else: print(f"{'—':>20}", end="")
        print()

    print("\n=== 综合贴合度（越高越像真人）===")
    for w in grp:
        tot = 0; n = 0
        for k in ks:
            v = [d.get(k) for _, d, _ in grp[w] if k in d]
            if not v: continue
            tot += 1 - abs(st.mean(v) - REAL[k]) / REAL[k]; n += 1
        print(f"  {w:<28} {tot/n*100:>6.2f}%   (n={len(grp[w])})")

    print("\n=== 各组超出真人范围的项 ===")
    for w in grp:
        bad = []
        for k in ks:
            v = [d.get(k) for _, d, _ in grp[w] if k in d]
            if not v: continue
            dev = (st.mean(v) - REAL[k]) / REAL[k]
            if abs(dev) > 0.08:
                bad.append(f"{k}({dev:+.0%})")
        print(f"  {w:<28} {', '.join(bad) if bad else '无'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
