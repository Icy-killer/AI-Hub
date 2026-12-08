#!/usr/bin/env python3
"""判定「是不是一个纯色圆圈」的专项度量。

针对用户的抱怨「就生成了一个红色的圈圈」，做四件事：
  1. 主色占比（纯色块图会很高）
  2. 主色区域的**形状**：在主色掩膜上算**填充率**（圆圈≈0.785 = π/4，
     方块≈1.0，不规则/杂乱≈更低或更高）
  3. 主色掩膜的**边缘平滑度**（圆圈边界非常光滑）
  4. 掩膜外是否还有大量细节（真实场景：主体外还有背景）
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _analyze import read_png_rgb                     # noqa: E402


def circle_metrics(path):
    w, h, px = read_png_rgb(path)
    # 1. 统计颜色
    freq = {}
    for y in range(0, h, 2):
        row = px[y]
        for x in range(0, w, 2):
            r, g, b = row[x]
            k = (r >> 3, g >> 3, b >> 3)
            freq[k] = freq.get(k, 0) + 1
    total = sum(freq.values())
    main_color, main_n = max(freq.items(), key=lambda kv: kv[1])
    ratio = main_n / total

    # 2. 主色掩膜 + 包围盒 + 填充率
    tr, tg, tb = main_color
    minx, maxx, miny, maxy = w, -1, h, -1
    cnt = 0
    for y in range(0, h, 2):
        row = px[y]
        for x in range(0, w, 2):
            r, g, b = row[x]
            if ((r >> 3), (g >> 3), (b >> 3)) == main_color:
                cnt += 1
                if x < minx: minx = x
                if x > maxx: maxx = x
                if y < miny: miny = y
                if y > maxy: maxy = y
    if maxx < 0:
        fill = 0.0
        bw = bh = 0
    else:
        bw = maxx - minx + 1
        bh = maxy - miny + 1
        fill = cnt / max(1, (bw * bh) // 4)   # 掩膜像素/包围盒面积

    # 3. 主色区域边缘平滑度：掩膜外一圈的亮度方差
    edge_vals = []
    for y in range(0, h, 3):
        row = px[y]
        for x in range(0, w - 3, 3):
            a, b = row[x], row[x + 3]
            ina = ((a[0] >> 3), (a[1] >> 3), (a[2] >> 3)) == main_color
            inb = ((b[0] >> 3), (b[1] >> 3), (b[2] >> 3)) == main_color
            if ina != inb:
                edge_vals.append(abs(
                    (a[0] * 299 + a[1] * 587 + a[2] * 114)
                    - (b[0] * 299 + b[1] * 587 + b[2] * 114)) // 1000)
    edge_contrast = sum(edge_vals) / max(1, len(edge_vals))

    # 4. 主色区域外的细节量（真实场景背景也有纹理/颜色层次）
    outside_colors = set()
    inside_colors = set()
    for y in range(0, h, 2):
        row = px[y]
        for x in range(0, w, 2):
            r, g, b = row[x]
            k = (r >> 3, g >> 3, b >> 3)
            if k == main_color:
                inside_colors.add(k)
            else:
                outside_colors.add(k)

    # 5. 全图「非主色」像素占比 —— 纯色圆圈图这个值会非常小
    non_main = 1.0 - ratio

    return {
        "path": str(path),
        "size": f"{w}x{h}",
        "main_color_rgb_approx": f"({tr*8},{tg*8},{tb*8})",
        "main_color_ratio": round(ratio, 4),
        "non_main_ratio": round(non_main, 4),
        "main_bbox": f"{bw}x{bh}",
        "main_bbox_fill": round(fill, 3),
        "circle_fill_ref": round(math.pi / 4, 3),
        "main_edge_contrast": round(edge_contrast, 2),
        "colors_outside_main": len(outside_colors),
        "verdict": (
            "疑似纯色圆圈/色块"
            if ratio > 0.35 and fill > 0.6 and len(outside_colors) < 200
            else "正常画面（内容丰富）"
        ),
    }


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(json.dumps(circle_metrics(p), ensure_ascii=False, indent=2))
        print()
