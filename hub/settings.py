"""贾虎 AI 工作台 · 设置与资料位置。

用户关心的三件事：
  1. **资料保存在哪** —— 每个路径都可读、可改、可一键打开
  2. **设置项** —— 外观、AI、备份、启动行为
  3. **配置持久化** —— 存 hub_settings（SQLite），带默认值与校验

设计：路径配置化，但不设死——默认值由 paths.py 推导，改了立即生效。
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import db, paths

# ---------------------------------------------------------------- 设置项定义

SETTINGS_SCHEMA: list[dict[str, Any]] = [
    {
        "key": "appearance.theme",
        "label": "界面外观",
        "type": "select",
        "options": [
            {"value": "auto", "label": "跟随系统"},
            {"value": "light", "label": "浅色"},
            {"value": "dark", "label": "深色"},
        ],
        "default": "auto",
        "desc": "深色模式会随系统时间自动切换",
    },
    {
        "key": "appearance.accent",
        "label": "主题色",
        "type": "select",
        "options": [
            {"value": "green", "label": "微信绿"},
            {"value": "cyan", "label": "科技青"},
            {"value": "violet", "label": "星云紫"},
        ],
        "default": "green",
        "desc": "影响强调色与状态灯",
    },
    {
        "key": "launch.autostart",
        "label": "开机自动启动工作台",
        "type": "bool",
        "default": False,
        "desc": "登录后自动拉起工作台（仅 macOS）",
    },
    {
        "key": "launch.start_services_on_boot",
        "label": "启动时一并拉起全部服务",
        "type": "bool",
        "default": False,
        "desc": "工作台启动后自动执行「一键全启」",
    },
    {
        "key": "monitor.interval",
        "label": "状态轮询间隔",
        "type": "number",
        "options": [3, 5, 8, 15, 30],
        "default": 8,
        "unit": "秒",
        "desc": "每隔多久刷新一次服务状态",
    },
    {
        "key": "monitor.auto",
        "label": "自动轮询服务状态",
        "type": "bool",
        "default": True,
        "desc": "关闭后需手动点刷新",
    },
    {
        "key": "ai.default_provider",
        "label": "默认 AI 引擎",
        "type": "select",
        "options": [
            {"value": "lmstudio", "label": "LM Studio（本机）"},
            {"value": "auto", "label": "自动选择可用引擎"},
        ],
        "default": "lmstudio",
        "desc": "本机引擎离线可用、不上传数据",
    },
    {
        "key": "backup.keep_count",
        "label": "备份保留份数",
        "type": "number",
        "options": [3, 5, 10, 20, 50],
        "default": 10,
        "unit": "份",
        "desc": "超出后自动清理最旧的备份",
    },
    {
        "key": "backup.include_modules",
        "label": "备份包含模块源码",
        "type": "bool",
        "default": True,
        "desc": "把 modules/ 一并打进备份包",
    },
    {
        "key": "ui.card_size",
        "label": "卡片密度",
        "type": "select",
        "options": [
            {"value": "comfortable", "label": "宽松"},
            {"value": "compact", "label": "紧凑"},
        ],
        "default": "comfortable",
        "desc": "紧凑模式一屏显示更多应用",
    },
]


def get(key: str, default: Any = None) -> Any:
    """读一个设置项（带 schema 默认值）。"""
    val = db.get_setting(key, None)
    if val is not None:
        return val
    for s in SETTINGS_SCHEMA:
        if s["key"] == key:
            return s.get("default")
    return default


def set_value(key: str, value: Any) -> None:
    db.set_setting(key, value)


def all_settings() -> dict[str, Any]:
    """全部设置项（含默认值），前端直接渲染。"""
    out = {}
    for s in SETTINGS_SCHEMA:
        out[s["key"]] = get(s["key"])
    return out


def schema() -> list[dict[str, Any]]:
    return SETTINGS_SCHEMA


def validate(key: str, value: Any) -> tuple[bool, str]:
    """校验一个设置值。返回 (是否合法, 错误信息)。"""
    for s in SETTINGS_SCHEMA:
        if s["key"] != key:
            continue
        t = s["type"]
        if t == "bool":
            if not isinstance(value, bool):
                return False, "必须是开/关"
        elif t == "number":
            if value not in s.get("options", []):
                return False, f"只能取 {s.get('options')}"
        elif t == "select":
            opts = [o["value"] for o in s.get("options", [])]
            if value not in opts:
                return False, f"只能取 {opts}"
        return True, ""
    return False, f"没有这个设置项：{key}"


# ---------------------------------------------------------------- 资料位置


@dataclass
class PathInfo:
    """一个资料目录的描述。"""

    key: str
    label: str
    path: str
    desc: str
    exists: bool = False
    size_bytes: int = 0
    file_count: int = 0
    editable: bool = False
    icon: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "path": self.path,
            "desc": self.desc,
            "exists": self.exists,
            "size_bytes": self.size_bytes,
            "file_count": self.file_count,
            "editable": self.editable,
            "icon": self.icon,
        }


def _dir_size(p: Path) -> tuple[int, int]:
    """目录大小与文件数。"""
    total = 0
    count = 0
    if not p.exists():
        return 0, 0
    try:
        for root, dirs, files in os.walk(p):
            dirs[:] = [d for d in dirs if d not in
                       {".venv", "venv", "node_modules", "__pycache__", ".git"}]
            for f in files:
                fp = Path(root) / f
                try:
                    total += fp.stat().st_size
                    count += 1
                except OSError:
                    continue
    except OSError:
        pass
    return total, count


# 用户可改的路径设置（存 hub_settings）
PATH_SCHEMA: list[dict[str, Any]] = [
    {
        "key": "path.data",
        "label": "数据目录",
        "desc": "工作台数据库、事件流水、配置都存在这里",
        "default": str(paths.DATA_DIR),
        "icon": "🗄️",
    },
    {
        "key": "path.logs",
        "label": "日志目录",
        "desc": "各服务的运行日志",
        "default": str(paths.LOG_DIR),
        "icon": "📋",
    },
    {
        "key": "path.backups",
        "label": "备份目录",
        "desc": "打包的备份 zip 都放这里",
        "default": str(paths.BACKUP_DIR),
        "icon": "💾",
    },
    {
        "key": "path.modules",
        "label": "模块目录",
        "desc": "内置模块（植物养护等）的源码",
        "default": str(paths.MODULES_DIR),
        "icon": "🧩",
    },
    {
        "key": "path.modules_output",
        "label": "模块产出目录",
        "desc": "各模块生成的数据、文件默认落这里",
        "default": str(paths.DATA_DIR / "modules"),
        "icon": "📤",
    },
    {
        "key": "path.exports",
        "label": "导出目录",
        "desc": "从工作台导出的成品（报告、图片、备份）",
        "default": str(paths.ROOT / "exports"),
        "icon": "📥",
    },
]


def resolve_path(key: str) -> Path:
    """取路径（用户改过就用改的）。"""
    for s in PATH_SCHEMA:
        if s["key"] == key:
            v = db.get_setting(key, None)
            return Path(v).expanduser() if v else Path(s["default"]).expanduser()
    return paths.ROOT


def set_path(key: str, value: str) -> tuple[bool, str]:
    """改一个路径。"""
    for s in PATH_SCHEMA:
        if s["key"] != key:
            continue
        p = Path(value).expanduser()
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            return False, f"建不了目录：{e}"
        db.set_setting(key, str(p))
        db.log_event(f"{s['label']} 已改为 {p}", category="settings")
        return True, ""
    return False, f"没有这个路径项：{key}"


def path_infos() -> list[dict[str, Any]]:
    """全部资料位置的信息。"""
    out = []
    for s in PATH_SCHEMA:
        p = resolve_path(s["key"])
        size, count = _dir_size(p)
        out.append(PathInfo(
            key=s["key"],
            label=s["label"],
            path=str(p),
            desc=s["desc"],
            exists=p.exists(),
            size_bytes=size,
            file_count=count,
            editable=True,
            icon=s["icon"],
        ).to_dict())
    return out


# ---------------------------------------------------------------- 系统信息


def system_info() -> dict[str, Any]:
    """系统概况，给「关于」页用。"""
    try:
        vm = subprocess.run(["sysctl", "-n", "hw.memsize"],
                            capture_output=True, text=True, timeout=3)
        mem_total = int(vm.stdout.strip()) if vm.returncode == 0 else 0
    except Exception:
        mem_total = 0

    mem_free = 0
    try:
        vm = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=3)
        page_size = 4096
        free_pages = 0
        for line in vm.stdout.splitlines():
            if "free" in line.lower() and "pages free" in line.lower():
                free_pages = int(line.split(":")[1].strip().rstrip("."))
        mem_free = free_pages * page_size
    except Exception:
        pass

    return {
        "系统": f"{platform.system()} {platform.release()}",
        "机器": platform.machine(),
        "处理器": platform.processor() or platform.machine(),
        "内存总量": f"{mem_total // (1024**3)} GB" if mem_total else "未知",
        "内存可用": f"{mem_free // (1024**3)} GB" if mem_free else "未知",
        "Python": sys.version.split()[0],
        "工作台根目录": str(paths.ROOT),
        "工作台端口": paths.HUB_PORT,
        "当前时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def open_path(path: str) -> tuple[bool, str]:
    """在访达里打开一个路径。"""
    p = Path(path).expanduser()
    if not p.exists():
        return False, f"路径不存在：{p}"
    try:
        subprocess.Popen(["open", str(p)])
        return True, ""
    except OSError as e:
        return False, str(e)


def reveal_path(path: str) -> tuple[bool, str]:
    """★ 在系统文件管理器里显示（选中）。★ 2026-12-07 改为跨平台。

    ★ macOS → 在**访达**中显示；★ Windows → 在**我的电脑**中显示；
    ★ Linux → 用 xdg-open 打开所在目录。
    """
    p = Path(path).expanduser()
    if not p.exists():
        return False, f"路径不存在：{p}"
    from hub import platform_info as PI
    r = PI.reveal_action(str(p))
    if not r.get("ok"):
        return False, str(r.get("message") or "打开失败")
    return True, ""


def disk_usage() -> dict[str, Any]:
    """磁盘占用。"""
    try:
        usage = shutil.disk_usage(str(paths.ROOT))
        return {
            "总量": f"{usage.total // (1024**3)} GB",
            "已用": f"{usage.used // (1024**3)} GB",
            "可用": f"{usage.free // (1024**3)} GB",
            "使用率": f"{usage.used / usage.total * 100:.1f}%",
        }
    except OSError:
        return {}
