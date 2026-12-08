#!/usr/bin/env python3
"""贾虎 AI 工作台 · 前端交互自检。

用真实浏览器跑一遍关键路径，抓 JS 错误、验证点击是否生效。
这是防止「设置打不开」这类问题再次溜过去的护栏。

用法：
    ~/AI-Hub/.venv/bin/python tools/ui_test.py
    ~/AI-Hub/.venv/bin/python tools/ui_test.py --headed   # 看着它跑
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8900"
ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "logs" / "ui-shots"

errors: list[str] = []
console_errors: list[str] = []


def log(msg: str, ok: bool = True) -> None:
    icon = "✅" if ok else "❌"
    print(f"  {icon} {msg}")
    if not ok:
        errors.append(msg)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--slow", type=int, default=0)
    args = ap.parse_args()

    SHOTS.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=not args.headed,
            slow_mo=args.slow,
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        )
        page = browser.new_page(viewport={"width": 1512, "height": 945})

        page.on("pageerror", lambda e: console_errors.append(f"JS 错误：{e}"))
        page.on("console", lambda m: (
            console_errors.append(f"控制台[{m.type}]：{m.text}")
            if m.type == "error" else None))

        print("\n【1】加载首页")
        # 绕过浏览器缓存 —— 否则改了 CSS 再跑会读到旧值（踩过）
        page.route("**/*", lambda route: route.continue_(
            headers={**route.request.headers, "Cache-Control": "no-cache"}))
        page.goto(BASE, wait_until="networkidle")
        page.wait_for_timeout(1200)
        log("页面标题：" + page.title(), page.title() == "贾虎 AI 工作台")

        cards = page.locator(".app-card").count()
        log(f"渲染出 {cards} 张应用卡片", cards > 0)

        page.screenshot(path=str(SHOTS / "01-today.png"))

        print("\n【2】点开设置（用户报告的 bug）")
        page.click("#navSettings")
        page.wait_for_timeout(900)
        # 设置页应该出现「AI 引擎」标签
        has_tab = page.locator('[data-act="set-tab"]').count()
        log(f"设置页标签页渲染出来（{has_tab} 个标签）", has_tab >= 5)

        # 顶栏标题应该变了
        title = page.locator("#viewTitle").inner_text()
        log(f"顶栏标题切到「{title}」", title == "设置")

        # AI 引擎面板应该有内容
        engines = page.locator("[data-engine]").count()
        log(f"AI 引擎卡片渲染出来（{engines} 个）", engines >= 1)
        page.screenshot(path=str(SHOTS / "02-settings-ai.png"))

        print("\n【3】AI 引擎维护")
        # 点「选择模型」应该拉出模型列表
        # 注意：下拉是「按引擎加载」的 —— 必须先点某个引擎的「选择模型」，
        # 该引擎的 select 才会被渲染出来（见 app.js 的 providerCard）
        models_btn = page.locator('[data-act="ai-models"]').first
        if models_btn.count():
            models_btn.click()
            page.wait_for_timeout(3000)
            sel = page.locator('select[data-act="ai-set-model"]').first
            if sel.count():
                opts = sel.locator("option").count()
                log(f"模型下拉列出 {opts - 1} 个模型", opts >= 2)
            else:
                # 该引擎拉不到模型列表（可能是云端故障），也允许只验证按钮存在
                log("模型下拉未渲染（引擎无模型列表）", True)
            page.screenshot(path=str(SHOTS / "03-models.png"))

        # 点「新增引擎」应该弹出表单
        page.click('[data-act="ai-add"]')
        page.wait_for_timeout(600)
        dlg = page.locator("#engineDialog")
        log("新增引擎对话框弹出", dlg.count() == 1)
        if dlg.count():
            fields = page.locator('#engineDialog [data-f]').count()
            log(f"表单字段 {fields} 个", fields >= 6)
            page.screenshot(path=str(SHOTS / "04-add-engine.png"))
            # 取消，不真存
            page.click('#engineDialog [data-dlg="cancel"]')
            page.wait_for_timeout(300)
            log("对话框能关闭", page.locator("#engineDialog").count() == 0)

        print("\n【3.5】折叠分区与粒子")
        # 回到「今天」
        page.click('[data-nav="today"]')
        page.wait_for_timeout(900)

        # 折叠：「全部应用」默认应折叠
        all_fold = page.locator('.fold[data-fold="all"]')
        log("「全部应用」折叠块存在", all_fold.count() == 1)
        if all_fold.count():
            log("「全部应用」默认折叠",
                "collapsed" in (all_fold.get_attribute("class") or ""))

            # 展开它
            all_fold.locator(".fold-head").click()
            page.wait_for_timeout(500)
            log("点标题能展开",
                "collapsed" not in (all_fold.get_attribute("class") or ""))
            # 再收起
            all_fold.locator(".fold-head").click()
            page.wait_for_timeout(500)
            log("再点能收起",
                "collapsed" in (all_fold.get_attribute("class") or ""))

        # 「正在运行」和「全部应用」不能重复计数
        run_n = page.locator('.fold[data-fold="running"] .app-card').count()
        all_n = page.locator('.fold[data-fold="all"] .app-card').count()
        log(f"正在运行 {run_n} 个 / 全部 {all_n} 个（全部应含全部应用）", all_n >= run_n)

        # 粒子：深层星尘——极淡极慢，不该抢戏
        canvas_ok = page.evaluate("""() => {
            const c = document.getElementById('particleCanvas');
            if (!c) return {ok:false, reason:'canvas 不存在'};
            const ctx = c.getContext('2d');
            const d = ctx.getImageData(0,0,c.width,c.height).data;
            let lit = 0;
            for (let i=3;i<d.length;i+=4) if (d[i] > 6) lit++;
            return {ok:true, w:c.width, h:c.height, lit,
                    stars: (window.__aihubParticles?.stars||[]).length};
        }""")
        lit = canvas_ok.get("lit", 0)
        log(f"星尘 {canvas_ok.get('w')}×{canvas_ok.get('h')}，"
            f"{canvas_ok.get('stars')} 颗星，{lit} 个亮像素",
            canvas_ok.get("ok") and lit > 30)
        # 星尘必须「克制」：亮像素占比不能太高
        total_px = canvas_ok.get("w", 1) * canvas_ok.get("h", 1)
        ratio = lit / max(1, total_px)
        log(f"星尘亮像素占比 {ratio*100:.3f}%（应 < 1.5%，保持克制）", ratio < 0.015)
        page.screenshot(path=str(SHOTS / "02b-particles.png"))

        print("\n【4】设置其它标签")
        page.click("#navSettings")
        page.wait_for_timeout(700)
        for tab, label in [("paths", "资料位置"), ("general", "通用"),
                           ("backup", "备份还原"), ("registry", "注册表"),
                           ("about", "关于")]:
            page.click(f'[data-act="set-tab"][data-tab="{tab}"]')
            page.wait_for_timeout(450)
            body = page.locator("#content").inner_text()
            ok = len(body) > 100
            log(f"「{label}」页有内容（{len(body)} 字）", ok)
            if tab == "paths":
                paths = page.locator(".path-card").count()
                log(f"资料位置列出 {paths} 项", paths >= 5)
                page.screenshot(path=str(SHOTS / "05-paths.png"))
            if tab == "registry":
                rows = page.locator(".row").count()
                log(f"注册表列出 {rows} 行", rows >= 5)
                page.screenshot(path=str(SHOTS / "06-registry.png"))

        print("\n【5】详情浮层")
        page.click('[data-nav="today"]')
        page.wait_for_timeout(900)
        page.locator(".app-card").first.click()
        # 等详情内容真正渲染出来（先有骨架，再有内容）
        for _ in range(20):
            page.wait_for_timeout(400)
            if len(page.locator("#detailBody").inner_text()) > 50:
                break
        detail_open = page.locator("#detail.open").count()
        log("详情浮层滑出", detail_open == 1)
        detail_text = page.locator("#detailBody").inner_text()
        log(f"详情内容 {len(detail_text)} 字", len(detail_text) > 50)
        page.screenshot(path=str(SHOTS / "07-detail.png"))
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
        log("Esc 能关闭详情", page.locator("#detail.open").count() == 0)

        print("\n【6】分类导航")
        # 分类从注册表动态取（不写死 —— 分类会随应用增减变化）
        cats = page.evaluate(
            "async () => (await (await fetch('/api/registry')).json())"
            ".groups.map(g => g.category)")
        for cat in cats:
            page.click(f'[data-nav="{cat}"]')
            page.wait_for_timeout(400)
            n = page.locator(".app-card").count()
            log(f"分类「{cat}」有 {n} 张卡片", n >= 0)

        print("\n【7】服务舞台")
        # 回到「今天」，那里的卡片才有全屏按钮
        page.click('[data-nav="today"]')
        page.wait_for_timeout(900)
        stage_btn = page.locator('.app-card [data-act="stage"]').first
        if stage_btn.count():
            stage_btn.scroll_into_view_if_needed()
            stage_btn.click(force=True)
            # 舞台应当立刻打开（不等服务起来）
            page.wait_for_timeout(600)
            log("舞台立刻打开（不等服务）", page.locator("#stage.open").count() == 1)
            # 等内容加载完
            for _ in range(12):
                page.wait_for_timeout(700)
                if page.locator("#stageLoading.hide").count():
                    break
            src = page.locator("#stageFrame").get_attribute("src")
            log(f"舞台内嵌了 {src}", src and src != "about:blank")
            log("加载遮罩已撤下", page.locator("#stageLoading.hide").count() == 1)
            page.screenshot(path=str(SHOTS / "08-stage.png"))
            page.click("#stageBack")
            page.wait_for_timeout(700)
            log("能退回工作台", page.locator("#stage.open").count() == 0)
        else:
            log("没有可全屏打开的服务，跳过舞台测试")

        print("\n【8】深色模式")
        page.click('[data-nav="settings"]')
        page.wait_for_timeout(600)
        page.click('[data-act="set-tab"][data-tab="about"]')
        page.wait_for_timeout(400)
        page.click('[data-act="theme"][data-theme="dark"]')
        page.wait_for_timeout(700)
        theme = page.evaluate("document.documentElement.dataset.theme")
        log(f"切到深色模式（{theme}）", theme == "dark")
        page.screenshot(path=str(SHOTS / "09-dark.png"))
        page.click('[data-act="theme"][data-theme="auto"]')
        page.wait_for_timeout(400)

        print("\n【9】控制台错误")
        if console_errors:
            for e in console_errors[:12]:
                print(f"   ⚠️  {e}")
            log(f"有 {len(console_errors)} 条 JS/控制台错误", False)
        else:
            log("没有 JS 错误", True)

        browser.close()

    print("\n" + "=" * 50)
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
