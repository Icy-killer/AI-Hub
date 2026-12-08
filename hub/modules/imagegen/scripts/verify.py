#!/usr/bin/env python3
"""雪宝 · 一键出图 + 自动量化验收

出图 → 测量 → 与真人基准对比 → 打分 → 输出报告

用法：
  python3 verify.py --lora xuebao_best.safetensors --scene studio
  python3 verify.py --lora xuebao_best.safetensors --scene studio --4k
  python3 verify.py --lora xuebao_best.safetensors --scenes studio smile window
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
CV = "/Users/jiahu/WorkBuddy/2026-10-26-08-36-38/ai-image/ComfyUI/.venv/bin/python"
REAL_JSON = f"{BASE}/profile/real.json"
OUT = f"{BASE}/output/verify"

# 关键验收指标（真人基准值 + 容差）
# 判别力强、色温无关的指标
CRITICAL = {
    "ea_trait_index":      (0.816, 0.18),   # 东亚特征指数
    "mouth_corner_y":      (-0.258, 0.45),  # 嘴角下垂度（负=东亚）
    "cupid_bow":           (-0.342, 0.35),  # 唇珠凸起（负=东亚）
    "jaw_to_cheek":        (0.771, 0.14),   # 下颌/颧骨比
    "eye_L_aspect":        (0.358, 0.22),   # 眼高宽比
    "thirds_mid":          (0.390, 0.14),   # 中庭比例
    "ratio_five_eyes":     (2.226, 0.18),   # 五眼比例
    "lip_thickness_ratio": (3.306, 0.55),   # 上下唇厚度比
    "face_area_ratio":     (0.048, 2.60),   # 画幅占比（宽容）
    "symmetry_score":      (0.282, 1.40),   # 对称性
    "brow_y_diff":         (0.041, 2.20),
    "mouth_w":             (0.427, 0.22),
    "philtrum_len":        (0.483, 0.22),
}


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def measure(path):
    r = run([CV, f"{BASE}/face_quant.py", "--json", path])
    try:
        return json.loads(r.stdout)[0]
    except Exception:
        return None


def score(one):
    """对单个测量结果打分"""
    items = []
    total = 0.0
    for k, (target, tol) in CRITICAL.items():
        v = one.get(k)
        if v is None:
            continue
        # 相对偏差
        rel = abs(v - target) / max(abs(target), 1e-6)
        ok = rel <= tol
        score = max(0.0, 1.0 - rel / (tol * 2.0))
        total += score
        items.append((k, target, v, rel, ok, score))
    items.sort(key=lambda x: x[3])
    n = len(items)
    overall = total / n if n else 0
    return overall, items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lora", default="xuebao_best.safetensors")
    ap.add_argument("--scene", default="studio")
    ap.add_argument("--scenes", nargs="*", default=None)
    ap.add_argument("--strength", type=float, default=1.0)
    ap.add_argument("--4k", action="store_true", dest="fourk")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    scenes = args.scenes or [args.scene]

    import importlib.util
    spec = importlib.util.spec_from_file_location("outimg", f"{BASE}/出图.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    results = []
    for sc in scenes:
        out = f"{OUT}/{sc}.png"
        print(f"\n▶ 出图 {sc} …")
        cmd = [sys.executable, f"{BASE}/出图.py", "--scene", sc,
               "--lora-strength", str(args.strength), "--out", out]
        r = run(cmd)
        if not os.path.exists(out):
            print(f"  ✗ 失败: {(r.stderr or '')[-300:]}")
            continue
        one = measure(out)
        if not one:
            print("  ✗ 未检出人脸")
            continue
        overall, items = score(one)
        results.append((sc, overall, items, out))
        print(f"  综合得分 {overall*100:.1f}/100")
        for k, tgt, v, rel, ok, sc_ in items[:6]:
            mark = "✅" if ok else "⛔"
            print(f"    {mark} {k:<24} 目标 {tgt:>8.3f}  实测 {v:>8.3f}  偏差 {rel:>6.1%}")

    if results:
        best = max(results, key=lambda x: x[1])
        avg = sum(r[1] for r in results) / len(results)
        print(f"\n{'='*60}")
        print(f"平均得分 {avg*100:.1f}/100   最佳 {best[0]} ({best[1]*100:.1f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
