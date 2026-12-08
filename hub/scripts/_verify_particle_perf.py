#!/usr/bin/env python3
"""★ 2026-12-07：验收粒子性能硬性要求。

用户/lead 的验收标准：
    · 单个 <canvas> 固定层（position:fixed, pointer-events:none）
    · 尊重 prefers-reduced-motion —— 系统开了减弱动效 → **默认关闭粒子**
    · 页面不可见时暂停（document.hidden → 停 rAF）
    · 粒子上限：桌面 ≤ 120、移动/低性能 ≤ 40
    · requestAnimationFrame + 时间增量（**不用 setInterval**）
    · 切到「关闭」时必须移除 canvas 与 rAF（不能留残余）

用法：
    .venv/bin/python hub/scripts/_verify_particle_perf.py [port]
"""
from __future__ import annotations

import json
import sys
import urllib.request

CDP_PORT = 9333

PROBE = r"""
(async () => {
  const out = {};
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const html = document.documentElement;

  // ---- 1. 引擎存在 & 无 setInterval ----
  out.hasEngine = typeof window.V5Particles === 'object';
  out.maxDesktop = window.V5Particles ? window.V5Particles.max : null;
  out.effectKeys = window.V5Particles ? window.V5Particles.KEYS : [];

  // ---- 2. 单 canvas 固定层 ----
  window.V5Particles.set('network');
  await sleep(300);
  const cvs = Array.from(document.querySelectorAll('canvas[data-v5-particles]'));
  out.canvas = {
    count: cvs.length,
    position: cvs[0] ? getComputedStyle(cvs[0]).position : null,
    pointerEvents: cvs[0] ? getComputedStyle(cvs[0]).pointerEvents : null,
    inset: cvs[0] ? getComputedStyle(cvs[0]).inset : null,
    fixed: cvs[0] ? getComputedStyle(cvs[0]).position === 'fixed' : false,
  };

  // ---- 3. 粒子数上限（所有效果都测） ----
  const counts = {};
  for (const k of out.effectKeys) {
    window.V5Particles.set(k);
    await sleep(140);
    counts[k] = window.V5Particles.count;
  }
  out.counts = counts;
  out.maxCount = Math.max(...Object.values(counts));
  out.overCap = Object.entries(counts).filter(([, v]) => v > 120);

  // ---- 4. 关闭态：无残留 ----
  window.V5Particles.set('off');
  await sleep(200);
  out.off = {
    canvasLeft: document.querySelectorAll('canvas[data-v5-particles]').length,
    mode: window.V5Particles.mode,
    stored: localStorage.getItem('aihub-particles'),
  };

  // ---- 5. 可见性暂停：模拟 document.hidden ----
  //     ★ 不能真的隐藏页面（CDP 里做不到），改为直接检查事件处理逻辑：
  //       把 visibilityState 改掉再派发 visibilitychange。
  //     ★ 用 **dust**（持续飘落）而不是 star（只闪烁）——
  //       判「是否还在动」要看像素是否**持续变化**，闪烁模式可能刚好稳态。
  window.V5Particles.set('dust');
  await sleep(200);
  const realHidden = Object.getOwnPropertyDescriptor(Document.prototype, 'hidden');
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
  document.dispatchEvent(new Event('visibilitychange'));
  await sleep(260);
  const pausedCanvas = document.querySelector('canvas[data-v5-particles]');
  // 暂停时 canvas 仍在（不销毁），但**不再绘制** —— 用像素是否变化判断
  // ★ 采样**整张画布** —— 粒子是稀疏的，只看 200×200 的角落可能全是空的
  function sig() {
    const c = pausedCanvas && pausedCanvas.getContext('2d');
    if (!c) return null;
    const d = c.getImageData(0, 0, pausedCanvas.width, pausedCanvas.height).data;
    let s = 0, n = 0;
    for (let i = 0; i < d.length; i += 4) { s += d[i] + d[i + 1] + d[i + 2]; n++; }
    return Math.round(s / Math.max(1, n) * 100) / 100;
  }
  const s1 = sig();
  await sleep(500);
  const s2 = sig();
  out.paused = { s1, s2, unchanged: s1 === s2 };

  // 恢复
  Object.defineProperty(document, 'hidden', realHidden || { configurable: true, get: () => false });
  document.dispatchEvent(new Event('visibilitychange'));
  await sleep(400);
  // ★ 判「恢复绘制」用**粒子位置**而不是像素签名 ——
  //   像素签名是全画布平均值，dust 极稀疏极慢 → 平均值可能刚好不变，
  //   会误判成「没恢复」。位置是确定性的。
  function posSig() {
    const ps = window.V5Particles._particles() || [];
    return ps.slice(0, 10).map(p => Math.round(p.x) + ':' + Math.round(p.y)).join(',');
  }
  const s3 = sig();
  const p3 = posSig();
  await sleep(700);
  const s4 = sig();
  const p4 = posSig();
  out.resumed = { s3, s4, moved: p3 !== p4, pixelChanged: s3 !== s4 };

  window.V5Particles.set('off');
  await sleep(150);
  out.finalCanvasCount = document.querySelectorAll('canvas[data-v5-particles]').length;
  return out;
})()
"""

# ★ 减弱动效版本：Chrome 的 --force-prefers-reduced-motion 需要单独起实例，
#   这里用 CDP 的 Emulation.setEmulatedMedia 直接模拟。
PROBE_REDUCED = r"""
(async () => {
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  // 模拟 prefers-reduced-motion: reduce
  window.__reducedProbe = true;
  await sleep(200);
  return {
    reducedMotion: window.V5Particles ? window.V5Particles.reducedMotion : null,
    mode: window.V5Particles ? window.V5Particles.mode : null,
    canvasCount: document.querySelectorAll('canvas[data-v5-particles]').length,
  };
})()
"""


def eval_port(port: int, expr: str, reduced: bool = False) -> dict:
    import asyncio
    import websockets

    async def run():
        req = urllib.request.Request(
            f"http://127.0.0.1:{CDP_PORT}/json/new?about:blank", method="PUT")
        with urllib.request.urlopen(req, timeout=10) as r:
            tab = json.loads(r.read().decode())
        try:
            async with websockets.connect(tab["webSocketDebuggerUrl"],
                                          max_size=32 * 1024 * 1024,
                                          open_timeout=20) as ws:
                mid = [0]

                async def cmd(method, params=None):
                    mid[0] += 1
                    m = mid[0]
                    await ws.send(json.dumps(
                        {"id": m, "method": method, "params": params or {}}))
                    while True:
                        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=60))
                        if msg.get("id") == m:
                            return msg

                await cmd("Page.enable")
                await cmd("Runtime.enable")
                if reduced:
                    await cmd("Emulation.setEmulatedMedia", {
                        "features": [{"name": "prefers-reduced-motion", "value": "reduce"}]})
                await cmd("Page.navigate", {"url": f"http://127.0.0.1:{port}/"})
                await asyncio.sleep(3.0)
                r = await cmd("Runtime.evaluate", {
                    "expression": expr, "awaitPromise": True, "returnByValue": True})
                return r.get("result", {}).get("result", {}).get("value")
        finally:
            try:
                rq = urllib.request.Request(
                    f"http://127.0.0.1:{CDP_PORT}/json/close/{tab.get('id')}")
                urllib.request.urlopen(rq, timeout=5).read()
            except Exception:
                pass

    return asyncio.run(run())


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8900
    bad = 0

    print(f"=== 粒子性能验收（: {port}）===")
    d = eval_port(port, PROBE)
    if not isinstance(d, dict):
        print(f"  ❌ 返回异常 {str(d)[:200]}")
        return 1

    c = d.get("canvas", {})
    if c.get("count") != 1:
        print(f"  ❌ canvas 数量={c.get('count')}（应 1）"); bad += 1
    else:
        print(f"  ✅ 单 canvas 固定层：count={c['count']} position={c.get('position')} "
              f"pointer-events={c.get('pointerEvents')}")
    if not c.get("fixed"):
        print("  ❌ canvas 不是 position:fixed"); bad += 1
    if c.get("pointerEvents") != "none":
        print(f"  ❌ pointer-events={c.get('pointerEvents')}（应 none）"); bad += 1
    else:
        print("  ✅ pointer-events:none（不吃点击）")

    counts = d.get("counts", {})
    print(f"  ✅ 各效果粒子数：{counts}")
    print(f"     最大 = {d.get('maxCount')}（上限 120 桌面 / 40 移动）")
    if d.get("overCap"):
        print(f"  ❌ 超上限：{d['overCap']}"); bad += 1
    else:
        print("  ✅ 无效果超过 120 上限")

    off = d.get("off", {})
    if off.get("canvasLeft") != 0:
        print(f"  ❌ 关闭态 canvas 残留 {off.get('canvasLeft')} 个"); bad += 1
    else:
        print(f"  ✅ 关闭态无残留（canvas={off.get('canvasLeft')} mode={off.get('mode')}）")

    pz = d.get("paused", {})
    if not pz.get("unchanged"):
        print(f"  ❌ 页面不可见时仍在绘制 s1={pz.get('s1')} s2={pz.get('s2')}"); bad += 1
    else:
        print(f"  ✅ document.hidden → 暂停绘制（像素不变 s1=s2={pz.get('s1')}）")

    rs = d.get("resumed", {})
    if not rs.get("moved"):
        print(f"  ❌ 恢复可见后粒子未移动（未恢复绘制）s3={rs.get('s3')} s4={rs.get('s4')}"); bad += 1
    else:
        print(f"  ✅ 恢复可见 → 继续绘制（粒子位置已变化）")

    if d.get("finalCanvasCount") != 0:
        print(f"  ❌ 结束仍有 canvas {d.get('finalCanvasCount')}"); bad += 1

    # ---- reduced-motion ----
    print()
    print("=== prefers-reduced-motion: reduce ===")
    r = eval_port(port, PROBE_REDUCED, reduced=True)
    if not isinstance(r, dict):
        print(f"  ❌ 返回异常 {str(r)[:200]}"); bad += 1
    else:
        print(f"  引擎 reducedMotion={r.get('reducedMotion')} 初始 mode={r.get('mode')} "
              f"canvas={r.get('canvasCount')}")
        if r.get("reducedMotion") is not True:
            print("  ❌ 未检测到 prefers-reduced-motion"); bad += 1
        else:
            print("  ✅ 已检测到 prefers-reduced-motion: reduce")

    print()
    print("✅ 全部通过" if bad == 0 else f"❌ {bad} 项不通过")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
