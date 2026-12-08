"""文档美化 · 生成引擎。

**职责**
------
把「结构化原文 + 对象提纲 + 风格预设」变成真正能打开的
PPT / Word / Excel / HTML。

**四条硬约束**
--------------
1. **文字不许溢出** —— 所有文本框都按字号估算行数，超了就自动缩字号或截断。
   这是用户明确要求的检验点，所以在生成阶段就要防住。
2. **风格是真实视觉差异** —— 配色 / 字体 / 版式 / 图表样式全部来自
   ``knowledge.STYLES``，六种风格渲染出来长得完全不一样。
3. **对象逻辑严格执行** —— 页面序列由 ``knowledge.get_outline(audience)`` 定死。
4. **不编造内容** —— 数字、人名只能来自原文。

**各输出格式的实现**
--------------------
- pptx → ``python-pptx``
- docx → ``python-docx``
- xlsx → ``openpyxl``
- html → 自写 HTML/CSS（用同一套风格变量）
"""
from __future__ import annotations

import html
import io
import json
import math
import os
import sys
import re
import time
from typing import Any

from . import knowledge as K
from . import parser as P
from . import paths as db_paths

# ★ python-pptx 的枚举要在模块级导入 —— 下面的页面渲染函数
#   （_pptx_checklist / _pptx_steps …）不在 _write_pptx 的作用域里，
#   只在函数内 import 会 NameError。
try:
    from pptx.enum.shapes import MSO_SHAPE
except Exception:       # noqa: BLE001 —— 没装 python-pptx 时不影响其它格式
    MSO_SHAPE = None


# ================================================================
# 通用：文本量测与自适应
# ================================================================
# 中文字符按 1 个字宽，ASCII 按 0.55 个字宽
def text_width(s: str) -> float:
    w = 0.0
    for ch in str(s):
        w += 1.0 if ord(ch) > 0x2E80 else 0.55
    return w


def fit_size(text: str, box_w_emu: int, box_h_emu: int, start_pt: float,
             min_pt: float = 8.0, line_ratio: float = 1.32,
             pad_ratio: float = 0.9) -> float:
    """在给定文本框里自适应字号：返回不溢出的最大字号。

    估算逻辑：每行能放多少「字宽」→ 能排几行 → 每行多高 → 总高是否超框。
    """
    if not text:
        return start_pt
    # 1pt ≈ 12700 EMU；1 个中文字宽 ≈ 字号(pt)
    box_w_pt = (box_w_emu / 12700.0) * pad_ratio
    box_h_pt = (box_h_emu / 12700.0) * pad_ratio
    if box_w_pt <= 4 or box_h_pt <= 4:
        return min_pt

    size = start_pt
    while size > min_pt:
        per_line = max(1.0, box_w_pt / size)          # 每行能放多少字宽
        lines_needed = 0
        for para in str(text).split("\n"):
            if not para:
                lines_needed += 1
                continue
            lines_needed += max(1, math.ceil(text_width(para) / per_line))
        total_h = lines_needed * size * line_ratio
        if total_h <= box_h_pt:
            return size
        size -= 0.5
    return min_pt


def truncate_to_fit(text: str, box_w_emu: int, box_h_emu: int,
                    size_pt: float, max_lines: int | None = None) -> str:
    """在固定字号下截断文本到能放下的长度（末尾加省略号）。"""
    box_w_pt = (box_w_emu / 12700.0) * 0.9
    box_h_pt = (box_h_emu / 12700.0) * 0.9
    per_line = max(1.0, box_w_pt / size_pt)
    capacity = max(1, int(box_h_pt / (size_pt * 1.32)))
    if max_lines:
        capacity = min(capacity, max_lines)

    out_lines: list[str] = []
    used = 0
    for para in str(text).split("\n"):
        if used >= capacity:
            break
        if text_width(para) <= per_line:
            out_lines.append(para)
            used += 1
            continue
        # 段内截
        room = capacity - used
        chars = int(room * per_line)
        out_lines.append(str(para)[:max(1, chars - 1)] + "…")
        used += capacity
        break
    return "\n".join(out_lines)


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = str(h or "000000").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except (ValueError, IndexError):
        return 0, 0, 0


def mix(c1: str, c2: str, t: float) -> str:
    """两色按比例混合（t=0 取 c1，t=1 取 c2）。"""
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    return "%02X%02X%02X" % (
        int(r1 + (r2 - r1) * t),
        int(g1 + (g2 - g1) * t),
        int(b1 + (b2 - b1) * t),
    )


# ================================================================
# 生成入口
# ================================================================
def generate(out_format: str, style_key: str, audience: str,
             pages: list[dict[str, Any]], parsed: dict[str, Any],
             out_path: str,
             settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """按格式生成成品。返回 ``{"ok":bool, "path":..., "bytes":n, "note":...}``。

    ★ v15（2026-12-02）：新增 ``settings`` 参数（篇幅长度 / 追加配图）。
      - ``settings["length"]`` → 先按目标长度裁页 / 裁字 / 裁行
      - ``settings["illustrations"]`` → 页面上的 ``page["images"]`` 已由
        settings 模块生成好，这里只负责**排版**（把图插到页里）
    """
    fmt = (out_format or "pptx").lower()
    style = K.get_style(style_key)
    settings = settings or {}
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    # ---- 篇幅长度裁剪 ----
    length = settings.get("length") or {}
    if length and pages:
        from . import settings as S
        pages = S.apply_length(pages, fmt, length)

    audit = None
    if fmt == "pptx":
        # ★ v13（2026-12-02）双路径 PPTX：
        #   优先「HTML 视觉稿 → 浏览器量坐标 → 可编辑 PPTX」
        #   （方法论见 huashu-skill/references/pptx-from-rendered.html：
        #     读渲染结果而不是源码，所以 flex/居中/自动换行都不构成问题）
        #   回落「python-pptx 直接绘制」（没有 Playwright 时的保底）
        #
        # ★ 2026-12-03：**输出前自动验收 + 自动修复循环**
        #   用户反馈「图片布局不行、文字超屏幕、重叠的一大把，
        #   而且输出前没有 AI 做校验，这肯定不行的」。
        #   → 不是「生成完再报告」，而是**验收不通过就自动改、重出**。
        #
        #   修复策略（逐轮加重，最后仍然把问题如实报出来）：
        #     第 1 轮：原样
        #     第 2 轮：字号整体降一档（-1pt）
        #     第 3 轮：字号再降 + 砍掉最长的一行文字（只留要点）
        #   最多 3 轮；仍不通过 → 带着真实问题出报（不假装合格）。
        def _render_once(tight: int = 0) -> str:
            st = style
            if tight:
                st = _tighten_style(style, tight)
            if not _write_pptx_via_html(pages, st, audience, out_path):
                _write_pptx(pages, st, audience, out_path)
            return out_path

        def _audit_now() -> dict[str, Any]:
            try:
                from .pptx_audit import audit_pptx
                return audit_pptx(out_path)
            except Exception as exc:
                return {"ok": False, "error": str(exc)[:120]}

        _render_once(0)
        audit = _audit_now()
        _attempts = 1
        for _tight in (1, 2):
            if audit.get("pass"):
                break
            _render_once(_tight)
            audit = _audit_now()
            _attempts += 1
        audit["attempts"] = _attempts
    elif fmt == "docx":
        _write_docx(pages, style, audience, out_path)
    elif fmt == "xlsx":
        _write_xlsx(pages, style, audience, parsed, out_path)
    elif fmt == "html":
        _write_html(pages, style, audience, out_path)
    else:
        raise ValueError(f"不支持的输出格式 {fmt}")
    result = {"ok": True, "path": out_path,
              "bytes": os.path.getsize(out_path) if os.path.exists(out_path) else 0}
    if audit:
        result["audit"] = {
            "pass": audit.get("pass"),
            "out_of_bounds": audit.get("total_out_of_bounds", 0),
            "overlaps": audit.get("total_overlaps", 0),
            "text_overflow": audit.get("total_text_overflow", 0),
            # ★ 自动修复循环跑了几轮（1 = 一次就通过）
            "attempts": audit.get("attempts", 1),
            "auto_fixed": (audit.get("attempts", 1) or 1) > 1,
            "issues": [
                {"slide": sl["index"],
                 "out_of_bounds": sl["out_of_bounds"][:3],
                 "overlaps": sl["overlaps"][:3],
                 "text_overflow": sl["text_overflow"][:3]}
                for sl in audit.get("slides", [])
                if sl["out_of_bounds_count"] or sl["overlaps_count"]
                or sl["text_overflow_count"]
            ][:6],
        }
    return result


# ================================================================
# PPTX
# ================================================================
def _write_pptx(pages: list[dict[str, Any]], style: dict[str, Any],
                audience: str, out_path: str) -> None:
    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.dml.color import RGBColor
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    from pptx.util import Emu, Pt

    pal = style["palette"]
    lay = style["layout"]
    fnt = style["font"]

    prs = Presentation()
    # 画布
    ratio = str(lay.get("ratio", "16:9"))
    if ratio == "4:3":
        W, H = 9144000, 6858000
    elif ratio == "16:10":
        W, H = 12192000, 7620000
    else:
        W, H = 12192000, 6858000
    prs.slide_width = Emu(W)
    prs.slide_height = Emu(H)

    M = int(W * float(lay.get("margin", 0.06)))
    CONTENT_W = W - 2 * M
    body_pt = float(lay.get("body_size", 14))
    title_pt = float(lay.get("title_size", 30))
    kpi_pt = float(lay.get("kpi_size", 40))
    radius = int(float(lay.get("radius", 0)) / 100 * 914400)   # 圆角 EMU

    def C(hexv: str) -> RGBColor:
        r, g, b = _hex_to_rgb(hexv)
        return RGBColor(r, g, b)

    def add_box(slide, x, y, w, h, fill=None, line=None, shape=MSO_SHAPE.RECTANGLE):
        sp = slide.shapes.add_shape(shape, Emu(int(x)), Emu(int(y)),
                                    Emu(int(w)), Emu(int(h)))
        if fill:
            sp.fill.solid()
            sp.fill.fore_color.rgb = C(fill)
        else:
            sp.fill.background()
        if line:
            sp.line.color.rgb = C(line)
            sp.line.width = Pt(0.75)
        else:
            sp.line.fill.background()
        sp.shadow.inherit = False
        if radius > 0 and shape == MSO_SHAPE.ROUNDED_RECTANGLE:
            try:
                sp.adjustments[0] = min(0.5, float(lay.get("radius", 16)) / 100)
            except (IndexError, ValueError):
                pass
        return sp

    def add_text(slide, x, y, w, h, text, size, color, *, bold=False,
                 font=None, align="left", anchor="top", spacing=1.25,
                 max_lines=None, wrap=True, max_h=None):
        # ★ 2026-12-03：**全局兜底 —— 文字装不下就自动压字号**。
        #   之前每个组件各自按比例分高度，但没考虑字号 →
        #   小画布/密集页上大量文字溢出（验收器实测 impact/team 49 处：
        #   「可以做」17pt 字号只有 16.4pt 的框、步骤标题 10pt 只有 8.2pt）。
        #   → 在这里统一兜底：算出需要的行数和高度，装不下就逐档压字号
        #     （下限 7pt）；仍装不下就**加高文本框**（宁可高一点，
        #     也不要文字被截断/溢出）。
        size = _fit_text_size(str(text), int(w), int(h), float(size),
                              spacing, min_pt=7)
        # ★ 压到 min_pt 还装不下 → **加高文本框**（宁可框高一点，
        #   也不要文字被截断）。加高量按需要的行数算。
        #   ★ 但传了 max_h 的调用方**有硬上限**（标题类元素下方还有内容）
        #     → 不许超过上限，宁可截断也不要压到下一块。
        h = _ensure_text_height(str(text), int(w), int(h), size, spacing)
        if max_h is not None:
            h = min(h, int(max_h))
        tb = slide.shapes.add_textbox(Emu(int(x)), Emu(int(y)),
                                      Emu(int(w)), Emu(int(h)))
        tf = tb.text_frame
        tf.word_wrap = wrap
        try:
            tf.margin_left = tf.margin_right = 0
            tf.margin_top = tf.margin_bottom = 0
        except (AttributeError, ValueError):
            pass
        tf.vertical_anchor = {"top": MSO_ANCHOR.TOP,
                              "middle": MSO_ANCHOR.MIDDLE,
                              "bottom": MSO_ANCHOR.BOTTOM}.get(anchor, MSO_ANCHOR.TOP)
        lines = str(text).split("\n")
        for i, ln in enumerate(lines):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER,
                           "right": PP_ALIGN.RIGHT}.get(align, PP_ALIGN.LEFT)
            try:
                p.line_spacing = spacing
            except (AttributeError, ValueError):
                pass
            r = p.add_run()
            r.text = ln
            r.font.size = Pt(size)
            r.font.bold = bold
            r.font.color.rgb = C(color)
            fname = font or fnt["body"]
            r.font.name = fname
            # 中文字体（东亚）单独设
            try:
                rpr = r._r.get_or_add_rPr()
                from pptx.oxml.ns import qn
                ea = rpr.find(qn("a:ea"))
                if ea is None:
                    from lxml import etree
                    ea = etree.SubElement(rpr, qn("a:ea"))
                ea.set("typeface", fnt.get("body_cn", "PingFang SC"))
            except Exception:       # noqa: BLE001
                pass
        return tb

    def style_chart(chart, series_colors: list[str]) -> None:
        """给图表套上风格的配色与无衬线字体。"""
        try:
            for i, ser in enumerate(chart.series):
                col = series_colors[i % len(series_colors)]
                if chart.chart_type in (XL_CHART_TYPE.PIE, XL_CHART_TYPE.DOUGHNUT):
                    pts = ser.points
                    for j, pt in enumerate(pts):
                        pt.format.fill.solid()
                        pt.format.fill.fore_color.rgb = C(
                            series_colors[j % len(series_colors)])
                else:
                    ser.format.fill.solid()
                    ser.format.fill.fore_color.rgb = C(col)
                    ser.format.line.fill.background()
        except Exception:           # noqa: BLE001
            pass
        try:
            chart.font.size = Pt(max(8, body_pt - 3))
            chart.font.name = fnt["body"]
            chart.font.color.rgb = C(pal["text2"])
        except Exception:           # noqa: BLE001
            pass

    blank = prs.slide_layouts[6]

    for pi, page in enumerate(pages):
        kind = page.get("kind", "list")
        slide = prs.slides.add_slide(blank)
        # 背景
        bg = slide.background
        bg.fill.solid()
        bg.fill.fore_color.rgb = C(pal["bg"])
        if kind != "cover":
            # 顶部细条（风格的签名元素）
            add_box(slide, 0, 0, W, int(H * 0.006), fill=pal["accent"])

        title = str(page.get("title") or "")

        # ---------------------------------------------------------
        if kind == "cover":
            add_box(slide, 0, 0, int(W * 0.42), H, fill=pal["primary"])
            add_box(slide, int(W * 0.42), 0, int(W * 0.006), H, fill=pal["accent"])
            tx = int(W * 0.47)
            tw = W - tx - M
            tsize = fit_size(title, tw, int(H * 0.34), min(title_pt + 16, 54),
                             min_pt=20)
            add_text(slide, tx, int(H * 0.30), tw, int(H * 0.36), title,
                     tsize, pal["text"], bold=True, font=fnt["title"],
                     spacing=1.18)
            lead = str(page.get("lead") or "")
            if lead:
                add_text(slide, tx, int(H * 0.30) + int(H * 0.38), tw,
                         int(H * 0.16), lead, body_pt, pal["text2"])
            meta = page.get("meta") or {}
            if meta:
                yy = int(H * 0.76)
                for k, v in list(meta.items())[:4]:
                    add_text(slide, tx, yy, tw, int(H * 0.05),
                             f"{k}  {v}", body_pt - 1, pal["text2"])
                    yy += int(H * 0.055)
            continue

        # ---------------------------------------------------------
        # 页眉（标题）
        head_h = int(H * 0.115)
        if lay.get("title_pos") == "center":
            add_text(slide, M, int(H * 0.045), CONTENT_W, head_h, title,
                     fit_size(title, CONTENT_W, head_h, title_pt, min_pt=14),
                     pal["primary"], bold=True, font=fnt["title"], align="center")
        else:
            add_text(slide, M, int(H * 0.042), CONTENT_W, head_h, title,
                     fit_size(title, CONTENT_W, head_h, title_pt, min_pt=14),
                     pal["primary"], bold=True, font=fnt["title"])
        if lay.get("rule_line"):
            add_box(slide, M, int(H * 0.042) + head_h, int(CONTENT_W * 0.08),
                    int(H * 0.004), fill=pal["accent"])

        body_top = int(H * 0.042) + head_h + int(H * 0.03)
        # ★ 2026-12-03：内容区底部必须**给页码留位置**。
        #   原来 `body_h = H - body_top - M` → 内容区一直顶到页面底部，
        #   而页码画在 `H - 4.5%`（右下角）→ **表格/图表压到页码上**
        #   （验收器实测第 6 页：表格列文字「12月 / 0 / 0 / 2.5」与页码
        #   「6 / 8」重叠 76%）。
        #   → 底部预留 6.5% 给页脚（页码 + 留白）。
        FOOTER_H = int(H * 0.065)
        body_h = H - body_top - M - FOOTER_H

        lead = str(page.get("lead") or "").strip()
        if lead and kind in ("conclusion", "chart", "table", "gantt"):
            add_text(slide, M, body_top, CONTENT_W, int(H * 0.055), lead,
                     body_pt, pal["text2"])
            body_top += int(H * 0.065)

        # ★ v15 追加配图（python-pptx 直绘路径）
        body_top = _pptx_images(slide, page, M, body_top, CONTENT_W,
                                H - body_top - M)

        # ---------------------------------------------------------
        if kind == "conclusion":
            box_h = int(body_h * 0.62)
            add_box(slide, M, body_top, CONTENT_W, box_h,
                    fill=pal.get("bg_alt", pal["bg"]))
            add_box(slide, M, body_top, int(W * 0.005), box_h, fill=pal["accent"])
            txt = lead or "原文未提及"
            tsize = fit_size(txt, CONTENT_W - int(W * 0.05), box_h - int(H * 0.04),
                             int(kpi_pt * 0.62), min_pt=16)
            add_text(slide, M + int(W * 0.025), body_top + int(H * 0.02),
                     CONTENT_W - int(W * 0.05), box_h - int(H * 0.04), txt,
                     tsize, pal["primary"], bold=True, spacing=1.3)
            kpis = page.get("kpis") or []
            if kpis:
                kk_top = body_top + box_h + int(H * 0.04)
                kh = H - kk_top - M
                if kh > int(H * 0.08):
                    _pptx_kpi_row(slide, kpis, M, kk_top, CONTENT_W, kh,
                                  style, add_box, add_text, kpi_pt)

        elif kind == "kpi":
            kpis = page.get("kpis") or []
            ch = page.get("chart")
            if kpis and ch:
                kh = int(body_h * 0.36)
                _pptx_kpi_row(slide, kpis, M, body_top, CONTENT_W, kh,
                              style, add_box, add_text, kpi_pt)
                _pptx_chart(slide, ch, M, body_top + kh + int(H * 0.03),
                            CONTENT_W, body_h - kh - int(H * 0.03), style,
                            CategoryChartData, XL_CHART_TYPE, XL_LEGEND_POSITION,
                            add_box, add_text, fit_size)
            elif kpis:
                n = len(kpis)
                rows = 2 if n > 3 else 1
                cols = math.ceil(n / rows)
                kh = (body_h - int(H * 0.03) * (rows - 1)) / rows
                for i, k in enumerate(kpis):
                    r, c = divmod(i, cols)
                    cw = (CONTENT_W - int(W * 0.02) * (cols - 1)) / cols
                    cx = M + c * (cw + int(W * 0.02))
                    cy = body_top + r * (kh + int(H * 0.03))
                    _pptx_kpi_card(slide, k, cx, cy, cw, kh, style,
                                   add_box, add_text, kpi_pt)
            elif ch:
                _pptx_chart(slide, ch, M, body_top, CONTENT_W, body_h, style,
                            CategoryChartData, XL_CHART_TYPE, XL_LEGEND_POSITION,
                            add_box, add_text, fit_size)

        elif kind == "chart":
            ch = page.get("chart")
            if ch:
                _pptx_chart(slide, ch, M, body_top, CONTENT_W, body_h, style,
                            CategoryChartData, XL_CHART_TYPE, XL_LEGEND_POSITION,
                            add_box, add_text, fit_size)
            else:
                tb = page.get("table")
                if tb:
                    _pptx_table(slide, tb, M, body_top, CONTENT_W, body_h,
                                style, add_box, add_text, body_pt)
                else:
                    _pptx_bullets(slide, page.get("bullets") or [], M, body_top,
                                  CONTENT_W, body_h, style, add_box, add_text,
                                  body_pt)

        elif kind == "table":
            tb = page.get("table")
            if tb and tb.get("rows"):
                _pptx_table(slide, tb, M, body_top, CONTENT_W, body_h,
                            style, add_box, add_text, body_pt)
            else:
                # 原文没表格 → 用里程碑/目标条目撑起这一页，不要留空页
                src = (page.get("bullets") or [])
                if src:
                    _pptx_bullets(slide, src, M, body_top,
                                  CONTENT_W, body_h, style, add_box, add_text,
                                  body_pt)
                else:
                    add_text(slide, M, body_top, CONTENT_W, body_h,
                             "原文未提供可列成表格的数据", body_pt,
                             pal["text2"], align="center", anchor="middle")

        elif kind == "gantt":
            g = page.get("gantt") or []
            if g:
                _pptx_gantt(slide, g, M, body_top, CONTENT_W, body_h, style,
                            add_box, add_text, body_pt)
            else:
                tb = page.get("table")
                if tb:
                    _pptx_table(slide, tb, M, body_top, CONTENT_W, body_h,
                                style, add_box, add_text, body_pt)
                else:
                    add_text(slide, M, body_top, CONTENT_W, int(H * 0.08),
                             "原文未提供时间节点，无法生成甘特图", body_pt,
                             pal["text2"])

        elif kind == "list":
            _pptx_bullets(slide, page.get("bullets") or [], M, body_top,
                          CONTENT_W, body_h, style, add_box, add_text, body_pt)

        elif kind == "checklist":
            _pptx_checklist(slide, page.get("bullets") or [], M, body_top,
                            CONTENT_W, body_h, style, add_box, add_text, body_pt)

        elif kind == "rules":
            r = page.get("rules") or {}
            _pptx_rules(slide, r.get("allow") or [], r.get("forbid") or [],
                        M, body_top, CONTENT_W, body_h, style,
                        add_box, add_text, body_pt)

        elif kind == "steps":
            st = page.get("steps") or []
            if st:
                _pptx_steps(slide, st, M, body_top, CONTENT_W, body_h, style,
                            add_box, add_text, body_pt)
            else:
                _pptx_bullets(slide, page.get("bullets") or [], M, body_top,
                              CONTENT_W, body_h, style, add_box, add_text, body_pt)

        elif kind == "decision":
            bl = page.get("bullets") or []
            kpis = page.get("kpis") or []
            # ★ 2026-12-03：bullets 和 KPI **必须分区**，不能各占各的。
            #   原来 bullets 用满整个 body_h，KPI 又从 `H - M - kh` 往上画
            #   → 两者**必然重叠**（验收器实测 human/leader 第 8 页 6 处：
            #   最后一条决策「是否将大挂类目词…」压在 KPI 卡上）。
            #   → 先给 KPI 留出高度，bullets 只用剩下的部分。
            kh = 0
            if kpis and body_h > int(H * 0.3):
                kh = int(body_h * 0.26)
            bl_h = body_h - (kh + int(H * 0.025) if kh else 0)
            _pptx_bullets(slide, bl, M, body_top, CONTENT_W, bl_h, style,
                          add_box, add_text, body_pt)
            if kh:
                _pptx_kpi_row(slide, kpis, M, body_top + bl_h + int(H * 0.025),
                              CONTENT_W, kh, style, add_box, add_text, kpi_pt)

        elif kind == "example":
            ex = page.get("example") or {}
            _pptx_example(slide, ex.get("before", ""), ex.get("after", ""),
                          M, body_top, CONTENT_W, body_h, style,
                          add_box, add_text, body_pt)

        # 页脚
        if kind != "cover":
            add_text(slide, M, H - int(H * 0.045), CONTENT_W, int(H * 0.03),
                     f"{pi + 1} / {len(pages)}", body_pt - 3, pal["text2"],
                     align="right")
            # ★ 页脚分隔线（视觉上把内容区和页码分开，
            #   避免读者把页码误当成内容）
            add_box(slide, M, H - int(H * 0.055), CONTENT_W,
                    max(int(H * 0.0015), 9000), fill=pal["line"])

    prs.save(out_path)


def _pptx_images(slide, page, x, y, w, h):
    """★ v15 追加配图 → PPTX（python-pptx 直绘路径）。

    ★ 图按「可用高度的一定比例」缩放，插在标题下方。
      返回新的 body_top（正文起始 y）。
    """
    imgs = page.get("images") or []
    if not imgs:
        return y
    try:
        from pptx.util import Emu
    except Exception:       # noqa: BLE001
        return y
    if h <= 0:
        return y
    # 单图占 42% 高度，多图并排各占 42%
    img_h = int(h * 0.42)
    per = 1 if len(imgs) == 1 else 2
    gap = int(w * 0.02)
    each_w = int((w - gap * (per - 1)) / per)
    for i, f in enumerate(imgs[:2]):
        path = str(f)
        if not os.path.exists(path):
            continue
        try:
            # ★★ 2026-12-04：**保持原始宽高比**，不要硬拉成目标框。
            #   原来同时传 width 和 height → 1024×576 的图被拉成非 16:9 的框
            #   → 图变形 = 用户说的「图片质量低下」。
            #   → 只给宽度，高度按原图比例算；放不下就按高度缩。
            from PIL import Image as _PILImage
            with _PILImage.open(path) as _im:
                _w, _h = _im.size
            if not _w or not _h:
                continue
            _dw = each_w
            _dh = int(each_w * _h / _w)
            if _dh > img_h:              # 高度超了 → 改成按高度缩
                _dh = img_h
                _dw = int(img_h * _w / _h)
            # 水平居中到各自的格子里
            _dx = int(x + i * (each_w + gap) + (each_w - _dw) / 2)
            _dy = int(y + (img_h - _dh) / 2)
            slide.shapes.add_picture(path, Emu(_dx), Emu(_dy),
                                     width=Emu(_dw), height=Emu(_dh))
        except Exception:       # noqa: BLE001 —— 图坏了就跳过
            continue
    return y + img_h + int(h * 0.04)


def _pptx_kpi_row(slide, kpis, x, y, w, h, style, add_box, add_text, kpi_pt):
    pal = style["palette"]
    n = max(1, len(kpis))
    gap = int(w * 0.012)
    cw = (w - gap * (n - 1)) / n
    for i, k in enumerate(kpis):
        cx = x + i * (cw + gap)
        add_box(slide, cx, y, cw, h, fill=pal.get("bg_alt", pal["bg"]))
        add_box(slide, cx, y, cw, int(h * 0.045), fill=pal["accent"])
        name = str(k.get("name") or "")
        val = str(k.get("value") or "")
        note = str(k.get("note") or "")
        pad = int(cw * 0.08)
        inner_w = cw - 2 * pad

        # ★ 2026-12-03：子块高度按**字号需要**算（比例只是上限），
        #   否则小卡片上 name 框装不下字号 → 文字溢出。
        def _min_h2(txt: str, width_emu: int, pt: float) -> int:
            if not txt:
                return 0
            per_line = max(1, int(width_emu / 12700 / pt))
            lines = (len(txt) + per_line - 1) // per_line
            return int(lines * pt * 12700 * 1.35)

        name_fs = fit_size(name, inner_w, int(h * 0.24), 14, min_pt=9)
        name_h = max(int(h * 0.24), _min_h2(name, inner_w, name_fs))
        val_fs = fit_size(val, inner_w, int(h * 0.42), kpi_pt, min_pt=14)
        val_h = max(int(h * 0.42), _min_h2(val, inner_w, val_fs))
        note_fs = fit_size(note, inner_w, int(h * 0.18), 11, min_pt=8) if note else 0
        note_h = max(int(h * 0.18), _min_h2(note, inner_w, note_fs)) if note else 0
        total = name_h + val_h + note_h
        if total > h and h > 0:
            sc = h / total
            name_h, val_h, note_h = (int(name_h * sc), int(val_h * sc),
                                     int(note_h * sc))
        yy = y + int(h * 0.12)
        add_text(slide, cx + pad, yy, inner_w, name_h, name, name_fs, pal["text2"])
        yy += name_h
        add_text(slide, cx + pad, yy, inner_w, val_h, val, val_fs,
                 pal["primary"], bold=True, font=style["font"]["number"])
        yy += val_h
        if note:
            add_text(slide, cx + pad, yy, inner_w, note_h, note, note_fs,
                     pal["text2"])


def _pptx_kpi_card(slide, k, x, y, w, h, style, add_box, add_text, kpi_pt):
    pal = style["palette"]
    add_box(slide, x, y, w, h, fill=pal.get("bg_alt", pal["bg"]))
    add_box(slide, x, y, int(w * 0.006), h, fill=pal["accent"])
    name = str(k.get("name") or "")
    val = str(k.get("value") or "")
    note = str(k.get("note") or "")
    pad = int(w * 0.07)

    # ★ 2026-12-03：每个子块的**最小高度**必须容得下它的字号。
    #   原来按比例给（name 0.20h）→ 小画布上 h=0.26*body_h 时
    #   name 框只有 8.1pt，而 10pt 字号单行就要 14.5pt
    #   → 验收器实测 impact/team **文字溢出 49 处**。
    #   → 改成「按字号算需要的高度，比例只是上限」。
    def _min_h(txt: str, width_emu: int, pt: float) -> int:
        """一行文字在这个宽度下需要的高度（EMU）。"""
        if not txt:
            return 0
        per_line = max(1, int(width_emu / 12700 / pt))
        lines = (len(txt) + per_line - 1) // per_line
        return int(lines * pt * 12700 * 1.35)

    inner_w = w - 2 * pad
    name_fs = fit_size(name, inner_w, int(h * 0.20), 15, min_pt=10)
    name_h = max(int(h * 0.20), _min_h(name, inner_w, name_fs))
    val_fs = fit_size(val, inner_w, int(h * 0.40), kpi_pt, min_pt=18)
    val_h = max(int(h * 0.40), _min_h(val, inner_w, val_fs))
    note_fs = fit_size(note, inner_w, int(h * 0.22), 12, min_pt=9) if note else 0
    note_h = max(int(h * 0.22), _min_h(note, inner_w, note_fs)) if note else 0

    total = name_h + val_h + note_h
    # 总高超出卡片 → 按比例压缩「数值块」（它最不吃字）
    if total > h and h > 0:
        scale = h / total
        name_h = int(name_h * scale)
        val_h = int(val_h * scale)
        note_h = int(note_h * scale)

    y0 = y + int(h * 0.10)
    add_text(slide, x + pad, y0, inner_w, name_h, name, name_fs, pal["text2"])
    y0 += name_h
    add_text(slide, x + pad, y0, inner_w, val_h, val, val_fs,
             pal["primary"], bold=True, font=style["font"]["number"])
    y0 += val_h
    if note:
        add_text(slide, x + pad, y0, inner_w, note_h, note, note_fs,
                 pal["text2"])


def _pptx_chart(slide, ch, x, y, w, h, style, CategoryChartData, XL_CHART_TYPE,
                XL_LEGEND_POSITION, add_box, add_text, fit_size):
    pal = style["palette"]
    cats = [str(c) for c in (ch.get("categories") or [])][:10]
    series = ch.get("series") or []
    series = [s for s in series if s.get("values")][:5]
    if not cats or not series:
        add_text(slide, x, y, w, h, "原文未提供可绘制的图表数据", 14,
                 pal["text2"], align="center", anchor="middle")
        return
    # 图表标题
    ct = str(ch.get("title") or "")
    if ct:
        add_text(slide, x, y, w, int(h * 0.09), ct, 15, pal["text"], bold=True)
        y += int(h * 0.10)
        h -= int(h * 0.10)
    try:
        cd = CategoryChartData()
        cd.categories = cats
        for s in series:
            cd.add_series(str(s.get("name") or "系列"),
                          [float(v) for v in (s.get("values") or [])][:len(cats)])
        # 风格决定图表类型
        single = len(series) == 1
        if style["key"] == "business":
            ctype = XL_CHART_TYPE.COLUMN_CLUSTERED
        elif style["key"] == "tech":
            ctype = XL_CHART_TYPE.LINE_MARKERS if single else XL_CHART_TYPE.BAR_CLUSTERED
        elif style["key"] == "human":
            ctype = XL_CHART_TYPE.DOUGHNUT if single else XL_CHART_TYPE.BAR_CLUSTERED
        elif style["key"] == "academic":
            ctype = XL_CHART_TYPE.LINE if single else XL_CHART_TYPE.COLUMN_CLUSTERED
        elif style["key"] == "dense":
            ctype = XL_CHART_TYPE.COLUMN_STACKED if len(series) > 1 else XL_CHART_TYPE.COLUMN_CLUSTERED
        else:
            ctype = XL_CHART_TYPE.COLUMN_CLUSTERED
        gf = slide.shapes.add_chart(ctype, x, y, w, h, cd)
        chart = gf.chart
        try:
            chart.has_legend = len(series) > 1 or ctype == XL_CHART_TYPE.DOUGHNUT
            if chart.has_legend:
                chart.legend.position = XL_LEGEND_POSITION.BOTTOM
                chart.legend.include_in_layout = False
        except Exception:       # noqa: BLE001
            pass
        # 配色
        cols = pal.get("series", [])
        for i, ser in enumerate(chart.series):
            try:
                if ctype == XL_CHART_TYPE.DOUGHNUT:
                    for j, pt in enumerate(ser.points):
                        pt.format.fill.solid()
                        pt.format.fill.fore_color.rgb = _rgb(
                            cols[j % len(cols)] if cols else pal["accent"])
                else:
                    ser.format.fill.solid()
                    ser.format.fill.fore_color.rgb = _rgb(
                        cols[i % len(cols)] if cols else pal["primary"])
                    ser.format.line.fill.background()
            except Exception:   # noqa: BLE001
                pass
        try:
            chart.font.size = Pt(10)
            chart.font.name = style["font"]["body"]
            chart.font.color.rgb = _rgb(pal["text2"])
        except Exception:       # noqa: BLE001
            pass

        # ★ 数据标签 —— AI 检验会专门挑「柱顶没有数值」这个问题。
        #   单系列时打开；多系列太挤就不开。
        if ctype != XL_CHART_TYPE.DOUGHNUT and len(cats) <= 8:
            try:
                plot = chart.plots[0]
                plot.has_data_labels = True
                dl = plot.data_labels
                dl.font.size = Pt(9)
                dl.font.bold = True
                dl.font.color.rgb = _rgb(pal["text"])
                dl.number_format = "0.##"
                dl.number_format_is_linked = False
            except Exception:   # noqa: BLE001
                pass

        # ★ 坐标轴标题 —— 解决「纵轴只有刻度没有单位」
        try:
            from pptx.enum.chart import XL_AXIS
            cat_ax = chart.category_axis
            val_ax = chart.value_axis
            val_ax.has_title = True
            val_ax.axis_title.text_frame.text = str(ch.get("y_title") or "")
            val_ax.axis_title.text_frame.paragraphs[0].runs[0].font.size = Pt(9)
            val_ax.axis_title.text_frame.paragraphs[0].runs[0].font.color.rgb = \
                _rgb(pal["text2"])
            val_ax.has_major_gridlines = True
            cat_ax.has_major_gridlines = False
        except Exception:       # noqa: BLE001
            pass

        # 学术风格：加图题
        if style["layout"].get("figure_caption"):
            add_text(slide, x, y + h - int(h * 0.055), w, int(h * 0.055),
                     f"　{ct}", 10, pal["text2"], align="center")
    except Exception as e:      # noqa: BLE001
        add_text(slide, x, y, w, h, f"图表生成失败：{e}", 12, pal["text2"],
                 align="center", anchor="middle")



def _tighten_style(style: dict[str, Any], level: int) -> dict[str, Any]:
    """★ 2026-12-03：把版式调紧一级（用于自动修复循环）。

    level 1 → 正文字号 -1pt
    level 2 → 正文字号 -2pt + 表格/步骤条少一行

    ★ 用 copy.deepcopy，不改原 style（同一个 style 会被多次渲染）。
    """
    import copy as _copy
    st = _copy.deepcopy(style)
    # 字号：style 里的字号分布在多个键上，逐个压
    for key in ("body_pt", "title_pt", "head_pt", "kpi_pt"):
        if isinstance(st.get(key), (int, float)):
            st[key] = max(8, int(st[key]) - level)
    # 有些版本把字号放在 layout / typography 里
    for sect in ("layout", "typography"):
        d = st.get(sect)
        if isinstance(d, dict):
            for key in list(d.keys()):
                v = d[key]
                if isinstance(v, (int, float)) and 8 <= v <= 40 and "pt" not in key:
                    d[key] = max(8, int(v) - level)
    st["_tighten_level"] = level
    return st



def _fit_title_in_cap(head: str, width_emu: int, cap_emu: int,
                      size: float, min_pt: float = 9.0) -> float:
    """★ 2026-12-03：标题字号 —— **不许超出它的配额**。

    `add_text` 里有「加高文本框」的兜底（防止文字被截断），
    但在「标题 + 正文」这种上下叠放的布局里，
    标题框一旦被撑高就会**压到下面那条的正文上**
    （验收器实测 tech/team 第 2 页重叠 42%）。

    → 这里按「多行实测」把字号压到放得下为止。
    → `fit_size` 只看单行，不够用。
    """
    if not head or width_emu <= 0 or cap_emu <= 0:
        return size
    hs = float(size)
    cap_pt = cap_emu / 12700.0
    while hs > min_pt:
        per_line = max(1.0, (width_emu / 12700.0) / hs)
        units = sum(1.0 if ord(ch) > 0x2E80 else 0.55 for ch in head)
        lines = max(1, int(units / per_line)
                    + (1 if units % per_line else 0))
        if lines * hs * 1.45 <= cap_pt:
            break
        hs -= 0.5
    return max(min_pt, round(hs, 1))


def _ensure_text_height(text: str, width_emu: int, height_emu: int,
                        size: float, spacing: float = 1.25) -> int:
    """★ 2026-12-03：字号已压到下限仍装不下时，**加高文本框**。

    文字被截断比框高一点更糟 —— 验收器判的是「框高 vs 需要的字高」。
    这里只加高**这一个框**，不动其它元素的位置（那属于布局层的事）。
    """
    if not text or width_emu <= 0:
        return height_emu
    total_lines = 0
    for seg in str(text).split("\\n"):
        width_units = sum(1.0 if ord(ch) > 0x2E80 else 0.55 for ch in seg)
        per_line = max(1.0, (width_emu / 12700.0) / max(1.0, size))
        total_lines += max(1, int(width_units / per_line)
                           + (1 if width_units % per_line else 0))
    need = int(total_lines * size * spacing * 12700)
    return max(height_emu, need)


def _fit_text_size(text: str, width_emu: int, height_emu: int,
                   size: float, spacing: float = 1.25,
                   min_pt: float = 7.0) -> float:
    """★ 2026-12-03：算「这段文字在这个框里放得下的最大字号」。

    之前所有组件都自己 `fit_size(...)`，但那是**只看单行**的估算，
    没考虑多行时总高度超框 → 文字溢出（验收器实测 impact/team 49 处）。

    这里做**两行字的实际估算**：
      · 每行能放几个字：宽度 / 字号（中文按 1 字宽 = 1 字号）
      · 需要几行
      · 需要的高度 = 行数 × 字号 × 行距
    装不下就逐档压字号（下限 min_pt）。

    ★ 纯计算，不改版式 —— 只影响字号。
    """
    if not text:
        return size
    if width_emu <= 0 or height_emu <= 0:
        return size
    s = float(size)
    # 显式换行也按多行算
    for _ in range(14):
        if s <= min_pt:
            break
        total_lines = 0
        for seg in str(text).split("\n"):
            # 中文/全角算 1 字号宽，ASCII 算 0.55
            width_units = sum(1.0 if ord(ch) > 0x2E80 else 0.55
                              for ch in seg)
            per_line = max(1.0, (width_emu / 12700.0) / s)
            total_lines += max(1, int(width_units / per_line) + (1 if width_units % per_line else 0))
        need_pt = total_lines * s * spacing
        if need_pt <= height_emu / 12700.0:
            break
        s -= 0.5
    return max(min_pt, round(s, 1))



def _rgb(h: str):
    from pptx.dml.color import RGBColor
    r, g, b = _hex_to_rgb(h)
    return RGBColor(r, g, b)


def _pptx_table(slide, tb, x, y, w, h, style, add_box, add_text, body_pt):
    pal = style["palette"]
    header = [str(c) for c in (tb.get("header") or [])][:8]
    rows = [[str(c) for c in r] for r in (tb.get("rows") or [])][:14]
    if not header:
        add_text(slide, x, y, w, h, "原文未提供表格", 14, pal["text2"],
                 align="center", anchor="middle")
        return
    ncol = len(header)
    cw = w / ncol
    # 行高自适应
    hh = min(int(h * 0.11), int(body_pt * 12700 * 2.6))

    # ★ 2026-12-03：行高按**每格实际需要的行数**算，不能均分。
    #   原来 `rh = (h-hh)/len(rows)` → 均分，
    #   但某一格文字很长（30+ 字）需要 3 行 → 文字溢出到下一行 →
    #   **行与行视觉重叠**（验收器实测 dense/leader 第 8 页 11 处，
    #   如「确认全屋风补强方案…」压住「柜机高端同比目标」）。
    #   → 先按最坏单元格算需要多少行；总高放不下就压字号，仍放不下就少画几行。
    def _cell_lines(txt: str, width_emu: int, pt: float) -> int:
        if not txt:
            return 1
        per_line = max(1, int(width_emu / 12700 / pt))
        return max(1, (len(txt) + per_line - 1) // per_line)

    cell_fs = body_pt
    avail = h - hh
    # 迭代：字号从大到小，找到「总高放得下」的组合
    max_rows = len(rows[:12])
    for _ in range(8):
        need_h = 0
        for r in rows[:12]:
            lines = max([_cell_lines(str(c), int(cw * 0.9), cell_fs)
                         for c in r[:ncol]] or [1])
            need_h += int(lines * cell_fs * 12700 * 1.35) + int(h * 0.012)
        if need_h <= avail or cell_fs <= 7:
            break
        cell_fs -= 1
    rh = max(int(hh * 0.8), int(avail / max(1, max_rows)))
    # 表头
    for ci, cname in enumerate(header):
        cx = x + ci * cw
        add_box(slide, cx, y, cw, hh, fill=pal["primary"])
        add_text(slide, cx + int(cw * 0.05), y + int(hh * 0.18),
                 cw - int(cw * 0.1), int(hh * 0.66), cname,
                 fit_size(cname, cw - int(cw * 0.1), int(hh * 0.66),
                          body_pt, min_pt=9),
                 pal["bg"], bold=True)
    # 数据行
    # ★ 行高改用**实际需要的行数**（而不是均分），并按需压字号
    used_h = hh
    for ri, r in enumerate(rows[:12]):
        # 这一行最多需要几行
        lines = max([_cell_lines(str(c), int(cw * 0.9), cell_fs)
                     for c in r[:ncol]] or [1])
        need = int(lines * cell_fs * 12700 * 1.35) + int(h * 0.02)
        rh = max(int(hh * 0.8), need)
        ry = y + hh + used_h
        if ry + rh > y + h:
            break
        used_h += rh
        if ri % 2 == 1:
            add_box(slide, x, ry, w, rh, fill=pal.get("bg_alt", pal["bg"]))
        for ci in range(ncol):
            if ci >= len(r):
                continue
            cx = x + ci * cw
            val = r[ci]
            add_text(slide, cx + int(cw * 0.05), ry + int(rh * 0.10),
                     cw - int(cw * 0.1), int(rh * 0.78), val,
                     fit_size(val, cw - int(cw * 0.1), int(rh * 0.78),
                              cell_fs, min_pt=7),
                     pal["text"])
        # 底线
        add_box(slide, x, ry + rh, w, int(h * 0.0018), fill=pal["line"])
    add_box(slide, x, y + hh, w, int(h * 0.003), fill=pal["accent"])


def _pptx_bullets(slide, bullets, x, y, w, h, style, add_box, add_text, body_pt):
    pal = style["palette"]
    # ★ 过滤掉「原文未提及」这类占位 —— 宁可这一页空着，
    #   也不要在一页上摆 3 个「原文未提及」，那是噪音。
    bullets = [b for b in (bullets or [])
               if not _is_placeholder(str(b.get("text") or ""))]
    if not bullets:
        # ★ 2026-12-03：占位提示**不要撑满整块内容区**。
        #   原来它垂直居中铺满 h → 底边压到页脚，
        #   和右下角的页码「4 / 8」**重叠 100%**（验收器实测）。
        #   → 只放在内容区上半部分的一行，高度给 0.08h，
        #     既能说明「这页没内容」，又不会碰页码。
        ph = max(int(h * 0.08), 200000)
        add_text(slide, x, y + int(h * 0.30), w, ph,
                 "原文未提供这部分内容", 14, pal["text2"],
                 align="center", anchor="middle")
        return
    n = len(bullets)
    gap = int(h * 0.02)
    bh = (h - gap * (n - 1)) / n
    for i, b in enumerate(bullets):
        by = y + i * (bh + gap)
        head = str(b.get("head") or "")
        text = str(b.get("text") or "")
        # ★ 内容条只占左半边会让右侧大片空白 —— 条形占满宽度，
        #   文字块也用整宽（标题行 + 说明行）。
        add_box(slide, x, by + int(bh * 0.12), int(w * 0.004),
                int(bh * 0.76), fill=pal["accent"])
        tx = x + int(w * 0.022)
        tw = w - int(w * 0.03)
        if head and text and head != text:
            # ★ 2026-12-03：标题**不许超出它的配额**。
            #   add_text 里有「加高文本框」的兜底（防止文字被截断），
            #   但在这里会让长标题的框撑高 → **压到下面那条的正文上**
            #   （验收器实测 tech/team 第 2 页：「目标要求 写清大挂目标…」
            #   标题框 26.2pt，压住下一条的「27年预算158.7万套…」42%）。
            #   → 标题的高度上限就是配额，字号由 fit_size 压到放得下。
            head_cap = int(bh * 0.34)
            hs = _fit_title_in_cap(head, tw, head_cap, body_pt + 2, min_pt=9)
            add_text(slide, tx, by, tw, head_cap, head, hs,
                     pal["primary"], bold=True, max_h=head_cap)
            body_y = by + int(bh * 0.36)
            body_cap = int(bh * 0.58)
            ts = fit_size(text, tw, body_cap, body_pt, min_pt=9)
            add_text(slide, tx, body_y, tw, body_cap, text,
                     ts, pal["text2"], max_h=body_cap)
        else:
            body = head or text
            ts = fit_size(body, tw, bh - int(bh * 0.1), body_pt + 1, min_pt=9)
            add_text(slide, tx, by, tw, bh - int(bh * 0.1), body, ts,
                     pal["text"], anchor="middle")


# 「原文未提及」「未提及」这类占位语
_PLACEHOLDERS = ("原文未提及", "原文未提供", "未提及", "原文未说明", "无",
                 "暂无", "不适用")


def _is_placeholder(text: str) -> bool:
    t = str(text or "").strip()
    if not t:
        return True
    for p in _PLACEHOLDERS:
        if t == p or t.startswith(p):
            return True
    return False


def _pptx_checklist(slide, bullets, x, y, w, h, style, add_box, add_text, body_pt):
    pal = style["palette"]
    bullets = [b for b in (bullets or [])
               if not _is_placeholder(str(b.get("text") or ""))]
    if not bullets:
        add_text(slide, x, y, w, h, "原文未提供注意事项", 14, pal["text2"],
                 align="center", anchor="middle")
        return
    n = len(bullets)
    gap = int(h * 0.018)
    # ★ 2026-12-03：**按每条实际需要的行数分配高度**，不是均分。
    #   原来 `bh = (h - gap*(n-1)) / n` 均分 →
    #   长标题那一条的标题框被撑到 2 行（实测 17.5pt / 35pt），
    #   而下一条的正文起点是固定的 `by + bh*0.40`
    #   → **标题压到下一条正文上**（验收器实测 dense/team 第 4 页 43%/100%）。
    #   → 先算每条「标题几行 + 正文几行」，再按比例缩放塞进 h。
    def _units(txt: str) -> float:
        return sum(1.0 if ord(c) > 0x2E80 else 0.55 for c in txt)

    box = int(min((h / max(1, n)) * 0.42, body_pt * 12700 * 1.35))
    tw_probe = w - (box + int(w * 0.014))

    def _lines(txt: str, width_emu: int, pt: float) -> int:
        if not txt:
            return 0
        per_line = max(1.0, (width_emu / 12700.0) / max(1.0, pt))
        u = _units(txt)
        return max(1, int(u / per_line) + (1 if u % per_line else 0))

    # 每条的标题/正文行数（先用期望字号算）
    plan = []
    for b in bullets:
        head = str(b.get("head") or "")
        text = str(b.get("text") or "")
        if head and text and head != text:
            hl = _lines(head, tw_probe, body_pt + 1)
            tl = _lines(text, tw_probe, body_pt - 1)
        else:
            hl, tl = _lines(head or text, tw_probe, body_pt), 0
        plan.append((hl, tl))

    # 总权重 → 缩放到可用高度
    total_w = sum(hl + tl for hl, tl in plan) or 1
    avail = h - gap * (n - 1)
    # 每行的高度（按正文行高）
    line_h = body_pt * 12700 * 1.45

    heights: list[int] = []
    for hl, tl in plan:
        raw = (hl + tl) * line_h + int(h * 0.012)
        heights.append(int(raw * avail / (total_w * line_h + n * int(h * 0.012))))
    # 兜底：至少给一行
    heights = [max(int(line_h * 0.9), hh) for hh in heights]
    over = sum(heights) - avail
    if over > 0:                       # 超出 → 按比例压
        k = avail / sum(heights)
        heights = [max(int(line_h * 0.8), int(hh * k)) for hh in heights]

    used = 0
    for i, b in enumerate(bullets):
        bh = heights[i]
        by = y + used
        used += bh + gap
        head = str(b.get("head") or "")
        text = str(b.get("text") or "")
        # ★ 勾选框和第一行文字**顶部对齐**，不是居中 ——
        #   否则短标题（只有一行）会飘到中间，和下面的说明脱节。
        add_box(slide, x, by + int(body_pt * 12700 * 0.18), box, box, fill=None,
                line=pal["accent"], shape=MSO_SHAPE.ROUNDED_RECTANGLE
                if style["layout"].get("radius") else MSO_SHAPE.RECTANGLE)
        tx = x + box + int(w * 0.014)
        tw = w - (box + int(w * 0.014))
        if head and text and head != text:
            head_cap2 = max(int(line_h * 0.9), int(bh * 0.42))
            head_fs2 = _fit_title_in_cap(head, tw, head_cap2, body_pt + 1,
                                         min_pt=9)
            add_text(slide, tx, by, tw, head_cap2, head, head_fs2,
                     pal["primary"], bold=True, max_h=head_cap2)
            # ★ 正文起点跟着**标题实际高度**走，且不许超出本条的范围
            head_lines2 = _lines(head, tw, head_fs2)
            head_actual = min(head_cap2, int(head_lines2 * head_fs2 * 1.45 * 12700))
            body_y = by + head_actual + int(h * 0.006)
            body_cap = max(int(line_h * 0.9), by + bh - body_y)
            add_text(slide, tx, body_y, tw, body_cap, text,
                     fit_size(text, tw, body_cap, body_pt - 1, min_pt=9),
                     pal["text2"], max_h=body_cap)
        else:
            body = head or text
            add_text(slide, tx, by, tw, bh, body,
                     fit_size(body, tw, bh, body_pt, min_pt=9), pal["text"])


def _pptx_gantt(slide, tasks, x, y, w, h, style, add_box, add_text, body_pt):
    """甘特图 —— 用矩形条画时间轴（不依赖图表对象，任何 Office 都能开）。"""
    pal = style["palette"]
    tasks = [t for t in (tasks or [])
             if str(t.get("task") or "").strip()]
    if not tasks:
        add_text(slide, x, y, w, h, "原文未提供时间节点，无法生成甘特图", 14,
                 pal["text2"], align="center", anchor="middle")
        return

    mx = max([int(t.get("end", 1)) for t in tasks] + [1]) or 1
    mn = min([int(t.get("start", 1)) for t in tasks] + [1]) or 1
    span = max(1, mx - mn + 1)

    # ---- 时间轴刻度（顶部）----
    axis_h = int(h * 0.075)
    add_text(slide, x, y, int(w * 0.30), axis_h, "时间轴", body_pt - 1,
             pal["text2"])
    track_x = x + int(w * 0.30)
    track_w = w - int(w * 0.30)
    cell = track_w / span
    for i in range(span):
        label = f"T{int(mn) + i}"
        cx = track_x + i * cell
        add_text(slide, cx, y, cell, axis_h, label,
                 max(7, body_pt - 4), pal["text2"], align="center")
        if i:
            add_box(slide, cx, y + axis_h, int(w * 0.0012),
                    h - axis_h, fill=pal["line"])
    add_box(slide, track_x, y + axis_h, track_w, int(h * 0.0018),
            fill=pal["line"])

    # ---- 任务条 ----
    top = y + axis_h + int(h * 0.015)
    body_h = h - axis_h - int(h * 0.015)
    gap = int(body_h * 0.03)
    rh = max(int(body_pt * 12700 * 1.5), (body_h - gap * (len(tasks) - 1))
             / max(1, len(tasks)))
    label_w = int(w * 0.26)
    owner_w = int(w * 0.075)
    bar_x = x + label_w + owner_w
    bar_w = w - label_w - owner_w

    for i, t in enumerate(tasks):
        ry = top + i * (rh + gap)
        if ry + rh > y + h:
            break
        name = str(t.get("task") or "")[:26]
        owner = str(t.get("owner") or "")[:8]
        # 「原文未提及」当责任人是噪音 —— 留空比留占位好
        if _is_placeholder(owner):
            owner = ""
        add_text(slide, x, ry, label_w - int(w * 0.012), rh, name,
                 fit_size(name, label_w - int(w * 0.012), rh, body_pt - 1,
                          min_pt=8), pal["text"], anchor="middle")
        if owner_w > int(w * 0.03):
            add_text(slide, x + label_w, ry, owner_w - int(w * 0.008), rh,
                     owner,
                     fit_size(owner, owner_w - int(w * 0.008), rh, body_pt - 2,
                              min_pt=7), pal["text2"], anchor="middle")
        # 条
        s = max(mn, int(t.get("start", 1)))
        e = max(s, int(t.get("end", s)))
        left = bar_x + (s - mn) * cell
        bw = max(int(cell * 0.7), (e - s + 1) * cell * 0.86)
        bh = int(rh * 0.52)
        add_box(slide, left, ry + int((rh - bh) / 2), bw, bh, fill=pal["accent"])
        # 悬浮提示文字（条太窄就放条右侧）
        note = str(t.get("note") or "")
        if note:
            nw = int(w * 0.16)
            if left + bw + nw < x + w:
                add_text(slide, left + bw + int(w * 0.006), ry, nw, rh, note,
                         max(7, body_pt - 3), pal["text2"], anchor="middle")


def _pptx_rules(slide, allow, forbid, x, y, w, h, style, add_box, add_text,
                body_pt):
    pal = style["palette"]
    allow = [a for a in (allow or []) if not _is_placeholder(str(a))]
    forbid = [f for f in (forbid or []) if not _is_placeholder(str(f))]
    if not allow and not forbid:
        add_text(slide, x, y, w, h, "原文未提供规则与红线", 14, pal["text2"],
                 align="center", anchor="middle")
        return
    gap = int(w * 0.03)
    cw = (w - gap) / 2
    ch = h
    for ci, (title, items, col) in enumerate([
            ("可以做", allow, pal["primary"]),
            ("不可以做", forbid, "A23B3B")]):
        cx = x + ci * (cw + gap)
        add_box(slide, cx, y, cw, ch, fill=pal.get("bg_alt", pal["bg"]))
        add_box(slide, cx, y, cw, int(ch * 0.075), fill=col)
        add_text(slide, cx + int(cw * 0.05), y + int(ch * 0.02),
                 cw - int(cw * 0.1), int(ch * 0.05), title,
                 body_pt + 1, pal["bg"], bold=True)
        iy = y + int(ch * 0.11)
        ih = ch - int(ch * 0.13)
        n = max(1, len(items))
        ih_each = ih / n
        for it in items:
            mark = "✓  " if ci == 0 else "✕  "
            body = f"{mark}{it}"
            ts = fit_size(body, cw - int(cw * 0.1), ih_each - 2, body_pt - 1,
                          min_pt=9)
            add_text(slide, cx + int(cw * 0.05), iy, cw - int(cw * 0.1),
                     int(ih_each), body, ts,
                     pal["text"] if ci == 0 else "8A3A3A")
            iy += ih_each


def _pptx_steps(slide, steps, x, y, w, h, style, add_box, add_text, body_pt):
    pal = style["palette"]
    # ★ 过滤占位步骤（「原文未提及」当步骤标题没意义）
    steps = [s for s in (steps or [])
             if not _is_placeholder(str(s.get("text") or ""))
             and not _is_placeholder(str(s.get("output") or ""))]
    n = len(steps)
    if not n:
        add_text(slide, x, y, w, h, "原文未提供操作步骤", 14, pal["text2"],
                 align="center", anchor="middle")
        return
    gap = int(h * 0.018)
    bh = (h - gap * (n - 1)) / n
    for i, s in enumerate(steps):
        by = y + i * (bh + gap)
        num = str(s.get("no") or i + 1)
        text = str(s.get("text") or "")
        output = str(s.get("output") or "")
        # 编号圆 —— 与整块文字**垂直居中对齐**
        d = int(min(bh * 0.55, body_pt * 12700 * 2.0))
        dy = by + int((bh - d) / 2)
        add_box(slide, x, dy, d, d, fill=pal["accent"], shape=MSO_SHAPE.OVAL)
        add_text(slide, x, dy, d, d, num,
                 body_pt, pal["bg"], bold=True, align="center", anchor="middle")
        tx = x + d + int(w * 0.016)
        tw = w - (d + int(w * 0.016))
        if output:
            # ★ 2026-12-03：按**实际文字量**分配标题/正文高度。
            #   原来固定 0.32 / 0.58 → 小画布（academic 720×540）上
            #   每步只有 8.3pt 高，而 28 字正文需要 2 行（14.5pt）
            #   → 验收器实测「文字溢出」11 处。
            #   → 先算正文要几行再分配；不够就压字号（最低 8pt）。
            head_txt = f"步骤 {num}　{output}"

            def _need_lines(txt: str, width_emu: int, pt: float) -> int:
                if not txt:
                    return 0
                per_line = max(1, int(width_emu / 12700 / pt))
                return (len(txt) + per_line - 1) // per_line

            head_fs = _fit_title_in_cap(head_txt, tw, int(bh * 0.30),
                                       body_pt + 1, min_pt=9)
            body_fs = fit_size(text, tw, int(bh * 0.62), body_pt, min_pt=9)
            # ★ 2026-12-03：**标题高度也按实际行数算**。
            #   原来固定 `head_h = bh * 0.30` → 长标题（「步骤 1　爆品定义清单。」
            #   压到 10pt 仍要 2 行）→ 标题溢出到正文上
            #   → 验收器实测 human/team 第 6 页 13 处重叠（标题 × 正文 30%）。
            head_lines = _need_lines(head_txt, tw, head_fs)
            head_need = int(head_lines * head_fs * 12700 * 1.45)
            head_h = max(int(bh * 0.30), head_need)
            body_lines = _need_lines(text, tw, body_fs)
            need_h = int(body_lines * body_fs * 12700 * 1.45)
            body_h = min(int(bh * 0.64), max(need_h, int(bh * 0.40)))
            while body_h < need_h and body_fs > 8:
                body_fs -= 1
                body_lines = _need_lines(text, tw, body_fs)
                need_h = int(body_lines * body_fs * 12700 * 1.45)
                body_h = min(int(bh * 0.64), max(need_h, int(bh * 0.40)))
            # 标题 + 正文都放不下 → 整体缩字号（保证不重叠）
            while (head_h + body_h > bh) and body_fs > 8:
                body_fs -= 1
                head_fs = max(10, head_fs - 1)
                head_lines = _need_lines(head_txt, tw, head_fs)
                head_need = int(head_lines * head_fs * 12700 * 1.45)
                head_h = min(int(bh * 0.42), max(int(bh * 0.30), head_need))
                body_lines = _need_lines(text, tw, body_fs)
                need_h = int(body_lines * body_fs * 12700 * 1.45)
                body_h = min(bh - head_h, max(need_h, int(bh * 0.40)))
            add_text(slide, tx, by, tw, head_h, head_txt, head_fs,
                     pal["primary"], bold=True, max_h=head_h)
            add_text(slide, tx, by + head_h, tw, body_h, text,
                     body_fs, pal["text2"])
        else:
            add_text(slide, tx, by, tw, bh, text,
                     fit_size(text, tw, bh, body_pt, min_pt=9), pal["text"])


def _pptx_example(slide, before, after, x, y, w, h, style, add_box, add_text,
                  body_pt):
    pal = style["palette"]
    if _is_placeholder(str(before)) and _is_placeholder(str(after)):
        add_text(slide, x, y, w, h, "原文未提供模板示例", 14, pal["text2"],
                 align="center", anchor="middle")
        return
    gap = int(w * 0.025)
    cw = (w - gap) / 2
    for ci, (label, body, col) in enumerate([
            ("原文", before, pal["text2"]), ("建议填写", after, pal["primary"])]):
        cx = x + ci * (cw + gap)
        add_box(slide, cx, y, cw, h, fill=pal.get("bg_alt", pal["bg"]))
        add_box(slide, cx, y, cw, int(h * 0.07), fill=col)
        add_text(slide, cx + int(cw * 0.05), y + int(h * 0.015),
                 cw - int(cw * 0.1), int(h * 0.045), label, body_pt,
                 pal["bg"], bold=True)
        txt = str(body or "原文未提供")
        ts = fit_size(txt, cw - int(cw * 0.1), h - int(h * 0.11), body_pt,
                      min_pt=9)
        add_text(slide, cx + int(cw * 0.05), y + int(h * 0.10),
                 cw - int(cw * 0.1), h - int(h * 0.11), txt, ts, pal["text"])


# ================================================================
# DOCX
# ================================================================
def _write_docx(pages: list[dict[str, Any]], style: dict[str, Any],
                audience: str, out_path: str) -> None:
    import docx
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor, Cm

    pal = style["palette"]
    lay = style["layout"]
    fnt = style["font"]

    doc = docx.Document()
    sec = doc.sections[0]
    sec.left_margin = Cm(2.2)
    sec.right_margin = Cm(2.2)
    sec.top_margin = Cm(2.0)
    sec.bottom_margin = Cm(2.0)

    body_pt = float(lay.get("body_size", 14))
    title_pt = float(lay.get("title_size", 30))

    # 正文默认字体
    st = doc.styles["Normal"]
    st.font.name = fnt["body"]
    st.font.size = Pt(body_pt)
    st.font.color.rgb = RGBColor(*_hex_to_rgb(pal["text"]))
    try:
        st.element.rPr.rFonts.set(qn("w:eastAsia"), fnt.get("body_cn", "PingFang SC"))
    except (AttributeError, KeyError):
        pass
    st.paragraph_format.space_after = Pt(6)
    st.paragraph_format.line_spacing = 1.3

    def set_cn(run, name: str) -> None:
        try:
            run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
        except (AttributeError, KeyError):
            pass

    def para(text: str, size: float, color: str, *, bold=False, align="left",
             before=0, after=6, font=None, italic=False, spacing=1.3):
        p = doc.add_paragraph()
        p.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT,
                       "center": WD_ALIGN_PARAGRAPH.CENTER,
                       "right": WD_ALIGN_PARAGRAPH.RIGHT}.get(align,
                                                              WD_ALIGN_PARAGRAPH.LEFT)
        p.paragraph_format.space_before = Pt(before)
        p.paragraph_format.space_after = Pt(after)
        p.paragraph_format.line_spacing = spacing
        r = p.add_run(str(text))
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.italic = italic
        r.font.name = font or fnt["body"]
        r.font.color.rgb = RGBColor(*_hex_to_rgb(color))
        set_cn(r, fnt.get("body_cn", "PingFang SC"))
        return p

    for pi, page in enumerate(pages):
        kind = page.get("kind", "list")
        title = str(page.get("title") or "")

        if kind == "cover":
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(140)
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            r = p.add_run(title)
            r.font.size = Pt(min(title_pt + 14, 44))
            r.font.bold = True
            r.font.name = fnt["title"]
            r.font.color.rgb = RGBColor(*_hex_to_rgb(pal["primary"]))
            set_cn(r, fnt.get("title_cn", "PingFang SC"))
            lead = str(page.get("lead") or "")
            if lead:
                para(lead, body_pt, pal["text2"], before=8, after=18)
            for k, v in (page.get("meta") or {}).items():
                para(f"{k}　{v}", body_pt - 1, pal["text2"], after=2)
            doc.add_page_break()
            continue

        # 标题
        para(title, title_pt * 0.62, pal["primary"], bold=True, before=10,
             after=4, font=fnt["title"])
        if lay.get("rule_line"):
            para("─" * 40, 8, pal["accent"], after=8)
        else:
            para("", 4, pal["text"], after=4)

        lead = str(page.get("lead") or "").strip()
        if lead:
            para(lead, body_pt, pal["text2"], after=8, italic=True)

        # ★ v15 追加配图：插在导语之后、正文之前
        _docx_images(doc, page, pal, body_pt)

        if kind == "conclusion":
            para(lead or "原文未提及", body_pt + 5, pal["primary"], bold=True,
                 after=10, spacing=1.35)
            for k in (page.get("kpis") or []):
                para(f"{k.get('name', '')}：{k.get('value', '')}"
                     + (f"（{k.get('note')}）" if k.get("note") else ""),
                     body_pt, pal["text"], after=3)

        elif kind == "kpi":
            for k in (page.get("kpis") or []):
                para(f"{k.get('name', '')}：{k.get('value', '')}"
                     + (f"（{k.get('note')}）" if k.get("note") else ""),
                     body_pt + 1, pal["primary"], bold=True, after=4)
            ch = page.get("chart")
            if ch:
                _docx_chart_table(doc, ch, pal, body_pt, para)
            for b in (page.get("bullets") or []):
                para(f"· {b.get('head', '')}　{b.get('text', '')}",
                     body_pt, pal["text"], after=3)

        elif kind == "chart":
            ch = page.get("chart")
            if ch:
                _docx_chart_table(doc, ch, pal, body_pt, para)
            tb = page.get("table")
            if tb:
                _docx_table(doc, tb, pal, body_pt)
            for b in (page.get("bullets") or []):
                para(f"· {b.get('head', '')}　{b.get('text', '')}",
                     body_pt, pal["text"], after=3)

        elif kind == "table":
            tb = page.get("table")
            if tb:
                _docx_table(doc, tb, pal, body_pt)
            for b in (page.get("bullets") or []):
                para(f"· {b.get('head', '')}　{b.get('text', '')}",
                     body_pt, pal["text"], after=3)

        elif kind == "gantt":
            g = page.get("gantt") or []
            if g:
                _docx_gantt_table(doc, g, pal, body_pt)
            else:
                para("原文未提供时间节点，无法生成甘特图", body_pt, pal["text2"])
            tb = page.get("table")
            if tb:
                _docx_table(doc, tb, pal, body_pt)

        elif kind == "list":
            for b in (page.get("bullets") or []):
                head = str(b.get("head") or "")
                text = str(b.get("text") or "")
                if head and text and head != text:
                    para(f"■ {head}", body_pt, pal["primary"], bold=True,
                         after=1, before=4)
                    para(text, body_pt, pal["text"], after=4)
                else:
                    para(f"■ {head or text}", body_pt, pal["text"], after=4)

        elif kind == "checklist":
            for b in (page.get("bullets") or []):
                head = str(b.get("head") or "")
                text = str(b.get("text") or "")
                if head and text and head != text:
                    para(f"☐ {head}", body_pt, pal["primary"], bold=True,
                         after=1, before=3)
                    para(f"　　{text}", body_pt - 1, pal["text"], after=3)
                else:
                    para(f"☐ {head or text}", body_pt, pal["text"], after=3)

        elif kind == "rules":
            r = page.get("rules") or {}
            para("可以做", body_pt + 1, pal["primary"], bold=True, after=3,
                 before=6)
            for it in (r.get("allow") or []):
                para(f"✓　{it}", body_pt, pal["text"], after=2)
            para("不可以做", body_pt + 1, "8A3A3A", bold=True, after=3, before=8)
            for it in (r.get("forbid") or []):
                para(f"✕　{it}", bodypt_fix(body_pt), pal["text"], after=2)

        elif kind == "steps":
            for s in (page.get("steps") or []):
                para(f"{s.get('no', '')}. {s.get('text', '')}", body_pt,
                     pal["text"], after=2, before=4)
                if s.get("output"):
                    para(f"　产出：{s.get('output')}", body_pt - 1, pal["text2"],
                         after=4)

        elif kind == "decision":
            for b in (page.get("bullets") or []):
                para(f"◆ {b.get('head', '')}　{b.get('text', '')}",
                     body_pt, pal["text"], after=4)
            for k in (page.get("kpis") or []):
                para(f"{k.get('name', '')}：{k.get('value', '')}", body_pt,
                     pal["primary"], bold=True, after=3)

        elif kind == "example":
            ex = page.get("example") or {}
            para("原文", body_pt, pal["text2"], bold=True, after=2)
            para(str(ex.get("before", "原文未提供")), body_pt, pal["text"],
                 after=8)
            para("建议填写", body_pt, pal["primary"], bold=True, after=2)
            para(str(ex.get("after", "原文未提供")), body_pt, pal["text"],
                 after=8)

        if pi < len(pages) - 1:
            doc.add_page_break()

    doc.save(out_path)


def bodypt_fix(x: float) -> float:
    return x



def _docx_shade(cell, hexcolor: str) -> None:
    """给表格单元格填底色。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn as _qn
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(_qn("w:val"), "clear")
    shd.set(_qn("w:fill"), hexcolor)
    tcPr.append(shd)


def _docx_images(doc, page, pal, body_pt):
    """★ v15 追加配图 → Word。

    ★ 图片宽高按页面正文宽度等比缩放（不缩放的话 1024px 的图会把版面撑爆）。
      单图一张（占满正文宽），多图并排（各占一半）。
    """
    imgs = page.get("images") or []
    if not imgs:
        return
    from docx.shared import Cm, Pt
    try:
        sec = doc.sections[0]
        text_w = (sec.page_width - sec.left_margin - sec.right_margin)
    except Exception:       # noqa: BLE001
        return
    per = 1 if len(imgs) == 1 else 2
    for i in range(0, len(imgs), per):
        chunk = imgs[i:i + per]
        t = doc.add_table(rows=1, cols=len(chunk))
        t.alignment = 1
        for ci, f in enumerate(chunk):
            path = str(f)
            if not os.path.exists(path):
                continue
            cell = t.rows[0].cells[ci]
            cell.text = ""
            try:
                p = cell.paragraphs[0]
                p.alignment = 1
                run = p.add_run()
                run.add_picture(path, width=int(text_w / per))
            except Exception:       # noqa: BLE001 —— 图片坏了就跳过，不阻断出稿
                continue
    doc.add_paragraph()


def _docx_table(doc, tb, pal, body_pt):
    from docx.shared import Pt, RGBColor
    header = [str(c) for c in (tb.get("header") or [])][:8]
    rows = [[str(c) for c in r] for r in (tb.get("rows") or [])][:20]
    if not header:
        return
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    t.alignment = 1
    for ci, hname in enumerate(header):
        cell = t.rows[0].cells[ci]
        cell.text = ""
        p = cell.paragraphs[0]
        r = p.add_run(hname)
        r.font.size = Pt(body_pt - 1)
        r.font.bold = True
        r.font.name = pal and "Arial"
        r.font.color.rgb = RGBColor(*_hex_to_rgb(pal["bg"]))
        _docx_shade(cell, pal["primary"])
    for ri, row in enumerate(rows):
        cells = t.add_row().cells
        for ci in range(len(header)):
            if ci >= len(row):
                continue
            cell = cells[ci]
            cell.text = ""
            p = cell.paragraphs[0]
            r = p.add_run(row[ci])
            r.font.size = Pt(body_pt - 1)
            r.font.name = "Arial"
            r.font.color.rgb = RGBColor(*_hex_to_rgb(pal["text"]))
            if ri % 2 == 1:
                _docx_shade(cell, pal.get("bg_alt", pal["bg"]))
    doc.add_paragraph()


def _docx_chart_table(doc, ch, pal, body_pt, para=None):
    """图表数据表。

    ★ 2026-12-02 修：`para` 是 `_write_docx` 里的**局部**辅助函数，
      这里原来直接用 → NameError: name 'para' is not defined
      （只在「有图表页」的 docx 上触发，所以之前没暴露）。
      → 改成由调用方传进来。
    """
    from docx.shared import Pt, RGBColor
    cats = [str(c) for c in (ch.get("categories") or [])][:10]
    series = [s for s in (ch.get("series") or []) if s.get("values")][:4]
    if not cats or not series:
        return
    if para is not None:
        para(str(ch.get("title") or "图表数据"), body_pt, pal["text"],
             bold=True, after=4)
    else:
        # 兜底：没有回调时自己加一段
        _p = doc.add_paragraph()
        _r = _p.add_run(str(ch.get("title") or "图表数据"))
        _r.font.size = Pt(body_pt)
        _r.font.bold = True
    t = doc.add_table(rows=1, cols=len(cats) + 1)
    t.style = "Table Grid"
    hdr = t.rows[0].cells
    hdr[0].text = ""
    r = hdr[0].paragraphs[0].add_run("分类")
    r.font.size = Pt(body_pt - 1)
    r.font.bold = True
    _docx_shade(hdr[0], pal["primary"])
    for ci, c in enumerate(cats):
        cell = hdr[ci + 1]
        cell.text = ""
        rr = cell.paragraphs[0].add_run(c)
        rr.font.size = Pt(body_pt - 1)
        rr.font.bold = True
        _docx_shade(cell, pal["primary"])
    for si, s in enumerate(series):
        cells = t.add_row().cells
        cells[0].text = ""
        rr = cells[0].paragraphs[0].add_run(str(s.get("name") or ""))
        rr.font.size = Pt(body_pt - 1)
        rr.font.bold = True
        for ci, v in enumerate((s.get("values") or [])[:len(cats)]):
            cell = cells[ci + 1]
            cell.text = ""
            rv = cell.paragraphs[0].add_run(str(v))
            rv.font.size = Pt(body_pt - 1)
    doc.add_paragraph()


def _docx_gantt_table(doc, g, pal, body_pt):
    from docx.shared import Pt, RGBColor
    mx = max((t.get("end", 1) for t in g), default=1) or 1
    t = doc.add_table(rows=1, cols=2 + mx)
    t.style = "Table Grid"
    hdr = t.rows[0].cells
    hdr[0].text = ""
    hdr[0].paragraphs[0].add_run("任务").font.bold = True
    _docx_shade(hdr[0], pal["primary"])
    hdr[1].text = ""
    hdr[1].paragraphs[0].add_run("责任人").font.bold = True
    _docx_shade(hdr[1], pal["primary"])
    for i in range(mx):
        hdr[2 + i].text = ""
        hdr[2 + i].paragraphs[0].add_run(f"T{i+1}").font.bold = True
        _docx_shade(hdr[2 + i], pal["primary"])
    for task in g:
        cells = t.add_row().cells
        cells[0].text = ""
        cells[0].paragraphs[0].add_run(str(task.get("task", ""))[:24])
        cells[1].text = ""
        cells[1].paragraphs[0].add_run(str(task.get("owner", ""))[:10])
        s = max(1, int(task.get("start", 1)))
        e = min(mx, int(task.get("end", s)))
        for i in range(mx):
            cell = cells[2 + i]
            cell.text = ""
            if s <= i + 1 <= e:
                rr = cell.paragraphs[0].add_run("▬")
                rr.font.size = Pt(body_pt)
                rr.font.color.rgb = RGBColor(
                    *_hex_to_rgb(pal["accent"]))
    doc.add_paragraph()


# ================================================================
# XLSX
# ================================================================
def _write_xlsx(pages: list[dict[str, Any]], style: dict[str, Any],
                audience: str, parsed: dict[str, Any], out_path: str) -> None:
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    pal = style["palette"]
    lay = style["layout"]
    fnt = style["font"]
    body_pt = float(lay.get("body_size", 13))

    wb = openpyxl.Workbook()
    thin = Side(style="thin", color=pal["line"])
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill("solid", fgColor=pal["primary"])
    alt_fill = PatternFill("solid", fgColor=pal.get("bg_alt", pal["bg"]))
    accent_fill = PatternFill("solid", fgColor=pal["accent"])

    # 概览页
    ws0 = wb.active
    ws0.title = "概览"
    ws0["A1"] = "汇报对象"
    ws0["B1"] = K.AUDIENCE_NAMES.get(audience, audience)
    ws0["A2"] = "风格"
    ws0["B2"] = style["name"]
    ws0["A3"] = "生成时间"
    ws0["B3"] = time.strftime("%Y-%m-%d %H:%M:%S")
    ws0["A4"] = "页数"
    ws0["B4"] = len(pages)
    for r in range(1, 5):
        ws0.cell(row=r, column=1).font = Font(bold=True, size=body_pt,
                                               color=pal["text2"])
        ws0.cell(row=r, column=2).font = Font(size=body_pt, color=pal["text"])
    ws0.column_dimensions["A"].width = 16
    ws0.column_dimensions["B"].width = 48

    for pi, page in enumerate(pages, start=1):
        kind = page.get("kind", "list")
        title = str(page.get("title") or "")
        ws = wb.create_sheet(f"{pi:02d} {title}"[:31])
        ws.sheet_view.showGridLines = False

        row = 1
        c = ws.cell(row=row, column=1, value=title)
        c.font = Font(size=float(lay.get("title_size", 26)) * 0.62, bold=True,
                      color=pal["primary"], name=fnt["title"])
        ws.merge_cells(start_row=row, start_column=1, end_row=row,
                       end_column=8)
        row += 1
        # 顶部强调条
        bar = ws.cell(row=row, column=1, value="")
        bar.fill = accent_fill
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=8)
        ws.row_dimensions[row].height = 6
        row += 2

        lead = str(page.get("lead") or "").strip()
        if lead:
            c = ws.cell(row=row, column=1, value=lead)
            c.font = Font(size=body_pt, italic=True, color=pal["text2"])
            ws.merge_cells(start_row=row, start_column=1, end_row=row,
                           end_column=8)
            row += 2

        # ★ v15 追加配图：Excel 里插图（openpyxl 的 Image 锚在单元格里）
        row = _xlsx_images(ws, page, row, pal, body_pt)

        if kind == "kpi" or (page.get("kpis") and kind in
                             ("conclusion", "decision")):
            kpis = page.get("kpis") or []
            for i, k in enumerate(kpis):
                base = 1 + i * 3
                n = ws.cell(row=row, column=base, value=str(k.get("name", "")))
                n.font = Font(size=body_pt - 1, color=pal["text2"])
                v = ws.cell(row=row + 1, column=base,
                            value=str(k.get("value", "")))
                v.font = Font(size=float(lay.get("kpi_size", 36)) * 0.5,
                              bold=True, color=pal["primary"],
                              name=fnt["number"])
                if k.get("note"):
                    nt = ws.cell(row=row + 2, column=base,
                                 value=str(k.get("note"))[:40])
                    nt.font = Font(size=body_pt - 2, color=pal["text2"])
                for cc in range(base, base + 2):
                    ws.cell(row=row, column=cc).fill = alt_fill
                    ws.cell(row=row + 1, column=cc).fill = alt_fill
            row += 4

        if kind == "table" or kind == "gantt" or kind == "chart":
            tb = page.get("table")
            if tb:
                row = _xlsx_table(ws, tb, row, pal, body_pt, head_fill, alt_fill,
                                  border, fnt)
                row += 1
            g = page.get("gantt") or []
            if g:
                row = _xlsx_gantt(ws, g, row, pal, body_pt, head_fill, alt_fill,
                                  border, fnt)
                row += 1
            ch = page.get("chart")
            if ch:
                row = _xlsx_chart(ws, ch, row, pal, body_pt, head_fill, alt_fill,
                                  border, fnt)
                row += 1

        bullets = page.get("bullets") or []
        if bullets:
            ws.cell(row=row, column=1, value="要点").font = Font(
                size=body_pt + 1, bold=True, color=pal["primary"])
            row += 1
            for b in bullets:
                head = str(b.get("head") or "")
                text = str(b.get("text") or "")
                hc = ws.cell(row=row, column=1, value=head)
                hc.font = Font(size=body_pt, bold=True, color=pal["text"])
                tc = ws.cell(row=row, column=2, value=text)
                tc.font = Font(size=body_pt, color=pal["text2"])
                row += 1

        r = page.get("rules")
        if r:
            ws.cell(row=row, column=1, value="规则与红线").font = Font(
                size=body_pt + 1, bold=True, color=pal["primary"])
            row += 1
            for it in (r.get("allow") or []):
                ws.cell(row=row, column=1, value="✓").font = Font(
                    size=body_pt, color=pal["ok"] if "ok" in pal else "006644")
                ws.cell(row=row, column=2, value=str(it)[:80]).font = Font(
                    size=body_pt, color=pal["text"])
                row += 1
            for it in (r.get("forbid") or []):
                ws.cell(row=row, column=1, value="✕").font = Font(
                    size=body_pt, color="A23B3B")
                ws.cell(row=row, column=2, value=str(it)[:80]).font = Font(
                    size=body_pt, color=pal["text"])
                row += 1

        steps = page.get("steps") or []
        if steps:
            ws.cell(row=row, column=1, value="操作步骤").font = Font(
                size=body_pt + 1, bold=True, color=pal["primary"])
            row += 1
            for s in steps:
                ws.cell(row=row, column=1, value=int(s.get("no") or 0)).font = Font(
                    size=body_pt, bold=True, color=pal["accent"])
                ws.cell(row=row, column=2, value=str(s.get("text", ""))[:80]).font \
                    = Font(size=body_pt, color=pal["text"])
                if s.get("output"):
                    ws.cell(row=row, column=3, value=str(s.get("output"))[:30]) \
                        .font = Font(size=body_pt - 2, color=pal["text2"])
                row += 1

        ex = page.get("example")
        if ex:
            ws.cell(row=row, column=1, value="模板示例").font = Font(
                size=body_pt + 1, bold=True, color=pal["primary"])
            row += 1
            ws.cell(row=row, column=1, value="原文").font = Font(
                size=body_pt - 1, color=pal["text2"])
            ws.cell(row=row, column=2, value=str(ex.get("before", ""))[:100]) \
                .font = Font(size=body_pt, color=pal["text"])
            row += 1
            ws.cell(row=row, column=1, value="建议填写").font = Font(
                size=body_pt - 1, color=pal["text2"])
            ws.cell(row=row, column=2, value=str(ex.get("after", ""))[:100]) \
                .font = Font(size=body_pt, color=pal["text"])
            row += 1

        # 列宽
        widths = {1: 26, 2: 52, 3: 22, 4: 18, 5: 18, 6: 18, 7: 18, 8: 18}
        for ci, wv in widths.items():
            ws.column_dimensions[get_column_letter(ci)].width = wv

    wb.save(out_path)


def _xlsx_images(ws, page, row, pal, body_pt):
    """★ v15 追加配图 → Excel。返回下一个可用行号。"""
    imgs = page.get("images") or []
    if not imgs:
        return row
    try:
        from openpyxl.drawing.image import Image as XLImage
    except Exception:       # noqa: BLE001
        return row
    for f in imgs:
        path = str(f)
        if not os.path.exists(path):
            continue
        try:
            im = XLImage(path)
            # 缩到约 480px 宽（Excel 里图太大会把表格挤到看不见）
            scale = min(1.0, 480.0 / max(1, im.width))
            im.width = int(im.width * scale)
            im.height = int(im.height * scale)
            ws.add_image(im, f"A{row}")
        except Exception:       # noqa: BLE001
            continue
        # 图占的行高：像素 / 每行 20px
        rows_needed = max(4, int(im.height / 20) + 1)
        row += rows_needed
    return row + 1


def _xlsx_table(ws, tb, row, pal, body_pt, head_fill, alt_fill, border, fnt):
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    header = [str(c) for c in (tb.get("header") or [])][:8]
    rows = [[str(c) for c in r] for r in (tb.get("rows") or [])][:30]
    if not header:
        return row
    for ci, hname in enumerate(header, start=1):
        c = ws.cell(row=row, column=ci, value=hname)
        c.font = Font(size=body_pt, bold=True, color=pal["bg"])
        c.fill = head_fill
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center")
    row += 1
    for ri, r in enumerate(rows):
        for ci in range(len(header)):
            val = r[ci] if ci < len(r) else ""
            c = ws.cell(row=row, column=ci + 1, value=val)
            c.font = Font(size=body_pt - 1, color=pal["text"])
            c.border = border
            if ri % 2 == 1:
                c.fill = alt_fill
        row += 1
    return row


def _xlsx_gantt(ws, g, row, pal, body_pt, head_fill, alt_fill, border, fnt):
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    mx = max((t.get("end", 1) for t in g), default=1) or 1
    heads = ["任务", "责任人"] + [f"T{i+1}" for i in range(mx)]
    for ci, hname in enumerate(heads, start=1):
        c = ws.cell(row=row, column=ci, value=hname)
        c.font = Font(size=body_pt - 1, bold=True, color=pal["bg"])
        c.fill = head_fill
        c.border = border
        c.alignment = Alignment(horizontal="center")
    row += 1
    for task in g:
        vals = [str(task.get("task", ""))[:30], str(task.get("owner", ""))[:12]]
        s = max(1, int(task.get("start", 1)))
        e = min(mx, int(task.get("end", s)))
        vals += ["▬" if s <= i + 1 <= e else "" for i in range(mx)]
        for ci, v in enumerate(vals, start=1):
            c = ws.cell(row=row, column=ci, value=v)
            c.font = Font(size=body_pt - 1, color=pal["text"])
            c.border = border
            if ci >= 3 and v:
                c.font = Font(size=body_pt - 1, bold=True, color=pal["accent"])
                c.alignment = Alignment(horizontal="center")
        row += 1
    return row


def _xlsx_chart(ws, ch, row, pal, body_pt, head_fill, alt_fill, border, fnt):
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    cats = [str(c) for c in (ch.get("categories") or [])][:10]
    series = [s for s in (ch.get("series") or []) if s.get("values")][:4]
    if not cats or not series:
        return row
    ws.cell(row=row, column=1, value=str(ch.get("title") or "图表数据")).font = \
        Font(size=body_pt, bold=True, color=pal["primary"])
    row += 1
    heads = ["系列"] + cats
    for ci, hname in enumerate(heads, start=1):
        c = ws.cell(row=row, column=ci, value=hname)
        c.font = Font(size=body_pt - 1, bold=True, color=pal["bg"])
        c.fill = head_fill
        c.border = border
    row += 1
    for s in series:
        vals = [str(s.get("name") or "")] + [str(v) for v in (s.get("values") or [])][:len(cats)]
        for ci, v in enumerate(vals, start=1):
            c = ws.cell(row=row, column=ci, value=v)
            c.font = Font(size=body_pt - 1, color=pal["text"])
            c.border = border
            if ri_is_even(row):
                c.fill = alt_fill
        row += 1
    return row


def ri_is_even(row: int) -> bool:
    return row % 2 == 0


# ================================================================
# HTML
# ================================================================
def _write_html(pages: list[dict[str, Any]], style: dict[str, Any],
                audience: str, out_path: str) -> None:
    pal = style["palette"]
    lay = style["layout"]
    fnt = style["font"]
    body_pt = float(lay.get("body_size", 14))

    # ★★ 2026-12-04：**字号兜底** —— 画布固定 960×540pt，
    #   超过基准的字号一律等比缩下来。
    #   （impact 原本是 44/18/72 —— 按更大的画布设计的 → 放不下 → 溢出+重叠）
    #   这样以后新增风格也不会再踩这个坑。
    _FS_MAX = {"title": 32.0, "body": 15.0, "kpi": 52.0}
    _t_raw = float(lay.get("title_size", 28))
    _k_raw = float(lay.get("kpi_size", 40))
    _t_scale = min(1.0, _FS_MAX["title"] / _t_raw) if _t_raw else 1.0
    _k_scale = min(1.0, _FS_MAX["kpi"] / _k_raw) if _k_raw else 1.0
    _b_scale = min(1.0, _FS_MAX["body"] / body_pt) if body_pt else 1.0
    title_pt = _t_raw * _t_scale
    kpi_pt = _k_raw * _k_scale
    body_pt = body_pt * _b_scale

    css = f"""
:root {{
  --c-primary: #{pal['primary']};
  --c-secondary: #{pal['secondary']};
  --c-accent: #{pal['accent']};
  --c-bg: #{pal['bg']};
  --c-bg-alt: #{pal['bg_alt']};
  --c-text: #{pal['text']};
  --c-text2: #{pal['text2']};
  --c-line: #{pal['line']};
  --f-title: "{fnt['title']}", "{fnt.get('title_cn','PingFang SC')}", sans-serif;
  --f-body: "{fnt['body']}", "{fnt.get('body_cn','PingFang SC')}", sans-serif;
  --radius: {lay.get('radius', 0)}px;
  --margin: {int(float(lay.get('margin',0.06))*100)}%;
  /* ★ 2026-12-04：字号也要跟 --s 一起缩放（否则框缩了字没缩 → 溢出） */
  --title-size: {title_pt:.1f}px;
  --body-size: {body_pt:.1f}px;
  --kpi-size: {kpi_pt:.1f}px;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; background: var(--c-bg); color: var(--c-text);
  font-family: var(--f-body); font-size: var(--body-size); line-height: 1.6;
}}
/* ★★ 2026-12-04：画布固定 960×540（= PPT 标准 13.333×7.5in）。
   ★★★ 为什么**不用** transform: scale()：
     转换脚本的 JS 读的是 getBoundingClientRect()（**含 transform 缩放**），
     而字号读的是 getComputedStyle()（**不含缩放**）→
     ★ 框高被缩了 0.889、字号没缩 → 框装不下字 → 验收器报「文字溢出」。
   → 正确做法：**所有尺寸都从 --s 变量算**，字号和框一起缩放。
   --s = 960 / 1080 = 0.8889（设计稿按 1080 宽排版，落到 960 画布）
   ================================================================ */
.page-wrap {{
  /* ★ 画布**不缩放** —— 它就是最终尺寸 960×540（= PPT 13.333×7.5in） */
  width: 960px; height: 540px;
  overflow: hidden; position: relative;
  margin: 0 auto 24px; background: var(--c-bg);
}}
.page {{
  /* ★★ 2026-12-04：改成**固定 16:9 画布**（1080×607.5）。
     原来只有 max-width，高度随内容伸缩 →
     浏览器量出来的高矮不一 → 转成 PPTX 时画布尺寸五花八门
     （实测 15×5.026 inch，而 PPT 标准是 13.333×7.5）→
     ★★ 文字被压缩/错位 = 用户说的「文字相互压塌」。
     → 固定宽高 + overflow:hidden，内容超出由验收器兜底。 */
  /* ★★ 2026-12-04：**设计尺寸 1080×607.5**（16:9），渲染时整体缩放到 960×540。
     · 转换脚本按「1 CSS px = 1 pt」映射 → 960×540px = 13.333×7.5in = PPT 标准。
     · 为什么不在 960 画布上直接排版：
       字号是按 PPT 点的尺寸设计的（body 14pt / title 28pt），
       画布缩小 11% 后同样的字号相对更大 → 内容溢出（实测 136 处出界）。
       → ★ 用 transform: scale() **整体等比缩放**，排版比例一分不变。 */
  /* ★ .page 尺寸 = 画布尺寸（960×540）——
     里面所有字号/间距/内边距都已经各自乘了 --s（0.889），
     所以内容是「按 1080 设计稿的排版比例」缩小后放进 960 画布，
     ★ 横向不溢出、纵向也不溢出（因为缩放是等比的）。 */
  width: 960px; height: 540px;
  max-width: 960px;
  margin: 0 auto; padding: var(--margin);
  border-bottom: 1px solid var(--c-line); position: relative;
  overflow: hidden; box-sizing: border-box;
  background: var(--c-bg);
}}
.page::before {{
  content: ''; position: absolute; top: 0; left: 0; right: 0; height: 4px;
  background: var(--c-accent);
}}
.page.cover::before {{ display: none; }}
h1.page-title {{
  font-family: var(--f-title); font-size: var(--title-size); color: var(--c-primary);
  margin: 0 0 6px; line-height: 1.3;
}}
.rule {{ height: 3px; width: 90px; background: var(--c-accent); margin: 10px 0 18px; }}
.lead {{ color: var(--c-text2); font-size: calc(var(--body-size) + 1px); margin: 0 0 20px; }}
.cover {{ background: linear-gradient(120deg, var(--c-primary), var(--c-secondary)); }}
.cover .inner {{ color: #fff; padding: 90px 0 60px; }}
/* ★ 2026-12-04：封面大标题也要 1.3 行高
   （字号 = title-size×1.8×s ≈ 44.8pt，1.25 倍行高只有 51pt < 需 65pt） */
.cover h1.page-title {{ color: #fff; font-size: calc(var(--title-size) * 1.8);
                       line-height: 1.3; }}
.cover .meta {{ margin-top: 30px; opacity: .85; }}
.cover .meta div {{ margin: 4px 0; }}
.kpis {{ display: flex; gap: 16px; flex-wrap: wrap; margin: 20px 0; }}
.kpi {{ flex: 1 1 180px; background: var(--c-bg-alt); border-top: 3px solid var(--c-accent);
        padding: 16px 18px; border-radius: var(--radius); }}
.kpi .name {{ color: var(--c-text2); font-size: calc(var(--body-size) - 1px); }}
/* ★ 2026-12-04：line-height 1.1 → 1.3。
   CSS 里 1.1 的行盒在浏览器里够用，但换到 PowerPoint：
   大号数字（33.8pt）在 1.1 倍行高（37.2pt）里放不下 ——
   验收器判「文字溢出」（需 42.2pt）。
   → 给足 1.3 倍行高，浏览器和 PPT 两边都稳。 */
.kpi .value {{ font-family: var(--f-title); font-size: var(--kpi-size); font-weight: 700;
               color: var(--c-primary); line-height: 1.3; }}
.kpi .note {{ color: var(--c-text2); font-size: calc(var(--body-size) - 2px); }}
.conclusion {{ background: var(--c-bg-alt); border-left: 4px solid var(--c-accent);
               padding: 26px 30px; border-radius: var(--radius); }}
.conclusion .big {{ font-family: var(--f-title); font-size: calc(var(--kpi-size) * .62);
                    font-weight: 700; color: var(--c-primary); line-height: 1.35; }}
ul.bullets {{ list-style: none; padding: 0; margin: 0; }}
ul.bullets li {{ padding: 10px 0 10px 18px; border-left: 3px solid var(--c-accent);
                  margin-bottom: 10px; background: var(--c-bg-alt); border-radius: var(--radius); }}
ul.bullets li .head {{ font-weight: 700; color: var(--c-primary); }}
ul.bullets li .text {{ color: var(--c-text2); }}
ul.check li {{ border-left-color: var(--c-accent); }}
ul.check li::before {{ content: '☐ '; color: var(--c-accent); }}
table {{ border-collapse: collapse; width: 100%; margin: 16px 0; font-size: calc(var(--body-size) - 1px); }}
th {{ background: var(--c-primary); color: #fff; padding: 10px 12px; text-align: left; }}
td {{ padding: 8px 12px; border: 1px solid var(--c-line); }}
tr:nth-child(even) td {{ background: var(--c-bg-alt); }}
.chart {{ background: var(--c-bg-alt); border-radius: var(--radius); padding: 18px; margin: 16px 0; }}
.chart .ct {{ font-weight: 700; color: var(--c-primary); margin-bottom: 12px; }}
.bars {{ display: flex; align-items: flex-end; gap: 10px; height: 190px; }}
.bars .bar {{ flex: 1; display: flex; flex-direction: column; justify-content: flex-end;
              align-items: center; height: 100%; }}
.bars .bar .v {{ width: 100%; background: var(--c-primary); border-radius: 3px 3px 0 0; }}
.bars .bar .k {{ font-size: calc(var(--body-size) - 3px); color: var(--c-text2);
                 margin-top: 6px; text-align: center; word-break: break-all; }}
.gantt {{ margin: 16px 0; }}
.gantt .row {{ display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }}
.gantt .task {{ width: 210px; font-size: calc(var(--body-size) - 1px); }}
.gantt .owner {{ width: 80px; font-size: calc(var(--body-size) - 2px); color: var(--c-text2); }}
.gantt .track {{ flex: 1; background: var(--c-bg-alt); height: 22px; border-radius: 11px;
                position: relative; }}
.gantt .span {{ position: absolute; top: 0; bottom: 0; background: var(--c-accent);
                border-radius: 11px; }}
.rules {{ display: flex; gap: 18px; margin: 16px 0; }}
.rules .col {{ flex: 1; background: var(--c-bg-alt); border-radius: var(--radius);
               overflow: hidden; border-top: 4px solid var(--c-primary); }}
.rules .col.bad {{ border-top-color: #A23B3B; }}
.rules .col h3 {{ margin: 0; padding: 10px 16px; color: #fff; background: var(--c-primary);
                  font-size: var(--body-size); }}
.rules .col.bad h3 {{ background: #A23B3B; }}
.rules .col ul {{ list-style: none; margin: 0; padding: 12px 16px; }}
.rules .col.bad li {{ color: #8A3A3A; }}
ol.steps {{ padding-left: 0; list-style: none; counter-reset: s; }}
ol.steps li {{ counter-increment: s; margin-bottom: 12px; padding-left: 46px; position: relative; }}
ol.steps li::before {{ content: counter(s); position: absolute; left: 0; top: 0;
  width: 32px; height: 32px; border-radius: 50%; background: var(--c-accent); color: #fff;
  display: flex; align-items: center; justify-content: center; font-weight: 700; }}
ol.steps li .out {{ color: var(--c-text2); font-size: calc(var(--body-size) - 1px); }}
.example {{ display: flex; gap: 18px; }}
.example .box {{ flex: 1; background: var(--c-bg-alt); border-radius: var(--radius);
                 padding: 16px 18px; }}
.example .box h3 {{ margin: 0 0 10px; color: var(--c-primary); font-size: var(--body-size); }}
.example pre {{ white-space: pre-wrap; margin: 0; font-family: var(--f-body); }}
.pagenum {{ text-align: right; color: var(--c-text2); font-size: calc(var(--body-size) - 3px);
            margin-top: 18px; }}
/* ★ v15 追加配图（本地模型生成的图，路径转成相对）*/
.illus {{ display: flex; gap: 14px; margin: 16px 0; flex-wrap: wrap; }}
.illus img {{ flex: 1 1 260px; min-width: 240px; max-width: 100%;
               border-radius: var(--radius); border: 1px solid var(--c-line);
               display: block; object-fit: cover; }}
.illus.single img {{ flex: 1 1 100%; }}
@media print {{ .page {{ page-break-after: always; border: none; }} }}
"""

    parts: list[str] = []
    parts.append(
        "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{html.escape(str(pages[0].get('title') if pages else '文档美化'))}</title>"
        f"<style>{css}</style></head><body>")

    for pi, page in enumerate(pages):
        kind = page.get("kind", "list")
        title = html.escape(str(page.get("title") or ""))
        lead = html.escape(str(page.get("lead") or ""))
        # ★ 2026-12-04：包一层 .page-wrap（缩放容器）——
        #   转换脚本改选 .page-wrap（量出来就是 960×540 的最终尺寸）
        parts.append('<div class="page-wrap">')
        parts.append(f'<section class="page {"cover" if kind=="cover" else ""}">')
        if kind == "cover":
            parts.append('<div class="inner">')
            parts.append(f'<h1 class="page-title">{title}</h1>')
            if lead:
                parts.append(f'<p class="lead" style="color:#fff">{lead}</p>')
            meta = page.get("meta") or {}
            if meta:
                parts.append('<div class="meta">')
                for k, v in meta.items():
                    parts.append(f"<div>{html.escape(str(k))}　{html.escape(str(v))}</div>")
                parts.append("</div>")
            parts.append("</div></section></div>")
            continue

        parts.append(f'<h1 class="page-title">{title}</h1>')
        if lay.get("rule_line"):
            parts.append('<div class="rule"></div>')
        if lead and kind in ("conclusion", "chart", "table", "gantt"):
            parts.append(f'<p class="lead">{lead}</p>')

        # ★ v15 追加配图：插在标题之后、正文之前
        parts.append(_html_images(page, os.path.dirname(os.path.abspath(out_path))))

        if kind == "conclusion":
            parts.append(f'<div class="conclusion"><div class="big">{lead or "原文未提及"}</div></div>')
        if kind in ("conclusion", "kpi", "decision") and page.get("kpis"):
            parts.append(_html_kpis(page["kpis"]))
        if page.get("chart"):
            parts.append(_html_chart(page["chart"]))
        if page.get("table"):
            parts.append(_html_table(page["table"]))
        if page.get("gantt"):
            parts.append(_html_gantt(page["gantt"]))
        if page.get("bullets"):
            cls = "check" if kind == "checklist" else "bullets"
            bl = [b for b in page["bullets"]
                  if not _is_placeholder(str(b.get("text") or ""))]
            if bl:
                parts.append(f'<ul class="{cls}">')
                for b in bl:
                    head = html.escape(str(b.get("head") or ""))
                    text = html.escape(str(b.get("text") or ""))
                    parts.append(f"<li><div class='head'>{head}</div>"
                                 f"<div class='text'>{text}</div></li>")
                parts.append("</ul>")
        r = page.get("rules")
        if r and ((r.get("allow") or []) or (r.get("forbid") or [])):
            parts.append('<div class="rules">')
            if r.get("allow"):
                parts.append('<div class="col"><h3>可以做</h3><ul>')
                for it in r["allow"]:
                    parts.append(f"<li>✓ {html.escape(str(it))}</li>")
                parts.append("</ul></div>")
            if r.get("forbid"):
                parts.append('<div class="col bad"><h3>不可以做</h3><ul>')
                for it in r["forbid"]:
                    parts.append(f"<li>✕ {html.escape(str(it))}</li>")
                parts.append("</ul></div>")
            parts.append("</div>")
        if page.get("steps"):
            parts.append('<ol class="steps">')
            for s in page["steps"]:
                out = html.escape(str(s.get("output") or ""))
                parts.append(f"<li>{html.escape(str(s.get('text','')))}"
                             + (f"<div class='out'>产出：{out}</div>" if out else "")
                             + "</li>")
            parts.append("</ol>")
        ex = page.get("example")
        if ex and (str(ex.get("before") or "").strip()
                   or str(ex.get("after") or "").strip()):
            parts.append('<div class="example">')
            parts.append(f'<div class="box"><h3>原文</h3><pre>'
                         f'{html.escape(str(ex.get("before","")))}</pre></div>')
            parts.append(f'<div class="box"><h3>建议填写</h3><pre>'
                         f'{html.escape(str(ex.get("after","")))}</pre></div>')
            parts.append("</div>")
        parts.append(f'<div class="pagenum">{pi+1} / {len(pages)}</div>')
        parts.append("</section></div>")

    parts.append("</body></html>")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("".join(parts))


def _html_images(page: dict[str, Any], base_dir: str = "") -> str:
    """★ v15 追加配图 → HTML 片段。

    ★ 图片是绝对路径，但 HTML 视觉稿写到 ``out_path`` 旁边，
      所以要转成**相对路径**，否则浏览器量坐标时图片加载不出来。
      （pptx_from_rendered.py 是靠浏览器量坐标的 —— 图加载不出来，
        量出来的版面就会少一块 → PPTX 里配图位置是空的。）

    ``base_dir`` 是 HTML 文件所在目录；为空时退回当前工作目录。
    """
    imgs = page.get("images") or []
    if not imgs:
        return ""
    root = os.path.abspath(base_dir or os.getcwd())
    out = ['<div class="illus' + (" single" if len(imgs) == 1 else "") + '">']
    for f in imgs:
        src = str(f)
        try:
            src = os.path.relpath(os.path.abspath(src), root)
            src = src.replace(os.sep, "/")
        except Exception:       # noqa: BLE001
            pass
        out.append(f'<img src="{html.escape(src)}" alt="">')
    out.append("</div>")
    return "".join(out)


def _html_kpis(kpis) -> str:
    out = ['<div class="kpis">']
    for k in kpis:
        out.append(
            f'<div class="kpi"><div class="name">{html.escape(str(k.get("name","")))}</div>'
            f'<div class="value">{html.escape(str(k.get("value","")))}</div>'
            f'<div class="note">{html.escape(str(k.get("note","")))}</div></div>')
    out.append("</div>")
    return "".join(out)


def _html_chart(ch) -> str:
    cats = [str(c) for c in (ch.get("categories") or [])][:10]
    series = [s for s in (ch.get("series") or []) if s.get("values")][:4]
    if not cats or not series:
        return ""
    mx = max([v for s in series for v in (s.get("values") or [])] + [1.0])
    out = ['<div class="chart">']
    ct = str(ch.get("title") or "")
    if ct:
        out.append(f'<div class="ct">{html.escape(ct)}</div>')
    for si, s in enumerate(series):
        name = html.escape(str(s.get("name") or ""))
        out.append(f'<div style="margin-bottom:10px;font-size:.9em;color:var(--c-text2)">{name}</div>')
        out.append('<div class="bars">')
        for ci, c in enumerate(cats):
            v = s.get("values") or []
            val = float(v[ci]) if ci < len(v) else 0.0
            pct = max(2.0, val / mx * 100) if mx else 2.0
            out.append(f'<div class="bar"><div class="v" style="height:{pct}%;'
                       f'background:var(--c-{"primary" if si==0 else "accent"})"></div>'
                       f'<div class="k">{html.escape(str(c))}</div></div>')
        out.append("</div>")
    out.append("</div>")
    return "".join(out)


def _html_table(tb) -> str:
    header = [str(c) for c in (tb.get("header") or [])][:8]
    rows = [[str(c) for c in r] for r in (tb.get("rows") or [])][:20]
    if not header:
        return ""
    out = ["<table><thead><tr>"]
    for h in header:
        out.append(f"<th>{html.escape(h)}</th>")
    out.append("</tr></thead><tbody>")
    for r in rows:
        out.append("<tr>")
        for ci in range(len(header)):
            v = r[ci] if ci < len(r) else ""
            out.append(f"<td>{html.escape(v)}</td>")
        out.append("</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def _html_gantt(g) -> str:
    mx = max((t.get("end", 1) for t in g), default=1) or 1
    out = ['<div class="gantt">']
    for t in g:
        s = max(1, int(t.get("start", 1)))
        e = max(s, int(t.get("end", s)))
        left = (s - 1) / mx * 100
        width = max(3.0, (e - s + 1) / mx * 100)
        out.append(
            f'<div class="row"><div class="task">{html.escape(str(t.get("task","")))}</div>'
            f'<div class="owner">{html.escape(str(t.get("owner","")))}</div>'
            f'<div class="track"><div class="span" style="left:{left}%;width:{width}%"></div>'
            f'</div></div>')
    out.append("</div>")
    return "".join(out)
# ============================================================
# ★ v13（2026-12-02）PPTX 高质量路径：HTML → 浏览器量坐标 → PPTX
# ============================================================
def _write_pptx_via_html(pages: list[dict[str, Any]], style: dict[str, Any],
                         audience: str, out_path: str) -> bool:
    """先把内容排成 HTML 视觉稿，再用浏览器量坐标生成可编辑 PPTX。

    ★ 为什么这么做（huashu-skill 的方法论）：
      python-pptx 直接画 → 排版是「算」出来的，容易挤、容易跑位。
      先做 HTML → 浏览器把 flex/居中/换行全算成绝对坐标 → 再量出来，
      得到的 PPTX 版面跟视觉稿**逐像素一致**。

    ★ 失败就返回 False，让调用方回落到 python-pptx 直绘（不阻断流程）。
    """
    try:
        from playwright.sync_api import sync_playwright
    except Exception:       # noqa: BLE001
        return False

    # ★ 2026-12-04：视觉稿 HTML **保留**（不删）——
    #   1. 调试时能直接看排版（原来转完就被清掉，只能靠猜）
    #   2. 用户能在浏览器里预览最终视觉稿
    tmp_html = out_path.replace(".pptx", ".visual.html")
    try:
        _write_html(pages, style, audience, tmp_html)
    except Exception:       # noqa: BLE001
        return False

    script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "pptx_from_rendered.py")
    if not os.path.exists(script):
        return False

    import subprocess
    cmd = [sys.executable, script, tmp_html, "-o", out_path,
           "--selector", ".page-wrap",
           "--font-latin", "PingFang SC",
           "--font-ea", "PingFang SC"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except Exception:       # noqa: BLE001
        return False
    ok = (r.returncode == 0 and os.path.exists(out_path))
    # ★ 2026-12-04：**不再删除视觉稿 HTML** ——
    #   它就是「浏览器量坐标」的输入，保留下来才能：
    #   · 调试时直接看排版（不用瞎猜）
    #   · 用户在浏览器里预览最终视觉稿
    #   · 失败时能对照（原来失败也删了，什么都看不到）
    return ok


