#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""玄学命理 · 配色提亮 + 图表 + 异步解读 的截图脚本。

跑一遍所有页面，验证：
  - 新的配色（不再是「发闷的深紫」）
  - 图表真的渲染出 SVG（数 svg.chart）
  - 异步解读面板出现，且能拿到文案
  - 八字录入表单可用

用法：
    ~/AI-Hub/.venv/bin/python hub/modules/fortune/scripts/shots_v2.py
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8913"
ROOT = Path(__file__).resolve().parents[4]
SHOTS = ROOT / "logs" / "fortune-shots-after"

errors: list[str] = []
console_errors: list[str] = []


def log(msg: str, ok: bool = True) -> None:
    print(f"  {'✅' if ok else '❌'} {msg}")
    if not ok:
        errors.append(msg)


def shot(page, name: str, full: bool = True) -> Path:
    SHOTS.mkdir(parents=True, exist_ok=True)
    p = SHOTS / f"{name}.png"
    page.screenshot(path=str(p), full_page=full)
    print(f"     📸 {p}")
    return p


def brightness(path: Path) -> float:
    """算截图的平均亮度（0–255），用来客观验证「不暗了」。"""
    try:
        from PIL import Image
        img = Image.open(path).convert("L")
        px = list(img.getdata())
        return sum(px) / max(1, len(px))
    except Exception:      # noqa: BLE001
        return -1.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--wait-ai", type=int, default=90,
                    help="等异步解读的秒数上限")
    args = ap.parse_args()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=not args.headed,
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        )
        page = browser.new_page(viewport={"width": 1512, "height": 945})
        page.on("console", lambda m: console_errors.append(m.text)
                if m.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append(str(e)))

        # ---------- 1. 运势页 ----------
        print("\n【1】运势页（含雷达 / 五行环 / 大运曲线）")
        page.goto(f"{BASE}/", wait_until="networkidle")
        n_chart = page.locator("svg.chart").count()
        log(f"图表数量 {n_chart}（雷达+五行环+柱状+日运曲线+大运+流年）", n_chart >= 4)
        log("有异步解读面板", page.locator(".interp").count() >= 1)
        p = shot(page, "01-reading-day")

        # ---------- 2. 季运 ----------
        print("\n【2】季运页")
        page.goto(f"{BASE}/reading?cycle=quarter", wait_until="networkidle")
        log("有六维", page.locator(".dimrow").count() >= 6)
        shot(page, "02-reading-quarter")

        # ---------- 3. 六种占卜 ----------
        print("\n【3】六种占卜")
        for i, (sysk, sysname) in enumerate([
            ("bagua", "八卦"), ("yijing", "易经"), ("liuren", "六壬"),
            ("meihua", "梅花"), ("tarot", "塔罗"), ("astro", "星象"),
        ]):
            page.goto(f"{BASE}/divine?system={sysk}&q=这个月适不适合换工作"
                      f"&numbers=7,13", wait_until="networkidle")
            n = page.locator(".cardpos").count()
            nc = page.locator("svg.chart").count()
            log(f"{sysname}有结果（{n} 块卡片 / {nc} 个图）", n >= 1)
            shot(page, f"03-divine-{i + 1}-{sysk}")

        # ---------- 4. 八字档案 ----------
        print("\n【4】八字档案页（含录入表单 + 图表）")
        page.goto(f"{BASE}/bazi", wait_until="networkidle")
        txt = page.inner_text("body")
        log("含「八字信息录入」", "八字信息录入" in txt)
        log("含出生日期输入框", page.locator("#p_bd").count() == 1)
        log("含出生地输入框", page.locator("#p_bp").count() == 1)
        log("含时辰输入框", page.locator("#p_bt").count() == 1)
        log("含试算按钮", page.locator("#preview").count() == 1)
        nc = page.locator("svg.chart").count()
        log(f"八字页图表数量 {nc}", nc >= 4)
        p2 = shot(page, "04-bazi")

        # ---------- 5. 试算（不保存） ----------
        print("\n【5】八字录入试算（填生辰 → 重算 → 对照原大运）")
        page.fill("#p_bd", "1992-01-03")
        page.fill("#p_bt", "23:00")
        page.fill("#p_bp", "浙江省杭州市")
        page.click("#preview")
        page.wait_for_timeout(1500)
        pv = page.inner_text("#pv")
        log("试算返回四柱", "辛未" in pv or "戊寅" in pv)
        log("试算显示与原档案一致", "一致" in pv)
        log("试算显示真太阳时", "22:5" in pv)
        shot(page, "04b-bazi-recompute")

        # ---------- 6. 历史页 ----------
        print("\n【6】历史推演页")
        page.goto(f"{BASE}/history", wait_until="networkidle")
        log("历史表有数据", "历史推演" in page.inner_text("body"))
        shot(page, "05-history")

        # ---------- 7. 异步解读 ----------
        print("\n【7】异步解读（等后台生成）")
        page.goto(f"{BASE}/divine?system=bagua&q=这个月适不适合换工作&numbers=7,13",
                  wait_until="networkidle")
        t0 = time.time()
        got = ""
        while time.time() - t0 < args.wait_ai:
            el = page.locator(".interp")
            if el.count():
                t = el.first.inner_text()
                if len(t) > 60:
                    got = t
                    break
            page.wait_for_timeout(1500)
        log(f"异步解读在 {time.time() - t0:.0f} 秒内拿到（{len(got)} 字）",
            len(got) > 60)
        if got:
            print("     ---- 解答节选 ----")
            for line in got.split("\n")[:14]:
                print("     ", line)
        shot(page, "07-async-interpretation")

        browser.close()

    # ---------- 亮度对比 ----------
    print("\n【8】配色亮度对比（客观指标）")
    before_dir = ROOT / "logs" / "fortune-shots-before"
    after_dir = SHOTS
    pairs = [("01-reading-day", "01-reading-day"),
             ("04-bazi", "04-bazi"),
             ("03-divine-1-bagua", "03-divine-1-bagua")]
    for b, a in pairs:
        bp = before_dir / f"{b}.png"
        ap = after_dir / f"{a}.png"
        if bp.exists() and ap.exists():
            bb = brightness(bp)
            ab = brightness(ap)
            log(f"{b}: 提亮前 {bb:.1f} → 提亮后 {ab:.1f} "
                f"（{'更亮 ✅' if ab > bb else '没变亮 ❌'}）", ab > bb)

    print("\n—— 控制台错误 ——")
    if console_errors:
        for e in console_errors[:12]:
            print("  ⚠️ ", e)
        errors.append(f"{len(console_errors)} 条控制台错误")
    else:
        print("  无")

    print("\n" + ("✅ 全部通过" if not errors else f"❌ {len(errors)} 项失败"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
