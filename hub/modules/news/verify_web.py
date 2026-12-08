#!/usr/bin/env python3
"""新闻讯息 · 浏览器实测核验。

用 Playwright 打开真实服务地址，逐张确认配图**真的加载出来了**
（`naturalWidth > 0`），并截图留证。

用法：
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.verify_web --base http://127.0.0.1:8912
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "hub.modules.news"

from hub.modules.news import paths   # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
A3_W = 1585          # 与 render.PAPER_W / CSS .page 一致
A3_H = 1120          # 与 render.PAGE_H / CSS .page 一致


def _wait_images(page, timeout_ms: int = 20000) -> None:
    """等所有配图真正解码完成（`naturalWidth > 0`）。"""
    try:
        page.wait_for_function(
            """() => Array.from(document.querySelectorAll('img')).every(
                 i => i.complete && (i.naturalWidth > 0 || i.dataset.broken === '1'))""",
            timeout=timeout_ms)
    except Exception:                   # noqa: BLE001
        pass


def _probe(page) -> dict:
    return page.evaluate("""() => {
      const imgs = Array.from(document.querySelectorAll('img'));
      const pages = Array.from(document.querySelectorAll('section.page'));
      const items = Array.from(document.querySelectorAll('.item'));
      return {
        imgCount: imgs.length,
        imgs: imgs.map(i => ({
          src: i.getAttribute('src'),
          naturalWidth: i.naturalWidth,
          naturalHeight: i.naturalHeight,
          complete: i.complete,
          display: getComputedStyle(i).display,
          rect: {w: Math.round(i.getBoundingClientRect().width),
                 h: Math.round(i.getBoundingClientRect().height)},
        })),
        pageCount: pages.length,
        paperW: pages[0] ? Math.round(pages[0].getBoundingClientRect().width) : 0,
        paperH: pages[0] ? Math.round(pages[0].getBoundingClientRect().height) : 0,
        colCounts: pages.map(p => p.querySelectorAll('.pcol').length),
        overflows: pages.map(p => p.scrollHeight - p.clientHeight),
        itemsWithSrc: items.filter(i => i.querySelector('.src')).length,
        hasSrcIndex: document.body.innerText.includes('来源索引'),
        secheads: Array.from(document.querySelectorAll('.sechead h2')).map(h => h.innerText),
        items: document.querySelectorAll('.item').length,
        ranks: document.querySelectorAll('.rank').length,
        emptySecs: document.querySelectorAll('.empty-sec').length,
        missingFigs: document.querySelectorAll('.fig-missing').length,
        toolbar: !!document.querySelector('.toolbar'),
        textLen: document.body.innerText.length,
        title: document.title,
      };
    }""")


def main() -> int:
    ap = argparse.ArgumentParser(description="新闻讯息 · 浏览器实测")
    ap.add_argument("--base", default="http://127.0.0.1:8912")
    ap.add_argument("--out", default=str(paths.SHOTS_DIR))
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if Path(CHROME).exists():
            kwargs["executable_path"] = CHROME
        browser = pw.chromium.launch(**kwargs)
        ctx = browser.new_context(
            device_scale_factor=2, viewport={"width": A3_W, "height": A3_H},
            locale="zh-CN")
        page = ctx.new_page()

        failures: list[str] = []

        # ── ① 首页（= 当期报纸）──
        print("=== ① 首页 / （当期报纸）===")
        resp = page.goto(args.base + "/", wait_until="networkidle", timeout=60000)
        print(f"  HTTP {resp.status if resp else 0}")
        _wait_images(page)
        page.wait_for_timeout(1200)
        p = _probe(page)
        shot1 = out_dir / "web-home-newspaper.png"
        page.screenshot(path=str(shot1), full_page=True)
        print(f"  截图 {shot1}")
        print(f"  标题 {p['title']}  共 {p['pageCount']} 版 · "
              f"单页 {p['paperW']}×{p['paperH']}px")
        print(f"  每版栏数 {p['colCounts']} · 溢出 {p['overflows']}")
        print(f"  栏目 {p['secheads']}")
        print(f"  稿条 {p['items']} 条 · 热榜 {p['ranks']} 条 · 空栏 {p['emptySecs']}")
        print(f"  工具条 {'有' if p['toolbar'] else '无'}")

        if p["paperW"] and abs(p["paperW"] - A3_W) > 3:
            failures.append(f"纸面宽度 {p['paperW']} ≠ {A3_W}")
        if p["pageCount"] < 2:
            failures.append(f"只有 {p['pageCount']} 版（应多版分页）")
        if any(c != 3 for c in p["colCounts"][1:]):
            failures.append(f"内版不是 3 栏：{p['colCounts']}")
        if any(o > 2 for o in p["overflows"]):
            failures.append(f"有版面溢出：{p['overflows']}")
        if p["items"] < 20:
            failures.append(f"稿条只有 {p['items']} 条")
        if p["itemsWithSrc"] < p["items"]:
            failures.append(f"{p['items'] - p['itemsWithSrc']} 条稿子没有来源链接")
        if p["hasSrcIndex"]:
            failures.append("报纸里仍有「来源索引」")

        print(f"  配图 {p['imgCount']} 张：")
        for im in p["imgs"]:
            ok = im["naturalWidth"] > 0
            print(f"    {'✅' if ok else '❌'} {im['src']}  "
                  f"{im['naturalWidth']}×{im['naturalHeight']}px  "
                  f"渲染 {im['rect']['w']}×{im['rect']['h']}")
            if not ok:
                failures.append(f"配图未加载：{im['src']}")
        if p["imgCount"] < 6:
            failures.append(f"配图只有 {p['imgCount']} 张（要求 ≥ 6）")
        if p["missingFigs"]:
            failures.append(f"有 {p['missingFigs']} 张配图走到了兜底占位")

        # ── ② 历史期数页 ──
        print("\n=== ② 历史期数页 /history ===")
        resp = page.goto(args.base + "/history", wait_until="networkidle", timeout=60000)
        print(f"  HTTP {resp.status if resp else 0}")
        page.wait_for_timeout(900)
        cards = page.evaluate("""() => Array.from(
            document.querySelectorAll('.h-card')).map(c => ({
              href: c.getAttribute('href'),
              text: c.innerText.replace(/\\n/g, ' | '),
              img: (() => {const i = c.querySelector('img');
                        return i ? {src: i.getAttribute('src'),
                                    nw: i.naturalWidth} : null;})(),
            }))""")
        shot2 = out_dir / "web-history.png"
        page.screenshot(path=str(shot2), full_page=True)
        print(f"  截图 {shot2}")
        print(f"  期数卡片 {len(cards)} 张")
        for c in cards:
            th = (f"缩略图 {c['img']['src']} "
                  f"{'已加载' if c['img']['nw'] > 0 else '未加载'}"
                  if c["img"] else "无缩略图")
            print(f"    · {c['href']}  {c['text'][:70]}  [{th}]")
        if not cards:
            failures.append("历史页没有期数卡片")

        # ── ③ 某一期报纸 ──
        print("\n=== ③ 某一期报纸 /report/<date> ===")
        if cards:
            href = cards[0]["href"]
            resp = page.goto(args.base + href, wait_until="networkidle", timeout=60000)
            print(f"  HTTP {resp.status if resp else 0}  {href}")
            _wait_images(page)
            page.wait_for_timeout(900)
            p3 = _probe(page)
            shot3 = out_dir / "web-report.png"
            page.screenshot(path=str(shot3), full_page=True)
            print(f"  截图 {shot3}")
            print(f"  纸面 {p3['paperW']}px · 稿条 {p3['items']} · "
                  f"配图 {p3['imgCount']}")
            if resp and resp.status != 200:
                failures.append(f"{href} HTTP {resp.status}")
            if p3["paperW"] and abs(p3["paperW"] - A3_W) > 3:
                failures.append(f"{href} 纸面宽度 {p3['paperW']}")
            if p3["pageCount"] < 2:
                failures.append(f"{href} 只有 {p3['pageCount']} 版")

        browser.close()

    print("\n=== 结论 ===")
    if failures:
        for f in failures:
            print(f"  ❌ {f}")
        return 1
    print("  ✅ 全部通过：首页即报纸、历史页有期数、配图全部加载成功")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
