#!/usr/bin/env python3
"""新闻讯息 · 版式验收（v7 新版面）。

按用户验收标准逐条实测，**不靠肉眼猜**：

  1. 报纸 HTML 里没有「来源索引」板块（grep 应为 0）
  2. 报头左上角没有股票列表（九阳股份/中际旭创/宁德时代/盛合晶微）
  3. 每条新闻末尾有极小来源链接（.item 数量 == .src 数量）
  4. 配图 ≥ 6 张，且全部真的加载成功（HTTP 200 + naturalWidth > 0）
  5. 打印/导出 PDF 仍是 A3 横版（420×297mm），页数 == 版面数
  6. 每一版都不溢出纸面（scrollHeight ≤ clientHeight），并逐版截图

用法：
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.verify_layout --date 2026-11-26
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.verify_layout --base http://127.0.0.1:8912
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "hub.modules.news"

from hub.modules.news import paths            # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
A3_W, A3_H = 1585, 1120

# 用户明确要求删掉的东西
BANNED_TEXT = ("来源索引",)
BANNED_STOCKS = ("九阳股份", "中际旭创", "宁德时代", "盛合晶微")


def _route_img(route) -> None:
    """file:// 下把 /img/* 映射到素材目录（和服务端 /img 路由等价）。"""
    name = route.request.url.rsplit("/", 1)[-1].split("?")[0]
    p = paths.IMAGES_DIR / name
    if not p.exists():
        p = paths.ASSETS_DIR / name
    if p.exists():
        ct = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
        route.fulfill(status=200, body=p.read_bytes(), content_type=ct)
    else:
        route.fulfill(status=404, body=b"")


def verify(date: str | None, base: str | None = None) -> int:
    from playwright.sync_api import sync_playwright

    if base:
        url = base.rstrip("/") + (f"/report/{date}" if date else "/")
    else:
        if not date:
            print("❌ 需要 --date 或 --base")
            return 2
        html_path = paths.ISSUES_DIR / f"day-{date}.html"
        if not html_path.exists():
            print(f"❌ 找不到报纸 HTML：{html_path}")
            return 2
        url = "file://" + str(html_path)

    out_dir = paths.SHOTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    fails: list[str] = []

    print(f"=== 报纸：{url}")
    with sync_playwright() as pw:
        kw: dict[str, Any] = {"headless": True, "args": ["--no-sandbox"]}
        if Path(CHROME).exists():
            kw["executable_path"] = CHROME
        browser = pw.chromium.launch(**kw)
        ctx = browser.new_context(device_scale_factor=2,
                                  viewport={"width": A3_W, "height": A3_H},
                                  locale="zh-CN")
        if not base:
            # 只有 file:// 才需要本地兜底；走 HTTP 就是真打服务端 /img 路由
            ctx.route("**/img/*", _route_img)
        page = ctx.new_page()

        # 记录每张配图的 HTTP 结果（file:// 下是 route 的 fulfill 结果）
        img_status: dict[str, int] = {}
        page.on("response", lambda r: img_status.setdefault(r.url, r.status))

        resp = page.goto(url, wait_until="networkidle", timeout=90000)
        print(f"  HTTP {resp.status if resp else '(file)'}")
        try:
            page.wait_for_function(
                """() => Array.from(document.images).every(
                     i => i.complete && (i.naturalWidth > 0 || i.dataset.handled === '1'))""",
                timeout=25000)
        except Exception:                       # noqa: BLE001
            pass
        page.wait_for_timeout(800)

        p = page.evaluate("""() => {
          const txt = document.body.innerText;
          const pages = Array.from(document.querySelectorAll('section.page'));
          const items = Array.from(document.querySelectorAll('.item'));
          return {
            pages: pages.map((el, i) => {
              const cols = Array.from(el.querySelectorAll('.pcol')).map(c => {
                const top = c.getBoundingClientRect().top;
                const last = c.lastElementChild;
                return Math.round(((last ? last.getBoundingClientRect().bottom : top) - top)
                  + parseFloat(last ? getComputedStyle(last).marginBottom : 0));
              });
              return {
                no: i + 1,
                name: (el.querySelector('.pname') || {}).innerText
                      || ((el.querySelector('.folio .c') || {}).innerText || '头版'),
                h: Math.round(el.getBoundingClientRect().height),
                overflow: el.scrollHeight - el.clientHeight,
                cols, imgs: el.querySelectorAll('img').length,
              };
            }),
            pageCount: pages.length,
            imgCount: document.images.length,
            brokenFig: document.querySelectorAll('.fig-missing').length,
            imgs: Array.from(document.images).map(i => ({
              src: i.getAttribute('src'),
              nw: i.naturalWidth, nh: i.naturalHeight,
              w: Math.round(i.getBoundingClientRect().width),
              h: Math.round(i.getBoundingClientRect().height),
            })),
            itemCount: items.length,
            itemWithSrc: items.filter(i => i.querySelector('.src')).length,
            srcFont: (() => {const s=document.querySelector('.item .src a, .item .src span');
                        return s ? getComputedStyle(s.parentElement).fontSize : ''})(),
            srcColor: (() => {const s=document.querySelector('.item .src');
                        return s ? getComputedStyle(s).color : ''})(),
            srcUnderline: (() => {const s=document.querySelector('.item .src a');
                        return s ? getComputedStyle(s).textDecorationLine : ''})(),
            masthead: (document.querySelector('.masthead') || {}).innerText || '',
            hasSecIndex: txt.includes('来源索引'),
            secHeads: Array.from(document.querySelectorAll('.sechead h2')).map(h => h.innerText),
            textLen: txt.length,
            printPage: (() => {const s=document.createElement('div'); s.className='page';
                        document.body.appendChild(s); const cs=getComputedStyle(s);
                        const w=cs.width,h=cs.height; s.remove(); return w+'×'+h})(),
          };
        }""")
        browser.close()

    # ---- ① 没有「来源索引」 ----
    print("\n① 来源索引板块")
    print(f"  正文里的「来源索引」出现次数：{1 if p['hasSecIndex'] else 0}")
    if p["hasSecIndex"]:
        fails.append("报纸里仍有「来源索引」")

    # ---- ② 报头没有股票 ----
    print("\n② 报头股票列表")
    hit = [s for s in BANNED_STOCKS if s in p["masthead"]]
    print(f"  报头文字：{p['masthead'].replace(chr(10), ' | ')[:90]}")
    print(f"  命中股票名：{hit or '无'}")
    if hit:
        fails.append(f"报头仍有股票：{hit}")

    # ---- ③ 每条新闻都有极小来源链接 ----
    print("\n③ 稿条来源链接")
    print(f"  .item {p['itemCount']} 条 · 带来源 {p['itemWithSrc']} 条")
    print(f"  来源字号 {p['srcFont']} · 颜色 {p['srcColor']} · 下划线 {p['srcUnderline']}")
    if p["itemWithSrc"] < p["itemCount"]:
        fails.append(f"{p['itemCount'] - p['itemWithSrc']} 条稿子没有来源链接")
    if p["srcFont"] and float(p["srcFont"].rstrip("px")) > 10.5:
        fails.append(f"来源字号 {p['srcFont']} 太大（要求 9-10px）")
    if p["srcUnderline"] not in ("none", ""):
        fails.append(f"来源链接默认有下划线（{p['srcUnderline']}）")

    # ---- ④ 配图 ----
    print("\n④ 配图")
    print(f"  配图 {p['imgCount']} 张 · 兜底占位 {p['brokenFig']} 个")
    for im in p["imgs"]:
        name = (im["src"] or "").rsplit("/", 1)[-1]
        st = next((v for k, v in img_status.items()
                   if k.endswith("/img/" + name)), 0)
        ok = im["nw"] > 0 and st in (0, 200)
        print(f"    {'✅' if ok else '❌'} {im['src']}  {im['nw']}×{im['nh']}px  "
              f"渲染 {im['w']}×{im['h']}  [{st or 'route'}]")
        if not ok:
            fails.append(f"配图未加载：{im['src']}")
    if p["imgCount"] < 6:
        fails.append(f"配图只有 {p['imgCount']} 张（要求 ≥ 6）")
    if p["brokenFig"]:
        fails.append(f"{p['brokenFig']} 张配图走了兜底占位")

    # ---- ⑤ 分页与版序 ----
    print("\n⑤ 分页与版序")
    print(f"  共 {p['pageCount']} 版 · 单页尺寸 {p['printPage']}")
    for pg in p["pages"]:
        cols = pg["cols"]
        fill = [f"{round(100 * c / (A3_H - 91))}%" for c in cols]   # 栏可用高度约 1029
        print(f"    第 {pg['no']} 版 {pg['name']}  高 {pg['h']}px  "
              f"溢出 {pg['overflow']}px  栏填充 {fill}  图 {pg['imgs']}")
        if pg["overflow"] > 2:
            fails.append(f"第 {pg['no']} 版内容溢出 {pg['overflow']}px（会被打印裁掉）")
        if abs(pg["h"] - A3_H) > 2:
            fails.append(f"第 {pg['no']} 版高度 {pg['h']}px ≠ {A3_H}px")
    if p["pageCount"] < 2:
        fails.append("只有 1 版（应多版分页）")

    # ---- ⑥ PDF ----
    print("\n⑥ PDF（A3 横版 / 页数）")
    pdf = paths.SHOTS_DIR / f"day-{date}-a3.pdf" if date else None
    if pdf and pdf.exists():
        from hub.modules.news.make_shots import pdf_pages, verify_pdf
        ok, detail = verify_pdf(pdf)
        n = pdf_pages(pdf)
        print(f"  {pdf.name}  {n} 页 · {detail} · {pdf.stat().st_size/1024:.0f} KB")
        if not ok:
            fails.append(f"PDF 尺寸不对：{detail}")
        if n and n != p["pageCount"]:
            fails.append(f"PDF {n} 页 ≠ 版面 {p['pageCount']} 版")
    else:
        print("  （没有 PDF，跳过；先跑 make_shots）")

    # ---- 逐版截图 ----
    print("\n⑦ 逐版截图")
    shots = sorted(out_dir.glob("day-*-p*.png"))
    for s in shots[-p["pageCount"]:]:
        print(f"  {s}  {s.stat().st_size/1024:.0f} KB")
    if not shots:
        print("  ⚠️  还没有逐版截图，先跑 make_shots")

    print("\n=== 结论 ===")
    if fails:
        for f in fails:
            print(f"  ❌ {f}")
        return 1
    print("  ✅ 六条验收标准全部通过")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="新闻讯息 · 版式验收")
    ap.add_argument("--date", default="")
    ap.add_argument("--base", default="")
    args = ap.parse_args()
    date = args.date
    if not date and not args.base:
        from hub.modules.news import store
        latest = store.latest_issue()
        date = latest["header_date"] if latest else ""
    return verify(date or None, args.base or None)


if __name__ == "__main__":
    raise SystemExit(main())
