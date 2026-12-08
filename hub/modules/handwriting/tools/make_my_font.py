#!/usr/bin/env python3
"""Build a TrueType font from a photo of handwriting.

    .venv/bin/python tools/make_my_font.py 照片.jpg \
        --out assets/fonts/我的笔迹.ttf --name 我的笔迹

The photo can be of any paper — no printed grid needed.  The pipeline is:

    photo → recognise the characters → locate each one → normalise the
    writing → trace the outlines → compile the TTF
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.handwriting import (  # noqa: E402
    CharBox,
    ExtractionResult,
    recognise_photo,
    render_debug,
)


# ---------------------------------------------------------------------------
# Vectorising
# ---------------------------------------------------------------------------

def trace_outline(
    mask: np.ndarray,
    smooth: float = 0.0018,
) -> list[tuple[list[tuple[float, float]], bool]]:
    """Trace the outline of a binary mask.

    Returns a list of ``(points, is_hole)``.  The flag matters: TrueType
    fills with the non-zero winding rule, so an outer contour must run one
    way and the holes inside it must run the other way.  If we drew them
    all the same way, the holes would fill in and the character would come
    out as a solid block.
    """
    import cv2

    contours, hierarchy = cv2.findContours(
        mask.astype(np.uint8),
        cv2.RETR_CCOMP,
        cv2.CHAIN_APPROX_NONE,
    )
    if not contours:
        return []

    out: list[tuple[list[tuple[float, float]], bool]] = []
    for i, contour in enumerate(contours):
        # Simplify: a handwriting outline has hundreds of pixels, but the
        # shape only needs a few dozen points.
        epsilon = smooth * cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, epsilon, True)
        points = [(float(p[0][0]), float(p[0][1])) for p in approx]
        if len(points) < 3:
            continue

        # A contour is a hole when it is the child of another one.
        is_hole = False
        if hierarchy is not None and i < len(hierarchy[0]):
            is_hole = hierarchy[0][i][3] >= 0

        out.append((points, is_hole))
    return out


def _dedupe(points: list[tuple[float, float]], tol: float = 0.8) -> list[tuple[float, float]]:
    """Drop the points that sit on top of each other."""
    out: list[tuple[float, float]] = []
    for p in points:
        if out and abs(p[0] - out[-1][0]) < tol and abs(p[1] - out[-1][1]) < tol:
            continue
        out.append(p)
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) < tol and abs(out[0][1] - out[-1][1]) < tol:
        out.pop()
    return out


# ---------------------------------------------------------------------------
# Normalising
# ---------------------------------------------------------------------------

@dataclass
class Normaliser:
    """Turns the pixels of one character into font units.

    Every character is placed against the *same* baseline and scaled by the
    *same* factor, so the font looks like one hand rather than a pile of
    unrelated shapes.

    The horizontal placement is the subtle part.  Each character is centred
    on its own ink, not on the page, so the characters keep their relative
    spacing but each one sits in the middle of its own advance width.
    """

    #: How many font units one pixel is worth.
    scale: float
    #: The width of a typical character, in photo pixels.
    width_px: float
    #: The baseline of each line, in photo pixels.
    baselines: dict[int, float] = field(default_factory=dict)
    #: The units-per-em.
    upem: int = 1000
    #: Where the baseline sits in font units.
    ascent: int = 880

    def advance(self) -> int:
        """The advance width of a character, in font units."""
        return max(1, int(self.width_px * self.scale))

    def baseline_for(self, line: int) -> float:
        """The baseline of one line, in photo pixels."""
        if self.baselines:
            return self.baselines.get(line, next(iter(self.baselines.values())))
        return 0.0

    def place(
        self,
        pixel_x: float,
        pixel_y: float,
        box_centre: float,
        baseline_px: float,
    ) -> tuple[float, float]:
        """Photo pixels → font units.

        ``box_centre`` is the horizontal centre of the character we are
        drawing; the glyph is centred on it, so the characters keep their
        relative positions without needing the page's own coordinates.
        """
        ux = (pixel_x - box_centre) * self.scale
        uy = (baseline_px - pixel_y) * self.scale
        return ux, uy


def make_normaliser(
    result: ExtractionResult,
    upem: int = 1000,
    ascent: int = 880,
    baseline_ratio: float = 0.82,
) -> Normaliser:
    """Measure the writing and work out the normalisation."""
    m = result.metrics
    if m.x_height <= 0 or not m.baselines:
        raise SystemExit("没有测量到有效的笔迹")

    # How many font units one pixel is worth.  A typical character is
    # `x_height` pixels tall and should reach `ascent * baseline_ratio`.
    scale = (ascent * baseline_ratio) / m.x_height

    return Normaliser(
        scale=scale,
        width_px=m.width if m.width > 0 else m.x_height,
        baselines=dict(m.baselines),
        upem=upem,
        ascent=ascent,
    )


def crop_glyph(
    img: Image.Image,
    box: CharBox,
    normaliser: Normaliser,
    pad_px: int = 3,
) -> np.ndarray:
    """Cut one character out of the photo and clean it up."""
    crop = box.crop(img, pad=pad_px)
    arr = np.array(crop.convert("L"))

    # The ink is the dark part.
    ink = arr < 160
    if not ink.any():
        return np.zeros((1, 1), dtype=bool)

    # Light speckles are noise; heavy blobs are writing.
    from scipy import ndimage

    labels, n = ndimage.label(ink)
    if n:
        sizes = np.bincount(labels.ravel())
        sizes[0] = 0
        # Keep the components that are big enough to be a stroke.
        keep = sizes >= max(3, int(ink.sum() * 0.002))
        ink = keep[labels]

    return ink


# ---------------------------------------------------------------------------
# Building
# ---------------------------------------------------------------------------

def build_font(
    result: ExtractionResult,
    img: Image.Image,
    output_ttf: Path,
    family_name: str = "我的笔迹",
    style_name: str = "Regular",
    upem: int = 1000,
    ascent: int = 880,
    descent: int = -120,
    baseline_ratio: float = 0.82,
    max_width_ratio: float = 0.92,
    smooth: float = 0.0018,
) -> dict:
    """Compile the photo into a TTF."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    normaliser = make_normaliser(result, upem, ascent, baseline_ratio)

    glyphs: dict[str, np.ndarray] = {}
    skipped: list[tuple[str, str]] = []

    for box in result.chars:
        char = box.char
        if not char or char.isspace():
            continue
        ink = crop_glyph(img, box, normaliser)
        if ink.shape[0] < 2 or ink.shape[1] < 2 or not ink.any():
            skipped.append((char, "没有墨迹"))
            continue
        if char in glyphs:
            # The same character written twice: keep the one with more ink.
            if ink.sum() > glyphs[char].sum():
                glyphs[char] = ink
            continue
        glyphs[char] = ink

    if not glyphs:
        raise SystemExit("没有可用的字形")

    char_map: dict[str, str] = {}
    glyph_order = [".notdef"]
    tt_glyphs: dict[str, TTGlyphPen] = {".notdef": TTGlyphPen(None)}

    # .notdef: an empty box, so a missing glyph is visible.
    pen = tt_glyphs[".notdef"]
    bw = int(upem * 0.5)
    pen.moveTo((50, 0))
    pen.lineTo((bw, 0))
    pen.lineTo((bw, ascent))
    pen.lineTo((50, ascent))
    pen.closePath()

    for char, mask in glyphs.items():
        name = f"uni{ord(char):04X}"
        char_map[char] = name
        glyph_order.append(name)

        pen = TTGlyphPen(None)
        contours = trace_outline(mask, smooth=smooth)

        # The glyph's own origin: we place it so that it sits on the shared
        # baseline and is centred on the writing's centre line.
        ys, xs = np.nonzero(mask)
        ink_h = int(ys.max() - ys.min() + 1)
        ink_w = int(xs.max() - xs.min() + 1)

        # The baseline of the line this character is on.
        baseline_px = normaliser.baseline_for(box.line)

        # The character's own horizontal centre: the glyph is centred on
        # its own ink, so the characters keep their spacing.
        ys, xs = np.nonzero(mask)
        ink_left = float(xs.min())
        ink_right = float(xs.max())
        ink_centre = (ink_left + ink_right) / 2

        # The crop's origin in photo pixels.  ``crop_glyph`` pads the crop
        # by 3 pixels on every side, so the crop starts that much before
        # the box.
        pad = 3
        crop_x0 = box.x0 - pad
        crop_y0 = box.y0 - pad

        for contour, is_hole in contours:
            points = _dedupe(contour)
            if len(points) < 3:
                continue
            # Move the contour into font units.
            moved = []
            for (px, py) in points:
                # The contour's points are in the crop's own pixels, so we
                # add the crop's origin to get the page's pixels; the
                # baseline is in page pixels too.
                ux, uy = normaliser.place(
                    px + crop_x0,
                    py + crop_y0,
                    crop_x0 + ink_centre,
                    baseline_px,
                )
                moved.append((ux, uy))

            # TrueType fills with the non-zero winding rule: an outer
            # contour runs clockwise, and the holes inside it run the
            # other way.  Our y axis points up, so "clockwise" is a
            # *negative* signed area.
            area = _signed_area(moved)
            clockwise = area < 0
            if clockwise != (not is_hole):
                moved.reverse()

            pen.moveTo(moved[0])
            for point in moved[1:]:
                pen.lineTo(point)
            pen.closePath()

        tt_glyphs[name] = pen

    # --- metrics ---------------------------------------------------------
    fb = FontBuilder(upem, isTTF=True)
    fb.setupGlyphOrder(glyph_order)
    fb.setupCharacterMap({ord(c): n for c, n in char_map.items()})

    advance = normaliser.advance()
    metrics = {".notdef": (advance, 0)}
    for char, name in char_map.items():
        metrics[name] = (advance, 0)
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=ascent, descent=descent)
    fb.setupNameTable(
        {
            "familyName": family_name,
            "styleName": style_name,
            "uniqueFontIdentifier": f"{family_name}-{style_name}",
            "fullName": f"{family_name} {style_name}",
            "psName": f"{family_name}-{style_name}",
            "version": "Version 1.000",
        }
    )
    fb.setupOS2(sTypoAscender=ascent, sTypoDescender=descent)
    fb.setupPost()

    # The outlines themselves.  A pen records the drawing commands; we
    # compile them into the binary form that the ``glyf`` table stores.
    glyf = {name: pen.glyph() for name, pen in tt_glyphs.items()}
    fb.setupGlyf(glyf)

    output_ttf.parent.mkdir(parents=True, exist_ok=True)
    fb.save(str(output_ttf))

    return {
        "glyphs": len(char_map),
        "chars": "".join(sorted(char_map)),
        "skipped": skipped,
        "output": str(output_ttf),
        "scale": normaliser.scale,
    }


def _signed_area(points: list[tuple[float, float]]) -> float:
    """The signed area of a polygon (positive = counter-clockwise)."""
    total = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        total += x1 * y2 - x2 * y1
    return total / 2


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("photo", help="the photo of your writing")
    ap.add_argument("--out", default=str(ROOT / "assets" / "fonts" / "我的笔迹.ttf"))
    ap.add_argument("--name", default="我的笔迹", help="the font family name")
    ap.add_argument("--sensitivity", type=float, default=0.5,
                    help="0.3 = only the darkest ink, 0.9 = every speck")
    ap.add_argument("--smooth", type=float, default=0.0018,
                    help="how much the outline is simplified")
    ap.add_argument("--debug", help="write a debug image here")
    ap.add_argument("--preview", help="write a preview image here")
    args = ap.parse_args()

    photo = Path(args.photo)
    if not photo.exists():
        print(f"找不到照片：{photo}", file=sys.stderr)
        return 1

    img = Image.open(photo).convert("RGB")
    print(f"读入 {photo} （{img.width}×{img.height}）")

    t0 = time.time()
    result = recognise_photo(
        img, sensitivity=args.sensitivity,
        progress=lambda m: print(f"  {m}"),
    )
    print(f"识别用时 {time.time() - t0:.1f}s")

    for w in result.warnings:
        print(f"  ⚠ {w}", file=sys.stderr)

    if not result.lines:
        print("没有认出文字", file=sys.stderr)
        return 1

    print(f"\n认出 {len(result.lines)} 行，共 {len(result.chars)} 个字：")
    for line in result.lines:
        print(f"  {line.text}   （置信度 {line.confidence:.2f}）")

    if args.debug:
        render_debug(img, result, args.debug)
        print(f"\n标注图写入 {args.debug}")

    out = Path(args.out)
    info = build_font(
        result, img, out,
        family_name=args.name,
        smooth=args.smooth,
    )
    print(f"\n✓ 生成 {info['glyphs']} 个字形 → {out}")
    if info["skipped"]:
        print(f"  跳过 {len(info['skipped'])} 个："
              f"{'、'.join(c for c, _ in info['skipped'][:12])}")

    if args.preview:
        _write_preview(info, args.preview)
        print(f"  预览写入 {args.preview}")
    return 0


def _write_preview(info: dict, path: str, sample: str = "") -> None:
    """Render the new font, so the user can see it at work.

    Only the characters the font actually has are shown; the rest would
    come out as empty boxes.
    """
    from PIL import ImageDraw, ImageFont

    font = ImageFont.truetype(info["output"], 72)
    chars = info.get("chars", "")
    if not chars:
        chars = "我能吞下玻璃而不伤身体"

    img = Image.new("RGB", (1240, 200), (252, 250, 245))
    draw = ImageDraw.Draw(img)
    draw.text((30, 55), chars, fill=(25, 30, 45), font=font)
    img.save(path)


if __name__ == "__main__":
    raise SystemExit(main())
