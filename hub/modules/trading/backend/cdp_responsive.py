#!/usr/bin/env python3
"""响应式回归：五档宽度下自选股/分析室/深度研判三页无横向溢出"""
import asyncio, json, subprocess, time, urllib.request
import websockets
from cdp_base import launch_chrome, kill_chrome, chrome_process_count, _cleanup_all

CHROME = "/Users/jiahu/Library/Caches/ms-playwright/chromium-1248/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
import os
PAGE = os.environ.get("TQ_PAGE", "file:///Users/jiahu/WorkBuddy/股票/AI-Trader/frontend/src/index.html")
PORT = 9336

class CDP:
    def __init__(self, ws): self.ws, self.id = ws, 0
    async def send(self, method, **params):
        self.id += 1; mid = self.id
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            m = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=60))
            if m.get("id") == mid:
                if "error" in m: raise RuntimeError(f"{method}: {m['error']}")
                return m.get("result", {})
    async def eval(self, expr, await_promise=False):
        r = await self.send("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=await_promise)
        if r.get("exceptionDetails"): return {"__error": str(r["exceptionDetails"])[:300]}
        return r.get("result", {}).get("value")

async def main():
    launch_chrome(PORT, f"/tmp/tq_resp_{int(time.time())}", window="1500,1000")
    ws_url = None
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=2) as r:
                pages = [t for t in json.load(r) if t.get("type") == "page"]
                if pages: ws_url = pages[0]["webSocketDebuggerUrl"]; break
        except Exception: pass
        await asyncio.sleep(0.5)
    async with websockets.connect(ws_url, max_size=40_000_000) as ws:
        cdp = CDP(ws)
        await cdp.send("Page.enable")
        await cdp.send("Network.enable")
        # ★ file:// 下 Chromium 会缓存旧版前端，导致改了代码不生效 → 必须禁用缓存
        await cdp.send("Network.setCacheDisabled", cacheDisabled=True); await cdp.send("Runtime.enable")
        await cdp.send("Page.navigate", url=PAGE)
        await asyncio.sleep(8)

        widths = [1500, 1024, 768, 390, 360]
        views = ["watchlist", "analysis", "deep", "trade", "replay"]
        results = []
        for w in widths:
            await cdp.send("Emulation.setDeviceMetricsOverride", width=w, height=900,
                           deviceScaleFactor=1, mobile=(w <= 768))
            await asyncio.sleep(0.6)
            for v in views:
                await cdp.eval(f"go('{v}')")
                await asyncio.sleep(1.4)
                r = await cdp.eval("""
                  (() => {
                    const de = document.documentElement;
                    const over = de.scrollWidth - de.clientWidth;
                    // 找出超宽元素
                    const wide = [];
                    document.querySelectorAll('.view.on *').forEach(el => {
                      const r = el.getBoundingClientRect();
                      if (r.width > de.clientWidth + 2 && !el.closest('.scroll')) {
                        wide.push(el.id || el.className || el.tagName);
                      }
                    });
                    return { over, wide: [...new Set(wide)].slice(0,4) };
                  })()
                """)
                ok = (r.get("over") or 0) <= 1
                results.append((f"{w}px / {v}", ok, f"溢出 {r.get('over')}px {r.get('wide') or ''}"))
                print(f"  {'✅' if ok else '❌'} {w}px {v:10s} 溢出={r.get('over')}px {r.get('wide') or ''}")

        print("\n" + "=" * 56)
        p = sum(1 for _, ok, _ in results if ok)
        print(f"响应式：{p}/{len(results)} 通过")
        print("=" * 56)

asyncio.run(main())

# ★ v3.6.0 显式清理 Chrome 进程组（atexit 再兜底一次）
#   之前的脚本只 pkill 主进程 → Chrome 子进程变孤儿 → 一次会话泄漏 100+ 进程 / 10GB
from cdp_base import _cleanup_all as _tq_cleanup  # noqa: E402
_tq_cleanup()
