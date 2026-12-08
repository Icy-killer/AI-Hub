#!/usr/bin/env python3
"""加固还原脚本的 root 判定：不像工作台根目录就**拒绝动手**。

★ 实测踩到的坑：脚本被解压到 /tmp/xxx 时，`SCRIPT_PATH.parents[2]` = "/"
  → 还原会往 "/data/hub.db" 写 → Permission denied（运气好）
  → 更糟的情况：写到别的同名目录里，静默覆盖别人的数据。

★ 修法：
  1. root 判定必须是「有 hub/ 或 data/ 或 registry.yaml」三者之一
  2. 判定失败 → **默认拒绝**（不是"询问后继续"），除非显式 --force
  3. 显式给了 --root 但那目录不像工作台 → 拒绝
"""
import pathlib

P = pathlib.Path("/Users/jiahu/AI-Hub/hub/scripts/restore_backup.py")
s = P.read_text(encoding="utf-8")
orig = len(s)

old = '''    root = Path(args.root).expanduser().resolve() if args.root else ROOT

    # ★ --launch-only：只起服务 + 开浏览器（给「双击还原.command」用）
    if args.launch_only:
        return launch(root)
    if not (root / "hub").is_dir() and not (root / "data").is_dir():
        warn(f"看起来不像工作台根目录：{root}")
        if not args.yes:
            if input("仍要继续吗？[y/N]: ").strip().lower() not in ("y", "yes"):
                info("已取消")
                return 1'''

new = '''    root = Path(args.root).expanduser().resolve() if args.root else ROOT

    # ★ --launch-only：只起服务 + 开浏览器（给「双击还原.command」用）
    if args.launch_only:
        return launch(root)

    # ★★ 加固：不像工作台根目录就**拒绝动手**。
    #   实测踩过的坑：脚本被解压到 /tmp/xxx 时 SCRIPT_PATH.parents[2] = "/"，
    #   还原会往 "/data/hub.db" 写 —— 运气好是 Permission denied，
    #   运气不好就是**静默覆盖别的目录里的同名文件**。
    if not _looks_like_hub_root(root):
        fail(f"不像工作台根目录：{root}")
        info("")
        info("工作台根目录里应该有 hub/ 或 data/ 或 registry.yaml 之一。")
        info("请用 --root 指定正确路径，例如：")
        info("   python3 restore_backup.py <包>.zip --root ~/AI-Hub")
        if args.force:
            warn("--force 已指定 —— 继续（风险自负）")
        else:
            info("")
            info("（确实要强行继续就加 --force）")
            return 1'''

assert old in s, "root 判定段没找到"
s = s.replace(old, new, 1)

# 加 _looks_like_hub_root helper
old = '''# ================================================================ 选包
'''
new = '''# ================================================================ 选包

def _looks_like_hub_root(root: Path) -> bool:
    """★ 这个目录像不像工作台根目录。

    判据（有任一即可）：
      · 有 hub/ 目录（工作台的 Python 包）
      · 有 data/ 目录（数据与数据库）
      · 有 registry.yaml（注册表）
    """
    try:
        if (root / "hub").is_dir():
            return True
        if (root / "data").is_dir():
            return True
        if (root / "registry.yaml").is_file():
            return True
    except OSError:
        return False
    return False

'''
assert old in s, "选包锚点没找到"
s = s.replace(old, new, 1)

# 加 --force 参数
old = '''    ap.add_argument("--no-browser", action="store_true",
                    help="还原完不自动打开浏览器")'''
new = '''    ap.add_argument("--no-browser", action="store_true",
                    help="还原完不自动打开浏览器")
    ap.add_argument("--force", action="store_true",
                    help="目标目录不像工作台根目录时也强行继续（危险）")'''
assert old in s, "--no-browser 参数没找到"
s = s.replace(old, new, 1)

P.write_text(s, encoding="utf-8")
print(f"OK  {orig} -> {len(s)}")
