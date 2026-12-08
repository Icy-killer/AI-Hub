#!/usr/bin/env python3
"""★ 2026-12-02：把扁平化设计层（v5-flat.css）注入所有模块 + 同步共享层。

为什么要脚本：15 个模块的 HTML 引用共享层的方式有 4 种
（/v5-core.css、/static/v5-core.css、/v5/v5-core.css…），
手工改容易漏。脚本按「已引用的核心层后面紧跟插入」来做。
"""
from __future__ import annotations

import pathlib
import re
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
HUB_WEB = ROOT / "hub/web"

#: 模块 HTML 候选
HTML_GLOBS = [
    "hub/modules/*/web/index.html",
    "hub/modules/*/frontend/src/index.html",
    "hub/modules/*/static/index.html",
    # ★ 服务端渲染的页面（news/meeting/fortune/manju/imagegen 用的是
    #   自己的模板文件，路径不在 web/ 下）
    "hub/modules/*/index.html",
    "hub/modules/*/templates/*.html",
    "hub/web/index.html",
]

#: 共享层文件（要同步到各模块的副本）
SHARED = ["v5-core.css", "v5-tokens.css", "v5-themes.css",
          "v5-chart.css", "v5-ai.css", "v5-flat.css"]


def sync_shared() -> int:
    """把 hub/web 的共享层同步到所有模块副本。"""
    n = 0
    for name in SHARED:
        src = HUB_WEB / name
        if not src.exists():
            continue
        data = src.read_bytes()
        for dst in ROOT.glob(f"hub/modules/**/{name}"):
            if dst.resolve() == src.resolve():
                continue
            if dst.read_bytes() != data:
                dst.write_bytes(data)
                n += 1
    return n


def inject_flat() -> list[str]:
    """在每个模块 HTML 里，v5-core.css 之后插入 v5-flat.css。"""
    changed = []
    for pat in HTML_GLOBS:
        for html in ROOT.glob(pat):
            s = html.read_text(encoding="utf-8")
            if "v5-flat.css" in s:
                continue
            # 找 v5-core.css 的 link 行，在它后面插
            m = re.search(r'(<link[^>]+v5-core\.css[^>]*>)', s)
            if not m:
                continue
            # 沿用同一个 href 前缀
            href = re.search(r'href="([^"]*v5-core\.css[^"]*)"', m.group(1))
            prefix = href.group(1).rsplit("/", 1)[0] + "/" if href else "/"
            ver = re.search(r"v=(\d+)", m.group(1))
            v = ver.group(1) if ver else "8"
            new_link = f'<link rel="stylesheet" href="{prefix}v5-flat.css?v={v}">'
            s = s[:m.end(1)] + "\n" + new_link + s[m.end(1):]
            html.write_text(s, encoding="utf-8")
            changed.append(str(html.relative_to(ROOT)))
    return changed


def bump_versions() -> list[str]:
    """共享层改了 → 版本号 +1（否则浏览器用缓存）。"""
    changed = []
    for pat in HTML_GLOBS + ["hub/web/index.html"]:
        for html in ROOT.glob(pat):
            s = html.read_text(encoding="utf-8")
            old = s
            # v5-core.css?v=N → N+1；同步其它共享层
            def _bump(m: re.Match) -> str:
                return f"{m.group(1)}?v={int(m.group(2)) + 1}"
            s = re.sub(r"(v5-(?:core|tokens|themes|chart|ai|flat)\.css\?v=)(\d+)", _bump, s)
            s = re.sub(r"(v5-(?:runtime|theme)\.js\?v=)(\d+)", _bump, s)
            if s != old:
                html.write_text(s, encoding="utf-8")
                changed.append(str(html.relative_to(ROOT)))
    return changed


if __name__ == "__main__":
    if "--sync-only" not in sys.argv:
        ch = inject_flat()
        print(f"注入 v5-flat.css: {len(ch)} 个 HTML")
        for c in ch:
            print("  ", c)
    n = sync_shared()
    print(f"同步共享层: {n} 个文件")
    if "--sync-only" not in sys.argv:
        b = bump_versions()
        print(f"版本号 +1: {len(b)} 个 HTML")
