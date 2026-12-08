#!/usr/bin/env python3
"""Generate the built-in paper backgrounds.

Covers the sheet types the commercial service offers: red/black grid paper
(红格子稿纸 / 黑格子稿纸), single red rule paper (单红线信稿纸), and plain A4 /
B5 / A3 sheets at print resolution.

Everything is drawn from scratch so the output is resolution-independent:
we render at the requested DPI and downscale, which gives clean anti-aliased
lines that survive a 600 dpi print.
"""

from __future__ import annotations

import argparse
import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

# --------------------------------------------------------------------------
# Sheet sizes in millimetres (portrait / landscape)
# --------------------------------------------------------------------------

SHEETS = {
    "A4": (210.0, 297.0),
    "A3": (297.0, 420.0),
    "B5": (176.0, 250.0),
    "A5": (148.0, 210.0),
    "letter": (215.9, 279.4),
}

MM_PER_INCH = 25.4


def px_for_dpi(mm: float, dpi: int) -> int:
    return int(round(mm / MM_PER_INCH * dpi))


def sheet_size(name: str, dpi: int, landscape: bool = False) -> tuple[int, int]:
    w_mm, h_mm = SHEETS[name]
    if landscape:
        w_mm, h_mm = h_mm, w_mm
    return px_for_dpi(w_mm, dpi), px_for_dpi(h_mm, dpi)


# --------------------------------------------------------------------------
# Paper surfaces
# --------------------------------------------------------------------------

def _paper_base(size: tuple[int, int], tint: tuple[int, int, int] = (255, 254, 250)) -> Image.Image:
    """A slightly warm paper tone with a very faint grain."""
    w, h = size
    img = Image.new("RGB", size, tint)
    return img


def _add_grain(img: Image.Image, amount: float = 3.0, seed: int = 7) -> Image.Image:
    """Add very subtle paper grain so flat white does not look digital."""
    import numpy as np

    rng = np.random.default_rng(seed)
    arr = np.array(img).astype(np.int16)
    noise = rng.normal(0, amount, arr.shape[:2])
    arr[:, :, 0] = np.clip(arr[:, :, 0] + noise, 0, 255)
    arr[:, :, 1] = np.clip(arr[:, :, 1] + noise, 0, 255)
    arr[:, :, 2] = np.clip(arr[:, :, 2] + noise, 0, 255)
    return Image.fromarray(arr.astype(np.uint8), "RGB")


def _draw_lines(
    draw: ImageDraw.ImageDraw,
    size: tuple[int, int],
    spacing: int,
    color: tuple[int, int, int],
    width: int,
    horizontal: bool = True,
    margin: int = 0,
) -> None:
    w, h = size
    if horizontal:
        y = margin
        while y < h:
            draw.line([(0, y), (w, y)], fill=color, width=width)
            y += spacing
    else:
        x = margin
        while x < w:
            draw.line([(x, 0), (x, h)], fill=color, width=width)
            x += spacing


# --------------------------------------------------------------------------
# Grid paper
# --------------------------------------------------------------------------

def make_grid_paper(
    size: tuple[int, int],
    cell_mm: float = 5.0,
    dpi: int = 300,
    line_color: tuple[int, int, int] = (196, 132, 132),
    major_every: int = 1,
    border: bool = True,
) -> Image.Image:
    """Chinese 红格子稿纸: a square grid with a red frame."""
    w, h = size
    img = _paper_base(size)
    draw = ImageDraw.Draw(img)

    cell = px_for_dpi(cell_mm, dpi)
    lw = max(1, int(round(dpi / 300)))

    # Minor grid
    x = 0
    while x <= w:
        draw.line([(x, 0), (x, h)], fill=line_color, width=lw)
        x += cell
    y = 0
    while y <= h:
        draw.line([(0, y), (w, y)], fill=line_color, width=lw)
        y += cell

    # Major grid every N cells, slightly darker
    major = tuple(min(255, c + 30) for c in line_color)
    x = 0
    i = 0
    while x <= w:
        if i % major_every == 0:
            draw.line([(x, 0), (x, h)], fill=major, width=lw)
        x += cell * major_every
        i += 1
    y = 0
    i = 0
    while y <= h:
        if i % major_every == 0:
            draw.line([(0, y), (w, y)], fill=major, width=lw)
        y += cell * major_every
        i += 1

    if border:
        bw = max(2, int(round(dpi / 150)))
        draw.rectangle([bw // 2, bw // 2, w - bw // 2 - 1, h - bw // 2 - 1],
                       outline=line_color, width=bw)

    return _add_grain(img)


# --------------------------------------------------------------------------
# Ruled paper
# --------------------------------------------------------------------------

def make_ruled_paper(
    size: tuple[int, int],
    spacing_mm: float = 8.0,
    dpi: int = 300,
    line_color: tuple[int, int, int] = (196, 132, 132),
    margin_top_mm: float = 25.0,
    margin_left_mm: float = 25.0,
    border: bool = True,
) -> Image.Image:
    """单红线信稿纸: horizontal red rules with a red frame."""
    w, h = size
    img = _paper_base(size)
    draw = ImageDraw.Draw(img)

    spacing = px_for_dpi(spacing_mm, dpi)
    lw = max(1, int(round(dpi / 300)))
    top = px_for_dpi(margin_top_mm, dpi)

    y = top
    while y < h:
        draw.line([(0, y), (w, y)], fill=line_color, width=lw)
        y += spacing

    if border:
        bw = max(2, int(round(dpi / 150)))
        left = px_for_dpi(margin_left_mm, dpi)
        draw.rectangle([left, bw // 2, w - bw // 2 - 1, h - bw // 2 - 1],
                       outline=line_color, width=bw)

    return _add_grain(img)


# --------------------------------------------------------------------------
# "Photographed" paper
# --------------------------------------------------------------------------

def make_photo_paper(
    size: tuple[int, int],
    dpi: int = 300,
    seed: int = 11,
    warm: float = 1.0,
) -> Image.Image:
    """Simulate a photo of a sheet of paper on a desk.

    Not a flat scan: we add an uneven lighting gradient, a slight barrel
    vignette and a soft shadow along one edge, which is what makes a
    rendered page read as "a photo of handwriting" rather than "a scan".
    """
    import numpy as np

    w, h = size
    rng = np.random.default_rng(seed)

    img = _paper_base(size, (252, 249, 241))
    arr = np.array(img).astype(np.float32)

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    nx = xx / max(w - 1, 1)
    ny = yy / max(h - 1, 1)

    # Uneven lighting: a soft off-centre bright spot plus a linear falloff.
    lx, ly = 0.32 + rng.random() * 0.3, 0.22 + rng.random() * 0.25
    d2 = (nx - lx) ** 2 + (ny - ly) ** 2
    light = 1.0 + 0.10 * warm * np.exp(-d2 / 0.28)
    light *= 1.0 - 0.12 * warm * (0.5 * nx + 0.5 * ny)
    arr *= light[:, :, None]

    # Vignette
    vig = 1.0 - 0.10 * warm * ((nx - 0.5) ** 2 + (ny - 0.5) ** 2) * 4
    arr *= np.clip(vig, 0.0, 1.0)[:, :, None]

    # Edge shadow (paper slightly raised off the desk)
    edge = np.minimum.reduce([nx, 1 - nx, ny, 1 - ny])
    shadow = np.clip((0.06 - edge) / 0.06, 0, 1) ** 2
    arr *= (1 - 0.18 * warm * shadow)[:, :, None]

    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")

    # A faint blur sells the "out of focus desk" look.
    img = img.filter(ImageFilter.GaussianBlur(dpi / 900))
    return _add_grain(img, amount=4.0, seed=seed + 1)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="Generate paper backgrounds")
    ap.add_argument("--out", default="assets/papers")
    ap.add_argument("--dpi", type=int, default=300)
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    jobs: list[tuple[str, str, callable]] = []

    for sheet in ("A4", "A3", "B5"):
        for landscape in (False, True):
            size = sheet_size(sheet, args.dpi, landscape)
            suffix = "-landscape" if landscape else ""
            jobs.append(
                (f"{sheet}{suffix}-plain", "png",
                 lambda s=size: _add_grain(_paper_base(s)))
            )
            jobs.append(
                (f"{sheet}{suffix}-grid-red", "png",
                 lambda s=size: make_grid_paper(s, dpi=args.dpi))
            )
            jobs.append(
                (f"{sheet}{suffix}-grid-black", "png",
                 lambda s=size: make_grid_paper(
                     s, dpi=args.dpi, line_color=(120, 120, 120))
                 )
            )
            jobs.append(
                (f"{sheet}{suffix}-ruled-red", "png",
                 lambda s=size: make_ruled_paper(s, dpi=args.dpi))
            )
            jobs.append(
                (f"{sheet}{suffix}-photo", "png",
                 lambda s=size: make_photo_paper(s, dpi=args.dpi))
            )

    # Grid paper in the classic 400-characters-per-page layout.
    a4 = sheet_size("A4", args.dpi)
    jobs.append(
        ("A4-grid-400char", "png",
         lambda: make_grid_paper(a4, cell_mm=5.0, dpi=args.dpi, major_every=1))
    )

    for name, ext, fn in jobs:
        path = out / f"{name}.{ext}"
        img = fn()
        img.save(path, optimize=True)
        print(f"  {path.name}  {img.size[0]}x{img.size[1]}")

    print(f"done -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
