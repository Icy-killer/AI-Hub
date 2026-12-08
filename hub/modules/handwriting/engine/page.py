"""Page compositor: assembles a finished page image.

Pulls together layout, stroke perturbation, mistake simulation, paper
backgrounds and perspective calibration.
"""

from __future__ import annotations

import math
from dataclasses import replace
import random
from typing import Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .core import FontRegistry, Stroke, extract_strokes, render_ink
from .effects import form_variation
from .punctuation import fix_punctuation, needs_redraw
from .layout import CharPlacement, LayoutEngine, Line
from .types import (
    ErrorParams,
    InkParams,
    JitterParams,
    LayoutParams,
    PaperParams,
    PerspectiveParams,
    RenderRequest,
)


# ---------------------------------------------------------------------------
# Mistake simulation
# ---------------------------------------------------------------------------

#: Visually similar characters that a person would plausibly confuse.
SIMILAR_CHARS = {
    "日": "曰", "己": "已", "巳": "已", "土": "士", "未": "末", "戌": "戍",
    "人": "入", "大": "太", "刀": "力", "干": "千", "王": "玉", "白": "自",
    "目": "且", "住": "往", "问": "间", "候": "侯", "决": "诀", "折": "拆",
    "以": "己", "天": "夭", "牛": "午", "正": "止", "作": "昨", "他": "地",
    "在": "左", "是": "足", "很": "狠", "说": "话", "请": "清", "精": "清",
    "教": "较", "被": "披", "题": "提", "做": "作", "现": "见", "象": "像",
    "第": "弟", "签": "筒", "理": "埋", "睛": "晴", "睛": "精", "睛": "晴",
    "事": "争", "另": "另", "只": "只", "贝": "见", "辛": "幸", "早": "草",
    "晚": "晩", "曲": "典", "田": "由", "由": "甲", "甲": "申", "史": "更",
    "各": "备", "备": "奋", "复": "夏", "夏": "复", "未": "来", "来": "米",
    "洒": "酒", "洒": "西", "洗": "先", "沉": "沈", "治": "冶", "冷": "令",
}


def pick_wrong_char(char: str, mode: str, custom: str, rnd: random.Random) -> str:
    """Choose a plausible mistake for ``char``."""
    if mode == "custom" and custom:
        pool = [c for c in custom if c.strip() and c != char]
        if pool:
            return rnd.choice(pool)
    if mode == "random":
        pool = [c for c in SIMILAR_CHARS.get(char, "") if c != char]
        if pool:
            return rnd.choice(pool)
        return chr(rnd.randint(0x4E00, 0x9FA5))
    # "similar": prefer a known confusable, else a neighbour codepoint.
    alt = SIMILAR_CHARS.get(char)
    if alt:
        return alt
    code = ord(char)
    for delta in (1, -1, 2, -2, 3):
        cand = chr(code + delta)
        if 0x4E00 <= ord(cand) <= 0x9FA5:
            return cand
    return char


# ---------------------------------------------------------------------------
# Strike-through rendering
# ---------------------------------------------------------------------------

def draw_strike(
    draw: ImageDraw.ImageDraw,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    style: str,
    color: tuple[int, int, int, int],
    width: int,
    jitter: float = 0.0,
    rnd: random.Random | None = None,
) -> None:
    """Draw a correction mark across a wrong character."""
    if style == "cross":
        draw.line([(x0, y0), (x1, y1)], fill=color, width=width)
        draw.line([(x0, y1), (x1, y0)], fill=color, width=width)
        return
    if style == "slash":
        draw.line([(x0, y1), (x1, y0)], fill=color, width=width)
        return
    if style == "double":
        for frac in (0.38, 0.62):
            draw.line(
                [
                    (x0, y0 + (y1 - y0) * frac),
                    (x1, y0 + (y1 - y0) * frac),
                ],
                fill=color,
                width=width,
            )
        return
    # single
    if jitter > 0 and rnd is not None:
        # A hand-drawn strike wobbles.
        steps = 8
        pts = []
        for i in range(steps + 1):
            t = i / steps
            px = x0 + (x1 - x0) * t
            py = y0 + (y1 - y0) * t + rnd.gauss(0, jitter)
            pts.append((px, py))
        draw.line(pts, fill=color, width=width)
    else:
        draw.line([(x0, y0), (x1, y1)], fill=color, width=width)


# ---------------------------------------------------------------------------
# Perspective helpers
# ---------------------------------------------------------------------------


def _apply_perspective(img: Image.Image, coeffs: np.ndarray,
                       out_size: tuple[int, int]) -> Image.Image:
    """Warp ``img`` with the given projective transform."""
    return img.transform(
        out_size,
        Image.PERSPECTIVE,
        coeffs,
        resample=Image.BICUBIC,
    )


def compute_perspective(canvas_size: tuple[int, int],
                        anchors: Sequence[tuple[float, float]]) -> np.ndarray:
    """Build the transform that maps a flat page onto four anchors."""
    w, h = canvas_size
    src = [(0.0, 0.0), (float(w), 0.0), (float(w), float(h)), (0.0, float(h))]
    if len(anchors) < 4:
        return np.array([1, 0, 0, 0, 1, 0, 0, 0], dtype=np.float64)
    return _solve_homography(src, list(anchors[:4]))


def _solve_homography(src: Sequence[tuple[float, float]],
                      dst: Sequence[tuple[float, float]]) -> np.ndarray:
    """Solve an 8-parameter homography with Gauss-Jordan elimination."""
    a = []
    b = []
    for (sx, sy), (dx, dy) in zip(src, dst):
        a.append([sx, sy, 1, 0, 0, 0, -sx * dx, -sy * dx])
        b.append(dx)
        a.append([0, 0, 0, sx, sy, 1, -sx * dy, -sy * dy])
        b.append(dy)

    n = 8
    m = [row[:] + [b[i]] for i, row in enumerate(a)]

    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-12:
            continue
        m[col], m[pivot] = m[pivot], m[col]
        pv = m[col][col]
        m[col] = [v / pv for v in m[col]]
        for r in range(n):
            if r == col:
                continue
            factor = m[r][col]
            if abs(factor) < 1e-15:
                continue
            m[r] = [vr - factor * vc for vr, vc in zip(m[r], m[col])]

    return np.array([m[i][n] for i in range(n)], dtype=np.float64)


# ---------------------------------------------------------------------------
# Paper backgrounds
# ---------------------------------------------------------------------------

def build_paper(
    paper: PaperParams, size: tuple[int, int], transparent: bool = False
) -> Image.Image:
    """Create the background sheet: image, flat colour, or ruled lines.

    With ``transparent`` the sheet is left empty (fully transparent), so the
    caller can composite the handwriting over another image.
    """
    w, h = size

    if transparent:
        # Only the ruled lines are drawn; the paper itself stays transparent.
        base = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    elif paper.background_path:
        img = Image.open(paper.background_path).convert("RGBA")
        if img.size != (w, h):
            img = img.resize((w, h), Image.LANCZOS)
        if paper.background_alpha < 1.0:
            alpha = img.getchannel("A").point(lambda v: int(v * paper.background_alpha))
            img.putalpha(alpha)
        return img
    else:
        base = Image.new("RGBA", (w, h), (*paper.background_color, 255))

    if paper.line_spacing > 0:
        draw = ImageDraw.Draw(base)
        y = paper.line_margin_top
        while y < h - paper.line_margin_bottom:
            draw.line(
                [(0, y), (w, y)],
                fill=(*paper.line_color, 255),
                width=max(1, paper.line_width),
            )
            y += paper.line_spacing
    if paper.vertical_line_spacing > 0:
        draw = ImageDraw.Draw(base)
        x = paper.vertical_margin_left
        while x < w - paper.vertical_margin_right:
            draw.line(
                [(x, 0), (x, h)],
                fill=(*paper.line_color, 255),
                width=max(1, paper.line_width),
            )
            x += paper.vertical_line_spacing
    return base


# ---------------------------------------------------------------------------
# The page renderer
# ---------------------------------------------------------------------------

class PageRenderer:
    """Renders one page of a document."""

    def __init__(self, registry: FontRegistry, request: RenderRequest) -> None:
        self.registry = registry
        self.request = request

    def render(
        self,
        text: str,
        seed: int,
        page_index: int = 0,
        layout: LayoutParams | None = None,
        jitter: JitterParams | None = None,
        errors: ErrorParams | None = None,
        paper: PaperParams | None = None,
        perspective: PerspectiveParams | None = None,
        ink: InkParams | None = None,
        font_path: str = "",
    ) -> Image.Image:
        req = self.request
        layout = layout or req.layout
        jitter = jitter or req.jitter
        errors = errors or req.errors
        paper = paper or req.paper
        perspective = perspective or req.perspective
        ink = ink or req.ink
        font_path = font_path or req.font_path

        rnd = random.Random(seed + page_index * 7919)

        size = (layout.width, layout.height)

        # ---- 1. layout ----------------------------------------------------
        engine = LayoutEngine(
            registry=self.registry,
            layout=layout,
            jitter=jitter,
            font_path=font_path,
            font_mix_paths=req.font_mix_paths,
            font_mix_rate=req.font_mix_rate,
            fallback_font_path=self.registry.fallback_path,
        )
        lines = engine.layout_text(text, rnd)

        # ---- 1b. line guides ----------------------------------------------
        # When the sheet has ruled lines, the writing must follow them.
        guides = getattr(perspective, "line_guides", None) or []
        if guides:
            lines = self._layout_on_guides(lines, guides, font_path, rnd)


        # ---- 2. mask ------------------------------------------------------
        mask = Image.new("1", size, 0)
        mdraw = ImageDraw.Draw(mask)

        # mistake bookkeeping
        wrong_chars: list[tuple[CharPlacement, str]] = []
        rewritten: list[tuple[float, float, str, int]] = []

        # The punctuation goes into a layer of its own, so that it can be
        # redrawn as ink rather than as the geometric shapes the fonts
        # use.  See engine/punctuation.py.
        punct_mask = Image.new("1", size, 0)
        pdraw = ImageDraw.Draw(punct_mask)
        punct_boxes: list[tuple[int, int, int, int, str]] = []

        for line in lines:
            for p in line.placements:
                if p.char.isspace():
                    continue
                font = self.registry.load(p.font_path, p.size)
                # Decide whether this character is written wrong.
                wrong = ""
                if errors.miswrite_rate > 0 and not _is_punct(p.char):
                    if rnd.random() < errors.miswrite_rate:
                        wrong = pick_wrong_char(
                            p.char,
                            errors.wrong_char_mode,
                            errors.custom_wrong_chars,
                            rnd,
                        )
                        wrong_chars.append((p, wrong))

                glyph = wrong or p.char

                # A character the font does not have can still be written in
                # the same hand: we compose it from parts of the font.
                if not self.registry.supports(p.font_path, glyph):
                    composed = self._compose_glyph(
                        p.font_path, glyph, p.size, p.x, p.y
                    )
                    if composed is not None:
                        mdraw.bitmap((int(p.x), int(p.y)), composed, fill=1)
                        continue
                    # No composition either: use the print fallback so the
                    # page never has a hole in it.
                    font = self.registry.load(
                        self.registry.fallback_path or p.font_path, p.size
                    )

                # The punctuation that a writer makes with a press of the
                # pen is drawn here, in its own layer.
                if needs_redraw(glyph):
                    box = self._draw_punct(pdraw, punct_mask, glyph, p, font)
                    if box is not None:
                        punct_boxes.append((*box, glyph))
                        continue

                # The same character written twice never looks quite the
                # same: its proportions shift a little each time.
                form = (1.0, 1.0)
                if jitter.form_variation > 0:
                    form = form_variation(
                        p.size, rnd, jitter.form_variation
                    )

                if p.angle:
                    # The character follows a ruled line: draw it rotated.
                    _draw_rotated(
                        mdraw, glyph, p.x, p.y, p.angle, font, form=form
                    )
                else:
                    if form == (1.0, 1.0):
                        mdraw.text((p.x, p.y), glyph, fill=1, font=font)
                    else:
                        _draw_scaled(mdraw, glyph, p.x, p.y, font, form)

        # Redraw the punctuation as ink, using the pen's own weight.
        if punct_boxes:
            self._fix_punctuation_layer(punct_mask, punct_boxes, rnd)
            mask.paste(punct_mask, (0, 0), punct_mask)

        # ---- 3/4/5. strokes + ink ----------------------------------------
        arr = np.array(mask, dtype=bool)
        strokes = extract_strokes(arr)
        ink_layer, ox, oy = render_ink(strokes, rnd, jitter, ink, size)

        canvas = build_paper(paper, size, transparent=req.transparent_background)
        if strokes:
            canvas.alpha_composite(ink_layer, (ox, oy))


        # ---- 6. mistakes: strike + rewrite --------------------------------
        if wrong_chars:
            canvas = self._draw_mistakes(
                canvas, wrong_chars, errors, jitter, ink, rnd, lines
            )

        # ---- 7. perspective ------------------------------------------------
        if perspective.enabled and len(perspective.anchors) >= 4:
            canvas = self._apply_perspective(canvas, perspective, size)

        return canvas.convert("RGB") if not req.transparent_background else canvas

    @staticmethod
    def _baseline_offset(font, glyph: str) -> float:
        """How far the punctuation sits from the font's own baseline.

        Some fonts put the period a few pixels below the line where the
        characters stand — it is a designer's choice, but on a piece of
        writing it looks wrong.  We measure the offset against a
        character that sits on the baseline, and correct it.
        """
        try:
            # A character that sits on the baseline.
            _, _, _, ref_bottom = font.getbbox("一")
            _, _, _, bottom = font.getbbox(glyph)
        except Exception:  # noqa: BLE001
            return 0.0
        # The mark has to move by however much it hangs below the line.
        # When it hangs below, ``bottom`` is larger, so the offset is
        # negative; the drawing code adds it, which lifts the mark up.
        return float(bottom - ref_bottom)

    def _punct_position_offset(self, p: CharPlacement, glyph: str) -> float:
        """How far the punctuation must move, so it lands where it belongs.

        Chinese punctuation has a fixed place in the character cell:

            ，。、；：   lower-left
            “”‘’       upper-right
            （）《》     upper-left

        Most fonts draw the period in the **vertical middle** of the em
        box, which is where a Western period belongs but not where a
        Chinese one does — it ends up floating beside the middle of the
        character.  We measure the font (see engine/punct_metrics.py) and
        compute the shift that puts the mark back in its corner.

        A font that already draws it correctly gets a shift of about
        zero, so this never fights the designer's intent.
        """
        if not _is_punct(glyph):
            return 0.0
        try:
            from .punct_metrics import PunctMetrics

            metrics = PunctMetrics.get(p.font_path)
            return metrics.offset_px(glyph, p.size)
        except Exception:  # noqa: BLE001 - never let this break a render
            return 0.0

    def _draw_punct(
        self,
        pdraw: ImageDraw.ImageDraw,
        punct_mask: Image.Image,
        glyph: str,
        p: CharPlacement,
        font,
    ) -> tuple[int, int, int, int] | None:
        """Draw one punctuation mark into the punctuation layer.

        The mark is drawn the same way a character is: with its baseline
        origin at the character's own origin, so it sits on the rule
        instead of floating above it.  When the character is tilted, the
        mark is tilted with it, about the same point.

        Returns the box it occupies in page coordinates, so the mark can
        be redrawn later.
        """
        try:
            left, top, right, bottom = font.getbbox(glyph)
            w = max(1, right - left)
            h = max(1, bottom - top)
        except Exception:  # noqa: BLE001
            size = font.size
            left, top, right, bottom = 0, 0, size, size
            w = h = size

        pad = int(math.hypot(w, h)) + 8

        tile = Image.new("1", (w + pad * 2, h + pad * 2), 0)
        td = ImageDraw.Draw(tile)
        # The baseline origin goes to (pad, pad), so the mark sits on the
        # same rule as the characters around it.  Some fonts put the
        # punctuation below the line, so it is moved up to match.
        shift = self._baseline_offset(font, glyph)
        # Then the mark is moved to where a Chinese punctuation mark
        # belongs: the period and the comma into the lower-left corner,
        # the quotes and the brackets up to the top.  The amount is
        # measured from the font itself, so a font that already draws its
        # period correctly is left alone.
        shift += self._punct_position_offset(p, glyph)
        td.text((pad - left, pad - top + shift), glyph, fill=1, font=font)

        if p.angle:
            # Tilt about the baseline origin, so the mark stays on the
            # line it belongs to.
            tile = tile.rotate(
                -math.degrees(p.angle),
                resample=Image.BICUBIC,
                center=(pad, pad),
            )

        ox = int(p.x - pad)
        oy = int(p.y - pad)
        pdraw.bitmap((ox, oy), tile, fill=1)

        # The box of the ink, in page coordinates.
        arr = np.array(tile, dtype=bool)
        ys, xs = np.nonzero(arr)
        if len(xs) == 0:
            return None
        return (
            ox + int(xs.min()),
            oy + int(ys.min()),
            ox + int(xs.max()) + 1,
            oy + int(ys.max()) + 1,
        )

    def _fix_punctuation_layer(
        self,
        punct_mask: Image.Image,
        boxes: list[tuple[int, int, int, int, str]],
        rnd,
    ) -> None:
        """Redraw the punctuation marks as ink.

        The pen's weight is measured from the handwriting around them, so
        the dots are as thick as the strokes they sit among.
        """
        arr = np.array(punct_mask, dtype=bool)
        if not arr.any():
            return

        # The pen's weight, measured from the marks themselves.
        from .punctuation import _stroke_weight

        weight = _stroke_weight(arr, None)

        for x0, y0, x1, y1, ch in boxes:
            sub = arr[y0:y1, x0:x1]
            if not sub.any():
                continue
            fixed = fix_punctuation(sub, ch, weight=weight, rnd=rnd)
            if fixed is not sub and fixed.shape == sub.shape:
                arr[y0:y1, x0:x1] = fixed

        punct_mask.paste(Image.fromarray(arr.astype(np.uint8) * 255, "L").convert("1"))

    def _compose_glyph(
        self,
        font_path: str,
        char: str,
        size: int,
        x: float,
        y: float,
    ) -> Image.Image | None:
        """Build a missing character from parts of the same handwriting font.

        Returns a small "L" image whose ink sits at the glyph's origin, ready
        to be stamped into the mask.
        """
        # The composition is rendered at a generous size and then scaled
        # down, which keeps the strokes clean.
        render_size = 256
        img = self.registry.synthesized(font_path, char, render_size)
        if img is None:
            return None

        # Scale the em box to the font size, so the composed character has
        # the same weight on the line as the ones the font provides.
        target = max(4, int(size))
        scaled = img.resize((target, target), Image.LANCZOS)

        bbox = scaled.getbbox()
        if bbox is None:
            return None
        ink_w = bbox[2] - bbox[0]
        ink_h = bbox[3] - bbox[1]

        # Keep the glyph's own proportions but match the height of a normal
        # glyph, so a composed character is not smaller than its neighbours.
        font = self.registry.load(font_path, size)
        try:
            _, _, _, ink_bottom = font.getbbox("国")
        except Exception:
            ink_bottom = font.getmetrics()[0]
        normal_h = max(1, ink_bottom - font.getbbox("国")[1])

        if ink_h < normal_h:
            scale = normal_h / ink_h
            new_w = max(1, int(ink_w * scale))
            scaled = scaled.resize((new_w, normal_h), Image.LANCZOS)
            bbox = scaled.getbbox()
            if bbox is None:
                return None
            ink_w = bbox[2] - bbox[0]
            ink_h = bbox[3] - bbox[1]

        out = Image.new("L", (ink_w, ink_h), 0)
        out.paste(scaled.crop(bbox), (0, 0))
        return out

    # -- line guides -------------------------------------------------------

    def _layout_on_guides(
        self,
        lines: list[Line],
        guides: list,
        font_path: str,
        rnd: random.Random,
    ) -> list[Line]:
        """Move the laid-out characters onto the ruled lines.

        The normal layout decides the reading order and the horizontal
        advances; the guides then override the vertical position and the
        rotation, so the writing follows the rules of the photographed
        sheet.

        A rule that cannot hold the whole line spills the rest onto the
        next rule, the way a writer continues on the following line.
        """
        from .guides import LineGuide

        # Convert the raw polylines from the request into guide objects.
        guide_objs: list[LineGuide] = []
        for raw in guides:
            if isinstance(raw, LineGuide):
                guide_objs.append(raw)
                continue
            pts = [(float(p[0]), float(p[1])) for p in raw]
            if len(pts) >= 2:
                guide_objs.append(LineGuide(points=pts))

        if not guide_objs:
            return lines

        # Flatten the characters in reading order.
        flat: list = []
        for line in lines:
            flat.extend(line.placements)
        if not flat:
            return lines

        lay = self.request.layout
        left = float(lay.margin_left)
        right = float(lay.width - lay.margin_right)

        out_lines: list[Line] = []
        gi = 0
        char_index = 0
        total = len(flat)

        while char_index < total and gi < len(guide_objs):
            guide = guide_objs[gi]
            if not guide.curve:
                gi += 1
                continue

            x = max(guide.curve[0][0], left)
            x_end = min(guide.curve[-1][0], right)

            placed: list = []
            while char_index < total:
                p = flat[char_index]
                if p.char == "\n":
                    char_index += 1
                    break
                if x > x_end:
                    # Closing punctuation may not start a line, so it is
                    # allowed to overflow the rule it would otherwise start.
                    if p.char in "，。、；：？！）】》」』”’…·":
                        pass
                    else:
                        break
                font = self.registry.load(p.font_path, p.size)
                try:
                    _, _, _, ink_bottom = font.getbbox(p.char)
                except Exception:
                    ink_bottom = font.getmetrics()[0]

                placed.append(
                    replace(
                        p,
                        x=x,
                        # The rule is where the stroke ends, so the text's
                        # top goes `ink_bottom` above it.
                        y=guide.y_at(x) - ink_bottom,
                        angle=guide.angle_at(x),
                    )
                )
                char_index += 1
                x += font.getlength(p.char)

            if placed:
                out_lines.append(
                    Line(
                        placements=placed,
                        y=guide.y_at(guide.curve[0][0]),
                        x_start=placed[0].x if placed else left,
                        width=sum(
                            self.registry.load(p.font_path, p.size).getlength(p.char)
                            for p in placed
                        ),
                    )
                )
            gi += 1

        # Anything that did not fit on any rule keeps its original spot.
        if char_index < total:
            remaining = flat[char_index:]
            if out_lines:
                last = out_lines[-1]
                out_lines[-1] = replace(
                    last, placements=last.placements + remaining
                )
            else:
                out_lines.append(lines[0])

        return out_lines

    # -- mistakes ----------------------------------------------------------

    def _draw_mistakes(
        self,
        canvas: Image.Image,
        wrong_chars: list[tuple[CharPlacement, str]],
        errors: ErrorParams,
        jitter: JitterParams,
        ink: InkParams,
        rnd: random.Random,
        lines: list[Line],
    ) -> Image.Image:
        overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        color = (*ink.color, 255)

        for placement, wrong in wrong_chars:
            font = self.registry.load(placement.font_path, placement.size)
            left, top, right, bottom = font.getbbox(wrong)
            x0 = placement.x + left
            y0 = placement.y + top
            x1 = placement.x + right
            y1 = placement.y + bottom

            width = max(2, int((y1 - y0) * 0.08))
            draw_strike(
                draw, x0, y0 + (y1 - y0) * 0.5, x1, y1 - (y1 - y0) * 0.5,
                errors.strike_style, color, width,
                errors.strike_jitter, rnd,
            )

            if errors.rewrite_mode == "above":
                # Rewrite slightly above and to the right, one size smaller.
                smaller = max(8, int(placement.size * 0.88))
                sfont = self.registry.load(placement.font_path, smaller)
                draw.text(
                    (x1 + 2, y0 - placement.size * 0.18),
                    placement.char,
                    fill=color,
                    font=sfont,
                )

        canvas = canvas.convert("RGBA")
        canvas.alpha_composite(overlay)
        return canvas

    # -- perspective -------------------------------------------------------

    def _apply_perspective(
        self,
        canvas: Image.Image,
        perspective: PerspectiveParams,
        size: tuple[int, int],
    ) -> Image.Image:
        coeffs = compute_perspective(size, perspective.anchors)
        # PIL expects the inverse map (destination -> source).
        try:
            inv = np.linalg.inv(
                np.array(
                    [
                        [coeffs[0], coeffs[1], coeffs[2]],
                        [coeffs[3], coeffs[4], coeffs[5]],
                        [coeffs[6], coeffs[7], 1.0],
                    ]
                )
            )
            inv_coeffs = np.array(
                [
                    inv[0, 0], inv[0, 1], inv[0, 2],
                    inv[1, 0], inv[1, 1], inv[1, 2],
                    inv[2, 0], inv[2, 1], inv[2, 2],
                ]
            )
        except np.linalg.LinAlgError:
            inv_coeffs = coeffs
        return _apply_perspective(canvas, inv_coeffs, size)


def _draw_scaled(
    draw: ImageDraw.ImageDraw,
    glyph: str,
    x: float,
    y: float,
    font: ImageFont.FreeTypeFont,
    form: tuple[float, float],
) -> None:
    """Draw a character with its own proportions.

    ``form`` is a horizontal and a vertical scale factor.  A real writer
    never draws the same character exactly the same way twice: it comes
    out a little wider, or a little flatter, each time.

    The character is squashed about its **baseline**, so it stays on the
    line while its shape changes.
    """
    sx, sy = form
    if sx == 1.0 and sy == 1.0:
        draw.text((x, y), glyph, fill=1, font=font)
        return

    try:
        left, top, right, bottom = font.getbbox(glyph)
    except Exception:  # noqa: BLE001
        draw.text((x, y), glyph, fill=1, font=font)
        return

    # Draw the glyph, then squash the whole picture about the baseline.
    pad = 10
    tile = Image.new("L", (right - left + pad * 2, bottom - top + pad * 2), 0)
    tdraw = ImageDraw.Draw(tile)
    tdraw.text((pad - left, pad - top), glyph, fill=255, font=font)

    # The baseline sits at ``bottom - top + pad`` in the tile.
    baseline_in_tile = (bottom - top) + pad

    new_w = max(1, int(round(tile.width * sx)))
    new_h = max(1, int(round(tile.height * sy)))
    tile = tile.resize((new_w, new_h), Image.LANCZOS)

    # Where the baseline ended up after the squash.
    new_baseline = int(round(baseline_in_tile * sy))

    # The ink is stamped into the mask, so the grey levels become the
    # shape's outline.
    draw.bitmap(
        (int(round(x + left - pad * sx)), int(round(y + top - new_baseline))),
        tile,
        fill=1,
    )


def _draw_rotated(
    draw: ImageDraw.ImageDraw,
    glyph: str,
    x: float,
    y: float,
    angle: float,
    font: ImageFont.FreeTypeFont,
    fill: int = 1,
    form: tuple[float, float] = (1.0, 1.0),
) -> None:
    """Draw a single character rotated by ``angle`` radians.

    The glyph is rendered into its own small image, rotated about its
    origin, and pasted into the mask.
    """
    # Some fonts with complex outlines make FreeType's measurement fail;
    # we then fall back to a generous box around the character.
    try:
        left, top, right, bottom = font.getbbox(glyph)
        w = max(1, right - left)
        h = max(1, bottom - top)
    except Exception:  # noqa: BLE001
        size = font.size
        left, top, right, bottom = 0, 0, size, size
        w = h = size

    pad = int(math.hypot(w, h)) + 8

    tile = Image.new("1", (w + pad * 2, h + pad * 2), 0)
    td = ImageDraw.Draw(tile)
    # The glyph is drawn so that the *baseline origin* sits at (pad, pad):
    # `top` is the offset of the ink from the top of the line box, and the
    # ascent is the distance from the baseline to the top of the line box.
    td.text((pad - left, pad - top), glyph, fill=fill, font=font)

    # The character gets its own proportions before it is tilted.
    sx, sy = form
    if sx != 1.0 or sy != 1.0:
        tile = tile.resize(
            (max(1, int(tile.width * sx)), max(1, int(tile.height * sy))),
            Image.LANCZOS,
        )

    # Rotate about the baseline origin, not the tile's centre, so the
    # character stays on the rule when it is tilted.
    tile = tile.rotate(
        -math.degrees(angle),
        resample=Image.BICUBIC,
        center=(pad, pad),
    )

    draw.bitmap((int(x - pad), int(y - pad)), tile, fill=fill)


def _is_punct(ch: str) -> bool:
    import unicodedata

    return unicodedata.category(ch).startswith("P") or ch.isspace()
