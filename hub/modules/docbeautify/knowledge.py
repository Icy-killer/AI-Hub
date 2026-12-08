"""文档美化 · 知识库（风格预设 + 汇报对象提纲规则）。

★ 本文件是本模块的「真源」：
  1. **6 种风格的真实视觉参数** —— 配色 / 字体 / 版式 / 图表样式都不一样，
     不是换个主色。渲染器（``engine.py``）只认这里的参数。
  2. **3 种汇报对象的提纲规则** —— 对象决定内容逻辑，这是本模块的核心差异化。
     「对领导 / 对平级 / 对下级」三套提纲结构完全不同，严格执行。

**分工**
------
- 风格参数、提纲骨架 → 这里（代码，稳定的规则）
- 把原文按提纲重排 → ``ai_helper.py``（AI），失败走 ``fallback_outline()``
- 落笔成文 → ``engine.py``（python-pptx / python-docx / openpyxl）
"""
from __future__ import annotations

import os
import re
from typing import Any

# ================================================================
# 一、6 种风格预设
# ================================================================
# palette: 主色 / 辅色 / 强调 / 背景 / 文字 / 次文字 / 分割线 / 图表色板
# font:    标题西文 / 标题中文 / 正文字体 / 数字字体（数字决定「数据感」）
# layout:  画布比例、边距、栅格列数、圆角、标题位置、留白比例、图表密度

STYLES: dict[str, dict[str, Any]] = {
    # ------------------------------------------------------------
    # 1. 商务汇报 —— 对领导
    # ------------------------------------------------------------
    "business": {
        "key": "business",
        "name": "商务汇报",
        "summary": "深蓝藏青，图表导向，数据突出，留白克制",
        "audience_hint": "leader",
        "palette": {
            "primary": "1F3864",      # 藏青
            "secondary": "2E5C8A",    # 中蓝
            "accent": "C9A227",       # 金
            "bg": "FFFFFF",
            "bg_alt": "F4F6FA",
            "text": "1A1F2E",
            "text2": "5A6478",
            "line": "D8DEE9",
            "series": ["1F3864", "2E5C8A", "C9A227", "6C8EBF", "8C6D3F", "A23B3B"],
        },
        "font": {
            "title": "Georgia",
            # ★ macOS 实测：Source Han Serif SC（思源宋体）**没装**
            #   → 换成 macOS 自带的 Songti SC（华文宋体），同为衬线中文
            "title_cn": "Songti SC",
            "body": "Arial",
            "body_cn": "PingFang SC",
            "number": "Georgia",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.055,
            "cols": 12,
            "radius": 0,
            "title_pos": "top-left",
            "whitespace": 0.32,
            "chart_density": 0.62,
            "title_size": 30,
            "body_size": 14,
            "kpi_size": 40,
            "rule_line": True,        # 标题下细横线
            "card_fill": "bg_alt",
        },
    },
    # ------------------------------------------------------------
    # 2. 简洁科技 —— 对平级
    # ------------------------------------------------------------
    "tech": {
        "key": "tech",
        "name": "简洁科技",
        "summary": "白底单色强调，无衬线，栅格清晰",
        "audience_hint": "peer",
        "palette": {
            "primary": "111827",
            "secondary": "374151",
            "accent": "0EA5E9",
            "bg": "FFFFFF",
            "bg_alt": "F8FAFC",
            "text": "0B1220",
            "text2": "64748B",
            "line": "E2E8F0",
            "series": ["0EA5E9", "111827", "38BDF8", "94A3B8", "22D3EE", "475569"],
        },
        "font": {
            "title": "Helvetica Neue",
            "title_cn": "PingFang SC",
            "body": "Helvetica Neue",
            "body_cn": "PingFang SC",
            "number": "Helvetica Neue",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.06,
            "cols": 12,
            "radius": 6,
            "title_pos": "top-left",
            "whitespace": 0.38,
            "chart_density": 0.5,
            "title_size": 26,
            "body_size": 13,
            "kpi_size": 36,
            "rule_line": False,
            "card_fill": "bg_alt",
        },
    },
    # ------------------------------------------------------------
    # 3. 温润人文 —— 对下级/团队
    # ------------------------------------------------------------
    "human": {
        "key": "human",
        "name": "温润人文",
        "summary": "米白底，圆角，柔和色，图标化",
        "audience_hint": "team",
        "palette": {
            "primary": "5C4A3D",
            "secondary": "8C6F5B",
            "accent": "D98E63",
            "bg": "FBF7F0",
            "bg_alt": "F3EADD",
            "text": "3A322C",
            "text2": "7A6A5C",
            "line": "E0D4C2",
            "series": ["D98E63", "7FA88B", "C4A484", "8FA9C4", "B98FA0", "6E8B74"],
        },
        "font": {
            "title": "Avenir",
            "title_cn": "PingFang SC",
            "body": "Avenir",
            "body_cn": "PingFang SC",
            "number": "Avenir",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.07,
            "cols": 9,
            "radius": 16,
            "title_pos": "top-left",
            "whitespace": 0.42,
            "chart_density": 0.36,
            "title_size": 26,
            "body_size": 14,
            "kpi_size": 34,
            "rule_line": False,
            "card_fill": "bg_alt",
        },
    },
    # ------------------------------------------------------------
    # 4. 学术严谨 —— 论文/报告
    # ------------------------------------------------------------
    "academic": {
        "key": "academic",
        "name": "学术严谨",
        "summary": "衬线标题，图表编号，参考文献",
        "audience_hint": "peer",
        "palette": {
            "primary": "1F1F1F",
            "secondary": "4A4A4A",
            "accent": "7A2E2E",
            "bg": "FFFFFF",
            "bg_alt": "F7F6F3",
            "text": "111111",
            "text2": "555555",
            "line": "DADADA",
            "series": ["1F1F1F", "7A2E2E", "4A4A4A", "8C8C8C", "3D5A80", "6B4E2E"],
        },
        "font": {
            "title": "Times New Roman",
            "title_cn": "Songti SC",
            "body": "Times New Roman",
            "body_cn": "Songti SC",
            "number": "Times New Roman",
        },
        "layout": {
            "ratio": "4:3",
            "margin": 0.08,
            "cols": 10,
            "radius": 0,
            "title_pos": "top-center",
            "whitespace": 0.34,
            "chart_density": 0.55,
            "title_size": 24,
            "body_size": 13,
            "kpi_size": 28,
            "rule_line": True,
            "card_fill": "bg_alt",
            "figure_caption": True,     # 图表编号 + 题注
        },
    },
    # ------------------------------------------------------------
    # 5. 数据密集 —— 投行/尽调
    # ------------------------------------------------------------
    "dense": {
        "key": "dense",
        "name": "数据密集",
        "summary": "表格为主，色彩克制，高信息密度",
        "audience_hint": "leader",
        "palette": {
            "primary": "203040",
            "secondary": "445566",
            "accent": "B7791F",
            "bg": "FFFFFF",
            "bg_alt": "F2F4F6",
            "text": "16202B",
            "text2": "5A6672",
            "line": "C9D1D8",
            "series": ["203040", "445566", "B7791F", "7A8B99", "2C5F7A", "8A5A44"],
        },
        "font": {
            "title": "Arial Narrow",
            "title_cn": "Heiti SC",
            "body": "Arial",
            "body_cn": "Heiti SC",
            "number": "Arial Narrow",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.04,
            "cols": 16,
            "radius": 0,
            "title_pos": "top-left",
            "whitespace": 0.2,
            "chart_density": 0.82,
            "title_size": 21,
            "body_size": 10.5,
            "kpi_size": 26,
            "rule_line": True,
            "card_fill": "bg_alt",
            "table_first": True,        # 表格优先于图
        },
    },
    # ------------------------------------------------------------
    # 6. 演示冲击 —— 发布会
    # ------------------------------------------------------------
    "impact": {
        "key": "impact",
        "name": "演示冲击",
        "summary": "大字，留白，强对比，关键数字放大",
        "audience_hint": "leader",
        "palette": {
            "primary": "0A0A0A",
            "secondary": "2B2B2B",
            "accent": "FF3B30",
            "bg": "FFFFFF",
            "bg_alt": "F5F5F7",
            "text": "000000",
            "text2": "6E6E73",
            "line": "E0E0E0",
            "series": ["0A0A0A", "FF3B30", "2B2B2B", "8E8E93", "FF9500", "34C759"],
        },
        "font": {
            "title": "Helvetica Neue",
            "title_cn": "PingFang SC",
            "body": "Helvetica Neue",
            "body_cn": "PingFang SC",
            "number": "Helvetica Neue",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.08,
            "cols": 6,
            "radius": 0,
            "title_pos": "center",
            "whitespace": 0.55,
            "chart_density": 0.3,
            # ★ 2026-12-04：字号从 44/18/72 缩到 30/12/50。
            #   原值是按 ~1280px 宽的画布设计的，而 PPT 画布是 960×540pt
            #   → 大一号都放不下 → 验收器报「文字溢出 + 重叠」（实测 impact/team 失败）。
            #   其它 5 种风格本来就是 960 基准（21~30pt），只有 impact 偏大。
            "title_size": 30,
            "body_size": 12,
            "kpi_size": 50,
            "rule_line": False,
            "card_fill": "bg_alt",
        },
    },
    # ------------------------------------------------------------
    # 7. 极简黑白 —— 打印/材料（新增 2026-12-06）
    # ------------------------------------------------------------
    "minimal": {
        "key": "minimal",
        "name": "极简黑白",
        "summary": "纯黑白灰，无彩色，克制到只剩信息本身",
        "audience_hint": "peer",
        "palette": {
            "primary": "111111",
            "secondary": "555555",
            "accent": "000000",
            "bg": "FFFFFF",
            "bg_alt": "F5F5F5",
            "text": "000000",
            "text2": "6B6B6B",
            "line": "DCDCDC",
            "series": ["111111", "555555", "888888", "BBBBBB", "333333", "999999"],
        },
        "font": {
            "title": "Helvetica Neue",
            "title_cn": "PingFang SC",
            "body": "Helvetica Neue",
            "body_cn": "PingFang SC",
            "number": "Helvetica Neue",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.075,
            "cols": 10,
            "radius": 0,
            "title_pos": "top-left",
            "whitespace": 0.46,
            "chart_density": 0.42,
            "title_size": 25,
            "body_size": 13,
            "kpi_size": 34,
            "rule_line": True,
            "card_fill": "bg_alt",
        },
    },
    # ------------------------------------------------------------
    # 8. 政务蓝 —— 政府/事业单位汇报（新增 2026-12-06）
    # ------------------------------------------------------------
    "government": {
        "key": "government",
        "name": "政务蓝",
        "summary": "标准政务蓝，金色点缀，稳重规范",
        "audience_hint": "leader",
        "palette": {
            "primary": "1B4F9C",
            "secondary": "2E6BC4",
            "accent": "C8A044",
            "bg": "FFFFFF",
            "bg_alt": "EEF3FA",
            "text": "14213D",
            "text2": "54637D",
            "line": "CEDAEA",
            "series": ["1B4F9C", "2E6BC4", "C8A044", "5B8DD9", "7A6A9B", "9E4B4B"],
        },
        "font": {
            "title": "Songti SC",
            "title_cn": "Songti SC",
            "body": "Arial",
            "body_cn": "PingFang SC",
            "number": "Arial",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.06,
            "cols": 12,
            "radius": 2,
            "title_pos": "top-left",
            "whitespace": 0.3,
            "chart_density": 0.6,
            "title_size": 28,
            "body_size": 14,
            "kpi_size": 38,
            "rule_line": True,
            "card_fill": "bg_alt",
        },
    },
    # ------------------------------------------------------------
    # 9. 医疗健康 —— 医院/健康科普（新增 2026-12-06）
    # ------------------------------------------------------------
    "medical": {
        "key": "medical",
        "name": "医疗健康",
        "summary": "青绿冷静，洁净感，适合健康与医疗场景",
        "audience_hint": "peer",
        "palette": {
            "primary": "0E6E6E",
            "secondary": "1B8A8A",
            "accent": "E07A5F",
            "bg": "FFFFFF",
            "bg_alt": "EAF6F5",
            "text": "10302F",
            "text2": "5A7E7D",
            "line": "C6E0DF",
            "series": ["0E6E6E", "1B8A8A", "E07A5F", "4FB3A9", "7A9E9F", "C25E52"],
        },
        "font": {
            "title": "Avenir Next",
            "title_cn": "PingFang SC",
            "body": "Avenir Next",
            "body_cn": "PingFang SC",
            "number": "Avenir Next",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.065,
            "cols": 11,
            "radius": 10,
            "title_pos": "top-left",
            "whitespace": 0.36,
            "chart_density": 0.52,
            "title_size": 27,
            "body_size": 13.5,
            "kpi_size": 36,
            "rule_line": False,
            "card_fill": "bg_alt",
        },
    },
    # ------------------------------------------------------------
    # 10. 金融墨绿 —— 银行/资管/咨询（新增 2026-12-06）
    # ------------------------------------------------------------
    "finance": {
        "key": "finance",
        "name": "金融墨绿",
        "summary": "墨绿加米金，机构气质，适合投行与资管",
        "audience_hint": "leader",
        "palette": {
            "primary": "13382E",
            "secondary": "1F5646",
            "accent": "B08D57",
            "bg": "FCFCF9",
            "bg_alt": "F0F3EF",
            "text": "16241F",
            "text2": "5F6F68",
            "line": "D5DED7",
            "series": ["13382E", "1F5646", "B08D57", "4A7C6C", "8A6E4B", "9E3B32"],
        },
        "font": {
            "title": "Optima",
            "title_cn": "Songti SC",
            "body": "Arial",
            "body_cn": "PingFang SC",
            "number": "Optima",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.065,
            "cols": 12,
            "radius": 3,
            "title_pos": "top-left",
            "whitespace": 0.34,
            "chart_density": 0.68,
            "title_size": 27,
            "body_size": 13,
            "kpi_size": 38,
            "rule_line": True,
            "card_fill": "bg_alt",
        },
    },
    # ------------------------------------------------------------
    # 11. 教育讲堂 —— 教学/培训/课件（新增 2026-12-06）
    # ------------------------------------------------------------
    "education": {
        "key": "education",
        "name": "教育讲堂",
        "summary": "暖橙活力，大圆角，步骤与要点友好",
        "audience_hint": "team",
        "palette": {
            "primary": "B45309",
            "secondary": "D97706",
            "accent": "2563EB",
            "bg": "FFFDF9",
            "bg_alt": "FDF1E3",
            "text": "3A2A18",
            "text2": "8A7358",
            "line": "EAD9C2",
            "series": ["B45309", "D97706", "2563EB", "F59E0B", "7C9A6D", "DC5A5A"],
        },
        "font": {
            "title": "Avenir Next",
            "title_cn": "PingFang SC",
            "body": "Avenir Next",
            "body_cn": "PingFang SC",
            "number": "Avenir Next",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.07,
            "cols": 9,
            "radius": 18,
            "title_pos": "top-left",
            "whitespace": 0.4,
            "chart_density": 0.4,
            "title_size": 27,
            "body_size": 14,
            "kpi_size": 36,
            "rule_line": False,
            "card_fill": "bg_alt",
        },
    },
    # ------------------------------------------------------------
    # 12. 品牌发布 —— 产品发布会/对外宣讲（新增 2026-12-06）
    # ------------------------------------------------------------
    "launch": {
        "key": "launch",
        "name": "品牌发布",
        "summary": "深色底高对比，聚光灯打在标题上",
        "audience_hint": "leader",
        "palette": {
            "primary": "5B2C6F",
            "secondary": "8E44AD",
            "accent": "F5B041",
            "bg": "1A1025",
            "bg_alt": "271638",
            "text": "F5F0FA",
            "text2": "B9A8C9",
            "line": "3E2A52",
            "series": ["F5B041", "8E44AD", "4FC3F7", "F06292", "81C784", "FFB74D"],
        },
        "font": {
            "title": "Futura",
            "title_cn": "PingFang SC",
            "body": "Avenir Next",
            "body_cn": "PingFang SC",
            "number": "Futura",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.085,
            "cols": 6,
            "radius": 0,
            "title_pos": "center",
            "whitespace": 0.56,
            "chart_density": 0.3,
            "title_size": 30,
            "body_size": 12.5,
            "kpi_size": 48,
            "rule_line": False,
            "card_fill": "bg_alt",
        },
    },
    # ------------------------------------------------------------
    # 13. 汇报图表 —— 纯数据看板（新增 2026-12-06）
    # ------------------------------------------------------------
    "dataviz": {
        "key": "dataviz",
        "name": "汇报图表",
        "summary": "图表优先，配色遵循可辨色序，图表密度高",
        "audience_hint": "peer",
        "palette": {
            "primary": "2C3E50",
            "secondary": "34495E",
            "accent": "16A085",
            "bg": "FFFFFF",
            "bg_alt": "F4F6F7",
            "text": "1A252F",
            "text2": "5D6D7E",
            "line": "D5DBDB",
            # ★ 顺序取自 matplotlib tab10 的变体（色相拉开、明度递减）
            "series": ["2C3E50", "16A085", "C0392B", "2980B9", "8E44AD",
                       "D35400", "27AE60", "7F8C8D"],
        },
        "font": {
            "title": "Helvetica Neue",
            "title_cn": "PingFang SC",
            "body": "Helvetica Neue",
            "body_cn": "PingFang SC",
            "number": "Helvetica Neue",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.05,
            "cols": 14,
            "radius": 4,
            "title_pos": "top-left",
            "whitespace": 0.22,
            "chart_density": 0.88,
            "title_size": 22,
            "body_size": 11.5,
            "kpi_size": 30,
            "rule_line": True,
            "card_fill": "bg_alt",
            "table_first": True,
        },
    },
    # ------------------------------------------------------------
    # 14. 生态自然 —— 环保/农业/ESG（新增 2026-12-06）
    # ------------------------------------------------------------
    "eco": {
        "key": "eco",
        "name": "生态自然",
        "summary": "苔绿与土褐，自然柔和，适合 ESG 与农业主题",
        "audience_hint": "peer",
        "palette": {
            "primary": "3F5D45",
            "secondary": "6B8F71",
            "accent": "C97B3C",
            "bg": "FCFCF7",
            "bg_alt": "EFF3E9",
            "text": "24352A",
            "text2": "6A7D6E",
            "line": "D5DFD0",
            "series": ["3F5D45", "6B8F71", "C97B3C", "9CB596", "8A6A4F", "5E8A6B"],
        },
        "font": {
            "title": "Gill Sans",
            "title_cn": "Songti SC",
            "body": "Avenir",
            "body_cn": "PingFang SC",
            "number": "Avenir",
        },
        "layout": {
            "ratio": "16:9",
            "margin": 0.07,
            "cols": 10,
            "radius": 14,
            "title_pos": "top-left",
            "whitespace": 0.4,
            "chart_density": 0.46,
            "title_size": 26,
            "body_size": 13.5,
            "kpi_size": 35,
            "rule_line": False,
            "card_fill": "bg_alt",
        },
    },
}

# ★ 顺序即界面上的排列顺序（先放最常用的 6 个，再放新增的）
STYLE_ORDER = [
    "business", "tech", "human", "academic", "dense", "impact",
    "minimal", "government", "medical", "finance",
    "education", "launch", "dataviz", "eco",
]


def list_styles() -> list[dict[str, Any]]:
    """给界面用的风格卡片列表（带配色预览值 + 完整参数）。

    ★ 2026-12-06：风格扩到 14 条后，光给 4 个色块不够用了 ——
      界面要能展示「配色方案 / 字体方案 / 版式参数 / 图形风格 / 适用场景」，
      所以这里把风格里的这些字段全量吐出来，前端直接渲染成详情卡。
    """
    out = []
    for k in STYLE_ORDER:
        s = STYLES[k]
        # ★ 颜色必须带 # —— 少了 # 浏览器认不出来（CSS 会当成非法值丢弃）
        def _hex(c: str) -> str:
            c = str(c or "").strip()
            return c if c.startswith("#") else "#" + c
        pal = s["palette"]
        lay = s["layout"]
        fnt = s["font"]
        out.append({
            "key": s["key"], "name": s["name"], "summary": s["summary"],
            "audience_hint": s["audience_hint"],
            "swatches": [_hex(pal["primary"]), _hex(pal["accent"]),
                         _hex(pal["bg_alt"]), _hex(pal["text"])],
            "font_title": fnt["title"],
            "ratio": lay["ratio"],
            # ---- 详情卡要用的完整参数 ----
            "palette": {
                "primary": _hex(pal["primary"]),
                "secondary": _hex(pal["secondary"]),
                "accent": _hex(pal["accent"]),
                "bg": _hex(pal["bg"]),
                "bg_alt": _hex(pal["bg_alt"]),
                "text": _hex(pal["text"]),
                "text2": _hex(pal["text2"]),
                "line": _hex(pal["line"]),
                "series": [_hex(c) for c in pal.get("series", [])],
            },
            "fonts": {
                "title": fnt.get("title", ""),
                "title_cn": fnt.get("title_cn", ""),
                "body": fnt.get("body", ""),
                "body_cn": fnt.get("body_cn", ""),
                "number": fnt.get("number", ""),
            },
            "layout": {
                "ratio": lay.get("ratio", "16:9"),
                "margin": lay.get("margin", 0.06),
                "cols": lay.get("cols", 12),
                "title_size": lay.get("title_size", 26),
                "body_size": lay.get("body_size", 13),
                "kpi_size": lay.get("kpi_size", 36),
                "title_pos": lay.get("title_pos", "top-left"),
                "whitespace": lay.get("whitespace", 0.34),
                "chart_density": lay.get("chart_density", 0.5),
            },
            "shape": {
                "radius": lay.get("radius", 0),
                "stroke": lay.get("stroke", 0.75),
                "rule_line": bool(lay.get("rule_line", False)),
                "card_fill": lay.get("card_fill", "bg_alt"),
                "table_first": bool(lay.get("table_first", False)),
                "figure_caption": bool(lay.get("figure_caption", False)),
            },
            "scenarios": SCENARIOS.get(k, []),
        })
    return out


# 每条风格的适用场景（界面详情卡里显示）
SCENARIOS: dict[str, list[str]] = {
    "business": ["对上汇报", "季度经营分析", "项目复盘"],
    "tech": ["技术方案评审", "产品迭代同步", "团队周会"],
    "human": ["团队内部分享", "新人培训", "文化宣导"],
    "academic": ["论文与课题汇报", "评审答辩", "研究进展报告"],
    "dense": ["投行尽调", "尽职调查报告", "数据密集型台账"],
    "impact": ["产品发布会", "对外宣讲", "战略启动会"],
    "minimal": ["打印材料", "单色复印", "极简风格偏好"],
    "government": ["政府工作汇报", "事业单位述职", "政策宣讲"],
    "medical": ["医院工作汇报", "健康科普", "临床路径说明"],
    "finance": ["银行内部汇报", "资管产品介绍", "融资路演"],
    "education": ["课堂教学课件", "培训讲义", "新员工入职培训"],
    "launch": ["品牌发布会", "新品亮相", "对外宣讲"],
    "dataviz": ["数据看板汇报", "运营指标分析", "周报月报"],
    "eco": ["ESG 报告", "农业项目汇报", "生态环保说明"],
}


def get_style(key: str) -> dict[str, Any]:
    return STYLES.get(key, STYLES["business"])


# ================================================================
# 二、3 种汇报对象的提纲规则
# ================================================================
# 每个对象一套「页面序列」。每一页声明：
#   kind   页面类型（决定版式）
#   title  页面标题
#   need   页面必须回答的问题（AI 重排时按这个去原文里找）
#   want   该页期望有的元素（kpi / chart / table / gantt / list / steps）
#
# ★ 严格执行：生成器按这个序列逐页填内容，不许少、不许换顺序。

AUDIENCE_NAMES = {
    "leader": "对领导（上级）",
    "peer": "对平级（同级）",
    "team": "对下级（团队成员）",
}

AUDIENCE_SUMMARIES = {
    "leader": "重目标、关键成果、投入产出、风险、决策项；图表要多，关键数字放大，每页一句话结论",
    "peer": "重目标、规划路径、关键时间节点（甘特图）、主要输出物、协作需求；明确谁在什么时候交什么",
    "team": "重目标、节奏（周/日）、关键注意项、规则与红线、模板示例；语气直接可执行，多用「怎么做」",
}

# ---- 对领导 ----
LEADER_OUTLINE: list[dict[str, Any]] = [
    {"kind": "cover", "title": "封面", "need": "主题、周期、汇报人", "want": []},
    {"kind": "conclusion", "title": "一句话结论",
     "need": "整件事的最核心结论是什么（一句话，必须带数字或明确判断）", "want": ["kpi"]},
    {"kind": "kpi", "title": "关键成果",
     "need": "目标达成了多少 —— 列出关键指标的实际值与目标值", "want": ["kpi", "chart"]},
    {"kind": "chart", "title": "趋势对比",
     "need": "指标随时间怎么变的 / 和基准比差多少", "want": ["chart"]},
    {"kind": "chart", "title": "投入产出",
     "need": "投入了多少资源、换回了什么收益，ROI 多少", "want": ["chart", "table"]},
    {"kind": "table", "title": "里程碑",
     "need": "关键节点与完成情况（简化版里程碑表）", "want": ["table"]},
    {"kind": "list", "title": "风险",
     "need": "有哪些风险、影响多大、准备怎么应对", "want": ["list"]},
    {"kind": "decision", "title": "需要决策的事项",
     "need": "要领导拍板什么、什么时候要、不给会怎样", "want": ["list", "kpi"]},
]

# ---- 对平级 ----
PEER_OUTLINE: list[dict[str, Any]] = [
    {"kind": "cover", "title": "封面", "need": "主题、周期、团队", "want": []},
    {"kind": "conclusion", "title": "一句话结论",
     "need": "这件事要大家一起达成什么", "want": []},
    {"kind": "list", "title": "目标",
     "need": "总目标是什么，拆成哪几条可验收的目标", "want": ["list"]},
    {"kind": "gantt", "title": "规划路径与关键节点",
     "need": "谁在什么时候交什么 —— 需要里程碑和时间点", "want": ["gantt", "table"]},
    {"kind": "table", "title": "主要输出物",
     "need": "每个阶段产出什么东西（交付物清单）", "want": ["table"]},
    {"kind": "chart", "title": "依赖与接口",
     "need": "依赖谁、接口在哪、卡点是什么", "want": ["chart", "list"]},
    {"kind": "list", "title": "协作需求",
     "need": "需要其他团队配合什么、需要什么支持", "want": ["list"]},
]

# ---- 对下级 ----
TEAM_OUTLINE: list[dict[str, Any]] = [
    {"kind": "cover", "title": "封面", "need": "主题、周期、团队", "want": []},
    {"kind": "list", "title": "目标",
     "need": "这周/这轮要拿到什么结果（具体到可验收）", "want": ["list"]},
    {"kind": "table", "title": "节奏",
     "need": "按周/按日排的节奏表 —— 谁哪天做什么", "want": ["table"]},
    {"kind": "checklist", "title": "关键注意项",
     "need": "容易出错的地方，每条写成可核对的动作", "want": ["checklist"]},
    {"kind": "rules", "title": "规则与红线",
     "need": "必须遵守的规则，明确写出不允许做什么", "want": ["rules"]},
    {"kind": "steps", "title": "操作步骤",
     "need": "怎么做 —— 分步骤写清楚，每步有产出", "want": ["steps"]},
    {"kind": "example", "title": "模板示例",
     "need": "给一个填好的样例，让人照着抄", "want": ["example"]},
]

AUDIENCE_OUTLINES: dict[str, list[dict[str, Any]]] = {
    "leader": LEADER_OUTLINE,
    "peer": PEER_OUTLINE,
    "team": TEAM_OUTLINE,
}


def get_outline(audience: str) -> list[dict[str, Any]]:
    return AUDIENCE_OUTLINES.get(audience, AUDIENCE_OUTLINES["leader"])


def list_audiences() -> list[dict[str, Any]]:
    out = []
    for k in ("leader", "peer", "team"):
        ol = get_outline(k)
        out.append({
            "key": k,
            "name": AUDIENCE_NAMES[k],
            "summary": AUDIENCE_SUMMARIES[k],
            "sections": [{"title": s["title"], "need": s["need"]} for s in ol],
            "has_gantt": any(s["kind"] == "gantt" for s in ol),
            "chart_count": sum(1 for s in ol if "chart" in s.get("want", [])),
        })
    return out


# ================================================================
# 三、页面类型 → 版式
# ================================================================
# kind 决定这一页长什么样（引擎按此渲染）
PAGE_KINDS: dict[str, dict[str, Any]] = {
    "cover":       {"desc": "封面：大标题 + 副标题 + 元信息", "icon": "▣"},
    "conclusion":  {"desc": "一句话结论：一句加粗大字 + 可选 KPI 条", "icon": "◆"},
    "kpi":         {"desc": "关键指标：数字卡片 + 简短注解", "icon": "▮"},
    "chart":       {"desc": "图表页：图表 + 一句话解读", "icon": "◨"},
    "table":       {"desc": "表格页：表格 + 结论行", "icon": "▦"},
    "gantt":       {"desc": "甘特图：时间轴条形 + 责任标记", "icon": "▤"},
    "list":        {"desc": "条目页：要点列表，每条带小标题与说明", "icon": "☰"},
    "checklist":   {"desc": "清单页：可勾选的注意事项", "icon": "☑"},
    "rules":       {"desc": "规则页：允许 / 不允许 两栏", "icon": "⚑"},
    "steps":       {"desc": "步骤页：编号步骤，每步有产出", "icon": "①②"},
    "decision":    {"desc": "决策页：待拍板事项 + 影响 + 时限", "icon": "✦"},
    "example":     {"desc": "示例页：模板样例（原文 + 建议填写）", "icon": "✎"},
}


# ================================================================
# 四、输入格式 → 建议输出
# ================================================================
EXT_KIND = {
    ".pptx": "pptx", ".docx": "docx", ".xlsx": "xlsx",
    ".txt": "text", ".md": "text", ".csv": "xlsx",
}

OUT_FORMAT_NAMES = {
    "pptx": "PPT", "docx": "Word", "xlsx": "Excel", "html": "HTML",
}


def suggest_out_formats(source_ext: str) -> list[str]:
    """输入格式 → 建议可输出格式（相同格式优先，交叉输出也允许）。"""
    kind = EXT_KIND.get(source_ext.lower(), "text")
    if kind == "pptx":
        return ["pptx", "html", "docx", "xlsx"]
    if kind == "docx":
        return ["docx", "html", "pptx", "xlsx"]
    if kind == "xlsx":
        return ["xlsx", "html", "docx", "pptx"]
    return ["pptx", "html", "docx", "xlsx"]


def output_formats() -> list[dict[str, str]]:
    return [{"key": k, "name": v} for k, v in OUT_FORMAT_NAMES.items()]


# ================================================================
# 五、关键词 → 段落类型（规则兜底用，AI 不可用时靠它分派）
# ================================================================
# 用于 fallback_outline()：把原文段落打上类型标签
PARAGRAPH_TAGS: list[tuple[str, tuple[str, ...]]] = [
    ("objective",  ("目标", "目的", "愿景", "要达成", "希望通过", "O")),
    ("milestone",  ("里程碑", "节点", "时间表", "排期", "计划完成", "交付时间", "deadline")),
    ("roi",        ("投入", "产出", "roi", "回报", "成本", "收益", "预算", "人力投入")),
    ("risk",       ("风险", "隐患", "问题", "挑战", "阻塞", "延期", "不确定性")),
    ("decision",   ("决策", "拍板", "请示", "需要批准", "待定", "授权", "审批")),
    ("output",     ("交付物", "输出物", "产出物", "交付", "文档", "报告", "原型", "接口")),
    ("owner",      ("负责", "责任人", "owner", "由.{1,8}负责", "对接人", "协办")),
    ("rule",       ("规则", "红线", "禁止", "不允许", "必须", "要求", "规范", "不得")),
    ("attention",  ("注意", "小心", "容易错", "坑", "风险提示", "留意", "切记")),
    ("metric",     ("指标", "kpi", "完成率", "提升", "增长", "下降", "%", "倍")),
    ("collab",     ("协作", "配合", "依赖", "接口", "联调", "对齐", "协同")),
    ("step",       ("步骤", "第一步", "先", "再", "然后", "流程", "操作")),
]

# 数值型指标的识别：含数字 + 单位
METRIC_UNITS = ("%", "％", "倍", "万", "亿", "千", "元", "人", "天", "周", "月",
                "个", "次", "单", "条", "分", "秒")


def tag_paragraph(text: str) -> str:
    """规则兜底：给一段文字打类型标签。"""
    t = str(text or "")
    low = t.lower()
    for tag, kws in PARAGRAPH_TAGS:
        for kw in kws:
            if kw in low:
                return tag
    return "other"


def looks_like_metric(text: str) -> bool:
    """一段话里有没有像样的数字（用于 KPI 抽取）。"""
    import re
    t = str(text or "")
    nums = re.findall(r"\d+(?:\.\d+)?", t)
    if not nums:
        return False
    for u in METRIC_UNITS:
        if u in t:
            return True
    # 纯数字短语（如「提升 12.3%」）已含 % ；「ROI 2.4」这类带单位词也算
    if re.search(r"(ROI|roi|倍|率|值)", t):
        return True
    return False


def extract_metric_pairs(text: str) -> list[tuple[str, str]]:
    """从一句里抽 (指标名, 数值) 对，尽量成对（"完成率 85%"）。"""
    import re
    t = str(text or "").strip()
    out: list[tuple[str, str]] = []
    # 「完成率 85%」/「完成率85%」/「完成率：85%」
    for m in re.finditer(r"([一-龥A-Za-z][一-龥A-Za-z0-9_（）()·\- ]{1,18}?)\s*[:：]?\s*"
                         r"(\d+(?:\.\d+)?\s*(?:%|％|倍|万|亿|元|人|天|周|个月|个|次|单|条|分))",
                         t):
        name = m.group(1).strip(" 　:：-—·（）()")
        val = m.group(2).strip()
        if name and val:
            out.append((name[-16:], val))
    return out[:4]


# ================================================================
# 六、规则兜底：AI 不可用时，按对象重排原文
# ================================================================
# ★ 思路：把原文段落先按类型打标签（PARAGRAPH_TAGS），
#   再按「对象 → 页面类型」把标签对应到页面上。
#   规则打不出来的页面（如甘特图）用原文里的时间线索硬凑。

def classify_blocks(parsed: dict[str, Any]) -> dict[str, list[str]]:
    """把解析结果按段落类型分桶。

    ★ **按小节标题分桶** —— 不能只按句内关键词。
      原文常见结构是「## 风险」下面写三四句话，
      句子里可能带「完成」「进度」这类词，只看句内关键词就会把风险
      误分到里程碑桶里。所以先记住当前所在的小节标题，
      小节标题的优先级高于句内关键词。
    """
    buckets: dict[str, list[str]] = {
        "objective": [], "milestone": [], "roi": [], "risk": [],
        "decision": [], "output": [], "owner": [], "rule": [],
        "attention": [], "metric": [], "collab": [], "step": [],
        "other": [],
    }
    # 标题 → 桶名（小节标题优先）
    HEADING_TO_TAG = {
        "目标": "objective", "目的": "objective", "背景": "objective",
        "现状": "objective", "概述": "objective", "简介": "objective",
        "成果": "metric", "结果": "metric", "成效": "metric",
        "关键成果": "metric", "数据": "metric", "指标": "metric",
        "投入产出": "roi", "投入": "roi", "产出": "roi", "成本": "roi",
        "收益": "roi", "价值": "roi", "资源": "roi",
        "风险": "risk", "挑战": "risk", "问题": "risk", "隐患": "risk",
        "决策": "decision", "请示": "decision", "待办": "decision",
        "输出物": "output", "交付物": "output", "产出物": "output",
        "里程碑": "milestone", "计划": "milestone", "排期": "milestone",
        "进度": "milestone", "时间表": "milestone", "节奏": "milestone",
        "规则": "rule", "红线": "rule", "规范": "rule", "要求": "rule",
        "注意": "attention", "注意事项": "attention", "提醒": "attention",
        "协作": "collab", "依赖": "collab", "接口": "collab",
        "对接": "collab", "协同": "collab",
        "步骤": "step", "操作": "step", "做法": "step", "流程": "step",
        "示例": "other", "模板": "other", "样例": "other",
    }

    def heading_tag(text: str) -> str:
        """从小节标题里认出桶名（取最长的匹配词）。"""
        t = str(text or "").strip()
        best = ""
        for key, tag in HEADING_TO_TAG.items():
            if key in t and len(key) > len(best):
                best = key
                tag_ = tag
        return tag_ if best else ""

    cur_tag = ""
    for b in parsed.get("blocks") or []:
        t = b.get("type")
        if t == "heading":
            tg = heading_tag(b.get("text", ""))
            if tg:
                cur_tag = tg
            continue
        if t == "table":
            continue
        text = b.get("text", "")
        if not text:
            continue
        if cur_tag:
            # 小节内：如果这一句本身是很强的信号（指标 / 责任人），可以覆盖
            strong = tag_paragraph(text)
            if strong in ("metric", "owner", "decision") and cur_tag != strong:
                buckets[strong].append(text)
            else:
                buckets[cur_tag].append(text)
            continue
        buckets[tag_paragraph(text)].append(text)
    return buckets


def _to_bullets(lines: list[str], limit: int = 6) -> list[dict[str, str]]:
    """把若干行变成要点（head = 首句前半，text = 后半或全文）。"""
    out = []
    for ln in lines[:limit]:
        ln = ln.strip()
        if not ln:
            continue
        head, sep, rest = ln.partition("：")
        if not sep:
            head, sep, rest = ln.partition("，")
        if not sep:
            head, sep, rest = ln.partition(" ")
        out.append({"head": (head or ln)[:24].strip(),
                    "text": (rest.strip() or ln)[:160]})
    return out


def _kpis_from(buckets: dict[str, list[str]],
                parsed: dict[str, Any], limit: int = 4) -> list[dict[str, str]]:
    """抽 KPI：优先原文里的指标句，其次表格数值列。"""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for ln in buckets.get("metric", []) + buckets.get("roi", []):
        for name, val in extract_metric_pairs(ln):
            if name in seen:
                continue
            seen.add(name)
            out.append({"name": name, "value": val, "note": ln[:60]})
            if len(out) >= limit:
                return out
    # 从表格里找一行「指标 + 数值」
    for t in (parsed.get("tables") or [])[:2]:
        for r in (t.get("rows") or [])[:6]:
            if len(r) >= 2 and re_num(r[1]):
                nm = str(r[0])[:18]
                if nm and nm not in seen:
                    seen.add(nm)
                    out.append({"name": nm, "value": str(r[1])[:18],
                                "note": str(r[2])[:40] if len(r) > 2 else ""})
            if len(out) >= limit:
                return out
    return out


def re_num(s: Any) -> bool:
    t = str(s).strip().replace(",", "").replace("%", "")
    try:
        float(t)
        return True
    except ValueError:
        return False


def _chart_from(parsed: dict[str, Any]) -> dict[str, Any] | None:
    """从原文图表里挑一个直接用。"""
    charts = parsed.get("charts") or []
    for ch in charts:
        if ch.get("categories") and ch.get("series"):
            return {"title": ch.get("title", ""),
                    "categories": [str(c) for c in ch["categories"]][:10],
                    "series": [{"name": s.get("name", ""),
                                "values": [_fnum(v) for v in (s.get("values") or [])][:10]}
                               for s in ch["series"]][:4]}
    return None


def _fnum(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _table_from(parsed: dict[str, Any]) -> dict[str, Any] | None:
    for t in (parsed.get("tables") or []):
        if t.get("header") and t.get("rows"):
            return {"header": [str(x) for x in t["header"]][:8],
                    "rows": [[str(x)[:40] for x in r][:8]
                             for r in t["rows"][:8]]}
    return None


def _gantt_from(buckets: dict[str, list[str]]) -> list[dict[str, Any]]:
    """从里程碑/责任人句子里硬凑一个甘特图。"""
    import re as _re
    lines = buckets.get("milestone", []) + buckets.get("output", [])
    tasks: list[dict[str, Any]] = []
    for i, ln in enumerate(lines[:8]):
        owner = ""
        m = _re.search(r"([一-龥A-Za-z]{2,6}(?:负责|牵头|承办|对接))", ln)
        if m:
            owner = m.group(1)
        else:
            m2 = _re.search(r"(?:由|负责人[:：]?)\s*([一-龥A-Za-z]{2,6})", ln)
            if m2:
                owner = m2.group(1)
        start = i + 1
        span = 1
        dm = _re.search(r"(\d+)\s*(周|天|月)", ln)
        if dm:
            span = max(1, int(dm.group(1)))
            if dm.group(2) == "月":
                span = min(span * 4, 12)
            elif dm.group(2) == "天":
                span = 1
        end = min(start + span - 1, 16)
        tasks.append({"task": ln[:28], "owner": owner or "待定",
                      "start": start, "end": end, "note": ln[:40]})
    if not tasks:
        return []
    # 归一化到 1..N 的时间轴
    mx = max(t["end"] for t in tasks)
    for t in tasks:
        t["start"] = max(1, int(round(t["start"] / mx * 12)) + 1)
        t["end"] = max(t["start"], int(round(t["end"] / mx * 12)) + 1)
    return tasks


def fallback_outline(parsed: dict[str, Any], audience: str,
                     outline_spec: list[dict[str, Any]]) -> dict[str, Any]:
    """规则兜底提纲（AI 不可用时用）。

    返回结构与 ``ai_helper.restructure_outline`` 一致，多一个 ``ai_used=False``。
    """
    buckets = classify_blocks(parsed)
    doc_title = parsed.get("title") or "汇报材料"
    chart = _chart_from(parsed)
    table = _table_from(parsed)
    kpis = _kpis_from(buckets, parsed)
    gantt = _gantt_from(buckets)

    pages: list[dict[str, Any]] = []
    for spec in outline_spec:
        kind = spec["kind"]
        p: dict[str, Any] = {
            "title": spec["title"], "kind": kind, "lead": "",
            "bullets": [], "kpis": [], "chart": None, "table": None,
            "gantt": [], "steps": [], "rules": None, "example": None,
        }

        if kind == "cover":
            p["title"] = doc_title
            p["lead"] = ""
            p["meta"] = _cover_meta(parsed, buckets)

        elif kind == "conclusion":
            p["lead"] = (_first_sentence(buckets.get("objective", []) or
                                        buckets.get("other", []))
                         or "原文未提及")
            p["kpis"] = kpis[:3]

        elif kind == "kpi":
            p["lead"] = _first_sentence(buckets.get("metric", [])) or ""
            p["kpis"] = kpis[:4]
            if chart:
                p["chart"] = chart

        elif kind == "chart":
            p["chart"] = chart
            p["lead"] = _first_sentence(buckets.get("roi", []) or
                                        buckets.get("metric", [])) or ""
            if not chart and table:
                p["table"] = table

        elif kind == "table":
            p["table"] = table or {"header": ["项目", "内容"], "rows": []}
            if not table:
                p["bullets"] = _to_bullets(buckets.get("milestone", []))
            else:
                p["lead"] = _first_sentence(buckets.get("milestone", [])) or ""

        elif kind == "gantt":
            p["gantt"] = gantt
            if table:
                p["table"] = table
            p["lead"] = _first_sentence(buckets.get("output", [])) or ""

        elif kind == "list":
            key = {"decision": "decision", "collab": "collab"}.get(kind, "objective")
            if kind == "list" and spec["title"] == "风险":
                key = "risk"
            elif kind == "list" and spec["title"] == "协作需求":
                key = "collab"
            elif kind == "list" and spec["title"] == "目标":
                key = "objective"
            src = buckets.get(key, []) or buckets.get("other", [])
            p["bullets"] = _to_bullets(src)

        elif kind == "checklist":
            p["bullets"] = _to_bullets(buckets.get("attention", []) or
                                       buckets.get("rule", []))
            p["lead"] = "以下每条都要能核对"

        elif kind == "rules":
            p["rules"] = {
                "allow": buckets.get("rule", [])[:5] or ["原文未提及"],
                "forbid": _forbid_from(buckets),
            }

        elif kind == "steps":
            p["steps"] = _steps_from(buckets.get("step", []) or
                                     buckets.get("other", []))
            if not p["steps"]:
                p["bullets"] = _to_bullets(buckets.get("step", []))

        elif kind == "decision":
            p["bullets"] = _to_bullets(buckets.get("decision", []))
            p["kpis"] = kpis[:2]

        elif kind == "example":
            p["example"] = _example_from(parsed, buckets)

        pages.append(p)

    return {"pages": pages, "ai_used": False}


def _cover_meta(parsed: dict[str, Any],
                buckets: dict[str, list[str]]) -> dict[str, str]:
    st = parsed.get("stats") or {}
    meta = {"来源": os.path.basename(str(parsed.get("title") or ""))}
    if st.get("slides"):
        meta["篇幅"] = f"{st['slides']} 页"
    if st.get("paragraphs"):
        meta["段落"] = f"{st['paragraphs']} 段"
    owners = buckets.get("owner", [])
    if owners:
        meta["相关方"] = owners[0][:30]
    return meta


def _first_sentence(lines: list[str]) -> str:
    for ln in lines:
        ln = (ln or "").strip()
        if ln:
            return ln[:120]
    return ""


def _forbid_from(buckets: dict[str, list[str]]) -> list[str]:
    """从原文里挑出「禁止/不允许/不得」的句子。"""
    import re as _re
    out = []
    for ln in buckets.get("rule", []) + buckets.get("attention", []):
        if _re.search(r"(禁止|不允许|不得|不能|严禁|不要|避免)", ln):
            out.append(ln[:80])
    if not out:
        out = ["原文未提及明确红线"]
    return out[:5]


def _steps_from(lines: list[str], limit: int = 6) -> list[dict[str, Any]]:
    import re as _re
    out = []
    for i, ln in enumerate(lines[:limit]):
        ln = (ln or "").strip()
        if not ln:
            continue
        m = _re.match(r"^\s*(?:\d+[.、)]|第[一二三四五六七八九十]+步|[-*+•])\s*(.+)$", ln)
        text = m.group(1) if m else ln
        head, sep, rest = text.partition("：")
        if not sep:
            head, sep, rest = text.partition("，")
        out.append({"no": i + 1,
                    "text": (rest.strip() or text)[:120],
                    "output": head.strip()[:24] if sep else "完成上述动作"})
    return out


def _example_from(parsed: dict[str, Any],
                  buckets: dict[str, list[str]]) -> dict[str, str]:
    tbl = _table_from(parsed)
    if tbl:
        after = [" / ".join(r) for r in tbl["rows"][:3]]
        return {"before": " | ".join(tbl["header"]),
                "after": "\n".join(after)}
    lines = buckets.get("other", []) or buckets.get("objective", [])
    if lines:
        return {"before": lines[0][:120], "after": "（照这个格式填）" + lines[0][:100]}
    return {"before": "原文未提供模板", "after": "原文未提供模板"}
