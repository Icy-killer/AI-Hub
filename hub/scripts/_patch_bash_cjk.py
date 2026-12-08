#!/usr/bin/env python3
"""修 .command / .bat 里的 bash 变量解析 bug。

★ 坑（brief 里也写了）：「bash 变量名后紧跟中文会被吞」。
  bash 的变量名解析是按**字节**走的 —— `$RC（` 里的 `（` 是 3 字节 UTF-8，
  bash 把非 ASCII 字节当成变量名的一部分 → 报 `RC?: unbound variable`。

★ 修法：变量后面紧跟中文时，用 `${RC}` 花括号包起来。
"""
import pathlib
import re

P = pathlib.Path("/Users/jiahu/AI-Hub/hub/backup.py")
s = P.read_text(encoding="utf-8")
orig = len(s)

# 找到 _restore_command_script / _restore_bat_script 的函数体
for fn in ("_restore_command_script", "_restore_bat_script"):
    m = re.search(rf'def {fn}\(\) -> str:\n(.*?)(?=\ndef |\nclass |\n# =)', s, re.S)
    assert m, f"{fn} 没找到"
    body = m.group(0)
    # $VAR 后面紧跟非 ASCII 字符 → ${VAR}
    new_body = re.sub(r'\$([A-Za-z_][A-Za-z0-9_]*)(?=[^\x00-\x7F])', r'${\1}', body)
    if new_body != body:
        for a, b in re.findall(r'\$([A-Za-z_][A-Za-z0-9_]*)(?=[^\x00-\x7F])', body):
            print(f"  {fn}: ${a} → ${{{a}}}")
    s = s.replace(body, new_body, 1)

P.write_text(s, encoding="utf-8")
print(f"OK  {orig} -> {len(s)}")
