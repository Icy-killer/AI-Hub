"""文档美化 · UI 全流程走查（Playwright）。

用法：
    ~/AI-Hub/.venv/bin/python hub/modules/docbeautify/uitest.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

CHROME = os.path.expanduser(
    "~/Library/Caches/ms-playwright/chromium-1187/chrome-mac/"
    "Chromium.app/Contents/MacOS/Chromium")
OUT = Path("/tmp/dbtest/ui")
OUT.mkdir(parents=True, exist_ok=True)
BASE = "http://127.0.0.1:8924"
TEST_FILE = "/tmp/dbtest/real_test.pptx"


def main() -> int:
    from playwright.sync_api import sync_playwright
    errors: list[str] = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=CHROME)
        pg = b.new_page(viewport={"width": 1440, "height": 900})
        pg.on("console", lambda m: errors.append(m.text)
              if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append("PAGEERROR: " + str(e)))

        pg.goto(BASE, wait_until="networkidle", timeout=30000)
        pg.wait_for_timeout(800)

        # ---- 1. 上传 ----
        pg.set_input_files("#fileInput", TEST_FILE)
        pg.wait_for_timeout(400)
        pg.click("#btnUpload")
        pg.wait_for_selector("#btnNextStyle", timeout=60000)
        pg.wait_for_timeout(600)
        pg.screenshot(path=str(OUT / "01-upload.png"))
        print("✓ 上传解析")

        # ---- 2. 风格 ----
        pg.click("#btnNextStyle")
        pg.wait_for_timeout(600)
        pg.click('[data-style="tech"]')
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(OUT / "02-style.png"))
        print("✓ 选风格")

        # ---- 3. 汇报对象 ----
        pg.click("#btnNextAud")
        pg.wait_for_timeout(600)
        pg.click('[data-aud="peer"]')
        pg.wait_for_timeout(400)
        pg.screenshot(path=str(OUT / "03-audience.png"))
        print("✓ 选汇报对象（平级 → 甘特图）")

        # ---- 4. 生成 ----
        pg.click("#btnGenerate")
        pg.wait_for_selector("#btnToInspect", timeout=180000)
        pg.wait_for_timeout(1200)
        pg.screenshot(path=str(OUT / "04-result.png"), full_page=True)
        print("✓ 生成结果")

        # ---- 5. AI 检验 ----
        pg.click("#btnToInspect")
        pg.wait_for_timeout(600)
        pg.click("#btnInspect")
        pg.wait_for_selector(".db-review", timeout=300000)
        pg.wait_for_timeout(1500)
        pg.screenshot(path=str(OUT / "05-inspect.png"), full_page=True)
        print("✓ AI 检验")

        # ---- 6. 反 AI 味 ----
        pg.click('[data-view="anti"]')
        pg.wait_for_timeout(600)
        pg.click("#btnAntiSample")
        pg.wait_for_timeout(300)
        pg.click("#btnAntiCheck")
        pg.wait_for_selector("#antiResult .db-score", timeout=120000)
        pg.wait_for_timeout(900)
        pg.screenshot(path=str(OUT / "06-anti.png"), full_page=True)
        print("✓ 反 AI 味")

        # ---- 7. 历史 ----
        pg.click('[data-view="history"]')
        pg.wait_for_timeout(1500)
        pg.screenshot(path=str(OUT / "07-history.png"))
        print("✓ 历史")

        # ---- 8. 亮色主题 ----
        pg.click('[data-v5-theme-btn]')
        pg.wait_for_timeout(900)
        pg.click('[data-view="upload"]')
        pg.wait_for_timeout(700)
        pg.screenshot(path=str(OUT / "08-light.png"))
        print("✓ 亮色主题")

        b.close()
    print("\nJS 错误：", errors[:8] if errors else "无")
    print("截图目录：", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
