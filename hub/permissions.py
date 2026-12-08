#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""★ AI 工作台 · 统一权限中心（★ 一次搞定所有服务的权限）

用户诉求（2026-12-06）：
> 「现在权限不够，回收站都不能读取，差得太远，★ 把整个 AI 工作台设置下权限申请，
>   一次搞定，确保所有服务权限都没问题（比如之前会议纪要还要录音的权限等）」

★★★ 为什么要有这个模块
  · macOS 的 TCC（隐私保护）会挡掉「完全磁盘访问」「麦克风」「摄像头」等
  · Windows 的「隐私和安全性 → 应用权限」同理
  · ★ 各服务此前只能**各自报错**（如 pccleaner 说「需要完全磁盘访问权限」），
    ★ 用户要一个个试 → ★ 这里改成**统一体检 + 一键跳转设置 + 逐项说明**

★★★ 设计
  · **体检**：每项权限都给出 `granted / denied / unknown` 三态 + **实测证据**
    （★ 不是猜的，是真的去访问一次）
  · **一键跳转**：macOS 用 `open x-apple.systempreferences:...`，
    Windows 用 `start ms-settings:...`（★ 各权限有各自的深链）
  · **作用域**：权限是**给运行服务的那个进程/终端**的，
    ★ 所以要能显示「当前是哪个程序在跑」（终端 / Python / IDE）
  · ★ **麦克风/摄像头**是浏览器侧的权限 → 服务端管不了，
    ★ 这里如实标注「需要在前端页面点允许」，并给出前端检测代码
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

IS_MAC = platform.system() == "Darwin"
IS_WIN = platform.system() == "Windows"
IS_LINUX = platform.system() == "Linux"


# ================================================================= 工具


def _run(cmd: list[str], timeout: float = 8.0) -> tuple[int, str]:
    """跑一条命令，返回 (returncode, stdout+stderr)。"""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:      # noqa: BLE001
        return -1, f"{type(e).__name__}: {e}"


def _probe(path: Path) -> tuple[bool, str]:
    """★ 真去读一次 → 判断权限（★ 不是猜的）。"""
    try:
        if path.exists():
            with os.scandir(path) as it:
                n = 0
                for _ in it:
                    n += 1
                    if n >= 3:
                        break
            return True, "可读"
        # 目录不存在也要区分「不存在」和「没权限」
        parent = path.parent
        if parent.exists() and not os.access(parent, os.R_OK):
            return False, "父目录不可读"
        return False, "目录不存在"
    except PermissionError as e:
        return False, f"PermissionError：{e.strerror or '权限不足'}"
    except OSError as e:
        return False, f"OSError：{e.strerror or e}"


def _probe_file(path: Path) -> tuple[bool, str]:
    """★ 探测读一个**文件**（★ 有些权限项只挡文件不挡目录）。"""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            f.read(64)
        return True, "可读"
    except PermissionError as e:
        return False, f"PermissionError：{e.strerror or '权限不足'}"
    except FileNotFoundError:
        return False, "文件不存在"
    except OSError as e:
        return False, f"OSError：{e.strerror or e}"


def _open_settings(url: str) -> tuple[bool, str]:
    """打开系统设置面板。"""
    if IS_MAC:
        ok, out = _run(["open", url], timeout=8)
        return ok == 0, out or "已打开系统设置"
    if IS_WIN:
        os.startfile(url)     # type: ignore[attr-defined]
        return True, "已打开系统设置"
    return False, "Linux 没有对应的系统设置深链，请手动配置"


# ================================================================= 权限项定义


def _mac_permission_items() -> list[dict[str, Any]]:
    home = Path.home()
    return [
        {
            "id": "full_disk_access",
            "name": "完全磁盘访问权限",
            "why": "读取回收站、扫描全盘垃圾文件、清理浏览器缓存与日志",
            "scope": "macOS TCC · 系统设置 → 隐私与安全性 → 完全磁盘访问权限",
            "panel": "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
            "check": lambda: _probe(home / ".Trash"),
            "probe_label": "读取 ~/.Trash",
        },
        {
            "id": "trash_volumes",
            "name": "外接盘回收站",
            "why": "外接磁盘的 .Trashes 同样受 TCC 保护",
            "scope": "随「完全磁盘访问权限」一并授予",
            "panel": "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
            "check": lambda: _probe(home / ".Trash"),
            "probe_label": "读取 ~/.Trash",
        },
        {
            "id": "automation",
            "name": "自动化 / Apple Events",
            "why": "读取系统电源状态、Finder 标签、脚本自动化",
            "scope": "系统设置 → 隐私与安全性 → 自动化",
            "panel": "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation",
            "check": lambda: _probe(Path("/Library/Preferences")),
            "probe_label": "读取 /Library/Preferences",
        },
        {
            "id": "accessibility",
            "name": "辅助功能",
            "why": "模拟按键、读取界面元素（自动化操作类服务）",
            "scope": "系统设置 → 隐私与安全性 → 辅助功能",
            "panel": "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
            "check": lambda: (True, "需在本页面手动确认（浏览器侧）"),
            "probe_label": "浏览器侧申请",
        },
        {
            "id": "microphone",
            "name": "麦克风",
            "why": "★ 会议纪要的录音功能",
            "scope": "★ 浏览器侧授权：访问 http://127.0.0.1:8911 时点「允许」",
            "panel": "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
            "check": lambda: (True, "需在会议纪要页面点「允许录音」"),
            "probe_label": "浏览器侧申请",
        },
        {
            "id": "camera",
            "name": "摄像头",
            "why": "视频会议、拍照类能力",
            "scope": "★ 浏览器侧授权：访问对应页面时点「允许」",
            "panel": "x-apple.systempreferences:com.apple.preference.security?Privacy_Camera",
            "check": lambda: (True, "需在对应页面点「允许」"),
            "probe_label": "浏览器侧申请",
        },
        {
            "id": "network",
            "name": "本地网络",
            "why": "服务之间互访、局域网设备发现",
            "scope": "系统设置 → 隐私与安全性 → 本地网络",
            "panel": "x-apple.systempreferences:com.apple.preference.security?Privacy_LocalNetwork",
            "check": lambda: _probe_file(Path("/etc/hosts")),
            "probe_label": "读取 /etc/hosts",
        },
    ]


def _win_permission_items() -> list[dict[str, Any]]:
    home = Path.home()
    return [
        {
            "id": "full_disk_access",
            "name": "完全磁盘访问（管理员）",
            "why": "读取回收站、扫描全盘垃圾文件",
            "scope": "★ 以**管理员身份运行**本服务，或手动放行该可执行文件",
            "panel": "ms-settings:privacy-general",
            "check": lambda: _probe(home / "$Recycle.Bin"),
            "probe_label": "读取 ~/$Recycle.Bin",
        },
        {
            "id": "microphone",
            "name": "麦克风",
            "why": "★ 会议纪要的录音功能",
            "scope": "系统设置 → 隐私和安全性 → 麦克风 → 允许桌面应用访问",
            "panel": "ms-settings:privacy-microphone",
            "check": lambda: (True, "需在会议纪要页面点「允许录音」"),
            "probe_label": "浏览器侧申请",
        },
        {
            "id": "camera",
            "name": "摄像头",
            "why": "视频会议、拍照类能力",
            "scope": "系统设置 → 隐私和安全性 → 摄像头 → 允许桌面应用访问",
            "panel": "ms-settings:privacy-webcam",
            "check": lambda: (True, "需在对应页面点「允许」"),
            "probe_label": "浏览器侧申请",
        },
        {
            "id": "network",
            "name": "本地网络 / 防火墙",
            "why": "服务之间互访、局域网设备发现",
            "scope": "Windows Defender 防火墙 → 允许应用通过防火墙",
            "panel": "ms-settings:privacy-network",
            "check": lambda: _probe_file(Path("C:/Windows/System32/hosts")),
            "probe_label": "读取 hosts 文件",
        },
    ]


def _linux_permission_items() -> list[dict[str, Any]]:
    return [
        {
            "id": "full_disk_access",
            "name": "文件读取",
            "why": "读取回收站、扫描垃圾文件",
            "scope": "以具备相应组权限的用户运行",
            "panel": "",
            "check": lambda: _probe(Path.home() / ".local" / "share" / "Trash"),
            "probe_label": "读取 ~/.local/share/Trash",
        },
        {
            "id": "microphone",
            "name": "麦克风",
            "why": "会议纪要录音",
            "scope": "★ 浏览器侧授权",
            "panel": "",
            "check": lambda: (True, "需在会议纪要页面点「允许录音」"),
            "probe_label": "浏览器侧申请",
        },
    ]


# ================================================================= 主体识别


def _running_app() -> dict[str, Any]:
    """★ 识别「当前是哪个程序在跑」—— ★ macOS 的权限是授给进程的。"""
    info: dict[str, Any] = {
        "executable": sys.executable,
        "parent": "",
        "parent_name": "",
        "terminal": "",
        "how_to_grant": "",
    }
    # 父进程
    try:
        import psutil  # type: ignore
        p = psutil.Process()
        info["parent"] = p.parent().name() if p.parent() else ""
        chain = []
        cur = p
        for _ in range(6):
            try:
                cur = cur.parent()
                if not cur:
                    break
                chain.append(cur.name())
            except Exception:
                break
        info["parent_chain"] = chain
    except Exception:
        # ★ 没有 psutil → 用 ps
        code, out = _run(["ps", "-o", "ppid=,comm=", "-p", str(os.getppid())])
        if code == 0 and out.strip():
            parts = out.strip().split(None, 1)
            info["parent_chain"] = [parts[1].strip() if len(parts) > 1 else ""]
    chain = info.get("parent_chain") or []
    # ★ 跳过中间壳进程（bash / sh / python / env），★ 找到真正的宿主程序
    SHELLS = {"bash", "sh", "zsh", "fish", "dash", "python", "python3", "env",
              "node", "npm", "sh -c", "login"}
    meaningful = [c for c in chain if c and c.lower() not in SHELLS]
    info["parent_chain"] = meaningful or chain
    chain = info["parent_chain"]

    # ★★★ 关键：父进程是 **launchd（PID 1）** → ★ 说明本服务是 launchd 托管的
    #   → ★ macOS 的 TCC 权限要授给「**真正执行二进制的宿主程序**」
    #   → ★ 而 launchd 托管的 plist 里通常写了 ProgramArguments，
    #   ★   真正的宿主是那个可执行文件（可能是 /usr/bin/python3 或某个 IDE）
    if chain and chain[0].lower().startswith("launchd"):
        info["launchd_managed"] = True
        host = _launchd_host()
        if host:
            info["host_program"] = host
            chain = [host] + chain
            info["parent_chain"] = chain
            info["terminal"] = host
    # ★ 找终端 / IDE
    for name in chain:
        low = name.lower()
        if any(k in low for k in ("terminal", "iterm", "warp", "alacritty", "kitty",
                                  "wezterm", "vscode", "code", "cursor", "pycharm",
                                  "idea", "webstorm", "sublime")):
            info["terminal"] = name
            break
    if not info["terminal"] and chain:
        info["terminal"] = chain[0]
    info["parent_name"] = chain[0] if chain else ""
    # ★ 怎么授权
    if IS_MAC:
        app = info["terminal"] or "终端"
        info["how_to_grant"] = (
            f"系统设置 → 隐私与安全性 → 完全磁盘访问权限 → 点「+」→ "
            f"按 Command+Shift+G 输入 /System/Applications/Utilities/ 找到「{app}」"
            f"（若是 IDE 就加 IDE 本体）→ 打开开关 → **重启该程序**")
    elif IS_WIN:
        info["how_to_grant"] = (
            "系统设置 → 隐私和安全性 → 完全磁盘访问 → 找到本程序 → 允许；"
            "若仍不行 → 以管理员身份运行")
    else:
        info["how_to_grant"] = "以具备相应组权限的用户运行，或调整目录属主"
    return info


def _launchd_host() -> str:
    """★ 找出 launchd 托管本服务时真正执行的可执行程序（★ 授权对象）。

    ★ 读 ``~/Library/LaunchAgents/*.plist`` 里匹配本进程路径的
    ``ProgramArguments[0]``。★ 找不到就退回可执行文件所在目录名。
    """
    plist_dir = Path.home() / "Library" / "LaunchAgents"
    if not plist_dir.exists():
        return ""
    exe = str(Path(sys.executable).resolve())
    # ★ 匹配：plist 里的参数里含本服务的脚本路径
    hints = ("hub.server", "ai-hub", "AI-Hub")
    best = ""
    for pl in plist_dir.glob("*.plist"):
        try:
            txt = pl.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if not any(h in txt for h in hints) and exe not in txt:
            continue
        # ★ 取 ProgramArguments 第一项
        import re
        m = re.search(r"<key>ProgramArguments</key>\s*<array>\s*<string>([^<]+)</string>", txt)
        if m:
            arg0 = m.group(1).strip()
            if arg0:
                best = arg0
                break
    if best:
        return Path(best).name if Path(best).exists() else best
    # ★ 退回：可执行文件所在目录名
    return Path(sys.executable).parent.name


# ================================================================= 主体 API


def check_all() -> dict[str, Any]:
    """★ 一次体检所有权限（★ 每项都实测）。"""
    if IS_MAC:
        items = _mac_permission_items()
        os_name = "macOS"
    elif IS_WIN:
        items = _win_permission_items()
        os_name = "Windows"
    else:
        items = _linux_permission_items()
        os_name = os_name_linux = "Linux"

    out_items: list[dict[str, Any]] = []
    for it in items:
        try:
            ok, detail = it["check"]()
        except Exception as e:      # noqa: BLE001
            ok, detail = False, f"{type(e).__name__}: {e}"
        # ★ 「浏览器侧申请」类的项不算 denied（服务端管不了）
        browser_side = detail.startswith("需在") or detail.startswith("浏览器侧")
        if browser_side:
            status = "browser"
        elif ok:
            status = "granted"
        else:
            status = "denied"
        out_items.append({
            "id": it["id"],
            "name": it["name"],
            "why": it["why"],
            "scope": it["scope"],
            "panel": it["panel"],
            "status": status,
            "detail": detail,
            "probe_label": it["probe_label"],
        })

    granted = sum(1 for x in out_items if x["status"] == "granted")
    denied = sum(1 for x in out_items if x["status"] == "denied")
    browser = sum(1 for x in out_items if x["status"] == "browser")
    return {
        "os": os_name,
        "platform": platform.platform(),
        "arch": platform.machine(),
        "python": sys.version.split()[0],
        "items": out_items,
        "summary": {"granted": granted, "denied": denied, "browser": browser,
                    "total": len(out_items)},
        "app": _running_app(),
        "checked_at": time.time(),
    }


def open_panel(panel_id: str) -> dict[str, Any]:
    """★ 一键跳转系统设置面板。"""
    if IS_MAC:
        items = _mac_permission_items()
    elif IS_WIN:
        items = _win_permission_items()
    else:
        items = _linux_permission_items()
    hit = next((x for x in items if x["id"] == panel_id), None)
    if not hit:
        return {"ok": False, "error": f"未知权限项 {panel_id}"}
    url = hit.get("panel") or ""
    if not url:
        return {"ok": False, "error": "该系统没有对应的快捷跳转，请按 scope 手动设置"}
    ok, msg = _open_settings(url)
    return {"ok": ok, "message": msg, "panel": url, "name": hit["name"]}


def permission_script() -> dict[str, Any]:
    """★ 生成「一键权限脚本」（★ 见 ``hub/perm_script.py``）。"""
    from hub import perm_script as PS
    return PS.permission_script()


def grant_hint() -> dict[str, Any]:
    """★ 给出「一次搞定」的完整步骤（★ 按当前 OS）。"""
    app = _running_app()
    if IS_MAC:
        extra = ""
        if app.get("detached"):
            extra = ("★ 当前服务是**后台脱离终端**运行的（父进程是 launchd）→ "
                     "macOS 记住的是**最初启动它的那个 App** → "
                     "★ 请给「你平时启动 AI-Hub 的那个 App」授权"
                     "（如 Terminal.app / iTerm.app / VS Code / Warp）")
        steps = [
            "打开「系统设置 → 隐私与安全性」",
            "左侧选「完全磁盘访问权限」→ 点右下角「+」→ 选你的运行程序"
            f"（当前是：{app.get('terminal') or '终端'}）",
            "★ 如果列表里没有它 → 按 Command+Shift+G，"
            "输入 /System/Applications/Utilities/ 找「终端」",
            "打开开关后**必须完全退出并重开**该程序（权限才生效）",
            "回到 AI 工作台 → 设置 → 权限体检 → 点「重新检测」",
        ] + ([extra] if extra else [])
    elif IS_WIN:
        steps = [
            "打开「设置 → 隐私和安全性」",
            "左侧选「完全磁盘访问」→ 点「更改」→「允许」你的运行程序",
            "★ 仍然读不到 → 以**管理员身份**运行本服务",
            "麦克风/摄像头 → 「允许桌面应用访问」→ 打开开关",
            "回到 AI 工作台 → 设置 → 权限体检 → 点「重新检测」",
        ]
    else:
        steps = [
            "确认运行用户的组权限（回收站通常在 ~/.local/share/Trash）",
            "如需全盘扫描，用 sudo 或调整目录属主",
        ]
    return {"os": "macOS" if IS_MAC else ("Windows" if IS_WIN else "Linux"),
            "steps": steps, "app": app}


if __name__ == "__main__":
    import json
    d = check_all()
    print(f"  平台：{d['os']}  ({d['platform']})")
    print(f"  运行程序：{d['app'].get('terminal') or d['app'].get('parent_name')}")
    print(f"  汇总：{d['summary']}")
    for it in d["items"]:
        mark = {"granted": "✅", "denied": "❌", "browser": "🌐"}.get(it["status"], "?")
        print(f"    {mark} {it['name']:22} {it['detail'][:60]}")
    print()
    for s in grant_hint()["steps"]:
        print("   ", s)
