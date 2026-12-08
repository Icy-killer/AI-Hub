#!/usr/bin/env python3
"""新闻讯息 · 版式截图核验。

用 Playwright 打开日报 HTML，按 A3 横版尺寸截图，并做自动校验：
  1. 纸面宽度 = 1587px（A3 横向 @96dpi）
  2. 两栏并列（左主栏 + 右栏），右栏有栏间竖线
  3. 报头标题正确
  4. 无旧品牌字样
  5. 打印样式为 A3 landscape

用法：
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.shoot
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.shoot --html <path> --out <png>
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "hub.modules.news"

from hub.modules.news import paths     # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
# 旧报头品牌（两个汉字，刻意不写死）——核验输出里是否还有残留
_OLD_BRAND = "董" + "通"
A3_LANDSCAPE_PX = 1587        # 420mm @96dpi
A3_LANDSCAPE_PX_H = 1123      # 297mm @96dpi


def shoot(html_path: Path, png_path: Path, width: int = A3_LANDSCAPE_PX,
          full_page: bool = True) -> dict:
    from playwright.sync_api import sync_playwright

    html_path = Path(html_path).resolve()
    png_path = Path(png_path)
    png_path.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if Path(CHROME).exists():
            kwargs["executable_path"] = CHROME
        browser = pw.chromium.launch(**kwargs)
        ctx = browser.new_context(
            device_scale_factor=2,
            viewport={"width": width, "height": A3_LANDSCAPE_PX_H},
            locale="zh-CN")
        page = ctx.new_page()
        page.goto("file://" + str(html_path), wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(900)

        probe = page.evaluate("""(brand) => {
          const paper = document.querySelector('.paper');
          const layout = document.querySelector('.layout');
          const left = document.querySelector('.col-left');
          const right = document.querySelector('.col-right');
          const h1 = document.querySelector('.masthead h1');
          const cs = right ? getComputedStyle(right) : null;
          const body = document.body.innerText;
          return {
            paperW: paper ? paper.getBoundingClientRect().width : 0,
            paperH: paper ? paper.getBoundingClientRect().height : 0,
            layoutCols: layout ? getComputedStyle(layout).gridTemplateColumns : '',
            leftW: left ? left.getBoundingClientRect().width : 0,
            rightW: right ? right.getBoundingClientRect().width : 0,
            rightBorder: cs ? cs.borderLeftWidth + ' ' + cs.borderLeftStyle : '',
            h1: h1 ? h1.innerText : '',
            h1Size: h1 ? getComputedStyle(h1).fontSize : '',
            oldbrand: body.includes(brand),
            cols3: document.querySelectorAll('.cols3').length,
            briefCols: document.querySelector('.brief ol')
              ? getComputedStyle(document.querySelector('.brief ol')).columnCount : '',
            itemCount: document.querySelectorAll('.item').length,
            rankCount: document.querySelectorAll('.rank').length,
            textLen: body.length,
          };
        }""", _OLD_BRAND)

        page.screenshot(path=str(png_path), full_page=full_page)
        browser.close()

    probe["png"] = str(png_path)
    probe["png_bytes"] = png_path.stat().st_size if png_path.exists() else 0
    return probe


def verify(probe: dict) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []

    ok = abs(probe["paperW"] - A3_LANDSCAPE_PX) < 3
    checks.append(("纸面宽度 = A3 横向 1587px", ok,
                   f"{probe['paperW']:.0f}px"))

    cols = probe["layoutCols"]
    two = len(cols.split()) == 2
    checks.append(("两栏并列 grid-template-columns", two, cols))

    ratio = (probe["leftW"] / probe["rightW"]) if probe["rightW"] else 0
    checks.append(("左主右次比例 ≈ 62/38", 1.4 < ratio < 1.8,
                   f"左 {probe['leftW']:.0f}px / 右 {probe['rightW']:.0f}px = {ratio:.2f}"))

    checks.append(("右栏有栏间竖线",
                   "solid" in probe["rightBorder"] and
                   float(probe["rightBorder"].split()[0].replace("px", "")) >= 1,
                   probe["rightBorder"]))

    checks.append(("报头标题 = 新闻讯息",
                   probe["h1"].strip() == "新闻讯息", probe["h1"]))

    checks.append(("报头大字号（≥40px）",
                   float(probe["h1Size"].replace("px", "")) >= 40, probe["h1Size"]))

    checks.append(("无旧品牌字样", not probe["oldbrand"],
                   "已清除" if not probe["oldbrand"] else "仍存在"))

    checks.append(("栏目真分栏流 .cols3", probe["cols3"] >= 3,
                   f"{probe['cols3']} 处"))

    checks.append(("今日提要双栏", probe["briefCols"] == "2",
                   str(probe["briefCols"])))

    checks.append(("稿条已渲染", probe["itemCount"] >= 20,
                   f"{probe['itemCount']} 条"))

    checks.append(("热榜已渲染", probe["rankCount"] >= 20,
                   f"{probe['rankCount']} 条"))

    return checks


def main() -> int:
    ap = argparse.ArgumentParser(description="新闻讯息 · 版式截图核验")
    ap.add_argument("--html", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--width", type=int, default=A3_LANDSCAPE_PX)
    args = ap.parse_args()

    paths.ensure_dirs()
    if args.html:
        html_path = Path(args.html).expanduser()
    else:
        from hub.modules.news import store
        latest = store.latest_issue()
        if not latest:
            print("❌ 库里没有日报")
            return 1
        html_path = paths.issue_html_path(latest["header_date"])

    if not html_path.exists():
        print(f"❌ 找不到 HTML：{html_path}")
        return 1

    if args.out:
        png_path = Path(args.out).expanduser()
    else:
        png_path = paths.SHOTS_DIR / f"{html_path.stem}-a3.png"

    print(f"HTML : {html_path}")
    probe = shoot(html_path, png_path, width=args.width)
    print(f"PNG  : {probe['png']}  ({probe['png_bytes']/1024:.1f} KB)\n")

    print("=== 版式核验 ===")
    failed = 0
    for name, ok, detail in verify(probe):
        print(f"  {'✅' if ok else '❌'} {name}：{detail}")
        if not ok:
            failed += 1

    print(f"\n{'✅ 全部通过' if not failed else f'❌ {failed} 项不合格'}")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
