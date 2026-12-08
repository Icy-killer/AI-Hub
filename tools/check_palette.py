#!/usr/bin/env python3
"""配色收敛检查。

按设计规范 §7 的 6 点采样法，验证页面是否真的收敛到「一页一色相」。

判据：
  1. 侧栏/顶栏/内容区背景 —— RGB 三通道差 < 12（无彩色倾向）
  2. 统计块 vs 内容区背景 —— 明度差 < 25
  3. 卡片底 vs 统计块 —— 明度差 < 60（不再是 220）
  4. 图标底座 —— 应带应用色相（与全局中性不同）

用法：
    ~/AI-Hub/.venv/bin/python tools/check_palette.py [截图路径]
"""
from __future__ import annotations

import colorsys
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "logs" / "ui-shots"


def hsl(rgb):
    r, g, b = [v / 255 for v in rgb]
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360, s * 100, l * 100


def chroma(rgb):
    """色度：RGB 三通道的最大差。越小越中性。"""
    return max(rgb) - min(rgb)


def sample(im, pts):
    return {k: im.getpixel(xy) for k, xy in pts.items()}


def check(path: Path) -> int:
    im = Image.open(path).convert("RGB")
    W, H = im.size
    print(f"\n=== {path.name} ({W}×{H}) ===")

    pts = {
        # 侧栏顶部：避开左上角的「虎」Logo 文字（那里会采到亮色字形）
        "侧栏顶部":   (200, 40),
        "顶栏":       (700, 30),
        "内容区背景": (W - 20, H - 20),
        "统计块":     (430, 140),
        "折叠块头":   (700, 247),
        "卡片底":     (465, 430),
        "图标底座":   (465, 360),
    }
    s = sample(im, pts)

    fails = []
    for k, rgb in s.items():
        h, sat, lum = hsl(rgb)
        print(f"  {k:<10s} {str(rgb):<18s} 色相 {h:6.1f}°  饱和 {sat:5.1f}%  "
              f"明度 {lum:5.1f}%  色度 {chroma(rgb):3d}")

    print()
    # 判据 1：chrome 区域必须中性
    for k in ["侧栏顶部", "顶栏", "内容区背景", "统计块"]:
        c = chroma(s[k])
        ok = c < 12
        print(f"  {'✅' if ok else '❌'} {k} 中性（色度 {c} < 12）")
        if not ok:
            fails.append(f"{k} 色度 {c} ≥ 12")

    # 判据 2：统计块 vs 内容区背景 明度差
    d2 = abs(hsl(s["统计块"])[2] - hsl(s["内容区背景"])[2])
    ok = d2 < 25
    print(f"  {'✅' if ok else '❌'} 统计块 vs 内容区背景 明度差 {d2:.1f} < 25")
    if not ok:
        fails.append(f"统计块明度差 {d2:.1f}")

    # 判据 3：卡片底 vs 统计块 明度差
    d3 = abs(hsl(s["卡片底"])[2] - hsl(s["统计块"])[2])
    ok = d3 < 60
    print(f"  {'✅' if ok else '❌'} 卡片底 vs 统计块 明度差 {d3:.1f} < 60")
    if not ok:
        fails.append(f"卡片明度差 {d3:.1f}")

    # 判据 4：图标底座应带应用色相（与统计块有区别）
    base_h, base_s, _ = hsl(s["图标底座"])
    if base_s > 12:
        print(f"  ✅ 图标底座带应用色相（饱和 {base_s:.1f}%，色相 {base_h:.0f}°）")
    else:
        print(f"  ⚠️  图标底座几乎无色（饱和 {base_s:.1f}%）—— 应用色可能没生效")

    if fails:
        print(f"\n  ❌ {len(fails)} 项未收敛：")
        for f in fails:
            print(f"     · {f}")
        return 1
    print("\n  ✅ 配色已收敛")
    return 0


def main() -> int:
    args = sys.argv[1:]
    files = [Path(a) for a in args] if args else [
        SHOTS / "01-today.png",
        SHOTS / "09-dark.png",
    ]
    bad = 0
    for f in files:
        if not f.exists():
            print(f"跳过（不存在）：{f}")
            continue
        bad += check(f)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
