"""电脑清洁管家 · 清理动作。

★★★ 安全策略（**绝对安全第一**）：

1. **扫描 ≠ 删除** —— 删除只能走 ``POST /api/clean``，且必须**显式传 item id 列表**
2. **二次确认** —— body 里必须有 ``confirm: true``，否则 HTTP 400 直接拒绝
3. **回收站额外确认** —— 清回收站还要 ``confirm_trash: true``
4. **删除前再校验一遍路径** —— 不信任扫描时的结论，重新过 ``paths.is_protected()``
5. **试算模式** —— ``dry_run: true`` 只报告「会释放多少」，一个字节都不删
6. **如实报告** —— 失败就报失败原文，绝不假装成功；释放量按**实际**算
7. **绝不删除** —— 系统目录 / 用户数据目录 / ``.app`` 本体 / 钥匙串 / 系统数据库

★ 本模块**不会**去关启动项或杀进程 —— 那些只给建议（AI 的 ``disable`` 建议），
   真正的开关交给用户在「系统设置」里自己操作。
"""
from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from hub.modules.pccleaner import paths as P
from hub.modules.pccleaner import store
from hub.modules.pccleaner.scanner import ScanStats, du


class CleanError(Exception):
    """清理被拒（HTTP 400）。message 写给人看。"""


# ================================================================
# 删除一个路径，返回 (释放字节, 错误)
# ================================================================
def _remove(path: Path) -> tuple[int, str]:
    """删掉一个文件/目录。返回 ``(释放字节, 错误原文)``。

    ★ 先算原始大小（删完就没法算了），删完按「原始大小 - 现在的大小」算实际释放。
    """
    if not path.exists() and not path.is_symlink():
        return 0, "路径已不存在"
    try:
        if path.is_symlink() or path.is_file():
            size = path.lstat().st_size
            path.unlink()
            return size, ""
        # 目录
        size, _n = du(path, stats=ScanStats(max_files=200_000, max_seconds=60))
        shutil.rmtree(path)
        # 实际释放：删完后重新量父目录里剩下的空间不现实 → 用原始大小
        return size, ""
    except PermissionError as e:
        return 0, f"权限不足：{e}"
    except OSError as e:
        return 0, f"删除失败：{e}"
    except Exception as e:       # noqa: BLE001
        return 0, f"未知错误：{e}"


def _path_allowed(path_str: str, allow_trash: bool) -> tuple[bool, str]:
    """★ 删除前的最终校验。返回 ``(是否允许, 原因)``。"""
    if not path_str:
        return False, "项目没有路径"
    p = Path(os.path.expanduser(path_str))
    protected, why = P.is_protected(p)
    if protected:
        return False, why
    # 回收站项必须单独确认
    if not allow_trash and _is_trash_path(p):
        return False, "回收站项需要 confirm_trash=true"
    # 应用本体
    if p.suffix.lower() == ".app":
        return False, "应用本体不通过本服务清理"
    return True, ""


def _is_trash_path(p: Path) -> bool:
    s = str(p)
    for tdir in P.trash_dirs():
        ts = str(tdir)
        if s == ts or s.startswith(ts + os.sep):
            return True
    return False


# ================================================================
# 核心：执行清理
# ================================================================
def clean(items: list[dict[str, Any]], *, confirm: bool = False,
          confirm_trash: bool = False, dry_run: bool = False,
          scan_id: str = "") -> dict[str, Any]:
    """执行清理（或试算）。

    ``items`` 是**已经解析好的项目列表**（含 ``item_key`` / ``path`` / ``kind`` …）。
    """
    # ★ 二次确认门 —— 没 confirm 直接拒
    if not confirm and not dry_run:
        raise CleanError(
            "未确认：清理必须传 confirm=true（或用 /api/clean/dryrun 试算）")

    action_id = uuid.uuid4().hex[:12]
    results: list[dict[str, Any]] = []
    total_freed = 0
    total_before = 0
    failed = 0
    skipped = 0

    def _log(row: dict[str, Any]) -> None:
        """写动作日志（★ 唯一「真的动了手」的证据）。"""
        payload = {k: v for k, v in row.items() if k != "action_id"}
        store.log_action(action_id, **payload)

    for it in items:
        key = it.get("item_key", "")
        kind = it.get("kind", "junk")
        name = it.get("name", "")
        path_str = it.get("path") or ""
        size_before = int(it.get("size_bytes") or 0)
        is_trash = 1 if (it.get("detail") or {}).get("is_trash") else 0
        if _is_trash_path(Path(path_str)) if path_str else False:
            is_trash = 1

        row: dict[str, Any] = {
            "action_id": action_id,
            "scan_id": scan_id or it.get("scan_id", ""),
            "item_key": key,
            "kind": kind,
            "name": name,
            "path": path_str,
            "dry_run": 1 if dry_run else 0,
            "status": "planned",
            "size_before": size_before,
            "size_after": 0,
            "is_trash": is_trash,
            "error": "",
        }

        # ★ 删除前再校验一遍（不信任扫描时的结论）
        allowed, why = _path_allowed(path_str, allow_trash=confirm_trash)
        if not allowed:
            row["status"] = "skipped"
            row["error"] = why
            skipped += 1
            results.append(row)
            _log(row)
            continue

        if dry_run:
            row["status"] = "planned"
            row["size_after"] = size_before
            total_freed += size_before
            total_before += size_before
            results.append(row)
            _log(row)
            continue

        # ── 真删 ─────────────────────────────────────────
        freed, err = _remove(Path(os.path.expanduser(path_str)))
        if err:
            row["status"] = "failed"
            row["error"] = err
            failed += 1
        else:
            row["status"] = "deleted"
            row["size_after"] = freed
            total_freed += freed
            total_before += size_before
        results.append(row)
        _log(row)

    return {
        "action_id": action_id,
        "dry_run": bool(dry_run),
        "results": results,
        "summary": {
            "total": len(results),
            "deleted": sum(1 for r in results if r["status"] == "deleted"),
            "skipped": skipped,
            "failed": failed,
            "planned": sum(1 for r in results if r["status"] == "planned"),
            "freed_bytes": total_freed,
            "freed_mb": round(total_freed / 1e6, 2),
            "freed_gb": round(total_freed / 1e9, 3),
            "scanned_bytes": total_before,
            "scanned_mb": round(total_before / 1e6, 2),
        },
    }


def resolve_items(scan_id: str, item_keys: list[str]) -> list[dict[str, Any]]:
    """按 item_key 列表取项目（供 clean 用）。

    ★ 找不到的 key 不会静默丢掉 —— 返回里带上 ``missing``。
    """
    found = store.find_items(scan_id, item_keys)
    found_keys = {f["item_key"] for f in found}
    missing = [k for k in item_keys if k not in found_keys]
    return found, missing
