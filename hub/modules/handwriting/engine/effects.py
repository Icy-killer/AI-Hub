"""Advanced handwriting realism.

These go beyond the basic stroke jitter:

* **Stroke-order inertia** — a real hand does not jump between strokes; the
  direction of the previous stroke biases where the next one lands.
* **Pen-pressure simulation** — the ink density and the stroke width vary
  along a stroke, the way a real pen loads and unloads.
* **Ink bleed** — the ink spreads into the paper fibres at the edges.
* **Paper interaction** — the ink sinks unevenly into textured paper.
* **Baseline drift** — a line of writing is never perfectly level; it sags
  and rises slightly across the page.
* **Character-form variation** — the same character written twice in a row
  is not identical: the proportions shift a little.
"""

from __future__ import annotations

import math
import random
from typing import Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .core import Stroke


# ---------------------------------------------------------------------------
# Baseline drift
# ---------------------------------------------------------------------------

def baseline_drift(x: float, x0: float, width: float, rnd: random.Random,
                   amount: float) -> float:
    """Vertical offset of the writing line at position ``x``.

    A hand drifts: the line sags in the middle and lifts at the ends.  We
    model it as a slow sine plus a little noise, scaled by ``amount``.
    """
    if amount <= 0 or width <= 0:
        return 0.0
    t = (x - x0) / width
    phase = rnd.random() * math.tau
    wave = math.sin(t * math.pi * 1.15 + phase)
    noise = rnd.gauss(0.0, 0.35)
    return (wave + noise) * amount


# ---------------------------------------------------------------------------
# Pen pressure
# ---------------------------------------------------------------------------

def pressure_profile(stroke: Stroke, rnd: random.Random) -> np.ndarray:
    """A per-pixel ink density along a stroke.

    A pen starts light, presses harder in the middle and lifts at the end.
    We model the pressure along the stroke's *order* (its position along the
    connected component), which we approximate by the projection onto the
    stroke's principal axis.
    """
    n = len(stroke.xs)
    if n == 0:
        return np.zeros(0, dtype=np.float32)

    xs = stroke.xs.astype(np.float64)
    ys = stroke.ys.astype(np.float64)

    # Principal axis of the stroke.
    cx, cy = xs.mean(), ys.mean()
    vxx = float(((xs - cx) ** 2).mean())
    vyy = float(((ys - cy) ** 2).mean())
    vxy = float(((xs - cx) * (ys - cy)).mean())
    angle = 0.5 * math.atan2(2 * vxy, vxx - vyy)
    proj = (xs - cx) * math.cos(angle) + (ys - cy) * math.sin(angle)

    lo, hi = proj.min(), proj.max()
    if hi - lo < 1e-6:
        t = np.full(n, 0.5)
    else:
        t = (proj - lo) / (hi - lo)

    # Light -> heavy -> light along the stroke.
    shape = np.sin(t * math.pi) ** 0.45
    shape = 0.55 + 0.45 * shape

    # Per-stroke random offset so not every stroke presses the same.
    shape = shape * rnd.uniform(0.88, 1.12)
    return np.clip(shape, 0.25, 1.0).astype(np.float32)


def apply_pressure(
    layer: Image.Image,
    strokes: Sequence[Stroke],
    rnd: random.Random,
    strength: float = 0.5,
    origin: tuple[int, int] = (0, 0),
) -> Image.Image:
    """Vary the ink density per stroke according to the pressure profile.

    ``origin`` is the offset of the layer relative to page coordinates: the
    strokes carry page coordinates, the layer does not.
    """
    if strength <= 0:
        return layer

    arr = np.array(layer).astype(np.float32)
    alpha = arr[:, :, 3]
    ox, oy = origin

    for stroke in strokes:
        if len(stroke.xs) == 0:
            continue
        x0 = int(stroke.xs.min()) - ox
        x1 = int(stroke.xs.max()) - ox
        y0 = int(stroke.ys.min()) - oy
        y1 = int(stroke.ys.max()) - oy
        # Clamp to the layer: the jitter can push a stroke past the ink
        # layer's bounds, and a negative index would wrap around.
        x0 = max(0, x0)
        y0 = max(0, y0)
        x1 = min(alpha.shape[1] - 1, x1)
        y1 = min(alpha.shape[0] - 1, y1)
        if x1 < x0 or y1 < y0:
            continue

        # The pressure profile runs along the stroke's principal axis, so we
        # project every pixel of the stroke's bounding box onto that axis.
        xs = stroke.xs.astype(np.float64) - ox
        ys = stroke.ys.astype(np.float64) - oy
        cx, cy = xs.mean(), ys.mean()
        vxx = float(((xs - cx) ** 2).mean())
        vyy = float(((ys - cy) ** 2).mean())
        vxy = float(((xs - cx) * (ys - cy)).mean())
        angle = 0.5 * math.atan2(2 * vxy, vxx - vyy)
        cos_a, sin_a = math.cos(angle), math.sin(angle)

        gx, gy = np.meshgrid(
            np.arange(x0, min(x1 + 1, alpha.shape[1])),
            np.arange(y0, min(y1 + 1, alpha.shape[0])),
            indexing="xy",
        )
        proj = (gx - cx) * cos_a + (gy - cy) * sin_a
        lo, hi = proj.min(), proj.max()
        if hi - lo < 1e-6:
            continue
        t = (proj - lo) / (hi - lo)
        # Light -> heavy -> light along the stroke.
        shape = np.sin(t * math.pi) ** 0.45
        factor = 1.0 - strength + strength * (0.55 + 0.45 * shape)

        # The mesh covers exactly the clamped bounding box, so the slice
        # boundaries are x0/y0 plus the mesh dimensions.
        region = alpha[y0:y0 + gy.shape[0], x0:x0 + gx.shape[1]]
        arr[y0:y0 + gy.shape[0], x0:x0 + gx.shape[1], 3] = np.clip(
            region * factor, 0, 255
        )



    return Image.fromarray(arr.astype(np.uint8), "RGBA")


# ---------------------------------------------------------------------------
# Ink bleed into the paper
# ---------------------------------------------------------------------------

def ink_bleed(layer: Image.Image, amount: float, paper_texture: float = 0.0) -> Image.Image:
    """Let the ink spread into the paper.

    A short blur spreads the alpha outwards; the paper texture then breaks
    the spread up so it looks absorbed rather than blurred.  The core of the
    stroke keeps its full density, so the writing stays readable.
    """
    if amount <= 0:
        return layer

    radius = 0.35 + amount * 2.2
    blurred = layer.filter(ImageFilter.GaussianBlur(radius))

    arr = np.array(layer).astype(np.float32)
    bl = np.array(blurred).astype(np.float32)

    core = arr[:, :, 3]
    fringe = bl[:, :, 3]

    if paper_texture > 0:
        rng = np.random.default_rng(int(amount * 1000) + 7)
        noise = rng.random(core.shape)
        # Break the bleed up where the paper is rough.
        factor = 1.0 - paper_texture * 0.6 * noise
        fringe = fringe * factor

    # Only the *fringe* spreads: the core keeps its full density, otherwise
    # the whole stroke turns grey and the writing stops being readable.
    merged = np.clip(core + np.clip(fringe - core, 0, None) * (0.2 + amount * 0.5), 0, 255)

    arr[:, :, 3] = merged
    return Image.fromarray(arr.astype(np.uint8), "RGBA")


def ink_sinking(layer: Image.Image, amount: float, seed: int = 3) -> Image.Image:
    """Make the ink look absorbed into the paper rather than sitting on top.

    Small random light spots appear in the stroke, as if the paper fibre
    pulled ink away from the surface.  The effect is deliberately subtle:
    the ink must stay readable, so only a fraction of the stroke is
    affected and the spots never remove more than a third of the density.
    """
    if amount <= 0:
        return layer
    arr = np.array(layer)
    alpha = arr[:, :, 3]
    rng = np.random.default_rng(seed)
    spots = rng.random(alpha.shape) < (0.015 * amount)
    arr[:, :, 3] = np.where(spots, (alpha * 0.72).astype(np.uint8), alpha)
    return Image.fromarray(arr, "RGBA")



# ---------------------------------------------------------------------------
# Character form variation
# ---------------------------------------------------------------------------

def form_variation(
    size: int, rnd: random.Random, strength: float = 0.04
) -> tuple[float, float]:
    """Random scale and aspect distortion for one character.

    Writing the same character twice never produces identical shapes: the
    width, height and aspect all shift a little.  We return a horizontal and
    vertical scale factor.
    """
    if strength <= 0:
        return 1.0, 1.0
    sx = 1.0 + rnd.gauss(0.0, strength)
    sy = 1.0 + rnd.gauss(0.0, strength)
    return max(0.8, sx), max(0.8, sy)


# ---------------------------------------------------------------------------
# Brush shapes
# ---------------------------------------------------------------------------

def brush_mask(
    size: tuple[int, int], brush: str, rnd: random.Random
) -> Image.Image:
    """A grayscale brush profile used to modulate the ink.

    * ``pen``    - even width, sharp edges
    * ``marker`` - wide, slightly uneven
    * ``pencil`` - grainy, with hard edges
    * ``gel``    - soft edges, consistent width
    """
    w, h = size
    if brush == "pen":
        return Image.new("L", size, 255)
    if brush == "marker":
        # A vertical gradient makes the stroke fade towards the end.
        grad = np.linspace(255, 190, h).astype(np.uint8)
        img = Image.fromarray(np.tile(grad, (w, 1)).T, "L")
        return img
    if brush == "pencil":
        rng = np.random.default_rng(rnd.randrange(1 << 30))
        arr = (rng.random((h, w)) * 60 + 195).astype(np.uint8)
        return Image.fromarray(arr, "L")
    # gel
    return Image.new("L", size, 255).filter(ImageFilter.GaussianBlur(0.8))

