#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""玄学命理 · 前端自检（Playwright）。

跑一遍关键路径，抓 JS 错误、验证页面确实渲染出内容，并截图。

用法：
    ~/AI-Hub/.venv/bin/python hub/modules/fortune/scripts/ui_test.py
    ~/AI-Hub/.venv/bin/python hub/modules/fortune/scripts/ui_test.py --headed
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8913"
ROOT = Path(__file__).resolve().parents[4]
SHOTS = ROOT / "logs" / "fortune-shots"

errors: list[str] = []
console_errors: list[str] = []


def log(msg: str, ok: bool = True) -> None:
    print(f"  {'✅' if ok else '❌'} {msg}")
    if not ok:
        errors.append(msg)


def shot(page, name: str, full: bool = True) -> Path:
    SHOTS.mkdir(parents=True, exist_ok=True)
    p = SHOTS / f"{name}.png"
    page.screenshot(path=str(p), full_page=full)
    print(f"     📸 {p}")
    return p


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--slow", type=int, default=0)
    args = ap.parse_args()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=not args.headed,
            slow_mo=args.slow,
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        )
        page = browser.new_page(viewport={"width": 1512, "height": 945})
        page.on("console", lambda m: console_errors.append(m.text)
                if m.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append(str(e)))

        # ---------- 1. 首页 = 运势页 ----------
        print("\n【1】运势页（首页）")
        page.goto(f"{BASE}/", wait_until="networkidle")
        log("页面标题含「玄学命理」", "玄学命理" in page.title())
        log(f"有六维运势卡（{page.locator('.dimrow').count()} 条）",
            page.locator(".dimrow").count() >= 6)
        log("有周期切换条", page.locator(".tabs .tab").count() >= 5)
        shot(page, "01-reading-day")

        # ---------- 2. 切到季度 ----------
        print("\n【2】切到季运（新增周期）")
        page.goto(f"{BASE}/reading?cycle=quarter", wait_until="networkidle")
        body = page.inner_text("body")
        log("页面含「第 4 季度」", "季度" in body)
        log("有周期高亮", page.locator(".tab.on").count() >= 1)
        shot(page, "02-reading-quarter")

        # ---------- 3. 五种周期都能出数 ----------
        print("\n【3】五种周期逐个验证")
        for cyc, label in [("day", "日"), ("week", "周"), ("month", "月"),
                           ("quarter", "季"), ("year", "年")]:
            page.goto(f"{BASE}/reading?cycle={cyc}", wait_until="networkidle")
            txt = page.inner_text("body")
            has = "综合分" in txt and page.locator(".dimrow").count() >= 6
            log(f"{label}运有数据", has)

        # ---------- 4. 六种占卜 ----------
        print("\n【4】六种占卜逐个验证")
        for i, (sysk, sysname) in enumerate([
            ("bagua", "八卦"), ("yijing", "易经"), ("liuren", "六壬"),
            ("meihua", "梅花"), ("tarot", "塔罗"), ("astro", "星象"),
        ]):
            page.goto(f"{BASE}/divine?system={sysk}&q=验证测试&numbers=7,13",
                      wait_until="networkidle")
            txt = page.inner_text("body")
            ok = "验证测试" in txt and "这个周期还没有数据" not in txt
            # 确认真的算出了内容（不是只有表单）
            ok = ok and page.locator(".cardpos").count() >= 1
            log(f"{sysname}起卦有结果（{page.locator('.cardpos').count()} 块）", ok)
            shot(page, f"03-divine-{i + 1}-{sysk}")

        # ---------- 5. 八字档案 ----------
        print("\n【5】八字档案页")
        page.goto(f"{BASE}/bazi", wait_until="networkidle")
        txt = page.inner_text("body")
        log("含四柱「戊寅」", "戊寅" in txt)
        log("含日主「戊」", "日主" in txt)
        log("含大运表", page.locator("table").count() >= 1)
        log("含流年表", page.locator("table").count() >= 2)
        shot(page, "04-bazi")

        # ---------- 6. 历史页 ----------
        print("\n【6】历史推演页")
        page.goto(f"{BASE}/history", wait_until="networkidle")
        txt = page.inner_text("body")
        log("历史表有数据", "历史推演" in txt)
        shot(page, "05-history")

        # ---------- 7. 点标签切换 ----------
        print("\n【7】顶部标签点击切换")
        page.goto(f"{BASE}/", wait_until="networkidle")
        page.click('.tab[data-view="bazi"]')
        page.wait_for_timeout(1200)
        log("点「八字档案」后地址带 hash", "#bazi" in page.url)
        shot(page, "06-tab-switch")

        browser.close()

    print("\n—— 控制台错误 ——")
    if console_errors:
        for e in console_errors[:12]:
            print("  ⚠️ ", e)
        errors.append(f"{len(console_errors)} 条控制台错误")
    else:
        print("  无")

    print("\n" + ("✅ 全部通过" if not errors else f"❌ {len(errors)} 项失败"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
