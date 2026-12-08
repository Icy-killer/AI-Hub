#!/usr/bin/env python3
"""★ 暗色主题下二维码可扫性 —— 用**页面截图**证明（不是原始 data URL）。

★ 为什么必须用截图：
  后端返回的 data URL 本身没问题，但**前端渲染后**的像素才是用户真正扫的。
  截图里如果有滤镜/圆角/阴影/主题色渗透 → 就扫不出来。
  → 截「页面上的二维码那个矩形」→ 拿去做像素分析 → 证明能扫。

用法：
    .venv/bin/python hub/scripts/login_center_qr_shot_check.py
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "hub" / "scripts"))

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HUB = "http://127.0.0.1:8900"


def main() -> int:
    from playwright.sync_api import sync_playwright
    from qr_pixel_check import analyse

    results = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=CHROME, headless=True,
                               args=["--no-sandbox"])
        page = b.new_context(viewport={"width": 1440, "height": 960}).new_page()
        page.goto(f"{HUB}/", wait_until="networkidle")
        page.wait_for_timeout(1000)
        page.click("#navSettings")
        page.wait_for_timeout(800)
        page.click(".segment button[data-act='set-tab'][data-tab='login']")
        page.wait_for_timeout(1500)

        page.click(".lc-site[data-site='xhs'] button[data-act='lg-scan']")
        # 等二维码
        t0 = __import__("time").time()
        while __import__("time").time() - t0 < 150:
            if page.query_selector("#lcQrImg"):
                src = page.get_attribute("#lcQrImg", "src") or ""
                if src:
                    break
            page.wait_for_timeout(500)

        for theme in ("light", "dark"):
            page.evaluate(
                "t => { document.documentElement.dataset.theme = t; }", theme)
            page.wait_for_timeout(700)
            el = page.query_selector("#lcQrImg")
            if not el:
                print(f"❌ {theme}: 没找到二维码元素")
                results.append((theme, False, "没有二维码元素"))
                continue
            box = el.bounding_box()
            out = ROOT / "data" / f"qr_shot_{theme}.png"
            page.screenshot(path=str(out), clip={
                "x": box["x"], "y": box["y"],
                "width": box["width"], "height": box["height"]})
            # CSS 装饰检查
            css = el.evaluate(
                """e => { const s = getComputedStyle(e);
                    return {filter:s.filter, radius:s.borderRadius,
                            shadow:s.boxShadow, opacity:s.opacity}; }""")
            # 截图像素分析
            res = analyse(out.read_bytes())
            no_decor = (css["filter"] == "none"
                        and css["radius"] in ("0px", "")
                        and css["shadow"] == "none")
            ok = res["scannable"] and no_decor
            results.append((theme, ok, res))
            print(f"{'✅' if ok else '❌'} 主题 {theme}")
            print(f"   截图尺寸 {res['size']}；暗像素占比 {res['dark_ratio']}")
            print(f"   finder pattern {res['corners_found']}/3；静区 {res['quiet_zone']}")
            print(f"   CSS: filter={css['filter']} radius={css['radius']} "
                  f"shadow={css['shadow']} opacity={css['opacity']}")
            print(f"   截图 {out}")
        b.close()

    print()
    good = sum(1 for _, ok, _ in results if ok)
    print(f"{good}/{len(results)} 通过")
    return 0 if good == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
