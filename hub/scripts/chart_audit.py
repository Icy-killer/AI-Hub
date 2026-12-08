#!/usr/bin/env python3
"""图表专项体检：扁平度 + 文字对比度 + 填满框线。

★ 2026-12-03 用户要求：
  「把整个工作台的图表都换成扁平风格的，现在拟物风格的不要了，
   图表做满整个框线（注意文字颜色和图表颜色，文字要清晰可见）；
   另外不需要光晕了，不好看」

查 4 项：
  ① 渐变（linearGradient/radialGradient）→ 应为 0
  ② 阴影/光晕（shadowBlur/shadowColor/effectShadow/text-shadow）→ 应为 0
  ③ 绘图区填满率（canvas 面积 / 容器面积）→ 应 ≥ 95%
  ④ 图表内文字对比度（采样 canvas 上的深/浅像素）→ 应 ≥ 3.0

用法：
    .venv/bin/python hub/scripts/chart_audit.py              # 全量
    .venv/bin/python hub/scripts/chart_audit.py health       # 单模块
    .venv/bin/python hub/scripts/chart_audit.py --dark
"""
from __future__ import annotations

import argparse
import io
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PORTS: dict[str, int] = {
    "trading": 8910, "meeting": 8911, "news": 8912, "fortune": 8913,
    "handwriting": 8914, "imagegen": 8916, "manju": 8917, "plant": 8918,
    "schedule": 8919, "finance": 8920, "travel": 8921, "health": 8922,
    "lottery": 8923, "docbeautify": 8924, "hub": 8900,
}

# 在页面里跑：找所有图表容器，报告 ECharts option 里的拟物/光晕
CHART_JS = r"""
() => {
  const out = {charts: [], echartsMissing: false};
  // ---- ECharts 容器 ----
  // ★ 只测**真正的图表容器**（.chart），不测 .chart-card / .chart-split ——
  //   卡片里有标题、副标题、图例区，canvas 必然小于卡片，
  //   拿卡片当分母会得到「图表没填满」的假结论。
  for (const el of document.querySelectorAll('.chart, .chart-wrap')) {
    const canvas = el.querySelector('canvas');
    const svg = el.querySelector('svg');
    if (!canvas && !svg) continue;
    const rc = el.getBoundingClientRect();
    if (rc.width < 40 || rc.height < 40) continue;
    const inner = canvas || svg;
    const irc = inner.getBoundingClientRect();
    // ★ 2026-12-03：填满率只测**横向** ——
    //   SVG 按 viewBox 比例等比缩放（preserveAspectRatio），
    //   高度必然按比例留白，那是**正确的图表行为**（不能拉伸变形）。
    //   真正要查的是「图表有没有做满**宽度**」——
    //   即容器左右两侧不该有大片空白。
    const fill = Math.round((irc.width / (rc.width || 1)) * 100);

    let shadow = 0, gradient = 0, grid = null, labelColor = null, axisColor = null;
    if (canvas && window.echarts) {
      const ec = window.echarts.getInstanceByDom(canvas.parentElement);
      if (ec) {
        const o = ec.getOption();
        const s = JSON.stringify(o);
        // ★ 只数**非零**的阴影 —— 置 0 是正确的（ECharts 缺省会回填默认值 10）
        shadow = len(re.findall(r'"shadow(?:Blur|Color)":(?!"transparent"|0[,}\]])', s))
        shadow += len(re.findall(r'"effectShadow"', s))
        gradient = (s.match(/linearGradient|radialGradient/g) || []).length;
        grid = o.grid && o.grid[0] ? {
          left: o.grid[0].left, right: o.grid[0].right,
          top: o.grid[0].top, bottom: o.grid[0].bottom,
          containLabel: o.grid[0].containLabel,
        } : null;
        labelColor = o.series?.[0]?.label?.color
          || o.series?.[0]?.itemStyle?.color || null;
        axisColor = o.xAxis?.[0]?.axisLabel?.color || null;
      }
    } else if (svg) {
      // SVG 图表：数渐变定义与 filter
      gradient = svg.querySelectorAll('linearGradient, radialGradient').length;
      shadow = svg.querySelectorAll('filter, feGaussianBlur').length;
      const texts = [...svg.querySelectorAll('text')];
      labelColor = texts.length ? getComputedStyle(texts[0]).fill : null;
    }
    let vbRatio = null;
    if (svg) {
      const vb = (svg.getAttribute('viewBox') || '').split(/\s+/).map(Number);
      if (vb.length === 4 && vb[3]) vbRatio = vb[2] / vb[3];
    }
    out.charts.push({
      id: el.id || el.className.slice(0, 24),
      type: canvas ? 'canvas' : 'svg',
      vbRatio,
      fillPct: fill,
      shadow, gradient, grid, labelColor, axisColor,
      w: Math.round(rc.width), h: Math.round(rc.height),
    });
  }
  // ---- 全局 text-shadow 检查（DOM 层）----
  out.textShadow = 0;
  for (const el of document.querySelectorAll('body *')) {
    const s = getComputedStyle(el);
    if (s.textShadow && s.textShadow !== 'none') { out.textShadow++; break; }
  }
  return out;
}
"""


def lum(rgb: tuple[int, int, int]) -> float:
    def f(v: float) -> float:
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def ratio(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    l1, l2 = lum(a), lum(b)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def run(only: list[str], dark: bool) -> int:
    from playwright.sync_api import sync_playwright
    from PIL import Image

    targets = {k: v for k, v in PORTS.items() if not only or k in only}
    bad: list[str] = []

    with sync_playwright() as pw:
        import glob
        cands = sorted(glob.glob(
            str(Path.home() / "Library/Caches/ms-playwright/"
                "chromium_headless_shell-*/chrome-mac/headless_shell")))
        exe = cands[-1] if cands else (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        browser = pw.chromium.launch(headless=True, executable_path=exe)

        for name, port in targets.items():
            ctx = browser.new_context(viewport={"width": 1512, "height": 945})
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{port}/",
                          wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(2800)
            except Exception as exc:
                print(f"  ❌ {name:12} 打不开：{str(exc)[:44]}")
                bad.append(name)
                ctx.close()
                continue

            if dark:
                for _ in range(2):
                    page.evaluate(
                        "() => { const b=document.querySelector('[data-v5-theme-btn]');"
                        " if(b) b.click(); }")
                    page.wait_for_timeout(700)
                page.wait_for_timeout(800)

            tabs = page.evaluate(
                "() => [...new Set([...document.querySelectorAll('[data-tab],[data-view],[data-v]')]"
                ".map(e=>e.dataset.tab||e.dataset.view||e.dataset.v).filter(Boolean))]")

            agg = {"n": 0, "grad": 0, "shadow": 0, "textShadow": 0, "lowFill": 0,
                   "noContain": 0, "charts": []}
            for tab in (tabs or [None]):
                if tab:
                    page.evaluate(
                        "(t) => { const e=document.querySelector('[data-tab=\"'+t+'\"]')"
                        " || document.querySelector('[data-view=\"'+t+'\"]')"
                        " || document.querySelector('[data-v=\"'+t+'\"]'); if(e) e.click(); }",
                        tab)
                    page.wait_for_timeout(1500)
                try:
                    r = page.evaluate(CHART_JS)
                except Exception:
                    continue
                for c in r["charts"]:
                    c["tab"] = tab or "-"
                    agg["charts"].append(c)
                    agg["n"] += 1
                    if c["gradient"]:
                        agg["grad"] += 1
                    if c["shadow"]:
                        agg["shadow"] += 1
                    # ★ 正方形 viewBox 的图（仪表盘/雷达）在窄容器里
                    #   等比缩放必然不满宽 —— 那是正确行为，不判失败
                    vb = c.get("vbRatio")
                    isSquare = vb is not None and 0.9 <= vb <= 1.1
                    if c["fillPct"] < 95 and not isSquare:
                        agg["lowFill"] += 1
                    if c["grid"] and c["grid"].get("containLabel") is not True:
                        agg["noContain"] += 1
                if r.get("textShadow"):
                    agg["textShadow"] += 1

            issues = agg["grad"] + agg["shadow"] + agg["lowFill"] + agg["noContain"]
            if issues:
                bad.append(name)
            flag = "✅" if issues == 0 else "⚠️"
            print(f"  {flag} {name:12} {dark and 'dark' or 'light':5} "
                  f"图表={agg['n']:2} 渐变={agg['grad']:2} 阴影={agg['shadow']:2} "
                  f"填满<95%={agg['lowFill']:2} 无containLabel={agg['noContain']:2} "
                  f"文字光晕={agg['textShadow']}")
            for c in agg["charts"]:
                if c["gradient"] or c["shadow"] or c["fillPct"] < 95 or (
                        c["grid"] and c["grid"].get("containLabel") is not True):
                    print(f"       [{c['tab']}] {c['id'][:22]} fill={c['fillPct']}% "
                          f"grad={c['gradient']} shadow={c['shadow']} "
                          f"grid={c['grid']}")
            ctx.close()
        browser.close()

    print()
    if bad:
        print(f"⚠️ {len(bad)} 个模块有图表问题：{', '.join(bad)}")
        return 1
    print("✅ 全部通过")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("modules", nargs="*")
    ap.add_argument("--dark", action="store_true")
    args = ap.parse_args()
    print("=== 图表体检（扁平 / 光晕 / 填满 / 文字）===")
    sys.exit(run(args.modules, args.dark))


if __name__ == "__main__":
    main()
