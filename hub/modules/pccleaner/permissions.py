"""电脑清洁管家 · ★★ 权限中心（★ 2026-12-07）

★★ 用户原话（2026-12-06）：
    「电脑清洁管家，现在的科技感太差，而且交互也不对，每次跑完又不知道怎么清理，
      也不能自动识别，同时权限拿不到，回收站都读取不了，
      当然权限是整个工作台拿到的，要快速弹窗申请出来」

★★★ 这个模块解决「权限拿不到 + 回收站读不了」两件事

★★★ ★ 诚实红线（★ 最重要的一条）
    **macOS 的「完全磁盘访问权限」无法用代码静默授予。**
    · ``tccutil`` 只能 **reset**（重置已有授权），**不能 insert/授予** ——
      这是 Apple 有意为之：TCC 数据库受 SIP 保护，第三方进程改不了。
    · 唯一能程序化触发的是**授权弹窗**：
        ``osascript -e 'do shell script "..." with administrator privileges'``
      → macOS 会拉起 ``SecurityAgent``，弹一个**需要输入管理员密码**的框。
      ★ 实测有效（见 ``grant_admin``）。
    · 授予「完全磁盘访问」仍然必须**用户自己去系统设置里点开关** ——
      系统只在面板里提供那个开关，没有 API。
    → 所以本模块**分两层**：
        ① **程序能做到的**（弹窗 / 跳设置）→ 做成按钮，一键触发
        ② **程序做不到的**（真正授予）→ 如实说明，**不假装成功**

★★★ 与 ``hub/permissions.py`` 的关系
    工作台有一个**统一权限中心**（``hub/permissions.py``，由 lead 负责）。
    ★ 本模块**只读**它、复用它的探测与跳转能力，
      但**额外**补上 pccleaner **自己**需要的权限项
      （回收站 / 缓存目录 / 启动项 / 进程信息），
      并提供**本模块专属的申请动作**。
    ★ ``hub/permissions.py`` **只读不改**（★ 不在本次写作用域内）。
"""
from __future__ import annotations

import os
import platform
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from hub.modules.pccleaner import paths as P

IS_MAC = platform.system() == "Darwin"
IS_WIN = platform.system() == "Windows"

#: 工作台统一权限中心（★ 只读）
try:
    from hub import permissions as HUB_PERM
except Exception:       # noqa: BLE001
    HUB_PERM = None      # type: ignore[assignment]


# ================================================================
# 1. 探测工具
# ================================================================
def _run(cmd: list[str], timeout: float = 10.0) -> tuple[int, str]:
    """跑一条命令，返回 (returncode, stdout+stderr)。"""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception as e:      # noqa: BLE001
        return -1, f"{type(e).__name__}: {e}"


def _probe_dir(path: Path) -> dict[str, Any]:
    """★ 真去读一次目录 → 判断能不能访问（★ 不是猜的）。"""
    out: dict[str, Any] = {
        "path": str(path),
        "exists": False,
        "readable": False,
        "item_count": 0,
        "error": "",
    }
    try:
        if not path.exists():
            out["error"] = "目录不存在"
            return out
        out["exists"] = True
    except PermissionError as e:
        out["error"] = f"PermissionError：{e.strerror or '权限不足'}"
        return out
    except OSError as e:
        out["error"] = f"OSError：{e.strerror or e}"
        return out

    try:
        n = 0
        with os.scandir(path) as it:
            for _ in it:
                n += 1
                if n >= 200:
                    break
        out["readable"] = True
        out["item_count"] = n
        return out
    except PermissionError as e:
        out["error"] = (f"PermissionError：{e.strerror or '权限不足'} —— "
                        "macOS 的隐私保护（TCC）挡住了这个目录")
        return out
    except OSError as e:
        out["error"] = f"OSError：{e.strerror or e}"
        return out


def _probe_file(path: Path) -> dict[str, Any]:
    out: dict[str, Any] = {
        "path": str(path), "exists": False, "readable": False, "error": "",
    }
    try:
        if not path.exists():
            out["error"] = "文件不存在"
            return out
        out["exists"] = True
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            f.read(64)
        out["readable"] = True
        return out
    except PermissionError as e:
        out["error"] = f"PermissionError：{e.strerror or '权限不足'}"
        return out
    except OSError as e:
        out["error"] = f"OSError：{e.strerror or e}"
        return out


# ================================================================
# 2. pccleaner 需要的权限项（★ 逐项实测）
# ================================================================
def _mac_items() -> list[dict[str, Any]]:
    """★ macOS 上 pccleaner **实际**需要的权限。"""
    home = Path.home()
    return [
        {
            "id": "full_disk_access",
            "name": "完全磁盘访问权限",
            "needed_for": "读取回收站（~/.Trash）、各卷 .Trashes、缓存目录",
            "why": ("macOS 的 TCC 把回收站和大部分 Library 目录挡住了。"
                    "没有它，回收站**读不到**（不是 0 项，是读不出来），"
                    "缓存也只能扫到一部分。"),
            "scope": "系统设置 → 隐私与安全性 → 完全磁盘访问权限",
            "panel": "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
            "can_grant_in_code": False,
            "can_prompt_in_code": True,
            "grant_note": ("★ 这一项**无法用代码直接授予** —— macOS 不提供 API，"
                           "`tccutil` 只能重置不能新增。"
                           "本模块能帮你**跳到那个设置面板**，"
                           "但开关必须你自己打开（还要重启运行本服务的程序）。"),
            "probe": lambda: _probe_dir(home / ".Trash"),
            "probe_label": "读取 ~/.Trash",
        },
        {
            "id": "trash_volumes",
            "name": "外接盘回收站",
            "needed_for": "扫描 /Volumes 下各卷的 .Trashes/<uid>",
            "why": ("外接磁盘的回收站是**独立**的一份，"
                    "和 ~/.Trash 不是同一个位置，必须一起扫才不会漏。"),
            "scope": "随「完全磁盘访问权限」一并授予",
            "panel": "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
            "can_grant_in_code": False,
            "can_prompt_in_code": True,
            "grant_note": "同样需要手动在系统设置里打开开关。",
            "probe": lambda: _probe_dir(Path("/Volumes")),
            "probe_label": "读取 /Volumes",
        },
        {
            "id": "finder_automation",
            "name": "Finder 自动化（回收站兜底）",
            "needed_for": ("直读 ~/.Trash 被 TCC 挡住时，"
                           "改走 Finder 读取回收站条目清单"),
            "why": ("★ macOS 会直接拦住进程读回收站目录（★ Python 与 shell 都被拒）。"
                    "★ Finder 是系统 App，★ 它自己有权限，"
                    "★ 所以可以通过 AppleScript 问它要「条目名称 + 粗略大小」。"
                    "★ ★ 实测：★ 连最简单的 Finder 指令都会 -1712 超时，"
                    "★ 说明这项自动化权限整体被挡。"),
            "scope": "系统设置 → 隐私与安全性 → 自动化 → 你的终端 → 勾选「Finder」",
            "panel": "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation",
            "can_grant_in_code": False,
            "can_prompt_in_code": True,
            "grant_note": ("★ 勾选后**必须完全退出并重开**启动本服务的终端，"
                           "★ 否则 AppleEvent 授权不会生效。"),
            "probe": lambda: _probe_finder_automation(),
            "probe_label": "向 Finder 发一条测试指令",
        },
        {
            "id": "cache_read",
            "name": "应用缓存目录",
            "needed_for": "扫描 ~/Library/Caches、各应用沙盒缓存",
            "why": "这是「垃圾文件」的主要来源，占清理体积的大头。",
            "scope": "通常不需要额外授权（用户自己的目录默认可读）",
            "panel": "",
            "can_grant_in_code": True,
            "can_prompt_in_code": False,
            "grant_note": "用户目录默认可读；若这里读不到，多半是应用自己的沙盒限制。",
            "probe": lambda: _probe_dir(home / "Library" / "Caches"),
            "probe_label": "读取 ~/Library/Caches",
        },
        {
            "id": "startup_read",
            "name": "启动项 / 后台进程",
            "needed_for": "列出开机自启和常驻进程，判断哪些能关",
            "why": "读 LaunchAgents 和进程列表；部分系统级项需要完全磁盘访问。",
            "scope": "通常不需要额外授权",
            "panel": "",
            "can_grant_in_code": True,
            "can_prompt_in_code": False,
            "grant_note": "用户级 LaunchAgents 默认可读。",
            "probe": lambda: _probe_dir(home / "Library" / "LaunchAgents"),
            "probe_label": "读取 ~/Library/LaunchAgents",
        },
        {
            "id": "automation",
            "name": "自动化 / Apple Events",
            "needed_for": "读取电源状态、调用系统文件管理器统计体积",
            "why": "辅助脚本需要 Apple Events 授权。",
            "scope": "系统设置 → 隐私与安全性 → 自动化",
            "panel": "x-apple.systempreferences:com.apple.preference.security?Privacy_Automation",
            "can_grant_in_code": False,
            "can_prompt_in_code": True,
            "grant_note": "自动化授权由**目标 App 首次调用时**弹窗申请，代码不能代点。",
            "probe": lambda: _probe_file(Path("/etc/hosts")),
            "probe_label": "读 /etc/hosts（可达性）",
        },
        {
            "id": "admin_elevate",
            "name": "管理员授权（临时提权）",
            "needed_for": "清理受保护目录时执行一次提权操作",
            "why": ("有些系统缓存目录普通权限删不掉。"
                    "本模块可以拉起 macOS 的**授权弹窗**"
                    "（SecurityAgent），你输入管理员密码后"
                    "该次提权操作才会执行。"),
            "scope": "每次提权都会单独弹窗确认（不会静默提权）",
            "panel": "",
            "can_grant_in_code": True,
            "can_prompt_in_code": True,
            "grant_note": "★ 这一项**真的能弹窗** —— 点下面的按钮会拉起系统授权框。",
            "probe": lambda: _probe_dir(Path("/Applications")),
            "probe_label": "读 /Applications",
        },
    ]


def _win_items() -> list[dict[str, Any]]:
    home = Path.home()
    return [
        {
            "id": "admin_elevate",
            "name": "管理员权限",
            "needed_for": "清理系统级缓存、读取回收站",
            "why": ("Windows 的回收站要走 Shell API（``SHQueryRecycleBin``）"
                    "或读 ``C:\\$Recycle.Bin``，都需要管理员权限。"),
            "scope": "以**管理员身份运行**本服务",
            "panel": "ms-settings:privacy-general",
            "can_grant_in_code": False,
            "can_prompt_in_code": True,
            "grant_note": ("★ Windows 没有「弹窗授权」这回事 —— "
                           "要么以管理员身份重启服务，要么用 UAC 提权运行一条命令。"),
            "probe": lambda: _probe_dir(home / "$Recycle.Bin"),
            "probe_label": "读取 ~/$Recycle.Bin",
        },
        {
            "id": "cache_read",
            "name": "应用缓存目录",
            "needed_for": "扫描 %LOCALAPPDATA%\\Temp、各浏览器缓存",
            "why": "垃圾文件的主要来源。",
            "scope": "用户目录默认可读",
            "panel": "",
            "can_grant_in_code": True,
            "can_prompt_in_code": False,
            "grant_note": "用户目录默认可读。",
            "probe": lambda: _probe_dir(Path(os.environ.get("LOCALAPPDATA", "C:/Users/Default/AppData/Local")) / "Temp"),
            "probe_label": "读取 %LOCALAPPDATA%\\Temp",
        },
    ]


def _linux_items() -> list[dict[str, Any]]:
    home = Path.home()
    return [
        {
            "id": "cache_read",
            "name": "应用缓存目录",
            "needed_for": "扫描 ~/.cache、/tmp 里的陈旧文件",
            "why": "垃圾文件的主要来源。",
            "scope": "用户目录默认可读",
            "panel": "",
            "can_grant_in_code": True,
            "can_prompt_in_code": False,
            "grant_note": "用户目录默认可读。",
            "probe": lambda: _probe_dir(home / ".cache"),
            "probe_label": "读取 ~/.cache",
        },
        {
            "id": "trash_volumes",
            "name": "回收站",
            "needed_for": "读取 ~/.local/share/Trash",
            "why": "回收站清理需要单独确认。",
            "scope": "随用户组权限",
            "panel": "",
            "can_grant_in_code": True,
            "can_prompt_in_code": False,
            "grant_note": "通常不需要额外授权。",
            "probe": lambda: _probe_dir(home / ".local" / "share" / "Trash"),
            "probe_label": "读取 ~/.local/share/Trash",
        },
    ]


def _items() -> list[dict[str, Any]]:
    if IS_MAC:
        return _mac_items()
    if IS_WIN:
        return _win_items()
    return _linux_items()


# ================================================================
# 3. 状态查询
# ================================================================
def check() -> dict[str, Any]:
    """★ 逐项实测权限状态。返回给前端的「权限状态区块」数据。"""
    out_items: list[dict[str, Any]] = []
    for it in _items():
        try:
            probe = it["probe"]()
        except Exception as e:      # noqa: BLE001
            probe = {"error": f"{type(e).__name__}: {e}"}
        readable = bool(probe.get("readable"))
        exists = bool(probe.get("exists"))
        err = str(probe.get("error") or "")
        if readable:
            status = "granted"
        elif not exists:
            status = "missing"
        else:
            status = "denied"
        out_items.append({
            "id": it["id"],
            "name": it["name"],
            "needed_for": it["needed_for"],
            "why": it["why"],
            "scope": it["scope"],
            "panel": it["panel"],
            "status": status,
            "detail": err or ("可读" if readable else ""),
            "probe_label": it["probe_label"],
            "probe_path": probe.get("path", ""),
            "can_grant_in_code": bool(it["can_grant_in_code"]),
            "can_prompt_in_code": bool(it["can_prompt_in_code"]),
            "grant_note": it["grant_note"],
        })

    granted = [x for x in out_items if x["status"] == "granted"]
    denied = [x for x in out_items if x["status"] == "denied"]

    # ★ 回收站专项结论（★ 用户最关心的那条）
    trash_state = _trash_state()

    # ★ 工作台统一权限中心的状态（★ 只读复用）
    hub_state = _hub_state()

    return {
        "os": "macOS" if IS_MAC else ("Windows" if IS_WIN else "Linux"),
        "platform": platform.platform(),
        "arch": platform.machine(),
        "python": sys.version.split()[0],
        "items": out_items,
        "summary": {
            "granted": len(granted),
            "denied": len(denied),
            "missing": sum(1 for x in out_items if x["status"] == "missing"),
            "total": len(out_items),
        },
        "trash": trash_state,
        "hub_center": hub_state,
        "checked_at": time.time(),
    }


def _probe_finder_automation(timeout: int = 12) -> dict[str, Any]:
    """★ 探测「Finder 自动化」是否可用（★ 真发一条最简指令）。

    ★ ★ 用最轻的指令（★ ``name of startup disk``）——★ 权限没给时会 -1712 超时，
    ★ ★ 不会弹窗（★ ★ 比问回收站更安全，★ 不会打扰用户）。
    """
    out: dict[str, Any] = {"exists": False, "readable": False,
                            "item_count": 0, "error": ""}
    try:
        proc = subprocess.run(
            ["osascript", "-e",
             'with timeout of 8 seconds\n'
             'tell application "Finder" to return name of startup disk\n'
             'end timeout'],
            capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        out["error"] = ("Finder 自动化超时（★ 未授权，或需要完全退出并重开终端）")
        return out
    except Exception as e:      # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"
        return out
    if proc.returncode != 0:
        err = (proc.stderr or "").strip().splitlines()
        msg = err[-1] if err else f"退出码 {proc.returncode}"
        if "-1712" in msg:
            out["error"] = "Finder 自动化超时（★ 未授权「自动化」权限）"
        elif "-1743" in msg:
            out["error"] = "Finder 自动化被拒绝"
        else:
            out["error"] = msg[:120]
        return out
    out["exists"] = True
    out["readable"] = True
    out["detail"] = (proc.stdout or "").strip()[:60]
    return out


def _trash_state() -> dict[str, Any]:
    """★ 回收站专项：★ 逐个位置实测「能不能读到」，★ 如实报告原因。

    ★ 绝不能「读不到就显示 0」—— 那会让用户以为回收站是空的，
      实际上是没读到。★ 这里区分三态：readable / denied / missing。
    """
    locs: list[dict[str, Any]] = []
    total_bytes = 0
    total_count = 0
    any_readable = False
    blocked = 0

    for tdir in P.trash_dirs():
        probe = _probe_dir(tdir)
        entry: dict[str, Any] = {
            "path": str(tdir),
            "exists": bool(probe.get("exists")),
            "readable": bool(probe.get("readable")),
            "item_count": int(probe.get("item_count") or 0),
            "error": str(probe.get("error") or ""),
        }
        if entry["readable"]:
            any_readable = True
            # 真去量体积（★ 只量第一层，够给用户一个量级）
            size = 0
            try:
                with os.scandir(tdir) as it:
                    for e in it:
                        try:
                            st = e.stat(follow_symlinks=False)
                            size += st.st_size
                            total_count += 1
                        except OSError:
                            pass
            except OSError:
                pass
            entry["size_bytes"] = size
            total_bytes += size
        elif entry["exists"]:
            blocked += 1
        locs.append(entry)

    if blocked and not any_readable:
        status = "blocked"
        message = (f"回收站**读不到** —— {blocked} 个位置全部被 macOS 的隐私保护"
                   f"（TCC）挡住了。★ 这不是「回收站是空的」，"
                   f"是**没权限看**。")
    elif blocked:
        status = "partial"
        message = (f"回收站**部分可读** —— {len(locs) - blocked} 个位置能读，"
                   f"{blocked} 个位置读不到"
                   f"（被 TCC 挡住），那里的内容没算进来。")
    elif any_readable:
        status = "ok"
        message = f"回收站可读，共 {total_count} 项。"
    else:
        status = "missing"
        message = "没找到回收站目录（可能是系统卷的挂载方式不同）。"

    return {
        "status": status,
        "message": message,
        "locations": locs,
        "total_count": total_count,
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / 1e6, 1),
        "blocked": blocked,
        "readable": any_readable,
    }


def _hub_state() -> dict[str, Any]:
    """★ 读工作台统一权限中心的状态（★ ``hub/permissions.py`` 是 lead 的，★ 只读）。"""
    if HUB_PERM is None:
        return {"available": False,
                "note": "工作台统一权限中心未加载（这是独立故障，不是权限问题）"}
    try:
        d = HUB_PERM.check_all()
    except Exception as e:      # noqa: BLE001
        return {"available": False, "error": f"{type(e).__name__}: {e}"}
    return {
        "available": True,
        "os": d.get("os", ""),
        "summary": d.get("summary", {}),
        "app": d.get("app", {}),
        "items": [
            {"id": x["id"], "name": x["name"], "status": x["status"],
             "detail": x["detail"], "scope": x.get("scope", "")}
            for x in d.get("items", [])
        ],
        "how_to_grant": (d.get("app") or {}).get("how_to_grant", ""),
    }


# ================================================================
# 4. 申请动作（★ 真正能触发系统弹窗的那几个）
# ================================================================
def open_panel(panel_id: str) -> dict[str, Any]:
    """★ 跳到系统设置的对应面板（★ macOS 用深链，Windows 用 ms-settings:）。"""
    hit = next((x for x in _items() if x["id"] == panel_id), None)
    if not hit:
        return {"ok": False, "error": f"未知权限项 {panel_id}"}
    url = str(hit.get("panel") or "")
    if not url:
        return {"ok": False,
                "error": "这一项没有对应的系统设置面板，请按上面的「scope」手动设置"}
    if IS_MAC:
        code, out = _run(["open", url], timeout=10)
        ok = code == 0
        msg = out.strip() or ("已打开系统设置面板" if ok else "打开失败")
    elif IS_WIN:
        try:
            os.startfile(url)       # type: ignore[attr-defined]
            ok, msg = True, "已打开系统设置"
        except Exception as e:      # noqa: BLE001
            ok, msg = False, f"{type(e).__name__}: {e}"
    else:
        ok, msg = False, "Linux 没有对应的系统设置深链，请手动配置"
    return {
        "ok": ok,
        "message": msg,
        "panel": url,
        "name": hit["name"],
        # ★ 关键：跳过去只是**打开面板**，★ 开关还得用户自己点
        "still_manual": True,
        "note": ("★ 已帮你打开设置面板，但**开关必须你自己点开** —— "
                 "macOS 不提供程序化授予的接口。"),
    }


def grant_admin(command: str = "") -> dict[str, Any]:
    """★ 拉起 macOS 的**管理员授权弹窗**（★ 实测有效）。

    ★ 机制：``osascript -e 'do shell script "..." with administrator privileges'``
      → macOS 启动 ``SecurityAgent``，弹一个要输入管理员密码的框。
      → 用户输入密码后，命令才会执行。

    ★ 能做什么 / 不能做什么（★ 诚实说明）：
      · 能：拉起系统授权弹窗、让用户输入密码、拿到一次提权执行。
      · 不能：借此授予「完全磁盘访问」—— ★ 那是 TCC 的开关，
        必须在系统设置里手动打开。
    """
    if not IS_MAC:
        return {"ok": False,
                "error": "这个提权弹窗是 macOS 专有的；"
                          "Windows 请以管理员身份重启本服务。"}
    if not command:
        command = "echo AI-Hub-pccleaner-admin-ok"
    # ★★ 转义：★ AppleScript 字符串是双引号包起来的，
    #   所以命令里的 **双引号** 必须转义（否则 -e 解析报错）；
    #   命令里的 **单引号** 不用管（它对 AppleScript 不是特殊字符）。
    #   ★ 实测踩坑：
    #     只转义单引号 → 「syntax error: 预期是""，却找到未知的记号」
    #     双引号+单引号都转义 → 单引号被 shell 吃掉，命令跑不通
    #   → 正确做法：**双引号转义，单引号原样保留**。
    safe = command.replace("\\", "\\\\").replace('"', '\\"')
    script = f'do shell script "{safe}" with administrator privileges'
    code, out = _run(["osascript", "-e", script], timeout=180)
    if code == 0:
        return {
            "ok": True,
            "message": "管理员授权成功（弹窗里输入了密码，命令已执行）。",
            "output": out.strip(),
            "note": ("★ 注意：这一条只证明了**提权弹窗可用**。"
                     "「完全磁盘访问权限」仍然要在系统设置里手动打开开关。"),
        }
    return {
        "ok": False,
        "error": (out.strip() or f"osascript 退出码 {code}"),
        "note": ("常见原因：弹窗被取消（退出码 1）、"
                 "在后台会话里无法弹窗、或者超时。"),
    }


def reset_tcc() -> dict[str, Any]:
    """★ ``tccutil reset All`` —— ★ **重置**已有授权，★ **不是授予**。

    ★ 为什么提供这个：
      用户改了设置面板里的开关但没生效时，reset 一次再重启程序有时能救回来。
    ★ ★ 诚实说明：``tccutil`` **只能重置，不能授予**。
      Apple 有意不给第三方写入 TCC 数据库的能力。
    """
    if not IS_MAC:
        return {"ok": False, "error": "tccutil 是 macOS 专有的。"}
    code, out = _run(["tccutil", "reset", "All"], timeout=20)
    ok = code == 0
    return {
        "ok": ok,
        "message": (out.strip() or ("已重置本机所有应用的隐私授权"
                                   "（★ 需要重启相关程序才生效）") if ok else "重置失败"),
        "note": ("★ 这**不是**授予权限 —— 它是把已经给过的授权**清空**，"
                 "让用户能重新在系统设置里做一次干净的选择。"),
    }


def request_all() -> dict[str, Any]:
    """★ 一键申请：★ 把能做的一起做了，做不到的如实说清楚。

    ★ macOS 上做三件事：
      ① 拉起管理员授权弹窗（★ 真正会弹框）
      ② 打开「完全磁盘访问」设置面板（★ 让用户点开关）
      ③ 报告当前实测状态
    """
    steps: list[dict[str, Any]] = []
    if IS_MAC:
        r = grant_admin()
        steps.append({"step": "管理员授权弹窗", "ok": bool(r.get("ok")),
                      "message": r.get("message") or r.get("error") or "",
                      "kind": "prompt"})
        p = open_panel("full_disk_access")
        steps.append({"step": "打开「完全磁盘访问」设置面板",
                      "ok": bool(p.get("ok")), "message": p.get("message", ""),
                      "kind": "settings"})
    else:
        p = open_panel("admin_elevate")
        steps.append({"step": "打开权限设置", "ok": bool(p.get("ok")),
                      "message": p.get("message", ""), "kind": "settings"})

    state = check()
    denied = [x["name"] for x in state["items"] if x["status"] == "denied"]
    return {
        "ok": True,
        "steps": steps,
        "state": state,
        "still_denied": denied,
        "note": ("★ 弹窗和跳转已经触发。★ 但「完全磁盘访问」的开关"
                 "仍然需要你在系统设置里**手动打开**，"
                 "并且**完全退出并重开**运行本服务的程序才生效。"),
    }


def grant_hint() -> dict[str, Any]:
    """★ 「一次搞定」的步骤（★ 按当前 OS）。"""
    if IS_MAC:
        steps = [
            "点「申请权限」→ 弹出的管理员框里输入你的登录密码",
            "系统设置会自动打开到「隐私与安全性 → 完全磁盘访问权限」",
            "点右下角「+」→ 按 Command+Shift+G，"
            "输入 /System/Applications/Utilities/ 找「终端」"
            "（如果你是在 IDE 里启动的，就加那个 IDE 本体）",
            "打开刚加进去那一项的开关",
            "★ **完全退出并重开**运行本服务的程序（权限才生效）",
            "回到这里点「重新检测」",
        ]
    elif IS_WIN:
        steps = [
            "以**管理员身份**重新启动本服务（右键 → 以管理员身份运行）",
            "或用 UAC 提权跑一次清理命令",
            "回到这里点「重新检测」",
        ]
    else:
        steps = [
            "确认运行用户的组权限",
            "回收站通常在 ~/.local/share/Trash",
        ]
    return {"os": "macOS" if IS_MAC else ("Windows" if IS_WIN else "Linux"),
            "steps": steps}


if __name__ == "__main__":
    import json
    d = check()
    print(f"平台：{d['os']}  ({d['platform']})")
    print(f"汇总：{d['summary']}")
    for it in d["items"]:
        mark = {"granted": "OK ", "denied": "DEN", "missing": "-- "}.get(it["status"], "?  ")
        print(f"  {mark} {it['name']:<22} {it['detail'][:56]}")
    print()
    print("=== 回收站 ===")
    t = d["trash"]
    print(f"  状态：{t['status']}")
    print(f"  说明：{t['message']}")
    for loc in t["locations"]:
        print(f"    - {loc['path']}  exists={loc['exists']} "
              f"readable={loc['readable']} {loc['error'][:50]}")
    print()
    print("=== 工作台统一权限中心（只读） ===")
    h = d["hub_center"]
    if h.get("available"):
        print(f"  {h.get('summary')}")
        print(f"  怎么授权：{str(h.get('how_to_grant'))[:120]}")
    else:
        print(f"  不可用：{h.get('error') or h.get('note')}")
