#!/usr/bin/env python3
"""AI 工作台 16 个服务图标的生成器（单一真源）。

★ 设计规范（与 check_app_icons.py 的验收口径完全一致）：
  · viewBox 0 0 64 64
  · 单色描边 currentColor，stroke-width 2.5（细节 1.8）
  · 无渐变 / 无阴影 / 无多色
  · 主体占框率 78%~94%（几何包围盒 + 光栅实测双重校验）

★ 本文件只负责「生成」；验收在 hub/scripts/check_app_icons.py。
★ 改图标请改这里，然后重跑本脚本 + 校验脚本。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "assets" / "app-icons"
WEB_OUT = ROOT / "web" / "v5-app-icons.js"

# ★ viewBox 口径：
#   "grid" = 统一 "0 0 64 64"（默认，16 个视觉尺度统一）
#   "tight" = 各图标按自身包围盒裁切（内容撑满，但缩放倍率不一会拉歪比例）
VIEWBOX_MODE = "grid"

# 所有图标共用的 <svg> 外壳属性（自包含，前端可直接 innerHTML）
# ★ 主描边宽度按图标单独定（见 WIDTHS），因为同样的 2.5 画在不同大小的图形上
#   视觉粗细不同 —— 小图形要粗一点、大图形要细一点，渲染墨迹才拉平。
SVG_OPEN = (
    '<svg viewBox="0 0 64 64" fill="none" stroke="currentColor" '
    'stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"'
)
# 细部元素（内部结构线）默认宽度，由 DETAIL_W 统一替换
DETAIL = ' stroke-width="1.8"'

# ★ 每个图标的主描边宽度 / 细节线宽度（微调后使 16 个图标渲染墨迹拉平）
WIDTHS: dict[str, tuple[float, float]] = {
    "trading": (2.5, 1.8),
    "meeting": (2.4, 1.7),
    "news": (1.85, 1.4),
    "plant": (2.8, 2.0),
    "fortune": (2.1, 1.6),
    "schedule": (1.85, 1.4),
    "finance": (2.8, 2.0),
    "travel": (2.7, 1.9),
    "health": (2.6, 1.8),
    "lottery": (2.7, 1.9),
    "novel": (2.1, 1.5),
    "novel_publisher": (2.9, 2.0),
    "handwriting": (2.1, 1.5),
    "imagegen": (2.2, 1.6),
    "manju": (2.7, 1.9),
    "docbeautify": (2.1, 1.5),
    "pccleaner": (2.4, 1.7),
}

# 16 个服务的图标内部结构（不含 <svg> 外壳）
# 顺序 = 任务书给定的顺序
ICONS: dict[str, str] = {}

# —— 1. trading 炒股策略：K线图 + 上升折线 ——
# 构图：底部三根高度递增的 K 线实体（烛身），上方一条斜穿全图的上升折线，
#       折线终点带一个小三角箭头 —— 视觉重心偏右上。
ICONS["trading"] = (
    # 坐标轴（细节线）
    '<path d="M6 4v48h52" stroke-width="1.8"/>'
    # 三根 K 线烛身（竖矩形，height 递增）
    '<rect x="15" y="30" width="8" height="13" rx="1.5"/>'
    '<rect x="29" y="22" width="8" height="18" rx="1.5"/>'
    '<rect x="43" y="12" width="8" height="25" rx="1.5"/>'
    # K 线上影线
    '<path d="M19 23v7M33 17v5M47 7v5" stroke-width="1.8"/>'
    # 上升折线 + 箭头
    '<path d="M12 40l11-9 10 5 15-14"/>'
    '<path d="M44 22h6v6" stroke-width="1.8"/>'
)

# —— 2. meeting 会议录音：麦克风 + 声波弧 ——
# 构图：居中偏左的麦克风胶囊体 + 支架底座，右侧两道同心声波弧，
#       形成「左重右轻」的方向性构图。
ICONS["meeting"] = (
    # 麦克风胶囊
    '<rect x="14" y="6" width="20" height="32" rx="10"/>'
    # 拾音格（细节）
    '<path d="M19 12h10M19 18h10M19 24h10M19 30h10" stroke-width="1.8"/>'
    # U 形支架 + 颈杆 + 底座
    '<path d="M6 26v4a18 18 0 0 0 36 0v-4"/>'
    '<path d="M24 48v8"/>'
    '<path d="M14 56h20"/>'
    # 右侧声波弧
    '<path d="M42 22a9 9 0 0 1 0 20" stroke-width="1.8"/>'
    '<path d="M50 16a17 17 0 0 1 0 32" stroke-width="1.8"/>'
)

# —— 3. news 新闻资讯：折叠报纸 + 栏目线 + 头版图 ——
# 构图：一张带折角的报纸矩形占满画布，左侧一条粗竖线分栏，
#       右侧头版图块 + 三条细栏目线。
ICONS["news"] = (
    # 报纸主体（占满画布的主体轮廓）
    '<rect x="4" y="8" width="56" height="48" rx="3"/>'
    # 右上折角
    '<path d="M46 8v8a4 4 0 0 0 4 4h6" stroke-width="1.8"/>'
    # 顶部报头横线
    '<path d="M11 17h26" stroke-width="1.8"/>'
    # 分栏竖线
    '<path d="M40 25v24" stroke-width="1.8"/>'
    # 头版图（山形简笔，不加框）
    '<path d="M13 42l7-14 6 9 5-6 6 11" stroke-width="1.8"/>'
    # 右侧栏目线（一条）
    '<path d="M45 33h9" stroke-width="1.8"/>'
)

# —— 4. plant 植物看台：叶片 + 茎 + 土面弧线 ——
# 构图：中央一条挺直的茎，茎两侧各一片对生叶（几何化弧形），
#       底部一条土面弧线 + 两条短根线，构图偏上。
ICONS["plant"] = (
    # 茎
    '<path d="M32 52V12"/>'
    # 左叶
    '<path d="M32 30c-10 0-17-7-17-15 9-2 17 4 17 15Z"/>'
    # 右叶
    '<path d="M32 39c10 0 17-7 17-15-9-2-17 4-17 15Z"/>'
    # 叶脉
    '<path d="M18 19l12 9M46 28L34 37" stroke-width="1.8"/>'
    # 土面弧线
    '<path d="M5 52h54"/>'
    # 短根
    '<path d="M23 56h18M27 60h10" stroke-width="1.8"/>'
)

# —— 5. fortune 玄学命理：极简太极图 ——
# 构图：一个满幅大圆，外加内部 S 形分界线与两个小圆点（黑白鱼眼），
#       太极轮廓正好撑满 64×64 —— 用最简几何表达玄学。
ICONS["fortune"] = (
    # 外圆（太极本体）
    '<circle cx="32" cy="32" r="28"/>'
    # S 形分界：上半个圆 + 两条半圆弧
    '<path d="M32 4a14 14 0 0 0 0 28 14 14 0 0 1 0 28"/>'
    # 上鱼眼
    '<circle cx="32" cy="18" r="4" fill="currentColor" fill-opacity="0.10"/>'
    # 下鱼眼
    '<circle cx="32" cy="46" r="4"/>'
)

# —— 6. schedule 个人行程日历：日历框 + 格线 + 标记点 ——
# 构图：顶部长方形日历主体，两只挂耳，下方三行格线（其中一格填实心点）。
ICONS["schedule"] = (
    # 挂耳
    '<path d="M18 4v10M46 4v10"/>'
    # 日历主体
    '<rect x="6" y="10" width="52" height="48" rx="4"/>'
    # 顶栏分隔线
    '<path d="M6 24h52" stroke-width="1.8"/>'
    # 格线（一条竖线 + 一条短横线，保持通透）
    '<path d="M32 24v34" stroke-width="1.8"/>'
    '<path d="M6 40h14" stroke-width="1.8"/>'
    # 标记点（实心小方块）
    '<rect x="11" y="28" width="7" height="7" rx="1.5" fill="currentColor" fill-opacity="0.35" stroke="none"/>'
)

# —— 7. finance 家庭理财：硬币叠 + 上升箭头 ——
# 构图：底部两枚叠起的硬币（椭圆 + 弧线），上方一个右上指的粗箭头。
ICONS["finance"] = (
    # 上升箭头（右上）
    '<path d="M8 33l13-13 9 9 16-18"/>'
    '<path d="M38 11h8v8" stroke-width="1.8"/>'
    # 上层硬币（椭圆顶面 + 币身）
    '<ellipse cx="32" cy="43" rx="20" ry="7.5"/>'
    '<path d="M12 43v6c0 4.1 9 7.5 20 7.5s20-3.4 20-7.5v-6" stroke-width="1.8"/>'
    # 下层硬币
    '<path d="M15 55v3c0 3.7 7.6 6.5 17 6.5s17-2.8 17-6.5v-3" stroke-width="1.8"/>'
)

# —— 8. travel 出行游玩：指南针 + 指针 ——
# 构图：满幅罗盘圆 + 外圈刻度（4 个短刻度）+ 双面菱形指针，
#       指针尖指向右上，构图有旋转动势。
ICONS["travel"] = (
    # 罗盘外圆
    '<circle cx="32" cy="32" r="28"/>'
    # 指针（双面菱形，一深一浅）
    '<path d="M42 22L37 37l-15 5 5-15Z"/>'
    '<path d="M42 22L37 37l5-15Z" fill="currentColor" fill-opacity="0.10"/>'
)

# —— 9. health 健康医疗：心形 + 心电线 ——
# 构图：满幅心形轮廓，心形中间横穿一条折线式心电波，
#       折线的尖峰正落在心形几何中心。
ICONS["health"] = (
    # 心形轮廓
    '<path d="M32 56S6 40 6 23a13 13 0 0 1 26-5 13 13 0 0 1 26 5c0 17-26 33-26 33Z"/>'
    # 心电线（尖峰）
    '<path d="M12 30h9l4-9 6 18 5-11 4 6h12"/>'
    # 心形内的十字标记（医疗语义）
    '<path d="M32 18v8M28 22h8" stroke-width="1.8"/>'
)

# —— 10. lottery 彩票预测：号码球 + 幸运星 ——
# 构图：三个号码球沿弧线排列（主球大、次球小），
#       右上角一颗四角幸运星，横向动势。
ICONS["lottery"] = (
    # 主球
    '<circle cx="22" cy="34" r="16"/>'
    # 主球里的号码刻度
    '<path d="M22 22v6M22 40v6M10 34h6M28 34h6" stroke-width="1.8"/>'
    # 次球
    '<circle cx="48" cy="26" r="10"/>'
    # 次球里的刻度
    '<path d="M48 20v3M48 29v3M42 26h3M51 26h3" stroke-width="1.8"/>'
    # 幸运星（右上）
    '<path d="M50 44l2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9-4.3-4.1 5.9-.8Z" stroke-width="1.8"/>'
)

# —— 11. novel 小说书写台：打开的书 + 钢笔 ——
# 构图：底部一本摊开的书（两页 + 书脊），右上一支斜插的钢笔，
#       书页是几何化的直线折面，不是有机曲线。
ICONS["novel"] = (
    # 书脊
    '<path d="M32 16v36"/>'
    # 左页
    '<path d="M32 21C26 16 17 13 6 16v32c11-3 20 0 26 4"/>'
    # 右页
    '<path d="M32 21c6-5 15-8 26-5v32c-11-3-20 0-26 4"/>'
    # 左页文字行（两条）
    '<path d="M12 26h13M12 34h10" stroke-width="1.8"/>'
    # 钢笔（斜插右上）
    '<path d="M38 4l20 20-10 10-20-20Z"/>'
    '<path d="M28 14l20 20" stroke-width="1.8"/>'
)

# —— 12. novel_publisher 小说发布工具：纸飞机 ——
# 构图：一只斜向上飞的纸飞机（尖角指向右上），
#       下方三道速度线表达「发射」，飞行动势强。
ICONS["novel_publisher"] = (
    # 机身
    '<path d="M4 30L58 6 38 58l-9-19Z"/>'
    # 内折线
    '<path d="M29 39L58 6" stroke-width="1.8"/>'
    # 折角
    '<path d="M29 39l-6 10" stroke-width="1.8"/>'
    # 速度线
    '<path d="M8 50h14M4 58h10M40 40l8 8" stroke-width="1.8"/>'
)

# —— 13. handwriting 仿手写稿：钢笔尖 + 墨迹线 ——
# 构图：横贯画面的三道手写波浪墨迹（模拟连笔），
#       下方一支斜置的钢笔尖 —— 墨迹占满画布上部。
ICONS["handwriting"] = (
    # 墨迹线 1
    '<path d="M4 18c6-8 12-8 18 0s12 8 18 0 12-8 18 0"/>'
    # 墨迹线 2
    '<path d="M4 32c6-8 12-8 18 0s12 8 18 0 12-8 18 0"/>'
    # 墨迹线 3
    '<path d="M4 46c6-8 12-8 18 0s12 8 18 0 12-8 18 0"/>'
    # 钢笔尖（右下斜置）
    '<path d="M52 34l8 8-24 18-12 4 4-12Z"/>'
    '<path d="M44 42l-6 16" stroke-width="1.8"/>'
)

# —— 14. imagegen 本地生图：画框 + 画笔 + 色点 ——
# 构图：满幅相框矩形，框内是山与日简笔，框右上角外挂一支斜置画笔，
#       画笔探出画框形成出框动势。
ICONS["imagegen"] = (
    # 相框
    '<rect x="4" y="8" width="48" height="44" rx="4"/>'
    # 画中山形 + 圆日（内框省掉，用山日直接示意画面）
    '<path d="M12 42l9-13 7 9 6-7 10 11" stroke-width="1.8"/>'
    '<circle cx="40" cy="20" r="4" stroke-width="1.8"/>'
    # 画笔（右上出框）
    '<path d="M40 46l14-14 6 6-14 14-8 2Z"/>'
    '<path d="M54 32l6 6" stroke-width="1.8"/>'
)

# —— 15. manju 本地漫剧：漫画分格 + 人物头像 ——
# 构图：三格分镜版面（大格 + 两个小格），大格里一个圆形人物头像 + 肩线，
#       版面线全用矩形切分，机械感强。
ICONS["manju"] = (
    # 胶片格主体（一条横带，齿孔表达「分镜」）
    '<rect x="4" y="16" width="56" height="32" rx="3"/>'
    # 齿孔短线（上下各 3 个）
    '<path d="M12 10v6M32 10v6M52 10v6" stroke-width="1.8"/>'
    '<path d="M12 48v6M32 48v6M52 48v6" stroke-width="1.8"/>'
    # 中间格里的简笔人像（头 + 肩）
    '<circle cx="32" cy="29" r="6"/>'
    '<path d="M25 40c0-4 3-7 7-7s7 3 7 7" stroke-width="1.8"/>'
)

# —— 16. docbeautify 文档美化：文档 + 星光 + 折角 ——
# 构图：一张带折角的文档页占满画布，页面上三条文本行，
#       右上角一枚四角闪光星 —— 星是「美化」的语义核心。
ICONS["docbeautify"] = (
    # 文档页
    '<path d="M10 4h26l18 18v34a4 4 0 0 1-4 4H10a4 4 0 0 1-4-4V8a4 4 0 0 1 4-4Z"/>'
    # 折角
    '<path d="M36 4v14a4 4 0 0 0 4 4h14" stroke-width="1.8"/>'
    # 文本行
    '<path d="M14 30h20M14 38h26M14 46h16" stroke-width="1.8"/>'
    # 闪光星（右上出框）
    '<path d="M52 18l2.4 6.2 6.6.6-5 4.4 1.5 6.5-5.5-3.4-5.5 3.4 1.5-6.5-5-4.4 6.6-.6Z" stroke-width="1.8"/>'
)

ICONS["pccleaner"] = (
    # 硬盘（被清理的对象）
    '<rect x="6" y="39" width="52" height="18" rx="3"/>'
    # 指示灯 + 标签
    '<circle cx="46" cy="48" r="2.4" fill="currentColor" stroke="none"/>'
    '<path d="M13 48h15" stroke-width="1.7"/>'
    # 扫把杆
    '<path d="M26 36L45 11"/>'
    # 扫把头
    '<path d="M18 36l6 6-5 6-6-6Z" stroke-width="1.7"/>'
    # 闪光（扫干净了）
    '<path d="M52 22l2 5.4 5.4 2-5.4 2L52 36.8l-2-5.4-5.4-2 5.4-2Z" '
    'stroke-width="1.7" fill="currentColor" fill-opacity="0.14"/>'
)

# 顺序固定
ORDER = [
    "trading", "meeting", "news", "plant",
    "fortune", "schedule", "finance", "travel",
    "health", "lottery", "novel", "novel_publisher",
    "handwriting", "imagegen", "manju", "docbeautify",
    "pccleaner",
]


def build_svg(icon_id: str) -> str:
    """组装完整自包含 SVG 字符串。

    VIEWBOX_MODE 决定 viewBox 口径：
      "grid"（默认）→ 统一 "0 0 64 64"，靠设计本身占满框（16 个视觉尺度一致）
      "tight"        → 按各图标自身包围盒裁切（内容缩放撑满，但 16 个缩放倍率不同，
                        彼此视觉比例会被拉歪）

    WIDTHS 给每个图标单独定主/细节描边宽度，让渲染墨迹面积拉平。
    """
    main_w, detail_w = WIDTHS.get(icon_id, (2.5, 1.8))
    body = ICONS[icon_id]
    # 源码里细节线统一写死 stroke-width="1.8"，生成时替换成该图标的细节宽度
    body = body.replace('stroke-width="1.8"', f'stroke-width="{detail_w:g}"')
    open_tag = SVG_OPEN.format(w=f"{main_w:g}")
    if VIEWBOX_MODE == "tight":
        vb = tight_viewbox(icon_id)
        if vb:
            open_tag = open_tag.replace('viewBox="0 0 64 64"', f'viewBox="{vb}"')
    return f"{open_tag}>{body}</svg>"


def tight_viewbox(icon_id: str) -> str | None:
    """算某图标的紧包围盒 viewBox（复用验收脚本里的几何引擎，避免两套算法）。"""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from check_app_icons import (  # type: ignore
            CANVAS, element_points,
        )
        import xml.etree.ElementTree as ET
    except Exception:  # noqa: BLE001
        return None

    frag = ET.fromstring(f'<g fill="none" stroke="currentColor" stroke-width="2.5">'
                         f'{ICONS[icon_id]}</g>')
    xs, ys = [], []
    for el in list(frag):
        pts, swv = element_points(el, 2.5)
        half = swv / 2.0
        for (x, y) in pts:
            xs.append(x - half)
            ys.append(y - half)
        for (x, y) in pts:
            xs.append(x + half)
            ys.append(y + half)
    if not xs:
        return None
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    return f"{x0:.2f} {y0:.2f} {x1 - x0:.2f} {y1 - y0:.2f}"


def build_preview() -> str:
    """4×4 对照总览图：标题 + 图标 + 下方 id 文本。

    用 currentColor，方便在明/暗两种主题下直接打开看。
    """
    cell = 150
    pad = 30
    size = 4 * cell + pad * 2
    title_h = 78
    top = title_h + 24
    rows = []
    for i, icon_id in enumerate(ORDER):
        r, c = divmod(i, 4)
        x = pad + c * cell + cell / 2
        y = top + r * cell
        main_w, detail_w = WIDTHS.get(icon_id, (2.5, 1.8))
        inner = ICONS[icon_id].replace('stroke-width="1.8"',
                                       f'stroke-width="{detail_w:g}"')
        vb = "0 0 64 64"
        if VIEWBOX_MODE == "tight":
            t = tight_viewbox(icon_id)
            if t:
                vb = t
        rows.append(
            f'<g transform="translate({x - 32:.1f},{y:.1f})">'
            f'<svg width="104" height="104" viewBox="{vb}" fill="none" '
            f'stroke="currentColor" stroke-width="{main_w:g}" '
            f'stroke-linecap="round" stroke-linejoin="round">{inner}</svg></g>'
        )
        rows.append(
            f'<text x="{x:.1f}" y="{y + 128:.1f}" text-anchor="middle" '
            f'font-family="ui-monospace, SFMono-Regular, Menlo, monospace" '
            f'font-size="16" fill="currentColor">{icon_id}</text>'
        )
    body = "\n    ".join(rows)
    title = (
        f'<text x="{size / 2:.1f}" y="44" text-anchor="middle" '
        f'font-family="ui-monospace, SFMono-Regular, Menlo, monospace" '
        f'font-size="26" font-weight="600" fill="currentColor">'
        f'AI 工作台 · 16 个服务简笔图标</text>'
        f'<text x="{size / 2:.1f}" y="66" text-anchor="middle" '
        f'font-family="ui-monospace, SFMono-Regular, Menlo, monospace" '
        f'font-size="14" fill="currentColor" fill-opacity="0.6">'
        f'uniform 64×64 grid · single-color stroke · no gradient / shadow</text>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        f'width="{size}" height="{size}" fill="none" stroke="currentColor" '
        f'stroke-linecap="round" stroke-linejoin="round">\n'
        f'  <style>text {{ stroke: none; fill: currentColor; }}</style>\n'
        f'  <rect x="0" y="0" width="{size}" height="{size}" fill="none"/>\n'
        f"    {title}\n"
        f"    {body}\n"
        f"</svg>\n"
    )


def main() -> None:
    global VIEWBOX_MODE
    if len(sys.argv) > 1 and sys.argv[1] in ("--tight", "--grid"):
        VIEWBOX_MODE = "tight" if sys.argv[1] == "--tight" else "grid"
    print(f"viewBox 口径: {VIEWBOX_MODE}"
          f"{'（统一 64×64 网格）' if VIEWBOX_MODE == 'grid' else '（按各图标包围盒裁切）'}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for icon_id in ORDER:
        p = OUT_DIR / f"{icon_id}.svg"
        p.write_text(build_svg(icon_id) + "\n", encoding="utf-8")
        print(f"  wrote {p.relative_to(ROOT)}")

    preview = OUT_DIR / "_preview.svg"
    preview.write_text(build_preview(), encoding="utf-8")
    print(f"  wrote {preview.relative_to(ROOT)}")

    # 生成 JS 模块
    entries = []
    for icon_id in ORDER:
        entries.append(
            f"  {icon_id}: '{build_svg(icon_id)}',"
        )
    js = (
        "/* ================================================================\n"
        "   AI 工作台 · 16 个服务的简笔 SVG 图标（统一风格）\n"
        "   ---------------------------------------------------------------\n"
        "   ★ 单色描边 currentColor → 自动适配明暗主题\n"
        "   ★ viewBox 统一 0 0 64 64，主体占框 78%~92%（几何 + 光栅双重校验）\n"
        "   ★ 无渐变 / 无阴影 / 无多色填充\n"
        "   ★ 描边按图标大小分别定：主轮廓 2.1~2.9，细节线细于主轮廓\n"
        "     （小图形主描边更粗，大图形更细 —— 这样 16 个渲染出来的\n"
        "       墨迹面积才能拉平，见 WIDTHS 表）\n"
        "   ★ 跨图标墨迹一致性比值 max/min < 1.30\n"
        "   ---------------------------------------------------------------\n"
        "   真源：hub/scripts/gen_app_icons.py（改图标请改那里再重跑）\n"
        "   验收：hub/scripts/check_app_icons.py\n"
        "   ================================================================ */\n"
        "\n"
        "window.APP_ICONS = {\n"
        + "\n".join(entries)
        + "\n};\n"
        "\n"
        "/* 取图标 SVG；size 为像素边长（默认 64） */\n"
        "window.appIconSvg = function (id, size) {\n"
        "  const s = window.APP_ICONS[id];\n"
        "  if (!s) return '';\n"
        "  return s.replace('<svg ', `<svg width=\"${size || 64}\" height=\"${size || 64}\" `);\n"
        "};\n"
    )
    WEB_OUT.write_text(js, encoding="utf-8")
    print(f"  wrote {WEB_OUT.relative_to(ROOT)}")
    print(f"\nOK: {len(ORDER)} icons + preview + js module")


if __name__ == "__main__":
    main()
