#!/usr/bin/env python3
"""图表「做满框线」几何验收（2026-12-03，chart-fix-a）。

★ 验收点：绘图区是不是真的**贴到卡片边缘**？
  做法：在 canvas 里找出**所有非背景像素**的包围盒，
        再算出它离 canvas 四边的距离。
        → 左右留白越小 = 越「做满框线」。
        → 上留白 = 图例高度（正常）；下留白 = 轴文字高度（正常）。

★ 输出每个图表的：绘图区 bbox + 四边留白(px) + 容器尺寸。

用法：
    .venv/bin/python hub/scripts/chart_fill_probe.py finance health schedule travel
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

PORTS = {
    "hub": 8900, "trading": 8910, "meeting": 8911, "news": 8912,
    "fortune": 8913, "handwriting": 8914, "imagegen": 8916, "manju": 8917,
    "plant": 8918, "schedule": 8919, "finance": 8920, "travel": 8921,
    "health": 8922, "lottery": 8923, "docbeautify": 8924,
}

HEADLESS_SHELL = sorted(
    (Path.home() / "Library/Caches/ms-playwright").glob(
        "chromium_headless_shell-*/chrome-mac/headless_shell")
)
if not HEADLESS_SHELL:
    raise SystemExit("找不到 headless_shell")

GEOM_JS = r"""
() => {
  const out = [];
  const hosts = Array.from(document.querySelectorAll('div')).filter(
    e => e.getAttribute && e.getAttribute('_echarts_instance_') !== null
      && e.querySelector('canvas'));
  const seenC = new Set();
  for (const h of hosts) {
    const c = h.querySelector('canvas');
    if (!c || seenC.has(c)) continue;
    seenC.add(c);
    const ctx = c.getContext('2d');
    const d = ctx.getImageData(0, 0, c.width, c.height).data;
    let minX = 1e9, minY = 1e9, maxX = -1, maxY = -1, n = 0;
    for (let y = 0; y < c.height; y++) {
      for (let x = 0; x < c.width; x++) {
        const i = (y*c.width + x)*4;
        if (d[i+3] > 25) {
          n++;
          if (x < minX) minX = x;
          if (x > maxX) maxX = x;
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        }
      }
    }
    out.push({
      id: h.id || 'anon',
      cw: c.clientWidth, chh: c.clientHeight,
      pw: c.width, ph: c.height,
      padL: n ? minX : null, padR: n ? (c.width-1-maxX) : null,
      padT: n ? minY : null, padB: n ? (c.height-1-maxY) : null,
      inkPixels: n,
      fillRatio: n ? +(n / (c.width*c.height)).toFixed(4) : 0,
    });
  }
  return out;
}
"""


def probe(p, mod: str, port: int):
    page = p.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
    recs = []
    try:
        page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(2500)
        btns = page.evaluate("""() => Array.from(document.querySelectorAll(
            '[data-view],[data-tab]')).map(e=>e.dataset.view||e.dataset.tab).filter(Boolean)""")
        seen, targets = set(), []
        for t in btns:
            if t not in seen:
                seen.add(t)
                targets.append(t)
        for key in [""] + targets:
            if key:
                page.evaluate("""(key) => {
                    const sel = document.querySelector(`[data-view="${key}"]`) ||
                                 document.querySelector(`[data-tab="${key}"]`);
                    if (sel) sel.click();
                }""", key)
                page.wait_for_timeout(1500)
            recs.extend(page.evaluate(GEOM_JS))
    finally:
        page.close()
    out, seen = [], set()
    for r in recs:
        k = r["id"]
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def main() -> int:
    mods = sys.argv[1:] or ["finance", "health", "schedule", "travel"]
    report = {}
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=str(HEADLESS_SHELL[-1]), headless=True)
        for m in mods:
            recs = probe(b, m, PORTS[m])
            report[m] = recs
            print(f"\n=== {m} ===")
            print(f"  {'图表':<22} {'容器':>10} {'左':>4} {'右':>4} {'上':>4} {'下':>4} {'墨迹%':>7}")
            for r in sorted(recs, key=lambda x: x["id"]):
                if not r["inkPixels"]:
                    continue
                print(f"  {r['id']:<22} {str(r['cw'])+'x'+str(r['chh']):>10} "
                      f"{r['padL']:>4} {r['padR']:>4} {r['padT']:>4} {r['padB']:>4} "
                      f"{r['fillRatio']*100:>6.1f}%")
        b.close()
    out = ROOT / "logs" / "chart_fill_probe.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n📄 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
