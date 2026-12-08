#!/usr/bin/env python3
"""贾虎 AI 工作台 · 本地生图 · 角色管理 UI 自检 + 截图。

跑一遍角色管理的真实交互（选角色 → 看详情 → 开录入表单 → 设主参考 → 删除确认），
顺便把关键界面截图落到 logs/ui-shots/。

用法：
    ~/AI-Hub/.venv/bin/python tools/shoot_charmanage.py [--port 8916]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "logs" / "ui-shots"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8916)
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    SHOTS.mkdir(parents=True, exist_ok=True)
    base = f"http://127.0.0.1:{args.port}"
    made: list[Path] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        )
        page = browser.new_page(viewport={"width": 1680, "height": 1000},
                                device_scale_factor=2)
        errors: list[str] = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))

        page.goto(base, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_function(
            "() => document.querySelector('#mgList')"
            " && document.querySelector('#mgList').children.length > 0",
            timeout=60000,
        )
        page.wait_for_timeout(1200)

        # --- 1) 角色管理页 ---
        page.click('nav.tabs button[data-pane="charmanage"]')
        page.wait_for_timeout(2500)
        out = SHOTS / "imagegen-charmanage.png"
        page.screenshot(path=str(out))
        made.append(out)
        print(f"📸 角色管理 → {out}")

        # --- 2) 详情面板（点第一张卡的「详情」）---
        page.click('#mgList .char button[data-act="detail"]')
        page.wait_for_timeout(1600)
        detail = page.inner_text("#mgDetail")
        assert "角色 id" in detail, f"详情面板没内容：{detail[:120]}"
        print(f"✅ 详情面板有内容（{len(detail)} 字）")
        out = SHOTS / "imagegen-charmanage-detail.png"
        page.screenshot(path=str(out))
        made.append(out)
        print(f"📸 角色详情 → {out}")

        # --- 3) 录入新角色表单 ---
        page.click("#btnNewChar")
        page.wait_for_timeout(700)
        page.fill("#fName", "示例 · 小李")
        page.select_option("#fGender", "male")
        page.fill("#fDesc", "28 岁中国男性，建筑设计师")
        page.fill("#fFace", "his jaw is angular, his chin slightly broad, narrow calm eyes")
        page.click("#fAdvBox summary")      # 高级参数默认折叠，先展开再填
        page.wait_for_timeout(300)
        page.fill("#fLocks", "短黑发\n偏方脸型")
        page.fill("#fOutfits", "工装外套 | wearing a dark olive work jacket")
        page.wait_for_timeout(500)
        out = SHOTS / "imagegen-charmanage-form.png"
        page.screenshot(path=str(out))
        made.append(out)
        print(f"📸 录入表单 → {out}")

        # --- 4) 删除确认弹层（用真实角色，只看弹层不确认）---
        page.click('#mgList .char button[data-act="detail"]')
        page.wait_for_timeout(1200)
        page.click("#btnDelChar")
        page.wait_for_timeout(800)
        if page.query_selector(".modal.on"):
            txt = page.inner_text(".modal .box")
            print(f"✅ 删除二次确认弹层：{txt.strip()[:90]}…")
            out = SHOTS / "imagegen-charmanage-delete.png"
            page.screenshot(path=str(out))
            made.append(out)
            print(f"📸 删除确认 → {out}")
            page.click('.modal [data-x="no"]')
            page.wait_for_timeout(400)
        else:
            print("⚠️ 删除确认弹层没出现")

        # --- 5) 专人专图页（参考图可选中）---
        page.click('nav.tabs button[data-pane="character"]')
        page.wait_for_timeout(2200)
        refs = page.query_selector_all("#refList .ref")
        print(f"✅ 专人专图参考图 {len(refs)} 张")
        if len(refs) > 1:
            refs[1].click()
            page.wait_for_timeout(500)
            print(f"✅ 参考图可选中：{page.inner_text('#refSelInfo')}")
        out = SHOTS / "imagegen-character.png"
        page.screenshot(path=str(out))
        made.append(out)
        print(f"📸 专人专图 → {out}")

        if errors:
            print(f"\n⚠️ 控制台报错 {len(errors)} 条：")
            for e in errors[:8]:
                print("   ", e[:200])
        else:
            print("\n✅ 无控制台报错")

        browser.close()

    print(f"\n共 {len(made)} 张")
    return 0


if __name__ == "__main__":
    sys.exit(main())
