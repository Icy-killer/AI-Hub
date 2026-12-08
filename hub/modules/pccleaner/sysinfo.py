"""电脑清洁管家 · 系统信息 / 磁盘 / 电源模式。

**跨平台**：
  - macOS：标准库 + ``subprocess`` 调系统命令（``sw_vers`` / ``df`` / ``pmset`` / ``sysctl``）
  - Windows：优先 ``psutil``；装不上就**优雅降级**并如实报告降级原因
  - Linux：``/proc`` + ``df``

★★ 「性能模式」的判断原则：**如实报告，不编**。
   - Windows 有电源计划（高性能 / 平衡 / 节能）→ 能明确回答
   - macOS **没有** Windows 式性能模式开关 → 如实说「macOS 无此开关」，
     但给出真实可查的替代指标：低电量模式（powermode）、插电/电池状态、热压力
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from typing import Any

from hub.modules.pccleaner import paths as P

# ── psutil 可选（Windows 分支用；装不上就降级）──────────────
try:
    import psutil            # type: ignore
    PSUTIL_OK = True
    PSUTIL_ERR = ""
except Exception as _e:      # noqa: BLE001
    psutil = None            # type: ignore
    PSUTIL_OK = False
    PSUTIL_ERR = str(_e)


def _run(cmd: list[str], timeout: float = 10.0) -> str:
    """跑一条命令，失败返回空串（不抛）。"""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, check=False)
        return (r.stdout or "") + (r.stderr or "")
    except Exception:           # noqa: BLE001
        return ""


# ================================================================
# 1. 系统信息
# ================================================================
def os_info() -> dict[str, Any]:
    """操作系统 / 硬件信息。"""
    system = platform.system()
    info: dict[str, Any] = {
        "system": system,
        "os_name": {"Darwin": "macOS", "Windows": "Windows"}.get(system, system),
        "os_version": platform.release(),
        "arch": platform.machine(),
        "hostname": platform.node(),
        "python": sys.version.split()[0],
        "psutil_available": PSUTIL_OK,
    }

    if system == "Darwin":
        out = _run(["sw_vers"])
        vals: dict[str, str] = {}
        for line in out.splitlines():
            if ":" in line:
                k, _, v = line.partition(":")
                vals[k.strip()] = v.strip()
        info["os_version"] = vals.get("ProductVersion", platform.release())
        info["os_build"] = vals.get("BuildVersion", "")
        info["product_name"] = vals.get("ProductName", "macOS")
        # CPU 型号
        cpu = _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip()
        if cpu:
            info["cpu"] = cpu
        # 核心数
        ncpu = os.cpu_count()
        if ncpu:
            info["cpu_cores"] = ncpu
        # 内存
        if PSUTIL_OK:
            try:
                vm = psutil.virtual_memory()
                info["memory_total"] = int(vm.total)
                info["memory_used"] = int(vm.used)
                info["memory_percent"] = float(vm.percent)
            except Exception:      # noqa: BLE001
                pass
    elif system == "Windows":
        try:
            info["os_version"] = platform.win32_ver()[1]
            info["os_build"] = platform.win32_ver()[2]
        except Exception:          # noqa: BLE001
            pass
        if PSUTIL_OK:
            try:
                vm = psutil.virtual_memory()
                info["memory_total"] = int(vm.total)
                info["memory_used"] = int(vm.used)
                info["memory_percent"] = float(vm.percent)
                info["cpu_cores"] = psutil.cpu_count()
            except Exception:      # noqa: BLE001
                pass
    else:
        # Linux：读 /proc/meminfo
        try:
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("MemTotal:"):
                        info["memory_total"] = int(line.split()[1]) * 1024
                        break
        except OSError:
            pass

    if "memory_total" not in info and PSUTIL_OK:
        pass
    return info


# ================================================================
# 2. 磁盘
# ================================================================
def disk_info() -> list[dict[str, Any]]:
    """各挂载点的磁盘用量。"""
    out: list[dict[str, Any]] = []
    if P.IS_WINDOWS:
        try:
            import psutil            # type: ignore
            for part in psutil.disk_partitions(all=False):
                try:
                    u = psutil.disk_usage(part.mountpoint)
                    out.append(_disk_row(part.mountpoint, u.total, u.used, u.free))
                except (PermissionError, OSError):
                    continue
            return out
        except Exception:          # noqa: BLE001
            pass

    # 通用：shutil.disk_usage（覆盖 macOS / Linux）
    seen: set[str] = set()
    for mount in ("/", P.HOME):
        try:
            u = shutil.disk_usage(mount)
        except OSError:
            continue
        if mount in seen:
            continue
        seen.add(mount)
        row = _disk_row(mount, u.total, u.used, u.free)
        if P.IS_MAC:
            row["device"] = _root_device()
        out.append(row)
    return out


def _disk_row(mount: str, total: int, used: int, free: int) -> dict[str, Any]:
    return {
        "mount": mount,
        "total": int(total),
        "used": int(used),
        "free": int(free),
        "used_percent": round(used * 100.0 / total, 1) if total else 0.0,
        "total_gb": round(total / 1e9, 2),
        "used_gb": round(used / 1e9, 2),
        "free_gb": round(free / 1e9, 2),
    }


def _root_device() -> str:
    """根卷对应的设备名（macOS 上 df 显示 /dev/disk3s1s1）。"""
    out = _run(["df", "-h", "/"])
    for line in out.splitlines():
        parts = line.split()
        if parts and parts[0].startswith("/dev/"):
            return parts[0]
    return ""


# ================================================================
# 3. 电源
# ================================================================
def power_info() -> dict[str, Any]:
    """电源 / 性能模式信息。

    返回里一定含 ``power_mode``（Windows 的电源计划名 / macOS 的 powermode 数值），
    以及 ``performance_mode``（**如实**的性能模式结论 + 依据）。
    """
    if P.IS_MAC:
        return _power_mac()
    if P.IS_WINDOWS:
        return _power_windows()
    return _power_linux()


def _power_mac() -> dict[str, Any]:
    out: dict[str, Any] = {
        "platform": "macOS",
        "has_performance_mode_switch": False,
        "performance_mode": None,
        "power_mode": None,
        "notes": [],
    }

    custom = _run(["pmset", "-g", "custom"])
    batt = _run(["pmset", "-g", "batt"])
    therm = _run(["pmset", "-g", "therm"])

    # ── 解析 pmset -g custom ──────────────────────────────
    # 格式（实测 macOS 27.3）：
    #   Battery Power:            ← 段头，无缩进，末尾有冒号
    #    Sleep On Power Button 1  ← 缩进 1 空格，**冒号可选**
    #    powermode            0   ← 键 + 空白 + 值
    sections: dict[str, dict[str, str]] = {}
    current = ""
    for raw in custom.splitlines():
        if not raw.strip():
            continue
        line = raw.rstrip()
        if not line.startswith(" "):
            # 段头
            current = line.strip().rstrip(":")
            sections.setdefault(current, {})
            continue
        if not current:
            continue
        body = line.strip()
        if ":" in body:
            k, _, v = body.partition(":")
            k, v = k.strip(), v.strip()
        else:
            # 无冒号 → 键 + 空白 + 值（powermode / standby / sleep 都是这种）
            parts = body.split(None, 1)
            if len(parts) != 2:
                continue
            k, v = parts[0].strip(), parts[1].strip()
        if not k:
            continue
        # 同一段里重复的键 → 后出现的覆盖（pmset 只会给一次）
        sections[current][k] = v

    out["sections"] = sections

    # powermode：0 = 正常（关闭低电量模式），1 = 低电量模式
    powermode: int | None = None
    for name, kv in sections.items():
        if "powermode" in kv:
            try:
                v = int(kv["powermode"])
            except (TypeError, ValueError):
                continue
            # 插电时 macOS 报 2（高性能/完全功率），电池时 0 或 1
            if "AC Power" in name:
                out["ac_powermode"] = v
                out["power_mode"] = v
            elif "Battery" in name:
                out["battery_powermode"] = v
                if out["power_mode"] is None:
                    out["power_mode"] = v
            else:
                out.setdefault("power_mode", v)
    if powermode is None:
        powermode = out.get("power_mode")

    out["low_power_mode"] = (out.get("battery_powermode") == 1)
    out["hibernatemode"] = _first_section_value(sections, "hibernatemode")
    out["standby"] = _first_section_value(sections, "standby")
    out["sleep"] = _first_section_value(sections, "sleep")
    out["powernap"] = _first_section_value(sections, "powernap")

    # ── 电池状态 ──────────────────────────────────────────
    for line in batt.splitlines():
        s = line.strip()
        if s.startswith("-InternalBattery"):
            # 格式：-InternalBattery-0 (id=...)	77%; charging; 1:32 remaining present: true
            parts = s.split("\t")
            if len(parts) >= 2:
                pct = parts[1].strip().split(";")[0].strip()
                out["battery_percent"] = pct
                out["battery_state"] = parts[1].strip()
            out["battery_raw"] = s
            low = s.lower()
            if "discharging" in low:
                out["charging"] = False
            elif "charging" in low:
                out["charging"] = True
            if "finished charging" in low:
                out["charging"] = True
    if "Now drawing from" in batt:
        out["power_source"] = batt.split("Now drawing from", 1)[1].strip().split("\n")[0]
    else:
        out["power_source"] = "AC Power" if "AC Power" in sections else "未知"

    # ── 热压力 ────────────────────────────────────────────
    thermal: list[str] = []
    for line in therm.splitlines():
        s = line.strip()
        if s and not s.lower().startswith("note:"):
            thermal.append(s)
    out["thermal"] = thermal
    out["thermal_ok"] = not thermal

    # ── ★ 如实的「性能模式」结论 ──────────────────────────
    notes = out["notes"]
    notes.append("macOS 没有 Windows 那种「性能模式」开关 —— 系统设置里不存在这个选项。")
    if out.get("battery_powermode") == 1:
        notes.append("⚠️ 电池模式下 powermode=1 —— 低电量模式是**开着**的（会限制后台活动）。")
    elif out.get("battery_powermode") == 0:
        notes.append("电池模式 powermode=0 —— 低电量模式没开，性能不受限。")
    if out.get("ac_powermode") == 2:
        notes.append("插电模式 powermode=2 —— 满血运行（允许更高性能）。")
    if out.get("thermal_ok"):
        notes.append("没有热压力告警（pmset -g therm 无记录）。")
    else:
        notes.append("⚠️ 存在热压力告警：" + "；".join(thermal))
    if out.get("power_source"):
        notes.append(f"当前电源：{out['power_source']}")

    out["performance_note"] = " ".join(notes)
    # 「性能模式」这一栏给用户看的结论
    if out.get("thermal_ok") and out.get("battery_powermode") != 1:
        out["performance_mode"] = "正常（无性能模式开关，低电量模式未开，无热压力）"
    elif out.get("battery_powermode") == 1:
        out["performance_mode"] = "受限（低电量模式开启）"
    else:
        out["performance_mode"] = "有热压力告警"
    out["raw_custom"] = custom
    out["raw_batt"] = batt
    return out


def _first_section_value(sections: dict[str, dict[str, str]], key: str):
    for _name, kv in sections.items():
        if key in kv:
            return kv[key]
    return None


def _power_windows() -> dict[str, Any]:
    out: dict[str, Any] = {
        "platform": "Windows",
        "has_performance_mode_switch": True,
        "performance_mode": None,
        "power_mode": None,
        "notes": [],
    }
    # 电源计划：powercfg /list
    raw = _run(["powercfg", "/list"])
    out["powercfg_raw"] = raw
    plans: list[str] = []
    for line in raw.splitlines():
        s = line.strip()
        if s and ("GUID" in s or "平衡" in s or "高性能" in s or "节能" in s):
            plans.append(s)
    out["power_plans"] = plans
    for p in plans:
        if "高性能" in p:
            out["performance_mode"] = "高性能"
            break
        if "节能" in p:
            out["performance_mode"] = "节能"
            break
        if "平衡" in p:
            out["performance_mode"] = "平衡"
    out["power_mode"] = out["performance_mode"]
    if not out["performance_mode"]:
        out["notes"].append("powercfg 没解析出电源计划名称。")
    else:
        out["notes"].append(f"当前电源计划：{out['performance_mode']}")

    if PSUTIL_OK:
        try:
            b = psutil.sensors_battery()      # type: ignore
            if b is not None:
                out["battery_percent"] = round(b.percent, 1)
                out["charging"] = bool(b.secs_left and b.secs_left > 0 or
                                       (b.power_plugged if hasattr(b, "power_plugged") else False))
        except Exception:      # noqa: BLE001
            pass
    else:
        out["notes"].append(f"psutil 不可用（{PSUTIL_ERR}）—— 电池/进程信息降级。")
    return out


def _power_linux() -> dict[str, Any]:
    out: dict[str, Any] = {
        "platform": "Linux",
        "has_performance_mode_switch": False,
        "performance_mode": None,
        "power_mode": None,
        "notes": [],
    }
    raw = _run(["cat", "/sys/class/power_supply/AC*/online"])
    out["ac_online_raw"] = raw
    try:
        with open("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor",
                  encoding="utf-8") as f:
            out["governor"] = f.read().strip()
    except OSError:
        out["governor"] = None
    out["performance_mode"] = f"CPU 调频策略：{out['governor'] or '未知'}"
    out["power_mode"] = out["governor"]
    return out


# ================================================================
# 4. 汇总
# ================================================================
def snapshot() -> dict[str, Any]:
    """一次性拿到系统信息 + 磁盘 + 电源。"""
    return {
        "os": os_info(),
        "disks": disk_info(),
        "power": power_info(),
    }
