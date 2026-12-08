"""小说发布工具 · FastAPI 服务。

    python server.py --port 8926

★★ 核心设计原则（用户反复强调）：
   1. **一切都是「可选择型」** —— 一篇小说**不跑**全部任务。
      勾了哪几步才跑哪几步；本地模型（FLUX 5-12 分钟/张）很贵。
   2. 每一步**独立触发**，已完成的步骤不重跑，出错能续跑。
   3. **发布前必须人工确认** —— ``publish`` 不带 ``confirm=true`` 一律拒绝。

API：
    概览       GET  /api/overview            （平台 / 登录态 / 步骤定义）
    小说       GET  /api/books               （小说书写台的书）
    平台       GET  /api/platforms
    登录态     GET  /api/login/{platform}
    任务       GET  /api/tasks                POST /api/tasks
               GET  /api/tasks/{id}           PATCH /api/tasks/{id}
               DELETE /api/tasks/{id}
    步骤       POST /api/tasks/{id}/steps/run       （只跑勾选的）
               POST /api/tasks/{id}/steps/{step}    （单步执行/重跑）
               GET  /api/tasks/{id}/steps/{step}/poll（异步出图轮询）
    分镜       GET  /api/tasks/{id}/comic-plan
    知乎问题   GET  /api/zhihu/search?q=
    预览       GET  /api/tasks/{id}/preview
    发布       POST /api/tasks/{id}/publish     （★ 需 confirm=true）

数据在工作台统一库 ``data/hub.db`` 的 ``novel_pub_*`` 表。
"""
from __future__ import annotations

import argparse
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

MODULE_DIR = Path(__file__).resolve().parent
HUB_ROOT = MODULE_DIR.parent.parent.parent

if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from fastapi import (Body, FastAPI, HTTPException, Query,  # noqa: E402
                     Request)
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import (FileResponse, HTMLResponse,  # noqa: E402
                               JSONResponse)
from fastapi.staticfiles import StaticFiles  # noqa: E402

from hub.modules.novel_publisher import (assets_gen, cookie_bridge,  # noqa: E402
                                          login_state, paths, steps, store)
from hub.modules.novel_publisher.publishers import (  # noqa: E402
    PlatformError, all_publishers, get_publisher)

APP_NAME = "小说发布工具"
VERSION = "v1.0"
DEFAULT_PORT = paths.DEFAULT_PORT


@asynccontextmanager
async def lifespan(_app: FastAPI):
    paths.ensure_dirs()
    # ★ 独立运行时也要把表建好（工作台启动时 hub.server 会跑一遍 migrate，
    #   但本模块也可能被单独启动 → 自己兜底）
    try:
        from hub import db
        db.migrate(verbose=False)
    except Exception as exc:  # noqa: BLE001
        print(f"[novel-pub] 迁移执行失败（继续）：{exc}")
        try:
            store.ensure_schema()
        except Exception as exc2:  # noqa: BLE001
            print(f"[novel-pub] 建表也失败：{exc2}")
    yield


app = FastAPI(title=APP_NAME, version=VERSION, docs_url="/docs",
              redoc_url="/redoc", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"])


# ── 概览 ────────────────────────────────────────────────

@app.get("/api/overview")
async def api_overview():
    """前端启动时拉一次：步骤定义、平台、登录态。"""
    return {
        "ok": True,
        "app": APP_NAME,
        "version": VERSION,
        "steps": [
            {
                "key": k,
                "label": store.STEP_LABELS.get(k, k),
                "hint": store.STEP_HINTS.get(k, ""),
                "eta_seconds": store.STEP_ETA.get(k, 0),
                "deps": store.STEP_DEPS.get(k, []),
            }
            for k in store.STEP_ORDER
        ],
        "platforms": all_publishers(),
        "login_states": await login_state.check_all(),
        "engines": assets_gen.ENGINES,
        "default_steps": store.default_steps(),
    }


@app.get("/api/platforms")
async def api_platforms():
    return {"ok": True, "platforms": all_publishers()}


@app.get("/api/login/{platform}")
async def api_login(platform: str):
    """某个平台的登录态（三态）。"""
    return {"ok": True, "login": await login_state.check_platform(platform)}


@app.get("/api/books")
async def api_books():
    """列出小说书写台里的书。"""
    books = steps.list_books()
    return {"ok": True, "books": books}


@app.get("/api/zhihu/search")
async def api_zhihu_search(q: str = Query("", description="搜索词"),
                           limit: int = 8):
    """搜知乎相关问题（让用户选一个来回答）。"""
    pub = get_publisher("zhihu")
    try:
        return pub.search_questions(q, limit=limit)   # type: ignore[attr-defined]
    except PlatformError as e:
        return {"ok": False, "questions": [], "error": str(e)}


@app.get("/api/browser-login/{platform}")
async def api_browser_login(platform: str, cdp_port: int = 9222):
    """看发布浏览器里这个站点的登录态（只回数量，不回明文）。"""
    return cookie_bridge.browser_login_state(platform, cdp_port=cdp_port)


# ── 任务 ────────────────────────────────────────────────

@app.get("/api/tasks")
async def api_tasks(book_slug: str = "", platform: str = ""):
    return {"ok": True, "tasks": store.list_tasks(book_slug=book_slug,
                                                  platform=platform)}


@app.post("/api/tasks")
async def api_create_task(body: dict = Body(...)):
    """新建发布任务。

    body: ``{book_slug, platform, steps:{...}, title, body, options:{...}}``
    """
    book_slug = str(body.get("book_slug") or "").strip()
    platform = str(body.get("platform") or "").strip().lower()
    if not book_slug:
        raise HTTPException(400, "没选小说")
    if platform not in store.PLATFORMS:
        raise HTTPException(400, f"不支持的平台：{platform}")

    # 默认文案：书名 + 梗概
    books = {b.get("slug"): b for b in steps.list_books()}
    book = books.get(book_slug) or {}
    title = str(body.get("title") or book.get("title") or "")[:200]
    text = str(body.get("body") or "")
    if not text:
        logline = str(book.get("logline") or "").strip()
        genre = str(book.get("genre") or "").strip()
        text = "\n".join(x for x in [logline, f"类型：{genre}" if genre else ""]
                         if x)

    try:
        task = store.create_task(
            book_slug=book_slug, platform=platform,
            steps=body.get("steps"), title=title, body=text,
            options=body.get("options") or {})
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True, "task": task}


@app.get("/api/tasks/{task_id}")
async def api_task(task_id: int):
    try:
        task = store.get_task(task_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    return {"ok": True, "task": task}


@app.patch("/api/tasks/{task_id}")
async def api_update_task(task_id: int, body: dict = Body(...)):
    """改文案 / 改勾选步骤 / 改平台选项。"""
    fields: dict[str, Any] = {}
    for k in ("title", "body", "status", "video_path", "images", "steps",
              "options"):
        if k in body:
            fields[k] = body[k]
    try:
        task = store.update_task(task_id, **fields)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    return {"ok": True, "task": task}


@app.delete("/api/tasks/{task_id}")
async def api_delete_task(task_id: int):
    try:
        store.get_task(task_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    store.delete_task(task_id)
    return {"ok": True, "deleted": task_id}


# ── 步骤 ────────────────────────────────────────────────

@app.post("/api/tasks/{task_id}/steps/run")
async def api_run_steps(task_id: int, body: dict = Body(default={})):
    """★ 「只跑勾选的步骤」。"""
    try:
        res = await steps.run_selected(
            task_id, force=bool(body.get("force")),
            opts=body.get("options") or {})
    except steps.StepError as e:
        raise HTTPException(400, str(e)) from e
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    return {"ok": res.get("ok", True), **res, "task": store.get_task(task_id)}


@app.post("/api/tasks/{task_id}/steps/{step}")
async def api_run_step(task_id: int, step: str, body: dict = Body(default={})):
    """★ 单步执行 / 单步重跑（``force=true`` 会无视「已完成」跳过）。"""
    try:
        res = await steps.run_step(
            task_id, step, force=bool(body.get("force")),
            opts=body.get("options") or {})
    except steps.StepError as e:
        # ★ 如实报错（带原文）
        return JSONResponse({"ok": False, "error": str(e), "step": step},
                            status_code=400)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    return {"ok": True, **res, "task": store.get_task(task_id)}


@app.get("/api/tasks/{task_id}/steps/{step}/poll")
async def api_poll_step(task_id: int, step: str):
    """★ 轮询异步出图步骤的进度。"""
    try:
        res = await steps.poll_step(task_id, step)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    return {"ok": res.get("ok", True), **res, "task": store.get_task(task_id)}


@app.get("/api/tasks/{task_id}/steps")
async def api_task_steps(task_id: int):
    try:
        task = store.get_task(task_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    return {"ok": True, "steps": task["step_runs"],
            "selected": task["selected_steps"]}


@app.get("/api/tasks/{task_id}/comic-plan")
async def api_comic_plan(task_id: int):
    """摘要漫画分镜方案。"""
    plan = store.get_comic_plan(task_id)
    return {"ok": True, "plan": plan}


# ── 预览 ────────────────────────────────────────────────

@app.get("/api/tasks/{task_id}/preview")
async def api_preview(task_id: int):
    """★ 预览：文案 + 图片 + 检查结果（**不外发**）。"""
    try:
        task = store.get_task(task_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e

    pub = get_publisher(task["platform"])
    opts = task.get("options") or {}
    try:
        info = pub.preview(task, opts)
    except Exception as exc:  # noqa: BLE001
        info = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    login = await login_state.check_platform(task["platform"])
    return {
        "ok": True,
        "task": task,
        "preview": info,
        "login": login,
        "images": task.get("images") or [],
        "video": task.get("video_path") or "",
    }


@app.post("/api/tasks/{task_id}/prepare")
async def api_prepare(task_id: int, body: dict = Body(default={})):
    """准备发布素材（不外发）。"""
    try:
        task = store.get_task(task_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    pub = get_publisher(task["platform"])
    opts = {**(task.get("options") or {}), **(body.get("options") or {})}
    try:
        res = pub.prepare(task, opts)
    except PlatformError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": f"{type(exc).__name__}: {exc}"},
                            status_code=400)
    return {"ok": True, "prepare": res, "task": store.get_task(task_id)}


# ── 发布（★ 安全第一）──────────────────────────────────

@app.post("/api/tasks/{task_id}/publish")
async def api_publish(task_id: int, body: dict = Body(default={})):
    """★ 真发布。**必须** ``confirm: true``，否则拒绝。"""
    if not bool(body.get("confirm")):
        return JSONResponse({
            "ok": False,
            "error": "发布是外部副作用操作（会发到公开平台），"
                     "必须显式传 confirm=true 才会执行。",
            "needs_confirm": True,
        }, status_code=400)

    try:
        task = store.get_task(task_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e

    pub = get_publisher(task["platform"])
    opts = {**(task.get("options") or {}), **(body.get("options") or {})}

    # ★ 发布前检查（cookie / 长度 / 素材）
    problems = pub.check(task, opts)
    login = await login_state.check_platform(task["platform"])
    if login.get("state") != "ok":
        problems.append(f"{login.get('label', '未登录')}："
                        f"{login.get('hint') or login.get('message', '')}")
    if problems:
        store.update_task(task_id, status="failed",
                          publish_log="发布前检查没通过：" + "；".join(problems))
        return JSONResponse({
            "ok": False, "error": "发布前检查没通过",
            "problems": problems, "login": login,
        }, status_code=400)

    # ★ 真发布
    try:
        res = pub.publish(task, opts)
    except PlatformError as e:
        store.update_task(task_id, status="failed", publish_log=str(e))
        return JSONResponse({"ok": False, "error": str(e),
                              "log": getattr(e, "log", "")},
                            status_code=400)
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}"
        store.update_task(task_id, status="failed", publish_log=msg)
        return JSONResponse({"ok": False, "error": msg}, status_code=400)

    # ── 回读 ──
    try:
        back = pub.readback({**task, "published_url": res.get("url", "")}, opts)
    except Exception:  # noqa: BLE001
        back = {"ok": True, "url": res.get("url", ""), "id": ""}

    url = str(back.get("url") or res.get("url") or "")
    pid = str(back.get("id") or res.get("id") or "")
    log = str(res.get("log") or "")
    store.update_task(task_id, status="published", published_url=url,
                      published_id=pid, publish_log=log)
    return {"ok": True, "published": True, "url": url, "id": pid,
            "log": log, "note": res.get("note") or "",
            "task": store.get_task(task_id)}


# ── 静态资源 ────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"ok": True, "app": APP_NAME, "version": VERSION}


@app.get("/media/{kind}/{name}")
async def media(kind: str, name: str):
    """本模块产物的静态访问（封面 / 摘要图 / 视频）。"""
    root = {
        "covers": paths.COVERS_DIR,
        "summary": paths.SUMMARY_DIR,
        "videos": paths.VIDEOS_DIR,
    }.get(kind)
    if not root:
        raise HTTPException(404, "没有这类资源")
    f = root / name
    if not f.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(str(f))


@app.get("/task-media/{task_id}/{kind}/{name}")
async def task_media(task_id: int, kind: str, name: str):
    """任务目录下的产物。"""
    root = paths.task_dir(task_id) / kind
    f = root / name
    if not f.is_file():
        raise HTTPException(404, "文件不存在")
    return FileResponse(str(f))


@app.get("/", response_class=HTMLResponse)
async def index():
    f = paths.WEB_DIR / "index.html"
    if not f.is_file():
        return HTMLResponse("<h1>小说发布工具</h1><p>页面文件缺失</p>",
                            status_code=500)
    return HTMLResponse(f.read_text(encoding="utf-8"))


def _mount_static() -> None:
    web = paths.WEB_DIR
    if web.is_dir():
        app.mount("/static", StaticFiles(directory=str(web)), name="static")


_mount_static()


def main() -> None:
    import uvicorn
    ap = argparse.ArgumentParser(description=f"{APP_NAME} 服务")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    paths.ensure_dirs()
    print(f"[novel-pub] {APP_NAME} {VERSION} → http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
