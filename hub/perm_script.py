"""★ 一键权限脚本生成器（★ 2026-12-07 新增）。

★ 用户原话：「或者是直接给一键权限脚本，★ 我确认，★ 然后让所有服务都有权限
  （★ 目前类似垃圾清理等都还是没权限的，★ 我是愿意给出最高权限的）」

★ ★★★ 必须如实告知的事实（★ 这决定了脚本能做什么、不能做什么）：
  1. **macOS 的「完全磁盘访问 / 辅助功能 / 自动化」无法用脚本静默授予。**
     TCC 数据库受 SIP 保护，★ 任何脚本（包括 root）都只能**跳转系统设置**让用户手动勾选。
     ★ 网上流传的 `tccutil reset` 只是**重置**（★ 反而清掉你已有的授权），★ 不是授予。
  2. **macOS 授权的对象是「最初启动 AI-Hub 的那个 App」**（★ Terminal / iTerm / VS Code / Warp），
     ★ 不是 `python`，★ 也不是 `dsh`。
  3. **Windows 可以脚本化**：★ UAC 提权弹窗、★ 检查回收站、★ 打开隐私设置页。
  4. 所以脚本的价值是：★ **一次跑完 → 报告缺什么 → 跳到正确的页面 → 给出精确的手动步骤**。

★ 设计原则：★ 脚本**绝不假装**能授予它给不了的权限；★ 每条结论都附带实测证据。
"""
from __future__ import annotations

import datetime
import platform
from typing import Any

IS_MAC = platform.system() == "Darwin"
IS_WIN = platform.system() == "Windows"


def _bash_script(ts: str, os_label: str, system: str, release: str) -> str:
    parts: list[str] = []
    parts.append("#!/usr/bin/env bash\n")
    parts.append("# ★★ AI-Hub 一键权限脚本（★ 由 AI 工作台「权限中心」生成）\n")
    parts.append("# ★ 生成时间：" + ts + "\n")
    parts.append("# ★ 平台：" + os_label + "（" + system + " " + release + "）\n")
    parts.append("#\n")
    parts.append("# ★ ★ 请先读这段：这个脚本**不能**绕过系统安全机制。\n")
    parts.append("# ★   · macOS「完全磁盘访问」必须由你**在系统设置里手动勾选**\n")
    parts.append("# ★     （★ SIP 保护，★ 脚本无权授予；★ `tccutil reset` 只会清空已有授权）\n")
    parts.append("# ★   · 授权对象是**启动 AI-Hub 的那个 App**（Terminal / iTerm / VS Code / Warp）\n")
    parts.append("# ★ 脚本做的是：★ 检查当前状态 → ★ 报告缺什么 → ★ 跳到正确的设置页面\n")
    parts.append("set -u\n\n")
    parts.append('echo "=== AI-Hub 权限体检（' + os_label + '） ==="\n')
    parts.append('echo "生成时间：' + ts + '"\n')
    parts.append('echo ""\n\n')

    parts.append('echo "[1/5] 检查完全磁盘访问（★ 读 ~/.Trash）"\n')
    parts.append('if [ -r "$HOME/.Trash" ]; then\n')
    parts.append('  echo "    ✅ 可读 $HOME/.Trash"\n')
    parts.append('  ls -1 "$HOME/.Trash" 2>/dev/null | head -3 | sed "s/^/       /"\n')
    parts.append('else\n')
    parts.append('  echo "    ❌ 读不到 $HOME/.Trash（★ 需要「完全磁盘访问权限」）"\n')
    parts.append('fi\n')
    parts.append('echo ""\n\n')

    parts.append('echo "[2/5] 检查回收站条目数"\n')
    parts.append('if [ -d "$HOME/.Trash" ]; then\n')
    parts.append('  N=$(ls -1A "$HOME/.Trash" 2>/dev/null | wc -l | tr -d " ")\n')
    parts.append('  echo "    回收站条目：$N"\n')
    parts.append('else\n')
    parts.append('  echo "    目录不存在"\n')
    parts.append('fi\n')
    parts.append('echo ""\n\n')

    parts.append('echo "[3/5] 检查网络与系统信息读取"\n')
    parts.append('if [ -r /etc/hosts ]; then echo "    ✅ /etc/hosts 可读";\n')
    parts.append('else echo "    ⚠️  /etc/hosts 读不到"; fi\n')
    parts.append('if [ -r /Library/Preferences ]; then echo "    ✅ /Library/Preferences 可读";\n')
    parts.append('else echo "    ⚠️  /Library/Preferences 读不到（★ 自动化权限未授予）"; fi\n')
    parts.append('echo ""\n\n')

    parts.append('echo "[4/5] 当前运行程序（★ 授权对象）"\n')
    parts.append('PARENT=$(ps -o comm= -p $PPID 2>/dev/null | sed "s#.*/##")\n')
    parts.append('echo "    父进程：${PARENT:-未知}"\n')
    parts.append('echo "    ★ macOS 记住的是**最初启动它的那个 App**"\n')
    parts.append('echo "    ★ 请给那个 App 授权（Terminal / iTerm / VS Code / Warp），★ 不要给 Python"\n')
    parts.append('echo ""\n\n')

    parts.append('echo "[5/5] 打开系统设置面板"\n')
    parts.append('open "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles" 2>/dev/null \\\n')
    parts.append('  && echo "    已打开「完全磁盘访问权限」面板"\n')
    parts.append('echo ""\n\n')

    parts.append('echo "=== 完成 ==="\n')
    parts.append('echo ""\n')
    parts.append('echo "★ 接下来你要做的（★ macOS 无法脚本化，★ 必须手动点）："\n')
    parts.append('echo "  1. 系统设置 → 隐私与安全性 → 完全磁盘访问权限 → 点 \'"+"\'\n')
    parts.append('echo "     → 按 Command+Shift+G → 输入 /System/Applications/Utilities/ → 选「终端」"\n')
    parts.append('echo "  2. 打开开关后 **完全退出并重开** 该程序（★ 权限才生效）"\n')
    parts.append('echo "  3. 回到 AI 工作台 → 设置 → 权限体检 → 点「重新检测」"\n')
    return "".join(parts)


def _powershell_script(ts: str, os_label: str, system: str, release: str) -> str:
    lines = [
        "# ★★ AI-Hub 一键权限脚本（PowerShell）★ 生成时间：" + ts,
        "# ★ 平台：" + os_label + "（" + system + " " + release + "）",
        "#",
        "# ★ ★ 第 3 步会弹 UAC 提权框，★ 请点「是」。",
        "$ErrorActionPreference = 'SilentlyContinue'",
        'Write-Host "=== AI-Hub 权限体检（Windows）===" -ForegroundColor Cyan',
        'Write-Host "生成时间：' + ts + '"',
        'Write-Host ""',
        "",
        'Write-Host "[1/4] 检查管理员权限..."',
        "$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()",
        "            ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)",
        'if ($isAdmin) { Write-Host "    ✅ 已有管理员权限" -ForegroundColor Green }',
        "else {",
        '  Write-Host "    ⚠️  当前不是管理员，★ 请用「以管理员身份运行」再执行本脚本" -ForegroundColor Yellow',
        "}",
        "",
        'Write-Host "[2/4] 检查回收站可读性..."',
        "$shell = New-Object -ComObject Shell.Application",
        "$rb = $shell.Namespace(0xA)",
        'if ($rb) { Write-Host "    ✅ 回收站可读：$($rb.Items().Count) 项" -ForegroundColor Green }',
        'else { Write-Host "    ⚠️  回收站读不到（★ 需要管理员权限）" -ForegroundColor Yellow }',
        "",
        'Write-Host "[3/4] 打开系统隐私设置..."',
        'Start-Process "ms-settings:privacy"',
        'Write-Host "    已打开，★ 请手动允许 AI-Hub 访问「文件系统」等权限"',
        "",
        'Write-Host "[4/4] 打开文件资源管理器（★ 我的电脑）..."',
        "Start-Process explorer.exe",
        "",
        'Write-Host "=== 完成 ===" -ForegroundColor Cyan',
        "",
    ]
    return "\n".join(lines)


def permission_script() -> dict[str, Any]:
    """★ 生成「一键权限脚本」。

    ★ 返回 ``{"ok": bool, "filename": str, "content": str, "language": str, "notes": [...]}``。
    """
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    system = platform.system()
    release = platform.release()
    notes: list[str] = []

    if IS_WIN:
        content = _powershell_script(ts, "Windows", system, release)
        notes = [
            "Windows：第 3 步会打开「隐私设置」，★ 请手动允许 AI-Hub 访问「文件系统」等权限。",
            "Windows：要拿到完整权限，★ 请用「以管理员身份运行 PowerShell」执行本脚本。",
        ]
        return {"ok": True, "filename": "aihub-permissions.ps1",
                "content": content, "language": "powershell", "notes": notes}

    os_label = "macOS" if IS_MAC else "Linux"
    content = _bash_script(ts, os_label, system, release)
    notes = [
        "macOS：「完全磁盘访问权限」**无法脚本化授予**（★ SIP 保护）——★ 脚本只能检测 + 跳转设置页。",
        "macOS：授权对象是**启动 AI-Hub 的那个 App**（★ Terminal / iTerm / VS Code / Warp），★ 不是 Python。",
        "跑完脚本后要**完全退出并重开**那个 App，★ 权限才生效。",
    ]
    return {"ok": True, "filename": "aihub-permissions.sh",
            "content": content, "language": "bash", "notes": notes}
