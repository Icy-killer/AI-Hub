#!/usr/bin/env python3
"""Turn a photo of someone's handwriting into a usable TTF font.

Pipeline:

    photo  ->  binarise  ->  find grid cells  ->  assign characters  ->  vectorise
           ->  build TTF

The assignment step is the hard one.  We support two routes:

* ``--template``  A printed grid (田字格 / 方格) with known characters.  We
  locate the cells geometrically and read the characters from the template,
  so no OCR is needed and the mapping is exact.
* ``--ocr``       Free-form handwriting with no template.  We run OCR to
  label the crops; the caller then reviews the result.

Both routes end in the same place: one PNG per character, named after the
character it holds (``你.png``, ``uni4F60.png``, ``U+4F60.png`` or ``4F60.png``).
``build_font.py`` compiles those into a TTF.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps


# --------------------------------------------------------------------------
# Binarisation
# --------------------------------------------------------------------------

def binarize(img: Image.Image, threshold: int | None = None,
             block: int = 25, offset: int = 12) -> np.ndarray:
    """Return a boolean array where True means ink.

    With ``threshold`` we use a global cut.  Without it we use Sauvola's
    local thresholding, which handles uneven lighting on a photographed
    page far better than a global cut.
    """
    gray = img.convert("L")
    arr = np.array(gray).astype(np.float32)

    if threshold is not None:
        return arr < threshold

    # Sauvola local thresholding via an integral image of mean and mean^2.
    h, w = arr.shape
    b = max(3, block | 1)
    pad = b // 2
    padded = np.pad(arr, pad, mode="reflect")

    # Integral images over the padded array.
    ph, pw = padded.shape
    integ = np.zeros((ph + 1, pw + 1), dtype=np.float64)
    integ_sq = np.zeros((ph + 1, pw + 1), dtype=np.float64)
    integ[1:, 1:] = padded.cumsum(axis=0).cumsum(axis=1)
    integ_sq[1:, 1:] = (padded.astype(np.float64) ** 2).cumsum(axis=0).cumsum(axis=1)

    count = b * b
    # Window sums for the b x b neighbourhood centred on each pixel of the
    # original image.  The padded array has `pad` extra rows/columns on each
    # side, so window (r, c) of the original maps to (r, c) of the padded
    # array, i.e. integral indices (r, c) .. (r+b, c+b).
    sum_ = (
        integ[b:b + h, b:b + w]
        - integ[0:h, b:b + w]
        - integ[b:b + h, 0:w]
        + integ[0:h, 0:w]
    )
    sum_sq = (
        integ_sq[b:b + h, b:b + w]
        - integ_sq[0:h, b:b + w]
        - integ_sq[b:b + h, 0:w]
        + integ_sq[0:h, 0:w]
    )
    mean = sum_ / count
    var = np.maximum(sum_sq / count - mean ** 2, 0)

    std = np.sqrt(var)

    k = 0.2
    r = 128.0
    thr = mean * (1 + k * (std / r - 1))
    return arr < thr


def clean_mask(mask: np.ndarray, min_area: int = 12) -> np.ndarray:
    """Drop specks and fill tiny holes."""
    from scipy import ndimage

    labels, n = ndimage.label(mask, structure=np.ones((3, 3), dtype=bool))
    if n:
        areas = ndimage.sum(mask, labels, index=np.arange(1, n + 1))
        keep = np.zeros(n + 1, dtype=bool)
        keep[1:] = areas >= min_area
        mask = keep[labels]
    return mask


# --------------------------------------------------------------------------
# Grid detection
# --------------------------------------------------------------------------

@dataclass
class Cell:
    """One grid cell: its bounding box and the character inside it."""

    index: int
    x0: int
    y0: int
    x1: int
    y1: int
    char: str = ""


def detect_grid_cells(img: Image.Image, rows: int, cols: int,
                      mask: np.ndarray | None = None) -> list[Cell]:
    """Split a grid sheet into ``rows`` × ``cols`` cells.

    Uses the printed grid lines when they are visible; otherwise it divides
    the sheet into equal parts, which is correct for a regular template.
    """
    w, h = img.size
    if mask is None:
        mask = binarize(img)

    # Detect the printed frame and rules by looking for long runs of ink
    # that are (nearly) straight lines.
    vlines = _find_rule_positions(mask, axis=0)
    hlines = _find_rule_positions(mask, axis=1)

    xs = _pick_positions(vlines, cols, w)
    ys = _pick_positions(hlines, rows, h)

    cells: list[Cell] = []
    idx = 0
    for r in range(rows):
        for c in range(cols):
            x0, x1 = xs[c], xs[c + 1]
            y0, y1 = ys[r], ys[r + 1]
            cells.append(Cell(index=idx, x0=x0, y0=y0, x1=x1, y1=y1))
            idx += 1
    return cells


def _find_rule_positions(mask: np.ndarray, axis: int) -> list[int]:
    """Find rows/columns that are mostly ink (i.e. printed rules).

    A printed rule makes an entire row (or column) dark.  We look for
    contiguous bands of such rows and return their centres, which is much
    more robust than thresholding the raw density: handwriting crossing a
    rule only adds a little ink, so the density stays close to the
    background level except right at the rule.
    """
    # axis=0 -> scan for vertical rules, i.e. look at each COLUMN's ink.
    # axis=1 -> scan for horizontal rules, i.e. look at each ROW's ink.
    if axis == 0:
        density = mask.sum(axis=0)
    else:
        density = mask.sum(axis=1)

    extent = density.shape[0]
    if density.max() == 0:
        return []

    # A printed rule makes an entire row (or column) dark.
    #
    # The threshold must be relative to the *background* level rather than
    # the peak: a page where one area is written on densely and another is
    # empty would otherwise make the rules in the sparse area invisible.
    # We estimate the background as the median density, which is the paper,
    # and look for rows whose density is clearly above it.
    background = float(np.median(density))
    peak = float(density.max())
    if peak <= background + 1:
        return []

    # Something between half the excess and a quarter of the way to the peak.
    thresh = background + max(2.0, (peak - background) * 0.45)
    hot = density >= thresh

    # Group consecutive hot rows into bands.
    positions: list[int] = []
    start: int | None = None
    for i, flag in enumerate(hot):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            positions.append((start + i - 1) // 2)
            start = None
    if start is not None:
        positions.append((start + extent - 1) // 2)
    return positions


def _pick_positions(found: list[int], count: int, extent: int) -> list[int]:
    """Choose ``count + 1`` evenly spaced boundaries.

    When the printed rules were detected we use them directly; they are the
    true cell boundaries.  If we found one rule fewer than we need (the outer
    frame is often right at the edge of the photo and gets cropped), we
    extend the last boundary to the edge of the page.

    Otherwise we fall back to an even split of the whole extent, which is
    correct for a regular template whose rules are too faint to detect.
    """
    wanted = count + 1
    if len(found) >= wanted:
        return [int(f) for f in found[:wanted]]
    if len(found) == count:
        # We have the inner rules but are missing the final outer one.
        return [int(f) for f in found] + [extent]
    step = extent / wanted
    return [int(round(step * i)) for i in range(wanted)]


def crop_cell(img: Image.Image, cell: Cell, pad: int = 4) -> Image.Image:
    """Crop one cell and clean it up for vectorisation."""
    w, h = img.size
    x0 = max(0, cell.x0 + pad)
    y0 = max(0, cell.y0 + pad)
    x1 = min(w, cell.x1 - pad)
    y1 = min(h, cell.y1 - pad)
    if x1 <= x0 or y1 <= y0:
        return Image.new("L", (10, 10), 255)
    crop = img.crop((x0, y0, x1, y1)).convert("L")
    # Normalise contrast so the ink is solidly black.
    crop = ImageOps.autocontrast(crop, cutoff=1)
    return crop


# --------------------------------------------------------------------------
# Character assignment
# --------------------------------------------------------------------------

CODEPOINT_PATTERNS = [
    re.compile(r"^uni([0-9A-Fa-f]{4,6})$"),
    re.compile(r"^U\+([0-9A-Fa-f]{4,6})$"),
    re.compile(r"^([0-9A-Fa-f]{4,6})$"),
]


def char_from_filename(stem: str) -> str | None:
    """Return the character a glyph file name encodes, if any."""
    for pat in CODEPOINT_PATTERNS:
        m = pat.match(stem)
        if m:
            try:
                return chr(int(m.group(1), 16))
            except ValueError:
                return None
    if len(stem) == 1:
        return stem
    return None


def assign_from_template(
    img: Image.Image,
    template_text: str,
    rows: int,
    cols: int,
    mask: np.ndarray | None = None,
) -> list[Cell]:
    """Assign characters to cells using a known template string.

    ``template_text`` lists the characters in reading order; it must have
    exactly ``rows * cols`` entries.
    """
    chars = [c for c in template_text if not c.isspace()]
    if len(chars) != rows * cols:
        raise ValueError(
            f"template has {len(chars)} characters but the grid is {rows}x{cols}"
        )
    cells = detect_grid_cells(img, rows, cols, mask)
    for cell, ch in zip(cells, chars):
        cell.char = ch
    return cells


def assign_from_ocr(
    img: Image.Image,
    rows: int,
    cols: int,
    lang: str = "chi_sim+eng",
    mask: np.ndarray | None = None,
) -> list[tuple[Cell, str]]:
    """Assign characters to cells using OCR (needs paddleocr or tesseract)."""
    cells = detect_grid_cells(img, rows, cols, mask)
    results: list[tuple[Cell, str]] = []
    engine = _make_ocr_engine(lang)
    for cell in cells:
        crop = crop_cell(img, cell)
        text = engine.recognize(crop) if engine else ""
        results.append((cell, text.strip()))
    return results


def _make_ocr_engine(lang: str):
    try:
        from paddleocr import PaddleOCR

        return PaddleOCR(use_angle_cls=True, lang=lang.replace("chi_sim", "ch"))
    except Exception:
        pass
    try:
        import pytesseract

        class _Tesseract:
            def recognize(self, img: Image.Image) -> str:
                return pytesseract.image_to_string(
                    img, lang="chi_sim" if "chi_sim" in lang else "eng"
                )

        return _Tesseract()
    except Exception:
        return None

def _strip_grid_lines(mask: np.ndarray) -> np.ndarray:
    """Remove the printed grid rules from a cell crop.

    A cell's edges carry the printed rule, which would otherwise be traced
    as part of the glyph.  We detect the rows/columns that are almost fully
    ink and erase them, then remove any ink left touching the border.
    """
    h, w = mask.shape
    out = mask.copy()

    # Rows that are (almost) entirely ink are rules.
    row_density = out.sum(axis=1)
    col_density = out.sum(axis=0)

    row_thresh = max(2, int(w * 0.75))
    col_thresh = max(2, int(h * 0.75))

    for i in range(h):
        if row_density[i] >= row_thresh:
            out[i, :] = False
    for j in range(w):
        if col_density[j] >= col_thresh:
            out[:, j] = False

    # Any ink still hugging the border is the remains of a rule.
    border = 2
    if h > border * 2 and w > border * 2:
        out[:border, :] = False
        out[-border:, :] = False
        out[:, :border] = False
        out[:, -border:] = False

    return out


# --------------------------------------------------------------------------
# Extraction
# --------------------------------------------------------------------------

# Extraction
# --------------------------------------------------------------------------
def extract_glyphs(
    img: Image.Image,
    cells: list[Cell],
    out_dir: Path,
    threshold: int | None = None,
    tight: bool = True,
    strip_grid: bool = True,
    align: str = "cell",
) -> tuple[int, list[tuple[str, str]]]:
    """Write one PNG per cell into ``out_dir``.

    Returns ``(written, problems)`` where problems lists
    ``(char, reason)`` for cells that could not be extracted.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    written = 0
    problems: list[tuple[str, str]] = []

    for cell in cells:
        if not cell.char:
            problems.append((f"cell#{cell.index}", "no character assigned"))
            continue

        crop = crop_cell(img, cell)
        mask = binarize(crop, threshold=threshold)
        if strip_grid:
            mask = _strip_grid_lines(mask)
        mask = clean_mask(mask)

        if not mask.any():
            problems.append((cell.char, "empty cell"))
            continue

        # Positioning matters more than tightness here.
        #
        # Every glyph must share ONE coordinate system, otherwise the font
        # builder cannot tell how high in the cell a character was written
        # and all the characters end up at different sizes and baselines.
        # So we keep the glyph in its cell's coordinate frame and pad every
        # glyph to the same canvas height, so the shared baseline survives.
        ys, xs = np.nonzero(mask)
        if align == "cell":
            # Keep the full cell width (the glyph keeps its horizontal
            # placement) and trim only the empty rows below the ink.
            mask = mask[: int(ys.max()) + 1, :]
            xs = np.nonzero(mask.any(axis=0))[0]
        elif tight:
            mask = mask[
                int(ys.min()): int(ys.max()) + 1,
                int(xs.min()): int(xs.max()) + 1,
            ]
        else:
            mask = mask[: int(ys.max()) + 1, :]
            xs = np.nonzero(mask.any(axis=0))[0]

        # Store as a black-on-white PNG; the builder expects that polarity.
        out = Image.fromarray((~mask * 255).astype(np.uint8), "L")
        # Pad so the glyph is not flush against the edge.  The padding is
        # identical for every glyph, so the shared baseline survives: the
        # font builder takes the lowest inked row across all glyphs as the
        # baseline, and a uniform offset keeps that true.
        pad = 8
        padded = Image.new("L", (out.width + pad * 2, out.height + pad * 2), 255)
        padded.paste(out, (pad, pad))


        path = out_dir / f"{cell.char}.png"
        padded.save(path)
        written += 1

    return written, problems


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image", help="photo of the handwritten grid")
    ap.add_argument("--out", default="glyphs", help="output directory")
    ap.add_argument("--rows", type=int, required=True)
    ap.add_argument("--cols", type=int, required=True)
    ap.add_argument("--template", help="known characters in reading order")
    ap.add_argument("--ocr", action="store_true", help="use OCR instead of a template")
    ap.add_argument("--lang", default="chi_sim+eng")
    ap.add_argument("--threshold", type=int, default=None,
                    help="global binarisation threshold (default: Sauvola)")
    ap.add_argument("--manifest", help="write a JSON manifest here")
    args = ap.parse_args()

    img = Image.open(args.image).convert("L")
    mask = binarize(img, threshold=args.threshold)

    if args.template:
        cells = assign_from_template(img, args.template, args.rows, args.cols, mask)
    elif args.ocr:
        pairs = assign_from_ocr(img, args.rows, args.cols, args.lang, mask)
        cells = [c for c, _ in pairs]
        for cell, text in pairs:
            if text:
                cell.char = text[0]
    else:
        print("error: pass --template or --ocr", file=sys.stderr)
        return 2

    out = Path(args.out)
    written, problems = extract_glyphs(img, cells, out, args.threshold)

    print(f"extracted {written}/{len(cells)} glyphs -> {out}")
    if problems:
        print("problems:")
        for ch, why in problems[:40]:
            print(f"  {ch}: {why}")

    if args.manifest:
        Path(args.manifest).write_text(
            json.dumps(
                {
                    "source": str(args.image),
                    "rows": args.rows,
                    "cols": args.cols,
                    "glyphs": [
                        {"index": c.index, "char": c.char,
                         "box": [c.x0, c.y0, c.x1, c.y1]}
                        for c in cells
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"manifest -> {args.manifest}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
