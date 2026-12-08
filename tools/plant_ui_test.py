#!/usr/bin/env python3
"""贾虎 AI 工作台 · 植物看台 v2 前端交互自检。

专测这次新加的东西：
    - 首页 AI 顾问大卡片是否置顶、可见
    - 用户档案卡片 / 住址
    - 添加植物表单的智能识别区
    - 卡片删除按钮 + 级联确认框
    - 详情页的编辑按钮

用法：
    ~/AI-Hub/.venv/bin/python tools/plant_ui_test.py
    ~/AI-Hub/.venv/bin/python tools/plant_ui_test.py --headed
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8918"
ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "logs" / "plant-ui-shots"

errors: list[str] = []
console_errors: list[str] = []


def log(msg: str, ok: bool = True) -> None:
    print(f"  {'✅' if ok else '❌'} {msg}")
    if not ok:
        errors.append(msg)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--slow", type=int, default=0)
    args = ap.parse_args()

    SHOTS.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        # 用系统 Chrome（不依赖 playwright 自带浏览器）
        launch_kwargs: dict = {
            "headless": not args.headed,
            "slow_mo": args.slow,
            "args": ["--no-sandbox"],
        }
        try:
            browser = p.chromium.launch(channel="chrome", **launch_kwargs)
        except Exception:
            browser = p.chromium.launch(**launch_kwargs)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.on("console", lambda m: console_errors.append(f"{m.type}: {m.text}")
                if m.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append(f"pageerror: {e}"))

        # ---------- 首页 ----------
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_timeout(1200)

        log("页面标题含「植物看台」", "植物看台" in page.title())

        # ★ AI 顾问大卡片：必须在最上面
        hero = page.locator(".ai-hero")
        log("首页有 AI 顾问大卡片 (.ai-hero)", hero.count() == 1)

        if hero.count():
            box = hero.bounding_box()
            content = page.locator("#content").bounding_box()
            log("AI 顾问卡片在内容区顶部（y 更小）",
                box and content and box["y"] < content["y"] + 40,
                )
            log("AI 顾问卡片够大（高度 > 150px）", box and box["height"] > 150)
            log("有输入框 #heroInput", page.locator("#heroInput").count() == 1)
            log("有「问一下」按钮", page.locator('[data-act="hero-ask"]').count() == 1)
            log("有快捷问题按钮", page.locator('[data-act="hero-quick"]').count() >= 3)
            log("有植物上下文下拉", page.locator("#heroSpec").count() == 1)
            # AI 顾问应该在统计卡和植物网格之前
            order = page.evaluate("""() => {
                const c = document.querySelector('#content');
                const kids = Array.from(c.children);
                const iHero = kids.findIndex(n => n.classList.contains('ai-hero'));
                const iStat = kids.findIndex(n => n.classList.contains('stat-row'));
                const iGrid = kids.findIndex(n => n.classList.contains('grid'));
                return {iHero, iStat, iGrid};
            }""")
            log("AI 顾问排在统计卡和植物网格之前",
                order["iHero"] >= 0 and order["iHero"] < order["iStat"]
                and order["iHero"] < order["iGrid"])

        # 用户档案卡片
        log("有用户档案卡片 (.profile-card)",
            page.locator(".profile-card").count() == 1)
        log("档案卡片显示住址",
            "杭州市西湖区文三路" in (page.locator(".profile-card").inner_text()
                                    if page.locator(".profile-card").count() else ""))

        # 天气
        weather_txt = page.locator(".ai-hero-weather").inner_text() \
            if page.locator(".ai-hero-weather").count() else ""
        log(f"AI 顾问卡片显示天气（{weather_txt.strip()[:40]}）",
            "℃" in weather_txt)

        page.screenshot(path=str(SHOTS / "01-garden-hero.png"), full_page=False)

        # ---------- 快速提问 ----------
        if page.locator('[data-act="hero-quick"]').count():
            page.locator('[data-act="hero-quick"]').first.click()
            page.wait_for_timeout(1500)
            log("点快捷问题后出现加载态或回答",
                page.locator(".ai-hero-answer").count() > 0)
            page.wait_for_timeout(45000)
            ans = page.locator(".ai-hero-answer").inner_text() \
                if page.locator(".ai-hero-answer").count() else ""
            log(f"AI 顾问返回了回答（{len(ans)} 字）", len(ans) > 40)
            page.screenshot(path=str(SHOTS / "02-hero-answer.png"))

        # ---------- 添加植物表单 ----------
        page.locator('[data-act="add-spec"]').click()
        page.wait_for_timeout(700)
        log("打开「添加植物」弹窗", page.locator("#modalWrap.open").count() == 1)
        log("表单有智能识别区 (.smart-zone)",
            page.locator(".smart-zone").count() == 1)
        log("表单有照片上传 (#f-photo-file)",
            page.locator("#f-photo-file").count() == 1)
        log("表单有住址字段 (#f-address)",
            page.locator("#f-address").count() == 1)
        log("表单有「智能识别」按钮",
            page.locator('[data-act="smart-recognize"]').count() == 1)
        log("表单有施肥周期字段 (#f-fert)",
            page.locator("#f-fert").count() == 1)
        page.screenshot(path=str(SHOTS / "03-add-form.png"))

        # ---------- 真实跑一次智能识别 ----------
        img = ROOT / "data" / "plant" / "uploads" / "74942_97859.png"
        if img.exists():
            page.set_input_files("#f-photo-file", str(img))
            page.locator('[data-act="smart-recognize"]').click()
            page.wait_for_timeout(2000)
            log("识别中显示加载态",
                page.locator(".smart-busy").count() > 0)
            page.wait_for_timeout(60000)
            txt = page.locator("#smartResult").inner_text() \
                if page.locator("#smartResult").count() else ""
            log(f"识别返回结果（{len(txt)} 字）", len(txt) > 30)
            log("识别出植物名「龟背竹」", "龟背竹" in txt)
            log("识别出学名 Monstera", "Monstera" in txt)
            log("显示当地天气", "℃" in txt)
            page.screenshot(path=str(SHOTS / "04-smart-result.png"))

            # 自动填进表单
            if page.locator('[data-act="smart-apply"]').count():
                page.locator('[data-act="smart-apply"]').click()
                page.wait_for_timeout(500)
                nm = page.locator("#f-name").input_value()
                wt = page.locator("#f-water").input_value()
                ft = page.locator("#f-fert").input_value()
                log(f"「填进表单」把名称填成「{nm}」", nm == "龟背竹")
                log(f"浇水周期填成 {wt} 天", wt not in ("", "7"))
                log(f"施肥周期填成 {ft} 天", ft not in ("", "0"))
                page.screenshot(path=str(SHOTS / "05-smart-applied.png"))
        else:
            log(f"测试图片不存在：{img}", False)

        # ---------- 取消 ----------
        page.locator('#modalFoot [data-dlg="cancel"]').click()
        page.wait_for_timeout(500)

        # ---------- 卡片删除按钮 + 级联确认 ----------
        page.reload(wait_until="networkidle")
        page.wait_for_timeout(1200)
        cards = page.locator(".plant-card")
        log(f"花园里有 {cards.count()} 张植物卡片", cards.count() > 0)

        if cards.count():
            del_btn = cards.first.locator(".card-del")
            log("卡片上有删除按钮 (.card-del)", del_btn.count() == 1)
            del_btn.click()
            page.wait_for_timeout(900)
            log("点删除弹出确认框", page.locator("#modalWrap.open").count() == 1)
            dtext = page.locator("#modalBody").inner_text()
            log(f"确认框有级联影响提示（{dtext.strip()[:24]}…）",
                "一并删除" in dtext or "影响" in dtext)
            page.screenshot(path=str(SHOTS / "06-delete-confirm.png"))
            page.locator('#modalFoot [data-dlg="cancel"]').click()
            page.wait_for_timeout(400)
            # 关掉可能残留的遮罩
            page.evaluate("""() => {
                document.querySelector('#mask')?.classList.remove('open');
                document.querySelector('#modalWrap')?.classList.remove('open');
            }""")
            page.wait_for_timeout(300)

        # ---------- 详情页编辑按钮 ----------
        if cards.count():
            cards.first.click()
            page.wait_for_timeout(1200)
            log("详情浮层打开", page.locator("#detail.open").count() == 1)
            log("详情里有编辑按钮",
                page.locator('#detailBody [data-act="edit-spec"]').count() == 1)
            log("详情里有删除按钮",
                page.locator('#detailBody [data-act="d-del-spec"]').count() == 1)
            page.screenshot(path=str(SHOTS / "07-detail.png"))
            page.locator("#detailClose").click()
            page.wait_for_timeout(400)

        # ---------- 档案编辑 ----------
        page.locator('[data-act="edit-profile"]').click()
        page.wait_for_timeout(700)
        log("档案弹窗打开", page.locator("#modalWrap.open").count() == 1)
        log("档案有住址字段", page.locator("#p-address").count() == 1)
        page.screenshot(path=str(SHOTS / "08-profile.png"))
        page.locator('#modalFoot [data-dlg="cancel"]').click()
        page.wait_for_timeout(400)

        # ---------- 其他标签页没被搞坏 ----------
        for tab, name in (("today", "今日待办"), ("knowledge", "知识卡"),
                          ("report", "养花报告")):
            page.locator(f'[data-tab="{tab}"]').click()
            page.wait_for_timeout(900)
            body = page.locator("#content").inner_text()
            log(f"「{name}」标签页正常渲染", len(body) > 30)

        browser.close()

    print()
    if console_errors:
        print("控制台 JS 错误：")
        for e in console_errors[:12]:
            print("   ", e)
    else:
        print("✅ 没有控制台 JS 错误")

    print()
    if errors:
        print(f"❌ {len(errors)} 项失败：")
        for e in errors:
            print("   -", e)
        return 1
    print("✅ 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
