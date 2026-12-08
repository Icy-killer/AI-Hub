"""Line guides: let the handwriting follow the ruled lines of a notebook.

When you photograph a lined exercise book, the lines are rarely perfectly
straight or perfectly horizontal.  A real hand writes along those lines, so
the text must follow them — otherwise the writing floats above the rules and
the page looks fake.

The user marks the guides (either by clicking along them, or by letting us
detect them), and we then:

1. build a smooth spline through the marked points,
2. for each text line, find the guide it belongs to,
3. place every character on that guide, rotated to follow its slope.

This is the feature that makes a photo of a real exercise book look real.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageDraw


@dataclass
class LineGuide:
    """One ruled line: a set of user-marked points, smoothed into a curve."""

    points: list[tuple[float, float]] = field(default_factory=list)
    #: Smoothed polyline, sampled left to right.
    curve: list[tuple[float, float]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.points and not self.curve:
            self.build()

    # -- geometry ---------------------------------------------------------

    def build(self, samples: int = 64) -> list[tuple[float, float]]:
        """Smooth the marked points into a curve.

        We fit a low-order polynomial in the x direction, which is enough for
        the gentle curvature of a ruled line and cannot oscillate wildly the
        way a high-order spline does when the user marks few points.
        """
        pts = sorted(self.points, key=lambda p: p[0])
        if len(pts) < 2:
            self.curve = list(pts)
            return self.curve

        xs = np.array([p[0] for p in pts], dtype=np.float64)
        ys = np.array([p[1] for p in pts], dtype=np.float64)

        deg = min(3, len(pts) - 1)
        try:
            coeffs = np.polyfit(xs, ys, deg)
        except Exception:
            coeffs = np.polyfit(xs, ys, 0)

        x0, x1 = xs.min(), xs.max()
        for i in range(samples + 1):
            x = x0 + (x1 - x0) * i / samples
            y = float(np.polyval(coeffs, x))
            self.curve.append((x, y))
        return self.curve

    def y_at(self, x: float) -> float:
        """Height of the curve at position ``x``."""
        if not self.curve:
            return 0.0
        if len(self.curve) == 1:
            return self.curve[0][1]
        xs = [p[0] for p in self.curve]
        ys = [p[1] for p in self.curve]
        return float(np.interp(x, xs, ys))

    def slope_at(self, x: float) -> float:
        """Slope (dy/dx) of the curve at position ``x``."""
        if len(self.curve) < 2:
            return 0.0
        d = 2.0
        x0 = max(self.curve[0][0], x - d)
        x1 = min(self.curve[-1][0], x + d)
        if x1 - x0 < 1e-6:
            return 0.0
        return (self.y_at(x1) - self.y_at(x0)) / (x1 - x0)

    def angle_at(self, x: float) -> float:
        """Tangent angle in radians."""
        return math.atan(self.slope_at(x))


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

def detect_ruled_lines(
    image: Image.Image,
    axis: str = "horizontal",
    min_contrast: float = 0.12,
    max_lines: int = 40,
) -> list[LineGuide]:
    """Find the ruled lines of a photographed sheet.

    We look for rows (or columns) whose colour deviates from the page's
    background in a consistent direction — a printed rule is a long, thin,
    slightly tinted band.
    """
    import numpy as np

    gray = np.array(image.convert("L")).astype(np.float32)
    h, w = gray.shape

    # The background is the most common brightness.
    background = float(np.median(gray))

    if axis == "horizontal":
        # For each row, how much of the row differs from the background?
        diff = np.abs(gray - background)
        score = (diff > (background * min_contrast)).sum(axis=1) / w
        extent = h
    else:
        diff = np.abs(gray - background)
        score = (diff > (background * min_contrast)).sum(axis=0) / h
        extent = w

    # A rule covers most of the page's width.
    threshold = 0.55
    candidates = [i for i, v in enumerate(score) if v >= threshold]
    if not candidates:
        return []

    # Group consecutive candidates into bands.
    bands: list[tuple[int, int]] = []
    start = candidates[0]
    prev = candidates[0]
    for c in candidates[1:]:
        if c - prev <= 2:
            prev = c
            continue
        bands.append((start, prev))
        start = c
        prev = c
    bands.append((start, prev))

    guides: list[LineGuide] = []
    for lo, hi in bands:
        if len(guides) >= max_lines:
            break
        centre = (lo + hi) / 2
        if axis == "horizontal":
            pts = [
                (0.0, float(centre)),
                (extent * 0.25, float(centre)),
                (extent * 0.5, float(centre)),
                (extent * 0.75, float(centre)),
                (float(extent), float(centre)),
            ]
        else:
            pts = [
                (float(centre), 0.0),
                (float(centre), extent * 0.25),
                (float(centre), extent * 0.5),
                (float(centre), extent * 0.75),
                (float(centre), float(extent)),
            ]
        guides.append(LineGuide(points=pts))

    return guides


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------

@dataclass
class GuidedPlacement:
    """A character placed on a guide."""

    char: str
    x: float
    y: float
    angle: float
    size: int
    font_path: str
    index: int = 0


def layout_on_guides(
    text: str,
    guides: list[LineGuide],
    font_path: str,
    size: int,
    advance: float,
    line_spacing: float = 0.0,
    start_index: int = 0,
) -> list[list[GuidedPlacement]]:
    """Lay the text out along the guides.

    Each guide takes as many characters as fit; the remaining text goes to
    the next guide.
    """
    lines: list[list[GuidedPlacement]] = []
    if not guides:
        return lines

    chars = list(text.replace("\n", ""))
    index = 0

    for gi, guide in enumerate(guides):
        line: list[GuidedPlacement] = []
        x = guide.curve[0][0] if guide.curve else 0.0
        x_end = guide.curve[-1][0] if guide.curve else 0.0

        while index < len(chars):
            if x > x_end:
                break
            ch = chars[index]
            if ch == "\n":
                index += 1
                break
            y = guide.y_at(x)
            angle = guide.angle_at(x)
            line.append(
                GuidedPlacement(
                    char=ch,
                    x=x,
                    y=y,
                    angle=angle,
                    size=size,
                    font_path=font_path,
                    index=start_index + index,
                )
            )
            index += 1
            x += advance

        if line:
            lines.append(line)
        if index >= len(chars):
            break

    return lines


def draw_guides(
    image: Image.Image,
    guides: list[LineGuide],
    color: tuple[int, int, int] = (255, 0, 0),
    width: int = 1,
) -> Image.Image:
    """Overlay the detected guides, so the user can check them."""
    out = image.convert("RGB").copy()
    draw = ImageDraw.Draw(out)
    for g in guides:
        if len(g.curve) >= 2:
            draw.line(g.curve, fill=color, width=width)
    return out
