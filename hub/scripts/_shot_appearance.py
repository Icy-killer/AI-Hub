#!/usr/bin/env python3
"""★ 2026-12-07：给「外观按钮组」和「粒子面板」截图留证。

用法：
    .venv/bin/python hub/scripts/_shot_appearance.py <app_port> [out_dir]
"""
from __future__ import annotations

import base64
import json
import sys
import time
import urllib.request

CDP_PORT = 9333

SCRIPT = r"""
(async () => {
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  await sleep(800);
  const html = document.documentElement;
  const btn = document.querySelector('[data-v5-particle-btn]');
  if (btn) { btn.click(); await sleep(400); }
  // 顺便把组里的按钮位置信息带出来（用于验证「位置一致」）
  const group = document.querySelector('[data-v5-appearance-group]');
  const rects = {};
  if (group) {
    const gr = group.getBoundingClientRect();
    rects.group = { x: Math.round(gr.x), y: Math.round(gr.y),
                    w: Math.round(gr.width), h: Math.round(gr.height) };
    group.querySelectorAll('[data-v5-appearance-item]').forEach(b => {
      const r = b.getBoundingClientRect();
      rects[b.getAttribute('data-v5-appearance-item')] =
        { x: Math.round(r.x), y: Math.round(r.y),
          w: Math.round(r.width), h: Math.round(r.height) };
    });
  }
  const panel = document.querySelector('[data-v5-particle-panel]');
  const items = panel ? Array.from(panel.querySelectorAll('.v5-particle-item')).map(i => ({
    key: i.getAttribute('data-particle-key'),
    label: i.querySelector('.v5-particle-item-label').textContent,
    hasSvg: !!i.querySelector('svg'),
    on: i.classList.contains('on'),
  })) : [];
  return { rects, items };
})()
"""


def shot(port: int, out: str, js: str = "") -> dict:
    import asyncio
    import websockets

    async def run():
        req = urllib.request.Request(
            f"http://127.0.0.1:{CDP_PORT}/json/new?http://127.0.0.1:{port}/",
            method="PUT")
        tab = json.loads(urllib.request.urlopen(req, timeout=10).read().decode())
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
                await asyncio.sleep(3.4)
                if js:
                    await cmd("Runtime.evaluate", {
                        "expression": js, "awaitPromise": True, "returnByValue": True})
                r = await cmd("Page.captureScreenshot", {"format": "png"})
                data = base64.b64decode(r["result"]["data"])
                with open(out, "wb") as f:
                    f.write(data)
                # 同时取脚本数据
                info = await cmd("Runtime.evaluate", {
                    "expression": SCRIPT, "awaitPromise": True, "returnByValue": True})
                return info.get("result", {}).get("result", {}).get("value")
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
    outdir = sys.argv[2] if len(sys.argv) > 2 else "/tmp/aihub-shots"
    import os
    os.makedirs(outdir, exist_ok=True)

    # 1) 面板打开的截图
    info = shot(port, f"{outdir}/appearance-panel-{port}.png")
    print(f"  📸 {outdir}/appearance-panel-{port}.png")
    if isinstance(info, dict):
        print("  面板项：", json.dumps(info.get("items"), ensure_ascii=False))
        print("  位置  ：", json.dumps(info.get("rects"), ensure_ascii=False))

    # 2) 换成「雪花」效果后的截图
    js = """
    (async () => {
      const sleep = (ms) => new Promise(r => setTimeout(r, ms));
      window.V5Particles.set('snow');
      await sleep(700);
      return true;
    })()
    """
    shot(port, f"{outdir}/particles-snow-{port}.png", js=js)
    print(f"  📸 {outdir}/particles-snow-{port}.png")

    # 3) 换成「光点连线」
    js2 = """
    (async () => {
      const sleep = (ms) => new Promise(r => setTimeout(r, ms));
      window.V5Particles.set('network');
      await sleep(700);
      return true;
    })()
    """
    shot(port, f"{outdir}/particles-network-{port}.png", js=js2)
    print(f"  📸 {outdir}/particles-network-{port}.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
