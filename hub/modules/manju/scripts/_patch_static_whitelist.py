#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把新静态资源（manju-pipeline.js / v5-icons.js）加进 server.py 的白名单。

★ 手写路由的静态资源必须在白名单里，两处都要改：
  1) ``_serve_static`` 的 path 白名单
  2) ``do_GET`` 里的静态分支
"""
from __future__ import annotations

from pathlib import Path

TARGET = Path(__file__).resolve().parent.parent / "server.py"
src = TARGET.read_text(encoding="utf-8")

OLD_A = '''        if path in ("/v5-core.css", "/v5-flat.css", "/v5-runtime.js",
                    "/v5-tokens.css", "/v5-themes.css",
                    "/v5-theme.js", "/v5-particles.js"):'''
NEW_A = '''        if path in ("/v5-core.css", "/v5-flat.css", "/v5-runtime.js",
                    "/v5-tokens.css", "/v5-themes.css",
                    "/v5-theme.js", "/v5-particles.js", "/v5-icons.js",
                    "/manju-pipeline.js"):'''

OLD_B = '''            if path in ("/v5-core.css", "/v5-flat.css", "/v5-runtime.js",
                        "/v5-tokens.css", "/v5-themes.css",
                        "/v5-theme.js", "/v5-particles.js") or path.startswith("/assets/"):'''
NEW_B = '''            if path in ("/v5-core.css", "/v5-flat.css", "/v5-runtime.js",
                        "/v5-tokens.css", "/v5-themes.css",
                        "/v5-theme.js", "/v5-particles.js", "/v5-icons.js",
                        "/manju-pipeline.js") or path.startswith("/assets/"):'''

n = 0
for old, new in ((OLD_A, NEW_A), (OLD_B, NEW_B)):
    if old in src:
        src = src.replace(old, new, 1)
        n += 1
    else:
        print("!! 没找到白名单片段：", old.split("\n")[0][:60])

TARGET.write_text(src, encoding="utf-8")
print(f"OK: 已改 {n} 处白名单")
