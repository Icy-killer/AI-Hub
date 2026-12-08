"""文档美化 · 服务入口。

端口 8924。

**五块内容**
----------
1. **上传与解析** —— pptx/docx/xlsx/txt/md/csv → 结构化内容（保留语义结构）
2. **美化输出** —— 6 种风格预设 → PPT / Word / Excel / HTML
3. **★ 汇报对象决定内容逻辑** —— 对领导 / 对平级 / 对下级，三套提纲完全不同
4. **★ AI 追加检验** —— 逐页截图 → 多模态模型看 → 问题清单 + 建议修法
5. **★ 反 AI 痕迹 skill** —— 黑名单清洗 + AI 改写 + 0-100 打分

**信任边界**
------------
- 内容重组可以由 AI 做，但**不编造**原文没有的事实和数字。
- AI 不可用 → 规则兜底（``knowledge.fallback_outline``），并标 ``ai_fallback=1``。
- 没有多模态模型 → 只做文本/结构校验，并明说降级原因。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from fastapi import Body, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from hub.modules.docbeautify import ai_helper, anti_ai, engine, renderer
from hub.modules.docbeautify import knowledge as K
from hub.modules.docbeautify import parser as P
from hub.modules.docbeautify import paths as db_paths  # noqa: F401
from hub.modules.docbeautify import settings as SET
from hub.modules.docbeautify import store

APP_NAME = "文档美化"
VERSION = "v1.0"

HERE = Path(__file__).resolve().parent
WEB_DIR = HERE / "web"

app = FastAPI(title=APP_NAME, version=VERSION)


# ================================================================
# ★ v15 生成进度（内存态，给前端「流程示意」实时刷新用）
# ================================================================
# 流程的六个阶段 —— 前端照这个顺序画步骤条
PIPELINE_STAGES = [
    ("upload",  "上传",   "把原始文件传上来"),
    ("parse",   "解析",   "拆出标题层级、正文、表格、图表数据"),
    ("plan",    "选风格", "定配色、字体、版式和汇报逻辑"),
    ("layout",  "排版",   "按目标长度裁内容并计算版面"),
    ("illus",   "出图",   "本地扩散模型生成配图"),
    ("export",  "出稿",   "写成 PPT / Word / Excel / HTML"),
]

# task_id → {"stage": key, "pct": int, "msg": str, "done": bool, "error": str}
_PROGRESS: dict[int, dict[str, Any]] = {}


def _set_progress(tid: int, stage: str, pct: int = 0,
                  msg: str = "", done: bool = False,
                  error: str = "") -> None:
    _PROGRESS[tid] = {"stage": stage, "pct": int(pct), "msg": msg,
                       "done": bool(done), "error": error,
                       "at": time.time()}


def _clear_progress(tid: int) -> None:
    _PROGRESS.pop(tid, None)


@app.get("/api/progress")
def api_progress(task_id: int = Query(...)) -> dict[str, Any]:
    """查询某个任务的生成进度（阶段 / 百分比 / 当前在做什么）。"""
    st = _PROGRESS.get(int(task_id))
    return {
        "task_id": int(task_id),
        "stages": [{"key": k, "label": lab, "desc": d}
                   for k, lab, d in PIPELINE_STAGES],
        "progress": st or {"stage": "", "pct": 0, "msg": "", "done": False,
                           "error": ""},
    }


# ================================================================
# 基础
# ================================================================
@app.get("/health")
def health() -> dict[str, Any]:
    try:
        env = renderer.probe_env()
        return {
            "status": "healthy", "app": APP_NAME, "version": VERSION,
            "stats": {
                "tasks": len(store.list_tasks(limit=1000)),
                "styles": len(K.STYLES),
                "audiences": len(K.AUDIENCE_OUTLINES),
                "renderer": env.get("renderer", "none"),
                "renderer_note": env.get("note", ""),
            },
        }
    except Exception as e:       # noqa: BLE001
        return {"status": "degraded", "app": APP_NAME, "version": VERSION,
                "error": str(e)}


@app.get("/api/meta")
def api_meta() -> dict[str, Any]:
    """界面需要的全部元信息。"""
    env = renderer.probe_env()
    return {
        "styles": K.list_styles(),
        "audiences": K.list_audiences(),
        "out_formats": K.output_formats(),
        "page_kinds": K.PAGE_KINDS,
        "inputs": list(db_paths.ALLOWED_INPUT_EXT),
        "max_upload_mb": db_paths.MAX_UPLOAD_BYTES // (1024 * 1024),
        "env": env,
        "anti_ai": {
            "jargon_count": len(anti_ai.JARGON_BLACKLIST),
            "empty_adj_count": len(anti_ai.EMPTY_ADJ),
            "pattern_count": len(anti_ai.TEMPLATE_PATTERNS),
            "max_sentence_chars": anti_ai.MAX_SENTENCE_CHARS,
            "max_para_chars": anti_ai.MAX_PARA_CHARS,
            "sample_jargon": list(anti_ai.JARGON_BLACKLIST.items())[:12],
        },
        # ★ v15（2026-12-02）：生成设置项（篇幅长度 / 追加配图）
        **SET.length_meta(),
    }


@app.get("/api/env")
def api_env(smoke: bool = Query(False, description="跑一次真实转换自检")) -> dict[str, Any]:
    """★ 环境自检端点（2026-12-06）。

    返回 ``probe_env()`` 的**全量**结果：
    - 渲染工具链（soffice / pdftoppm / PyMuPDF / Playwright / qlmanage）
    - soffice **版本号**（真跑 ``--version`` 拿的）
    - **每种格式**（pptx/docx/xlsx/html）当前能不能渲染、走的哪条降级链
    - **修复建议**：缺什么就给对应命令，用户能一键照做

    ``?smoke=1`` 额外跑一次真实的 pptx→PDF 转换（验「找得到」不等于「能用」）。
    """
    env = renderer.probe_env()
    if smoke:
        from hub.modules.docbeautify import env_probe
        env["smoke"] = env_probe.smoke_test()
    return env


# ================================================================
# 上传
# ================================================================
@app.post("/api/upload")
async def api_upload(file: UploadFile = File(...),
                     audience: str = Form("leader"),
                     style_key: str = Form("business"),
                     out_format: str = Form("")) -> dict[str, Any]:
    """上传原文件 → 解析 → 落盘 → 建任务。"""
    name = os.path.basename(file.filename or "upload")
    ext = os.path.splitext(name)[1].lower()
    if ext not in db_paths.ALLOWED_INPUT_EXT:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的格式 {ext or '（无扩展名）'}，"
                   f"可用：{', '.join(db_paths.ALLOWED_INPUT_EXT)}")

    # ★ 大小保护：边读边数，超过上限立刻停
    data = bytearray()
    limit = db_paths.MAX_UPLOAD_BYTES
    chunk = 1024 * 256
    while True:
        part = await file.read(chunk)
        if not part:
            break
        data.extend(part)
        if len(data) > limit:
            raise HTTPException(
                status_code=413,
                detail=f"文件超过 {limit // (1024 * 1024)}MB 上限")
    if not data:
        raise HTTPException(status_code=400, detail="文件是空的")

    uid = uuid.uuid4().hex[:10]
    safe = re.sub(r"[^\w一-龥.-]", "_", os.path.splitext(name)[0])[:48]
    stored = db_paths.UPLOAD_DIR / f"{uid}_{safe}{ext}"
    stored.write_bytes(bytes(data))

    parsed = P.parse_file(str(stored))
    if parsed.get("error") and not parsed.get("blocks"):
        raise HTTPException(status_code=400, detail=parsed["error"])
    aud = audience if audience in K.AUDIENCE_OUTLINES else "leader"
    st = style_key if style_key in K.STYLES else "business"
    ofmt = out_format or ""
    if ofmt not in ("pptx", "docx", "xlsx", "html"):
        ofmt = (K.suggest_out_formats(ext) or ["pptx"])[0]

    tid = store.create_task({
        "title": parsed.get("title") or safe,
        "source_name": name,
        "source_ext": ext,
        "source_path": str(stored),
        "source_size": len(data),
        "source_kind": parsed.get("kind", "text"),
        "out_format": ofmt,
        "style_key": st,
        "audience": aud,
        "anti_ai": 1,
        "source_json": parsed,
        "outline_json": {},
        "status": "pending",
    })
    # ★ v15：上传解析完成 → 记进度，前端的流程条能立刻亮起前两步
    _set_progress(tid, "parse", 15,
                  f"解析完成：{name}（{len(parsed.get('blocks') or [])} 个块）",
                  done=True)
    return {
        "ok": True, "task_id": tid,
        "source": {
            "name": name, "ext": ext, "size": len(data),
            "kind": parsed.get("kind"),
            "title": parsed.get("title"),
            "stats": parsed.get("stats", {}),
            "outline": (parsed.get("outline") or [])[:30],
            "preview": P.summarize(parsed, 2600),
        },
        "suggest_out_formats": K.suggest_out_formats(ext),
        "audience": aud, "style_key": st, "out_format": ofmt,
    }


# ================================================================
# 生成
# ================================================================
@app.post("/api/generate")
async def api_generate(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """生成美化成品。

    body: ``{task_id, style_key, audience, out_format, anti_ai, settings}``

    ★ v15（2026-12-02）：新增 ``settings``：
      - ``settings.length``      → 篇幅长度（pptx 页数 / docx 字数 / xlsx 行数 / html 章节数）
      - ``settings.illustrations`` → 是否追加配图（走本机 imagegen 扩散模型）
    """
    tid = int(data.get("task_id") or 0)
    if not tid:
        raise HTTPException(status_code=400, detail="缺 task_id")
    task = store.get_task(tid)
    if not task:
        raise HTTPException(status_code=404, detail="找不到这个任务")

    style_key = str(data.get("style_key") or task.get("style_key") or "business")
    if style_key not in K.STYLES:
        raise HTTPException(status_code=400, detail=f"未知风格 {style_key}")
    audience = str(data.get("audience") or task.get("audience") or "leader")
    if audience not in K.AUDIENCE_OUTLINES:
        raise HTTPException(status_code=400, detail=f"未知汇报对象 {audience}")
    out_format = str(data.get("out_format") or task.get("out_format") or "pptx")
    if out_format not in ("pptx", "docx", "xlsx", "html"):
        raise HTTPException(status_code=400, detail=f"不支持的输出格式 {out_format}")
    anti_ai_on = bool(data.get("anti_ai", task.get("anti_ai", True)))

    # ★ v15：规范化设置（默认值 + 上限保护在这里做，前端传什么都安全）
    cfg = SET.normalize_settings(out_format, data.get("settings") or {})
    length = cfg["length"]
    ill = cfg["illustrations"]

    parsed = task.get("source_json") or {}
    if not parsed:
        parsed = P.parse_file(task.get("source_path") or "")
    summary = P.summarize(parsed)
    spec = K.get_outline(audience)
    style = K.get_style(style_key)

    t0 = time.time()
    store.update_task(tid, status="running", error="")
    ai_used = False
    ai_fallback = False
    outline: dict[str, Any] = {}

    # ---- 1. 按对象重组提纲 ----
    _set_progress(tid, "plan", 25, "按汇报对象重组提纲…")
    try:
        outline = await ai_helper.restructure_outline(parsed, audience, spec,
                                                      summary)
        ai_used = True
    except Exception as e:       # noqa: BLE001
        outline = K.fallback_outline(parsed, audience, spec)
        ai_fallback = True
        outline["fallback_reason"] = str(e)[:200]

    pages = outline.get("pages") or []

    # ---- 2. 反 AI 痕迹改写 ----
    rewrites: list[dict[str, Any]] = []
    all_hits: list[dict[str, Any]] = []
    if anti_ai_on:
        _set_progress(tid, "plan", 40, "反 AI 痕迹改写中…")
        pages = await _apply_anti_ai(pages, audience, style["name"],
                                     rewrites, all_hits)

    # ---- 3. 篇幅长度裁剪 ----
    _set_progress(tid, "layout", 55,
                  f"按目标长度裁剪（{length.get('label', '')}）…")
    pages = SET.apply_length(pages, out_format, length)

    # ---- 4. 追加配图（本地扩散模型）----
    illus_res: dict[str, Any] = {"ok": True, "count": 0, "degraded": False,
                                  "note": "", "files": [], "failed": 0}
    if ill.get("enabled") and pages:
        _set_progress(tid, "illus", 62, "本地模型出图…（这一步最慢）")

        def _illus_step(msg: str, done: int, total: int) -> None:
            pct = 62 + int(20 * (done / max(1, total)))
            _set_progress(tid, "illus", pct, msg)

        out_dir = _out_dir(task)
        illus_res = await SET.generate_illustrations(
            pages, ill, out_dir / "illustrations", on_step=_illus_step)
        if illus_res.get("files"):
            pages = SET.attach_illustrations(pages, illus_res["files"])

    # ---- 5. 生成成品 ----
    _set_progress(tid, "export", 85, "排版并写出成品…")
    out_name = _out_name(task, style_key, audience, out_format)
    out_path = str(_out_dir(task) / out_name)
    gen_result = {}
    try:
        gen_result = engine.generate(out_format, style_key, audience, pages, parsed,
                                     out_path, settings=cfg) or {}
    except Exception as e:       # noqa: BLE001
        store.update_task(tid, status="failed", error=str(e)[:400])
        _set_progress(tid, "export", 100, "", error=str(e)[:400])
        raise HTTPException(status_code=500, detail=f"生成失败：{e}")

    size = os.path.getsize(out_path) if os.path.exists(out_path) else 0
    duration = int((time.time() - t0) * 1000)

    # ---- 6. AI 味打分 ----
    score = 100
    score_report = ""
    if anti_ai_on:
        all_text = "\n".join(_pages_text(p) for p in pages)
        score, hits = anti_ai.score_text(all_text)
        score_report = anti_ai.build_report(score, hits)
        all_hits = hits
        store.add_score(tid, score, hits, rewrites, score_report)

    store.update_task(
        tid, status="done", out_path=out_path, out_name=out_name,
        out_size=size, style_key=style_key, audience=audience,
        out_format=out_format, outline_json={"pages": pages,
                                             "ai_used": ai_used,
                                             "fallback": ai_fallback,
                                             "fallback_reason":
                                                 outline.get("fallback_reason", "")},
        ai_used=1 if ai_used else 0, ai_fallback=1 if ai_fallback else 0,
        duration_ms=duration, error="")

    _set_progress(tid, "export", 100, f"完成：{len(pages)} 页 / "
                  f"{out_format.upper()}", done=True)
    return {
        "ok": True, "task_id": tid,
        "out_name": out_name, "out_size": size,
        "out_format": out_format,
        # ★ BUG（2026-12-02 修）：这里原来写成 f"/api/download/{tid}"，
        #   但下面的路由是 @app.get("/api/download") + ?task_id=  查询参数。
        #   → 前端「下载 PPTX」按钮 404，浏览器把 404 的 JSON 错误体
        #     （{"detail":"Not Found"}）当成成品存下来 → 用户看到"生成的是 json"。
        "download_url": f"/api/download?task_id={tid}",
        # ★ 2026-12-03：输出前几何验收结果（出界/重叠/文字溢出）
        "audit": gen_result.get("audit"),
        "pages": pages,
        "page_count": len(pages),
        "ai_used": ai_used, "ai_fallback": ai_fallback,
        "fallback_reason": outline.get("fallback_reason", ""),
        "anti_ai": {"enabled": anti_ai_on, "score": score,
                    "report": score_report,
                    "rewrite_count": len(rewrites),
                    "rewrites": rewrites[:20],
                    "hits": all_hits[:60]},
        # ★ v15：回显设置 + 配图结果（前端要显示「配了几张 / 降级没」）
        "settings": {
            "length": length,
            "illustrations": {
                "enabled": ill.get("enabled"),
                "count": ill.get("count"),
                "style": ill.get("style"),
                "style_label": ill.get("style_label"),
                "tier": ill.get("tier"),
                "tier_label": ill.get("tier_label"),
                "generated": illus_res.get("count", 0),
                "degraded": illus_res.get("degraded", False),
                "note": illus_res.get("note", ""),
                "failed": illus_res.get("failed", 0),
            },
        },
        "duration_ms": duration,
        "style": {"key": style_key, "name": style["name"]},
        "audience": audience,
    }


async def _apply_anti_ai(pages: list[dict[str, Any]], audience: str,
                         style_name: str, rewrites: list[dict[str, Any]],
                         all_hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对提纲里的文字做反 AI 痕迹改写（AI 改写 + 规则二次清洗）。

    ★ 并发跑：一次改写一个 LLM 往返，串行下来一页要点位就 1 分钟。
      这里把所有待改字段收集起来并发发，最多 6 个一批。
    """
    jobs: list[tuple[dict[str, Any], str, str]] = []   # (容器, 字段, 原文)
    for page in pages:
        lead = str(page.get("lead") or "").strip()
        if lead and lead != "原文未提及":
            jobs.append((page, "lead", lead))
        for b in (page.get("bullets") or []):
            for field in ("head", "text"):
                t = str(b.get(field) or "").strip()
                if t:
                    jobs.append((b, field, t))
        for s in (page.get("steps") or []):
            t = str(s.get("text") or "").strip()
            if t:
                jobs.append((s, "text", t))

    if not jobs:
        return pages

    sem = asyncio.Semaphore(6)

    async def one(container: dict[str, Any], field: str, text: str) -> None:
        async with sem:
            try:
                r = await ai_helper.rewrite_text(text, audience, style_name)
            except Exception as e:       # noqa: BLE001
                all_hits.append({"type": "error", "find": text[:40],
                                 "repl": str(e)[:80], "count": 1})
                return
            if r.get("text"):
                rewrites.append({"page": str(container.get("title") or ""),
                                 "field": field, "before": text[:160],
                                 "after": r["text"][:160]})
                container[field] = r["text"]
            all_hits.extend(r.get("hits") or [])

    await asyncio.gather(*(one(c, f, t) for c, f, t in jobs))
    return pages


def _pages_text(page: dict[str, Any]) -> str:
    out = [str(page.get("title") or ""), str(page.get("lead") or "")]
    for b in (page.get("bullets") or []):
        out.append(str(b.get("head") or ""))
        out.append(str(b.get("text") or ""))
    for s in (page.get("steps") or []):
        out.append(str(s.get("text") or ""))
    for k in (page.get("kpis") or []):
        out.append(str(k.get("name") or ""))
        out.append(str(k.get("value") or ""))
    return "\n".join(out)


def _out_name(task: dict[str, Any], style_key: str, audience: str,
              out_format: str) -> str:
    """成品文件名。

    ★ 2026-12-02 改：**去掉源文件扩展名**。
      原来会生成「初始文档.pptx_tech_leader_20261202.pptx」——
      中间那个 .pptx 是源文件的扩展名，看起来像"套娃"，
      用户以为是"把源文件改了名字"。现在源名只留主干。
    """
    raw = str(task.get("title") or "汇报材料")
    # 去掉源扩展名（初始文档.pptx → 初始文档）
    raw = re.sub(r"\.(pptx|docx|xlsx|html|md|txt|pdf|csv)$", "", raw, flags=re.I)
    base = re.sub(r"[^\w一-龥.-]", "_", raw)[:40] or "汇报材料"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return f"{base}_{style_key}_{audience}_{stamp}.{out_format}"


def _out_dir(task: dict[str, Any]) -> pathlib.Path:
    """★ 成品按任务分目录存放，不再全部堆在 outputs/ 根目录。

      原来 outputs/ 里几十个文件平铺，下载/清理/查找都很乱。
    """
    tid = int(task.get("id") or 0)
    d = db_paths.OUTPUT_DIR / f"task-{tid}"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ================================================================
# AI 检验
# ================================================================
@app.post("/api/inspect")
async def api_inspect(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """AI 追加检验：逐页截图 → 多模态模型看 → 问题清单。

    body: ``{task_id, use_ai}``
    """
    tid = int(data.get("task_id") or 0)
    if not tid:
        raise HTTPException(status_code=400, detail="缺 task_id")
    task = store.get_task(tid)
    if not task:
        raise HTTPException(status_code=404, detail="找不到这个任务")
    if not task.get("out_path") or not os.path.exists(task.get("out_path") or ""):
        raise HTTPException(status_code=400, detail="还没生成成品，先点生成")

    use_ai = bool(data.get("use_ai", True))
    outline = task.get("outline_json") or {}
    pages = outline.get("pages") or []

    t0 = time.time()
    try:
        result = await renderer.review_task(tid, pages, task["out_path"],
                                           task.get("out_format") or "pptx",
                                           use_ai=use_ai)
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=f"检验失败：{e}")

    store.clear_reviews(tid)
    for rec in result.get("results") or []:
        store.add_review(tid, rec)

    # 截图路径换成 web 能访问的相对 URL（/shots/xxx.png）
    for rec in result.get("results") or []:
        for k in ("thumb_path", "shot_path"):
            p = rec.get(k) or ""
            if p:
                rec[k] = "/shots/" + os.path.basename(p)

    total_issues = sum(len(r.get("issues") or [])
                       for r in result.get("results") or [])
    return {
        "ok": True, "task_id": tid,
        "renderer": result.get("renderer", ""),
        "degraded": bool(result.get("degraded")),
        "note": result.get("note", ""),
        "results": result.get("results") or [],
        "total_issues": total_issues,
        "duration_ms": int((time.time() - t0) * 1000),
    }


@app.get("/api/reviews")
def api_reviews(task_id: int = Query(...)) -> dict[str, Any]:
    items = store.list_reviews(task_id)
    for it in items:
        # 只给 web 能访问的相对路径
        for k in ("thumb_path", "shot_path"):
            p = it.get(k) or ""
            if p:
                it[k] = "/shots/" + os.path.basename(p)
    return {"items": items,
            "total_issues": sum(i.get("issue_count") or 0 for i in items)}


# ================================================================
# 任务
# ================================================================
@app.get("/api/tasks")
def api_tasks(limit: int = 60) -> dict[str, Any]:
    return {"items": store.list_tasks(limit)}


@app.get("/api/task")
def api_task(task_id: int = Query(...)) -> dict[str, Any]:
    t = store.get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="找不到这个任务")
    score = store.latest_score(task_id)
    return {"task": t, "score": score}


@app.delete("/api/task")
def api_delete_task(task_id: int = Query(...)) -> dict[str, Any]:
    store.delete_task(task_id)
    return {"ok": True}


@app.get("/api/download/{tid}")
def api_download_by_id(tid: int) -> Any:
    """按任务 id 下载（路径形式，兼容旧链接）。"""
    return api_download(task_id=tid)


@app.get("/api/download")
def api_download(task_id: int = Query(...)) -> Any:
    t = store.get_task(task_id)
    if not t or not t.get("out_path") or not os.path.exists(t["out_path"]):
        raise HTTPException(status_code=404, detail="成品不存在")
    return FileResponse(t["out_path"], filename=t.get("out_name") or "out",
                        media_type="application/octet-stream")


@app.get("/api/preview")
def api_preview(task_id: int = Query(...)) -> Any:
    """HTML 成品在线预览。"""
    t = store.get_task(task_id)
    if not t or not t.get("out_path") or not os.path.exists(t["out_path"]):
        raise HTTPException(status_code=404, detail="成品不存在")
    if (t.get("out_format") or "") != "html":
        raise HTTPException(status_code=400, detail="只有 HTML 成品能在线预览")
    return HTMLResponse(Path(t["out_path"]).read_text(encoding="utf-8"))


# ================================================================
# 反 AI 味：单独测一段
# ================================================================
@app.post("/api/anti-ai/check")
async def api_anti_ai_check(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """给一段文字打分 + 改写（用于界面上试效果）。"""
    text = str(data.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="文字不能为空")
    audience = str(data.get("audience") or "leader")
    score, hits = anti_ai.score_text(text)
    out: dict[str, Any] = {"score": score, "hits": hits,
                           "report": anti_ai.build_report(score, hits)}
    if data.get("rewrite", True):
        r = await ai_helper.rewrite_text(text, audience,
                                         str(data.get("style_name") or "商务汇报"))
        out["before"] = text
        out["after"] = r.get("text", text)
        out["ai_used"] = r.get("ai_used", False)
        out["rewrite_hits"] = r.get("hits", [])
        s2, h2 = anti_ai.score_text(out["after"])
        out["score_after"] = s2
    return out


# ================================================================
# 静态
# ================================================================
@app.get("/shots/{name}")
def api_shot(name: str) -> Any:
    """AI 检验的截图 / 缩略图。

    ★ 截图有三种位置：
      1. ``shots/thumbs/``  —— 缩略图
      2. ``shots/``         —— 原图
      3. ``work/task-N/``   —— 逐页渲染的原图（qlmanage 出的就是这里）
    """
    safe = os.path.basename(name)
    for d in (db_paths.THUMB_DIR, db_paths.SHOTS_DIR):
        p = d / safe
        if p.exists():
            return FileResponse(str(p))
    # work 目录下的逐页截图（文件名可能带 task 前缀）
    if db_paths.WORK_DIR.exists():
        for p in sorted(db_paths.WORK_DIR.rglob(safe)):
            if p.is_file():
                return FileResponse(str(p))
    raise HTTPException(status_code=404, detail="图不存在")


# ★ v5 共享层（v5-tokens.css / v5-themes.css / v5-core.css / v5-theme.js）
#   在 hub/web/ 下，是全站唯一真源 —— 本模块**不复制、不修改**，
#   直接挂载引用，保证和别的模块永远是同一份。
#   挂到 /v5/ 下（StaticFiles 挂单文件不行，必须挂目录）。
HUB_WEB_DIR = Path(__file__).resolve().parents[2] / "web"
if HUB_WEB_DIR.exists():
    app.mount("/v5", StaticFiles(directory=str(HUB_WEB_DIR)), name="v5")

if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")


# ================================================================
# 入口
# ================================================================
def main() -> None:
    ap = argparse.ArgumentParser(description="文档美化服务")
    ap.add_argument("--port", type=int, default=db_paths.PORT)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    import uvicorn
    env = renderer.probe_env()
    print("=" * 62)
    print(f"  {APP_NAME} · 本地服务已启动")
    print(f"  本机访问:    http://{args.host}:{args.port}")
    print(f"  渲染器:      {env.get('renderer')} —— {env.get('note')}")
    print(f"  风格:        {len(K.STYLES)} 种")
    print(f"  汇报对象:    {', '.join(K.AUDIENCE_NAMES.values())}")
    print("=" * 62)
    sys.stdout.flush()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
