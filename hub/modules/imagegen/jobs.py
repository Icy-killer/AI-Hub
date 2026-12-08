"""贾虎 AI 工作台 · 本地生图 · 出图任务（异步 + 实时进度）。

问题：FLUX 出图要 4-8 分钟，同步 HTTP 请求会让界面「干等」，用户以为卡死。
做法：把 ``server.generate()`` 丢进后台线程，接口只回 ``job_id``；
前端轮询 ``/api/job?id=`` 拿阶段、百分比、已用时间、排队数。

进度来源两路：
  1. **ComfyUI WebSocket**（首选）—— 真采样步数 ``progress value/max``
  2. **按经验耗时估算**（兜底）—— 没收到 WS 事件时用 elapsed / 预期耗时

任务只放内存（进程内），重启即丢；已完成的出图记录仍落在 ``imagegen_outputs``。
"""
from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Callable

from . import comfy

# 经验耗时（秒）：实测得到的「每步 + 固定开销」，只用于兜底估算
_PER_STEP = {
    "zimage": 7.5,
    "flux": 9.5,
}
_OVERHEAD = {
    "t2i": 8.0,
    "character": 14.0,
    "inpaint": 14.0,
    "i2i": 12.0,
}

_JOBS: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()
_MAX_KEEP = 40


def _estimate_seconds(req: dict[str, Any]) -> float:
    mode = str(req.get("mode") or "t2i")
    engine = "zimage" if str(req.get("engine") or "") == "zimage" else "flux"
    if mode == "t2i" and engine == "zimage":
        per = _PER_STEP["zimage"]
    else:
        per = _PER_STEP["flux"]
    steps = int(req.get("steps") or (8 if engine == "zimage" else 24))
    return _OVERHEAD.get(mode, 12.0) + per * max(1, min(steps, 60))


_QUEUE_CACHE: dict[str, Any] = {"t": 0.0, "v": {"running": 0, "pending": 0}}


def _queue_cached(ttl: float = 3.0) -> dict[str, Any]:
    """队列状态缓存 3 秒 —— 前端 0.8s 轮询一次，别把 ComfyUI 打爆。"""
    if time.time() - float(_QUEUE_CACHE["t"]) < ttl:
        return _QUEUE_CACHE["v"]            # type: ignore[return-value]
    try:
        _QUEUE_CACHE["v"] = comfy.queue_status()
    except Exception:      # noqa: BLE001
        pass
    _QUEUE_CACHE["t"] = time.time()
    return _QUEUE_CACHE["v"]                # type: ignore[return-value]


def _prune() -> None:
    if len(_JOBS) <= _MAX_KEEP:
        return
    done = [j for j in _JOBS.values() if j["status"] in ("ok", "error", "cancelled")]
    done.sort(key=lambda j: j.get("finished_at") or 0)
    for j in done[: max(0, len(_JOBS) - _MAX_KEEP)]:
        _JOBS.pop(j["id"], None)


def submit(req: dict[str, Any], runner: Callable[..., dict[str, Any]]) -> str:
    """提交一个出图任务，返回 job_id。``runner`` 即 ``server.generate``。"""
    job_id = uuid.uuid4().hex[:12]
    job: dict[str, Any] = {
        "id": job_id,
        "mode": str(req.get("mode") or "t2i"),
        "title": str(req.get("_title") or ""),
        "status": "queued",
        "stage": "排队中",
        "progress": 0.0,
        "step": 0,
        "steps_total": 0,
        "expected_s": round(_estimate_seconds(req)),
        "created_at": time.time(),
        "started_at": 0.0,
        "finished_at": 0.0,
        "result": None,
        "error": "",
        "prompt_id": "",
        "cancel_requested": False,
        "req": req,
    }
    with _LOCK:
        _JOBS[job_id] = job
        _prune()

    def _cb(ev: dict[str, Any]) -> None:
        _apply_event(job, ev)

    def _on_prompt(pid: str) -> None:
        job["prompt_id"] = pid
        job["stage"] = "已进队列"
        if job["cancel_requested"]:
            comfy.cancel_prompt(pid)

    def _run() -> None:
        job["status"] = "running"
        job["started_at"] = time.time()
        job["stage"] = "提交工作流"
        try:
            if job["cancel_requested"]:
                raise RuntimeError("已取消")
            res = runner(req, on_event=_cb, on_prompt=_on_prompt,
                         cancel_check=lambda: bool(job["cancel_requested"]))
            job["result"] = res
            job["status"] = "ok"
            job["stage"] = "完成"
            job["progress"] = 1.0
            q = res.get("queue") if isinstance(res, dict) else None
            if isinstance(q, dict):
                job["queue"] = q
        except Exception as e:      # noqa: BLE001
            msg = friendly_error(str(e))
            if job["cancel_requested"]:
                job["status"] = "cancelled"
                job["stage"] = "已取消"
                job["error"] = "已取消"
            else:
                job["status"] = "error"
                job["stage"] = "失败"
                job["error"] = msg
        finally:
            job["finished_at"] = time.time()

    threading.Thread(target=_run, name=f"imagegen-job-{job_id}", daemon=True).start()
    return job_id


_QUEUE_STAGES = {"排队中", "已进队列", "提交工作流", "", "取消中…"}


def _apply_event(job: dict[str, Any], ev: dict[str, Any]) -> None:
    stage = str(ev.get("stage") or "")
    if stage:
        job["stage"] = stage
    if stage and stage not in _QUEUE_STAGES and not job.get("exec_started_at"):
        # 真正开始执行了（加载模型 / 编码 / 采样…），从这一刻起算 ETA
        job["exec_started_at"] = time.time()
    value = int(ev.get("value") or 0)
    total = int(ev.get("max") or 0)
    if total > 0:
        job["step"] = value
        job["steps_total"] = total
        # 采样步数映射到 8%..92% 区间，首尾留给加载与保存
        job["progress"] = round(0.08 + 0.84 * min(1.0, value / total), 3)
    elif stage and job["progress"] < 0.05:
        job["progress"] = 0.05


def get(job_id: str) -> dict[str, Any] | None:
    job = _JOBS.get(job_id)
    if not job:
        return None
    return view(job)


def view(job: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    started = job.get("started_at") or job.get("created_at") or now
    end = job.get("finished_at") or now
    elapsed = max(0.0, end - started)
    expected = float(job.get("expected_s") or 1)
    progress = float(job.get("progress") or 0)
    # 兜底：WebSocket 没给步数时，用经验耗时估一个大概进度（永远不到 100）
    if job["status"] == "running" and job.get("steps_total", 0) <= 0:
        exec_start = job.get("exec_started_at") or 0
        ran = (end - exec_start) if exec_start else 0.0
        cap = 0.9 if exec_start else 0.55      # 还在排队就不该走到 90%
        progress = max(progress, min(cap, 0.05 + 0.85 * (ran / max(expected, 1))))
    # 进度只许前进：估算值切到真实步数时会回落，看着像卡退
    if job["status"] == "running":
        progress = max(progress, float(job.get("hw") or 0))
        job["hw"] = progress
    eta = 0
    if job["status"] == "running":
        exec_start = job.get("exec_started_at") or 0
        if exec_start:
            eta = max(0, int(expected - (end - exec_start)))
        else:
            eta = int(expected)          # 还在排队，只能报一个大约值
    queue = _queue_cached() if job["status"] in ("queued", "running") else {"running": 0, "pending": 0}
    return {
        "id": job["id"],
        "mode": job["mode"],
        "title": job.get("title", ""),
        "status": job["status"],
        "stage": job.get("stage", ""),
        "progress": round(min(1.0, max(0.0, progress)), 3),
        "step": job.get("step", 0),
        "steps_total": job.get("steps_total", 0),
        "elapsed_s": round(elapsed, 1),
        "expected_s": round(expected, 1),
        "eta_s": eta,
        "error": job.get("error", ""),
        "result": job.get("result"),
        "queue": queue,
    }


def cancel(job_id: str) -> dict[str, Any]:
    job = _JOBS.get(job_id)
    if not job:
        return {"ok": False, "error": "没有这个任务"}
    job["cancel_requested"] = True
    if job["status"] in ("queued", "running"):
        pid = job.get("prompt_id") or ""
        detail = {}
        if pid:
            detail = comfy.cancel_prompt(pid)
        job["stage"] = "取消中…"
        return {"ok": True, "message": detail.get("message") or "已请求取消"}
    return {"ok": True, "message": "任务已结束"}


def recent(limit: int = 12) -> list[dict[str, Any]]:
    items = sorted(_JOBS.values(), key=lambda j: j.get("created_at") or 0, reverse=True)
    return [view(j) for j in items[:limit]]


# ---------------------------------------------------------------- 错误翻译

_HINTS: list[tuple[tuple[str, ...], str]] = [
    (("out of memory", "outofmemory", "not enough memory", "allocation on device",
      "mps backend out of memory", "insufficient memory", "oom"),
     "内存 / 显存不够。可以把尺寸降到 768×768 或 512×512，把步数降到 8-12，"
     "先关掉其他占内存的程序（浏览器标签、视频剪辑），再点一次。"),
    (("timeout", "超时", "timed out"),
     "等太久了（默认 30 分钟）。可能是队列里有别的任务在跑，"
     "或者首次加载模型特别慢；再点一次通常就快了。"),
    (("connection refused", "连不上", "urlopen error"),
     "连不上 ComfyUI 引擎。到「工作流」页看一下引擎状态，点「启动引擎」再试。"),
    (("no such file", "not found", "不存在"),
     "文件找不到了（可能被移动或删除）。重新上传一次图片再试。"),
    (("node_errors", "节点错误", "提交失败 http 400"),
     "ComfyUI 拒绝了这套工作流，通常是某个模型文件缺失。"
     "到「工作流」页看「模型体检」，把缺失的模型补上。"),
]


def friendly_error(msg: str) -> str:
    low = (msg or "").lower()
    for keys, hint in _HINTS:
        if any(k in low for k in keys):
            return f"{msg.strip()[:300]}\n\n👉 {hint}"
    return (msg or "未知错误").strip()[:600]
