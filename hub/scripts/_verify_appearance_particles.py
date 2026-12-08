#!/usr/bin/env python3
"""★ 2026-12-07：验收「统一外观按钮组 + 页面粒子效果」。

验收项（对应用户原话）：
    1. 三个按钮（月亮/太阳、彩色板、粒子）位置一致、行为一致
    2. 主题二态（light/dark），auto 已归一化并回写
    3. 配色 ≥4 档，同一档全站一致
    4. 粒子 ≥7 种，面板可选，性能达标（粒子上限 + reduced-motion）
    5. 粒子颜色跟随明暗主题
    6. 12 模块共享层一致
    7. 明暗双主题 0/0 + 零 emoji

用法：
    .venv/bin/python hub/scripts/_verify_appearance_particles.py [port ...]
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import urllib.request

# (名字, 端口) —— 只测有页面的模块
TARGETS = [
    ("工作台", 8900),
    ("fortune", 8913),
    ("plant", 8918),
    ("lottery", 8923),
    ("docbeautify", 8924),
    ("ebookwall", 8928),
    ("imagegen", 8916),
    ("manju", 8917),
    ("pccleaner", 8927),
    ("trading", 8910),
]

PROBE = r"""
(async () => {
  const out = { url: location.href, ok: false, err: null };
  try {
    const sleep = (ms) => new Promise(r => setTimeout(r, ms));
    await sleep(900);
    const doc = document.documentElement;

    // ---- 1. 外观按钮组 ----
    const group = document.querySelector('[data-v5-appearance-group]');
    const items = group ? Array.from(group.querySelectorAll('[data-v5-appearance-item]')) : [];
    out.group = {
      found: !!group,
      count: items.length,
      kinds: items.map(b => b.getAttribute('data-v5-appearance-item')),
      hasTheme: !!document.querySelector('[data-v5-theme-btn]'),
      hasAtmos: !!document.querySelector('[data-v5-atmos-btn]'),
      hasParticle: !!document.querySelector('[data-v5-particle-btn]'),
      svgFilled: items.every(b => b.querySelector('svg')),
    };

    // ---- 2. 主题二态 ----
    const stored = localStorage.getItem('aihub-theme');
    out.theme = { stored: stored, attr: doc.getAttribute('data-theme') };
    // 点一下主题按钮 → 应在 light/dark 之间切换
    const tb = document.querySelector('[data-v5-theme-btn]');
    const before = doc.getAttribute('data-theme');
    if (tb) tb.click();
    await sleep(120);
    const after = doc.getAttribute('data-theme');
    out.theme.afterClick = after;
    out.theme.twoState = (before === 'light' || before === 'dark')
                       && (after === 'light' || after === 'dark') && before !== after;
    out.theme.storedAfterClick = localStorage.getItem('aihub-theme');
    if (tb) tb.click();  // 复位
    await sleep(80);

    // ---- 3. 配色 4 档 ----
    const ab = document.querySelector('[data-v5-atmos-btn]');
    const atmosSeq = [];
    if (ab) {
      for (let i = 0; i < 5; i++) {
        atmosSeq.push(doc.getAttribute('data-atmos') || 'std');
        ab.click();
        await sleep(80);
      }
    }
    out.atmos = {
      seq: atmosSeq,
      unique: Array.from(new Set(atmosSeq)).sort(),
      stored: localStorage.getItem('aihub-atmos'),
    };
    // 复位到标准
    localStorage.setItem('aihub-atmos', 'std');
    if (doc.hasAttribute('data-atmos')) doc.removeAttribute('data-atmos');

    // ---- 4. 粒子引擎 ----
    out.particlesApi = {
      hasEngine: typeof window.V5Particles === 'object',
      effects: (window.V5Particles && window.V5Particles.EFFECTS || []).map(e => e.key),
      effectCount: (window.V5Particles && window.V5Particles.EFFECTS || []).length,
      max: window.V5Particles ? window.V5Particles.max : null,
      reducedMotion: window.V5Particles ? window.V5Particles.reducedMotion : null,
    };

    // ---- 5. 逐个粒子效果：切过去，看 canvas / 粒子数 / 颜色 ----
    const results = [];
    const keys = (window.V5Particles && window.V5Particles.KEYS) || [];
    for (const k of keys) {
      window.V5Particles.set(k);
      await sleep(160);
      const cv = document.querySelector('canvas[data-v5-particles]');
      results.push({
        key: k,
        canvas: !!cv,
        count: window.V5Particles ? window.V5Particles.count : -1,
        fixed: cv ? getComputedStyle(cv).position : null,
        pe: cv ? getComputedStyle(cv).pointerEvents : null,
        z: cv ? getComputedStyle(cv).zIndex : null,
        canvasCount: document.querySelectorAll('canvas[data-v5-particles]').length,
      });
    }
    out.particleRuns = results;

    // ---- 6. 关闭态：必须移除 canvas ----
    window.V5Particles.set('off');
    await sleep(160);
    out.offState = {
      canvasGone: document.querySelectorAll('canvas[data-v5-particles]').length === 0,
      mode: window.V5Particles ? window.V5Particles.mode : null,
      stored: localStorage.getItem('aihub-particles'),
    };

    // ---- 7. 粒子颜色跟随主题（读 canvas 实际像素） ----
    window.V5Particles.set('star');
    await sleep(320);
    const cv2 = document.querySelector('canvas[data-v5-particles]');
    function sampleInk() {
      if (!cv2) return null;
      const c = cv2.getContext('2d');
      const d = c.getImageData(0, 0, cv2.width, cv2.height).data;
      let best = null, bestA = 0;
      for (let i = 0; i < d.length; i += 4) {
        if (d[i + 3] > bestA) { bestA = d[i + 3]; best = [d[i], d[i+1], d[i+2], d[i+3]]; }
      }
      return best;
    }
    doc.setAttribute('data-theme', 'light');
    document.dispatchEvent(new CustomEvent('themechange'));
    await sleep(400);
    const lightInk = sampleInk();
    doc.setAttribute('data-theme', 'dark');
    document.dispatchEvent(new CustomEvent('themechange'));
    await sleep(400);
    const darkInk = sampleInk();
    out.ink = {
      light: lightInk,
      dark: darkInk,
      // 亮色主题 → 粒子应是**深色**（亮度低）；暗色主题 → 粒子应是**亮色**
      lightIsDark: lightInk ? (lightInk[0] + lightInk[1] + lightInk[2]) / 3 < 160 : null,
      darkIsLight: darkInk ? (darkInk[0] + darkInk[1] + darkInk[2]) / 3 > 160 : null,
    };

    // ---- 8. 面板：点粒子按钮应弹出面板 ----
    doc.setAttribute('data-theme', 'light');
    document.dispatchEvent(new CustomEvent('themechange'));
    const pb = document.querySelector('[data-v5-particle-btn]');
    if (pb) { pb.click(); await sleep(260); }
    const panel = document.querySelector('[data-v5-particle-panel]');
    out.panel = {
      opened: !!panel,
      items: panel ? panel.querySelectorAll('.v5-particle-item').length : 0,
      hasOff: panel ? !!panel.querySelector('[data-particle-key="off"]') : false,
      svgIcons: panel ? Array.from(panel.querySelectorAll('.v5-particle-item-ico')).every(s => s.querySelector('svg')) : false,
    };
    if (panel) {
      // 点「雪花」→ 应生效
      const snow = panel.querySelector('[data-particle-key="snow"]');
      if (snow) { snow.click(); await sleep(260); }
      out.panel.selected = window.V5Particles ? window.V5Particles.mode : null;
      out.panel.panelClosed = !document.querySelector('[data-v5-particle-panel]');
    }
    window.V5Particles.set('off');

    // ---- 9. 零 emoji 检测（渲染出来的文字） ----
    const emo = /[\u{1F300}-\u{1FAFF}\u{1F000}-\u{1F2FF}\u{1F900}-\u{1F9FF}]/u;
    const emojiHits = [];
    // ★ 只扫**真正渲染出来的文字** —— 跳过 <script>/<style> 里的注释
    //   （源码注释里提到 emoji 是正常的，不是渲染输出）
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
      acceptNode: function (n) {
        const p = n.parentNode;
        if (!p) return NodeFilter.FILTER_REJECT;
        const tag = (p.nodeName || '').toLowerCase();
        if (tag === 'script' || tag === 'style') return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }
    });
    let nd;
    while ((nd = walk.nextNode())) {
      const t = (nd.nodeValue || '').trim();
      if (!t) continue;
      if (emo.test(t)) emojiHits.push(t.slice(0, 40));
    }
    // 按钮内联 emoji 也查
    document.querySelectorAll('button, [role="button"]').forEach(b => {
      if (emo.test(b.textContent || '')) emojiHits.push('[btn] ' + b.textContent.trim().slice(0, 30));
    });
    out.emoji = { hits: emojiHits.slice(0, 12), count: emojiHits.length };

    out.ok = true;
  } catch (e) {
    out.err = String(e && e.stack || e);
  }
  return out;
})()
"""


CDP_PORT = 9333


def cdp_eval(port: int, expr: str, timeout: float = 60.0) -> dict:
    """用 Chrome DevTools Protocol 在 http://127.0.0.1:<port> 上求值。

    ★ 每次调用**新建一个独立标签页**，测完关掉 ——
      避免不同模块互相干扰（同一个 tab 里导航会丢状态）。
    ★ 用 websockets 库做真正的 WebSocket 握手
      （直接开裸 socket 发 HTTP 会被 Chrome 立刻断开）。
    """
    import asyncio
    import websockets

    async def run():
        # ★ 新版 Chrome 的 /json/new 只接受 PUT（GET → 405）
        req = urllib.request.Request(
            f"http://127.0.0.1:{CDP_PORT}/json/new?about:blank", method="PUT")
        with urllib.request.urlopen(req, timeout=10) as r:
            newtab = json.loads(r.read().decode())
        tab_id = newtab.get("id")
        ws_url = newtab["webSocketDebuggerUrl"]

        try:
            async with websockets.connect(ws_url, max_size=32 * 1024 * 1024,
                                          open_timeout=20) as ws:
                mid = [0]

                async def cmd(method, params=None, wait=True):
                    mid[0] += 1
                    m = mid[0]
                    await ws.send(json.dumps(
                        {"id": m, "method": method, "params": params or {}}))
                    if not wait:
                        return None
                    while True:
                        raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                        msg = json.loads(raw)
                        if msg.get("id") == m:
                            return msg

                await cmd("Page.enable")
                await cmd("Runtime.enable")
                await cmd("Page.navigate", {"url": f"http://127.0.0.1:{port}/"})
                await asyncio.sleep(3.2)
                r = await cmd("Runtime.evaluate", {
                    "expression": expr,
                    "awaitPromise": True,
                    "returnByValue": True,
                })
                return r
        finally:
            try:
                req2 = urllib.request.Request(
                    f"http://127.0.0.1:{CDP_PORT}/json/close/{tab_id}",
                    method="GET")
                with urllib.request.urlopen(req2, timeout=5) as r2:
                    r2.read()
            except Exception:
                pass

    try:
        return asyncio.run(run())
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def main() -> int:
    ports = [int(a) for a in sys.argv[1:]] or [p for _, p in TARGETS]
    names = dict(TARGETS)
    bad = 0
    for port in ports:
        label = names.get(port, f"port{port}")
        try:
            cdp = cdp_eval(port, PROBE)
        except Exception as e:
            print(f"  ❌ {label:12} :{port}  连接失败 {e}")
            bad += 1
            continue
        if not isinstance(cdp, dict) or cdp.get("error"):
            print(f"  ❌ {label:12} :{port}  {str(cdp)[:220]}")
            bad += 1
            continue
        res = cdp.get("result", {})
        if res.get("exceptionDetails"):
            print(f"  ❌ {label:12} :{port}  JS 异常: "
                  f"{json.dumps(res['exceptionDetails'], ensure_ascii=False)[:300]}")
            bad += 1
            continue
        out = res.get("result", {}).get("value")
        if not isinstance(out, dict):
            print(f"  ❌ {label:12} :{port}  返回异常: {str(out)[:200]}")
            bad += 1
            continue
        if out.get("err"):
            print(f"  ❌ {label:12} :{port}  JS 异常: {out['err'][:220]}")
            bad += 1
            continue

        g = out.get("group", {})
        p = out.get("particlesApi", {})
        runs = out.get("particleRuns", [])
        ink = out.get("ink", {})
        panel = out.get("panel", {})
        off = out.get("offState", {})
        th = out.get("theme", {})
        at = out.get("atmos", {})
        em = out.get("emoji", {})

        probs = []
        if not g.get("found") or g.get("count") != 3:
            probs.append(f"外观组={g.get('count')}（应 3）")
        if not g.get("svgFilled"):
            probs.append("按钮图标未填 SVG")
        if not th.get("twoState"):
            probs.append(f"主题非二态 {th.get('attr')}→{th.get('afterClick')}")
        if th.get("storedAfterClick") not in ("light", "dark"):
            probs.append(f"localStorage 未回写归一化 ({th.get('storedAfterClick')})")
        if len(at.get("unique", [])) < 4:
            probs.append(f"配色档位={at.get('unique')}（应 ≥4）")
        if p.get("effectCount", 0) < 8:
            probs.append(f"粒子效果数={p.get('effectCount')}（应 ≥8 含关闭）")
        if not off.get("canvasGone"):
            probs.append("关闭态未移除 canvas")
        non_off = [r for r in runs if r["key"] != "off"]
        over = [r for r in non_off if r["count"] > 120]
        if over:
            probs.append(f"粒子超上限 {[(r['key'], r['count']) for r in over]}")
        badpos = [r for r in non_off if r["fixed"] != "fixed" or r["pe"] != "none"]
        if badpos:
            probs.append(f"canvas 定位/穿透错 {[r['key'] for r in badpos]}")
        multi = [r for r in runs if r["canvasCount"] != 1]
        if multi:
            probs.append(f"canvas 数量≠1 {[ (r['key'], r['canvasCount']) for r in multi]}")
        if ink.get("lightIsDark") is False or ink.get("darkIsLight") is False:
            probs.append(f"粒子色未跟随主题 light={ink.get('light')} dark={ink.get('dark')}")
        if not panel.get("opened") or panel.get("items", 0) < 9:
            probs.append(f"粒子面板 items={panel.get('items')}")
        if em.get("count", 0) > 0:
            probs.append(f"emoji {em.get('hits')}")

        status = "✅" if not probs else "❌"
        if probs:
            bad += 1
        print(f"  {status} {label:12} :{port}  组={g.get('count')} 主题={th.get('attr')}→{th.get('afterClick')} "
              f"配色={len(at.get('unique', []))}档 粒子={p.get('effectCount')}种 "
              f"上限={p.get('max')} 面板={panel.get('items')}项 "
              f"最大粒子数={max([r['count'] for r in runs], default=0)}")
        for pr in probs:
            print(f"       ↳ {pr}")
    print()
    print(f"{'✅ 全部通过' if bad == 0 else f'❌ {bad} 个页面有问题'}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
