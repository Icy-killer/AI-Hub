#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给 manju/server.py 加 /favicon.ico（消除浏览器控制台的 404 噪音）。"""
from __future__ import annotations

from pathlib import Path

TARGET = Path(__file__).resolve().parent.parent / "server.py"
src = TARGET.read_text(encoding="utf-8")

ANCHOR = '''            if path == "/health":'''

FAVICON = '''            if path == "/favicon.ico":
                # 内联 SVG 图标（避免浏览器控制台的 404 噪音）
                body = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
                        "<rect x='3' y='6' width='26' height='20' rx='3' fill='none' "
                        "stroke='#C8791F' stroke-width='2'/>"
                        "<path d='M3 12h26' stroke='#C8791F' stroke-width='2'/>"
                        "<path d='M10 6v6M22 6v6' stroke='#C8791F' stroke-width='2' "
                        "stroke-linecap='round'/></svg>").encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "image/svg+xml")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

'''

if ANCHOR not in src:
    raise SystemExit("找不到 /health 锚点")
if 'path == "/favicon.ico"' in src:
    print("已存在 favicon 路由，跳过")
else:
    src = src.replace(ANCHOR, FAVICON + ANCHOR, 1)
    TARGET.write_text(src, encoding="utf-8")
    print("OK: 已加 /favicon.ico")
