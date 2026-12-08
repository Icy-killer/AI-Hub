"""Handwriting-style punctuation.

The fonts in this project — like most Chinese typefaces — draw the
period (。) as a small **hollow ring**: a circle with a hole in the
middle.  It looks like a printed dot, not like the mark a pen leaves.

A person writing does not make a ring.  They press the pen down, and
lift it again, which leaves a solid dot — often slightly elongated,
often with a little tail where the pen dragged.

This module redraws the punctuation that ought to be a blob of ink, so
that it belongs to the handwriting around it.

The other problem is that punctuation does not move with the rest of
the writing.  The characters lean, swell and taper, but a geometric
period stays perfectly round and perfectly upright.  Here the mark is
drawn from the *same* measurements as the surrounding text, so it
carries the same weight.
"""

from __future__ import annotations

import random

import numpy as np

#: The punctuation that should be a blob of ink rather than a shape.
#: These are the marks a writer makes with a quick press of the pen.
DOT_PUNCTUATION = "。．."

#: The punctuation that should be a short, tapered stroke.
STROKE_PUNCTUATION = "、"

#: The comma: a small hook, tapering away to the lower left.
HOOK_PUNCTUATION = "，,、"

#: The marks that are a short vertical or diagonal dash.
DASH_PUNCTUATION = "；;：:丨"

#: The exclamation and question marks: a body plus a dot.
EXCLAMATION = "！!？?"


def is_dot_punct(ch: str) -> bool:
    """True for the punctuation that should be a blob of ink."""
    return ch in DOT_PUNCTUATION


def classify(ch: str) -> str:
    """What kind of mark this punctuation should be."""
    if ch in DOT_PUNCTUATION:
        return "dot"
    if ch in HOOK_PUNCTUATION:
        return "hook"
    if ch in DASH_PUNCTUATION:
        return "dash"
    if ch in EXCLAMATION:
        return "exclaim"
    if ch in STROKE_PUNCTUATION:
        return "slash"
    return ""


#: The punctuation whose *dots* need to be filled in.
#: The exclamation and the question mark are a body with a dot under it,
#: and the colon and the semicolon are two dots.
DOTTED_PUNCTUATION = "！？!?；;：:…"


def is_dotted_punct(ch: str) -> bool:
    """True for the punctuation whose dots need filling in."""
    return ch in DOTTED_PUNCTUATION


def needs_redraw(ch: str) -> bool:
    """True for the punctuation that should be drawn as ink."""
    return bool(classify(ch)) or ch in DOTTED_PUNCTUATION


def fix_dotted_punctuation(
    mask: np.ndarray,
    ch: str,
    weight: float,
    rnd: random.Random,
) -> np.ndarray:
    """Fill in the hollow dots of ！？；： and friends.

    These marks are made of two or three pieces: a body, and one or two
    small dots.  The dots are drawn as hollow rings, so they need the
    same treatment as the period.
    """
    from scipy import ndimage

    labels, n = ndimage.label(mask, structure=np.ones((3, 3), dtype=bool))
    if n == 0:
        return mask

    out = mask.copy()
    for i in range(1, n + 1):
        comp = labels == i
        ys, xs = np.nonzero(comp)
        h = ys.max() - ys.min() + 1
        w = xs.max() - xs.min() + 1

        # A dot is a small, roughly square blob.
        if not (3 <= h <= 20 and 3 <= w <= 20):
            continue
        if max(h, w) > min(h, w) * 3.5:
            continue

        # Already solid: leave it.
        if _is_solid(comp):
            continue

        solid = dot_mask(comp, weight, rnd)
        if solid is not None:
            out |= solid

    return out


def _stroke_weight(
    mask: np.ndarray,
    reference: float | None,
) -> float:
    """The width of a stroke, measured from the writing itself.

    A period should be about as fat as the pen's stroke, not a hairline
    and not a blob.  We measure the strokes of the surrounding writing
    and use that.
    """
    from scipy import ndimage

    labels, n = ndimage.label(mask, structure=np.ones((3, 3), dtype=bool))
    if n == 0:
        return reference or 3.0

    widths: list[float] = []
    for i in range(1, n + 1):
        ys, xs = np.nonzero(labels == i)
        if len(xs) < 4:
            continue
        # The thickness of the component: the smaller of its two sides.
        h = ys.max() - ys.min() + 1
        w = xs.max() - xs.min() + 1
        widths.append(float(min(h, w)))

    if widths:
        return float(np.median(widths))
    return reference or 3.0


def dot_mask(
    mask: np.ndarray,
    weight: float,
    rnd: random.Random,
) -> np.ndarray | None:
    """Turn a hollow period into a solid blob of ink.

    The blob is centred on the ring, a little wider than the pen's
    stroke, and it is never perfectly round: a real dot is slightly
    lopsided.
    """
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None

    cx = (xs.min() + xs.max()) / 2.0
    cy = (ys.min() + ys.max()) / 2.0
    radius = max(1.0, (xs.max() - xs.min() + 1) / 2.0)

    # The dot is as fat as the pen's stroke, but never thinner than the
    # ring's own outer edge.
    r = max(radius * 0.92, weight * 0.55)

    h, w = mask.shape
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float64)

    # A real dot is never a circle.  It is pressed a little harder on
    # one side, and the pen leaves a mark that is squashed in one
    # direction and lumpy at the edge.
    squash = rnd.uniform(0.72, 1.18)
    tilt = rnd.uniform(-0.5, 0.5)
    dx = xx - cx
    dy = (yy - cy) / squash

    # Rotate a little, then measure the distance.
    rx = dx * np.cos(tilt) - dy * np.sin(tilt)
    ry = dx * np.sin(tilt) + dy * np.cos(tilt)

    # The edge of a real dot is uneven: it was made by a press, not a
    # compass.
    angle = np.arctan2(ry, rx)
    phase = rnd.uniform(0, 6.28)
    wobble = (
        1.0
        + 0.16 * np.sin(angle * 3.0 + phase)
        + 0.10 * np.sin(angle * 5.0 + phase * 1.7)
        + 0.06 * np.sin(angle * 2.0 + phase * 0.6)
    )
    dist = np.hypot(rx, ry) / np.maximum(wobble, 0.2)

    out = dist <= r
    # Keep a hint of the original mark at the edges, so the shape still
    # follows the font's design.
    out |= mask & (dist <= r * 1.25)
    return out


def hook_mask(
    mask: np.ndarray,
    weight: float,
    rnd: random.Random,
) -> np.ndarray | None:
    """Draw the comma as a small hook that tapers away.

    The comma is written as a short downstroke that thins as the pen
    lifts, often flicking to the left.
    """
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return None

    x0 = xs.min()
    x1 = xs.max()
    y0 = ys.min()
    y1 = ys.max()
    h = y1 - y0 + 1
    w = x1 - x0 + 1

    # The stroke goes down and to the left.
    lean = rnd.uniform(-0.55, -0.15)

    out = np.zeros_like(mask)
    steps = max(8, int(h * 2.4))
    for i in range(steps):
        t = i / (steps - 1)
        # The head is round and fat, the tail thins to nothing.
        cx = x0 + w * 0.55 + (x1 - x0) * 0.15 - lean * h * t
        cy = y0 + h * 0.25 + (y1 - y0) * 0.6 * t
        r = max(0.6, weight * 0.5 * (1.0 - 0.78 * t))
        yy, xx = np.mgrid[0:mask.shape[0], 0:mask.shape[1]]
        out |= ((xx - cx) ** 2 + (yy - cy) ** 2) <= r * r
    return out


def dash_mask(
    mask: np.ndarray,
    weight: float,
    rnd: random.Random,
) -> np.ndarray | None:
    """Redraw the colon and semicolon as hand-drawn dots.

    A colon is **two separate dots**, one above the other - not a bar.
    The font draws them as hollow rings, so they need the same treatment
    as the period: filled in as blobs of ink.

    Each dot is found by splitting the glyph's ink into its connected
    components and redrawing each one on its own.
    """
    from scipy import ndimage

    labels, n = ndimage.label(mask, structure=np.ones((3, 3), dtype=bool))
    if n == 0:
        return None

    out = np.zeros_like(mask)
    yy, xx = np.mgrid[0:mask.shape[0], :mask.shape[1]]

    for i in range(1, n + 1):
        comp = labels == i
        ys, xs = np.nonzero(comp)
        if len(xs) == 0:
            continue
        h = ys.max() - ys.min() + 1
        w = xs.max() - xs.min() + 1

        # A dot is a small, roughly square blob.  Anything else (the
        # comma's tail of the semicolon, say) is left alone.
        if not (3 <= h <= 24 and 3 <= w <= 24):
            continue
        if max(h, w) > min(h, w) * 3.0:
            continue

        cx = (xs.min() + xs.max()) / 2.0
        cy = (ys.min() + ys.max()) / 2.0

        # The dot is as fat as the pen's stroke, and slightly lopsided -
        # a real dot is never a perfect circle.
        r = max(1.0, max(h, w) / 2.0 * 0.92, weight * 0.55)
        squash = rnd.uniform(0.80, 1.15)
        tilt = rnd.uniform(-0.5, 0.5)

        dx = xx - cx
        dy = (yy - cy) / squash
        rx = dx * np.cos(tilt) - dy * np.sin(tilt)
        ry = dx * np.sin(tilt) + dy * np.cos(tilt)
        dist = np.hypot(rx, ry)

        out |= dist <= r
        # Keep a hint of the original mark at the edges.
        out |= comp & (dist <= r * 1.3)

    return out if out.any() else None


def fix_punctuation(
    mask: np.ndarray,
    ch: str,
    weight: float | None = None,
    rnd: random.Random | None = None,
) -> np.ndarray:
    """Redraw one punctuation mark so it belongs to the handwriting.

    ``mask`` is the glyph's ink.  The returned mask is the mark to use
    instead.  When nothing needs changing the original comes back
    untouched.
    """
    kind = classify(ch)
    if not kind:
        return mask

    rnd = rnd or random.Random(0)
    stroke_w = weight if weight is not None else _stroke_weight(mask, None)

    if kind == "dot":
        # Only a hollow ring needs fixing; a solid dot is already right.
        if _is_solid(mask):
            return mask
        new = dot_mask(mask, stroke_w, rnd)
        return new if new is not None else mask

    if kind == "hook":
        new = hook_mask(mask, stroke_w, rnd)
        return new if new is not None else mask

    if kind == "dash":
        new = dash_mask(mask, stroke_w, rnd)
        return new if new is not None else mask

    if ch in DOTTED_PUNCTUATION:
        return fix_dotted_punctuation(mask, ch, stroke_w, rnd)

    return mask


def _is_solid(mask: np.ndarray) -> bool:
    """True when the mark is a filled blob rather than a ring.

    We fill the holes and see whether anything was added.
    """
    from scipy import ndimage

    filled = ndimage.binary_fill_holes(mask)
    return int(filled.sum()) <= int(mask.sum()) * 1.12


def solid_dot_mask(
    mask: np.ndarray,
    weight: float,
    rnd: random.Random,
) -> np.ndarray:
    """A solid blob, whatever the font's own mark looked like."""
    new = dot_mask(mask, weight, rnd)
    return new if new is not None else mask
