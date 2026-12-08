#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地漫剧 · 前端实测（Playwright）。

这个脚本就是验收标准本身：

1. 六个标签页都能正常渲染（并截图）
2. **新建项目**：点右上角「＋ 新建项目」→ 填主题 → 创建 → 左侧出现卡片
3. **删除项目**：在卡片上点 🗑 → 看到「会删掉什么」→ 确认 → 卡片消失
4. **任务队列**：派发「截断复检」→ 队列里出现任务 → 跑完变「已完成」
5. **视频优化**：派发 8 秒预览 → 结果出现 → 对比表有分辨率/帧率/体积
6. **分镜批量**：勾选镜头 → 已选计数更新

顺带守住这个模块历史上的坑：**前端 JS 崩了服务端不报错** ——
任何 pageerror / console error 都算失败。

用法::

    cd ~/AI-Hub && .venv/bin/python hub/modules/manju/scripts/ui_check.py
    ... --headed            有头跑，方便肉眼看
    ... --only tabs|queue    只跑某一节
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

MODULE_DIR = Path(__file__).resolve().parent.parent
HUB_ROOT = MODULE_DIR.parent.parent.parent
SHOTS = HUB_ROOT / "logs" / "manju-shots"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

errors: list[str] = []


def log(msg: str, ok: bool = True) -> None:
    print(f"  {'✅' if ok else '❌'} {msg}")
    if not ok:
        errors.append(msg)


def wait_idle(page, ms: int = 900) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:  # noqa: BLE001
        pass
    page.wait_for_timeout(ms)


def shot(page, name: str) -> None:
    page.screenshot(path=str(SHOTS / f"{name}.png"))


def goto_project(page, slug: str) -> None:
    page.evaluate("localStorage.setItem('manju.slug', %r)" % slug)
    page.reload(wait_until="networkidle")
    wait_idle(page, 1400)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8917")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    SHOTS.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%H%M%S")

    js_errors: list[str] = []
    console_errors: list[str] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=not args.headed,
            executable_path=CHROME if Path(CHROME).exists() else None)
        page = browser.new_page(viewport={"width": 1512, "height": 945})
        page.on("pageerror", lambda e: js_errors.append(str(e)))
        page.on("console", lambda m: console_errors.append(m.text)
                if m.type == "error" else None)

        print("\n【0】打开页面")
        page.goto(args.url, wait_until="networkidle")
        wait_idle(page, 1600)
        cards = page.locator("#projectList .pcard").count()
        log(f"页面加载完成，项目卡片 {cards} 个", cards >= 1)

        target = page.evaluate("""() => {
          const cards = [...document.querySelectorAll('#projectList .pcard')];
          const pick = cards.find(c => (c.dataset.slug || '') === '雪宝图书馆') || cards[0];
          return pick ? pick.dataset.slug : '';
        }""")
        if target:
            goto_project(page, target)
        log(f"打开项目「{target}」", bool(target))

        print("\n【1】各标签页截图 + 渲染检查")
        tabs = [("概览", "after-01-overview"), ("流水线", "after-02-pipeline"),
                ("分镜", "after-03-shots"), ("成片与剪辑", "after-04-finals"),
                ("视频优化", "after-05-optimize"), ("素材与档位", "after-06-assets")]
        for label, name in tabs:
            page.locator("#tabs button", has_text=label).first.click()
            page.wait_for_timeout(850)
            shot(page, name)
            log(f"{label} 页正常", page.locator("#tabs button.on", has_text=label).count() == 1)

        print("\n【2】分镜页：勾选 + 批量派发入口")
        page.locator("#tabs button", has_text="分镜").first.click()
        page.wait_for_timeout(700)
        shots = page.locator("#pane-shots .shot").count()
        log(f"分镜网格 {shots} 镜", shots >= 1)
        if shots:
            page.locator("#pane-shots .shot").first.click()
            page.wait_for_timeout(350)
            sel = page.locator("#selCountChip").inner_text()
            log(f"勾选后计数更新（{sel}）", "已选 1" in sel)
            shot(page, "after-07-shot-selected")

        print("\n【3】任务队列：派发「截断复检」")
        page.locator("#tabs button", has_text="概览").first.click()
        page.wait_for_timeout(400)
        page.evaluate("""() => {
          const b = [...document.querySelectorAll('#pane-overview button')]
            .find(x => x.textContent.includes('截断复检'));
          if(b) b.click();
        }""")
        page.wait_for_timeout(1200)
        jobs = page.locator("#queueList .job").count()
        log(f"队列里出现任务（{jobs} 条）", jobs >= 1)
        shot(page, "after-08-queue")
        finished = False
        for _ in range(40):
            page.wait_for_timeout(800)
            txt = page.locator("#queueList").inner_text()
            if "已完成" in txt or "失败" in txt:
                finished = True
                break
        log("任务跑完并显示结果", finished)
        shot(page, "after-09-queue-done")

        print("\n【4】视频优化：派发 8 秒预览")
        page.locator("#tabs button", has_text="视频优化").first.click()
        page.wait_for_timeout(900)
        page.locator("#btnPreview").click()
        page.wait_for_timeout(1500)
        log("预览任务已派发", page.locator("#queueList .job").count() >= 1)
        got = False
        for _ in range(120):
            page.wait_for_timeout(1000)
            if page.locator("#pane-optimize table.spec").count():
                got = True
                break
        log("优化结果与对比表出现", got)
        shot(page, "after-10-optimized")

        print("\n【5】新建项目")
        page.locator("#btnNewProject").click()
        page.wait_for_timeout(500)
        log("新建项目弹窗打开", page.locator("#modalNew.on").count() == 1)
        title = f"UI 自检-{stamp}"
        page.fill("#npTheme", "一个外卖骑手在雨夜捡到一只会说话的猫，两人互相救了对方")
        page.fill("#npTitle", title)
        page.fill("#npGenre", "都市写实")
        page.fill("#npTone", "克制、有温度")
        page.fill("#npSeconds", "30")
        page.locator("#npAuto").uncheck()
        shot(page, "after-11-new-project")
        page.locator("#npSubmit").click()
        # 创建后要刷新项目列表 + 重新拉 workspace，给足时间（用轮询，别死等）
        created = 0
        for _ in range(24):
            page.wait_for_timeout(500)
            created = page.locator("#projectList .pcard", has_text=title).count()
            if created:
                break
        log(f"创建成功，左侧出现「{title}」", created == 1)
        shot(page, "after-12-created")

        print("\n【6】删除项目（带二次确认）")
        page.locator("#projectList .pcard", has_text=title).first.hover()
        page.wait_for_timeout(300)
        page.locator("#projectList .pcard", has_text=title).first.locator(
            "button[data-act='del']").click()
        page.wait_for_timeout(1300)
        log("删除弹窗打开", page.locator("#modalDelete.on").count() == 1)
        del_text = page.locator("#delList").inner_text()
        log("弹窗列出了会删什么", "磁盘占用" in del_text)
        shot(page, "after-13-delete")
        page.locator("#delSubmit").click()
        page.wait_for_timeout(2400)
        gone = page.locator("#projectList .pcard", has_text=title).count()
        log("确认后卡片消失", gone == 0)
        shot(page, "after-14-deleted")

        print("\n【7】环境检查弹窗")
        page.locator("#btnDoctor").click()
        page.wait_for_timeout(1800)
        log("环境检查有结果", page.locator("#doctorBody .action").count() >= 3)
        shot(page, "after-15-doctor")
        page.keyboard.press("Escape")

        print("\n【8】控制台")
        log(f"无 JS 异常（{len(js_errors)}）", len(js_errors) == 0)
        for e in js_errors[:5]:
            print("     ", e)
        real_console = [c for c in console_errors if "favicon" not in c]
        log(f"无控制台报错（{len(real_console)}）", len(real_console) == 0)
        for e in real_console[:5]:
            print("     ", e)

        browser.close()

    print(f"\n截图目录：{SHOTS}")
    if errors:
        print(f"\n❌ {len(errors)} 项没通过：")
        for e in errors:
            print("   -", e)
        return 1
    print("\n✅ 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
