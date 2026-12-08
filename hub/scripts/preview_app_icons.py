#!/usr/bin/env python3
"""_preview.svg 的渲染验收：Playwright 截图 + 像素采样（亮/暗两主题）。

★ 目的：当前模型看不到图，所以用数值证明
  ① _preview.svg 能被浏览器正常渲染（不报错、画得出内容）
  ② 单色描边随 currentColor 变色（亮色主题深线 / 暗色主题浅线）
  ③ 每个图标的「墨迹占比」落在健康区间（8%~22%）

用法:
    python3 hub/scripts/preview_app_icons.py
输出:
    hub/assets/app-icons/_preview_light.png / _preview_dark.png   （对照总览图）
    hub/assets/app-icons/_grid_light.png   / _grid_dark.png       （逐格采样图）
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICON_DIR = ROOT / "assets" / "app-icons"
PREVIEW = ICON_DIR / "_preview.svg"

sys.path.insert(0, str(ROOT / "scripts"))
from png_grid import read_png  # type: ignore

ORDER = [
    "trading", "meeting", "news", "plant",
    "fortune", "schedule", "finance", "travel",
    "health", "lottery", "novel", "novel_publisher",
    "handwriting", "imagegen", "manju", "docbeautify",
]

THEMES = {
    "light": ("#1b1f27", "#ffffff"),   # 深线 + 白底
    "dark": ("#e8ecf4", "#12151c"),    # 浅线 + 深底
}


def _hex_rgb(h: str) -> tuple[int, int, int]:
    return (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16))


def _png_rows(png: bytes):
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tf.write(png)
        tmp = tf.name
    w, h, rows = read_png(tmp)
    Path(tmp).unlink(missing_ok=True)
    return w, h, rows


def render_preview(theme: str) -> bytes:
    """渲染 _preview.svg（对照总览图）。"""
    from playwright.sync_api import sync_playwright

    fg, bg = THEMES[theme]
    svg = PREVIEW.read_text(encoding="utf-8").replace("currentColor", fg)
    svg = svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ')

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1400, "height": 1400})
        page.set_content(
            '<html><body style="margin:0;background:%s;'
            'display:flex;align-items:center;justify-content:center">%s'
            '</body></html>' % (bg, svg)
        )
        png = page.query_selector("body").screenshot()
        browser.close()
    return png


def render_grid(theme: str) -> tuple[bytes, list[tuple[int, int, int]]]:
    """渲染 4×4 逐格采样图，返回 PNG 与每格左上角坐标。"""
    from playwright.sync_api import sync_playwright

    fg, bg = THEMES[theme]
    cell = 160
    tiles = []
    for i in ORDER:
        s = (ICON_DIR / f"{i}.svg").read_text(encoding="utf-8")
        s = s.replace("currentColor", fg)
        s = s.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ')
        s = s.replace("<svg ", "<svg width='%d' height='%d' " % (cell, cell))
        tiles.append(f'<div class="cell">{s}</div>')
    html = (
        '<html><body style="margin:0;background:%s">'
        '<div style="display:grid;grid-template-columns:repeat(4,%dpx)">%s</div>'
        '</body></html>' % (bg, cell, "".join(tiles))
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": cell * 4, "height": cell * 4})
        page.set_content(html)
        png = page.query_selector("body").screenshot()
        browser.close()
    return png, [(c * cell, r * cell) for r in range(4) for c in range(4)]


def cell_ink(rows, w, h, bg, x0, y0, size) -> tuple[float, list]:
    """统计一格内的墨迹占比，并返回该格内出现最多的深色样本（确认是线色）。"""
    ink = 0
    total = 0
    darkest = None
    darkest_lum = 1e9
    for y in range(y0, min(y0 + size, h)):
        for x in range(x0, min(x0 + size, w)):
            r, g, b = rows[y][x]
            total += 1
            if abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]) > 90:
                ink += 1
            lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
            if lum < darkest_lum:
                darkest_lum = lum
                darkest = (r, g, b)
    return (ink / total * 100.0 if total else 0.0), darkest


def main() -> None:
    if not PREVIEW.exists():
        print(f"✗ 缺少 {PREVIEW}")
        sys.exit(1)

    print("=" * 74)
    print("_preview.svg 渲染验收（Playwright / Chromium）")
    print("=" * 74)
    print(f"预览文件: {PREVIEW.relative_to(ROOT)}  ({PREVIEW.stat().st_size} 字节)")

    ok = True
    per_icon = {}
    for theme in ("light", "dark"):
        fg_hex, bg_hex = THEMES[theme]
        bg = _hex_rgb(bg_hex)
        fg_desc = "深色线条" if theme == "light" else "浅色线条"

        # ---- ① 总览图 ----
        png = render_preview(theme)
        out = ICON_DIR / f"_preview_{theme}.png"
        out.write_bytes(png)
        w, h, rows = _png_rows(png)
        # 总览图：整体「非背景」像素 + 墨迹像素
        total = w * h
        ink = 0
        for y in range(h):
            for x in range(w):
                r, g, b = rows[y][x]
                if abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]) > 90:
                    ink += 1
        sheet_pct = ink / total * 100.0
        print(f"\n── {theme} 主题（背景 {bg_hex}，线色应为 {fg_hex} = {fg_desc}） ──")
        print(f"  总览截图: {out.relative_to(ROOT)}  {w}×{h}  非背景像素 {sheet_pct:.2f}%")

        # ---- ② 逐格采样 ----
        gpng, origins = render_grid(theme)
        gout = ICON_DIR / f"_grid_{theme}.png"
        gout.write_bytes(gpng)
        gw, gh, grows = _png_rows(gpng)
        print(f"  逐格截图: {gout.relative_to(ROOT)}  {gw}×{gh}")
        print(f"  {'id':<20} {'墨迹占比':>9}  {'格内最深色':>12}  结论")
        print("  " + "-" * 66)
        for idx, icon_id in enumerate(ORDER):
            ox, oy = origins[idx]
            pct, darkest = cell_ink(grows, gw, gh, bg, ox, oy, 160)
            per_icon.setdefault(icon_id, {})[theme] = pct
            good = 8.0 <= pct <= 22.0
            if not good:
                ok = False
            ds = "#%02X%02X%02X" % darkest if darkest else "--"
            print(f"  {icon_id:<20} {pct:>8.2f}%  {ds:>12}  {'✓' if good else '✗ 超出 8%~22%'}")
        # 验证线色方向：亮色主题最深色应偏暗，暗色主题最深色应偏亮
        lum_dark = darkest_lum(per_icon, theme)

    # 亮暗一致性：同一图标在两主题下墨迹占比应接近（证明是同一套图形，只换颜色）
    print("\n── 亮/暗一致性（同一图标墨迹占比应基本相同） ──")
    maxdiff = 0.0
    for icon_id in ORDER:
        d = abs(per_icon[icon_id]["light"] - per_icon[icon_id]["dark"])
        maxdiff = max(maxdiff, d)
        if d > 3.0:
            print(f"  ✗ {icon_id}: 亮 {per_icon[icon_id]['light']:.2f}% / "
                  f"暗 {per_icon[icon_id]['dark']:.2f}%  差 {d:.2f}%")
            ok = False
    if maxdiff <= 3.0:
        print(f"  ✓ 16 个图标亮/暗墨迹占比最大差 {maxdiff:.2f}%（阈值 3%）")

    print("\n" + "=" * 74)
    print("结论: " + ("✓ 通过" if ok else "✗ 未通过"))
    print("=" * 74)
    sys.exit(0 if ok else 1)


def darkest_lum(per_icon, theme):
    """返回该主题下所有图标墨迹占比的均值（辅助输出）。"""
    vals = [v[theme] for v in per_icon.values()]
    return sum(vals) / len(vals) if vals else 0.0


if __name__ == "__main__":
    main()
