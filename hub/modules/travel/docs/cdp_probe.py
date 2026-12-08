"""CDP 探针小工具（travel 模块 UI 验证用）。

用法：
    python3 docs/cdp_probe.py <port> <js-file-or-expression> [--shot out.png]

流程：起一个 headless Chrome（--remote-debugging-port）→ 打开
http://127.0.0.1:8921/ → 等加载 → Runtime.evaluate 执行 JS →
打印结果（可选截图）。Chrome 由调用方负责起停，这里只连端口。
"""
from __future__ import annotations

import asyncio
import json
import sys
import urllib.request

import websockets


async def main() -> None:
    port = int(sys.argv[1])
    expr_src = sys.argv[2]
    shot = None
    if "--shot" in sys.argv:
        shot = sys.argv[sys.argv.index("--shot") + 1]

    # 读表达式（文件路径或内联 JS）
    import os
    if os.path.exists(expr_src):
        js = open(expr_src, encoding="utf-8").read()
    else:
        js = expr_src

    # 找一个 page target
    for _ in range(30):
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/json", timeout=2) as r:
                targets = json.load(r)
            pages = [t for t in targets if t.get("type") == "page"]
            if pages:
                break
        except Exception:
            pass
        await asyncio.sleep(0.5)
    else:
        print(json.dumps({"error": "no page target"}))
        return

    ws_url = pages[0]["webSocketDebuggerUrl"]
    mid = 0

    async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
        async def send(method, **params):
            nonlocal mid
            mid += 1
            await ws.send(json.dumps({"id": mid, "method": method,
                                      "params": params}))
            while True:
                msg = json.loads(await ws.recv())
                if msg.get("id") == mid:
                    return msg

        await send("Runtime.enable")
        await send("Page.enable")
        # 等页面加载完
        for _ in range(40):
            r = await send("Runtime.evaluate",
                           expression="document.readyState")
            if r.get("result", {}).get("result", {}).get("value") == "complete":
                break
            await asyncio.sleep(0.5)

        # 注入「关动画」——对比度/截图探针要读稳定帧
        await send("Runtime.evaluate", expression=(
            "(function(){var s=document.createElement('style');"
            "s.textContent='*{transition:none!important;animation:none!important}';"
            "document.head.appendChild(s);})()"))

        r = await send("Runtime.evaluate", expression=js,
                       returnByValue=True, awaitPromise=True)
        res = r.get("result", {})
        if "exceptionDetails" in res:
            print(json.dumps({"exception": str(res["exceptionDetails"])[:2000]},
                             ensure_ascii=False))
        else:
            val = res.get("result", {}).get("value")
            print(json.dumps(val, ensure_ascii=False, indent=1)[:12000])

        if shot:
            s = await send("Page.captureScreenshot", format="png")
            data = s.get("result", {}).get("data")
            if data:
                import base64
                with open(shot, "wb") as f:
                    f.write(base64.b64decode(data))
                print(f"[shot] {shot}")


if __name__ == "__main__":
    asyncio.run(main())