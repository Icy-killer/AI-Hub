#!/usr/bin/env python3
"""★ 2026-12-05：给 17 个模块的入口 HTML 注入统一动效层（v5-motion）。

规则（★ 严格遵守）：
  1. CSS <link> 必须紧跟在 **v5-flat.css 之后** —— 扁平覆盖层会重置
     transform/transition，先加载会被打回。
  2. JS <script> 放在 </body> 前（动效层自己会在 DOMContentLoaded 时接线）。
  3. **不删任何原有 class**、不改动其它行 —— 只插入。
  4. 每个模块用**它自己现有的 URL 前缀**（/v5-xxx.css、/static/xxx.css、/v5/xxx.css）。
  5. 已经注入过的跳过（幂等）。

用法：
    .venv/bin/python hub/scripts/_patch_motion_include.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULES = ROOT / "hub" / "modules"

# ★ 模块 → (入口 HTML 相对路径, CSS 前缀, JS 前缀)
#   CSS/JS 前缀必须和该模块现有 <link>/<script> 的写法一致
TARGETS: dict[str, tuple[str, str, str]] = {
    "trading":         ("frontend/src/index.html", "/", "/"),
    "meeting":         ("index.html", "/", "/"),
    "plant":           ("web/index.html", "/static/", "/static/"),
    "schedule":        ("web/index.html", "/", "/"),
    "finance":         ("web/index.html", "/", "/"),
    "travel":          ("web/index.html", "/", "/"),
    "health":          ("web/index.html", "/", "/"),
    "lottery":         ("web/index.html", "/", "/"),
    "docbeautify":     ("web/index.html", "/v5/", "/v5/"),
    "novel":           ("web/index.html", "/static/", "/static/"),
    "novel_publisher": ("web/index.html", "/static/", "/static/"),
    "pccleaner":       ("web/index.html", "/", "/"),
    "handwriting":     ("web/index.html", "/static/", "/static/"),
    # ★ imagegen / manju 的 UI 模板在 templates/ 下（server.py 从 TEMPLATES_DIR 读）
    "imagegen":        ("templates/index.html", "/", "/"),
    "manju":           ("templates/index.html", "/", "/"),
}

CSS_TPL = '<link rel="stylesheet" href="{prefix}v5-motion.css?v=1">'
JS_TPL = '<script src="{prefix}v5-motion.js?v=1"></script>'

CSS_NOTE = ("<!-- ★ 2026-12-05 统一交互动效层 —— 必须在 v5-flat.css 之后：\n"
            "     扁平覆盖层会重置 transform/transition，先加载会被打回 -->\n")
JS_NOTE = ("<!-- ★ 2026-12-05 统一交互动效层（window.V5Motion）—— 按钮按下涟漪 / "
           "进度条纹 / 状态脉冲 / 交错进场 -->\n")


def inject(path: Path, prefix: str) -> str:
    """返回 'changed' / 'skipped' / 'error:...'"""
    s = path.read_text(encoding="utf-8")
    if "v5-motion.css" in s and "v5-motion.js" in s:
        return "skipped"
    orig = s

    # ── 1) CSS：插到 v5-flat.css 那行之后 ──────────────────
    css = CSS_NOTE + CSS_TPL.format(prefix=prefix)
    m = re.search(r'[ \t]*<link[^>]*v5-flat\.css[^>]*>\n', s)
    if m:
        s = s[:m.end()] + css + s[m.end():]
    else:
        # 没有 flat.css（理论上不会发生）→ 放到 </head> 前
        s = s.replace("</head>", css + "</head>", 1)

    # ── 2) JS：插到 </body> 前 ────────────────────────────
    js = JS_NOTE + JS_TPL.format(prefix=prefix) + "\n"
    if "</body>" in s:
        s = s.replace("</body>", js + "</body>", 1)
    else:
        s = s + "\n" + js

    if s == orig:
        return "skipped"
    path.write_text(s, encoding="utf-8")
    return "changed"


def main() -> int:
    print("=== 注入统一动效层（v5-motion）到 17 个模块 ===")
    changed = 0
    for mod, (rel, css_pfx, js_pfx) in TARGETS.items():
        p = MODULES / mod / rel
        if not p.is_file():
            print(f"  ❌ {mod:16} 入口缺失: {rel}")
            continue
        r = inject(p, css_pfx)
        # JS 前缀可能和 CSS 前缀不同（目前一致，但保持可配）
        if r == "changed" and css_pfx != js_pfx:
            s = p.read_text(encoding="utf-8")
            s = s.replace(JS_TPL.format(prefix=css_pfx), JS_TPL.format(prefix=js_pfx))
            p.write_text(s, encoding="utf-8")
        mark = {"changed": "🔄", "skipped": "➖"}.get(r, "❌")
        print(f"  {mark} {mod:16} {rel}  css前缀={css_pfx}")
        if r == "changed":
            changed += 1
    print(f"  ✅ 注入 {changed} 个模块")
    return 0


if __name__ == "__main__":
    sys.exit(main())
