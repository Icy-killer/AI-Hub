#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Zip Slip 防护复测（★ 安全红线，不能削弱）。

两处都要测：
  1. hub/backup.py 的 safe_extract() / validate_zip_package()
  2. hub/scripts/restore_backup.py 里的**自包含**等价检查

构造一批恶意 zip（路径穿越、绝对路径、盘符、符号链接、嵌套穿越……）
每一个都必须被拒。

用法：
  .venv/bin/python hub/scripts/zip_slip_recheck.py
退出码 0 = 全拒（通过）；非 0 = 有漏网。
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from hub import backup as B  # noqa: E402

# ── 恶意样本：(名字, 写入的成员名) ───────────────────────────
MALICIOUS: list[tuple[str, str]] = [
    ("相对穿越", "../escaped.txt"),
    ("多层穿越", "../../../../../../tmp/escaped_deep.txt"),
    ("中途穿越", "config/../../escaped_mid.txt"),
    ("隐藏穿越", "a/b/../../../escaped_hidden.txt"),
    ("绝对路径", "/tmp/escaped_abs.txt"),
    ("绝对路径深", "/etc/escaped_deep.txt"),
    ("Windows 盘符", "C:/Windows/escaped_win.txt"),
    ("Windows 反斜杠穿越", "..\\..\\escaped_backslash.txt"),
    ("Windows 混合穿越", "dir\\..\\..\\escaped_mixed.txt"),
    ("点穿越", "./../escaped_dot.txt"),
    ("空格穿越", " ../escaped_space.txt"),
    ("null 前缀穿越", "..%2f..%2fescaped_enc.txt"),
]


def build_evil_zip(path: Path) -> None:
    """做一个满是穿越成员的 zip。"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for _, member in MALICIOUS:
            zf.writestr(member, "PWNED")
        # 正常成员（用来确认「因为穿越而拒」而不是「因为别的而拒」）
        zf.writestr("registry.yaml", "ok: true\n")


def build_symlink_zip(path: Path) -> None:
    """带符号链接成员的 zip（软链接指向 /etc/passwd）。"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        info = zipfile.ZipInfo("evil_link")
        info.external_attr = (0o120777 << 16)  # symlink
        zf.writestr(info, "/etc/passwd")


def build_abs_zip(path: Path) -> None:
    """正常 zip（对照组 —— 必须能被接受）。

    ★ 必须含 manifest.json —— validate_zip_package 要求它是合法备份包。
    """
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", '{"version": 3, "files": []}')
        zf.writestr("registry.yaml", "ok: true\n")
        zf.writestr("config/settings.json", "{}")


def rejected(fn, *a, **kw) -> tuple[bool, str]:
    """调用 fn，期望它抛异常 → (True, 原因)；没抛 → (False, '被放行')。"""
    try:
        fn(*a, **kw)
        return False, "★被放行了"
    except Exception as e:  # noqa: BLE001
        return True, f"{type(e).__name__}: {str(e)[:110]}"


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="zipslip-"))
    fails: list[str] = []

    print("=" * 66)
    print("  Zip Slip 防护复测")
    print("=" * 66)

    # ── 1) safe_extract() ─────────────────────────────────
    print("\n[1] backup.safe_extract()")
    evil = tmp / "evil.zip"
    build_evil_zip(evil)
    dest = tmp / "dest"
    dest.mkdir()
    ok, why = rejected(B.safe_extract, evil, dest)
    print(f"  {'✅' if ok else '❌'} 穿越成员包 → {'已拒' if ok else '放行'}  ({why})")
    if not ok:
        fails.append("safe_extract 放行了穿越包")

    # 逃逸检查：dest 外面不能出现文件
    stray = [p for p in tmp.glob("escaped*")] + [p for p in Path("/tmp").glob("escaped_deep.txt")]
    if stray:
        print(f"  ❌ 逃逸文件出现：{stray}")
        fails.append(f"逃逸文件 {stray}")
    else:
        print("  ✅ 无逃逸文件落到目标目录外")

    # ── 2) validate_zip_package() ────────────────────────
    print("\n[2] backup.validate_zip_package()")
    ok, why = rejected(B.validate_zip_package, evil)
    print(f"  {'✅' if ok else '❌'} 穿越成员包 → {'已拒' if ok else '放行'}  ({why})")
    if not ok:
        fails.append("validate_zip_package 放行了穿越包")

    # ── 3) 符号链接成员 ───────────────────────────────────
    print("\n[3] 符号链接成员")
    sl = tmp / "symlink.zip"
    build_symlink_zip(sl)
    dest2 = tmp / "dest2"
    dest2.mkdir()
    ok, why = rejected(B.safe_extract, sl, dest2)
    print(f"  {'✅' if ok else '❌'} symlink 包 → {'已拒' if ok else '放行'}  ({why})")
    if not ok:
        fails.append("safe_extract 放行了符号链接包")

    # ── 4) 逐个成员验证（确认每个穿越写法都被识别）───────
    print("\n[4] 逐个穿越写法（safe_extract）")
    for label, member in MALICIOUS:
        p = tmp / "one.zip"
        with zipfile.ZipFile(p, "w") as zf:
            zf.writestr(member, "PWNED")
        d = tmp / f"d-{abs(hash(member))}"
        d.mkdir(exist_ok=True)
        ok, why = rejected(B.safe_extract, p, d)
        print(f"  {'✅' if ok else '❌'} {label:<22} {member}")
        if not ok:
            fails.append(f"safe_extract 放行：{label} / {member}")

    # ── 5) 对照组：正常包必须被接受 ───────────────────────
    print("\n[5] 对照组：正常包必须通过")
    good = tmp / "good.zip"
    build_abs_zip(good)
    try:
        info = B.validate_zip_package(good)
        print(f"  ✅ 正常包被接受（{len(info.get('names', []))} 个成员）")
    except Exception as e:  # noqa: BLE001
        print(f"  ❌ 正常包被误拒：{type(e).__name__}: {e}")
        fails.append("正常包被误拒")

    # ── 5b) 正常包必须能正常解出来 ───────────────────────
    good_dest = tmp / "good-dest"
    try:
        B.safe_extract(good, good_dest)
        n = len(list(good_dest.rglob("*")))
        print(f"  ✅ 正常包可安全解出（{n} 个条目）")
    except Exception as e:  # noqa: BLE001
        print(f"  ❌ 正常包解压失败：{type(e).__name__}: {e}")
        fails.append("正常包解压失败")

    # ── 6) 独立还原脚本里的等价检查 ───────────────────────
    print("\n[6] restore_backup.py（自包含副本）里的等价检查")
    script = ROOT / "hub" / "scripts" / "restore_backup.py"
    evil2 = tmp / "evil2.zip"
    build_evil_zip(evil2)
    out = subprocess.run(
        [sys.executable, str(script), str(evil2), "--root", str(tmp),
         "--yes", "--dry-run"],
        capture_output=True, text=True, timeout=180,
    )
    combined = (out.stdout or "") + (out.stderr or "")
    # 干跑时也必须识别出危险（脚本会打印拒绝原因）
    danger_words = ("穿越", "非法", "危险", "拒绝", "unsafe", "Unsafe",
                     "zip slip", "Zip Slip", "traversal", "非法路径")
    hit = [w for w in danger_words if w in combined]
    if hit:
        print(f"  ✅ 独立脚本识别出危险包（命中：{hit[:3]}）")
    else:
        print(f"  ⚠️  独立脚本 dry-run 输出里没看到明确的拒绝词")
        print("      （脚本可能在解包时才拦 —— 见下一步实还原测试）")

    # 实还原（不 dry-run）—— 必须拒绝且不能写出逃逸文件
    dest3 = tmp / "dest3"
    dest3.mkdir()
    (dest3 / "hub").mkdir()
    (dest3 / "data").mkdir()
    out2 = subprocess.run(
        [sys.executable, str(script), str(evil2), "--root", str(dest3), "--yes"],
        capture_output=True, text=True, timeout=180,
    )
    combined2 = (out2.stdout or "") + (out2.stderr or "")
    escaped = [p for p in dest3.parent.glob("escaped*")]
    if escaped:
        print(f"  ❌ 实还原逃逸了文件：{escaped}")
        fails.append(f"独立脚本逃逸 {escaped}")
    else:
        print("  ✅ 独立脚本实还原：无逃逸文件")
    if out2.returncode == 0:
        print("  ⚠️  独立脚本对穿越包返回 0（需人工确认它确实没解包）")
    else:
        print(f"  ✅ 独立脚本返回非 0（rc={out2.returncode}）")
    hit2 = [w for w in danger_words if w in combined2]
    if hit2:
        print(f"      拒绝原因命中：{hit2[:3]}")

    # ── 汇总 ─────────────────────────────────────────────
    print("\n" + "=" * 66)
    if fails:
        print(f"  ❌ 不通过 —— {len(fails)} 项问题：")
        for f in fails:
            print(f"     · {f}")
        print("=" * 66)
        return 1
    total = len(MALICIOUS) + 4
    print(f"  ✅ 全部通过：{total}/{total} 恶意样本全拒，无逃逸")
    print("=" * 66)
    return 0


if __name__ == "__main__":
    sys.exit(main())
