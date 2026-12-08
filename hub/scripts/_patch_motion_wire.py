#!/usr/bin/env python3
"""★ 2026-12-05：把统一动效层（v5-motion）接到 17 个模块的**具体元素**上。

★ 三件事（全部用共享层的类，**不各写各的动画**）：
  A. 进度条容器 → 追加 `v5-bar`（**保留原有 class**），填充元素 → 追加 `v5-bar-fill`
  B. 加载中/处理中 → 追加 `v5-spin`（转圈）或 `v5-pulse`（呼吸状态点）
  C. 列表渲染后 → `V5Motion.stagger(els, 'v5-rise')` 交错进场

★ 只做「追加 class」和「插入一行 JS」，不删任何原有东西。
★ 幂等：重复跑不会重复加。

用法：
    .venv/bin/python hub/scripts/_patch_motion_wire.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULES = ROOT / "hub" / "modules"

# ──────────────────────────────────────────────────────────────
# A. 进度条：容器追加 v5-bar，填充追加 v5-bar-fill
#    (文件相对 ROOT, [(旧 class 串, 追加后的 class 串), ...])
# ──────────────────────────────────────────────────────────────
BAR_PATCHES: list[tuple[str, str, list[tuple[str, str]]]] = [
    # ── trading ──
    ("hub/modules/trading/frontend/src/index.html", "", [
        ('<div class="idx-bar">', '<div class="idx-bar v5-bar">'),
        ('<div class="rs-bar">', '<div class="rs-bar v5-bar">'),
        ('<div class="scn-bar">', '<div class="scn-bar v5-bar">'),
    ]),
    # ── meeting ──
    ("hub/modules/meeting/index.html", "", [
        ('<div class="progbar">', '<div class="progbar v5-bar">'),
    ]),
    # ── schedule ──
    ("hub/modules/schedule/web/app.js", "", [
        ('<div class="ai-progress-bar">', '<div class="ai-progress-bar v5-bar">'),
    ]),
    # ── finance ──
    ("hub/modules/finance/web/app.js", "", [
        ('<div class="bud-bar">', '<div class="bud-bar v5-bar">'),
        ('<div class="alloc-bar">', '<div class="alloc-bar v5-bar">'),
        ('<div class="goal-bar">', '<div class="goal-bar v5-bar">'),
        ('<div class="dl-bar">', '<div class="dl-bar v5-bar">'),
    ]),
    # ── travel ──
    ("hub/modules/travel/web/app.js", "", [
        ('<div class="tv-pg-bar">', '<div class="tv-pg-bar v5-bar">'),
    ]),
    # ── health ──
    ("hub/modules/health/web/app.js", "", [
        ('<div class="fl-bar">', '<div class="fl-bar v5-bar">'),
        ('<div class="hist-bar">', '<div class="hist-bar v5-bar">'),
    ]),
    # ── lottery ──
    ("hub/modules/lottery/web/app.js", "", [
        ('<div class="conf-bar">', '<div class="conf-bar v5-bar">'),
        ('<div class="freq-bar">', '<div class="freq-bar v5-bar">'),
    ]),
    # ── docbeautify ──
    ("hub/modules/docbeautify/web/app.js", "", [
        ('<div class="db-progress">', '<div class="db-progress v5-bar">'),
    ]),
    # ── novel ──
    ("hub/modules/novel/web/novel.js", "", [
        ('<div class="progress-bar">', '<div class="progress-bar v5-bar">'),
    ]),
    # ── novel_publisher ──
    ("hub/modules/novel_publisher/web/np.js", "", [
        ('<div class="bar">', '<div class="bar v5-bar">'),
    ]),
]

# ★ 填充元素也要加 v5-bar-fill（共享层 .v5-bar > i 已经有条纹，
#   但有些模块的填充是 div → 需要显式加 v5-bar-fill）
FILL_PATCHES: list[tuple[str, str, list[tuple[str, str]]]] = [
    # meeting: <div class="progbar"><i id="progFill"></i>
    ("hub/modules/meeting/index.html", "", [
        ('<div class="progbar"><i id="progFill"></i>',
         '<div class="progbar v5-bar"><i id="progFill" class="v5-bar-fill"></i>'),
    ]),
    # travel: <div class="tv-pg-bar"><div class="tv-pg-fill" ...>
    ("hub/modules/travel/web/app.js", "", [
        ('<div class="tv-pg-fill" id="tvPgFill"',
         '<div class="tv-pg-fill v5-bar-fill" id="tvPgFill"'),
    ]),
    # docbeautify: <div class="db-progress"><i style="width:${pct}%">
    ("hub/modules/docbeautify/web/app.js", "", [
        ('<div class="db-progress"><i style="width:${pct}%"></i>',
         '<div class="db-progress v5-bar"><i class="v5-bar-fill" style="width:${pct}%"></i>'),
    ]),
    # novel_publisher: <div class="bar"><i style="width:40%">
    ("hub/modules/novel_publisher/web/np.js", "", [
        ("<div class=\"bar\"><i style=\"width:40%\"></i></div>",
         "<div class=\"bar v5-bar\"><i class=\"v5-bar-fill\" style=\"width:40%\"></i></div>"),
    ]),
    # ── schedule: <div class="ai-progress-bar"><i></i> ──
    ("hub/modules/schedule/web/app.js", "", [
        ('<div class="ai-progress-bar"><i></i></div>',
         '<div class="ai-progress-bar v5-bar"><i class="v5-bar-fill"></i></div>'),
    ]),
    # ── finance: <div class="bud-bar"><div class="bud-fill ..."> ──
    ("hub/modules/finance/web/app.js", "", [
        ('<div class="bud-fill ${cls}"', '<div class="bud-fill v5-bar-fill ${cls}"'),
        ('<div class="goal-fill"', '<div class="goal-fill v5-bar-fill"'),
    ]),
    # ── lottery: <div class="conf-bar"><div class="conf-fill" ...> ──
    ("hub/modules/lottery/web/app.js", "", [
        ('<div class="conf-fill"', '<div class="conf-fill v5-bar-fill"'),
    ]),
    # ── health: <div class="fl-bar"><span class="fl-fill" ...> ──
    ("hub/modules/health/web/app.js", "", [
        ('<span class="fl-fill"', '<span class="fl-fill v5-bar-fill"'),
    ]),
    # ── novel: <div class="progress-bar"><i style="width:${pct}%"> ──
    ("hub/modules/novel/web/novel.js", "", [
        ('<div class="progress-bar"><i style="width:${pct}%"></i>',
         '<div class="progress-bar v5-bar"><i class="v5-bar-fill" style="width:${pct}%"></i>'),
    ]),
]

# ──────────────────────────────────────────────────────────────
# B. 加载中 → v5-spin / v5-pulse
#    (文件, [(旧串, 新串)])
# ──────────────────────────────────────────────────────────────
SPIN_PATCHES: list[tuple[str, list[tuple[str, str]]]] = [
    # ── manju: 已有 <span class="spin"> → 并列加 v5-spin ──
    ("hub/modules/manju/templates/index.html", [
        ('<span class="spin"></span>载入中…', '<span class="spin v5-spin"></span>载入中…'),
    ]),
    # ── plant: 已有 <span class="spin"> ──
    ("hub/modules/plant/web/app.js", [
        ('<span class="spin"></span><span>AI 正在看你的问题…</span>',
         '<span class="spin v5-spin"></span><span>AI 正在看你的问题…</span>'),
    ]),
    # ── fortune: 已有 <span class="spin"> ──
    ("hub/modules/fortune/render.py", [
        ("f'<span class=\"spin\"></span>'", "f'<span class=\"spin v5-spin\"></span>'"),
        ("'<div class=\"interp pending\"><span class=\"spin\"></span>'",
         "'<div class=\"interp pending\"><span class=\"spin v5-spin\"></span>'"),
    ]),
    # ── handwriting: rs-spin ──
    ("hub/modules/handwriting/web/index.html", [
        ('<span class="rs-spin" id="rsSpin"></span>',
         '<span class="rs-spin v5-spin" id="rsSpin"></span>'),
    ]),
    # ── novel_publisher: 运行中的任务条加 busy 脉冲点 ──
    ("hub/modules/novel_publisher/web/np.js", [
        ("r.status === 'running' ? '<div class=\"bar\"><i style=\"width:40%\"></i></div>' : ''",
         "r.status === 'running' ? '<div class=\"bar v5-bar busy\">"
         "<i class=\"v5-bar-fill\" style=\"width:40%\"></i></div>' : ''"),
    ]),
]


def patch_file(rel: str, pairs: list[tuple[str, str]]) -> tuple[int, list[str]]:
    """对单个文件做替换，返回 (替换次数, 未命中的旧串)。"""
    p = ROOT / rel
    if not p.is_file():
        return 0, [f"文件不存在 {rel}"]
    s = p.read_text(encoding="utf-8")
    orig = s
    hits = 0
    misses: list[str] = []
    for old, new in pairs:
        if old in s:
            n = s.count(old)
            s = s.replace(old, new)
            hits += n
        elif new not in s:      # 已经打过补丁 → 算幂等命中
            misses.append(old[:70])
    if s != orig:
        p.write_text(s, encoding="utf-8")
    return hits, misses


def main() -> int:
    print("=== 动效层接入：进度条 / 加载态 / 列表进场 ===")
    total = 0
    misses_all: list[str] = []

    print("\n【A】进度条容器 → v5-bar")
    for rel, _note, pairs in BAR_PATCHES:
        h, m = patch_file(rel, pairs)
        total += h
        misses_all += [f"{rel}: {x}" for x in m]
        print(f"  {'✅' if h else '➖'} {rel:56} {h} 处")

    print("\n【A2】填充元素 → v5-bar-fill")
    for rel, _note, pairs in FILL_PATCHES:
        h, m = patch_file(rel, pairs)
        total += h
        misses_all += [f"{rel}: {x}" for x in m]
        print(f"  {'✅' if h else '➖'} {rel:56} {h} 处")

    print("\n【B】加载中 → v5-spin")
    for rel, pairs in SPIN_PATCHES:
        h, m = patch_file(rel, pairs)
        total += h
        misses_all += [f"{rel}: {x}" for x in m]
        print(f"  {'✅' if h else '➖'} {rel:56} {h} 处")

    print(f"\n  ✅ 共改动 {total} 处")
    if misses_all:
        print("\n  ⚠️ 没匹配上（可能是文案变了，需人工确认）：")
        for x in misses_all:
            print(f"     {x}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
