#!/usr/bin/env python3
"""植物看台 · 前端自检 + 截图。

用真实浏览器跑一遍八个标签页，抓 JS 错误、验证内容渲染、存截图。

用法：
    ~/AI-Hub/.venv/bin/python hub/modules/plant/shot.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8918"
SHOTS = Path("/Users/jiahu/AI-Hub/logs/plant-shots")

TABS = [
    ("garden", "植物花园", ".plant-card"),
    ("today", "今日待办", ".task-item"),
    ("health", "健康观察", ".health-card"),
    ("diary", "成长日记", ".tl-item"),
    ("calendar", "养护日历", ".cal-grid"),
    ("issues", "问题记录", ".issue-item"),
    ("knowledge", "知识卡", ".know-card"),
    ("report", "养花报告", ".report-item"),
]

errors: list[str] = []
console_errors: list[str] = []


def log(msg: str, ok: bool = True) -> None:
    print(f"  {'✅' if ok else '❌'} {msg}")
    if not ok:
        errors.append(msg)


def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        )
        page = browser.new_page(viewport={"width": 1512, "height": 945})
        page.on("pageerror", lambda e: console_errors.append(f"JS 错误：{e}"))
        page.on("console", lambda m: (
            console_errors.append(f"控制台[{m.type}]：{m.text}")
            if m.type == "error" else None))

        print("\n【1】加载首页")
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_timeout(1600)
        log("页面标题：" + page.title(), page.title() == "植物看台 · 贾虎 AI 工作台")

        navs = page.locator("#navTabs .nav-item").count()
        log(f"侧栏渲染 {navs} 个标签页（应为 8）", navs == 8)
        page.screenshot(path=str(SHOTS / "01-植物花园.png"))

        print("\n【2】逐个标签页")
        for i, (tid, name, sel) in enumerate(TABS, start=1):
            page.click(f'[data-tab="{tid}"]')
            page.wait_for_timeout(1100)
            title = page.locator("#viewTitle").inner_text()
            log(f"「{name}」标题正确（{title}）", title == name)
            n = page.locator(sel).count()
            body = page.locator("#content").inner_text()
            if n > 0:
                log(f"「{name}」渲染 {n} 个 {sel}", True)
            else:
                # 空表不是 bug —— 只要有「空状态」提示就算正常
                has_empty = page.locator(".empty, .empty-state, .empty-sec").count() > 0
                log(f"「{name}」暂无数据，有空状态提示", has_empty)
            log(f"「{name}」正文 {len(body)} 字", len(body) > 15)
            page.screenshot(path=str(SHOTS / f"{i+1:02d}-{name}.png"))

        print("\n【3】交互：勾完成待办")
        page.click('[data-tab="today"]')
        page.wait_for_timeout(900)
        before = page.locator('.task-item:not(.done)').count()
        if before:
            page.locator('.task-item:not(.done) .check').first.click()
            page.wait_for_timeout(1500)
            after = page.locator('.task-item:not(.done)').count()
            log(f"勾选后未完成数 {before} → {after}", after < before)
            # 撤销
            page.locator('.task-item.done .check').first.click()
            page.wait_for_timeout(1500)
            back = page.locator('.task-item:not(.done)').count()
            log(f"取消勾选后恢复（{back}）", back == before)
        else:
            log("今天没有待办可勾，跳过", True)
        page.screenshot(path=str(SHOTS / "09-待办交互.png"))

        print("\n【4】交互：打开植物详情")
        page.click('[data-tab="garden"]')
        page.wait_for_timeout(900)
        page.locator(".plant-card").first.click()
        page.wait_for_timeout(1400)
        open_n = page.locator("#detail.open").count()
        log("详情浮层滑出", open_n == 1)
        dtext = page.locator("#detailBody").inner_text()
        log(f"详情内容 {len(dtext)} 字", len(dtext) > 80)
        page.screenshot(path=str(SHOTS / "10-植物详情.png"))
        page.keyboard.press("Escape")
        page.wait_for_timeout(700)
        log("Esc 能关闭详情", page.locator("#detail.open").count() == 0)

        print("\n【5】交互：知识卡搜索")
        page.click('[data-tab="knowledge"]')
        page.wait_for_timeout(900)
        n0 = page.locator(".know-card").count()
        page.fill("#knowSearch", "红蜘蛛")
        page.wait_for_timeout(1400)
        n1 = page.locator(".know-card").count()
        log(f"搜索「红蜘蛛」{n0} → {n1} 条", n1 < n0 and n1 > 0)
        page.screenshot(path=str(SHOTS / "11-知识搜索.png"))

        print("\n【6】交互：录入向导（3 步）")
        page.click('[data-tab="garden"]')
        page.wait_for_timeout(700)
        page.click('[data-act="add-spec"]')
        page.wait_for_timeout(900)
        log("录入向导弹窗打开", page.locator("#modalWrap.open").count() == 1)
        # 第 1 步：拍照 + 住址（住址应自动带上档案里的）
        steps = page.locator(".wiz-steps .wiz-dot").count()
        log(f"向导步骤条 {steps} 步（应为 3）", steps == 3)
        addr_val = page.locator("#wizAddr").input_value() if page.locator("#wizAddr").count() else ""
        log(f"住址自动带入档案（{addr_val[:16]}…）", bool(addr_val))
        page.screenshot(path=str(SHOTS / "12-录入向导-第1步.png"))

        # 走「没有照片，手工填」→ 第 2 步
        page.click('#modalFoot [data-wiz="manual"]')
        page.wait_for_timeout(900)
        log("进入第 2 步（确认品种）", page.locator("#w-name").count() == 1)
        page.fill("#w-name", "龟背竹")
        page.wait_for_timeout(400)
        page.screenshot(path=str(SHOTS / "13-录入向导-第2步.png"))

        # 第 3 步：确认方案（系统算出来）
        page.click('#modalFoot [data-wiz="next"]')
        # 天气查询 + 方案计算可能要几秒。★ 注意：wizRender() 会整块替换
        #   #modalBody 的 innerHTML，所以定位器要在**渲染完成之后**再查，
        #   中途查会拿到 0（不是 bug，是自检脚本的时序问题）。
        try:
            page.wait_for_function(
                """() => !!document.querySelector('#modalBody .plan-card')""",
                timeout=30000)
        except Exception:
            pass
        page.wait_for_timeout(800)
        has_plan = page.locator("#modalBody .plan-card").count() == 1
        log("第 3 步渲染养护方案", has_plan)
        if has_plan:
            # ★ 必须限定在弹窗内：花园页背景里也有 .plan-card，
            #   不限定会撞 Playwright 的 strict mode（匹配到 2 个）。
            plan_txt = page.locator("#modalBody .plan-card").inner_text()
            log(f"方案内容 {len(plan_txt)} 字，含浇水间隔", "天浇" in plan_txt or "浇水" in plan_txt)
            log("方案写明推算依据（怎么算出来的）", "怎么算出来的" in plan_txt)
            # 微调区默认折叠 —— 位置输入框在里面，要展开才看得见
            details = page.locator("#modalBody details.wiz-tweak")
            log("微调区存在（默认折叠）", details.count() == 1)
            if details.count():
                details.locator("summary").click()
                page.wait_for_timeout(400)
            has_loc = page.locator("#modalBody #w-location").count() == 1
            log("有「摆放位置」输入框（常驻，不藏起来）", has_loc)
            if has_loc:
                loc_val = page.locator("#modalBody #w-location").input_value()
                log(f"位置已预填系统建议（{loc_val}）", bool(loc_val))
        page.screenshot(path=str(SHOTS / "14-录入向导-第3步.png"))

        # 取消向导
        page.click('#modalFoot [data-wiz="prev"]')
        page.wait_for_timeout(500)
        page.click('#modalFoot [data-wiz="prev"]')
        page.wait_for_timeout(500)
        page.click('#modalFoot [data-wiz="cancel"]')
        page.wait_for_timeout(600)
        log("向导能取消", page.locator("#modalWrap.open").count() == 0)

        print("\n【7】日历交互：翻月")
        page.click('[data-tab="calendar"]')
        page.wait_for_timeout(1000)
        m0 = page.locator(".cal-title").inner_text()
        page.click('[data-act="cal-next"]')
        page.wait_for_timeout(1300)
        m1 = page.locator(".cal-title").inner_text()
        log(f"翻月 {m0} → {m1}", m0 != m1)
        page.click('[data-act="cal-today"]')
        page.wait_for_timeout(1200)
        log("回到本月", page.locator(".cal-title").inner_text() == m0)

        print("\n【8】v2：品种库 / 栽培方式 / 病虫害 / AI 诊断")
        # 8a. 品种库条数（用户点名要的品种必须在库里）
        n_traits = page.evaluate("async () => (await (await fetch('/api/care/traits')).json()).count")
        log(f"品种库 {n_traits} 个", n_traits >= 105)
        for nm in ("柠檬树", "葡萄", "桂花", "姜", "荆芥", "三角梅"):
            has = page.evaluate(
                "async (n) => (await (await fetch('/api/care/traits')).json())"
                ".items.some(t => t.name === n)", nm)
            log(f"品种库含「{nm}」", bool(has))

        # 8b. 栽培方式：同品种水培/土培参数不同
        cult = page.evaluate("async () => (await (await fetch('/api/care/cultivation')).json())")
        log(f"栽培方式 {len(cult.get('cultivations', []))} 种",
            len(cult.get("cultivations", [])) >= 3)
        log("富贵竹支持水培+土培",
            set(cult.get("support", {}).get("富贵竹", [])) >= {"水培", "土培"})
        w_soil = page.evaluate(
            "async () => (await (await fetch('/api/care/preview', {method:'POST',"
            "headers:{'Content-Type':'application/json'},"
            "body:JSON.stringify({name:'富贵竹',cultivation:'土培'})})).json())"
            ".plan.water_days")
        w_hydro = page.evaluate(
            "async () => (await (await fetch('/api/care/preview', {method:'POST',"
            "headers:{'Content-Type':'application/json'},"
            "body:JSON.stringify({name:'富贵竹',cultivation:'水培'})})).json())"
            ".plan.water_days")
        log(f"富贵竹 土培{w_soil}天 ≠ 水培{w_hydro}天", w_soil != w_hydro)

        # 8c. 病虫害库
        pests = page.evaluate("async () => (await (await fetch('/api/pests')).json())")
        log(f"病虫害 {pests.get('count')} 种", pests.get("count", 0) >= 15)

        # 8d. 症状 → 本地匹配
        m = page.evaluate(
            "async () => (await (await fetch('/api/pests/match', {method:'POST',"
            "headers:{'Content-Type':'application/json'},"
            "body:JSON.stringify({text:'叶背有蛛网和黄点，叶面发白'})})).json())")
        log(f"症状匹配命中 {m.get('count')} 种", m.get("count", 0) >= 1)

        # 8e. 品种库里有「结果类 / 采收类」标记
        lemon = page.evaluate(
            "async () => (await (await fetch('/api/care/preview', {method:'POST',"
            "headers:{'Content-Type':'application/json'},"
            "body:JSON.stringify({name:'柠檬树',cultivation:'土培'})})).json()).plan")
        log("柠檬树标记为结果类", lemon.get("is_fruit") is True)
        log("柠檬树给出授粉建议", bool(lemon.get("pollination")))
        log("柠檬树有生育期", bool(lemon.get("stage_name")))

        print("\n【9】控制台错误")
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
    print(f"截图目录：{SHOTS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
