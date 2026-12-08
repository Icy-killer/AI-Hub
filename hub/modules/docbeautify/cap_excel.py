"""文档美化 · Excel 能力增强（图表 / 条件格式 / 数据验证 / 冻结 / 汇总）。

★ 为什么单独一个文件
--------------------
原来 ``engine._write_xlsx()`` 只把内容写成**文字表格** ——
图表那一段其实只是把数据再抄一遍（``_xlsx_chart`` 里没有任何 chart 对象），
条件格式、数据验证、冻结窗格、汇总行更是没有。

→ 这里把 Excel 真正该有的能力补上，并且**全部走 openpyxl 的原生对象**，
不是「用颜色手动画出来的假效果」。

**方法论来源**（借鉴，不复制代码）
---------------------------------
- **XlsxWriter**（BSD-2-Clause）—— 图表类型、坐标轴、图例、条件格式
  （``type=cell``/``type=color_scale``/``type=data_bar``）、数据验证、
  冻结窗格、汇总行的 API 语义。本模块用 **openpyxl** 实现等价能力
  （两者生成的 xlsx 结构一致），★ 没有引入 xlsxwriter 依赖。
- **openpyxl**（MIT）—— 读写侧 API。
- 图表配色**跟风格库的 ``palette.series`` 走**，不是另起一套。

**★ 图表配色一致性**
--------------------
``style["palette"]["series"]`` 是风格的唯一真源。
Excel 图表的每个系列、每个数据点都从它取色 → PPT/Excel/HTML 三处颜色一致。
"""
from __future__ import annotations

import os
from typing import Any

# ================================================================
# 一、图表类型映射
# ================================================================
# ★ openpyxl 的图表类：柱/条/线/饼/散点/面积/雷达
#   命名跟 XlsxWriter 的 chart_type 语义对齐，方便两边对照。
CHART_TYPES = ("bar", "column", "line", "pie", "scatter", "area", "doughnut")


def _chart_kind(ch: dict[str, Any]) -> str:
    """从图表描述里判断该画哪种图。

    优先用 ``chart["type"]``；没写就按数据形状猜：
    - 只有 1 个系列 + 类别 <= 6 → 饼图（占比）
    - 有 2 个以上系列 → 折线（趋势）
    - 否则 → 柱状（对比）
    """
    t = str(ch.get("type") or "").strip().lower()
    if t in CHART_TYPES:
        return t
    if t in ("bar", "条形"):
        return "bar"
    n_series = len([s for s in (ch.get("series") or []) if s.get("values")])
    n_cat = len(ch.get("categories") or [])
    if n_series <= 1 and 0 < n_cat <= 6:
        return "pie"
    if n_series >= 2:
        return "line"
    return "column"


# ================================================================
# 二、条件格式
# ================================================================
def apply_conditional_format(ws, cell_range: str, style: dict[str, Any],
                             kind: str = "data_bar") -> str:
    """给一个区域加条件格式。

    ``kind``：
    - ``data_bar``  数据条（横向条形，直观对比大小）
    - ``color_scale`` 三色阶（低→中→高）
    - ``cell``      单元格规则（大于/小于阈值时变色）

    ★ 配色从风格的 ``palette`` 取 —— 和 PPT 上的图表同一套色。
    返回实际写入的规则描述（用于生成说明文字）。
    """
    from openpyxl.formatting.rule import (CellIsRule, ColorScaleRule,
                                          DataBarRule)

    pal = style["palette"]
    series = pal.get("series") or ["4472C4"]
    accent = series[2] if len(series) > 2 else series[0]
    primary = series[0]
    secondary = series[1] if len(series) > 1 else series[0]

    if kind == "color_scale":
        ws.conditional_formatting.add(
            cell_range,
            ColorScaleRule(start_type="min", start_color=primary,
                           mid_type="percentile", mid_value=50,
                           mid_color=secondary,
                           end_type="max", end_color=accent))
        return f"三色阶（{primary} → {secondary} → {accent}）"
    if kind == "cell":
        ws.conditional_formatting.add(
            cell_range,
            CellIsRule(operator="lessThan", formula=["0"],
                       fill=_dxf_fill("FFC7CE"), font=_dxf_font("9C0006")))
        return "负值标红（< 0）"
    # 默认 data_bar
    ws.conditional_formatting.add(
        cell_range,
        DataBarRule(start_type="min", end_type="max",
                    color=primary, showValue=True))
    return f"数据条（{primary}）"


def _dxf_fill(rgb: str):
    from openpyxl.styles.differential import DifferentialStyle
    from openpyxl.styles import PatternFill
    return DifferentialStyle(fill=PatternFill(start_color=rgb,
                                              end_color=rgb,
                                              fill_type="solid"))


def _dxf_font(rgb: str):
    from openpyxl.styles.differential import DifferentialStyle
    from openpyxl.styles import Font
    return DifferentialStyle(font=Font(color=rgb))


# ================================================================
# 三、数据验证（下拉 / 数值范围）
# ================================================================
def apply_data_validation(ws, cell_range: str, kind: str = "list",
                           items: list[str] | None = None,
                           formula: str = "") -> str:
    """给一个区域加数据验证。

    - ``list``   下拉列表（items 最多 255 项）
    - ``range``  数值区间（formula 形如 ``0,100``）
    - ``textlen`` 文本长度（formula 形如 ``1,50``）
    """
    from openpyxl.worksheet.datavalidation import DataValidation

    if kind == "list":
        if not items:
            return ""
        vals = [str(x) for x in items][:255]
        dv = DataValidation(type="list",
                            formula1='"' + ",".join(vals) + '"',
                            allow_blank=True,
                            showDropDown=False,   # ★ openpyxl 里 False 才是显示下拉箭头
                            errorTitle="取值不在允许范围",
                            error="请从下拉列表中选择",
                            promptTitle="可选值",
                            prompt="、".join(vals[:8]))
        ws.add_data_validation(dv)
        dv.add(cell_range)
        return f"下拉列表（{len(vals)} 项）"
    if kind == "range":
        dv = DataValidation(type="whole", operator="between",
                            formula1=str(formula).split(",")[0],
                            formula2=str(formula).split(",")[-1],
                            allow_blank=True,
                            errorTitle="超出允许范围",
                            error=f"请输入 {formula} 之间的数值")
        ws.add_data_validation(dv)
        dv.add(cell_range)
        return f"数值区间 {formula}"
    if kind == "textlen":
        dv = DataValidation(type="textLength", operator="between",
                            formula1=str(formula).split(",")[0],
                            formula2=str(formula).split(",")[-1],
                            allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(cell_range)
        return f"文本长度 {formula}"
    return ""


# ================================================================
# 四、冻结窗格 / 汇总行
# ================================================================
def freeze_panes(ws, cell: str = "A3") -> str:
    """冻结窗格（滚到下面时表头还在）。"""
    ws.freeze_panes = cell
    return f"冻结于 {cell}"


def add_summary_row(ws, row: int, ncols: int, label: str = "合计",
                    label_col: int = 1, number_format: str = "#,##0.00",
                    pal: dict[str, Any] | None = None,
                    bold: bool = True) -> str:
    """在表格下方加一行汇总（``=SUM(范围)`` 公式）。

    ★ 用**公式**而不是算好的数 —— 用户改数据后合计会自动更新。
    """
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    total_col = ncols + 1
    c = ws.cell(row=row, column=total_col, value=label)
    c.font = Font(bold=bold, size=11)
    c.alignment = Alignment(horizontal="center")
    if pal:
        c.fill = PatternFill("solid", fgColor=pal.get("bg_alt", "F2F4F6"))
        thin = Side(style="thin", color=pal.get("line", "C9D1D8"))
        c.border = Border(top=thin, bottom=thin, left=thin, right=thin)

    # 每一列都写 SUM 公式
    for ci in range(1, ncols + 1):
        col_letter = _col_letter(ci)
        f = ws.cell(row=row, column=ci,
                    value=f"=SUM({col_letter}{row - 1}:{col_letter}2)")
        f.number_format = number_format
        f.font = Font(bold=bold, size=11)
        if pal:
            f.fill = PatternFill("solid", fgColor=pal.get("bg_alt", "F2F4F6"))
    return f"第 {row} 行汇总（{label}）"


def _col_letter(idx: int) -> str:
    from openpyxl.utils import get_column_letter
    return get_column_letter(idx)


# ================================================================
# 五、★ 原生 Excel 图表（带风格配色）
# ================================================================
def add_native_chart(ws, ch: dict[str, Any], style: dict[str, Any],
                     anchor: str = "A10", title: str = "") -> dict[str, Any]:
    """在 worksheet 上放一个**原生 Excel 图表**。

    ★ 关键点：系列颜色从 ``style["palette"]["series"]`` 取 ——
      所以 Excel 里的图和 PPT 里的图颜色完全一致。

    返回 ``{"ok":bool, "kind":str, "anchor":str, "note":str}``。
    """
    try:
        from openpyxl.chart import (BarChart, LineChart, PieChart, ScatterChart,
                                    AreaChart, DoughnutChart, Reference)
        from openpyxl.chart.label import DataLabelList
        from openpyxl.chart.marker import Marker
        from openpyxl.drawing.line import LineProperties
        from openpyxl.chart.shapes import GraphicalProperties
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "kind": "", "anchor": anchor,
                "note": f"openpyxl 图表不可用：{e}"}

    cats = [str(c) for c in (ch.get("categories") or [])][:12]
    series = [s for s in (ch.get("series") or []) if s.get("values")][:6]
    if not cats or not series:
        return {"ok": False, "kind": "", "anchor": anchor,
                "note": "图表缺少 categories 或 series"}

    kind = _chart_kind(ch)
    pal = style["palette"]
    colors = [c for c in (pal.get("series") or ["4472C4"])]

    if kind in ("column", "bar"):
        chart = BarChart()
        chart.type = "col" if kind == "column" else "bar"
        chart.grouping = "clustered"
        chart.overlap = -10
    elif kind == "line":
        chart = LineChart()
        chart.grouping = "standard"
    elif kind == "pie":
        chart = PieChart()
    elif kind == "doughnut":
        chart = DoughnutChart()
    elif kind == "area":
        chart = AreaChart()
    else:  # scatter
        chart = ScatterChart()
        chart.scatterStyle = "marker"

    # ---- 数据来源：先写到隐藏区，再引用 ----
    # ★ openpyxl 的图表只能引用单元格区间，所以先把数据落到工作表上。
    base_row = ws.max_row + 2
    ws.cell(row=base_row, column=1, value="系列")
    for ci, cat in enumerate(cats, start=2):
        ws.cell(row=base_row, column=ci, value=cat)
    for si, s in enumerate(series, start=1):
        r = base_row + si
        ws.cell(row=r, column=1, value=str(s.get("name") or f"系列{si}"))
        for ci, v in enumerate((s.get("values") or [])[:len(cats)], start=2):
            try:
                ws.cell(row=r, column=ci, value=float(v))
            except (TypeError, ValueError):
                ws.cell(row=r, column=ci, value=str(v))

    n_rows = len(series)
    data = Reference(ws, min_col=1, min_row=base_row,
                     max_col=len(cats) + 1, max_row=base_row + n_rows)
    cats_ref = Reference(ws, min_col=2, min_row=base_row,
                          max_col=len(cats) + 1, max_row=base_row)
    chart.add_data(data, titles_from_data=True, from_rows=True)
    if kind == "scatter":
        chart.set_categories(cats_ref)
    else:
        chart.set_categories(cats_ref)

    # ---- 配色：★ 跟风格库一致 ----
    try:
        if kind in ("pie", "doughnut"):
            # 饼图按「数据点」上色，不是按系列
            from openpyxl.chart.marker import DataPoint
            pts = []
            for i, c in enumerate(colors):
                dp = DataPoint(idx=i)
                dp.graphicalProperties = GraphicalProperties(solidFill=c)
                pts.append(dp)
            if chart.series:
                chart.series[0].data_points = pts
        else:
            for i, s in enumerate(chart.series):
                c = colors[i % len(colors)]
                s.graphicalProperties = GraphicalProperties(solidFill=c)
                s.graphicalProperties.line = LineProperties(solidFill=c)
                if kind == "line":
                    s.graphicalProperties.line.width = 22000
                    s.marker = Marker(symbol="circle", size=6)
                    s.smooth = False
    except Exception as e:      # noqa: BLE001
        return {"ok": False, "kind": kind, "anchor": anchor,
                "note": f"图表配色失败：{e}"}

    # ---- 标题 / 图例 / 轴 ----
    chart.title = title or str(ch.get("title") or "图表")
    chart.height = 8.5
    chart.width = 16.5
    try:
        if kind not in ("pie", "doughnut"):
            chart.x_axis.title = "类别"
            chart.y_axis.title = "数值"
            chart.y_axis.majorGridlines = None if kind == "scatter" else \
                chart.y_axis.majorGridlines
        chart.legend.position = "b"
        chart.legend.overlay = False
    except Exception:       # noqa: BLE001
        pass

    ws.add_chart(chart, anchor)
    return {"ok": True, "kind": kind, "anchor": anchor,
            "note": f"原生 {kind} 图表，配色取自风格库 series"}


# ================================================================
# 六、表格增强（自动筛选 / 斑马纹 / 数字格式 / 边框）
# ================================================================
def enhance_table(ws, header_row: int, ncols: int, nrows: int,
                  style: dict[str, Any], autofilter: bool = True,
                  zebra: bool = True) -> list[str]:
    """给已写好的表格加：自动筛选 / 斑马纹 / 列宽自适应。

    返回一条人类可读的说明（写到样张说明里）。
    """
    notes: list[str] = []
    pal = style["palette"]

    if autofilter and nrows > 0:
        rng = f"A{header_row}:{_col_letter(ncols)}{header_row + nrows}"
        ws.auto_filter.ref = rng
        notes.append(f"自动筛选 {rng}")

    if zebra:
        from openpyxl.styles import PatternFill
        fill = PatternFill("solid", fgColor=pal.get("bg_alt", "F2F4F6"))
        for r in range(header_row + 1, header_row + nrows + 1):
            if (r - header_row) % 2 == 0:
                for ci in range(1, ncols + 1):
                    ws.cell(row=r, column=ci).fill = fill
        notes.append("斑马纹隔行底色")

    # 列宽自适应（按内容长度估算，中文按 2 个字符宽）
    for ci in range(1, ncols + 1):
        longest = 0
        for r in range(header_row, header_row + nrows + 1):
            v = ws.cell(row=r, column=ci).value
            if v is None:
                continue
            text = str(v)
            w = sum(2 if ord(ch) > 0x2E80 else 1 for ch in text)
            longest = max(longest, w)
        cur = ws.column_dimensions[_col_letter(ci)].width or 10
        ws.column_dimensions[_col_letter(ci)].width = min(
            max(cur, longest + 2), 46)
    notes.append("列宽按内容自适应")
    return notes


# ================================================================
# 七、样例产物生成器（给 docs/samples 用）
# ================================================================
def build_excel_sample(style: dict[str, Any], out_path: str,
                       title: str = "文档美化 · Excel 能力样张") -> str:
    """生成一个**可运行的 Excel 样张**，覆盖本模块的全部能力。

    能力覆盖：原生图表（柱/线/饼）、条件格式、数据验证、冻结窗格、
    汇总行、自动筛选、斑马纹、列宽自适应。
    """
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    pal = style["palette"]
    lay = style["layout"]
    fnt = style["font"]
    body_pt = float(lay.get("body_size", 12))

    wb = openpyxl.Workbook()
    thin = Side(style="thin", color=pal["line"])
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill("solid", fgColor=pal["primary"])
    alt_fill = PatternFill("solid", fgColor=pal.get("bg_alt", "F2F4F6"))
    accent_fill = PatternFill("solid", fgColor=pal["accent"])

    # ---------- Sheet 1：概览 ----------
    ws0 = wb.active
    ws0.title = "能力清单"
    ws0["A1"] = title
    ws0["A1"].font = Font(size=20, bold=True, color=pal["primary"], name=fnt["title"])
    ws0.merge_cells("A1:D1")
    ws0["A2"] = f"风格：{style['name']}　画幅：{lay.get('ratio')}"
    ws0["A2"].font = Font(size=body_pt, color=pal["text2"])
    ws0.merge_cells("A2:D2")
    rows = [
        ("原生图表", "柱状 / 折线 / 饼图 / 散点，系列配色取自风格库 palette.series"),
        ("条件格式", "数据条 / 三色阶 / 负值标红"),
        ("数据验证", "下拉列表 / 数值区间 / 文本长度"),
        ("冻结窗格", "滚到下面时表头保持可见"),
        ("汇总行", "=SUM() 公式合计，改数据自动更新"),
        ("表格增强", "自动筛选 / 斑马纹 / 列宽自适应"),
        ("统一字体", f"标题 {fnt.get('title')}，正文 {fnt.get('body_cn')}"),
    ]
    r = 4
    for k, v in rows:
        ws0.cell(row=r, column=1, value=k).font = Font(
            size=body_pt, bold=True, color=pal["primary"])
        ws0.cell(row=r, column=2, value=v).font = Font(
            size=body_pt, color=pal["text"])
        ws0.merge_cells(start_row=r, start_column=2, end_row=r, end_column=4)
        r += 1
    ws0.column_dimensions["A"].width = 18
    ws0.column_dimensions["B"].width = 30
    ws0.column_dimensions["C"].width = 22
    ws0.column_dimensions["D"].width = 22

    # ---------- Sheet 2：数据表（条件格式/验证/冻结/汇总/筛选）----------
    ws = wb.create_sheet("销售数据")
    ws.sheet_view.showGridLines = False
    ws["A1"] = "区域销售明细"
    ws["A1"].font = Font(size=16, bold=True, color=pal["primary"], name=fnt["title"])
    ws.merge_cells("A1:F1")
    ws["A2"] = "示例数据 · 演示条件格式与数据验证"
    ws["A2"].font = Font(size=body_pt - 1, color=pal["text2"])
    ws.merge_cells("A2:F2")

    header_row = 4
    headers = ["月份", "区域", "渠道", "销售额", "毛利率%", "目标达成"]
    for ci, h in enumerate(headers, start=1):
        c = ws.cell(row=header_row, column=ci, value=h)
        c.font = Font(size=body_pt, bold=True, color=pal["bg"])
        c.fill = head_fill
        c.border = border
        c.alignment = Alignment(horizontal="center", vertical="center")

    data = [
        ("1月", "华东", "直营", 128000, 32.5, 1.12),
        ("2月", "华南", "经销", 96000, 28.1, 0.94),
        ("3月", "华北", "直营", 143500, 35.8, 1.25),
        ("4月", "西南", "线上", 78500, 25.4, 0.88),
        ("5月", "华东", "线上", 112300, 33.2, 1.05),
        ("6月", "华中", "经销", 86400, 27.6, 0.97),
        ("7月", "华南", "直营", 138900, 34.7, 1.18),
        ("8月", "华北", "经销", 102700, 29.3, 1.02),
    ]
    for ri, row in enumerate(data, start=header_row + 1):
        for ci, v in enumerate(row, start=1):
            c = ws.cell(row=ri, column=ci, value=v)
            c.font = Font(size=body_pt - 1, color=pal["text"])
            c.border = border
            if ci == 4:
                c.number_format = "#,##0"
            if ci == 5:
                c.number_format = "0.0%"
                c.value = v / 100.0
            if ci == 6:
                c.number_format = "0.00"

    last_row = header_row + len(data)
    # 条件格式：销售额数据条 + 毛利率三色阶
    apply_conditional_format(ws, f"D{header_row+1}:D{last_row}", style,
                             "data_bar")
    apply_conditional_format(ws, f"E{header_row+1}:E{last_row}", style,
                             "color_scale")
    # 数据验证：渠道下拉 + 毛利率区间
    apply_data_validation(ws, f"C{header_row+1}:C{last_row}", "list",
                          items=["直营", "经销", "线上", "代运营"])
    apply_data_validation(ws, f"E{header_row+1}:E{last_row}", "range",
                          formula="0,100")
    # 冻结窗格（表头 + 前两列）
    freeze_panes(ws, f"C{header_row+1}")
    # 汇总行
    add_summary_row(ws, last_row + 1, 4, "合计",
                    number_format="#,##0", pal=pal)
    ws.cell(row=last_row + 1, column=1, value="合计").font = Font(
        size=body_pt, bold=True, color=pal["text"])
    # 表格增强
    enhance_table(ws, header_row, len(headers), len(data), style)
    for ci, wv in enumerate([10, 10, 12, 14, 12, 12], start=1):
        ws.column_dimensions[get_column_letter(ci)].width = wv

    # ---------- Sheet 3：图表（三种原生图表）----------
    wsc = wb.create_sheet("图表")
    wsc.sheet_view.showGridLines = False
    wsc["A1"] = "原生图表（配色跟风格库一致）"
    wsc["A1"].font = Font(size=16, bold=True, color=pal["primary"], name=fnt["title"])
    wsc.merge_cells("A1:J1")

    chart_specs = [
        ({"type": "column", "title": "各区域销售额对比",
          "categories": ["华东", "华南", "华北", "西南", "华中"],
          "series": [{"name": "销售额", "values": [128000, 96000, 143500,
                                                   78500, 86400]}]}, "A3"),
        ({"type": "line", "title": "月度走势",
          "categories": ["1月", "2月", "3月", "4月", "5月", "6月", "7月", "8月"],
          "series": [{"name": "销售额", "values": [128, 96, 143, 78, 112,
                                                   86, 138, 102]},
                     {"name": "目标", "values": [115, 102, 115, 89, 106,
                                                89, 117, 100]}]}, "A22"),
        ({"type": "pie", "title": "渠道结构占比",
          "categories": ["直营", "经销", "线上"],
          "series": [{"name": "占比", "values": [36, 29, 35]}]}, "A41"),
    ]
    notes = []
    for spec, anchor in chart_specs:
        r = add_native_chart(wsc, spec, style, anchor=anchor)
        notes.append(f"{spec['type']} → {r.get('note') or r.get('ok')}")

    wb.save(out_path)
    return "；".join(notes)


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    from hub.modules.docbeautify import knowledge as K
    out = os.path.join(os.path.dirname(__file__), "docs", "samples",
                       "sample-excel.xlsx")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    print(build_excel_sample(K.get_style("business"), out))
    print("saved:", out)
