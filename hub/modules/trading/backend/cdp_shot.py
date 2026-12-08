#!/usr/bin/env python3
"""
CDP 截图脚本 — 用于排版审计与改版对比
用法:
  .venv/bin/python cdp_shot.py <输出目录> [宽 高]
逐页截图 6 个 Tab（整页 + 首屏）
"""
import asyncio, base64, json, os, subprocess, sys, time, urllib.request
import websockets
from cdp_base import launch_chrome, kill_chrome, chrome_process_count, _cleanup_all

CHROME = "/Users/jiahu/Library/Caches/ms-playwright/chromium-1248/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"
# ★ 支持 TQ_PAGE 覆盖（打打包版时必须用 http://127.0.0.1:PORT/）
#   file:// 协议下前端会走 API='http://127.0.0.1:8000' → 全部接口失败 → 截到空页面
DEFAULT_PAGE = "file:///Users/jiahu/WorkBuddy/股票/AI-Trader/frontend/src/index.html"
PAGE = os.environ.get("TQ_PAGE") or DEFAULT_PAGE
PORT = int(os.environ.get("TQ_CDP_PORT") or 9345)

TABS = ["cockpit", "watchlist", "analysis", "deep", "trade", "replay"]


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.id = 0

    async def send(self, method, **params):
        self.id += 1
        mid = self.id
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            raw = await asyncio.wait_for(self.ws.recv(), timeout=120)
            msg = json.loads(raw)
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})
            # 事件忽略

    async def eval(self, expr, await_promise=False):
        r = await self.send("Runtime.evaluate", expression=expr,
                            returnByValue=True, awaitPromise=await_promise)
        if r.get("exceptionDetails"):
            return {"__error": str(r["exceptionDetails"])[:400]}
        return r.get("result", {}).get("value")

    async def shot(self, path, full=False):
        params = {"format": "png"}
        if full:
            m = await self.send("Page.getLayoutMetrics")
            cs = m.get("cssContentSize") or m.get("contentSize")
            params["captureBeyondViewport"] = True
            params["clip"] = {"x": 0, "y": 0, "width": cs["width"],
                              "height": min(cs["height"], 12000), "scale": 1}
        r = await self.send("Page.captureScreenshot", **params)
        data = base64.b64decode(r["data"])
        with open(path, "wb") as f:
            f.write(data)
        return len(data)


async def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/tq_shots"
    width = int(sys.argv[2]) if len(sys.argv) > 2 else 1600
    height = int(sys.argv[3]) if len(sys.argv) > 3 else 1000
    os.makedirs(out, exist_ok=True)

    launch_chrome(PORT, f"/tmp/tq_shot_{int(time.time())}", window="1500,1000")

    ws_url = None
    for _ in range(60):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=2) as r:
                tabs = [t for t in json.load(r) if t.get("type") == "page"]
                if tabs:
                    ws_url = tabs[0]["webSocketDebuggerUrl"]
                    break
        except Exception:
            pass
        await asyncio.sleep(0.5)
    if not ws_url:
        print("❌ Chrome 未启动")
        return

    async with websockets.connect(ws_url, max_size=80 * 1024 * 1024) as ws:
        cdp = CDP(ws)
        await cdp.send("Page.enable")
        await cdp.send("Runtime.enable")
        await cdp.send("Emulation.setDeviceMetricsOverride",
                       width=width, height=height, deviceScaleFactor=1, mobile=False)
        await cdp.send("Page.navigate", url=PAGE)
        await asyncio.sleep(4)

        for tab in TABS:
            await cdp.eval(f"go('{tab}')")
            await asyncio.sleep(2.5)
            # 触发一些内容加载
            if tab == "analysis":
                await cdp.eval("analyzeNow()")
                await asyncio.sleep(4)
            if tab == "deep":
                await cdp.eval("runDeepAnalysis(true)")
                await asyncio.sleep(3)
            n = await cdp.shot(f"{out}/{tab}_fold.png", full=False)
            print(f"  首屏 {tab}: {n//1024}KB")
            n = await cdp.shot(f"{out}/{tab}_full.png", full=True)
            print(f"  整页 {tab}: {n//1024}KB")

        # 量测：间距/字号/层级
        metrics = await cdp.eval("""
        (() => {
          const out = {};
          const cs = getComputedStyle(document.body);
          out.body = { font: cs.fontFamily, size: cs.fontSize, bg: cs.backgroundColor };
          // 卡片
          const card = document.querySelector('#v-cockpit .card');
          if (card) {
            const c = getComputedStyle(card);
            const h = card.querySelector('.card-h');
            const b = card.querySelector('.card-b');
            out.card = { radius: c.borderRadius, margin: c.marginBottom, shadow: c.boxShadow.slice(0,60),
                         padH: h ? getComputedStyle(h).padding : null,
                         padB: b ? getComputedStyle(b).padding : null };
          }
          // 各 view 的高度与卡片数
          out.views = {};
          document.querySelectorAll('.view').forEach(v => {
            const cards = v.querySelectorAll('.card');
            out.views[v.id] = { h: v.scrollHeight, cards: cards.length };
          });
          // 字号分布
          const sizes = {};
          document.querySelectorAll('#v-cockpit *').forEach(el => {
            if (!el.children.length && el.textContent.trim()) {
              const s = getComputedStyle(el).fontSize;
              sizes[s] = (sizes[s]||0)+1;
            }
          });
          out.fontSizes = sizes;
          return out;
        })()
        """)
        print(json.dumps(metrics, ensure_ascii=False, indent=2))

    subprocess.run(["pkill", "-f", f"remote-debugging-port={PORT}"])
    print(f"\n✅ 截图已保存到 {out}")


if __name__ == "__main__":
    asyncio.run(main())

# ★ v3.6.0 显式清理 Chrome 进程组（atexit 再兜底一次）
#   之前的脚本只 pkill 主进程 → Chrome 子进程变孤儿 → 一次会话泄漏 100+ 进程 / 10GB
from cdp_base import _cleanup_all as _tq_cleanup  # noqa: E402
_tq_cleanup()
