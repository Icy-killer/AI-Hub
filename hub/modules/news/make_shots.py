#!/usr/bin/env python3
"""新闻讯息 · 版面出图（PNG + A3 PDF）。

用 Playwright 把报纸渲染成：
    PNG  整版长图（`data/news/shots/day-<date>-a3.png`）——历史页缩略图
    PDF  A3 横版（`data/news/shots/day-<date>-a3.pdf`）——下载 / 打印

**必须实测 PDF 仍是 420×297mm**（A3 横版），不达标就报错。

用法：
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.make_shots --date 2026-11-26
    ~/AI-Hub/.venv/bin/python -m hub.modules.news.make_shots            # 最新一期
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    __package__ = "hub.modules.news"

from hub.modules.news import paths, store   # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
A3_W = 1585        # 420mm @96dpi（与 render.PAPER_W / CSS .page 一致）
A3_H = 1120        # 297mm @96dpi（与 render.PAGE_H / CSS .page 一致）

_CTYPE = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
          ".webp": "image/webp", ".gif": "image/gif"}


def _img_bytes(name: str) -> tuple[bytes, str]:
    """从素材目录取配图字节（给 file:// 渲染时拦 /img/* 用）。"""
    from hub.modules.news import paths
    p = paths.IMAGES_DIR / name
    if not p.exists():
        p = paths.ASSETS_DIR / name
    if not p.exists():
        return b"", "text/plain"
    return p.read_bytes(), _CTYPE.get(p.suffix.lower(), "application/octet-stream")


def _route_img(route) -> None:
    """拦截 /img/<文件名>，直接从素材目录返回。

    HTML 里的配图是绝对路径 `/img/x.jpg`（这样在 http 服务的不同路由下都不会 404），
    但出图走的是 `file://` 打开本地 HTML，`/img/x.jpg` 会解析成 `file:///img/x.jpg`
    → 404 → 版面全是「配图暂不可用」。所以在这里拦下来按文件系统喂给它。
    """
    name = route.request.url.rsplit("/", 1)[-1].split("?")[0]
    body, ctype = _img_bytes(name)
    if body:
        route.fulfill(status=200, body=body, content_type=ctype)
    else:
        route.fulfill(status=404, body=b"", content_type="text/plain")

# PDF 允许的尺寸误差（mm）
PDF_TOL = 1.5


def render(html_path: Path, png_path: Path, pdf_path: Path) -> dict:
    """渲染 PNG + PDF。"""
    from playwright.sync_api import sync_playwright

    html_path = Path(html_path).resolve()
    png_path.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if Path(CHROME).exists():
            kwargs["executable_path"] = CHROME
        browser = pw.chromium.launch(**kwargs)
        ctx = browser.new_context(
            device_scale_factor=2,
            viewport={"width": A3_W, "height": A3_H}, locale="zh-CN")
        # 配图：无论 file:// 还是 http://，/img/* 都从素材目录直供
        ctx.route("**/img/*", _route_img)
        page = ctx.new_page()
        page.goto("file://" + str(html_path), wait_until="networkidle", timeout=90000)
        try:
            page.wait_for_function(
                """() => Array.from(document.querySelectorAll('img')).every(
                     i => i.complete && (i.naturalWidth > 0 || i.dataset.broken === '1'))""",
                timeout=25000)
        except Exception:               # noqa: BLE001
            pass
        page.wait_for_timeout(1200)
        page.screenshot(path=str(png_path), full_page=True)

        # 逐版截图（第 1 版 / 第 2 版 …），方便肉眼逐版核验
        pages = page.evaluate("""() => {
          return Array.from(document.querySelectorAll('.page')).map((el, i) => {
            const r = el.getBoundingClientRect();
            return {i: i + 1, top: Math.round(r.top + window.scrollY),
                    h: Math.round(r.height),
                    overflow: Math.max(0, el.scrollHeight - el.clientHeight)};
          });
        }""") or []
        stem = png_path.stem.replace("-a3", "")
        blocks = page.locator("section.page")
        for pg in pages:
            shot = png_path.parent / f"{stem}-p{pg['i']}.png"
            try:
                blocks.nth(pg["i"] - 1).screenshot(path=str(shot))
            except Exception as e:      # noqa: BLE001
                print(f"[news] ⚠️  第 {pg['i']} 版截图失败：{e}")

        page.pdf(path=str(pdf_path), width="420mm", height="297mm",
                 print_background=True, margin={"top": "0", "bottom": "0",
                                                "left": "0", "right": "0"})
        browser.close()

    return {
        "png": str(png_path),
        "png_bytes": png_path.stat().st_size if png_path.exists() else 0,
        "pdf": str(pdf_path),
        "pdf_bytes": pdf_path.stat().st_size if pdf_path.exists() else 0,
        "pages": len(pages),
        "overflows": [p for p in pages if p["overflow"] > 2],
    }


def pdf_pages(pdf_path: Path) -> int:
    """PDF 页数（拿不到就返回 0）。"""
    try:
        out = subprocess.run(["pdfinfo", str(pdf_path)], capture_output=True,
                             text=True, timeout=30).stdout
        m = re.search(r"^Pages:\s+(\d+)", out, re.M)
        return int(m.group(1)) if m else 0
    except (FileNotFoundError, subprocess.SubprocessError):
        pass
    # 没有 poppler 就退回数 PDF 里的 /Type /Page 对象
    try:
        raw = pdf_path.read_bytes()
        return len(re.findall(rb"/Type\s*/Page[^s]", raw))
    except OSError:
        return 0


def verify_pdf(pdf_path: Path) -> tuple[bool, str]:
    """实测 PDF 页面尺寸（mm）。"""
    if not pdf_path.exists():
        return False, "PDF 不存在"
    try:
        out = subprocess.run(
            ["pdfinfo", str(pdf_path)], capture_output=True, text=True,
            timeout=30).stdout
    except (FileNotFoundError, subprocess.SubprocessError):
        # 没有 pdfinfo 就退回解析 PDF 里的 MediaBox
        try:
            raw = pdf_path.read_bytes()
            m = re.search(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)\s*\]", raw)
            if not m:
                return False, "读不出 MediaBox"
            w = float(m.group(1)) / 72 * 25.4
            h = float(m.group(2)) / 72 * 25.4
            return _check_size(w, h)
        except Exception as e:          # noqa: BLE001
            return False, f"解析失败：{e}"
    m = re.search(r"Page size:\s+([\d.]+) x ([\d.]+) pts", out)
    if not m:
        m2 = re.search(r"Page size:\s+([\d.]+) x ([\d.]+)", out)
        if not m2:
            return False, "pdfinfo 里没有 Page size"
        w = float(m2.group(1))
        h = float(m2.group(2))
    else:
        w = float(m.group(1))
        h = float(m.group(2))
    mm_w = w / 72 * 25.4
    mm_h = h / 72 * 25.4
    return _check_size(mm_w, mm_h)


def _check_size(mm_w: float, mm_h: float) -> tuple[bool, str]:
    ok = (abs(mm_w - 420) <= PDF_TOL and abs(mm_h - 297) <= PDF_TOL)
    return ok, f"{mm_w:.1f}×{mm_h:.1f}mm（A3 横版 = 420×297mm）"


def main() -> int:
    ap = argparse.ArgumentParser(description="新闻讯息 · 出图")
    ap.add_argument("--date", default="")
    args = ap.parse_args()

    paths.ensure_dirs()
    date = args.date
    if not date:
        latest = store.latest_issue()
        if not latest:
            print("❌ 库里没有日报")
            return 1
        date = latest["header_date"]

    html_path = paths.issue_html_path(date)
    if not html_path.exists():
        print(f"❌ 找不到 HTML：{html_path}")
        return 1

    png_path = paths.SHOTS_DIR / f"day-{date}-a3.png"
    pdf_path = paths.SHOTS_DIR / f"day-{date}-a3.pdf"

    print(f"HTML : {html_path}")
    res = render(html_path, png_path, pdf_path)
    print(f"PNG  : {res['png']}  ({res['png_bytes']/1024:.1f} KB)")
    print(f"PDF  : {res['pdf']}  ({res['pdf_bytes']/1024:.1f} KB)")

    n_pdf = pdf_pages(pdf_path)
    print(f"PDF 页数：{n_pdf} 页（HTML 里 {res['pages']} 版）")

    ok, detail = verify_pdf(pdf_path)
    print(f"\n{'✅' if ok else '❌'} PDF 尺寸：{detail}")

    if res["overflows"]:
        for pg in res["overflows"]:
            print(f"⚠️  第 {pg['i']} 版内容溢出 {pg['overflow']}px（应压到 0）")
        ok = False
    if n_pdf and res["pages"] and n_pdf != res["pages"]:
        print(f"⚠️  PDF 页数 {n_pdf} ≠ 版面数 {res['pages']}")
        ok = False
    if n_pdf:
        ok = ok and n_pdf == res["pages"]
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
