#!/usr/bin/env python3
"""养护闭环 UI 的明暗像素采样（不能看图时用数值证明）。

★ 当前模型不支持图片输入 → 只能用像素采样判断视觉。
"""
from __future__ import annotations

import sys
import time

from playwright.sync_api import sync_playwright

sys.path.insert(0, "/Users/jiahu/AI-Hub/hub/scripts")
from png_grid import read_png  # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
URL = "http://127.0.0.1:8918/"


def stats(path: str) -> dict:
    w, h, px = read_png(path)
    lum = []
    for row in px:
        for (r, g, b) in row:
            lum.append(0.2126 * r + 0.7152 * g + 0.0722 * b)
    lum.sort()
    n = len(lum)
    return {
        "w": w, "h": h,
        "avg": sum(lum) / n,
        "p05": lum[int(n * 0.05)],
        "p50": lum[n // 2],
        "p95": lum[int(n * 0.95)],
        "dark_ratio": sum(1 for x in lum if x < 60) / n,
    }


def main() -> int:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True)
        page = browser.new_page(viewport={"width": 1560, "height": 1000})
        page.goto(URL, wait_until="networkidle")
        time.sleep(2)

        for theme in ("light", "dark"):
            page.evaluate(
                "t => { document.documentElement.setAttribute('data-theme', t);"
                "document.body.setAttribute('data-theme', t); }", theme)
            page.click('[data-tab="today"]')
            time.sleep(2)
            page.screenshot(path=f"/tmp/plant_loop_{theme}.png")
            s = stats(f"/tmp/plant_loop_{theme}.png")
            print(f"[{theme}] 平均亮度 {s['avg']:.1f} | p05 {s['p05']:.0f} "
                  f"p50 {s['p50']:.0f} p95 {s['p95']:.0f} | 暗像素占比 {s['dark_ratio']:.1%}")
            if theme == "light" and s["avg"] < 150:
                print("  ★ 亮色主题整体偏暗")
            if theme == "dark" and s["avg"] > 120:
                print("  ★ 暗色主题整体偏亮")

        # 任务类型图标是否真的渲染了（不是空占位）
        page.evaluate(
            "document.documentElement.setAttribute('data-theme','light')")
        page.click('[data-tab="today"]')
        time.sleep(1.5)
        svgs = page.eval_on_selector_all(
            '.task-kind svg', 'els => els.map(e => e.outerHTML.length)')
        print(f"\n任务类型图标 SVG 数: {len(svgs)}，"
              f"平均长度 {sum(svgs)//max(1,len(svgs))}")
        if not svgs:
            print("  ★ 没有渲染出任务类型图标")
        # 检查日历色点
        page.click('[data-tab="calendar"]')
        time.sleep(2)
        dots = page.eval_on_selector_all(
            '.cal-dot', 'els => els.map(e => getComputedStyle(e).backgroundColor)')
        uniq = sorted(set(dots))
        print(f"日历色点 {len(dots)} 个，不同颜色 {len(uniq)} 种: {uniq[:8]}")

        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
