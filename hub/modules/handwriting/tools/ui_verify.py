#!/usr/bin/env python3
"""仿手写稿 · 前端深度自检（Playwright）。

这个模块历史上栽过跟头：**前端 JS 崩了，服务端不报错**。
所以这里主动监听 `pageerror` 与 `console error`，一条都不许漏。

除了 JS 错误，还验证：
  - 页面标题 / 主标题是「仿手写稿」
  - 字体库列出了多款字体，**预览里能看到标点**
  - 标点的位置微调（CSS transform）**真的生效**
  - 标点位置体检跑得通，报告里提到句号
  - 渲染预览能出图
  - 切字体能生效

用法::

    python tools/ui_verify.py --url http://127.0.0.1:8914
    python tools/ui_verify.py --headed
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

MODULE_DIR = Path(__file__).resolve().parent.parent
HUB_ROOT = MODULE_DIR.parent.parent.parent
SHOTS = HUB_ROOT / "logs" / "handwriting-shots"

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

errors: list[str] = []
console_errors: list[str] = []


def log(msg: str, ok: bool = True) -> None:
    print(f"  {'✅' if ok else '❌'} {msg}")
    if not ok:
        errors.append(msg)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8914")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--slow", type=int, default=0)
    ap.add_argument("--screenshot", default="")
    args = ap.parse_args()

    SHOTS.mkdir(parents=True, exist_ok=True)
    shot = Path(args.screenshot) if args.screenshot else SHOTS / "ui-verify.png"

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=not args.headed,
            slow_mo=args.slow,
            executable_path=CHROME if Path(CHROME).exists() else None,
        )
        page = browser.new_page(viewport={"width": 1512, "height": 945})

        page.on("pageerror", lambda e: console_errors.append(f"JS 错误：{e}"))
        page.on("console", lambda m: (
            console_errors.append(f"控制台[{m.type}]：{m.text}")
            if m.type == "error" else None))

        print("\n【1】加载页面")
        page.goto(args.url, wait_until="networkidle")
        page.wait_for_timeout(1500)
        title = page.title()
        log(f"标题：{title}", "仿手写稿" in title)

        h1 = page.locator("h1").first.inner_text()
        log(f"主标题：{h1}", h1.strip() == "仿手写稿")

        print("\n【2】服务状态")
        status = page.locator("#statusText").inner_text()
        log(f"状态栏：{status}", "服务正常" in status)
        fonts_n = page.locator("#fontPath option").count()
        log(f"字体下拉列出 {fonts_n} 项", fonts_n >= 10)

        print("\n【3】字体库预览（含标点）")
        # ★ 2026-12-04：字体库改成**弹窗**（原来塞在左栏中段，占地方又难找）
        if page.locator("#btnOpenFontGallery").count():
            page.locator("#btnOpenFontGallery").click()
        elif page.locator("#galleryBox").count():
            page.locator("#galleryBox summary").click()
        page.wait_for_timeout(900)
        cards = page.locator(".font-card").count()
        log(f"字体库预览列出 {cards} 款", cards >= 10)

        punct_spans = page.locator(".fc-sample .hw-punct").count()
        log(f"预览里标点被单独包裹（{punct_spans} 个）", punct_spans > 0)

        transforms = page.evaluate("""() => {
            const els = [...document.querySelectorAll('.fc-sample .hw-punct')];
            const kinds = {};
            for (const el of els) {
                const k = [...el.classList].find(c => c.startsWith('hw-punct-') && c !== 'hw-punct');
                if (!k) continue;
                const t = getComputedStyle(el).transform;
                kinds[k] = kinds[k] || new Set();
                kinds[k].add(t);
            }
            const out = {};
            for (const [k, s] of Object.entries(kinds)) out[k] = [...s];
            return out;
        }""")
        log(f"标点位置微调已生效：{transforms}",
            bool(transforms) and any(
                t and t != 'none' for vals in transforms.values() for t in vals))

        page.screenshot(path=str(SHOTS / "01-font-gallery.png"))

        print("\n【4】标点位置体检")
        # 体检按钮在字体库弹窗的底栏（弹窗此时是开着的）
        page.locator("#btnPunctCheck").click()
        page.wait_for_timeout(3500)
        report = page.locator("#punctReport").inner_text()
        log(f"体检报告 {len(report)} 字", len(report) > 40)
        log("报告里提到句号", "句号" in report)
        rows = page.locator(".punct-row").count()
        log(f"体检列出 {rows} 类标点", rows >= 6)
        shot_img = page.locator("#punctShot")
        log("实测图已显示", shot_img.count() == 1 and not shot_img.is_hidden())
        page.screenshot(path=str(SHOTS / "02-punct-check.png"))

        print("\n【5】渲染预览")
        # 字体库弹窗还开着 → 它会盖住左栏的主动作按钮，先关掉
        if page.locator("#fontModal").count() and page.locator("#fontModal").is_visible():
            page.locator("#btnCloseFontModal").click()
            page.wait_for_timeout(400)
        page.locator("#text").fill(
            "今天写完了吗？他说：「好了。」我把作业本交了，\n"
            "语文、数学、英语，都写完了。（很顺利。）")
        page.wait_for_timeout(400)
        # ★ 走**主动作按钮**（用户真正会点的那一个），而不是偷偷等自动渲染
        if page.locator("#btnGenerate").count():
            page.locator("#btnGenerate").click()
        page.wait_for_timeout(8000)
        src = page.locator("#preview").get_attribute("src") or ""
        log(f"预览出图（{src[:40]}）",
            src.startswith("blob:") or src.startswith("data:"))
        natural_w = page.evaluate(
            "() => { const i = document.getElementById('preview');"
            " return i ? (i.naturalWidth || 0) : 0; }")
        log(f"预览图宽度 {natural_w}px", (natural_w or 0) > 200)
        page.screenshot(path=str(SHOTS / "03-render.png"))

        print("\n【6】切换字体")
        picked = page.evaluate("""() => {
            const sel = document.getElementById('fontPath');
            for (const o of sel.options) {
                if (o.parentElement && o.parentElement.label === '手写') {
                    sel.value = o.value;
                    sel.dispatchEvent(new Event('change'));
                    return o.textContent;
                }
            }
            return null;
        }""")
        log(f"切到手写体：{picked}", bool(picked))
        page.wait_for_timeout(2500)
        page.screenshot(path=str(SHOTS / "04-font-switched.png"))

        print("\n【7】控制台错误")
        if console_errors:
            for e in console_errors[:15]:
                print(f"   ⚠️  {e}")
            log(f"有 {len(console_errors)} 条 JS/控制台错误", False)
        else:
            log("没有 JS 错误", True)

        page.screenshot(path=str(shot))
        browser.close()

    print("\n" + "=" * 52)
    if errors:
        print(f"❌ {len(errors)} 项未通过：")
        for e in errors:
            print(f"   · {e}")
        return 1
    print("✅ 全部通过")
    print(f"截图目录：{SHOTS}")
    print(f"总截图：{shot}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
