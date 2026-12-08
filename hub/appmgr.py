"""贾虎 AI 工作台 · 应用的移除与恢复。

**唯一真源仍是 `registry.yaml`。**

分层说明：
  - ``hub/registry.py`` 提供**底层能力**：`Registry.remove()` / `Registry.restore()`
    （按行切块改文件，保留注释和排版）。这一层只管「注册表文件怎么改」。
  - **本模块（appmgr）管业务语义**：停服务、删磁盘文件（purge）、
    备份被移除的条目供撤销用、写事件。

**默认不删磁盘文件。** 真要删必须显式 ``purge=True``，由调用方（API 层）
做二次确认 —— 后端不替用户做这个决定。

磁盘文件的删除有**硬性护栏**：只允许删工作台自己目录下的东西，
或用户明确指定的路径；路径为空 / 是根目录 / 是工作台根目录 → 拒绝。
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import paths
from .registry import AppSpec, Registry, RegistryError, load

# 被移除条目的备份文件：撤销 + 兜底恢复都靠它
REMOVED_STORE = paths.DATA_DIR / "removed-apps.json"


class RemoveError(Exception):
    """移除/恢复失败。message 要能直接给用户看。"""


@dataclass
class RemoveResult:
    """移除结果。"""

    app_id: str
    name: str
    path: str
    stopped: bool = False        # 是否真的停掉了服务
    stop_message: str = ""
    purged: bool = False         # 是否删了磁盘文件
    purge_message: str = ""
    registry_path: str = ""
    restorable: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": True,
            "id": self.app_id,
            "name": self.name,
            "path": self.path,
            "stopped": self.stopped,
            "stop_message": self.stop_message,
            "purged": self.purged,
            "purge_message": self.purge_message,
            "registry_path": self.registry_path,
            "restorable": self.restorable,
            "message": self.summary(),
        }

    def summary(self) -> str:
        """一句话说清「做了什么、文件还在哪」。"""
        if self.purged:
            return f"已从工作台移除，并删除了磁盘文件（{self.path}）"
        if self.path:
            return f"已从工作台移除，磁盘文件保留在 {self.path}"
        return "已从工作台移除"


# ---------------------------------------------------------------- 备份存储

def _load_store() -> dict[str, dict[str, Any]]:
    if not REMOVED_STORE.exists():
        return {}
    try:
        data = json.loads(REMOVED_STORE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _save_store(store: dict[str, dict[str, Any]]) -> None:
    REMOVED_STORE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(REMOVED_STORE.parent), prefix=".rm-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(store, ensure_ascii=False, indent=2) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, REMOVED_STORE)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _entry_to_dict(entry: dict[str, Any]) -> dict[str, Any]:
    """把 YAML 里的一条应用转成可 JSON 化的字典。"""
    return json.loads(json.dumps(entry, ensure_ascii=False, default=str))


# ---------------------------------------------------------------- 磁盘删除护栏

def _purge_guard(spec: AppSpec) -> None:
    """删磁盘前的硬护栏：拦掉明显不能删的路径。

    拦住这几种：
      - 没配 path
      - 路径是根目录 / 家目录 / 工作台根目录
      - 路径不在工作台目录里、也不在 /Applications 下
        （工作台的模块都在 hub/modules/ 下；桌面应用在 /Applications）
    """
    raw = (spec.path or "").strip()
    if not raw:
        raise RemoveError("这个应用没有配置磁盘路径，不删")

    p = Path(raw).expanduser()
    try:
        resolved = p.resolve()
    except OSError:
        resolved = p

    if resolved == Path("/"):
        raise RemoveError("拒绝删除根目录")

    home = Path.home().resolve()
    if resolved == home:
        raise RemoveError("拒绝删除家目录")

    root = paths.ROOT.resolve()
    if resolved == root:
        raise RemoveError("拒绝删除工作台根目录")

    allowed_prefixes = [root, Path("/Applications").resolve()]
    if not any(str(resolved).startswith(str(pre)) for pre in allowed_prefixes):
        raise RemoveError(
            f"拒绝删除工作台和「应用程序」以外的路径：{resolved}"
        )


def _purge_disk(spec: AppSpec) -> tuple[bool, str]:
    """真删磁盘文件。返回 ``(是否删成功, 说明)``。"""
    _purge_guard(spec)
    target = spec.abs_path
    if target is None:
        return False, "没有磁盘路径"
    if not target.exists():
        return False, f"磁盘上已经没有 {target} 了"
    try:
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
    except OSError as e:
        return False, f"删磁盘文件失败：{e}"
    return True, f"已删除 {target}"


# ---------------------------------------------------------------- 对外接口

def remove_app(
    app_id: str,
    *,
    reg: Registry | None = None,
    purge: bool = False,
) -> RemoveResult:
    """把应用从注册表里摘掉。

    Args:
        app_id: 要移除的应用 id
        reg: 已加载的注册表（不给就自己加载）
        purge: True 才真删磁盘文件。默认 False —— 只摘注册表，文件留着。

    调用方（server.py）负责**先停服务**，本函数只管注册表和磁盘。
    """
    reg = reg or load()
    spec = reg.by_id(app_id)
    if spec is None:
        raise RemoveError(f"没有这个应用：{app_id}")

    # 备份原条目（撤销用），同时存一份到 JSON 兜底档
    entry = dict(spec.raw) if spec.raw else {}
    store = _load_store()
    store[app_id] = {
        "entry": _entry_to_dict(entry),
        "name": spec.name,
        "path": spec.path,
        "removed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    _save_store(store)

    # 底层：从注册表文件里摘掉（registry.py 负责保住注释和排版）
    try:
        removed = reg.remove(app_id)
    except RegistryError as e:
        raise RemoveError(f"移除失败：{e}") from e
    if removed is None:
        raise RemoveError(f"没有这个应用：{app_id}")

    # 磁盘文件处理
    purged = False
    purge_message = ""
    if purge:
        try:
            purged, purge_message = _purge_disk(spec)
        except RemoveError as e:
            # 护栏拦下了：注册表已移除，但文件没删 —— 说清楚
            purge_message = str(e)
    else:
        target = spec.abs_path
        if target is not None and target.exists():
            purge_message = f"磁盘文件保留在 {target}"
        elif target is not None:
            purge_message = f"磁盘上本来就没有 {target} 了"

    return RemoveResult(
        app_id=app_id,
        name=spec.name,
        path=spec.path,
        purged=purged,
        purge_message=purge_message,
        registry_path=str(reg.source_file),
        restorable=not purged,
    )


def restore_app(app_id: str, *, reg: Registry | None = None) -> dict[str, Any]:
    """把移除掉的应用放回注册表（撤销）。

    用内存/磁盘兜底档里存的**原始条目字典**恢复。
    """
    reg = reg or load()
    if reg.by_id(app_id) is not None:
        raise RemoveError(f"「{app_id}」已经在注册表里了，不用恢复")

    store = _load_store()
    rec = store.get(app_id)
    if not rec:
        raise RemoveError(
            f"找不到「{app_id}」的卸载备份，无法撤销。"
            f"可以手工改 {reg.source_file} 加回去。"
        )

    entry = rec.get("entry") or {}
    if not entry:
        raise RemoveError(f"「{app_id}」的卸载备份是空的，无法撤销")

    try:
        ok = reg.restore(entry)
    except RegistryError as e:
        raise RemoveError(f"恢复失败：{e}") from e
    if not ok:
        raise RemoveError(f"「{app_id}」已经在注册表里了，不用恢复")

    # 从备份档里摘掉
    store.pop(app_id, None)
    _save_store(store)

    return {
        "ok": True,
        "id": app_id,
        "name": rec.get("name") or entry.get("name") or app_id,
        "restored": True,
        "message": f"已把「{rec.get('name') or app_id}」放回工作台",
    }


def list_removed() -> list[dict[str, Any]]:
    """列出可恢复的已移除应用（设置页可以显示「最近移除」）。"""
    return [
        {
            "id": k,
            "name": v.get("name") or k,
            "path": v.get("path") or "",
            "removed_at": v.get("removed_at") or "",
        }
        for k, v in _load_store().items()
    ]
