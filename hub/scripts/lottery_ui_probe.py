#!/usr/bin/env python3
"""彩票复盘 UI 探针（Chrome headless CDP）。

用法：.venv/bin/python hub/scripts/lottery_ui_probe.py [--port 9345] [--view review]
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _ws_connect(url: str):
    """极简 WebSocket 客户端（够用：发一帧、收一帧）。"""
    import base64
    import os
    import struct

    assert url.startswith("ws://")
    rest = url[5:]
    hostport, path = rest.split("/", 1)
    host, port = hostport.split(":")
    s = socket.create_connection((host, int(port)), timeout=30)
    key = base64.b64encode(os.urandom(16)).decode()
    req = (f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\n"
           f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
    s.sendall(req.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += s.recv(4096)
    return s


def _ws_send(s, payload: str) -> None:
    import os
    import struct

    data = payload.encode()
    mask = os.urandom(4)
    n = len(data)
    hdr = b"\x81"
    if n < 126:
        hdr += bytes([0x80 | n])
    elif n < 65536:
        hdr += bytes([0x80 | 126]) + struct.pack(">H", n)
    else:
        hdr += bytes([0x80 | 127]) + struct.pack(">Q", n)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    s.sendall(hdr + mask + masked)


def _ws_recv(s, timeout: float = 30.0) -> str:
    import struct

    s.settimeout(timeout)
    def _read(n: int) -> bytes:
        out = b""
        while len(out) < n:
            chunk = s.recv(n - len(out))
            if not chunk:
                raise ConnectionError("closed")
            out += chunk
        return out

    b1, b2 = _read(2)
    op = b1 & 0x0F
    ln = b2 & 0x7F
    if ln == 126:
        ln = struct.unpack(">H", _read(2))[0]
    elif ln == 127:
        ln = struct.unpack(">Q", _read(8))[0]
    payload = _read(ln)
    if op == 0x8:
        raise ConnectionError("closed")
    return payload.decode("utf-8", "replace")


def evaluate(expr: str, port: int = 9345) -> dict:
    """在页面里跑一段 JS，返回 {result, error}。"""
    tabs = json.loads(urllib.request.urlopen(
        f"http://127.0.0.1:{port}/json", timeout=10).read().decode())
    page = next((t for t in tabs if t.get("type") == "page"
                 and t.get("url", "").startswith("http://127.0.0.1:8923")), None)
    if not page:
        page = next((t for t in tabs if t.get("type") == "page"), None)
    if not page:
        raise RuntimeError("no page target")
    s = _ws_connect(page["webSocketDebuggerUrl"])
    try:
        msg_id = 1
        _ws_send(s, json.dumps({
            "id": msg_id, "method": "Runtime.evaluate",
            "params": {"expression": expr, "returnByValue": True,
                       "awaitPromise": True},
        }))
        deadline = time.time() + 30
        while time.time() < deadline:
            raw = _ws_recv(s, timeout=30)
            try:
                m = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if m.get("id") == msg_id:
                res = m.get("result", {})
                if "exceptionDetails" in res:
                    return {"error": str(res["exceptionDetails"])}
                return {"result": res.get("result", {}).get("value")}
        return {"error": "timeout"}
    finally:
        s.close()


def probe(expr: str, port: int = 9345) -> None:
    r = evaluate(expr, port)
    if r.get("error"):
        print("ERROR:", r["error"])
    else:
        print(json.dumps(r.get("result"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    port = 9345
    if "--port" in sys.argv:
        port = int(sys.argv[sys.argv.index("--port") + 1])
    expr = sys.argv[sys.argv.index("--expr") + 1] if "--expr" in sys.argv else "1"
    probe(expr, port)
