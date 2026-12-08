#!/usr/bin/env python3
"""用 Playwright 验证：扩写 UI 可见可编辑 + 负面提示词默认值。"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
URL = "http://127.0.0.1:8916/"

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=CHROME, headless=True)
    pg = b.new_page(viewport={"width": 1500, "height": 1000})
    errs = []
    pg.on("console", lambda m: errs.append(f"{m.type}: {m.text}") if m.type == "error" else None)
    pg.on("pageerror", lambda e: errs.append(f"pageerror: {e}"))

    pg.goto(URL, wait_until="networkidle")
    pg.wait_for_timeout(2500)

    # 1. 原文框 + 扩写稿框 + 重试按钮都在
    print("=== 元素存在性 ===")
    for sel in ["#t2iOriginal", "#t2iPrompt", "#btnExpand", "#btnExpandRetry",
                "#btnUseOriginal", "#t2iNeg", "#t2iNegNote", "#expandBadge"]:
        vis = pg.is_visible(sel)
        print(f"  {sel:18s} 存在且可见={vis}")

    # 2. 负面提示词默认值含抗抽象关键词
    neg = pg.input_value("#t2iNeg")
    print("\n=== 负面提示词默认值 ===")
    print("  含 'abstract' :", "abstract" in neg)
    print("  含 'plain circle':", "plain circle" in neg)
    print("  含 'solid color' :", "solid color" in neg)
    print("  含 'unrecognizable subject':", "unrecognizable subject" in neg)
    print("  长度:", len(neg))

    # 3. 走一遍扩写
    print("\n=== 走一遍扩写（UI 实际点击）===")
    pg.fill("#t2iOriginal", "火影佐助搓螺旋丸，夜晚的废墟战场，写实风格")
    pg.click("#btnExpand")
    pg.wait_for_function(
        "() => { const i=document.querySelector('#expandInfo');"
        "return i && i.textContent && i.textContent!=='扩写中…'; }",
        timeout=120000,
    )
    pg.wait_for_timeout(500)
    print("  expandInfo :", pg.text_content("#expandInfo"))
    print("  expandBadge:", pg.text_content("#expandBadge"))
    orig = pg.input_value("#t2iOriginal")
    prompt = pg.input_value("#t2iPrompt")
    print("  原文框回填 :", repr(orig[:40]))
    print("  提示词框   :", repr(prompt[:160]))
    print("  重试按钮可见:", pg.is_visible("#btnExpandRetry"))
    print("  用原文按钮可见:", pg.is_visible("#btnUseOriginal"))

    # 4. 提示词框可编辑
    pg.fill("#t2iPrompt", prompt + ", edited by user")
    print("  可编辑     :", pg.input_value("#t2iPrompt").endswith(", edited by user"))

    # 5. 「用我的原文」
    pg.click("#btnUseOriginal")
    pg.wait_for_timeout(300)
    print("  点「用我的原文」后提示词框 =", repr(pg.input_value("#t2iPrompt")[:60]))

    pg.screenshot(path="/tmp/ig_ui.png", full_page=False)
    print("\n截图: /tmp/ig_ui.png")
    print("\n控制台错误:", errs if errs else "无")
    b.close()
