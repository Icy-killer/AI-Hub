#!/usr/bin/env python3
"""★ 生成应用图标（★ 2026-12-08）。

★★ 设计
--------
★ 与工作台 V2 同一套视觉：★ ★ **宣纸底 + 朱砂强调 + 墨色字** ★ ★
★ · 圆角方形（macOS 风格）
★ · 中间一个抽象的「AI 工作台」符号：★ ★ 三层横条（★ 像仪表盘/卡片）
★ · 朱砂一条高亮

★ 输出：★★ build/icon.png（512/1024）★ ★
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path("/Users/jiahu/AI-Hub")
OUT = ROOT / "desktop" / "build"

PAPER = (250, 249, 247)
INK = (26, 29, 33)
INK2 = (103, 111, 118)
ACCENT = (168, 50, 31)
RULE = (228, 225, 220)


def rounded_mask(size: int, radius_ratio: float = 0.2237) -> Image.Image:
    """★ macOS 风格圆角遮罩（★ ★ squircle 近似）。"""
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    r = int(size * radius_ratio)
    d.rounded_rectangle((0, 0, size - 1, size - 1), radius=r, fill=255)
    return m


def draw_icon(size: int = 1024) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # ★ 底：宣纸色 + 极淡渐层（★ ★ 扁平，★ 不做渐变）
    d.rectangle((0, 0, size, size), fill=PAPER + (255,))

    m = rounded_mask(size)
    img.putalpha(m)

    d = ImageDraw.Draw(img)
    s = size / 1024.0

    # ★ ★ 三条横条（★ ★ 像仪表盘的卡片）★★
    bars = [
        # (x0, y0, x1, y1, color)
        (160, 300, 620, 372, INK),
        (160, 452, 500, 524, INK2),
        (160, 604, 420, 676, INK2),
    ]
    for x0, y0, x1, y1, c in bars:
        d.rounded_rectangle((x0 * s, y0 * s, x1 * s, y1 * s),
                            radius=int(36 * s), fill=c + (255,))

    # ★ 朱砂高亮条（★ ★ 唯一的强调色）
    d.rounded_rectangle((160 * s, 756 * s, 300 * s, 828 * s),
                        radius=int(36 * s), fill=ACCENT + (255,))

    # ★ 右上角的「环」（★ ★ 像雷达/罗盘，★ ★ 玄学味）
    cx, cy, r = 742 * s, 336 * s, 128 * s
    d.ellipse((cx - r, cy - r, cx + r, cy + r),
              outline=ACCENT + (255,), width=int(14 * s))
    d.ellipse((cx - r * 0.42, cy - r * 0.42, cx + r * 0.42, cy + r * 0.42),
              fill=ACCENT + (255,))

    # ★ 细分割线（★ ★ 宣纸质感）
    d.line((160 * s, 214 * s, 864 * s, 214 * s), fill=RULE + (255,),
           width=int(3 * s))
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for sz in (1024, 512, 256):
        img = draw_icon(sz)
        img.save(OUT / f"icon-{sz}.png")
        print(f"  ✅ icon-{sz}.png")
    # ★ electron-builder 默认找 build/icon.png
    draw_icon(1024).save(OUT / "icon.png")
    print(f"  ✅ icon.png（{OUT / 'icon.png'}）")


def make_ico() -> Path:
    """★ ★ 生成 Windows 的 .ico（★ ★ 2026-12-08）★★ ★

    ★ ★ ★ Windows 打包需要 ``build/icon.ico``，★ ★ ★
    ★ ★ ★ 没有它 @electron/packager 会直接报错 ★ ★ ★
    """
    from PIL import Image
    out = OUT / "icon.ico"
    src = OUT / "icon-1024.png"
    if not src.exists():
        src = OUT / "icon.png"
    img = Image.open(src).convert("RGBA")
    # ★ ★ ico 里放多个尺寸（★ ★ Windows 会挑合适的）★★ ★
    img.save(out, format="ICO", sizes=[(16, 16), (32, 32), (48, 48),
                                      (64, 64), (128, 128), (256, 256)])
    return out


if __name__ == "__main__":
    make_ico()
    main()

