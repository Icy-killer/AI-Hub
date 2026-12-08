"""小说书写台 · FastAPI 服务。

    python server.py --port 8925

流程（与用户描述一一对应）：
    思路/设定 → 人物补全 → 风格选择/蒸馏 → 写正文 → 角色 AI 校验
    → 去 AI 味 → 导出 txt / EPUB（可配封面）

API：
    风格库     GET  /api/styles          POST /api/styles/{key}
    蒸馏       POST /api/distill/file    POST /api/distill/url
               GET  /api/distill         GET  /api/distill/{id}
    小说       GET  /api/books           POST /api/books
               GET  /api/books/{slug}    PATCH /api/books/{slug}
               DELETE /api/books/{slug}
    人物补全   POST /api/books/{slug}/protagonist
    章节       GET  /api/books/{slug}/chapters
               POST /api/books/{slug}/chapters
               PATCH /api/books/{slug}/chapters/{cid}
               DELETE /api/books/{slug}/chapters/{cid}
    写作       POST /api/books/{slug}/write     （流式 SSE）
    校验       POST /api/books/{slug}/review
    连贯性复查  GET  /api/books/{slug}/consistency   （机械 + LLM 复核）
                POST /api/books/{slug}/consistency   （只跑机械，快）
    重新修正   POST /api/books/{slug}/revise         （按问题重写某章）
    去 AI 味   POST /api/books/{slug}/deai
    导出       POST /api/books/{slug}/export
    封面       POST /api/books/{slug}/cover
    AI 味体检   POST /api/ai-score

数据在工作台统一库 ``data/hub.db`` 的 ``novel_*`` 表。
模型走工作台统一层 ``hub.ai_service``（本模块不持密钥）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

MODULE_DIR = Path(__file__).resolve().parent
HUB_ROOT = MODULE_DIR.parent.parent.parent

if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from fastapi import (Body, FastAPI, File, Form, HTTPException,  # noqa: E402
                     UploadFile)
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,  # noqa: E402
                               StreamingResponse)
from fastapi.staticfiles import StaticFiles  # noqa: E402

from hub import db  # noqa: E402
from hub.modules.novel import (ai_helper, consistency,  # noqa: E402
                                exporter, leak_guard as LG, paths, reader,
                                store)
from hub.modules.novel import style_analyzer as SA  # noqa: E402

APP_NAME = "小说书写台"
VERSION = "v1.0"
DEFAULT_PORT = paths.DEFAULT_PORT


@asynccontextmanager
async def lifespan(_app: FastAPI):
    paths.ensure_dirs()
    try:
        n = store.seed_builtin_styles()
        if n:
            print(f"[novel] 已写入 {n} 个内置风格预设")
    except Exception as exc:  # noqa: BLE001
        print(f"[novel] 内置风格初始化失败：{exc}")
    yield


app = FastAPI(title=APP_NAME, version=VERSION, docs_url="/docs",
              redoc_url="/redoc", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"])


# ── SSE 工具 ────────────────────────────────────────────

def _sse(event: str, data: Any) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


def _sse_headers() -> dict[str, str]:
    return {"Cache-Control": "no-cache", "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Content-Type": "text/event-stream; charset=utf-8"}


# ── 风格库 ──────────────────────────────────────────────

@app.get("/api/styles")
async def api_styles():
    return {"ok": True, "styles": store.list_styles()}


@app.get("/api/styles/{key}")
async def api_style(key: str):
    s = store.get_style(key)
    if not s:
        raise HTTPException(404, f"没有这个风格：{key}")
    return {"ok": True, "style": s}


@app.post("/api/styles/{key}")
async def api_save_style(key: str, body: dict = Body(...)):
    """手工写一份风格说明书（用户自定义）。"""
    g = body.get("guidelines") or {}
    if isinstance(g, str):
        try:
            g = json.loads(g)
        except (TypeError, ValueError):
            g = {"自定义": g}
    store.upsert_style(key, body.get("name") or key, body.get("kind") or "custom",
                        description=body.get("description") or "",
                        guidelines=g)
    return {"ok": True, "style": store.get_style(key)}


# ── 蒸馏 ────────────────────────────────────────────────

async def _do_distill(*, source_kind: str, source_name: str, source_path: str = "",
                       source_url: str = "", style_key: str = "",
                       style_name: str = "") -> dict[str, Any]:
    """跑一次蒸馏。

    ★★ **必须在 async 函数里**（2026-12-04 修的真 bug）：
      原来整个函数用 ``asyncio.to_thread`` 跑，但里面调了 ``await_ai_distill``
      （async）→ 在同步线程里拿到的是 **coroutine 对象**，
      报 "Object of type coroutine is not JSON serializable"。
      → 改法：**文件读取/网页抓取**放线程（慢，IO 密集），
        **AI 调用**留在 async 主线程（必须 await）。
    """
    did = store.create_distill({
        "style_key": style_key or None, "source_kind": source_kind,
        "source_name": source_name, "source_path": source_path,
        "source_url": source_url, "status": "running", "step": "读入"})
    try:
        if source_kind == "url":
            store.update_distill(did, step="抓取网页")
            title, text = await asyncio.to_thread(reader.fetch_url, source_url)
            source_name = source_name or title
            store.update_distill(did, source_name=source_name)
        else:
            store.update_distill(did, step="读取文件")
            text = await asyncio.to_thread(reader.read_any, source_path)

        if not text.strip():
            raise reader.ReadError("内容是空的，没法分析")

        store.update_distill(did, step="清理正文",
                             word_count=store.count_words(text))
        body = SA.extract_content(text)

        store.update_distill(did, step="统计特征")
        fingerprint = SA.analyze_text(body)
        sample = SA.pick_samples(body)

        store.update_distill(did, step="AI 蒸馏", fingerprint=fingerprint)
        guidelines = await ai_helper.distill_style(sample, fingerprint)

        key = style_key or f"user-{did}"
        name = style_name or (source_name or "自蒸馏风格")
        store.upsert_style(key, name, "distilled",
                            description=f"从《{source_name}》蒸馏的文风"
                                        if source_name else "自蒸馏文风",
                            guidelines=guidelines, fingerprint=fingerprint,
                            sample_source=source_name,
                            sample_path=source_path,
                            word_count=store.count_words(body))
        store.update_distill(did, status="done", step="完成",
                             style_key=key, guidelines=guidelines,
                             message="蒸馏完成")
        return {"ok": True, "distill_id": did, "style_key": key,
                "style": store.get_style(key), "fingerprint": fingerprint}
    except Exception as exc:  # noqa: BLE001
        store.update_distill(did, status="failed", step="失败",
                             message=str(exc)[:400])
        raise


@app.post("/api/distill/file")
async def api_distill_file(file: UploadFile = File(...),
                           style_key: str = Form(""),
                           style_name: str = Form("")):
    """上传一本书 → 蒸馏文风。"""
    paths.ensure_dirs()
    name = Path(file.filename or "sample.txt").name
    dest = paths.SAMPLES_DIR / f"{int(time.time())}-{name}"
    data = await file.read()
    dest.write_bytes(data)
    return await _do_distill(source_kind="file", source_name=name,
                             source_path=str(dest), style_key=style_key,
                             style_name=style_name)


@app.post("/api/distill/url")
async def api_distill_url(body: dict = Body(...)):
    """给一个链接 → 读取后蒸馏文风。"""
    url = str(body.get("url") or "").strip()
    if not url:
        raise HTTPException(400, "请给一个链接")
    return await _do_distill(source_kind="url",
                             source_name=body.get("name") or "",
                             source_url=url,
                             style_key=str(body.get("style_key") or ""),
                             style_name=str(body.get("style_name") or ""))


@app.get("/api/distill")
async def api_distill_list():
    return {"ok": True, "items": store.list_distills()}


@app.get("/api/distill/{did}")
async def api_distill_get(did: int):
    d = store.get_distill(did)
    if not d:
        raise HTTPException(404, "没有这个蒸馏任务")
    return {"ok": True, "item": d}


# ── 小说 ────────────────────────────────────────────────

@app.get("/api/books")
async def api_books():
    return {"ok": True, "books": store.list_books()}


@app.post("/api/books")
async def api_create_book(body: dict = Body(...)):
    try:
        book = store.create_book(body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    paths.ensure_book_dirs(book["slug"])
    store.update_book(book["slug"], {"source_root":
                                     str(paths.book_dir(book["slug"]))})
    return {"ok": True, "book": store.get_book(book["slug"])}


@app.get("/api/books/{slug}")
async def api_book(slug: str):
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    return {"ok": True, "book": b,
            "chapters": store.list_chapters(b["id"])}


@app.patch("/api/books/{slug}")
async def api_update_book(slug: str, body: dict = Body(...)):
    b = store.update_book(slug, body)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    return {"ok": True, "book": b}


@app.delete("/api/books/{slug}")
async def api_delete_book(slug: str):
    ok = store.delete_book(slug)
    if not ok:
        raise HTTPException(404, f"找不到小说：{slug}")
    return {"ok": True}


@app.post("/api/books/{slug}/protagonist")
async def api_enrich(slug: str):
    """AI 补全人物设定。"""
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    try:
        data = await ai_helper.enrich_protagonist(b)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"人物补全失败：{exc}") from None
    store.update_book(slug, {"protagonist_ai": data,
                             "stage": "writing", "status": "outlining"})
    return {"ok": True, "protagonist_ai": data,
            "book": store.get_book(slug)}


# ── 章节 ────────────────────────────────────────────────

@app.get("/api/books/{slug}/chapters")
async def api_chapters(slug: str):
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    return {"ok": True, "chapters": store.list_chapters(b["id"])}


@app.post("/api/books/{slug}/chapters")
async def api_add_chapter(slug: str, body: dict = Body(...)):
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    idx = int(body.get("chapter_index") or 0)
    if idx <= 0:
        cur = store.list_chapters(b["id"])
        idx = (max((int(c["chapter_index"]) for c in cur), default=0) + 1)
    cid = store.upsert_chapter(b["id"], idx, body)
    return {"ok": True, "chapter": store.get_chapter(cid)}


@app.patch("/api/books/{slug}/chapters/{cid}")
async def api_update_chapter(slug: str, cid: int, body: dict = Body(...)):
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    ch = store.get_chapter(cid)
    if not ch or int(ch["book_id"]) != int(b["id"]):
        raise HTTPException(404, "找不到这个章节")
    store.upsert_chapter(b["id"], int(ch["chapter_index"]), body)
    return {"ok": True, "chapter": store.get_chapter(cid)}


@app.delete("/api/books/{slug}/chapters/{cid}")
async def api_delete_chapter(slug: str, cid: int):
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    ch = store.get_chapter(cid)
    if not ch or int(ch["book_id"]) != int(b["id"]):
        raise HTTPException(404, "找不到这个章节")
    store.delete_chapter(cid)
    return {"ok": True}


# ── 写作（流式）─────────────────────────────────────────

@app.post("/api/books/{slug}/write")
async def api_write(slug: str, body: dict = Body(...)):
    """写一章（SSE 流式：stage → delta → done）。"""
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")

    idx = int(body.get("chapter_index") or 0)
    words = int(body.get("words") or 2000)
    outline = str(body.get("outline") or "")
    style_id = str(body.get("style_id") or b.get("style_id") or "")
    if idx <= 0:
        cur = store.list_chapters(b["id"])
        idx = (max((int(c["chapter_index"]) for c in cur), default=0) + 1)

    chapters = store.list_chapters(b["id"])
    style = store.get_style(style_id) if style_id else None
    if style is None and b.get("style_distilled"):
        style = {"guidelines": b.get("style_distilled")}

    async def gen():
        yield _sse("stage", {"stage": "准备", "message": "整理人物卡与风格…"})
        try:
            res = await ai_helper.write_chapter(
                b, chapters, idx, words=words, style=style, outline=outline)
        except Exception as exc:  # noqa: BLE001
            yield _sse("error", {"message": f"写作失败：{exc}"})
            return
        content = res.get("content") or ""
        yield _sse("stage", {"stage": "生成",
                             "message": f"第{idx}章完成，{len(content)} 字"})
        # 分块吐字（让前端能显示进度）
        step = 120
        for i in range(0, len(content), step):
            yield _sse("delta", {"text": content[i:i + step]})
            await asyncio.sleep(0.01)
        cid = store.upsert_chapter(b["id"], idx, {
            # ★ title 不带"第N章"前缀（界面统一加）——否则会出现「第1章 第1章」
            "title": res.get("title") or "", "content": content,
            "summary": res.get("summary"),
            "continuity": res.get("continuity"),
            "status": "written"})
        store.update_book(slug, {"stage": "review", "status": "writing"})
        leak = res.get("leak_check")
        yield _sse("done", {"chapter": store.get_chapter(cid),
                            "word_count": store.count_words(content),
                            "leak_check": leak})

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers=_sse_headers())


# ── 校验 ────────────────────────────────────────────────

@app.post("/api/books/{slug}/review")
async def api_review(slug: str):
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    chapters = store.list_chapters(b["id"])
    if not chapters:
        raise HTTPException(400, "还没有章节可以校验")
    try:
        data = await ai_helper.review_book(b, chapters)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"校验失败：{exc}") from None
    rid = store.add_review(b["id"], "final",
                           score=float(data.get("score") or 0),
                           summary=str(data.get("summary") or ""),
                           issues=data.get("issues") or [])
    # 把校验意见写回各章
    for c in chapters:
        issues = [i for i in (data.get("issues") or [])
                  if f"第{int(c['chapter_index'])}章" in str(i.get("where", ""))]
        if issues:
            store.upsert_chapter(b["id"], int(c["chapter_index"]),
                                 {"review_notes": issues})
    store.update_book(slug, {"stage": "deai", "status": "reviewing"})
    return {"ok": True, "review_id": rid, "review": data,
            "reviews": store.list_reviews(b["id"])}


# ── 连贯性复查（机械 + LLM 复核）────────────────────────

@app.post("/api/books/{slug}/consistency")
async def api_consistency_mechanical(slug: str, body: dict = Body(default={})):
    """**只跑机械检查**（快，不调 LLM）。

    body:
      - ``apply_auto_fix``: true → 同时应用 ``auto_fixable`` 的机械修正
    """
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    chapters = store.list_chapters(b["id"])
    if not chapters:
        raise HTTPException(400, "还没有章节可以检查")
    res = await asyncio.to_thread(consistency.run_checks, chapters, b)
    issues = consistency.with_keys(res["issues"])

    applied = None
    if body.get("apply_auto_fix"):
        applied = await asyncio.to_thread(
            store.apply_auto_fixes, b["id"], chapters, issues)
        # 修正后重跑一次，确认真的修掉了
        chapters2 = store.list_chapters(b["id"])
        res2 = await asyncio.to_thread(consistency.run_checks, chapters2, b)
        issues2 = consistency.with_keys(res2["issues"])
        rid = store.add_consistency_review(
            b["id"], issues=issues2, summary=res2["summary"])
        return {"ok": True, "review_id": rid, "issues": issues2,
                "summary": res2["summary"], "stats": res2["stats"],
                "applied": applied, "before_issues": issues}

    rid = store.add_consistency_review(
        b["id"], issues=issues, summary=res["summary"])
    store.merge_chapter_issues(b["id"], issues)
    return {"ok": True, "review_id": rid, "issues": issues,
            "summary": res["summary"], "stats": res["stats"]}


@app.get("/api/books/{slug}/consistency")
async def api_consistency_full(slug: str):
    """跑机械检查 + LLM 复核，返回**合并后**的问题清单。

    ★ 每条 issue 带 layer / where / quote / basis / auto_fixable。
    """
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    chapters = store.list_chapters(b["id"])
    if not chapters:
        raise HTTPException(400, "还没有章节可以检查")

    # 1) 机械检查
    mech = await asyncio.to_thread(consistency.run_checks, chapters, b)
    mech_issues = consistency.with_keys(mech["issues"])

    # 2) LLM 复核（机械发现 + 补充只有人能看出的问题）
    llm_review: dict[str, Any] = {}
    llm_issues: list[dict[str, Any]] = []
    llm_error = ""
    try:
        llm_review = await ai_helper.review_book(b, chapters, mech_issues)
        llm_issues = llm_review.get("issues") or []
    except Exception as exc:  # noqa: BLE001
        llm_error = str(exc)

    # 3) 合并（LLM 可否决机械发现）
    merged = consistency.merge_issues(mech_issues, llm_issues)
    merged = [store.normalize_issue(m) for m in merged]

    rid = store.add_consistency_review(
        b["id"], issues=merged,
        summary=str(llm_review.get("summary") or mech["summary"]),
        score=(float(llm_review.get("score") or 0) or None))
    store.merge_chapter_issues(b["id"], merged)

    by_layer: dict[str, int] = {}
    by_sev: dict[str, int] = {}
    for m in merged:
        by_layer[m["layer"]] = by_layer.get(m["layer"], 0) + 1
        by_sev[m["severity"]] = by_sev.get(m["severity"], 0) + 1
    return {
        "ok": True,
        "review_id": rid,
        "issues": merged,
        "summary": str(llm_review.get("summary") or mech["summary"]),
        "score": llm_review.get("score"),
        "stats": {
            "chapters": len(chapters),
            "issues": len(merged),
            "by_layer": by_layer,
            "by_severity": by_sev,
            "auto_fixable": sum(1 for m in merged if m.get("auto_fixable")),
            "mechanical": len(mech_issues),
            "llm": len(llm_issues),
        },
        "mechanical_summary": mech["summary"],
        "llm_error": llm_error,
    }


# ── 按问题清单重写某章 ──────────────────────────────────

@app.post("/api/books/{slug}/revise")
async def api_revise(slug: str, body: dict = Body(...)):
    """按问题清单**重写指定的一章**（其它章不动）。

    body:
      - ``chapter_index``: int（必填）—— 要重写第几章
      - ``issues``: list —— 可选；不给就用最近一次连贯性复查的清单
      - ``apply``: bool —— true 才真的覆盖正文；否则只出「修订稿」预览
      - ``auto_fix_first``: bool —— 先做机械一键修正，再让 LLM 重写

    ★ **重写后自动再跑一次连贯性检查**，确认问题真的修掉了。
    """
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    chapters = store.list_chapters(b["id"])
    if not chapters:
        raise HTTPException(400, "还没有章节")

    idx = int(body.get("chapter_index") or 0)
    if idx <= 0:
        raise HTTPException(400, "请指定要重写第几章（chapter_index）")
    target = next((c for c in chapters
                   if int(c.get("chapter_index") or 0) == idx), None)
    if not target:
        raise HTTPException(404, f"找不到第 {idx} 章")

    # 问题清单：优先用 body 里的，否则用最近一次复查
    issues = body.get("issues")
    if not issues:
        last = store.latest_consistency(b["id"])
        issues = (last or {}).get("issues") or []
    if not issues:
        raise HTTPException(
            400, "没有问题清单可修 —— 先跑一次连贯性复查（GET /consistency）")

    # 先做机械一键修正（可选）
    auto = None
    if body.get("auto_fix_first"):
        auto = await asyncio.to_thread(
            store.apply_auto_fixes, b["id"], chapters, issues)
        chapters = store.list_chapters(b["id"])

    style = None
    style_id = str(b.get("style_id") or "")
    if style_id:
        style = store.get_style(style_id)
    if style is None and b.get("style_distilled"):
        style = {"guidelines": b.get("style_distilled")}

    try:
        res = await ai_helper.revise_chapter(b, chapters, idx, issues,
                                              style=style)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"重写失败：{exc}") from None

    applied = bool(body.get("apply"))
    if applied:
        store.upsert_chapter(b["id"], idx, {
            "content": res["content"], "status": "written"})

    # ★★★ 重写后**再跑一次连贯性检查** —— 确认问题真的修掉了
    chapters_after = store.list_chapters(b["id"])
    recheck = await asyncio.to_thread(consistency.run_checks, chapters_after, b)
    recheck_issues = consistency.with_keys(recheck["issues"])

    # 对比：这次重写针对的问题，在复查里还在不在？
    target_keys = {str(i.get("issue_key") or "") for i in issues
                   if f"第{idx}章" in str(i.get("where") or "")}
    still = [i for i in recheck_issues
             if f"第{idx}章" in str(i.get("where") or "")
             and (not i.get("issue_key") or i["issue_key"] in target_keys)]
    fixed = len(target_keys) - len(still)

    # 其它章有没有被动过？（★ 必须确认「只有这一章变了」）
    untouched = []
    for c in chapters:
        ci = int(c.get("chapter_index") or 0)
        if ci == idx:
            continue
        c2 = next((x for x in chapters_after
                   if int(x.get("chapter_index") or 0) == ci), None)
        if c2 and str(c2.get("content") or "") != str(c.get("content") or ""):
            untouched.append(ci)

    out = {
        "ok": True,
        "applied": applied,
        "chapter_index": idx,
        "preview": res["content"],
        "original": res["original"],
        "changes": res["changes"],
        "fixed_by_llm": res["fixed"],
        "unfixed_by_llm": res["unfixed"],
        "auto_fix": auto,
        "recheck": {
            "summary": recheck["summary"],
            "stats": recheck["stats"],
            "issues": recheck_issues,
            "still_unfixed": still,
            "fixed_count": fixed,
            "target_count": len(target_keys),
            "verified": len(still) == 0,
        },
        "other_chapters_changed": untouched,
    }
    if applied:
        store.add_review(b["id"], "revise", chapter_id=target.get("id"),
                         summary=f"第{idx}章按连贯性问题清单重写",
                         issues=still)
    return out


# ── 去 AI 味 ────────────────────────────────────────────

@app.post("/api/books/{slug}/deai")
async def api_deai(slug: str, body: dict = Body(default={})):
    """去 AI 味（默认只出**建议**，apply=true 才覆盖正文）。"""
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    chapters = store.list_chapters(b["id"])
    if not chapters:
        raise HTTPException(400, "还没有章节")
    apply = bool(body.get("apply"))
    try:
        res = await ai_helper.de_ai(b, chapters)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"去 AI 味失败：{exc}") from None
    out = []
    for item in res.get("chapters") or []:
        cid = item.get("chapter_id")
        if apply and cid:
            store.upsert_chapter(b["id"], int(item["chapter_index"]),
                                 {"content": item["content"],
                                  "status": "finalized"})
            store.add_review(b["id"], "deai", chapter_id=cid,
                             before_ai=item.get("score_before"),
                             after_ai=item.get("score_after"))
        out.append({k: v for k, v in item.items() if k != "content"}
                   | {"preview": (item.get("content") or "")[:600]})
    store.update_book(slug, {"stage": "export",
                             "status": "polishing" if apply else "reviewing"})
    return {"ok": True, "applied": apply, "chapters": out,
            "avg_before": _avg([i.get("score_before") for i in
                                (res.get("chapters") or [])]),
            "avg_after": _avg([i.get("score_after") for i in
                               (res.get("chapters") or [])])}


def _avg(nums: list[Any]) -> float:
    vals = [float(n) for n in nums if isinstance(n, (int, float))]
    return round(sum(vals) / len(vals), 1) if vals else 0.0


# ── 导出 ────────────────────────────────────────────────

@app.post("/api/books/{slug}/export")
async def api_export(slug: str, body: dict = Body(default={})):
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    chapters = store.list_chapters(b["id"])
    if not chapters:
        raise HTTPException(400, "还没有章节可以导出")
    fmt = str(body.get("format") or "txt").lower()
    if fmt not in ("txt", "epub"):
        raise HTTPException(400, "只支持 txt / epub")
    out_dir = paths.book_dir(slug) / "exports"
    res = await asyncio.to_thread(
        exporter.export_book, b, chapters, fmt=fmt,
        cover_path=body.get("cover_path") or b.get("cover_path"),
        out_dir=out_dir)
    store.update_book(slug, {"txt_path" if fmt == "txt" else "epub_path":
                             res["path"]})
    return {"ok": True, **res}


@app.get("/api/books/{slug}/download")
async def api_download(slug: str, fmt: str = "txt"):
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    p = Path(b.get("txt_path") or b.get("epub_path") or "")
    if not p.is_file():
        raise HTTPException(404, "还没导出过，先点「导出」")
    if fmt == "epub" and b.get("epub_path"):
        p = Path(b["epub_path"])
    return FileResponse(str(p), filename=p.name)


# ── 封面 ────────────────────────────────────────────────

@app.post("/api/books/{slug}/cover")
async def api_cover(slug: str, body: dict = Body(default={})):
    """生成封面（调本机生图模块 8916）。"""
    b = store.get_book(slug)
    if not b:
        raise HTTPException(404, f"找不到小说：{slug}")
    import urllib.error
    import urllib.request

    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        prompt = (f"小说封面，{b.get('genre') or ''}风格，"
                  f"主题：{b.get('theme') or b.get('title') or ''}，"
                  f"简洁有质感，不要文字")
    base = "http://127.0.0.1:8916"
    payload = {"prompt": prompt, "engine": str(body.get("engine") or "flux"),
               "width": 832, "height": 1216}
    req = urllib.request.Request(f"{base}/api/job",
                                 data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            job = json.loads(r.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"调生图模块失败：{exc}") from None
    return {"ok": True, "job": job, "prompt": prompt}


@app.post("/api/leak-check")
async def api_leak_check(body: dict = Body(...)):
    """防泄漏自检：给一段文字 + 一本参考书，判断有没有照抄。

    ★ 用于「手动粘贴一段文字，检查它是不是抄的」。
    """
    text = str(body.get("text") or "")
    src = str(body.get("source") or "")
    if not text:
        raise HTTPException(400, "请给要检查的文字")
    if not src:
        raise HTTPException(400, "请给参考作品（文本或路径）")
    if not Path(src).is_file():
        return {"ok": True, **LG.guard(src, text)}
    try:
        src_text = reader.read_any(src, max_chars=200_000)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"读参考作品失败：{exc}") from None
    return {"ok": True, **LG.guard(src_text, text)}


# ── AI 味体检（单段）────────────────────────────────────

@app.post("/api/ai-score")
async def api_ai_score(body: dict = Body(...)):
    text = str(body.get("text") or "")
    return {"ok": True, **SA.ai_score(text)}


# ── 页面 ────────────────────────────────────────────────

@app.get("/health")
async def health():
    return {"ok": True, "app": APP_NAME, "version": VERSION}


@app.get("/", response_class=HTMLResponse)
async def index():
    f = paths.WEB_DIR / "index.html"
    if not f.is_file():
        return HTMLResponse("<h1>小说书写台</h1><p>页面文件缺失</p>",
                            status_code=500)
    return HTMLResponse(f.read_text(encoding="utf-8"))


def _mount_static() -> None:
    """挂静态资源（★ 必须在所有路由之后）。

    ★ 2026-12-04 修：原来用 ``app.mount(f"/{name}", StaticFiles(directory=父目录))``
      逐个挂共享层文件 —— **这是错的**：
      把目录挂到 ``/v5-tokens.css`` 这个路径上，文件实际在
      ``/v5-tokens.css/v5-tokens.css``，浏览器请求 ``/v5-tokens.css`` 会 307 到
      ``/v5-tokens.css/`` 再 404（实测 curl -L 得到 404）→ **页面样式全丢**。

    → 改成和其他模块一致：把模块自己的 ``web/`` 整个挂到 ``/static``，
      共享层的副本由 ``hub/scripts/sync_shared_css.py`` 同步进这个目录。
      （原来的 ``/novel-static`` 保留，兼容旧链接。）
    """
    web = paths.WEB_DIR
    if web.is_dir():
        app.mount("/static", StaticFiles(directory=str(web)), name="static")
        app.mount("/novel-static", StaticFiles(directory=str(web)),
                  name="novel-static")


_mount_static()


def main() -> None:
    import uvicorn
    ap = argparse.ArgumentParser(description=f"{APP_NAME} 服务")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    paths.ensure_dirs()
    try:
        store.seed_builtin_styles()
    except Exception:  # noqa: BLE001
        pass
    print(f"[novel] {APP_NAME} {VERSION} → http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
