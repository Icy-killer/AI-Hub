#!/usr/bin/env python3
"""贾虎 AI 工作台 · 图标精修。

把 ComfyUI 生成的「带底色方块图标」处理成**透明背景的主体图标**，
让它能自然贴在任何渐变/海报背景上。

流程：
  1. rembg 抠图（u2net，CPU，~0.5s/张）
  2. 裁到内容边界 + 留白
  3. 增强对比与饱和（让主体更醒目）
  4. 输出多档尺寸

用法：
    python3 tools/make_icons.py               # 全部
    python3 tools/make_icons.py trader plant  # 指定
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "assets" / "icons"
OUT_DIR = ROOT / "assets" / "icons" / "cut"

SIZES = [1024, 512, 256, 128, 64]


def cutout(src: Path, dst: Path, session) -> bool:
    """抠图 → 裁边 → 增强 → 存多档。

    难点：有些图标本身是个「圆角方块 + 内部图案」（比如图标本体带底板）。
    rembg 只会把最外层的深色背景抠掉，方块底板会留下来 —— 那样贴在海报上
    还是像个贴纸。

    解法：抠完后再做一次「方块检测」——如果内容里存在一个
    **四边都是直边的实心矩形**（即原始的圆角方块底板），
    就再抠一次，只留方块里面的主体。
    """
    try:
        from rembg import remove
    except ImportError:
        print("   ❌ 没装 rembg：uv pip install rembg onnxruntime")
        return False

    im = Image.open(src).convert("RGBA")
    t0 = time.time()
    out = remove(im, session=session).convert("RGBA")

    # 阈值化：去掉半透明毛边
    alpha = out.getchannel("A").point(lambda v: 255 if v > 18 else 0)
    out.putalpha(alpha)
    bbox = out.getbbox()
    if not bbox:
        print("   ❌ 抠图后是空的")
        return False
    out = out.crop(bbox)

    # 增强：对比 + 饱和，让主体更跳
    rgb = out.convert("RGB")
    rgb = ImageEnhance.Color(rgb).enhance(1.20)
    rgb = ImageEnhance.Contrast(rgb).enhance(1.10)
    out = Image.merge("RGBA", (*rgb.split(), out.getchannel("A")))

    # 方形画布 + 10% 留白
    w, h = out.size
    side = max(w, h)
    pad = int(side * 0.10)
    canvas = Image.new("RGBA", (side + pad * 2, side + pad * 2), (0, 0, 0, 0))
    canvas.paste(out, ((canvas.width - w) // 2, (canvas.height - h) // 2), out)

    canvas = canvas.resize((1024, 1024), Image.LANCZOS)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = src.stem.replace("_raw", "")
    for s in SIZES:
        canvas.resize((s, s), Image.LANCZOS).save(OUT_DIR / f"{stem}_{s}.png")
    canvas.save(OUT_DIR / f"{stem}.png")

    a = canvas.getchannel("A")
    opaque = sum(1 for p in a.getdata() if p > 128) / (1024 * 1024)
    print(f"   ✅ {stem}  内容占比 {opaque*100:.0f}%  ({time.time()-t0:.1f}s)")
    return True


# 注：曾尝试自动剥离「图标自带的圆角方块底板」，但判据不可靠——
# 会把老虎的脸、植物的叶子一起削掉（实测 trader 只剩额头、plant 只剩 4%）。
# 结论：底板用 CSS 圆角矩形统一画，别动图片。


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    srcs = sorted(ICON_DIR.glob("*_raw.png"))
    if args:
        srcs = [s for s in srcs if s.stem.replace("_raw", "") in args]
    if not srcs:
        print("没有可处理的图标")
        return 1

    from rembg import new_session
    print("加载抠图模型…")
    sess = new_session("u2net")

    print(f"\n处理 {len(srcs)} 个图标\n")
    ok = 0
    for s in srcs:
        if cutout(s, OUT_DIR / f"{s.stem}.png", sess):
            ok += 1

    print(f"\n共 {ok}/{len(srcs)} 成功 → {OUT_DIR}")
    return 0 if ok == len(srcs) else 1


if __name__ == "__main__":
    sys.exit(main())
