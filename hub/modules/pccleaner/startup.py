"""电脑清洁管家 · 开机启动项 / 后台服务 / 后台进程。

★★ 关键分类规则（**用户自建的东西绝不能建议关闭**）：
   ``source`` 三分法：
     - ``system``  —— 系统自带（``com.apple.*`` / ``/System/Library/...``）→ 别动
     - ``vendor``  —— 第三方软件（``com.google.*`` / ``com.tencent.*`` …）→ 可建议
     - ``user``    —— **用户自建**（``com.aihub.*`` / 工作台自己的）→ ★ 永不建议关闭

   识别「用户自建」靠三条信号（任一命中即判 user）：
     1. label 前缀命中用户前缀表（默认 ``com.aihub.*``）
     2. ProgramArguments 指向 AI-Hub 工作台目录
     3. plist 落在用户自己的 LaunchAgents 目录且 label 是自定义命名空间
"""
from __future__ import annotations

import os
import plistlib
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from hub.modules.pccleaner import paths as P

# ★ 用户自建服务的前缀（★ 绝对不��建议关闭）
USER_LABEL_PREFIXES = (
    "com.aihub.",
    "com.aihub.",
    "aihub.",
    "com.贾虎.",
)

# 工作台自己的路径特征
WORKBENCH_MARKERS = (
    "AI-Hub",
    "ai-hub",
    "/hub/modules/",
    "aihub",
)

# 系统自带前缀
SYSTEM_LABEL_PREFIXES = (
    "com.apple.",
    "system.",
    "com.apple.siri",
)

SYSTEM_LAUNCH_DIRS = (
    "/System/Library/LaunchAgents",
    "/System/Library/LaunchDaemons",
)


# ================================================================
# 1. 启动项
# ================================================================
def _read_plist(path: Path) -> dict[str, Any]:
    """读 plist。读不了就返回 ``{"_error": ...}``（不抛）。"""
    try:
        with open(path, "rb") as f:
            return plistlib.load(f)
    except Exception as e:       # noqa: BLE001
        return {"_error": f"plist 解析失败：{e}"}


def classify_label(label: str, program_args: list[str],
                   plist_path: Path) -> str:
    """判断启动项来源：system / vendor / user。"""
    label = label or ""
    low = label.lower()

    # 1) 用户自建前缀（最高优先级）
    for pref in USER_LABEL_PREFIXES:
        if low.startswith(pref.lower()):
            return "user"

    # 2) 指向工作台目录
    blob = " ".join(program_args or []) + " " + str(plist_path)
    for marker in WORKBENCH_MARKERS:
        if marker in blob:
            return "user"

    # 3) 系统自带
    for pref in SYSTEM_LABEL_PREFIXES:
        if low.startswith(pref.lower()):
            return "system"
    if any(str(plist_path).startswith(d) for d in SYSTEM_LAUNCH_DIRS):
        return "system"

    return "vendor"


def _vendor_of_label(label: str) -> str:
    """从 label 反推厂商：``com.google.keystone.agent`` → Google。"""
    parts = (label or "").split(".")
    if len(parts) >= 2:
        return parts[1]
    return ""


def _launch_kind(plist_path: Path) -> str:
    s = str(plist_path)
    if "LaunchDaemons" in s:
        return "daemon"
    if "LaunchAgents" in s:
        return "agent"
    return "startup"


def scan_startup(cancel: Callable[[], bool] | None = None,
                 on_progress: Callable[[str, int], None] | None = None,
                 ) -> tuple[list[dict[str, Any]], list[str]]:
    """扫所有启动项。返回 ``(项目列表, 错误列表)``。"""
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    dirs = P.launch_dirs()
    total = max(1, len(dirs))
    seen: set[str] = set()

    for di, ldir in enumerate(dirs):
        if cancel is not None and cancel():
            break
        if on_progress:
            on_progress(f"读取启动项 {ldir}", int(di * 80 / total))
        if not ldir.is_dir():
            continue
        try:
            entries = sorted(os.scandir(ldir), key=lambda e: e.name)
        except (PermissionError, OSError) as e:
            errors.append(f"读取失败：{ldir} —— {e}")
            continue
        for entry in entries:
            if cancel is not None and cancel():
                break
            if not entry.name.endswith(".plist"):
                continue
            p = Path(entry.path)
            if str(p) in seen:
                continue
            seen.add(str(p))
            data = _read_plist(p)
            if "_error" in data:
                errors.append(f"{p} —— {data['_error']}")
                label = p.stem
                program_args: list[str] = []
                run_at_load = False
                keep_alive = False
            else:
                label = str(data.get("Label") or p.stem)
                raw_args = data.get("ProgramArguments") or []
                program_args = [str(a) for a in raw_args]
                run_at_load = bool(data.get("RunAtLoad"))
                keep_alive = bool(data.get("KeepAlive"))
            source = classify_label(label, program_args, p)
            items.append({
                "kind": "startup",
                "item_key": f"startup:{p}",
                "name": label,
                "path": str(p),
                "size_bytes": 0,
                "file_count": 0,
                "risk": "protected" if source == "user" else (
                    "manual" if source == "system" else "caution"),
                "category": "开机启动项",
                "vendor": _vendor_of_label(label),
                "source": source,
                "detail": {
                    "launch_kind": _launch_kind(p),
                    "program_arguments": program_args,
                    "run_at_load": run_at_load,
                    "keep_alive": keep_alive,
                    "plist_dir": str(p.parent),
                    "readable": "_error" not in data,
                    "error": data.get("_error", ""),
                },
            })

    # ── macOS 登录项（com.apple.loginitems.plist，二进制，可能读不了）──
    li = Path.home() / "Library/Preferences/com.apple.loginitems.plist"
    if li.exists():
        try:
            with open(li, "rb") as f:
                data = plistlib.load(f)
            entries = data.get("CustomLaunchItems") or data.get("Items") or []
            for it in entries:
                if not isinstance(it, dict):
                    continue
                name = str(it.get("Name") or it.get("Label") or "登录项")
                items.append({
                    "kind": "startup",
                    "item_key": f"startup:loginitem:{name}",
                    "name": name,
                    "path": str(li),
                    "size_bytes": 0,
                    "file_count": 0,
                    "risk": "caution",
                    "category": "登录项",
                    "vendor": _vendor_of_label(name),
                    "source": "vendor",
                    "detail": {"launch_kind": "loginitem",
                               "readable": True,
                               "raw": {k: str(v) for k, v in it.items()
                                       if isinstance(v, (str, int, float, bool))}},
                })
        except Exception as e:       # noqa: BLE001
            errors.append(f"登录项读取失败（通常是需要完全磁盘访问权限）：{e}")

    # ── Windows 启动文件夹 ────────────────────────────────
    if P.IS_WINDOWS:
        for d in P.launch_dirs():
            if not d.is_dir():
                continue
            try:
                entries = list(os.scandir(d))
            except (PermissionError, OSError):
                continue
            for entry in entries:
                p = Path(entry.path)
                items.append({
                    "kind": "startup",
                    "item_key": f"startup:{p}",
                    "name": p.name,
                    "path": str(p),
                    "size_bytes": 0,
                    "file_count": 0,
                    "risk": "caution",
                    "category": "启动文件夹",
                    "vendor": "",
                    "source": "vendor",
                    "detail": {"launch_kind": "startup-folder", "readable": True},
                })
    return items, errors


# ================================================================
# 2. 后台进程
# ================================================================
def _system_process(path: str) -> bool:
    """判断是不是系统进程。"""
    return path.startswith(("/System/", "/usr/libexec/", "/usr/sbin/",
                           "/usr/bin/", "/sbin/", "/bin/", "/Library/Apple"))


def scan_processes(limit: int = 200) -> tuple[list[dict[str, Any]], list[str]]:
    """后台进程，按内存从大到小。"""
    items: list[dict[str, Any]] = []
    errors: list[str] = []

    if P.IS_MAC:
        out = _run_ps()
        if out is None:
            errors.append("ps 命令不可用")
            return items, errors
        for line in out.splitlines()[1:]:
            parts = line.split(None, 4)
            if len(parts) < 5:
                continue
            pid, pcpu, pmem, rss, comm = parts
            try:
                rss_kb = int(rss)
            except ValueError:
                continue
            sysproc = _system_process(comm)
            items.append({
                "kind": "process",
                "item_key": f"process:{pid}:{comm}",
                "name": os.path.basename(comm) or comm,
                "path": comm,
                "size_bytes": rss_kb * 1024,
                "file_count": 0,
                "risk": "manual" if not sysproc else "protected",
                "category": "后台进程",
                "vendor": _vendor_of_label(os.path.basename(comm).split(".")[0]),
                "source": "system" if sysproc else "vendor",
                "detail": {
                    "pid": int(pid),
                    "cpu_percent": float(pcpu or 0),
                    "mem_percent": float(pmem or 0),
                    "rss_kb": rss_kb,
                    "rss_mb": round(rss_kb / 1024, 1),
                    "system_process": sysproc,
                },
            })
    elif P.IS_WINDOWS:
        if not sysinfo_psutil():
            errors.append("Windows 进程扫描需要 psutil，未安装 → 已跳过（如实报告，不假装成功）")
            return items, errors
        import psutil        # type: ignore
        for pr in psutil.process_iter(["pid", "name", "exe", "memory_info",
                                       "cpu_percent"]):
            try:
                info = pr.info
                rss = info.get("memory_info")
                rss_bytes = int(rss.rss) if rss else 0
                exe = info.get("exe") or ""
                sysproc = exe.lower().startswith("c:\\windows")
                items.append({
                    "kind": "process",
                    "item_key": f"process:{info.get('pid')}:{info.get('name')}",
                    "name": info.get("name") or "",
                    "path": exe,
                    "size_bytes": rss_bytes,
                    "file_count": 0,
                    "risk": "manual" if not sysproc else "protected",
                    "category": "后台进程",
                    "vendor": "",
                    "source": "system" if sysproc else "vendor",
                    "detail": {
                        "pid": info.get("pid"),
                        "cpu_percent": info.get("cpu_percent") or 0.0,
                        "rss_mb": round(rss_bytes / 1e6, 1),
                        "system_process": sysproc,
                    },
                })
            except Exception:       # noqa: BLE001
                continue
    else:
        errors.append("当前平台的后台进程扫描尚未实现（仅 macOS / Windows）")

    items.sort(key=lambda x: x["size_bytes"], reverse=True)
    return items[:limit], errors


def sysinfo_psutil() -> bool:
    try:
        import psutil        # noqa: F401
        return True
    except Exception:       # noqa: BLE001
        return False


def _run_ps() -> str | None:
    try:
        r = subprocess.run(["ps", "-Ao", "pid,pcpu,pmem,rss,comm"],
                           capture_output=True, text=True, timeout=15, check=False)
        if r.returncode != 0:
            return None
        return r.stdout
    except Exception:       # noqa: BLE001
        return None
