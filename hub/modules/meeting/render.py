#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""纪要渲染器：模型只产结构化 JSON，版式与图表全部在此生成（HTML / Markdown）。

设计原则
--------
1. 一屏能读完：结论先行、信息分层、留白克制。
2. 图表优先：能用图就不写长段落（流程/时间轴/对照/逻辑/矩阵/数据）。
3. 打印友好：A4 单栏，图表不被切页。
"""
import re
import math

import styles
import style_css
import blocks as blocks_mod
import render_enterprise as ent
import geo_cn

def _esc(s):
    return (str(s if s is not None else "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

# 各风格的图表数量上限（"图表多"的风格给更多）
_CHART_MAX = {
    "classic": 7,
    "report": 7,
    "analysis": 10,     # 数据洞察：图多字少
    "brief": 5,          # 精要摘要：文字为主，图收窄
    "apple": 7,
    "dark": 8,
    "magazine": 6,
}

# ---------------------------------------------------------------------------
# 数据规范化
# ---------------------------------------------------------------------------
def _lst(o, k):
    v = o.get(k) or []
    return v if isinstance(v, list) else [v]


def _norm_tags(raw):
    """开篇标签行：可以是 ["范围：…","期间：…"] 或 [{"label":"范围","value":"…"}]。"""
    out = []
    for t in raw or []:
        if isinstance(t, dict):
            lab = str(t.get("label") or t.get("name") or "").strip()
            val = str(t.get("value") or t.get("text") or "").strip()
            if lab or val:
                out.append({"label": lab, "value": val})
        else:
            v = str(t).strip()
            if v:
                out.append({"label": "", "value": v})
    return out


# ---------------------------------------------------------------------------
# ★★ 图表数据归一化（2026-12-05）
# ---------------------------------------------------------------------------
# 为什么需要这一层（★ 真 bug，不是锦上添花）：
#   LLM 产出的图表数据结构字段名**极不稳定**：
#     flow 要 "steps"，但模型常写 "nodes" / "items" / "flow"
#     compare 要 "left"/"right"，模型常写 "a"/"b" / "left_label"
#     gauge 要 "items"，模型常写 "value"/"data"/"segments"
#   → 字段对不上时，各 _chart_* 函数会**静默返回 None** →
#     整份纪要里**一个图表都没有**，但界面上不报错（最坏情况）。
#   ✓ 这里统一做别名归一化：把各种可能写法映射到渲染函数要的标准字段。
#   ★ 映射表来自「实际扫出来的渲染函数所需字段」，
#     而不是猜的 —— 新增图表类型时记得同步补映射。

_CHART_ALIASES = {
    "flow":    {"steps": ("steps", "nodes", "items", "flow", "list", "chain", "stages", "phases")},
    "chain":   {"steps": ("steps", "nodes", "items", "flow", "list", "chain", "stages")},
    "timeline": {"items": ("items", "nodes", "events", "list", "timeline", "points", "entries")},
    "compare": {"left":  ("left", "a", "option_a", "before", "first", "name_a", "方案A", "left_obj"),
                "right": ("right", "b", "option_b", "after", "second", "name_b", "方案B", "right_obj")},
    "logic":   {"root":   ("root", "root_label", "title", "question", "center", "head"),
                "branches": ("branches", "items", "nodes", "children", "list")},
    "matrix":  {"items": ("items", "cells", "data", "rows", "list"),
                "quadrants": ("quadrants", "axes", "labels", "quadrant_labels")},
    "stats":   {"items": ("items", "stats", "data", "values", "list", "metrics")},
    "gauge":   {"items": ("items", "segments", "data", "value", "parts", "list")},
    "column":  {"items": ("items", "data", "values", "bars", "list", "series")},
    "donut":   {"items": ("items", "data", "slices", "segments", "values", "list"),
                "center": ("center", "center_label", "middle", "title_text")},
    "sketch":  {"nodes": ("nodes", "items", "boxes", "list"),
                "edges": ("edges", "links", "connections", "list"),
                "caption": ("caption", "title", "note", "desc")},
    "map":     {"items": ("items", "markers", "points", "cities", "list"),
                "regions": ("regions", "areas", "provinces", "list"),
                "unit": ("unit", "unit_label", "scale")},
    "sankey":  {"nodes": ("nodes", "items", "list"),
                "links": ("links", "flows", "edges", "list")},
    "dual":    {"bars": ("bars", "left_values", "columns", "left", "items"),
                "lines": ("lines", "right_values", "right", "series"),
                "left_label": ("left_label", "left_title", "left_name"),
                "right_label": ("right_label", "right_title", "right_name")},
    "radar":   {"axes": ("axes", "dimensions", "labels", "items"),
                "series": ("series", "values", "data", "list")},
    "line":    {"series": ("series", "values", "data", "list"),
                "points": ("points", "x", "categories", "labels"),
                "title": ("title", "name", "label")},
}


def _norm_chart_data(d):
    """把图表数据里的别名字段映射成渲染函数要的标准字段。"""
    if not isinstance(d, dict):
        return d
    t = (d.get("type") or "").strip().lower()
    mapping = _CHART_ALIASES.get(t)
    if not mapping:
        return d
    out = dict(d)
    for std, alts in mapping.items():
        if out.get(std):
            continue
        for a in alts:
            v = out.get(a)
            if v:
                out[std] = v
                break
    # ★ compare：left/right 必须是 {"name":..., "points":[...]} 的 dict
    #   模型常写成字符串标签 或 纯列表 → 这里归一
    if t == "compare":
        for side in ("left", "right"):
            v = out.get(side)
            if isinstance(v, str):
                out[side] = {"name": v, "points": []}
            elif isinstance(v, list):
                pts = [x.get("text") if isinstance(x, dict) else str(x)
                       for x in v]
                out[side] = {"name": out.get(side + "_label") or side.upper(),
                             "points": [x for x in pts if x]}
    # ★★ matrix：impact/effort 的**量纲**不统一 —— 代码假设 1~10 分制，
    #   但现代 LLM 常输出 0~1 小数 → 全部落进同一象限 → 图表静默为空。
    #   ✓ 归一：若所有值都 ≤1 → 乘 10 换算到 10 分制。
    if t == "matrix" and isinstance(out.get("items"), list):
        vals = []
        for it in out["items"]:
            if isinstance(it, dict):
                for k in ("impact", "effort"):
                    try:
                        vals.append(float(it.get(k) or 0))
                    except Exception:
                        pass
        if vals and max(vals) <= 1.0 and max(vals) > 0:
            for it in out["items"]:
                if isinstance(it, dict):
                    for k in ("impact", "effort"):
                        try:
                            if it.get(k) is not None:
                                it[k] = float(it[k]) * 10.0
                        except Exception:
                            pass
    # ★ gauge：items 可能是 [{label, value}]（缺 max）→ 补默认 max
    if t == "gauge" and isinstance(out.get("items"), list):
        fixed = []
        for it in out["items"]:
            if not isinstance(it, dict):
                continue
            it = dict(it)
            if it.get("max") in (None, "", 0):
                v = it.get("value")
                try:
                    it["max"] = max(float(v or 0), 1.0)
                except Exception:
                    it["max"] = 100.0
            fixed.append(it)
        out["items"] = fixed
    return out


def normalize(o):
    def dicts(k):
        return [x for x in _lst(o, k) if isinstance(x, dict)]

    def strs(k):
        return [str(x).strip() for x in _lst(o, k)
                if isinstance(x, (str, int, float)) and str(x).strip()]

    diagrams = []
    for d in dicts("diagrams"):
        t = (d.get("type") or "").strip().lower()
        # 全部 16 种图表类型（line/column/donut/sketch 是新增的数值图与示意图）
        if t in ("flow", "timeline", "compare", "logic", "matrix", "stats",
                 "chain", "gauge", "line", "column", "donut", "sketch",
                 "map", "sankey", "dual", "radar"):
            d["type"] = t
            # ★★ 2026-12-05：字段别名归一化
            #   LLM 产出的字段名不稳定（flow 要 steps 但常写 nodes）→
            #   对不上时 _chart_* 静默返回 None → 整份纪要零图表且不报错。
            d = _norm_chart_data(d)
            diagrams.append(d)

    # ── 动态内容块（新版底层）──────────────────────────────────────────────
    # 有 blocks 时，以 blocks 为准，并回填旧字段供下游（派生图表 / Markdown /
    # 汇报分页）继续使用；没有 blocks 的老数据走原来的固定字段路径。
    bl = blocks_mod.normalize_blocks(o.get("blocks"))
    lg = blocks_mod.to_legacy(bl) if bl else {}

    def pick(key, fallback):
        v = lg.get(key) or []
        return v if v else fallback

    return {
        "title": str(o.get("title") or "会议纪要").strip(),
        "meta_date": str(o.get("meta_date") or "").strip(),
        "meeting_type": str(o.get("meeting_type") or "").strip(),
        "topic": str(o.get("topic") or "").strip(),
        "summary": str(o.get("summary") or "").strip(),
        "metrics": pick("metrics", [m for m in dicts("metrics") if str(m.get("label") or "").strip()]),
        "key_points": pick("key_points", strs("key_points")),
        "modules": pick("modules", [m for m in dicts("modules") if m.get("name")]),
        "decisions": pick("decisions", [d for d in dicts("decisions") if str(d.get("content") or "").strip()]),
        "todos": pick("todos", [t for t in dicts("todos") if str(t.get("task") or "").strip()]),
        "timeline": pick("timeline", [t for t in dicts("timeline") if t.get("date") or t.get("milestone")]),
        "diagrams": pick("diagrams", diagrams),
        "risks": pick("risks", strs("risks")),
        "blocks": bl,
        "parts": blocks_mod.normalize_parts(o.get("parts")),
        "tags": _norm_tags(o.get("tags")),
        "review": str(o.get("review") or "").strip(),
        # 下划线开头的内部字段要原样带过去（normalize 之后渲染要用）
        "_notes": list(o.get("_notes") or []),
        "_llm_note": o.get("_llm_note") or "",
        "_segments": list(o.get("_segments") or []),
        "_style": o.get("_style") or "",
        "_variant": o.get("_variant") or 0,
    }




# ---------------------------------------------------------------------------
# 高级组件层（每种风格按 styles.py 的清单取用）
# ---------------------------------------------------------------------------
# 设计约束：
#   1. 零 emoji → 一律用 SVG 图标（hub/web/v5-icons.js 的 iconSvg）
#   2. 零渐变 / 零光晕 / 零重投影 → 颜色全部走 CSS 变量
#   3. 数据缺失不渲染空框 → 每个组件先判断「有没有可渲染的内容」
#   4. 文字用文字版令牌 --ui-text / --ui-text-2 / --ui-text-3 /
#      --ui-accent-text / --ui-ok-text / --ui-warn-text

# 图标 key（对应 v5-icons.js 的 ICON_PATHS）
_CICON = {
    "kpi": "chart", "tldr": "star", "decision": "check", "todo": "checkcircle",
    "timeline": "clock", "compare": "compare", "flow": "flow", "matrix": "grid",
    "risk": "warning", "qa": "chat", "quotes": "quote", "agenda": "list",
    "people": "users", "table": "table", "steps": "steps", "groups": "branch",
    "callout": "info",
}

# 组件标题（可被块自带 title 覆盖）
_CTITLE = {
    "kpi": "关键指标", "tldr": "核心结论", "decision": "拍板结论",
    "todo": "行动项", "timeline": "时间轴", "compare": "两方对照",
    "flow": "推进流程", "matrix": "优先级矩阵", "risk": "风险与卡点",
    "qa": "现场问答", "quotes": "关键原话", "agenda": "议题与结论",
    "people": "参会人与立场", "table": "明细", "steps": "步骤",
    "groups": "共识与分歧", "callout": "要点提示",
}


def _icon(key, size=15, cls=""):
    """输出一个内联 SVG 图标（零 emoji）。

    用 <svg> 直接内联而不是 script 注入 —— 导出的独立 HTML 也能显示。
    """
    return _svg_icon(_CICON.get(key, "package"), size, cls)


# 与 hub/web/v5-icons.js 的 ICON_PATHS 保持一致（只用需要的几个）
_ICON_PATHS = {
    "chart": '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M7 15l3-4 3 3 4-6"/>',
    "star": '<path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
    "check": '<path d="M20 6L9 17l-5-5"/>',
    "checkcircle": '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.2l2.4 2.4 4.6-5"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/>',
    "compare": '<path d="M12 3v18"/><path d="M7 7H4a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h3"/><path d="M17 7h3a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1h-3"/>',
    "flow": '<rect x="2.5" y="8.5" width="6" height="7" rx="1.4"/><rect x="15.5" y="4.5" width="6" height="5" rx="1.4"/><rect x="15.5" y="14.5" width="6" height="5" rx="1.4"/><path d="M8.5 12h3.5V7h3.5"/><path d="M12 12v4.5h3.5"/>',
    "grid": '<rect x="3.5" y="3.5" width="7" height="7" rx="1.3"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.3"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.3"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.3"/>',
    "warning": '<path d="M12 4.2L2.8 20h18.4z"/><path d="M12 10v4"/><path d="M12 17.2v.1"/>',
    "chat": '<path d="M20 15a2 2 0 0 1-2 2H8l-4 3V6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2z"/>',
    "quote": '<path d="M9 7H5.5A1.5 1.5 0 0 0 4 8.5V12a1.5 1.5 0 0 0 1.5 1.5H8v1.5A1.5 1.5 0 0 1 6.5 16.5"/><path d="M20 7h-3.5A1.5 1.5 0 0 0 15 8.5V12a1.5 1.5 0 0 0 1.5 1.5H19v1.5a1.5 1.5 0 0 1-1.5 1.5"/>',
    "list": '<path d="M8 6h12M8 12h12M8 18h12"/><path d="M4 6v.01M4 12v.01M4 18v.01"/>',
    "users": '<circle cx="9" cy="8" r="3.2"/><path d="M3 19c0-3 2.7-5 6-5s6 2 6 5"/><path d="M16 5.5a3 3 0 0 1 0 5.6"/><path d="M17.5 14.4c2 .7 3.5 2.4 3.5 4.6"/>',
    "table": '<rect x="3" y="4" width="18" height="16" rx="1.6"/><path d="M3 9.5h18M3 15h18M9.5 9.5V20"/>',
    "steps": '<path d="M4 6h6v5H4zM14 13h6v5h-6z"/><path d="M10 8.5h2.5a2 2 0 0 1 2 2v2.5"/>',
    "branch": '<circle cx="6" cy="6" r="2.4"/><circle cx="6" cy="18" r="2.4"/><circle cx="18" cy="9" r="2.4"/><path d="M6 8.4v7.2"/><path d="M6 12h7.5a2 2 0 0 0 2-2V9"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5"/><path d="M12 7.8v.1"/>',
    "package": '<path d="M12 3l8 4.2v9.6L12 21l-8-4.2V7.2z"/><path d="M4 7.2l8 4.3 8-4.3M12 11.5V21"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "download": '<path d="M12 4v11"/><path d="M7.5 10.5L12 15l4.5-4.5"/><path d="M4.5 19h15"/>',
    "file": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
    "quote": '<path d="M9 7H5.5A1.5 1.5 0 0 0 4 8.5V12a1.5 1.5 0 0 0 1.5 1.5H8v1.5A1.5 1.5 0 0 1 6.5 16.5"/><path d="M20 7h-3.5A1.5 1.5 0 0 0 15 8.5V12a1.5 1.5 0 0 0 1.5 1.5H19v1.5a1.5 1.5 0 0 1-1.5 1.5"/>',
    "pen": '<path d="M16.5 3.5l4 4L8 20l-5 1 1-5z"/><path d="M14 6l4 4"/>',
    "check": '<path d="M20 6L9 17l-5-5"/>',
    "users": '<circle cx="9" cy="8" r="3.2"/><path d="M3 19c0-3 2.7-5 6-5s6 2 6 5"/><path d="M16 5.5a3 3 0 0 1 0 5.6"/><path d="M17.5 14.4c2 .7 3.5 2.4 3.5 4.6"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/>',
    "compare": '<path d="M12 3v18"/><path d="M7 7H4a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h3"/><path d="M17 7h3a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1h-3"/>',
    "flow": '<rect x="2.5" y="8.5" width="6" height="7" rx="1.4"/><rect x="15.5" y="4.5" width="6" height="5" rx="1.4"/><rect x="15.5" y="14.5" width="6" height="5" rx="1.4"/><path d="M8.5 12h3.5V7h3.5"/><path d="M12 12v4.5h3.5"/>',
    "grid": '<rect x="3.5" y="3.5" width="7" height="7" rx="1.3"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.3"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.3"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.3"/>',
    "branch": '<circle cx="6" cy="6" r="2.4"/><circle cx="6" cy="18" r="2.4"/><circle cx="18" cy="9" r="2.4"/><path d="M6 8.4v7.2"/><path d="M6 12h7.5a2 2 0 0 0 2-2V9"/>',
    "pipeline": '<rect x="2.5" y="9" width="5" height="6" rx="1.2"/><rect x="9.5" y="9" width="5" height="6" rx="1.2"/><rect x="16.5" y="9" width="5" height="6" rx="1.2"/><path d="M7.5 12h2M14.5 12h2"/>',
    "target": '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><circle cx="12" cy="12" r="1"/>',
    "chartbar": '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',
    "piecircle": '<path d="M12 3a9 9 0 1 0 9 9h-9z"/><path d="M15 3.6A9 9 0 0 1 20.4 9H15z"/>',
    "wand": '<path d="M4 20L15 9"/><path d="M16 4l1 3 3 1-3 1-1 3-1-3-3-1 3-1z"/><path d="M6 4v3M4.5 5.5h3"/>',
    "map": '<path d="M9 4.5L3.5 6.8v12.7L9 17.2l6 2.3 5.5-2.3V4.5L15 6.8z"/><path d="M9 4.5v12.7M15 6.8v12.7"/>',
    "layers": '<path d="M12 3.5L2.5 8 12 12.5 21.5 8z"/><path d="M2.5 12L12 16.5 21.5 12"/><path d="M2.5 16L12 20.5 21.5 16"/>',
    "clipboard": '<path d="M9 4H7a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-2"/><rect x="9" y="2.5" width="6" height="3.4" rx="1"/>',
    "clipboardcheck": '<path d="M9 4H7a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-2"/><rect x="9" y="2.5" width="6" height="3.4" rx="1"/><path d="M9 13l2 2 4-4"/>',
    "chart": '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M7 15l3-4 3 3 4-6"/>',
    "star": '<path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
    "checkcircle": '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.2l2.4 2.4 4.6-5"/>',
    "warning": '<path d="M12 4.2L2.8 20h18.4z"/><path d="M12 10v4"/><path d="M12 17.2v.1"/>',
    "chat": '<path d="M20 15a2 2 0 0 1-2 2H8l-4 3V6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2z"/>',
    "list": '<path d="M8 6h12M8 12h12M8 18h12"/><path d="M4 6v.01M4 12v.01M4 18v.01"/>',
    "table": '<rect x="3" y="4" width="18" height="16" rx="1.6"/><path d="M3 9.5h18M3 15h18M9.5 9.5V20"/>',
    "steps": '<path d="M4 6h6v5H4zM14 13h6v5h-6z"/><path d="M10 8.5h2.5a2 2 0 0 1 2 2v2.5"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5"/><path d="M12 7.8v.1"/>',
    "sparkle": '<path d="M12 3.5l1.7 4.6 4.6 1.7-4.6 1.7L12 16.1l-1.7-4.6L5.7 9.8l4.6-1.7z"/><path d="M18.5 15l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5z"/>',
    "crystal": '<path d="M12 2.5l7 5.5-2.5 13h-9L5 8z"/><path d="M12 2.5L9.5 21M12 2.5L14.5 21M5 8h14"/>',
    "notebook": '<path d="M6 3h11a2 2 0 0 1 2 2v16H8a2 2 0 0 1-2-2z"/><path d="M6 3v16"/><path d="M10 8h6M10 12h6"/>',
    "books": '<path d="M4 4.5h6v15H4z"/><path d="M14 4.5h6v15h-6z"/><path d="M10 7.5h4"/>',
}


def _svg_icon(key, size=15, cls=""):
    d = _ICON_PATHS.get(key, _ICON_PATHS["package"])
    return ('<svg class="ci %s" width="%d" height="%d" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="1.7" stroke-linecap="round" '
            'stroke-linejoin="round" aria-hidden="true">%s</svg>'
            % (_esc(cls), int(size), int(size), d))


def _c_head(kind, title, cnt="", no=None, badge=""):
    """组件标题栏：图标 + 标题 + 计数 + 序号徽章。"""
    left = _icon(kind, 15, "ci-h")
    if no is not None:
        left = ('<span class="cno">%s</span>' % _esc(str(no))) + left
    right = ""
    if badge:
        right += '<span class="cbadge">%s</span>' % _esc(badge)
    if cnt:
        right += '<span class="ccnt">%s</span>' % _esc(cnt)
    return ('<div class="chead">%s<span class="ctit">%s</span>%s</div>'
            % (left, _esc(title), right))


# ---------------------------------------------------------------------------
# 数据提取：blocks 优先，回退旧字段
# ---------------------------------------------------------------------------
def _pick_blocks(d, btype):
    """从 blocks 里取出指定类型的块（可多块合并）。"""
    out = []
    for b in (d.get("blocks") or []):
        if b.get("type") == btype:
            out.append(b)
    return out


def _block_items(d, btype):
    """合并某类型所有块的 items。

    ★ 没有对应的块时，从 diagrams 派生（compare / matrix / timeline 等），
    这样「旧字段纪要」也能出高级组件，而不是只有 4 个。
    """
    items = []
    for b in _pick_blocks(d, btype):
        got = b.get("items")
        if got:
            for it in got:
                items.append(it)
            continue
        # ★★ 2026-12-05：text 块没有 items，正文放在 body 里
        #   → 之前这里直接跳过 → 所有文字正文块「有数据但取不到」
        #   → 组件层判定无数据 → 正文全丢。
        if btype == "text":
            body = b.get("body")
            paras = []
            if isinstance(body, str):
                paras = [x.strip() for x in body.split("\n") if x.strip()]
            elif isinstance(body, list):
                paras = [str(x).strip() for x in body if str(x).strip()]
            elif body:
                paras = [str(body).strip()]
            if paras:
                items.append({"title": b.get("title") or "",
                              "body": paras,
                              "note": b.get("note") or ""})
    if items:
        return items
    return _derive_items_from_diagrams(d, btype)


def _derive_items_from_diagrams(d, btype):
    """从 diagrams 派生组件用的 items（统一成 blocks 的形状）。"""
    out = []
    for g in (d.get("diagrams") or []):
        if not isinstance(g, dict):
            continue
        t = g.get("type")
        title = str(g.get("title") or "").strip()
        if btype == "compare" and t == "compare":
            if g.get("left") or g.get("right"):
                out.append({"left": g.get("left") or {}, "right": g.get("right") or {},
                            "title": title})
            elif g.get("items"):
                # 形状 B：[{label,value,note}] → 原样带出，由 _cmp_compare 分配左右
                out.append({"title": title, "items": g.get("items") or []})
        elif btype == "table" and t in ("stats", "column", "donut", "line"):
            its = g.get("items") or g.get("points") or []
            rows = []
            for it in its:
                if isinstance(it, dict):
                    rows.append(it)
                elif isinstance(it, (list, tuple)) and len(it) >= 2:
                    rows.append({"label": str(it[0]), "value": str(it[1])})
            if rows:
                out.append({"title": title, "columns": ["label", "value"],
                            "rows": rows})
        elif btype == "steps" and t in ("flow", "chain"):
            ss = [str(x).strip() for x in (g.get("steps") or []) if str(x).strip()]
            if len(ss) >= 2:
                out.append({"title": title, "items": ss})
        elif btype == "timeline" and t == "timeline":
            its = g.get("items") or []
            if its:
                out.append({"title": title, "items": its})
        elif btype == "agenda" and t == "flow":
            ss = [str(x).strip() for x in (g.get("steps") or []) if str(x).strip()]
            if len(ss) >= 2:
                out.append({"title": title,
                            "items": [{"topic": s, "result": ""} for s in ss]})
    return out


def _block_title(d, btype, default=""):
    for b in _pick_blocks(d, btype):
        t = str(b.get("title") or "").strip()
        if t:
            return t
    return default or _CTITLE.get(btype, "")


def _has_component_data(d, kind):
    """该组件在当前数据里是否有可渲染内容（数据缺失 → 不出框）。"""
    if kind == "kpi":
        return bool(d.get("metrics"))
    # ★★ 2026-12-05：text（叙述性正文块）之前**没有分支** → 组件层永远判定「无数据」
    #   → 所有文字正文（含外部导入纪要的卖点拆解、策略分析）**全部不渲染**。
    if kind == "text":
        return bool(_block_items(d, "text"))
    if kind == "tldr":
        return bool(d.get("summary") or d.get("topic"))
    if kind == "decision":
        return bool(d.get("decisions"))
    if kind == "todo":
        return bool(d.get("todos"))
    if kind == "timeline":
        return bool(d.get("timeline"))
    if kind == "compare":
        return bool(_block_items(d, "compare"))
    if kind == "flow":
        return bool(_block_items(d, "steps") or
                    any(g.get("type") in ("flow", "chain", "logic")
                        for g in d.get("diagrams") or []))
    if kind == "matrix":
        return bool(_block_items(d, "table") or
                    any(g.get("type") == "matrix" for g in d.get("diagrams") or []))
    if kind == "steps":
        return bool(_block_items(d, "steps"))
    if kind == "risk":
        return bool(d.get("risks"))
    if kind == "qa":
        return bool(_block_items(d, "qa"))
    if kind == "quotes":
        return bool(_block_items(d, "quotes"))
    if kind == "agenda":
        return bool(_block_items(d, "agenda"))
    if kind == "people":
        return bool(_block_items(d, "people"))
    if kind == "table":
        return bool(_block_items(d, "table"))
    if kind == "steps":
        return bool(_block_items(d, "steps"))
    if kind == "groups":
        return bool(_block_items(d, "groups"))
    if kind == "callout":
        return bool(_block_items(d, "callout"))
    return False


# ---------------------------------------------------------------------------
# 各组件渲染
# ---------------------------------------------------------------------------
def _cmp_kpi(d, T, no=None):
    """关键指标条：3-5 个大数字 + 说明。"""
    ms = [m for m in (d.get("metrics") or []) if isinstance(m, dict)
          and (str(m.get("value") or "").strip() or str(m.get("label") or "").strip())]
    if not ms:
        return ""
    cards = []
    for m in ms[:6]:
        val = str(m.get("value") or "").strip()
        unit = str(m.get("unit") or "").strip()
        lab = str(m.get("label") or "").strip()
        note = str(m.get("note") or "").strip()
        if not val and not lab:
            continue
        v = ('<span class="v">%s</span>' % _esc(val)) if val else '<span class="v v-empty">—</span>'
        if unit:
            v += '<span class="u">%s</span>' % _esc(unit)
        cards.append('<div class="kpi-c"><div class="vwrap">%s</div>'
                     '<div class="k">%s</div>%s</div>'
                     % (v, _esc(lab),
                        ('<div class="n">%s</div>' % _esc(note)) if note else ""))
    if not cards:
        return ""
    return ('<div class="cmp-kpi">%s</div>' % "".join(cards))


def _cmp_tldr(d, T, no=None):
    """摘要导语（TL;DR 框）。"""
    topic = str(d.get("topic") or "").strip()
    summary = str(d.get("summary") or "").strip()
    if not topic and not summary:
        return ""
    body = []
    if topic:
        body.append('<p class="tl-q">%s</p>' % T(topic))
    if summary:
        body.append('<p class="tl-a">%s</p>' % T(summary))
    return ('<div class="cmp-tldr"><div class="tl-lab">%s<span>%s</span></div>'
            '<div class="tl-body">%s</div></div>'
            % (_icon("star", 14, "ci-h"), _esc(_CTITLE["tldr"]), "".join(body)))


def _cmp_decision(d, T, no=None):
    """决策卡片：结论 + 负责人 + 条件。"""
    ds = [x for x in (d.get("decisions") or []) if str(x.get("content") or "").strip()]
    if not ds:
        return ""
    cards = []
    for x in ds:
        own = str(x.get("owner") or "").strip()
        cond = str(x.get("condition") or "").strip()
        meta = []
        if own:
            meta.append('<span class="dm">%s<span class="dl">负责人</span>%s</span>'
                        % (_icon("users", 12, "ci-s"), _esc(own)))
        if cond:
            meta.append('<span class="dm">%s<span class="dl">条件</span>%s</span>'
                        % (_icon("info", 12, "ci-s"), _esc(cond)))
        cards.append('<div class="cmp-dec"><div class="dc-mark">%s</div>'
                     '<div class="dc-body"><p class="dc-t editable">%s</p>%s</div></div>'
                     % (_icon("check", 15, "ci-m"), T(x.get("content", "")),
                        ('<div class="dc-meta">%s</div>' % "".join(meta)) if meta else ""))
    if not cards:
        return ""
    return '<div class="cmp-dec-grid">%s</div>' % "".join(cards)


def _cmp_todo(d, T, no=None):
    """待办卡片：事项 + 负责人 + 期限 + 优先级徽章。"""
    ts = [t for t in (d.get("todos") or []) if str(t.get("task") or "").strip()]
    if not ts:
        return ""
    cards = []
    for t in ts:
        pr = str(t.get("priority") or "中").strip()
        if pr not in ("高", "中", "低"):
            pr = "中"
        own = str(t.get("owner") or "").strip()
        due = str(t.get("deadline") or "").strip()
        meta = []
        if own:
            meta.append('<span class="tm">%s%s</span>'
                        % (_icon("users", 12, "ci-s"), _esc(own)))
        if due:
            meta.append('<span class="tm">%s%s</span>'
                        % (_icon("clock", 12, "ci-s"), _esc(due)))
        cards.append('<div class="cmp-todo"><span class="pri p-%s">%s</span>'
                     '<p class="tt editable">%s</p>%s</div>'
                     % (pr, _esc(pr), T(t.get("task", "")),
                        ('<div class="tm-row">%s</div>' % "".join(meta)) if meta else ""))
    if not cards:
        return ""
    return '<div class="cmp-todo-grid">%s</div>' % "".join(cards)


def _cmp_timeline(d, T, no=None):
    """议题时间轴：按节点推进。"""
    items = list(d.get("timeline") or [])
    if not items:
        for it in _block_items(d, "timeline"):
            if isinstance(it, dict):
                items.append(it)
    rows = []
    for x in items:
        if not isinstance(x, dict):
            continue
        dt = str(x.get("date") or "").strip()
        ms = str(x.get("milestone") or x.get("label") or x.get("text") or "").strip()
        note = str(x.get("note") or "").strip()
        who = str(x.get("owner") or x.get("speaker") or "").strip()
        if not (dt or ms):
            continue
        meta = []
        if who:
            meta.append('<span class="tm">%s%s</span>' % (_icon("users", 12, "ci-s"), _esc(who)))
        if note:
            meta.append('<span class="tn">%s</span>' % _esc(note))
        rows.append('<li class="tl-i"><span class="tl-dot"></span>'
                    '<div class="tl-when">%s</div>'
                    '<div class="tl-what"><span class="tl-ms editable">%s</span>%s</div></li>'
                    % (_esc(dt), T(ms),
                       ('<div class="tl-meta">%s</div>' % "".join(meta)) if meta else ""))
    if not rows:
        return ""
    return '<ul class="cmp-timeline">%s</ul>' % "".join(rows)


def _cmp_compare(d, T, no=None):
    """对比矩阵：方案 A/B 优缺点。"""
    items = _block_items(d, "compare")
    pairs = []
    if not items:
        # legacy：直接看 diagrams 里的 compare
        items = [g for g in (d.get("diagrams") or [])
                 if isinstance(g, dict) and g.get("type") == "compare"]
    for it in items:
        if not isinstance(it, dict):
            continue
        l = it.get("left") or {}
        r = it.get("right") or {}
        lp = [str(x).strip() for x in (l.get("points") or []) if str(x).strip()]
        rp = [str(x).strip() for x in (r.get("points") or []) if str(x).strip()]
        if not (lp or rp):
            continue
        pairs.append((str(l.get("name") or "").strip(), lp,
                      str(r.get("name") or "").strip(), rp))
    if not pairs:
        # 形状 B：{label, value, note} 的逐项对比 → 左右分栏
        flat = []
        for it in _block_items(d, "compare"):
            if not isinstance(it, dict):
                continue
            if it.get("label"):
                flat.append(it)
            elif isinstance(it.get("items"), list):
                for x in it["items"]:
                    if isinstance(x, dict) and x.get("label"):
                        flat.append(x)
        if len(flat) >= 2:
            half = (len(flat) + 1) // 2
            lp = []
            for x in flat[:half]:
                s = str(x.get("value") or "").strip()
                if s:
                    lp.append(s)
            rp = []
            for x in flat[half:]:
                s = str(x.get("value") or "").strip()
                if s:
                    rp.append(s)
            lname = str(flat[0].get("label") or "方案 A").strip()
            rname = str(flat[half].get("label") or "方案 B").strip()
            if lp or rp:
                pairs.append((lname, lp, rname, rp))
    if not pairs:
        # 形状 C：left/right 直接放在 items 里
        for it in _block_items(d, "compare"):
            if isinstance(it, dict) and it.get("left") and it.get("right"):
                lp = [str(x).strip() for x in ((it.get("left") or {}).get("points") or [])
                      if str(x).strip()]
                rp = [str(x).strip() for x in ((it.get("right") or {}).get("points") or [])
                      if str(x).strip()]
                if lp or rp:
                    pairs.append((str((it.get("left") or {}).get("name") or ""), lp,
                                  str((it.get("right") or {}).get("name") or ""), rp))
    if not pairs:
        return ""
    out = []
    for ln, lp, rn, rp in pairs:
        def side(tag, nm, pts):
            lis = "".join('<li>%s</li>' % T(x) for x in pts)
            return ('<div class="cmp-side s-%s"><div class="s-tag">%s</div>'
                    '<div class="s-name">%s</div><ul class="s-list">%s</ul></div>'
                    % (tag, _esc(tag.upper()), _esc(nm or "—"), lis or "<li>—</li>"))
        out.append('<div class="cmp-matrix">%s%s</div>'
                   % (side("a", ln, lp), side("b", rn, rp)))
    return '<div class="cmp-cmp">%s</div>' % "".join(out)


def _cmp_flow(d, T, no=None):
    """流程 / 逻辑链（横向节点链）。"""
    steps = []
    for it in _block_items(d, "steps"):
        s = _it_str(it)
        if s:
            steps.append(s)
    if not steps:
        for g in (d.get("diagrams") or []):
            if g.get("type") in ("flow", "chain", "logic"):
                # 兼容 steps / nodes 两种字段名
                ss = [str(x).strip() for x in ((g.get("steps") or g.get("nodes") or []))
                      if str(x).strip()]
                if len(ss) >= 2:
                    steps = ss
                    break
    if len(steps) < 2:
        return ""
    nodes = []
    for i, s in enumerate(steps):
        nodes.append('<li class="fc-n"><span class="fc-i">%d</span>'
                     '<span class="fc-t editable">%s</span></li>' % (i + 1, T(s)))
    return '<ol class="cmp-flow">%s</ol>' % "".join(nodes)


def _cmp_matrix(d, T, no=None):
    """优先级矩阵（四象限）。

    数据源：matrix 图表的 quadrants；没有 matrix 图表时，用
    「todo 的优先级 × 期限」派生一个两象限矩阵（有数据才出）。
    """
    quads = []
    for g in (d.get("diagrams") or []):
        if g.get("type") != "matrix":
            continue
        for q in (g.get("quadrants") or []):
            if isinstance(q, dict):
                nm = str(q.get("q") or "").strip()
                its = [str(x).strip() for x in (q.get("items") or []) if str(x).strip()]
                if nm or its:
                    quads.append((nm, its))
    if not quads:
        # 形状 B：{rows, cols, values} → 每行一格
        for g in (d.get("diagrams") or []):
            if g.get("type") != "matrix":
                continue
            rows = g.get("rows") or []
            cols = g.get("cols") or []
            vals = g.get("values") or []
            if rows and cols:
                for i, r in enumerate(rows):
                    rowv = vals[i] if i < len(vals) else []
                    desc = " · ".join(
                        "%s %s" % (cols[j], rowv[j])
                        for j in range(min(len(cols), len(rowv)))
                        if rowv[j])
                    quads.append((str(r), [desc] if desc else []))
                break
    if not quads:
        # 形状 C：{items:[{impact,effort,label}]} → 按影响/成本分象限
        buckets = {"高影响 · 低成本": [], "高影响 · 高成本": [],
                   "低影响 · 低成本": [], "低影响 · 高成本": []}
        keys = list(buckets.keys())
        for g in (d.get("diagrams") or []):
            for it in (g.get("items") or []):
                if not isinstance(it, dict):
                    continue
                lab = str(it.get("label") or it.get("task") or "").strip()
                if not lab:
                    continue
                try:
                    imp = float(it.get("impact") or 0)
                except Exception:
                    imp = 0.0
                try:
                    eff = float(it.get("effort") or 0)
                except Exception:
                    eff = 0.0
                idx = (0 if imp >= 5 else 1) if eff < 5 else (2 if imp >= 5 else 3)
                buckets[keys[idx]].append(lab)
        quads = [(k, v) for k, v in buckets.items() if v]
    if not quads:
        return ""
    cells = []
    for nm, its in quads:
        lis = "".join('<li>%s</li>' % T(x) for x in its) or "<li>—</li>"
        cells.append('<div class="mx-c"><div class="mx-q">%s</div>'
                     '<ul class="mx-list">%s</ul></div>' % (_esc(nm or "—"), lis))
    return '<div class="cmp-matrix-grid">%s</div>' % "".join(cells)


def _cmp_risk(d, T, no=None):
    """风险与依赖（带等级色）。"""
    rows = []
    items = _block_items(d, "risk")
    if not items:
        # legacy：risks 是字符串列表（可带 {"text":..,"level":..,"owner":..}）
        items = []
        for r in (d.get("risks") or []):
            if isinstance(r, dict):
                items.append(r)
            elif str(r).strip():
                items.append({"text": str(r).strip()})
    for it in items:
        if isinstance(it, dict):
            s = str(it.get("text") or it.get("risk") or "").strip()
            lv = str(it.get("level") or "").strip()
            own = str(it.get("owner") or "").strip()
            if not s:
                continue
            if lv not in ("高", "中", "低"):
                lv = ""
        else:
            s = _it_str(it)
            lv = own = ""
            if not s:
                continue
        lv_h = ('<span class="rv lv-%s">%s</span>' % (_esc(lv), _esc(lv))) if lv else ""
        own_h = ('<span class="ro">%s%s</span>' % (_icon("users", 12, "ci-s"), _esc(own))) if own else ""
        rows.append('<li class="rk-i%s"><span class="rk-ic">%s</span>'
                    '<div class="rk-b"><p class="rk-t editable">%s</p>'
                    '<div class="rk-m">%s%s</div></div></li>'
                    % ((" lv-" + _esc(lv)) if lv else "", _icon("warning", 15, "ci-m"),
                       T(s), lv_h, own_h))
    if not rows:
        return ""
    return '<ul class="cmp-risk">%s</ul>' % "".join(rows)


def _cmp_qa(d, T, no=None):
    """问答亮点：提问 + 回答 + 说话人。"""
    rows = []
    for it in _block_items(d, "qa"):
        if not isinstance(it, dict):
            continue
        q = str(it.get("q") or it.get("question") or "").strip()
        a = str(it.get("a") or it.get("answer") or "").strip()
        asker = str(it.get("asker") or it.get("q_by") or "").strip()
        answerer = str(it.get("answerer") or it.get("a_by") or "").strip()
        if not (q or a):
            continue
        qh = ('<span class="q-who">%s</span>' % _esc(asker)) if asker else ""
        ah = ('<span class="q-who">%s</span>' % _esc(answerer)) if answerer else ""
        rows.append('<li class="qa-i"><div class="qa-row q"><span class="q-tag">问</span>'
                    '<div class="q-b"><p class="q-t editable">%s</p>%s</div></div>%s</li>'
                    % (T(q), qh,
                       ('<div class="qa-row a"><span class="q-tag">答</span>'
                        '<div class="q-b"><p class="q-t editable">%s</p>%s</div></div>'
                        % (T(a), ah)) if a else ""))
    if not rows:
        return ""
    return '<ul class="cmp-qa">%s</ul>' % "".join(rows)


def _cmp_quotes(d, T, no=None):
    """关键原话：引用块 + 说话人。"""
    rows = []
    for it in _block_items(d, "quotes"):
        if isinstance(it, dict):
            s = str(it.get("text") or it.get("quote") or "").strip()
            sp = str(it.get("speaker") or it.get("who") or "").strip()
            rl = str(it.get("role") or it.get("title") or "").strip()
        else:
            s, sp, rl = _it_str(it), "", ""
        if not s:
            continue
        cite = " · ".join([x for x in (sp, rl) if x])
        rows.append('<blockquote class="cmp-quote"><p class="editable">%s</p>%s</blockquote>'
                    % (T(s), ('<cite>%s</cite>' % _esc(cite)) if cite else ""))
    if not rows:
        return ""
    return '<div class="cmp-quotes">%s</div>' % "".join(rows)


def _cmp_agenda(d, T, no=None):
    """议题与结论清单。"""
    rows = []
    for it in _block_items(d, "agenda"):
        if not isinstance(it, dict):
            s = _it_str(it)
            if s:
                rows.append('<li class="ag-i"><span class="ag-n"></span>'
                            '<span class="ag-t editable">%s</span></li>' % T(s))
            continue
        tp = str(it.get("topic") or it.get("name") or "").strip()
        rs = str(it.get("result") or it.get("conclusion") or "").strip()
        own = str(it.get("owner") or "").strip()
        if not (tp or rs):
            continue
        meta = ""
        if own:
            meta = '<span class="ag-o">%s%s</span>' % (_icon("users", 12, "ci-s"), _esc(own))
        rows.append('<li class="ag-i"><span class="ag-n"></span>'
                    '<div class="ag-b"><span class="ag-t editable">%s</span>%s%s</div></li>'
                    % (T(tp or "—"),
                       ('<span class="ag-r editable">%s</span>' % T(rs)) if rs else "",
                       meta))
    if not rows:
        return ""
    return '<ul class="cmp-agenda">%s</ul>' % "".join(rows)


def _cmp_people(d, T, no=None):
    """参会人与立场。"""
    rows = []
    for it in _block_items(d, "people"):
        if not isinstance(it, dict):
            s = _it_str(it)
            if s:
                rows.append('<li class="pp-i"><span class="pp-n">%s</span>'
                            '<span class="pp-r">—</span></li>' % T(s))
            continue
        nm = str(it.get("name") or it.get("person") or "").strip()
        rl = str(it.get("role") or it.get("title") or "").strip()
        st = str(it.get("stance") or it.get("opinion") or "").strip()
        if not nm:
            continue
        stc = ""
        if st:
            stc = '<span class="pp-s">%s</span>' % _esc(st)
        rows.append('<li class="pp-i"><span class="pp-av">%s</span>'
                    '<span class="pp-nm">%s</span>'
                    '<span class="pp-r">%s</span>%s</li>'
                    % (_esc(nm[:1]), _esc(nm), _esc(rl or "—"), stc))
    if not rows:
        return ""
    return '<ul class="cmp-people">%s</ul>' % "".join(rows)


def _cmp_table(d, T, no=None):
    """明细表（结构化行）。"""
    rows = []
    for it in _block_items(d, "table"):
        if not isinstance(it, dict):
            continue
        cols = it.get("columns") or it.get("headers") or []
        cells = it.get("rows") or it.get("items") or []
        if not cols:
            # 形状 B：{items:[{label,value}]} → 自动两列
            if cells and isinstance(cells[0], dict):
                keys = []
                for c in cells:
                    if isinstance(c, dict):
                        for k in c.keys():
                            if k not in keys and k not in ("note", "title"):
                                keys.append(k)
                if len(keys) >= 1:
                    cols = keys
            else:
                continue
        head = "".join("<th>%s</th>" % _esc(str(c)) for c in cols)
        body = []
        for r in cells:
            if isinstance(r, dict):
                vals = []
                for c in cols:
                    k = str(c)
                    v = r.get(k)
                    if v is None:
                        v = r.get(c)
                    if v is None:
                        v = r.get("name") if k in ("label", "名称", "项目") else ""
                        if v is None:
                            v = r.get("value") if k in ("value", "数值", "值") else ""
                    vals.append(str(v if v is not None else ""))
            elif isinstance(r, (list, tuple)):
                vals = [str(x) for x in r]
            else:
                vals = [str(r)]
            body.append("<tr>%s</tr>"
                        % "".join("<td>%s</td>" % _esc(v) for v in vals))
        if not body:
            continue
        rows.append('<table class="cmp-table"><thead><tr>%s</tr></thead>'
                    '<tbody>%s</tbody></table>' % (head, "".join(body)))
    if not rows:
        return ""
    return '<div class="cmp-tables">%s</div>' % "".join(rows)


def _cmp_steps(d, T, no=None):
    """步骤清单。"""
    steps = []
    for it in _block_items(d, "steps"):
        s = _it_str(it)
        if s:
            steps.append(s)
    if len(steps) < 2:
        for g in (d.get("diagrams") or []):
            if g.get("type") in ("flow", "chain", "logic"):
                ss = [str(x).strip() for x in ((g.get("steps") or g.get("nodes") or []))
                      if str(x).strip()]
                if len(ss) >= 2:
                    steps = ss
                    break
    if len(steps) < 2:
        return ""
    lis = "".join('<li><span class="sp-i">%d</span><span class="sp-t editable">%s</span></li>'
                  % (i + 1, T(s)) for i, s in enumerate(steps))
    return '<ol class="cmp-steps">%s</ol>' % lis


def _cmp_groups(d, T, no=None):
    """共识与分歧（分组卡片）。"""
    groups = []
    for it in _block_items(d, "groups"):
        if not isinstance(it, dict):
            continue
        nm = str(it.get("name") or "").strip()
        its = [str(x).strip() for x in (it.get("items") or []) if str(x).strip()]
        if nm or its:
            groups.append((nm, its))
    if not groups:
        return ""
    cards = []
    for nm, its in groups:
        lis = "".join('<li>%s</li>' % T(x) for x in its) or "<li>—</li>"
        cards.append('<div class="gp-c"><div class="gp-n">%s</div>'
                     '<ul class="gp-l">%s</ul></div>' % (_esc(nm or "要点"), lis))
    return '<div class="cmp-groups">%s</div>' % "".join(cards)


def _cmp_callout(d, T, no=None):
    """要点提示。"""
    rows = []
    for it in _block_items(d, "callout"):
        s = _it_str(it)
        if s:
            rows.append('<div class="co-i editable">%s</div>' % T(s))
    if not rows:
        return ""
    return '<div class="cmp-callout">%s</div>' % "".join(rows)


# 组件 → 渲染函数
_CMP_FN = {
    "kpi": _cmp_kpi, "tldr": _cmp_tldr, "decision": _cmp_decision,
    "todo": _cmp_todo, "timeline": _cmp_timeline, "compare": _cmp_compare,
    "flow": _cmp_flow, "matrix": _cmp_matrix, "risk": _cmp_risk,
    "qa": _cmp_qa, "quotes": _cmp_quotes, "agenda": _cmp_agenda,
    "people": _cmp_people, "table": _cmp_table, "steps": _cmp_steps,
    "groups": _cmp_groups, "callout": _cmp_callout,
}

# 需要用 <section> 包起来（有标题栏）的组件
_CMP_SECTION = {"decision", "todo", "timeline", "compare", "risk", "qa",
                "quotes", "agenda", "people", "table", "steps", "groups",
                "callout", "matrix", "flow"}


def render_component(kind, d, T=_esc, no=None, title=""):
    """渲染单个组件；没有数据 → 空串（不出空框）。"""
    fn = _CMP_FN.get(kind)
    if not fn:
        return ""
    if not _has_component_data(d, kind):
        return ""
    body = fn(d, T, no)
    if not body:
        return ""
    if kind in ("kpi", "tldr"):
        return body
    t = title or _block_title(d, kind)
    cnt = _cmp_count(d, kind)
    head = _c_head(kind, t, cnt, no)
    return '<section class="blk cmp-blk cmp-%s">%s%s</section>' % (kind, head, body)


def _cmp_count(d, kind):
    """组件的条目计数（用于标题右侧）。"""
    if kind == "decision":
        return "%d 项" % len(d.get("decisions") or [])
    if kind == "todo":
        return "%d 项" % len(d.get("todos") or [])
    if kind == "timeline":
        return "%d 项" % len(d.get("timeline") or [])
    if kind == "risk":
        return "%d 条" % len(d.get("risks") or [])
    if kind == "kpi":
        return ""
    n = len(_block_items(d, kind))
    return "%d 条" % n if n else ""


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
# 重点词表：命中即在「精要摘要」版式里高亮加粗
_HL_PATTERNS = [
    (r"\d[\d,\.]*\s*(?:%|％|亿|万|千|元|块|台|套|个|人|天|月|周|年|倍|点|pp|BP)",
     "数字与量级"),
    (r"(必须|务必|立即|当天|截止|deadline|红线|底线|硬指标|唯一|拍板|落地|"
     r"负责人|责任人|风险|延期|滞后|亏损|损失|下降|未达成|未启动|告急)",
     "风险与动作"),
    (r"(决策|结论|共识|批准|通过|启动|上线|上市|发布|完成|达成|增长|提升|"
     r"首销|目标|指标|节点)", "结论与目标"),
]
_HL_RE = re.compile("|".join("(%s)" % p for p, _ in _HL_PATTERNS), re.I)


def _hl(text):
    """把重点内容包成 <b>，用于「精要摘要」版式。"""
    s = _esc(text)
    if not s:
        return s
    # 避免把已有的 HTML 标签内容重复处理
    out, last = [], 0
    for m in _HL_RE.finditer(s):
        if m.start() < last:
            continue
        out.append(s[last:m.start()])
        out.append("<b>%s</b>" % m.group(0))
        last = m.end()
    out.append(s[last:])
    return "".join(out)


def _clip(s, n):
    """截断到 n 个字，超出加省略号（图表元素要精炼）。"""
    s = str(s or "").strip()
    return s if len(s) <= n else s[:n] + "\u2026"


def fmt_ts(sec):
    try:
        sec = int(float(sec))
        h, rem = divmod(sec, 3600)
        m, s = divmod(rem, 60)
        return ("%d:%02d:%02d" % (h, m, s)) if h else ("%02d:%02d" % (m, s))
    except Exception:
        return ""


CSS = """
:root{
 --bg:#F4F5F7; --card:#FFFFFF; --ink:#161A20; --sub:#3A424E; --muted:#8A93A0;
 --blue:#005BAC; --blue-2:#0A7FD6; --blue-soft:#EEF6FD; --blue-line:#CFE3F6;
 --red:#C8102E; --red-soft:#FDF2F3; --red-line:#F2CFD4;
 --green:#1E8A4C; --green-soft:#EFFAF3; --green-line:#C6E9D4;
 --amber:#B26A00; --amber-soft:#FFF8EC; --amber-line:#F2E0C0;
 --line:#E6E9EE; --chip:#F0F3F7;
 --surface:#FAFBFD; --surface-2:#F7F8FA; --track:#EAEEF4;
 /* ── 语义色：所有风格必须定义这一组，组件一律引用变量不再写死颜色 ──
    pri-high/pri-mid/pri-low  优先级（甘特条、待办标签）
    danger/warn/ok            语义：风险 / 警示 / 通过
    on-accent                 反白文字（深底上的前景色） */
 --pri-high:#0A4A85; --pri-high-2:#1A6BAF; --pri-high-bg:#EEF4FB; --pri-high-line:#C9DCF0;
 --pri-mid:#2E7FC4;  --pri-mid-2:#5AA0D8;  --pri-mid-bg:#F0F6FC;  --pri-mid-line:#D2E4F4;
 --pri-low:#8FB4D6;  --pri-low-2:#B4D0E8;  --pri-low-bg:#F6FAFD;  --pri-low-line:#E1EDF7;
 --pri-low-ink:#123A5E;
 --danger:#C8102E; --danger-bg:#FDF2F3; --danger-line:#F2CFD4;
 --warn:#B47A18;    --warn-bg:#FFF6EC;    --warn-line:#F2E0C0;
 --ok:#1E8A4C;      --ok-bg:#EFFAF3;      --ok-line:#C6E9D4;
 --info:#005BAC;    --info-bg:#EEF6FD;    --info-line:#CFE3F6;
 --on-accent:#FFFFFF;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{background:var(--bg);color:var(--ink);padding:20px 16px 56px;
 font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
 line-height:1.62;-webkit-font-smoothing:antialiased;font-size:15px}
.wrap{max-width:1120px;margin:0 auto}
.editable{outline:none;border-radius:5px;transition:box-shadow .12s}
body.editing .editable:hover{box-shadow:0 0 0 2px var(--blue-soft)}
body.editing .editable:focus{box-shadow:0 0 0 2px var(--blue);background:#fff}
.hd{position:relative;background:#0B4F86;
 color:#fff;border-radius:16px;padding:20px 30px 18px;margin-bottom:12px;overflow:hidden;
 border-bottom:4px solid #0B5FA8}
.hd:after{content:"";position:absolute;right:-60px;top:-70px;width:260px;height:260px;
 border-radius:50%;background:rgba(255,255,255,.09)}
.hd .kicker{font-size:11.5px;letter-spacing:2.4px;font-weight:600;opacity:.82}
.hd h1{margin:5px 0 0;font-size:26px;line-height:1.28;letter-spacing:.3px;position:relative}
.hd .metabar{display:flex;flex-wrap:wrap;gap:7px;margin-top:11px;position:relative}
.hd .metabar span{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.22);
 border-radius:20px;padding:3px 11px;font-size:12px}
.lede{background:#fff;border:1px solid var(--line);border-left:5px solid var(--blue);
 border-radius:4px 12px 12px 4px;padding:14px 20px;margin-bottom:12px}
.lede .lab{font-size:11.5px;font-weight:700;color:var(--blue);letter-spacing:1.6px;margin-bottom:5px},
".tl-lab", ".tl-q", ".tl-a"
.lede p{margin:0;font-size:15px;color:var(--ink);font-weight:500;line-height:1.68}
.lede p+p{margin-top:5px}
.notice{background:var(--warn-bg);border:1px solid var(--warn-line);border-left:5px solid var(--warn);
 border-radius:4px 12px 12px 4px;padding:11px 18px;margin-bottom:12px;
 font-size:13.5px;color:#7A4E06;line-height:1.7}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(168px,1fr));gap:10px;margin-bottom:12px}
.metric{background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px 16px;
 border-top:3px solid var(--blue)}
.metric .v{font-size:24px;font-weight:800;color:var(--blue);line-height:1.14;
 font-variant-numeric:tabular-nums;letter-spacing:-.4px}
.metric .v small{font-size:13px;font-weight:700;margin-left:2px}
.metric .l{font-size:12.5px;color:var(--sub);margin-top:3px;font-weight:600}
.metric .n{font-size:11.5px;color:var(--muted);margin-top:2px}
section.blk{background:var(--card);border:1px solid var(--line);border-radius:14px;
 padding:16px 20px;margin-bottom:12px}
h2.sec{font-size:15px;color:var(--ink);margin:0 0 12px;display:flex;align-items:center;gap:9px;
 font-weight:800;letter-spacing:.3px}
h2.sec .no{width:22px;height:22px;border-radius:6px;background:var(--blue);color:#fff;
 font-size:12px;display:flex;align-items:center;justify-content:center;flex:none;font-weight:700}
h2.sec .cnt{font-size:11.5px;color:var(--muted);font-weight:600;margin-left:auto}
.kps{display:grid;grid-template-columns:repeat(auto-fill,minmax(238px,1fr));gap:8px}
.kp{background:var(--blue-soft);border-radius:9px;padding:9px 13px 9px 28px;font-size:13.5px;
 color:var(--ink);position:relative;line-height:1.5}
.kp:before{content:"";position:absolute;left:12px;top:15px;width:7px;height:7px;
 border-radius:2px;background:var(--blue);transform:rotate(45deg)}
.mods{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:12px}
.mod{border:1px solid var(--line);border-left:3px solid var(--red);border-radius:0 10px 10px 0;
 padding:13px 16px;background:var(--surface)}
.mod h3{margin:0 0 10px;font-size:14px;color:var(--ink);font-weight:800;display:flex;
 align-items:center;gap:7px;padding-bottom:8px;border-bottom:1px dashed var(--line)}
.mod h3 .mic{color:var(--red);font-size:11px;opacity:.7}
.mod h3 em{margin-left:auto;font-style:normal;font-size:11px;font-weight:800;color:var(--muted);
 background:var(--chip);border-radius:20px;padding:1px 8px}
ul.mdet{margin:0;padding-left:0;list-style:none;display:flex;flex-direction:column;gap:7px}
ul.mdet li{position:relative;padding:6px 10px 6px 22px;font-size:13px;color:var(--sub);
 line-height:1.55;background:var(--surface);border:1px solid var(--line);border-radius:7px}
ul.mdet li .mdot{position:absolute;left:9px;top:13px;width:6px;height:6px;border-radius:50%;
 background:var(--red);opacity:.5}
ul.dots{margin:0;padding-left:0;list-style:none}
ul.dots li{position:relative;padding:2px 0 2px 15px;font-size:13px;color:var(--sub);line-height:1.55}
ul.dots li:before{content:"";position:absolute;left:3px;top:11px;width:5px;height:5px;
 border-radius:50%;background:var(--red);opacity:.55}
.charts{display:grid;grid-template-columns:1fr 1fr;gap:12px;align-items:start}
.charts .chart.wide{grid-column:1 / -1}
@media(max-width:760px){.charts{grid-template-columns:1fr}}
.chart{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:13px 15px 16px;
 display:flex;flex-direction:column;min-height:240px}
.chart.wide{min-height:180px}
.chart .ct{font-size:12.5px;font-weight:800;color:var(--blue);margin-bottom:12px;
 display:flex;align-items:center;gap:6px;flex:none;padding-bottom:8px;border-bottom:1px dashed var(--line)}
.chart .ct i{font-style:normal;font-size:13px}
.chart .cb{flex:1 1 auto;display:flex;flex-direction:column;justify-content:center}
.flow{display:flex;flex-wrap:wrap;align-items:stretch;gap:0;flex:1}
.flow .st{position:relative;flex:1 1 0;min-width:96px;background:#fff;border:1.5px solid var(--blue-line);
 border-radius:9px;padding:22px 14px 22px 18px;font-size:13.5px;color:var(--ink);line-height:1.5;
 display:flex;align-items:center;min-height:110px}
.flow .st b{position:absolute;left:0;top:0;bottom:0;width:4px;background:var(--blue);border-radius:9px 0 0 9px}
.flow .st span{padding-left:6px}
.flow .ar{display:flex;align-items:center;color:var(--blue);font-size:15px;padding:0 6px;flex:none;font-weight:700}
.tl{position:relative;margin:4px 0 2px 4px;padding-left:24px}
.tl:before{content:"";position:absolute;left:5px;top:8px;bottom:8px;width:2px;
 background:var(--blue-line)}
.tl .ti{position:relative;padding:0 0 16px}
.tl .ti:last-child{padding-bottom:0}
.tl .ti:before{content:"";position:absolute;left:-24px;top:3px;width:12px;height:12px;
 border-radius:50%;background:#fff;border:3px solid var(--blue)}
.tl .ti.hot:before{border-color:var(--red);outline:2px solid var(--red-line);outline-offset:2px}
.tl .ti .d{font-size:13px;font-weight:800;color:var(--red);letter-spacing:.2px}
.tl .ti .m{font-size:13px;color:var(--sub);line-height:1.55}
.cmp{display:grid;grid-template-columns:1fr 1fr;gap:11px}
.cmpc{border-radius:10px;padding:14px 15px;border:1.5px solid var(--line);background:#fff}
.cmpc.l{background:var(--blue-soft);border-color:var(--blue-line)}
.cmpc.r{background:var(--red-soft);border-color:var(--red-line)}
.cmpc h4{margin:0 0 10px;font-size:13px;font-weight:800;color:var(--ink);
 padding-bottom:7px;border-bottom:1px dashed var(--line)}
.cmpc ul{margin:0;padding-left:17px;font-size:13px;color:var(--sub);line-height:1.75}
.logic .root{display:inline-block;background:var(--blue);color:#fff;border-radius:8px;
 padding:8px 18px;font-weight:800;font-size:13.5px;margin-bottom:12px}
.branches{display:grid;grid-template-columns:repeat(auto-fit,minmax(148px,1fr));gap:11px}
.branch{background:#fff;border:1px solid var(--line);border-top:3px solid var(--blue-2);
 border-radius:0 0 9px 9px;padding:12px 13px;min-height:64px}
.branch .nd{font-size:13px;font-weight:800;color:var(--ink);margin-bottom:6px}
.branch ul{margin:0;padding-left:15px;font-size:12.5px;color:var(--sub);line-height:1.6}
/* 依赖链（竖向阶梯） */
.chline{display:flex;flex-direction:column;gap:0;position:relative}
.chline .chn{position:relative;display:flex;align-items:flex-start;gap:10px;
 padding:0 0 14px 0;font-size:13px;color:var(--ink);line-height:1.5}
.chline .chn:last-child{padding-bottom:0}
.chline .chn:before{content:"";position:absolute;left:11px;top:24px;bottom:0;width:2px;
 background:var(--line)}
.chline .chn:last-child:before{display:none}
.chline .cn{flex:none;width:23px;height:23px;border-radius:50%;background:var(--blue);color:#fff;
 font-size:11.5px;font-weight:800;display:flex;align-items:center;justify-content:center;
 position:relative;z-index:1;outline:3px solid var(--surface)}
.chline .chn:nth-child(n+2) .cn{background:var(--blue-2)}
.chline .chn:nth-child(n+4) .cn{background:#8FA6C4}
/* 数量刻度 */
.gauges{display:flex;flex-direction:column;gap:13px;justify-content:center;flex:1}
.gauge{display:grid;grid-template-columns:96px 1fr 36px;align-items:center;gap:11px;font-size:13px}
.gauge .gl{color:var(--sub);text-align:right;font-weight:600}
.gauge .gt{height:14px;border-radius:7px;background:var(--track);overflow:hidden;position:relative}
.gauge .gf{height:100%;border-radius:7px;background:var(--blue);
 position:relative}
.gauge .gf:after{content:"";position:absolute;right:0;top:0;bottom:0;width:3px;background:#fff;opacity:.55}
.gauge.hot .gf{background:var(--red)}
.gauge .gv{font-weight:800;color:var(--blue);font-variant-numeric:tabular-nums;font-size:14px}
.gauge.hot .gv{color:var(--red)}
/* ===== 折线图（纯 SVG） ===== */
.linesvg{width:100%;height:230px;overflow:visible}
.ln-grid{stroke:#E8ECF2;stroke-width:1}
.ln-ax{font-size:11.5px;fill:#8B94A1;font-family:-apple-system,"PingFang SC",sans-serif}
.ln-line{fill:none;stroke:var(--blue);stroke-width:2.4;stroke-linejoin:round;stroke-linecap:round}
.ln-line.c2{stroke:var(--blue-2)}
.ln-line.c3{stroke:var(--amber)}
.ln-line.c4{stroke:var(--red)}
.ln-dot{fill:#fff;stroke:var(--blue);stroke-width:2.2}
.ln-dot.c2{stroke:var(--blue-2)}.ln-dot.c3{stroke:var(--amber)}.ln-dot.c4{stroke:var(--red)}
.ln-lg{font-size:11.5px;fill:var(--blue);font-weight:700}
.ln-lg.c2{fill:var(--blue-2)}.ln-lg.c3{fill:var(--amber)}.ln-lg.c4{fill:var(--red)}
/* ===== 纵向柱状图 ===== */
.cols{display:flex;align-items:flex-end;gap:12px;height:230px;padding:8px 4px 0}
.col{flex:1 1 0;min-width:0;display:flex;flex-direction:column;align-items:center;
 justify-content:flex-end;height:100%;gap:6px}
.col-v{font-size:12.5px;font-weight:800;color:var(--ink);font-variant-numeric:tabular-nums}
.col-bar{width:100%;max-width:52px;background:var(--blue);
 border-radius:6px 6px 3px 3px;min-height:6px}
.col.hot .col-bar{background:var(--red)}
.col.hot .col-v{color:var(--red)}
.col-l{font-size:11.5px;color:var(--sub);text-align:center;line-height:1.4;
 max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
/* ===== 环形图 ===== */
.donut{display:flex;align-items:center;gap:20px;flex-wrap:wrap}
.dg-ring{position:relative;width:150px;height:150px;flex:none;border-radius:50%;
 display:flex;align-items:center;justify-content:center}
.dg-arcs{position:absolute;inset:0;width:100%;height:100%}
.dg-arcs circle{fill:none;stroke-width:17;transform:rotate(-90deg);transform-origin:50% 50%}
.dg-arcs circle.c1{stroke:var(--blue)}.dg-arcs circle.c2{stroke:var(--blue-2)}
.dg-arcs circle.c3{stroke:var(--amber)}.dg-arcs circle.c4{stroke:var(--red)}
.dg-arcs circle.c5{stroke:var(--green)}
.dg-hole{position:relative;z-index:2;text-align:center;line-height:1.15}
.dg-hole b{display:block;font-size:26px;font-weight:800;color:var(--ink)}
.dg-hole span{font-size:11px;color:var(--muted)}
.dg-legends{flex:1 1 180px;min-width:160px;display:flex;flex-direction:column;gap:9px}
.dg-lg{display:flex;align-items:center;gap:9px;font-size:13px;color:var(--sub)}
.dg-dot{width:9px;height:9px;border-radius:2px;flex:none;background:var(--blue)}
.dg-dot.c2{background:var(--blue-2)}.dg-dot.c3{background:var(--amber)}
.dg-dot.c4{background:var(--red)}.dg-dot.c5{background:var(--green)}
.dg-lb{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dg-vl{font-weight:800;color:var(--ink);font-variant-numeric:tabular-nums}
.dg-pc{font-size:11.5px;color:var(--muted);width:38px;text-align:right;
 font-variant-numeric:tabular-nums}
/* ===== 区域分布方格图 ===== */
.maptile{display:flex;flex-direction:column;gap:12px}
.mp-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:9px}
.mp-cell{position:relative;border-radius:10px;padding:13px 12px;min-height:66px;
 display:flex;flex-direction:column;justify-content:center;gap:3px;
 background:color-mix(in srgb,var(--blue) calc(var(--p) * 0.85),var(--surface));
 border:1px solid var(--line)}
.mp-cell:before{content:"";position:absolute;inset:0;border-radius:10px;
 background:var(--blue);opacity:calc(var(--p) / 100 * 0.16)}
.mp-v{position:relative;font-size:17px;font-weight:800;color:var(--ink);
 font-variant-numeric:tabular-nums;line-height:1.15}
.mp-n{position:relative;font-size:12px;color:var(--sub)}
.mp-legend{display:flex;align-items:center;gap:9px;font-size:11.5px;color:var(--muted)}
.mp-lg-l{white-space:nowrap}
.mp-lg-bar{flex:1;height:8px;border-radius:4px;
 background:var(--blue)}
.mp-lg-u{white-space:nowrap;font-weight:700;color:var(--sub)}
/* ===== 真地图（choropleth） ===== */
.maptile{display:grid;grid-template-columns:minmax(300px,440px) minmax(0,1fr);
 gap:22px;align-items:center}
.cnmapsvg{width:100%;height:auto;max-height:400px;display:block}
/* 字号按 viewBox 单位给（SVG 会等比缩放，太小会看不清） */
.cnmapsvg .mp-ln{font-size:30px;font-weight:700;fill:var(--ink);
 font-family:-apple-system,"PingFang SC",sans-serif;
 paint-order:stroke;stroke:var(--card);stroke-width:7px;stroke-linejoin:round}
.cnmapsvg .mp-lv{font-size:26px;font-weight:700;fill:var(--muted);
 font-family:-apple-system,"PingFang SC",sans-serif;
 paint-order:stroke;stroke:var(--card);stroke-width:6px;stroke-linejoin:round}
.mp-side{display:flex;flex-direction:column;gap:8px}
.mp-list{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:7px 18px}
.mp-side-t{font-size:12px;font-weight:800;color:var(--ink);letter-spacing:.4px;
 padding-bottom:6px;border-bottom:1px dashed var(--line)}
.mp-i{display:grid;grid-template-columns:62px 1fr auto;align-items:center;gap:9px;
 font-size:12.5px;color:var(--sub)}
.mp-in{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mp-ib{height:9px;border-radius:5px;background:var(--track);overflow:hidden}
.mp-ib i{display:block;height:100%;border-radius:5px;
 background:var(--blue)}
.mp-iv{font-weight:800;color:var(--ink);font-variant-numeric:tabular-nums;font-size:12.5px}
@media(max-width:760px){.maptile{grid-template-columns:1fr}}
/* ===== 桑基图 ===== */
.sankey{width:100%;height:320px;overflow:visible}
.sk-flow{fill:none;stroke:var(--blue);opacity:.26}
.sk-node{fill:var(--blue)}
.sk-nm{font-size:11.5px;fill:var(--sub);font-family:-apple-system,"PingFang SC",sans-serif}
/* ===== 双轴对比 ===== */
.dual{width:100%;height:280px;overflow:visible}
.du-grid{stroke:var(--line);stroke-width:1}
.du-ax{font-size:11.5px;fill:var(--muted);font-family:-apple-system,"PingFang SC",sans-serif}
.du-lb{font-size:11.5px;fill:var(--sub);font-weight:700}
.du-bar{fill:var(--blue);opacity:.85}
.du-line{fill:none;stroke:var(--pri-mid);stroke-width:2.4;stroke-linejoin:round}
.du-dot{fill:#fff;stroke:var(--pri-mid);stroke-width:2.2}
/* ===== 雷达图 ===== */
.radar{width:100%;max-width:400px;height:320px;margin:0 auto}
.rd-grid{fill:none;stroke:var(--line);stroke-width:1}
.rd-ax{font-size:11.5px;fill:var(--sub);font-family:-apple-system,"PingFang SC",sans-serif}
.rd-area{fill:var(--blue);opacity:.16}
.rd-line{fill:none;stroke:var(--blue);stroke-width:2.2;stroke-linejoin:round}
.rd-dot{fill:#fff;stroke:var(--blue);stroke-width:2}
.rd-area.c2{fill:var(--amber);opacity:.14}.rd-line.c2{stroke:var(--amber)}
.rd-dot.c2{stroke:var(--amber)}
.rd-area.c3{fill:var(--red);opacity:.12}.rd-line.c3{stroke:var(--red)}
.rd-dot.c3{stroke:var(--red)}
.rd-legends{display:flex;justify-content:center;gap:16px;margin-top:2px}
.rd-lg{display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--sub)}
.rd-lgd{width:10px;height:10px;border-radius:3px;background:var(--blue);display:inline-block}
.rd-lgd.c2{background:var(--amber)}.rd-lgd.c3{background:var(--red)}
/* ===== 手绘示意图（SVG） ===== */
.sketch{width:100%;height:280px}
.sk-edge{fill:none;stroke:#9AA6B4;stroke-width:1.6;stroke-linecap:round;opacity:.75}
.sk-box{fill:#fff;stroke:var(--blue);stroke-width:2;stroke-linejoin:round}
.sk-tx{font-size:12.5px;fill:var(--ink);font-weight:700;
 font-family:-apple-system,"PingFang SC",sans-serif}
.sk-cap{font-size:12.5px;color:var(--muted);text-align:center;margin-top:4px}
.mtx{display:grid;grid-template-columns:1fr 1fr;gap:9px}
.q{border-radius:10px;padding:13px 14px;border:1px solid var(--line);background:#fff;min-height:112px}
.q .qh{font-size:12.5px;font-weight:800;margin-bottom:8px;display:flex;align-items:center;gap:5px}
.q .qh em{font-style:normal;font-size:11.5px;padding:1px 6px;border-radius:20px;background:var(--chip);color:var(--muted)}
.q ul{margin:0;padding-left:15px;font-size:12.8px;color:var(--sub);line-height:1.7}
.q.q1{background:var(--danger-bg);border-color:var(--danger-line)}.q.q1 .qh{color:var(--danger)}
.q.q2{background:var(--info-bg);border-color:var(--info-line)}.q.q2 .qh{color:var(--info)}
.q.q3{background:var(--warn-bg);border-color:var(--warn-line)}.q.q3 .qh{color:var(--warn)}
.q.q4{background:var(--surface-2);border-color:var(--line)}.q.q4 .qh{color:var(--muted)}
.bars{display:flex;flex-direction:column;gap:12px;justify-content:center;flex:1}
.bar{display:grid;grid-template-columns:88px 1fr 62px;align-items:center;gap:10px;font-size:13px}
.bar .bl{color:var(--sub);text-align:right;font-weight:600}
.bar .bt{height:16px;border-radius:8px;background:var(--track);overflow:hidden}
.bar .bf{height:100%;border-radius:8px;background:var(--blue)}
.bar .bv{font-weight:800;color:var(--blue);font-variant-numeric:tabular-nums;font-size:13px}
/* 待办甘特图 */
/* ── 待办甘特图：时间轴 + 条上时间标签 ── *//* ── 待办甘特图：时间轴 + 条上时间标签 ── */
.gantt{display:flex;flex-direction:column;gap:2px;font-size:12.8px}
.gantt-axis{position:relative;height:20px;margin:0 92px 2px 34%;font-size:10.5px;
 color:var(--muted);font-variant-numeric:tabular-nums}
.gantt-axis .gax-t{position:absolute;transform:translateX(-50%);white-space:nowrap}
.gantt-axis .gax-l{position:absolute;left:0;font-weight:700;color:var(--sub)}
.gantt-axis .gax-r{position:absolute;right:0;font-weight:700;color:var(--sub)}
.gantt .grow{display:grid;grid-template-columns:34% 1fr 92px;align-items:center;gap:12px;
 padding:8px 0;border-bottom:1px dashed var(--line)}
.gantt .grow:last-child{border-bottom:none}
.gantt .gt{color:var(--ink);font-weight:600;line-height:1.4;font-size:13.2px}
.gantt .gown{color:var(--muted);font-size:11.5px;margin-left:6px;font-weight:400}
.gantt .gtrack{position:relative;height:22px;background:var(--track);border-radius:11px}
.gantt .gbar{position:absolute;top:0;height:22px;border-radius:11px;min-width:56px;
 display:flex;align-items:center;padding:0 9px;overflow:hidden}
.gantt .gbar.p-高{background:var(--pri-high)}
.gantt .gbar.p-中{background:var(--pri-mid)}
.gantt .gbar.p-低{background:var(--pri-low)}
.gantt .glabel{font-size:10.5px;color:var(--on-accent);font-weight:700;white-space:nowrap;
 overflow:hidden;text-overflow:ellipsis}
/* 浅色档条上用深字，保证可读 */
.gantt .gbar.p-低 .glabel{color:var(--pri-low-ink,#1A1A1A)}
.gantt .gdue{text-align:right;color:var(--ink);font-variant-numeric:tabular-nums;
 font-weight:700;font-size:12.5px}
.decs{display:flex;flex-direction:column;gap:7px}
.dec{display:flex;gap:10px;background:var(--ok-bg);border:1px solid var(--ok-line);
 border-radius:9px;padding:10px 14px;font-size:13.5px;color:var(--ink);line-height:1.5}
.dec .ck{color:var(--ok);font-weight:900;flex:none}
.dec .own{font-size:12px;color:var(--muted);white-space:nowrap;margin-left:auto;padding-left:10px}
table.td{width:100%;border-collapse:separate;border-spacing:0;font-size:13px}
table.td th{background:var(--surface-2);color:var(--sub);font-weight:700;font-size:12.5px;
 text-align:left;padding:9px 12px;border-bottom:1px solid var(--line)}
table.td th:first-child{border-radius:8px 0 0 8px}
table.td th:last-child{border-radius:0 8px 8px 0}
table.td td{padding:9px 12px;border-bottom:1px solid var(--line);color:var(--sub);vertical-align:top}
table.td tr:last-child td{border-bottom:none}
table.td td.task{color:var(--ink);font-weight:600}
.pill{display:inline-block;font-size:11px;font-weight:800;padding:2px 9px;border-radius:20px}
.p-高{background:var(--pri-high-bg);color:var(--pri-high);border:1px solid var(--pri-high-line)}
.p-中{background:var(--pri-mid-bg);color:var(--pri-mid);border:1px solid var(--pri-mid-line)}
.p-低{background:var(--pri-low-bg);color:var(--pri-low);border:1px solid var(--pri-low-line)}
.risks{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:9px}
.risk{background:var(--danger-bg);border:1px solid var(--danger-line);border-radius:9px;
 padding:10px 14px;font-size:13px;color:#7A2A34;line-height:1.5}
details.tr{margin-top:2px}
details.tr summary{cursor:pointer;color:var(--blue);font-weight:700;font-size:13.5px;padding:4px 0}
.tseg{display:flex;gap:10px;padding:5px 0;border-bottom:1px dashed var(--line);font-size:13px;color:var(--sub)}
.tseg .ts{color:var(--muted);white-space:nowrap;font-variant-numeric:tabular-nums;flex:none}
.tseg .spk{color:var(--blue);white-space:nowrap;font-weight:700;flex:none}
footer.ft{text-align:center;color:var(--muted);font-size:11.5px;margin-top:22px;line-height:1.8}
.tb{position:fixed;right:18px;bottom:18px;display:flex;flex-direction:column-reverse;gap:6px;
 z-index:60;background:#fff;border:1px solid var(--line);border-radius:22px;
 padding:5px;transition:.2s;max-width:44px}
.tb #tbToggle{width:34px;height:34px;padding:0;border-radius:50%;font-size:15px;line-height:1;
 display:flex;align-items:center;justify-content:center;color:var(--sub)}
.tb .tbbtns{display:flex;flex-direction:column;gap:4px;opacity:0;pointer-events:none;
 max-height:0;transition:.2s;overflow:hidden}
.tb:hover,.tb.open{max-width:190px}
.tb:hover .tbbtns,.tb.open .tbbtns{opacity:1;pointer-events:auto;max-height:220px}
.tb button{border:none;background:transparent;color:var(--sub);font-size:12.5px;font-weight:700;
 border-radius:16px;padding:7px 12px;cursor:pointer;white-space:nowrap;text-align:left;
 display:flex;align-items:center;gap:7px;max-width:180px;overflow:hidden}
.tb button .ci{flex:none}
.tb button span{overflow:hidden;text-overflow:ellipsis}
.tb button:hover{background:var(--blue-soft);color:var(--blue)}
.tb button.on{background:var(--blue);color:#fff}
.tb .sep{display:none}
/* ===== 议题分区（PART）与开篇标签 / 结尾综述 ===== */
/* 开篇标签行 */
.mtags{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:12px}
.mtags span{background:var(--card);border:1px solid var(--line);border-radius:20px;
 padding:5px 14px;font-size:12.5px;color:var(--sub);line-height:1.5}
.mtags span b{color:var(--ink);font-weight:800;margin-right:6px}
/* 议题分区 */
.pblk{padding:18px 22px 20px}
.phd{display:flex;align-items:baseline;gap:12px;margin-bottom:14px;padding-bottom:12px;
 border-bottom:2px solid var(--line);flex-wrap:wrap}
.phd .pno{flex:none;font-size:11.5px;font-weight:800;letter-spacing:2px;color:var(--blue);
 background:var(--blue-soft);border:1px solid var(--blue-line);border-radius:7px;
 padding:3px 11px;white-space:nowrap}
.phd .pno.rv{color:var(--info);background:var(--info-bg);border-color:var(--info-line)}
.phd .pname{font-size:17px;font-weight:800;color:var(--ink);line-height:1.45;letter-spacing:.2px}
.pnote{font-size:13px;color:var(--muted);line-height:1.65;margin:-4px 0 12px}
.pbody{display:flex;flex-direction:column;gap:16px}
.psec h3.pst{margin:0 0 10px;font-size:13.5px;font-weight:800;color:var(--ink);
 display:flex;align-items:center;gap:8px;line-height:1.5}
.psec h3.pst:before{content:"";width:3px;height:14px;background:var(--blue);
 border-radius:2px;flex:none}
.psec h3.pst .pcnt{margin-left:auto;font-style:normal;font-size:11px;font-weight:700;
 color:var(--muted);background:var(--chip);border-radius:20px;padding:1px 8px}
/* 判断句（提示 / 立场 / 决定 / 方案 / 风险） */
.stance{display:flex;gap:10px;align-items:flex-start;background:var(--info-bg);
 border:1px solid var(--info-line);border-radius:10px;padding:11px 15px;font-size:13.5px;
 color:var(--ink);line-height:1.65}
.stance .sk{flex:none;font-size:11.5px;font-weight:800;color:var(--info);background:#fff;
 border:1px solid var(--info-line);border-radius:6px;padding:1px 8px;height:fit-content;
 margin-top:1px;white-space:nowrap}
.stance .stx{flex:1;min-width:0}
.stance.warn{background:var(--warn-bg);border-color:var(--warn-line)}
.stance.warn .sk{color:var(--warn);border-color:var(--warn-line)}
.stance.danger{background:var(--danger-bg);border-color:var(--danger-line)}
.stance.danger .sk{color:var(--danger);border-color:var(--danger-line)}
/* 结尾综述 */
.revblk{border-left:4px solid var(--blue)}
/* ===== 动态内容块（新版纪要底层） ===== */
/* 段落块 */
.btext p{margin:0;font-size:14px;color:var(--ink);line-height:1.75}
.btext p+p{margin-top:7px}
/* 要点上的标签（责任人 / 部门） */
.kp-tag{display:inline-block;margin-left:8px;font-size:11px;font-weight:700;color:var(--blue);
 background:var(--blue-soft);border:1px solid var(--blue-line);border-radius:20px;
 padding:0 8px;vertical-align:1px;white-space:nowrap}
/* 问答交锋 */
.qas{display:flex;flex-direction:column;gap:10px}
.qa{border:1px solid var(--line);border-radius:11px;padding:11px 14px;background:var(--surface)}
.qa-q,.qa-a{display:flex;gap:9px;font-size:13.5px;line-height:1.6}
.qa-q{color:var(--ink);font-weight:600}
.qa-a{color:var(--sub);margin-top:6px;padding-top:6px;border-top:1px dashed var(--line)}
.qa .who{flex:none;font-size:11px;font-weight:800;color:var(--blue);background:var(--blue-soft);
 border:1px solid var(--blue-line);border-radius:20px;padding:1px 9px;height:fit-content;
 white-space:nowrap;align-self:flex-start}
/* 关键原话（杂志感） */
.quotes{display:flex;flex-direction:column;gap:12px}
.quote{margin:0;border-left:3px solid var(--blue);background:var(--blue-soft);
 border-radius:0 10px 10px 0;padding:12px 18px}
.quote p{margin:0;font-size:14.5px;color:var(--ink);line-height:1.72;font-weight:500}
.quote cite{display:block;margin-top:7px;font-style:normal;font-size:12px;color:var(--muted);
 font-weight:700}
/* 参会人与立场 */
.people{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:9px}
.person{border:1px solid var(--line);border-radius:11px;padding:11px 14px;background:var(--surface)}
.person .pn{font-size:13.5px;font-weight:800;color:var(--ink);display:flex;align-items:center;gap:7px}
.person .pr{font-size:11.5px;color:var(--muted);margin-top:2px}
.person .ps{margin-top:7px;font-size:11px;font-weight:800;border-radius:20px;padding:1px 9px;
 display:inline-block}
.ps-支持{background:var(--ok-bg);color:var(--ok);border:1px solid var(--ok-line)}
.ps-反对{background:var(--danger-bg);color:var(--danger);border:1px solid var(--danger-line)}
.ps-待定{background:var(--warn-bg);color:var(--warn);border:1px solid var(--warn-line)}
.ps-未表态,.ps-中立{background:var(--chip);color:var(--muted);border:1px solid var(--line)}
/* 议题与结论 */
.agenda{display:flex;flex-direction:column;gap:8px}
.ag{display:grid;grid-template-columns:auto 1fr auto;gap:12px;align-items:baseline;
 border:1px solid var(--line);border-radius:10px;padding:10px 14px;background:var(--surface)}
.ag .an{font-size:11px;font-weight:800;color:var(--blue);background:var(--blue-soft);
 border-radius:6px;padding:1px 7px}
.ag .at{font-size:13.5px;font-weight:700;color:var(--ink);line-height:1.5}
.ag .ar{font-size:13px;color:var(--sub);line-height:1.55;margin-top:3px}
.ag .ao{font-size:11.5px;color:var(--muted);white-space:nowrap}
/* 强调框 */
.callout{background:var(--blue-soft);border:1px solid var(--blue-line);border-radius:12px;
 padding:13px 18px;font-size:14px;color:var(--ink);line-height:1.7}
.callout.warn{background:var(--warn-bg);border-color:var(--warn-line)}
.callout.danger{background:var(--danger-bg);border-color:var(--danger-line)}
/* 风险卡的等级标签 */
.risk .lv{display:inline-block;margin-left:8px;font-size:11.5px;font-weight:800;
 border-radius:20px;padding:0 8px;vertical-align:1px}
.risk.lv-高{background:var(--danger-bg);color:var(--danger);border:1px solid var(--danger-line)}
.risk.lv-中{background:var(--warn-bg);color:var(--warn);border:1px solid var(--warn-line)}
.risk.lv-低{background:var(--chip);color:var(--muted);border:1px solid var(--line)}
/* 单独的图（不并排） */
.charts.solo{grid-template-columns:1fr}
/* 版式微扰：留白密度 */
body.vd-compact section.blk{padding:13px 16px;margin-bottom:9px}
body.vd-compact .chart{min-height:205px}
body.vd-roomy section.blk{padding:20px 24px;margin-bottom:15px}
body.vd-roomy .chart{min-height:270px}

@media print{
 .tb{display:none!important}
 body{background:#fff;padding:0;font-size:12.5px}
 .wrap{max-width:none}
 section.blk,.chart,.hd,.metric,.lede{break-inside:avoid;page-break-inside:avoid;box-shadow:none}
 *{-webkit-print-color-adjust:exact;print-color-adjust:exact}
}
"""

JS = r"""
<script>
/* ★ ★ ★ 2026-12-09 初版 / 2026-12-10 重写：★ ★ ★ 内容栏精确对齐 ★ ★ ★
   —— 根因：各风格里 .hd / .lede / .mtags / section.blk 的横向 padding 各不相同，
   ——      同一个 wrap 内出现 3~4 种内容左边界（★ 例：103 / 128 / 136）★★ ★
   ——      ★ ★ ★ 用户看到的就是「第一二行核心结论宽度明显比之后的宽」★★ ★ ★
   ——
   —— ★ ★ ★ 2026-12-10 修 bug：★★ ★ ★
   ——   ① 「开篇块（核心结论 cmp-tldr / 关键指标 cmp-kpi）」**根本没被对齐** ★ ★ ★
   ——      → 它们的内容左边界和 section.blk 差 21px ⇒ 用户说的「第一二行」★★ ★ ★
   ——   ② 初版把 padding 写到**元素自身**（.mtags 是 flex 容器），
   ——      导致 span 跟着整体位移，★ 反而更乱 ★ ★ ★
   ——   ③ 初版只处理了 padding，★ 没管 **边框宽度**（border-left 4px 的导语）★ ★ ★
   ——
   —— ★ ★ ★ 新做法：★★ ★ ★
   ——   统一算出一个「基准内容左/右边界」，★ ★ ★
   ——   ★ ★ ★ 然后给**每一个顶层内容行**统一「左内边距 / 右内边距」★★ ★ ★
   ——   —— 有边框的行：★ 补足 padding 到 (基准 - 左边框宽) ★ ★ ★
   ——   —— 无边框的行：★ 直接给基准偏移 ★ ★ ★
   ——   ⇒ ★ ★ ★ 无论哪种版式，★ 每一行的文字左边界/右边界完全一致 ★ ★ ★
 */
(function alignDocGutter(){
  function px(v){ return parseFloat(v || 0) || 0; }

  /* ★ ★ ★ 找一个「参考行」：★ ★ ★
     —— ① 标准版式：★ section.blk 的内容框 ★ ★ ★
     —— ② 企业版式（render_enterprise.py）：★ .card 的内容框 ★ ★ ★
     —— ③ 汇报分页版式：★ .page-bd / .rp-blk 的内容框 ★ ★ ★
     —— ★ ★ ★ 三套模板各自有自己的盒子结构，★ ★ ★
     ——   但**对齐的口径完全一样**：★ 内容框左右边界一致 ★ ★ ★ */
  function refEdge(){
    var blk = document.querySelector("section.blk");
    if(blk){
      var probe = blk.querySelector(".pnote, .pbody, h3, .kps, .dec, .metric, .chart, p");
      var cs = getComputedStyle(blk);
      var brdL = px(cs.borderLeftWidth), brdR = px(cs.borderRightWidth);
      var r = blk.getBoundingClientRect();
      var left, right;
      if(probe){
        var pr = probe.getBoundingClientRect();
        left = pr.left; right = pr.right;
      } else {
        left = r.left + brdL + px(cs.paddingLeft);
        right = r.right - brdR - px(cs.paddingRight);
      }
      return {left:left, right:right};
    }
    /* ★ 汇报分页版式：★ .page 是主盒子（★ 一页一张卡 ★）★★ ★ ★
       —— ★ 基准取 .page 的**内容框**（★ 卡片内边距之内 ★）★★ ★ ★ */
    var pg = document.querySelector(".page");
    if(pg){
      var pcs = getComputedStyle(pg);
      var pgr = pg.getBoundingClientRect();
      return {left: pgr.left + px(pcs.borderLeftWidth) + px(pcs.paddingLeft),
              right: pgr.right - px(pcs.borderRightWidth) - px(pcs.paddingRight)};
    }
    /* ★ 企业版式：★ .card 是主盒子 ★ ★ ★ */
    var card = document.querySelector(".card");
    if(card){
      var ccs = getComputedStyle(card);
      var cr = card.getBoundingClientRect();
      return {left: cr.left + px(ccs.borderLeftWidth) + px(ccs.paddingLeft),
              right: cr.right - px(ccs.borderRightWidth) - px(ccs.paddingRight)};
    }
    return null;
  }

  /* ★ ★ ★ 把一个元素的内容区拉到 [left, right] ★ ★ ★ */
  function alignBox(el, left, right){
    if(!el) return;
    var cs = getComputedStyle(el);
    var brdL = px(cs.borderLeftWidth), brdR = px(cs.borderRightWidth);
    var padL = px(cs.paddingLeft), padR = px(cs.paddingRight);
    /* ★ ★ ★ 幂等：★ 用 data 记住「原始 padding」，★ ★ ★
       —— 否则 resize 反复触发时，★ padding 会被一次次累加 ★ ★ ★ */
    var baseL = el.getAttribute("data-base-pad-left");
    var baseR = el.getAttribute("data-base-pad-right");
    if(baseL === null){ baseL = padL; el.setAttribute("data-base-pad-left", baseL); }
    if(baseR === null){ baseR = padR; el.setAttribute("data-base-pad-right", baseR); }
    var rect = el.getBoundingClientRect();
    /* ★ 左右都按「同一套盒模型」算：★ 内容左边界 = 外框左 + 边框 + 内边距 ★ */
    var wantPadL = left - rect.left - brdL;
    var wantPadR = rect.right - brdR - right;
    if(Math.abs(wantPadL - padL) > 0.5){
      el.style.paddingLeft = Math.max(0, wantPadL) + "px";
    }
    if(Math.abs(wantPadR - padR) > 0.5){
      el.style.paddingRight = Math.max(0, wantPadR) + "px";
    }
  }

  function run(){
    var wrap = document.querySelector(".wrap");
    if(!wrap) return;
    var ref = refEdge();
    if(!ref) return;

    /* ★ ★ ★ 顶层内容行清单：★ ★ ★
       —— ★ 「第一二行」= 核心结论 cmp-tldr + 关键指标 cmp-kpi ★ ★ ★
       —— ★ 全部纳入，★ 一个都不漏 ★ ★ ★
       —— ★ 三套模板的盒子结构不同，★ ★ ★ 所以清单里把三套都列上，★ ★ ★
       ——   ★ 不存在的选择器 querySelectorAll 返回空集，★ 不影响 ★ ★ ★
       —— ★ 注意：★ **基准盒子本身不能进清单** ★ ★ ★
       ——   （section.blk / .card / .page 都是基准，★ 再去调它们会自锁 ★）★★ ★ ★ */
    var sels = [
      "header.hd", ".lede", ".mtags",
      ".cmp-tldr", ".cmp-kpi",
      /* ★ 企业版式（render_enterprise.py）★ ★ ★ */
      "header.hero", ".part", ".kpis",
      /* ★ 汇报分页版式（render.py 的 report 路径）★ ★ ★ */
      ".page-hd", ".page-bd", ".rp-blk"
    ];
    /* ★ ★ ★ 章节块：★ 只有「不是基准」时才调 ★ ★ ★
       —— ★ section.blk 是标准版式的基准，★ 不动它 ★ ★ ★ */
    if(!document.querySelector(".page") && !document.querySelector(".card")){
      sels.push("section.blk");
    }
    var seen = [];
    for(var i=0;i<sels.length;i++){
      var els = document.querySelectorAll(sels[i]);
      for(var j=0;j<els.length;j++) seen.push(els[j]);
    }
    for(var k=0;k<seen.length;k++){
      alignBox(seen[k], ref.left, ref.right);
    }

    /* ★ ★ ★ 指标卡网格：★ 卡片本身是「一格一格」的，★ ★ ★
       —— 视觉要求：★ 每张卡里的**文字**要和章节正文左对齐（= ref.left）★★ ★ ★
       —— 做法：★ 先算出「卡片外框应该往左挪多少」，★ ★ ★
       ——       ★ 挪完再把卡片内边距补到 (卡片文字 - 卡片外框) = ref.left ★ ★ ★
       —— ★ 注意：★ 卡片内边距**不能压到 0**，★ ★ ★
       ——   ★ 否则卡片文字会贴到卡片边框上（实测踩过这个坑）★ ★ ★ */
    var grids = document.querySelectorAll(".cmp-kpi, .metrics, .kpis");
    for(var g=0; g<grids.length; g++){
      var grid = grids[g];
      var card = grid.querySelector(".kpi-c, .metric, .kpi");
      if(!card) continue;
      var gcs = getComputedStyle(grid);
      var gridContentLeft = grid.getBoundingClientRect().left
                          + px(gcs.borderLeftWidth) + px(gcs.paddingLeft);
      var ccs = getComputedStyle(card);
      var cbrdL = px(ccs.borderLeftWidth);
      /* ★ 卡片外框左边界要落在 ref.left 左边 ★ ★ ★
         —— 即：卡片外框左 = ref.left - 卡片内边距 - 卡片左边框 ★ ★ ★
         —— 取一个不小于 0 的舒适内边距（★ 20px ★）★ */
      var padL = 20;
      var wantCardOuterLeft = ref.left - padL - cbrdL;
      var delta = wantCardOuterLeft - gridContentLeft;
      if(Math.abs(delta) > 0.5){
        /* ★ ★ ★ 幂等：★ 用 data 记住「原始 margin」，★ ★ ★
           ★ 避免 resize 反复触发时 margin 被一次次累加 ★ ★ ★ */
        var baseM = grid.getAttribute("data-base-margin-left");
        if(baseM === null){
          baseM = px(gcs.marginLeft);
          grid.setAttribute("data-base-margin-left", baseM);
        }
        grid.style.marginLeft = (parseFloat(baseM) + delta) + "px";
      }
      /* ★ 再把卡片的内边距钉死，★ ★ ★ 保证卡片文字正好在 ref.left ★ ★ ★ */
      card.style.paddingLeft = padL + "px";
      var cr2 = card.getBoundingClientRect();
      var wantPadR = cr2.right - px(ccs.borderRightWidth) - ref.right;
      if(wantPadR < 20){ wantPadR = 20; }
      card.style.paddingRight = wantPadR + "px";
    }
  }
  if (document.readyState === "loading"){
    document.addEventListener("DOMContentLoaded", run);
  } else {
    run();
  }
  window.addEventListener("resize", function(){
    clearTimeout(window.__dgT);
    window.__dgT = setTimeout(run, 120);
  });
})();
</script>
"""


# ---------------------------------------------------------------------------
# 区块渲染器（blocks → HTML）
# ---------------------------------------------------------------------------
# ★ 「块」的通用渲染器：块流路径（report 分页 / 旧块兜底）用。
#   风格骨架路径（compose_document）走 _sk_component —— 每种风格一套结构。
def _it_str(it):
    return blocks_mod._item_text(it)


def _blk_metrics(b, T):
    items = [m for m in (b.get("items") or []) if isinstance(m, dict)]
    if not items:
        return None
    cards = []
    for m in items[:8]:
        unit = ("<small>%s</small>" % _esc(m.get("unit"))) if m.get("unit") else ""
        note = ('<div class="n">%s</div>' % _esc(m.get("note"))) if m.get("note") else ""
        cards.append('<div class="metric"><div class="v">%s%s</div>'
                     '<div class="l">%s</div>%s</div>'
                     % (_esc(m.get("value", "")), unit, _esc(m.get("label", "")), note))
    return ("<div class=\"metrics\">%s</div>" % "".join(cards), "%d 项" % len(items))


def _blk_points(b, T):
    out = []
    for it in (b.get("items") or []):
        s = _it_str(it)
        if not s:
            continue
        tag = ""
        if isinstance(it, dict):
            tg = str(it.get("tag") or it.get("owner") or it.get("role") or "").strip()
            if tg:
                tag = '<span class="kp-tag">%s</span>' % _esc(tg)
        out.append('<div class="kp editable">%s%s</div>' % (T(s), tag))
    if not out:
        return None
    return ("<div class=\"kps\">%s</div>" % "".join(out), "%d 条" % len(out))


def _blk_groups(b, T):
    mods = []
    for g in (b.get("items") or []):
        if not isinstance(g, dict):
            s = _it_str(g)
            if s:
                mods.append('<div class="mod"><h3><span class="mic">◈</span>要点</h3>'
                            '<ul class="mdet"><li><span class="mit">%s</span>'
                            '<span class="mdot"></span></li></ul></div>' % T(s))
            continue
        name = str(g.get("name") or "").strip()
        its = [str(x).strip() for x in (g.get("items") or []) if str(x).strip()]
        if not name and not its:
            continue
        lis = "".join('<li><span class="mit">%s</span><span class="mdot"></span></li>'
                      % T(x) for x in its)
        mods.append('<div class="mod"><h3><span class="mic">◈</span>%s<em>%d</em></h3>'
                    '<ul class="mdet">%s</ul></div>' % (_esc(name), len(its), lis))
    if not mods:
        return None
    return ("<div class=\"mods\">%s</div>" % "".join(mods), "%d 组" % len(mods))


def _blk_text(b, T):
    body = b.get("body")
    paras = []
    if isinstance(body, str):
        paras = [x.strip() for x in body.split("\n") if x.strip()]
    elif isinstance(body, list):
        paras = [str(x).strip() for x in body if str(x).strip()]
    elif body:
        paras = [str(body).strip()]
    if not paras:
        its = [str(x).strip() for x in (b.get("items") or []) if str(x).strip()]
        paras = its
    if not paras:
        return None
    ps = "".join('<p class="editable">%s</p>' % T(x) for x in paras)
    return ("<div class=\"btext\">%s</div>" % ps, "%d 段" % len(paras))


def _blk_qa(b, T):
    items = [x for x in (b.get("items") or []) if isinstance(x, dict)]
    if not items:
        return None
    rows = []
    for x in items:
        q = str(x.get("q") or x.get("question") or "").strip()
        a = str(x.get("a") or x.get("answer") or "").strip()
        if not (q or a):
            continue
        who = str(x.get("asker") or x.get("q_by") or "").strip()
        who2 = str(x.get("answerer") or x.get("a_by") or "").strip()
        qh = ('<span class="who">%s</span>' % _esc(who)) if who else ""
        ah = ('<span class="who">%s</span>' % _esc(who2)) if who2 else ""
        rows.append('<div class="qa"><div class="qa-q">%s<span>%s</span></div>%s</div>'
                    % (qh, T(q), ('<div class="qa-a">%s<span>%s</span></div>' % (ah, T(a)))
                       if a else ""))
    if not rows:
        return None
    return ("<div class=\"qas\">%s</div>" % "".join(rows), "%d 组" % len(rows))


def _blk_quotes(b, T):
    items = []
    for x in (b.get("items") or []):
        if isinstance(x, dict):
            s = str(x.get("text") or x.get("quote") or "").strip()
            sp = str(x.get("speaker") or x.get("who") or "").strip()
            rl = str(x.get("role") or x.get("title") or "").strip()
            if s:
                items.append((s, sp, rl))
        else:
            s = _it_str(x)
            if s:
                items.append((s, "", ""))
    if not items:
        return None
    rows = []
    for s, sp, rl in items:
        cite = " · ".join([x for x in (sp, rl) if x])
        rows.append('<blockquote class="quote"><p class="editable">%s</p>%s</blockquote>'
                    % (T(s), ('<cite>%s</cite>' % _esc(cite)) if cite else ""))
    return ("<div class=\"quotes\">%s</div>" % "".join(rows), "%d 条" % len(items))


def _blk_compare(b, T):
    l = b.get("left") or {}
    r = b.get("right") or {}
    lp = [str(x).strip() for x in (l.get("points") or []) if str(x).strip()]
    rp = [str(x).strip() for x in (r.get("points") or []) if str(x).strip()]
    if not (lp or rp):
        return None
    def side(cls, d, pts):
        lis = "".join("<li>%s</li>" % T(x) for x in pts)
        return ('<div class="cmpc %s"><h4>%s</h4><ul>%s</ul></div>'
                % (cls, _esc(d.get("name") or ""), lis))
    html = ('<div class="cmp">%s%s</div>'
            % (side("l", l, lp), side("r", r, rp)))
    return (html, "%d / %d" % (len(lp), len(rp)))


def _blk_decision(b, T):
    rows = []
    for x in (b.get("items") or []):
        if isinstance(x, dict):
            c = str(x.get("content") or x.get("text") or "").strip()
            own = str(x.get("owner") or "").strip()
            cond = str(x.get("condition") or x.get("note") or "").strip()
            if not c:
                continue
            extra = ""
            if cond:
                extra = ('<span class="own">%s</span>' % _esc(cond)) if not own \
                    else ('<span class="own">%s · %s</span>' % (_esc(own), _esc(cond)))
            elif own:
                extra = '<span class="own">%s</span>' % _esc(own)
            rows.append('<div class="dec"><span class="ck">%s</span>'
                        '<span class="editable">%s</span>%s</div>'
                        % (_icon("check", 13), T(c), extra))
        else:
            c = _it_str(x)
            if c:
                rows.append('<div class="dec"><span class="ck">%s</span>'
                            '<span class="editable">%s</span></div>'
                            % (_icon("check", 13), T(c)))
    if not rows:
        return None
    return ("<div class=\"decs\">%s</div>" % "".join(rows), "%d 项" % len(rows))


def _blk_todo(b, T):
    items = []
    for x in (b.get("items") or []):
        if isinstance(x, dict):
            tk = str(x.get("task") or x.get("text") or "").strip()
            if tk:
                items.append({"task": tk,
                              "owner": str(x.get("owner") or "").strip(),
                              "deadline": str(x.get("deadline") or x.get("due") or "").strip(),
                              "priority": str(x.get("priority") or "中").strip()})
        else:
            tk = _it_str(x)
            if tk:
                items.append({"task": tk, "owner": "", "deadline": "", "priority": "中"})
    if not items:
        return None
    rows = []
    for t in items:
        pr = t.get("priority") or "中"
        if pr not in ("高", "中", "低"):
            pr = "中"
        rows.append('<tr><td class="task">%s</td><td>%s</td>'
                    '<td><span class="p-%s">%s</span></td><td>%s</td></tr>'
                    % (T(t["task"]), _esc(t.get("owner") or "—"), pr, pr,
                       _esc(t.get("deadline") or "待定")))
    return ('<table class="td"><thead><tr><th>事项</th><th>责任人</th>'
            '<th>优先级</th><th>截止</th></tr></thead><tbody>%s</tbody></table>'
            % "".join(rows), "%d 项" % len(items))


def _blk_gantt(b, T):
    items = []
    for x in (b.get("items") or []):
        if isinstance(x, dict):
            tk = str(x.get("task") or x.get("text") or "").strip()
            if tk:
                items.append({"task": tk,
                              "owner": str(x.get("owner") or "").strip(),
                              "deadline": str(x.get("deadline") or x.get("due") or "").strip(),
                              "priority": str(x.get("priority") or "中").strip()})
        else:
            tk = _it_str(x)
            if tk:
                items.append({"task": tk, "owner": "", "deadline": "", "priority": "中"})
    if not items:
        return None
    html = render_todos_gantt(items)
    if not html:
        return None
    return (html, "%d 项" % len(items))


def _blk_risk(b, T):
    rows = []
    for x in (b.get("items") or []):
        if isinstance(x, dict):
            s = str(x.get("text") or x.get("risk") or "").strip()
            lv = str(x.get("level") or "").strip()
            own = str(x.get("owner") or "").strip()
            if not s:
                continue
            if lv not in ("高", "中", "低"):
                lv = ""
            own_h = ('<span class="own" style="margin-left:auto">%s</span>' % _esc(own)) \
                if own else ""
            lv_h = ('<span class="lv lv-%s">%s</span>' % (_esc(lv), _esc(lv))) if lv else ""
            rows.append('<div class="risk%s editable">⚠ %s%s%s</div>'
                        % ((" lv-" + _esc(lv)) if lv else "", T(s), lv_h, own_h))
        else:
            s = _it_str(x)
            if s:
                rows.append('<div class="risk editable">⚠ %s</div>' % T(s))
    if not rows:
        return None
    return ("<div class=\"risks\">%s</div>" % "".join(rows), "%d 条" % len(rows))


def _blk_timeline(b, T):
    items = []
    for x in (b.get("items") or []):
        if isinstance(x, dict):
            dt = str(x.get("date") or x.get("time") or "").strip()
            lb = str(x.get("label") or x.get("milestone") or x.get("text") or "").strip()
            nt = str(x.get("note") or "").strip()
            if dt or lb:
                items.append((dt, lb, nt))
        else:
            s = _it_str(x)
            if s:
                items.append(("", s, ""))
    if not items:
        return None
    rows = []
    for dt, lb, nt in items:
        m = T(lb) + (('<span style="color:var(--muted)"> · %s</span>' % _esc(nt))
                     if nt else "")
        rows.append('<div class="ti"><div class="d">%s</div><div class="m">%s</div></div>'
                    % (_esc(dt), m))
    return ("<div class=\"tl\">%s</div>" % "".join(rows), "%d 项" % len(items))


def _blk_people(b, T):
    items = []
    for x in (b.get("items") or []):
        if isinstance(x, dict):
            nm = str(x.get("name") or x.get("person") or "").strip()
            rl = str(x.get("role") or x.get("title") or x.get("dept") or "").strip()
            st = str(x.get("stance") or x.get("attitude") or x.get("view") or "").strip()
            if nm:
                items.append((nm, rl, st))
        else:
            nm = _it_str(x)
            if nm:
                items.append((nm, "", ""))
    if not items:
        return None
    rows = []
    for nm, rl, st in items:
        if st not in ("支持", "反对", "待定", "未表态", "中立"):
            st = ""
        sth = ('<span class="ps ps-%s">%s</span>' % (_esc(st), _esc(st))) if st else ""
        rows.append('<div class="person"><div class="pn">%s</div>%s%s</div>'
                    % (_esc(nm),
                       ('<div class="pr">%s</div>' % _esc(rl)) if rl else "", sth))
    return ("<div class=\"people\">%s</div>" % "".join(rows), "%d 人" % len(items))


def _blk_table(b, T):
    heads = [str(h).strip() for h in (b.get("headers") or []) if str(h).strip()]
    rows = b.get("rows") or []
    if not rows:
        return None
    if not heads and rows and isinstance(rows[0], (list, tuple)):
        heads = ["列%d" % (i + 1) for i in range(len(rows[0]))]
    trs = []
    for r in rows:
        if isinstance(r, dict):
            cells = [str(r.get(h, "")).strip() for h in heads]
        elif isinstance(r, (list, tuple)):
            cells = [str(c).strip() for c in r]
        else:
            cells = [str(r).strip()]
        tds = "".join("<td>%s</td>" % _esc(c) for c in cells)
        trs.append("<tr>%s</tr>" % tds)
    ths = "".join("<th>%s</th>" % _esc(h) for h in heads)
    return ('<table class="td"><thead><tr>%s</tr></thead><tbody>%s</tbody></table>'
            % (ths, "".join(trs)), "%d 行" % len(rows))


def _blk_steps(b, T):
    steps = []
    for x in (b.get("items") or []):
        s = _it_str(x)
        if s:
            steps.append(s)
    if not steps:
        return None
    rows = "".join('<div class="chn"><span class="cn">%d</span><span>%s</span></div>'
                   % (i + 1, T(s)) for i, s in enumerate(steps))
    return ("<div class=\"chline\">%s</div>" % rows, "%d 步" % len(steps))


def _blk_agenda(b, T):
    items = []
    for x in (b.get("items") or []):
        if isinstance(x, dict):
            tp = str(x.get("topic") or x.get("title") or x.get("name") or "").strip()
            rs = str(x.get("result") or x.get("conclusion") or x.get("outcome") or "").strip()
            ow = str(x.get("owner") or "").strip()
            if tp or rs:
                items.append((tp, rs, ow))
        else:
            s = _it_str(x)
            if s:
                items.append((s, "", ""))
    if not items:
        return None
    rows = []
    for i, (tp, rs, ow) in enumerate(items, 1):
        rows.append('<div class="ag"><span class="an">%02d</span><div><div class="at">%s</div>'
                    '%s</div><span class="ao">%s</span></div>'
                    % (i, T(tp), ('<div class="ar">%s</div>' % T(rs)) if rs else "",
                       _esc(ow) if ow else ""))
    return ("<div class=\"agenda\">%s</div>" % "".join(rows), "%d 项" % len(items))


def _blk_callout(b, T):
    s = str(b.get("text") or b.get("body") or "").strip()
    if not s:
        its = [_it_str(x) for x in (b.get("items") or [])]
        s = " ".join(x for x in its if x).strip()
    if not s:
        return None
    tone = str(b.get("tone") or "").strip()
    cls = "callout"
    if tone in ("warn", "warning"):
        cls += " warn"
    elif tone in ("danger", "risk"):
        cls += " danger"
    return ('<div class="%s editable">%s</div>' % (cls, T(s)), "")


def _blk_chart(b, T):
    dg = blocks_mod.chart_payload(b)
    boxes = render_charts([dg])
    if not boxes:
        return None
    return ('<div class="charts solo">%s</div>' % "".join(boxes), "图表")


def _blk_stance(b, T):
    """判断/立场句（提示 / 立场 / 决定 / 方案 / 风险 …），带类别前缀。"""
    s = str(b.get("text") or b.get("body") or b.get("content") or "").strip()
    if not s:
        its = [_it_str(x) for x in (b.get("items") or [])]
        s = " ".join(x for x in its if x).strip()
    if not s:
        return None
    kind = str(b.get("kind") or b.get("label") or b.get("tag") or "").strip()
    cls = "stance"
    if kind in ("风险", "警示", "警告"):
        cls += " danger"
    elif kind in ("提示", "提醒", "注意"):
        cls += " warn"
    head = ('<span class="sk">%s</span>' % _esc(kind)) if kind else ""
    return ('<div class="%s">%s<span class="stx">%s</span></div>' % (cls, head, T(s)), kind)


_BLOCK_RENDERERS = {
    "metrics": _blk_metrics,
    "points": _blk_points,
    "groups": _blk_groups,
    "text": _blk_text,
    "qa": _blk_qa,
    "quotes": _blk_quotes,
    "compare": _blk_compare,
    "decision": _blk_decision,
    "todo": _blk_todo,
    "gantt": _blk_gantt,
    "risk": _blk_risk,
    "timeline": _blk_timeline,
    "people": _blk_people,
    "table": _blk_table,
    "steps": _blk_steps,
    "agenda": _blk_agenda,
    "callout": _blk_callout,
    "chart": _blk_chart,
    "stance": _blk_stance,
}


# ---------------------------------------------------------------------------
# 图表
# ---------------------------------------------------------------------------

CHART_TITLE = {"flow": "\u6d41\u7a0b", "timeline": "\u65f6\u95f4\u8f74",
               "compare": "\u65b9\u6848\u5bf9\u7167", "logic": "\u7ed3\u6784\u62c6\u89e3",
               "matrix": "\u4f18\u5148\u7ea7\u77e9\u9635", "stats": "\u6570\u636e\u5bf9\u6bd4",
               "chain": "\u4f9d\u8d56\u94fe", "gauge": "\u6570\u91cf\u523b\u5ea6",
               "line": "\u8d8b\u52bf\u6298\u7ebf", "column": "\u5206\u7c7b\u67f1\u72b6",
               "donut": "\u5360\u6bd4\u5206\u5e03", "sketch": "\u793a\u610f\u56fe",
               "map": "\u533a\u57df\u5206\u5e03", "sankey": "\u6d41\u91cf\u56fe",
               "dual": "\u53cc\u8f74\u5bf9\u6bd4", "radar": "\u96f7\u8fbe\u56fe"}

CHART_ICON = {"flow": "flow", "timeline": "clock", "compare": "compare",
              "logic": "branch", "matrix": "grid", "stats": "chartbar",
              "chain": "pipeline", "gauge": "target", "line": "chart",
              "column": "chartbar", "donut": "piecircle", "sketch": "wand",
              "map": "map", "sankey": "flow", "dual": "layers", "radar": "target"}

# ---------------------------------------------------------------------------
# 图表渲染 / Markdown 导出 / 派生图表（恢复自备份）
# ---------------------------------------------------------------------------
def _chart_chain(d):
    """竖向阶梯依赖图：每一步带编号、连线、下一级缩进，信息密度高于横向流程条。"""
    steps = [str(s).strip() for s in (d.get("steps") or []) if str(s).strip()]
    if len(steps) < 2:
        return None
    rows = []
    for i, s in enumerate(steps):
        rows.append('<div class="chn"><span class="cn">%d</span>'
                    '<span class="cx editable">%s</span></div>'
                    % (i + 1, _esc(s)))
    return '<div class="chline">%s</div>' % "".join(rows), ""

def _chart_column(d):
    """纵向柱状图：分类对比。"""
    items = [i for i in (d.get("items") or []) if isinstance(i, dict)]
    if len(items) < 2:
        return None
    vals = []
    for it in items:
        try:
            vals.append(float(re.sub(r"[^0-9.\-]", "", str(it.get("value", "0"))) or 0))
        except Exception:
            vals.append(0.0)
    vmax = max(vals + [1.0])
    rows = []
    for it, v in zip(items, vals):
        pct = max(3.0, min(100.0, v / vmax * 100.0))
        hot = it.get("hot")
        rows.append('<div class="col%s"><div class="col-v">%s</div>'
                    '<div class="col-bar" style="height:%.1f%%"></div>'
                    '<div class="col-l">%s</div></div>'
                    % (" hot" if hot else "", _esc(it.get("value", "")),
                       pct, _esc(it.get("label", ""))))
    return '<div class="cols">%s</div>' % "".join(rows), \
        ("wide" if len(items) > 4 else "")

def _chart_compare(d):
    l, r = d.get("left") or {}, d.get("right") or {}
    if not (l or r):
        return None

    def col(o, side, cls):
        pts = "".join("<li>%s</li>" % _esc(p) for p in (o.get("points") or []) if str(p).strip())
        return ('<div class="cmpc %s"><h4>%s</h4><ul>%s</ul></div>'
                % (cls, _esc(o.get("name") or side), pts))
    n = len(l.get("points") or []) + len(r.get("points") or [])
    return ('<div class="cmp">%s%s</div>' % (col(l, "\u65b9\u6848 A", "l"),
                                             col(r, "\u65b9\u6848 B", "r")),
            "wide" if n > 8 else "")

def _chart_donut(d):
    """环形图：占比分布。纯 SVG conic-gradient 实现。"""
    items = [i for i in (d.get("items") or []) if isinstance(i, dict)]
    if len(items) < 2:
        return None
    vals = []
    for it in items:
        try:
            vals.append(float(re.sub(r"[^0-9.\-]", "", str(it.get("value", "0"))) or 0))
        except Exception:
            vals.append(0.0)
    total = sum(vals) or 1.0
    segs, acc = [], 0.0
    cols = ["c1", "c2", "c3", "c4", "c5"]
    for i, (it, v) in enumerate(zip(items, vals)):
        deg = v / total * 360.0
        segs.append('<span class="dg-seg %s" style="--a:%ddeg;--b:%ddeg"></span>'
                    % (cols[i % len(cols)], int(acc), int(deg)))
        acc += deg
    legend = []
    for i, (it, v) in enumerate(zip(items, vals)):
        pct = v / total * 100.0
        legend.append('<div class="dg-lg"><span class="dg-dot %s"></span>'
                      '<span class="dg-lb">%s</span>'
                      '<span class="dg-vl">%s</span>'
                      '<span class="dg-pc">%.0f%%</span></div>'
                      % (cols[i % len(cols)], _esc(it.get("label", "")),
                         _esc(it.get("value", "")), pct))
    html = ('<div class="donut"><div class="dg-ring">%s'
            '<div class="dg-hole"><b>%d</b><span>%s</span></div></div>'
            '<div class="dg-legends">%s</div></div>'
            % ("".join(segs), len(items), _esc(d.get("center") or "项"),
               "".join(legend)))
    return html, ""

def _chart_dual(d):
    """双轴对比图：左轴柱状 + 右轴折线，两个量纲同时看。

    数据：{"bars":[{"label":"9月","value":12000}], "lines":[{"label":"9月","value":3.2}],
           "left_label":"套数", "right_label":"达成率%"}
    """
    bars = [b for b in (d.get("bars") or []) if isinstance(b, dict)]
    lines = [l for l in (d.get("lines") or []) if isinstance(l, dict)]
    if len(bars) < 2 or len(lines) < 2:
        return None

    def num(x):
        try:
            return float(re.sub(r"[^0-9.\-]", "", str(x)) or 0)
        except Exception:
            return 0.0
    bv = [num(b.get("value", 0)) for b in bars]
    lv = [num(l.get("value", 0)) for l in lines]
    bmax = max(bv + [1.0]) or 1.0
    lmin, lmax = min(lv), max(lv)
    lspan = (lmax - lmin) or 1.0
    labels = [str(b.get("label", "")) for b in bars]
    W, H = 660, 280
    PL, PR, PT, PB = 46, 52, 18, 34
    iw = W - PL - PR
    ih = H - PT - PB
    n = max(len(bars), len(lines))
    slot = iw / n
    bw = min(46, slot * 0.46)

    def bx(i):
        return PL + slot * i + (slot - bw) / 2

    def by(v):
        return PT + ih - (v / bmax * ih)

    def ly(v):
        return PT + ih - ((v - lmin) / lspan * ih)

    # 左轴网格
    grid = []
    for k in range(4):
        y = PT + ih * k / 3
        grid.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" class="du-grid"/>'
                    % (PL, y, W - PR, y))
        grid.append('<text x="%.1f" y="%.1f" class="du-ax" text-anchor="end">%s</text>'
                    % (PL - 6, y + 3.5, _fmt_num(bmax * (3 - k) / 3)))
        grid.append('<text x="%.1f" y="%.1f" class="du-ax" text-anchor="start">%s</text>'
                    % (W - PR + 6, y + 3.5, _fmt_num(lmin + lspan * (3 - k) / 3)))
    # 柱
    cols = []
    for i, (b, v) in enumerate(zip(bars, bv)):
        h = max(3.0, ih - (by(v) - PT))
        cols.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="3" class="du-bar"/>'
                    % (bx(i), by(v), bw, h))
    # 折线
    pts = []
    for i, l in enumerate(lines):
        x = PL + slot * i + slot / 2
        pts.append((x, ly(num(l.get("value", 0)))))
    dpath = " ".join(("M" if i == 0 else "L") + "%.1f %.1f" % p for i, p in enumerate(pts))
    lines_svg = ['<path d="%s" class="du-line"/>' % dpath]
    for i, (x, y) in enumerate(pts):
        lines_svg.append('<circle cx="%.1f" cy="%.1f" r="3.4" class="du-dot"/>' % (x, y))
    # x 轴标签
    for i, lab in enumerate(labels):
        lines_svg.append('<text x="%.1f" y="%.1f" class="du-ax" text-anchor="middle">%s</text>'
                         % (PL + slot * i + slot / 2, H - PB + 16, _esc(lab[:8])))
    # 轴名
    ll = d.get("left_label") or "数量"
    rl = d.get("right_label") or "比率"
    lines_svg.append('<text x="%.1f" y="%.1f" class="du-lb" text-anchor="start">%s</text>'
                     % (PL - 40, PT - 6, _esc(str(ll)[:8])))
    lines_svg.append('<text x="%.1f" y="%.1f" class="du-lb" text-anchor="end">%s</text>'
                     % (W - PR + 40, PT - 6, _esc(str(rl)[:8])))
    return ('<svg class="dual" viewBox="0 0 %d %d" preserveAspectRatio="none">%s%s%s</svg>'
            % (W, H, "".join(grid), "".join(cols), "".join(lines_svg))), "wide"

def _chart_flow(d):
    steps = [str(s).strip() for s in (d.get("steps") or []) if str(s).strip()]
    if len(steps) < 2:
        return None
    parts = []
    for i, s in enumerate(steps):
        if i:
            parts.append('<div class="ar">\u203a</div>')
        parts.append('<div class="st"><b></b><span class="editable">%s</span></div>' % _esc(s))
    return '<div class="flow">%s</div>' % "".join(parts), ("wide" if len(steps) > 4 else "")

def _chart_gauge(d):
    """量化刻度图：把会议里的计数型事实（风险数/高危待办/结论数）做成仪表刻度。"""
    items = [i for i in (d.get("items") or []) if isinstance(i, dict)]
    if len(items) < 2:
        return None
    rows = []
    for it in items:
        try:
            v = float(it.get("value") or 0)
        except Exception:
            v = 0.0
        try:
            mx = float(it.get("max") or 0) or 1.0
        except Exception:
            mx = 1.0
        pct = max(4.0, min(100.0, v / mx * 100.0))
        hot = " hot" if pct >= 70 else ""
        rows.append('<div class="gauge%s"><div class="gl">%s</div>'
                    '<div class="gt"><div class="gf" style="width:%.1f%%"></div></div>'
                    '<div class="gv">%d</div></div>'
                    % (hot, _esc(it.get("label", "")), pct, int(v)))
    return '<div class="gauges">%s</div>' % "".join(rows), ""

def _chart_line(d):
    """折线图：多序列随时间变化。纯 SVG，不引外部库。"""
    series = [s for s in (d.get("series") or []) if isinstance(s, dict)]
    if len(series) < 1:
        # 兼容：{"points":[{"label","value"}]}
        pts = [p for p in (d.get("points") or []) if isinstance(p, dict)]
        if len(pts) < 2:
            return None
        series = [{"name": d.get("title") or "趋势",
                   "points": [{"label": p.get("label", ""), "value": p.get("value", 0)}
                              for p in pts]}]
    # 归一化：所有序列共用一套 x 轴标签与 y 轴刻度
    xs = []
    for s in series:
        for p in (s.get("points") or []):
            lab = str(p.get("label", ""))
            if lab and lab not in xs:
                xs.append(lab)
    if len(xs) < 2:
        return None
    vals = []
    for s in series:
        for p in (s.get("points") or []):
            try:
                vals.append(float(re.sub(r"[^0-9.\-]", "", str(p.get("value", "0"))) or 0))
            except Exception:
                vals.append(0.0)
    if not vals:
        return None
    vmax = max(vals + [1.0])
    vmin = min(vals + [0.0])
    span = (vmax - vmin) or 1.0
    W, H = 660, 220
    PL, PR, PT, PB = 46, 12, 14, 30
    iw = W - PL - PR
    ih = H - PT - PB

    def px(i):
        return PL + (iw * i / max(1, len(xs) - 1))

    def py(v):
        return PT + ih - ((v - vmin) / span * ih)

    # 网格 + y 轴刻度
    grid = []
    for k in range(4):
        y = PT + ih * k / 3
        val = vmax - span * k / 3
        grid.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" class="ln-grid"/>'
                    % (PL, y, W - PR, y))
        grid.append('<text x="%.1f" y="%.1f" class="ln-ax" text-anchor="end">%s</text>'
                    % (PL - 6, y + 3.5, _fmt_num(val)))
    # x 轴标签
    for i, lab in enumerate(xs):
        grid.append('<text x="%.1f" y="%.1f" class="ln-ax" text-anchor="middle">%s</text>'
                    % (px(i), H - PB + 16, _esc(lab[:8])))
    # 线 + 点
    colors = ["", " c2", " c3", " c4"]
    paths = []
    for si, s in enumerate(series):
        pts = []
        for i, lab in enumerate(xs):
            pv = None
            for p in (s.get("points") or []):
                if str(p.get("label", "")) == lab:
                    try:
                        pv = float(re.sub(r"[^0-9.\-]", "", str(p.get("value", "0"))) or 0)
                    except Exception:
                        pv = 0.0
                    break
            pts.append((px(i), py(pv if pv is not None else vmin), pv is not None))
        dpath, dots = [], []
        started = False
        for (x, y, has) in pts:
            if not has:
                started = False
                continue
            dpath.append(("M" if not started else "L") + "%.1f %.1f" % (x, y))
            started = True
            dots.append('<circle cx="%.1f" cy="%.1f" r="3.2" class="ln-dot%s"/>' % (x, y, colors[si % 4]))
        cls = colors[si % 4]
        paths.append('<path d="%s" class="ln-line%s"/>' % (" ".join(dpath), cls))
        paths.append("".join(dots))
        nm = s.get("name") or "系列%d" % (si + 1)
        paths.append('<text x="%.1f" y="%.1f" class="ln-lg%s">%s</text>'
                     % (PL + 6 + si * 110, 14, cls, _esc(str(nm)[:12])))
    return ('<svg class="linesvg" viewBox="0 0 %d %d" preserveAspectRatio="none">%s%s</svg>'
            % (W, H, "".join(grid), "".join(paths)), "wide")

def _chart_logic(d):
    branches = [b for b in (d.get("branches") or []) if isinstance(b, dict) and b.get("node")]
    root = d.get("root")
    if not branches and not root:
        return None
    cols = []
    for b in branches:
        kids = "".join("<li>%s</li>" % _esc(c) for c in (b.get("children") or []) if str(c).strip())
        cols.append('<div class="branch"><div class="nd">%s</div><ul>%s</ul></div>'
                    % (_esc(b.get("node")), kids))
    root_html = ('<span class="root editable">%s</span>' % _esc(root)) if root else ""
    return ('<div class="logic">%s<div class="branches">%s</div></div>'
            % (root_html, "".join(cols)), "wide" if len(cols) > 3 else "")

def _chart_map(d):
    """区域分布图：优先真地图（choropleth），识别不到省份则用方格图。

    数据：{"regions":[{"name":"华东","value":8200}], "unit":"套"}
    好处：不需要地理数据文件，任何区域体系（省份/大区/城市）都能用，一眼看出分布重心。
    """
    g = _chart_map_geo(d)
    if g:
        return g
    items = [i for i in (d.get("regions") or d.get("items") or []) if isinstance(i, dict)]
    if len(items) < 2:
        return None
    vals = []
    for it in items:
        try:
            vals.append(float(re.sub(r"[^0-9.\-]", "", str(it.get("value", "0"))) or 0))
        except Exception:
            vals.append(0.0)
    vmax = max(vals + [1.0])
    # 方格排布：按常见地理方位顺序（自北向南、自东向西），3 列更紧凑
    GEO_ORDER = ["东北", "华北", "西北", "中原", "山东",
                 "华东", "华中", "西南",
                 "华南", "福建", "西北"]
    def _geo_key(name):
        n = str(name)
        for i, g in enumerate(GEO_ORDER):
            if g in n:
                return i
        return len(GEO_ORDER)
    items = [it for _, it in sorted(zip([_geo_key(i.get("name", "")) for i in items], items),
                                      key=lambda t: t[0])]
    vals = []
    for it in items:
        try:
            vals.append(float(re.sub(r"[^0-9.\-]", "", str(it.get("value", "0"))) or 0))
        except Exception:
            vals.append(0.0)
    vmax = max(vals + [1.0])
    cells = []
    for it, v in zip(items, vals):
        pct = max(6.0, min(100.0, v / vmax * 100.0))
        name = str(it.get("name") or "")
        # 颜色深浅用内联透明度实现，跟随主题色
        cells.append('<div class="mp-cell" style="--p:%.0f%%">'
                     '<span class="mp-v">%s</span>'
                     '<span class="mp-n">%s</span></div>'
                     % (pct, _esc(it.get("value", "")), _esc(name)))
    # 附一条比例条做图例
    legend = ('<div class="mp-legend"><span class="mp-lg-l">低</span>'
              '<span class="mp-lg-bar"></span>'
              '<span class="mp-lg-l">高</span>'
              '<span class="mp-lg-u">%s</span></div>'
              % _esc(d.get("unit") or ""))
    return '<div class="maptile"><div class="mp-grid">%s</div>%s</div>' % (
        "".join(cells), legend), ("wide" if len(cells) > 6 else "")

def _chart_map_geo(d):
    """真地图：中国省级行政区轮廓 + choropleth（按数值深浅着色）。

    数据：{"regions":[{"name":"广东","value":8200}], "unit":"套"}
    支持省份名（广东 / 广东省）与大区名（华东 → 其下省份同色）。
    识别不到任何省份时返回 None，由调用方回落到方格图。
    """
    items = [i for i in (d.get("regions") or d.get("items") or []) if isinstance(i, dict)]
    if len(items) < 1:
        return None
    matched = []
    for it in items:
        name = str(it.get("name") or "").strip()
        if not name:
            continue
        key = geo_cn.find(name)
        if not key:
            continue
        try:
            val = float(re.sub(r"[^0-9.\-]", "", str(it.get("value", "0"))) or 0)
        except Exception:
            val = 0.0
        if key in geo_cn.REGIONS:
            matched.append((name, val, list(geo_cn.REGIONS[key]), True))
        else:
            matched.append((name, val, [key], False))
    if not matched:
        return None

    vals = [m[1] for m in matched]
    vmax = max(vals + [1.0])
    vmin = min(vals)
    span = (vmax - vmin) or 1.0
    # 6 档深浅（跟随主题色用透明度实现，各风格都协调）
    STEPS = (0.14, 0.28, 0.44, 0.6, 0.78, 1.0)

    def alpha(v):
        idx = int((v - vmin) / span * (len(STEPS) - 1) + 0.5)
        return STEPS[max(0, min(len(STEPS) - 1, idx))]

    prov_alpha = {}
    prov_label = {}
    for name, val, plist, is_region in matched:
        for pn in plist:
            prov_alpha[pn] = alpha(val)
        # 标签锚点：省份用自身，大区用几何中心
        if is_region:
            xs = [geo_cn.PROVINCES[p]["cx"] for p in plist if p in geo_cn.PROVINCES]
            ys = [geo_cn.PROVINCES[p]["cy"] for p in plist if p in geo_cn.PROVINCES]
            cx = sum(xs) / len(xs) if xs else 0
            cy = sum(ys) / len(ys) if ys else 0
        else:
            p0 = geo_cn.PROVINCES.get(plist[0])
            cx = p0["cx"] if p0 else 0
            cy = p0["cy"] if p0 else 0
        prov_label[(name, tuple(plist))] = (cx, cy, val)

    # 省份轮廓
    paths = []
    for pn, info in geo_cn.PROVINCES.items():
        a = prov_alpha.get(pn)
        fill = ('fill="var(--blue)" fill-opacity="%.2f"' % a) if a is not None \
            else 'fill="var(--track)" fill-opacity="0.75"'
        for dd in info["d"]:
            paths.append('<path d="%s" %s stroke="var(--card)" stroke-width="0.8"/>'
                         % (dd, fill))
    # 南海诸岛断续线（国界线）
    for dd in geo_cn.BOUNDARY_PATHS:
        paths.append('<path d="%s" fill="none" stroke="var(--muted)" '
                     'stroke-width="1.1" stroke-opacity="0.75"/>' % dd)

    # 标签：带描边光晕 + 防重叠（密集区只保留一个）
    labels = []
    placed = []
    for (name, plist), (cx, cy, val) in sorted(prov_label.items(),
                                                key=lambda kv: -kv[1][2]):
        if any(abs(cx - px) < 130 and abs(cy - py) < 72 for px, py in placed):
            continue
        placed.append((cx, cy))
        labels.append('<g class="mp-lb"><text x="%.1f" y="%.1f" text-anchor="middle">'
                      '<tspan class="mp-ln">%s</tspan>'
                      '<tspan class="mp-lv" x="%.1f" dy="32">%s</tspan></text></g>'
                      % (cx, cy - 4, _esc(name), cx, _esc(_fmt_num(val))))

    unit = d.get("unit") or ""
    legend = ('<div class="mp-legend"><span class="mp-lg-l">%s</span>'
              '<span class="mp-lg-bar"></span><span class="mp-lg-l">%s</span></div>'
              % (_esc(_fmt_num(vmin)), _esc(_fmt_num(vmax) + (" " + unit if unit else ""))))
    svg = ('<svg class="cnmapsvg" viewBox="0 0 %s %s" preserveAspectRatio="xMidYMid meet">'
           '%s%s</svg>' % (geo_cn.WIDTH, geo_cn.HEIGHT, "".join(paths), "".join(labels)))

    # 侧栏：按值排序列明细
    rows = []
    for name, val, plist, is_region in sorted(matched, key=lambda x: -x[1]):
        pct = 0.0 if vmax <= 0 else max(3.0, min(100.0, val / vmax * 100.0))
        rows.append('<div class="mp-i"><span class="mp-in">%s</span>'
                    '<span class="mp-ib"><i style="width:%.0f%%"></i></span>'
                    '<span class="mp-iv">%s</span></div>'
                    % (_esc(name), pct, _esc(_fmt_num(val))))
    side = ('<div class="mp-side"><div class="mp-side-t">分布明细%s</div>'
            '<div class="mp-list">%s</div>%s</div>'
            % (("（%s）" % _esc(unit)) if unit else "", "".join(rows), legend))
    return ('<div class="maptile">%s%s</div>' % (svg, side)), "wide"

def _chart_matrix(d):
    qs = [q for q in (d.get("quadrants") or []) if isinstance(q, dict) and (q.get("items") or [])]
    # 兼容旧格式：模型若按 {"items":[{label,impact,effort}]} 输出，按 impact/effort 落象限
    if len(qs) < 2 and (d.get("items") or []):
        buckets = {"\u7d27\u6025\u4e14\u91cd\u8981": [], "\u91cd\u8981\u4e0d\u7d27\u6025": [],
                   "\u7d27\u6025\u4e0d\u91cd\u8981": [], "\u4e0d\u7d27\u6025\u4e0d\u91cd\u8981": []}
        keys = list(buckets.keys())
        for it in d["items"]:
            if not isinstance(it, dict):
                continue
            lab = str(it.get("label") or it.get("task") or "").strip()
            if not lab:
                continue
            try:
                imp = float(it.get("impact") or 0)
            except Exception:
                imp = 0.0
            try:
                eff = float(it.get("effort") or 0)
            except Exception:
                eff = 0.0
            idx = (0 if imp >= 5 else 1) if eff < 5 else (2 if imp >= 5 else 3)
            buckets[keys[idx]].append(lab)
        qs = [{"q": k, "items": v} for k, v in buckets.items() if v]
    if len(qs) < 2:
        return None
    cells = []
    for i, q in enumerate(qs[:4]):
        items = q.get("items") or []
        lis = "".join("<li>%s</li>" % _esc(x) for x in items if str(x).strip())
        cells.append('<div class="q q%d"><div class="qh">%s <em>%d</em></div><ul>%s</ul></div>'
                     % (i + 1, _esc(q.get("q") or "\u5206\u7ec4"), len(items), lis))
    return '<div class="mtx">%s</div>' % "".join(cells), ""

def _chart_radar(d):
    """雷达图：多维度能力/表现对比。

    数据：{"axes":["安装","库存","渠道","产品","组织"],
           "series":[{"name":"本季","values":[80,60,75,90,70]}]}
    """
    axes = [str(a) for a in (d.get("axes") or []) if str(a).strip()]
    series = [s for s in (d.get("series") or []) if isinstance(s, dict)]
    if len(axes) < 3 or not series:
        return None
    W, H = 400, 340
    cx, cy, R = W / 2, H / 2 - 6, 128
    n = len(axes)

    def pt(i, r):
        a = -math.pi / 2 + 2 * math.pi * i / n
        return cx + R * r * math.cos(a), cy + R * r * math.sin(a)

    grid = []
    for k in range(1, 5):
        r = k / 4.0
        dpath = " ".join(("M" if i == 0 else "L") + "%.1f %.1f" % pt(i, r)
                         for i in range(n)) + " Z"
        grid.append('<path d="%s" class="rd-grid"/>' % dpath)
    for i in range(n):
        x, y = pt(i, 1.0)
        grid.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" class="rd-grid"/>'
                    % (cx, cy, x, y))
        lx, ly = pt(i, 1.19)
        anchor = "middle"
        if lx > cx + 6:
            anchor = "start"
        elif lx < cx - 6:
            anchor = "end"
        grid.append('<text x="%.1f" y="%.1f" class="rd-ax" text-anchor="%s">%s</text>'
                    % (lx, ly + 4, anchor, _esc(axes[i][:6])))
    shapes = []
    cols = ["", " c2", " c3"]
    for si, s in enumerate(series):
        vals = (s.get("values") or [])[:n]
        pts = []
        for i in range(n):
            v = 0
            if i < len(vals):
                try:
                    v = float(re.sub(r"[^0-9.\-]", "", str(vals[i])) or 0)
                except Exception:
                    v = 0
            v = max(0.0, min(100.0, v))
            pts.append(pt(i, v / 100.0))
        dpath = " ".join(("M" if i == 0 else "L") + "%.1f %.1f" % p for i, p in enumerate(pts)) + " Z"
        shapes.append('<path d="%s" class="rd-area%s"/>' % (dpath, cols[si % 3]))
        shapes.append('<path d="%s" class="rd-line%s"/>' % (dpath, cols[si % 3]))
        for i, (x, y) in enumerate(pts):
            shapes.append('<circle cx="%.1f" cy="%.1f" r="3" class="rd-dot%s"/>'
                          % (x, y, cols[si % 3]))
    # 图例
    lg = []
    for si, s in enumerate(series):
        lg.append('<span class="rd-lg"><i class="rd-lgd%s"></i>%s</span>'
                  % (cols[si % 3], _esc(str(s.get("name") or "系列%d" % (si + 1)))))
    return ('<svg class="radar" viewBox="0 0 %d %d" preserveAspectRatio="xMidYMid meet">%s%s</svg>'
            '<div class="rd-legends">%s</div>'
            % (W, H, "".join(grid), "".join(shapes), "".join(lg)), "")

def _chart_sankey(d):
    """桑基图（流量图）：节点之间的流向与量值。纯 SVG 贝塞尔。

    数据：{"nodes":[{"name":"A"}], "links":[{"source":"A","target":"B","value":100}]}
    """
    nodes = [n for n in (d.get("nodes") or []) if isinstance(n, dict) and n.get("name")]
    links = [l for l in (d.get("links") or []) if isinstance(l, dict)]
    if len(nodes) < 2 or not links:
        return None
    names = [str(n["name"]) for n in nodes]
    # links 里出现但 nodes 没声明的节点 → 自动补上（否则数据会静默丢失）
    for l in links:
        for k in ("source", "target"):
            v = str(l.get(k, ""))
            if v and v not in names:
                names.append(v)
    # 层级：没有显式 level 就按首次出现顺序分层
    level = {}
    for i, n in enumerate(names):
        level[n] = 0
    for l in links:
        s, t = str(l.get("source", "")), str(l.get("target", ""))
        if s in level and t in level:
            level[t] = max(level[t], level[s] + 1)
    maxlvl = max(level.values()) or 1
    # 每层节点按顺序排布
    bycol = {}
    for n in names:
        bycol.setdefault(level[n], []).append(n)
    W, H = 660, 320
    PADL, PADR, PADT, PADB = 96, 96, 24, 20
    iw = W - PADL - PADR
    ih = H - PADT - PADB
    pos = {}
    for lv, group in bycol.items():
        x = PADL + (iw * lv / maxlvl if maxlvl else 0)
        step = ih / max(1, len(group))
        for k, n in enumerate(group):
            pos[n] = (x, PADT + step * k + step / 2)
    # 每个节点的总流量决定粗细
    total = {}
    for l in links:
        try:
            v = float(re.sub(r"[^0-9.\-]", "", str(l.get("value", "0"))) or 0)
        except Exception:
            v = 0
        total[str(l.get("source", ""))] = total.get(str(l.get("source", "")), 0) + v
        total[str(l.get("target", ""))] = total.get(str(l.get("target", "")), 0) + v
    vmax = max(list(total.values()) + [1.0])
    # 连线
    paths = []
    used = {}
    for l in links:
        s, t = str(l.get("source", "")), str(l.get("target", ""))
        if s not in pos or t not in pos:
            continue
        try:
            v = float(re.sub(r"[^0-9.\-]", "", str(l.get("value", "0"))) or 0)
        except Exception:
            v = 0
        th = max(1.5, (v / vmax) * 34)
        x1, y1 = pos[s]
        x2, y2 = pos[t]
        # 出/入端按累计流量错开，避免多条重叠
        off = used.get(s, 0)
        used[s] = off + th
        off2 = used.get(t, 0)
        used[t] = off2 + th
        sy = y1 + off - 12
        ty = y2 + off2 - 12
        cx = (x1 + x2) / 2
        paths.append('<path d="M%.1f %.1f C%.1f %.1f %.1f %.1f %.1f %.1f" '
                     'class="sk-flow" style="stroke-width:%.1f"/>'
                     % (x1, sy, cx, sy, cx, ty, x2, ty, th))
    # 节点
    boxes = []
    for n in names:
        x, y = pos[n]
        v = total.get(n, 0)
        th = max(6.0, (v / vmax) * 34)
        boxes.append('<rect x="%.1f" y="%.1f" width="13" height="%.1f" rx="3" class="sk-node"/>'
                     % (x - 6.5, y - th / 2, th))
        # 标签放两侧
        if x < W / 2:
            boxes.append('<text x="%.1f" y="%.1f" class="sk-nm" text-anchor="end">%s</text>'
                         % (x - 12, y + 4, _esc(n[:8])))
        else:
            boxes.append('<text x="%.1f" y="%.1f" class="sk-nm" text-anchor="start">%s</text>'
                         % (x + 12, y + 4, _esc(n[:8])))
    return ('<svg class="sankey" viewBox="0 0 %d %d" preserveAspectRatio="xMidYMid meet">'
            '%s%s</svg>' % (W, H, "".join(paths), "".join(boxes))), "wide"

def _chart_sketch(d):
    """手绘示意图：SVG 手绘风格（歪斜线条、圆角手绘框），用于讲关系/场景。

    数据：{"nodes":[{"label","x","y"}], "edges":[["A","B"]], "caption":""}
    坐标用 0-100 百分比，便于自适应。
    """
    nodes = [n for n in (d.get("nodes") or []) if isinstance(n, dict) and n.get("label")]
    if len(nodes) < 2:
        return None
    W, H = 660, 300
    pos = {}
    for n in nodes:
        try:
            x = float(n.get("x", 50))
            y = float(n.get("y", 50))
        except Exception:
            x, y = 50, 50
        pos[str(n.get("label"))] = (x / 100.0 * W, y / 100.0 * H)
    # 连线（手绘风：两点之间两条略错开的曲线）
    paths = []
    for e in (d.get("edges") or []):
        try:
            a, b = e[0], e[1]
        except Exception:
            continue
        if a not in pos or b not in pos:
            continue
        x1, y1 = pos[a]
        x2, y2 = pos[b]
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        dx, dy = x2 - x1, y2 - y1
        ln = (dx * dx + dy * dy) ** 0.5 or 1
        nx, ny = -dy / ln * 6, dx / ln * 6
        paths.append('<path d="M%.1f %.1f Q%.1f %.1f %.1f %.1f" class="sk-edge"/>'
                     % (x1, y1, mx + nx, my + ny, x2, y2))
        paths.append('<path d="M%.1f %.1f Q%.1f %.1f %.1f %.1f" class="sk-edge"/>'
                     % (x1 + 1.2, y1 + 1, mx + nx - 1.4, my + ny + 1.6, x2 + 0.6, y2 + 0.4))
    boxes = []
    for i, n in enumerate(nodes):
        x, y = pos[str(n.get("label"))]
        w, h = 92, 38
        bx, by = x - w / 2, y - h / 2
        rot = (-2.5, 1.8, -1.2, 2.6, -1.8)[i % 5]
        # 手绘感圆角矩形：4 段贝塞尔 + 轻微不对称的角半径
        r = 9
        # 圆角矩形：起点 → 顶边 → 右上角 → 右边 → 右下角 → 底边 →
        #          左下角 → 左边 → 左上角 → 闭合
        pth = ("M%.1f %.1f H%.1f Q%.1f %.1f %.1f %.1f V%.1f "
             "Q%.1f %.1f %.1f %.1f H%.1f Q%.1f %.1f %.1f %.1f V%.1f "
             "Q%.1f %.1f %.1f %.1f Z"
             % (bx + r, by,                     # 起点
                bx + w - r,                     # 顶边终点
                bx + w, by, bx + w, by + r,      # 右上角
                by + h - r,                     # 右边终点
                bx + w, by + h, bx + w - r, by + h,   # 右下角
                bx + r,                         # 底边终点
                bx, by + h, bx, by + h - r,      # 左下角
                by + r,                         # 左边终点
                bx, by, bx + r, by))            # 左上角
        boxes.append('<g transform="rotate(%s %.1f %.1f)">'
                     '<path class="sk-box" d="%s"/>'
                     '<text x="%.1f" y="%.1f" class="sk-tx" text-anchor="middle">%s</text>'
                     '</g>'
                     % (rot, x, y, pth, x, y + 4,
                        _esc(str(n.get("label"))[:10])))
    cap = ('<div class="sk-cap">%s</div>' % _esc(d.get("caption"))) if d.get("caption") else ""
    return ('<svg class="sketch" viewBox="0 0 %d %d" preserveAspectRatio="xMidYMid meet">%s%s</svg>%s'
            % (W, H, "".join(paths), "".join(boxes), cap), "wide")

def _chart_stats(d):
    items = [i for i in (d.get("items") or []) if isinstance(i, dict)]
    if len(items) < 2:
        return None
    vals = []
    for it in items:
        try:
            vals.append(float(re.sub(r"[^0-9.\-]", "", str(it.get("value", "0"))) or 0))
        except Exception:
            vals.append(0.0)
    vmax = max([float(it.get("max") or 0) for it in items] + vals + [1.0])
    rows = []
    for it, v in zip(items, vals):
        pct = max(2.0, min(100.0, v / vmax * 100.0))
        rows.append('<div class="bar"><div class="bl">%s</div><div class="bt">'
                    '<div class="bf" style="width:%.1f%%"></div></div>'
                    '<div class="bv">%s</div></div>'
                    % (_esc(it.get("label", "")), pct, _esc(it.get("value", ""))))
    return '<div class="bars">%s</div>' % "".join(rows), ("wide" if len(items) > 5 else "")

def _chart_timeline(d):
    items = [i for i in (d.get("items") or []) if isinstance(i, dict)]
    if len(items) < 2:
        return None
    rows = []
    for i, it in enumerate(items):
        cls = " hot" if i == len(items) - 1 else ""
        rows.append('<div class="ti%s"><div class="d">%s</div><div class="m editable">%s</div></div>'
                    % (cls, _esc(it.get("date", "") or "\u5f85\u5b9a"), _esc(it.get("label", ""))))
    return '<div class="tl">%s</div>' % "".join(rows), ""

MD_CSS = """
body{background:#F4F5F7;margin:0;padding:0}
.mdwrap{max-width:900px;margin:0 auto;padding:34px 20px 60px}
.mdview{background:#fff;border:1px solid #E2E6EB;border-radius:12px;padding:30px 34px;
 font-family:"SF Mono","JetBrains Mono",Menlo,Consolas,"PingFang SC",monospace;
 font-size:13.5px;line-height:1.85;color:#1A1A1A;white-space:pre-wrap;word-break:break-word;
 margin:0;tab-size:2}
@media print{body{background:#fff}.mdwrap{padding:0}.mdview{border:none}}
"""


def _diagram_md(dg):
    """把一个图表结构写成一行文字描述（给 Markdown / ima 用）。"""
    t = dg.get("type")
    title = dg.get("title") or CHART_TITLE.get(t, "")
    if t == "flow" or t == "chain":
        steps = [str(s) for s in (dg.get("steps") or []) if str(s).strip()]
        if len(steps) >= 2:
            return "- **%s · %s**：%s" % (CHART_TITLE.get(t, "流程"), title,
                                        " → ".join(steps))
    elif t == "timeline":
        its = [i for i in (dg.get("items") or []) if isinstance(i, dict)]
        if len(its) >= 2:
            return "- **时间轴 · %s**：%s" % (title, "；".join(
                "%s %s" % (i.get("date", ""), i.get("label", "")) for i in its))
    elif t == "compare":
        l, r = dg.get("left") or {}, dg.get("right") or {}
        if l or r:
            return "- **对照 · %s**：%s（%s）vs %s（%s）" % (
                title, l.get("name", "A"), "、".join(map(str, l.get("points") or [])),
                r.get("name", "B"), "、".join(map(str, r.get("points") or [])))
    elif t == "logic":
        bs = [b for b in (dg.get("branches") or []) if isinstance(b, dict)]
        if bs:
            return "- **结构 · %s**：%s → %s" % (
                title, dg.get("root", ""),
                "；".join("%s(%s)" % (b.get("node", ""), "、".join(map(str, b.get("children") or [])))
                          for b in bs))
    elif t == "matrix":
        qs = [q for q in (dg.get("quadrants") or []) if isinstance(q, dict) and q.get("items")]
        if len(qs) >= 2:
            return "- **矩阵 · %s**：%s" % (title, "；".join(
                "%s：%s" % (q.get("q", ""), "、".join(map(str, q.get("items") or []))) for q in qs))
    elif t in ("stats", "column", "donut", "gauge"):
        its = [i for i in (dg.get("items") or []) if isinstance(i, dict)]
        if len(its) >= 2:
            return "- **%s · %s**：%s" % (CHART_TITLE.get(t, "数据"), title, "，".join(
                "%s %s" % (i.get("label", ""), i.get("value", "")) for i in its))
    elif t == "line":
        ss = [s for s in (dg.get("series") or []) if isinstance(s, dict)]
        if ss:
            bits = []
            for s in ss:
                pts = "、".join("%s %s" % (p.get("label", ""), p.get("value", ""))
                                for p in (s.get("points") or []) if isinstance(p, dict))
                bits.append("%s：%s" % (s.get("name", ""), pts))
            return "- **趋势 · %s**：%s" % (title, "；".join(bits))
    elif t == "sankey":
        lk = [x for x in (dg.get("links") or []) if isinstance(x, dict)]
        if lk:
            return "- **流向 · %s**：%s" % (title, "；".join(
                "%s → %s（%s）" % (x.get("source", ""), x.get("target", ""), x.get("value", ""))
                for x in lk))
    elif t == "radar":
        ss = [s for s in (dg.get("series") or []) if isinstance(s, dict)]
        if ss:
            return "- **雷达 · %s**：%s" % (title, "；".join(
                "%s：%s" % (s.get("name", ""), "、".join(map(str, s.get("values") or [])))
                for s in ss))
    return "- **%s · %s**" % (CHART_TITLE.get(t, "图表"), title)

def _fmt_due_label(dv, raw):
    """把日期序号格式化成人看得懂的短标签。"""
    txt = str(raw or "").strip()
    if dv is None:
        return txt or "待定"
    if dv > 100000:
        return "%d/%d" % ((dv // 100) % 100, dv % 100)
    return "%d/%d" % (dv // 100, dv % 100)

def _fmt_num(v):
    try:
        f = float(v)
        if abs(f - round(f)) < 0.01:
            return str(int(round(f)))
        return ("%.1f" % f).rstrip("0").rstrip(".")
    except Exception:
        return str(v)

def _legacy_md_lines(d):
    """旧版固定字段 → Markdown 行（老数据没有 blocks 时用）。"""
    L = []
    A = L.append
    if d["metrics"]:
        A("")
        A("## 关键指标")
        A("")
        A("| 指标 | 数值 | 说明 |")
        A("|---|---|---|")
        for m in d["metrics"]:
            A("| %s | %s%s | %s |" % (
                m.get("label", ""), m.get("value", ""),
                (" " + m.get("unit")) if m.get("unit") else "",
                m.get("note", "")))
    if d["key_points"]:
        A("")
        A("## 重点信息")
        A("")
        for k in d["key_points"]:
            A("- %s" % k)
    if d["modules"]:
        A("")
        A("## 分模块详情")
        for m in d["modules"]:
            A("")
            A("### " + (m.get("name") or ""))
            for it in (m.get("items") or []):
                A("- %s" % str(it))
    if d["decisions"]:
        A("")
        A("## 拍板结论")
        A("")
        for x in d["decisions"]:
            A("- [x] %s%s" % (x.get("content", ""),
                              ("  — %s" % x["owner"]) if x.get("owner") else ""))
    if d["todos"]:
        A("")
        A("## 待办排期")
        A("")
        A("| 任务 | 责任人 | 优先级 | 截止 |")
        A("|---|---|---|---|")
        for t in d["todos"]:
            A("| %s | %s | %s | %s |" % (
                t.get("task", ""), t.get("owner") or "—",
                t.get("priority") or "中", t.get("deadline") or "待定"))
    if d["risks"]:
        A("")
        A("## 风险与待确认")
        A("")
        for r in d["risks"]:
            A("- %s" % r)
    # 图表：只列类型与标题，说明有图
    dg = [x for x in (d.get("diagrams") or []) if x.get("type")]
    if dg:
        A("")
        A("## 图表清单")
        A("")
        for x in dg:
            A("- [%s] %s" % (x.get("type"), x.get("title") or ""))
    return L

def _parse_due(s):
    """从「12/20」「2026-12-20」「12月20日」等文本里抓日期，返回可比较的序号；失败返回 None。"""
    s = str(s or "")
    m = re.search(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})", s)
    if m:
        return int(m.group(1)) * 10000 + int(m.group(2)) * 100 + int(m.group(3))
    m = re.search(r"(\d{1,2})[-/月](\d{1,2})", s)
    if m:
        return int(m.group(1)) * 100 + int(m.group(2))
    return None

def blocks_to_markdown(blocks, variant=0):
    """把内容块写成 Markdown（给纯文本版式 / ima / 其他 AI 用）。"""
    L = []
    for b in blocks or []:
        t = b.get("type")
        title = blocks_mod.block_title(b)
        if t == "metrics":
            L.append("")
            L.append("## %s" % title)
            L.append("")
            L.append("| 指标 | 数值 | 说明 |")
            L.append("|---|---|---|")
            for m in b.get("items") or []:
                if isinstance(m, dict):
                    L.append("| %s | %s%s | %s |" % (
                        m.get("label", ""), m.get("value", ""),
                        (" " + m.get("unit")) if m.get("unit") else "",
                        m.get("note", "")))
        elif t == "points":
            L.append("")
            L.append("## %s" % title)
            L.append("")
            for it in b.get("items") or []:
                s = _it_str(it)
                if s:
                    tag = ""
                    if isinstance(it, dict):
                        tg = str(it.get("tag") or it.get("owner") or "").strip()
                        if tg:
                            tag = "（%s）" % tg
                    L.append("- %s%s" % (s, tag))
        elif t == "groups":
            L.append("")
            L.append("## %s" % title)
            for g in b.get("items") or []:
                if isinstance(g, dict):
                    L.append("")
                    L.append("### %s" % (g.get("name") or ""))
                    for x in (g.get("items") or []):
                        if str(x).strip():
                            L.append("- %s" % str(x).strip())
                else:
                    s = _it_str(g)
                    if s:
                        L.append("- %s" % s)
        elif t == "text":
            L.append("")
            L.append("## %s" % title)
            L.append("")
            body = b.get("body")
            paras = []
            if isinstance(body, str):
                paras = [x.strip() for x in body.split("\n") if x.strip()]
            elif isinstance(body, list):
                paras = [str(x).strip() for x in body if str(x).strip()]
            elif body:
                paras = [str(body).strip()]
            if not paras:
                paras = [str(x).strip() for x in (b.get("items") or []) if str(x).strip()]
            for x in paras:
                L.append(x)
        elif t == "qa":
            L.append("")
            L.append("## %s" % title)
            L.append("")
            for x in b.get("items") or []:
                if not isinstance(x, dict):
                    continue
                q = str(x.get("q") or x.get("question") or "").strip()
                a = str(x.get("a") or x.get("answer") or "").strip()
                who = str(x.get("asker") or "").strip()
                who2 = str(x.get("answerer") or "").strip()
                if q:
                    L.append("- **%s**：%s" % (who or "提问", q))
                if a:
                    L.append("  - **%s**：%s" % (who2 or "回答", a))
        elif t == "quotes":
            L.append("")
            L.append("## %s" % title)
            L.append("")
            for x in b.get("items") or []:
                if isinstance(x, dict):
                    s = str(x.get("text") or x.get("quote") or "").strip()
                    sp = str(x.get("speaker") or "").strip()
                    rl = str(x.get("role") or "").strip()
                else:
                    s, sp, rl = _it_str(x), "", ""
                if s:
                    tag = " · ".join([y for y in (sp, rl) if y])
                    L.append("> %s%s" % (s, (" —— %s" % tag) if tag else ""))
        elif t == "compare":
            l, r = b.get("left") or {}, b.get("right") or {}
            L.append("")
            L.append("## %s" % title)
            L.append("")
            L.append("| %s | %s |" % (l.get("name", "A"), r.get("name", "B")))
            L.append("|---|---|")
            lp = [str(x) for x in (l.get("points") or [])]
            rp = [str(x) for x in (r.get("points") or [])]
            for i in range(max(len(lp), len(rp))):
                L.append("| %s | %s |" % (lp[i] if i < len(lp) else "",
                                         rp[i] if i < len(rp) else ""))
        elif t == "decision":
            L.append("")
            L.append("## %s" % title)
            L.append("")
            for x in b.get("items") or []:
                if isinstance(x, dict):
                    c = str(x.get("content") or x.get("text") or "").strip()
                    own = str(x.get("owner") or "").strip()
                    cond = str(x.get("condition") or "").strip()
                    if c:
                        L.append("- [x] %s%s%s" % (
                            c, ("（%s）" % own) if own else "",
                            ("〔%s〕" % cond) if cond else ""))
                else:
                    c = _it_str(x)
                    if c:
                        L.append("- [x] %s" % c)
        elif t in ("todo", "gantt"):
            L.append("")
            L.append("## %s" % title)
            L.append("")
            L.append("| 事项 | 责任人 | 优先级 | 截止 |")
            L.append("|---|---|---|---|")
            for x in b.get("items") or []:
                if isinstance(x, dict):
                    tk = str(x.get("task") or x.get("text") or "").strip()
                    if tk:
                        L.append("| %s | %s | %s | %s |" % (
                            tk, x.get("owner") or "—", x.get("priority") or "中",
                            x.get("deadline") or x.get("due") or "待定"))
                else:
                    tk = _it_str(x)
                    if tk:
                        L.append("| %s | — | 中 | 待定 |" % tk)
        elif t == "risk":
            L.append("")
            L.append("## %s" % title)
            L.append("")
            for x in b.get("items") or []:
                if isinstance(x, dict):
                    s = str(x.get("text") or x.get("risk") or "").strip()
                    lv = str(x.get("level") or "").strip()
                    own = str(x.get("owner") or "").strip()
                    if s:
                        L.append("- %s%s%s" % (s, ("【%s】" % lv) if lv else "",
                                               ("（%s）" % own) if own else ""))
                else:
                    s = _it_str(x)
                    if s:
                        L.append("- %s" % s)
        elif t == "timeline":
            L.append("")
            L.append("## %s" % title)
            L.append("")
            for x in b.get("items") or []:
                if isinstance(x, dict):
                    dt = str(x.get("date") or "").strip()
                    lb = str(x.get("label") or x.get("milestone") or "").strip()
                    nt = str(x.get("note") or "").strip()
                    if dt or lb:
                        L.append("- %s %s%s" % (dt, lb, ("（%s）" % nt) if nt else ""))
                else:
                    s = _it_str(x)
                    if s:
                        L.append("- %s" % s)
        elif t == "people":
            L.append("")
            L.append("## %s" % title)
            L.append("")
            L.append("| 人员 | 角色 | 立场 |")
            L.append("|---|---|---|")
            for x in b.get("items") or []:
                if isinstance(x, dict):
                    nm = str(x.get("name") or "").strip()
                    if nm:
                        L.append("| %s | %s | %s |" % (
                            nm, x.get("role") or "—", x.get("stance") or "—"))
                else:
                    nm = _it_str(x)
                    if nm:
                        L.append("| %s | — | — |" % nm)
        elif t == "table":
            heads = [str(h).strip() for h in (b.get("headers") or []) if str(h).strip()]
            rows = b.get("rows") or []
            if not heads and rows and isinstance(rows[0], (list, tuple)):
                heads = ["列%d" % (i + 1) for i in range(len(rows[0]))]
            if heads:
                L.append("")
                L.append("## %s" % title)
                L.append("")
                L.append("| %s |" % " | ".join(heads))
                L.append("|%s" % "|".join(["---"] * len(heads)))
                for r in rows:
                    if isinstance(r, dict):
                        cells = [str(r.get(h, "")).strip() for h in heads]
                    elif isinstance(r, (list, tuple)):
                        cells = [str(c).strip() for c in r]
                    else:
                        cells = [str(r).strip()]
                    L.append("| %s |" % " | ".join(cells))
        elif t == "steps":
            L.append("")
            L.append("## %s" % title)
            L.append("")
            for i, x in enumerate(b.get("items") or [], 1):
                s = _it_str(x)
                if s:
                    L.append("%d. %s" % (i, s))
        elif t == "agenda":
            L.append("")
            L.append("## %s" % title)
            L.append("")
            for x in b.get("items") or []:
                if isinstance(x, dict):
                    tp = str(x.get("topic") or x.get("title") or "").strip()
                    rs = str(x.get("result") or x.get("conclusion") or "").strip()
                    ow = str(x.get("owner") or "").strip()
                    if tp or rs:
                        L.append("- **%s**%s%s" % (tp, ("：%s" % rs) if rs else "",
                                                   ("（%s）" % ow) if ow else ""))
                else:
                    s = _it_str(x)
                    if s:
                        L.append("- %s" % s)
        elif t == "callout":
            s = str(b.get("text") or b.get("body") or "").strip()
            if s:
                L.append("")
                L.append("> **%s**：%s" % (title, s))
        elif t == "chart":
            L.append("")
            L.append("## %s" % (title or "图表"))
            L.append("")
            L.append(_diagram_md(blocks_mod.chart_payload(b)))
    return L

CHART_RENDERERS = {"flow": _chart_flow, "timeline": _chart_timeline, "compare": _chart_compare,
                   "logic": _chart_logic, "matrix": _chart_matrix, "stats": _chart_stats,
                   "chain": _chart_chain, "gauge": _chart_gauge,
                   "line": _chart_line, "column": _chart_column,
                   "donut": _chart_donut, "sketch": _chart_sketch,
                   "map": _chart_map, "sankey": _chart_sankey,
                   "dual": _chart_dual, "radar": _chart_radar}


def derive_diagrams(data, min_count=4, max_count=7):
    """图表不足时，从结构化字段自动派生，保证「多图表」。

    只用数据里已有的内容派生，不编造；优先补模型没用的类型。
    关键约束：类型去重（同一种图重复毫无信息量），并保证补足到 min_count。
    """
    diagrams = []
    used = set()
    for d in (data.get("diagrams") or []):
        t = (d or {}).get("type")
        if not t or t in used:
            continue
        diagrams.append(dict(d))
        used.add(t)

    def add(d):
        if len(diagrams) >= max_count:
            return False
        if d.get("type") in used:
            return False
        diagrams.append(d)
        used.add(d.get("type"))
        return True

    # 1) timeline：有待办时间节点或时间轴 → 排期图
    tl = data.get("timeline") or []
    items = []
    for t in tl:
        if t.get("date") and t.get("milestone"):
            items.append({"date": str(t["date"])[:10], "label": str(t["milestone"])})
    if len(items) < 3:
        for t in data.get("todos") or []:
            dl = str(t.get("deadline") or "").strip()
            if dl and len(items) < 8:
                items.append({"date": dl, "label": str(t.get("task") or "")})
    if len(items) >= 3:
        add({"type": "timeline", "title": "关键节点排期", "items": items[:8]})

    # 2) stats：指标卡有数字 → 数据对比
    stats = []
    for m in data.get("metrics") or []:
        v = str(m.get("value") or "")
        num = None
        try:
            num = float(re.sub(r"[^\d.\-]", "", v))
        except Exception:
            num = None
        if num is not None and str(m.get("label") or "").strip():
            stats.append({"label": str(m["label"]),
                          "value": num,
                          "unit": str(m.get("unit") or "")})
    if len(stats) >= 3:
        mx = max(s["value"] for s in stats) * 1.15 or 1
        for s in stats:
            s["max"] = round(mx, 2)
        add({"type": "stats", "title": "关键指标对比", "items": stats[:6]})

    # 3) flow：模块 → 执行链路
    mods = [m for m in (data.get("modules") or []) if m.get("name")]
    if len(mods) >= 3:
        add({"type": "flow", "title": "执行链路",
             "steps": [str(m["name"]) for m in mods[:5]]})

    # 3b) chain：模块首个要点 → 顺序依赖图（比 flow 多一层信息，仍全部来自原文）
    if len(mods) >= 3:
        firsts = []
        for m in mods[:5]:
            its = [str(i).strip() for i in (m.get("items") or []) if str(i).strip()]
            firsts.append("%s：%s" % (m["name"], _clip(its[0], 22)) if its else str(m["name"]))
        add({"type": "chain", "title": "模块执行顺序", "steps": firsts})

    # 3c) gauge：风险条数 → 风险热度等级（客观计数，不编造内容）
    risks = [str(r).strip() for r in (data.get("risks") or []) if str(r).strip()]
    if risks:
        hi = len([t for t in (data.get("todos") or []) if str(t.get("priority") or "") == "高"])
        add({"type": "gauge", "title": "风险敞口",
             "items": [{"label": "已识别风险", "value": len(risks), "max": max(len(risks), 6)},
                       {"label": "高危待办", "value": hi, "max": max(len(risks), 6)},
                       {"label": "待办总数", "value": len(data.get("todos") or []),
                        "max": max(len(risks), 6)},
                       {"label": "拍板结论", "value": len(data.get("decisions") or []),
                        "max": max(len(risks), 6)}]})

    # 4) logic：摘要 + 拍板结论 → 结构图
    decs = [d for d in (data.get("decisions") or []) if d.get("content")]
    if decs and len(diagrams) < max_count:
        add({"type": "logic", "title": "结论结构",
             "root": (data.get("title") or "会议结论"),
             "branches": [{"node": _clip(d.get("content"), 16),
                           "children": [str(d.get("owner"))] if d.get("owner") else []}
                          for d in decs[:4]]})

    # 5) compare：待办按优先级分「先做 / 后做」两组对照
    todos = [t for t in (data.get("todos") or []) if t.get("task")]
    if len(todos) >= 3 and len(diagrams) < max_count:
        hi = [t for t in todos if str(t.get("priority") or "") == "高"]
        lo = [t for t in todos if str(t.get("priority") or "") != "高"]
        if hi and lo:
            def _p(t):
                return _clip(t["task"], 14) + ((" · " + str(t["deadline"]))
                                               if t.get("deadline") else "")
            add({"type": "compare", "title": "待办优先顺序",
                 "left": {"name": "优先推进", "points": [_p(t) for t in hi[:4]]},
                 "right": {"name": "随后跟进", "points": [_p(t) for t in lo[:4]]}})

    return diagrams[:max_count]

def parts_to_markdown(parts, variant=0):
    """议题分区 → Markdown。"""
    L = []
    for i, p in enumerate(parts or [], 1):
        L.append("")
        L.append("## PART %02d %s" % (i, blocks_mod.part_title(p, i)))
        if p.get("note"):
            L.append("")
            L.append("> %s" % p["note"])
        L.extend(blocks_to_markdown(p.get("blocks") or [], variant))
    return L

def render_block_section(b, style="classic", T=_esc, no=1, cls=""):
    """把一个块渲染成 <section>；内容为空返回空串。"""
    fn = _BLOCK_RENDERERS.get(b.get("type"))
    if not fn:
        return ""
    try:
        r = fn(b, T)
    except Exception:
        return ""
    if not r:
        return ""
    html, cnt = r
    if not html:
        return ""
    title = blocks_mod.block_title(b)
    if style == "premium":
        head = '<h2 class="sec"><span class="no">Part %d</span>%s%s</h2>' % (
            no, _esc(title),
            ('<span class="cnt">%s</span>' % _esc(cnt)) if cnt else "")
    elif style == "magazine":
        head = '<h2 class="sec"><span class="no">%d</span>%s%s</h2>' % (
            no, _esc(title),
            ('<span class="cnt">%s</span>' % _esc(cnt)) if cnt else "")
    else:
        head = '<h2 class="sec"><span class="no">%d</span>%s%s</h2>' % (
            no, _esc(title),
            ('<span class="cnt">%s</span>' % _esc(cnt)) if cnt else "")
    return '<section class="blk %s">%s%s</section>' % (cls, head, html)

def render_block_sub(b, style="classic", T=_esc):
    """分区内部的一个块 → 小节（h3 标题 + 内容），不套外层卡片。"""
    fn = _BLOCK_RENDERERS.get(b.get("type"))
    if not fn:
        return ""
    try:
        r = fn(b, T)
    except Exception:
        return ""
    if not r:
        return ""
    html, cnt = r
    if not html:
        return ""
    title = blocks_mod.block_title(b)
    ch = ('<span class="pcnt">%s</span>' % _esc(cnt)) if cnt else ""
    return '<div class="psec"><h3 class="pst">%s%s</h3>%s</div>' % (_esc(title), ch, html)

def render_blocks_document(blocks, style="classic", variant=0, T=_esc, start_no=1):
    """按版式策略 + variant 排布块，输出若干 section 片段。"""
    arr = blocks_mod.arrange(blocks, style, variant)
    out = []
    n = [start_no - 1]

    def emit(b):
        # 指标卡走顶部 KPI 条（不占章节号），和旧版观感一致
        if b.get("type") == "metrics":
            r = _blk_metrics(b, T)
            if r and r[0]:
                out.append(r[0])
            return
        n[0] += 1
        html = render_block_section(b, style=style, T=T, no=n[0])
        if html:
            out.append(html)

    for b in arr["lead"]:
        emit(b)
    for b in arr["body"]:
        emit(b)
    for b in arr["tail"]:
        emit(b)
    return out, arr["density"]

def render_charts(diagrams, numbered=False):
    boxes = []
    for d in (diagrams or []):
        fn = CHART_RENDERERS.get(d.get("type"))
        if not fn:
            continue
        out = fn(d)
        if not out:
            continue
        body, wide = out
        t = d.get("title") or CHART_TITLE.get(d.get("type"), "\u56fe\u8868")
        no = ' data-no="%02d"' % (len(boxes) + 1) if numbered else ""
        boxes.append('<div class="chart %s"><div class="ct"%s><i>%s</i>%s \u00b7 %s</div>'
                     '<div class="cb">%s</div></div>'
                     % (wide, no, CHART_ICON.get(d.get("type"), "\u25c6"),
                        CHART_TITLE.get(d.get("type"), ""), _esc(t), body))
    return boxes

def render_markdown_view(data, transcript_text="", meta_extra="", doc_name=""):
    """纯文本 / Markdown 视图 —— 不做任何图形渲染，一眼看清信息结构。

    用途：快速检查纪要"讲了什么、顺序对不对、缺了什么"，比看渲染图快得多。
    """
    d = normalize(data)
    L = []
    A = L.append
    A("# " + d["title"])
    head = [x for x in (d["meta_date"], d["meeting_type"], meta_extra) if x]
    if head:
        A("> " + " · ".join(head))
    if d["topic"]:
        A("**本次议题**：%s" % d["topic"])
    if d["summary"]:
        A("")
        A(d["summary"])
    tg = tags_to_markdown(d.get("tags"))
    if tg:
        A("")
        for t in tg:
            A(t)
    if d["parts"]:
        L.extend(parts_to_markdown(d["parts"]))
        if d["blocks"]:
            L.extend(blocks_to_markdown(d["blocks"]))
    elif d["blocks"]:
        L.extend(blocks_to_markdown(d["blocks"]))
    else:
        L.extend(_legacy_md_lines(d))
    if d.get("review"):
        A("")
        A("## 综述")
        A("")
        A(d["review"])
    if transcript_text:
        A("")
        A("## 完整转写")
        A("")
        A("```")
        A(transcript_text.strip())
        A("```")

    body = "\n".join(L)
    return ('<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>%s（Markdown）</title><style>%s</style></head><body>'
            '<div class="mdwrap"><pre class="mdview">%s</pre></div></body></html>'
            % (_esc(doc_name or d["title"]), MD_CSS, _esc(body)))

def render_part(part, idx=1, style="classic", T=_esc):
    """一个议题分区 → <section class="blk pblk">。"""
    name = blocks_mod.part_title(part, idx)
    body = []
    for b in part.get("blocks") or []:
        h = render_block_sub(b, style=style, T=T)
        if h:
            body.append(h)
    if not body:
        return ""
    note = ('<div class="pnote">%s</div>' % T(part.get("note"))) if part.get("note") else ""
    return ('<section class="blk pblk"><div class="phd">'
            '<span class="pno">PART %02d</span><span class="pname">%s</span></div>'
            '%s<div class="pbody">%s</div></section>'
            % (idx, _esc(name), note, "".join(body)))

def render_review(review, T=_esc, style="classic"):
    """结尾综述：把整场会的判断收口。"""
    txt = str(review or "").strip()
    if not txt:
        return ""
    paras = [x.strip() for x in txt.split("\n") if x.strip()]
    ps = "".join('<p class="editable">%s</p>' % T(x) for x in paras)
    return ('<section class="blk revblk"><div class="phd">'
            '<span class="pno rv">综述</span><span class="pname">整体判断</span></div>'
            '<div class="btext">%s</div></section>' % ps)

def render_tags(tags, T=_esc):
    """开篇标签行：范围 / 期间 / 考核 …"""
    items = []
    for t in tags or []:
        lab = str((t or {}).get("label") or "").strip()
        val = str((t or {}).get("value") or "").strip()
        if not val and lab:
            val, lab = lab, ""
        if lab and val:
            items.append('<span><b>%s</b>%s</span>' % (T(lab), T(val)))
        elif val:
            v = val
            m = re.split(r"[：:]", val, 1)
            if len(m) == 2 and m[0].strip():
                items.append('<span><b>%s</b>%s</span>' % (T(m[0].strip()), T(m[1].strip())))
            else:
                items.append('<span>%s</span>' % T(v))
    if not items:
        return ""
    return '<div class="mtags">%s</div>' % "".join(items)

def render_todos_gantt(todos):
    """待办 → 甘特式排期图。

    关键：必须能一眼看到「什么时候交」。
    → 顶部时间轴刻度（起止日期）
    → 条上直接写「责任人 · 截止日」
    → 右侧独立一列再写一次完整截止文本
    """
    rows = [t for t in (todos or []) if str(t.get("task") or "").strip()][:10]
    if not rows:
        return ""
    dues = [_parse_due(t.get("deadline")) for t in rows]
    known = [x for x in dues if x is not None]
    if known:
        lo, hi = min(known), max(known)
    else:
        lo, hi = 0, 0
    span = max(hi - lo, 1)

    # ── 时间轴刻度：3-5 个刻度点，两端标日期 ──
    axis = ""
    if known:
        # 刻度去重：跨度小时整数除法会重复，必须跳过相同标签
        n = 4
        ticks, seen = [], set()
        end_lab = _fmt_due_label(hi, "")
        for k in range(n + 1):
            v = lo + span * k // n
            lab = _fmt_due_label(v, "")
            if lab in seen:
                continue
            # 首尾已有两端标注，中间刻度不重复显示
            if (k == 0 and lab == _fmt_due_label(lo, "")) or (k == n and lab == end_lab):
                seen.add(lab)
                continue
            seen.add(lab)
            pos = 2.0 + 68.0 * k / n
            ticks.append('<span class="gax-t" style="left:%.1f%%">%s</span>' % (pos, lab))
        axis = ('<div class="gantt-axis"><span class="gax-l">%s</span>%s'
                '<span class="gax-r">%s</span></div>'
                % (_fmt_due_label(lo, ""), "".join(ticks),
                   _fmt_due_label(hi, "")))

    out = []
    for t, dv in zip(rows, dues):
        pr = (t.get("priority") or "中").strip()
        pr = pr if pr in ("高", "中", "低") else "中"
        if dv is None:
            left, width = 2.0, 30.0
        else:
            left = (dv - lo) / span * 68.0 + 2.0
            width = max(30.0, 34.0 - left * 0.30)
        owner = (t.get("owner") or "").strip()
        due_txt = str(t.get("deadline") or "").strip() or "待定"
        # 条上的标签：优先级 + 责任人 + 截止时间
        # （优先级用文字标注，黑白/单色风格下也能读出高低）
        chip = [pr]
        if owner:
            chip.append(owner)
        chip.append(due_txt)
        label = " · ".join(chip)
        own_html = ('<span class="gown">%s</span>' % _esc(owner)) if owner else ""
        out.append(
            '<div class="grow"><div class="gt"><span class="editable">%s</span>%s</div>'
            '<div class="gtrack"><div class="gbar p-%s" style="left:%.1f%%;width:%.1f%%">'
            '<span class="glabel">%s</span></div></div>'
            '<div class="gdue">%s</div></div>'
            % (_esc(_clip(t.get("task", ""), 30)), own_html, pr, left, width,
               _esc(label), _esc(due_txt)))
    return ('<div class="gantt">%s%s</div>' % (axis, "".join(out)))

def tags_to_markdown(tags):
    out = []
    for t in tags or []:
        lab = str((t or {}).get("label") or "").strip()
        val = str((t or {}).get("value") or "").strip()
        if lab and val:
            out.append("**%s**：%s" % (lab, val))
        elif val:
            out.append(val)
    return out



# 风格 → 骨架前缀（类名前缀 → 各风格的类名序列两两不同）
_SKIN_PREFIX = {
    "classic": "cl", "report": "rp", "analysis": "an", "brief": "bf",
    "apple": "ap", "dark": "dk", "magazine": "mg", "premium": "pm",
    "cyber": "cy", "markdown": "md",
}

# 风格 → 版面顺序（★ styles.py 的 components 清单驱动顺序，见 _skin_order）
_SKIN_ORDER = {
    "classic": ["tldr", "kpi", "decision", "points", "charts", "modules",
                "todo", "risk", "timeline", "agenda", "people", "qa", "quotes",
                "review"],
    "report": ["tags", "kpi", "agenda", "flow", "charts", "table", "qa",
               "groups", "decision", "compare", "todo", "risk", "timeline",
               "people", "review"],
    "analysis": ["kpi", "charts", "compare", "matrix", "flow", "table",
                 "timeline", "decision", "risk", "todo", "people", "agenda",
                 "qa", "quotes", "review"],
    "brief": ["tldr", "kpi", "decision", "todo", "risk", "qa", "agenda",
              "points", "review"],
    "apple": ["tldr", "kpi", "quotes", "qa", "people", "agenda", "compare",
              "timeline", "decision", "todo", "risk", "review"],
    "dark": ["kpi", "charts", "compare", "flow", "matrix", "decision",
             "timeline", "todo", "risk", "qa", "people", "table", "agenda",
             "review"],
    "magazine": ["quotes", "tldr", "qa", "groups", "people", "agenda", "kpi",
                 "decision", "todo", "timeline", "risk", "compare", "review"],
    "premium": ["kpi", "agenda", "flow", "charts", "table", "compare",
                "decision", "timeline", "todo", "risk", "qa", "people",
                "quotes", "review"],
    "cyber": ["kpi", "charts", "compare", "matrix", "flow", "timeline",
              "table", "decision", "todo", "risk", "qa", "people", "agenda",
              "review"],
    "markdown": ["kpi", "decision", "todo", "risk", "agenda", "qa"],
}

# 风格 → 图表数量上限
_SKIN_CHARTS = {
    "classic": 7, "report": 7, "analysis": 10, "brief": 3, "apple": 6,
    "dark": 8, "magazine": 6, "premium": 7, "cyber": 9, "markdown": 0,
}

# 风格 → 组件排布方式（决定组件内部怎么摆）
#   grid   并排卡片网格（默认）
#   stack  竖向堆叠（每条一行）
#   column 单栏大字
#   split  两栏
_SKIN_ARRANGE = {
    "classic": "grid", "report": "split", "analysis": "grid", "brief": "column",
    "apple": "stack", "dark": "grid", "magazine": "split", "premium": "stack",
    "cyber": "grid", "markdown": "stack",
}


def _pfx(style):
    return _SKIN_PREFIX.get(style, "cl")


def _skin_order(style):
    """★ 版面顺序 = styles.py 的 components 清单（真正的驱动，不是装饰）。

    components 里没有的组件不渲染；清单之外的顺序按 _SKIN_ORDER 补齐，
    保证「组件启用情况」和「版面顺序」始终一致。
    """
    base = _SKIN_ORDER.get(style, _SKIN_ORDER["classic"])
    want = styles.style_components(style)
    wantset = set(want)
    out = [k for k in base if k in wantset]
    # 清单里有、但顺序表没有的，追加到 review 之前
    for k in want:
        if k not in out and k not in ("review",):
            out.append(k)
    if "review" in wantset and "review" not in out:
        out.append("review")
    return out


def _skin_arrange(style):
    return _SKIN_ARRANGE.get(style, "grid")


# ---------------------------------------------------------------------------
# 组件的「风格化」包装：class 前缀 + 排布方式
# ---------------------------------------------------------------------------
def _sk_wrap(style, kind, body, title="", cnt="", no=None, extra_cls=""):
    """把组件包进风格专属的 section。

    class = <前缀>-blk <前缀>-<kind> [排布类]
    """
    if not body:
        return ""
    p = _pfx(style)
    arr = _skin_arrange(style)
    cls = "%s-blk %s-%s %s-%s-arr %s" % (p, p, kind, p, arr, extra_cls)
    head = _sk_head(style, kind, title, cnt, no)
    return '<section class="%s">%s%s</section>' % (cls, head, body)


def _sk_head(style, kind, title="", cnt="", no=None):
    """风格化标题栏：每种风格有自己的标题形态。"""
    p = _pfx(style)
    t = title or _CTITLE.get(kind, "")
    if p == "bf":       # brief：大字标题，无图标
        right = ('<span class="%s-cnt">%s</span>' % (p, _esc(cnt))) if cnt else ""
        return ('<div class="%s-head"><h3 class="%s-tit">%s</h3>%s</div>'
                % (p, p, _esc(t), right))
    if p == "ap":       # apple：细线标题，无图标
        right = ('<span class="%s-cnt">%s</span>' % (p, _esc(cnt))) if cnt else ""
        return ('<div class="%s-head"><h3 class="%s-tit">%s</h3>%s</div>'
                % (p, p, _esc(t), right))
    if p == "mg":       # magazine：栏目式编号
        right = ('<span class="%s-cnt">%s</span>' % (p, _esc(cnt))) if cnt else ""
        return ('<div class="%s-head"><span class="%s-no">%s</span>'
                '<h3 class="%s-tit">%s</h3>%s</div>'
                % (p, p, _esc(str(no) if no is not None else "◆"), p, _esc(t), right))
    if p == "pm":       # premium：Part 编号
        right = ('<span class="%s-cnt">%s</span>' % (p, _esc(cnt))) if cnt else ""
        return ('<div class="%s-head"><span class="%s-no">Part %s</span>'
                '<h3 class="%s-tit">%s</h3>%s</div>'
                % (p, p, _esc(str(no) if no is not None else "1"), p, _esc(t), right))
    if p == "cy":       # cyber：等宽编号 + 图标
        right = ('<span class="%s-cnt">%s</span>' % (p, _esc(cnt))) if cnt else ""
        return ('<div class="%s-head"><span class="%s-no">%s</span>%s'
                '<h3 class="%s-tit">%s</h3>%s</div>'
                % (p, p, _esc(str(no) if no is not None else "01"),
                   _icon(kind, 14, "ci-h"), p, _esc(t), right))
    if p == "dk":       # dark：反色条标题
        right = ('<span class="%s-cnt">%s</span>' % (p, _esc(cnt))) if cnt else ""
        return ('<div class="%s-head"><span class="%s-bar"></span>%s'
                '<h3 class="%s-tit">%s</h3>%s</div>'
                % (p, p, _icon(kind, 14, "ci-h"), p, _esc(t), right))
    # classic / report / analysis：图标 + 序号
    left = ""
    if no is not None:
        left = '<span class="%s-no">%s</span>' % (p, _esc(str(no)))
    right = ('<span class="%s-cnt">%s</span>' % (p, _esc(cnt))) if cnt else ""
    return ('<div class="%s-head">%s%s<h3 class="%s-tit">%s</h3>%s</div>'
            % (p, left, _icon(kind, 15, "ci-h"), p, _esc(t), right))


# ---------------------------------------------------------------------------
# 风格化的组件内容（每种风格有自己的内部结构）
# ---------------------------------------------------------------------------
def _sk_kpi(style, d, T):
    """关键指标条：各风格有自己的卡片形态。"""
    ms = [m for m in (d.get("metrics") or []) if isinstance(m, dict)
          and (str(m.get("value") or "").strip() or str(m.get("label") or "").strip())]
    if not ms:
        return ""
    p = _pfx(style)
    cards = []
    for i, m in enumerate(ms[:6]):
        val = str(m.get("value") or "").strip()
        unit = str(m.get("unit") or "").strip()
        lab = str(m.get("label") or "").strip()
        note = str(m.get("note") or "").strip()
        v = ('<span class="%s-v">%s</span>' % (p, _esc(val))) if val else \
            ('<span class="%s-v %s-vempty">—</span>' % (p, p))
        if unit:
            v += '<span class="%s-u">%s</span>' % (p, _esc(unit))
        if p == "an":       # 数据洞察：序号 + 等宽数字
            head = '<span class="%s-idx">%02d</span>' % (p, i + 1)
            body = ('<div class="%s-k">%s</div>%s'
                    % (p, _esc(lab), ('<div class="%s-n">%s</div>' % (p, _esc(note)))
                       if note else ""))
            cards.append('<div class="%s-kpi">%s<div class="%s-vw">%s</div>%s</div>'
                         % (p, head, p, v, body))
        elif p == "bf":     # 精要摘要：紧凑横条
            cards.append('<div class="%s-kpi"><div class="%s-vw">%s</div>'
                         '<div class="%s-k">%s</div></div>' % (p, p, v, p, _esc(lab)))
        elif p == "ap":     # 极简：大字少字
            cards.append('<div class="%s-kpi"><div class="%s-vw">%s</div>'
                         '<div class="%s-k">%s</div></div>' % (p, p, v, p, _esc(lab)))
        elif p == "mg":     # 杂志：栏式
            cards.append('<div class="%s-kpi"><div class="%s-vw">%s</div>'
                         '<div class="%s-k">%s</div>%s</div>'
                         % (p, p, v, p, _esc(lab),
                            ('<div class="%s-n">%s</div>' % (p, _esc(note)))
                            if note else ""))
        elif p == "cy":     # 科技：等宽仪表块
            cards.append('<div class="%s-kpi"><span class="%s-idx">%02d</span>'
                         '<div class="%s-vw">%s</div><div class="%s-k">%s</div></div>'
                         % (p, p, i + 1, p, v, p, _esc(lab)))
        elif p == "dk":     # 深色：强对比块
            cards.append('<div class="%s-kpi"><div class="%s-vw">%s</div>'
                         '<div class="%s-k">%s</div>%s</div>'
                         % (p, p, v, p, _esc(lab),
                            ('<div class="%s-n">%s</div>' % (p, _esc(note)))
                            if note else ""))
        elif p == "pm":     # 高级排版：编号条
            cards.append('<div class="%s-kpi"><span class="%s-idx">M%02d</span>'
                         '<div class="%s-vw">%s</div>'
                         '<div class="%s-k">%s</div></div>'
                         % (p, p, i + 1, p, v, p, _esc(lab)))
        else:               # classic / report：常规卡
            cards.append('<div class="%s-kpi"><div class="%s-vw">%s</div>'
                         '<div class="%s-k">%s</div>%s</div>'
                         % (p, p, v, p, _esc(lab),
                            ('<div class="%s-n">%s</div>' % (p, _esc(note)))
                            if note else ""))
    if not cards:
        return ""
    return '<div class="%s-kpi-row">%s</div>' % (p, "".join(cards))


def _sk_tldr(style, d, T):
    """摘要导语：各风格有自己的导语形态。"""
    topic = str(d.get("topic") or "").strip()
    summary = str(d.get("summary") or "").strip()
    if not topic and not summary:
        return ""
    p = _pfx(style)
    if p == "bf":       # brief：大字导语
        q = '<p class="%s-q">%s</p>' % (p, T(topic)) if topic else ""
        a = '<p class="%s-a">%s</p>' % (p, T(summary)) if summary else ""
        return ('<div class="%s-tldr"><span class="%s-lab">TL;DR</span>%s%s</div>'
                % (p, p, q, a))
    if p == "ap":       # apple：留白大字
        q = '<p class="%s-q">%s</p>' % (p, T(topic)) if topic else ""
        a = '<p class="%s-a">%s</p>' % (p, T(summary)) if summary else ""
        return ('<div class="%s-tldr">%s%s</div>' % (p, q, a))
    if p == "mg":       # magazine：引言体
        q = '<p class="%s-q">%s</p>' % (p, T(topic)) if topic else ""
        a = '<p class="%s-a">%s</p>' % (p, T(summary)) if summary else ""
        return ('<div class="%s-tldr"><span class="%s-rule"></span>%s%s</div>'
                % (p, p, q, a))
    if p == "dk":       # dark：反白导语条
        q = ('<p class="%s-q">%s</p>' % (p, T(topic))) if topic else ""
        a = ('<p class="%s-a">%s</p>' % (p, T(summary))) if summary else ""
        return ('<div class="%s-tldr"><div class="%s-lab">%s<span>核心结论</span></div>'
                '%s%s</div>' % (p, p, _icon("star", 13, "ci-h"), q, a))
    q = ('<p class="%s-q">%s</p>' % (p, T(topic))) if topic else ""
    a = ('<p class="%s-a">%s</p>' % (p, T(summary))) if summary else ""
    return ('<div class="%s-tldr"><div class="%s-lab">%s<span>核心结论</span></div>'
            '%s%s</div>' % (p, p, _icon("star", 13, "ci-h"), q, a))


def _sk_text(style, d, T):
    """★ 文字正文块（叙述性内容）—— 按风格前缀渲染。

    ★ 2026-12-05 新增：之前 text 块没有渲染分支，导致所有叙述性正文丢失
      （外部导入的微信纪要里「核心卖点」「策略分析」等大段内容都不显示）。
    """
    p = _pfx(style)
    items = _block_items(d, "text")
    out = []
    for it in items:
        if isinstance(it, dict):
            head = str(it.get("title") or it.get("heading") or "").strip()
            body = it.get("body") or it.get("text") or it.get("content") or ""
            note = str(it.get("note") or "").strip()
            paras = []
            if isinstance(body, str):
                paras = [x.strip() for x in body.split("\n") if x.strip()]
            elif isinstance(body, list):
                paras = [str(x).strip() for x in body if str(x).strip()]
            elif body:
                paras = [str(body).strip()]
            if not head and not paras:
                continue
            seg = []
            if head:
                seg.append('<div class="%s-tx-h">%s</div>' % (p, T(head)))
            for x in paras:
                seg.append('<p class="%s-tx-p editable">%s</p>' % (p, T(x)))
            if note:
                seg.append('<div class="%s-tx-n">%s</div>' % (p, T(note)))
            if seg:
                out.append('<div class="%s-tx">%s</div>' % (p, "".join(seg)))
        else:
            txt = str(it).strip()
            if txt:
                out.append('<p class="%s-tx-p editable">%s</p>' % (p, T(txt)))
    if not out:
        return ""
    return '<div class="%s-text">%s</div>' % (p, "".join(out))


def _sk_component(style, kind, d, T, no=None):
    """★ 主入口：按风格渲染一个组件（结构因风格而异）。"""
    if not _has_component_data(d, kind):
        return ""
    p = _pfx(style)
    body = ""
    title = _block_title(d, kind)
    cnt = _cmp_count(d, kind)

    if kind == "kpi":
        body = _sk_kpi(style, d, T)
        title = title or _CTITLE["kpi"]
    elif kind == "text":
        # ★ 文字正文：按块的标题 + 段落渲染，套上风格前缀
        body = _sk_text(style, d, T)
        title = ""
    elif kind == "tldr":
        body = _sk_tldr(style, d, T)
        title = title or _CTITLE["tldr"]
    elif kind == "decision":
        body = _cmp_decision(d, T).replace('class="cmp-dec-grid"',
                                           'class="%s-dec-grid"' % p) \
            .replace('class="cmp-dec"', 'class="%s-dec"' % p) \
            .replace('class="dc-mark"', 'class="%s-dc-mark"' % p) \
            .replace('class="dc-body"', 'class="%s-dc-body"' % p) \
            .replace('class="dc-t ', 'class="%s-dc-t ' % p) \
            .replace('class="dc-meta"', 'class="%s-dc-meta"' % p) \
            .replace('class="dm"', 'class="%s-dm"' % p) \
            .replace('class="dl"', 'class="%s-dl"' % p)
    elif kind == "todo":
        body = _cmp_todo(d, T).replace('class="cmp-todo-grid"',
                                       'class="%s-todo-grid"' % p) \
            .replace('class="cmp-todo"', 'class="%s-todo"' % p) \
            .replace('class="tt ', 'class="%s-tt ' % p) \
            .replace('class="tm-row"', 'class="%s-tm-row"' % p) \
            .replace('class="tm"', 'class="%s-tm"' % p) \
            .replace('class="pri p-', 'class="%s-pri p-' % p)
    elif kind == "timeline":
        body = _cmp_timeline(d, T).replace('class="cmp-timeline"',
                                            'class="%s-timeline"' % p) \
            .replace('class="tl-i"', 'class="%s-tl-i"' % p) \
            .replace('class="tl-dot"', 'class="%s-tl-dot"' % p) \
            .replace('class="tl-when"', 'class="%s-tl-when"' % p) \
            .replace('class="tl-what"', 'class="%s-tl-what"' % p) \
            .replace('class="tl-ms ', 'class="%s-tl-ms ' % p) \
            .replace('class="tl-meta"', 'class="%s-tl-meta"' % p)
    elif kind == "compare":
        body = _cmp_compare(d, T).replace('class="cmp-cmp"', 'class="%s-cmp"' % p) \
            .replace('class="cmp-matrix"', 'class="%s-matrix"' % p) \
            .replace('class="cmp-side s-', 'class="%s-side s-' % p) \
            .replace('class="s-tag"', 'class="%s-s-tag"' % p) \
            .replace('class="s-name"', 'class="%s-s-name"' % p) \
            .replace('class="s-list"', 'class="%s-s-list"' % p)
    elif kind == "matrix":
        body = _cmp_matrix(d, T).replace('class="cmp-matrix-grid"',
                                          'class="%s-matrix-grid"' % p) \
            .replace('class="mx-c"', 'class="%s-mx-c"' % p) \
            .replace('class="mx-q"', 'class="%s-mx-q"' % p) \
            .replace('class="mx-list"', 'class="%s-mx-list"' % p)
    elif kind == "flow":
        body = _cmp_flow(d, T).replace('class="cmp-flow"', 'class="%s-flow"' % p) \
            .replace('class="fc-n"', 'class="%s-fc-n"' % p) \
            .replace('class="fc-i"', 'class="%s-fc-i"' % p) \
            .replace('class="fc-t ', 'class="%s-fc-t ' % p)
    elif kind == "risk":
        body = _cmp_risk(d, T).replace('class="cmp-risk"', 'class="%s-risk"' % p) \
            .replace('class="rk-i', 'class="%s-rk-i' % p) \
            .replace('class="rk-ic"', 'class="%s-rk-ic"' % p) \
            .replace('class="rk-b"', 'class="%s-rk-b"' % p) \
            .replace('class="rk-t ', 'class="%s-rk-t ' % p) \
            .replace('class="rk-m"', 'class="%s-rk-m"' % p) \
            .replace('class="rv lv-', 'class="%s-rv lv-' % p) \
            .replace('class="ro"', 'class="%s-ro"' % p)
    elif kind == "qa":
        body = _cmp_qa(d, T).replace('class="cmp-qa"', 'class="%s-qa"' % p) \
            .replace('class="qa-i"', 'class="%s-qa-i"' % p) \
            .replace('class="qa-row q"', 'class="%s-qa-row %s-q"' % (p, p)) \
            .replace('class="qa-row a"', 'class="%s-qa-row %s-a"' % (p, p)) \
            .replace('class="q-tag"', 'class="%s-q-tag"' % p) \
            .replace('class="q-b"', 'class="%s-q-b"' % p) \
            .replace('class="q-t ', 'class="%s-q-t ' % p) \
            .replace('class="q-who"', 'class="%s-q-who"' % p)
    elif kind == "quotes":
        body = _cmp_quotes(d, T).replace('class="cmp-quotes"', 'class="%s-quotes"' % p) \
            .replace('class="cmp-quote"', 'class="%s-quote"' % p)
    elif kind == "agenda":
        body = _cmp_agenda(d, T).replace('class="cmp-agenda"', 'class="%s-agenda"' % p) \
            .replace('class="ag-i"', 'class="%s-ag-i"' % p) \
            .replace('class="ag-n"', 'class="%s-ag-n"' % p) \
            .replace('class="ag-b"', 'class="%s-ag-b"' % p) \
            .replace('class="ag-t ', 'class="%s-ag-t ' % p) \
            .replace('class="ag-r ', 'class="%s-ag-r ' % p) \
            .replace('class="ag-o"', 'class="%s-ag-o"' % p)
    elif kind == "people":
        body = _cmp_people(d, T).replace('class="cmp-people"', 'class="%s-people"' % p) \
            .replace('class="pp-i"', 'class="%s-pp-i"' % p) \
            .replace('class="pp-av"', 'class="%s-pp-av"' % p) \
            .replace('class="pp-nm"', 'class="%s-pp-nm"' % p) \
            .replace('class="pp-r"', 'class="%s-pp-r"' % p) \
            .replace('class="pp-s"', 'class="%s-pp-s"' % p)
    elif kind == "table":
        body = _cmp_table(d, T).replace('class="cmp-tables"', 'class="%s-tables"' % p) \
            .replace('class="cmp-table"', 'class="%s-table"' % p)
    elif kind == "steps":
        body = _cmp_steps(d, T).replace('class="cmp-steps"', 'class="%s-steps"' % p) \
            .replace('class="sp-i"', 'class="%s-sp-i"' % p) \
            .replace('class="sp-t ', 'class="%s-sp-t ' % p)
    elif kind == "groups":
        body = _cmp_groups(d, T).replace('class="cmp-groups"', 'class="%s-groups"' % p) \
            .replace('class="gp-c"', 'class="%s-gp-c"' % p) \
            .replace('class="gp-n"', 'class="%s-gp-n"' % p) \
            .replace('class="gp-l"', 'class="%s-gp-l"' % p)
    elif kind == "callout":
        body = _cmp_callout(d, T).replace('class="cmp-callout"', 'class="%s-callout"' % p) \
            .replace('class="co-i ', 'class="%s-co-i ' % p)
    else:
        return ""

    if not body:
        return ""
    # kpi / tldr 是「开篇块」→ 不套 section，只出内容
    if kind in ("kpi", "tldr"):
        return body
    return _sk_wrap(style, kind, body, title=title, cnt=cnt, no=no)


def _sk_points(style, d, T):
    """重点信息：各风格形态不同。"""
    kps = [str(k).strip() for k in (d.get("key_points") or []) if str(k).strip()]
    if not kps:
        return ""
    p = _pfx(style)
    if p == "an":       # 数据洞察：一行标签条
        chips = "".join('<span class="%s-chip">%s</span>' % (p, T(k)) for k in kps[:8])
        body = '<div class="%s-chips">%s</div>' % (p, chips)
    elif p == "pm":     # 高级排版：胶囊
        chips = "".join('<span class="%s-chip">%s</span>' % (p, T(k)) for k in kps[:8])
        body = '<div class="%s-chips">%s</div>' % (p, chips)
    elif p == "bf":     # 精要摘要：大字段落
        body = ('<div class="%s-points">%s</div>'
                % (p, "".join('<p class="%s-pt">%s</p>' % (p, T(k)) for k in kps)))
    elif p == "mg":     # 杂志：编号栏
        lis = "".join('<li class="%s-pt-i"><span class="%s-pt-n">%02d</span>'
                      '<span class="%s-pt-t">%s</span></li>'
                      % (p, p, i, p, T(k)) for i, k in enumerate(kps, 1))
        body = '<ol class="%s-points">%s</ol>' % (p, lis)
    elif p == "ap":     # 极简：细线列表
        lis = "".join('<li class="%s-pt-i">%s</li>' % (p, T(k)) for k in kps)
        body = '<ul class="%s-points">%s</ul>' % (p, lis)
    elif p == "cy":     # 科技：等宽标签
        chips = "".join('<span class="%s-chip">%s</span>' % (p, T(k)) for k in kps[:8])
        body = '<div class="%s-chips">%s</div>' % (p, chips)
    elif p == "rp":     # 汇报：短横线清单
        lis = "".join('<div class="%s-pt-i">%s</div>' % (p, T(k)) for k in kps)
        body = '<div class="%s-points">%s</div>' % (p, lis)
    else:               # classic / dark：卡片
        lis = "".join('<div class="%s-pt-i">%s</div>' % (p, T(k)) for k in kps)
        body = '<div class="%s-points">%s</div>' % (p, lis)
    return _sk_wrap(style, "points", body, title=_CTITLE.get("points", "重点信息"),
                    cnt="%d 条" % len(kps))


def _sk_modules(style, d, T):
    """模块明细。"""
    mods = []
    for m in (d.get("modules") or []):
        if not isinstance(m, dict):
            continue
        items = [str(x).strip() for x in (m.get("items") or []) if str(x).strip()]
        if not items:
            continue
        mods.append((str(m.get("name") or "").strip(), items))
    if not mods:
        return ""
    p = _pfx(style)
    if p == "bf":
        body = []
        for nm, items in mods:
            body.append('<h4 class="%s-mod-h">%s</h4>' % (p, _esc(nm)))
            body.append('<div class="%s-mod-b">%s</div>'
                        % (p, "".join('<p class="%s-mod-i">%s</p>' % (p, T(x))
                                      for x in items)))
        body = "".join(body)
    elif p == "mg":
        body = "".join('<div class="%s-mod"><div class="%s-mod-h">%s</div>'
                       '<ul class="%s-mod-l">%s</ul></div>'
                       % (p, p, _esc(nm),
                          "".join('<li>%s</li>' % T(x) for x in items))
                       for nm, items in mods)
    elif p == "pm":
        body = "".join('<div class="%s-mod"><div class="%s-mod-h">'
                       '<span class="%s-mod-n">M%02d</span>%s</div>'
                       '<ul class="%s-mod-l">%s</ul></div>'
                       % (p, p, p, i, _esc(nm),
                          "".join('<li>%s</li>' % T(x) for x in items))
                       for i, (nm, items) in enumerate(mods, 1))
    else:
        body = "".join('<div class="%s-mod"><div class="%s-mod-h">%s</div>'
                       '<ul class="%s-mod-l">%s</ul></div>'
                       % (p, p, _esc(nm),
                          "".join('<li>%s</li>' % T(x) for x in items))
                       for nm, items in mods)
    return _sk_wrap(style, "modules", body, title="分模块详情",
                    cnt="%d 块" % len(mods))


def _sk_charts(style, d, T):
    """图表区。"""
    mx = _SKIN_CHARTS.get(style, 7)
    if not mx:
        return ""
    boxes = render_charts(derive_diagrams(d, max_count=mx))
    if not boxes:
        return ""
    p = _pfx(style)
    numbered = style in ("analysis", "cyber")
    if numbered:
        inner = "".join(render_charts(derive_diagrams(d, max_count=mx), numbered=True))
    else:
        inner = "".join(boxes)
    if style in ("analysis", "cyber"):
        # 图表直接铺在版面上（不套 section）
        return '<div class="%s-charts">%s</div>' % (p, inner)
    return _sk_wrap(style, "charts", '<div class="%s-charts">%s</div>' % (p, inner),
                    title="可视化", cnt="%d 张" % len(boxes))


def _sk_review(style, d, T):
    """综述。"""
    txt = str(d.get("review") or "").strip()
    if not txt:
        return ""
    p = _pfx(style)
    paras = [x.strip() for x in txt.split("\n") if x.strip()]
    ps = "".join('<p class="%s-rv-p">%s</p>' % (p, T(x)) for x in paras)
    body = '<div class="%s-review">%s</div>' % (p, ps)
    return _sk_wrap(style, "review", body, title="整体判断", cnt="")


def _sk_tags(style, d, T):
    """标签行。"""
    items = []
    for t in (d.get("tags") or []):
        lab = str((t or {}).get("label") or "").strip()
        val = str((t or {}).get("value") or "").strip()
        if not val and lab:
            val, lab = lab, ""
        if lab and val:
            items.append('<span class="%s-tag"><b>%s</b>%s</span>'
                         % (_pfx(style), T(lab), T(val)))
        elif val:
            m = re.split(r"[：:]", val, 1)
            if len(m) == 2 and m[0].strip():
                items.append('<span class="%s-tag"><b>%s</b>%s</span>'
                             % (_pfx(style), T(m[0].strip()), T(m[1].strip())))
            else:
                items.append('<span class="%s-tag">%s</span>' % (_pfx(style), T(val)))
    if not items:
        return ""
    return '<div class="%s-tags">%s</div>' % (_pfx(style), "".join(items))


def compose_document(d, style="classic", variant=0, T=_esc, has_blocks=False):
    """★ 按风格骨架渲染整篇纪要（不含 <html> 外壳）。

    渲染顺序由 styles.py 的 components 清单驱动（_skin_order）。
    """
    out = []
    sec = [0]

    def no():
        sec[0] += 1
        return sec[0]

    for kind in _skin_order(style):
        if kind == "points":
            h = _sk_points(style, d, T)
        elif kind == "modules":
            h = _sk_modules(style, d, T)
        elif kind == "charts":
            h = _sk_charts(style, d, T)
        elif kind == "review":
            h = _sk_review(style, d, T)
        elif kind == "tags":
            h = _sk_tags(style, d, T)
        elif kind in ("kpi", "tldr"):
            h = _sk_component(style, kind, d, T, no=None)
        else:
            h = _sk_component(style, kind, d, T, no=no())
        if h:
            out.append(h)
    return out


def _promote_blocks_to_components(d):
    """把「块」提升成组件层的数据源。

    块是内容，组件是表达。同一份块换风格 → 组件层重新摆 → 视觉语言不同。
    这里做的是「让组件层能看见块里的内容」，具体怎么摆由风格骨架决定。
    """
    blocks = d.get("blocks") or []
    if not blocks:
        return
    have = set(b.get("type") for b in blocks)

    # metrics 块 → d["metrics"]
    if "metrics" in have and not d.get("metrics"):
        ms = []
        for b in blocks:
            if b.get("type") != "metrics":
                continue
            for m in (b.get("items") or []):
                if isinstance(m, dict):
                    ms.append(m)
        if ms:
            d["metrics"] = ms

    # points 块 → d["key_points"]
    if "points" in have and not d.get("key_points"):
        kps = []
        for b in blocks:
            if b.get("type") != "points":
                continue
            for it in (b.get("items") or []):
                s = blocks_mod._item_text(it)
                if s:
                    kps.append(s)
        if kps:
            d["key_points"] = kps

    # decision 块 → d["decisions"]
    if "decision" in have and not d.get("decisions"):
        ds = []
        for b in blocks:
            if b.get("type") != "decision":
                continue
            for x in (b.get("items") or []):
                if isinstance(x, dict):
                    c = str(x.get("content") or x.get("text") or "").strip()
                    if c:
                        ds.append({"content": c,
                                   "owner": str(x.get("owner") or "").strip(),
                                   "condition": str(x.get("condition") or
                                                   x.get("note") or "").strip()})
                else:
                    c = blocks_mod._item_text(x)
                    if c:
                        ds.append({"content": c, "owner": "", "condition": ""})
        if ds:
            d["decisions"] = ds

    # todo / gantt 块 → d["todos"]
    if ("todo" in have or "gantt" in have) and not d.get("todos"):
        ts = []
        for b in blocks:
            if b.get("type") not in ("todo", "gantt"):
                continue
            for x in (b.get("items") or []):
                if isinstance(x, dict):
                    tk = str(x.get("task") or x.get("text") or "").strip()
                    if tk:
                        ts.append({"task": tk,
                                   "owner": str(x.get("owner") or "").strip(),
                                   "deadline": str(x.get("deadline") or
                                                   x.get("due") or "").strip(),
                                   "priority": str(x.get("priority") or "中").strip()})
                else:
                    tk = blocks_mod._item_text(x)
                    if tk:
                        ts.append({"task": tk, "owner": "", "deadline": "",
                                   "priority": "中"})
        if ts:
            d["todos"] = ts

    # risk 块 → d["risks"]
    if "risk" in have and not d.get("risks"):
        rs = []
        for b in blocks:
            if b.get("type") != "risk":
                continue
            for x in (b.get("items") or []):
                if isinstance(x, dict):
                    s = str(x.get("text") or x.get("risk") or "").strip()
                    if s:
                        rs.append({"text": s,
                                   "level": str(x.get("level") or "").strip(),
                                   "owner": str(x.get("owner") or "").strip()})
                else:
                    s = blocks_mod._item_text(x)
                    if s:
                        rs.append({"text": s, "level": "", "owner": ""})
        if rs:
            d["risks"] = rs

    # timeline 块 → d["timeline"]
    if "timeline" in have and not d.get("timeline"):
        tl = []
        for b in blocks:
            if b.get("type") != "timeline":
                continue
            for x in (b.get("items") or []):
                if isinstance(x, dict):
                    dt = str(x.get("date") or "").strip()
                    ms = str(x.get("label") or x.get("milestone") or
                             x.get("text") or "").strip()
                    if dt or ms:
                        tl.append({"date": dt, "milestone": ms,
                                   "owner": str(x.get("owner") or
                                               x.get("speaker") or "").strip()})
                else:
                    s = blocks_mod._item_text(x)
                    if s:
                        tl.append({"date": "", "milestone": s, "owner": ""})
        if tl:
            d["timeline"] = tl

    # groups 块 → d["modules"]
    if "groups" in have and not d.get("modules"):
        ms = []
        for b in blocks:
            if b.get("type") != "groups":
                continue
            for g in (b.get("items") or []):
                if not isinstance(g, dict):
                    continue
                nm = str(g.get("name") or "").strip()
                its = [str(x).strip() for x in (g.get("items") or [])
                       if str(x).strip()]
                if nm and its:
                    ms.append({"name": nm, "items": its})
        if ms:
            d["modules"] = ms

    # chart 块 → d["diagrams"]
    if "chart" in have and not d.get("diagrams"):
        dgs = []
        for b in blocks:
            if b.get("type") != "chart":
                continue
            dg = blocks_mod.chart_payload(b)
            if dg.get("type"):
                dgs.append(dg)
        if dgs:
            d["diagrams"] = dgs

def _footer():
    """页脚（所有风格统一）。"""
    return ('<footer class="ft">本机离线生成 · 可直接点击编辑'
            ' · 导出 HTML / 打印存 PDF</footer>')


# 各风格的抬头副标题（kicker）
_KICKER = {
    "classic": "MEETING NOTES",
    "report": "MEETING REPORT",
    "analysis": "DATA INSIGHT",
    "brief": "EXECUTIVE BRIEF",
    "apple": "MEETING NOTES",
    "dark": "MEETING NOTES",
    "magazine": "THE MEETING",
    "premium": "MINUTES",
    "cyber": "MEETING LOG",
    "markdown": "MEETING NOTES",
}

# 各风格的抬头图标（v5-icons.js key）
_HEAD_ICON = {
    "classic": "clipboard", "report": "clipboardcheck", "analysis": "chartbar",
    "brief": "pen", "apple": "sparkle", "dark": "moon", "magazine": "books",
    "premium": "crystal", "cyber": "wand", "markdown": "notebook",
}


def _render_head(d, meta, style):
    """抬头：各风格有自己的形态（图标 + kicker + 标题 + 元信息条）。"""
    kick = _KICKER.get(style, "MEETING NOTES")
    ic = _HEAD_ICON.get(style, "clipboard")
    meta_h = ""
    if meta:
        meta_h = ('<div class="metabar">%s</div>'
                  % "".join('<span class="mb">%s</span>' % _esc(m) for m in meta))
    return ('<header class="hd hd-%s"><div class="hd-top">%s<span class="kicker">%s</span>'
            '</div><h1 class="editable">%s</h1>%s</header>'
            % (_esc(style), _icon(ic, 16, "ci-h"), _esc(kick),
               _esc(d["title"]), meta_h))


def _render_enterprise(d, parts, meta_extra, doc_name, transcript_text="", variant=0):
    """★ 企业纪要（★ 复刻微信会议录音纪要的浅色版式）

    ★ 与其它风格的区别：
      · 抬头是 hero（★ 不是深色 banner）
      · 议题分区是 part（★ 编号 + 小标）
      · 块里的「流程 / 对比 / 矩阵 / 数值 / 时间轴」→ ★ **画成 SVG 示意图**
        （★ 这就是用户说的「示意图、图表层次感」）
    """
    T = _esc
    p = []
    p.append('<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">')
    p.append('<meta name="viewport" content="width=device-width,initial-scale=1">')
    p.append("<title>%s</title>" % T(doc_name or d.get("title") or "会议纪要"))
    density = blocks_mod.arrange(d.get("blocks") or [], "enterprise", variant)["density"]
    p.append("<style>%s</style></head>" % (CSS + style_css.get_css("enterprise")))
    p.append('<body class="vd-enterprise vd-%s">' % density)
    p.append('<div class="tb"><div class="tbbtns">'
             '<button id="editBtn" onclick="setEdit(!document.body.classList'
             '.contains(\'editing\'))">%s<span>\u7f16\u8f91</span></button>'
             '<button id="saveBtn" onclick="saveAndSync()">%s<span>\u4fdd\u5b58\u5e76\u540c\u6b65</span></button>'
             '<button onclick="exportHtml()">%s<span>HTML</span></button>'
             '<button onclick="printPdf()">%s<span>PDF</span></button></div>'
             '<button id="tbToggle" onclick="this.parentNode.classList.toggle(\'open\')" '
             'title="\u7f16\u8f91 / \u5bfc\u51fa">%s</button></div>'
             % (_icon("pen", 14), _icon("check", 14), _icon("download", 14),
                _icon("file", 14), _icon("menu", 15)))
    p.append('<div class="wrap">')

    # ── ① hero 抬头 ──
    meta = []
    if d.get("meta_date"):
        meta.append(d["meta_date"])
    if d.get("meeting_type"):
        meta.append(d["meeting_type"])
    for bit in str(meta_extra or "").split("\u00b7"):
        if bit.strip():
            meta.append(bit.strip())
    sub = d.get("topic") or d.get("summary") or ""
    p.append(ent.hero_html(d, meta, sub))

    # ── ② 全局块 + 议题分区 ──
    def _blocks_html(blks):
        """块 → 企业版 HTML（★ 图块优先画成 SVG 示意图）。"""
        out = []
        for b in blks or []:
            svg, cap = ent.block_to_svg(b)
            if svg:
                out.append('<div class="card">%s</div>'
                           % ent.figure_html(svg, cap or b.get("title") or ""))
                continue
            bt = str(b.get("type") or "")
            # 指标块 → KPI 条
            if bt == "metrics":
                items = []
                for it in (b.get("items") or b.get("data") or []):
                    if isinstance(it, dict):
                        items.append({"label": it.get("label") or it.get("name") or "",
                                      "value": it.get("value") or it.get("v") or "",
                                      "sub": it.get("note") or it.get("unit") or "",
                                      "state": it.get("state") or ""})
                k = ent.kpi_html(items)
                if k:
                    out.append(k)
                continue
            # 要点 → 清单
            if bt == "points":
                items = []
                for it in (b.get("items") or b.get("data") or []):
                    if isinstance(it, dict):
                        items.append({"text": it.get("text") or it.get("title") or "",
                                      "state": it.get("state") or "",
                                      "strong": it.get("strong") or ""})
                    else:
                        items.append({"text": str(it)})
                c = ent.ck_html(items)
                if c:
                    out.append('<div class="card">%s</div>' % c)
                continue
            # 其它块 → 沿用既有渲染（★ 套进 card 容器）
            sub_h = render_block_sub(b, style="enterprise", T=T)
            if sub_h:
                out.append('<div class="card">%s</div>' % sub_h)
        return "".join(out)

    if d.get("blocks"):
        gh = _blocks_html(d["blocks"])
        if gh:
            p.append('<section class="part">%s</section>' % gh)

    for i, part in enumerate(blocks_mod.arrange_parts(parts, "enterprise", variant), 1):
        inner = _blocks_html(part.get("blocks") or [])
        ph = ent.part_html(i, blocks_mod.part_title(part, i), part.get("note") or "", inner)
        if ph:
            p.append(ph)

    # ── ③ 综述 / 洞察 ──
    rv = render_review(d.get("review"), T, "enterprise")
    if rv:
        p.append(rv)

    p.append(_footer())
    p.append("</div>")
    p.append(JS.replace("%DOCNAME%", _json_str(doc_name or d.get("title") or "")))
    p.append("</body></html>")
    return "".join(p)


def render_minutes(data, transcript_text="", meta_extra="", doc_name="", style="classic",
                   variant=0):
    d = normalize(data)
    segs = data.get("_segments") or []
    style = styles.get_style(style)
    if style == "markdown":
        return render_markdown_view(d, transcript_text, meta_extra, doc_name)
    # 「精要摘要」版式对重点内容加粗高亮
    T = _hl if style == "brief" else _esc
    has_blocks = bool(d.get("blocks"))
    parts = d.get("parts") or []
    p = []
    p.append('<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">')
    p.append('<meta name="viewport" content="width=device-width,initial-scale=1">')
    p.append("<title>%s</title>" % _esc(doc_name or d["title"]))
    density = blocks_mod.arrange(d.get("blocks") or [], style, variant)["density"]
    # body class 同时带「风格」和「密度」：
    #   vd-<style>  → 各风格的视觉语言选择器（body.vd-classic .xxx）
    #   vd-<density>→ 版面微扰的密度（comfort / compact / roomy）
    p.append("<style>%s</style></head><body class=\"vd-%s vd-%s\">"
             % (CSS + style_css.get_css(style), style, density))
    p.append('<div class="tb"><div class="tbbtns">'
             '<button id="editBtn" onclick="setEdit(!document.body.classList'
             '.contains(\'editing\'))">%s<span>\u7f16\u8f91</span></button>'
             '<button id="saveBtn" onclick="saveAndSync()">%s<span>\u4fdd\u5b58\u5e76\u540c\u6b65</span></button>'
             '<button onclick="exportHtml()">%s<span>HTML</span></button>'
             '<button onclick="printPdf()">%s<span>PDF</span></button></div>'
             '<button id="tbToggle" onclick="this.parentNode.classList.toggle(\'open\')" '
             'title="\u7f16\u8f91 / \u5bfc\u51fa">%s</button></div>'
             % (_icon("pen", 14), _icon("check", 14), _icon("download", 14),
                _icon("file", 14), _icon("menu", 15)))
    p.append('<div class="wrap">')

    meta = []
    if d["meta_date"]:
        meta.append(d["meta_date"])
    if d["meeting_type"]:
        meta.append(d["meeting_type"])
    for bit in str(meta_extra or "").split("\u00b7"):
        if bit.strip():
            meta.append(bit.strip())
    p.append('<header class="hd"><div class="kicker">MEETING NOTES</div>'
             '<h1 class="editable">%s</h1>' % _esc(d["title"]))
    if meta:
        p.append('<div class="metabar">%s</div>'
                 % "".join("<span>%s</span>" % _esc(m) for m in meta))
    p.append("</header>")

    for note in (data.get("_notes") or []):
        p.append('<div class="notice">%s</div>' % _esc(note))

    sec = [0]

    def no():
        sec[0] += 1
        return sec[0]

    # ★★ 风格编排管线：版面顺序由 styles.py 的 components + _LAYOUTS 决定 ★★
    #    同一份数据，不同风格 → 完全不同的版面与视觉语言。

    # ★★ 2026-12-06 企业纪要（★ 复刻微信会议录音纪要的浅色版式）
    #   · hero 抬头（eyebrow + h1 + 摘要 + 标签行）
    #   · part 分区（编号 + 小标 + h2 + 细分隔线）
    #   · figure 示意图（★ 手写 SVG：流程链 / 对垒 / 矩阵 / 条形 / 时间轴）
    if style == "enterprise":
        return _render_enterprise(d, parts, meta_extra, doc_name, transcript_text, variant)

    # 汇报分页：内容重新编排成「页」，每页 = 标题 + 图/文（保留原有分页逻辑）
    if style == "report":
        if parts:
            p.extend(_render_report_parts(parts, d, meta_extra, style, variant, T))
        elif has_blocks:
            p.extend(_render_report_pages_blocks(d, meta_extra, no, segs, transcript_text,
                                                 T, style, variant))
        else:
            p.extend(_render_report_pages(d, meta_extra, no, segs, transcript_text, T, style))
        p.append(_footer())
        p.append("</div>")
        p.append(JS.replace("%DOCNAME%", _json_str(doc_name or d["title"])))
        p.append("</body></html>")
        return "".join(p)

    # 议题分区（PART）：顶层是议题，内部才是块
    if parts:
        tag_html = render_tags(d.get("tags"), T)
        if tag_html:
            p.append(tag_html)
        # ★ ★ ★ 2026-12-10 修 bug：★ ★ ★
        #   —— 「开篇块（核心结论 / 关键指标）」原来用 p.insert(0/1, ...) 插到**文档最前面**，
        #   —— 而 p[0] 是 `<!DOCTYPE html><html><head><meta charset=...>`，
        #   ——   ⇒ 这段 HTML 被塞进了 **<head> 里**（还在 <style> 之前）★★ ★ ★
        #   —— 后果：① 浏览器把 <head> 里的 div 提到 <body> 顶部 → **跑到 .wrap 之外**
        #   ——       ⇒ 「前两行（核心结论/关键指标）」宽度 = 视口宽（实测 1408px），
        #   ——          而后面的行是 .wrap 内的 1140px ⇒ ★ ★ ★ **用户说的「前两行更宽」** ★ ★ ★
        #   ——       ② 样式还没加载 ⇒ 未套用 .cmp-tldr / .cmp-kpi 的版式
        #   —— 修法：★ ★ ★ 记录「正文内容的起始下标」，★ ★ ★ 把开篇块插到**正文里**，
        #   ——       ★ ★ ★ 而不是插到 p[0] ★ ★ ★
        _lead_at = len(p)          # ★ ★ ★ 正文起点（tag 之后 / 没 tag 就是 wrap 之后）★★ ★ ★
        if d["blocks"]:
            secs, _dn = render_blocks_document(
                d["blocks"], style=style, variant=variant, T=T, start_no=1)
            p.extend(secs)
        for i, part in enumerate(blocks_mod.arrange_parts(parts, style, variant), 1):
            ph = render_part(part, i, style=style, T=T)
            if ph:
                p.append(ph)
        # 分区之外的高级组件（导语 / 指标条）
        lead = []
        for item in _skin_order(style):
            if isinstance(item, tuple):
                continue
            if item in ("kpi", "tldr"):
                h = render_component(item, d, T=T)
                if h:
                    lead.append(h)
        # ★ ★ ★ 插回正文起点 ★ ★ ★（★ 原代码是 p.insert(0/1) → 落进 <head> ★）
        for off, h in enumerate(reversed(lead)):
            p.insert(_lead_at + off, h)
        # ★★ 2026-12-05 修 bug：legacy 路径（没有 blocks 的旧纪要）**漏掉了图表**
        #   → 用户看到「有高级展示的样式」里一个图表都没有。
        #   → 这里把 diagrams 渲染成图表框插进正文（组件之后、评价之前）。
        _ch = render_charts(derive_diagrams(d, max_count=_CHART_MAX.get(style, 7)))
        if _ch:
            p.append('<div class="charts">%s</div>' % "".join(_ch))
        rv = render_review(d.get("review"), T, style)
        if rv:
            p.append(rv)
        p.append(_footer())
        p.append("</div>")
        p.append(JS.replace("%DOCNAME%", _json_str(doc_name or d["title"])))
        p.append("</body></html>")
        return "".join(p)

    # ★ 内容由「块」决定：块的内容汇入组件层，由风格骨架排布
    if has_blocks:
        # 块里还没有对应组件类型的块 → 先把块提升成组件数据
        _promote_blocks_to_components(d)
        p.extend(compose_document(d, style=style, variant=variant, T=T,
                                   has_blocks=True))
        p.append(_footer())
        p.append("</div>")
        p.append(JS.replace("%DOCNAME%", _json_str(doc_name or d["title"])))
        p.append("</body></html>")
        return "".join(p)

    # ★ 标准管线：完全由「风格编排」驱动
    p.extend(compose_document(d, style=style, variant=variant, T=T,
                               has_blocks=has_blocks))
    p.append(_footer())
    p.append("</div>")
    p.append(JS.replace("%DOCNAME%", _json_str(doc_name or d["title"])))
    p.append("</body></html>")
    return "".join(p)



def _json_str(s):
    import json as _j
    return _j.dumps(str(s or ""), ensure_ascii=False)


# ---------------------------------------------------------------------------
# 汇报分页版式：把内容切成「页」，每页一个主题、页内有图有文
# ---------------------------------------------------------------------------
def _page_head(title, sub="", badge=None):
    """页眉：左侧徽标（默认与标题同）+ 大标题 + 右侧副标题。"""
    return ('<div class="page-hd"><span class="pn">%s</span><h2>%s</h2>'
            '%s</div>' % (_esc(badge if badge is not None else title), _esc(title),
                          ('<div class="sub">%s</div>' % _esc(sub)) if sub else ""))


def _tx_lines(items, limit=6, T=_esc):
    """文字栏：每条一行，带左侧竖线。"""
    out = []
    for t in (items or [])[:limit]:
        t = str(t).strip()
        if not t:
            continue
        out.append('<div class="ptx-l">%s</div>' % T(t))
    return "".join(out)


def _render_report_parts(parts, d, meta_extra, style="report", variant=0, T=_esc):
    """汇报分页版式 × 议题分区：封面 + 每个议题一页（图表两两并排）。"""
    pages = []
    pn = [0]

    def new_page(title, sub="", kind="normal", badge=None):
        pn[0] += 1
        return ('<section class="page pgt-%s" data-page="%d">%s'
                % (kind, pn[0], _page_head(title, sub, badge)))

    # 封面
    concl = []
    if d.get("topic"):
        concl.append('<div class="ptx-k">%s</div>' % T(d["topic"]))
    if d.get("summary"):
        concl.append('<div class="ptx-t">核心结论</div>'
                     '<div class="ptx-l">%s</div>' % T(d["summary"]))
    mcards = ""
    for b in d.get("blocks") or []:
        if b.get("type") == "metrics":
            r = _blk_metrics(b, T)
            if r and r[0]:
                mcards = r[0].replace('class="metrics"', 'class="metrics pg-metrics"')
            break
    p1 = new_page(d.get("title") or "会议纪要", meta_extra, "cover")
    p1 += ('<div class="page-bd one"><div class="page-tx">%s</div></div>%s'
           '</section>' % ("".join(concl), mcards))
    pages.append(p1)

    # 顶层块（不属于任何分区的全局内容）单独一页
    top_others = []
    for b in d.get("blocks") or []:
        if b.get("type") == "metrics":
            continue
        sub = render_block_sub(b, style=style, T=T)
        if sub:
            top_others.append(sub)
    if top_others:
        pg = new_page("全局要点", "", "cards")
        pg += ('<div class="page-bd one"><div class="pg-blk">%s</div></div></section>'
               % "".join(top_others))
        pages.append(pg)

    for i, part in enumerate(parts or [], 1):
        name = blocks_mod.part_title(part, i)
        charts, others = [], []
        for b in part.get("blocks") or []:
            fn = _BLOCK_RENDERERS.get(b.get("type"))
            if not fn:
                continue
            try:
                r = fn(b, T)
            except Exception:
                continue
            if not r or not r[0]:
                continue
            if b.get("type") == "chart":
                boxes = render_charts([blocks_mod.chart_payload(b)])
                if boxes:
                    charts.append(boxes[0])
            else:
                sub = render_block_sub(b, style=style, T=T)
                if sub:
                    others.append(sub)
        k = 0
        while k < len(charts):
            pair = charts[k:k + 2]
            pg = new_page(name if k == 0 else ("%s（续）" % name), "", "duo",
                          badge="PART %02d" % i)
            pg += ('<div class="page-bd one"><div class="pg-duo">%s</div></div></section>'
                   % "".join(pair))
            pages.append(pg)
            k += 2
        if others:
            pg = new_page(name if not charts else ("%s（内容）" % name),
                          part.get("note") or "", "cards", badge="PART %02d" % i)
            pg += ('<div class="page-bd one"><div class="pg-blk">%s</div></div></section>'
                   % "".join(others))
            pages.append(pg)

    if d.get("review"):
        pg = new_page("综述", "整体判断", "cover")
        pg += ('<div class="page-bd one"><div class="page-tx">'
               '<div class="ptx-l">%s</div></div></div></section>' % T(d["review"]))
        pages.append(pg)
    return pages


def _render_report_pages_blocks(d, meta_extra, no, segs, transcript_text, T=_esc,
                                style="report", variant=0):
    """汇报分页（新版 · 块驱动）：页的构成由块决定，不是固定模板。"""
    pages = []
    pn = [0]

    def new_page(title, sub="", kind="normal"):
        pn[0] += 1
        return ('<section class="page pgt-%s" data-page="%d">%s'
                % (kind, pn[0], _page_head(title, sub)))

    def chart_meta(box):
        m = re.search(r'<div class="ct"><i>.*?</i>(.*?)\s*·\s*(.*?)</div>', box, re.S)
        if not m:
            return "可视化", ""
        kind = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        title = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        return (title or kind), kind

    # ── 封面 ──
    concl = []
    if d["topic"]:
        concl.append('<div class="ptx-k">%s</div>' % T(d["topic"]))
    if d["summary"]:
        concl.append('<div class="ptx-t">核心结论</div>'
                     '<div class="ptx-l">%s</div>' % T(d["summary"]))
    mcards = ""
    for b in d["blocks"]:
        if b.get("type") == "metrics":
            r = _blk_metrics(b, T)
            if r and r[0]:
                mcards = r[0].replace('class="metrics"', 'class="metrics pg-metrics"')
            break
    p1 = new_page(d["title"], meta_extra, "cover")
    p1 += ('<div class="page-bd one"><div class="page-tx">%s</div></div>%s'
           '</section>' % ("".join(concl), mcards))
    pages.append(p1)

    # ── 目录页：列出全篇要点与议题（汇报风格专属）────────────────────
    toc = []
    for i, b in enumerate(d["blocks"], 1):
        if b.get("type") in ("chart", "metrics"):
            continue
        bt = blocks_mod.block_title(b)
        if bt:
            toc.append('<li class="rp-toc-i"><span class="rp-toc-n">%02d</span>'
                       '<span class="rp-toc-t">%s</span></li>' % (i, _esc(bt)))
    if toc:
        ptoc = new_page("目录", "CONTENTS", "toc")
        ptoc += ('<div class="page-bd one"><ol class="rp-toc">%s</ol></div>'
                 '</section>' % "".join(toc))
        pages.append(ptoc)

    # ── 图表页 ──
    boxes = []
    for b in d["blocks"]:
        if b.get("type") == "chart":
            boxes.extend(render_charts([blocks_mod.chart_payload(b)]))
    detail_text = list(d["key_points"])

    narrow = [(i, b) for i, b in enumerate(boxes) if 'chart wide' not in b]
    wides = [b for b in boxes if 'chart wide' in b]
    for box in wides:
        ctype, csub = chart_meta(box)
        pg = new_page(ctype, csub, "hero")
        pg += ('<div class="page-bd one"><div class="pg-hero">%s</div></div>'
               '</section>' % box)
        pages.append(pg)

    k = 0
    while k < len(narrow):
        pair = [b for _, b in narrow[k:k + 2]]
        titles = [chart_meta(b) for b in pair]
        pg = new_page(titles[0][0] if len(pair) == 1 else "图表对照",
                      titles[0][1] if len(pair) == 1 else " · ".join(
                          t[0] for t in titles), "duo" if len(pair) == 2 else "solo")
        if len(pair) == 2:
            chunk = detail_text[k % max(1, len(detail_text)):
                                k % max(1, len(detail_text)) + 2]
            pg += ('<div class="page-bd one">'
                   '<div class="pg-duo">%s%s</div>'
                   '<div class="page-tx pg-below">%s</div></div></section>'
                   % (pair[0], pair[1], _tx_lines(chunk, 2, T)))
        else:
            chunk = detail_text[k % max(1, len(detail_text)):
                                k % max(1, len(detail_text)) + 2]
            pg += ('<div class="page-bd one"><div class="pg-solo">%s</div>'
                   '<div class="page-tx pg-below">%s</div></div></section>'
                   % (pair[0], _tx_lines(chunk, 2, T)))
        pages.append(pg)
        k += 2

    # ── 内容页：组件层（rp- 前缀）两两成页 ──
    items = []
    for kind in _skin_order("report"):
        if kind in ("charts", "points", "modules", "review", "tags",
                    "kpi", "tldr"):
            continue
        body = _sk_component("report", kind, d, T, no=None)
        if not body:
            continue
        t = _block_title(d, kind)
        items.append((t or _CTITLE.get(kind, ""), _cmp_count(d, kind), body))

    # 综述单独一页
    rv = _sk_review("report", d, T)
    if rv:
        items.append(("整体判断", "", rv))

    per_page = 2
    for i in range(0, len(items), per_page):
        grp = items[i:i + per_page]
        if len(grp) == 1:
            pg = new_page(grp[0][0], grp[0][1], "cards")
            pg += ('<div class="page-bd one"><div class="page-tx">'
                   '<div class="pg-blk rp-blk">%s</div></div></section>' % grp[0][2])
        else:
            pg = new_page(grp[0][0], " · ".join(x[0] for x in grp), "cards")
            pg += ('<div class="page-bd one"><div class="pg-duo">'
                   '<div class="pg-blk rp-blk">%s</div><div class="pg-blk rp-blk">%s</div>'
                   '</div></div></section>' % (grp[0][2], grp[1][2]))
        pages.append(pg)

    return pages


def _render_report_pages(d, meta_extra, no, segs, transcript_text, T=_esc, style="classic"):
    """生成汇报分页的页面 HTML 列表。

    页面类型轮换（避免每页都是"左图右文"）：
      封面 → 大图独占 → 图上文字下 → 卡片网格 → 清单页 → 数据页 → 图表页 …
    每类页面有独立的版式，不重复堆砌。
    """
    pages = []
    pn = [0]

    def new_page(title, sub="", kind="normal"):
        pn[0] += 1
        # ⚠️ 页面类型 class 用 pgt- 前缀，避免与内容容器类名（pg-duo/pg-cards…）冲突
        return ('<section class="page pgt-%s" data-page="%d">%s'
                % (kind, pn[0], _page_head(title, sub)))

    # ── P1 封面：标题 + 结论 + 指标 ──
    p1 = new_page(d["title"], meta_extra, "cover")
    concl = []
    if d["topic"]:
        concl.append('<div class="ptx-k">%s</div>' % T(d["topic"]))
    if d["summary"]:
        concl.append('<div class="ptx-t">核心结论</div>'
                     '<div class="ptx-l">%s</div>' % T(d["summary"]))
    mcards = ""
    if d["metrics"]:
        mc = []
        for m in d["metrics"][:4]:
            unit = ("<small>%s</small>" % _esc(m.get("unit"))) if m.get("unit") else ""
            note = ('<div class="n">%s</div>' % _esc(m.get("note"))) if m.get("note") else ""
            mc.append('<div class="metric"><div class="v">%s%s</div>'
                      '<div class="l">%s</div>%s</div>'
                      % (_esc(m.get("value", "")), unit, _esc(m.get("label", "")), note))
        mcards = '<div class="metrics pg-metrics">%s</div>' % "".join(mc)
    p1 += ('<div class="page-bd one"><div class="page-tx">%s</div></div>%s'
           '</section>' % ("".join(concl), mcards))
    pages.append(p1)

    boxes = render_charts(derive_diagrams(d, max_count=_CHART_MAX.get(style, 7)))
    detail_text = list(d["key_points"])
    if d["topic"]:
        detail_text.insert(0, "本次议题：" + d["topic"])

    def chart_meta(box):
        """从图表卡里取出「类型」与「具体标题」。
        ct 结构：<i>图标</i>类型 · 具体标题 → 页眉用具体标题，副标题用类型。"""
        m = re.search(r'<div class="ct"><i>.*?</i>(.*?)\s*·\s*(.*?)</div>', box, re.S)
        if not m:
            return "可视化", ""
        kind = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        title = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        return (title or kind), kind

    # ── 图表页：类型轮换，不重复左图右文 ──
    # 窄图两两并排；宽图独占一页；避免"一张图占一页"的空旷
    narrow = [(i, b) for i, b in enumerate(boxes) if 'chart wide' not in b]
    wides = [b for b in boxes if 'chart wide' in b]

    # 宽图（折线/时间轴/矩阵等）独占一页
    for box in wides:
        ctype, csub = chart_meta(box)
        pg = new_page(ctype, csub, "hero")
        pg += ('<div class="page-bd one"><div class="pg-hero">%s</div></div>'
               '</section>' % box)
        pages.append(pg)

    # 窄图：两两并排一页（横向并列），解读放图下方
    k = 0
    while k < len(narrow):
        pair = [b for _, b in narrow[k:k + 2]]
        titles = [chart_meta(b) for b in pair]
        pg = new_page(titles[0][0] if len(pair) == 1 else "图表对照",
                      titles[0][1] if len(pair) == 1 else " · ".join(
                          t[0] for t in titles), "duo" if len(pair) == 2 else "solo")
        if len(pair) == 2:
            chunk = detail_text[k % max(1, len(detail_text)):
                                k % max(1, len(detail_text)) + 2]
            pg += ('<div class="page-bd one">'
                   '<div class="pg-duo">%s%s</div>'
                   '<div class="page-tx pg-below">%s</div></div></section>'
                   % (pair[0], pair[1], _tx_lines(chunk, 2, T)))
        else:
            chunk = detail_text[k % max(1, len(detail_text)):
                                k % max(1, len(detail_text)) + 2]
            pg += ('<div class="page-bd one"><div class="pg-solo">%s</div>'
                   '<div class="page-tx pg-below">%s</div></div></section>'
                   % (pair[0], _tx_lines(chunk, 2, T)))
        pages.append(pg)
        k += 2

    # ── 内容页：按量合并，避免"内容很少却独占一页" ──
    # 把重点/模块/决策/待办/风险打包进 1-2 页，页数随内容自适应
    blocks = []      # [(区块名, 副标题, html)]

    if d["key_points"]:
        cards = []
        for k in d["key_points"][:6]:
            cards.append('<div class="pg-card"><span class="pg-idx">%02d</span>'
                         '<div class="pg-card-tx">%s</div></div>'
                         % (len(cards) + 1, T(k)))
        blocks.append(("重点信息", "%d 条" % len(d["key_points"]),
                       '<div class="pg-cards">%s</div>' % "".join(cards)))

    if d["modules"]:
        mods = []
        for m in d["modules"]:
            items = [it for it in (m.get("items") or []) if str(it).strip()]
            if not items:
                continue
            lis = "".join('<li>%s</li>' % T(it) for it in items[:6])
            mods.append('<div class="pg-mod"><h3><span class="mic">◈</span>%s'
                        '<em>%d</em></h3><ul>%s</ul></div>'
                        % (T(m.get("name")), len(items), lis))
        if mods:
            blocks.append(("分模块详情", "%d 块" % len(mods),
                           '<div class="pg-mods">%s</div>' % "".join(mods)))

    if d["decisions"]:
        rows = []
        for x in d["decisions"]:
            own = ('<span class="own">%s</span>' % _esc(x["owner"])) if x.get("owner") else ""
            rows.append('<div class="dec"><span class="ck">%s</span>'
                        '<span class="editable">%s</span>%s</div>'
                        % (_icon("check", 13), T(x.get("content", "")), own))
        blocks.append(("拍板结论", "%d 项" % len(d["decisions"]),
                       '<div class="decs">%s</div>' % "".join(rows)))

    if d["todos"]:
        rows = []
        for t in d["todos"][:12]:
            due = _esc(t.get("deadline") or "—")
            own = _esc(t.get("owner") or "—")
            pr = _esc(t.get("priority") or "中")
            rows.append('<tr><td class="task">%s</td><td>%s</td>'
                        '<td><span class="p-%s">%s</span></td><td>%s</td></tr>'
                        % (T(t.get("task", "")), own, pr, pr, due))
        blocks.append(("待办排期", "%d 项" % len(d["todos"]),
                       '<table class="td"><thead><tr><th>任务</th><th>责任人</th>'
                       '<th>优先级</th><th>截止</th></tr></thead>'
                       '<tbody>%s</tbody></table>' % "".join(rows)))

    if d["risks"]:
        cards = []
        for r in d["risks"][:6]:
            cards.append('<div class="pg-card pg-risk"><span class="pg-idx">!</span>'
                         '<div class="pg-card-tx">%s</div></div>' % T(r))
        blocks.append(("风险与待确认", "%d 条" % len(d["risks"]),
                       '<div class="pg-cards risk">%s</div>' % "".join(cards)))

    # 每页最多装 2 个区块 → 内容少就少页，不会出现"半页空白"
    per_page = 2
    for i in range(0, len(blocks), per_page):
        grp = blocks[i:i + per_page]
        title = grp[0][0] if len(grp) == 1 else " · ".join(g[0] for g in grp)
        sub = " · ".join(g[1] for g in grp)
        pg = new_page(title, sub, "mixed")
        inner = "".join('<div class="pg-block"><h4>%s</h4>%s</div>' % (g[0], g[2])
                        for g in grp)
        pg += ('<div class="page-bd one"><div class="pg-blocks">%s</div></div></section>'
               % inner)
        pages.append(pg)

    return pages

# ---------------------------------------------------------------------------
# Markdown 渲染（给 AI 读取：结构化、无冗余装饰）
# ---------------------------------------------------------------------------
def render_markdown(data, transcript_text=""):
    d = normalize(data)
    L = []
    L.append("# %s" % d["title"])
    L.append("")
    info = []
    if d["meta_date"]:
        info.append("**日期**：%s" % d["meta_date"])
    if d["meeting_type"]:
        info.append("**类型**：%s" % d["meeting_type"])
    if info:
        L.append(" ｜ ".join(info))
        L.append("")
    for note in (data.get("_notes") or []):
        L.append("> %s" % note if str(note).startswith("⚠") else "> ⚠️ %s" % note)
        L.append("")
    if d["topic"]:
        L.append("> **议题**：%s" % d["topic"])
        L.append("")
    if d["summary"]:
        L.append("## 摘要")
        L.append("")
        L.append(d["summary"])
        L.append("")

    tg = tags_to_markdown(d.get("tags"))
    if tg:
        L.append("")
        L.extend(tg)
    if d["parts"]:
        L.extend(parts_to_markdown(d["parts"]))
        if d["blocks"]:
            L.append("")
            L.extend(blocks_to_markdown(d["blocks"]))
    elif d["blocks"]:
        L.append("")
        L.extend(blocks_to_markdown(d["blocks"]))
    else:
        if d["metrics"]:
            L.append("## 关键指标")
            L.append("")
            L.append("| 指标 | 数值 | 说明 |")
            L.append("|---|---|---|")
            for m in d["metrics"]:
                val = "%s%s" % (m.get("value", ""), m.get("unit", "") or "")
                L.append("| %s | %s | %s |" % (m.get("label", ""), val, m.get("note", "")))
            L.append("")

        if d["key_points"]:
            L.append("## 重点信息")
            L.append("")
            for k in d["key_points"]:
                L.append("- %s" % k)
            L.append("")

        if d["diagrams"]:
            L.append("## 图表要点")
            L.append("")
            for dg in d["diagrams"]:
                t = dg.get("type")
                title = dg.get("title") or CHART_TITLE.get(t, "")
                if t == "flow":
                    steps = [str(s) for s in (dg.get("steps") or []) if str(s).strip()]
                    if len(steps) >= 2:
                        L.append("- **流程 · %s**：%s" % (title, " → ".join(steps)))
                elif t == "timeline":
                    its = [i for i in (dg.get("items") or []) if isinstance(i, dict)]
                    if len(its) >= 2:
                        L.append("- **时间轴 · %s**：%s" % (title, "；".join(
                            "%s %s" % (i.get("date", ""), i.get("label", "")) for i in its)))
                elif t == "compare":
                    l, r = dg.get("left") or {}, dg.get("right") or {}
                    if l or r:
                        L.append("- **对照 · %s**：%s（%s）vs %s（%s）" % (
                            title, l.get("name", "A"), "、".join(map(str, l.get("points") or [])),
                            r.get("name", "B"), "、".join(map(str, r.get("points") or []))))
                elif t == "logic":
                    bs = [b for b in (dg.get("branches") or []) if isinstance(b, dict)]
                    if bs:
                        L.append("- **结构 · %s**：%s → %s" % (
                            title, dg.get("root", ""),
                            "；".join("%s(%s)" % (b.get("node", ""), "、".join(map(str, b.get("children") or [])))
                                     for b in bs)))
                elif t == "matrix":
                    qs = [q for q in (dg.get("quadrants") or []) if isinstance(q, dict) and q.get("items")]
                    if len(qs) >= 2:
                        L.append("- **矩阵 · %s**：%s" % (title, "；".join(
                            "%s：%s" % (q.get("q", ""), "、".join(map(str, q.get("items") or []))) for q in qs)))
                elif t == "stats":
                    its = [i for i in (dg.get("items") or []) if isinstance(i, dict)]
                    if len(its) >= 2:
                        L.append("- **数据 · %s**：%s" % (title, "，".join(
                            "%s %s" % (i.get("label", ""), i.get("value", "")) for i in its)))
            L.append("")

        if d["modules"]:
            L.append("## 分模块详情")
            L.append("")
            for m in d["modules"]:
                L.append("### %s" % m.get("name", ""))
                for it in (m.get("items") or []):
                    if str(it).strip():
                        L.append("- %s" % it)
                L.append("")

        if d["decisions"]:
            L.append("## 拍板结论")
            L.append("")
            for x in d["decisions"]:
                own = ("（%s）" % x["owner"]) if x.get("owner") else ""
                L.append("- %s%s" % (x.get("content", ""), own))
            L.append("")

        if d["todos"]:
            L.append("## 待办事项")
            L.append("")
            L.append("| 事项 | 负责人 | 时间节点 | 优先级 |")
            L.append("|---|---|---|---|")
            for t in d["todos"]:
                L.append("| %s | %s | %s | %s |" % (t.get("task", ""), t.get("owner", "") or "—",
                                                    t.get("deadline", "") or "—", t.get("priority", "") or "中"))
            L.append("")

        if d["risks"]:
            L.append("## 风险与待确认")
            L.append("")
            for r in d["risks"]:
                L.append("- %s" % r)
            L.append("")

    if d.get("review"):
        L.append("")
        L.append("## 综述")
        L.append("")
        L.append(d["review"])
        L.append("")

    if transcript_text and str(transcript_text).strip():
        L.append("## 完整转写")
        L.append("")
        segs = d.get("_segments") or data.get("_segments") or []
        if segs:
            for s in segs:
                ts = fmt_ts(s.get("start")) if s.get("start") is not None else ""
                spk = ("S%s " % s["speaker"]) if s.get("speaker") is not None else ""
                L.append("- `%s` %s%s" % (ts, spk, s.get("text", "")))
        else:
            L.append(transcript_text)
        L.append("")
    return "\n".join(L)


# 示例数据用的动态内容块（演示新版「结构自己定」）
DEMO_BLOCKS = [
    {"type": "metrics", "title": "首销核心指标", "items": [
        {"label": "首销目标", "value": "5.4", "unit": "万套", "note": "线上 4.4 + 线下 1.0"},
        {"label": "上市均价", "value": "7999", "unit": "元", "note": "含 3 年包修"},
        {"label": "门店覆盖", "value": "4200", "unit": "家", "note": "旗舰店 1200 家"},
        {"label": "内容蓄水", "value": "1.2", "unit": "亿曝光", "note": "11/8 - 12/8"}]},
    {"type": "points", "title": "三条拍板要点", "items": [
        "12/8 全球新坐标发布会按期举行，首销目标 5.4 万套不下调",
        "授权渠道不备货，防止提前压货冲击首发价格体系",
        {"text": "线下样机 12/4 到店，旗舰店先承接体验流量", "tag": "林遥"}]},
    {"type": "decision", "title": "拍板结论", "items": [
        {"content": "采用方案 B：线上旗舰先行，线下 12/20 后跟进放量", "owner": "曹志杰",
         "condition": "首发价盘锁定，不给授权渠道保底价"},
        {"content": "M30Q 套系同步上市，作为套系第二支箭", "owner": "曾伟杰",
         "condition": "与 M30 共用物料，12/3 前到位"}]},
    {"type": "qa", "title": "现场交锋", "items": [
        {"q": "授权渠道不备货，终端没货这一个月怎么卖？",
         "a": "由旗舰形象店承接线上流量，线下用样机 + 预售券锁客，20 号前到货",
         "asker": "钱玮", "answerer": "曹志杰"},
        {"q": "线上先放量会不会把价格打穿？",
         "a": "首发期统一控价，超过底价直接停推，处罚写进授权协议",
         "asker": "马建伟", "answerer": "曾伟杰"}]},
    {"type": "quotes", "title": "关键原话", "items": [
        {"text": "价格体系崩一次，首销就废一半。",
         "speaker": "曹志杰", "role": "柜机经营体"},
        {"text": "我们不怕慢，怕的是没有节奏。", "speaker": "钱玮", "role": "京东经营体"}]},
    {"type": "groups", "title": "共识与分歧", "items": [
        {"name": "已达成共识", "items": [
            "发布会与首销日期不变", "授权渠道首销期不备货",
            "线下样机 12/4 到店，物料 12/3 前到位"]},
        {"name": "仍有分歧", "items": [
            "授权渠道是否给保底价（下次经营会再定）",
            "抖音首发是否与京东同价（倾向同价，等平台回复）"]},
        {"name": "数据口径", "items": [
            "首销目标口径：激活零售数，不含工程与出口",
            "库存口径：可售库存 ≥ 15 天"]}]},
    {"type": "people", "title": "参会人与立场", "items": [
        {"name": "曹志杰", "role": "柜机经营体", "stance": "支持"},
        {"name": "曾伟杰", "role": "家用 GTM", "stance": "支持"},
        {"name": "钱玮", "role": "京东经营体", "stance": "反对"},
        {"name": "马建伟", "role": "天猫经营体", "stance": "待定"},
        {"name": "林遥", "role": "终端", "stance": "未表态"}]},
    {"type": "agenda", "title": "议题与结论", "items": [
        {"topic": "首销目标拆解", "result": "5.4 万套，按渠道分配", "owner": "曾伟杰"},
        {"topic": "授权渠道备货策略", "result": "不备货，走线上旗舰先行", "owner": "曹志杰"},
        {"topic": "上市节奏四节点", "result": "10 月底启动 / 11/8 定稿 / 12/3 物料 / 12/8 首发", "owner": "林遥"}]},
    {"type": "chart", "chart_type": "column", "title": "各渠道首销目标分配（万套）",
     "items": [{"label": "京东", "value": 1.8}, {"label": "天猫", "value": 1.5},
               {"label": "抖音", "value": 1.1}, {"label": "线下门店", "value": 1.0}]},
    {"type": "chart", "chart_type": "timeline", "title": "上市前关键节点",
     "items": [{"date": "10月底", "label": "四节点启动"},
               {"date": "11/8", "label": "Keynote 内容定稿"},
               {"date": "12/3", "label": "终端物料到位"},
               {"date": "12/4", "label": "样机到店"},
               {"date": "12/8", "label": "全球新坐标发布会·首发"}]},
    {"type": "chart", "chart_type": "compare", "title": "两种铺货方案取舍",
     "left": {"name": "方案 A · 全渠道同步铺货",
              "points": ["声量集中、爆发快", "资金与库存压力大", "易出现区域乱价"]},
     "right": {"name": "方案 B · 线上旗舰先行再放量线下",
               "points": ["风险可控、价格稳", "节奏偏慢", "需要强内容蓄水"]}},
    {"type": "todo", "title": "行动项", "items": [
        {"task": "终端物料 12/3 前全部到位", "owner": "林遥", "deadline": "12/3", "priority": "高"},
        {"task": "直播排期与坑位费确认", "owner": "葱頭", "deadline": "11/20", "priority": "中"},
        {"task": "授权协议补充控价与处罚条款", "owner": "曾威", "deadline": "11/25", "priority": "高"},
        {"task": "样机 12/4 到店验收清单", "owner": "文晓语", "deadline": "12/4", "priority": "中"}]},
    {"type": "risk", "title": "风险与卡点", "items": [
        {"text": "授权渠道若提前压货，将冲击首发价格体系", "level": "高", "owner": "曾威"},
        {"text": "物料或样机任一节点延误，都会影响 12/8 首销节奏", "level": "中", "owner": "林遥"},
        {"text": "抖音首发价未回，可能被迫临时改价", "level": "中", "owner": "李翠珍"}]},
    {"type": "text", "title": "背景说明", "body":
     "M30 是 27 年套系战略的第一枪，家中六曲线要求全空气占比从 14.5% 提到 30%。\n"
     "本次会要解决的是：首销目标怎么拆、货怎么铺、价格怎么守。"},
]



# ---------------------------------------------------------------------------
# 示例数据
# ---------------------------------------------------------------------------
DEMO_TRANSCRIPT = """[00:00:12] 主持人：今天把 M30 套系上市前的关键事项过一遍，重点是备货策略和首销目标。
[00:01:05] 曹总：首销目标定在 5.4 万套，这个是底线不能动。授权渠道不提前压货，防止乱价。
[00:03:22] 林遥：终端物料我这边 12 月 3 号前到位，样机 12 月 4 号到店，发布会定在 12 月 8 号科创园。
[00:05:40] 钱玮：京东这边我建议走「预售+现货」两条线，天猫以直播引爆为主，抖音做种草蓄水。
[00:07:15] 曹总：渠道上我们有两个方案要拍板，一是全渠道同步铺货，二是先打线上旗舰再放量线下。
[00:09:30] 主持人：那我们就定下来——12 月 8 号发布会首发，首销目标 5.4 万套，授权不备货，渠道走「预售+现货」双线。
"""

DEMO_DATA = {
    "title": "M30 套系上市筹备会",
    "meta_date": "2026-11-11",
    "meeting_type": "决策会",
    "topic": "对齐 M30 套系新品上市的首销目标、备货策略与渠道打法，倒排物料/样机/发布会节点。",
    "summary": ("本次会议确定 M30 套系于 12 月 8 日在科创园举办全球新坐标发布会并首发，首销目标锁定 5.4 万套为底线。"
                "授权渠道不提前压货以防乱价；京东采取「预售+现货」双线，天猫以直播引爆、抖音种草蓄水，"
                "物料与样机按 12/3、12/4 节点倒排。"),
    "metrics": [
        {"label": "首销目标", "value": "5.4", "unit": "万套", "note": "底线不可动"},
        {"label": "发布会节点", "value": "12/8", "note": "科创园·全球新坐标"},
        {"label": "物料到位", "value": "12/3", "note": "终端陈列物料"},
        {"label": "样机到店", "value": "12/4", "note": "全渠道同步"},
    ],
    "key_points": ["首销目标 5.4 万套（底线）", "12/8 科创园发布会首发", "授权渠道不备货防乱价",
                   "京东预售+现货双线", "天猫直播引爆", "抖音种草蓄水"],
    "modules": [
        {"name": "首销与备货", "items": ["首销目标 5.4 万套为底线，不允许下调",
                                   "授权渠道不提前压货，防止终端乱价"]},
        {"name": "渠道打法", "items": ["京东：预售+现货双线并行", "天猫：以直播引爆为主",
                                   "抖音：种草蓄水、内容铺垫"]},
        {"name": "节点倒排", "items": ["12/3 终端物料到位", "12/4 样机到店",
                                   "12/8 全球新坐标发布会首发"]},
    ],
    "decisions": [
        {"content": "M30 套系 12 月 8 日科创园发布会首发，首销目标 5.4 万套", "owner": "曹总"},
        {"content": "授权渠道不提前备货，严控价格体系", "owner": "钱玮"},
        {"content": "京东走「预售+现货」双线，天猫直播引爆、抖音种草蓄水", "owner": "林遥"},
    ],
    "todos": [
        {"task": "终端物料设计与到位", "owner": "林遥", "deadline": "12/3 前", "priority": "高"},
        {"task": "样机到店与陈列", "owner": "林遥", "deadline": "12/4", "priority": "高"},
        {"task": "京东预售+现货方案落地", "owner": "钱玮", "deadline": "12/6 前", "priority": "中"},
        {"task": "天猫直播排期与主播锁定", "owner": "马建伟", "deadline": "12/5 前", "priority": "中"},
        {"task": "抖音种草内容排期", "owner": "李翠珍", "deadline": "12/6 前", "priority": "低"},
    ],
    "timeline": [
        {"date": "10月底", "milestone": "发布会四节点启动"},
        {"date": "11/8", "milestone": "Keynote 内容定稿"},
        {"date": "12/3", "milestone": "终端物料到位"},
        {"date": "12/4", "milestone": "样机到店"},
        {"date": "12/8", "milestone": "全球新坐标发布会·首发"},
    ],
    "diagrams": [
        {"type": "flow", "title": "上市推进流程",
         "steps": ["目标对齐", "物料设计", "样机到店", "发布会首发", "渠道放量"]},
        {"type": "stats", "title": "各渠道首销目标分配（万套）",
         "items": [{"label": "京东", "value": "1.8"}, {"label": "天猫", "value": "1.5"},
                   {"label": "抖音", "value": "1.1"}, {"label": "线下门店", "value": "1.0"}]},
        {"type": "compare", "title": "渠道方案对比",
         "left": {"name": "方案A · 全渠道同步铺货",
                  "points": ["声量集中、爆发快", "资金与库存压力大", "易出现区域乱价"]},
         "right": {"name": "方案B · 线上旗舰先行再放量线下",
                   "points": ["风险可控、价格稳", "节奏偏慢", "需要强内容蓄水"]}},
        {"type": "logic", "title": "首销目标拆解", "root": "5.4 万套",
         "branches": [{"node": "线上旗舰", "children": ["京东 预售+现货", "天猫 直播引爆"]},
                      {"node": "线下门店", "children": ["样机到店陈列", "终端物料转化"]},
                      {"node": "内容蓄水", "children": ["抖音种草", "KOL 矩阵"]}]},
        {"type": "matrix", "title": "上市前事项优先级",
         "quadrants": [{"q": "紧急且重要", "items": ["物料到位", "样机到店"]},
                       {"q": "重要不紧急", "items": ["直播排期", "内容蓄水"]},
                       {"q": "紧急不重要", "items": ["门店培训通知"]},
                       {"q": "不紧急不重要", "items": ["复盘模板准备"]}]},
    ],
    "risks": ["授权渠道若提前压货，将冲击首发价格体系", "物料/样机任一节点延误都会影响 12/8 首销节奏"],
}


DEMO_PARTS = [
    {"name": "首销目标与渠道分配",
     "note": "首销 5.4 万套按渠道拆到 4.4 万线上 + 1 万线下，节奏倒排到 12/8。",
     "blocks": [b for b in DEMO_BLOCKS
                if b.get("type") in ("metrics", "chart") and "方案" not in (b.get("title") or "")]},
    {"name": "备货策略与价格底线：不备货、守价盘",
     "note": "授权渠道首销期不备货，用旗舰形象店 + 预售券承接过渡期。",
     "blocks": [b for b in DEMO_BLOCKS
                if b.get("type") in ("decision", "qa", "quotes", "points")]},
    {"name": "共识、分歧与风险",
     "note": "已定的按期执行，两件事留到下次经营会。",
     "blocks": [b for b in DEMO_BLOCKS
                if b.get("type") in ("groups", "people", "risk", "text")]},
    {"name": "待办与跟进",
     "note": "四项动作，两个卡在 12/3 - 12/4 的硬节点上。",
     "blocks": [b for b in DEMO_BLOCKS if b.get("type") in ("todo", "agenda")]},
]

DEMO_TAGS = [
    {"label": "范围", "value": "M30 / M30Q 套系上市"},
    {"label": "期间", "value": "11/8 - 12/20"},
    {"label": "考核", "value": "首销 5.4 万套"},
]

DEMO_REVIEW = ("本次会确定了 M30 套系 12/8 发布会按期、首销 5.4 万套不降、授权渠道首销期不备货三条底线，"
               "线下靠样机与预售券承接过渡；遗留保底价与抖音同价两件事未定，下次经营会再议。"
               "真正的风险不在目标，而在 12/3 物料与 12/4 样机这两个连续硬节点。")

DEMO_DATA["blocks"] = DEMO_BLOCKS
DEMO_DATA["parts"] = DEMO_PARTS
DEMO_DATA["tags"] = DEMO_TAGS
DEMO_DATA["review"] = DEMO_REVIEW
