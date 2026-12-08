#!/usr/bin/env python3
"""让 restore_backup.py 的 safe_extract **恢复 zip 里记录的执行位**。

★ 为什么：Python 的 zipfile.extractall 不保留 unix 权限，
  macOS 访达的解压工具会保留 —— 但用户可能用各种工具解压。
  → 「双击还原.command」失去执行位 = 双击没反应 = 用户以为坏了。
  → 解压时按 external_attr 高 16 位恢复 chmod。
"""
import pathlib

P = pathlib.Path("/Users/jiahu/AI-Hub/hub/scripts/restore_backup.py")
s = P.read_text(encoding="utf-8")
orig = len(s)

old = '''            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_f, open(target, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f, length=1024 * 1024)
            written += 1
    return written'''
new = '''            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_f, open(target, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f, length=1024 * 1024)
            # ★ 恢复 zip 里记录的 unix 权限（尤其执行位）
            #   Python 的 extractall 不保留权限 —— 「双击还原.command」
            #   丢了执行位，双击就没反应。
            unix_mode = (info.external_attr >> 16) & 0o7777
            if unix_mode and unix_mode != 0o600:
                try:
                    os.chmod(target, unix_mode)
                except OSError:
                    pass
            written += 1
    return written'''
assert old in s, "safe_extract 尾部没找到"
s = s.replace(old, new, 1)

P.write_text(s, encoding="utf-8")
print(f"OK  {orig} -> {len(s)}")
