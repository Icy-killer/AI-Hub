#!/usr/bin/env python3
"""Batch-convert text files or a .docx into handwritten pages.

Runs entirely locally, without starting the web service.

    # one text file
    .venv/bin/python tools/batch.py notes.txt --out output/

    # a Word document
    .venv/bin/python tools/batch.py essay.docx --out output/ --paper A4-grid-red

    # a folder of text files
    .venv/bin/python tools/batch.py texts/ --out output/ --seed 42
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.core import FontRegistry  # noqa: E402
from engine.page import PageRenderer  # noqa: E402
from engine.types import (  # noqa: E402
    ErrorParams,
    InkParams,
    JitterParams,
    LayoutParams,
    PaperParams,
    RenderRequest,
)

FONT_DIR = ROOT / "assets" / "fonts"
PAPER_DIR = ROOT / "assets" / "papers"

#: Sheet sizes in millimetres.
SHEETS = {"A4": (210, 297), "A3": (297, 420), "B5": (176, 250)}


def default_font() -> str:
    for name in ("Xiaolai-Regular.ttf", "Yozai-Regular.ttf"):
        p = FONT_DIR / name
        if p.exists():
            return str(p)
    fonts = sorted(FONT_DIR.glob("*.ttf"))
    return str(fonts[0]) if fonts else ""


def print_font() -> str:
    for p in (
        Path("/System/Library/Fonts/STHeiti Medium.ttc"),
        Path("/Library/Fonts/Arial Unicode.ttf"),
    ):
        if p.exists():
            return str(p)
    return ""


def read_input(path: Path) -> str:
    """Read the text to convert."""
    if path.suffix.lower() == ".docx":
        from engine.docx import parse_docx

        return parse_docx(path).text
    return path.read_text(encoding="utf-8", errors="replace")


def build_request(args: argparse.Namespace) -> RenderRequest:
    sheet = SHEETS.get(args.sheet.upper(), SHEETS["A4"])
    w_mm, h_mm = sheet
    if args.landscape:
        w_mm, h_mm = h_mm, w_mm
    dpi = args.dpi
    width = int(round(w_mm / 25.4 * dpi))
    height = int(round(h_mm / 25.4 * dpi))

    paper_path = ""
    if args.paper and args.paper.lower() != "none":
        candidates = sorted(PAPER_DIR.glob(f"*{args.paper}*.png"))
        if not candidates:
            candidates = sorted(PAPER_DIR.glob("*.png"))
        if candidates:
            paper_path = str(candidates[0])

    # The slider values are the same 0..100 scale the web UI uses.
    pos = args.position / 100
    stroke = args.stroke / 100

    return RenderRequest(
        text="",
        seed=args.seed,
        font_path=args.font or default_font(),
        font_mix_paths=[args.mix_font] if args.mix_font else [],
        font_mix_rate=args.mix_rate / 100,
        layout=LayoutParams(
            width=width,
            height=height,
            dpi=dpi,
            font_size=args.font_size,
            line_spacing=args.line_spacing or int(args.font_size * 1.55),
            word_spacing=args.word_spacing,
            margin_top=args.margin,
            margin_bottom=args.margin,
            margin_left=args.margin,
            margin_right=args.margin,
            align=args.align,
        ),
        jitter=JitterParams(
            line_spacing_sigma=pos * 6,
            word_spacing_sigma=pos * 5,
            font_size_sigma=args.size_jitter / 100 * 0.12,
            perturb_x_sigma=stroke * 6,
            perturb_y_sigma=stroke * 6,
            perturb_theta_sigma=stroke * 0.05,
            stroke_width_jitter=args.width_jitter / 100 * 0.6,
            ink_bleed=args.bleed / 100,
            pressure_strength=args.pressure / 100,
            baseline_drift=args.drift,
            ink_sinking=args.sinking / 100,
            inertia_enabled=args.inertia > 0,
            inertia_strength=args.inertia / 100,
        ),
        errors=ErrorParams(
            miswrite_rate=args.miswrite / 100,
            strike_style=args.strike_style,
            rewrite_mode="above",
        ),
        paper=PaperParams(background_path=paper_path),
        ink=InkParams(color=(25, 30, 45), brush=args.brush),
    )


def paginate(req: RenderRequest) -> list[str]:
    """Split the text into pages that fit the sheet."""
    import random

    from engine.layout import LayoutEngine

    registry = FontRegistry(fallback_path=print_font())
    eng = LayoutEngine(
        registry=registry,
        layout=req.layout,
        jitter=req.jitter,
        font_path=req.font_path,
    )
    lines = eng._break_lines(req.text)
    per_page = max(
        1,
        (req.layout.height - req.layout.margin_top - req.layout.margin_bottom)
        // max(1, req.layout.line_spacing),
    )
    pages = []
    for i in range(0, len(lines), per_page):
        pages.append("\n".join("".join(c) for c in lines[i:i + per_page]))
    return pages or [""]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", help="text file, .docx, or a folder of text files")

    ap.add_argument("--out", default="output", help="output directory")
    ap.add_argument("--font", help="path to the handwriting font")
    ap.add_argument("--mix-font", help="a second font to mix in")
    ap.add_argument("--mix-rate", type=float, default=0, help="0..100")
    ap.add_argument("--sheet", default="A4", help="A4 | A3 | B5")
    ap.add_argument("--landscape", action="store_true")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--paper", default="", help="paper name, e.g. grid-red, or 'none'")

    ap.add_argument("--font-size", type=int, default=96)
    ap.add_argument("--line-spacing", type=int, default=0, help="0 = auto")
    ap.add_argument("--word-spacing", type=int, default=4)
    ap.add_argument("--margin", type=int, default=320)
    ap.add_argument("--align", default="left", choices=["left", "center", "right"])

    ap.add_argument("--position", type=float, default=10, help="0..100")
    ap.add_argument("--stroke", type=float, default=5, help="0..100")
    ap.add_argument("--size-jitter", type=float, default=3, help="0..100")
    ap.add_argument("--width-jitter", type=float, default=20, help="0..100")
    ap.add_argument("--bleed", type=float, default=20, help="0..100")
    ap.add_argument("--pressure", type=float, default=40, help="0..100")
    ap.add_argument("--drift", type=float, default=4, help="px")
    ap.add_argument("--sinking", type=float, default=30, help="0..100")
    ap.add_argument("--inertia", type=float, default=20, help="0..100")
    ap.add_argument("--miswrite", type=float, default=0, help="0..100")
    ap.add_argument("--strike-style", default="single",
                    choices=["single", "double", "slash", "cross"])
    ap.add_argument("--brush", default="pen",
                    choices=["pen", "marker", "pencil", "gel"])
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--pdf", action="store_true", help="also write a PDF")

    args = ap.parse_args()

    src = Path(args.input)
    if not src.exists():
        print(f"error: {src} does not exist", file=sys.stderr)
        return 1

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    files = []
    if src.is_dir():
        files = sorted(
            p for p in src.iterdir()
            if p.suffix.lower() in (".txt", ".md", ".docx")
        )
    else:
        files = [src]

    if not files:
        print("no input files found", file=sys.stderr)
        return 1

    registry = FontRegistry(fallback_path=print_font())
    seed_base = args.seed if args.seed is not None else int(time.time()) % 10_000_000

    for f in files:
        text = read_input(f)
        req = build_request(args)
        req.text = text
        renderer = PageRenderer(registry, req)

        pages = paginate(req)
        written = []
        for i, chunk in enumerate(pages):
            img = renderer.render(chunk, seed=seed_base, page_index=i)
            name = f"{f.stem}-{i + 1}.png"
            path = out_dir / name
            img.save(path, optimize=True)
            written.append(path)
            print(f"  {path}")

        if args.pdf and written:
            try:
                import img2pdf

                pdf_path = out_dir / f"{f.stem}.pdf"
                data = img2pdf.convert(
                    [p.read_bytes() for p in written],
                    layout_fun=img2pdf.get_layout_fun(
                        (img2pdf.in_to_pt(req.layout.width),
                         img2pdf.in_to_pt(req.layout.height))
                    ),
                )
                pdf_path.write_bytes(data)
                print(f"  {pdf_path}")
            except Exception as exc:  # noqa: BLE001
                print(f"  (PDF skipped: {exc})", file=sys.stderr)

    print(f"\n✓ {len(files)} 个文件已转换到 {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
