"""★ 「快速权限申请」（★ 2026-12-07 新增）。

★ 用户原话：「最好是**点击申请**，★ 然后**电脑出现弹窗**，★ 或者直接给一键权限脚本，
  ★ 我确认，★ 然后让所有服务都有权限（★ 目前类似垃圾清理等都还是没权限的，
  ★ 我是愿意给出最高权限的）」

★ ★★★ 必须如实告知的事实（★ 这决定了「弹窗」能做到什么）：
  · **macOS 可以弹系统提权对话框** —— 通过 ``osascript ... with administrator privileges``，
    ★ 系统会弹出「XXX 想要更改…请输入管理员密码」的窗口，★ 用户点「好」并输密码后脚本才执行。
    ★ ★ 这是**真正的系统弹窗**，★ 不是网页弹窗。
  · ★ **但提权 ≠ 授予 TCC 权限**。★ macOS 的「完全磁盘访问 / 辅助功能 / 自动化」
    仍必须用户在「系统设置」里手动勾选（★ SIP 保护）。
    ★ → 本模块的定位是：**用系统弹窗完成「可自动化的那部分」（检查 + 跳转 + 打开权限面板）**，
      ★ 并把**不能自动化的部分**以精确步骤告诉用户。
  · **Windows** 用 ``powershell Start-Process -Verb RunAs`` 弹 UAC 提权框。

★ 所以流程是：
  1. 用户点「申请权限」→ ★ **系统弹出提权对话框**（★ 用户输密码）
  2. 提权脚本：★ 检测缺哪些权限 → ★ **打开对应的系统设置面板** → ★ 输出结论
  3. 页面显示「已弹窗并已打开设置面板，★ 剩下 N 项需要你手动勾选」+ 精确步骤
"""
from __future__ import annotations

import platform
import shutil
import subprocess
from typing import Any

IS_MAC = platform.system() == "Darwin"
IS_WIN = platform.system() == "Windows"

#: ★ macOS 各权限项对应的设置面板
_MAC_PANELS: dict[str, tuple[str, str]] = {
    "full_disk_access": ("完全磁盘访问权限",
                         "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"),
    "automation": ("自动化 / Apple Events",
                   "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation"),
    "accessibility": ("辅助功能",
                      "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"),
    "microphone": ("麦克风",
                   "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"),
    "camera": ("摄像头",
               "x-apple.systempreferences:com.apple.preference.security?Privacy_Camera"),
    "network": ("本地网络",
                "x-apple.systempreferences:com.apple.preference.security?Privacy_LocalNetwork"),
}

#: ★ 提权脚本要执行的动作（★ 在 root 下跑，★ 只做「检测 + 打开面板」）
_MAC_PROBE_SCRIPT = r"""
#!/bin/sh
echo "=== AI-Hub 权限检测（提权执行）==="
if [ -r "$HOME/.Trash" ]; then
  echo "TRASH_READABLE=yes"
  echo "TRASH_COUNT=$(ls -1A "$HOME/.Trash" 2>/dev/null | wc -l | tr -d ' ')"
else
  echo "TRASH_READABLE=no"
  echo "TRASH_COUNT=0"
fi
if [ -r /Library/Preferences ]; then echo "PREFS_READABLE=yes"; else echo "PREFS_READABLE=no"; fi
if [ -r /etc/hosts ]; then echo "HOSTS_READABLE=yes"; else echo "HOSTS_READABLE=no"; fi
echo "=== done ==="
"""


def _run_osascript(script: str, timeout: float = 240.0) -> dict[str, Any]:
    """★ 弹 macOS 系统提权对话框并执行脚本。"""
    try:
        r = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False,
                "message": "弹窗超时（★ 可能在 240 秒内没点「好」）",
                "output": ""}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"{type(exc).__name__}: {exc}", "output": ""}
    if r.returncode != 0:
        msg = (r.stderr or "").strip().splitlines()
        tail = msg[-1] if msg else f"返回码 {r.returncode}"
        return {"ok": False, "message": f"用户取消或执行失败：{tail}", "output": r.stdout}
    return {"ok": True, "message": "已在系统提权弹窗中完成检测", "output": r.stdout}


def request_permission(panel_ids: list[str] | None = None) -> dict[str, Any]:
    """★ 用户点「申请权限」→ ★ **弹系统提权对话框** → ★ 检测 + 打开设置面板。

    ★ 返回 ``{"ok": bool, "message": str, "details": {...}, "steps": [...]}``。
    """
    if IS_WIN:
        return _request_windows(panel_ids)

    if not IS_MAC:
        return {"ok": False, "message": "当前系统不是 macOS/Windows，★ 请手动按提示设置",
                "details": {}, "steps": []}

    ids = panel_ids or list(_MAC_PANELS.keys())
    chosen = [p for p in ids if p in _MAC_PANELS]
    if not chosen:
        chosen = list(_MAC_PANELS.keys())

    # ★ ★ 构造提权脚本：★ 检测 + 依次打开对应设置面板
    body = _MAC_PROBE_SCRIPT
    for pid in chosen:
        _name, url = _MAC_PANELS[pid]
        body += f'\nopen "{url}"\n'
    body += '\necho "PANELS_OPENED=%s"\n' % ",".join(chosen)

    # ★ osascript：★ 用 `do shell script` 跑，★ **with administrator privileges** 会弹系统框
    safe = body.replace("\\", "\\\\").replace('"', '\\"')
    script = f'do shell script "{safe}" with administrator privileges'

    res = _run_osascript(script)
    out = res.get("output") or ""
    details: dict[str, Any] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            details[k.strip()] = v.strip()

    trash_ok = details.get("TRASH_READABLE") == "yes"
    trash_n = details.get("TRASH_COUNT", "0")

    steps: list[str] = []
    manual = []
    for pid in chosen:
        name, url = _MAC_PANELS[pid]
        if pid == "full_disk_access" and not trash_ok:
            manual.append({
                "name": name, "panel": url,
                "why": "回收站读不到（★ 已实测确认）",
            })
    if trash_ok:
        manual.append({"name": "完全磁盘访问权限", "panel": _MAC_PANELS["full_disk_access"][1],
                       "why": f"已授予（★ 回收站可读，★ 当前 {trash_n} 项）"})

    steps.append("★ 已弹出系统提权框，★ 刚才的检测是在管理员权限下跑的")
    if trash_ok:
        steps.append(f"★ 回收站**可以读了**（★ 当前 {trash_n} 项）→ ★ 「电脑清洁管家」的清理/统计功能应该能用了")
    else:
        steps.append("★ 回收站**仍然读不到** → ★ 需要你在刚打开的「完全磁盘访问权限」里手动勾选")
    steps.append("★ 已依次打开对应的系统设置面板，★ 请逐项勾选并按提示重开运行程序")
    steps.append("★ 勾选后**必须完全退出并重开**启动 AI-Hub 的那个 App（★ Terminal / iTerm / VS Code / Warp）")
    steps.append("★ 回到 AI 工作台 → 设置 → 权限体检 → 点「重新检测」")

    return {
        "ok": bool(res.get("ok")),
        "message": res.get("message"),
        "details": details,
        "manual": manual,
        "steps": steps,
        "platform": "macOS",
        "honesty": ("★ macOS 的「完全磁盘访问 / 辅助功能 / 自动化」**无法由脚本授予**"
                    "（★ SIP 保护，★ TCC 数据库不可写）；★ 本次只做了"
                    "「提权检测 + 打开设置面板」，★ 最后一步仍需你手动勾选。"),
    }


def _request_windows(panel_ids: list[str] | None = None) -> dict[str, Any]:
    """★ Windows：★ 弹 UAC 提权框 + 打开隐私设置。"""
    ps = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$shell=New-Object -ComObject Shell.Application;"
        "$rb=$shell.Namespace(0xA);"
        "if($rb){Write-Output ('TRASH_COUNT='+$rb.Items().Count)}else{Write-Output 'TRASH_COUNT=0'};"
        "Start-Process 'ms-settings:privacy';"
        "Start-Process explorer.exe"
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Start-Process powershell -Verb RunAs -ArgumentList "
             f"'-NoProfile -Command \"{ps}\"' -Wait"],
            capture_output=True, text=True, timeout=240)
    except subprocess.TimeoutExpired:
        return {"ok": False, "message": "UAC 弹窗超时（★ 240 秒内没点「是」）",
                "details": {}, "steps": []}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"{type(exc).__name__}: {exc}", "details": {}, "steps": []}

    steps = [
        "★ 已弹出 UAC 提权框，★ 点「是」后脚本已执行",
        "★ 已打开「隐私设置」和「文件资源管理器」",
        "★ 请在隐私设置里手动允许 AI-Hub 访问「文件系统」",
        "★ 回到 AI 工作台 → 设置 → 权限体检 → 点「重新检测」",
    ]
    return {
        "ok": r.returncode == 0,
        "message": "已弹出 UAC 提权框并执行检测",
        "details": {}, "manual": [], "steps": steps, "platform": "Windows",
        "honesty": "★ Windows 的 UAC 提权可以脚本化；★ 但「隐私设置」里的单项授权仍需手动勾选。",
    }
