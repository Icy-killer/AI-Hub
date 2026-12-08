"""电脑清洁管家 · 服务入口。

端口 8927。

**六块内容**
----------
1. **系统信息** —— macOS / Windows 判定、磁盘、电源（性能模式如实报告）
2. **扫描引擎** —— 垃圾文件 / 历史记录 / 缓存；★ 异步后台跑 + 进度接口
3. **体积排序** —— 应用 / 文件夹 / 大文件，从大到小，★ 可钻取
4. **启动项 + 后台进程** —— ★ 区分 system / vendor / user（用户自建的永不建议关）
5. **AI 甄别** —— 调工作台统一 AI 层，逐项给建议（★ 只建议，不代劳）
6. **清理** —— ★ 二次确认 + 试算模式 + 保护清单复核 + 回收站单独确认

★★ 核心安全约定：
   - **扫描只报告，不删任何东西**
   - **删除必须 confirm=true**，且删除前重新校验路径
   - **AI 的建议不是执行**，用户勾选后才动手
   - **回收站清理要额外的 confirm_trash=true**
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from hub.modules.pccleaner import advisor as AD
from hub.modules.pccleaner import apps as APPS
from hub.modules.pccleaner import cleaner as CLEAN
from hub.modules.pccleaner import paths as P
from hub.modules.pccleaner import permissions as PERM
from hub.modules.pccleaner import scanner as SC
from hub.modules.pccleaner import startup as ST
from hub.modules.pccleaner import store
from hub.modules.pccleaner import sysinfo as SYS
from hub.modules.pccleaner import trash as TRASH

APP_NAME = "电脑清洁管家"
VERSION = "v1.0"

HERE = Path(__file__).resolve().parent
WEB_DIR = HERE / "web"

app = FastAPI(title=APP_NAME, version=VERSION)


# ================================================================
# ★ 扫描任务管理（内存态 + 数据库双写）
# ================================================================
class ScanTask:
    def __init__(self, scan_id: str, mode: str) -> None:
        self.scan_id = scan_id
        self.mode = mode
        self.cancel = threading.Event()
        self.thread: threading.Thread | None = None
        self.started = time.time()

    def cancelled(self) -> bool:
        return self.cancel.is_set()


_TASKS: dict[str, ScanTask] = {}
_TASK_LOCK = threading.Lock()


def _get_task(scan_id: str) -> ScanTask | None:
    with _TASK_LOCK:
        return _TASKS.get(scan_id)


def _new_task(mode: str) -> ScanTask:
    scan_id = uuid.uuid4().hex[:12]
    task = ScanTask(scan_id, mode)
    with _TASK_LOCK:
        # 只保留最近 20 个任务，避免内存无限增长
        if len(_TASKS) >= 20:
            for k in list(_TASKS)[:5]:
                _TASKS.pop(k, None)
        _TASKS[scan_id] = task
    return task


def _progress(scan_id: str, phase: str, percent: int, current: str = "",
              total: int = 0, status: str = "running",
              error: str = "", files: int = 0, truncated: bool = False) -> None:
    fields: dict[str, Any] = {
        "phase": phase,
        "percent": max(0, min(100, int(percent))),
        "current": current,
        "total": total,
        "status": status,
        "error": error,
        "files_scanned": files,
        "truncated": 1 if truncated else 0,
    }
    # ★ 只有终态才写 finished_at —— 运行中写 None 会把已写入的值抹成 NULL
    if status in ("done", "failed", "cancelled"):
        fields["finished_at"] = store.now()
    store.update_scan(scan_id, **fields)


# ================================================================
# 全量扫描（后台线程）
# ================================================================
def _run_full_scan(task: ScanTask, max_files: int, max_seconds: int) -> None:
    """全量扫描。★ 跑在后台线程里（IO 密集），AI 调用留主线程。"""
    scan_id = task.scan_id
    stats = SC.ScanStats(max_files=max_files, max_seconds=max_seconds)
    osn = SYS.os_info()
    store.create_scan(scan_id, mode="full", max_files=max_files,
                      max_seconds=max_seconds, os_name=osn.get("os_name", ""),
                      os_version=str(osn.get("os_version", "")),
                      arch=osn.get("arch", ""))

    def on_prog(msg: str, pct: int) -> None:
        _progress(scan_id, "scanning", pct, msg, files=stats.files)

    all_items: list[dict[str, Any]] = []
    errors: list[str] = []
    phase_plan = [
        ("junk", 5, 40),
        ("apps", 40, 65),
        ("folders", 65, 80),
        ("bigfiles", 80, 90),
        ("startup", 90, 95),
        ("processes", 95, 98),
        ("trash", 98, 100),
    ]
    try:
        for phase, lo, hi in phase_plan:
            if task.cancelled():
                raise _Cancelled()
            _progress(scan_id, phase, lo, f"开始 {phase}", files=stats.files)
            span = hi - lo

            if phase == "junk":
                items, errs = SC.scan_junk(stats, cancel=task.cancelled,
                                           on_progress=on_prog)
                items2, errs2 = SC.scan_old_temp(stats, cancel=task.cancelled)
                items += items2
                errs += errs2
            elif phase == "apps":
                items, errs = APPS.scan_apps(stats, cancel=task.cancelled,
                                            on_progress=on_prog)
            elif phase == "folders":
                items, errs = APPS.scan_user_dirs(stats, cancel=task.cancelled,
                                                  on_progress=on_prog)
            elif phase == "bigfiles":
                items, errs = APPS.scan_big_files(stats, cancel=task.cancelled,
                                                  on_progress=on_prog)
            elif phase == "startup":
                items, errs = ST.scan_startup(cancel=task.cancelled,
                                              on_progress=on_prog)
            elif phase == "processes":
                items, errs = ST.scan_processes()
            else:  # trash
                t = TRASH.scan_trash()
                items = t["items"]
                errs = t["errors"]

            all_items.extend(items)
            errors.extend(errs)
            _progress(scan_id, phase, hi, f"{phase} 完成（{len(items)} 项）",
                      files=stats.files)

        # ── 落库 ─────────────────────────────────────────
        store.clear_scan_items(scan_id)
        store.add_items(scan_id, all_items)

        junk_bytes = sum(i["size_bytes"] for i in all_items
                         if i["kind"] == "junk")
        app_bytes = sum(i["size_bytes"] for i in all_items if i["kind"] == "app")
        summary = {
            "junk_bytes": junk_bytes,
            "junk_gb": round(junk_bytes / 1e9, 3),
            "app_bytes": app_bytes,
            "app_gb": round(app_bytes / 1e9, 3),
            "items_total": len(all_items),
            "items_by_kind": _count_by(all_items, "kind"),
            "files_scanned": stats.files,
            "dirs_scanned": stats.dirs,
            "elapsed": round(stats.elapsed, 1),
            "errors": errors[:50],
            "error_count": len(errors),
        }
        store.update_scan(scan_id, status="done", phase="done", percent=100,
                          current="完成", files_scanned=stats.files,
                          truncated=1 if stats.truncated else 0,
                          stats_json=summary,
                          finished_at=store.now())
    except _Cancelled:
        store.update_scan(scan_id, status="cancelled", phase="cancelled",
                          current="已被用户停止", files_scanned=stats.files,
                          finished_at=store.now())
    except Exception as e:       # noqa: BLE001
        store.update_scan(scan_id, status="failed", phase="failed",
                          error=f"{type(e).__name__}: {e}",
                          files_scanned=stats.files,
                          finished_at=store.now())
    except BaseException as e:   # noqa: BLE001
        # ★ 兜底：连 SystemExit / KeyboardInterrupt 都要把状态落库，
        #   否则扫描会永远停在「running」，前端进度条卡死。
        try:
            store.update_scan(scan_id, status="failed", phase="failed",
                              error=f"扫描线程异常退出：{type(e).__name__}",
                              files_scanned=stats.files,
                              finished_at=store.now())
        except Exception:       # noqa: BLE001
            pass
        raise


class _Cancelled(Exception):
    pass


# ================================================================
# 基础
# ================================================================
@app.get("/health")
def health() -> dict[str, Any]:
    try:
        return {
            "status": "healthy",
            "app": APP_NAME,
            "version": VERSION,
            "os": SYS.os_info().get("os_name"),
            "stats": {
                "scans": len(store.list_scans(limit=1000)),
                "actions": store.actions_summary(),
            },
        }
    except Exception as e:       # noqa: BLE001
        return {"status": "degraded", "app": APP_NAME, "version": VERSION,
                "error": str(e)}


@app.get("/")
def root() -> Any:
    """前端入口（如果有 web/ 目录）。没有就返回 API 索引。"""
    idx = WEB_DIR / "index.html"
    if idx.is_file():
        return FileResponse(str(idx))
    return {
        "app": APP_NAME,
        "version": VERSION,
        "os": SYS.os_info().get("os_name"),
        "apis": [
            "GET  /api/sysinfo",
            "GET  /api/scan/preview",
            "POST /api/scan/start",
            "GET  /api/scan/progress?scan_id=",
            "GET  /api/scan/result?scan_id=",
            "GET  /api/junk?risk=",
            "GET  /api/apps",
            "GET  /api/apps/drill?path=",
            "GET  /api/bigfiles?min_mb=",
            "GET  /api/startup",
            "GET  /api/trash",
            "GET  /api/power",
            "POST /api/advisor",
            "POST /api/clean",
            "POST /api/clean/dryrun",
        ],
    }


# ================================================================
# 1. 系统信息
# ================================================================
@app.get("/api/sysinfo")
def api_sysinfo() -> dict[str, Any]:
    """★ 系统信息 + 磁盘 + 电源。

    返回里有 ``os`` 字段（``macOS`` / ``Windows`` / ``Linux``）。
    """
    snap = SYS.snapshot()
    return {
        "ok": True,
        "os": snap["os"].get("os_name"),     # ★ 顶层也放一份，方便前端
        "system": snap["os"],
        "disks": snap["disks"],
        "power": snap["power"],
        "protection": {
            "protected_dirs_count": len(P.PROTECTED_DIRS),
            "sample": sorted(P.PROTECTED_DIRS)[:12],
            "note": "这些目录永远不会被本服务删除",
        },
    }


# ================================================================
# 2. 扫描
# ================================================================
@app.get("/api/scan/preview")
def api_scan_preview() -> dict[str, Any]:
    """★ 快速预览（只扫顶层，几秒出）。"""
    t0 = time.time()
    result = SC.scan_preview()
    return {
        "ok": True,
        "elapsed": round(time.time() - t0, 2),
        **result,
    }


@app.post("/api/scan/start")
def api_scan_start(body: dict = Body(default={})) -> dict[str, Any]:
    """★ 启动全量扫描（后台线程跑）→ 返回 scan_id。"""
    max_files = int(body.get("max_files") or P.MAX_FILES)
    max_seconds = int(body.get("max_seconds") or P.MAX_SECONDS)
    max_files = max(1000, min(max_files, 2_000_000))
    max_seconds = max(10, min(max_seconds, 3600))

    task = _new_task("full")
    th = threading.Thread(
        target=_run_full_scan, args=(task, max_files, max_seconds),
        daemon=True, name=f"pcc-scan-{task.scan_id}")
    task.thread = th
    th.start()
    return {
        "ok": True,
        "scan_id": task.scan_id,
        "max_files": max_files,
        "max_seconds": max_seconds,
        "message": "扫描已在后台开始，用 /api/scan/progress 轮询进度",
    }


@app.post("/api/scan/stop")
def api_scan_stop(body: dict = Body(default={})) -> dict[str, Any]:
    """★ 打断扫描（用户关页面 / 点停止）。"""
    scan_id = str(body.get("scan_id") or "")
    task = _get_task(scan_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"找不到扫描任务：{scan_id}")
    task.cancel.set()
    return {"ok": True, "scan_id": scan_id, "message": "已请求停止扫描"}


@app.get("/api/scan/progress")
def api_scan_progress(scan_id: str = Query(...)) -> dict[str, Any]:
    """★ 扫描进度：百分比 + 阶段名 + 当前在做什么。"""
    row = store.get_scan(scan_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"找不到扫描：{scan_id}")
    task = _get_task(scan_id)
    alive = bool(task and task.thread and task.thread.is_alive())

    # ★ 线程死了但状态还停在 running → 标记失败（进程被 kill -9 时会这样）
    #   否则前端进度条会永远卡住。
    if row.get("status") == "running" and task is not None and not alive:
        # 线程还没启动的瞬间也算 alive=False → 给 3 秒宽限
        age = time.time() - task.started
        if age > 3:
            store.update_scan(
                scan_id, status="failed", phase="failed",
                error="扫描线程已退出（可能被系统或外部终止），结果不完整",
                finished_at=store.now())
            row = store.get_scan(scan_id) or row

    return {
        "ok": True,
        "scan_id": scan_id,
        "status": row.get("status"),
        "phase": row.get("phase"),
        "percent": row.get("percent"),
        "current": row.get("current"),
        "total": row.get("total"),
        "files_scanned": row.get("files_scanned"),
        "truncated": bool(row.get("truncated")),
        "error": row.get("error"),
        "alive": alive,
        "elapsed": round(time.time() - task.started, 1) if task else None,
    }


@app.get("/api/scan/result")
def api_scan_result(scan_id: str = Query("")) -> dict[str, Any]:
    """★ 完整扫描结果。"""
    if not scan_id:
        latest = store.latest_scan(mode="full")
        if not latest:
            raise HTTPException(status_code=404, detail="还没有任何扫描，先调 POST /api/scan/start")
        scan_id = latest["scan_id"]
    row = store.get_scan(scan_id)
    if not row:
        raise HTTPException(status_code=404, detail=f"找不到扫描：{scan_id}")
    if row.get("status") == "running":
        raise HTTPException(status_code=409,
                            detail=f"扫描还在跑（{row.get('percent')}%），稍后再取")
    items = store.list_items(scan_id, limit=100000)
    return {
        "ok": True,
        "scan": row,
        "summary": row.get("stats") or {},
        "items": items,
        "counts": _count_by(items, "kind"),
    }


# ================================================================
# 3. 分项查询
# ================================================================
def _latest_id(scan_id: str = "") -> str:
    """取要用的扫描 id。

    ★ 不传 scan_id 时取**最近一次成功的**扫描
      —— ★ 不能直接取 id 最大的那条：用户中途点了「停止扫描」，
        那条 status='cancelled'，里面的数据是残缺的
        → 用它会让 /api/junk 返回空列表（看起来像「没扫到垃圾」）。
    """
    if scan_id:
        return scan_id
    latest = store.latest_scan(mode="full")
    if latest and latest.get("status") == "cancelled":
        # ★ 往前找最近一次完成的
        for row in store.db.query(
                "SELECT scan_id FROM pcc_scans "
                "WHERE mode='full' AND status='done' ORDER BY id DESC LIMIT 1"):
            return str(row["scan_id"])
        return ""
    return latest["scan_id"] if latest else ""


@app.get("/api/junk")
def api_junk(scan_id: str = Query(""), risk: str = Query(""),
             min_mb: int = Query(0)) -> dict[str, Any]:
    """垃圾项清单（可按 risk 过滤）。"""
    sid = _latest_id(scan_id)
    if not sid:
        return {"ok": True, "items": [], "total": 0,
                "message": "还没有扫描结果"}
    items = store.list_items(sid, kind="junk", risk=risk)
    if min_mb:
        items = [i for i in items if (i["size_bytes"] or 0) >= min_mb * 1024 * 1024]
    total = sum(i["size_bytes"] or 0 for i in items)
    return {
        "ok": True,
        "scan_id": sid,
        "items": items,
        "total": len(items),
        "total_bytes": total,
        "total_gb": round(total / 1e9, 3),
        "by_risk": _count_by(items, "risk"),
    }


@app.get("/api/apps")
def api_apps(scan_id: str = Query("")) -> dict[str, Any]:
    """★ 已安装应用，按体积从大到小。"""
    sid = _latest_id(scan_id)
    if not sid:
        return {"ok": True, "items": [], "total": 0,
                "message": "还没有扫描结果"}
    items = store.list_items(sid, kind="app")
    total = sum(i["size_bytes"] or 0 for i in items)
    return {
        "ok": True,
        "scan_id": sid,
        "items": items,               # ★ 已经 ORDER BY size_bytes DESC
        "total": len(items),
        "total_bytes": total,
        "total_gb": round(total / 1e9, 3),
    }


@app.get("/api/apps/drill")
def api_apps_drill(path: str = Query(...),
                   depth: int = Query(1), limit: int = Query(50)) -> dict[str, Any]:
    """★ 钻取某个目录/应用的子项（按体积从大到小）。"""
    res = APPS.drill(path, max_depth=max(1, min(depth, 3)),
                     limit=max(1, min(limit, 200)))
    if not res.get("ok"):
        raise HTTPException(status_code=400,
                            detail=res.get("error") or "钻取失败")
    return {"ok": True, **res}


@app.get("/api/bigfiles")
def api_bigfiles(scan_id: str = Query(""), min_mb: int = Query(200),
                 limit: int = Query(200)) -> dict[str, Any]:
    """★ 大文件清单（> min_mb）。"""
    sid = _latest_id(scan_id)
    if not sid:
        return {"ok": True, "items": [], "total": 0,
                "message": "还没有扫描结果"}
    items = store.list_items(sid, kind="bigfile")
    threshold = max(1, min_mb) * 1024 * 1024
    items = [i for i in items if (i["size_bytes"] or 0) >= threshold]
    items = items[:max(1, min(limit, 1000))]
    return {
        "ok": True,
        "scan_id": sid,
        "items": items,
        "total": len(items),
        "total_bytes": sum(i["size_bytes"] or 0 for i in items),
    }


@app.get("/api/startup")
def api_startup(scan_id: str = Query("")) -> dict[str, Any]:
    """★ 启动项 + 后台服务 + 后台进程（按内存排序）。"""
    sid = _latest_id(scan_id)
    if not sid:
        return {"ok": True, "startup": [], "processes": [], "total": 0,
                "message": "还没有扫描结果"}
    startup_items = store.list_items(sid, kind="startup")
    proc_items = store.list_items(sid, kind="process")
    return {
        "ok": True,
        "scan_id": sid,
        "startup": startup_items,
        "processes": proc_items,        # ★ 已经按内存 DESC
        "total": len(startup_items),
        "by_source": _count_by(startup_items, "source"),
        "by_vendor": _count_by(startup_items, "vendor"),
        "user_owned": [i for i in startup_items if i.get("source") == "user"],
    }


@app.get("/api/trash")
def api_trash(scan_id: str = Query("")) -> dict[str, Any]:
    """★ 回收站信息（实时读，不依赖扫描）。

    ★ ★ 2026-12-07：★ **接上 Finder 兜底** ——
    ★ macOS 的 TCC 会直接拦住进程读 ``~/.Trash``（★ Python 与 shell 都被拒），
    ★ ★ 但 **Finder 自己有权限**，★ ★ 所以直读失败时改走 AppleScript 问 Finder。

    ★ 返回里 ``method`` 说明数据来源：
      - ★ ``direct``  直读成功（★ 精确体积）
      - ★ ``finder``  Finder 兜底（★ 名称 + 粗略大小）
      - ★ ``none``    都读不到（★ **如实说明原因**，★ 绝不显示成「回收站是空的」）
    """
    res = TRASH.scan_trash()
    # ★ 直读不到任何位置 → 走 Finder 兜底
    if not res.get("any_readable"):
        try:
            from hub.modules.pccleaner import trash_finder as TF
            fb = TF.trash_via_finder(timeout=30)
        except Exception as e:      # noqa: BLE001
            fb = {"ok": False, "items": [], "total_count": 0,
                  "total_size": 0, "error": f"{type(e).__name__}: {e}"}
        if fb.get("ok"):
            res = {
                "status": "partial",
                "message": ("★ 回收站**通过 Finder 读到** —— macOS 的隐私保护挡住了"
                            "直接读取目录，★ 但系统 Finder 有权限。"
                            "★ ★ 此处是**名称 + 粗略大小**，★ 不是精确体积。"),
                "items": [{"name": it["name"], "size_bytes": it["size"]}
                          for it in fb["items"]],
                "item_count": fb["total_count"],
                "total_bytes": fb["total_size"],
                "locations": [{"path": "（Finder 回收站）", "exists": True,
                               "readable": True,
                               "item_count": fb["total_count"],
                               "size_bytes": fb["total_size"], "error": ""}],
                "any_readable": True,
                "method": "finder",
                "finder_error": "",
            }
        else:
            res = dict(res)
            res["method"] = "none"
            res["finder_error"] = str(fb.get("error") or "")[:200]
            res["message"] = (
                res.get("message", "")
                + "　★ 兜底也失败：" + str(fb.get("error") or "未知原因")[:120]
                + "　★ 若要在本机读出回收站清单，★ 请到"
                  "「系统设置 → 隐私与安全性 → 完全磁盘访问权限」"
                  "把启动本服务的终端加入，★ 并授予 Finder「自动化」权限。")
    else:
        res = dict(res)
        res["method"] = "direct"
        res["finder_error"] = ""
    return {"ok": True, **res}


# ================================================================
# ★★ 4.5 权限中心（★ 2026-12-07 · 「权限拿不到 / 回收站读不了」）
# ================================================================
# ★ 用户原话：「权限是整个工作台拿到的，要快速弹窗申请出来」
#   → 本模块提供**本模块专属**的权限状态与申请动作；
#     工作台统一权限中心（hub/permissions.py，★ lead 负责）在这里**只读复用**。

@app.get("/api/permissions")
def api_permissions() -> dict[str, Any]:
    """★ 权限状态（★ 逐项**实测**，★ 不是猜的）。"""
    return {"ok": True, **PERM.check()}


@app.post("/api/permissions/request")
def api_permissions_request(body: dict = Body(default={})) -> dict[str, Any]:
    """★ 一键申请权限。

    ★ 会真的**拉起系统弹窗**（macOS：管理员授权框 SecurityAgent）
      并**打开系统设置面板**。
    ★ ★ 诚实说明：「完全磁盘访问」的开关**必须用户手动点** ——
      macOS 不提供程序化授予的接口。★ 本接口不会假装「已授权」。
    """
    what = str(body.get("action") or "all").strip().lower()
    if what == "all":
        return {"ok": True, **PERM.request_all()}
    if what == "admin":
        return {"ok": True, **PERM.grant_admin()}
    if what == "reset":
        return {"ok": True, **PERM.reset_tcc()}
    if what == "panel":
        panel = str(body.get("panel_id") or "")
        return {"ok": True, **PERM.open_panel(panel)}
    raise HTTPException(status_code=400, detail=f"未知动作：{what}")


@app.get("/api/permissions/hint")
def api_permissions_hint() -> dict[str, Any]:
    """★ 「一次搞定」的步骤说明。"""
    return {"ok": True, **PERM.grant_hint()}


@app.post("/api/trash/refresh")
def api_trash_refresh() -> dict[str, Any]:
    """★ 重读回收站（★ 用户授权完权限后点这个重扫）。

    ★ **实测**：读到了就返回读到了；读不到就返回**具体原因**，
      绝不静默返回 0。
    """
    res = TRASH.scan_trash()
    state = PERM.check()["trash"]
    return {"ok": True, **res, "permission_state": state}


@app.get("/api/power")
def api_power() -> dict[str, Any]:
    """★ 电源信息（含 powermode）。"""
    p = SYS.power_info()
    return {"ok": True, "power": p}


@app.get("/api/folders")
def api_folders(scan_id: str = Query("")) -> dict[str, Any]:
    """用户目录体积排序。"""
    sid = _latest_id(scan_id)
    if not sid:
        return {"ok": True, "items": [], "total": 0}
    items = store.list_items(sid, kind="folder")
    return {"ok": True, "scan_id": sid, "items": items, "total": len(items)}


# ================================================================
# 4. AI 甄别
# ================================================================
@app.post("/api/advisor")
async def api_advisor(body: dict = Body(default={})) -> dict[str, Any]:
    """★ AI 甄别：启动项 + 进程 + 垃圾项 → 逐项建议。

    body: ``{"scan_id": "..."}``（不给就用最近一次全量扫描）
    ★ AI 不可用 → 自动降级成规则建议，**不崩**。
    """
    scan_id = str(body.get("scan_id") or "")
    if not scan_id:
        latest = store.latest_scan(mode="full")
        if not latest:
            raise HTTPException(status_code=404,
                                detail="还没有扫描结果，先调 POST /api/scan/start")
        scan_id = latest["scan_id"]
        if latest.get("status") == "running":
            raise HTTPException(status_code=409,
                                detail="扫描还在跑，等扫完再甄别")

    items = store.list_items(scan_id, limit=100000)
    inventory = AD.build_inventory(items)
    result = await AD.advise(inventory)
    store.save_advice(scan_id, result["advice"])

    # ★ 附加：AI 建议里**绝不能**有「关闭用户自建项」
    forbidden = [a for a in result["advice"]
                 if a.get("action") == "disable"
                 and ("com.aihub." in (a.get("item_key") or "").lower()
                      or "aihub" in (a.get("item_key") or "").lower())]
    return {
        "ok": True,
        "scan_id": scan_id,
        "source": result.get("source"),        # ai / rule_fallback
        "ai_available": result.get("ai_available"),
        "ai_model": result.get("ai_model", ""),
        "error": result.get("error", ""),
        "rule_violations": result.get("rule_violations", []),
        "advice": result["advice"],
        "summary": _advice_summary(result["advice"]),
        "forbidden_disable_hits": forbidden,   # ★ 应该是空数组
        "note": "★ AI 的输出只是**建议**，实际清理要你自己勾选后调 POST /api/clean",
    }


def _advice_summary(advice: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, int] = {}
    for a in advice:
        out[a.get("action", "unknown")] = out.get(a.get("action", "unknown"), 0) + 1
    return out


# ================================================================
# 5. 清理
# ================================================================
@app.post("/api/clean/dryrun")
def api_clean_dryrun(body: dict = Body(default={})) -> dict[str, Any]:
    """★ 试算：报告「将释放 X MB」，**一个字节都不删**。"""
    scan_id = str(body.get("scan_id") or "")
    item_ids = body.get("item_ids") or []
    if not item_ids:
        raise HTTPException(status_code=400, detail="必须传 item_ids（要清理哪些项）")
    sid = _latest_id(scan_id)
    if not sid:
        raise HTTPException(status_code=404, detail="找不到扫描结果")
    items, missing = CLEAN.resolve_items(sid, list(item_ids))
    if not items:
        raise HTTPException(status_code=404,
                            detail=f"这些 item_id 在扫描 {sid} 里找不到")
    result = CLEAN.clean(items, confirm=False, confirm_trash=False,
                         dry_run=True, scan_id=sid)
    result["missing"] = missing
    result["message"] = (f"试算完成：将释放约 "
                         f"{result['summary']['freed_mb']} MB（**没有真的删除**）")
    return {"ok": True, **result}


@app.post("/api/clean")
def api_clean(body: dict = Body(default={})) -> dict[str, Any]:
    """★ 清理（**必须 confirm=true**）。

    body: ``{"scan_id": "...", "item_ids": [...], "confirm": true,
             "confirm_trash": true}``
    """
    scan_id = str(body.get("scan_id") or "")
    item_ids = body.get("item_ids") or []
    confirm = bool(body.get("confirm"))
    confirm_trash = bool(body.get("confirm_trash"))

    # ★ 二次确认门 —— 没 confirm 直接 400
    if not confirm:
        raise HTTPException(
            status_code=400,
            detail=("未确认：清理必须显式传 confirm=true。"
                    "想先看会释放多少，请用 POST /api/clean/dryrun"))
    if not item_ids:
        raise HTTPException(status_code=400, detail="必须传 item_ids（要清理哪些项）")

    sid = _latest_id(scan_id)
    if not sid:
        raise HTTPException(status_code=404, detail="找不到扫描结果")
    items, missing = CLEAN.resolve_items(sid, list(item_ids))
    if not items:
        raise HTTPException(status_code=404,
                            detail=f"这些 item_id 在扫描 {sid} 里找不到")
    try:
        result = CLEAN.clean(items, confirm=True, confirm_trash=confirm_trash,
                             dry_run=False, scan_id=sid)
    except CLEAN.CleanError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    result["missing"] = missing
    result["message"] = (
        f"清理完成：删除 {result['summary']['deleted']} 项，"
        f"实际释放 {result['summary']['freed_mb']} MB；"
        f"跳过 {result['summary']['skipped']} 项，"
        f"失败 {result['summary']['failed']} 项")
    return {"ok": True, **result}


@app.get("/api/actions")
def api_actions(limit: int = Query(100)) -> dict[str, Any]:
    """清理动作日志（★ 唯一「真的动了手」的证据）。"""
    return {
        "ok": True,
        "actions": store.list_actions(limit=max(1, min(limit, 500))),
        "summary": store.actions_summary(),
    }


# ================================================================
# 辅助
# ================================================================
def _count_by(items: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for it in items:
        v = str(it.get(key) or "")
        out[v] = out.get(v, 0) + 1
    return out


# ================================================================
# 静态文件（★ 放在所有 API 路由之后）
# ================================================================
# 前端要用工作台共享层的图表库（/v5-chart.js 等）—— 直接映射到 hub/web/
_SHARED_ASSETS = {
    "/v5-chart.js": "v5-chart.js",
    "/v5-chart.css": "v5-chart.css",
    "/v5-icons.js": "v5-icons.js",
    "/v5-icons.css": "v5-icons.css",
    "/v5-tokens.css": "v5-tokens.css",
    "/v5-themes.css": "v5-themes.css",
    "/v5-core.css": "v5-core.css",
    "/v5-flat.css": "v5-flat.css",
    "/v5-ai.css": "v5-ai.css",
}


# ★★ 2026-12-04 修 bug（★ 前端 agent 报的 422）：
#   原来装饰器是 `@app.get("/v5-chart.js")` 这类**固定路径**，
#   但函数签名是 `name: str` → FastAPI 把它当成**必填 query 参数**
#   → 访问 /v5-chart.js 直接 422（missing query param 'name'）
#   → 页面所有 CSS/JS 全加载不出来。
#   ✓ 改用 **Path 参数**：路径里带 `{name}` 占位，FastAPI 才会从路径取值。
@app.get("/v5-{name}.js")
@app.get("/v5-{name}.css")
def shared_asset(name: str, request: Request) -> Any:
    """工作台共享层的图表库 / 图标 / 主题变量。

    ★ 只服务 ``v5-*`` 前缀的文件（避免和 /api/... 抢路由）。
    ★ 路径里的 ``{name}`` 是 Path 参数（不是 query）—— 否则 422。
    """
    from hub import paths as hub_paths
    # ★ 防目录穿越：只允许纯文件名
    if "/" in name or "\\" in name or name.startswith("."):
        raise HTTPException(status_code=404, detail="共享资源不存在")
    # ★★★ 注意：路由是 /v5-{name}.js 和 /v5-{name}.css →
    #   FastAPI 的 Path 参数 **已经把后缀剥掉了**（name="icons"，不是 "icons.js"）
    #   → 不能靠 name.endswith 判断是 js 还是 css！
    #   → 用 request.url.path 判断真实后缀。
    from fastapi import Request
    raw_path = request.url.path
    suffix = ".js" if raw_path.endswith(".js") else ".css"
    fname = f"v5-{name}{suffix}"
    src = hub_paths.WEB_DIR / fname
    if src.is_file():
        return FileResponse(str(src))
    raise HTTPException(status_code=404, detail=f"共享资源不存在：{fname}")


if WEB_DIR.is_dir():
    # ★ mount 必须放在所有 API 路由之后
    # ★★ 挂在 "/"（和 health/finance/schedule 一致）——
    #   挂在 "/static" 会让 index.html 里的相对路径 css/js 全部 404。
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")

    @app.get("/vendor/{path:path}")
    def vendor_asset(path: str) -> Any:
        """前端自带的第三方库（如 echarts.min.js）。"""
        target = (WEB_DIR / "vendor" / path).resolve()
        try:
            target.relative_to(WEB_DIR.resolve())
        except ValueError:
            raise HTTPException(status_code=400, detail="非法路径") from None
        if target.is_file():
            return FileResponse(str(target))
        raise HTTPException(status_code=404, detail=f"不存在：{path}")


# ================================================================
# 入口
# ================================================================
def main() -> None:
    ap = argparse.ArgumentParser(description="电脑清洁管家服务")
    ap.add_argument("--port", type=int, default=P.DEFAULT_PORT)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    import uvicorn
    osn = SYS.os_info()
    print("=" * 62)
    print(f"  {APP_NAME} · 本地服务已启动")
    print(f"  本机访问:    http://{args.host}:{args.port}")
    print(f"  系统:        {osn.get('os_name')} {osn.get('os_version')} "
          f"({osn.get('arch')})")
    print(f"  扫描上限:    {P.MAX_FILES} 文件 / {P.MAX_SECONDS} 秒")
    print(f"  保护目录:    {len(P.PROTECTED_DIRS)} 个（永不删除）")
    print("=" * 62)
    sys.stdout.flush()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
