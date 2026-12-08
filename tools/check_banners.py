#!/usr/bin/env python3
"""检查横幅图里有没有残留英文。

模型有的时候会自己在图上写字（"Film Production" 之类），
这个脚本用 OCR 思路太重，改用更简单的办法：抽查暗部亮部对比度？
——不，实际做法是调用本地模型看图，或者简单地检测亮部文字形状。

更实际的方案：直接调本机视觉模型问「图里有英文吗」。
但本地只有 embedding 模型……所以退而求其次：
检测图里是否有大量「高对比度细横条 + 规律间距」——那是文字的典型特征。

实用做法：交给用户看。但我们至少能自动标出可疑的。
这里用简单启发式：右侧 38% 区域（标题区以外）的边缘密度，
文字会让占比明显上升。
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

BANNERS = Path(__file__).resolve().parent.parent / "assets" / "banners"


def text_score(im: Image.Image) -> float:
    """估算「非标题区」有多少像文字的高频细节。

    关键：不能只看亮度——浅色背景（米色纸、植物）天然就亮，
    那是误报。文字的特征是**高对比度的细边缘**，所以用局部梯度强度。
    """
    w, h = im.size
    # 取右侧 40%（标题区在左边 62%）
    crop = im.crop((int(w * 0.66), 0, w, h)).convert("L")
    px = crop.load()
    cw, ch = crop.size

    strong = 0
    total = 0
    for y in range(1, ch - 1, 2):
        for x in range(1, cw - 1, 2):
            g = px[x, y]
            # 水平梯度（文字笔画边缘）
            gx = abs(px[x + 1, y] - px[x - 1, y])
            # 垂直梯度
            gy = abs(px[x, y + 1] - px[x, y - 1])
            # 强边缘：文字笔画两侧一黑一白，梯度很大
            if gx > 90 and gy > 90:
                strong += 1
            total += 1
    return strong / max(1, total)


def main() -> int:
    suspect = []
    for p in sorted(BANNERS.glob("*.png")):
        if "_raw" in p.stem:
            continue
        with Image.open(p) as im:
            s = text_score(im)
        flag = "⚠️ 可疑" if s > 0.020 else "✅"
        print(f"  {flag} {p.stem:<12s} 边缘密度 {s*100:.2f}%")
        if s > 0.020:
            suspect.append(p.stem)

    if suspect:
        print(f"\n⚠️ {len(suspect)} 张可能有残留文字：{', '.join(suspect)}")
        print("   重新生成：python3 tools/gen_banners.py " + " ".join(suspect))
        return 1
    print("\n✅ 所有横幅干净")
    return 0


if __name__ == "__main__":
    sys.exit(main())
