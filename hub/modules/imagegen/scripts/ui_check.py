#!/usr/bin/env python3
"""本地生图 · 前端自检（Playwright）。

覆盖用户反馈过的三件事：
  1. **角色列表能存住** —— 新建角色 → 刷新页面 → 还在
  2. **修图模式够多** —— 8 种模式都在，切换后提示/参数跟着变
  3. **换背景不用涂抹** —— 切到换背景，画笔工具应隐藏

用法：
    ~/AI-Hub/.venv/bin/python hub/modules/imagegen/scripts/ui_check.py
    ~/AI-Hub/.venv/bin/python hub/modules/imagegen/scripts/ui_check.py --base http://127.0.0.1:8916
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8916"
SHOTS = Path("/Users/jiahu/AI-Hub/logs/imagegen-shots")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

# 期望的修图模式（后端加模式，这里同步加；多了少了都会报）
EXPECT_MODES = [
    "局部重绘", "扩图", "消除", "替换",
    "换背景", "改细节", "局部清晰", "改颜色",
]

errors: list[str] = []
console_errors: list[str] = []


def log(msg: str, ok: bool = True) -> None:
    print(f"  {'✅' if ok else '❌'} {msg}")
    if not ok:
        errors.append(msg)


def main() -> int:
    ap = argparse.ArgumentParser(description="本地生图 · 前端自检")
    ap.add_argument("--base", default=BASE)
    args = ap.parse_args()
    SHOTS.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if Path(CHROME).exists():
            kwargs["executable_path"] = CHROME
        browser = pw.chromium.launch(**kwargs)
        page = browser.new_page(viewport={"width": 1512, "height": 945},
                                device_scale_factor=2, locale="zh-CN")
        page.on("pageerror", lambda e: console_errors.append(f"JS 错误：{e}"))
        page.on("console", lambda m: (
            console_errors.append(f"控制台[{m.type}]：{m.text}")
            if m.type == "error" else None))

        print("\n【1】加载首页")
        resp = page.goto(args.base, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(2500)
        log(f"HTTP {resp.status if resp else 0}", bool(resp and resp.status == 200))
        log("页面标题：" + page.title(), "生图" in page.title())
        page.screenshot(path=str(SHOTS / "01-首页.png"))

        print("\n【2】修图模式（后端为准，前端自动同步）")
        page.click('[data-pane="inpaint"]')
        page.wait_for_timeout(1200)
        btns = page.locator("#inpModes button")
        n = btns.count()
        labels = [t.strip() for t in btns.all_inner_texts()]
        log(f"模式按钮 {n} 个：{labels}", n >= len(EXPECT_MODES))
        for want in EXPECT_MODES:
            log(f"有「{want}」模式", any(want in lb for lb in labels))

        print("\n【3】切模式时提示与参数跟着变")
        page.click('#inpModes button[data-mode="bgreplace"]')
        page.wait_for_timeout(600)
        hint = page.locator("#inpModeHint").inner_text()
        log(f"换背景提示有内容（{hint[:20]}…）", bool(hint.strip()))
        denoise = page.input_value("#inpDenoise")
        log(f"换背景重绘强度是 0.55（实际 {denoise}）", abs(float(denoise) - 0.55) < 0.001)
        tools_hidden = page.locator("#inpTools").evaluate(
            "el => el.classList.contains('hidden')")
        log("换背景隐藏画笔工具（不用涂抹）", tools_hidden)
        tip_visible = page.locator("#inpFullMaskTip").evaluate(
            "el => !el.classList.contains('hidden')")
        log("换背景显示「不用涂抹」说明", tip_visible)
        page.screenshot(path=str(SHOTS / "02-修图-换背景.png"))

        page.click('#inpModes button[data-mode="inpaint"]')
        page.wait_for_timeout(600)
        tools_shown = page.locator("#inpTools").evaluate(
            "el => !el.classList.contains('hidden')")
        log("局部重绘显示画笔工具", tools_shown)

        print("\n【4】角色列表：新建 → 刷新 → 还在（用户反馈的「保存不了」）")
        page.click('[data-pane="charmanage"]')
        page.wait_for_timeout(1200)
        before = page.locator("#mgList .char").count()
        log(f"现有角色 {before} 个", before >= 0)
        page.screenshot(path=str(SHOTS / "03-角色管理.png"))

        # 新建一个测试角色
        page.click("#btnNewChar")
        page.wait_for_timeout(900)
        page.fill("#fName", "__uicheck__")
        page.fill("#fDesc", "前端自检用的临时角色")
        page.click("#btnSaveChar")
        page.wait_for_timeout(2500)
        status = page.locator("#fStatus").inner_text()
        log(f"保存后状态提示：{status[:40]}", "✅" in status or "已保存" in status)

        # ★ 关键：刷新页面，看角色还在不在
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(2800)
        page.click('[data-pane="charmanage"]')
        page.wait_for_timeout(1500)
        names = page.locator("#mgList .char .nm").all_inner_texts()
        log(f"刷新后角色列表：{names}", "__uicheck__" in names)
        page.screenshot(path=str(SHOTS / "04-角色-刷新后.png"))

        print("\n【5】清理测试角色")
        try:
            del_btn = page.locator('#mgList .char:has(.nm:text-is("__uicheck__")) button[data-act="del"]')
            if del_btn.count():
                del_btn.first.click()
                page.wait_for_timeout(900)
                page.locator(".modal [data-x='yes']").first.click()
                page.wait_for_timeout(1800)
            names2 = page.locator("#mgList .char .nm").all_inner_texts()
            log("测试角色已删除", "__uicheck__" not in names2)
        except Exception as e:      # noqa: BLE001
            log(f"清理失败（不影响结论）：{e}", True)

        print("\n【6】控制台错误")
        if console_errors:
            for e in console_errors[:10]:
                print(f"   ⚠️  {e}")
            log(f"有 {len(console_errors)} 条 JS/控制台错误", False)
        else:
            log("没有 JS 错误", True)

        browser.close()

    print("\n" + "=" * 52)
    if errors:
        print(f"❌ {len(errors)} 项未通过：")
        for e in errors:
            print(f"   · {e}")
        return 1
    print("✅ 全部通过")
    print(f"截图目录：{SHOTS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
