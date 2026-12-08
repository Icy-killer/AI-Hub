#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 Playwright 检查 manju 页面：JS 错误 + 关键 DOM 是否存在 + 截图。"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

PORT = 8917
OUT = Path("/tmp/manju_shots")
OUT.mkdir(parents=True, exist_ok=True)

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def check(dark: bool) -> int:
    issues = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=CHROME)
        ctx = browser.new_context(viewport={"width": 1512, "height": 945})
        page = ctx.new_page()
        errs: list[str] = []
        page.on("pageerror", lambda e: errs.append(str(e)[:200]))
        page.on("console", lambda m: errs.append("console." + m.type + ": " + m.text[:160])
                if m.type == "error" else None)
        page.goto(f"http://127.0.0.1:{PORT}/", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(3200)

        if dark:
            for _ in range(2):
                page.evaluate("() => { const b=document.querySelector('[data-v5-theme-btn]'); if(b) b.click(); }")
                page.wait_for_timeout(700)
            page.wait_for_timeout(800)

        # 关键 DOM
        ids = ["btnNewProject", "newProjectForm", "npTitle", "npTheme", "npGenre",
               "npTone", "npSeconds", "npAspectPick", "npCharacters", "npConflict",
               "npSubmit", "pipeStages", "pipeStageDetail", "pipeArtifacts",
               "pipeTitle", "pipeJobs", "projectGrid", "toast"]
        missing = [i for i in ids if page.evaluate(f"()=>!!document.getElementById('{i}')") is False]
        if missing:
            print(f"  ❌ 缺少 DOM id: {missing}")
            issues += len(missing)
        else:
            print("  ✓ 关键 DOM id 齐全")

        # 阶段按钮
        nstage = page.evaluate("()=>document.querySelectorAll('#pipeStages .pstage').length")
        print(f"  阶段按钮数: {nstage}")
        if nstage != 7:
            print("  ❌ 阶段数应为 7")
            issues += 1

        # 项目卡片
        ncard = page.evaluate("()=>document.querySelectorAll('#projectGrid .pcard').length")
        print(f"  项目卡片数: {ncard}")

        # 打开新建表单
        page.evaluate("()=>{ const b=document.getElementById('btnNewProject'); if(b) b.click(); }")
        page.wait_for_timeout(700)
        on = page.evaluate("()=>document.getElementById('newProjectForm') && getComputedStyle(document.getElementById('npBackdrop')).display")
        print(f"  新建表单 display: {on}")
        if on != "grid":
            print("  ❌ 新建表单没打开")
            issues += 1

        name = "dark" if dark else "light"
        page.screenshot(path=str(OUT / f"manju-{name}-form.png"))

        # 关掉表单看主界面
        page.evaluate("()=>{ const b=document.getElementById('npClose'); if(b) b.click(); }")
        page.wait_for_timeout(600)
        page.screenshot(path=str(OUT / f"manju-{name}-main.png"), full_page=False)

        # 项目页
        page.evaluate("()=>{ const b=[...document.querySelectorAll('nav.tabs button')].find(x=>x.dataset.pane==='projects'); if(b) b.click(); }")
        page.wait_for_timeout(1200)
        page.screenshot(path=str(OUT / f"manju-{name}-projects.png"))

        if errs:
            print(f"  ❌ JS 错误 {len(errs)} 条:")
            for e in errs[:10]:
                print("     -", e)
            issues += len(errs)
        else:
            print("  ✓ 零 JS 错误")

        ctx.close()
        browser.close()
    return issues


if __name__ == "__main__":
    total = 0
    for dark in (False, True):
        print(f"=== {'暗色' if dark else '亮色'} ===")
        total += check(dark)
    print(f"\n总问题数: {total}")
    sys.exit(1 if total else 0)
