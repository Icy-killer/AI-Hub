#!/usr/bin/env python3
"""★ 2026-12-07：把所有模块的「主题/氛围」按钮统一成「外观」按钮组。

用户原话：
    「主题配色全部统一……用月亮、太阳表示黑暗模式、白天模式，
      用彩色板表示配色，配色也趋同一致；另外增加页面粒子效果，
      至少 7 种，通过粒子按钮设置，和主题这块一致」

做法：
    1. 把散落的 <button data-v5-theme-btn> / <button data-v5-atmos-btn>
       换成**一个占位元素** <span data-v5-appearance="..."></span>
       —— v5-theme.js 在 DOMContentLoaded 时把它展开成三个并排小图标按钮。
    2. 引入 <script src=".../v5-particles.js">（粒子引擎，共享层）。
    3. 顺带把还残留的 emoji 图标（🌗 🎨）换成空按钮（由 iconSvg 填充）。

★ 幂等：已经是 <span data-v5-appearance> 的不动；重复跑不会重复插入。
★ 只改 HTML 结构，不动各模块的业务逻辑。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# ★ 需要处理的所有 HTML（静态模板 + 服务端渲染模板）
HTML_FILES = [
    "hub/modules/docbeautify/web/index.html",
    "hub/modules/ebookwall/web/index.html",
    "hub/modules/finance/web/index.html",
    "hub/modules/handwriting/web/index.html",
    "hub/modules/health/web/index.html",
    "hub/modules/imagegen/templates/index.html",
    "hub/modules/lottery/web/index.html",
    "hub/modules/manju/templates/index.html",
    "hub/modules/meeting/index.html",
    "hub/modules/novel/web/index.html",
    "hub/modules/novel_publisher/web/index.html",
    "hub/modules/pccleaner/web/index.html",
    "hub/modules/plant/web/index.html",
    "hub/modules/schedule/web/index.html",
    "hub/modules/trading/frontend/src/index.html",
    "hub/modules/travel/web/index.html",
]

# ★ 匹配单个主题/氛围按钮（含属性顺序任意、内联 emoji 任意）
THEME_BTN = re.compile(
    r"<button\b[^>]*\bdata-v5-theme-btn\b[^>]*>\s*(?:[🌗🌙☀️☀🎨✨]|<span[^>]*>\s*</span>)?\s*</button>",
    re.S,
)
ATMOS_BTN = re.compile(
    r"<button\b[^>]*\bdata-v5-atmos-btn\b[^>]*>\s*(?:[🌗🌙☀️☀🎨✨]|<span[^>]*>\s*</span>)?\s*</button>",
    re.S,
)
# ★ trading 的按钮里包着 <span class="top-ico" data-ico="palette"></span>
ATMOS_BTN_SPAN = re.compile(
    r"<button\b[^>]*\bdata-v5-atmos-btn\b[^>]*>\s*<span[^>]*>\s*</span>\s*</button>",
    re.S,
)
THEME_BTN_SPAN = re.compile(
    r"<button\b[^>]*\bdata-v5-theme-btn\b[^>]*>\s*<span[^>]*>\s*</span>\s*</button>",
    re.S,
)

APPEARANCE_SPAN = '<span data-v5-appearance="{slot}"></span>'


def slot_for(path: Path) -> str:
    """占位元素的 data-v5-appearance 值（用模块名，便于排查）。"""
    parts = path.parts
    if "modules" in parts:
        i = parts.index("modules")
        if i + 1 < len(parts):
            return parts[i + 1]
    return path.stem


def patch(path: Path) -> str:
    src = path.read_text(encoding="utf-8")
    orig = src

    # ---- 1. 找到所有主题/氛围按钮，把**连续的一组**替换成一个占位 ----
    lines = src.split("\n")
    out: list[str] = []
    i = 0
    slot = slot_for(path)
    changed_btns = False
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        is_theme = bool(THEME_BTN.search(line)) or bool(THEME_BTN_SPAN.search(line))
        is_atmos = bool(ATMOS_BTN.search(line)) or bool(ATMOS_BTN_SPAN.search(line))
        if not (is_theme or is_atmos):
            out.append(line)
            i += 1
            continue

        # ★ 把这一行（以及可能的多行按钮）整块吃掉
        block = [line]
        j = i
        # 多行按钮：直到出现 </button>
        if "</button>" not in line:
            while j + 1 < len(lines) and "</button>" not in block[-1]:
                j += 1
                block.append(lines[j])
        # 收集紧邻的主题/氛围按钮（允许中间有空行）
        while True:
            k = j + 1
            while k < len(lines) and not lines[k].strip():
                k += 1
            if k < len(lines) and (THEME_BTN.search(lines[k]) or THEME_BTN_SPAN.search(lines[k])
                                   or ATMOS_BTN.search(lines[k]) or ATMOS_BTN_SPAN.search(lines[k])):
                # 中间的空行丢掉
                while j + 1 < k:
                    j += 1
                    block.append(lines[j])
                j = k
                if "</button>" not in lines[j]:
                    while j + 1 < len(lines) and "</button>" not in block[-1]:
                        j += 1
                        block.append(lines[j])
            else:
                break

        indent = re.match(r"^\s*", line).group(0)
        out.append(indent + APPEARANCE_SPAN.format(slot=slot))
        changed_btns = True
        i = j + 1

    src = "\n".join(out)

    # ---- 2. 插入 v5-particles.js（在 v5-theme.js 之前） ----
    if "v5-particles.js" not in src:
        m = re.search(r'<script\s+src="([^"]*)/v5-theme\.js(\?v=\d+)?"\s*></script>', src)
        if m:
            prefix = m.group(1)
            ins = (
                '<!-- ★ 2026-12-07 页面粒子背景引擎（8 种效果 + 关闭）：'
                '单 canvas 固定层，rAF + 时间增量，'
                '尊重 prefers-reduced-motion -->\n'
                f'<script src="{prefix}/v5-particles.js?v=1"></script>\n'
            )
            src = src[:m.start()] + ins + src[m.start():]

    if src != orig:
        path.write_text(src, encoding="utf-8")
        return "patched"
    return "unchanged"


def main() -> int:
    bad = 0
    for rel in HTML_FILES:
        p = ROOT / rel
        if not p.is_file():
            print(f"  ⚠️  缺失 {rel}")
            bad += 1
            continue
        try:
            r = patch(p)
        except Exception as e:      # noqa: BLE001
            print(f"  ❌ {rel}: {e}")
            bad += 1
            continue
        left = 0
        s = p.read_text(encoding="utf-8")
        for pat in (THEME_BTN, THEME_BTN_SPAN, ATMOS_BTN, ATMOS_BTN_SPAN):
            # ★ findall 在没有捕获组时返回字符串列表，有捕获组时返回 int 列表
            hits = pat.findall(s)
            left += len(hits)
        has_app = "data-v5-appearance" in s
        has_part = "v5-particles.js" in s
        flag = "✅" if (left == 0 and has_app and has_part) else "⚠️ "
        if left or not has_app or not has_part:
            bad += 1
        print(f"  {flag} {rel:52} {r}  残留按钮={left} 外观组={has_app} 粒子脚本={has_part}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
