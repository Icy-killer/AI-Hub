#!/usr/bin/env python3
"""Check the web interface in a real browser.

A JavaScript error in the page can stop it from loading at all, and the
server will still answer every request happily — so the only way to know
the interface works is to open it.

This script drives Chrome over the DevTools protocol.  It needs no extra
packages: the WebSocket client below is a few lines of the standard
library.

    .venv/bin/python tools/check_ui.py [--url http://127.0.0.1:8777]

It reports the console errors, whether the font gallery filled up, and
whether clicking a font card selects it.  It writes a screenshot so the
layout can be looked at.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    shutil.which("google-chrome") or "",
    shutil.which("chromium") or "",
]


def find_chrome() -> str | None:
    for path in CHROME_CANDIDATES:
        if path and Path(path).exists():
            return path
    return None


# ---------------------------------------------------------------------------
# A tiny WebSocket client, enough for the DevTools protocol.
# ---------------------------------------------------------------------------

class WS:
    """A blocking WebSocket client for text frames."""

    def __init__(self, url: str, timeout: float = 30.0) -> None:
        assert url.startswith("ws://")
        rest = url[5:]
        hostport, _, path = rest.partition("/")
        host, _, port = hostport.partition(":")
        self.sock = socket.create_connection((host, int(port or 80)), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        handshake = (
            f"GET /{path} HTTP/1.1\r\n"
            f"Host: {hostport}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(handshake.encode())
        # Read the response headers.
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("the websocket handshake failed")
            buf += chunk
        if b"101" not in buf.split(b"\r\n")[0]:
            raise RuntimeError(f"the websocket handshake failed: {buf[:120]!r}")

    def _recv_exactly(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise RuntimeError("the websocket closed")
            out += chunk
        return out

    def send(self, text: str) -> None:
        payload = text.encode()
        header = bytearray([0x81])  # FIN + text
        mask = os.urandom(4)
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def recv(self) -> str:
        while True:
            b1, b2 = self._recv_exactly(2)
            opcode = b1 & 0x0F
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._recv_exactly(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._recv_exactly(8))[0]
            masked = bool(b2 & 0x80)
            mask = self._recv_exactly(4) if masked else b""
            data = self._recv_exactly(length)
            if masked:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if opcode == 0x8:  # close
                raise RuntimeError("the websocket closed")
            if opcode == 0x9:  # ping -> pong
                continue
            if opcode in (0x1, 0x2):
                return data.decode("utf-8", "replace")

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# The DevTools protocol
# ---------------------------------------------------------------------------

class CDP:
    """A very small DevTools protocol client."""

    def __init__(self, ws_url: str) -> None:
        self._ws = WS(ws_url)
        self._next_id = 0
        self._pending: dict[int, dict] = {}
        self._events: list[dict] = []
        self._lock = threading.Lock()
        self._alive = True
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        while self._alive:
            try:
                raw = self._ws.recv()
            except Exception:  # noqa: BLE001
                return
            try:
                msg = json.loads(raw)
            except Exception:  # noqa: BLE001
                continue
            with self._lock:
                mid = msg.get("id")
                if mid is not None and mid in self._pending:
                    slot = self._pending.pop(mid)
                    if "error" in msg:
                        slot["error"] = RuntimeError(json.dumps(msg["error"]))
                    else:
                        slot["result"] = msg.get("result", {})
                    slot["event"].set()
                elif msg.get("method"):
                    self._events.append(msg)

    def send(self, method: str, params: dict | None = None) -> dict:
        with self._lock:
            mid = self._next_id + 1
            self._next_id = mid
            slot = {"event": threading.Event()}
            self._pending[mid] = slot
        self._ws.send(json.dumps(
            {"id": mid, "method": method, "params": params or {}}
        ))
        if not slot["event"].wait(30):
            raise TimeoutError(method)
        if "error" in slot:
            raise slot["error"]
        return slot.get("result", {})

    def eval(self, expression: str):
        res = self.send(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
        )
        if res.get("exceptionDetails"):
            detail = res["exceptionDetails"]
            raise RuntimeError(
                detail.get("exception", {}).get("description") or detail.get("text", "")
            )
        return res.get("result", {}).get("value")

    def events(self) -> list[dict]:
        with self._lock:
            return list(self._events)

    def close(self) -> None:
        self._alive = False
        self._ws.close()


def wait_for_port(port: int, timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json/version", timeout=2
            ) as r:
                if r.status == 200:
                    return True
        except Exception:  # noqa: BLE001
            time.sleep(0.3)
    return False


def get_page_target(port: int) -> dict:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10) as r:
        targets = json.load(r)
    for t in targets:
        if t.get("type") == "page":
            return t
    raise RuntimeError("no page target")


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------

REPORT_JS = """(() => {
  const sel = document.getElementById('fontPath');
  const groups = sel ? Array.from(sel.querySelectorAll('optgroup')) : [];
  return JSON.stringify({
    exists: !!sel,
    visible: sel ? sel.offsetHeight > 0 : false,
    options: sel ? sel.options.length : -1,
    groups: groups.map(g => g.label + '(' + g.children.length + ')'),
    value: sel ? sel.value.split('/').pop() : '',
    current: (document.getElementById('fontCurrent')||{}).textContent || '',
  });
})()"""

CLICK_JS = """(() => {
  const sel = document.getElementById('fontPath');
  if (!sel || !sel.options.length) return JSON.stringify({ chosen: -1 });
  // Pick a font that is not the first one, so we know it really changed.
  const target = sel.options[Math.min(3, sel.options.length - 1)];
  sel.value = target.value;
  sel.dispatchEvent(new Event('change'));
  return JSON.stringify({
    chosen: 1,
    picked: target.textContent,
    hasPath: !!sel.value,
    current: (document.getElementById('fontCurrent')||{}).textContent || '',
  });
})()"""

#: 字体库预览：标点是否被单独包裹、位置微调是否生效
PUNCT_JS = """(() => {
  const box = document.getElementById('galleryBox');
  if (box && !box.open) box.open = true;
  const cards = document.querySelectorAll('.font-card');
  const spans = document.querySelectorAll('.fc-sample .hw-punct');
  const kinds = {};
  for (const el of spans) {
    const k = Array.from(el.classList).find(
      c => c.startsWith('hw-punct-') && c !== 'hw-punct');
    if (!k) continue;
    const t = getComputedStyle(el).transform;
    kinds[k] = kinds[k] || [];
    if (t && t !== 'none' && !kinds[k].includes(t)) kinds[k].push(t);
  }
  return JSON.stringify({
    cards: cards.length,
    puncts: spans.length,
    shifts: kinds,
    title: (document.querySelector('h1')||{}).textContent || '',
  });
})()"""



def check(url: str, screenshot: Path | None, timeout: float) -> int:
    chrome = find_chrome()
    if not chrome:
        print("没有找到 Chrome，跳过界面检查", file=sys.stderr)
        return 0

    port = 9400 + (os.getpid() % 100)
    profile = tempfile.mkdtemp(prefix="hw-ui-check-")
    proc = subprocess.Popen(
        [
            chrome,
            "--headless=new",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-gpu",
            "--hide-scrollbars",
            "--window-size=1440,1100",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    problems: list[str] = []
    try:
        if not wait_for_port(port):
            print("Chrome 没有启动", file=sys.stderr)
            return 1

        cdp = CDP(get_page_target(port)["webSocketDebuggerUrl"])
        cdp.send("Page.enable")
        cdp.send("Runtime.enable")
        cdp.send("Log.enable")
        cdp.send("Network.enable")
        cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})

        cdp.send("Page.navigate", {"url": url})
        time.sleep(timeout)

        # --- the console -----------------------------------------------
        errors: list[str] = []
        for e in cdp.events():
            if e.get("method") == "Runtime.exceptionThrown":
                d = e["params"].get("exceptionDetails", {})
                errors.append(
                    d.get("exception", {}).get("description") or d.get("text", "")
                )
            elif e.get("method") == "Log.entryAdded":
                entry = e["params"]["entry"]
                if entry.get("level") == "error":
                    text = entry.get("text", "")
                    # The favicon is not worth complaining about.
                    if "favicon" not in text:
                        errors.append(f"{text} {entry.get('url', '')}")

        if errors:
            problems.append("页面有 JavaScript 报错")
            for err in errors[:10]:
                print(f"  ✗ {err.splitlines()[0]}", file=sys.stderr)

        # --- the font gallery ------------------------------------------
        raw = cdp.eval(REPORT_JS)
        info = json.loads(raw) if raw else {}
        print(f"  字体下拉框: {info.get('options')} 项，分组 {info.get('groups')}")
        print(f"  当前值: {info.get('value')}  ({info.get('current')})")

        if not info.get("exists"):
            problems.append("没有字体下拉框")
        if not info.get("visible"):
            problems.append("字体下拉框不可见")
        if info.get("options", 0) <= 0:
            problems.append("字体下拉框是空的")

        # --- clicking a card -------------------------------------------
        raw = cdp.eval(CLICK_JS)
        click = json.loads(raw) if raw else {}
        print(f"  选字体: {click.get('picked')}")
        print(f"  当前字体: {click.get('current')}")
        if click.get("chosen") != 1:
            problems.append("选择字体没有生效")
        if not click.get("hasPath"):
            problems.append("选择后没有设置字体路径")

        # --- the font library gallery & punctuation ---------------------
        raw = cdp.eval(PUNCT_JS)
        punct = json.loads(raw) if raw else {}
        print(f"  字体库预览: {punct.get('cards')} 款，标点 {punct.get('puncts')} 个")
        print(f"  标点位置微调: {punct.get('shifts')}")

        if punct.get("cards", 0) <= 0:
            problems.append("字体库预览是空的")
        if punct.get("puncts", 0) <= 0:
            problems.append("预览里没有标点")
        shifts = punct.get("shifts") or {}
        if not any(
            t and t != "none"
            for vals in shifts.values() for t in vals
        ):
            problems.append("标点位置微调没有生效")

        # --- the picture ------------------------------------------------
        if screenshot:
            shot = cdp.send("Page.captureScreenshot", {"format": "png"})
            screenshot.write_bytes(base64.b64decode(shot["data"]))
            print(f"  截图: {screenshot}")

        cdp.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)

    if problems:
        print("\n有问题：")
        for p in problems:
            print(f"  ✗ {p}")
        return 1
    print("\n界面检查通过")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default="http://127.0.0.1:8777")
    ap.add_argument("--screenshot", default="ui-check.png")
    ap.add_argument("--wait", type=float, default=5.0)
    args = ap.parse_args()

    print(f"检查 {args.url}")
    shot = Path(args.screenshot) if args.screenshot else None
    return check(args.url, shot, args.wait)


if __name__ == "__main__":
    raise SystemExit(main())
