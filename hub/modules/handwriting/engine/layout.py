"""Text layout: decide where each character lands on the page.

Handles line breaking (with Chinese punctuation rules), alignment, first-line
indent, grid snapping and per-character font selection.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Sequence

from PIL import ImageFont

from .effects import baseline_drift
from .types import ErrorParams, JitterParams, LayoutParams


@dataclass
class CharPlacement:
    """One character positioned on the page."""

    char: str
    x: float
    y: float
    size: int
    font_path: str
    #: index within the paragraph, used to pick a plausible wrong character
    index: int = 0
    #: True when the glyph is not covered by the handwriting font and must be
    #: rendered with the print fallback instead.
    use_fallback: bool = False
    #: Rotation in radians; non-zero when the character follows a ruled line.
    angle: float = 0.0


@dataclass
class Line:
    """A laid-out line of text."""

    placements: list[CharPlacement]
    y: float
    x_start: float
    width: float


class LayoutEngine:
    """Turns a text blob into positioned characters."""

    def __init__(
        self,
        registry,
        layout: LayoutParams,
        jitter: JitterParams,
        font_path: str,
        font_mix_paths: Sequence[str] = (),
        font_mix_rate: float = 0.0,
        fallback_font_path: str = "",
    ) -> None:
        self.registry = registry
        self.layout = layout
        self.jitter = jitter
        self.font_path = font_path
        self.font_mix_paths = list(font_mix_paths)
        self.font_mix_rate = font_mix_rate
        self.fallback_font_path = fallback_font_path

    # -- font selection ----------------------------------------------------

    def _pick_font(self, ch: str, rnd: random.Random) -> str:
        """Choose the font for one character.

        Mixed fonts break the "every instance of 字 looks identical" tell.
        Characters the handwriting font cannot render fall back to a print
        font so the page never has silent holes.
        """
        if self.font_mix_paths and self.font_mix_rate > 0:
            if rnd.random() < self.font_mix_rate:
                candidate = rnd.choice(self.font_mix_paths)
                if self.registry.supports(candidate, ch):
                    return candidate
        if self.font_path and not self.registry.supports(self.font_path, ch):
            if self.fallback_font_path and self.registry.supports(
                self.fallback_font_path, ch
            ):
                return self.fallback_font_path
        return self.font_path

    def _needs_fallback(self, font_path: str, ch: str) -> bool:
        return bool(font_path) and not self.registry.supports(font_path, ch)

    # -- measurement -------------------------------------------------------
    def _advance(self, font_path: str, size: int, ch: str) -> float:
        """Horizontal advance of one character, in pixels.

        ``getlength`` gives the typographic advance, which is what the
        layout must use; the ink bounding box can be narrower or wider than
        the advance and would make characters drift apart or overlap.
        """
        font = self.registry.load(font_path, size)
        try:
            return float(font.getlength(ch))
        except Exception:
            try:
                left, _, right, _ = font.getbbox(ch)
                return float(right - left)
            except Exception:
                return float(size)

    # -- line breaking -----------------------------------------------------
    def _line_width(self, chars: Sequence[str], font_path: str, size: int) -> float:
        """Width of a candidate line, in the same model the placement uses.

        The placement loop advances the pen by each character's *advance*
        (``getlength``) plus the extra tracking, and the last character adds
        no tracking.  We must measure the line the same way, otherwise the
        breaker and the renderer disagree and the text runs past the margin.
        """
        if not chars:
            return 0.0
        total = sum(self._advance(font_path, size, c) for c in chars)
        return total + self.layout.word_spacing * max(0, len(chars) - 1)

    # -- line breaking -----------------------------------------------------

    def _break_lines(self, text: str) -> list[list[str]]:
        """Split text into visual lines that fit the text column.

        Chinese has no spaces, so we break between any two characters but
        respect the standard punctuation rules: closing punctuation may not
        start a line, opening punctuation may not end one.
        """
        lay = self.layout
        usable = lay.width - lay.margin_left - lay.margin_right
        if usable <= 0:
            return [list(text)]

        size = max(1, int(round(lay.font_size)))

        lines: list[list[str]] = []
        current: list[str] = []
        first = True

        for ch in text:
            if ch == "\n":
                lines.append(current)
                current = []
                first = True
                continue

            indent = lay.first_line_indent if first else 0
            limit = usable - indent

            candidate = current + [ch]
            if current and self._line_width(candidate, self.font_path, size) > limit:
                # Avoid starting the next line with closing punctuation.
                # The rule may push the line slightly over the margin, but
                # never far enough to push the glyph off the page: if the
                # overflow is more than one character, we break normally.
                if ch in NO_LINE_START and self._line_width(
                    candidate, self.font_path, size
                ) <= limit + self._advance(self.font_path, size, ch):
                    current.append(ch)
                    continue
                # Avoid ending a line with opening punctuation: move it down.
                while current and current[-1] in NO_LINE_END and len(current) > 1:
                    ch = current.pop() + ch
                lines.append(current)
                current = [ch]
                first = False
            else:
                current.append(ch)


        if current:
            lines.append(current)
        return lines or [[]]

    # -- main --------------------------------------------------------------

    def layout_text(
        self, text: str, rnd: random.Random, start_index: int = 0
    ) -> list[Line]:
        """Lay out ``text`` and return positioned characters per line."""
        lay = self.layout
        jit = self.jitter
        lines: list[Line] = []

        usable = lay.width - lay.margin_left - lay.margin_right
        y = lay.margin_top

        for line_index, chars in enumerate(self._break_lines(text)):
            if y > lay.height - lay.margin_bottom:
                break

            placements: list[CharPlacement] = []
            # Measure first so alignment can be applied.
            widths: list[float] = []
            for ch in chars:
                size = self._jitter_size(rnd)
                fp = self._pick_font(ch, rnd)
                widths.append(self._advance(fp, size, ch))

            total = self._line_width(chars, self.font_path, self._jitter_size(rnd))

            indent = lay.first_line_indent if line_index == 0 else 0

            if lay.align == "center":
                x = lay.margin_left + (usable - total) / 2 + indent
            elif lay.align == "right":
                x = lay.width - lay.margin_right - total
            else:
                x = lay.margin_left + indent

            for i, ch in enumerate(chars):
                size = self._jitter_size(rnd)
                fp = self._pick_font(ch, rnd)
                # Per-character vertical jitter (baseline drift).
                dy = _gauss(rnd, 0.0, jit.line_spacing_sigma)

                # The whole line sags and rises across the page.
                if jit.baseline_drift > 0:
                    dy += baseline_drift(
                        x, lay.margin_left, usable, rnd, jit.baseline_drift
                    )

                # Each character leans on its own.  A real hand does not
                # write every character perfectly upright: some lean left,
                # some right, and the tilt drifts slowly along the line.
                angle = 0.0
                if jit.char_rotate_sigma > 0:
                    angle = _gauss(rnd, 0.0, jit.char_rotate_sigma)

                placements.append(
                    CharPlacement(
                        char=ch,
                        x=x,
                        y=y + dy,
                        size=size,
                        font_path=fp,
                        index=start_index + i,
                        use_fallback=self._needs_fallback(fp, ch),
                        angle=angle,
                    )
                )
                # Advance by the character's ink width plus the extra
                # tracking.  The tracking belongs *between* characters, so
                # the last character does not add any; that keeps the pen
                # position and the measured line width in agreement.
                x += widths[i]
                if i < len(chars) - 1:
                    x += _gauss(rnd, 0.0, jit.word_spacing_sigma)


            lines.append(
                Line(
                    placements=placements,
                    y=y,
                    x_start=placements[0].x if placements else lay.margin_left,
                    width=total,
                )
            )
            y += lay.line_spacing

        return lines

    def _jitter_size(self, rnd: random.Random) -> int:
        base = self.layout.font_size
        if self.jitter.font_size_sigma <= 0:
            return base
        ratio = _gauss(rnd, 1.0, self.jitter.font_size_sigma)
        return max(8, int(round(base * ratio)))


def _gauss(rnd: random.Random, mu: float, sigma: float) -> float:
    if sigma <= 0:
        return mu
    return rnd.gauss(mu, sigma)


# Imported late to avoid a circular import at module load.
from .core import NO_LINE_END, NO_LINE_START  # noqa: E402
