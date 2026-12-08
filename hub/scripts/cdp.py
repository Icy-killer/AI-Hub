#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ CDP 小工具：★ 对指定 tab 执行 JS / 截图 / 导航。

用法：
  .venv/bin/python hub/scripts/cdp.py eval <port> <url_substr> "<js>"
  .venv/bin/python hub/scripts/cdp.py shot <port> <url_substr> <out.png>
  .venv/bin/python hub/scripts/cdp.py goto <port> <url_substr> <url>

★ 为什么不直接用 /tmp/contrast_dom.py：
  那个探针取的是**第一个** page tab；本机同时开着好几个 Chrome tab，
  容易探错页面。★ 这里按 URL 子串精确定位 tab。
"""
from __future__ import annotations

import base64
import json
import os
import socket
import struct
import sys
import time
import urllib.request


def _ws_connect(ws_url: str) -> socket.socket:
    rest = ws_url.split("://", 1)[1]
    hp, path = rest.split("/", 1)
    h, p = hp.split(":")
    s = socket.create_connection((h, int(p)), timeout=30)
    key = base64.b64encode(os.urandom(16)).decode()
    s.send((f"GET /{path} HTTP/1.1\r\nHost: {hp}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n").encode())
    s.recv(4096)
    return s


def _send(s: socket.socket, msg: dict) -> None:
    d = json.dumps(msg).encode()
    mk = os.urandom(4)
    ln = len(d)
    hh = (bytes([0x81, 0x80 | ln]) if ln < 126
          else bytes([0x81, 0x80 | 126]) + struct.pack(">H", ln))
    s.send(hh + mk + bytes(b ^ mk[i % 4] for i, b in enumerate(d)))


def _recv(s: socket.socket) -> dict:
    hh = s.recv(2)
    ln = hh[1] & 0x7F
    if ln == 126:
        ln = struct.unpack(">H", s.recv(2))[0]
    elif ln == 127:
        ln = struct.unpack(">Q", s.recv(8))[0]
    d = b""
    while len(d) < ln:
        c = s.recv(min(65536, ln - len(d)))
        if not c:
            break
        d += c
    return json.loads(d.decode())


def find_tab(port: int, substr: str) -> str:
    tabs = json.loads(urllib.request.urlopen(
        f"http://127.0.0.1:{port}/json", timeout=10).read())
    for t in tabs:
        if t.get("type") == "page" and substr in (t.get("url") or ""):
            return t["webSocketDebuggerUrl"]
    raise SystemExit(f"没找到含「{substr}」的 tab")


def evaluate(ws_url: str, expr: str, timeout: float = 45.0) -> str:
    s = _ws_connect(ws_url)
    try:
        _send(s, {"id": 1, "method": "Runtime.evaluate",
                  "params": {"expression": expr, "returnByValue": True,
                             "awaitPromise": True}})
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                j = _recv(s)
            except Exception:
                break
            if j.get("id") == 1:
                res = j.get("result", {}).get("result", {})
                if res.get("subtype") == "error":
                    return "ERROR: " + str(res.get("description", ""))
                v = res.get("value")
                if isinstance(v, str):
                    return v
                return json.dumps(v, ensure_ascii=False)
        return ""
    finally:
        s.close()


def screenshot(ws_url: str, out: str) -> bool:
    s = _ws_connect(ws_url)
    try:
        _send(s, {"id": 2, "method": "Page.captureScreenshot",
                  "params": {"format": "png", "captureBeyondViewport": False}})
        t0 = time.time()
        while time.time() - t0 < 40:
            try:
                j = _recv(s)
            except Exception:
                break
            if j.get("id") == 2:
                data = j.get("result", {}).get("data")
                if data:
                    with open(out, "wb") as f:
                        f.write(base64.b64decode(data))
                    return True
        return False
    finally:
        s.close()


def main() -> None:
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)
    cmd = sys.argv[1]
    port = int(sys.argv[2])
    substr = sys.argv[3]
    ws = find_tab(port, substr)
    if cmd == "eval":
        print(evaluate(ws, sys.argv[4]))
    elif cmd == "shot":
        print("ok" if screenshot(ws, sys.argv[4]) else "fail")
    elif cmd == "goto":
        evaluate(ws, f"location.href='{sys.argv[4]}'")
        print("ok")
    else:
        raise SystemExit(f"未知命令 {cmd}")


if __name__ == "__main__":
    main()
