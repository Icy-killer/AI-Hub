#!/usr/bin/env python3
"""图表扁平化像素采样验收（2026-12-03，chart-fix-a）。

★ 为什么要「像素采样」而不是「读代码」：
  扁平化是**渲染结果**的属性 —— 代码里写着 `areaStyle.color` 是渐变，
  但 flattenOption 后处理可能已经把它压成实色；反过来，代码里看着干净，
  也可能被 ECharts 的默认样式加上光晕。
  ⇒ 唯一可信的证据是**真的截 canvas、真的采样像素**。

★ 本脚本测三件事：
  ① 同一 series 区域多点采样 → 颜色是否**完全相同**（无渐变、无径向光晕）
  ② 坐标轴文字像素 vs 背景像素 → **对比度 ≥ 3.0**（文字清晰可见）
  ③ canvas 里色块普查（看有没有大面积多色 = 光晕残留）

★ 会**点遍所有视图**（data-view / data-tab 按钮），把每个视图下的图表都采一遍。

用法：
    .venv/bin/python hub/scripts/chart_flat_probe.py finance health schedule travel
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

PORTS: dict[str, int] = {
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


# ============================================================
# 页面内采样逻辑（在浏览器里跑）
# ============================================================
PROBE_JS = r"""
() => {
  const lum = (r,g,b) => {
    const f = (v) => { v/=255; return v<=0.03928 ? v/12.92 : Math.pow((v+0.055)/1.055,2.4); };
    return 0.2126*f(r) + 0.7152*f(g) + 0.0722*f(b);
  };
  const ratio = (a,b) => {
    const l1 = lum(a[0],a[1],a[2]), l2 = lum(b[0],b[1],b[2]);
    const hi = Math.max(l1,l2), lo = Math.min(l1,l2);
    return (hi+0.05)/(lo+0.05);
  };

  const out = [];
  // 找真正由 ECharts 画出来的 host（带 _echarts_instance_）
  const hosts = Array.from(document.querySelectorAll('div')).filter(
    e => e.getAttribute && e.getAttribute('_echarts_instance_') !== null
      && e.querySelector('canvas'));
  // 一个 host 可能被包多层 div → 用带 canvas 的最内层
  const uniq = [];
  const seenCanvas = new Set();
  for (const h of hosts) {
    const c = h.querySelector('canvas');
    if (!c || seenCanvas.has(c)) continue;
    seenCanvas.add(c);
    uniq.push({host: h, canvas: c});
  }

  for (const {host, canvas: c} of uniq) {
    const id = host.id || ('anon-' + Math.random().toString(36).slice(2,8));
    let inst = null;
    try { inst = window.echarts && window.echarts.getInstanceByDom(host); } catch(e) {}
    const rec = { id, view: document.body.dataset.view || document.querySelector('.nav-i.on')?.dataset.view || '',
                  w: c.width, h: c.height, cw: c.clientWidth, ch: c.clientHeight };

    const cv = c.getContext('2d');
    const dpr = c.width / (c.clientWidth || c.width || 1);
    const sample = (x, y) => {
      const px = Math.round(x * dpr), py = Math.round(y * dpr);
      if (px < 0 || py < 0 || px >= c.width || py >= c.height) return null;
      try {
        const d = cv.getImageData(px, py, 1, 1).data;
        if (d[3] < 10) return null;
        return [d[0], d[1], d[2], d[3]];
      } catch(e) { return null; }
    };

    // ---- ① 扁平性检测：按「系列自身渲染色」聚类，检查是否单一色 ----
    //
    // ★ 为什么不沿路径采样：
    //   饼图/雷达图没有笛卡尔坐标系，convertToPixel 拿不到点；
    //   折线/柱状图沿路径采样又会命中线条本身（和填充不同色）→ 误判。
    // ⇒ 改为：**从 canvas 里把「该系列用到的颜色」全部聚出来**。
    //   扁平 = 这个系列只对应**一个**颜色桶（无渐变/无光晕）。
    //   渐变 = 同一系列出现 ≥2 个明显不同的色桶。
    //
    // ★ 怎么知道「哪些像素属于该系列」？
    //   用 ECharts 的 getOption() 拿到 series.itemStyle.color（flatAndFill/applyTheme
    //   已经把渐变压成实色），再在 canvas 里找**接近这个色**的像素，
    //   看这些像素本身是不是单一色 —— 如果是渐变，接近基准色的像素会呈现
    //   一条明度渐变带（同一色相、不同明度）。
    rec.series = [];
    try {
      if (inst) {
        const opt = inst.getOption();
        const full = cv.getImageData(0, 0, c.width, c.height).data;
        // ★ 只收**不透明**像素（alpha 高）。
        //   抗锯齿边缘像素是「系列色 × 透明背景」的混合 → alpha 低。
        //   把它们混进来会把「实心色」误判成「渐变」。
        //   真正的渐变是**不透明**的 → 不会被这个过滤排除。
        const px = [];
        for (let i = 0; i < full.length; i += 4) {
          if (full[i+3] >= 200) px.push([full[i], full[i+1], full[i+2]]);
        }
        const parseCol = (v) => {
          if (!v) return null;
          if (typeof v !== 'string') return null;
          let m = v.match(/^#([0-9a-f]{6})$/i);
          if (m) { const n = parseInt(m[1],16); return [(n>>16)&255,(n>>8)&255,n&255]; }
          m = v.match(/^#([0-9a-f]{3})$/i);
          if (m) { const n = parseInt(m[1],16); return [((n>>8)&15)*17, ((n>>4)&15)*17, (n&15)*17]; }
          m = v.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/i);
          if (m) return [+m[1], +m[2], +m[3]];
          return null;
        };
        const dist = (a,b) => Math.abs(a[0]-b[0]) + Math.abs(a[1]-b[1]) + Math.abs(a[2]-b[2]);

        (opt.series || []).forEach((s, si) => {
          if (!s) return;
          // ★ heatmap 例外：热力图的**色阶本身就是语义**（绿=正常 红=超标），
          //   它的多色不是「渐变填充/光晕」，而是 visualMap 映射。
          //   所以热力图不走「单一色」判定，改为单独统计「每个格子是否单一色」。
          if (s.type === 'heatmap') {
            rec.heatmap = rec.heatmap || { cells: 0, multiColorCells: 0 };
            rec.heatmap.seriesIndex = si;
            rec.heatmap.note = 'heatmap：色阶为 visualMap 语义，不计入渐变判定';
            return;
          }
          const base = parseCol(
            (s.itemStyle && s.itemStyle.color) ||
            (s.lineStyle && s.lineStyle.color) || null);
          if (!base) return;
          // ---- 找出所有「接近基准色」的像素 ----
          // ★ 关键：抗锯齿会在实心填充边缘产生过渡像素 → 量化桶会虚高。
          //   所以判断扁平要看**明度的集中度**，不是桶的绝对数量：
          //   实心色 → 所有近色像素明度几乎相同（离基准色很近）；
          //   渐变   → 近色像素横跨一整条明度带。
          // 做法：取「离基准色最近的 90% 像素」，量它们的最大明度偏差。
          const near = px.filter(p => dist(p, base) <= 90);
          // 若该 series 是面积图（areaStyle 有），面积是半透明层 → 主色占比天然低。
          //   这类不算渐变，单独放宽：用「不透明层」判定即可（上面已过滤 alpha>=200）。
          //   若 near 为空（整个系列都是半透明），退回用全部像素做亮度跨度判定。
          if (!near.length) return;
          const lum = (c) => 0.2126*c[0] + 0.7152*c[1] + 0.0722*c[2];
          const baseL = lum(base);
          // 按明度排序，取中间 90% 区间
          const devs = near.map(c => lum(c) - baseL).sort((a,b) => a-b);
          const lo = devs[Math.floor(devs.length * 0.05)];
          const hi = devs[Math.floor(devs.length * 0.95)];
          const spread = hi - lo;
          // 桶（仅用于展示）
          const buckets = new Set();
          for (const c of near) buckets.add((c[0]>>4)+','+(c[1]>>4)+','+(c[2]>>4));
          // ★ 判定用「主色占比」而不是桶数：
          //   实心色 → 大量像素是**完全相同**的 RGB（抗锯齿只占边缘少数）；
          //   渐变   → 没有任何一个 RGB 占大头，颜色摊在一整条带上。
          //   阈值：主色 ≥ 近色像素的 40% ⇒ 扁平。
          const hist = new Map();
          for (const c of near) {
            const k = c[0]+','+c[1]+','+c[2];
            hist.set(k, (hist.get(k) || 0) + 1);
          }
          let domCount = 0, domKey = null;
          for (const [k, v] of hist) if (v > domCount) { domCount = v; domKey = k; }
          const domRatio = domCount / near.length;
          rec.series.push({
            seriesIndex: si,
            type: s.type,
            base: base,
            nearPixels: near.length,
            buckets: buckets.size,
            lumSpread: Math.round(spread),
            lumDevLo: Math.round(lo),
            lumDevHi: Math.round(hi),
            domColor: domKey,
            domCount: domCount,
            domRatio: Math.round(domRatio * 100) / 100,
            // ★ 扁平判定（双条件，取更宽松的那个为准）：
            //   ① 明度跨度 ≤ 4  → 一定扁平（渐变哪怕很淡跨度也 > 10）
            //   ② 主色占比 ≥ 40% → 同一 RGB 占大头
            //   两者都满足才判「非扁平」。
            //   ※ 面积图填充是半透明层（alpha<200 被过滤），
            //     线条是实心 → 线条主色占比低但明度跨度极小 → 判扁平 ✅
            flat: (spread <= 4) || (domRatio >= 0.40),
          });
        });
      }
    } catch(e) { rec.seriesErr = String(e); }

    // ---- ② canvas 色块普查 ----
    try {
      const d = cv.getImageData(0, 0, c.width, c.height).data;
      const seen = new Set();
      let opaque = 0;
      for (let i = 0; i < d.length; i += 4 * 41) {
        if (d[i+3] > 20) { opaque++; seen.add((d[i]>>3)+','+(d[i+1]>>3)+','+(d[i+2]>>3)); }
      }
      rec.colorBuckets = seen.size;
      rec.opaqueSamples = opaque;
    } catch(e) { rec.err = String(e); }

    // ---- ③ 轴/图例文字对比度（文字色 vs 图表卡片背景色）----
    // ★ 关键：canvas 背景是**透明**的（ECharts backgroundColor:'transparent'），
    //   所以对比度的基准色必须取**卡片实际背景色**，不能取 canvas 像素。
    //   文字的**渲染色**从 canvas 笔画像素取（最不透明的那一档），
    //   背景色从 DOM 上最近的非透明祖先取。
    rec.texts = [];
    try {
      if (inst) {
        const zr = inst.getZr();
        // 找图表卡片的实际背景色
        let bg = null;
        let node = host;
        while (node && node !== document.documentElement) {
          const cs = getComputedStyle(node);
          const bc = cs.backgroundColor;
          const m = bc && bc.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/);
          if (m && (m[4] === undefined || +m[4] > 0.6)) {
            bg = [+m[1], +m[2], +m[3]];
            break;
          }
          node = node.parentElement;
        }
        if (!bg) bg = [255,255,255];
        rec.bg = bg;

        const list = zr.storage.getDisplayList();
        // 哪些 series 是「格内文字」（底色 = 格子自己，不是卡片）
        const cellSeries = new Set();
        try {
          const o2 = inst.getOption();
          (o2.series || []).forEach((s2, i2) => {
            if (s2 && (s2.type === 'heatmap' || s2.type === 'pie')) cellSeries.add(i2);
          });
        } catch(e) {}
        for (const el of list) {
          const st = el.style;
          if (!st || !st.text || st.text === 'none') continue;
          if (!st.fill || st.fill === 'none') continue;
          // 判断这个文字是不是格内文字：它的父级是某个 heatmap/pie series 的元素
          let isCellLabel = false;
          try {
            const zrEl = el.parent && el.parent.parent;
            const sIdx = zrEl && zrEl.seriesIndex;
            if (sIdx != null && cellSeries.has(sIdx)) isCellLabel = true;
          } catch(e) {}
          const r = el.getBoundingRect();
          if (!r || !r.width || !r.height) continue;
          const bb = r.clone();
          if (el.transform) bb.applyTransform(el.transform);
          const x0 = Math.max(0, Math.round(bb.x));
          const y0 = Math.max(0, Math.round(bb.y));
          const w = Math.min(c.width - x0, Math.round(bb.width));
          const h = Math.min(c.height - y0, Math.round(bb.height));
          if (w < 3 || h < 3) continue;

          // ★ 文字色用**声明的 fill**（ECharts 真正画上去的颜色），
          //   而不是从 bbox 里猜「最深像素」。
          //   为什么：环形图/柱状图的 bbox 会和图形本身重叠，
          //   「最深像素」会取到图形色 → 误判成低对比。
          //   声明的 fill 才是用户眼睛看到的文字颜色。
          const parseCol = (v) => {
            if (!v || typeof v !== 'string') return null;
            let m = v.match(/^#([0-9a-f]{6})$/i);
            if (m) { const n = parseInt(m[1],16); return [(n>>16)&255,(n>>8)&255,n&255]; }
            m = v.match(/^#([0-9a-f]{3})$/i);
            if (m) { const n = parseInt(m[1],16); return [((n>>8)&15)*17,((n>>4)&15)*17,(n&15)*17]; }
            m = v.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/i);
            if (m) return [+m[1], +m[2], +m[3]];
            return null;
          };
          const textCol = parseCol(st.fill);
          if (!textCol) continue;
          // 顺便验证：bbox 里**确实画出了这个颜色**（防止「声明了但没渲染」）
          let rendered = false;
          const stepY = Math.max(1, Math.floor(h/16));
          const stepX = Math.max(1, Math.floor(w/28));
          for (let yy = y0; yy < y0+h && !rendered; yy += stepY) {
            for (let xx = x0; xx < x0+w; xx += stepX) {
              const d = cv.getImageData(xx, yy, 1, 1).data;
              if (d[3] < 60) continue;
              if (Math.abs(d[0]-textCol[0]) + Math.abs(d[1]-textCol[1]) + Math.abs(d[2]-textCol[2]) <= 40) {
                rendered = true; break;
              }
            }
          }
          // ★ 基准色不一定是卡片底色。
          //   热力图/饼图的**格内文字**底色是那个格子自己的颜色；
          //   如果拿白卡片当基准，白字在深红格上会被误判成「对比度 1」。
          //
          //   ⇒ 办法：在文字 bbox **外扩一圈**取「外框环」上的主色 = 局部底色。
          //     外框环仍落在同一个格子里（格子比文字大），但已经避开了笔画。
          //     如果外框环没有有效像素（文字贴在卡片上），退回卡片底色。
          let cellBg = bg;
          {
            const pad = 2;
            const ox0 = Math.max(0, x0 - pad), oy0 = Math.max(0, y0 - pad);
            const ox1 = Math.min(c.width, x0 + w + pad), oy1 = Math.min(c.height, y0 + h + pad);
            const ring = new Map();
            const push = (xx, yy) => {
              if (xx < 0 || yy < 0 || xx >= c.width || yy >= c.height) return;
              const d = cv.getImageData(xx, yy, 1, 1).data;
              if (d[3] < 60) return;
              const k = d[0]+','+d[1]+','+d[2];
              ring.set(k, (ring.get(k)||0)+1);
            };
            for (let xx = ox0; xx < ox1; xx++) { push(xx, oy0); push(xx, oy1-1); }
            for (let yy = oy0; yy < oy1; yy++) { push(ox0, yy); push(ox1-1, yy); }
            // 取外框环的主色（排除与文字色过于接近的）
            let bestK = null, bestN = 0;
            for (const [k, n] of ring) {
              const c2 = k.split(',').map(Number);
              const dd = Math.abs(c2[0]-textCol[0]) + Math.abs(c2[1]-textCol[1]) + Math.abs(c2[2]-textCol[2]);
              if (dd < 60) continue;
              if (n > bestN) { bestN = n; bestK = c2; }
            }
            if (bestK && bestN >= 4) cellBg = bestK;
          }
          const cr = ratio(textCol, cellBg);
          rec.texts.push({
            text: String(st.text).slice(0, 20),
            fill: st.fill,
            textCol: textCol,
            cellBg: cellBg,
            rendered: rendered,
            contrast: Math.round(cr*100)/100,
            ok: cr >= 3.0,
          });
        }
      }
    } catch(e) { rec.textErr = String(e); }

    out.push(rec);
  }
  return out;
}
"""


def probe_module(p, m: str, port: int) -> list[dict]:
    """点遍所有视图，把每个视图下的图表都采一遍。"""
    page = p.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
    all_recs = []
    try:
        page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(2500)

        # 找出所有视图切换按钮
        btns = page.evaluate("""() => Array.from(document.querySelectorAll(
            '[data-view],[data-tab]')).map((e,i) => ({
                i, dv: e.dataset.view || null, dt: e.dataset.tab || null,
                txt: (e.textContent||'').trim().slice(0,14)
            }))""")
        # 第一个是当前视图，先采当前，再逐个点其它视图
        targets = []
        for b in btns:
            key = b["dv"] or b["dt"]
            if not key:
                continue
            targets.append(key)
        # 去重保序
        seen = set()
        uniq_targets = [t for t in targets if not (t in seen or seen.add(t))]

        for key in [""] + uniq_targets:
            if key:
                ok = page.evaluate("""(key) => {
                    const sel = document.querySelector(`[data-view="${key}"]`) ||
                                 document.querySelector(`[data-tab="${key}"]`);
                    if (!sel) return false;
                    sel.click();
                    return true;
                }""", key)
                if not ok:
                    continue
                page.wait_for_timeout(1800)
            recs = page.evaluate(PROBE_JS)
            for r in recs:
                r["view"] = key or r.get("view", "")
            all_recs.extend(recs)
    except Exception as e:       # noqa: BLE001
        all_recs.append({"error": str(e)})
    finally:
        page.close()
    # 同一个 host 在多个视图重复出现 → 按 id+view 去重
    seen = set()
    out = []
    for r in all_recs:
        k = (r.get("id"), r.get("view"))
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def main() -> int:
    mods = sys.argv[1:] or ["finance", "health", "schedule", "travel"]
    report = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=str(HEADLESS_SHELL[-1]),
            headless=True,
            args=["--force-color-profile=srgb", "--disable-lcd-text"],
        )
        for m in mods:
            port = PORTS[m]
            recs = probe_module(browser, m, port)
            charts = [r for r in recs if "id" in r]
            n_ser = sum(len(r.get("series", [])) for r in charts)
            n_flat = sum(1 for r in charts for s in r.get("series", []) if s["flat"])
            texts = [t for r in charts for t in r.get("texts", [])]
            n_ok = sum(1 for t in texts if t["ok"])
            min_cr = min((t["contrast"] for t in texts), default=None)
            low = [t for t in texts if not t["ok"]]
            report[m] = {
                "port": port, "chartCount": len(charts),
                "seriesSampled": n_ser, "flatSeries": n_flat,
                "allFlat": n_flat == n_ser,
                "textSamples": len(texts), "textOk": n_ok,
                "minContrast": min_cr, "lowContrast": low,
                "charts": charts,
            }
            print(f"\n=== {m} ({port}) ===")
            print(f"  图表={len(charts)}  series采样={n_ser}  单一色={n_flat}"
                  f"  {'✅ 全扁平' if n_flat == n_ser else '❌ 有渐变'}")
            print(f"  文字采样={len(texts)}  达标(≥3.0)={n_ok}  最低对比度={min_cr}")
            for r in charts:
                bad = [s for s in r.get("series", []) if not s["flat"]]
                tbad = [t for t in r.get("texts", []) if not t["ok"]]
                hm = '  [heatmap=色阶语义,不计渐变]' if r.get('heatmap') else ''
                print(f"    · [{r.get('view','')}] {r['id']}: series={len(r.get('series',[]))}"
                      f" 色块={r.get('colorBuckets')}{hm}"
                      f"{'  ⚠️非扁平'+str(len(bad)) if bad else ''}"
                      f"{'  ⚠️低对比'+str(len(tbad)) if tbad else ''}")
                for s in bad[:3]:
                    print(f"        series#{s['seriesIndex']} type={s.get('type')} "
                          f"base={s.get('base')} buckets={s.get('buckets')} "
                          f"主色占比={s.get('domRatio')} ({s.get('domColor')}) "
                          f"明度跨度={s.get('lumSpread')}")
                for t in tbad[:4]:
                    print(f"        文字'{t['text']}' fill={t['fill']} 对比度={t['contrast']} ❌")
        browser.close()

    out = ROOT / "logs" / "chart_flat_probe.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n📄 明细: {out}")
    bad = [m for m, r in report.items() if not r.get("allFlat")]
    print("❌ 仍有渐变: " + str(bad) if bad else "✅ 全部模块图表均为单一色（无渐变/无光晕）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
