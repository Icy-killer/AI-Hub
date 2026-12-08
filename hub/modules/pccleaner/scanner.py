"""电脑清洁管家 · 垃圾文件扫描。

★★ 核心性能约束（用户明确要求「不能把机器拖死」）：
   1. **用 ``os.scandir`` 递归**，不用 ``os.walk``（省掉 list 全量）
   2. **文件数上限**（默认 20 万）+ **时间上限**（默认 180 秒）
      → 任一触顶就标记 ``truncated``，**如实告诉用户「结果不完整」**
   3. **懒加载**：顶层先算出来，深层只算到「够用户判断」的程度；
      真正要精确到子项时用 ``/api/apps/drill`` 单独钻取
   4. **可打断**：扫描线程检查 ``cancel_event``，用户关页面即可停

**扫描 ≠ 删除**：本模块只产出「建议清单」，一个字节都不删。
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from hub.modules.pccleaner import paths as P

# ── 扫描统计（传给回调）────────────────────────────────────
class ScanStats:
    def __init__(self, max_files: int, max_seconds: int) -> None:
        self.max_files = max_files
        self.max_seconds = max_seconds
        self.files = 0
        self.dirs = 0
        self.bytes = 0
        self.started = time.time()
        self.truncated = False
        self.reason = ""

    @property
    def elapsed(self) -> float:
        return time.time() - self.started

    def out_of_time(self) -> bool:
        if self.elapsed > self.max_seconds:
            self.truncated = True
            self.reason = f"超过时间上限 {self.max_seconds}s"
            return True
        return False

    def count_file(self) -> bool:
        self.files += 1
        if self.files > self.max_files:
            self.truncated = True
            self.reason = f"超过文件数上限 {self.max_files}"
            return True
        return False


def du(path: str | os.PathLike[str], stats: ScanStats | None = None,
       max_depth: int = 0, cancel: Callable[[], bool] | None = None,
       ) -> tuple[int, int]:
    """递归算目录体积。返回 ``(字节数, 文件数)``。

    ★ 用 ``os.scandir`` 而不是 ``os.walk``；遇到权限错误**跳过**（不抛）。
    ★ ``max_depth > 0`` 时只算到第几层（懒加载用）。
    ★ ``cancel`` 回调返回 True 就中途放弃（返回已算到的部分）。
    """
    total = 0
    count = 0
    root = Path(path)
    if not root.exists():
        return 0, 0
    if root.is_file() or root.is_symlink():
        try:
            return root.stat().st_size, 1
        except OSError:
            return 0, 0

    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        if cancel is not None and cancel():
            break
        if stats is not None and stats.out_of_time():
            break
        cur, depth = stack.pop()
        try:
            it = os.scandir(cur)
        except (PermissionError, OSError):
            continue
        try:
            for entry in it:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if stats is not None:
                            stats.dirs += 1
                        if max_depth <= 0 or depth < max_depth:
                            stack.append((Path(entry.path), depth + 1))
                        continue
                    st = entry.stat(follow_symlinks=False)
                    total += st.st_size
                    count += 1
                    if stats is not None:
                        stats.bytes += st.st_size
                        if stats.count_file():
                            return total, count
                except (PermissionError, OSError):
                    continue
        finally:
            try:
                it.close()
            except Exception:       # noqa: BLE001
                pass
    return total, count


def du_sk(path: str | os.PathLike[str]) -> tuple[int, int]:
    """用 ``du -sk`` 拿目录体积（macOS/Linux）。返回 ``(字节数, 文件数)``。

    ★ 为什么要有这个：
      - ``du -sh /Applications/*.app`` 会把**包目录**展开成子目录
        （实测 ``BaiduNetdisk_mac.app`` 会输出 ``Contents``）→ 名字会错
      - ``du -sk <单个路径>`` 只给这一层的总量，不会串到子目录
      - ``du`` 默认**不跟随 symlink**（``-h`` 不加 ``-L``），安全
    拿不到就返回 (0, 0)，调用方回退到 Python 版 ``du()``。
    """
    try:
        r = subprocess.run(
            ["du", "-sk", "--", str(path)],
            capture_output=True, text=True, timeout=120, check=False)
    except Exception:       # noqa: BLE001
        return 0, 0
    if r.returncode != 0:
        return 0, 0
    out = (r.stdout or "").strip().splitlines()
    if not out:
        return 0, 0
    parts = out[0].split("\t")
    if not parts or not parts[0].strip().isdigit():
        return 0, 0
    kb = int(parts[0].strip())
    # 文件数用 du -sk 的第二列没有 → 用 Python 侧浅层数一下
    return kb * 1024, 0


def _expand(pattern: str) -> list[Path]:
    """展开候选模式。

    支持三种形态：
      - ``/a/b/*``      → ``/a/b`` 下**第一层**目录
      - ``/a/*/Cache``  → ``/a/*`` 下每个目录里的 ``Cache`` 子目录
      - ``/a/b``（无 *）→ 就是它自己

    ★ 关键：``*`` 后面如果还有路径片段，必须把它接回去 ——
      否则 ``~/Library/Application Support/*/Cache`` 会误匹配成
      ``Application Support/CrossOver`` 整个应用数据目录（12.6 GB 的错报）。
    """
    if "*" not in pattern:
        p = Path(os.path.expanduser(pattern))
        return [p] if p.exists() else []
    head, _, tail = pattern.partition("*")
    base = Path(os.path.expanduser(head))
    if not base.is_dir():
        return []
    tail = tail.strip("/")
    out: list[Path] = []
    try:
        entries = list(base.iterdir())
    except (PermissionError, OSError):
        return []
    for e in entries:
        if not e.is_dir():
            continue
        if tail:
            candidate = e / tail
            if candidate.is_dir():
                out.append(candidate)
        else:
            out.append(e)
    return out


# ================================================================
# 垃圾候选扫描
# ================================================================
def scan_junk(stats: ScanStats, cancel: Callable[[], bool] | None = None,
              on_progress: Callable[[str, int], None] | None = None,
              ) -> tuple[list[dict[str, Any]], list[str]]:
    """扫垃圾候选点。返回 ``(项目列表, 错误列表)``。

    每个项目：``{kind:'junk', item_key, name, path, size_bytes, file_count,
    risk, category, source, detail}``
    """
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    cands = P.JUNK_CANDIDATES
    total = len(cands)
    for idx, cand in enumerate(cands):
        if cancel is not None and cancel():
            break
        if on_progress:
            on_progress(f"扫描 {cand['category']}", int(idx * 90 / max(1, total)))
        for target in _expand(cand["pattern"]):
            if cancel is not None and cancel():
                break
            if stats.out_of_time():
                break
            # ★ 扫描时用 for_delete=False（只看目录级保护）；
            #   **删除时 cleaner 会用 for_delete=True 重新校验**（含扩展名/文件名）
            protected, why = P.is_protected(target, for_delete=False)
            if protected:
                errors.append(f"跳过（受保护）：{target} —— {why}")
                continue
            try:
                size, nfiles = du(target, stats=stats, cancel=cancel)
            except (PermissionError, OSError) as e:
                errors.append(f"读取失败：{target} —— {e}")
                continue
            if size <= 0:
                continue
            key = f"junk:{cand['category']}:{target}"
            items.append({
                "kind": "junk",
                "item_key": key,
                "name": target.name or str(target),
                "path": str(target),
                "size_bytes": size,
                "file_count": nfiles,
                "risk": cand["risk"],
                "category": cand["category"],
                "source": "vendor",
                "detail": {
                    "pattern": cand["pattern"],
                    "is_trash": cand["category"] == "回收站",
                    "app": target.name,
                },
            })
    return items, errors


# ================================================================
# 临时目录里的陈旧文件（> N 天）
# ================================================================
OLD_FILE_DAYS = 7


def scan_old_temp(stats: ScanStats, days: int = OLD_FILE_DAYS,
                  cancel: Callable[[], bool] | None = None,
                  ) -> tuple[list[dict[str, Any]], list[str]]:
    """``/tmp`` 等目录里超过 N 天的文件。

    ★★ **逐个文件**出项（不是一个「整个 /tmp」的笼统项）——
      否则用户勾选「清理 /tmp」就会把整个临时目录删掉。
      目录本身**永远保留**，只删里面过期的那几个文件。
    """
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    cutoff = time.time() - days * 86400
    for tdir in P.temp_dirs():
        if cancel is not None and cancel():
            break
        if not tdir.is_dir():
            continue
        protected, why = P.is_protected(tdir, for_delete=False)
        if protected:
            errors.append(f"跳过（受保护）：{tdir} —— {why}")
            continue
        try:
            it = os.scandir(tdir)
        except (PermissionError, OSError) as e:
            errors.append(f"读取失败：{tdir} —— {e}")
            continue
        try:
            for entry in it:
                if cancel is not None and cancel():
                    break
                if stats.out_of_time():
                    break
                try:
                    st = entry.stat(follow_symlinks=False)
                except (PermissionError, OSError):
                    continue
                if st.st_mtime >= cutoff:
                    continue
                if entry.is_dir(follow_symlinks=False):
                    # 目录：只算一层子项的 mtime，目录本身不删
                    continue
                # ★ 单个过期文件
                if stats is not None:
                    stats.bytes += st.st_size
                    if stats.count_file():
                        break
                p = Path(entry.path)
                items.append({
                    "kind": "junk",
                    "item_key": f"junk:临时文件(>{days}天):{p}",
                    "name": p.name,
                    "path": str(p),
                    "size_bytes": st.st_size,
                    "file_count": 1,
                    "risk": "safe",
                    "category": f"临时文件(>{days}天)",
                    "source": "system",
                    "detail": {
                        "days": days,
                        "base": str(tdir),
                        "mtime": st.st_mtime,
                        "note": "临时目录里的过期单个文件（目录本身保留）",
                    },
                })
        finally:
            try:
                it.close()
            except Exception:       # noqa: BLE001
                pass
    return items, errors


# ================================================================
# 预览模式（★ 只扫顶层，几秒出）
# ================================================================
def scan_preview() -> dict[str, Any]:
    """快速预览：**只看顶层目录**，不深扫。

    用来让前端几秒内就能出「大概有多少垃圾」的结论，
    全量精度交给后台全量扫描。
    """
    t0 = time.time()
    stats = ScanStats(max_files=20_000, max_seconds=P.MAX_SECONDS_PREVIEW)
    items: list[dict[str, Any]] = []
    errors: list[str] = []

    # 1. 垃圾候选（只算顶层目录的大小 —— depth=1，不进子目录）
    for cand in P.JUNK_CANDIDATES:
        if stats.out_of_time():
            break
        base = cand["pattern"].split("*")[0].rstrip("/")
        bp = Path(os.path.expanduser(base))
        if not bp.exists():
            continue
        protected, why = P.is_protected(bp, for_delete=False)
        if protected:
            errors.append(f"跳过（受保护）：{bp} —— {why}")
            continue
        # 顶层只算自己这一层（depth=1 → 只列直接子项，不递归）
        size, nfiles = du(bp, stats=stats, max_depth=1)
        if size <= 0:
            continue
        items.append({
            "kind": "junk",
            "item_key": f"preview:{cand['category']}:{bp}",
            "name": bp.name,
            "path": str(bp),
            "size_bytes": size,
            "file_count": nfiles,
            "risk": cand["risk"],
            "category": cand["category"],
            "source": "vendor",
            "detail": {"preview": True, "pattern": cand["pattern"]},
        })

    # 2. 用户一级目录体积（懒加载：只看一层，不深扫）
    for d in P.user_top_dirs():
        if stats.out_of_time():
            break
        protected, _why = P.is_protected(d)
        size, nfiles = du(d, stats=stats, max_depth=1)
        if size <= 0:
            continue
        items.append({
            "kind": "folder",
            "item_key": f"preview:folder:{d}",
            "name": d.name,
            "path": str(d),
            "size_bytes": size,
            "file_count": nfiles,
            "risk": "protected" if protected else "manual",
            "category": "用户目录",
            "source": "user",
            "detail": {"preview": True, "protected": protected},
        })

    junk_bytes = sum(i["size_bytes"] for i in items if i["kind"] == "junk")
    return {
        "items": items,
        "errors": errors,
        "elapsed": round(time.time() - t0, 2),
        "truncated": stats.truncated,
        "truncate_reason": stats.reason,
        "summary": {
            "junk_bytes": junk_bytes,
            "junk_gb": round(junk_bytes / 1e9, 3),
            "junk_items": sum(1 for i in items if i["kind"] == "junk"),
        },
    }
