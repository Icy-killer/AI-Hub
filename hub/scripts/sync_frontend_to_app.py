#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ 把开发版的前端同步到**已安装的 AI-Hub.app**（★ 2026-12-10）

★ 为什么需要这个脚本 ★
----------------------
用户的 AI-Hub 是**打包版**（/Applications/AI-Hub.app），
它跑的是**打包那一刻**的前端 ⇒ ★ 我在开发版改的 index.html / vendor/*.js
根本不会出现在用户看到的页面上 ★ ★ ★
（★ 本次「串台」就是这么发生的：★ 用户看到的是 12:19 构建的旧文件 ★）

★ 打包布局的坑（★ 见记忆 aihub-frozen-static-nested-dir-trap）★★ ★ ★
    每个静态文件都被 PyInstaller 包成**同名目录**：
        frontend/src/index.html/index.html
        frontend/src/vendor/tq-lhb.js/tq-lhb.js
    ⇒ 同步时必须写进 `<同名目录>/<同名文件>`，★ 不能直接写 `index.html` ★ ★ ★

★ 用法 ★
    .venv/bin/python hub/scripts/sync_frontend_to_app.py            # 只同步，不重启
    .venv/bin/python hub/scripts/sync_frontend_to_app.py --restart   # 同步后重启 AI-Hub.app
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "hub" / "modules" / "trading" / "frontend" / "src"
APP = Path("/Applications/AI-Hub.app/Contents/Resources/backend/_internal/hub/modules/trading/frontend/src")

# ★ 只需要同步这些（★ 排除 .bak 备份文件和临时文件 ★）
SKIP_SUFFIX = (".bak", ".bak-*", ".pyc", "~")


def _is_skipped(name: str) -> bool:
    if name.startswith("."):
        return True
    return any(s in name for s in SKIP_SUFFIX)


def _target_for(dst_root: Path, rel: Path) -> Path:
    """★ 计算目标路径（★ 处理同名目录布局 ★）"""
    cand = dst_root / rel
    if cand.is_dir():
        # ★ 已是同名目录 ⇒ 写进里面的同名文件
        return cand / rel.name
    # 父目录可能是同名目录（如 vendor/）
    parent = cand.parent
    if parent.is_dir() and parent.name == cand.name:
        return parent / cand.name
    return cand


def sync_one(src_file: Path, dst_root: Path, rel: Path) -> bool:
    target = _target_for(dst_root, rel)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, target)
        return True
    except Exception as e:      # noqa: BLE001
        print(f"  ✗ {rel}: {e}")
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--restart", action="store_true", help="同步后重启 AI-Hub.app")
    ap.add_argument("--app", default=str(APP), help="已安装 app 的 frontend/src 路径")
    args = ap.parse_args()

    dst_root = Path(args.app)
    if not SRC.exists():
        print(f"✗ 开发版前端不存在：{SRC}")
        return 1
    if not dst_root.exists():
        print(f"✗ 安装版前端不存在：{dst_root}")
        print("  ⇒ 是不是还没装过 app？")
        return 1

    ok = fail = 0
    skipped = []

    # ① 顶层文件
    for f in sorted(SRC.iterdir()):
        if f.is_dir():
            continue
        if _is_skipped(f.name):
            skipped.append(f.name)
            continue
        if sync_one(f, dst_root, Path(f.name)):
            ok += 1
        else:
            fail += 1

    # ② vendor/ 与其它子目录
    for sub in sorted(SRC.iterdir()):
        if not sub.is_dir() or sub.name.startswith("."):
            continue
        for f in sorted(sub.rglob("*")):
            if not f.is_file() or _is_skipped(f.name):
                continue
            rel = f.relative_to(SRC)
            if sync_one(f, dst_root, rel):
                ok += 1
            else:
                fail += 1

    print(f"✅ 同步完成：{ok} 个文件" + (f"，失败 {fail}" if fail else ""))
    if skipped:
        print(f"   （跳过 {len(skipped)} 个备份/临时文件）")

    # ③ 校验：v-deep 必须存在
    try:
        idx = dst_root / "index.html"
        real = idx / "index.html" if idx.is_dir() else idx
        text = real.read_text(encoding="utf-8")
        checks = {
            'id="v-deep"': 'v-deep 视图',
            "九维推理依据": "九维推理依据卡",
            "tq-lhb.js": "龙虎榜脚本引入",
            "tq-intraday.js": "分时脚本引入",
        }
        print("   校验：")
        for needle, label in checks.items():
            print(f"     {'✓' if needle in text else '✗'} {label}")
    except Exception as e:      # noqa: BLE001
        print(f"   ⚠ 校验失败：{e}")

    if args.restart:
        print("\n🔄 重启 AI-Hub.app …")
        subprocess.run(["osascript", "-e", 'quit app "AI-Hub"'], check=False)
        import time
        time.sleep(3)
        subprocess.run(["open", "-a", "AI-Hub"], check=False)
        print("   已发出重启指令（★ 模块服务由 supervisor 拉起，★ 等几秒即可 ★）")

    return 0


if __name__ == "__main__":
    sys.exit(main())
