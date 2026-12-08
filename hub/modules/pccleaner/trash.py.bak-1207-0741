"""电脑清洁管家 · 回收站。

★ macOS 有两个回收站位置：
   - ``~/.Trash``（用户卷）
   - ``<各卷>/.Trashes/<uid>``（外接盘 / 其他卷）—— 必须一起扫

★ Windows 是 ``C:\\$Recycle.Bin``（每个 SID 一个子目录）。

★★ 权限现实：macOS 的 ``~/.Trash`` 受 TCC 保护，
   没有「完全磁盘访问权限」时 ``os.scandir`` 会抛 ``PermissionError``。
   → 这种情况**如实报告**（``accessible: false`` + 原因），不假装扫到了。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from hub.modules.pccleaner import paths as P
from hub.modules.pccleaner.scanner import ScanStats, du


def scan_trash(max_items: int = 500) -> dict[str, Any]:
    """扫所有回收站。返回条目清单 + 汇总。"""
    entries: list[dict[str, Any]] = []
    errors: list[str] = []
    stats = ScanStats(max_files=50_000, max_seconds=30)
    total_bytes = 0
    total_count = 0
    volumes: list[dict[str, Any]] = []

    for tdir in P.trash_dirs():
        vol: dict[str, Any] = {
            "path": str(tdir),
            "exists": tdir.exists(),
            "accessible": False,
            "item_count": 0,
            "size_bytes": 0,
            "error": "",
        }
        if not tdir.exists():
            vol["error"] = "目录不存在"
            volumes.append(vol)
            continue
        try:
            it = os.scandir(tdir)
        except (PermissionError, OSError) as e:
            vol["error"] = (
                "无法读取：macOS 的隐私保护（TCC）挡住了这个目录。"
                "给运行本服务的终端授予「完全磁盘访问权限」"
                "（系统设置 → 隐私与安全性 → 完全磁盘访问权限）后重扫即可看到内容。")
            errors.append(f"{tdir} —— 无法读取（需要「完全磁盘访问权限」）：{e}")
            volumes.append(vol)
            continue

        vol["accessible"] = True
        vol_bytes = 0
        vol_count = 0
        try:
            for entry in it:
                if stats.out_of_time():
                    break
                p = Path(entry.path)
                try:
                    if entry.is_dir(follow_symlinks=False):
                        size, nfiles = du(p, stats=stats, max_depth=2)
                    else:
                        st = entry.stat(follow_symlinks=False)
                        size, nfiles = st.st_size, 1
                except (PermissionError, OSError) as e:
                    errors.append(f"读取失败：{entry.path} —— {e}")
                    continue
                vol_bytes += size
                vol_count += 1
                if len(entries) < max_items:
                    protected, why = P.is_protected(p)
                    entries.append({
                        "kind": "trash",
                        "item_key": f"trash:{p}",
                        "name": p.name,
                        "path": str(p),
                        "size_bytes": size,
                        "file_count": nfiles,
                        "risk": "caution",
                        "category": "回收站",
                        "vendor": "",
                        "source": "user",
                        "detail": {
                            "is_trash": True,
                            "volume": str(tdir),
                            "protected": protected,
                            "protected_reason": why,
                        },
                    })
        finally:
            try:
                it.close()
            except Exception:       # noqa: BLE001
                pass

        vol["item_count"] = vol_count
        vol["size_bytes"] = vol_bytes
        vol["size_mb"] = round(vol_bytes / 1e6, 1)
        volumes.append(vol)
        total_bytes += vol_bytes
        total_count += vol_count

    entries.sort(key=lambda x: x["size_bytes"], reverse=True)
    # ★★ 2026-12-07：★ **区分「空的」和「读不到的」**。
    #   用户原话：「回收站都读取不了」→ ★ 之前前端只能看到「0 项」，
    #   分不清是回收站真的空、还是没权限看。
    #   ★ 现在 summary 里带 readable / blocked / state 三个字段。
    readable_locs = [v for v in volumes if v["accessible"]]
    blocked_locs = [v for v in volumes if not v["accessible"] and v["exists"]]
    if blocked_locs and not readable_locs:
        state = "blocked"
    elif blocked_locs:
        state = "partial"
    elif readable_locs:
        state = "ok"
    else:
        state = "missing"

    return {
        "items": entries,
        "volumes": volumes,
        "errors": errors,
        "summary": {
            "total_bytes": total_bytes,
            "total_mb": round(total_bytes / 1e6, 1),
            "total_gb": round(total_bytes / 1e9, 3),
            "item_count": total_count,
            "shown": len(entries),
            "truncated": stats.truncated,
            "truncate_reason": stats.reason,
            # ★ 三态：ok（能读）/ partial（部分读不到）/ blocked（全部读不到）
            "state": state,
            "readable": bool(readable_locs),
            "blocked": len(blocked_locs),
        },
        # ★ 提示语：前端直接显示给用户
        "prompt": _prompt(total_count, total_bytes, volumes),
    }


def _prompt(count: int, size_bytes: int, volumes: list[dict[str, Any]]) -> str:
    inaccessible = [v for v in volumes if not v["accessible"] and v["exists"]]
    if count == 0 and inaccessible:
        return ("回收站**读不到**（macOS 的隐私保护挡住了），所以现在算不出有多少、"
                "也不知道该不该清。给运行本服务的终端授予「完全磁盘访问权限」"
                "（系统设置 → 隐私与安全性 → 完全磁盘访问权限）后重扫即可。")
    if count == 0:
        return "回收站是空的，没有需要清理的东西。"
    mb = size_bytes / 1e6
    txt = f"回收站里有 {count} 项，约 {mb:.1f} MB。要清理吗？（需要单独勾选确认）"
    if inaccessible:
        txt += (f" —— 但有 {len(inaccessible)} 个回收站位置读不到"
                f"（macOS 需要「完全磁盘访问权限」），那里的内容没算进来。")
    return txt
