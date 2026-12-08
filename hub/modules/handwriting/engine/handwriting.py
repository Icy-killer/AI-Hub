"""Build a handwriting font from a photo of writing.

The user writes on any paper — no printed grid needed — and this module
turns the photo into a font.

How it works
------------

1. **Recognise** the writing with a local OCR engine (RapidOCR, which runs
   on ONNX and needs no GPU).  It gives us the text of each line and where
   the line is.
2. **Split** each line into its characters.  Because we now know how many
   characters a line holds, the split is constrained: the line's ink is
   divided into that many slots, each slot taking the ink around its
   centre.  This is far more reliable than guessing where characters end
   from the gaps alone, because 门 has a wide gap inside it and 一 is a
   single thin stroke.
3. **Measure** the writing: the baseline, the character size, the stroke
   weight.  Every character is then normalised against those numbers, so
   the font looks like one coherent hand rather than a pile of outlines.
4. **Vectorise** each character into a TrueType outline.

The result is a real .ttf file that can be used like any other font.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageDraw

#: The engine is loaded lazily: it costs a second or two, and most of the
#: time the user is not converting a photo.
_OCR: object | None = None
_OCR_FAILED = False


def get_ocr():
    """Return the OCR engine, or ``None`` when it is not available."""
    global _OCR, _OCR_FAILED
    if _OCR is not None or _OCR_FAILED:
        return _OCR
    try:
        from rapidocr_onnxruntime import RapidOCR

        _OCR = RapidOCR()
    except Exception:
        _OCR_FAILED = True
        _OCR = None
    return _OCR


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

@dataclass
class CharBox:
    """One character found in the photo."""

    x0: int
    y0: int
    x1: int
    y1: int
    char: str = ""
    #: How confident the recognition is, 0..1.
    confidence: float = 0.0
    #: The line it belongs to.
    line: int = 0

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def height(self) -> int:
        return self.y1 - self.y0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    def crop(self, img: Image.Image, pad: int = 2) -> Image.Image:
        return img.crop(
            (
                max(0, self.x0 - pad),
                max(0, self.y0 - pad),
                min(img.width, self.x1 + pad),
                min(img.height, self.y1 + pad),
            )
        )


@dataclass
class TextLine:
    """One line of writing."""

    y0: int
    y1: int
    x0: int
    x1: int
    text: str = ""
    confidence: float = 0.0
    chars: list[CharBox] = field(default_factory=list)


@dataclass
class WritingMetrics:
    """The measurements taken from a set of characters.

    These are what turn a pile of outlines into a coherent font: every
    character must share a baseline, a scale and a centre of gravity.

    The writing may span several lines, and each line has its own
    baseline, so the baseline is stored **per line**.  The other numbers
    are global.
    """

    #: The baseline of each line, in photo pixels, keyed by the line index.
    baselines: dict[int, float] = field(default_factory=dict)
    #: The height of a typical character.
    x_height: float = 0.0
    #: The width of a typical character.
    width: float = 0.0
    #: The average ink density, used to normalise the strokes.
    density: float = 0.0
    #: The average horizontal centre of the characters.
    centre_x: float = 0.0

    def baseline_for(self, line: int) -> float:
        """The baseline of one line."""
        if self.baselines:
            return self.baselines.get(line, next(iter(self.baselines.values())))
        return 0.0

    def as_dict(self) -> dict[str, float]:
        return {
            "baselines": self.baselines,
            "x_height": self.x_height,
            "width": self.width,
            "density": self.density,
            "centre_x": self.centre_x,
        }


@dataclass
class ExtractionResult:
    """What came out of the photo."""

    lines: list[TextLine] = field(default_factory=list)
    metrics: WritingMetrics = field(default_factory=WritingMetrics)
    #: The characters we could not place.
    unmapped: list[str] = field(default_factory=list)
    #: A low-confidence note for the user.
    warnings: list[str] = field(default_factory=list)

    @property
    def chars(self) -> list[CharBox]:
        return [c for line in self.lines for c in line.chars]

    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


# ---------------------------------------------------------------------------
# Ink
# ---------------------------------------------------------------------------

def page_ink(img: Image.Image, sensitivity: float = 0.5) -> np.ndarray:
    """Find the ink on the page, tolerating uneven lighting.

    We estimate the paper's brightness with a large box filter and subtract
    it, so a photo taken under a lamp still gives a clean mask.
    """
    gray = np.array(img.convert("L")).astype(np.float32)
    h, w = gray.shape

    win = max(15, (min(h, w) // 20) | 1)
    background = _box_mean(gray, win)
    diff = background - gray

    if diff.size:
        threshold = max(6.0, float(np.percentile(diff, 99.0)) * 0.12)
        mask = diff > threshold
    else:
        mask = np.zeros_like(gray, dtype=bool)

    return _remove_specks(mask, min_area=max(4, int(sensitivity * 40)))


def _box_mean(a: np.ndarray, win: int) -> np.ndarray:
    """The mean of ``a`` over a square window, computed with a summed area."""
    pad = win // 2
    padded = np.pad(a, pad, mode="edge")
    integ = np.zeros((padded.shape[0] + 1, padded.shape[1] + 1), dtype=np.float64)
    integ[1:, 1:] = padded.cumsum(0).cumsum(1)
    total = integ[win:, win:] - integ[:-win, win:] - integ[win:, :-win] + integ[:-win, :-win]
    return (total / (win * win)).astype(np.float32)


def _remove_specks(mask: np.ndarray, min_area: int) -> np.ndarray:
    """Remove the connected components that are too small to be writing."""
    from scipy import ndimage

    if not mask.any():
        return mask
    labels, n = ndimage.label(mask)
    if n == 0:
        return mask
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0
    keep = sizes >= min_area
    return keep[labels]


def remove_rules(mask: np.ndarray) -> np.ndarray:
    """Erase the long straight lines of the paper's printed rules.

    A rule is a row or column that is almost entirely ink.  We erase it,
    but keep the handwriting that crosses it.
    """
    from scipy import ndimage

    out = mask.copy()

    for axis in (0, 1):
        density = out.sum(axis=axis)
        extent = density.shape[0]
        if density.max() == 0:
            continue
        background = float(np.median(density))
        peak = float(density.max())
        if peak < 0.5 * extent:
            continue
        threshold = background + max(2, (peak - background) * 0.45)
        rows = np.nonzero(density >= threshold)[0]
        if len(rows) == 0:
            continue

        bands: list[tuple[int, int]] = []
        start = prev = rows[0]
        for r in rows[1:]:
            if r - prev <= 2:
                prev = r
                continue
            bands.append((start, prev))
            start = prev = r
        bands.append((start, prev))

        for lo, hi in bands:
            band = out[lo:hi + 1, :] if axis == 1 else out[:, lo:hi + 1]
            labels, n = ndimage.label(band)
            if n == 0:
                continue
            for idx in range(1, n + 1):
                comp = labels == idx
                ys, xs = np.nonzero(comp)
                if len(ys) == 0:
                    continue
                span = ys.max() - ys.min() + 1
                # A blob that sticks out of the band is handwriting.
                if span > (hi - lo + 1) + 2:
                    continue
                if axis == 1:
                    out[lo:hi + 1, :][comp] = False
                else:
                    out[:, lo:hi + 1][comp] = False
    return out


# ---------------------------------------------------------------------------
# Splitting
# ---------------------------------------------------------------------------

def split_line_into_characters(
    mask: np.ndarray,
    x0: int,
    x1: int,
    y0: int,
    y1: int,
    count: int,
) -> list[tuple[int, int]]:
    """Divide a line's ink into ``count`` character boxes.

    Because we know how many characters the line holds, we can look at
    where the ink is and choose the boundaries that split it most evenly.
    We search for the set of boundaries that makes the character boxes as
    alike as possible — that is the set that best matches how the hand
    actually spaced the characters.
    """
    band = mask[y0:y1 + 1, x0:x1 + 1]
    if not band.any() or count <= 0:
        return []

    col_ink = band.sum(axis=0)
    n = len(col_ink)

    # The ink runs.
    runs: list[tuple[int, int]] = []
    start = None
    for i, v in enumerate(col_ink):
        if v > 0:
            if start is None:
                start = i
        elif start is not None:
            runs.append((start, i - 1))
            start = None
    if start is not None:
        runs.append((start, n - 1))
    if not runs:
        return []

    if count == 1:
        return [(0, n - 1)]

    # Some characters are written as two pieces side by side (报, 记, 明).
    # We join the pieces that clearly belong to one character.
    runs = _merge_vertically_close(runs, band, band.shape[0])
    if len(runs) < 2:
        return [(runs[0][0], runs[0][1])]

    # If there are exactly as many runs as characters, the split is obvious
    # — but a character can have several runs (洲), and one run can hold
    # several characters (一 一 一 written close together).
    if len(runs) == count:
        return [(a, b) for a, b in runs]

    # Otherwise, search for the boundaries.
    if len(runs) < count:
        # Not enough separate pieces: some characters are missing ink.
        # Fall back to an even split of the line.
        return _even_split(runs, count, n)

    # More pieces than characters: we must merge some of them.  We do this
    # by finding the count-1 smallest gaps and cutting there, but we never
    # cut inside a wide gap that is bigger than the average character gap.
    return _merge_runs(runs, count, n)


def _merge_vertically_close(
    runs: list[tuple[int, int]],
    band: np.ndarray,
    height: int,
) -> list[tuple[int, int]]:
    """Merge the runs that belong to the same character.

    A character like 报 or 记 is written as two pieces side by side, but
    the gap between them is narrow.  What separates them from two
    *different* characters is that the pieces of one character sit at the
    same height.

    The rule we use is deliberately strict: the two pieces must overlap
    horizontally, or the gap between them must be very narrow compared to
    the character's height.  A looser rule merges whole lines into one
    blob, which is much worse than splitting one character in two.
    """
    if len(runs) < 2:
        return runs

    # The vertical extent of each run.
    spans: list[tuple[int, int]] = []
    for a, b in runs:
        column = band[:, a:b + 1]
        ys = np.nonzero(column.any(axis=1))[0]
        if len(ys) == 0:
            spans.append((0, 0))
        else:
            spans.append((int(ys.min()), int(ys.max())))

    merged: list[list] = []
    for run, span in zip(runs, spans):
        placed = False
        for group in merged:
            gx0 = min(r[0][0] for r in group)
            gx1 = max(r[0][1] for r in group)
            gspan = (
                min(r[1][0] for r in group),
                max(r[1][1] for r in group),
            )
            gap = run[0] - gx1 - 1

            # The pieces of one character overlap sideways, or nearly touch.
            if run[0] <= gx1:
                together = True
            else:
                together = gap <= max(1, height * 0.06)

            if not together:
                continue

            # And they sit at the same height.
            overlap = min(span[1], gspan[1]) - max(span[0], gspan[0])
            shorter = min(span[1] - span[0], gspan[1] - gspan[0])
            if shorter > 0 and overlap > shorter * 0.45:
                group.append((run, span))
                placed = True
                break
        if not placed:
            merged.append([(run, span)])

    out: list[tuple[int, int]] = []
    for group in merged:
        out.append((min(r[0][0] for r in group), max(r[0][1] for r in group)))
    out.sort()
    return out


def _even_split(
    runs: list[tuple[int, int]], count: int, n: int
) -> list[tuple[int, int]]:
    """Split the line into equal slots."""
    start = runs[0][0]
    end = runs[-1][1]
    span = end - start + 1
    step = span / count
    boxes = []
    for i in range(count):
        a = int(start + i * step)
        b = int(start + (i + 1) * step) - 1
        boxes.append((a, max(a, b)))
    return boxes


def _merge_runs(
    runs: list[tuple[int, int]], count: int, n: int
) -> list[tuple[int, int]]:
    """Merge the ink runs into exactly ``count`` characters.

    We cut at the largest gaps, but we prefer to cut at a gap that sits
    near the expected position, so that the characters stay evenly
    spaced.
    """
    gaps = []
    for i in range(len(runs) - 1):
        gap = runs[i + 1][0] - runs[i][1] - 1
        gaps.append((gap, i))

    # The cut positions we could use.
    candidates = sorted(range(len(gaps)), key=lambda i: -gaps[i][0])

    # We need count-1 cuts.
    needed = count - 1
    if needed <= 0:
        return [(runs[0][0], runs[-1][1])]

    # Cut at the biggest gaps, but do not cut inside a character: a gap
    # that is much smaller than the biggest one is probably inside a
    # character, so we only cut at gaps that are at least half as big.
    if candidates:
        biggest = gaps[candidates[0]][0]
        usable = [i for i in candidates if gaps[i][0] >= biggest * 0.45]
    else:
        usable = []

    if len(usable) < needed:
        # Not enough good gaps: cut at the biggest ones anyway.
        usable = candidates[:needed]

    cuts = sorted(usable[:needed])

    # Build the boxes from the cuts.
    boxes: list[tuple[int, int]] = []
    idx = 0
    for c in cuts:
        boxes.append((runs[idx][0], runs[c][1]))
        idx = c + 1
    boxes.append((runs[idx][0], runs[-1][1]))
    return boxes


# ---------------------------------------------------------------------------
# The main entry point
# ---------------------------------------------------------------------------

def recognise_photo(
    img: Image.Image,
    sensitivity: float = 0.5,
    ocr_engine=None,
    progress: Callable[[str], None] | None = None,
) -> ExtractionResult:
    """Read a photo of handwriting and locate every character.

    The OCR gives the text; the ink analysis gives the boxes.
    """
    def say(msg: str) -> None:
        if progress:
            progress(msg)

    engine = ocr_engine or get_ocr()
    if engine is None:
        return ExtractionResult(
            warnings=[
                "没有找到本地识别引擎。装 rapidocr_onnxruntime 后即可自动识别照片里的字。"
            ]
        )

    say("正在识别文字…")
    try:
        result, _ = engine(img)
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult(warnings=[f"识别失败：{exc}"])

    if not result:
        return ExtractionResult(warnings=["照片里没有认出文字。"])

    say("正在分析字形位置…")
    mask = page_ink(img, sensitivity=sensitivity)
    mask = remove_rules(mask)

    lines: list[TextLine] = []
    for li, (box, text, score) in enumerate(result):
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        x0, x1 = int(min(xs)), int(max(xs))
        y0, y1 = int(min(ys)), int(max(ys))

        text = (text or "").strip()
        # Keep only the characters we can draw.
        chars_in_text = [c for c in text if not c.isspace()]
        if not chars_in_text:
            continue

        line = TextLine(
            y0=y0, y1=y1, x0=x0, x1=x1,
            text=text, confidence=float(score),
        )

        # The ink of this line, restricted to the line's band.
        sub = mask[y0:y1 + 1, :]
        if sub.any():
            local = _line_mask(sub, x0, x1)
            slots = split_line_into_characters(
                local, 0, x1 - x0, 0, y1 - y0, len(chars_in_text)
            )
            for ch, (a, b) in zip(chars_in_text, slots):
                line.chars.append(
                    CharBox(
                        x0=x0 + a,
                        y0=y0,
                        x1=x0 + b,
                        y1=y1,
                        char=ch,
                        confidence=float(score),
                        line=li,
                    )
                )

        if line.chars:
            lines.append(line)

    result_obj = ExtractionResult(lines=lines)
    if lines:
        result_obj.metrics = measure(result_obj.chars, img)
    return result_obj


def _line_mask(sub: np.ndarray, x0: int, x1: int) -> np.ndarray:
    """The ink of one line, cropped to the line's horizontal extent."""
    cropped = sub[:, x0:x1 + 1]
    return cropped


def measure(chars: list[CharBox], img: Image.Image) -> WritingMetrics:
    """Measure the writing so the font builder can normalise it."""
    if not chars:
        return WritingMetrics()

    widths = [c.width for c in chars]
    heights = [c.height for c in chars]
    centres = [c.cx for c in chars]

    # Every line has its own baseline: the writing of one line sits well
    # above the writing of the next one.
    baselines: dict[int, float] = {}
    for line in {c.line for c in chars}:
        bottoms = np.array(
            [c.y1 for c in chars if c.line == line], dtype=np.float64
        )
        if len(bottoms):
            # The baseline is where most characters end.  A few (like 一 or
            # the bottom of 心) sit lower, so we use a high percentile
            # rather than the mean.
            baselines[line] = float(np.percentile(bottoms, 80))

    heights_arr = np.array(heights, dtype=np.float64)
    x_height = float(np.percentile(heights_arr, 70))

    ink = 0
    area = 0
    for c in chars[:200]:
        arr = np.array(c.crop(img, pad=0).convert("L"))
        ink += int((arr < 160).sum())
        area += arr.size
    density = ink / area if area else 0.0

    return WritingMetrics(
        baselines=baselines,
        x_height=x_height,
        width=float(np.median(widths)),
        density=density,
        centre_x=float(np.median(centres)),
    )


def render_debug(
    img: Image.Image,
    result: ExtractionResult,
    output: str | None = None,
) -> Image.Image:
    """Draw the detected characters, so the user can check the result."""
    out = img.convert("RGB").copy()
    draw = ImageDraw.Draw(out)

    for line in result.lines:
        for c in line.chars:
            draw.rectangle([c.x0, c.y0, c.x1, c.y1], outline=(255, 0, 0), width=2)
            if c.char:
                draw.text((c.x0, max(0, c.y0 - 20)), c.char, fill=(0, 120, 255))

    if output:
        out.save(output)
    return out
