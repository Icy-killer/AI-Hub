# -*- coding: utf-8 -*-
"""★ 企业纪要渲染器（★ 复刻微信会议录音纪要的版式）

★★★ 为什么要有这个
    用户（2026-12-06）给了两个微信会议录音纪要链接，★ 指出：
    「北京、图片、示意图、图表层次感都很强……你现在这个是深色的，我们做浅色色系就行」
    → ★ 抓取后提取出完整设计系统（★ 见 style_enterprise.py 顶部说明）
    → ★ 本模块负责**内容怎么摆进这套版式**

★★★ 本模块负责三件事
    ① **hero 抬头**（★ eyebrow + h1 + 摘要 + 标签行）
    ② **part 分区**（★ 编号 + 小标 + h2 + 细分隔线）
    ③ **figure 示意图**（★ ★ 把「流程 / 逻辑 / 对比 / 矩阵」画成
       **纯手写 SVG**，★ 就像微信那套的 `.fn` 节点 + 箭头 + `figcaption`）

★ ★ 与既有 render.py 的关系
    · 本模块**不重写** render.py（★ 那是 4000+ 行的成熟骨架）
    · 而是把既有块渲染结果**重新包装**进企业版容器
    · 新增能力集中在 **SVG 示意图**（★ 现有 render.py 缺这块）
"""
from __future__ import annotations

import html as _html
import json
import re
from typing import Any, Dict, List, Optional, Tuple

# ★ 与 render.py 一致的转义
def _esc(s: Any) -> str:
    return _html.escape(str(s if s is not None else ""), quote=True)


# ===========================================================================
# ① SVG 示意图
# ===========================================================================

#: ★ 节点宽度
_NODE_W = 220
_NODE_H = 46
#: ★ 画布宽
_CANVAS_W = 380


def _txt_lines(s: str, max_n: int = 14) -> List[str]:
    """长文本折行（★ 中文按字宽估算，★ 英文按词）。"""
    s = str(s or "").strip()
    if not s:
        return []
    out: List[str] = []
    cur = ""
    width = 0
    limit = max_n
    for ch in s:
        w = 2 if ord(ch) > 0x2000 else 1
        if width + w > limit:
            out.append(cur)
            cur = ""
            width = 0
        cur += ch
        width += w
    if cur:
        out.append(cur)
    return out[:3]


def _svg_text(x: float, y: float, s: str, cls: str = "ft",
              anchor: str = "middle") -> str:
    return ('<text class="%s" x="%g" y="%g" text-anchor="%s">%s</text>'
            % (cls, x, y, anchor, _esc(s)))


def svg_flow_chain(steps: List[Dict[str, Any]], aria: str = "流程图") -> str:
    """★ 纵向决策链（★ 复刻微信那套的 `.fn` 节点 + 箭头）。

    steps: [{"text": "…", "state": "normal|question|ok|bad", "note": "…"}]
    """
    steps = [s for s in (steps or []) if str(s.get("text") or "").strip()]
    if not steps:
        return ""
    n = len(steps)
    gap = 26
    h = 14 + n * _NODE_H + (n - 1) * gap + 22
    out = ['<svg viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-label="%s">'
           % (_CANVAS_W, h, _CANVAS_W, h, _esc(aria))]
    out.append('<defs><marker id="ent-ar" viewBox="0 0 10 10" refX="8" refY="5" '
               'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
               '<path d="M0,0 L10,5 L0,10 z" class="fs"></path></marker></defs>')
    cx = _CANVAS_W / 2
    y = 14
    for i, s in enumerate(steps):
        st = str(s.get("state") or "normal")
        cls = "fn"
        if st == "question":
            cls = "fn fn-q"
        elif st == "ok":
            cls = "fn fn-ok"
        elif st == "bad":
            cls = "fn fn-bad"
        tcls = "ft ft-inv" if st in ("ok", "bad") else "ft"
        lines = _txt_lines(s.get("text"))
        out.append('<rect class="%s" x="%g" y="%g" width="%d" height="%d" rx="10"></rect>'
                   % (cls, cx - _NODE_W / 2, y, _NODE_W, _NODE_H))
        ty = y + _NODE_H / 2 + 6 - (len(lines) - 1) * 9
        for li, ln in enumerate(lines):
            out.append(_svg_text(cx, ty + li * 18, ln, tcls))
        note = str(s.get("note") or "").strip()
        if note:
            out.append(_svg_text(_CANVAS_W - 8, y + _NODE_H / 2 + 4, note, "fs fs-ok", "end"))
        if i < n - 1:
            out.append('<line class="fl" x1="%g" y1="%g" x2="%g" y2="%g" '
                       'marker-end="url(#ent-ar)"></line>'
                       % (cx, y + _NODE_H, cx, y + _NODE_H + gap))
        y += _NODE_H + gap
    out.append("</svg>")
    return "".join(out)


def svg_compare_two(left: Dict[str, Any], right: Dict[str, Any],
                    aria: str = "两方对照") -> str:
    """★ 左右对垒图（★ 两条水平泳道 + 中间 VS）。"""
    lw, rw = 160, 160
    h = 150
    out = ['<svg viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-label="%s">'
           % (_CANVAS_W, h, _CANVAS_W, h, _esc(aria))]
    out.append('<rect class="fn" x="8" y="14" width="%d" height="110" rx="10"></rect>'
               % lw)
    out.append('<rect class="fn fn-q" x="%d" y="14" width="%d" height="110" rx="10"></rect>'
               % (_CANVAS_W - 8 - rw, rw))
    for i, (side, x, anchor) in enumerate((
            (left, 8 + lw / 2, "middle"),
            (right, _CANVAS_W - 8 - rw / 2, "middle"))):
        name = str(side.get("name") or "").strip()
        if name:
            out.append(_svg_text(x, 42, name, "ft"))
        for j, line in enumerate((side.get("points") or [])[:4]):
            out.append(_svg_text(x, 66 + j * 18, str(line)[:16], "fs"))
    out.append('<text class="ft" x="%g" y="74" text-anchor="middle">VS</text>'
               % (_CANVAS_W / 2))
    out.append('<line class="fl" x1="%g" y1="30" x2="%g" y2="108"></line>'
               % (_CANVAS_W / 2, _CANVAS_W / 2))
    out.append("</svg>")
    return "".join(out)


def svg_logic_tree(root: str, branches: List[Dict[str, Any]],
                  aria: str = "目标拆解") -> str:
    """★ 目标拆解树（★ 根节点 + 分支 + 子项）。"""
    branches = [b for b in (branches or []) if str(b.get("node") or "").strip()]
    if not branches and not root:
        return ""
    n = len(branches)
    gap = 20
    bh = 40
    ch = 30
    kids = max(1, max(len(b.get("children") or []) for b in branches) if branches else 1)
    h = 24 + bh + gap + n * (ch + gap) + 14
    w = 380
    cx = w / 2
    out = ['<svg viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-label="%s">'
           % (w, h, w, h, _esc(aria))]
    out.append('<defs><marker id="ent-ar2" viewBox="0 0 10 10" refX="8" refY="5" '
               'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
               '<path d="M0,0 L10,5 L0,10 z" class="fs"></path></marker></defs>')
    ry = 14
    out.append('<rect class="fn fn-ok" x="%g" y="%g" width="200" height="%d" rx="10"></rect>'
               % (cx - 100, ry, bh))
    out.append(_svg_text(cx, ry + bh / 2 + 6, str(root or "总目标"), "ft ft-inv"))
    y = ry + bh + gap
    for b in branches:
        kids_l = b.get("children") or []
        bw = 190
        out.append('<rect class="fn" x="%g" y="%g" width="%d" height="%d" rx="9"></rect>'
                   % (cx - bw / 2, y, bw, ch))
        out.append(_svg_text(cx, y + ch / 2 + 5, str(b.get("node"))[:14], "ft"))
        out.append('<line class="fl" x1="%g" y1="%g" x2="%g" y2="%g" '
                   'marker-end="url(#ent-ar2)"></line>'
                   % (cx, ry + bh, cx, y))
        yy = y + ch + 12
        for k in kids_l[:3]:
            out.append(_svg_text(cx, yy, str(k)[:18], "fs"))
            yy += 18
        y += ch + gap + max(0, len(kids_l[:3]) - 1) * 18
    out.append("</svg>")
    return "".join(out)


def svg_matrix(cells: List[Dict[str, Any]], aria: str = "对比矩阵") -> str:
    """★ 矩阵图（★ 行 = 维度，列 = 方案）。"""
    cells = [c for c in (cells or []) if str(c.get("row") or "").strip()]
    if not cells:
        return ""
    cols: List[str] = []
    for c in cells:
        cn = str(c.get("col") or "").strip()
        if cn and cn not in cols:
            cols.append(cn)
    cols = cols[:3] or ["方案"]
    colw = 150
    labelw = 76
    rowh = 34
    w = labelw + colw * len(cols)
    h = 30 + rowh * (len(cells) + 1)
    out = ['<svg viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-label="%s">'
           % (w, h, w, h, _esc(aria))]
    # 表头
    for j, cn in enumerate(cols):
        x = labelw + colw * j + colw / 2
        out.append(_svg_text(x, 22, cn[:12], "ft"))
    out.append('<line class="fl" x1="0" y1="30" x2="%d" y2="30"></line>' % w)
    # 行
    seen_rows: List[str] = []
    y = 30
    for c in cells:
        rn = str(c.get("row") or "")
        if rn not in seen_rows:
            seen_rows.append(rn)
            out.append(_svg_text(4, y + 22, rn[:8], "fs", "start"))
        col = str(c.get("col") or cols[0])
        j = cols.index(col) if col in cols else 0
        x = labelw + colw * j + colw / 2
        val = str(c.get("value") or "")
        good = str(c.get("state") or "") in ("ok", "good")
        bad = str(c.get("state") or "") in ("bad", "risk")
        cls = "fs fs-ok" if good else ("fs fs-bad" if bad else "fs")
        out.append(_svg_text(x, y + 22, val[:14], cls))
        y += rowh
    out.append("</svg>")
    return "".join(out)


def svg_bar_list(items: List[Dict[str, Any]], aria: str = "数值分布") -> str:
    """★ 横向条形图（★ 无依赖，★ 纯 SVG）。"""
    items = [i for i in (items or []) if str(i.get("label") or "").strip()]
    if not items:
        return ""
    n = min(len(items), 8)
    items = items[:n]
    barh = 22
    gap = 10
    labelw = 92
    valw = 54
    w = 380
    h = 12 + n * (barh + gap)
    maxv = 0.0
    for it in items:
        try:
            maxv = max(maxv, float(it.get("value") or 0))
        except (TypeError, ValueError):
            pass
    maxv = maxv or 1.0
    out = ['<svg viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-label="%s">'
           % (w, h, w, h, _esc(aria))]
    barw = w - labelw - valw - 8
    y = 12
    for it in items:
        lab = str(it.get("label") or "")[:10]
        out.append(_svg_text(labelw - 8, y + barh / 2 + 5, lab, "fs", "end"))
        try:
            v = float(it.get("value") or 0)
        except (TypeError, ValueError):
            v = 0
        bw = max(2, int(barw * (v / maxv)))
        state = str(it.get("state") or "")
        fill = "var(--good)" if state == "ok" else ("var(--bad)" if state == "bad" else "var(--acc)")
        out.append('<rect x="%d" y="%d" width="%d" height="%d" rx="4" fill="%s" '
                   'opacity=".82"></rect>' % (labelw, y + 3, bw, barh - 6, fill))
        out.append(_svg_text(w - 4, y + barh / 2 + 5, str(it.get("text") or it.get("value") or ""),
                             "fs", "end"))
        y += barh + gap
    out.append("</svg>")
    return "".join(out)


def svg_timeline_marks(marks: List[Dict[str, Any]], aria: str = "时间线") -> str:
    """★ 时间轴（★ 横轴 + 刻度点）。"""
    marks = [m for m in (marks or []) if str(m.get("label") or "").strip()]
    if not marks:
        return ""
    n = min(len(marks), 6)
    marks = marks[:n]
    w = 380
    h = 96
    out = ['<svg viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-label="%s">'
           % (w, h, w, h, _esc(aria))]
    y = 40
    out.append('<line class="fl" x1="16" y1="%g" x2="%g" y2="%g"></line>' % (y, w - 16, y))
    step = (w - 32) / max(1, n - 1) if n > 1 else 0
    for i, m in enumerate(marks):
        x = 16 + step * i if n > 1 else w / 2
        state = str(m.get("state") or "")
        fill = "var(--good)" if state == "ok" else ("var(--bad)" if state == "bad" else "var(--acc)")
        out.append('<circle cx="%g" cy="%g" r="5" fill="%s"></circle>' % (x, y, fill))
        out.append(_svg_text(x, y - 14, str(m.get("label"))[:12], "ft"))
        sub = str(m.get("note") or "")[:16]
        if sub:
            out.append(_svg_text(x, y + 22, sub, "fs"))
    out.append("</svg>")
    return "".join(out)


# ===========================================================================
# ② 块 → SVG 的分发
# ===========================================================================

def block_to_svg(b: Dict[str, Any]) -> Tuple[str, str]:
    """★ 一个块 → (svg, caption)。★ 返回空串表示「画不了」。"""
    bt = str(b.get("type") or "")
    ct = str(b.get("chart_type") or "").lower()
    title = str(b.get("title") or "").strip()

    # —— 目标拆解（★ 必须在 flow 之前判断，★ 否则被 flow 的 steps 分支吃掉）——
    if bt == "chart" and ct == "logic":
        svg = svg_logic_tree(b.get("root") or "总目标",
                             b.get("branches") or b.get("items") or [],
                             title or "目标拆解")
        if svg:
            return svg, title

    # —— 流程 / 逻辑链 ——
    if bt == "chart" and ct in ("flow", "chain"):
        steps = b.get("steps") or b.get("nodes") or b.get("items") or []
        norm = []
        for s in steps:
            if isinstance(s, dict):
                norm.append({
                    "text": s.get("text") or s.get("label") or s.get("title") or "",
                    "state": str(s.get("state") or s.get("type") or "normal"),
                    "note": s.get("note") or s.get("label") or "",
                })
            else:
                norm.append({"text": str(s)})
        svg = svg_flow_chain(norm, title or "流程图")
        return svg, title

    # —— 对比 ——
    if bt == "compare" or (bt == "chart" and ct == "compare"):
        # ★ 新格式：{"left":{...},"right":{...}}
        if isinstance(b.get("left"), dict) and isinstance(b.get("right"), dict):
            def _sd(d):
                return {"name": d.get("name") or d.get("label") or "",
                        "points": [str(x) for x in (d.get("points") or d.get("items")
                                                   or d.get("values") or [])][:4]}
            svg = svg_compare_two(_sd(b["left"]), _sd(b["right"]), title or "两方对照")
            return svg, title
        items = b.get("items") or b.get("sides") or []
        if len(items) >= 2:
            def side(it):
                if not isinstance(it, dict):
                    return {"name": str(it), "points": []}
                return {
                    "name": it.get("name") or it.get("title") or it.get("label") or "",
                    "points": [str(x) for x in (it.get("points") or it.get("items")
                                               or it.get("items_list") or [])][:4],
                }
            svg = svg_compare_two(side(items[0]), side(items[1]), title or "两方对照")
            return svg, title

    # —— 矩阵 ——
    if bt == "chart" and ct == "matrix":
        cells = b.get("cells") or b.get("matrix") or b.get("items") or []
        norm = []
        for c in cells:
            if isinstance(c, dict):
                norm.append({"row": c.get("row") or c.get("dimension") or "",
                             "col": c.get("col") or c.get("option") or "",
                             "value": c.get("value") or c.get("text") or "",
                             "state": c.get("state") or ""})
        svg = svg_matrix(norm, title or "对比矩阵")
        return svg, title

    # —— 时间轴图（★ chart_type=timeline）——
    if bt == "chart" and ct == "timeline":
        items = b.get("items") or b.get("events") or b.get("steps") or []
        norm = []
        for it in items:
            if isinstance(it, dict):
                norm.append({
                    "label": it.get("label") or it.get("date") or it.get("when") or "",
                    "note": it.get("note") or it.get("text") or it.get("what") or "",
                    "state": it.get("state") or "",
                })
            else:
                norm.append({"label": str(it)})
        svg = svg_timeline_marks(norm, title or "时间线")
        if svg:
            return svg, title

    # —— 数值条形 ——
    if bt == "chart" and ct in ("stats", "column", "bar", "dual"):
        items = b.get("items") or b.get("data") or []
        norm = []
        for it in items:
            if isinstance(it, dict):
                norm.append({"label": it.get("label") or it.get("name") or "",
                             "value": it.get("value") or it.get("n") or 0,
                             "text": it.get("text") or it.get("display") or "",
                             "state": it.get("state") or ""})
            elif isinstance(it, (list, tuple)) and len(it) >= 2:
                norm.append({"label": str(it[0]), "value": it[1]})
        svg = svg_bar_list(norm, title or "数值分布")
        return svg, title

    # —— 时间线 ——
    if bt == "timeline":
        items = b.get("items") or b.get("events") or []
        norm = []
        for it in items:
            if isinstance(it, dict):
                norm.append({"label": it.get("when") or it.get("time") or it.get("label") or "",
                             "note": it.get("what") or it.get("text") or "",
                             "state": it.get("state") or ""})
        svg = svg_timeline_marks(norm, title or "时间线")
        return svg, title

    # —— 指标块 → KPI（不是 SVG，★ 走 HTML 路径）——
    return "", ""


# ===========================================================================
# ③ HTML 容器
# ===========================================================================

def hero_html(d: Dict[str, Any], meta: List[str], sub: str = "") -> str:
    """★ hero 抬头（★ 复刻微信那套）。"""
    chips = []
    for m in meta:
        if not str(m).strip():
            continue
        chips.append('<span class="hero-chip">%s</span>' % _esc(m))
    chips_h = ('<div class="hero-meta">%s</div>' % "".join(chips)) if chips else ""
    sub_h = ('<p class="hero-sub">%s</p>' % _esc(sub)) if sub else ""
    return ('<header class="hero">'
            '<div class="hero-eyebrow">MEETING NOTES</div>'
            '<h1 class="editable">%s</h1>%s%s</header>'
            % (_esc(d.get("title") or "会议纪要"), sub_h, chips_h))


def part_html(idx: int, name: str, note: str, inner: str) -> str:
    """★ part 分区容器。"""
    if not inner:
        return ""
    note_h = ('<div class="note">%s</div>' % _esc(note)) if note else ""
    return ('<section class="part">'
            '<div class="part-head">'
            '<span class="part-mark">%02d</span>'
            '<span class="part-eyebrow">PART</span>'
            '<h2>%s</h2></div>%s%s</section>'
            % (idx, _esc(name or ""), note_h, inner))


def figure_html(svg: str, caption: str = "") -> str:
    """★ figure 示意图（★ SVG + 说明文字）。"""
    if not svg:
        return ""
    cap = ('<figcaption>%s</figcaption>' % _esc(caption)) if caption else ""
    return '<figure>%s%s</figure>' % (svg, cap)


def kpi_html(items: List[Dict[str, Any]]) -> str:
    """★ KPI 指标条。"""
    if not items:
        return ""
    cells = []
    for it in items[:6]:
        lab = _esc(it.get("label") or "")
        val = _esc(it.get("value") or "")
        state = str(it.get("state") or "").strip()
        vcls = "k-v %s" % state if state in ("ok", "bad", "warn", "acc") else "k-v"
        sub = it.get("sub")
        sub_h = ('<div class="k-s">%s</div>' % _esc(sub)) if sub else ""
        cells.append('<div class="kpi"><div class="k-l">%s</div>'
                     '<div class="%s">%s</div>%s</div>' % (lab, vcls, val, sub_h))
    return '<div class="kpis">%s</div>' % "".join(cells)


def insight_html(text: str, label: str = "关键判断") -> str:
    if not str(text or "").strip():
        return ""
    return ('<div class="insight"><b>%s</b>　%s</div>'
            % (_esc(label), _esc(text)))


def ck_html(items: List[Dict[str, Any]]) -> str:
    """★ 清单（★ yes / no / next 三态）。"""
    if not items:
        return ""
    lis = []
    for it in items:
        st = str(it.get("state") or "").lower()
        cls = "ck %s" % st if st in ("yes", "no", "next") else "ck"
        t = it.get("text") or it.get("title") or ""
        strong = it.get("strong")
        if strong:
            t = "<b>%s</b> %s" % (_esc(strong), _esc(t))
        else:
            t = _esc(t)
        lis.append('<li class="%s">%s</li>' % (cls, t))
    return '<ul class="ck">%s</ul>' % "".join(lis)


def bill_html(title: str, rows: List[Dict[str, Any]], stamp: str = "") -> str:
    """★ 票据（★ 两侧半圆缺口）。"""
    if not rows:
        return ""
    rs = []
    for r in rows:
        rs.append('<div class="bill-row"><span>%s</span><b>%s</b></div>'
                  % (_esc(r.get("k") or ""), _esc(r.get("v") or "")))
    stamp_h = ('<div class="bill-stamp">%s</div>' % _esc(stamp)) if stamp else ""
    return ('<div class="bill"><div class="bill-head">'
            '<span class="mono">%s</span></div>%s%s</div>'
            % (_esc(title or ""), "".join(rs), stamp_h))


def duel_html(left: Dict[str, Any], right: Dict[str, Any]) -> str:
    """★ 对垒双卡。"""
    def card(d, cls, tag):
        name = _esc(d.get("name") or "")
        pts = "".join("<p>%s</p>" % _esc(x) for x in (d.get("points") or [])[:4])
        tag_h = ('<span class="dc-tag">%s</span>' % _esc(tag)) if tag else ""
        return ('<div class="duel-card %s">%s<div class="card-t">%s</div>%s</div>'
                % (cls, tag_h, name, pts))
    return ('<div class="duel">%s%s</div>'
            % (card(left, "prop", left.get("tag") or ""),
               card(right, "now", right.get("tag") or "")))


def agenda_html(steps: List[Dict[str, Any]]) -> str:
    """★ 议题流程条。"""
    if not steps:
        return ""
    out = []
    for i, s in enumerate(steps):
        now = " now" if s.get("now") else ""
        out.append('<span class="ag-step%s">%s</span>' % (now, _esc(s.get("text") or "")))
        if i < len(steps) - 1:
            out.append('<span aria-hidden="true">›</span>')
    return '<div class="agenda">%s</div>' % "".join(out)
