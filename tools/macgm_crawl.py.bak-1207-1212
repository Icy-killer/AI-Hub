#!/usr/bin/env python3
"""爬 mac-gm.com 的游戏/软件目录（★ 走浏览器，★ 因为站点是 JS 渲染的）。

★ 为什么要爬而不是直接请求：
   mac-gm.com 的分类页是**纯 JS 渲染**（★ 服务器只返回 ~7.8KB 的空壳），
   ⇒ 直接 GET 拿不到任何条目 ⇒ ★ 只能用浏览器渲染后再取 DOM。

★ 抓的东西：★ 只抓**目录元数据**（标题 / 分类 / 详情页 URL / 封面图 URL），
   ★ **不碰下载区**（★ 下载区要账号 + 积分 + 验证码，★ 那是另一条链路）。

用法：
    python tools/macgm_crawl.py --cats ACT,SIM --pages 3 --out data/ebookwall/macgm_catalog.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# ★ 站点分类（★ 与 sitemap / 导航一致）
CATEGORIES: dict[str, str] = {
    "ACT": "动作游戏", "RGP": "角色扮演", "Sandbox": "开放世界",
    "SIM": "模拟经营", "SPG": "体育竞技", "RTS": "即时战略",
    "SLG": "策略战棋", "RAC": "赛车飞行", "PZL": "冒险解谜",
    "FPS": "射击游戏", "TAB": "休闲益智", "LAVEGAME": "恋爱养成",
    "PS": "图形设计", "GB": "办公效率", "SPBJ": "视频音频",
    "TOOLSS": "工具软件", "xttools": "系统软件", "FZ": "辅助软件",
    "education": "学习教育", "apptool": "应用程序", "Financial": "金融理财",
    "Photography": "摄影修图", "art": "艺术素材", "SVIP": "会员专享",
    "macgames": "Mac 游戏", "tools": "Mac 软件",
}

BASE = "https://www.mac-gm.com"


# ================================================================
# CDP 客户端（★ 极简，★ 只用标准库）
# ================================================================
class CDP:
    def __init__(self, port: int = 9455) -> None:
        self.port = port
        self._s = None

    def _ws_send(self, s, m: dict) -> None:
        import base64
        import os
        import struct
        d = json.dumps(m).encode()
        mk = os.urandom(4)
        ln = len(d)
        hh = (bytes([0x81, 0x80 | ln]) if ln < 126
              else bytes([0x81, 0x80 | 126]) + struct.pack(">H", ln))
        s.send(hh + mk + bytes(b ^ mk[i % 4] for i, b in enumerate(d)))

    def _ws_recv(self, s) -> dict:
        import struct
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
        return json.loads(d) if d else {}

    def connect(self):
        import base64
        import socket
        import urllib.request
        tabs = json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/json", timeout=10).read())
        page = next((t for t in tabs if t.get("type") == "page"), None)
        if not page:
            raise RuntimeError("没有可用的浏览器标签页")
        rest = page["webSocketDebuggerUrl"].split("://", 1)[1]
        hp, path = rest.split("/", 1)
        h, p = hp.split(":")
        s = socket.create_connection((h, int(p)), timeout=40)
        key = base64.b64encode(os.urandom(16)).decode()
        s.send((f"GET /{path} HTTP/1.1\r\nHost: {hp}\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                f"Sec-WebSocket-Version: 13\r\n\r\n").encode())
        s.recv(4096)
        self._s = s
        return s

    def cmd(self, i: int, method: str, params: dict, wait: int = 30) -> dict | None:
        s = self._s
        self._ws_send(s, {"id": i, "method": method, "params": params})
        t0 = time.time()
        while time.time() - t0 < wait:
            s.settimeout(max(0.5, wait - (time.time() - t0)))
            try:
                msg = self._ws_recv(s)
            except Exception:      # noqa: BLE001
                break
            if msg.get("id") == i:
                return msg
        return None

    def eval(self, expr: str, wait: int = 25) -> str:
        r = self.cmd(3, "Runtime.evaluate",
                     {"expression": expr, "returnByValue": True,
                      "awaitPromise": True}, wait)
        if not r:
            return ""
        try:
            return str(r["result"]["result"].get("value") or "")
        except Exception:      # noqa: BLE001
            return ""

    def goto(self, url: str, wait: int = 7) -> None:
        self.cmd(1, "Page.enable", {})
        self.cmd(2, "Page.navigate", {"url": url})
        time.sleep(wait)


# ★ 取目录的 DOM 表达式（★ 图片的 alt 是标题，★ 最近的 a 是详情页）
EXTRACT = """(()=>{const out=[];const seen=new Set();
document.querySelectorAll('img[src*="/upload/products/"]').forEach(im=>{
const lk=im.closest('a');if(!lk)return;
const h=lk.getAttribute('href')||'';if(!/\\.html$/.test(h)||seen.has(h))return;
seen.add(h);
out.push({t:im.getAttribute('alt')||'',h:h,img:im.getAttribute('src')});});
return JSON.stringify(out)})()"""


def crawl(cats: list[str], pages: int = 1, *, port: int = 9455,
          delay: float = 1.2, verbose: bool = True) -> dict[str, list[dict]]:
    """爬目录。返回 ``{分类: [条目]}``。"""
    cdp = CDP(port)
    cdp.connect()
    out: dict[str, list[dict]] = {}
    for cat in cats:
        rows: list[dict] = []
        seen: set[str] = set()
        for p in range(1, pages + 1):
            url = f"{BASE}/{cat}/" + ("" if p == 1 else f"page_{p}.html")
            cdp.goto(url, 7 if p == 1 else 6)
            raw = cdp.eval(EXTRACT)
            try:
                got = json.loads(raw or "[]")
            except ValueError:
                got = []
            if not got:
                break
            for r in got:
                if r["h"] in seen:
                    continue
                seen.add(r["h"])
                rows.append({
                    "title": (r.get("t") or "").strip(),
                    "href": r["h"],
                    "url": BASE + r["h"],
                    "thumb": BASE + r["img"] if r.get("img", "").startswith("/") else "",
                    "cat": r["h"].strip("/").split("/")[0],
                    "cat_label": CATEGORIES.get(r["h"].strip("/").split("/")[0], ""),
                })
            if verbose:
                print(f"  {cat} p{p}: +{len(got)}（累计 {len(rows)}）", flush=True)
            time.sleep(delay)
        out[cat] = rows
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="爬 mac-gm.com 目录")
    ap.add_argument("--cats", default=",".join(CATEGORIES.keys()))
    ap.add_argument("--pages", type=int, default=1)
    ap.add_argument("--port", type=int, default=9455)
    ap.add_argument("--out", default=str(ROOT / "data" / "ebookwall" / "macgm_catalog.json"))
    args = ap.parse_args()
    cats = [c.strip() for c in args.cats.split(",") if c.strip()]
    print(f"★ 爬 {len(cats)} 个分类 × {args.pages} 页 …")
    data = crawl(cats, args.pages, port=args.port)
    total = sum(len(v) for v in data.values())
    print(f"★ 共 {total} 条")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "crawled_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total": total,
        "categories": data,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"★ 已存 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
