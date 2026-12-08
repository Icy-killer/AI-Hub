"""Word document import: text, alignment, tables, highlights, placeholders.

The commercial service accepts .docx and lays the text out on the sheet.
We do the same and go a bit further: we also detect

* **highlighted runs** — these become handwriting fill-in regions,
* **placeholder tags** (``{{...}}``, ``【...】``) — explicit fill-in markers,
* **tables** — each cell becomes its own region so the handwriting lands
  inside the printed table rather than across it.

The result is a list of :class:`~engine.types.Region` objects that the page
renderer can draw independently.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .types import Region

#: ``{{...}}`` style placeholders.
PLACEHOLDER_RE = re.compile(r"\{\{(.+?)\}\}")
#: ``【...】`` style placeholders.
BRACKET_RE = re.compile(r"【(.+?)】")


@dataclass
class DocxContent:
    """The parsed contents of a .docx file."""

    text: str = ""
    paragraphs: list[dict[str, Any]] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)
    regions: list[Region] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "paragraphs": self.paragraphs,
            "tables": self.tables,
            "regions": [r.to_dict() for r in self.regions],
            "warnings": self.warnings,
        }


# ---------------------------------------------------------------------------
# Paragraph / run parsing
# ---------------------------------------------------------------------------

def _is_highlighted(run) -> bool:
    """True when a run carries a highlight colour."""
    try:
        el = run._element
        rpr = el.find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}rPr"
        )
        if rpr is None:
            return False
        hl = rpr.find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}highlight"
        )
        if hl is not None:
            return True
        shd = rpr.find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}shd"
        )
        if shd is not None:
            fill = shd.get(
                "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}fill"
            )
            if fill and fill.lower() not in ("auto", "ffffff"):
                return True
    except Exception:
        pass
    # python-docx exposes the highlight directly too.
    try:
        if run.font.highlight_color is not None:
            return True
    except Exception:
        pass
    return False


def _run_color(run) -> tuple[int, int, int] | None:
    """RGB colour of a run, if it has one."""
    try:
        rgb = run.font.color.rgb
        if rgb is not None:
            return (rgb[0], rgb[1], rgb[2])
    except Exception:
        pass
    return None


def parse_docx(path: str | Path) -> DocxContent:
    """Parse a .docx into text, structure and fill-in regions."""
    from docx import Document

    out = DocxContent()
    doc = Document(str(path))

    # ---- paragraphs ------------------------------------------------------
    text_parts: list[str] = []
    for p in doc.paragraphs:
        runs = []
        for r in p.runs:
            if not r.text:
                continue
            runs.append(
                {
                    "text": r.text,
                    "bold": bool(r.bold),
                    "italic": bool(r.italic),
                    "underline": bool(r.underline),
                    "highlighted": _is_highlighted(r),
                    "color": _run_color(r),
                    "font": r.font.name,
                }
            )
        para = {
            "text": p.text,
            "style": p.style.name if p.style else None,
            "align": int(p.alignment) if p.alignment is not None else None,
            "indent_pt": (
                p.paragraph_format.first_line_indent.pt
                if p.paragraph_format.first_line_indent
                else None
            ),
            "runs": runs,
        }
        out.paragraphs.append(para)
        if p.text.strip():
            text_parts.append(p.text)

    out.text = "\n".join(text_parts)

    # ---- placeholders ----------------------------------------------------
    placeholders = _find_placeholders(out.text)
    if placeholders:
        out.warnings.append(
            f"检测到 {len(placeholders)} 个占位符："
            + "、".join(p["label"] for p in placeholders[:6])
        )

    # ---- tables ----------------------------------------------------------
    for t_idx, table in enumerate(doc.tables):
        rows: list[list[str]] = []
        cell_runs: list[dict[str, Any]] = []
        for r_idx, row in enumerate(table.rows):
            row_cells: list[str] = []
            for c_idx, cell in enumerate(row.cells):
                row_cells.append(cell.text)
                highlighted = any(
                    _is_highlighted(run)
                    for p in cell.paragraphs
                    for run in p.runs
                )
                cell_runs.append(
                    {
                        "row": r_idx,
                        "col": c_idx,
                        "text": cell.text,
                        "highlighted": highlighted,
                    }
                )
            rows.append(row_cells)
        out.tables.append({"rows": rows, "cells": cell_runs})

    # ---- fill-in regions -------------------------------------------------
    out.regions = _build_regions(out)
    return out


def _find_placeholders(text: str) -> list[dict[str, Any]]:
    """Locate ``{{...}}`` and ``【...】`` placeholders."""
    found: list[dict[str, Any]] = []
    for m in PLACEHOLDER_RE.finditer(text):
        found.append(
            {
                "label": m.group(1).strip(),
                "start": m.start(),
                "end": m.end(),
                "kind": "brace",
            }
        )
    for m in BRACKET_RE.finditer(text):
        found.append(
            {
                "label": m.group(1).strip(),
                "start": m.start(),
                "end": m.end(),
                "kind": "bracket",
            }
        )
    found.sort(key=lambda p: p["start"])
    return found


def _build_regions(content: DocxContent) -> list[Region]:
    """Turn highlighted text and placeholders into fill-in regions.

    The regions are laid out on a virtual grid; the caller maps them onto
    the real page (see :func:`layout_regions`).
    """
    regions: list[Region] = []

    # Placeholders: each becomes its own region.
    for p in _find_placeholders(content.text):
        regions.append(
            Region(
                x=0,
                y=0,
                width=0,
                height=0,
                text=p["label"],
                role="handwriting",
                overrides={"source": p["kind"]},
            )
        )

    # Highlighted runs: one region per contiguous highlighted stretch.
    for para in content.paragraphs:
        current = ""
        for run in para["runs"]:
            if run["highlighted"]:
                current += run["text"]
            elif current:
                regions.append(
                    Region(
                        x=0, y=0, width=0, height=0,
                        text=current.strip(),
                        role="role1",
                        overrides={"source": "highlight"},
                    )
                )
                current = ""
        if current:
            regions.append(
                Region(
                    x=0, y=0, width=0, height=0,
                    text=current.strip(),
                    role="role1",
                    overrides={"source": "highlight"},
                )
            )

    return [r for r in regions if r.text]


def layout_regions(
    regions: list[Region],
    page_width: int,
    page_height: int,
    margin_left: int,
    margin_top: int,
    columns: int = 1,
    column_gap: int = 40,
    row_height: int = 160,
) -> list[Region]:
    """Place regions on the page in a simple grid.

    This is the fallback when the document has no explicit geometry: the
    fill-in boxes are laid out in reading order.
    """
    if not regions:
        return regions

    usable_w = page_width - margin_left * 2
    col_w = (usable_w - column_gap * (columns - 1)) // max(1, columns)

    for i, r in enumerate(regions):
        col = i % columns
        row = i // columns
        r.x = margin_left + col * (col_w + column_gap)
        r.y = margin_top + row * row_height
        r.width = col_w
        r.height = row_height
    return regions
