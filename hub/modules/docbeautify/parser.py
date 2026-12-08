"""文档美化 · 解析层。

把 pptx / docx / xlsx / txt / md / csv 解析成**结构化内容**，
保留语义结构（标题层级、段落、表格、图表数据），供后续重排与美化。

**统一输出结构**
--------------
```python
{
  "kind": "pptx|docx|xlsx|text",
  "title": "文档标题",
  "outline": [ {"level":1,"text":"...", "children":[...]}, ... ],   # 标题树
  "blocks": [ {"type":"heading|para|table|chart|kpi|list", ...}, ... ],
  "tables": [ {"header":[...], "rows":[[...]], "caption":""} ],
  "charts": [ {"title":"", "categories":[...], "series":[{"name":"","values":[...]}] } ],
  "stats": {"headings":n, "paras":n, "tables":n, "chars":n, "words":n},
}
```

★ 解析失败不抛异常，返回 ``{"error": ...}``，由 engine 决定怎么提示。
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import zipfile
from typing import Any

from . import paths as db_paths  # noqa: F401


# ================================================================
# 入口
# ================================================================
def parse_file(path: str | os.PathLike[str]) -> dict[str, Any]:
    """按扩展名分派到具体解析器。"""
    p = str(path)
    ext = os.path.splitext(p)[1].lower()
    try:
        if ext == ".pptx":
            return parse_pptx(p)
        if ext == ".docx":
            return parse_docx(p)
        if ext == ".xlsx":
            return parse_xlsx(p)
        if ext == ".csv":
            return parse_csv(p)
        if ext in (".md", ".markdown"):
            return parse_markdown(p)
        if ext == ".txt":
            return parse_text(p)
        return {"kind": "text", "title": os.path.basename(p), "outline": [],
                "blocks": [], "tables": [], "charts": [],
                "stats": {}, "error": f"不支持的格式 {ext}"}
    except Exception as e:      # noqa: BLE001
        return {"kind": "text", "title": os.path.basename(p), "outline": [],
                "blocks": [], "tables": [], "charts": [], "stats": {},
                "error": f"解析失败：{type(e).__name__}: {e}"}


# ================================================================
# PPTX
# ================================================================
def parse_pptx(path: str) -> dict[str, Any]:
    from pptx import Presentation
    from pptx.util import Emu

    prs = Presentation(path)
    blocks: list[dict[str, Any]] = []
    outline: list[dict[str, Any]] = []
    charts: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    title = ""

    for si, slide in enumerate(prs.slides):
        s_title = ""
        items: list[dict[str, Any]] = []
        for shape in slide.shapes:
            # ---- 标题 ----
            if shape.has_text_frame and shape.text_frame.text.strip():
                txt = shape.text_frame.text.strip()
                is_title = False
                try:
                    ph = shape.placeholder_format
                    is_title = (ph is not None
                                and ph.idx is not None
                                and str(ph.type) in ("CENTER_TITLE (0)", "TITLE (13)"))
                except (ValueError, AttributeError):
                    is_title = False
                if getattr(shape, "is_placeholder", False) and not is_title:
                    try:
                        is_title = str(shape.placeholder_format.type).startswith("TITLE")
                    except (ValueError, AttributeError):
                        is_title = False
                if is_title and not s_title:
                    s_title = txt
                    blocks.append({"type": "heading", "level": 1,
                                   "text": txt, "slide": si + 1})
                    continue
                # ---- 表格 ----
                if getattr(shape, "has_table", False):
                    tbl = _read_pptx_table(shape)
                    tables.append(tbl)
                    blocks.append({"type": "table", "slide": si + 1,
                                   "header": tbl["header"], "rows": tbl["rows"],
                                   "caption": tbl.get("caption", "")})
                    continue
                # ---- 图表 ----
                if getattr(shape, "has_chart", False):
                    ch = _read_pptx_chart(shape)
                    if ch:
                        charts.append(ch)
                        blocks.append({"type": "chart", "slide": si + 1,
                                       "title": ch.get("title", ""),
                                       "categories": ch.get("categories", []),
                                       "series": ch.get("series", [])})
                    continue
                # ---- 普通文本框 ----
                for para in shape.text_frame.paragraphs:
                    ptxt = "".join(r.text for r in para.runs).strip() or para.text.strip()
                    if not ptxt:
                        continue
                    lvl = 0
                    try:
                        lvl = int(para.level or 0)
                    except (TypeError, ValueError):
                        lvl = 0
                    items.append({"type": "para", "text": ptxt, "level": lvl,
                                  "slide": si + 1})
                    blocks.append({"type": "para", "text": ptxt, "level": lvl,
                                   "slide": si + 1})
            elif getattr(shape, "has_table", False):
                tbl = _read_pptx_table(shape)
                tables.append(tbl)
                blocks.append({"type": "table", "slide": si + 1,
                               "header": tbl["header"], "rows": tbl["rows"],
                               "caption": tbl.get("caption", "")})
            elif getattr(shape, "has_chart", False):
                ch = _read_pptx_chart(shape)
                if ch:
                    charts.append(ch)
                    blocks.append({"type": "chart", "slide": si + 1,
                                   "title": ch.get("title", ""),
                                   "categories": ch.get("categories", []),
                                   "series": ch.get("series", [])})

        # 每页的标题进大纲树
        if s_title:
            outline.append({"level": 1, "text": s_title,
                            "children": [i["text"] for i in items][:12]})
        elif items:
            outline.append({"level": 1, "text": f"第 {si + 1} 页",
                            "children": [i["text"] for i in items][:12]})
        if si == 0 and s_title:
            title = s_title

    return {
        "kind": "pptx",
        "title": title or os.path.basename(path),
        "outline": outline,
        "blocks": blocks,
        "tables": tables,
        "charts": charts,
        "stats": {
            "slides": len(prs.slides),
            "headings": sum(1 for b in blocks if b["type"] == "heading"),
            "paras": sum(1 for b in blocks if b["type"] == "para"),
            "tables": len(tables),
            "charts": len(charts),
            "chars": sum(len(b.get("text", "")) for b in blocks),
            "width": prs.slide_width,
            "height": prs.slide_height,
        },
    }


def _read_pptx_table(shape: Any) -> dict[str, Any]:
    tbl = shape.table
    header: list[str] = []
    rows: list[list[str]] = []
    for ri, row in enumerate(tbl.rows):
        cells = []
        for cell in row.cells:
            try:
                cells.append((cell.text or "").strip())
            except (AttributeError, ValueError):
                cells.append("")
        if ri == 0:
            header = cells
        else:
            rows.append(cells)
    return {"header": header, "rows": rows, "caption": ""}


def _read_pptx_chart(shape: Any) -> dict[str, Any] | None:
    try:
        chart = shape.chart
        cats: list[str] = []
        try:
            cats = [str(c) for c in chart.plots[0].categories]
        except (IndexError, TypeError, ValueError, AttributeError):
            cats = []
        series = []
        for s in chart.series:
            vals: list[float] = []
            for v in s.values:
                try:
                    vals.append(float(v))
                except (TypeError, ValueError):
                    vals.append(0.0)
            series.append({"name": s.name or "", "values": vals})
        t = ""
        try:
            if chart.has_title:
                t = chart.chart_title.text_frame.text.strip()
        except (AttributeError, ValueError):
            t = ""
        if not cats and not series:
            return None
        return {"title": t, "categories": cats, "series": series}
    except Exception:       # noqa: BLE001
        return None


# ================================================================
# DOCX
# ================================================================
def parse_docx(path: str) -> dict[str, Any]:
    import docx

    doc = docx.Document(path)
    blocks: list[dict[str, Any]] = []
    outline: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    title = ""
    cur_h: list[dict[str, Any]] = []

    body = doc.element.body
    # 按文档流顺序走（段落 + 表格交替），否则会丢掉表格在正文中的位置
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            para = Paragraph(child, doc)
            text = (para.text or "").strip()
            if not text:
                continue
            style = ""
            try:
                style = (para.style.name or "") if para.style else ""
            except (AttributeError, KeyError):
                style = ""
            lvl = _docx_heading_level(style)
            if lvl:
                blocks.append({"type": "heading", "level": lvl, "text": text,
                               "style": style})
                node = {"level": lvl, "text": text, "children": []}
                cur_h.append(node)
                outline.append(node)
                if lvl == 1 and not title:
                    title = text
            else:
                blocks.append({"type": "para", "text": text, "level": 0,
                               "style": style})
        elif tag == "tbl":
            tbl = Table(child, doc)
            header: list[str] = []
            rows: list[list[str]] = []
            for ri, row in enumerate(tbl.rows):
                cells = [(c.text or "").strip() for c in row.cells]
                if ri == 0:
                    header = cells
                else:
                    rows.append(cells)
            tables.append({"header": header, "rows": rows, "caption": ""})
            blocks.append({"type": "table", "header": header, "rows": rows,
                           "caption": ""})

    # 图表（内嵌图片）—— 只统计，不抽数据
    n_images = 0
    try:
        with zipfile.ZipFile(path) as z:
            n_images = len([n for n in z.namelist()
                            if n.startswith("word/media/")])
    except (zipfile.BadZipFile, OSError):
        pass

    return {
        "kind": "docx",
        "title": title or os.path.basename(path),
        "outline": outline,
        "blocks": blocks,
        "tables": tables,
        "charts": [],
        "stats": {
            "paragraphs": sum(1 for b in blocks if b["type"] == "para"),
            "headings": sum(1 for b in blocks if b["type"] == "heading"),
            "tables": len(tables),
            "images": n_images,
            "chars": sum(len(b.get("text", "")) for b in blocks),
        },
    }


def _docx_heading_level(style: str) -> int:
    s = (style or "").strip().lower()
    m = re.match(r"heading\s*(\d+)", s)
    if m:
        return int(m.group(1))
    m = re.match(r"标题\s*(\d+)", s)
    if m:
        return int(m.group(1))
    if s in ("title", "标题"):
        return 1
    return 0


# ================================================================
# XLSX
# ================================================================
def parse_xlsx(path: str) -> dict[str, Any]:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    blocks: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    charts: list[dict[str, Any]] = []
    title = ""

    for ws in wb.worksheets:
        rows: list[list[Any]] = []
        for row in ws.iter_rows(values_only=True):
            vals = ["" if v is None else v for v in row]
            while vals and (vals[-1] == "" or vals[-1] is None):
                vals.pop()
            if not vals:
                continue
            rows.append(list(vals))
        if not rows:
            continue
        header = [str(v) if v is not None else "" for v in rows[0]]
        body = [[_fmt_cell(v) for v in r] for r in rows[1:]]
        tables.append({"header": header, "rows": body,
                       "caption": f"{ws.title}", "sheet": ws.title})
        blocks.append({"type": "table", "header": header, "rows": body,
                       "caption": ws.title, "sheet": ws.title})
        if not title:
            title = ws.title

        # 从数值列里抽可画图的数据
        ch = _xlsx_series_from_table(header, body, ws.title)
        if ch:
            charts.append(ch)
            blocks.append({"type": "chart", "title": ch["title"],
                           "categories": ch["categories"], "series": ch["series"]})

    return {
        "kind": "xlsx",
        "title": title or os.path.basename(path),
        "outline": [{"level": 1, "text": t["caption"], "children": []}
                    for t in tables],
        "blocks": blocks,
        "tables": tables,
        "charts": charts,
        "stats": {
            "sheets": len(wb.worksheets),
            "tables": len(tables),
            "rows": sum(len(t["rows"]) for t in tables),
            "charts": len(charts),
            "chars": sum(len(str(c)) for t in tables for r in t["rows"] for c in r),
        },
    }


def _fmt_cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (int, float)):
        return f"{v:g}"
    return str(v)


def _xlsx_series_from_table(header: list[str], rows: list[list[Any]],
                            sheet: str) -> dict[str, Any] | None:
    """从表格里找「一列分类 + 若干数值列」的结构，抽成图表数据。"""
    if len(rows) < 2 or len(header) < 2:
        return None
    # 找数值列
    num_cols: list[int] = []
    for ci in range(1, len(header)):
        vals = []
        for r in rows:
            if ci >= len(r):
                continue
            s = str(r[ci]).strip().replace(",", "").replace("%", "")
            if not s:
                continue
            try:
                vals.append(float(s))
            except ValueError:
                continue
        if len(vals) >= max(2, len(rows) * 0.6):
            num_cols.append(ci)
    if not num_cols:
        return None
    cats = [str(r[0]) for r in rows if r and str(r[0]).strip()]
    if len(cats) < 2:
        return None
    series = []
    for ci in num_cols[:4]:
        vals: list[float] = []
        for r in rows:
            if ci >= len(r):
                vals.append(0.0)
                continue
            s = str(r[ci]).strip().replace(",", "").replace("%", "")
            try:
                vals.append(float(s))
            except ValueError:
                vals.append(0.0)
        series.append({"name": header[ci] or f"列{ci+1}", "values": vals[:len(cats)]})
    return {"title": sheet or "", "categories": cats[:12], "series": series}


# ================================================================
# 纯文本 / Markdown / CSV
# ================================================================
def parse_text(path: str) -> dict[str, Any]:
    raw = _read_text(path)
    blocks: list[dict[str, Any]] = []
    outline: list[dict[str, Any]] = []
    title = ""
    para_buf: list[str] = []

    def flush() -> None:
        if para_buf:
            txt = " ".join(para_buf).strip()
            if txt:
                blocks.append({"type": "para", "text": txt, "level": 0})
            para_buf.clear()

    for line in raw.splitlines():
        s = line.rstrip()
        t = s.strip()
        if not t:
            flush()
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", t)
        if m:
            flush()
            lvl = len(m.group(1))
            txt = m.group(2).strip()
            node = {"level": lvl, "text": txt, "children": []}
            outline.append(node)
            blocks.append({"type": "heading", "level": lvl, "text": txt})
            if lvl == 1 and not title:
                title = txt
            continue
        # 列表项
        if re.match(r"^\s*([-*+•]|\d+[.、)])\s+", s):
            flush()
            item = re.sub(r"^\s*([-*+•]|\d+[.、)])\s+", "", s).strip()
            if item:
                blocks.append({"type": "list", "text": item, "level": 0})
            continue
        if t.startswith("|"):
            flush()
            blocks.append({"type": "row", "text": t, "level": 0})
            continue
        para_buf.append(t)
    flush()

    return {
        "kind": "text",
        "title": title or os.path.basename(path),
        "outline": outline,
        "blocks": blocks,
        "tables": _tables_from_blocks(blocks),
        "charts": [],
        "stats": {
            "paras": sum(1 for b in blocks if b["type"] == "para"),
            "headings": sum(1 for b in blocks if b["type"] == "heading"),
            "lists": sum(1 for b in blocks if b["type"] == "list"),
            "chars": len(raw),
        },
    }


def parse_markdown(path: str) -> dict[str, Any]:
    return parse_text(path)


def parse_csv(path: str) -> dict[str, Any]:
    raw = _read_text(path)
    try:
        dialect = csv.Sniffer().sniff(raw[:4096], delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        delim = ","
    rows = list(csv.reader(io.StringIO(raw), delimiter=delim))
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    if not rows:
        return {"kind": "xlsx", "title": os.path.basename(path), "outline": [],
                "blocks": [], "tables": [], "charts": [],
                "stats": {}, "error": "CSV 是空的"}
    header = [str(c).strip() for c in rows[0]]
    body = [[_fmt_cell(c) for c in r] for r in rows[1:]]
    tbl = {"header": header, "rows": body, "caption": "", "sheet": os.path.basename(path)}
    charts: list[dict[str, Any]] = []
    ch = _xlsx_series_from_table(header, body, tbl["sheet"])
    if ch:
        charts.append(ch)
    return {
        "kind": "xlsx",
        "title": os.path.basename(path),
        "outline": [{"level": 1, "text": tbl["sheet"], "children": []}],
        "blocks": [{"type": "table", "header": header, "rows": body,
                    "caption": tbl["sheet"]}],
        "tables": [tbl],
        "charts": charts,
        "stats": {"tables": 1, "rows": len(body), "charts": len(charts),
                  "chars": len(raw)},
    }


def _tables_from_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """从 markdown 的管道行里拼出表格。"""
    out: list[dict[str, Any]] = []
    cur: list[list[str]] = []
    for b in blocks:
        if b["type"] != "row":
            if cur:
                out.append(_md_table(cur))
                cur = []
            continue
        cells = [c.strip() for c in b["text"].strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
            continue
        cur.append(cells)
    if cur:
        out.append(_md_table(cur))
    return out


def _md_table(rows: list[list[str]]) -> dict[str, Any]:
    header = rows[0] if rows else []
    body = rows[1:]
    return {"header": header, "rows": body, "caption": ""}


def _read_text(path: str) -> str:
    for enc in ("utf-8", "utf-8-sig", "gb18030", "big5", "latin-1"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except (UnicodeDecodeError, LookupError):
            continue
    with open(path, "rb") as f:
        return f.read().decode("utf-8", errors="replace")


# ================================================================
# 文本摘要（给 AI 用）
# ================================================================
def summarize(parsed: dict[str, Any], max_chars: int = 9000) -> str:
    """把解析结果压成一段给 AI 读的纯文本摘要。"""
    if parsed.get("error"):
        return ""
    lines: list[str] = []
    kind = parsed.get("kind", "")
    if parsed.get("title"):
        lines.append(f"【文档标题】{parsed['title']}")
    st = parsed.get("stats") or {}
    if st:
        lines.append("【规模】" + "，".join(f"{k}={v}" for k, v in st.items()
                                          if isinstance(v, (int, float))))
    lines.append("")

    lines.append("【标题层级】")
    for node in (parsed.get("outline") or [])[:40]:
        ind = "  " * (int(node.get("level", 1)) - 1)
        lines.append(f"{ind}- {node.get('text', '')}")
        for c in (node.get("children") or [])[:6]:
            lines.append(f"{ind}  · {c}")
    lines.append("")

    lines.append("【正文与要点】")
    n = 0
    for b in parsed.get("blocks") or []:
        t = b.get("type")
        if t == "heading":
            lines.append(f"\n## {b.get('text', '')}")
        elif t == "para":
            lines.append(b.get("text", ""))
        elif t == "list":
            lines.append(f"- {b.get('text', '')}")
        elif t == "table":
            lines.append("[表格] " + " | ".join(str(x) for x in b.get("header", [])))
            for r in (b.get("rows") or [])[:8]:
                lines.append("    " + " | ".join(str(x) for x in r))
        elif t == "chart":
            lines.append(f"[图表] {b.get('title', '')} "
                         f"分类={b.get('categories', [])[:6]} "
                         f"系列={[s.get('name') for s in b.get('series', [])]}")
        n += 1
        if sum(len(x) for x in lines) > max_chars:
            lines.append("…（已截断）")
            break

    if parsed.get("charts"):
        lines.append("")
        lines.append("【可用图表数据】")
        for ch in parsed["charts"][:6]:
            lines.append(json.dumps(ch, ensure_ascii=False)[:1200])

    return "\n".join(lines)[:max_chars + 2000]
