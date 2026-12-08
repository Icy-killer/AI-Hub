"""实测字体里标点落在字框的什么位置。

对每款字体、每个标点，渲染字形并测量**墨迹外框**相对于 em 框的位置，
与汉字（如「国」）的墨迹外框对比，给出「标点该往上下挪多少」的实测依据。

用法::

    python tools/measure_punct.py --fonts 3 --out /tmp/punct.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

MODULE_DIR = Path(__file__).resolve().parent.parent
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

from engine.punct_position import PUNCT_CLASSES, classify  # noqa: E402

CJK_REF = "国"


def ink_bbox(font: ImageFont.FreeTypeFont, ch: str, size: int) -> tuple[int, int, int, int] | None:
    """渲染一个字符，返回墨迹外框 (x0, y0, x1, y1)，画布坐标。"""
    pad = size
    canvas = Image.new("L", (size * 3, size * 3), 0)
    d = ImageDraw.Draw(canvas)
    # 把字画在画布中间
    d.text((size, size), ch, font=font, fill=255)
    bbox = canvas.getbbox()
    if bbox is None:
        return None
    return bbox


def measure(font_path: Path, size: int = 200) -> dict:
    try:
        font = ImageFont.truetype(str(font_path), size)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}

    ref = ink_bbox(font, CJK_REF, size)
    if ref is None:
        return {"error": "reference glyph empty"}

    # 汉字的墨迹框（相对 em 框原点 = (size, size)）
    ref_top = ref[1] - size
    ref_bottom = ref[3] - size
    ref_height = ref_bottom - ref_top

    out: dict[str, dict] = {}
    for cls, chars in PUNCT_CLASSES.items():
        for ch in dict.fromkeys(chars):
            bb = ink_bbox(font, ch, size)
            if bb is None:
                continue
            top = bb[1] - size
            bottom = bb[3] - size
            h = bottom - top
            if h <= 0:
                continue
            # 标点墨迹的垂直中心，相对汉字墨迹中心的位置（正 = 偏下）
            rel = (top + bottom) / 2 - (ref_top + ref_bottom) / 2
            out[ch] = {
                "class": cls,
                "top": top,
                "bottom": bottom,
                "height": h,
                # 墨迹底相对汉字底的高低（正 = 标点比字底高）
                "bottom_vs_cjk": ref_bottom - bottom,
                # 相对字高的比例
                "rel": round(rel / ref_height, 4) if ref_height else 0.0,
            }
    return {
        "font": font_path.name,
        "size": size,
        "cjk_ref": {"top": ref_top, "bottom": ref_bottom, "height": ref_height},
        "punct": out,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--font-dir", default=str(MODULE_DIR.parents[2] / "assets" / "fonts" / "handwriting"))
    ap.add_argument("--fonts", type=int, default=5, help="测前 N 款字体")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    font_dir = Path(args.font_dir)
    fonts = sorted(font_dir.glob("*.ttf"))
    results = []
    for f in fonts[: args.fonts]:
        r = measure(f)
        if "error" not in r:
            results.append(r)
            print(f"\n=== {r['font']} ===")
            for ch, info in sorted(r["punct"].items()):
                print(
                    f"  {ch}  {info['class']:<11} top={info['top']:>4} bot={info['bottom']:>4}"
                    f"  h={info['height']:>4}  底比汉字高 {info['bottom_vs_cjk']:>4}px"
                )
    if args.out:
        Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n→ {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
