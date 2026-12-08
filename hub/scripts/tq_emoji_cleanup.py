#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 老虎炒股 · emoji 全量清理（★ 零 emoji 铁律）

用户铁律（长期）：★ **零 emoji** —— 界面里所有图标都用 `v5-icons.js` 的 `iconSvg()`
★ emoji 在 macOS / Windows / 手机上渲染完全不同 → ★ 外观不统一

★★★ 为什么 emoji 会不断冒出来
  · 静态 HTML 里手写的（🎯 🔬 📊 …）
  · ★ **JS 运行时动态插入的**（★ 最容易漏 —— ★ 顶栏那个 🐯 就是 `tq-common.js`
    在运行时改 `loginBtn.textContent` 造成的）
  · ★ `tq-cmd.js` 的命令面板数据表（★ 一整张 emoji 表）

★ 本脚本做三件事
  ① 扫出所有运行时 emoji（★ 跳过文件头注释）
  ② 按映射表换成 `data-ico` 的 SVG 占位
  ③ 换不了的（★ 纯装饰符号如 ✅❌⚠️）→ ★ 换成 v5-icons 里的对应 key
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BASE = Path("/Users/jiahu/AI-Hub/hub/modules/trading/frontend/src/vendor")

#: ★ emoji → v5-icons key（★ 只列图标库里真实存在的 key）
EMOJI_TO_ICON = {
    "🐯": "target", "🎯": "target", "🔔": "bell", "👤": "users",
    "📤": "upload", "🎨": "palette", "⚙": "gear", "⚙️": "gear",
    "⭐": "bookmark", "🔬": "microscope", "📊": "chart", "💹": "swap",
    "🕰": "history", "🕰️": "history", "📚": "book", "🤖": "bot",
    "💾": "save", "📡": "wifi", "🔍": "search", "📖": "book",
    "🏆": "award", "📭": "inbox", "⏳": "clock", "🔌": "plug",
    "➕": "plus", "✕": "x", "☰": "list", "🔄": "refresh",
    "📈": "up", "📉": "down", "💰": "money", "📥": "download",
    "🏷": "tag", "🏭": "factory", "🔀": "swap", "📌": "pin",
    "📰": "news", "📐": "ruler", "🔊": "sound", "📋": "clipboard",
    "🛡": "shield", "🗑": "trash", "🚀": "rocket", "🔗": "link",
    "🔌": "plug", "💸": "money", "💡": "bulb", "📍": "location",
    "🧠": "brain", "🔒": "lock", "🔓": "lock", "⚡": "flash",
    "✅": "check", "❌": "x", "⚠️": "warning", "⚠": "warning",
    "📭": "inbox", "➖": "minus", "🟢": "up", "🔴": "down",
}
#: ★ 这些直接删掉（★ 是纯文字符号，★ 不需要图标）
DROP = {"️", "️", "✕", "✖", "✗", "‹", "›", "«", "»"}

ICON_RE = re.compile(r"[\U0001F300-\U0001FAFF☀-➿⬀-⯿\U0001F000-\U0001F2FF️]")


def find_emoji(text: str) -> list[str]:
    return [c for c in text if c in EMOJI_TO_ICON or c in DROP]


def convert(text: str) -> tuple[str, int]:
    """把一行里的 emoji 换成 SVG 占位。返回 (新文本, 替换数)。"""
    n = 0
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        # ★ 变体选择符跟随在前面的 emoji
        if ch == "️" and out:
            out.pop(); i += 1; continue
        if ch in EMOJI_TO_ICON:
            key = EMOJI_TO_ICON[ch]
            out.append(f'<span class="tq-ico" data-ico="{key}"></span>')
            n += 1
            i += 1
            continue
        if ch in DROP:
            i += 1; n += 1; continue
        out.append(ch)
        i += 1
    return "".join(out), n


def scan(verbose: bool = True) -> list[tuple[Path, int, list[str]]]:
    """扫出所有运行时 emoji。"""
    hits = []
    for p in sorted(BASE.glob("*.js")):
        if ".bak-" in p.name:
            continue
        txt = p.read_text(encoding="utf-8")
        lines = txt.split("\n")
        total = 0
        found = []
        for i, line in enumerate(lines, 1):
            if i <= 6:                    # ★ 文件头注释不算
                continue
            if "★" in line and line.strip().startswith(("*", "//", "/*")):
                continue                 # ★ 纯注释行不算
            es = find_emoji(line)
            if es:
                total += len(es)
                found.append((i, "".join(sorted(set(es)))))
        if total:
            hits.append((p, total, found))
    if verbose:
        for p, total, found in hits:
            print(f"  {p.name}: {total} 处")
            for i, chars in found[:6]:
                print(f"      L{i}: {chars}")
    return hits


def apply_fix() -> int:
    """把所有运行时 emoji 换成 SVG 占位。"""
    total = 0
    for p in sorted(BASE.glob("*.js")):
        if ".bak-" in p.name:
            continue
        txt = p.read_text(encoding="utf-8")
        lines = txt.split("\n")
        changed = False
        for i, line in enumerate(lines):
            if i <= 6:
                continue
            st = line.strip()
            if st.startswith(("*", "//", "/*")):
                continue
            if not find_emoji(line):
                continue
            new, n = convert(line)
            if n:
                lines[i] = new
                total += n
                changed = True
        if changed:
            p.write_text("\n".join(lines), encoding="utf-8")
            print(f"  ✅ {p.name}: 替换 {total} 处（累计）")
    return total


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "scan"
    if mode == "scan":
        print("  ★ 运行时 emoji 扫描：")
        hits = scan()
        print(f"\n  共 {sum(h[1] for h in hits)} 处，{len(hits)} 个文件")
    elif mode == "fix":
        print("  ★ 清理中：")
        n = apply_fix()
        print(f"\n  ★ 共替换 {n} 处")
        print("  ★ 再扫一次：")
        scan()
    return 0


if __name__ == "__main__":
    sys.exit(main())
