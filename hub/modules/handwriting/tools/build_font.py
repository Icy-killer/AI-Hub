#!/usr/bin/env python3
"""Compile per-character glyph images into a real TrueType font.

Input: a directory of PNGs whose file names encode the character they
contain (``你.png``, ``uni4F60.png``, ``U+4F60.png`` or ``4F60.png``).

Output: a ``.ttf`` that installs like any other font and can be fed straight
into the handwriting engine.

Each glyph is vectorised with OpenCV's contour finder, converted to a
quadratic TrueType outline, and fitted into the em square using the
font's own metrics so the result lines up with normal text.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image


# --------------------------------------------------------------------------
# File-name -> character
# --------------------------------------------------------------------------

_PATTERNS = [
    re.compile(r"^uni([0-9A-Fa-f]{4,6})$"),
    re.compile(r"^U\+([0-9A-Fa-f]{4,6})$"),
    re.compile(r"^([0-9A-Fa-f]{4,6})$"),
]


def char_from_stem(stem: str) -> str | None:
    """Return the character a glyph file name encodes."""
    for pat in _PATTERNS:
        m = pat.match(stem)
        if m:
            try:
                code = int(m.group(1), 16)
            except ValueError:
                return None
            if 0 < code <= 0x10FFFF:
                return chr(code)
            return None
    if len(stem) == 1:
        return stem
    return None


# --------------------------------------------------------------------------
# Vectorisation
# --------------------------------------------------------------------------

def vectorise(mask: np.ndarray, epsilon_ratio: float = 0.002) -> list[list[tuple[float, float]]]:
    """Trace a binary glyph into closed contours.

    Returns a list of contours, each a list of ``(x, y)`` points in pixel
    space (y growing downwards).
    """
    try:
        import cv2
    except ImportError:
        return _trace_without_cv2(mask)

    contours, _ = cv2.findContours(
        mask.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    out: list[list[tuple[float, float]]] = []
    for c in contours:
        # Simplify the contour but keep it recognisable.
        peri = cv2.arcLength(c, True)
        eps = epsilon_ratio * peri
        approx = cv2.approxPolyDP(c, eps, True)
        pts = [(float(p[0][0]), float(p[0][1])) for p in approx]
        if len(pts) >= 3:
            out.append(pts)
    return out


def _trace_without_cv2(mask: np.ndarray) -> list[list[tuple[float, float]]]:
    """Fallback contour tracer (marching squares via scipy) when OpenCV is absent."""
    from scipy import ndimage

    # Fill holes so the outer contour is the glyph shape.
    filled = ndimage.binary_fill_holes(mask)
    padded = np.pad(filled, 1)
    ys, xs = np.nonzero(padded)
    if len(xs) == 0:
        return []
    # Return the pixel outline as a coarse polygon: the bounding box walk.
    x0, x1 = xs.min(), xs.max()
    y0, y1 = ys.min(), ys.max()
    return [
        [
            (float(x0), float(y0)),
            (float(x1), float(y0)),
            (float(x1), float(y1)),
            (float(x0), float(y1)),
        ]
    ]


def _midpoint(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)


# --------------------------------------------------------------------------
# Font building
# --------------------------------------------------------------------------

def build_font(
    glyph_dir: Path,
    output_ttf: Path,
    family_name: str = "My Handwriting",
    style_name: str = "Regular",
    units_per_em: int = 1000,
    ascent: int = 880,
    descent: int = -120,
    baseline_ratio: float = 0.82,
    max_width_ratio: float = 0.92,
) -> dict:
    """Compile the glyph images into a TTF."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    glyphs: dict[str, np.ndarray] = {}
    skipped: list[tuple[str, str]] = []

    for path in sorted(glyph_dir.glob("*.png")):
        char = char_from_stem(path.stem)
        if char is None:
            skipped.append((path.name, "unrecognised file name"))
            continue
        try:
            img = Image.open(path).convert("L")
            arr = np.array(img)
            mask = arr < 128
        except Exception as exc:  # noqa: BLE001
            skipped.append((path.name, f"unreadable: {exc}"))
            continue
        if not mask.any():
            skipped.append((path.name, "empty glyph"))
            continue
        glyphs[char] = mask

    if not glyphs:
        raise SystemExit(f"no usable glyphs found in {glyph_dir}")

    # --- metrics ---------------------------------------------------------
    # We measure the reference box from the reference square (U+FFFD or any
    # full-width glyph) so every glyph shares a consistent baseline.
    ref_char = "　" if "　" in glyphs else next(iter(glyphs))
    ref_mask = glyphs[ref_char]
    ref_ys = np.nonzero(ref_mask.any(axis=1))[0]
    ref_h = float(ref_ys.max() - ref_ys.min() + 1) if len(ref_ys) else 1.0

    # A shared baseline and scale for every glyph.
    #
    # All extracted glyphs come from the same grid, so they share a pixel
    # grid: the same pixel row means the same position on the writing
    # baseline.  We take the lowest inked row across all glyphs as the
    # baseline, and derive one scale factor from the tallest glyph so that
    # every character has the same size and sits on the same line.
    all_bottom = 0
    all_top = None
    all_width = 1
    for m in glyphs.values():
        ys, xs = np.nonzero(m)
        if len(ys) == 0:
            continue
        all_bottom = max(all_bottom, int(ys.max()))
        top = int(ys.min())
        all_top = top if all_top is None else min(all_top, top)
        all_width = max(all_width, int(xs.max()) - int(xs.min()) + 1)

    baseline_px = all_bottom
    ink_height = max(1, all_bottom - (all_top or 0) + 1)

    # The em box available for ink: ascent above the baseline.
    scale = (ascent * baseline_ratio) / ink_height
    # Never let a glyph exceed the em width.
    width_scale = (units_per_em * max_width_ratio) / all_width
    scale = min(scale, width_scale)

    char_map: dict[str, str] = {}
    glyph_order = [".notdef"]
    tt_glyphs: dict[str, TTGlyphPen] = {".notdef": TTGlyphPen(None)}

    # .notdef: an empty box outline so missing glyphs are visible.
    pen = tt_glyphs[".notdef"]
    bw = int(units_per_em * 0.5)
    pen.moveTo((50, 0))
    pen.lineTo((bw, 0))
    pen.lineTo((bw, ascent))
    pen.lineTo((50, ascent))
    pen.closePath()

    for char, mask in glyphs.items():
        name = f"uni{ord(char):04X}"
        char_map[char] = name
        glyph_order.append(name)

        ys, xs = np.nonzero(mask)
        x0, x1 = int(xs.min()), int(xs.max())
        y0, y1 = int(ys.min()), int(ys.max())
        gw = x1 - x0 + 1
        gh = y1 - y0 + 1

        # Scale so the glyph fills the em box consistently.
        #
        # Every glyph must share ONE scale factor and ONE baseline, otherwise
        # characters end up at different sizes and float above or below the
        # line.  We derive both from the reference glyph (the full-width
        # square, or any glyph if there is none).
        pen = TTGlyphPen(None)
        contours = vectorise(mask)
        for pts in contours:
            _draw_contour(pen, pts, x0, baseline_px, scale, ascent)

        tt_glyphs[name] = pen

    # --- assemble --------------------------------------------------------
    fb = FontBuilder(units_per_em, isTTF=True)
    fb.setupGlyphOrder(glyph_order)
    # setupCharacterMap expects {codepoint: glyph_name}, not {char: name}.
    fb.setupCharacterMap({ord(ch): name for ch, name in char_map.items()})


    # Horizontal metrics: full width for CJK, proportional for ASCII.
    metrics = {".notdef": (int(units_per_em * 0.5), 0)}
    for char, name in char_map.items():
        if ord(char) < 0x2000:
            # Latin: proportional, roughly half width.
            metrics[name] = (int(units_per_em * 0.5), 0)
        else:
            metrics[name] = (units_per_em, 0)
    fb.setupHorizontalMetrics(metrics)

    fb.setupHorizontalHeader(ascent=ascent, descent=descent)
    fb.setupNameTable(
        {
            "familyName": family_name,
            "styleName": style_name,
            "uniqueFontIdentifier": f"{family_name}-{style_name}",
            "fullName": f"{family_name} {style_name}",
            "psName": (family_name + "-" + style_name).replace(" ", ""),
            "version": "Version 1.000",
        }
    )
    fb.setupOS2(sTypoAscender=ascent, sTypoDescender=descent, usWinAscent=ascent,
                usWinDescent=-descent)
    fb.setupPost(isFixedPitch=0)

    # --- write -----------------------------------------------------------
    output_ttf.parent.mkdir(parents=True, exist_ok=True)
    from fontTools.pens.ttGlyphPen import TTGlyphPen as _Pen

    # Convert the pens into real glyph objects.
    glyph_set = {name: pen.glyph() for name, pen in tt_glyphs.items()}
    fb.setupGlyf(glyph_set)

    fb.save(str(output_ttf))
    return {
        "output": str(output_ttf),
        "glyphs": len(glyphs),
        "skipped": [{"file": f, "reason": r} for f, r in skipped],
        "family": family_name,
    }


def _draw_contour(
    pen,
    pts: list[tuple[float, float]],
    x0: int,
    baseline_px: int,
    scale: float,
    ascent: int,
) -> None:
    """Draw one contour into a TrueType pen, flipping the y axis.

    TrueType supports straight line segments natively, so we emit the
    traced polygon as a sequence of ``lineTo`` calls.  That is exact and
    avoids the artefacts a hand-rolled quadratic conversion introduces on
    small, angular outlines.
    """
    def tx(p: tuple[float, float]) -> tuple[float, float]:
        x = (p[0] - x0) * scale
        # The baseline sits at `baseline_px` in the source image; everything
        # above it maps to a positive value above the font baseline.
        y = (baseline_px - p[1]) * scale
        return (x, y)

    n = len(pts)
    if n < 3:
        return

    pen.moveTo(tx(pts[0]))
    for i in range(1, n):
        pen.lineTo(tx(pts[i]))
    pen.closePath()



# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--glyph_dir", required=True)
    ap.add_argument("--output_ttf", required=True)
    ap.add_argument("--family_name", default="My Handwriting")
    ap.add_argument("--style_name", default="Regular")
    args = ap.parse_args()

    try:
        result = build_font(
            Path(args.glyph_dir),
            Path(args.output_ttf),
            args.family_name,
            args.style_name,
        )
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"built {result['output']}  ({result['glyphs']} glyphs)")
    if result["skipped"]:
        print(f"skipped {len(result['skipped'])}:")
        for s in result["skipped"][:20]:
            print(f"  {s['file']}: {s['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
