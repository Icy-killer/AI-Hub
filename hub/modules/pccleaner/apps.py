"""电脑清洁管家 · 已安装软件 / 文件夹体积排序 + 钻取。

用户明确要求：「**全量读取电脑之后，把文件、软件、文件夹等按大到小排序**」。

★★ 性能策略：
   - ``/Applications`` 下每个 ``.app`` **只算一次**体积（``du`` 一层即可拿到总量）
   - 大目录用「先看顶层，再按需钻取」——``/api/apps/drill?path=`` 才深入
   - 全部受 ``ScanStats`` 的文件数/时间上限保护
"""
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Callable

from hub.modules.pccleaner import paths as P
from hub.modules.pccleaner.scanner import ScanStats, du, du_sk


def _app_size(app: Path, stats: ScanStats,
              cancel: Callable[[], bool] | None = None) -> tuple[int, int]:
    """应用体积。

    ★ 优先用 ``du -sk``（快、准、不跟随 symlink、不把包目录展开成子目录），
      失败或超时回退到 Python 版 ``du()``。
    """
    size, _n = du_sk(app)
    if size > 0:
        return size, 0
    return du(app, stats=stats, cancel=cancel)


def _app_name(path: Path) -> str:
    n = path.name
    if n.endswith(".app"):
        n = n[:-4]
    return n


def _app_version(path: Path) -> str:
    """从 Info.plist 读版本号（读不到就空）。"""
    plist = path / "Contents" / "Info.plist"
    try:
        if plist.is_file():
            import plistlib
            with open(plist, "rb") as f:
                data = plistlib.load(f)
            v = data.get("CFBundleShortVersionString") or data.get("CFBundleVersion")
            if v:
                return str(v)
    except Exception:       # noqa: BLE001
        pass
    return ""


def _vendor_of(name: str) -> str:
    """从应用名猜厂商（给 AI 判断用）。"""
    table = {
        "WPS": "金山", "wpsoffice": "金山", "TencentDocs": "腾讯",
        "Tencent": "腾讯", "QQ": "腾讯", "WeChat": "腾讯", "Lark": "字节跳动",
        "Feishu": "字节跳动", "Chrome": "Google", "Google": "Google",
        "Edge": "微软", "BaiduNetdisk": "百度", "WorkBuddy": "WorkBuddy",
        "DeepSeek": "DeepSeek", "LM Studio": "LM Studio", "CrossOver": "CodeWeavers",
        "TencentMeeting": "腾讯", "Safari": "苹果", "Firefox": "Mozilla",
        "Spotify": "Spotify", "Sublime": "Sublime", "Xcode": "苹果",
        "Docker": "Docker", "Visual Studio Code": "微软",
    }
    for k, v in table.items():
        if k.lower() in name.lower():
            return v
    return "未知"


def scan_apps(stats: ScanStats, cancel: Callable[[], bool] | None = None,
              on_progress: Callable[[str, int], None] | None = None,
              ) -> tuple[list[dict[str, Any]], list[str]]:
    """扫已安装应用，按体积从大到小。"""
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    dirs = P.app_dirs()
    total_dirs = max(1, len(dirs))
    for di, adir in enumerate(dirs):
        if cancel is not None and cancel():
            break
        if on_progress:
            on_progress(f"统计应用体积 {adir}", int(di * 70 / total_dirs))
        try:
            entries = sorted(os.scandir(adir), key=lambda e: e.name)
        except (PermissionError, OSError) as e:
            errors.append(f"读取失败：{adir} —— {e}")
            continue
        for entry in entries:
            if cancel is not None and cancel():
                break
            if stats.out_of_time():
                break
            p = Path(entry.path)
            if not entry.name.endswith(".app"):
                continue
            # ★ 应用本体是受保护的（删应用不是「清洁」）
            #   ★ 这里用 for_delete=False：**只读清单**要能列出 /Applications 下的应用体积，
            #   但 risk 依然标成 protected（意味着「不能通过本服务删除」）。
            protected, why = P.is_protected(p, for_delete=False)
            if protected:
                why = "应用目录受保护（不提供清理）"
            size, nfiles = _app_size(p, stats, cancel)
            if size <= 0:
                continue
            # ★ 名字取顶层 bundle 名（不要出现 "Contents" 这种子目录名）
            name = _app_name(p)
            if not name or name == "Contents":
                name = entry.name
            items.append({
                "kind": "app",
                "item_key": f"app:{p}",
                "name": name,
                "path": str(p),
                "size_bytes": size,
                "file_count": nfiles,
                "risk": "protected",
                "category": "已安装应用",
                "vendor": _vendor_of(name),
                "source": "vendor",
                "detail": {
                    "version": _app_version(p),
                    "bundle_id": _bundle_id(p),
                    "protected_reason": why,
                    "note": "应用本体不提供清理（要删请手动移出 Applications）",
                },
            })
    items.sort(key=lambda x: x["size_bytes"], reverse=True)
    return items, errors


def _bundle_id(app: Path) -> str:
    plist = app / "Contents" / "Info.plist"
    try:
        if plist.is_file():
            import plistlib
            with open(plist, "rb") as f:
                data = plistlib.load(f)
            return str(data.get("CFBundleIdentifier") or "")
    except Exception:       # noqa: BLE001
        pass
    return ""


def scan_user_dirs(stats: ScanStats, cancel: Callable[[], bool] | None = None,
                   on_progress: Callable[[str, int], None] | None = None,
                   ) -> tuple[list[dict[str, Any]], list[str]]:
    """用户目录下一级的体积（Downloads / Movies / Pictures …）。"""
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    dirs = P.user_top_dirs()
    total = max(1, len(dirs))
    for di, d in enumerate(dirs):
        if cancel is not None and cancel():
            break
        if on_progress:
            on_progress(f"统计 {d.name}", int(di * 80 / total))
        if not d.is_dir():
            continue
        protected, why = P.is_protected(d)
        size, nfiles = du(d, stats=stats, cancel=cancel)
        if size <= 0:
            continue
        items.append({
            "kind": "folder",
            "item_key": f"folder:{d}",
            "name": d.name,
            "path": str(d),
            "size_bytes": size,
            "file_count": nfiles,
            "risk": "protected" if protected else "manual",
            "category": "用户目录",
            "vendor": "",
            "source": "user",
            "detail": {"protected": protected, "protected_reason": why},
        })
    items.sort(key=lambda x: x["size_bytes"], reverse=True)
    return items, errors


def scan_big_files(stats: ScanStats, min_mb: int = P.BIGFILE_MIN_MB,
                   cancel: Callable[[], bool] | None = None,
                   on_progress: Callable[[str, int], None] | None = None,
                   ) -> tuple[list[dict[str, Any]], list[str]]:
    """大文件清单（> min_mb）。扫用户目录 + /Applications + /tmp。"""
    items: list[dict[str, Any]] = []
    errors: list[str] = []
    threshold = min_mb * 1024 * 1024
    roots: list[Path] = []
    for d in P.user_top_dirs():
        if d.name not in ("Library",):     # Library 太大，单独用缓存扫
            roots.append(d)
    roots.extend(P.app_dirs())
    roots.extend([Path("/tmp")])
    total = max(1, len(roots))
    for ri, root in enumerate(roots):
        if cancel is not None and cancel():
            break
        if stats.out_of_time():
            break
        if on_progress:
            on_progress(f"找大文件：{root.name}", int(ri * 90 / total))
        if not root.is_dir():
            continue
        stack: list[Path] = [root]
        while stack:
            if cancel is not None and cancel():
                break
            if stats.out_of_time():
                break
            cur = stack.pop()
            try:
                it = os.scandir(cur)
            except (PermissionError, OSError):
                continue
            try:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                            continue
                        st = entry.stat(follow_symlinks=False)
                        if st.st_size < threshold:
                            continue
                        if stats is not None:
                            stats.count_file()
                        p = Path(entry.path)
                        protected, why = P.is_protected(p)
                        items.append({
                            "kind": "bigfile",
                            "item_key": f"bigfile:{p}",
                            "name": p.name,
                            "path": str(p),
                            "size_bytes": st.st_size,
                            "file_count": 1,
                            "risk": "protected" if protected else "manual",
                            "category": "大文件",
                            "vendor": "",
                            "source": "user",
                            "detail": {
                                "mtime": st.st_mtime,
                                "protected": protected,
                                "protected_reason": why,
                            },
                        })
                    except (PermissionError, OSError):
                        continue
            finally:
                try:
                    it.close()
                except Exception:       # noqa: BLE001
                    pass
    items.sort(key=lambda x: x["size_bytes"], reverse=True)
    # 只留前 500 条（前端展示用）
    return items[:500], errors


# ================================================================
# 钻取：看某个目录/应用里面最大的子项
# ================================================================
def drill(path: str, max_depth: int = 1, limit: int = 50,
          ) -> dict[str, Any]:
    """钻取某个目录的子项，按体积从大到小。

    ★ **懒加载**：默认只看一层（``max_depth=1``），
      不做全量深扫 —— 用户点哪层再点哪层。

    ★ ``.app`` 包会自动**再钻一层**（跳过没信息量的 ``Contents``），
      直接给出应用内部最大的几个子项。
    """
    t0 = time.time()
    p = Path(os.path.expanduser(path))
    if not p.exists():
        return {"path": str(p), "ok": False,
                "error": f"路径不存在：{p}", "children": []}

    protected, why = P.is_protected(p)
    stats = ScanStats(max_files=P.DRILL_MAX_FILES, max_seconds=30)
    children: list[dict[str, Any]] = []

    # ★ .app 包：自动往下钻一层，跳过 Contents（它没信息量）
    drilled_into = ""
    if p.suffix == ".app":
        contents = p / "Contents"
        if contents.is_dir():
            p = contents
            drilled_into = str(contents)

    try:
        entries = list(os.scandir(p))
    except (PermissionError, OSError) as e:
        return {"path": str(path), "ok": False, "error": f"读取失败：{e}",
                "children": [], "protected": protected,
                "protected_reason": why}

    for entry in entries:
        try:
            is_dir = entry.is_dir(follow_symlinks=False)
            if is_dir:
                size, nfiles = du(entry.path, stats=stats, max_depth=max_depth)
            else:
                st = entry.stat(follow_symlinks=False)
                size, nfiles = st.st_size, 1
        except (PermissionError, OSError):
            continue
        child_protected, child_why = P.is_protected(entry.path, for_delete=False)
        children.append({
            "name": entry.name,
            "path": entry.path,
            "is_dir": is_dir,
            "size_bytes": size,
            "size_mb": round(size / 1e6, 1),
            "file_count": nfiles,
            "protected": child_protected,
            "protected_reason": child_why,
        })

    children.sort(key=lambda x: x["size_bytes"], reverse=True)
    return {
        "path": str(path),
        "scanned_path": str(p),
        "drilled_into": drilled_into,
        "ok": True,
        "children": children[:limit],
        "total_children": len(children),
        "protected": protected,
        "protected_reason": why,
        "max_depth": max_depth,
        "truncated": stats.truncated,
        "truncate_reason": stats.reason,
        "elapsed": round(time.time() - t0, 2),
    }
