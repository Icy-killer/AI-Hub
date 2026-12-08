#!/usr/bin/env python3
"""把 .command 脚本改成可移植的（自动找工作台根目录 + 自动找 python）。"""
import pathlib
import re

P = pathlib.Path("/Users/jiahu/AI-Hub/hub/backup.py")
s = P.read_text(encoding="utf-8")
orig = len(s)

m = re.search(r'def _restore_command_script\(\) -> str:\n.*?\n    return """#!/bin/bash\n.*?\n"""\n', s, re.S)
assert m, "command script 没定位到"

new = '''def _restore_command_script() -> str:
    """macOS 双击即还原的 .command 内容。

    ★ 关键点：
      1. cd 到脚本所在目录（包解压出来的那一层）
      2. 自动找 python（venv → 系统 python3）和工作台根目录
      3. 跑 restore_backup.py（自包含），传自己的路径
      4. 还原完**自动启动 hub 服务**（没起就起）
      5. **自动打开浏览器**进工作台
      6. 窗口别立刻关 —— 让用户看见结果
    """
    return """#!/bin/bash
# 贾虎 AI 工作台 · 双击还原（macOS）
#
# 双击本文件即可。还原完会自动打开浏览器进入工作台。
# 想只看不还原：把这个文件拖到终端，或运行：
#   ./"双击还原.command" --dry-run

set -u
cd "$(dirname "$0")" || exit 1

# ── 找 python ─────────────────────────────────────────────
# 顺序：工作台 venv → 系统 python3
PY=""
for cand in "$HOME/AI-Hub/.venv/bin/python" \\
             "/usr/local/bin/python3" \\
             "/opt/homebrew/bin/python3" \\
             "$(command -v python3 2>/dev/null)"; do
  if [ -n "$cand" ] && [ -x "$cand" ]; then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  echo "找不到 python3，请先安装 Python 3。"
  read -r -p "按回车键关闭…" _ || true
  exit 1
fi

echo "=================================================="
echo " 贾虎 AI 工作台 · 一键还原"
echo "=================================================="
echo ""

# ── 找工作台根目录（有 hub/ 或 data/ 的那个）──────────────
ROOT_DIR=""
for cand in "$HOME/AI-Hub" "/Users/jiahu/AI-Hub" "$(pwd)/../.."; do
  if [ -d "$cand/hub" ] || [ -d "$cand/data" ]; then
    ROOT_DIR="$(cd "$cand" && pwd)"
    break
  fi
done
if [ -z "$ROOT_DIR" ]; then
  d="$(pwd)"
  for _ in 1 2 3 4 5; do
    if [ -d "$d/hub" ] || [ -d "$d/data" ]; then ROOT_DIR="$d"; break; fi
    d="$(dirname "$d")"
  done
fi

# ── 找包名（本目录下的 .zip）──────────────────────────────
PKG=""
for f in *.zip; do
  [ -e "$f" ] || continue
  PKG="$f"
  break
done
if [ -z "$PKG" ]; then
  echo "没找到 .zip 备份包。"
  echo "请把这个 .command 放到备份包解压出来的目录里（和 .zip 放一起）。"
  read -r -p "按回车键关闭…" _ || true
  exit 1
fi

echo "备份包  : $PKG"
echo "工作台  : ${ROOT_DIR:-（未找到，将用脚本推断）}"
echo ""

# ── 还原 ─────────────────────────────────────────────────
if [ -n "$ROOT_DIR" ]; then
  "$PY" restore_backup.py "$PKG" --root "$ROOT_DIR" "$@"
else
  "$PY" restore_backup.py "$PKG" "$@"
fi
RC=$?

echo ""
if [ "$RC" -eq 0 ]; then
  echo "还原完成 —— 正在打开工作台…"
  # ★ 自动启动 hub（没起就起），再打开浏览器
  if [ -n "$ROOT_DIR" ]; then
    "$PY" restore_backup.py --root "$ROOT_DIR" --launch-only >/dev/null 2>&1
  else
    "$PY" restore_backup.py --launch-only >/dev/null 2>&1
  fi
else
  echo "还原没成功（退出码 $RC）。上面的信息里有原因。"
  read -r -p "按回车键关闭…" _ || true
fi
"""
'''

s = s[:m.start()] + new + s[m.end():]
P.write_text(s, encoding="utf-8")
print(f"OK  {orig} -> {len(s)}")
