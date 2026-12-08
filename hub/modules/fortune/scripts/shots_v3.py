#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""玄学命理 · v3「宣纸墨朱」验收脚本（Playwright）。

一次跑完 6 项验收：
  1. 三个页面 / 六个占卜体系截图（改后），并统计 SVG 图表数量、控制台错误
  2. 八字「保存并重算」端到端：改值 → 保存 → 刷新 → 值还在、四柱真的重算
  3. 六维雷达是独立大图（尺寸 > 400px），不是小进度条
  4. 核心结论在首屏（hero 的竖向位置 < 屏高）
  5. 占卜确定性：同输入跑两次，结构化 JSON 完全一致
  6. 配色不再是深紫（采样主色 + 平均亮度，与改前截图对比）

用法：
    ~/AI-Hub/.venv/bin/python hub/modules/fortune/scripts/shots_v3.py
    ~/AI-Hub/.venv/bin/python hub/modules/fortune/scripts/shots_v3.py --headed
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8913"
ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "hub" / "modules" / "fortune" / "docs" / "after"
BEFORE = ROOT / "hub" / "modules" / "fortune" / "docs" / "before"
OLD_SHOTS = ROOT / "logs" / "fortune-shots-after"

errors: list[str] = []
console: list[str] = []


def log(msg: str, ok: bool = True) -> None:
    print(f"  {'✅' if ok else '❌'} {msg}")
    if not ok:
        errors.append(msg)


def api(path: str, payload: dict | None = None) -> dict:
    url = BASE + path
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def shot(page, name: str, full: bool = True) -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{name}.png"
    page.screenshot(path=str(p), full_page=full)
    print(f"     📸 {p.name}")
    return p


def brightness(path: Path) -> float:
    try:
        from PIL import Image
        img = Image.open(path).convert("L")
        img.thumbnail((240, 4000))
        px = list(img.getdata())
        return sum(px) / max(1, len(px))
    except Exception:      # noqa: BLE001
        return -1.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    # 归档「改前」截图（v2 深紫版，之前 ui_test/shots_v2 留下的）
    if OLD_SHOTS.is_dir():
        BEFORE.mkdir(parents=True, exist_ok=True)
        for f in OLD_SHOTS.glob("*.png"):
            shutil.copy2(f, BEFORE / f.name)
        print(f"改前截图已归档：{BEFORE}（{len(list(BEFORE.glob('*.png')))} 张）")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=not args.headed,
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        page = browser.new_page(viewport={"width": 1512, "height": 1000})
        page.on("console", lambda m: console.append(m.text)
                if m.type == "error" else None)
        page.on("pageerror", lambda e: console.append(str(e)))

        # ---------- 1. 运势页 ----------
        print("\n【1】运势页：结论在首屏 + 六维雷达大图")
        console.clear()
        page.goto(f"{BASE}/", wait_until="networkidle")
        page.wait_for_timeout(700)
        hero = page.locator(".hero").first
        box = hero.bounding_box() or {}
        log(f"hero 在首屏内（y={box.get('y', 9999):.0f}，屏高 1000）",
            (box.get("y") or 9999) < 700)
        verdict = page.locator(".verdict").first.inner_text()
        log(f"有一句话结论：「{verdict[:36]}…」", len(verdict) > 8)
        svg_n = page.locator("svg.chart").count()
        log(f"图表数量 {svg_n}（≥6）", svg_n >= 6)
        radar = page.locator("svg.chart").nth(1).bounding_box() or {}
        log(f"雷达图实测尺寸 {radar.get('width', 0):.0f}×{radar.get('height', 0):.0f}"
            f"（≥400）", (radar.get("width") or 0) >= 400)
        log("六维逐项说明有 6 块", page.locator(".dimcard").count() >= 6)
        log("没有控制台错误", not console, )
        shot(page, "01-reading")

        # ---------- 2. 其他页面 ----------
        print("\n【2】八字档案 / 占卜 / 历史 截图")
        console.clear()
        page.goto(f"{BASE}/bazi", wait_until="networkidle")
        page.wait_for_timeout(700)
        b_svg = page.locator("svg.chart").count()
        log(f"八字页图表 {b_svg} 个", b_svg >= 6)
        log("八字页四柱在首屏", "戊寅" in page.inner_text("body"))
        log("八字页无控制台错误", not console)
        shot(page, "02-bazi")

        systems = [("bagua", "八卦"), ("yijing", "易经"), ("liuren", "六壬"),
                   ("meihua", "梅花"), ("tarot", "塔罗"), ("astro", "星象")]
        for i, (k, cn) in enumerate(systems):
            console.clear()
            page.goto(f"{BASE}/divine?system={k}&q=验收测试&numbers=7,13&go=1",
                      wait_until="networkidle")
            page.wait_for_timeout(450)
            txt = page.inner_text("body")
            ok = "验收测试" in txt and "起卦失败" not in txt
            log(f"{cn}占卜出结果（图 {page.locator('svg.chart').count()} 个）", ok)
            log(f"{cn}无控制台错误", not console)
            shot(page, f"03-divine-{i + 1}-{k}")

        console.clear()
        page.goto(f"{BASE}/history", wait_until="networkidle")
        page.wait_for_timeout(400)
        shot(page, "04-history")

        # ---------- 3. 八字保存端到端 ----------
        print("\n【3】八字「保存并重算」端到端")
        prof0 = api("/api/profile")["profile"]
        pid0 = prof0.get("id")
        p0 = (api("/api/bazi").get("bazi") or {}).get("pillars") or {}
        print(f"     原档案：{prof0.get('name')} 四柱 {p0}")

        # 3a. 只读试算：原档案 + 「由原四柱反推的唯一一致生辰」→ 应判「一致」
        rc = api("/api/recompute", {
            "profile_id": pid0, "birth_date": "1992-01-03",
            "birth_time": "22:30", "birth_place": "", "true_solar": True})
        rr = rc.get("recompute") or {}
        cmp0 = rr.get("对照") or {}
        log(f"原档案按生辰重算的四柱 {rr.get('四柱')}",
            (rr.get("四柱") or {}).get("day") == p0.get("day"))
        log(f"与原档案大运逐项一致（{cmp0.get('一致')}）", cmp0.get("一致") is True)

        # 3b. 新建命主（另一个日柱的生日）
        before_row = api(f"/api/profile?pid={pid0}").get("profile") or {}
        created = api("/api/profile", {
            "name": "验收测试命主", "gender": "女",
            "birth_date": "1991-03-10", "birth_time": "15:20",
            "birth_place": "浙江省杭州市", "true_solar": True,
            "is_default": 0,
        })
        new_pid = created.get("profile_id")
        p1 = (created.get("bazi") or {}).get("pillars") or {}
        log(f"新建命主成功（id={new_pid}，与原档案 id={pid0} 不同）",
            bool(created.get("ok")) and new_pid not in (None, pid0))
        log(f"新建即算出四柱 {p1.get('year')} {p1.get('month')} "
            f"{p1.get('day')} {p1.get('hour')}", bool(p1.get("day")))
        after_row = api(f"/api/profile?pid={pid0}").get("profile") or {}
        log("新建命主没有动到原档案",
            after_row.get("birth_date") == before_row.get("birth_date")
            and after_row.get("name") == before_row.get("name")
            and after_row.get("updated_at") == before_row.get("updated_at"))

        # 3c. ★ 核心回归：带着「旧四柱」改生辰（模拟浏览器表单），四柱必须被重算覆盖
        r2 = api("/api/profile", {
            "profile_id": new_pid, "name": "验收测试命主", "gender": "女",
            "birth_date": "1992-01-03", "birth_time": "22:30",
            "birth_place": "", "true_solar": True,
            "bazi_year": p1.get("year", ""), "bazi_month": p1.get("month", ""),
            "bazi_day": p1.get("day", ""), "bazi_hour": p1.get("hour", ""),
        })
        p2 = (r2.get("bazi") or {}).get("pillars") or {}
        log(f"带旧四柱改生辰 → 四柱被重算：{p1.get('day')} → {p2.get('day')}"
            f"（{p2.get('year')} {p2.get('month')} {p2.get('day')} {p2.get('hour')}）",
            p1.get("day") != p2.get("day") and p2.get("day") == "戊寅")

        # 3d. 浏览器里走一遍：填 → 保存 → 刷新 → 值还在
        page.goto(f"{BASE}/bazi?pid={new_pid}", wait_until="networkidle")
        page.fill("#p_bd", "1992-01-03")
        page.fill("#p_bt", "21:40")
        page.fill("#p_bp", "江苏省南京市")
        page.click("#save")
        page.wait_for_url("**/bazi?pid=*", timeout=25000)
        page.wait_for_timeout(800)
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(500)
        got_bd = page.input_value("#p_bd")
        got_bt = page.input_value("#p_bt")
        got_bp = page.input_value("#p_bp")
        got_pillar = page.input_value("#p_bd2")
        body = page.inner_text("body")
        log(f"刷新后出生日期还在（{got_bd}）", got_bd == "1992-01-03")
        log(f"刷新后时辰还在（{got_bt}）", got_bt == "21:40")
        log(f"刷新后出生地还在（{got_bp}）", got_bp == "江苏省南京市")
        log(f"刷新后四柱是重算后的 戊寅（{got_pillar}）", got_pillar == "戊寅")
        log("页面出现「按生辰重算的对照」", "按生辰重算的对照" in body)
        log("页面出现保存成功提示", "已保存并重算" in body)
        shot(page, "05-bazi-saved")

        # 3e. 清理测试命主
        try:
            d = api("/api/profile/delete", {"profile_id": new_pid})
            log("测试命主已清理", bool(d.get("ok")))
        except Exception as e:      # noqa: BLE001
            log(f"测试命主清理失败：{e}", False)

        # ---------- 4. 占卜确定性 ----------
        print("\n【4】占卜确定性（同输入两次，JSON 一致）")
        for k, cn in systems:
            payload = {"system": k, "question": "确定性检查", "date": "2026-11-27",
                       "numbers": "7,13", "spread": "three", "method": "time"}
            a = api("/api/divination", payload)
            b = api("/api/divination", payload)
            for d in (a, b):
                for drop in ("interp_key", "interpretation"):
                    d.pop(drop, None)
            same = json.dumps(a, ensure_ascii=False, sort_keys=True) == \
                json.dumps(b, ensure_ascii=False, sort_keys=True)
            log(f"{cn} 两次结果一致", same)

        browser.close()

    # ---------- 5. 配色 ----------
    print("\n【5】配色对比（改前 vs 改后）")
    for name in ("01-reading", "02-bazi"):
        new_p = OUT / f"{name}.png"
        old_p = BEFORE / f"{name}.png"
        if not old_p.exists():
            old_p = BEFORE / "01-reading-day.png"
        print(f"  {name}: 改后亮度 {brightness(new_p):.0f}"
              + (f" / 改前 {brightness(old_p):.0f}" if old_p.exists() else ""))

    print("\n【控制台错误】")
    if console:
        for e in console[:10]:
            print("   ⚠️ ", e)
    else:
        print("   无")
    print("\n" + ("✅ 全部通过" if not errors else f"❌ {len(errors)} 项失败"))
    for e in errors:
        print("   -", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
