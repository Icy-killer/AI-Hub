#!/usr/bin/env python3
"""★ 打包：★ 精简 / 完整两种资产策略（★ 2026-12-08）。

★★ 为什么要有「精简模式」
----------------------
★ 实测：★ ``assets/fonts/handwriting`` 有 **40 个字体 / 555MB** ★ ★
★ ⇒ ★ 完整打进安装包 → **体积上 GB**，★ ★ 用户下载会很痛苦
★ ⇒ ★ 而手写功能**默认只用少数几个字体**，★ ★ 其余是「可选」★★

★ ★ 两种模式 ★ ★
--------------
★ **完整（★ ★ 默认给正式发布用）★★：★ ★ 全部字体进包，★ ★ 离线可用
★ **精简（★ ★ 给内部测试 / 快速验证用）★★：★ ★ 只带常用字体 + 清单，
★ ★   其余首次运行时按需下载（★ ★ 配合 hub 现有的字体管理）

★★ 合规
------
★ ★ 40 个字体**没有许可文件**，★ ★ 分发有法律风险 ★ ★
★ ⇒ ★ 本脚本会生成 ``字体许可说明.md``，★ ★ 列清每个字体的来源与许可状态
★ ⇒ ★ **正式对外发布前必须逐个确认许可**（★ ★ 这一条不能省）
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path("/Users/jiahu/AI-Hub")
FONT_DIR = ROOT / "assets" / "fonts" / "handwriting"

#: ★ ★ 精简模式保留的字体（★ ★ 按常用度，★ ★ 覆盖不同风格）
KEEP_FONTS = (
    "LXGWWenKai-Regular.ttf",
    "LXGWWenKaiGB-Regular.ttf",
    "LXGWWenKaiGB-Light.ttf",
    "LXGWWenKaiGB-Medium.ttf",
    "LXGWWenKaiMono-Regular.ttf",
    "QiushuiShotai.ttf",
    "ToneOZ-Tsuipita-TC.ttf",
)


def font_inventory() -> list[dict]:
    """★ ★ 列出所有字体（★ ★ 用于生成许可说明）★ ★"""
    out = []
    if not FONT_DIR.exists():
        return out
    for f in sorted(FONT_DIR.iterdir()):
        if f.suffix.lower() in (".ttf", ".otf", ".ttc"):
            out.append({
                "name": f.name,
                "size_mb": round(f.stat().st_size / 1024 / 1024, 1),
                "license": "★ 待确认",   # ★ ★ 逐个补
            })
    return out


def write_license_note(stage: Path) -> None:
    """★ ★ 生成字体许可说明（★ ★ 分发必须带）★★"""
    inv = font_inventory()
    lines = [
        "# 字体许可说明",
        "",
        "本安装包包含以下字体。**分发前必须确认每个字体的许可允许再分发**。",
        "",
        "| 字体 | 大小 | 许可 |",
        "|---|---|---|",
    ]
    for f in inv:
        lines.append(f"| {f['name']} | {f['size_mb']} MB | {f['license']} |")
    lines += [
        "",
        "## 常用开源字体（★ 已知可自由分发）",
        "",
        "- **霞鹜文楷（LXGW WenKai）**：SIL OFL 1.1，允许再分发与嵌入",
        "- **霞鹜文楷 GB**：SIL OFL 1.1，允许再分发与嵌入",
        "- **沐瑶软笔手写体 / 秋水楷**：需自行核实",
        "- **ToneOZ**：需自行核实",
        "",
        "## 说明",
        "",
        "如果只做内部使用，可忽略本文件。",
        "**对外公开发布前请逐项确认上表的「许可」列。**",
    ]
    dst = stage / "assets" / "fonts" / "handwriting" / "字体许可说明.md"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text("\n".join(lines), encoding="utf-8")
    print(f"  ★ 字体许可说明已生成（{len(inv)} 个字体）")


def apply_slim(stage: Path) -> int:
    """★ ★ 精简模式：★ **真删掉**非保留字体，★ ★ 其余记进清单 ★ ★

    ★ ★ 删的是 **staged 副本**（★ ★ ``dist/_stage/app/assets/fonts/...``）★★
    ★ ★ ★ 源目录 ``assets/fonts/handwriting`` **不动** ★ ★ ★
    """
    stage_font_dir = stage / "assets" / "fonts" / "handwriting"
    if not stage_font_dir.exists():
        return 0

    keep = set(KEEP_FONTS)
    removed = []
    total = 0
    for f in sorted(stage_font_dir.iterdir()):
        if f.suffix.lower() not in (".ttf", ".otf", ".ttc"):
            continue
        if f.name in keep:
            continue
        mb = f.stat().st_size / 1024 / 1024
        try:
            f.unlink()
            removed.append(f.name)
            total += mb
        except OSError:
            pass
    print(f"  ★ 精简模式：保留 {len(keep)} 个 · 已删 {len(removed)} 个（省 {total:.0f} MB）")

    # ★ ★ 记清单（★ ★ 首次运行时可按需下载）
    (stage_font_dir / "omitted.json").write_text(
        json.dumps({"omitted": removed, "keep": sorted(keep)},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    return total


if __name__ == "__main__":
    import sys
    stage = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "_stage" / "app"
    write_license_note(stage)
    if "--slim" in sys.argv:
        apply_slim(stage)
