#!/usr/bin/env python3
"""贾虎 AI 工作台 · 本地生图 · 标签页 UI 截图。

给模块的四个标签页各截一张图，落到 logs/ui-shots/imagegen-*.png。

用法：
    ~/AI-Hub/.venv/bin/python tools/shoot_imagegen.py [--port 8916]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "logs" / "ui-shots"

TABS = [
    ("t2i", "文生图"),
    ("character", "专人专图"),
    ("charmanage", "角色管理"),
    ("inpaint", "修图"),
    ("workflow", "工作流"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8916)
    ap.add_argument("--wait", type=float, default=3.5)
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    SHOTS.mkdir(parents=True, exist_ok=True)
    base = f"http://127.0.0.1:{args.port}"

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        )
        page = browser.new_page(viewport={"width": 1680, "height": 1000},
                                device_scale_factor=2)
        page.goto(base, wait_until="domcontentloaded", timeout=60000)

        # 等首屏数据到位（模型盘点要扫盘 + 调 /object_info，可能要几十秒）
        try:
            page.wait_for_function(
                "() => { const s=document.querySelector('#modelStats');"
                " return s && s.textContent.trim().length > 0; }",
                timeout=180000,
            )
        except Exception as e:      # noqa: BLE001
            print(f"⚠️ 等模型统计超时：{e}")
        page.wait_for_timeout(2500)

        made: list[Path] = []
        for tab, name in TABS:
            btn = page.query_selector(f'nav.tabs button[data-pane="{tab}"]')
            if btn:
                btn.click()
                page.wait_for_timeout(2600)
                # 确认真的切过去了（pane.on）
                page.wait_for_function(
                    f"() => document.querySelector('#pane-{tab}')"
                    f".classList.contains('on')", timeout=15000)
                page.wait_for_timeout(900)
            out = SHOTS / f"imagegen-{tab}.png"
            page.screenshot(path=str(out), full_page=False)
            made.append(out)
            print(f"📸 {name:<8} → {out}")

        browser.close()

    print(f"\n共 {len(made)} 张")
    return 0


if __name__ == "__main__":
    sys.exit(main())
