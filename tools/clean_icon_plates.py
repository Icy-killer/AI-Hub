#!/usr/bin/env python3
"""去掉图标自带的「深色底板」。

问题：ComfyUI 生成的图标自带一个深色圆角方块（老虎的深蓝底板、SKU 的黑底）。
rembg 只能抠掉最外层的场景背景，抠不掉图标**自己**的底板。
贴在浅色海报上就像一块脏补丁。

做法（保守，避免削掉主体）：
  1. 只处理「暗像素集中在边缘、中间主体较亮」的图标 —— 那是底板的特征
  2. 把暗底板的 alpha 按亮度衰减 —— 暗的地方淡出，亮的主体保留
  3. 主体完全不碰

判据（要同时满足才处理）：
  - 不透明区域里暗像素（lum < 阈值）占比 > 25%
  - 暗像素集中在**边缘 30%** 环带（底板在外圈）
  - 中心区域暗像素占比明显低于边缘（说明中心是主体，不是整块底板）

用法：
    ~/AI-Hub/.venv/bin/python tools/clean_icon_plates.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
CUT = ROOT / "assets" / "icons" / "cut"

DARK_LUM = 150          # 暗像素阈值（三通道和）
MIN_DARK_RATIO = 0.25   # 暗像素占比下限
EDGE_RING = 0.30        # 边缘环带宽度


def analyze(a: np.ndarray, lum: np.ndarray) -> dict:
    """返回这图标是否像「带深色底板」。"""
    opaque = a > 128
    if opaque.sum() < 100:
        return {"ok": False, "why": "内容太少"}

    dark = (lum < DARK_LUM) & opaque
    dark_ratio = dark.sum() / opaque.sum()

    h, w = opaque.shape
    cy, cx = h // 2, w // 2
    yy, xx = np.ogrid[:h, :w]
    dist = np.sqrt(((yy - cy) / (h / 2)) ** 2 + ((xx - cx) / (w / 2)) ** 2)

    edge = opaque & (dist > (1 - EDGE_RING))
    center = opaque & (dist <= 0.55)

    edge_dark = (dark & edge).sum() / max(1, edge.sum())
    center_dark = (dark & center).sum() / max(1, center.sum())

    return {
        "ok": dark_ratio > MIN_DARK_RATIO and edge_dark > center_dark * 1.5,
        "why": f"暗占比 {dark_ratio*100:.0f}% 边 {edge_dark*100:.0f}% 中 {center_dark*100:.0f}%",
        "dark_ratio": dark_ratio,
    }


def clean(p: Path) -> tuple[bool, str]:
    im = Image.open(p).convert("RGBA")
    arr = np.array(im)
    a = arr[:, :, 3].astype(np.int16)
    rgb = arr[:, :, :3].astype(np.float32)
    lum = rgb.sum(axis=2)

    info = analyze(a, lum)
    if not info["ok"]:
        return False, info["why"]

    # 把「暗像素」的 alpha 按「暗度」衰减 —— 不管在中心还是边缘。
    # 主体（亮）保留；底板（暗）整体淡出。
    # 之前只按 edge_weight 衰减，中心的深蓝残留擦不掉。
    opaque = a > 0
    dark = (lum < DARK_LUM)

    # 暗度权重：越暗越该被抹掉
    darkness = np.clip((DARK_LUM - lum) / DARK_LUM, 0, 1)

    h, w = a.shape
    cy, cx = h // 2, w // 2
    yy, xx = np.ogrid[:h, :w]
    dist = np.sqrt(((yy - cy) / (h / 2)) ** 2 + ((xx - cx) / (w / 2)) ** 2)
    # 越靠边越可能是底板 → 额外加权
    edge_weight = np.clip((dist - 0.25) / 0.75, 0, 1)

    fade = dark & opaque
    new_a = a.astype(np.float32)
    # 暗像素至少淡掉 55%，越暗越彻底；边缘再额外淡
    strength = np.clip(0.55 + darkness * 0.45 + edge_weight * 0.30, 0, 1)
    new_a[fade] = new_a[fade] * (1.0 - strength[fade])

    arr[:, :, 3] = np.clip(new_a, 0, 255).astype(np.uint8)

    # 裁到内容
    out = Image.fromarray(arr, "RGBA")
    bbox = out.getbbox()
    if bbox:
        out = out.crop(bbox)

    # 方形 + 留白
    w2, h2 = out.size
    side = max(w2, h2)
    pad = int(side * 0.10)
    canvas = Image.new("RGBA", (side + pad * 2, side + pad * 2), (0, 0, 0, 0))
    canvas.paste(out, ((canvas.width - w2) // 2, (canvas.height - h2) // 2), out)
    canvas = canvas.resize((1024, 1024), Image.LANCZOS)

    stem = p.stem
    for s in (1024, 512, 256, 128, 64):
        canvas.resize((s, s), Image.LANCZOS).save(p.parent / f"{stem}_{s}.png")
    canvas.save(p)
    return True, info["why"]


def main() -> int:
    files = [p for p in sorted(CUT.glob("*.png"))
             if not p.stem.endswith(("1024", "512", "256", "128", "64"))]
    if not files:
        print("没有可处理的图标")
        return 1

    print(f"检查 {len(files)} 个图标\n")
    changed = 0
    for p in files:
        ok, why = clean(p)
        name = p.stem
        print(f"  {'✅ 已清理' if ok else '·  保持原样'} {name:<18s} {why}")
        if ok:
            changed += 1
    print(f"\n共清理 {changed}/{len(files)} 个")
    return 0


if __name__ == "__main__":
    sys.exit(main())
