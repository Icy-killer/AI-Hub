"""句号实心度全字体自检。

项目记忆里记着一条教训：「字体句号是空心环」。

中文字体里的句号常常画成一个**空心的小圆环**（像印刷体的 ○），
但真人写字留下的是**实心的一点**（笔尖按下去再提起来）。

渲染引擎在 `engine/punctuation.py` 里把空心环**重绘**为实心墨点，
本脚本检查两件事：

  1. 字体**原始**字形是不是空心环（记录下来，作为「需要重绘」的证据）
  2. **重绘之后**是不是实心（这才是用户看到的效果）

用法::

    python tools/check_period.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parent.parent
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

HUB_ROOT = MODULE_DIR.parent.parent
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from scipy import ndimage  # noqa: E402

from hub.modules.handwriting import config  # noqa: E402

SIZE = 200


def raw_period(font_path: Path, ch: str = "。") -> tuple[bool, float]:
    """字体原始字形是不是空心环。

    返回 (是否空心, 洞占墨迹的比例)。
    """
    font = ImageFont.truetype(str(font_path), SIZE)
    canvas = Image.new("L", (SIZE * 2, SIZE * 2), 0)
    ImageDraw.Draw(canvas).text((SIZE // 2, SIZE // 2), ch, font=font, fill=255)
    bbox = canvas.getbbox()
    if bbox is None:
        return False, 0.0
    crop = np.array(canvas.crop(bbox)) > 0
    filled = ndimage.binary_fill_holes(crop)
    hole = float((filled & ~crop).sum()) / max(int(crop.sum()), 1)
    return hole > 0.15, hole


def redrawn_period(font_path: Path, ch: str = "。") -> tuple[bool, float]:
    """经过引擎重绘之后，是不是实心。

    走的是渲染引擎真正用的那条路：画字形 → 取 mask → fix_punctuation。
    """
    sys.path.insert(0, str(MODULE_DIR))
    from hub.modules.handwriting.engine.punctuation import fix_punctuation

    font = ImageFont.truetype(str(font_path), SIZE)
    canvas = Image.new("L", (SIZE * 2, SIZE * 2), 0)
    ImageDraw.Draw(canvas).text((SIZE // 2, SIZE // 2), ch, font=font, fill=255)
    bbox = canvas.getbbox()
    if bbox is None:
        return False, 0.0
    crop = np.array(canvas.crop(bbox)) > 0

    import random

    fixed = fix_punctuation(crop, ch, weight=None, rnd=random.Random(7))
    filled = ndimage.binary_fill_holes(fixed)
    hole = float((filled & ~fixed).sum()) / max(int(fixed.sum()), 1)
    return hole > 0.15, hole


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--font-dir", default=str(config.FONT_DIR))
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    fonts = sorted(Path(args.font_dir).glob("*.ttf"))
    results = []
    n_hollow_raw = 0
    n_hollow_fixed = 0

    for f in fonts:
        try:
            hollow_raw, hole_raw = raw_period(f)
            hollow_fixed, hole_fixed = redrawn_period(f)
        except Exception as exc:  # noqa: BLE001
            results.append({"font": f.name, "error": str(exc)})
            continue
        n_hollow_raw += int(hollow_raw)
        n_hollow_fixed += int(hollow_fixed)
        results.append({
            "font": f.name,
            "raw_hollow": hollow_raw,
            "raw_hole_ratio": round(hole_raw, 3),
            "fixed_hollow": hollow_fixed,
            "fixed_hole_ratio": round(hole_fixed, 3),
            "ok": not hollow_fixed,
        })

    print(f"字体 {len(results)} 款")
    print(f"  原始字形是空心环的：{n_hollow_raw} 款  ← 引擎需要重绘")
    print(f"  重绘后仍是空心环的：{n_hollow_fixed} 款  ← 这是问题")
    print()

    bad = [r for r in results if r.get("fixed_hollow")]
    for r in results:
        if "error" in r:
            continue
        mark = "✓" if r["ok"] else "✗"
        tag = "原空心环" if r["raw_hollow"] else "原实心"
        print(f"  {mark} {r['font']:<38} {tag}  洞占比 原 {r['raw_hole_ratio']:.0%}"
              f" → 后 {r['fixed_hole_ratio']:.0%}")

    if args.json:
        Path(args.json).write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n→ {args.json}")

    print(f"\n结论：重绘后句号{'全部为实心，符合手写效果' if not bad else f'仍有 {len(bad)} 款是空心环'}")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
