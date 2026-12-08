#!/usr/bin/env python3
"""共享层一致性校验。

★ 背景：每个模块用自己的 web 目录挂载 StaticFiles，**服务的是本地副本**，
  不是 hub/web/ 的共享层。共享层改完不同步 → 模块还在用旧版。
  → 这个脚本保证 13 个模块的本地副本与 hub/web/ 逐字节一致。

用法：
    .venv/bin/python hub/scripts/check_shared_css.py          # 检查
    .venv/bin/python hub/scripts/check_shared_css.py --fix    # 检查并同步
"""
from __future__ import annotations

import hashlib
import pathlib
import re
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SHARED = ROOT / "hub" / "web"
MODULES = ROOT / "hub" / "modules"

#: 需要保持一致的共享层文件（css + js）
SHARED_FILES = [
    "v5-tokens.css", "v5-themes.css", "v5-core.css", "v5-flat.css",
    "v5-chart.css", "v5-ai.css",
    # ★ 2026-12-04 补齐 JS（之前漏了，导致各模块的 emoji 版主题脚本一直过期）
    "v5-chart.js", "v5-ai.js", "v5-theme.js", "v5-runtime.js", "v5-icons.js",
    # ★ 2026-12-05 动效层 JS
    "v5-motion.js", "v5-motion-boot.js",
    # ★ 2026-12-07 页面粒子背景引擎（8 种效果 + 关闭）
    "v5-particles.js",
]

#: 主题相关文件的版本号参数（改内容后必须 bump，否则浏览器吃缓存）
VERSIONED = re.compile(
    r'(v5-(?:tokens|themes|core|flat|chart|ai|motion|particles|theme|icons)'
    r'\.(?:css|js)\?v=)(\d+)')


def md5(path: pathlib.Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def module_dirs() -> list[pathlib.Path]:
    out = []
    for m in sorted(MODULES.iterdir()):
        if not m.is_dir():
            continue
        web = m / "web"
        if web.is_dir() and (web / "index.html").is_file():
            out.append(web)
    return out


def main() -> int:
    fix = "--fix" in sys.argv
    missing = [f for f in SHARED_FILES if not (SHARED / f).is_file()]
    if missing:
        print(f"❌ 共享层缺文件：{missing}")
        return 2

    print("=== 共享层 → 模块本地副本 一致性 ===")
    bad_total = 0
    fixed = 0
    for web in module_dirs():
        diffs: list[str] = []
        for name in SHARED_FILES:
            src = SHARED / name
            dst = web / name
            if not dst.is_file():
                continue          # 模块没引用这个文件，跳过
            if md5(src) != md5(dst):
                diffs.append(name)
        if diffs:
            bad_total += 1
            print(f"  ⚠️  {web.parent.name:12} 不一致：{', '.join(diffs)}")
            if fix:
                for name in diffs:
                    shutil.copy2(SHARED / name, web / name)
                    # bump 该模块 index.html 里的版本号
                    idx = web / "index.html"
                    if idx.is_file():
                        s = idx.read_text(encoding="utf-8")
                        s2 = VERSIONED.sub(
                            lambda m: m.group(1) + str(int(m.group(2)) + 1), s)
                        if s2 != s:
                            idx.write_text(s2, encoding="utf-8")
                fixed += 1
                print(f"      ✅ 已同步并 bump 版本号")
        else:
            print(f"  ✅  {web.parent.name:12} 一致")

    if bad_total == 0:
        print(f"\n✅ 全部一致（{len(module_dirs())} 个模块）")
        return 0
    if fix:
        print(f"\n✅ 已同步 {fixed} 个模块（版本号已 bump）")
        print("   ★ 记得重启相关模块服务")
        return 0
    print(f"\n❌ {bad_total} 个模块不一致 —— 跑 --fix 同步")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
