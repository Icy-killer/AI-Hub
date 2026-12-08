"""外部纪要导入 · UI 实测（Playwright）。

跑法：.venv/bin/python hub/scripts/_verify_recap_ui.py
"""
import json
import sys
import time

from playwright.sync_api import sync_playwright

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
URL_OK = ("https://r.qq.com/wetype/voicerecorder?share_token="
          "shr-39fG2ndalMnCt7nbodRzJkrU1psJroBlkkJb4hIlH9FB4TW7G7WON92Thwca9b2zt"
          "UJBvKWbSrHA5AYz0A0GR7Ag1FASKb80W1DHlIhB0RRV")
BASE = "http://127.0.0.1:8911"


def main():
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=CHROME, headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = browser.new_context(viewport={"width": 1500, "height": 950})
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(
            "[console.%s] %s" % (m.type, m.text)) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append("[pageerror] %s" % e))

        print("=" * 68)
        print("U1 · 打开纪要库页")
        page.goto(BASE + "/?pane=lib", wait_until="networkidle")
        page.wait_for_timeout(1200)
        print("  导入面板可见:", page.locator("#impUrl").is_visible())
        print("  面板标题:", page.locator(".impbox .imphd").inner_text().strip())

        print("=" * 68)
        print("U2 · 解析预览（真实链接）")
        page.fill("#impUrl", URL_OK)
        page.click("#impParse")
        page.wait_for_selector("#impResult:not(.hidden)", timeout=60000)
        page.wait_for_timeout(500)
        print("  标题:", page.locator("#impTitle").inner_text())
        print("  元信息:", page.locator("#impMeta").inner_text())
        print("  摘要:", page.locator("#impSummary").inner_text()[:70])
        print("  待办条数:", page.locator("#impTodoCnt").inner_text())
        print("  决策条数:", page.locator("#impDecCnt").inner_text())
        print("  时间节点:", page.locator("#impTlCnt").inner_text())
        print("  责任人:", page.locator("#impOwners").inner_text().replace("\n", " "))
        rows = page.locator(".improw .itxt")
        print("  待办首条:", rows.nth(0).inner_text())
        page.screenshot(path="/tmp/imp_preview.png", full_page=False)

        print("=" * 68)
        print("U3 · 取消勾选后导入")
        n = page.locator(".impck[data-kind='todo']").count()
        for i in range(min(3, n)):
            page.locator(".impck[data-kind='todo']").nth(i).uncheck()
        print("  已取消勾选 3 条待办（剩 %d 条勾选）"
              % page.locator(".impck[data-kind='todo']:checked").count())
        page.click("#impDo")
        page.wait_for_timeout(4000)
        print("  结果提示:", page.locator("#impErr").inner_text().strip()
              or "（无错误）")

        print("=" * 68)
        print("U4 · 纪要库列表里能看到")
        page.click('.tab[data-pane="lib"]')
        page.wait_for_timeout(1200)
        body = page.locator("#minsBody").inner_text()
        print("  列表含导入纪要:", "Q1 电商专供新品上市纪要" in body)

        print("=" * 68)
        print("U5 · 失效链接 / 非微信链接的提示")
        for label, u in [("失效链接",
                          "https://r.qq.com/wetype/voicerecorder?share_token=shr-DEADBEEF00"),
                         ("非微信链接", "https://example.feishu.cn/docx/abcdef123")]:
            page.fill("#impUrl", u)
            page.click("#impParse")
            page.wait_for_timeout(3500)
            vis = page.locator("#impErr").is_visible()
            print("  %-8s 错误框可见=%s 文案=%s"
                  % (label, vis, page.locator("#impErr").inner_text().strip()))
            page.screenshot(path="/tmp/imp_err_%s.png" % label)

        print("=" * 68)
        print("U6 · 明暗两套主题截图")
        for theme, suffix in (("light", "light"), ("dark", "dark")):
            page.goto(BASE + "/?pane=lib", wait_until="networkidle")
            page.wait_for_timeout(800)
            page.fill("#impUrl", URL_OK)
            page.click("#impParse")
            page.wait_for_selector("#impResult:not(.hidden)", timeout=60000)
            page.wait_for_timeout(600)
            if theme == "dark":
                page.click("[data-v5-theme-btn]")
                page.wait_for_timeout(900)
            page.screenshot(path="/tmp/imp_%s.png" % suffix)
            print("  %s 截图完成" % theme)

        print("=" * 68)
        print("JS 错误: %d 条" % len(errors))
        for e in errors[:20]:
            print("  ", e)
        browser.close()


if __name__ == "__main__":
    main()
