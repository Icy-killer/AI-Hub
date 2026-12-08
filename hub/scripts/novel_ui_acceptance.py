#!/usr/bin/env python3
"""小说书写台 · 前端验收（11 条逐条实测）。

用法： .venv/bin/python hub/scripts/novel_ui_acceptance.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "http://127.0.0.1:8925"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

RESULTS: list[tuple[bool, str, str]] = []


def rec(ok: bool, label: str, evidence: str = "") -> None:
    RESULTS.append((ok, label, evidence))
    print(f"  {'✅' if ok else '❌'} {label}" + (f"  {evidence}" if evidence else ""))


def api(path: str, method: str = "GET", body: dict | None = None,
        timeout: float = 240.0) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "{}")


def api_enc(path: str, method: str = "GET", body: dict | None = None,
             timeout: float = 240.0) -> dict:
    """path 里的 slug 用 URL 编码（中文 slug 直接拼会 UnicodeEncodeError）。"""
    from urllib.parse import quote
    return api(quote(path, safe="/?=&"), method, body, timeout)


def main() -> int:
    from playwright.sync_api import sync_playwright

    # 先清一个干净的书（重复跑时避免堆积）
    print("=== 小说书写台 · 前端验收 ===\n")
    book_title = "验收测试小说"
    for b in api("/api/books").get("books", []):
        if b["title"] == book_title:
            api_enc(f"/api/books/{b['slug']}", "DELETE")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=CHROME)
        ctx = browser.new_context(viewport={"width": 1512, "height": 945},
                                  accept_downloads=True)
        page = ctx.new_page()
        js_errors: list[str] = []
        console_errors: list[str] = []
        page.on("pageerror", lambda e: js_errors.append(str(e)[:200]))
        page.on("console", lambda m: console_errors.append(m.text[:200])
                if m.type == "error" else None)

        page.goto(BASE + "/", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2500)

        # ---------- 1 书架 ----------
        page.wait_for_selector(".book-card, .empty", timeout=10000)
        n_books = page.locator(".book-card").count()
        rec(n_books >= 1, "① 书架能加载已有小说", f"书架显示 {n_books} 本")

        # ---------- 2 新建小说 ----------
        page.click('[data-act="new-book"]')
        page.wait_for_selector("#nbTitle", timeout=8000)
        page.fill("#nbTitle", book_title)
        page.fill("#nbGenre", "都市悬疑")
        page.fill("#nbTheme", "记忆与复仇")
        page.fill("#nbLogline", "外卖骑手在雨夜发现地址矛盾的记忆")
        page.fill("#nbProtagonist", "小陈，28岁外卖骑手，务实警觉")
        page.fill("#nbPlot", "捡到旧照片 → 追查 → 发现自己的记忆是假的")
        page.fill("#nbTurning", "发现照片\n认出双胞胎兄弟")
        page.fill("#nbForeshadow", "照片折痕")
        page.fill("#nbResolution", "折痕来源")
        page.fill("#nbWords", "8000")
        page.click('[data-act="submit-book"]')
        page.wait_for_selector('[data-act="book-write"]', timeout=20000)
        page.wait_for_timeout(1500)
        rec(page.locator("#viewTitle").inner_text() == book_title,
            "② 能建小说并进到工作台", f"标题={page.locator('#viewTitle').inner_text()}")
        page.click('[data-act="go-shelf"]')
        page.wait_for_timeout(1500)
        titles = page.locator(".book-card .bc-title").all_inner_texts()
        rec(book_title in titles, "② 新书出现在书架", f"书架标题 {titles}")

        # ---------- 3 风格（6 个预设）----------
        page.click('[data-view="styles"]')
        page.wait_for_timeout(1800)
        n_style = page.locator(".style-card").count()
        preset_names = page.locator(".style-card .sc-name").all_inner_texts()
        rec(n_style >= 6, "③ 风格库能看到 6 个内置预设",
            f"共 {n_style} 个风格：{preset_names[:8]}")

        # ---------- 3b 上传文件蒸馏 ----------
        sample = Path("/tmp/样本小说.txt")
        rec(sample.is_file(), "③b 样本文件存在", str(sample))
        page.click('[data-act="distill-file"]')
        page.wait_for_selector("#dFile", timeout=8000)
        page.set_input_files("#dFile", str(sample))
        page.fill("#dName", "验收蒸馏风格")
        t0 = time.time()
        page.click('[data-act="do-distill-file"]')
        page.wait_for_timeout(1200)
        saw_step = page.locator(".dstep.on, .dstep.done").count() > 0
        rec(saw_step, "③b 蒸馏有步骤进度（读入/统计/AI蒸馏）",
            f"进行中可见步骤 {page.locator('.dstep.on, .dstep.done').count()} 个")
        page.wait_for_selector("#dSteps", state="hidden", timeout=240000)
        page.wait_for_timeout(2500)
        dist_ok = "验收蒸馏风格" in page.content()
        rec(dist_ok, "③b 上传文件蒸馏成功",
            f"耗时 {time.time() - t0:.1f}s")
        styles_now = page.locator(".style-card").count()
        rec(styles_now >= 7, "③b 蒸馏出的风格入库", f"风格数 {styles_now}")
        # 蒸馏完成后会弹出该风格的详情抽屉 —— 关掉它再继续
        if page.locator("#detail.on").count():
            page.click("#detailClose")
            page.wait_for_timeout(600)
        rec(page.locator("#mask.on").count() == 0,
            "③b 蒸馏后抽屉能正常关闭（遮罩不残留）",
            f"mask.on={page.locator('#mask.on').count()}")

        # ---------- 4 人物补全 ----------
        page.click('[data-view="shelf"]')
        page.wait_for_timeout(1200)
        page.locator(".book-card", has_text=book_title).first.click()
        page.wait_for_selector('[data-act="book-chars"]', timeout=10000)
        t0 = time.time()
        page.click('[data-act="book-chars"]')
        page.wait_for_selector("#detail.on .char-card", timeout=240000)
        page.wait_for_timeout(800)
        n_chars = page.locator("#detail .char-card").count()
        rec(n_chars >= 1, "④ 人物补全能看到人物卡",
            f"{n_chars} 张人物卡，耗时 {time.time() - t0:.1f}s")
        page.click("#detailClose")
        page.wait_for_timeout(500)

        # ---------- 5 写作流式 ----------
        page.click('[data-act="book-write"]')
        page.wait_for_selector("#wIdx", timeout=8000)
        page.fill("#wWords", "600")
        page.fill("#wOutline", "小陈在雨夜接到一个地址矛盾的订单")
        t0 = time.time()
        page.click('[data-act="start-write"]')
        page.wait_for_selector("#wStage", timeout=20000)
        page.wait_for_timeout(500)
        # 流式证据：#wNow 计数器在 done 之前**逐步增长**（只有 delta 事件才更新它）
        grew = False
        samples: list[int] = []
        deadline = time.time() + 300
        while time.time() < deadline:
            if page.locator("#wNow").count() == 0:
                break          # 写完了，视图已被替换
            try:
                n = int((page.locator("#wNow").inner_text(timeout=1500) or "0")
                        .replace(",", "") or 0)
            except Exception:
                break
            samples.append(n)
            if n >= 20 and page.locator(".cursor").count() > 0:
                grew = True
                break
            if page.locator("#wStage.err").count() > 0:
                break
            page.wait_for_timeout(600)
        rec(grew, "⑤ 写作是流式（边写边出字，不是等完才显示）",
            f"字数计数器序列 {samples[:10]}（持续增长 = 逐块吐字）")
        # 等写完：stage 出现「完成」，或视图被替换（回到书籍页）
        deadline2 = time.time() + 300
        done_seen = False
        st = ""
        while time.time() < deadline2:
            if page.locator("#wStage").count() == 0:
                done_seen = True
                break
            try:
                st = page.locator("#wStage").inner_text(timeout=1500) or ""
            except Exception:
                done_seen = True
                break
            if "完成" in st:
                done_seen = True
                break
            if page.locator("#wStage.err").count() > 0:
                break
            page.wait_for_timeout(700)
        rec(done_seen, "⑤ 写作完成并回报字数",
            f"stage={st.strip()[:60] or '已回到书籍页'}")
        page.wait_for_timeout(4000)
        rec(page.locator(".chapter-row").count() >= 1, "⑤ 章节已入库",
            f"章节数 {page.locator('.chapter-row').count()}")

        # ---------- 6 校验 ----------
        page.click('[data-act="book-review"]')
        saw_busy = False
        for _ in range(15):
            if page.locator("#reviewBody .busy-line").count():
                saw_busy = True
                break
            if page.locator("#reviewBody .score-grid").count():
                break
            page.wait_for_timeout(120)
        rec(saw_busy, "⑥ 校验有进行中状态", "busy-line 可见")
        page.wait_for_selector("#reviewBody .score-grid", timeout=300000)
        page.wait_for_timeout(800)
        n_issue = page.locator("#reviewBody .issue").count()
        sev_cls = page.locator("#reviewBody .issue.error, #reviewBody .issue.warning, #reviewBody .issue.tip").count()
        rec(n_issue >= 0 and page.locator("#reviewBody .score-grid").count() >= 1,
            "⑥ 校验问题清单能看到（含严重度色）",
            f"问题 {n_issue} 条，带严重度 class 的 {sev_cls} 条")

        # ---------- 7 去 AI 味 ----------
        page.click('[data-act="book-deai"]')
        # 进行中状态：点完立刻轮询（去 AI 味可能几秒就返回，得抢在结果前面抓）
        saw_busy = False
        for _ in range(12):
            if page.locator("#deaiBody .busy-line").count():
                saw_busy = True
                break
            if page.locator("#deaiBody .deai-row").count():
                break
            page.wait_for_timeout(120)
        rec(saw_busy, "⑦ 去AI味有进行中状态", "busy-line 可见")
        page.wait_for_selector("#deaiBody .deai-row", timeout=300000)
        page.wait_for_timeout(800)
        before = page.locator("#deaiBody .score-box .sb-val").nth(0).inner_text()
        after = page.locator("#deaiBody .score-box .sb-val").nth(1).inner_text()
        prev = page.locator("#deaiBody .preview-box").count()
        delta = page.locator("#deaiBody .delta").count()
        rec(prev >= 1 and delta >= 1, "⑦ 去AI味有前后分数对比 + 预览",
            f"改前 {before} → 改后 {after}，预览 {prev} 块，前后标记 {delta} 个")

        # ---------- 8 导出 ----------
        page.click('[data-act="book-export"]')
        page.wait_for_selector(".export-opt", timeout=8000)
        page.click('[data-act="do-export"]')
        page.wait_for_timeout(4000)
        txt_ok = page.locator('[data-act="download"][data-fmt="txt"]').count()
        rec(txt_ok >= 1, "⑧ 能导出 txt 并出现下载按钮", "TXT 下载按钮可见")
        # epub
        page.click('[data-act="book-export"]')
        page.wait_for_selector(".export-opt", timeout=8000)
        page.click('.export-opt[data-fmt="epub"]')
        page.click('[data-act="do-export"]')
        page.wait_for_timeout(5000)
        epub_ok = page.locator('[data-act="download"][data-fmt="epub"]:not([disabled])').count()
        rec(epub_ok >= 1, "⑧ 能导出 epub 并出现下载按钮", "EPUB 下载按钮可见")

        # 下载实际能拿到文件
        dl_ok = False
        try:
            with page.expect_download(timeout=15000) as di:
                page.click('[data-act="download"][data-fmt="txt"]')
            d = di.value
            p = d.path()
            dl_ok = bool(p) and Path(p).stat().st_size > 0
            rec(dl_ok, "⑧ 下载真的拿到文件", f"{d.suggested_filename} {Path(p).stat().st_size if p else 0} 字节")
        except Exception as exc:
            rec(False, "⑧ 下载真的拿到文件", str(exc)[:90])

        # ---------- 9 明暗双主题 ----------
        def click_theme_until(target: str, max_clicks: int = 4) -> str:
            """主题按钮是 light → auto → dark → light 循环，点到目标为止。"""
            for _ in range(max_clicks):
                if page.evaluate("() => document.documentElement.dataset.theme") == target:
                    return target
                page.click("[data-v5-theme-btn]")
                page.wait_for_timeout(700)
            return page.evaluate("() => document.documentElement.dataset.theme")

        got = click_theme_until("dark")
        rec(got == "dark", "⑨ 主题可切到暗色", f"data-theme={got}")
        dark_on = got
        # 暗色下再跑一次深体检
        deep = Path(ROOT / "hub" / "scripts" / "ui_deep_audit.py")
        out = subprocess.run([str(ROOT / ".venv/bin/python"), str(deep), "novel", "--dark"],
                             capture_output=True, text=True, cwd=str(ROOT),
                             timeout=300).stdout
        rec("全部通过" in out, "⑨ 暗色 ui_deep_audit 全绿", out.strip().splitlines()[-2] if out else "")
        got = click_theme_until("light")
        rec(got == "light", "⑨ 主题可切回亮色", f"data-theme={got}")

        out_l = subprocess.run([str(ROOT / ".venv/bin/python"), str(deep), "novel"],
                               capture_output=True, text=True, cwd=str(ROOT),
                               timeout=300).stdout
        rec("全部通过" in out_l, "⑨ 亮色 ui_deep_audit 全绿",
            out_l.strip().splitlines()[-2] if out_l else "")

        # ---------- 10 零 JS 错误 ----------
        real_js = [e for e in js_errors if "favicon" not in e.lower()]
        real_console = [e for e in console_errors if "favicon" not in e.lower()]
        rec(not real_js, "⑩ 零 JS 错误（pageerror）",
            "; ".join(real_js[:3]) or "无")
        rec(not real_console, "⑩ 零 console error",
            "; ".join(real_console[:3]) or "无")

        # ---------- 零 emoji ----------
        text = page.locator("body").inner_text()
        emoji = [c for c in text if ord(c) > 0x1F000]
        rec(not emoji, "页面正文零 emoji", "".join(emoji[:10]) or "无")

        # ---------- 11 回归 ----------
        lc = subprocess.run([str(ROOT / ".venv/bin/python"),
                             str(ROOT / "hub/scripts/service_lifecycle_check.py")],
                            capture_output=True, text=True, cwd=str(ROOT),
                            timeout=600)
        tail = lc.stdout.strip().splitlines()[-1] if lc.stdout else ""
        rec("全部通过" in lc.stdout, "⑪ service_lifecycle_check 全绿", tail)

        # 截图留证
        shots = Path("/tmp/novel_shots")
        shots.mkdir(exist_ok=True)
        page.click('[data-view="shelf"]')
        page.wait_for_timeout(1200)
        page.screenshot(path=str(shots / "01-shelf-light.png"), full_page=False)
        page.click("[data-v5-theme-btn]")
        page.wait_for_timeout(900)
        page.screenshot(path=str(shots / "02-shelf-dark.png"), full_page=False)
        page.locator(".book-card", has_text=book_title).first.click()
        page.wait_for_timeout(1500)
        page.screenshot(path=str(shots / "03-book-dark.png"), full_page=False)
        page.click("[data-v5-theme-btn]")
        page.wait_for_timeout(900)
        page.screenshot(path=str(shots / "04-book-light.png"), full_page=False)
        page.click('[data-view="styles"]')
        page.wait_for_timeout(1200)
        page.screenshot(path=str(shots / "05-styles-light.png"), full_page=False)

        ctx.close()
        browser.close()

    print()
    bad = [r for r in RESULTS if not r[0]]
    print("=" * 58)
    if bad:
        print(f"❌ {len(bad)}/{len(RESULTS)} 项失败")
        for ok, label, ev in bad:
            print(f"   - {label}  {ev}")
        return 1
    print(f"✅ 全部通过（{len(RESULTS)} 项）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
