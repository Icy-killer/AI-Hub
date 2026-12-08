"""在**工作台的服务舞台**里打开仿手写稿，确认它能被正常内嵌。

工作台用 iframe 把模块装进全屏舞台。模块自己能用，不代表在舞台里能用
（X-Frame-Options、CSP、相对路径都会在这里露馅）。

用法::

    python tools/stage_check.py --hub http://127.0.0.1:8900
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

# ROOT = <hub>/modules/handwriting -> 上三层是 AI-Hub
HUB_ROOT = Path(__file__).resolve().parents[4]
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
    ap.add_argument("--hub", default="http://127.0.0.1:8900")
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()

    SHOTS.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=not args.headed,
            executable_path=CHROME if Path(CHROME).exists() else None,
        )
        page = browser.new_page(viewport={"width": 1512, "height": 945})
        page.on("pageerror", lambda e: console_errors.append(f"JS 错误：{e}"))
        page.on("console", lambda m: (
            console_errors.append(f"控制台[{m.type}]：{m.text}")
            if m.type == "error" else None))

        print("\n【1】打开工作台")
        page.goto(args.hub, wait_until="networkidle")
        page.wait_for_timeout(1200)

        # 找到「仿手写稿」那张卡片
        card = page.locator(".app-card", has_text="仿手写稿").first
        log(f"找到「仿手写稿」卡片：{card.count() == 1}", card.count() == 1)

        print("\n【2】进服务舞台")
        card.scroll_into_view_if_needed()
        stage_btn = card.locator('[data-act="stage"]')
        if stage_btn.count() == 0:
            log("卡片上没有全屏按钮", False)
        else:
            stage_btn.click(force=True)
            page.wait_for_timeout(800)
            log("舞台打开", page.locator("#stage.open").count() == 1)

            # 等内嵌页加载完
            for _ in range(20):
                page.wait_for_timeout(700)
                if page.locator("#stageLoading.hide").count():
                    break
            src = page.locator("#stageFrame").get_attribute("src") or ""
            log(f"舞台内嵌了 {src}", "8914" in src)

            # 舞台里的 iframe 内容
            frame = page.frame_locator("#stageFrame")
            h1 = frame.locator("h1").first
            try:
                title = h1.inner_text(timeout=8000)
            except Exception:  # noqa: BLE001
                title = ""
            log(f"舞台里模块的标题：{title}", title.strip() == "仿手写稿")

            fonts_n = frame.locator("#fontPath option").count()
            log(f"舞台里字体下拉 {fonts_n} 项", fonts_n >= 10)

            status = frame.locator("#statusText").inner_text()
            log(f"舞台里状态栏：{status}", "服务正常" in status)

            page.screenshot(path=str(SHOTS / "05-in-stage.png"))

        print("\n【3】控制台错误")
        if console_errors:
            for e in console_errors[:12]:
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
