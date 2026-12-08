#!/usr/bin/env python3
"""16 个图标的「视觉一致性」测量台。

★ 为什么需要它：同一个 stroke-width=2.5，画在不同大小的图形上，
  渲染出来的墨迹面积可以差 2 倍 —— 这就是「风格不统一」的量化根源。

★ 口径：全部渲染成同一尺寸（如 128×128），统计墨迹像素数。
  · 目标区间：2600~3300（128×128 画布）
  · 跨图标一致性：max/min < 1.30

用法:
    python3 hub/scripts/measure_app_icons.py [--size 128]
输出: 每个图标的墨迹像素数 + 与中位数的偏差 + 一致性比值
"""
from __future__ import annotations

import argparse
import io
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICON_DIR = ROOT / "assets" / "app-icons"

sys.path.insert(0, str(ROOT / "scripts"))
from png_grid import read_png  # type: ignore

ORDER = [
    "trading", "meeting", "news", "plant",
    "fortune", "schedule", "finance", "travel",
    "health", "lottery", "novel", "novel_publisher",
    "handwriting", "imagegen", "manju", "docbeautify",
]

TARGET_LO = 2600
TARGET_HI = 3300
RATIO_MAX = 1.30


def measure(size: int = 128) -> dict:
    """渲染并统计每个图标的墨迹像素数。"""
    from playwright.sync_api import sync_playwright
    from PIL import Image

    svgs = {}
    for i in ORDER:
        svgs[i] = (ICON_DIR / f"{i}.svg").read_text(encoding="utf-8")

    out = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": size + 20, "height": size + 20})
        for i in ORDER:
            s = svgs[i].replace("currentColor", "#000000")
            s = s.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ')
            s = s.replace("<svg ", "<svg width='%d' height='%d' " % (size, size))
            page.set_content(
                '<body style="margin:0;background:#fff;'
                "display:inline-block;line-height:0\">%s</body>" % s)
            png = page.query_selector("body").screenshot()
            im = Image.open(io.BytesIO(png)).convert("L")
            # 裁到 svg 的实际区域：取非白像素的包围盒
            bbox = im.point(lambda p: 0 if p > 250 else 255).getbbox()
            if not bbox:
                out[i] = {"ink": 0, "bbox": None}
                continue
            crop = im.crop(bbox)
            ink = sum(1 for p in crop.getdata() if p < 250)
            w, h = crop.size
            out[i] = {
                "ink": ink,
                "bbox": (w, h),
                "fill_pct": max(w, h) / size * 100.0,
            }
        browser.close()
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=128)
    args = ap.parse_args()

    m = measure(args.size)
    inks = [v["ink"] for v in m.values()]
    med = sorted(inks)[len(inks) // 2]
    lo, hi = min(inks), max(inks)
    ratio = hi / lo if lo else 0

    print("=" * 80)
    print(f"16 个图标视觉一致性测量（渲染 {args.size}×{args.size}）")
    print("=" * 80)
    print(f"目标墨迹区间: {TARGET_LO}~{TARGET_HI}    一致性比值要求: < {RATIO_MAX}")
    print()
    print(f"{'id':<20} {'墨迹像素':>8} {'占框%':>7} {'bbox':>12} {'vs中位':>8}  判定")
    print("-" * 80)
    for i in ORDER:
        v = m[i]
        ink = v["ink"]
        dev = (ink / med - 1) * 100 if med else 0
        in_range = TARGET_LO <= ink <= TARGET_HI
        flag = "✓" if in_range else ("低" if ink < TARGET_LO else "高")
        bw, bh = v["bbox"] if v["bbox"] else (0, 0)
        print(f"{i:<20} {ink:>8} {v['fill_pct']:>6.1f}% {f'{bw}x{bh}':>12} "
              f"{dev:>+7.1f}%  {flag}")
    print("-" * 80)
    print(f"{'中位数':<20} {med:>8}")
    print(f"{'最小/最大':<20} {lo:>8} / {hi}   比值 = {ratio:.3f}"
          f"  {'✓' if ratio < RATIO_MAX else '✗ 超标'}")
    print()

    # 给出调参建议：需要缩放描边还是加粗
    print("调参建议（目标 = 中位数）:")
    for i in ORDER:
        ink = m[i]["ink"]
        if not ink:
            continue
        want = med / ink
        if abs(want - 1) < 0.04:
            continue
        pct = (want - 1) * 100
        cur = _cur_widths(i)
        suggest = cur * want
        print(f"  {i:<20} 墨迹 {ink:>5} → 需 {pct:+.1f}%  "
              f"描边 {cur:.2f} → ≈{suggest:.2f}")


def _cur_widths(icon_id: str) -> float:
    """取该图标的主描边宽度（svg 根上的 stroke-width）。"""
    import re
    raw = (ICON_DIR / f"{icon_id}.svg").read_text(encoding="utf-8")
    m = re.search(r'stroke-width="([\d.]+)"', raw)
    return float(m.group(1)) if m else 2.5


if __name__ == "__main__":
    main()
