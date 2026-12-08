#!/usr/bin/env python3
"""用 Playwright 驱动植物看台前端，验证养护闭环 UI。

★ 必须用 executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
★ 当前模型不支持图片输入 → 视觉判断只能用像素采样（png_grid.py）
"""
from __future__ import annotations

import sys
import time

from playwright.sync_api import sync_playwright

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
URL = "http://127.0.0.1:8918/"

errors: list[str] = []
console_logs: list[str] = []


def main() -> int:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True)
        page = browser.new_page(viewport={"width": 1560, "height": 1000})
        page.on("console", lambda m: console_logs.append(f"{m.type}: {m.text}"))
        page.on("pageerror", lambda e: errors.append(str(e)))

        page.goto(URL, wait_until="networkidle")
        time.sleep(2)

        print("=== 1. 今日待办页 ===")
        page.click('[data-tab="today"]')
        time.sleep(1.5)
        # 顶部应有「生成养护计划」按钮
        gen_btn = page.query_selector('[data-act="gen-schedule"]')
        print("  生成养护计划按钮:", "有" if gen_btn else "★缺")
        if not gen_btn:
            errors.append("缺「生成养护计划」按钮")
        # 连续打卡 / 完成率统计
        labels = page.eval_on_selector_all(
            '.stat-label', 'els => els.map(e => e.textContent.trim())')
        print("  统计块:", labels)
        for want in ("连续打卡", "本周完成率"):
            if want not in labels:
                errors.append(f"缺统计块「{want}」")

        print("\n=== 2. 任务列表 + 打卡 ===")
        tasks = page.query_selector_all('.task-item')
        print(f"  任务条数: {len(tasks)}")
        if not tasks:
            errors.append("今日待办没有任务行")
        else:
            kinds = page.eval_on_selector_all(
                '.task-kind', 'els => els.map(e => e.getAttribute("title"))')
            print("  任务类型:", sorted(set(kinds)))
            # 点第一个未完成任务的打卡圈
            before = page.eval_on_selector(
                '.task-item:not(.done) .check',
                'e => e.className') if page.query_selector('.task-item:not(.done) .check') else None
            if before is not None:
                page.click('.task-item:not(.done) .check')
                time.sleep(2.5)
                toast = page.query_selector('.toast')
                print("  打卡 toast:", toast.inner_text() if toast else "★无")
                if not toast:
                    errors.append("打卡没有 toast 反馈")
                # 打卡后应出现「撤销」按钮
                undo = page.query_selector('[data-act="undo-task"]')
                print("  撤销按钮:", "有" if undo else "★缺")
                if not undo:
                    errors.append("打卡后没有撤销按钮")
                # 连续天数应更新
                streak_val = page.eval_on_selector_all(
                    '.stat-value', 'els => els.map(e => e.textContent.trim())')
                print("  打卡后统计值:", streak_val)
            else:
                print("  ★ 今天没有待办任务（可跳过打卡验证）")

        print("\n=== 3. 生成养护计划弹窗 ===")
        page.click('[data-act="gen-schedule"]')
        time.sleep(3)
        modal = page.query_selector('#modalWrap.open')
        print("  弹窗打开:", "是" if modal else "★否")
        if not modal:
            errors.append("生成养护计划弹窗没打开")
        else:
            prev = page.query_selector('#schPreview')
            print("  预览内容:", (prev.inner_text()[:160] if prev else "★无"))
            if not prev or not prev.inner_text().strip():
                errors.append("预览区是空的")
            # 点确认生成
            ok = page.query_selector('[data-act="gen-schedule-ok"]')
            if ok:
                ok.click()
                time.sleep(1.2)
                t2 = page.query_selector('.toast')
                print("  生成 toast:", t2.inner_text() if t2 else "★无")
                if not t2:
                    errors.append("生成日程没有 toast")
            else:
                errors.append("没有「生成并写入日历」按钮")

        print("\n=== 4. 养护日历 ===")
        page.click('[data-tab="calendar"]')
        time.sleep(2.5)
        cells = page.query_selector_all('.cal-cell[data-day]')
        evts = page.query_selector_all('.cal-evt')
        dots = page.query_selector_all('.cal-dot')
        print(f"  日历格子 {len(cells)} 个，事件 {len(evts)} 条，类型点 {len(dots)} 个")
        if len(cells) < 28:
            errors.append(f"日历格子太少（{len(cells)}）")
        if len(evts) == 0:
            errors.append("日历里没有任务事件")
        head = page.query_selector('.cal-head')
        print("  日历头部:", head.inner_text().replace("\n", " | ")[:120] if head else "★无")

        print("\n=== 5. 问题记录（病虫害档案） ===")
        page.click('[data-tab="issues"]')
        time.sleep(1.5)
        issues = page.query_selector_all('.issue-item')
        print(f"  问题档案数: {len(issues)}")
        if not issues:
            # ★ 可能本来就没有档案（清理过）—— 不算失败，
            #   只要「问题记录」页本身能正常打开（空态有提示）。
            empty = page.query_selector('.empty')
            print("  空态提示:", (empty.inner_text().strip()[:40] if empty else "★无"))
            if not empty:
                errors.append("问题记录页既没有档案也没有空态")

        print("\n=== 6. 明暗主题 ===")
        page.click('[data-v5-theme-btn]')
        time.sleep(1.5)
        dark_ok = page.eval_on_selector(
            'html', 'e => e.getAttribute("data-theme")')
        print("  暗色主题:", dark_ok)
        page.screenshot(path="/tmp/plant_dark.png")
        page.click('[data-v5-theme-btn]')
        time.sleep(1.5)
        page.screenshot(path="/tmp/plant_light.png")

        print("\n=== console 错误 ===")
        bad = [x for x in console_logs if x.startswith("error")]
        for b in bad[:12]:
            print("  " + b)
        if bad:
            errors.append(f"{len(bad)} 条 console error")

        browser.close()

    print("\n" + "=" * 56)
    if errors:
        print("★ 失败 " + str(len(errors)) + " 项：")
        for e in errors:
            print("   - " + e)
        return 1
    print("UI 验证全绿")
    return 0


if __name__ == "__main__":
    sys.exit(main())
