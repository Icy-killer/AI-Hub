#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""纪要版式风格库。

设计原则
--------
1. 内容结构由 render.py 产出（同一份 JSON），风格只负责「怎么呈现」。
2. 每个风格 = 一套 CSS 变量 + 一套排版规则，不复制渲染逻辑。
3. 风格可选、持久化（config.json 的 html_style），生成时快照进文件名。
4. 每种风格有自己的「视觉语言」：启用哪些高级组件 + 一套专属 CSS，
   换风格 = 换一套表达方式，而不是换一套配色。

风格列表
--------
classic  经典纪要   —— 章节卡片 + 决策表 + 关键指标条 + 时间轴（默认）
report   汇报分页   —— 封面抬头 + 目录 + 层级树 + 流程图
analysis 数据洞察   —— 对比矩阵 + 仪表盘 + 逻辑链 + 图表并排
brief    精要摘要   —— 大字号要点 + 徽章 + 极简清单，一屏看完
apple    极简质感   —— 大留白 + 圆角卡片 + 细微层次 + 精排
dark     深色夜幕   —— 纯平深色底 + 强对比块面 + 发光感边缘（无真光晕）

组件清单说明（components）
------------------------
每个风格声明自己启用的高级组件。渲染器只渲染「有数据」的组件 ——
数据缺失就不出框，绝不留空壳。

  kpi       关键指标条（大数字 + 说明）
  tldr      摘要导语（TL;DR 结论框）
  decision  决策卡片（负责人 + 条件）
  todo      待办卡片（负责人 + 期限 + 优先级徽章）
  timeline  议题时间轴（按节点推进，带说话人）
  compare   对比矩阵（方案 A/B 优缺点）
  flow      流程 / 逻辑链
  matrix    优先级矩阵
  risk      风险与依赖（带等级色）
  qa        问答亮点（引用块 + 说话人）
  quotes    关键原话
  agenda    议题与结论清单
  people    参会人与立场
  table     明细表
  steps     步骤
  groups    共识与分歧
  callout   要点提示
"""

# ★ 全部高级组件（渲染器能力总表）
ALL_COMPONENTS = (
    "kpi", "tldr", "decision", "todo", "timeline", "compare", "flow",
    "matrix", "risk", "qa", "quotes", "agenda", "people", "table",
    "steps", "groups", "callout",
)

STYLES = {
    "classic": {
        "label": "经典纪要",
        "desc": "结论先行 · 章节卡片 · 指标条 + 决策表 + 时间轴",
        "icon": "clipboard",
        # 视觉语言：稳重。章节卡片 + 决策表 + 关键指标条 + 时间轴
        "components": ["kpi", "charts", "text", "tldr", "decision", "timeline", "todo", "risk", "compare", "qa", "quotes", "agenda", "people"],
        "tone": "章节卡片 · 决策表 · 指标条 · 时间轴",
    },
    "report": {
        "label": "汇报分页",
        "desc": "封面抬头 · 目录 · 层级树 · 流程图",
        "icon": "clipboardcheck",
        # 视觉语言：结构化。封面式抬头 + 目录 + 层级树 + 流程图
        "components": ["kpi", "charts", "text", "agenda", "flow", "table", "decision", "todo", "timeline", "risk", "compare", "qa", "groups"],
        "tone": "封面抬头 · 目录 · 层级树 · 流程图",
    },
    "analysis": {
        "label": "数据洞察",
        "desc": "数据优先 · 对比矩阵 · 仪表盘 · 逻辑链",
        "icon": "chartbar",
        # 视觉语言：数据感。对比矩阵 + 仪表盘 + 逻辑链 + 图表并排
        "components": ["kpi", "charts", "text", "compare", "matrix", "flow", "table", "risk", "todo", "decision", "timeline", "qa", "people", "agenda"],
        "tone": "对比矩阵 · 仪表盘 · 逻辑链 · 并排图表",
    },
    "brief": {
        "label": "精要摘要",
        "desc": "一屏看完 · 大字号要点 · 徽章 · 极简清单",
        "icon": "pen",
        # 视觉语言：极简。大字号要点 + 徽章 + 极简清单（不要长文）
        "components": ["tldr", "charts", "text", "kpi", "decision", "todo", "risk", "qa", "agenda"],
        "tone": "大字号要点 · 徽章 · 极简清单",
    },
    "apple": {
        "label": "极简质感",
        "desc": "大留白 · 圆角卡片 · 细微层次 · 精排",
        "icon": "sparkle",
        # 视觉语言：克制精致。大留白 + 圆角卡片 + 细微层次 + 精排
        "components": ["kpi", "charts", "text", "tldr", "quotes", "qa", "people", "agenda", "decision", "todo", "timeline", "risk", "compare"],
        "tone": "大留白 · 圆角卡片 · 细微层次 · 精排",
    },
    "dark": {
        "label": "深色夜幕",
        "desc": "纯平深色 · 高对比块面 · 发光感边缘",
        "icon": "moon",
        # 视觉语言：高对比深色。纯平深色底 + 强对比块面 + 发光感边缘（无真光晕）
        "components": ["kpi", "charts", "text", "compare", "flow", "matrix", "decision", "todo", "timeline", "risk", "qa", "people", "table", "agenda"],
        "tone": "纯平深色 · 强对比块面 · 发光感边缘",
    },
    "magazine": {
        "label": "杂志编排",
        "desc": "大标题 · 栏式排版 · 商业杂志感",
        "icon": "books",
        # 视觉语言：编辑感。大标题 + 栏式排版 + 引文强调
        "components": ["quotes", "charts", "text", "tldr", "qa", "groups", "people", "agenda", "kpi", "decision", "todo", "timeline", "risk", "compare"],
        "tone": "大标题 · 栏式排版 · 引文强调",
    },
    "premium": {
        "label": "高级排版",
        "desc": "青蓝克制 · 章节编号 · 全横向并列图形",
        "icon": "crystal",
        # 视觉语言：克制秩序。章节编号 + 全横向并列 + 编号体系
        "components": ["kpi", "charts", "text", "agenda", "flow", "table", "compare", "decision", "todo", "timeline", "risk", "qa", "people", "quotes"],
        "tone": "章节编号 · 全横向并列 · 秩序感",
    },
    "cyber": {
        "label": "科技炫彩",
        "desc": "深空底 · 青紫对撞 · 数据仪表感",
        "icon": "wand",
        # 视觉语言：技术感。深空底 + 青紫对撞 + 数据仪表盘
        "components": ["kpi", "charts", "text", "compare", "flow", "matrix", "timeline", "table", "decision", "todo", "risk", "qa", "people", "agenda"],
        "tone": "深空底 · 青紫对撞 · 仪表盘",
    },
    "enterprise": {
        "label": "企业纪要",
        "desc": "浅色纸感 · 抬头 · 卡片分区 · 手绘示意图 · 票据对垒",
        "icon": "file",
        # 视觉语言：企业级。浅色纸感底 + hero 抬头 + card 分区
        #          + 手写 SVG 示意图 + KPI + 票据 + 对垒双卡
        "components": ["kpi", "charts", "text", "tldr", "decision", "timeline",
                       "todo", "risk", "compare", "qa", "quotes", "agenda",
                       "people", "table", "flow", "matrix"],
        "tone": "纸感底 · 抬头 · 卡片分区 · SVG 示意图",
    },
    "markdown": {
        "label": "Markdown 纯文本",
        "desc": "不渲染图形 · 一眼看清信息结构",
        "icon": "notebook",
        # 视觉语言：纯文本。信息结构优先，无图形
        "components": ["kpi", "decision", "todo", "risk", "agenda", "qa"],
        "tone": "纯文本 · 信息结构优先",
    },
}

DEFAULT_STYLE = "classic"

ORDER = ["classic", "enterprise", "report", "analysis", "brief", "apple", "dark",
         "magazine", "premium", "cyber", "markdown"]


def get_style(key):
    key = (key or "").strip().lower()
    return key if key in STYLES else DEFAULT_STYLE


def style_label(key):
    return STYLES.get(get_style(key), STYLES[DEFAULT_STYLE])["label"]


def style_icon(key):
    """风格的图标 key（对应 hub/web/v5-icons.js 的 ICON_PATHS）。"""
    return STYLES.get(get_style(key), STYLES[DEFAULT_STYLE]).get("icon", "package")


def style_components(key):
    """该风格启用的组件清单；未声明则给默认集。"""
    st = STYLES.get(get_style(key), STYLES[DEFAULT_STYLE])
    return list(st.get("components") or [])


def style_tone(key):
    """该风格的视觉语言描述（一句��）。"""
    return STYLES.get(get_style(key), STYLES[DEFAULT_STYLE]).get("tone", "")


def _icon_svg(key, size=22):
    """风格的图标 —— 内联 SVG（★ 零 emoji）。

    index.html 的风格选择器直接插入 s.emoji 字段，所以这里返回的是
    一段 <svg> 字符串而不是 emoji 字符：既不用改 index.html，
    又能保证界面上一个 emoji 都没有。
    """
    import re
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    paths = os.path.normpath(os.path.join(here, "..", "..", "web", "v5-icons.js"))
    d = ""
    try:
        with open(paths, encoding="utf-8") as f:
            src = f.read()
        m = re.search(r"ICON_PATHS\s*=\s*\{(.*?)\n\};", src, re.S)
        if m:
            mm = re.search(r"\n\s*'?%s'?\s*:\s*'(.*?)',\n" % re.escape(key),
                           m.group(1), re.S)
            if mm:
                d = mm.group(1)
    except Exception:
        d = ""
    if not d:
        d = ('<rect x="3.5" y="3.5" width="17" height="17" rx="3"/>'
             '<path d="M8 12h8M12 8v8"/>')
    return ('<svg class="sic-svg" width="%d" height="%d" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="1.7" stroke-linecap="round" '
            'stroke-linejoin="round" aria-hidden="true">%s</svg>' % (size, size, d))


def list_styles():
    return [{"id": k, "label": STYLES[k]["label"], "desc": STYLES[k]["desc"],
             "icon": STYLES[k].get("icon", "package"),
             # ★ 零 emoji：这里给的是内联 SVG 字符串
             "emoji": _icon_svg(STYLES[k].get("icon", "package")),
             "tone": STYLES[k].get("tone", ""),
             "components": list(STYLES[k].get("components") or [])}
            for k in ORDER]
