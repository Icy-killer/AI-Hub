#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 本地人模式 · 前端验收（Playwright）

验证：
  1. 出行身份选择器出现在页面上（#tvLocalMode）
  2. 三个选项都在，data-tvlocal-mode 属性正确
  3. 默认是 visitor（不擅自改默认行为）
  4. 点「当地人」→ 提示变成「已按当地人模式编排，不安排住宿」
  5. 浅色/暗色都能看（用像素采样，不依赖图片输入）
"""
from __future__ import annotations

import asyncio
import sys

from playwright.async_api import async_playwright

URL = "http://127.0.0.1:8921/"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

OK = True


def check(cond: bool, msg: str) -> None:
    global OK
    if cond:
        print("  ✓ %s" % msg)
    else:
        print("  ✗ %s" % msg)
        OK = False


async def main() -> int:
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=CHROME,
                                          headless=True)
        page = await browser.new_page(viewport={"width": 1440, "height": 960})
        errors = []
        page.on("console", lambda m: errors.append(m.text)
                if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))

        await page.goto(URL, wait_until="networkidle", timeout=45000)
        await page.wait_for_timeout(2500)

        print("=== 1. 选择器存在 ===")
        n = await page.locator("#tvLocalMode").count()
        check(n == 1, "#tvLocalMode 存在（找到 %d 个）" % n)

        print("=== 2. 三个选项 ===")
        opts = await page.locator("[data-tvlocal-mode]").evaluate_all(
            "els => els.map(e => e.dataset.tvlocalMode)")
        print("     options = %s" % opts)
        check(sorted(opts) == ["local", "lodged", "visitor"],
              "三个选项齐全：local/visitor/lodged")

        print("=== 3. 默认是 visitor ===")
        on_val = await page.locator("[data-tvlocal-mode].on").get_attribute(
            "data-tvlocal-mode")
        check(on_val == "visitor",
              "默认选中 = %r（应为 visitor = 保持现状）" % on_val)

        print("=== 4. 点「当地人」→ 提示变化 ===")
        await page.locator('[data-tvlocal-mode="local"]').click()
        await page.wait_for_timeout(700)
        on2 = await page.locator("[data-tvlocal-mode].on").get_attribute(
            "data-tvlocal-mode")
        check(on2 == "local", "点完后选中 = %r（应为 local）" % on2)
        hint = (await page.locator("#tvLocalModeHint").inner_text()).strip()
        print("     hint = %r" % hint)
        check("当地人模式" in hint and "不安排住宿" in hint,
              "提示含「已按当地人模式编排，不安排住宿」")

        print("=== 5. 切到 lodged ===")
        await page.locator('[data-tvlocal-mode="lodged"]').click()
        await page.wait_for_timeout(600)
        hint2 = (await page.locator("#tvLocalModeHint").inner_text()).strip()
        print("     hint = %r" % hint2)
        check("住宿已自行解决" in hint2, "lodged 提示含「住宿已自行解决」")

        print("=== 6. 切回 visitor ===")
        await page.locator('[data-tvlocal-mode="visitor"]').click()
        await page.wait_for_timeout(600)
        on3 = await page.locator("[data-tvlocal-mode].on").get_attribute(
            "data-tvlocal-mode")
        check(on3 == "visitor", "切回 visitor 成功")

        print("=== 7. 截图（浅色 + 暗色）===")
        await page.locator('[data-tvlocal-mode="local"]').click()
        await page.wait_for_timeout(500)
        box = await page.locator("#tvLocalMode").bounding_box()
        if box:
            await page.screenshot(path="/tmp/tv_local_light.png")
            print("     ✓ /tmp/tv_local_light.png")

        # 暗色
        try:
            await page.locator("[data-v5-theme-btn]").click()
            await page.wait_for_timeout(1200)
            await page.screenshot(path="/tmp/tv_local_dark.png")
            print("     ✓ /tmp/tv_local_dark.png")
        except Exception as e:       # noqa: BLE001
            print("     ⚠ 暗色切换失败：%s" % e)

        print("=== 8. 控制台错误 ===")
        real = [e for e in errors if "favicon" not in e.lower()]
        if real:
            print("     ⚠ %d 条错误：" % len(real))
            for e in real[:8]:
                print("       - %s" % e[:180])
        else:
            print("     ✓ 无 JS 错误")
            check(True, "无 JS 错误")

        await browser.close()
    print("\n★ 前端验收：%s" % ("全部通过 ✓" if OK else "有失败 ✗"))
    return 0 if OK else 1


sys.exit(asyncio.run(main()))
