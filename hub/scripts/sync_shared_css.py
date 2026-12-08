#!/usr/bin/env python3
"""共享层 CSS 版本号同步器。

★ 为什么需要它（2026-12-02）：
  共享层（hub/web/v5-*.css）改完以后，每个引用它的模块都要更新版本号，
  否则浏览器用缓存 → 「改了没生效」。
  之前手写脚本出现过 `?v=?v=10` 这种**双重 query**，
  浏览器会忽略整个 query string → 缓存永远不失效。

用法：
    .venv/bin/python hub/scripts/sync_shared_css.py            # 同步副本 + bump 版本号
    .venv/bin/python hub/scripts/sync_shared_css.py --check    # 只检查不修改
"""
from __future__ import annotations

import argparse
import filecmp
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "hub" / "web"
MODULES = ROOT / "hub" / "modules"

SHARED = ["v5-tokens.css", "v5-themes.css", "v5-core.css", "v5-flat.css", "v5-chart.css", "v5-ai.css",
          # ★ 2026-12-05：统一动效层 —— 工作台 + 17 个模块共用一套动画语言
          #   （进度条条纹跑动 / 按钮按下涟漪 / 状态激活脉冲 / 交错进场）
          "v5-motion.css"]
# ★ 2026-12-03：JS 共享层也要同步 ——
#   之前只同步 CSS，改了 hub/web/v5-chart.js（扁平化/文字色）各模块拿到的还是旧的！
# ★ 2026-12-04 补齐：v5-theme.js / v5-runtime.js / v5-icons.js
#   之前清单里只有 v5-chart.js 和 v5-ai.js ——
#   ★ 结果所有模块的 v5-theme.js 副本一直停留在 **emoji 版**，
#     v5-icons.js（扁平图标库）压根没同步 → 各模块还显示 Apple 立体 emoji。
SHARED_JS = ["v5-chart.js", "v5-ai.js", "v5-theme.js", "v5-runtime.js", "v5-icons.js",
             # ★ 2026-12-05：动效层的 JS（window.V5Motion）—— 与 v5-motion.css 成对
             "v5-motion.js",
             # ★ 2026-12-05：动效层的**列表进场接线**（把各模块的列表接上 stagger）
             #   ★ 全站只有这一份接线代码 —— 各模块不各写各的动画
             "v5-motion-boot.js",
             # ★ 2026-12-07：页面粒子背景引擎（8 种效果 + 关闭）
             #   —— 粒子**必须**是同一份实现：各模块各写各的 → 性能/行为会分叉
             "v5-particles.js"]

# 会被引用的地方：HTML（静态模板）
HTML_GLOBS = [
    "hub/modules/*/web/index.html",
    "hub/modules/*/index.html",
    "hub/modules/*/templates/index.html",
    "hub/modules/*/frontend/src/index.html",
    "hub/web/index.html",
]
# python 源码里内嵌的 HTML 字符串
PY_GLOBS = [
    "hub/modules/*/service.py",
    "hub/modules/*/render.py",
    "hub/modules/*/server.py",
]

BAD_VERSION = re.compile(r"\?v=\?v=\d+")
VERSION_LINK = re.compile(r'(<link[^>]*\bhref="[^"]*?(v5-[a-z]+\.css))(\?v=\d+)?')


def shared_targets() -> list[Path]:
    """所有应该持有共享层副本的目录。

    ★ 按「目录里有没有 v5-tokens.css」来定位，而不是靠固定子目录名 ——
      实际目录有 hub/modules/meeting/、hub/modules/news/src/ 这种
      不在 (web, templates, frontend/src) 里的，漏掉就会不同步。
    """
    out: set[Path] = set()
    for mod in MODULES.iterdir():
        if not mod.is_dir():
            continue
        for f in mod.rglob("v5-tokens.css"):
            if "node_modules" in str(f):
                continue
            out.add(f.parent)
    return sorted(out)


def sync_copies() -> list[str]:
    """把 hub/web/ 下的共享层（CSS + JS）同步到各模块副本。

    ★ 2026-12-03：原来只同步 CSS —— 改了 hub/web/v5-chart.js
      （图表扁平化 / 文字色 / 去光晕）各模块拿到的还是旧版，
      改了共享层却「不生效」。→ SHARED_JS 一并同步。
    """
    problems = []
    for d in shared_targets():
        for name in SHARED + SHARED_JS:
            src = WEB / name
            if not src.exists():
                continue
            dst = d / name
            if not dst.exists():
                shutil.copy2(src, dst)
                continue
            if not filecmp.cmp(src, dst, shallow=False):
                shutil.copy2(src, dst)
                problems.append(f"{d.relative_to(ROOT)}/{name}")
    return problems


def bump_versions() -> list[str]:
    """给所有引用共享层的 HTML bump 版本号。

    ★ 只在 <link> 标签内改，且**先规范化再 bump** ——
      否则会写出 `?v=?v=N` 这种坏格式（浏览器会忽略整个 query）。
    """
    changed: list[str] = []
    patterns = [p for g in HTML_GLOBS + PY_GLOBS for p in ROOT.glob(g)]
    for f in patterns:
        if ".bak" in f.name:
            continue
        try:
            s = f.read_text(encoding="utf-8")
        except Exception:
            continue
        if "v5-" not in s:
            continue
        old = s
        # 1) 先修坏格式
        s = BAD_VERSION.sub(lambda m: m.group(0).split("=")[-1].join(["?v=", ""]), s)

        # 2) bump 每个 link 标签里的版本号
        def bump(m):
            base = m.group(1)
            ver = m.group(2)
            n = int(ver.split("=")[1]) + 1 if ver else 1
            return f"{base}?v={n}"

        s = re.sub(r'(<link[^>]*href="[^"]*?v5-[a-z]+\.css)(\?v=\d+)?', bump, s)
        if s != old:
            f.write_text(s, encoding="utf-8")
            changed.append(str(f.relative_to(ROOT)))
    return changed


def check() -> int:
    bad = 0
    for f in ROOT.glob("hub/modules/**/*.html"):
        if ".bak" in f.name:
            continue
        s = f.read_text(encoding="utf-8", errors="ignore")
        if BAD_VERSION.search(s):
            print(f"  ❌ {f.relative_to(ROOT)}: 有坏版本号 {BAD_VERSION.search(s).group(0)}")
            bad += 1
    print("  ✅ 没有坏版本号" if not bad else f"  ⚠️ {bad} 个文件有坏版本号")
    return bad


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()

    print("=== 共享层 CSS 同步 ===")
    bad = check()
    if args.check:
        sys.exit(1 if bad else 0)

    problems = sync_copies()
    if problems:
        print(f"  🔄 同步了 {len(problems)} 个过期副本")
        for p in problems[:6]:
            print(f"     {p}")
    else:
        print("  ✅ 所有副本都是最新的")

    changed = bump_versions()
    if changed:
        print(f"  🔢 bump 版本号：{len(changed)} 个文件")
        for c in changed[:8]:
            print(f"     {c}")
    else:
        print("  ℹ️  没有需要 bump 的文件")


if __name__ == "__main__":
    main()
