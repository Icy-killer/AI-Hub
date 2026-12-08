#!/usr/bin/env python3
"""电脑清洁管家 · 前端**独立**开发/验收服务器（临时工具，非交付物）。

★ 用途：后端 server.py 的静态路由还没修好时，先用一个纯静态服务器
  把 web/ 目录跑起来，好把前端 UI 验收做完。
★ 不实现任何业务 API —— 前端会自动 fallback 到 mock 数据。
★ 用法：.venv/bin/python hub/scripts/pccleaner_dev_server.py --port 8930
"""
from __future__ import annotations

import argparse
import http.server
import socketserver
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "modules" / "pccleaner" / "web"


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(WEB), **kw)

    def log_message(self, fmt, *args):  # 静音
        pass

    def do_GET(self):
        # 没有后端 → 所有 /api/* 一律 404，前端自动走 mock
        if self.path.startswith("/api/"):
            self.send_error(404, "no backend in dev server")
            return
        super().do_GET()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8930)
    args = ap.parse_args()
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", args.port), Handler) as httpd:
        print(f"pccleaner dev server (static only, mock data) → "
              f"http://127.0.0.1:{args.port}/")
        httpd.serve_forever()


if __name__ == "__main__":
    main()
