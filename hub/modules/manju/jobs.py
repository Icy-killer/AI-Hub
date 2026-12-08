#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""贾虎 AI 工作台 · 本地漫剧 · **任务队列**（把任务派下去异步跑）。

用户原话：「无法做剪辑任务下放」「要能派下去然后去干别的」「能看到队列里有什么、
跑到哪了、失败了为什么」。

## 和 manju_tasks 的区别

``manju_tasks`` 是引擎同步调用时的**内部留痕**（谁跑了什么、重试几次）；
本模块的 ``manju_jobs`` 是**用户可见的队列**：

    排队 → 进行中 → 完成 / 失败 / 取消

带优先级、百分比进度、耗时、失败原因；可取消（杀子进程）、可重试、可批量派发。
进程重启后 queued 的会继续跑，running 的标成「中断」，不会假装成功。

## 线程模型

    JobRunner
      ├─ worker-0 ─┐  两个工作线程从队列取任务
      ├─ worker-1 ─┘  生成类任务（kind=run）共用一把 GPU 锁，一次只跑一个
      │               优化/剪辑/导出（ffmpeg）可以并行
      └─ 每个 handler 自己上报进度（文件计数 / ffmpeg -progress）

所有状态都落库，界面轮询 ``/api/jobs`` 即可。
"""
from __future__ import annotations

import json
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

from hub import db

from . import paths, repair, store

# ---------------------------------------------------------------- 常量

#: 任务种类 → 中文名
KINDS = {
    "run": "生成任务",
    "check": "截断复检",
    "optimize": "视频优化",
    "recut": "剪辑重拼",
    "export": "导出成片",
}

#: 状态 → 界面文案 / 色调 / 图标
STATUS_META = {
    "queued": {"name": "排队中", "tone": "muted", "mark": "·"},
    "running": {"name": "进行中", "tone": "accent", "mark": "⟳"},
    "ok": {"name": "已完成", "tone": "ok", "mark": "✓"},
    "failed": {"name": "失败", "tone": "bad", "mark": "✕"},
    "cancelled": {"name": "已取消", "tone": "muted", "mark": "—"},
}

#: 生成类任务共用一把锁（GPU / ComfyUI 一次只能吃一个）
GPU_KINDS = ("run",)

#: 工作线程数：1 个跑生成 + 1 个跑 ffmpeg，互不饿死
WORKERS = 2

#: 单元产出目录（进度用文件计数）
_UNIT_DIR = {"keyframes": "04_keyframes", "video": "05_clips"}


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _loads(text: Any, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, json.JSONDecodeError):
        return default


def _pid_of(slug: str) -> int | None:
    r = db.query_one("SELECT id FROM manju_projects WHERE slug=?", (slug,))
    return int(r["id"]) if r else None


def stage_name(stage: str) -> str:
    return repair.STAGE_NAMES.get(stage, stage or "")


def default_title(kind: str, stage: str, units: list[str] | None,
                  params: dict[str, Any]) -> str:
    """给一个任务起个中文名（界面直接显示）。"""
    if kind in ("optimize", "export", "recut"):
        op = {"optimize": "视频优化", "export": "导出", "recut": "剪辑重拼"}[kind]
        preset = params.get("preset_name") or params.get("preset") or ""
        target = params.get("source_name") or params.get("source") or ""
        bits = [op]
        if target:
            bits.append(Path(str(target)).name)
        elif preset:
            bits.append(str(preset))
        return " · ".join(bits)
    if kind == "check":
        return "截断复检"
    name = stage_name(stage)
    if units:
        if len(units) <= 3:
            return f"{name} · {', '.join(units)}"
        return f"{name} · {len(units)} 镜"
    return name


# ---------------------------------------------------------------- 读写

def enqueue(kind: str, *, slug: str = "", stage: str = "",
            units: list[str] | None = None,
            params: dict[str, Any] | None = None,
            title: str = "", priority: int = 1,
            dedupe: bool = True) -> dict[str, Any]:
    """派一个任务进队列。返回 {id, duplicate}。"""
    pid = _pid_of(slug) if slug else None
    if slug and pid is None:
        return {"ok": False, "error": f"找不到项目：{slug}"}
    if kind not in KINDS:
        return {"ok": False, "error": f"未知任务种类：{kind}"}
    units = [str(u) for u in (units or []) if str(u).strip()]
    params = params or {}
    title = title or default_title(kind, stage, units, params)
    priority = max(0, min(2, int(priority)))

    if dedupe:
        same = db.query_one(
            "SELECT * FROM manju_jobs WHERE status IN ('queued','running') "
            "AND kind=? AND status='queued' AND COALESCE(project_id,0)=COALESCE(?,0) "
            "AND COALESCE(stage,'')=? AND COALESCE(units,'[]')=?",
            (kind, pid, stage or "", _json(units)))
        if same:
            return {"ok": True, "id": int(same["id"]), "duplicate": True,
                    "message": "同样的任务已经在队列里了"}

    job_id = db.execute(
        "INSERT INTO manju_jobs "
        "(project_id, kind, stage, title, units, params, priority, status) "
        "VALUES (?,?,?,?,?,?,?,'queued')",
        (pid, kind, stage, title, _json(units), _json(params), priority))
    RUNNER.wake()
    return {"ok": True, "id": job_id, "duplicate": False, "title": title}


def row_to_dict(r: Any) -> dict[str, Any]:
    d = dict(r)
    d["units"] = _loads(d.get("units"), [])
    d["params"] = _loads(d.get("params"), {}) or {}
    d["result"] = _loads(d.get("result"), {}) or {}
    meta = STATUS_META.get(d.get("status") or "", STATUS_META["queued"])
    d["status_name"] = meta["name"]
    d["tone"] = meta["tone"]
    d["mark"] = meta["mark"]
    d["stage_name"] = stage_name(d.get("stage") or "") or KINDS.get(d["kind"], "")
    d["kind_name"] = KINDS.get(d.get("kind") or "", d.get("kind") or "")
    d["slug"] = d.get("slug") or ""
    if d.get("progress") is None and d.get("status") == "running":
        d["indeterminate"] = True
    return d


def get_job(job_id: int) -> dict[str, Any] | None:
    r = db.query_one(
        "SELECT j.*, p.slug, p.title AS project_title FROM manju_jobs j "
        "LEFT JOIN manju_projects p ON p.id=j.project_id WHERE j.id=?", (job_id,))
    return row_to_dict(r) if r else None


def list_jobs(slug: str | None = None, limit: int = 80,
              status: str | None = None) -> list[dict[str, Any]]:
    sql = ("SELECT j.*, p.slug, p.title AS project_title FROM manju_jobs j "
           "LEFT JOIN manju_projects p ON p.id=j.project_id ")
    where: list[str] = []
    args: list[Any] = []
    if slug:
        where.append("p.slug=?")
        args.append(slug)
    if status:
        where.append("j.status=?")
        args.append(status)
    if where:
        sql += "WHERE " + " AND ".join(where) + " "
    # 进行中/排队的排前面（按优先级），历史按时间倒序
    sql += ("ORDER BY CASE j.status WHEN 'running' THEN 0 WHEN 'queued' THEN 1 "
            "ELSE 2 END, j.priority DESC, j.id DESC LIMIT ?")
    args.append(limit)
    return [row_to_dict(r) for r in db.query(sql, args)]


def stats(slug: str | None = None) -> dict[str, int]:
    sql = ("SELECT j.status, COUNT(*) c FROM manju_jobs j "
           "LEFT JOIN manju_projects p ON p.id=j.project_id ")
    args: list[Any] = []
    if slug:
        sql += "WHERE p.slug=? "
        args.append(slug)
    sql += "GROUP BY j.status"
    out = {k: 0 for k in STATUS_META}
    for r in db.query(sql, args):
        out[r["status"]] = int(r["c"])
    out["total"] = sum(out.values())
    return out


def cancel(job_id: int) -> dict[str, Any]:
    job = get_job(job_id)
    if not job:
        return {"ok": False, "error": "任务不存在"}
    if job["status"] == "queued":
        db.execute("UPDATE manju_jobs SET status='cancelled', "
                   "finished_at=datetime('now','localtime'), "
                   "note='排队中被取消' WHERE id=?", (job_id,))
        return {"ok": True, "status": "cancelled"}
    if job["status"] != "running":
        return {"ok": False, "error": "这个任务已经结束，不能取消"}
    RUNNER.cancel(job_id)
    return {"ok": True, "status": "cancelling"}


def retry(job_id: int) -> dict[str, Any]:
    job = get_job(job_id)
    if not job:
        return {"ok": False, "error": "任务不存在"}
    if job["status"] in ("queued", "running"):
        return {"ok": False, "error": "任务还在队列里，不用重试"}
    res = enqueue(job["kind"], slug=job["slug"], stage=job.get("stage") or "",
                  units=job["units"], params=job["params"],
                  title=job["title"], priority=job["priority"], dedupe=False)
    if res.get("ok"):
        res["message"] = "已重新入队"
    return res


def set_priority(job_id: int, priority: int) -> dict[str, Any]:
    db.execute("UPDATE manju_jobs SET priority=? WHERE id=? AND status='queued'",
               (max(0, min(2, int(priority))), job_id))
    RUNNER.wake()
    return {"ok": True}


def clear_finished(slug: str | None = None) -> int:
    """清掉已结束的任务记录（不动进行中/排队的）。"""
    if slug:
        pid = _pid_of(slug)
        if pid is None:
            return 0
        cur = db.execute(
            "DELETE FROM manju_jobs WHERE project_id=? "
            "AND status IN ('ok','failed','cancelled')", (pid,))
    else:
        cur = db.execute(
            "DELETE FROM manju_jobs WHERE status IN ('ok','failed','cancelled')")
    return int(cur or 0)


def _update(job_id: int, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    db.execute(f"UPDATE manju_jobs SET {cols} WHERE id=?", (*fields.values(), job_id))


# ---------------------------------------------------------------- 执行上下文

class Ctx:
    """传给 handler 的执行上下文：上报进度、登记子进程、响应取消。"""

    def __init__(self, job: dict[str, Any], runner: "JobRunner") -> None:
        self.job = job
        self.job_id = int(job["id"])
        self.runner = runner
        self.procs: list[Any] = []
        self._last_pct: float | None = None
        self._last_text = ""

    # ---- 取消 ----

    @property
    def cancelled(self) -> bool:
        return self.runner.is_cancelled(self.job_id)

    def kill(self) -> None:
        for p in list(self.procs):
            try:
                if p.poll() is None:
                    p.kill()
            except Exception:  # noqa: BLE001
                pass

    def register_proc(self, proc: Any) -> None:
        # 同时登记到 runner：取消时由 runner 统一杀（否则引擎子进程杀不到）
        self.procs.append(proc)
        self.runner._register(self.job_id, proc)
        if self.cancelled:
            self.kill()

    # ---- 进度 ----

    def progress(self, pct: float | None, text: str = "") -> None:
        if self.cancelled:
            return
        pct = None if pct is None else max(0.0, min(1.0, float(pct)))
        text = text or self._last_text
        # 别频繁写库：进度变化 ≥1% 或文案变了才写
        if (pct is not None and self._last_pct is not None
                and abs(pct - self._last_pct) < 0.01 and text == self._last_text):
            return
        self._last_pct, self._last_text = pct, text
        _update(self.job_id, progress=pct, progress_text=text)

    def note(self, text: str) -> None:
        _update(self.job_id, note=text[:2000])


# ---------------------------------------------------------------- 内置 handler

def _elapsed_text(started: float) -> str:
    s = int(time.time() - started)
    if s < 60:
        return f"已用 {s}s"
    return f"已用 {s // 60}m{s % 60:02d}s"


def _unit_file(slug: str, stage: str, uid: str) -> Path | None:
    ext = repair.UNIT_EXT.get(stage)
    sub = _UNIT_DIR.get(stage)
    if not ext or not sub:
        return None
    return paths.PROJECTS_DIR / slug / sub / f"{uid}{ext}"


def stage_run_handler(job: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    """跑一个流水线阶段（可只跑某几镜 → 进度按文件计数）。"""
    params = job["params"] or {}
    units: list[str] = job["units"] or []
    slug = job["slug"]
    stage = job.get("stage") or ""
    started = time.time()
    stop = threading.Event()
    total = len(units) or None

    def ticker() -> None:
        while not stop.wait(1.6):
            if ctx.cancelled:
                return
            if total:
                done = 0
                for uid in units:
                    p = _unit_file(slug, stage, uid)
                    if p is None:
                        continue
                    try:
                        if p.exists() and p.stat().st_mtime >= started - 2:
                            done += 1
                    except OSError:
                        pass
                ctx.progress(done / total, f"{done}/{total} 个单元 · {_elapsed_text(started)}")
            else:
                ctx.progress(None, f"阶段执行中 · {_elapsed_text(started)}")

    # 显式点名了单元、又没强制 → 先看是不是都已有产出。
    # 引擎遇到已存在的文件会「跳过但仍报 made」，这里提前说清楚，避免
    # 用户以为重出了、其实什么都没变（实测踩过）。
    if units and not params.get("force") and stage in repair.UNIT_EXT:
        have = repair.existing_units(slug, stage)
        if have and all(u in have for u in units):
            return {"ok": True,
                    "note": "这些单元都已经有产出了，没有重跑（要重出请用「强制重出」）",
                    "result": {"skipped": True, "units": units}}

    ctx.progress(0.0 if total else None,
                 f"0/{total} 个单元" if total else "阶段执行中")
    t = threading.Thread(target=ticker, daemon=True)
    t.start()
    try:
        res = repair.run_stage(
            slug, stage,
            only=units or None,
            force=bool(params.get("force")),
            tier=str(params.get("tier") or ""),
            aspect=str(params.get("aspect") or ""),
            max_retry=int(params.get("max_retry") or repair.MAX_RETRY),
            on_proc=ctx.register_proc,
            should_cancel=lambda: ctx.cancelled,
        )
    finally:
        stop.set()

    if res.get("cancelled"):
        return {"ok": False, "cancelled": True, "note": "已取消"}
    if res.get("ok"):
        if total:
            ctx.progress(1.0, f"{total}/{total} 个单元")
        msg = res.get("message") or "完成"
        if res.get("skipped"):
            msg = res.get("message") or "已全部产出，无需重跑"
        return {"ok": True, "note": msg, "result": res}
    note = res.get("error") or res.get("message") or "未知错误"
    if res.get("degraded"):
        return {"ok": False, "note": f"部分产出已保留：{note}",
                "result": res, "degraded": True}
    return {"ok": False, "note": str(note)[:1500], "result": res}


DEFAULT_HANDLERS: dict[str, Callable[[dict[str, Any], Ctx], dict[str, Any]]] = {
    "run": stage_run_handler,
}


# ---------------------------------------------------------------- 工作线程

class JobRunner:
    """队列工作线程。单进程内一个实例（``RUNNER``）。"""

    def __init__(self, handlers: dict[str, Callable] | None = None,
                 workers: int = WORKERS) -> None:
        self.handlers = dict(DEFAULT_HANDLERS)
        if handlers:
            self.handlers.update(handlers)
        self.workers = max(1, int(workers))
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()
        self._cond = threading.Condition()
        self._claim_lock = threading.Lock()
        self._gpu_lock = threading.Lock()
        self._cancel_events: dict[int, threading.Event] = {}
        self._procs: dict[int, list[Any]] = {}
        self._started = False

    # ---- 生命周期 ----

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        # 上次进程死掉留下的 running → 如实标成中断，别假装还在跑
        rows = db.query("SELECT id FROM manju_jobs WHERE status='running'")
        for r in rows:
            _update(int(r["id"]), status="failed",
                    note="服务重启，任务被中断（可以点重试）",
                    finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        if rows:
            print(f"[manju] {len(rows)} 个上次未结束的任务已标为「中断」", flush=True)
        for i in range(self.workers):
            t = threading.Thread(target=self._loop, args=(i,),
                                 name=f"manju-job-{i}", daemon=True)
            t.start()
            self._threads.append(t)
        print(f"[manju] 任务队列启动，{self.workers} 个工作线程", flush=True)

    def stop(self) -> None:
        self._stop.set()
        self.wake()

    def wake(self) -> None:
        with self._cond:
            self._cond.notify_all()

    # ---- 取消 ----

    def is_cancelled(self, job_id: int) -> bool:
        ev = self._cancel_events.get(job_id)
        return bool(ev and ev.is_set())

    def cancel(self, job_id: int) -> None:
        ev = self._cancel_events.setdefault(job_id, threading.Event())
        ev.set()
        for p in self._procs.get(job_id, []):
            try:
                if p.poll() is None:
                    p.kill()
            except Exception:  # noqa: BLE001
                pass
        _update(job_id, progress_text="正在取消…", note="用户取消")

    def _register(self, job_id: int, proc: Any) -> None:
        self._procs.setdefault(job_id, []).append(proc)

    # ---- 取任务 ----

    def _claim(self) -> dict[str, Any] | None:
        with self._claim_lock:
            r = db.query_one(
                "SELECT id FROM manju_jobs WHERE status='queued' "
                "ORDER BY priority DESC, id LIMIT 1")
            if r is None:
                return None
            jid = int(r["id"])
            # 注意：db.execute() 返回 lastrowid，UPDATE 拿到的可能是 0，
            # **不能**用它判断有没有抢到（踩过一次：任务标成 running 却不执行）。
            db.execute(
                "UPDATE manju_jobs SET status='running', "
                " started_at=datetime('now','localtime'), "
                " attempts=attempts+1, progress=NULL, "
                " progress_text='已领取，准备开始…' "
                "WHERE id=? AND status='queued'", (jid,))
            check = db.query_one("SELECT status FROM manju_jobs WHERE id=?",
                                 (jid,))
            if check is None or check["status"] != "running":
                return None
        return get_job(jid)

    def _loop(self, idx: int) -> None:
        while not self._stop.is_set():
            try:
                job = self._claim()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                job = None
            if job is None:
                with self._cond:
                    self._cond.wait(timeout=2.0)
                continue
            try:
                self._execute(job)
            except Exception:  # noqa: BLE001
                traceback.print_exc()

    # ---- 执行 ----

    def _execute(self, job: dict[str, Any]) -> None:
        job_id = int(job["id"])
        kind = job["kind"]
        ctx = Ctx(job, self)
        self._cancel_events[job_id] = threading.Event()
        t0 = time.time()
        monitor: threading.Thread | None = None

        if kind in GPU_KINDS:
            if self._gpu_lock.locked():
                _update(job_id, progress_text="等待上一个生成任务让出引擎…")
            self._gpu_lock.acquire()

        if ctx.cancelled:
            self._finish(job_id, "cancelled", "排队中被取消", None, 0.0)
            if kind in GPU_KINDS:
                self._gpu_lock.release()
            return

        def elapsed_ticker() -> None:
            # 长时间单步（如剧本生成）也能看到「已用 42s」
            while not stop_el.is_set():
                cur = get_job(job_id)
                if cur and cur.get("status") == "running" and cur.get("progress") is None:
                    _update(job_id, progress_text=cur.get("progress_text") or "")
                if stop_el.wait(2.0):
                    return

        stop_el = threading.Event()
        monitor = threading.Thread(target=elapsed_ticker, daemon=True)
        monitor.start()

        handler = self.handlers.get(kind)
        status, note, result = "failed", "", None
        try:
            if handler is None:
                note = f"没有实现「{KINDS.get(kind, kind)}」的执行器"
            else:
                out = handler(job, ctx) or {}
                result = out.get("result")
                note = str(out.get("note") or "")
                if out.get("cancelled") or ctx.cancelled:
                    status = "cancelled"
                    # 取消晚了、引擎已经跑完：产物留着，但话要说清楚
                    if out.get("ok"):
                        note = "已取消，但引擎已经跑完（产物已保留）"
                    else:
                        note = note or "已取消"
                elif out.get("ok"):
                    status = "ok"
                elif out.get("degraded"):
                    status = "failed"
                else:
                    status = "failed"
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            status = "failed"
            note = f"{type(e).__name__}: {e}"[:1500]
            result = {"traceback": traceback.format_exc()[-3000:]}
        finally:
            stop_el.set()
            if kind in GPU_KINDS:
                self._gpu_lock.release()

        elapsed = round(time.time() - t0, 1)
        self._finish(job_id, status, note, result, elapsed)
        # 跑完顺手把新产物登记进库，避免界面要等下一次扫描
        try:
            if job.get("slug"):
                store.sync_outputs(job["slug"])
        except Exception:  # noqa: BLE001
            pass
        self._cancel_events.pop(job_id, None)
        self._procs.pop(job_id, None)

    def _finish(self, job_id: int, status: str, note: str,
                result: Any, elapsed: float) -> None:
        if status == "running":
            status = "failed"
        _update(job_id, status=status, note=(note or "")[:4000],
                result=_json(result) if result is not None else None,
                elapsed_seconds=elapsed,
                finished_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                progress=(1.0 if status == "ok" else None),
                progress_text=("完成" if status == "ok" else STATUS_META[status]["name"]))


#: 进程内单例（server.py 启动时 ``RUNNER.start()``）
RUNNER = JobRunner()
