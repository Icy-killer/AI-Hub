#!/usr/bin/env python3
"""登录中心页签 · 深度体检（对比度 + 错位 + 溢出 + 扁平化 + 暗色）。

★ 为什么单独写一个：
  hub/scripts/ui_deep_audit.py 只 goto 首页，**不会点进设置页**，
  所以它压根没检查到「登录中心」这个新页签。
  → 这里复用同一套 DEEP_JS 判定逻辑，但先导航到设置 → 登录中心。

用法：
    .venv/bin/python hub/scripts/login_center_audit.py
    .venv/bin/python hub/scripts/login_center_audit.py --dark
"""
from __future__ import annotations

import argparse
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUDIT = ROOT / "hub" / "scripts" / "ui_deep_audit.py"

spec = importlib.util.spec_from_file_location("ui_deep_audit", AUDIT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HUB = "http://127.0.0.1:8900"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dark", action="store_true")
    ap.add_argument("--shot", default="")
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True,
                                     args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 1440, "height": 960})
        page = ctx.new_page()
        js_errors: list[str] = []
        page.on("pageerror", lambda e: js_errors.append(str(e)))

        page.goto(f"{HUB}/", wait_until="networkidle")
        page.wait_for_timeout(1000)
        if args.dark:
            page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
            page.wait_for_timeout(400)

        # 导航到 设置 → 登录中心
        page.click("#navSettings")
        page.wait_for_timeout(800)

        # ★ 基线：设置页的其它页签（AI 引擎）——用来扣掉**全站共有的**
        #   应用外壳装饰（sidebar / topbar / mask 的毛玻璃）。
        #   那不是「登录中心」引入的问题 → 不能算在这次验收头上。
        base = page.evaluate(mod.DEEP_JS)

        page.click(".segment button[data-act='set-tab'][data-tab='login']")
        page.wait_for_timeout(1600)

        res = page.evaluate(mod.DEEP_JS)

        if args.shot:
            Path(args.shot).parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=args.shot, full_page=True)

        theme = res.get("theme")
        # 全站共有的外壳装饰（sidebar/topbar/mask 的毛玻璃）→ 从基线里扣掉
        base_blur = base["blur"]
        new_blur = max(0, res["blur"] - base_blur)
        print("=== 登录中心页签 · UI 深度体检 ===")
        print(f"  主题        : {theme}")
        print(f"  对比度不足  : {len(res['contrast'])}")
        print(f"  横向溢出    : {len(res['overflow'])}")
        print(f"  出屏        : {len(res['offscreen'])}")
        print(f"  文字块重叠  : {len(res['overlap'])}")
        print(f"  暗字暗底    : {res['darkText']}")
        print(f"  渐变        : {res['gradient']}（基线 {base['gradient']}）")
        print(f"  毛玻璃      : {res['blur']}（基线 {base_blur} → 本页新增 {new_blur}）")
        print(f"  重投影      : {res['hardShadow']}")
        print(f"  小字号(<11) : {len(res['tiny'])}（基线 {len(base['tiny'])}）")
        print(f"  JS 错误     : {js_errors}")

        for k in ("contrast", "overflow", "offscreen", "overlap"):
            for it in res[k][:8]:
                print(f"    · {k}: {it}")

        # 判定
        bad = []
        if res["contrast"]:
            bad.append("对比度不足")
        if res["overflow"]:
            bad.append("横向溢出")
        if res["offscreen"]:
            bad.append("出屏")
        if res["overlap"]:
            bad.append("文字块重叠")
        if res["darkText"]:
            bad.append("暗字暗底")
        if new_blur:
            bad.append("新增毛玻璃")
        if res["hardShadow"]:
            bad.append("重投影")
        if res["gradient"] > base["gradient"]:
            bad.append("新增渐变")
        if js_errors:
            bad.append("JS 错误")

        print()
        if bad:
            print(f"❌ 未通过：{', '.join(bad)}")
            return 1
        print(f"✅ 全部通过（{theme}）")
        return 0


if __name__ == "__main__":
    sys.exit(main())
