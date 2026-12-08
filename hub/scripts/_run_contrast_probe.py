#!/usr/bin/env python3
"""★ 2026-12-07：对指定模块跑对比度探针（light / dark 双主题）。

用法：
    .venv/bin/python hub/scripts/_run_contrast_probe.py <app_port> [theme ...]

原理：
    先用 CDP 在 9333 打开 http://127.0.0.1:<app_port>/ ，
    再调用权威探针 /tmp/contrast_dom.py（它自己连 9333 取当前 tab）。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request

CDP_PORT = 9333
PROBE = "/tmp/contrast_dom.py"


def open_tab(url: str = "about:blank"):
    """新建标签页。★ URL 必须真的传进去 ——
    Chrome 的 /json/new?<url> 会**自动导航**到该地址，
    探针连的就是「第一个 page 类型 target」，所以这里直接给最终 URL。"""
    req = urllib.request.Request(
        f"http://127.0.0.1:{CDP_PORT}/json/new?{url}", method="PUT")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


def close_tab(tid: str):
    try:
        rq = urllib.request.Request(
            f"http://127.0.0.1:{CDP_PORT}/json/close/{tid}")
        urllib.request.urlopen(rq, timeout=5).read()
    except Exception:
        pass


def close_other_pages():
    """关掉除 about:blank 以外的所有 page 标签页 —— 保证探针读到的是我们刚开的那个。"""
    try:
        tabs = json.loads(
            urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json", timeout=10).read())
    except Exception:
        return
    for t in tabs:
        if t.get("type") != "page":
            continue
        if t.get("url", "").startswith("about:blank"):
            continue
        try:
            rq = urllib.request.Request(
                f"http://127.0.0.1:{CDP_PORT}/json/close/{t.get('id')}")
            urllib.request.urlopen(rq, timeout=5).read()
        except Exception:
            pass
    time.sleep(0.5)


def navigate(tab_id: str, url: str):
    """把标签页导航到目标 URL（探针连的是「第一个 page 类型 target」，
    所以必须先导航好再跑探针，否则它读到的是 about:blank）。"""
    import asyncio
    import websockets

    async def run():
        tabs = json.loads(
            urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json", timeout=10).read())
        ws_url = next(t["webSocketDebuggerUrl"] for t in tabs
                      if t.get("id") == tab_id)
        async with websockets.connect(ws_url, max_size=32 * 1024 * 1024,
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
            await cmd("Page.navigate", {"url": url})
            await asyncio.sleep(3.4)

    asyncio.run(run())


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: _run_contrast_probe.py <app_port> [theme ...]")
        return 2
    port = int(sys.argv[1])
    themes = sys.argv[2:] or ["light", "dark"]
    bad_total = 0
    for theme in themes:
        # ★ 探针取「第一个 page 类型 target」—— 必须先清掉其它 page，
        #   否则它可能读到别的标签页（判定数会少一大截）。
        close_other_pages()
        # ★ 直接用 /json/new?<url> 建标签页 —— Chrome 会**自动导航**，
        #   省掉自己发 Page.navigate（探针连的就是第一个 page target）
        tab = open_tab(f"http://127.0.0.1:{port}/")
        time.sleep(3.6)
        print(f"=== :{port} [{theme}] ===")
        r = subprocess.run(
            [".venv/bin/python", PROBE, str(CDP_PORT), theme],
            capture_output=True, text=True, cwd="/Users/jiahu/AI-Hub")
        out = (r.stdout or "") + (r.stderr or "")
        print(out.strip())
        # 解析「不合格 N」
        for line in out.split("\n"):
            if "不合格" in line:
                try:
                    n = int(line.split("不合格")[1].split("·")[0].strip())
                    bad_total += n
                except Exception:
                    pass
        close_tab(tab.get("id"))
        time.sleep(0.6)
    print()
    print(f"总不合格 = {bad_total}")
    return 1 if bad_total else 0


if __name__ == "__main__":
    raise SystemExit(main())
