"""★ 跨平台信息（★ 2026-12-07 新增）。

★ 用户原话：「我们现在是 mac 系统上跑出来的软件，★ 但是要灵活支持 Windows 系统，
  所有所有的信息（比如资料位置 -★ 在访达中显示），★ 要跟着系统灵活切换的
  （★ Windows 就是在我的电脑中显示）」

★ 所以**不能把「访达/Finder」写死在前端**，★ 要由后端下发平台信息，
  前端按平台渲染对应文案与对应动作。

★ 覆盖平台：★ macOS / Windows / Linux。
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from typing import Any

IS_MAC = platform.system() == "Darwin"
IS_WIN = platform.system() == "Windows"
IS_LINUX = platform.system() == "Linux"


def os_key() -> str:
    """★ 归一化的平台标识：★ mac / win / linux。"""
    if IS_MAC:
        return "mac"
    if IS_WIN:
        return "win"
    return "linux"


def os_label() -> str:
    """★ 平台显示名。"""
    return {"mac": "macOS", "win": "Windows", "linux": "Linux"}[os_key()]


#: ★★ 「打开文件夹 / 在文件管理器中显示」的文案与动作
REVEAL: dict[str, dict[str, Any]] = {
    "mac": {
        "verb": "在访达中显示",
        "short": "访达",
        "app": "访达",
        "action": "reveal",
    },
    "win": {
        "verb": "在我的电脑中显示",
        "short": "文件资源管理器",
        "app": "文件资源管理器",
        "action": "explorer",
    },
    "linux": {
        "verb": "在文件管理器中显示",
        "short": "文件管理器",
        "app": "文件管理器",
        "action": "xdg-open",
    },
}


def reveal_verb() -> str:
    """★ 「在 XX 中显示」的完整文案（★ 随系统变）。"""
    return REVEAL[os_key()]["verb"]


def reveal_action(path: str) -> dict[str, Any]:
    """★ 在系统文件管理器里显示某个路径。

    ★ 返回 ``{"ok": bool, "message": str, "command": [...]}``。
    ★ ★ macOS：★ ``open -R``（在访达中**选中**）或 ``open``（直接打开）
    ★ ★ Windows：★ ``explorer /select,"path"``（在**我的电脑**中选中）
    ★ ★ Linux：★ ``xdg-open``（无法选中，★ 只能打开所在目录）
    """
    if not path:
        return {"ok": False, "message": "路径为空"}
    target = os.path.abspath(os.path.expanduser(path))
    cfg = REVEAL[os_key()]
    cmd: list[str] = []
    if IS_MAC:
        cmd = ["open", "-R", target] if os.path.exists(target) else ["open", target]
    elif IS_WIN:
        if os.path.exists(target):
            cmd = ["explorer", f"/select,{target}"]
        else:
            cmd = ["explorer", os.path.dirname(target) or target]
    else:
        cmd = ["xdg-open", target if os.path.isdir(target)
               else (os.path.dirname(target) or target)]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "message": f"已在{cfg['app']}中显示", "command": cmd}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"{type(exc).__name__}: {exc}", "command": cmd}


def open_path(path: str) -> dict[str, Any]:
    """★ 直接打开路径（★ 文件/文件夹/URL）。"""
    if not path:
        return {"ok": False, "message": "路径为空"}
    if IS_MAC:
        cmd = ["open", path]
    elif IS_WIN:
        cmd = ["cmd", "/c", "start", "", path]
    else:
        cmd = ["xdg-open", path]
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "message": "已打开", "command": cmd}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"{type(exc).__name__}: {exc}", "command": cmd}


def home_dir() -> str:
    return os.path.expanduser("~")


def info() -> dict[str, Any]:
    """★ ★ 下发给前端的平台信息（★ 前端据此渲染文案与动作）。"""
    k = os_key()
    cfg = REVEAL[k]
    return {
        "os": k,
        "os_label": os_label(),
        "system": platform.system(),
        "release": platform.release(),
        "version": platform.version(),
        "arch": platform.machine(),
        "python": sys.version.split()[0],
        "home": home_dir(),
        "user": os.path.basename(home_dir()),
        "sep": os.sep,
        "explorer": os.path.normpath(os.sep),
        # ★ 文案
        "reveal_verb": cfg["verb"],
        "reveal_short": cfg["short"],
        "file_manager": cfg["app"],
        "reveal_action": cfg["action"],
        # ★ 常用程序是否存在（★ Windows 上没有 open/soffice 之类）
        "tools": {
            "soffice": bool(shutil.which("soffice") or shutil.which("libreoffice")
                            or os.path.exists("/Applications/LibreOffice.app/Contents/MacOS/soffice")),
            "ffmpeg": bool(shutil.which("ffmpeg")),
            "chrome": bool(shutil.which("google-chrome") or shutil.which("chromium")
                           or shutil.which("chrome")
                           or os.path.exists("/Applications/Google Chrome.app")),
            "explorer": bool(shutil.which("explorer")) if IS_WIN else None,
        },
    }


if __name__ == "__main__":
    import json
    print(json.dumps(info(), ensure_ascii=False, indent=2))
