"""小说发布工具 · 数据层。

数据在工作台统一库 ``data/hub.db`` 的 ``novel_pub_*`` 表。

★ 设计要点：
  1. **``steps_json`` 与执行状态分离**：
     - ``steps_json``  = **用户勾选了哪些**（一份 JSON 清单）
     - ``novel_pub_step_runs`` = **每步实际跑到哪**（状态/耗时/产物/错误）
     → 两者分开，才能做到「只跑勾选的」+「能续跑」+「能单步重跑」。
  2. 步骤顺序固定（``STEP_ORDER``），保证「先复查、后出图、再成片」。
  3. 步骤之间有**依赖**：summary_images 依赖 summary_plan；video 依赖 summary_images。
     → 依赖不满足时**不自动补跑**（那会违背「只跑勾选的」），而是报错提示。
"""
from __future__ import annotations

import json
from typing import Any

from hub import db

# ── 步骤定义（★ 前端的勾选清单就照这个顺序）─────────────

#: 步骤 key → 中文名
STEP_LABELS: dict[str, str] = {
    "consistency":    "连贯性复查",
    "summary_plan":  "摘要分镜方案",
    "cover":         "生成封面",
    "summary_images": "生成摘要漫画图",
    "video":         "合成漫画视频",
    "music":         "添加配乐",
    "manju":         "打标进漫剧流程",
}

#: 步骤执行顺序（★ 固定顺序，便于「接着跑」）
STEP_ORDER: list[str] = [
    "consistency",
    "summary_plan",
    "cover",
    "summary_images",
    "video",
    "music",
    "manju",
]

#: 每步的预估耗时（秒）—— ★ 前端必须显示，不然用户以为卡死
STEP_ETA: dict[str, int] = {
    "consistency":    60,      # 10-60s
    "summary_plan":  20,      # 秒级（LLM）
    "cover":         720,     # 5-12 分钟（FLUX）
    "summary_images": 720,    # 每张 5-12 分钟
    "video":         300,     # 几分钟
    "music":         40,      # 几十秒
    "manju":         10,      # 秒级
}

#: 每步说明（前端 tooltip）
STEP_HINTS: dict[str, str] = {
    "consistency":    "重新分析全书连贯性；发现问题就打标并停在这里，不继续出图",
    "summary_plan":   "把全书关键信息压成漫画分镜方案（LLM，秒级）；先看方案再决定出不出图",
    "cover":          "生成 1-2 张竖版封面（FLUX，每张 5-12 分钟）",
    "summary_images": "按分镜方案逐张出摘要漫画图（每张 5-12 分钟）",
    "video":          "把漫画图 + 正文做成竖版视频",
    "music":          "给视频加配乐",
    "manju":          "打标并创建本地漫剧项目（去漫剧模块继续加工）",
}

#: 步骤依赖（★ 依赖不满足就报错，不自动补跑）
STEP_DEPS: dict[str, list[str]] = {
    "consistency":    [],
    "summary_plan":  [],
    "cover":         [],
    "summary_images": ["summary_plan"],
    "video":         ["summary_images"],
    "music":         ["video"],
    "manju":         [],
}

#: 平台清单
PLATFORMS: dict[str, dict[str, Any]] = {
    "xhs": {
        "name": "小红书",
        "title_limit": 38,          # ★ 小红书标题 ≤38 字（中文按 2 算 → 实际 ≤19 个汉字）
        "body_limit": 1000,
        "image_limit": 18,
        "default_real_publish": True,
        "note": "图文笔记，全量配图；标题短",
    },
    "zhihu": {
        "name": "知乎",
        "title_limit": 100,
        "body_limit": 20000,
        "image_limit": 2,           # ★ 用户原话：回答 + 1~2 张配图
        "default_real_publish": False,   # ★ 反爬严格 → 默认不真发
        "note": "回答/回复某个问题，不是发帖；需要先选问题",
    },
    "douyin": {
        "name": "抖音",
        "title_limit": 55,
        "body_limit": 1000,
        "image_limit": 1,
        "default_real_publish": False,   # ★ 需要账号权限 → 默认不真发
        "note": "漫画视频 + 配乐",
    },
}

#: 任务状态
TASK_STATUS: dict[str, str] = {
    "draft":     "草稿",
    "running":   "进行中",
    "preview":   "待确认",
    "ready":     "可发布",
    "published": "已发布",
    "failed":    "失败",
    "skipped":   "已跳过",
}

#: 步骤状态
STEP_STATUS: dict[str, str] = {
    "pending": "待执行",
    "running": "执行中",
    "done":    "已完成",
    "failed":  "失败",
    "skipped": "已跳过",
}


# ── JSON 小工具 ──────────────────────────────────────────

def _loads(raw: Any, default: Any = None) -> Any:
    if raw in (None, ""):
        return default if default is not None else []
    if isinstance(raw, (list, dict)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default if default is not None else []


def _dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


# ── 步骤清单（★ 核心）────────────────────────────────────

def default_steps() -> dict[str, bool]:
    """默认勾选清单。

    ★ 只勾「连贯性复查」——**默认不跑任何生图**（本地模型很贵）。
    """
    return {k: False for k in STEP_ORDER} | {"consistency": True}


def normalize_steps(raw: Any) -> dict[str, bool]:
    """把前端传来的勾选清单规范化：只保留已知步骤，值转 bool。"""
    data = _loads(raw, {}) or {}
    if not isinstance(data, dict):
        data = {}
    out = {k: False for k in STEP_ORDER}
    for k in STEP_ORDER:
        if k in data:
            out[k] = bool(data[k])
    return out


def selected_steps(steps: dict[str, bool]) -> list[str]:
    """按固定顺序返回**已勾选**的步骤。"""
    return [k for k in STEP_ORDER if steps.get(k)]


def ensure_schema() -> None:
    """兜底建表：直接跑本模块的迁移文件。

    ★ 正常路径是 ``hub.db.migrate()``（工作台启动时统一跑）。
      本模块被**单独启动**时，如果工作台没起，迁移不会跑 →
      这里直接把 ``066_novel_publisher.sql`` 执行一遍（幂等）。
    """
    from pathlib import Path

    from hub import paths as hub_paths

    mig = hub_paths.MIGRATIONS_DIR / "066_novel_publisher.sql"
    if not mig.is_file():
        raise FileNotFoundError(f"找不到迁移文件：{mig}")
    sql = mig.read_text(encoding="utf-8")
    conn = db.get_conn()
    try:
        conn.executescript(sql)
        conn.commit()
    finally:
        conn.close()


# ── 任务 ────────────────────────────────────────────────

def _row_to_task(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["steps"] = normalize_steps(d.pop("steps_json", None))
    d["options"] = _loads(d.pop("options_json", None), {}) or {}
    d["images"] = _loads(d.pop("images_json", None), []) or []
    d["platform_name"] = PLATFORMS.get(d.get("platform", ""), {}).get("name",
                                                                    d.get("platform"))
    d["status_label"] = TASK_STATUS.get(d.get("status", ""), d.get("status"))
    d["selected_steps"] = selected_steps(d["steps"])
    return d


def create_task(*, book_slug: str, platform: str,
                steps: Any = None, title: str = "", body: str = "",
                options: Any = None) -> dict[str, Any]:
    """新建一个发布任务。"""
    if platform not in PLATFORMS:
        raise ValueError(f"不支持的平台：{platform}")
    st = normalize_steps(steps) if steps is not None else default_steps()
    cur = db.execute(
        "INSERT INTO novel_pub_tasks (book_slug, platform, status, title, body,"
        " steps_json, options_json) VALUES (?,?,?,?,?,?,?)",
        (book_slug, platform, "draft", title or "", body or "",
         _dumps(st), _dumps(options or {})),
    )
    task_id = int(cur)
    for step in STEP_ORDER:
        db.execute(
            "INSERT OR IGNORE INTO novel_pub_step_runs (task_id, step, status)"
            " VALUES (?,?,?)", (task_id, step, "pending"))
    return get_task(task_id)


def get_task(task_id: int) -> dict[str, Any]:
    row = db.query_one("SELECT * FROM novel_pub_tasks WHERE id=?", (task_id,))
    if not row:
        raise ValueError(f"没有这个发布任务：{task_id}")
    task = _row_to_task(row)
    task["step_runs"] = list_step_runs(task_id)
    return task


def list_tasks(*, book_slug: str = "", platform: str = "",
               limit: int = 100) -> list[dict[str, Any]]:
    sql = "SELECT * FROM novel_pub_tasks"
    where: list[str] = []
    params: list[Any] = []
    if book_slug:
        where.append("book_slug=?")
        params.append(book_slug)
    if platform:
        where.append("platform=?")
        params.append(platform)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    rows = db.query(sql, params)
    out = []
    for r in rows:
        t = _row_to_task(r)
        t["step_runs"] = list_step_runs(int(t["id"]))
        out.append(t)
    return out


def update_task(task_id: int, **fields: Any) -> dict[str, Any]:
    """更新任务字段。``steps`` / ``options`` / ``images`` 会自动序列化。"""
    allowed = {
        "status", "title", "body", "video_path", "preview_path",
        "published_url", "published_id", "publish_log", "flagged",
        "flag_reason", "book_slug", "platform",
    }
    sets: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        if k == "steps":
            sets.append("steps_json=?")
            params.append(_dumps(normalize_steps(v)))
        elif k == "options":
            sets.append("options_json=?")
            params.append(_dumps(v or {}))
        elif k == "images":
            sets.append("images_json=?")
            params.append(_dumps(v or []))
        elif k in allowed:
            sets.append(f"{k}=?")
            params.append(v)
    if not sets:
        return get_task(task_id)
    sets.append("updated_at=datetime('now','localtime')")
    params.append(task_id)
    db.execute(f"UPDATE novel_pub_tasks SET {', '.join(sets)} WHERE id=?",
               params)
    return get_task(task_id)


def delete_task(task_id: int) -> None:
    db.execute("DELETE FROM novel_pub_step_runs WHERE task_id=?", (task_id,))
    db.execute("DELETE FROM novel_pub_comic_plans WHERE task_id=?", (task_id,))
    db.execute("DELETE FROM novel_pub_tasks WHERE id=?", (task_id,))


# ── 步骤执行记录 ────────────────────────────────────────

def _row_to_run(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["result"] = _loads(d.pop("result_json", None), {}) or {}
    d["step_label"] = STEP_LABELS.get(d.get("step", ""), d.get("step"))
    d["status_label"] = STEP_STATUS.get(d.get("status", ""), d.get("status"))
    d["eta_seconds"] = STEP_ETA.get(d.get("step", ""), 0)
    return d


def list_step_runs(task_id: int) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT * FROM novel_pub_step_runs WHERE task_id=? ORDER BY id",
        (task_id,))
    out = [_row_to_run(r) for r in rows]
    # 按固定步骤顺序排（缺的补上 pending）
    by_step = {r["step"]: r for r in out}
    ordered = []
    for s in STEP_ORDER:
        if s in by_step:
            ordered.append(by_step.pop(s))
        else:
            ordered.append({
                "task_id": task_id, "step": s, "status": "pending",
                "step_label": STEP_LABELS.get(s, s),
                "status_label": STEP_STATUS["pending"],
                "eta_seconds": STEP_ETA.get(s, 0),
                "result": {}, "error": "", "message": "",
                "started_at": None, "finished_at": None, "duration_ms": 0,
            })
    return ordered


def get_step_run(task_id: int, step: str) -> dict[str, Any]:
    row = db.query_one(
        "SELECT * FROM novel_pub_step_runs WHERE task_id=? AND step=?",
        (task_id, step))
    if not row:
        raise ValueError(f"这个任务没有步骤记录：{step}")
    return _row_to_run(row)


def start_step(task_id: int, step: str) -> dict[str, Any]:
    db.execute(
        "INSERT INTO novel_pub_step_runs (task_id, step, status, started_at,"
        " error, message) VALUES (?,?,'running',datetime('now','localtime'),'','')"
        " ON CONFLICT(task_id, step) DO UPDATE SET status='running',"
        " started_at=datetime('now','localtime'), finished_at=NULL,"
        " duration_ms=0, error='', message=''",
        (task_id, step))
    return get_step_run(task_id, step)


def finish_step(task_id: int, step: str, *, ok: bool,
                result: Any = None, error: str = "",
                message: str = "") -> dict[str, Any]:
    """标记步骤完成或失败。★ 失败原文如实存。

    ★ 耗时在 Python 里算（SQL 里 julianday 相减会踩「INSERT 没有
      started_at 列 → DO UPDATE 里引用不到」的坑）。
    """
    started = get_step_run(task_id, step).get("started_at")
    duration_ms = _elapsed_ms(started)
    status = "done" if ok else "failed"
    payload = _dumps(result or {})
    db.execute(
        "INSERT INTO novel_pub_step_runs (task_id, step, status, finished_at,"
        " duration_ms, result_json, error, message)"
        " VALUES (?,?,?,datetime('now','localtime'),?,?,?,?)"
        " ON CONFLICT(task_id, step) DO UPDATE SET status=excluded.status,"
        " finished_at=excluded.finished_at, duration_ms=excluded.duration_ms,"
        " result_json=excluded.result_json, error=excluded.error,"
        " message=excluded.message",
        (task_id, step, status, duration_ms, payload, error or "",
         message or ""))
    return get_step_run(task_id, step)


def _elapsed_ms(started_at: Any) -> int:
    """从 started_at（本地时间字符串）算到现在的毫秒数。"""
    if not started_at:
        return 0
    from datetime import datetime
    try:
        t0 = datetime.strptime(str(started_at), "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return 0
    return max(0, int((datetime.now() - t0).total_seconds() * 1000))


def reset_step(task_id: int, step: str) -> None:
    """把一步打回 pending（用于「单独重跑」）。"""
    db.execute(
        "INSERT INTO novel_pub_step_runs (task_id, step, status, error, message)"
        " VALUES (?,?,'pending','','')"
        " ON CONFLICT(task_id, step) DO UPDATE SET status='pending',"
        " error='', message='', started_at=NULL, finished_at=NULL,"
        " duration_ms=0", (task_id, step))


def skip_step(task_id: int, step: str, message: str = "") -> None:
    db.execute(
        "INSERT INTO novel_pub_step_runs (task_id, step, status, message)"
        " VALUES (?,?,'skipped',?)"
        " ON CONFLICT(task_id, step) DO UPDATE SET status='skipped', message=?",
        (task_id, step, message, message))


# ── 摘要分镜方案 ────────────────────────────────────────

def save_comic_plan(task_id: int, *, panels: list[dict[str, Any]],
                    source_digest: str = "") -> dict[str, Any]:
    body = _dumps(panels)
    db.execute(
        "INSERT INTO novel_pub_comic_plans (task_id, panel_count, panels_json,"
        " source_digest) VALUES (?,?,?,?)"
        " ON CONFLICT(task_id) DO UPDATE SET panel_count=?, panels_json=?,"
        " source_digest=?, updated_at=datetime('now','localtime')",
        (task_id, len(panels), body, source_digest, len(panels), body,
         source_digest))
    return get_comic_plan(task_id)


def get_comic_plan(task_id: int) -> dict[str, Any]:
    row = db.query_one(
        "SELECT * FROM novel_pub_comic_plans WHERE task_id=?", (task_id,))
    if not row:
        return {"task_id": task_id, "panel_count": 0, "panels": [],
                "source_digest": "", "created_at": None}
    d = dict(row)
    d["panels"] = _loads(d.get("panels_json"), []) or []
    d.pop("panels_json", None)
    return d


def delete_comic_plan(task_id: int) -> None:
    db.execute("DELETE FROM novel_pub_comic_plans WHERE task_id=?", (task_id,))
