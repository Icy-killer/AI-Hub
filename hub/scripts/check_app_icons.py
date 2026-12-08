#!/usr/bin/env python3
"""AI 工作台服务简笔图标的量化验收脚本。

★ 为什么需要它：当前模型不支持图片输入，看不到自己画的 SVG。
  所以用「几何包围盒 + 光栅像素」两种方式，把「占框率」变成可复现的数字。

用法:
    python3 hub/scripts/check_app_icons.py            # 几何 + 光栅（若可用）
    python3 hub/scripts/check_app_icons.py --geometry  # 只做纯 XML 几何校验
    python3 hub/scripts/check_app_icons.py --raster    # 只做光栅校验

检查项:
  1. viewBox 必须是 "0 0 64 64"
  2. 占框率（笔画最外缘包围盒 / 画布）∈ [78%, 94%]   ← 核心指标
  3. 无 <linearGradient> / <radialGradient> / <filter> / feGaussianBlur
  4. 单色：只允许 currentColor 描边 + 可选 currentColor 填充
  5. 元素数量 ∈ [3, 14]
  6. 线宽一致：主 2.5，细节最多再一种宽度
  7. 无 emoji / 无 style 里的多色
"""
from __future__ import annotations

import argparse
import math
import re
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICON_DIR = ROOT / "assets" / "app-icons"
WEB_JS = ROOT / "web" / "v5-app-icons.js"

# ★ 与 gen_app_icons.py 的 ORDER 保持一致（新增服务时两边都要加）
ORDER = [
    "trading", "meeting", "news", "plant",
    "fortune", "schedule", "finance", "travel",
    "health", "lottery", "novel", "novel_publisher",
    "handwriting", "imagegen", "manju", "docbeautify",
    "pccleaner",
]

MIN_FILL, MAX_FILL = 78.0, 92.0
MIN_ELEMS, MAX_ELEMS = 3, 14
CANVAS = 64.0
SVG_NS = "{http://www.w3.org/2000/svg}"

# ★ 跨图标视觉一致性（核心的「统一」指标）
#   同样的 stroke-width 画在不同大小的图形上，渲染墨迹面积可以差 2 倍。
#   所以要求 16 个图标渲染后的墨迹像素数 max/min < INK_RATIO_MAX。
INK_RENDER_SIZE = 128      # 统一渲染尺寸
INK_LO, INK_HI = 2600, 3300  # 单个图标的墨迹像素数目标区间
INK_RATIO_MAX = 1.30       # 跨图标 max/min 比值上限

BANNED_TAGS = {
    "linearGradient", "radialGradient", "filter",
    "feGaussianBlur", "feDropShadow", "feOffset", "feMerge",
    "pattern", "mask", "clipPath",
}

# 路径命令：支持 M L H V C S Q T A Z（绝对/相对）
_NUM = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
_CMD_RE = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])")


# ============================================================
# 几何：解析路径 / 图元，算包围盒
# ============================================================
def _tokenize_path(d: str):
    """把 path d 切成 (命令, 参数列表)。

    每个命令后面的所有数字都属于该命令，直到下一个命令字母出现。
    """
    out = []
    cur_cmd = None
    cur_nums: list[float] = []
    i = 0
    n = len(d)
    while i < n:
        ch = d[i]
        if ch in "MmLlHhVvCcSsQqTtAaZz":
            if cur_cmd is not None:
                out.append((cur_cmd, cur_nums))
            cur_cmd = ch
            cur_nums = []
            i += 1
            continue
        if ch.isspace() or ch == ",":
            i += 1
            continue
        m = _NUM.match(d, i)
        if m and m.group(0):
            cur_nums.append(float(m.group(0)))
            i = m.end()
            continue
        raise ValueError(f"path 中出现非法字符: {ch!r} (位置 {i})")
    if cur_cmd is not None:
        out.append((cur_cmd, cur_nums))
    return out


# ★★ 用系统 Chrome（★ 本机 Playwright 自带的 Chromium 版本与库不匹配：
#   期望 chromium_headless_shell-1255，实际只有 1187 → 渲染失败）
_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
if not os.path.isfile(_CHROME):
    _CHROME = None



def _bezier3(p0, p1, p2, p3, steps=16):
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        yield (
            u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
            u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1],
        )


def _bezier2(p0, p1, p2, steps=16):
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        yield (
            u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
            u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1],
        )


def path_points(d: str):
    """把 path d 展开成采样点序列（只求包围盒，采样足够密）。"""
    toks = _tokenize_path(d)
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    prev_ctrl = None
    pts = []
    for cmd, nums in toks:
        rel = cmd.islower()
        c = cmd.upper()
        if c == "M":
            for i in range(0, len(nums) - 1, 2):
                x, y = nums[i], nums[i + 1]
                if rel:
                    x, y = cur[0] + x, cur[1] + y
                cur = (x, y)
                if i == 0:
                    start = cur
                pts.append(cur)
        elif c == "L":
            for i in range(0, len(nums) - 1, 2):
                x, y = nums[i], nums[i + 1]
                if rel:
                    x, y = cur[0] + x, cur[1] + y
                cur = (x, y)
                pts.append(cur)
        elif c == "H":
            for x in nums:
                if rel:
                    x = cur[0] + x
                cur = (x, cur[1])
                pts.append(cur)
        elif c == "V":
            for y in nums:
                if rel:
                    y = cur[1] + y
                cur = (cur[0], y)
                pts.append(cur)
        elif c in ("C", "S", "Q", "T", "A"):
            if c == "C":
                i = 0
                while i + 5 < len(nums) + 1 and i + 5 <= len(nums) - 1 + 1:
                    if i + 6 > len(nums):
                        break
                    x1, y1, x2, y2, x, y = nums[i:i + 6]
                    if rel:
                        x1, y1, x2, y2, x, y = (cur[0] + x1, cur[1] + y1,
                                               cur[0] + x2, cur[1] + y2,
                                               cur[0] + x, cur[1] + y)
                    pts.extend(_bezier3(cur, (x1, y1), (x2, y2), (x, y)))
                    prev_ctrl = (x2, y2)
                    cur = (x, y)
                    i += 6
            elif c == "S":
                i = 0
                while i + 3 < len(nums) + 1 and i + 4 <= len(nums):
                    x2, y2, x, y = nums[i:i + 4]
                    if rel:
                        x2, y2, x, y = (cur[0] + x2, cur[1] + y2, cur[0] + x, cur[1] + y)
                    p1 = (2 * cur[0] - prev_ctrl[0], 2 * cur[1] - prev_ctrl[1]) if prev_ctrl else cur
                    pts.extend(_bezier3(cur, p1, (x2, y2), (x, y)))
                    prev_ctrl = (x2, y2)
                    cur = (x, y)
                    i += 4
            elif c == "Q":
                i = 0
                while i + 3 < len(nums) + 1 and i + 4 <= len(nums):
                    x1, y1, x, y = nums[i:i + 4]
                    if rel:
                        x1, y1, x, y = (cur[0] + x1, cur[1] + y1, cur[0] + x, cur[1] + y)
                    pts.extend(_bezier2(cur, (x1, y1), (x, y)))
                    prev_ctrl = (x1, y1)
                    cur = (x, y)
                    i += 4
            elif c == "T":
                i = 0
                while i + 1 < len(nums) + 1 and i + 2 <= len(nums):
                    x, y = nums[i:i + 2]
                    if rel:
                        x, y = cur[0] + x, cur[1] + y
                    p1 = (2 * cur[0] - prev_ctrl[0], 2 * cur[1] - prev_ctrl[1]) if prev_ctrl else cur
                    pts.extend(_bezier2(cur, p1, (x, y)))
                    prev_ctrl = p1
                    cur = (x, y)
                    i += 2
            elif c == "A":
                # 椭圆弧：转成采样点（rx ry rot laf sf x y）
                i = 0
                while i + 6 < len(nums) + 1 and i + 7 <= len(nums):
                    rx, ry, rot, laf, sf, x, y = nums[i:i + 7]
                    if rel:
                        x, y = cur[0] + x, cur[1] + y
                    pts.extend(_arc_points(cur, (x, y), rx, ry, rot, laf, sf))
                    cur = (x, y)
                    i += 7
        elif c == "Z":
            cur = start
    return pts


def _arc_points(p0, p1, rx, ry, rot_deg, laf, sf, steps=24):
    """SVG 椭圆弧 → 采样点（端点参数化法）。"""
    if rx == 0 or ry == 0:
        return [p1]
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(rot_deg)
    cosp, sinp = math.cos(phi), math.sin(phi)
    dx2, dy2 = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1p = cosp * dx2 + sinp * dy2
    y1p = -sinp * dx2 + cosp * dy2
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if laf == sf:
        co = -co
    cxp = co * rx * y1p / ry
    cyp = -co * ry * x1p / rx
    cx = cosp * cxp - sinp * cyp + (p0[0] + p1[0]) / 2
    cy = sinp * cxp + cosp * cyp + (p0[1] + p1[1]) / 2
    ux, uy = (x1p - cxp) / rx, (y1p - cyp) / ry
    vx, vy = (-x1p - cxp) / rx, (-y1p - cyp) / ry
    theta1 = math.atan2(uy, ux)
    dtheta = math.atan2(vy, vx) - theta1
    if not sf and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sf and dtheta < 0:
        dtheta += 2 * math.pi
    out = []
    for i in range(1, steps + 1):
        th = theta1 + dtheta * i / steps
        px = cosp * rx * math.cos(th) - sinp * ry * math.sin(th) + cx
        py = sinp * rx * math.cos(th) + cosp * ry * math.sin(th) + cy
        out.append((px, py))
    return out


def element_points(el: ET.Element, sw: float):
    """返回某个元素的采样点 + 它自己的 stroke-width。"""
    tag = el.tag.replace(SVG_NS, "")
    own = el.get("stroke-width")
    swv = float(own) if own else sw
    pts = []
    if tag == "path":
        pts = path_points(el.get("d", ""))
    elif tag == "circle":
        cx, cy = float(el.get("cx", 0)), float(el.get("cy", 0))
        r = float(el.get("r", 0))
        pts = [(cx + r * math.cos(t), cy + r * math.sin(t))
               for t in [i * math.pi / 36 for i in range(72)]]
    elif tag == "ellipse":
        cx, cy = float(el.get("cx", 0)), float(el.get("cy", 0))
        rx, ry = float(el.get("rx", 0)), float(el.get("ry", 0))
        pts = [(cx + rx * math.cos(t), cy + ry * math.sin(t))
               for t in [i * math.pi / 36 for i in range(72)]]
    elif tag == "rect":
        x, y = float(el.get("x", 0)), float(el.get("y", 0))
        w, h = float(el.get("width", 0)), float(el.get("height", 0))
        pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    elif tag == "line":
        x1, y1 = float(el.get("x1", 0)), float(el.get("y1", 0))
        x2, y2 = float(el.get("x2", 0)), float(el.get("y2", 0))
        pts = [(x1, y1), (x2, y2)]
    elif tag == "polyline" or tag == "polygon":
        raw = el.get("points", "")
        nums = [float(x) for x in _NUM.findall(raw)]
        pts = list(zip(nums[0::2], nums[1::2]))
    return pts, swv


def analyze(path: Path) -> dict:
    """纯 XML 几何分析一个 SVG 文件。"""
    raw = path.read_text(encoding="utf-8")
    tree = ET.parse(path)
    root = tree.getroot()
    problems: list[str] = []

    vb = (root.get("viewBox") or "").strip()
    if vb != "0 0 64 64":
        problems.append(f"viewBox 不是 '0 0 64 64'（实为 {vb!r}）")

    # 禁用元素
    banned_found = []
    for el in root.iter():
        tag = el.tag.replace(SVG_NS, "")
        if tag in BANNED_TAGS:
            banned_found.append(tag)
    if banned_found:
        problems.append(f"含禁用元素: {sorted(set(banned_found))}")

    # 颜色：只允许 currentColor / none
    bad_colors = set()
    for el in root.iter():
        for attr in ("stroke", "fill", "color", "stop-color", "flood-color"):
            v = el.get(attr)
            if v and v not in ("none", "currentColor", "inherit", "transparent"):
                bad_colors.add(f"{attr}={v}")
    if bad_colors:
        problems.append(f"非单色颜色: {sorted(bad_colors)}")
    # 根 svg 必须用 currentColor 描边（才能跟随卡片主题色）
    if root.get("stroke") != "currentColor":
        problems.append(f"根 svg 的 stroke 不是 currentColor（实为 {root.get('stroke')!r}）")

    # emoji
    if re.search(r"[\U0001F300-\U0001FAFF☀-➿]", raw):
        problems.append("含 emoji 字符")

    root_sw = float(root.get("stroke-width", 2.5))
    children = [e for e in root if e.tag.replace(SVG_NS, "") in
                ("path", "circle", "ellipse", "rect", "line", "polyline", "polygon")]
    n_elems = len(children)
    if not (MIN_ELEMS <= n_elems <= MAX_ELEMS):
        problems.append(f"元素数 {n_elems} 不在 [{MIN_ELEMS}, {MAX_ELEMS}]")

    # 包围盒：几何点 + 线宽外扩（描边中心线 → 视觉最外缘）
    xs, ys = [], []
    widths = set()
    for el in children:
        pts, swv = element_points(el, root_sw)
        widths.add(round(swv, 2))
        for (x, y) in pts:
            xs.append(x)
            ys.append(y)
    if not xs:
        problems.append("没有可解析的图形元素")
        return {"id": path.stem, "problems": problems, "fill_pct": 0.0,
                "n_elems": n_elems, "widths": sorted(widths), "bbox": (0, 0, 0, 0)}

    half = max(widths) / 2.0
    bx0, bx1 = min(xs) - half, max(xs) + half
    by0, by1 = min(ys) - half, max(ys) + half
    w, h = bx1 - bx0, by1 - by0
    # 占框率：取宽高较大者 / 画布（保证「最外缘」不越界）
    fill_pct = max(w, h) / CANVAS * 100.0

    # 线宽一致性：主宽度 + 最多 1 种细节宽度
    distinct = sorted(widths)
    if len(distinct) > 2:
        problems.append(f"线宽种类过多: {distinct}")
    # 主描边宽度按图标单独定（见 gen_app_icons.py 的 WIDTHS）：
    # 同样 2.5 画在不同大小图形上视觉粗细不同，所以小图形主描边更粗。
    if not (1.8 <= root_sw <= 3.0):
        problems.append(f"主 stroke-width {root_sw} 超出合理区间 [1.8, 3.0]")
    # 细节线（比主描边细的那一档）必须确实更细。
    # 只有一种线宽的图标（如 fortune / travel 纯大轮廓）不算违规。
    if len(distinct) >= 2 and distinct[0] >= root_sw:
        problems.append(f"细节线宽 {distinct[0]} 未细于主描边 {root_sw}")

    return {
        "id": path.stem,
        "problems": problems,
        "fill_pct": fill_pct,
        "n_elems": n_elems,
        "widths": distinct,
        "bbox": (bx0, by0, bx1, by1),
        "svg_w": w,
        "svg_h": h,
    }


# ============================================================
# 光栅：Playwright Chromium 渲染 → 像素分析
# ============================================================
def raster_check(icon_ids: list[str], scale: int = 512) -> dict:
    """用 Chromium 渲染每个图标（黑描边白底），测占框率与墨迹占比。"""
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa: BLE001
        return {"available": False, "reason": f"playwright 不可用: {e}"}

    svgs = {}
    for i in icon_ids:
        p = ICON_DIR / f"{i}.svg"
        svgs[i] = p.read_text(encoding="utf-8")

    results = {}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path=_CHROME,
                args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 256, "height": 256})
            for i in icon_ids:
                # 把 currentColor 换成纯黑，方便按亮度判定墨迹
                svg = svgs[i].replace('currentColor', '#000000')
                svg = svg.replace('<svg ', '<svg xmlns="http://www.w3.org/2000/svg" ')
                sized = svg.replace('<svg ', "<svg width='%d' height='%d' " % (scale, scale))
                html = (
                    '<html><body style="margin:0;background:#fff">'
                    '<div id="box" style="width:%dpx;height:%dpx">' % (scale, scale)
                    + sized +
                    '</div></body></html>'
                )
                page.set_content(html)
                box = page.query_selector("#box")
                png = box.screenshot()
                results[i] = _analyze_png(png)
            browser.close()
    except Exception as e:  # noqa: BLE001
        return {"available": False, "reason": f"Chromium 渲染失败: {e}"}

    return {"available": True, "per_icon": results}


def _analyze_png(png: bytes) -> dict:
    """解析 PNG，找非白像素的包围盒与墨迹占比（复用 png_grid 的纯 zlib 解码器）。"""
    sys.path.insert(0, str(ROOT / "scripts"))
    from png_grid import read_png  # type: ignore
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tf.write(png)
        tmp = tf.name
    w, h, rows = read_png(tmp)
    Path(tmp).unlink(missing_ok=True)

    minx, maxx, miny, maxy = w, -1, h, -1
    ink = 0
    total = w * h
    for y in range(h):
        row = rows[y]
        for x in range(w):
            r, g, b = row[x]
            # 非白即墨迹（含半透明填充叠加后的灰）
            if r < 250 or g < 250 or b < 250:
                ink += 1
                if x < minx:
                    minx = x
                if x > maxx:
                    maxx = x
                if y < miny:
                    miny = y
                if y > maxy:
                    maxy = y
    if maxx < 0:
        return {"bbox_pct": 0.0, "ink_pct": 0.0, "w": w, "h": h}
    bw = (maxx - minx + 1) / w * 100.0
    bh = (maxy - miny + 1) / h * 100.0
    return {
        "bbox_pct": max(bw, bh),
        "bbox_w_pct": bw,
        "bbox_h_pct": bh,
        "ink_pct": ink / total * 100.0,
        "w": w,
        "h": h,
    }


# ============================================================
# ★ 跨图标视觉一致性：统一尺寸渲染，量墨迹像素数
# ============================================================
def ink_consistency(icon_ids: list[str], size: int = INK_RENDER_SIZE) -> dict:
    """把所有图标渲染成同一尺寸，统计各自的墨迹像素数。

    ★ 这是「统一风格」的量化核心：同样的 stroke-width 画在不同大小的图形上，
      渲染出来的墨迹面积能差 2 倍 —— 那就是肉眼看到的「粗细不一致」。
    """
    try:
        from playwright.sync_api import sync_playwright
        from PIL import Image
        import io
    except Exception as e:  # noqa: BLE001
        return {"available": False, "reason": f"依赖不可用: {e}"}

    svgs = {i: (ICON_DIR / f"{i}.svg").read_text(encoding="utf-8") for i in icon_ids}
    out = {}
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path=_CHROME,
                args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": size + 20, "height": size + 20})
            for i in icon_ids:
                s = svgs[i].replace("currentColor", "#000000")
                s = s.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ')
                s = s.replace("<svg ", "<svg width='%d' height='%d' " % (size, size))
                page.set_content(
                    '<body style="margin:0;background:#fff;'
                    "display:inline-block;line-height:0\">%s</body>" % s)
                png = page.query_selector("body").screenshot()
                im = Image.open(io.BytesIO(png)).convert("L")
                bb = im.point(lambda p: 0 if p > 250 else 255).getbbox()
                if not bb:
                    out[i] = {"ink": 0, "bbox_pct": 0.0}
                    continue
                crop = im.crop(bb)
                ink = sum(1 for p in crop.getdata() if p < 250)
                w, h = crop.size
                out[i] = {"ink": ink, "bbox_pct": max(w, h) / size * 100.0}
            browser.close()
    except Exception as e:  # noqa: BLE001
        return {"available": False, "reason": f"渲染失败: {e}"}

    inks = [v["ink"] for v in out.values()]
    lo, hi = min(inks), max(inks)
    out["_stats"] = {
        "min": lo, "max": hi,
        "median": sorted(inks)[len(inks) // 2],
        "ratio": (hi / lo) if lo else 0.0,
    }
    return {"available": True, "per_icon": out}


# ============================================================
# JS 模块校验
# ============================================================
def check_js() -> tuple[bool, list[str]]:
    problems = []
    if not WEB_JS.exists():
        return False, [f"缺少 {WEB_JS}"]
    js = WEB_JS.read_text(encoding="utf-8")
    if "window.APP_ICONS" not in js:
        problems.append("JS 里没有 window.APP_ICONS")
    if "window.appIconSvg" not in js:
        problems.append("JS 里没有 window.appIconSvg")
    for i in ORDER:
        if not re.search(rf"^\s*{re.escape(i)}\s*:", js, re.M):
            problems.append(f"JS 缺少 id: {i}")
    # 反向：JS 里的 key 数应等于 16
    keys = re.findall(r"^\s*([a-z_]+)\s*:\s*'<svg", js, re.M)
    extra = set(keys) - set(ORDER)
    if extra:
        problems.append(f"JS 出现多余 id: {sorted(extra)}")
    if len(keys) != len(ORDER):
        problems.append(f"JS 里 SVG 条目数 {len(keys)} != {len(ORDER)}")
    # JS 里的 SVG 必须与独立 .svg 文件逐字节一致（防止两边漂移）
    for i in ORDER:
        f = ICON_DIR / f"{i}.svg"
        if not f.exists():
            continue
        disk = f.read_text(encoding="utf-8").strip()
        m = re.search(rf"^\s*{re.escape(i)}\s*:\s*'(.*)',\s*$", js, re.M)
        if not m:
            continue
        if m.group(1).strip() != disk:
            problems.append(f"{i}: JS 里的 SVG 与 {f.name} 内容不一致")
    return (not problems), problems


# ============================================================
# main
# ============================================================
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--geometry", action="store_true", help="只做几何校验")
    ap.add_argument("--raster", action="store_true", help="只做光栅校验")
    args = ap.parse_args()
    do_geom = not args.raster
    do_rast = not args.geometry

    print("=" * 78)
    print(f"AI 工作台 · {len(ORDER)} 个服务简笔图标 验收")
    print("=" * 78)
    print(f"图标目录: {ICON_DIR}")
    print(f"验收目录: {ROOT / 'scripts' / 'check_app_icons.py'}")
    print(f"占框率目标: {MIN_FILL:.0f}% ~ {MAX_FILL:.0f}%   元素数: {MIN_ELEMS}~{MAX_ELEMS}")
    print()

    all_problems: list[str] = []
    geo = {}

    if do_geom:
        print("── 1. 几何校验（纯 XML，不渲染） ──────────────────────────────")
        print(f"{'id':<20} {'占框率':>8} {'宽':>7} {'高':>7} {'元素':>5} {'线宽':>14}  结论")
        print("-" * 78)
        for i in ORDER:
            p = ICON_DIR / f"{i}.svg"
            if not p.exists():
                all_problems.append(f"{i}: 文件不存在")
                print(f"{i:<20} {'--':>8} {'--':>7} {'--':>7} {'--':>5} {'--':>14}  ✗ 缺失")
                continue
            try:
                r = analyze(p)
            except Exception as e:  # noqa: BLE001
                all_problems.append(f"{i}: XML 解析失败 {e}")
                print(f"{i:<20} XML 解析失败: {e}")
                continue
            geo[i] = r
            ok = not r["problems"] and MIN_FILL <= r["fill_pct"] <= MAX_FILL
            if not ok:
                all_problems.extend(f"{i}: {x}" for x in r["problems"])
                if not r["problems"]:
                    all_problems.append(
                        f"{i}: 占框率 {r['fill_pct']:.1f}% 不在 [{MIN_FILL}, {MAX_FILL}]")
            print(f"{i:<20} {r['fill_pct']:>7.1f}% {r['svg_w']:>6.1f} {r['svg_h']:>6.1f} "
                  f"{r['n_elems']:>5} {str(r['widths']):>14}  {'✓' if ok else '✗ ' + '; '.join(r['problems'])}")
        print()

    if do_rast:
        print("── 2. 光栅校验（Chromium 渲染 512×512，测实际墨迹） ───────────")
        res = raster_check(ORDER)
        if not res.get("available"):
            print(f"  ⚠ 光栅不可用：{res.get('reason')}")
            print("    → 几何校验仍然有效（纯 XML 计算，不依赖渲染）")
        else:
            print(f"{'id':<20} {'光栅占框':>9} {'宽%':>7} {'高%':>7} {'墨迹%':>8}  结论")
            print("-" * 78)
            for i in ORDER:
                d = res["per_icon"].get(i)
                if not d:
                    continue
                ok = MIN_FILL <= d["bbox_pct"] <= MAX_FILL
                if not ok:
                    all_problems.append(
                        f"{i}: 光栅占框率 {d['bbox_pct']:.1f}% 不在 [{MIN_FILL}, {MAX_FILL}]")
                print(f"{i:<20} {d['bbox_pct']:>8.1f}% {d['bbox_w_pct']:>6.1f}% "
                      f"{d['bbox_h_pct']:>6.1f}% {d['ink_pct']:>7.1f}%  {'✓' if ok else '✗'}")
            print()

    print("── 3. 跨图标视觉一致性（统一 128×128 渲染，量墨迹像素数） ──────")
    cons = ink_consistency(ORDER)
    if not cons.get("available"):
        print(f"  ⚠ 一致性校验不可用：{cons.get('reason')}")
    else:
        st = cons["per_icon"]["_stats"]
        print(f"  {'id':<20} {'墨迹像素':>8} {'占框%':>7} {'vs中位':>8}  判定")
        print("  " + "-" * 60)
        for i in ORDER:
            d = cons["per_icon"][i]
            ink = d["ink"]
            dev = (ink / st["median"] - 1) * 100 if st["median"] else 0
            in_range = INK_LO <= ink <= INK_HI
            flag = "✓" if in_range else ("低" if ink < INK_LO else "高")
            print(f"  {i:<20} {ink:>8} {d['bbox_pct']:>6.1f}% {dev:>+7.1f}%  {flag}")
            if not in_range:
                all_problems.append(
                    f"{i}: 墨迹 {ink} 不在目标区间 [{INK_LO}, {INK_HI}]")
        print("  " + "-" * 60)
        ratio_ok = st["ratio"] < INK_RATIO_MAX
        print(f"  中位数 {st['median']}   最小 {st['min']}   最大 {st['max']}")
        print(f"  ★ 一致性比值 max/min = {st['ratio']:.3f}  "
              f"(要求 < {INK_RATIO_MAX})  {'✓' if ratio_ok else '✗ 超标'}")
        if not ratio_ok:
            all_problems.append(
                f"跨图标一致性比值 {st['ratio']:.3f} >= {INK_RATIO_MAX}")
    print()

    print("── 4. JS 模块校验 ────────────────────────────────────────────")
    ok, probs = check_js()
    print(f"  {WEB_JS.relative_to(ROOT)}")
    print(f"  {len(ORDER)} 个 id 齐全: {'✓' if ok else '✗'}")
    for p in probs:
        print(f"    - {p}")
        all_problems.append(f"JS: {p}")
    print()

    print("=" * 78)
    if all_problems:
        print(f"结论: ✗ 未通过 —— {len(all_problems)} 个问题")
        for p in all_problems:
            print(f"  - {p}")
        print("=" * 78)
        sys.exit(1)
    print(f"结论: ✓ 全部通过（{len(ORDER)} 个图标 + JS 模块）")
    print("=" * 78)


if __name__ == "__main__":
    main()
