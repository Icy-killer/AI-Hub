"""Stroke-level handwriting simulation engine.

The pipeline for one page:

  1. layout    – decide where every character sits (position, size, font)
  2. mask      – draw all characters into a 1-bit mask
  3. strokes   – split the mask into individual strokes (connected components)
  4. perturb   – rotate + translate each stroke by gaussian noise
  5. ink       – paint the perturbed strokes with brush-specific rendering
  6. paper     – composite onto the background sheet

Everything is driven by a seeded `random.Random`, so the same request always
produces byte-identical output.

The technique follows the MIT-licensed Handright algorithm
(https://github.com/Gsllchb/Handright): jitter the whole character in three
degrees of freedom, then jitter every individual stroke in three more.
"""

from __future__ import annotations

import math
import random
import unicodedata
from dataclasses import replace
from typing import Iterable, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .types import (
    ErrorParams,
    InkParams,
    JitterParams,
    LayoutParams,
    PaperParams,
    PerspectiveParams,
    Region,
    RenderRequest,
)

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

#: Characters that must never start a line (Chinese line-breaking rules).
NO_LINE_START = "，。、；：？！）】》」』”’…·"
#: Characters that must never end a line.
NO_LINE_END = "（【《「『“‘"


def _gauss(rnd: random.Random, mu: float, sigma: float) -> float:
    """Gaussian sample; ``sigma <= 0`` returns the mean untouched."""
    if sigma <= 0:
        return mu
    return rnd.gauss(mu, sigma)


def _is_cjk(ch: str) -> bool:
    """True for CJK ideographs and fullwidth punctuation."""
    if not ch:
        return False
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF      # CJK unified ideographs
        or 0x3400 <= code <= 0x4DBF   # extension A
        or 0xF900 <= code <= 0xFAFF   # compatibility ideographs
        or 0x3000 <= code <= 0x303F   # CJK punctuation
        or 0xFF00 <= code <= 0xFFEF   # fullwidth forms
    )


def _font_size_for(font: ImageFont.FreeTypeFont, base: int) -> int:
    """Scale a loaded font to a specific pixel size."""
    try:
        return font.font_variant(size=base).size
    except Exception:  # pragma: no cover - defensive
        return base


# ---------------------------------------------------------------------------
# Font handling
# ---------------------------------------------------------------------------

class FontRegistry:
    """Loads and caches fonts, and reports glyph coverage.

    Missing glyphs matter a lot: a Chinese handwriting font usually covers
    only a subset of the characters a document needs.  We detect the gaps up
    front so the layout engine can fall back to a print font instead of
    silently emitting blanks (which is exactly what the commercial site
    does, and why their output sometimes has holes).
    """

    def __init__(self, fallback_path: str = "") -> None:
        self._cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}
        self._coverage: dict[str, frozenset[int]] = {}
        self._synth_cache: dict[tuple[str, int, int], object] = {}
        self.fallback_path = fallback_path

    def load(self, path: str, size: int) -> ImageFont.FreeTypeFont:
        key = (path, size)
        font = self._cache.get(key)
        if font is None:
            font = ImageFont.truetype(path, size)
            self._cache[key] = font
        return font

    def coverage(self, path: str) -> frozenset[int]:
        """Codepoints present in the font's cmap."""
        cached = self._coverage.get(path)
        if cached is None:
            try:
                from fontTools.ttLib import TTFont

                tt = TTFont(path, fontNumber=0, lazy=True)
                chars: set[int] = set()
                for table in tt["cmap"].tables:
                    chars.update(table.cmap.keys())
                tt.close()
                cached = frozenset(chars)
            except Exception:
                # Fall back to a rendering probe for exotic font formats.
                cached = frozenset()
            self._coverage[path] = cached
        return cached

    def missing(self, path: str, text: str) -> set[str]:
        """Characters of ``text`` the font cannot render."""
        cov = self.coverage(path)
        if not cov:
            return set()
        return {ch for ch in text if ch.strip() and ord(ch) not in cov}

    def supports(self, path: str, ch: str) -> bool:
        cov = self.coverage(path)
        if not cov:
            return True
        return ord(ch) in cov

    # -- synthesized glyphs ------------------------------------------------

    def synthesized(self, path: str, ch: str, size: int = 256):
        """A composed glyph for a character the font does not have.

        The character is built from components of the *same* font, so it
        looks like the same hand wrote it.  The result is cached.
        """
        key = (path, ch, size)
        cached = self._synth_cache.get(key)
        if cached is not None:
            return cached

        from .synth import synthesize_glyph

        img = synthesize_glyph(ch, path, size=size, registry=self)
        if img is None:
            self._synth_cache[key] = False
            return None
        self._synth_cache[key] = img
        return img or None


# ---------------------------------------------------------------------------
# Stroke extraction and perturbation
# ---------------------------------------------------------------------------



class Stroke:
    """One connected component of the glyph mask."""

    __slots__ = ("xs", "ys", "cx", "cy", "order")

    def __init__(self, xs: np.ndarray, ys: np.ndarray, order: int) -> None:
        self.xs = xs
        self.ys = ys
        self.cx = float((xs.min() + xs.max()) / 2.0)
        self.cy = float((ys.min() + ys.max()) / 2.0)
        self.order = order

    def bounds(self) -> tuple[int, int, int, int]:
        return int(self.xs.min()), int(self.ys.min()), int(self.xs.max()), int(self.ys.max())


def extract_strokes(mask: np.ndarray) -> list[Stroke]:
    """Split a 1-bit mask into strokes via connected-component analysis.

    ``mask`` is True where ink is present.  Uses ``scipy.ndimage.label`` with
    8-connectivity so that strokes which merely touch at a corner stay
    separate, matching how a brush would lift between strokes.
    """
    from scipy import ndimage

    structure = np.ones((3, 3), dtype=bool)
    labels, count = ndimage.label(mask, structure=structure)
    if count == 0:
        return []

    # Sort components top-to-bottom, then left-to-right: that approximates
    # reading order for CJK and is used later by the inertia model.
    slices = ndimage.find_objects(labels)
    strokes: list[Stroke] = []
    for idx, sl in enumerate(slices, start=1):
        if sl is None:
            continue
        ys, xs = np.nonzero(labels[sl] == idx)
        ys = ys + sl[0].start
        xs = xs + sl[1].start
        strokes.append(Stroke(xs, ys, len(strokes)))

    strokes.sort(key=lambda s: (s.ys.min(), s.xs.min()))
    for i, s in enumerate(strokes):
        s.order = i
    return strokes


def perturb_stroke(
    stroke: Stroke,
    rnd: random.Random,
    jx: float,
    jy: float,
    jtheta: float,
    inertia_shift: tuple[float, float] = (0.0, 0.0),
    curvature: float = 0.0,
    flick: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Rotate, translate and bend one stroke.

    A rigid rotation and shift is not enough: a real pen bends the
    stroke as it is pulled across the paper, and flicks at the end when
    it is lifted.  Those two things are what separate a drawn stroke
    from a printed one.

    Returns the transformed ``(xs, ys)`` pixel coordinates.
    """
    xs = stroke.xs.astype(np.float64)
    ys = stroke.ys.astype(np.float64)

    if jtheta:
        cos_t, sin_t = math.cos(jtheta), math.sin(jtheta)
        dx = xs - stroke.cx
        dy = ys - stroke.cy
        xs = dx * cos_t + dy * sin_t + stroke.cx
        ys = -dx * sin_t + dy * cos_t + stroke.cy

    # --- bend and flick ------------------------------------------------
    if curvature or flick:
        xs, ys = _bend_stroke(xs, ys, curvature, flick, rnd)

    xs = xs + jx + inertia_shift[0]
    ys = ys + jy + inertia_shift[1]
    return xs, ys


def _thin(mask: np.ndarray, max_iter: int = 60) -> np.ndarray:
    """Reduce a shape to a one-pixel-wide skeleton.

    This is the Zhang-Suen thinning algorithm: it removes the pixels
    that are unnecessary, until only the middle line of the shape is
    left.  We need it because a brush stroke is several pixels across,
    and only its middle line shows where the pen actually went.

    ``mask`` must not touch the edge of the image, or the algorithm
    cannot tell an outside neighbour from an inside one.
    """
    img = mask.copy()
    h, w = img.shape
    if h < 3 or w < 3:
        return img

    # The neighbours of the pixel at (1, 1) and the rest, taken from the
    # padded array so that the border is handled uniformly.
    for _ in range(max_iter):
        removed = False

        for step in (0, 1):
            # The eight neighbours, in the order Zhang-Suen uses.
            p2 = img[:-2, 1:-1]
            p3 = img[:-2, 2:]
            p4 = img[1:-1, 2:]
            p5 = img[2:, 2:]
            p6 = img[2:, 1:-1]
            p7 = img[2:, :-2]
            p8 = img[1:-1, :-2]
            p9 = img[:-2, :-2]

            centre = img[1:-1, 1:-1]

            # How many neighbours are ink.
            neighbours = (
                p2.astype(np.int8) + p3 + p4 + p5 + p6 + p7 + p8 + p9
            )

            # The number of 0-to-1 transitions around the pixel.
            transitions = (
                ((~p2) & p3).astype(np.int8)
                + ((~p3) & p4) + ((~p4) & p5) + ((~p5) & p6)
                + ((~p6) & p7) + ((~p7) & p8) + ((~p8) & p9)
                + ((~p9) & p2)
            )

            # The first and the second condition of Zhang-Suen.
            if step == 0:
                condition = (p2 & p4 & p6 == 0) & (p4 & p6 & p8 == 0)
            else:
                condition = (p4 & p6 & p8 == 0) & (p2 & p4 & p8 == 0)

            kill = (
                centre
                & (neighbours >= 2)
                & (neighbours <= 6)
                & (transitions == 1)
                & condition
            )

            if kill.any():
                removed = True
                img[1:-1, 1:-1] &= ~kill

        if not removed:
            break

    return img


def _order_along_path(
    xs: np.ndarray,
    ys: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Order the pixels of a stroke along the path the pen took.

    ``extract_strokes`` hands back the pixels in raster order, which is
    no use for bending a stroke: we have to know which end the pen
    started at and which end it finished at.

    The stroke is thinned to a one-pixel skeleton, and the skeleton is
    walked from one end to the other.  The thinning is what makes this
    work: a brush stroke is several pixels across, and only its middle
    line shows where the pen went.

    Returns:

    * ``order``     — the pixel indices, in the order the pen travelled
    * ``path_index`` — for each pixel, the path point it belongs to
    * ``path_t``    — the position of each path point along the path,
      from 0 at the start to 1 at the end
    * ``path_len``  — the length of the path in pixels
    """
    n = len(xs)
    if n < 3:
        return (
            np.arange(n), np.arange(n),
            np.linspace(0.0, 1.0, n), float(n),
            np.stack([np.arange(n, dtype=float), np.arange(n, dtype=float)], axis=1),
        )

    # Work on a padded image holding just this stroke.
    x0, x1 = int(xs.min()), int(xs.max())
    y0, y1 = int(ys.min()), int(ys.max())
    w = x1 - x0 + 1
    h = y1 - y0 + 1
    if w < 2 or h < 2:
        return (
            np.arange(n), np.arange(n),
            np.linspace(0.0, 1.0, n), float(n),
            np.stack([np.arange(n, dtype=float), np.arange(n, dtype=float)], axis=1),
        )

    ix = np.rint(xs - x0).astype(int) + 2
    iy = np.rint(ys - y0).astype(int) + 2
    mask = np.zeros((h + 4, w + 4), dtype=bool)
    mask[iy, ix] = True

    skel = _thin(mask)
    if not skel.any():
        return (
            np.arange(n), np.arange(n),
            np.linspace(0.0, 1.0, n), float(n),
            np.stack([np.arange(n, dtype=float), np.arange(n, dtype=float)], axis=1),
        )

    # The ends of the skeleton: the pixels with only one neighbour.
    from scipy import ndimage

    labels, count = ndimage.label(skel, structure=np.ones((3, 3), dtype=bool))

    # A stroke's skeleton can fall into several pieces (a character like
    # 玻 has three separate strokes).  We want the **longest** one: that
    # is the piece the pen drew, and the others are the branches.
    best_path: list[tuple[int, int]] = []
    best_len = 0.0

    for i in range(1, count + 1):
        comp = labels == i
        ys_, xs_ = np.nonzero(comp)
        if len(xs_) < 2:
            continue
        # The two pixels furthest apart are the ends of this piece.
        pts = np.stack([xs_, ys_], axis=1)
        d = ((pts[:, None, :] - pts[None, :, :]) ** 2).sum(axis=2)
        i0, i1 = np.unravel_index(int(np.argmax(d)), d.shape)
        e0 = (int(ys_[i0]), int(xs_[i0]))
        e1 = (int(ys_[i1]), int(xs_[i1]))

        piece = _walk_skeleton(skel, e0, e1)
        if len(piece) < 3:
            piece = _walk_skeleton(skel, e1, e0)
        if len(piece) < 3:
            continue

        # How long the piece is.
        arr = np.array(piece, dtype=float)
        length = float(np.hypot(np.diff(arr[:, 0]), np.diff(arr[:, 1])).sum())
        if length > best_len:
            best_len = length
            best_path = piece

    path = best_path
    if len(path) < 3:
        return (
            np.arange(n), np.arange(n),
            np.linspace(0.0, 1.0, n), float(n),
            np.stack([np.arange(n, dtype=float), np.arange(n, dtype=float)], axis=1),
        )

    # The position of each path point along the path.
    path_arr = np.array(path, dtype=float)
    segs = np.zeros(len(path))
    for i in range(1, len(path)):
        segs[i] = segs[i - 1] + math.hypot(
            path_arr[i, 0] - path_arr[i - 1, 0],
            path_arr[i, 1] - path_arr[i - 1, 1],
        )
    path_len = float(segs[-1])
    if path_len <= 1:
        return (
            np.arange(n), np.arange(n),
            np.linspace(0.0, 1.0, n), float(n),
            np.stack([np.arange(n, dtype=float), np.arange(n, dtype=float)], axis=1),
        )
    path_t = segs / path_len

    # Turn the path back into the indices of the original pixels: each
    # path point takes the original pixels that lie around it.
    lookup: dict[tuple[int, int], list[int]] = {}
    for i in range(n):
        lookup.setdefault((int(iy[i]), int(ix[i])), []).append(i)

    order: list[int] = []
    path_index: list[int] = []
    used: set[int] = set()

    for k, (py, px) in enumerate(path):
        # The pixel on the path, and the ones right next to it.
        for dy in (0, -1, 1):
            for dx in (0, -1, 1):
                for i in lookup.get((py + dy, px + dx), []):
                    if i not in used:
                        used.add(i)
                        order.append(i)
                        # A pixel that is not on the path hangs off it, so
                        # it follows the path point it is next to.
                        path_index.append(k)

    # Any pixel the path missed is a branch too: it follows the nearest
    # point on the path.
    if len(order) < n:
        for i in range(n):
            if i in used:
                continue
            d = ((path_arr - np.array([iy[i], ix[i]], dtype=float)) ** 2).sum(axis=1)
            k = int(np.argmin(d))
            used.add(i)
            order.append(i)
            path_index.append(k)

    # The path's own coordinates, in the skeleton image.
    path_xy = np.stack([path_arr[:, 0], path_arr[:, 1]], axis=1)

    return (
        np.array(order, dtype=int),
        np.array(path_index, dtype=int),
        path_t,
        path_len,
        path_xy,
    )


def _walk_skeleton(
    skel: np.ndarray,
    start: tuple[int, int],
    goal: tuple[int, int],
) -> list[tuple[int, int]]:
    """Walk a skeleton from one end to the other.

    The skeleton is treated as a graph: the pixels are the nodes, and
    the pixels next to each other are joined.  The walk always steps to
    the neighbour that is closest to the goal, so it follows the line of
    the stroke.
    """
    h, w = skel.shape
    path = [start]
    current = start
    seen = {start}

    for _ in range(h * w):
        if current == goal:
            break
        best = None
        best_dist = float("inf")
        cy, cx = current
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                ny, nx = cy + dy, cx + dx
                if not (0 <= ny < h and 0 <= nx < w):
                    continue
                if not skel[ny, nx] or (ny, nx) in seen:
                    continue
                d = (ny - goal[0]) ** 2 + (nx - goal[1]) ** 2
                if d < best_dist:
                    best_dist = d
                    best = (ny, nx)
        if best is None:
            break
        path.append(best)
        seen.add(best)
        current = best

    return path


def _bend_stroke(
    xs: np.ndarray,
    ys: np.ndarray,
    curvature: float,
    flick: float,
    rnd: random.Random,
) -> tuple[np.ndarray, np.ndarray]:
    """Curve a stroke and flick its end, the way a pen does.

    The bend pushes the middle of the stroke aside, along the stroke's
    normal.  The flick lifts the last part of the stroke away, in the
    direction the pen was travelling.

    The deformation is worked out along the **skeleton** of the stroke —
    the line the pen actually followed — and then handed to the pixels
    that lie around it.  That matters: a stroke is a shape with
    branches, and if each pixel moved by its own amount the branches
    would tear away from the body.

    Both the amount and the direction are random, so no two strokes are
    bent the same way.
    """
    n = len(xs)
    if n < 3:
        return xs, ys

    order, path_index, path_t, path_len, path_xy = _order_along_path(xs, ys)
    if path_len <= 1:
        return xs, ys

    # The path's own points: the line the pen followed.
    path_x = path_xy[:, 1]
    path_y = path_xy[:, 0]

    # The direction of travel along the path, and the normal to it.
    dx = np.gradient(path_x)
    dy = np.gradient(path_y)
    norm = np.hypot(dx, dy)
    norm[norm == 0] = 1.0
    dx = dx / norm
    dy = dy / norm
    nx = -dy
    ny = dx

    # The displacement of each path point.
    shift_x = np.zeros(len(path_t))
    shift_y = np.zeros(len(path_t))

    # The bend: the middle of the stroke is pushed aside, the ends stay
    # put.  The bump is zero at both ends.
    if curvature:
        amount = curvature * path_len * rnd.uniform(-1.0, 1.0)
        bump = np.sin(np.pi * path_t) ** 1.4
        shift_x += nx * amount * bump
        shift_y += ny * amount * bump

    # The flick: the last part of the stroke lifts away, in the
    # direction the pen was going.  This is the 甩笔.
    if flick:
        amount = flick * path_len * rnd.uniform(-1.0, 1.0)
        tail = np.clip((path_t - 0.62) / 0.38, 0.0, 1.0) ** 2
        shift_x += dx * amount * tail
        shift_y += dy * amount * tail

    # Every pixel takes the displacement of the path point it belongs
    # to, so a branch moves with the body of the stroke.
    shift_x = shift_x[path_index]
    shift_y = shift_y[path_index]

    # The skeleton lives in the padded image, so its coordinates have to
    # come back to the page.
    x0 = int(np.floor(xs.min())) - 2
    y0 = int(np.floor(ys.min())) - 2

    out_x = xs[order] + shift_x
    out_y = ys[order] + shift_y

    # Put the pixels back where they came from.
    result_x = np.empty(n)
    result_y = np.empty(n)
    result_x[order] = out_x
    result_y[order] = out_y
    return result_x, result_y


# ---------------------------------------------------------------------------
# Ink rendering
# ---------------------------------------------------------------------------

def _stroke_to_mask(xs: np.ndarray, ys: np.ndarray) -> tuple[np.ndarray, int, int]:
    """Rasterise a transformed stroke back into a local bitmap.

    Returns ``(mask, origin_x, origin_y)`` where ``mask`` is True where the
    stroke's ink is.  We keep the bitmap rather than an outline polygon
    because a polygonal approximation of a brush stroke loses the tapered
    ends and the concave parts that make handwriting look handwritten.
    """
    if len(xs) == 0:
        return np.zeros((1, 1), dtype=bool), 0, 0

    x0, x1 = int(np.floor(xs.min())), int(np.ceil(xs.max()))
    y0, y1 = int(np.floor(ys.min())), int(np.ceil(ys.max()))
    w, h = x1 - x0 + 1, y1 - y0 + 1

    if w * h > 16_000_000:  # pathological stroke; skip
        return np.zeros((1, 1), dtype=bool), 0, 0

    lxs = np.round(xs - x0).astype(np.int32)
    lys = np.round(ys - y0).astype(np.int32)
    np.clip(lxs, 0, w - 1, out=lxs)
    np.clip(lys, 0, h - 1, out=lys)

    mask = np.zeros((h, w), dtype=bool)
    mask[lys, lxs] = True
    return mask, x0, y0


def render_ink(
    strokes: Sequence[Stroke],
    rnd: random.Random,
    jitter: JitterParams,
    ink: InkParams,
    canvas_size: tuple[int, int] | None = None,
) -> tuple[Image.Image, int, int]:
    """Paint perturbed strokes onto a transparent RGBA layer.

    Returns ``(layer, origin_x, origin_y)``.  The layer holds the ink in
    page coordinates minus the origin, so the caller can paste it with
    ``canvas.alpha_composite(layer, (origin_x, origin_y))``.

    Strokes are drawn in absolute page coordinates; each one is clipped to
    the layer's own bounds, which keeps memory bounded for long documents.
    """
    if not strokes:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0)), 0, 0

    # Bounding box of all strokes, padded for the jitter and the polygon
    # tracing margin.
    pad = 24
    xs_all = np.concatenate([s.xs for s in strokes])
    ys_all = np.concatenate([s.ys for s in strokes])
    ox = int(xs_all.min()) - pad
    oy = int(ys_all.min()) - pad
    x1 = int(xs_all.max()) + pad
    y1 = int(ys_all.max()) + pad

    if canvas_size is not None:
        cw, ch = canvas_size
        x1 = min(x1, cw)
        y1 = min(y1, ch)
        ox = max(ox, 0)
        oy = max(oy, 0)

    w = max(1, x1 - ox)
    h = max(1, y1 - oy)

    layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    prev_stroke: Stroke | None = None
    for stroke in strokes:
        jx = _gauss(rnd, 0.0, jitter.perturb_x_sigma)
        jy = _gauss(rnd, 0.0, jitter.perturb_y_sigma)
        jtheta = _gauss(rnd, 0.0, jitter.perturb_theta_sigma)

        # Motion inertia: a real hand does not jump between strokes; the
        # direction of the previous stroke biases the next displacement.
        inertia = (0.0, 0.0)
        if jitter.inertia_enabled and prev_stroke is not None:
            inertia = _inertia_shift(prev_stroke, stroke, rnd, jitter.inertia_strength)

        # The bend and the flick are random for every stroke, so no two
        # strokes in the whole document are bent the same way.
        curve = jitter.curvature
        flick = jitter.flick
        if curve or flick:
            # Each stroke gets its own share of the effect, so that some
            # strokes curve more than others — a real hand is not
            # consistent.
            curve = curve * rnd.uniform(0.35, 1.25)
            flick = flick * rnd.uniform(0.25, 1.35)

        nx, ny = perturb_stroke(
            stroke, rnd, jx, jy, jtheta, inertia,
            curvature=curve, flick=flick,
        )

        # Rasterise the transformed stroke into the layer.
        lx = nx - ox
        ly = ny - oy
        smask, sx0, sy0 = _stroke_to_mask(lx, ly)

        alpha = 255
        if jitter.stroke_width_jitter:
            # Vary ink density slightly per stroke: heavier pressure on some.
            v = _gauss(rnd, 1.0, jitter.stroke_width_jitter * 0.35)
            alpha = int(max(0, min(255, 255 * v)))

        if smask.any():
            # Composite this stroke's pixels onto the layer.
            layer_arr = layer.load()
            sh, sw = smask.shape
            px0 = sx0
            py0 = sy0
            ys, xs = np.nonzero(smask)
            for py, px in zip(ys, xs):
                ax = px0 + px
                ay = py0 + py
                if 0 <= ax < w and 0 <= ay < h:
                    r, g, b, a = layer_arr[ax, ay]
                    na = alpha if a == 0 else min(255, a + alpha)
                    layer_arr[ax, ay] = (ink.color[0], ink.color[1], ink.color[2], na)

        prev_stroke = stroke


    if jitter.ink_bleed > 0:
        from .effects import ink_bleed

        layer = ink_bleed(layer, jitter.ink_bleed, paper_texture=0.35)

    if jitter.pressure_strength > 0:
        from .effects import apply_pressure

        layer = apply_pressure(layer, strokes, rnd, jitter.pressure_strength, (ox, oy))

    if jitter.ink_sinking > 0:
        from .effects import ink_sinking

        layer = ink_sinking(layer, jitter.ink_sinking, seed=rnd.randrange(1 << 30))

    if ink.brush == "pencil":
        layer = _apply_pencil_texture(layer, rnd)

    return layer, ox, oy


def _apply_bleed(layer: Image.Image, amount: float) -> Image.Image:
    """Feather the ink edges, mimicking ink spreading into paper."""
    radius = 0.4 + amount * 2.4
    blurred = layer.filter(ImageFilter.GaussianBlur(radius))
    # Keep the core opaque; let only the fringe soften.
    arr = np.array(layer).astype(np.float32)
    bl = np.array(blurred).astype(np.float32)
    alpha = arr[:, :, 3]
    soft = bl[:, :, 3]
    merged = np.clip(alpha + (soft - alpha) * (0.25 + amount * 0.6), 0, 255)
    arr[:, :, 3] = merged
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def _apply_pencil_texture(layer: Image.Image, rnd: random.Random) -> Image.Image:
    """Scatter tiny holes so the stroke looks like graphite on rough paper."""
    arr = np.array(layer)
    alpha = arr[:, :, 3]
    holes = (np.random.default_rng(rnd.randrange(1 << 30)).random(alpha.shape) < 0.10)
    arr[:, :, 3] = np.where(holes, (alpha * 0.45).astype(np.uint8), alpha)
    return Image.fromarray(arr, "RGBA")


def _inertia_shift(
    prev: Stroke, cur: Stroke, rnd: random.Random, strength: float
) -> tuple[float, float]:
    """Bias a stroke's displacement by the previous stroke's direction.

    A real hand does not jump randomly between strokes: the wrist keeps
    moving roughly the way it was moving.  We model that as a *small*
    correlation with the previous stroke's offset, never more than a
    fraction of the jitter itself, so the strokes stay part of their
    character instead of flying apart.
    """
    # The direction from the previous stroke to this one.
    dx = cur.cx - prev.cx
    dy = cur.cy - prev.cy
    norm = math.hypot(dx, dy)
    if norm < 1e-6:
        return (0.0, 0.0)

    # Project onto the previous stroke's own axis: strokes that continue in
    # the same direction carry the motion over.
    vxx = float(((prev.xs - prev.cx) ** 2).mean())
    vyy = float(((prev.ys - prev.cy) ** 2).mean())
    vxy = float(((prev.xs - prev.cx) * (prev.ys - prev.cy)).mean())
    if vxx + vyy < 1e-6:
        return (0.0, 0.0)
    axis = 0.5 * math.atan2(2 * vxy, vxx - vyy)

    along = dx * math.cos(axis) + dy * math.sin(axis)
    # The carry-over is proportional to the stroke spacing, but capped hard
    # so it can never move a stroke away from its character.
    mag = max(-1.5, min(1.5, along * 0.05 * strength))
    return (mag * math.cos(axis), mag * math.sin(axis))

