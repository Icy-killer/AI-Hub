"""★ 电脑清洁：★ 给回收站加 **Finder 兜底**（★ 2026-12-07）。

★★ 为什么要这个（★ 实测踩出来的）
----------------------------------
★ macOS 的 TCC 会**直接拦住进程对 `~/.Trash` 的访问**：
    ★ Python：``PermissionError: [Errno 1] Operation not permitted``
    ★ shell ``ls``：★ 同样被拒
★ ⇒ ★ **「完全磁盘访问」是唯一的直解**（★ 且必须用户手动授予）。

★ ★ **但还有一条兜底路**：★ **Finder 自己有权限读回收站**（★ 它是系统 App），
  ★ 通过 AppleScript 问它就能拿到「有哪些条目 / 多大」。
  ★ ⇒ ★ 即使用户**没给** FDA，★ ★ **回收站也至少能显示内容清单**。

★ ★ 与直读的分工（★ 不含糊）：
  - ★ 直读（``os.scandir``）：★ ★ 能拿到**精确体积**（★ 首选）
  - ★ Finder（AppleScript）：★ ★ 只有**名称 + 粗略大小**（★ 兜底）
  - ★ 两者都失败 → ★ **如实说「读不到」**，★ ★ **绝不显示成「回收站是空的」**

★ ★ 注意：★ AppleScript 调用 Finder 需要「自动化」权限，
★ 首次会弹系统框；★ 若用户拒绝，★ ★ 本函数安静降级（★ 不抛错、★ 不假装成功）。
"""
from __future__ import annotations

import os
import subprocess
from typing import Any

#: ★ AppleScript 里的换行/制表符
#: ★ ★ 用 chr(10)/chr(9) 拼，★ ★ **避免 Python→AppleScript 的反斜杠转义地狱**
#: ★ ★ （★ 实测踩过：★ Python 里的转义写法会让 AppleScript 报语法错 -2741）
_NL = chr(10)
_TAB = chr(9)

_FINDER_TRASH_SCRIPT = "\n".join([
    "with timeout of 20 seconds",
    '  tell application "Finder"',
    "    set theItems to every item of trash",
    "    set n to count of theItems",
    '    set out to ""',
    "    set lim to 60",
    "    if n < lim then set lim to n",
    "    repeat with i from 1 to lim",
    "      set out to out & (name of item i of theItems) & \"" + _TAB + "\" & "
    "(size of item i of theItems) & \"" + _NL + "\"",
    "    end repeat",
    '    return (n as string) & "' + _NL + '" & out',
    "  end tell",
    "end timeout",
]) + "\n"


def trash_via_finder(timeout: int = 30) -> dict[str, Any]:
    """★ 通过 Finder 读回收站（★ 兜底路径）。

    ★ 返回 ``{"ok": bool, "items": [{"name", "size"}], "total_count": int,
    "total_size": int, "error": str}``。
    ★ ★ **失败时 ok=False + error 如实说明**，★ ★ **绝不返回「空列表冒充成功」**。
    """
    out: dict[str, Any] = {"ok": False, "items": [], "total_count": 0,
                           "total_size": 0, "error": ""}
    if os.name != "posix":
        out["error"] = "非 macOS"
        return out
    try:
        proc = subprocess.run(
            ["osascript", "-e", _FINDER_TRASH_SCRIPT],
            capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        out["error"] = "Finder 读取超时（★ 可能在等授权弹窗，或 Finder 正忙）"
        return out
    except Exception as e:      # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"
        return out

    if proc.returncode != 0:
        err = (proc.stderr or "").strip().splitlines()
        msg = err[-1] if err else f"osascript 退出码 {proc.returncode}"
        if "-1712" in msg or "超时" in msg:
            out["error"] = "Finder 自动化超时（★ 首次可能需授权「自动化」）"
        elif "-1743" in msg:
            out["error"] = "Finder 自动化被拒绝（★ 系统设置 → 隐私与安全性 → 自动化）"
        else:
            out["error"] = msg[:160]
        return out

    text = proc.stdout or ""
    lines = text.splitlines()
    if not lines:
        out["error"] = "Finder 返回空"
        return out
    try:
        total = int(lines[0].strip())
    except ValueError:
        out["error"] = f"无法解析 Finder 输出：{lines[0][:60]}"
        return out

    items: list[dict[str, Any]] = []
    total_size = 0
    for ln in lines[1:]:
        if not ln.strip():
            continue
        parts = ln.split(_TAB)
        name = parts[0]
        size = 0
        if len(parts) > 1:
            try:
                size = int(parts[1])
            except ValueError:
                size = 0
        items.append({"name": name, "size": size})
        total_size += size
    out.update({"ok": True, "items": items, "total_count": total,
                "total_size": total_size, "error": ""})
    return out
