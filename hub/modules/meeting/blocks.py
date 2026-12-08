#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动态内容块（blocks）—— 会议纪要的内容底层。

为什么要有它
------------
旧纪要是「固定八盒子」：不管开什么会，输出结构永远是
    摘要 / 指标 / 重点 / 图表 / 模块详情 / 拍板结论 / 待办 / 风险
模型只负责往盒子里塞东西。后果：

1. 换版式 = 换配色，核心内容一字不变；
2. 会议特有的信息（背景、异议、口径、案例、经验、临时约定）没有对应盒子，
   模型写了也塞不进去 → 被丢弃 → 「纪要没记录有用的信息」；
3. 不同会议产出结构雷同，看不出这场会到底讲了什么。

新做法：模型自己决定「这篇纪要由哪些块组成」。块有 18 种，可以多、可以少、
顺序自定、标题自定（比如把「共识与分歧」单独做成一块）。
渲染器只负责把块画出来 —— 不再决定内容长什么样。

同一份内容换版式时，块会被按版式策略重新编排（不同版式强调不同的块）；
再叠加一层 variant 微扰，于是「刷新一次换一个排布」，
而不是只有配色在变。
"""

import re

# 图表类型（与 render.CHART_RENDERERS 一一对应）
CHART_TYPES = (
    "flow", "timeline", "compare", "logic", "matrix", "stats", "chain", "gauge",
    "line", "column", "donut", "sketch", "map", "sankey", "dual", "radar",
)

# 块类型 → 默认标题（模型给了 title 就用模型的）
DEFAULT_TITLES = {
    "metrics": "关键指标",
    "points": "要点",
    "groups": "议题明细",
    "text": "说明",
    "qa": "问答交锋",
    "quotes": "关键原话",
    "compare": "两方对照",
    "decision": "拍板结论",
    "todo": "行动项",
    "risk": "风险与卡点",
    "timeline": "时间线",
    "gantt": "排期",
    "people": "参会人与立场",
    "table": "明细",
    "steps": "步骤",
    "agenda": "议题与结论",
    "chart": "可视化",
    "callout": "要点提示",
    "stance": "判断",
}

VALID_TYPES = tuple(DEFAULT_TITLES.keys())

# 类型别名（模型偶尔会用别的叫法）
_ALIAS = {
    "list": "points", "bullets": "points", "key_points": "points",
    "keypoints": "points", "points_list": "points",
    "group": "groups", "sections": "groups", "grouped": "groups",
    "paragraph": "text", "paragraphs": "text", "body": "text",
    "action": "todo", "actions": "todo", "todo_list": "todo", "tasks": "todo",
    "risks": "risk", "issue": "risk", "issues": "risk", "blocker": "risk",
    "chart_diagram": "chart", "diagram": "chart", "graph": "chart",
    "table_md": "table", "matrix_table": "table",
    "person": "people", "attendees": "people", "roles": "people",
    "schedule": "gantt", "plan": "gantt",
    "timeline_list": "timeline", "events": "timeline",
    "faq": "qa", "qanda": "qa", "dialogue": "qa",
    "quote": "quotes", "highlights": "quotes",
    "agenda_list": "agenda", "topics": "agenda",
    "step": "steps", "process": "steps", "flow_steps": "steps",
    "view": "stance", "position": "stance", "insight": "stance",
    "conclusion": "stance", "verdict": "stance", "note": "stance",
}


# ---------------------------------------------------------------------------
# 归一化
# ---------------------------------------------------------------------------
def normalize_blocks(raw):
    """把模型输出的 blocks 清洗成规范结构；非法块直接丢弃。"""
    out = []
    if not isinstance(raw, list):
        return out
    for b in raw:
        if not isinstance(b, dict):
            continue
        t = str(b.get("type") or "").strip().lower().replace("-", "_").replace(" ", "_")
        t = _ALIAS.get(t, t)
        nb = dict(b)
        if t == "chart":
            ct = str(nb.get("chart_type") or nb.get("charttype") or
                     nb.get("sub_type") or nb.get("charttype_name") or "").strip().lower()
            if ct in _ALIAS:
                ct = _ALIAS[ct]
            if ct not in CHART_TYPES:
                continue
            nb["type"] = "chart"
            nb["chart_type"] = ct
        elif t not in DEFAULT_TITLES:
            continue
        else:
            nb["type"] = t
        nb["title"] = str(nb.get("title") or "").strip()
        out.append(nb)
    return out


def normalize_parts(raw_parts):
    """归一化「议题分区」：[{name, note, blocks:[...]}]。

    纪要顶层是「议题分区」，分区内部才是块 —— 这样每个分区标题都能由
    会议内容自己决定（例："进度盘点：未达 50% 目标"），而不是固定字段名。
    """
    out = []
    for p in raw_parts or []:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or p.get("title") or "").strip()
        bl = normalize_blocks(p.get("blocks") or p.get("items") or [])
        note = str(p.get("note") or p.get("summary") or "").strip()
        if not name and not bl:
            continue
        out.append({"name": name, "note": note, "blocks": bl})
    return out


def part_title(p, idx=1):
    """分区标题：模型自定 > 默认「议题 N」。"""
    n = str((p or {}).get("name") or "").strip()
    return n or ("议题 %d" % idx)


def block_title(b, fallback=""):
    t = str((b or {}).get("title") or "").strip()
    return t or DEFAULT_TITLES.get((b or {}).get("type") or "", fallback or "内容")


def chart_payload(b):
    """把 chart 块还原成 render 认识的 diagram 结构。"""
    d = {k: v for k, v in (b or {}).items()
         if k not in ("type", "chart_type", "title")}
    d["type"] = (b or {}).get("chart_type")
    d["title"] = (b or {}).get("title") or ""
    return d


def _txt(x):
    return str(x or "").strip()


def _item_text(it):
    """points/todo 等块里的元素可能是字符串，也可能是对象。"""
    if isinstance(it, str):
        return _txt(it)
    if isinstance(it, dict):
        for k in ("text", "point", "task", "content", "title", "label", "name"):
            v = _txt(it.get(k))
            if v:
                return v
    return ""


# ---------------------------------------------------------------------------
# 块 → 旧字段（兼容旧渲染路径 / Markdown / 派生图表）
# ---------------------------------------------------------------------------
def to_legacy(blocks):
    """从块派生旧版固定字段，让下游代码（派生图表、Markdown、转写导出）不用重写。"""
    lg = {"metrics": [], "key_points": [], "modules": [], "decisions": [],
          "todos": [], "risks": [], "diagrams": [], "timeline": []}
    for b in blocks or []:
        t = b.get("type")
        if t == "metrics":
            for m in b.get("items") or []:
                if isinstance(m, dict) and _txt(m.get("label")):
                    lg["metrics"].append(m)
        elif t == "points":
            for it in b.get("items") or []:
                s = _item_text(it)
                if s:
                    lg["key_points"].append(s)
        elif t == "groups":
            for g in b.get("items") or []:
                if not isinstance(g, dict):
                    continue
                name = _txt(g.get("name"))
                its = [_txt(x) for x in (g.get("items") or []) if _txt(x)]
                if name and its:
                    lg["modules"].append({"name": name, "items": its})
        elif t == "decision":
            for x in b.get("items") or []:
                if isinstance(x, dict):
                    c = _txt(x.get("content") or x.get("text"))
                    if c:
                        lg["decisions"].append({"content": c,
                                                "owner": _txt(x.get("owner")),
                                                "condition": _txt(x.get("condition"))})
                else:
                    c = _txt(x)
                    if c:
                        lg["decisions"].append({"content": c, "owner": ""})
        elif t in ("todo", "gantt"):
            for x in b.get("items") or []:
                if isinstance(x, dict):
                    tk = _txt(x.get("task") or x.get("text"))
                    if tk:
                        lg["todos"].append({
                            "task": tk,
                            "owner": _txt(x.get("owner")),
                            "deadline": _txt(x.get("deadline") or x.get("due")),
                            "priority": _txt(x.get("priority")) or "中"})
                else:
                    tk = _txt(x)
                    if tk:
                        lg["todos"].append({"task": tk, "owner": "", "deadline": "",
                                            "priority": "中"})
        elif t == "risk":
            for x in b.get("items") or []:
                if isinstance(x, dict):
                    s = _txt(x.get("text") or x.get("risk"))
                    if s:
                        lg["risks"].append(s)
                else:
                    s = _txt(x)
                    if s:
                        lg["risks"].append(s)
        elif t == "timeline":
            for x in b.get("items") or []:
                if isinstance(x, dict):
                    dt = _txt(x.get("date"))
                    ms = _txt(x.get("label") or x.get("milestone"))
                    if dt or ms:
                        lg["timeline"].append({"date": dt, "milestone": ms})
        elif t == "chart":
            dg = chart_payload(b)
            if dg.get("type"):
                lg["diagrams"].append(dg)
    return lg


# ---------------------------------------------------------------------------
# 版式编排策略
# ---------------------------------------------------------------------------
# lead  ：一定提到最前的块（结论先行）
# tail  ：收尾块（行动/风险）
# order ：正文块类型排序
# charts_first：图是否强制前置（数据洞察）
# max_charts：该版式最多展示几张图
PROFILES = {
    "classic": {
        "lead": ["metrics", "decision", "points"],
        "tail": ["todo", "risk"],
        "order": ["points", "groups", "chart", "text", "qa", "agenda", "table",
                  "people", "steps", "compare", "quotes", "timeline", "gantt",
                  "callout"],
        "charts_first": False, "max_charts": 7,
    },
    "report": {
        "lead": ["metrics", "decision", "points"],
        "tail": ["todo", "risk"],
        "order": ["chart", "groups", "table", "people", "qa", "agenda", "text",
                  "steps", "compare", "quotes", "timeline", "gantt", "points",
                  "callout"],
        "charts_first": True, "max_charts": 8,
    },
    "analysis": {
        "lead": ["metrics", "chart", "table"],
        "tail": ["risk", "todo"],
        "order": ["chart", "table", "compare", "points", "groups", "people",
                  "timeline", "steps", "qa", "agenda", "quotes", "text",
                  "gantt", "callout"],
        "charts_first": True, "max_charts": 10,
    },
    "brief": {
        "lead": ["points", "decision"],
        "tail": ["todo", "risk"],
        "order": ["text", "groups", "qa", "agenda", "people", "table", "quotes",
                  "compare", "steps", "timeline", "gantt", "chart", "callout"],
        "charts_first": False, "max_charts": 3,
    },
    "apple": {
        "lead": ["metrics", "points"],
        "tail": ["todo", "risk"],
        "order": ["groups", "chart", "text", "agenda", "people", "qa", "table",
                  "steps", "compare", "quotes", "timeline", "gantt", "decision",
                  "callout"],
        "charts_first": False, "max_charts": 6,
    },
    "dark": {
        "lead": ["metrics", "chart", "decision"],
        "tail": ["todo", "risk"],
        "order": ["chart", "points", "groups", "table", "people", "qa", "agenda",
                  "text", "steps", "compare", "quotes", "timeline", "gantt",
                  "callout"],
        "charts_first": True, "max_charts": 8,
    },
    "magazine": {
        "lead": ["points", "quotes", "metrics"],
        "tail": ["todo", "risk"],
        "order": ["quotes", "text", "qa", "agenda", "groups", "people", "compare",
                  "chart", "table", "steps", "timeline", "gantt", "callout"],
        "charts_first": False, "max_charts": 6,
    },
    "premium": {
        "lead": ["metrics", "decision", "points"],
        "tail": ["todo", "risk"],
        "order": ["groups", "chart", "people", "agenda", "table", "qa", "steps",
                  "text", "compare", "quotes", "timeline", "gantt", "callout"],
        "charts_first": False, "max_charts": 6,
    },
    "cyber": {
        "lead": ["metrics", "points", "decision"],
        "tail": ["todo", "risk"],
        "order": ["chart", "metrics", "points", "groups", "table", "qa", "quotes",
                  "agenda", "people", "compare", "steps", "timeline", "gantt",
                  "text", "callout"],
        "charts_first": True, "max_charts": 8,
    },
    "markdown": {
        "lead": [], "tail": [],
        "order": list(VALID_TYPES),
        "charts_first": False, "max_charts": 99,
    },
}

# 参与 variant 微扰的块类型（可换位）
_FLEX = ("chart", "groups", "points", "people", "table", "qa", "quotes",
         "steps", "agenda", "text", "compare", "timeline", "gantt", "callout")

_DENSITIES = ("comfort", "compact", "roomy")


def profile(style):
    return PROFILES.get(style, PROFILES["classic"])


def _split(blocks, prof):
    lead, tail, body = [], [], []
    for b in blocks or []:
        t = b.get("type")
        if t in (prof.get("lead") or []):
            lead.append(b)
        elif t in (prof.get("tail") or []):
            tail.append(b)
        else:
            body.append(b)
    return lead, tail, body


def _order_body(body, prof, v):
    """正文排序：版式偏好 + 图数量上限 + variant 微扰（图前/后、可换位块轮转）。"""
    order_map = {t: i for i, t in enumerate(prof.get("order") or [])}
    body = sorted(body, key=lambda b: order_map.get(b.get("type"), 60))

    maxc = prof.get("max_charts", 7)
    charts = [b for b in body if b.get("type") == "chart"]
    if len(charts) > maxc:
        keep = charts[:maxc]
        rest = charts[maxc:]
        body = [b for b in body if b not in rest or b in keep]
        body += rest

    # variant 微扰：可换位块整体轮转
    flex_pos = [i for i, b in enumerate(body) if b.get("type") in _FLEX]
    if len(flex_pos) > 1:
        k = v % len(flex_pos)
        vals = [body[i] for i in flex_pos]
        vals = vals[k:] + vals[:k]
        for i, b in zip(flex_pos, vals):
            body[i] = b

    # variant 微扰：图整体在前 / 在后
    ch = [b for b in body if b.get("type") == "chart"]
    ot = [b for b in body if b.get("type") != "chart"]
    if prof.get("charts_first") or v % 2 == 1:
        body = ch + ot
    else:
        body = ot + ch
    return body


def arrange(blocks, style="classic", variant=0):
    """平铺块的编排（无分区时用）。

    返回 {"lead": [...], "body": [...], "tail": [...], "density": str}
    """
    prof = profile(style)
    try:
        v = abs(int(variant or 0))
    except Exception:
        v = 0
    lead, tail, body = _split(blocks, prof)
    body = _order_body(body, prof, v)
    if v % 3 == 2 and len(lead) > 1:
        lead = lead[1:] + lead[:1]
    density = _DENSITIES[v % len(_DENSITIES)]
    return {"lead": lead, "body": body, "tail": tail, "density": density}


def arrange_part(blocks, style="classic", variant=0, seed=0):
    """分区内部的块排序。

    分区是「议题」，内部仍遵守：结论先行 → 正文（版式偏好）→ 收尾（待办/风险）。
    seed 让不同分区的微扰各不相同 —— 同一份内容换一版时，每个议题的内部排布都会变。
    """
    prof = profile(style)
    try:
        v = abs(int(variant or 0))
    except Exception:
        v = 0
    try:
        v += int(seed or 0)
    except Exception:
        pass
    lead, tail, body = _split(blocks, prof)
    body = _order_body(body, prof, v)
    out = list(lead)
    if v % 3 == 2 and len(lead) > 1:
        out = lead[1:] + lead[:1]
    out += body + tail
    return out


def arrange_parts(parts, style="classic", variant=0):
    """整篇：分区之间保持模型给的叙述顺序，分区内部各自编排。"""
    out = []
    for i, p in enumerate(parts or []):
        out.append({
            "name": p.get("name") or "",
            "note": p.get("note") or "",
            "blocks": arrange_part(p.get("blocks") or [], style, variant, seed=i),
        })
    return out


def flat_blocks(arranged):
    return list(arranged.get("lead") or []) + list(arranged.get("body") or []) + \
        list(arranged.get("tail") or [])
