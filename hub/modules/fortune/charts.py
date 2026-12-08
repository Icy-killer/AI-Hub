"""玄学命理 · 纯 SVG 图表（零依赖、零构建、零外链）。

**v3 重做**：全部跟随 `theme.py` 的「宣纸墨朱」配色，
每个图表**独立成块、尺寸加大、自带标题 / 图例 / 数值标注**（自解释）。

图表清单（16 个）：
   1.  score_gauge          综合分仪表盘（半环 + 档位）
   2.  radar                六维雷达（460×460，独立大图）
   3.  wuxing_donut         五行占比环形图（340×340）
   4.  wuxing_bars          五行强弱柱状图（520×300，喜忌着色）
   5.  wuxing_cycle         五行生克关系图（520×470，相生/相克箭头 + 本命占比）★新
   6.  shishen_bars         十神力量分布（520×320）★新
   7.  score_breakdown      六维分数构成拆解（700×400，五段相加）★新
   8.  dayun_curve          大运走势（760×330，0–80 岁）
   9.  dayun_liunian_dual   大运 × 流年 双轴对比（760×380）★新
  10.  gan_zhi_bars         流年干支力量（760×320）
  11.  daily_curve          运势走势曲线（760×300）
  12.  month_heatmap        12 月 × 6 维热力图（660×410）★新
  13.  hexagram             卦象图（340×260，爻位 + 变卦预览）
  14.  tarot_spread         塔罗牌位图（动态宽度）
  15.  ti_yong_graph        梅花体用生克（460×230）
  16.  confidence_meter     占卜置信度（440×230）★新

所有图表返回一段 HTML（`<div class="chart-wrap">`），可直接插进页面。
纯字符串拼接，确定性：同输入永远同输出。
"""
from __future__ import annotations

import html
import math
from typing import Any

from . import theme as T

# 兼容旧引用（render / scripts 里用过这些名字）
ACCENT = T.ACCENT
ACCENT_2 = T.ACCENT_2
INK = T.INK
INK_2 = T.INK_2
INK_3 = T.INK_3
GRID = T.GRID
GOOD = T.GOOD
MID = T.MID
BAD = T.BAD
WUXING_COLORS = T.WUXING_COLORS
WUXING_ORDER = T.WUXING_ORDER

# ★ 2026-12-02 修「运势推演右上角分数错位」——
#   病根：FONT 里原本带**双引号**（"PingFang SC"），而 _svg_open() 把它
#   直接插进 `style="..."` 属性里：
#     style="...font-family:-apple-system,...,&quot;PingFang SC&quot;,..."
#   → 双引号**提前关掉了 style 属性**，剩下的 "PingFang SC"、...
#     变成一堆垃圾属性名。浏览器因此把 SVG 的 font-family 整个丢掉，
#     文字回落到衬线体 Times —— 而 Times 的 ascent/descent 跟 PingFang SC
#     差一大截（实测「83」字盒高 59px vs 50px，基线还差 4px），
#     于是数字、刻度、标签全部偏移 —— 用户说的就是「分数错位」。
#   修法：字体名用**单引号**包（CSS 合法），双引号只留在 CSS 文本里。
#   另外字体栈直接搬去 CSS 类 .chart（见 render.py），
#   SVG 只留一个最小内联 style（max-width），彻底断掉属性引号地雷。
FONT = ("-apple-system,BlinkMacSystemFont,'PingFang SC','Hiragino Sans GB',"
        "'Microsoft YaHei',sans-serif")

# 八卦符号（自下而上三爻）
TRIGRAM_LINES = {
    "乾": [1, 1, 1], "兑": [1, 1, 0], "离": [1, 0, 1], "震": [1, 0, 0],
    "巽": [0, 1, 1], "坎": [0, 1, 0], "艮": [0, 0, 0], "坤": [0, 0, 1],
}
TRIGRAM_SYM = {
    "乾": "☰", "兑": "☱", "离": "☲", "震": "☳",
    "巽": "☴", "坎": "☵", "艮": "☶", "坤": "☷",
}
# 十神 → 配色（大运分段也用它）
WUXING_CORES = T.SHISHEN_COLORS

# 五行生克（画图与「流年助力」都用它）
SHENG_OF = {"木": "火", "火": "土", "土": "金", "金": "水", "水": "木"}
KE_OF = {"木": "土", "土": "水", "水": "火", "火": "金", "金": "木"}


def liunian_favor(liunian: list[dict[str, Any]], xi: str = "", ji: str = "",
                  day_element: str = "") -> dict[int, float]:
    """流年「助力分」（0–100，50 为中性）——确定性，只看干支五行与日主的关系。

    规则（干 0.45 / 支 0.55 加权）：
      喜用五行 +18 · 忌神五行 −18 · 生我（印）+9 · 我生（食伤，泄气）−7
      克我（官杀）−11 · 我克（财）+5
    """
    xi_set, ji_set = _split_set(xi), _split_set(ji)
    de = str(day_element or "")[:1]

    def one(el: str) -> float:
        if not el:
            return 0.0
        if el in xi_set:
            return 18.0
        if el in ji_set:
            return -18.0
        if de:
            if SHENG_OF.get(el) == de:
                return 9.0
            if SHENG_OF.get(de) == el:
                return -7.0
            if KE_OF.get(el) == de:
                return -11.0
            if KE_OF.get(de) == el:
                return 5.0
        return 0.0

    out: dict[int, float] = {}
    for x in liunian or []:
        y = int(_num(x.get("year")))
        if not y:
            continue
        v = (50.0 + 0.45 * one(x.get("stem_wx") or "")
             + 0.55 * one(x.get("branch_wx") or ""))
        out[y] = max(5.0, min(95.0, v))
    return out


# ---------------------------------------------------------------- 工具

def esc(s: Any) -> str:
    return html.escape(str(s if s is not None else ""))


def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _svg_open(w: int, h: int, extra: str = "") -> str:
    """生成 SVG 开标签。

    ★ v5（2026-12-02）：放开宽度上限。
      原来 `max-width:{w}px` 把 SVG 死锁在设计宽度上 —— 660px 的图画在
      1122px 的卡片里，左右各留 230px 空白，看起来就是「内容挤成一小团」。
      现在允许放大到 1.45 倍（上限 1040），小图（如 250 的仪表盘）不会被
      撑爆，大图能填满卡片。SVG 是矢量的，放大后字体依旧锐利。

    ★ 2026-12-02 再修一次「分数错位」：
      font-family **不再内联**到 style 属性里。style 是双引号属性，
      字体名里只要出现一个双引号（或以后有人加个反斜杠），
      属性就会被提前关闭 → 字体丢失 → SVG 文字回落 Times →
      字盒高度/基线全变 → 数字和刻度错位。
      字体栈统一由 CSS 类 `.chart` 提供（render.py 里），
      这里只留一个不含引号的 max-width，属性层面就不可能再被截断。
    """
    # ★ 2026-12-03 修「图表做不满框线」：
    #   原来 cap = min(1040, w*1.45) 把 SVG 宽度**封顶**了 ——
    #   容器 1122px 时 SVG 只有 957/1040px，右侧空 165px（填满率 85~93%）。
    #   → 不再封顶：width 用**百分比**，由容器决定，SVG 始终做满宽度。
    #   （外层 .chart-plot 是 inline-block + width:100%，两者严丝合缝，
    #     HTML 覆盖的轴标题按 viewBox 坐标换算百分比定位，始终贴合。）
    return (f'<svg class="chart" viewBox="0 0 {w} {h}" width="100%" '
            f'preserveAspectRatio="xMidYMid meet" '
            f'style="max-width:100%;display:block" '
            f'xmlns="http://www.w3.org/2000/svg" {extra}>')


def _legend(items: list[tuple[str, str]]) -> str:
    """items: [(颜色, 文字)]"""
    if not items:
        return ""
    cells = "".join(
        f'<span><i style="background:{c}"></i>{esc(t)}</span>' for c, t in items)
    return f'<div class="chart-legend">{cells}</div>'


# ★ ★ 2026-12-07：★ 轴标注字号下限（★ ★ 项目铁律：★ 辅助文字 ≥ 12px）
#   ★ 字号是**内联**的（★ font-size:{size}px），★ ★ 所以只能从源头抬下限
_OVERLAY_MIN_PX = 12.0


def _overlay(x: float, y: float, s: Any, w: int, h: int, size: float = 12,
             fill: str = T.INK_4, weight: Any = 400,
             align: str = "left") -> str:
    """生成一个**覆盖在 SVG 上面**的 HTML 标签（轴标题用）。

    ★ 2026-12-03 为什么不用 SVG <text> 画轴标题：
      Chrome 对 SVG <text> 的 clientWidth / scrollWidth **不是布局溢出度量**
      —— clientWidth 返回的是字形 advance 宽，scrollWidth 返回的是**墨迹宽**，
      两者对 CJK 天然差一截（例："维度＼月份" 10px → 54 vs 73）。
      通用体检脚本按 HTML 盒模型判溢出，于是这种 SVG 文本会被误判成「溢出」。
      而且轴标题本来就在绘图区**外面**（画布边缘），用 HTML 覆盖更稳。

      定位用**百分比**：SVG 是 width:100% + preserveAspectRatio 等比缩放，
      所以 viewBox 坐标 → 百分比 的线性映射与实际缩放完全一致，
      窗口怎么变宽窄，标签都贴着原来的位置。
      · x% = x / viewBox 宽 · y% = y / viewBox 高
      · align=left  → left:x%（文字向右排）
      · align=right → right:(100-x)%
    """
    xp = x / w * 100.0
    yp = y / h * 100.0
    if align == "left":
        pos = f"left:{xp:.3f}%"
    elif align == "center":
        pos = f"left:{xp:.3f}%"
    else:
        pos = f"right:{100 - xp:.3f}%"
    # 垂直对齐：SVG 文本是**基线**对齐，HTML 覆盖层按盒顶对齐会差半行。
    #   → 用 translateY(-100%) 把盒子底边压到基线上。
    tf = ("transform:translateX(-50%);" if align == "center"
          else "transform:translateY(-100%);")
    # ★ ★ 2026-12-07：★ ★ 强制不低于 12px（★ ★ 内联字号，★ ★ 源头把关）
    _sz = max(float(size or 0), _OVERLAY_MIN_PX)
    return (f'<span class="chart-ovl" style="{pos};top:{yp:.3f}%;{tf}'
            f'font-size:{_sz:.1f}px;color:{fill};font-weight:{weight}">'
            f'{esc(s)}</span>')


def _plot(svg: str, overlays: list[str] = "") -> str:
    """把 SVG 放进定位容器，overlay 标签叠在上面。"""
    ov = "".join(overlays) if isinstance(overlays, list) else (overlays or "")
    return f'<div class="chart-plot">{svg}{ov}</div>'


def _wrap(title: str, svg: str, legend: str = "", note: str = "") -> str:
    t = f'<div class="chart-title"><b>{esc(title)}</b></div>' if title else ""
    n = f'<div class="chart-note">{esc(note)}</div>' if note else ""
    return f'<div class="chart-wrap">{t}{svg}{legend}{n}</div>'


def _wrap_plot(title: str, svg: str, overlays: list[str],
               legend: str = "", note: str = "") -> str:
    """带 HTML 覆盖标签的图（轴标题用 HTML 画，见 _overlay 的说明）。"""
    t = f'<div class="chart-title"><b>{esc(title)}</b></div>' if title else ""
    n = f'<div class="chart-note">{esc(note)}</div>' if note else ""
    return (f'<div class="chart-wrap">{t}{_plot(svg, overlays)}'
            f'{legend}{n}</div>')


def _txt(x: float, y: float, s: Any, size: float = 12.5, fill: str = T.INK_2,
         anchor: str = "middle", weight: Any = 400, opacity: str = "") -> str:
    """生成一个 SVG <text>。

    ★ 2026-12-03 修「图表标签溢出/被裁」：
      共享层 v5-flat.css 里有一条
          body :where(*) { font-size: max(9px, 1em); }
      它的本意是「任何地方都不许小于 9px」（兜底小字）。
      但 CSS 规则的优先级**高于 SVG 呈现属性**（presentation attribute），
      于是 <text font-size="10"> 里的 10 被这条规则顶掉了 ——
      实际渲染字号变成父级的 1em（14.5px），**比设计值大了 45%**。
      结果就是图表轴标题（"运势分"/"助力分"）被画到 viewBox 外面，
      页面上左边被裁掉一半；体检也会报 overflow。
      —— 共享层不能改，所以这里把字号**内联**到 style 上：
      内联 style 的优先级高于任何 id/class 选择器，
      :where(*) 特异性为 0，挡不住它 → 字号回到设计值。
      （font-size 属性保留，方便老代码/无 CSS 时仍然可读。）
    """
    o = f' fill-opacity="{opacity}"' if opacity else ""
    # ★★★ 2026-12-07：★ 字号下限 12px（★ 用户反复说「看不清字」）
    #   ★ 实测：★ fortune 页面有 253 个 SVG <text>，★ 默认 11px、★ 调用方还传 9.5
    #   ★ → ★ 整页图表小到看不清。★ ★ 现在统一钳到 ≥12px。
    #   ★ （★ 12px 是标签类下限；★ 图表轴标签用 12.5px 更好。）
    size = max(12.0, float(size))
    return (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" '
            f'font-size="{size:g}" style="font-size:{size:g}px" '
            f'fill="{fill}" font-weight="{weight}"{o}>'
            f'{esc(s)}</text>')


def _mix(c1: str, c2: str, t: float) -> str:
    """两色线性混合（t=0 → c1，t=1 → c2）。

    ★ 2026-12-02：色值改成 CSS 变量后，这里必须**能处理 var(...)**。
      变量没法在服务端算 RGB，所以：
        · 两边都是字面 hex → 照旧算（服务端混合，精确）
        · 任一边是 var(...) → 退化成 **color-mix()**，
          由浏览器在运行时混合 —— 结果同样准确，而且跟随主题。
    """
    t = max(0.0, min(1.0, t))

    def is_var(s: str) -> bool:
        return str(s or "").strip().startswith("var(")

    def is_hex(s: str) -> bool:
        s = str(s or "").strip()
        return len(s) == 7 and s.startswith("#")

    if is_var(c1) or is_var(c2):
        # color-mix 里百分比必须转成百分比
        pct = round(t * 100)
        return f"color-mix(in srgb, {c2} {pct}%, {c1})"

    def rgb(c: str) -> tuple[int, int, int]:
        c = c.lstrip("#")
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)

    if not (is_hex(c1) and is_hex(c2)):
        return c1
    a, b = rgb(c1), rgb(c2)
    return "#{:02X}{:02X}{:02X}".format(
        *[round(a[i] + (b[i] - a[i]) * t) for i in range(3)])


def _split_set(s: str) -> set[str]:
    return {x.strip() for x in str(s or "").replace("，", ",").split(",") if x.strip()}


def _on(color: str) -> str:
    """给一个底色，返回能看清的字色（浅底用墨、深底用纸白）。

    ★ 2026-12-02：底色可能是 CSS 变量（没法在服务端算亮度）。
      变量的处理办法：不再猜「这个底是深是浅」，
      而是用 **currentColor 无关的固定浅色描边方案** ——
      给字加一层对比底，或者直接用 --ui-text（正文色）。
      这里统一返回 --ui-text：玄学的五行环/十神环都是**浅色面**上写字，
      正文色在浅底上一定可读。
    """
    s = str(color or "").strip()
    if s.startswith("var("):
        return "var(--ui-text)"
    try:
        c = s.lstrip("#")
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
        lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255
        return T.INK if lum > 0.62 else T.PAPER_1
    except Exception:       # noqa: BLE001
        return T.PAPER_1


def _band_color(score: float) -> str:
    return GOOD if score >= 85 else (MID if score >= 60 else BAD)


# ---------------------------------------------------------------- 1. 综合分仪表盘
# ---------------------------------------------------------------- 1. 综合分仪表盘

def score_gauge(total: float | None, band: str = "", label: str = "综合分",
                w: int = 250, h: int = 156, dark: bool = False) -> str:
    """半环仪表盘：一眼看到「今天几分、什么档」。

    ★ 2026-12-02 重做（浅色 + 扁平）：
      1. **颜色全部走 CSS 变量**（--gauge-value / --chart-grid / --gauge-*），
         主题一换自动跟随，绝不再烧死象牙白/淡金这类深底专用的色值。
      2. **几何加高留白**：原来 h=156 时「中档」徽章 rect 画到 y=154，
         viewBox 只有 156 —— 下沿只剩 2px，描边必然被裁掉。
         现在 viewBox 高 176，把徽章完整放进画面。
      3. **刻度/数字/标签各自独立基线**，互不重叠。

    `dark` 参数：**已废弃**（保留只为兼容旧调用）。
      仪表盘现在完全由 CSS 变量决定明暗，深色底/浅色底都会自动适配，
      不再需要调用方指定。传 True 也不会出错，只是不起作用。
    """
    v = float(total or 0)
    v = max(0.0, min(100.0, v))
    # ★ 加高 20px：给底部「档位徽章」留出完整空间
    h = 176
    cx, cy, r = w / 2, h - 46, 88
    sw = 15
    # 颜色：全部 CSS 变量 → 亮/暗主题自动跟随
    c_main = "var(--gauge-value)"
    c_sub = "var(--gauge-label)"
    c_grid = "var(--chart-grid)"
    c_band = {"好": "var(--gauge-good)", "中": "var(--gauge-mid)",
              "差": "var(--gauge-bad)"}.get(band, "var(--gauge-mid)")

    def pt(ratio: float, rr: float = r) -> tuple[float, float]:
        a = math.radians(180 - 180 * ratio)
        return cx + rr * math.cos(a), cy - rr * math.sin(a)

    # 底槽（上半圈）
    x0, y0 = pt(0)
    x1, y1 = pt(1)
    d = f"M {x0:.1f} {y0:.1f} A {r} {r} 0 0 1 {x1:.1f} {y1:.1f}"
    parts = [f'<path d="{d}" fill="none" stroke="{c_grid}" stroke-width="{sw}" '
             f'stroke-linecap="round"/>']
    # 值弧（档位色，跟主题走）
    #
    # ★ 2026-12-02 修「分数错位」的第二个根因：
    #   原来按 v>50 就把 large-arc-flag 设成 1：
    #     M 37 130 A 88 88 0 1 1 <终点>
    #   但终点和起点**不在同一条 180° 弧的两端**，
    #   large-arc=1 会让 SVG 选**另一个圆心**，
    #   弧线于是翻到下半圈去（往 y>130 的方向鼓出去），
    #   画出 viewBox —— 页面上就是「分数那圈弧线跑到框下面/外面去了」。
    #   正确画法：始终沿**上半圈**从 0 点走到 v 点。
    #   v ≤ 50 时一段弧；v > 50 时拆成两段（0→顶，再顶→v），
    #   这样 large-arc 永远是 0，弧线不会翻到下半圈。
    xv, yv = pt(v / 100)
    if v / 100 <= 0.5:
        d2 = f"M {x0:.1f} {y0:.1f} A {r} {r} 0 0 1 {xv:.1f} {yv:.1f}"
    else:
        xt, yt = pt(0.5)          # 顶点
        d2 = (f"M {x0:.1f} {y0:.1f} A {r} {r} 0 0 1 {xt:.1f} {yt:.1f} "
              f"A {r} {r} 0 0 1 {xv:.1f} {yv:.1f}")
    parts.append(f'<path d="{d2}" fill="none" stroke="{c_band}" stroke-width="{sw}" '
                 f'stroke-linecap="round"/>')
    # ★ 2026-12-02 第三次修「分数错位」—— 这次是**版式**问题，不是几何 bug。
    #
    # 实测（Playwright 量 SVG 内部坐标）：
    #   弧顶 y=42，弧内缘 y≈49.5（线宽 15）
    #   「50」刻度 y=22，「25」「75」刻度 y=52
    #   42px 大分数：字顶 y=59、字底 y=108
    # → 大数字**顶到弧顶**（离弧内缘只差 9.5px），
    #   而且和「50」刻度只差 37px，视觉上像「83」被挤在刻度中间。
    #
    # 改法：把分数**沉到半圆正中心**（弧心附近），
    #   刻度改成挂在**弧外侧**（r+18）并避开左右两端，
    #   这样三个层级的垂直关系是：刻度(外) → 数字(中) → 标签/徽章(下)。
    for frac, name in ((0, "0"), (0.25, "25"), (0.5, "50"), (0.75, "75"), (1, "100")):
        tx, ty = pt(frac, r + 20)
        tx = min(max(tx, 13), w - 13)      # ★ 左右留 13px 安全边
        parts.append(_txt(tx, ty + 3, name, 9.5, c_sub))
    # 中央数字：基线在 cy-16（42px 字的字顶 ≈ cy-46，稳稳落在弧内侧）
    parts.append(_txt(cx, cy - 16, f"{v:.0f}", 42, c_main, "middle", 800))
    # 标签紧跟数字下方
    parts.append(_txt(cx, cy + 8, label, 11.5, c_sub))
    if band:
        # ★ 徽章：y = cy+18，高 22 → 底边 cy+40 = 170 < 176，不被裁
        parts.append(f'<rect x="{cx - 29:.1f}" y="{cy + 18:.1f}" width="58" height="22" '
                     f'rx="11" fill="{c_band}" fill-opacity=".14" '
                     f'stroke="{c_band}" stroke-opacity=".42"/>')
        parts.append(_txt(cx, cy + 33, f"{band}档", 11.5, c_band, "middle", 700))
    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    return f'<div class="chart-wrap gauge-wrap">{svg}</div>'


# ---------------------------------------------------------------- 2. 六维雷达

def radar(dims: dict[str, Any], title: str = "六维运势雷达",
          compare: dict[str, Any] | None = None,
          compare_label: str = "基准 60") -> str:
    """六维评分雷达图（大图，560×560）。

    `compare`：可选的参照虚线（默认画 60 分及格线）。

    ★ v4：490→560，网格加重、刻度值加粗、数据点加光晕。
      原来在通栏卡里显得「挤在一小块」，放大后并排布局才压得住。
    """
    keys = list(dims.keys())
    n = len(keys)
    if n < 3:
        return _wrap(title, '<div class="empty">维度不足</div>')
    w = h = 560
    cx, cy = w / 2, h / 2 + 6
    r = 182

    def angle(i: int) -> float:
        return -90 + i * 360 / n

    parts = []
    # 同心环（5 圈）
    for ring in (0.2, 0.4, 0.6, 0.8, 1.0):
        pts = " ".join(
            f"{cx + r * ring * math_cos(angle(i)):.1f},"
            f"{cy + r * ring * math_sin(angle(i)):.1f}" for i in range(n))
        parts.append(f'<polygon points="{pts}" fill="none" stroke="{T.GRID}" '
                     f'stroke-width="{1.8 if ring == 1.0 else 1.3}"/>')
        # 刻度值（挂在最上面那根轴的右侧，避开轴线）
        parts.append(_txt(cx + 8, cy - r * ring + 4, f"{int(ring * 100)}", 10.5,
                          T.INK_4, "start", 600))
    # 轴线
    for i in range(n):
        a = math.radians(angle(i))
        parts.append(f'<line x1="{cx:.1f}" y1="{cy:.1f}" '
                     f'x2="{cx + r * math.cos(a):.1f}" '
                     f'y2="{cy + r * math.sin(a):.1f}" stroke="{T.GRID}" '
                     f'stroke-width="1.2"/>')

    # 参照多边形（60 分）
    ref = compare if compare else {k: 60 for k in keys}
    rpts = []
    for i, k in enumerate(keys):
        ratio = max(0.0, min(1.0, float(ref.get(k) or 0) / 100.0))
        a = math.radians(angle(i))
        rpts.append(f"{cx + r * ratio * math.cos(a):.1f},"
                    f"{cy + r * ratio * math.sin(a):.1f}")
    parts.append(f'<polygon points="{" ".join(rpts)}" fill="none" '
                 f'stroke="{T.INK_4}" stroke-width="1.6" stroke-dasharray="5 4"/>')

    # 数据多边形（渐变填充）
    data = []
    for i, k in enumerate(keys):
        v = float(dims.get(k) or 0)
        ratio = max(0.0, min(1.0, v / 100.0))
        a = math.radians(angle(i))
        px = cx + r * ratio * math.cos(a)
        py = cy + r * ratio * math.sin(a)
        data.append((px, py, v, k, a))
    poly = " ".join(f"{p[0]:.1f},{p[1]:.1f}" for p in data)
    parts.append(f'<polygon points="{poly}" fill="{T.ACCENT}" fill-opacity=".22" '
                 f'stroke="{T.ACCENT}" stroke-width="3" stroke-linejoin="round"/>')
    for px, py, v, k, a in data:
        col = _band_color(v)
        # 光晕：让分数点在浅纸底上也一眼看得见
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="11" fill="{col}" '
                     f'fill-opacity=".18"/>')
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="6" fill="{col}" '
                     f'stroke="{T.PAPER_1}" stroke-width="2"/>')
        lx = cx + (r + 34) * math.cos(a)
        ly = cy + (r + 34) * math.sin(a)
        anchor = "middle"
        if math.cos(a) > 0.35:
            anchor = "start"
        elif math.cos(a) < -0.35:
            anchor = "end"
        dy = 0 if abs(math.sin(a)) > 0.5 else -2
        parts.append(_txt(lx, ly - 6 + dy, k, 14.5, T.INK, anchor, 700))
        parts.append(_txt(lx, ly + 13 + dy, f"{v:.0f} 分", 13, col, anchor, 700))

    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    legend = _legend([(T.ACCENT, "本命六维"), (T.INK_4, compare_label)])
    return _wrap(title, svg, legend,
                 "六条轴各自独立：越靠外分越高（满分 100）。虚线是 60 分基准线。")


# ---------------------------------------------------------------- 3. 五行环形图

def wuxing_donut(wuxing: dict[str, float],
                 xi: str = "", ji: str = "",
                 title: str = "五行分布") -> str:
    """五行占比环形图。喜用神加亮边框，忌神标「忌」。"""
    data = {k: float(wuxing.get(k, 0) or 0) for k in WUXING_ORDER}
    total = sum(data.values())
    size = 340
    cx = cy = size / 2
    r_out, r_in = 128, 82
    if total <= 0:
        return _wrap(title, '<div class="empty">没有五行数据</div>')

    xi_set, ji_set = _split_set(xi), _split_set(ji)
    angle = -90.0
    segs = []
    for k in WUXING_ORDER:
        v = data[k]
        if v <= 0:
            continue
        sweep = v / total * 360
        a0, a1 = angle, angle + sweep
        segs.append(_arc_path(cx, cy, r_out, r_in, a0, a1, WUXING_COLORS[k],
                              hi=bool(k in xi_set)))
        mid_deg = (a0 + a1) / 2
        lr = (r_out + r_in) / 2
        lx, ly = cx + lr * math_cos(mid_deg), cy + lr * math_sin(mid_deg)
        segs.append(_txt(lx, ly + 5, k, 15, T.PAPER_1, "middle", 700))
        ox = cx + (r_out + 19) * math_cos(mid_deg)
        oy = cy + (r_out + 19) * math_sin(mid_deg)
        pct = v / total * 100
        col = BAD if k in ji_set else (GOOD if k in xi_set else T.INK_2)
        segs.append(_txt(ox, oy + 4, f"{pct:.1f}%", 11.5, col, "middle", 700))
        angle = a1

    # 中心
    segs.append(f'<circle cx="{cx}" cy="{cy}" r="{r_in - 6}" fill="{T.PAPER_1}" '
                f'fill-opacity=".55"/>')
    segs.append(_txt(cx, cy - 6, "五行旺衰", 11.5, T.INK_3))
    segs.append(_txt(cx, cy + 20, _strength_label(wuxing), 20, T.INK, "middle", 800))

    svg = _svg_open(size, size) + "".join(segs) + "</svg>"
    legend = _legend([(WUXING_COLORS[k], f"{k} {data[k] * 100:.1f}%")
                      for k in WUXING_ORDER if data[k] > 0])
    return _wrap(title, svg, legend, "环上标的是占比；外圈百分比旁的绿字＝喜用神，红字＝忌神。")


def _arc_path(cx: float, cy: float, r_out: float, r_in: float,
              a0: float, a1: float, color: str, hi: bool = False) -> str:
    """环形扇段路径（角度制，0° = 3 点方向，顺时针为正）。"""
    x0 = cx + r_out * math_cos(a0)
    y0 = cy + r_out * math_sin(a0)
    x1 = cx + r_out * math_cos(a1)
    y1 = cy + r_out * math_sin(a1)
    x2 = cx + r_in * math_cos(a1)
    y2 = cy + r_in * math_sin(a1)
    x3 = cx + r_in * math_cos(a0)
    y3 = cy + r_in * math_sin(a0)
    large = 1 if (a1 - a0) > 180 else 0
    stroke = f' stroke="{T.GOLD_2}" stroke-width="2.4"' if hi else ""
    return (f'<path d="M {x0:.2f} {y0:.2f} A {r_out} {r_out} 0 {large} 1 '
            f'{x1:.2f} {y1:.2f} L {x2:.2f} {y2:.2f} '
            f'A {r_in} {r_in} 0 {large} 0 {x3:.2f} {y3:.2f} Z" '
            f'fill="{color}" fill-opacity=".90"{stroke}/>')


def _strength_label(wuxing: dict[str, float]) -> str:
    order = sorted(wuxing.items(), key=lambda x: -x[1])
    if not order or order[0][1] <= 0:
        return "—"
    return f"{order[0][0]}旺"


# ---------------------------------------------------------------- 4. 五行柱状图

def wuxing_bars(wuxing: dict[str, float], xi: str = "", ji: str = "",
                title: str = "五行强弱（喜用 / 忌神）") -> str:
    """五行柱状图。忌神柱标红、喜用神柱描金边。"""
    data = {k: float(wuxing.get(k, 0) or 0) for k in WUXING_ORDER}
    xi_set, ji_set = _split_set(xi), _split_set(ji)
    w, h = 520, 300
    pad_l, pad_b, pad_t, pad_r = 44, 48, 22, 14
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    cw = pw / 5
    top = max(data.values()) if data else 0
    top = max(top, 0.05)

    parts = []
    # 横向网格 + 百分比刻度
    for i in range(5):
        v = top * i / 4
        y = h - pad_b - (v / top) * ph
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" '
                     f'stroke="{T.GRID_SOFT}" stroke-width="1"/>')
        parts.append(_txt(pad_l - 8, y + 3.5, f"{v * 100:.0f}%", 9.5, T.INK_4, "end"))

    for i, k in enumerate(WUXING_ORDER):
        v = data[k]
        bh = (v / top) * ph
        x = pad_l + i * cw + cw * 0.2
        bw = cw * 0.6
        y = h - pad_b - bh
        color = WUXING_COLORS[k]
        hi = k in xi_set
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" '
                     f'height="{max(2.0, bh):.1f}" rx="7" fill="{color}" '
                     f'fill-opacity="{0.94 if hi else 0.76}"'
                     + (f' stroke="{T.GOLD_2}" stroke-width="2"' if hi else "")
                     + "/>")
        parts.append(_txt(x + bw / 2, y - 8, f"{v * 100:.1f}%", 11.5, T.INK, "middle", 700))
        parts.append(_txt(x + bw / 2, h - pad_b + 18, k, 13.5, T.INK, "middle", 700))
        if k in ji_set:
            parts.append(_txt(x + bw / 2, h - pad_b + 34, "忌神", 10.5, BAD, "middle", 700))
        elif hi:
            parts.append(_txt(x + bw / 2, h - pad_b + 34, "喜用", 10.5, GOOD, "middle", 700))
        else:
            parts.append(_txt(x + bw / 2, h - pad_b + 34, "中性", 10, T.INK_4))

    parts.append(f'<line x1="{pad_l}" y1="{h - pad_b}" x2="{w - pad_r}" '
                 f'y2="{h - pad_b}" stroke="{T.AXIS}" stroke-width="1.2"/>')
    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    legend = _legend([(GOOD, "喜用神（金边）"), (BAD, "忌神"), (T.INK_4, "中性"),
                      (T.PAPER_2, "柱高＝该五行占比")])
    return _wrap(title, svg, legend)


# ---------------------------------------------------------------- 5. 五行生克关系图

def wuxing_cycle(wuxing: dict[str, float], xi: str = "", ji: str = "",
                 day_element: str = "", title: str = "五行生克关系") -> str:
    """五行相生相克环形关系图（540×520）。

    外圈五个节点（半径按本命占比放大），
    **外侧圆弧箭头＝相生**（木→火→土→金→水→木），
    **中央五角直线＝相克**（木克土…），箭头指向被克的一方。
    """
    if not wuxing:
        return _wrap(title, '<div class="empty">没有五行数据</div>')
    data = {k: float(wuxing.get(k, 0) or 0) for k in WUXING_ORDER}
    total = sum(data.values()) or 1.0
    xi_set, ji_set = _split_set(xi), _split_set(ji)

    w, h = 540, 520
    cx, cy = w / 2, h / 2 - 10
    R = 126                      # 节点圆心所在半径
    RA = R + 40                  # 相生圆弧半径（在节点外侧）
    SHENG = {"木": "火", "火": "土", "土": "金", "金": "水", "水": "木"}
    KE = {"木": "土", "土": "水", "水": "火", "火": "金", "金": "木"}

    pos: dict[str, tuple[float, float]] = {}
    ang: dict[str, float] = {}
    rad_of: dict[str, float] = {}
    for i, k in enumerate(WUXING_ORDER):
        a = -90 + i * 72
        ang[k] = a
        r_ = math.radians(a)
        pos[k] = (cx + R * math.cos(r_), cy + R * math.sin(r_))
        rad_of[k] = 22 + (data[k] / total) * 40          # 22–62

    parts: list[str] = []
    # 参考圆
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="{R}" fill="none" '
                 f'stroke="{T.GRID_SOFT}" stroke-width="1.2"/>')

    def arrow(x: float, y: float, ux: float, uy: float, color: str,
              size: float = 8.0) -> str:
        px, py = -uy, ux
        return (f'<path d="M {x:.1f} {y:.1f} L {x - ux * size * 1.6 + px * size:.1f} '
                f'{y - uy * size * 1.6 + py * size:.1f} L '
                f'{x - ux * size * 1.6 - px * size:.1f} '
                f'{y - uy * size * 1.6 - py * size:.1f} Z" fill="{color}"/>')

    # ---- 相生：外侧圆弧 ----
    for a_k, b_k in SHENG.items():
        a0 = ang[a_k] + 15
        a1 = ang[b_k] - 15
        if a1 < a0:
            a1 += 360
        r0, r1 = math.radians(a0), math.radians(a1)
        x0, y0 = cx + RA * math.cos(r0), cy + RA * math.sin(r0)
        x1, y1 = cx + RA * math.cos(r1), cy + RA * math.sin(r1)
        large = 1 if (a1 - a0) > 180 else 0
        parts.append(f'<path d="M {x0:.1f} {y0:.1f} A {RA} {RA} 0 {large} 1 '
                     f'{x1:.1f} {y1:.1f}" fill="none" stroke="{T.CELADON}" '
                     f'stroke-width="2" stroke-opacity=".75" stroke-linecap="round"/>')
        # 箭头沿弧切线（顺时针方向的切线）
        tx, ty = -math.sin(r1), math.cos(r1)
        parts.append(arrow(x1, y1, tx, ty, T.CELADON))

    # ---- 相克：中央五角 ----
    for a_k, b_k in KE.items():
        # 从 a 到 b 的方向（可能跨过 0°，取较短的那段）
        d = (ang[b_k] - ang[a_k]) % 360
        sign = 1 if d < 180 else -1
        x0, y0 = pos[a_k]
        x1, y1 = pos[b_k]
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy) or 1
        ux, uy = dx / ln, dy / ln
        ra, rb = rad_of[a_k] + 7, rad_of[b_k] + 7
        sx, sy = x0 + ux * ra, y0 + uy * ra
        ex, ey = x1 - ux * rb, y1 - uy * rb
        parts.append(f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" '
                     f'stroke="{T.ACCENT}" stroke-width="1.5" stroke-dasharray="7 5" '
                     f'stroke-opacity=".8"/>')
        parts.append(arrow(ex, ey, ux, uy, T.ACCENT, 7.0))

    # ---- 节点 ----
    for k in WUXING_ORDER:
        x, y = pos[k]
        ratio = data[k] / total
        rad = rad_of[k]
        color = WUXING_COLORS[k]
        hi = k in xi_set
        stroke_c = T.GOLD_2 if hi else (T.ACCENT if k in ji_set else T.HAIRLINE_2)
        fill_op = .26 if k in ji_set else (.40 if hi else .24)
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{rad:.1f}" '
                     f'fill="{T.PAPER_1}" fill-opacity=".92"/>')
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{rad:.1f}" '
                     f'fill="{color}" fill-opacity="{fill_op}" stroke="{stroke_c}" '
                     f'stroke-width="{2.6 if (hi or k in ji_set) else 1.4}"/>')
        parts.append(_txt(x, y, k, 20, color, "middle", 800))
        # 占比放在「远离圆心」的一侧，避免压在五角线上
        ux, uy = (x - cx) / (R or 1), (y - cy) / (R or 1)
        parts.append(_txt(x + ux * (rad + 15), y + uy * (rad + 15) + 4,
                          f"{ratio * 100:.0f}%", 10.5, T.INK_3, "middle", 600))
        # 喜忌 / 日主标签贴在节点内下沿
        tag = ""
        if k == day_element:
            tag = "日主"
        elif hi:
            tag = "喜用"
        elif k in ji_set:
            tag = "忌神"
        if tag:
            tc = T.INK if tag == "日主" else (GOOD if tag == "喜用" else BAD)
            parts.append(_txt(x, y + rad - 7, tag, 10, tc, "middle", 700))

    # ---- 图内说明 ----
    parts.append(_txt(cx, h - 52, "外圈实线弧（青）＝ 相生：木生火 · 火生土 · 土生金 · 金生水 · 水生木",
                      10.5, T.CELADON, "middle", 600))
    parts.append(_txt(cx, h - 32, "中央虚线（朱）＝ 相克：木克土 · 土克水 · 水克火 · 火克金 · 金克木",
                      10.5, T.ACCENT, "middle", 600))
    parts.append(_txt(cx, h - 12, "圆的大小＝该五行在本命的占比", 10.5, T.INK_4))

    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    legend = _legend([(T.CELADON, "相生（外弧）"), (T.ACCENT, "相克（五角）"),
                      (T.GOLD_2, "喜用神（金边）"), (T.ACCENT, "忌神（朱边）")])
    return _wrap(title, svg, legend)


# ---------------------------------------------------------------- 6. 十神力量分布

def shishen_bars(counts: dict[str, float],
                 title: str = "十神力量分布（本命 + 大运 + 流年）") -> str:
    """十神力量柱状图。`counts`: {十神: 力量}。"""
    if not counts:
        return _wrap(title, '<div class="empty">没有十神数据</div>')
    items = sorted(counts.items(), key=lambda x: -x[1])
    w, h = 520, 330
    pad_l, pad_b, pad_t, pad_r = 46, 52, 22, 14
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    top = max([v for _, v in items] or [1]) or 1
    cw = pw / max(1, len(items))

    parts = []
    for i in range(5):
        v = top * i / 4
        y = h - pad_b - (v / top) * ph
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" '
                     f'stroke="{T.GRID_SOFT}" stroke-width="1"/>')
        parts.append(_txt(pad_l - 8, y + 3.5, f"{v:.1f}", 9.5, T.INK_4, "end"))

    for i, (name, v) in enumerate(items):
        x = pad_l + i * cw + cw * 0.18
        bw = cw * 0.64
        bh = (v / top) * ph
        y = h - pad_b - bh
        color = WUXING_CORES.get(name, T.CLAY)
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" '
                     f'height="{max(2.0, bh):.1f}" rx="6" fill="{color}" '
                     f'fill-opacity=".82"/>')
        parts.append(_txt(x + bw / 2, y - 7, f"{v:g}", 11, T.INK, "middle", 700))
        # 十神名（两字竖排，省横向空间）
        parts.append(_txt(x + bw / 2, h - pad_b + 20, name[0], 12.5, T.INK, "middle", 600))
        parts.append(_txt(x + bw / 2, h - pad_b + 36, name[1] if len(name) > 1 else "",
                          12.5, T.INK, "middle", 600))

    parts.append(f'<line x1="{pad_l}" y1="{h - pad_b}" x2="{w - pad_r}" '
                 f'y2="{h - pad_b}" stroke="{T.AXIS}" stroke-width="1.2"/>')
    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    legend = _legend([(WUXING_CORES.get(k, T.CLAY), k) for k, _ in items[:6]])
    return _wrap(title, svg, legend,
                 "力量＝该十神在本命四柱 / 当前大运 / 流年里出现的次数加权。")


# ---------------------------------------------------------------- 7. 六维分数构成

def score_breakdown(detail: dict[str, Any], dims: dict[str, Any] | None = None,
                    title: str = "六维分数构成拆解") -> str:
    """把每个维度拆成「结构底分 + 周期分 + 课象分 + 牌象微调 + 日历微调」。

    横轴以 0 为基准：正分向右堆、负分向左堆，末端圆点＝该维总分。
    这样「为什么是这个分」一眼可读，而不是只给一个数字。
    """
    dims = dims or {}
    keys = list(detail.keys())
    if not keys:
        return _wrap(title, '<div class="empty">没有分数明细</div>')
    COMP = [("结构底分", T.CLAY), ("周期分", T.CELADON),
            ("课象分", T.GOLD), ("牌象微调", T.INK_3), ("日历微调", T.ACCENT)]
    # ★ v5：宽度 700 → 1040 —— 原来 SVG 被 max-width:700 卡住，
    #   在 1122px 宽的卡片里居中，左右各留 211px 空白，
    #   看起来就是「内容挤在中间一小团」。拉满卡片宽度后条更长、更好读。
    w = 1040
    row_h = 48
    pad_t, pad_b, pad_l = 38, 52, 74
    h = pad_t + pad_b + row_h * len(keys)
    x0 = 236                      # 零点位置
    scale_r = (w - x0 - 46) / 100.0   # 右侧 100 分长度
    scale_l = (x0 - pad_l - 8) / 30.0  # 左侧最多 -30

    parts = []
    # 零线与刻度
    parts.append(f'<line x1="{x0}" y1="{pad_t - 8}" x2="{x0}" y2="{h - pad_b + 6}" '
                 f'stroke="{T.AXIS}" stroke-width="1.4"/>')
    for v in (20, 40, 60, 80, 100):
        x = x0 + v * scale_r
        parts.append(f'<line x1="{x:.1f}" y1="{pad_t - 8}" x2="{x:.1f}" '
                     f'y2="{h - pad_b + 6}" stroke="{T.GRID_SOFT}" stroke-width="1"/>')
        parts.append(_txt(x, h - pad_b + 22, f"{v}", 9.5, T.INK_4))
    for v in (10, 20):
        x = x0 - v * scale_l
        parts.append(f'<line x1="{x:.1f}" y1="{pad_t - 8}" x2="{x:.1f}" '
                     f'y2="{h - pad_b + 6}" stroke="{T.GRID_SOFT}" stroke-width="1"/>')
        parts.append(_txt(x, h - pad_b + 22, f"-{v}", 9.5, T.INK_4))
    parts.append(_txt(x0, h - pad_b + 40, "分数（各项相加 = 维度总分）", 10.5, T.INK_4))

    for r, dim in enumerate(keys):
        cy = pad_t + r * row_h + row_h / 2
        # 维度名 + 总分
        parts.append(_txt(pad_l - 12, cy + 4, dim, 13, T.INK, "end", 700))
        total = dims.get(dim)
        d = detail.get(dim) or {}
        if total is None:
            total = d.get("总分", 0)
        parts.append(_txt(pad_l - 12, cy + 19, f"{float(total or 0):g} 分", 10.5,
                          _band_color(float(total or 0)), "end", 700))
        pos_x = x0
        neg_x = x0
        for name, color in COMP:
            v = float(d.get(name) or 0)
            if abs(v) < 0.05:
                continue
            if v > 0:
                seg = v * scale_r
                parts.append(f'<rect x="{pos_x:.1f}" y="{cy - 9}" width="{seg:.1f}" '
                             f'height="18" rx="4" fill="{color}" fill-opacity=".78"/>')
                if seg > 24:
                    parts.append(_txt(pos_x + seg / 2, cy + 4, f"{v:+.0f}", 10,
                                      T.PAPER_1, "middle", 700))
                pos_x += seg
            else:
                seg = -v * scale_l
                parts.append(f'<rect x="{neg_x - seg:.1f}" y="{cy - 9}" '
                             f'width="{seg:.1f}" height="18" rx="4" fill="{color}" '
                             f'fill-opacity=".78"/>')
                if seg > 24:
                    parts.append(_txt(neg_x - seg / 2, cy + 4, f"{v:+.0f}", 10,
                                      T.PAPER_1, "middle", 700))
                neg_x -= seg
        # 末端标记
        end = max(pos_x, x0)
        parts.append(f'<circle cx="{end:.1f}" cy="{cy}" r="4.6" fill="{T.INK}"/>')

    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    legend = _legend([(c, n) for n, c in COMP])
    return _wrap(title, svg, legend,
                 "每行从左到右依次相加；向左的段是扣分项（如日历微调为负）。")


# ---------------------------------------------------------------- 8. 大运走势

def dayun_curve(dayun_list: list[dict[str, Any]],
                current_year: int | None = None,
                score_fn: Any = None,
                title: str = "大运走势（0–80 岁）") -> str:
    """大运走势图：背景色块＝每步大运，折线＝逐年助力分。"""
    if not dayun_list:
        return _wrap(title, '<div class="empty">没有大运数据</div>')
    w, h = 760, 330
    pad_l, pad_r, pad_t, pad_b = 48, 18, 30, 52
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    max_age = 80

    def x_of(age: float) -> float:
        return pad_l + (age / max_age) * pw

    def y_of(score: float) -> float:
        return pad_t + (1 - max(0.0, min(100.0, score)) / 100.0) * ph

    parts = []
    for s in (0, 25, 50, 75, 100):
        y = y_of(s)
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" '
                     f'stroke="{T.GRID_SOFT}" stroke-width="1"/>')
        parts.append(_txt(pad_l - 8, y + 3.5, f"{s}", 9.5, T.INK_4, "end"))
    for a in range(0, max_age + 1, 10):
        parts.append(_txt(x_of(a), h - pad_b + 18, f"{a}", 10, T.INK_4))
    parts.append(_txt(pad_l + pw / 2, h - pad_b + 40, "年龄（岁）", 10.5, T.INK_4))

    for d in dayun_list:
        a0 = d.get("age_start") or 0
        a1 = d.get("age_end") or (a0 + 10)
        x0, x1 = x_of(a0), x_of(a1)
        # ★ 2026-12-02：x_of() 没有上界钳制 —— 大运走到 80 岁以后
        #   （如 75→85 岁）x1 会超出绘图区甚至超出 viewBox，
        #   色块就画到画布外面（页面上表现为右侧一块「飘出去」的竖条）。
        #   这里把色块/竖线都钳进绘图区。
        x0 = min(max(x0, pad_l), w - pad_r)
        x1 = min(max(x1, pad_l), w - pad_r)
        is_cur = bool(current_year and d.get("start") and d.get("end")
                      and d["start"] <= current_year <= d["end"])
        color = WUXING_CORES.get(d.get("shishen") or "", T.CLAY)
        parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{max(1, x1 - x0):.1f}" '
                     f'height="{ph}" fill="{color}" '
                     f'fill-opacity="{0.22 if is_cur else 0.09}"/>')
        parts.append(f'<line x1="{x0:.1f}" y1="{pad_t}" x2="{x0:.1f}" '
                     f'y2="{pad_t + ph}" stroke="{T.HAIRLINE}" stroke-width="1"/>')
        if is_cur:
            parts.append(f'<rect x="{x0:.1f}" y="{pad_t}" width="{max(1, x1 - x0):.1f}" '
                         f'height="{ph}" fill="none" stroke="{T.ACCENT}" '
                         f'stroke-width="2"/>')
        if x1 - x0 > 30:
            # ★ 2026-12-02：x_of() 没做上界钳制 —— 大运走到 80 岁以后
            #   （如 75→85 岁）x1 会超出绘图区甚至超出 viewBox，
            #   干支标签就被画到画布外，页面上表现为「字飘到框右边」。
            #   这里把标签锚点钳进 [pad_l+14, w-pad_r-14]。
            tx = min(max((x0 + x1) / 2, pad_l + 14), w - pad_r - 14)
            parts.append(_txt(tx, pad_t + 16, d.get("ganzhi") or "",
                              12, T.ACCENT if is_cur else T.INK,
                              "middle", 700 if is_cur else 500))
            parts.append(_txt(tx, pad_t + 31, d.get("shishen") or "",
                              9.5, T.INK_3))

    if score_fn:
        pts = []
        for age in range(0, max_age + 1):
            try:
                s = score_fn(age)
            except Exception:      # noqa: BLE001
                s = None
            if s is None:
                continue
            pts.append(f"{x_of(age):.1f},{y_of(float(s)):.1f}")
        if len(pts) > 1:
            parts.append(f'<polyline points="{" ".join(pts)}" fill="none" '
                         f'stroke="{T.INK}" stroke-width="2.2" '
                         f'stroke-linejoin="round" stroke-linecap="round" '
                         f'stroke-opacity=".78"/>')

    if current_year:
        for d in dayun_list:
            if d.get("start") and d.get("end") and d["start"] <= current_year <= d["end"]:
                age = d.get("age_start") or 0
                x = x_of(age)
                # ★ 同样钳进绘图区，避免「当前 XX」标签飘到画布外
                tx = min(max(x, pad_l + 14), w - pad_r - 14)
                parts.append(f'<circle cx="{x:.1f}" cy="{pad_t - 12}" r="4.4" '
                             f'fill="{T.ACCENT}"/>')
                parts.append(_txt(tx, pad_t - 20, f"当前 {d.get('ganzhi') or ''}",
                                  10.5, T.ACCENT, "middle", 700))
                break

    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    legend = _legend([(T.ACCENT, "当前大运"), (T.CLAY, "其他大运（按十神着色）"),
                      (T.INK, "逐年助力分 0–100")])
    return _wrap(title, svg, legend)


# ---------------------------------------------------------------- 9. 大运 × 流年 双轴

def dayun_liunian_dual(dayun_list: list[dict[str, Any]],
                       liunian: list[dict[str, Any]],
                       current_year: int | None = None,
                       xi: str = "", ji: str = "",
                       day_element: str = "",
                       title: str = "大运 × 流年 双轴对比") -> str:
    """左轴＝大运（10 年一步，色块），右轴＝流年干支合喜忌的倾向分（折线）。"""
    if not dayun_list and not liunian:
        return _wrap(title, '<div class="empty">没有大运 / 流年数据</div>')
    w, h = 760, 380
    pad_l, pad_r, pad_t, pad_b = 52, 56, 34, 56
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b

    years = sorted({int(x.get("year") or 0) for x in liunian if x.get("year")})
    if years:
        y0, y1 = min(years), max(years)
    else:
        y0 = (dayun_list[0].get("start") or 2000) if dayun_list else 2000
        y1 = y0 + 10
    if y1 - y0 < 4:
        y1 = y0 + 4
    span = y1 - y0

    fav = liunian_favor(liunian, xi, ji, day_element)

    def x_of(year: float) -> float:
        return pad_l + ((year - y0) / span) * pw

    def y_of(score: float) -> float:
        return pad_t + (1 - max(0.0, min(100.0, score)) / 100.0) * ph

    parts = []
    for s in (0, 25, 50, 75, 100):
        y = y_of(s)
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" '
                     f'stroke="{T.GRID_SOFT}" stroke-width="1"/>')
        parts.append(_txt(pad_l - 8, y + 3.5, f"{s}", 9.5, T.CLAY, "end"))

    # 大运色块（背景，淡）
    for d in dayun_list:
        sy = d.get("start") or 0
        ey = d.get("end") or (sy + 9)
        if ey < y0 or sy > y1:
            continue
        xa, xb = x_of(max(sy, y0)), x_of(min(ey, y1))
        is_cur = bool(current_year and sy <= current_year <= ey)
        color = WUXING_CORES.get(d.get("shishen") or "", T.CLAY)
        parts.append(f'<rect x="{xa:.1f}" y="{pad_t}" width="{max(1, xb - xa):.1f}" '
                     f'height="{ph}" fill="{color}" '
                     f'fill-opacity="{0.16 if is_cur else 0.07}"/>')
        if is_cur:
            parts.append(f'<rect x="{xa:.1f}" y="{pad_t}" width="{max(1, xb - xa):.1f}" '
                         f'height="{ph}" fill="none" stroke="{T.ACCENT}" '
                         f'stroke-width="2" rx="3"/>')
        if xb - xa > 34:
            parts.append(_txt((xa + xb) / 2, pad_t + 15, d.get("ganzhi") or "",
                              11.5, T.ACCENT if is_cur else T.INK, "middle",
                              700 if is_cur else 500))

    # 50 分基准线（右轴=助力分中性）
    parts.append(f'<line x1="{pad_l}" y1="{y_of(50):.1f}" x2="{w - pad_r}" '
                 f'y2="{y_of(50):.1f}" stroke="{T.INK_4}" stroke-width="1.2" '
                 f'stroke-dasharray="5 5"/>')

    # 流年折线
    fy = [yy for yy in sorted(fav) if y0 <= yy <= y1]
    if len(fy) > 1:
        pts = " ".join(f"{x_of(yy):.1f},{y_of(fav[yy]):.1f}" for yy in fy)
        parts.append(f'<polyline points="{pts}" fill="none" stroke="{T.CELADON}" '
                     f'stroke-width="2.4" stroke-linejoin="round"/>')
    for yy in fy:
        v = fav[yy]
        col = GOOD if v > 50 else (BAD if v < 50 else T.INK_3)
        parts.append(f'<circle cx="{x_of(yy):.1f}" cy="{y_of(v):.1f}" r="4" '
                     f'fill="{col}" stroke="{T.PAPER_1}" stroke-width="1.4"/>')
        if yy == current_year:
            parts.append(_txt(x_of(yy), y_of(v) - 12, f"{yy}", 10.5, T.ACCENT,
                              "middle", 700))

    # x 轴：年份
    step = max(1, span // 10)
    for yy in range(y0, y1 + 1, step):
        parts.append(_txt(x_of(yy), h - pad_b + 18, f"{yy}", 9.5, T.INK_4))
    parts.append(_txt(pad_l + pw / 2, h - pad_b + 40, "流年（公历）", 10.5, T.INK_4))

    # 双轴标题：左＝数值轴（助力分），右＝分类轴（大运区间）
    # ★ 2026-12-03：这两个轴标题改用 **HTML 覆盖**（见 _overlay 的说明）。
    #   原来画成 SVG <text>：一是 Chrome 对 SVG 文本的 clientWidth/scrollWidth
    #   不是布局度量（54 vs 73），体检会误判成「溢出」；
    #   二是它们在绘图区**外面**，字号被共享层的 1em 顶大后真的会被 viewBox 裁掉。
    #   "大运" 右侧那个也一并改成 HTML，免得右边再留一个 14.5px 的旧坑。
    parts.append(f'<line x1="{w - pad_r}" y1="{pad_t}" x2="{w - pad_r}" '
                 f'y2="{pad_t + ph}" stroke="{T.CELADON}" stroke-opacity=".4" '
                 f'stroke-width="1.2"/>')

    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    ovl = [
        _overlay(pad_l - 34, pad_t - 12, "助力分", w, h, 10.5, T.CELADON, 700,
                 align="center"),
        _overlay(w - pad_r + 34, pad_t - 12, "大运", w, h, 10.5, T.INK_2, 700,
                 align="center"),
    ]
    legend = _legend([(T.ACCENT, "当前大运"), (T.CLAY, "大运区间（按十神着色）"),
                      (T.CELADON, "流年助力：喜用／忌神／生我／克我 加权"),
                      (T.INK_4, "50 分中性线")])
    return _wrap_plot(title, svg, ovl, legend)


# ---------------------------------------------------------------- 10. 流年干支力量

def gan_zhi_bars(liunian: list[dict[str, Any]],
                 xi: str = "", ji: str = "",
                 title: str = "流年干支力量对比") -> str:
    """流年干支的五行力量堆叠柱（上＝天干、下＝地支），忌神红点标注。"""
    if not liunian:
        return _wrap(title, '<div class="empty">没有流年数据</div>')
    items = sorted(liunian, key=lambda x: x.get("year", 0))[:20]
    xi_set, ji_set = _split_set(xi), _split_set(ji)

    w, h = 760, 320
    pad_l, pad_r, pad_t, pad_b = 48, 16, 30, 62
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    cw = pw / max(1, len(items))

    def y_of(v: float) -> float:
        return pad_t + (1 - max(0.0, min(2.0, v)) / 2.0) * ph

    parts = []
    for s in (0, 0.5, 1.0, 1.5, 2.0):
        y = y_of(s)
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" '
                     f'stroke="{T.GRID_SOFT}" stroke-width="1"/>')
        parts.append(_txt(pad_l - 8, y + 3.5, f"{s:.1f}", 9.5, T.INK_4, "end"))
    parts.append(_txt(pad_l - 8, pad_t - 10, "力量", 10, T.INK_3, "end"))

    for i, x in enumerate(items):
        gx = x.get("stem_wx") or ""
        bx = x.get("branch_wx") or ""
        cx = pad_l + i * cw + cw / 2
        bw = min(34, cw * 0.58)
        y_top, y_mid, y_bot = y_of(2.0), y_of(1.0), y_of(0.0)
        parts.append(f'<rect x="{cx - bw / 2:.1f}" y="{y_mid:.1f}" '
                     f'width="{bw:.1f}" height="{y_bot - y_mid:.1f}" rx="4" '
                     f'fill="{WUXING_COLORS.get(bx, T.INK_3)}" fill-opacity=".62"/>')
        parts.append(f'<rect x="{cx - bw / 2:.1f}" y="{y_top:.1f}" '
                     f'width="{bw:.1f}" height="{y_mid - y_top:.1f}" rx="4" '
                     f'fill="{WUXING_COLORS.get(gx, T.INK_3)}" fill-opacity=".95"/>')
        # 五行字
        if cw > 26:
            parts.append(_txt(cx, y_top + 16, gx, 10,
                              _on(WUXING_COLORS.get(gx, T.INK_3)), "middle", 700))
            parts.append(_txt(cx, y_mid + 18, bx, 10,
                              _on(WUXING_COLORS.get(bx, T.INK_3)), "middle", 700))
        if gx in ji_set:
            parts.append(f'<circle cx="{cx + bw / 2 + 5:.1f}" cy="{y_top + 9:.1f}" '
                         f'r="3.6" fill="{BAD}"/>')
        if bx in ji_set:
            parts.append(f'<circle cx="{cx + bw / 2 + 5:.1f}" cy="{y_mid + 9:.1f}" '
                         f'r="3.6" fill="{BAD}"/>')
        cur = x.get("year") == (liunian[-1].get("year") if liunian else 0)
        parts.append(_txt(cx, h - pad_b + 18, x.get("year", ""), 10, T.INK_3))
        parts.append(_txt(cx, h - pad_b + 34, x.get("ganzhi", ""), 12,
                          T.INK, "middle", 600))
        parts.append(_txt(cx, h - pad_b + 50, x.get("shishen", "") or "", 9.5,
                          T.INK_4))

    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    legend = _legend([(T.INK_3, "上半＝天干"), (T.PAPER_3, "下半＝地支"),
                      (BAD, "红点＝忌神五行")])
    return _wrap(title, svg, legend)


# ---------------------------------------------------------------- 11. 运势走势曲线

def daily_curve(daily: list[dict[str, Any]],
                title: str = "每日运势曲线",
                y_label: str = "运势分") -> str:
    """daily: [{"date": ..., "total": ...}]"""
    if not daily:
        return _wrap(title, '<div class="empty">没有走势数据</div>')
    w, h = 760, 300
    pad_l, pad_r, pad_t, pad_b = 48, 18, 24, 46
    pw, ph = w - pad_l - pad_r, h - pad_t - pad_b
    vals = [float(d.get("total") or 0) for d in daily]
    lo, hi = min(vals), max(vals)
    lo = max(0, min(lo - 8, 92))
    hi = min(100, max(hi + 8, lo + 4))
    if hi - lo < 1:
        hi = lo + 1

    def x_of(i: int) -> float:
        return pad_l + (i / max(1, len(daily) - 1)) * pw

    def y_of(v: float) -> float:
        return pad_t + (1 - (v - lo) / (hi - lo)) * ph

    parts = []
    for k in range(5):
        v = lo + (hi - lo) * k / 4
        y = y_of(v)
        parts.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{w - pad_r}" y2="{y:.1f}" '
                     f'stroke="{T.GRID_SOFT}" stroke-width="1"/>')
        parts.append(_txt(pad_l - 8, y + 3.5, f"{v:.0f}", 9.5, T.INK_4, "end"))

    pts = [f"{x_of(i):.1f},{y_of(v):.1f}" for i, v in enumerate(vals)]
    area = (f"{pad_l},{pad_t + ph} " + " ".join(pts) +
            f" {x_of(len(daily) - 1):.1f},{pad_t + ph}")
    parts.append(f'<polygon points="{area}" fill="{T.ACCENT}" fill-opacity=".10"/>')
    parts.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="{T.ACCENT}" '
                 f'stroke-width="2.4" stroke-linejoin="round"/>')
    for i, v in enumerate(vals):
        color = _band_color(v)
        parts.append(f'<circle cx="{x_of(i):.1f}" cy="{y_of(v):.1f}" r="3.4" '
                     f'fill="{color}"/>')
    # 最高 / 最低标注
    imax, imin = vals.index(max(vals)), vals.index(min(vals))
    for idx, tag, col in ((imax, "最高", GOOD), (imin, "最低", BAD)):
        px = x_of(idx)
        anchor, dx = "middle", 0.0
        if px < pad_l + 44:
            anchor, dx = "start", 2.0
        elif px > w - pad_r - 44:
            anchor, dx = "end", -2.0
        parts.append(_txt(px + dx, y_of(vals[idx]) - 12, f"{tag} {vals[idx]:.0f}",
                          10, col, anchor, 700))
    # x 轴标签
    step = max(1, len(daily) // 8)
    for i in range(0, len(daily), step):
        dsx = str(daily[i].get("date", ""))[5:]
        parts.append(_txt(x_of(i), h - pad_b + 18, dsx, 9.5, T.INK_4))
    parts.append(_txt(pad_l + pw / 2, h - pad_b + 38, "日期（月-日）", 10.5, T.INK_4))
    parts.append(_txt(pad_l - 8, pad_t - 8, y_label, 10, T.INK_3, "end"))

    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    legend = _legend([(T.ACCENT, "综合分"), (GOOD, "≥85 好"), (MID, "60–84 中"),
                      (BAD, "<60 差")])
    return _wrap(title, svg, legend)


# ---------------------------------------------------------------- 12. 月度热力图

def month_heatmap(monthly: list[dict[str, Any]],
                  title: str = "12 个月 × 6 维度 运势热力图") -> str:
    """monthly: [{"month": 1, "dims": {...}, "total": ..}]"""
    months = [m for m in (monthly or []) if m.get("dims")]
    if not months:
        return _wrap(title, '<div class="empty">没有月度数据</div>')
    dims = list((months[0].get("dims") or {}).keys())
    if not dims:
        return _wrap(title, '<div class="empty">没有维度数据</div>')

    w = 660
    cell_w, cell_h = 46, 40
    pad_l, pad_t, pad_b = 60, 56, 54
    h = pad_t + cell_h * len(dims) + pad_b

    parts = []
    # 列头（月份）
    for j, m in enumerate(months):
        x = pad_l + j * cell_w + cell_w / 2
        parts.append(_txt(x, pad_t - 22, f"{m.get('month')}月", 10.5, T.INK_2, "middle", 600))
    # ★ 2026-12-02：角标原来在 x = pad_l-12 = 48 且 text-anchor="end"，
    #   文字向左伸展 ≈80px → 起点 x≈-32，**整块跑到 viewBox 外面**，
    #   在页面上就是热力图左上角那个「维度＼月份」被裁掉一半。
    #   改成锚在 x=4（起笔），并给 pad_l 留够左边距。
    # ★ 2026-12-03：这个角标改用 **HTML 覆盖**（见 _overlay 的说明）：
    #   SVG <text> 的 clientWidth/scrollWidth 在 Chrome 里不是布局度量
    #   （10px 的 "维度＼月份" → 54 vs 73），通用体检脚本按 HTML 盒模型判溢出，
    #   会把这种 SVG 文本误判成「溢出 73px 只有 54px」。
    #   角标本来就在绘图区外面，HTML 覆盖更稳、也能选中。
    ovl_corner = _overlay(4, pad_t - 22, "维度＼月份", w, h, 10, T.INK_4, 400)

    for i, dim in enumerate(dims):
        y = pad_t + i * cell_h
        parts.append(_txt(pad_l - 12, y + cell_h / 2 + 4, dim, 12.5, T.INK, "end", 600))
        for j, m in enumerate(months):
            v = float((m.get("dims") or {}).get(dim) or 0)
            x = pad_l + j * cell_w
            # 低分 → 纸色；高分 → 朱砂（48–82 拉满整个色阶，对比更清楚）
            t = max(0.0, min(1.0, (v - 48) / 34))
            fill = _mix(T.PAPER_3, T.ACCENT, t)
            parts.append(f'<rect x="{x + 1.5:.1f}" y="{y + 1.5:.1f}" '
                         f'width="{cell_w - 3}" height="{cell_h - 3}" rx="5" '
                         f'fill="{fill}" fill-opacity="{0.30 + 0.68 * t:.2f}"/>')
            parts.append(_txt(x + cell_w / 2, y + cell_h / 2 + 4, f"{v:.0f}", 11,
                              T.PAPER_1 if t > 0.52 else T.INK, "middle", 700))

    # 色标
    lx, ly = pad_l, pad_t + cell_h * len(dims) + 16
    for k in range(20):
        t = k / 19
        parts.append(f'<rect x="{lx + k * 11:.1f}" y="{ly:.1f}" width="11" height="10" '
                     f'fill="{_mix(T.PAPER_3, T.ACCENT, t)}" '
                     f'fill-opacity="{0.30 + 0.68 * t:.2f}"/>')
    parts.append(_txt(lx - 8, ly + 9, "低", 10, T.INK_4, "end"))
    parts.append(_txt(lx + 20 * 11 + 8, ly + 9, "高", 10, T.INK_4, "start"))
    parts.append(_txt(lx + 20 * 11 + 40, ly + 9, "颜色越朱＝该月该维度越顺（每月取 15 日代表）",
                      10, T.INK_4, "start"))

    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    return _wrap_plot(title, svg, [ovl_corner], "",
                      "横看＝同一个月六个维度的强弱；竖看＝同一个维度全年起伏。")


# ---------------------------------------------------------------- 13. 卦象图

def hexagram(bagua: str, low: str = "", moving: int = 0,
             changed: str = "", title: str = "卦象") -> str:
    """六十四卦卦象图（自下而上六爻）+ 变卦预览。"""
    up_lines = TRIGRAM_LINES.get(bagua)
    low_lines = TRIGRAM_LINES.get(low)
    if not up_lines:
        return _wrap(title, '<div class="empty">无卦象</div>')
    lines = list(low_lines or [0, 0, 0]) + list(up_lines)   # 自下而上

    w, h = 340, 270
    bar_w, top = 132, 42
    step = 30
    cx = w / 2 - 18
    parts = []

    for i in range(6):
        y = top + i * step
        yang = lines[i]
        is_move = (i + 1) == moving
        color = T.ACCENT if is_move else T.INK
        op = "1" if is_move else ".82"
        if yang:
            parts.append(f'<rect x="{cx - bar_w / 2:.1f}" y="{y}" width="{bar_w}" '
                         f'height="11" rx="4" fill="{color}" fill-opacity="{op}"/>')
        else:
            parts.append(f'<rect x="{cx - bar_w / 2:.1f}" y="{y}" '
                         f'width="{(bar_w - 18) / 2:.1f}" height="11" rx="4" '
                         f'fill="{color}" fill-opacity="{op}"/>')
            parts.append(f'<rect x="{cx + 9:.1f}" y="{y}" '
                         f'width="{(bar_w - 18) / 2:.1f}" height="11" rx="4" '
                         f'fill="{color}" fill-opacity="{op}"/>')
        names = ["初", "二", "三", "四", "五", "上"]
        parts.append(_txt(cx - bar_w / 2 - 12, y + 9, f"{names[i]}爻", 10.5,
                          T.ACCENT if is_move else T.INK_4, "end",
                          700 if is_move else 400))
        if is_move:
            parts.append(_txt(cx + bar_w / 2 + 10, y + 10, "动", 10.5, T.ACCENT,
                              "start", 700))

    # 变卦预览
    cl = _changed_lines(changed, low)
    if cl:
        ox = w - 46
        for i in range(6):
            y = top + i * step + 2
            if cl[i]:
                parts.append(f'<rect x="{ox:.1f}" y="{y}" width="28" height="7" rx="2" '
                             f'fill="{T.INK_2}" fill-opacity=".55"/>')
            else:
                parts.append(f'<rect x="{ox:.1f}" y="{y}" width="10" height="7" rx="2" '
                             f'fill="{T.INK_2}" fill-opacity=".55"/>'
                             f'<rect x="{ox + 18:.1f}" y="{y}" width="10" height="7" '
                             f'rx="2" fill="{T.INK_2}" fill-opacity=".55"/>')
        parts.append(_txt(ox + 14, top + 6 * step + 14, f"变{changed}", 10,
                          T.INK_3))

    parts.append(_txt(cx, top - 14, f"{TRIGRAM_SYM.get(bagua, '')} {bagua}"
                      + (f" / {TRIGRAM_SYM.get(low, '')} {low}" if low else ""),
                      13.5, T.INK, "middle", 700))

    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    legend = _legend([(T.INK, "阳爻 / 阴爻"), (T.ACCENT, "动爻"), (T.INK_2, "变卦")])
    return _wrap(title, svg, legend)


# ---------------------------------------------------------------- 14. 塔罗牌位图

def tarot_spread(positions: list[dict[str, Any]],
                 title: str = "牌阵") -> str:
    """塔罗牌位图：按牌阵顺序排开，卡片带正逆位。"""
    if not positions:
        return _wrap(title, '<div class="empty">没有抽牌</div>')
    n = len(positions)
    cw, ch, gap = 108, 158, 18
    w = n * cw + (n - 1) * gap + 28
    h = ch + 74
    parts = []
    for i, p in enumerate(positions):
        x = 14 + i * (cw + gap)
        y = 42
        rev = "逆位" in str(p.get("正逆位", ""))
        suit = str(p.get("花色", ""))
        border = BAD if rev else GOOD
        parts.append(f'<rect x="{x}" y="{y}" width="{cw}" height="{ch}" rx="12" '
                     f'fill="{T.PAPER_1}" fill-opacity=".72" stroke="{border}" '
                     f'stroke-width="1.8"/>')
        parts.append(f'<rect x="{x + 6}" y="{y + 6}" width="{cw - 12}" '
                     f'height="{ch - 12}" rx="8" fill="none" stroke="{border}" '
                     f'stroke-opacity=".30"/>')
        parts.append(_txt(x + cw / 2, y + 62, _suit_symbol(suit), 32, border))
        for j, line in enumerate(_wrap_cn(str(p.get("牌", "")), 6)[:3]):
            parts.append(_txt(x + cw / 2, y + 96 + j * 16, line, 11.5, T.INK, "middle", 600))
        parts.append(_txt(x + cw / 2, y - 14, p.get("位置", ""), 11, T.INK_2, "middle", 600))
        parts.append(_txt(x + cw / 2, y + ch - 12, "逆位" if rev else "正位", 10.5,
                          border, "middle", 700))
    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    legend = _legend([(GOOD, "正位"), (BAD, "逆位")])
    return _wrap(title, svg, legend)


def _suit_symbol(suit: str) -> str:
    return {"权杖": "🜂", "圣杯": "🜄", "宝剑": "🜁", "星币": "🜃",
            "大阿卡纳": "✶"}.get(suit, "✦")


def _changed_lines(changed: Any, low: str = "") -> list[int]:
    """把「变卦」参数正规化成 6 条爻线（自下而上）。

    支持三种写法：
      - ""               → 不画变卦
      - "离"             → 单卦名（当作上卦，下卦沿用本卦）
      - "震离"/"震离卦"  → 上卦+下卦（卦名首字上、次字下）
    """
    s = str(changed or "").replace("卦", "").strip()
    if not s:
        return []
    if len(s) >= 2 and s[0] in TRIGRAM_LINES and s[1] in TRIGRAM_LINES:
        return list(TRIGRAM_LINES[s[1]]) + list(TRIGRAM_LINES[s[0]])
    if len(s) == 1 and s in TRIGRAM_LINES:
        return list(TRIGRAM_LINES.get(low) or [0, 0, 0]) + list(TRIGRAM_LINES[s])
    return []


def _wrap_cn(text: str, n: int) -> list[str]:
    """按字符数折行（中文按字断）。"""
    out, cur = [], ""
    for ch in str(text):
        cur += ch
        if len(cur) >= n:
            out.append(cur)
            cur = ""
    if cur:
        out.append(cur)
    return out


# ---------------------------------------------------------------- 15. 体用生克

def ti_yong_graph(body: str, use: str, body_el: str, use_el: str,
                  relation: str, good: bool = True,
                  title: str = "体用生克关系") -> str:
    """梅花体用生克关系图：两个卦 + 中间关系箭头。"""
    body_lines = TRIGRAM_LINES.get(body) or [0, 0, 0]
    use_lines = TRIGRAM_LINES.get(use) or [0, 0, 0]

    w, h = 460, 236
    parts = []

    def draw(cx: float, name: str, lines: list[int], color: str,
             label: str, el: str) -> None:
        top = 66
        for i in range(3):
            y = top + (2 - i) * 24
            if lines[i]:
                parts.append(f'<rect x="{cx - 36:.1f}" y="{y}" width="72" height="10" '
                             f'rx="4" fill="{color}" fill-opacity=".88"/>')
            else:
                parts.append(f'<rect x="{cx - 36:.1f}" y="{y}" width="27" height="10" '
                             f'rx="4" fill="{color}" fill-opacity=".88"/>')
                parts.append(f'<rect x="{cx + 9:.1f}" y="{y}" width="27" height="10" '
                             f'rx="4" fill="{color}" fill-opacity=".88"/>')
        parts.append(_txt(cx, top - 16, f"{TRIGRAM_SYM.get(name, '')} {name}", 14,
                          T.INK, "middle", 700))
        parts.append(_txt(cx, top + 3 * 24 + 12, f"{label} · {el}", 11.5, color,
                          "middle", 700))

    draw(92, body, body_lines, WUXING_COLORS.get(body_el, T.ACCENT), "体卦", body_el)
    draw(w - 92, use, use_lines, WUXING_COLORS.get(use_el, T.CLAY), "用卦", use_el)

    color = GOOD if good else BAD
    y = 112
    parts.append(f'<line x1="142" y1="{y}" x2="{w - 142}" y2="{y}" stroke="{color}" '
                 f'stroke-width="2.2" stroke-dasharray="7 5"/>')
    parts.append(f'<path d="M {w - 142} {y} l -10 -5.5 l 0 11 z" fill="{color}"/>')
    parts.append(_txt(w / 2, y - 12, relation, 13, color, "middle", 700))
    parts.append(_txt(w / 2, h - 16, "体为自身 · 用为所问之事", 10.5, T.INK_4))

    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    legend = _legend([(GOOD, "顺"), (BAD, "阻")])
    return _wrap(title, svg, legend)


# ---------------------------------------------------------------- 16. 占卜置信度

def confidence_meter(score: float, label: str = "",
                     reasons: list[str] | None = None,
                     title: str = "象的清晰度（置信度）") -> str:
    """占卜结果的置信度可视化：分数 + 分段条 + 依据条目。

    ★ 2026-12-04 重做（修「分数错位」）：
      1. **大数字与档位标签分行** —— 原来 label 硬编码在 x=92，
         而 28px 的「88 分」宽度会随数字位数变化（两位数 ≈80px、
         三位数 ≈92px）→ label 会压到数字上。改成：大数字一行、
         标签单独一行，**永不重叠**，也不再依赖像素估算。
      2. **指针朝下** —— 它指的是分段条上的位置，尖端应该对着条。
      3. **指针与数字用同一个值** —— 原来指针按 v/100 算位置、
         数字按 round(v) 显示，0.5 的差会让指针和读数看着对不上。
      4. **分段条用纯色**（未点亮=浅灰面，已点亮=青瓷），
         不用 fill-opacity 混色 —— 扁平风格不留半透明的"渐变感"。
    """
    v = max(0.0, min(100.0, float(score or 0)))
    iv = int(round(v))          # ★ 指针和数字共用这一个值
    reasons = reasons or []
    w = 440
    h = 128  # 依据条目用 HTML 渲染，不占 SVG
    parts = []

    # ---- 分段条（5 段，纯色，未点亮=浅灰 / 已点亮=青瓷）----
    x0, y0 = 20, 66
    bw, bh = w - 40, 20
    segs = 5
    for i in range(segs):
        x = x0 + bw / segs * i
        on = iv >= (i + 1) * 20 - 0.01
        fill = T.CELADON if on else T.PAPER_3
        parts.append(f'<rect x="{x + 1:.1f}" y="{y0}" width="{bw / segs - 2:.1f}" '
                     f'height="{bh}" rx="4" fill="{fill}"/>')

    # ---- 指针（尖端朝下，精确对准 round 后的分数）----
    px = x0 + bw * iv / 100
    parts.append(f'<path d="M {px:.1f} {y0 - 13} l 7 11 l -14 0 z" fill="{T.ACCENT}"/>')

    # ---- 大数字 + 档位标签（分行，永不重叠）----
    parts.append(_txt(x0, 40, f"{iv}", 30, T.INK, "start", 800))
    parts.append(_txt(x0 + 46, 40, "分", 13, T.INK_3, "start", 600))
    if label:
        parts.append(_txt(x0 + 72, 40, label, 13, T.ACCENT, "start", 700))

    # ---- 指针下的读数（和指针同一个值）----
    parts.append(_txt(px, y0 + bh + 18, f"{iv}", 11.5, T.ACCENT, "middle", 800))
    # ---- 两端说明 ----
    parts.append(_txt(x0, y0 + bh + 18, "象散 / 多解", 10, T.INK_4, "start"))
    parts.append(_txt(x0 + bw, y0 + bh + 18, "象专 / 一断", 10, T.INK_4, "end"))
    # ---- 顶部说明 ----
    parts.append(_txt(x0, y0 - 26, "不确定 ← → 确定", 10.5, T.INK_3, "start"))

    svg = _svg_open(w, h) + "".join(parts) + "</svg>"
    rl = "".join(f'<li>{esc(r)}</li>' for r in reasons[:4])
    extra = f'<ul class="conf-why">{rl}</ul>' if rl else ""
    legend = (f'<div class="chart-legend"><span><i style="background:{T.CELADON}"></i>'
              f'满分 100 = 象意单刀直入</span></div>')
    return _wrap(title, svg, legend + extra)


# ---------------------------------------------------------------- 工具

def math_cos(deg: float) -> float:
    return math.cos(math.radians(deg))


def math_sin(deg: float) -> float:
    return math.sin(math.radians(deg))


def math_radians(deg: float) -> float:
    return math.radians(deg)
