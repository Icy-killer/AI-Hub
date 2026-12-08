#!/usr/bin/env python3
"""生成图 vs 真人基准 对比工具

用法：
  python3 compare_profile.py profile/real.json profile/gen.json
  python3 compare_profile.py profile/real.json profile/gen.json --top 40

输出：超出真人范围的指标（按偏离程度排序），并给出该指标的真人目标值。
"""
from __future__ import annotations

import argparse
import json
import sys


def load(p):
    with open(p) as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("real")
    ap.add_argument("gen")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--tol", type=float, default=0.15, help="相对偏离容差")
    args = ap.parse_args()

    r = load(args.real)
    g = load(args.gen)

    rows = []
    for k, rv in r.items():
        if not isinstance(rv, dict) or "mean" not in rv:
            continue
        gv = g.get(k)
        if not isinstance(gv, dict) or "mean" not in gv:
            continue
        rm, gm = rv["mean"], gv["mean"]
        if abs(rm) < 1e-9:
            continue
        dev = (gm - rm) / abs(rm)
        out_low = gv.get("min", gm) < rv["min"] - 1e-9
        out_high = gv.get("max", gm) > rv["max"] + 1e-9
        rows.append((abs(dev), k, rm, gm, rv["min"], rv["max"], gv.get("min", gm), gv.get("max", gm),
                     out_low or out_high))

    rows.sort(reverse=True)

    print(f"真人基准 {args.real}  vs  生成 {args.gen}")
    print(f"共 {len(rows)} 项可比指标\n")
    print(f"{'指标':<30}{'真人':>11}{'生成':>11}{'偏离':>9}   真人区间            判定")
    print("-" * 100)
    n_out = 0
    for ad, k, rm, gm, rmin, rmax, gmin, gmax, out in rows[:args.top]:
        flag = ""
        if out:
            flag = "⛔ 超出真人范围"
            n_out += 1
        elif ad > args.tol:
            flag = "⚠️  偏离"
        print(f"{k:<30}{rm:>11.4f}{gm:>11.4f}{(gm-rm)/max(abs(rm),1e-9):>+8.1%}   "
              f"[{rmin:.3f},{rmax:.3f}]   {flag}")

    print()
    all_out = [x for x in rows if x[8]]
    print(f"⛔ 超出真人范围共 {len(all_out)} / {len(rows)} 项")
    return 0


if __name__ == "__main__":
    sys.exit(main())
