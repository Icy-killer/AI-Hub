"""小说发布工具 · 步骤执行器。

★★★ 核心保证（用户反复强调的三条）：

1. **只跑勾选的** —— ``task["steps"]`` 里没有的步骤，**一律不执行**。
   ★ 特别地：勾 ``consistency`` 时**绝不**调生图；勾 ``summary_plan`` 时
     **绝不**调生图。→ 本地模型很贵，不能顺手就跑。

2. **能续跑** —— 每步执行**前**先看 ``step_runs`` 里这一步是不是已经 ``done``：
   已经 done 的**跳过**（不重跑）。出错的步重跑时**只重跑这一步**。

3. **能单独重跑** —— ``run_step(task, step, force=True)`` 强制重跑某一步，
   其余步骤不受影响。

★ 依赖策略：``summary_images`` 依赖 ``summary_plan``、``video`` 依赖
  ``summary_images``、``music`` 依赖 ``video``。
  → 依赖没满足时**报错并说明该先跑哪步**，**不自动补跑**
    （自动补跑就违背了「只跑勾选的」）。

★ 生图是**异步**的（FLUX 5-12 分钟/张）→ 本执行器**提交后立刻返回**，
  由前端轮询 ``/api/tasks/{id}/steps/{step}/poll`` 把结果收回来。
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from hub.modules.novel_publisher import assets_gen, comic, paths, store

# ── 步骤执行签名：每个函数返回 (ok, result_dict, error_msg, human_msg) ──


class StepError(RuntimeError):
    """步骤失败。★ message 如实带原因。"""


async def _run_consistency(task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
    """连贯性复查 → 调小说书写台的复查引擎。

    ★ 那个 API 由另一个 agent 提供（``/api/books/{slug}/consistency``）。
      **还不存在时要优雅降级**（提示「连贯性复查功能不可用，跳过」），不要崩。
    """
    slug = str(task.get("book_slug") or "")
    if not slug:
        raise StepError("任务没有关联小说")

    base = assets_gen.novel_base()
    # ★ 中文 slug 必须 URL 编码（urllib 不会自动做）
    from urllib.parse import quote
    url = f"{base}/api/books/{quote(slug, safe='')}/consistency"

    payload: dict[str, Any] | None = None
    try:
        import urllib.error
        import urllib.request
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            raw = r.read().decode("utf-8", errors="replace")
        payload = json.loads(raw)
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:300]
        except Exception:  # noqa: BLE001
            pass
        if e.code == 404:
            return {
                "available": False,
                "ok": True,
                "skipped": True,
                "reason": "连贯性复查功能不可用（小说书写台还没提供该接口）",
                "detail": body,
            }
        raise StepError(
            f"连贯性复查接口返回 HTTP {e.code}：{body}") from e
    except urllib.error.URLError as e:
        # 小说书写台没起 → 优雅降级
        return {
            "available": False,
            "ok": True,
            "skipped": True,
            "reason": f"连不上小说书写台（{base}）：{e.reason} —— 跳过连贯性复查",
        }
    except (TypeError, ValueError) as e:
        raise StepError(f"连贯性复查返回的不是 JSON：{e}") from e

    # 统一解析：不管对方字段叫什么，都归一成 issues 列表
    issues = _extract_issues(payload)
    has_issue = bool(issues)
    severity = _max_severity(issues)
    return {
        "available": True,
        "ok": True,
        "issues": issues,
        "issue_count": len(issues),
        "has_issue": has_issue,
        "severity": severity,
        "summary": _clean(payload.get("summary") or payload.get("message") or "", 600),
        "score": payload.get("score"),
        "raw": payload,
    }


def _extract_issues(payload: Any) -> list[dict[str, Any]]:
    """从各种可能的返回结构里抠出「问题清单」。

    ★ 小说书写台的复查引擎用的是 ``what`` 描述问题（还有 ``quote`` /
      ``conflict_with`` / ``layer`` / ``basis`` 等字段）；
      其他实现可能用 ``text`` / ``message`` / ``description``。
      → 这里**多字段兜底**，避免把「有问题的条目」显示成空文本。
    """
    if not isinstance(payload, dict):
        return []
    raw = payload.get("issues")
    if raw is None:
        raw = payload.get("problems")
    if raw is None:
        raw = payload.get("findings")
    if raw is None:
        # 嵌套一层（{data:{issues:[]}}）
        data = payload.get("data")
        if isinstance(data, dict):
            raw = data.get("issues") or data.get("problems")
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for it in raw:
        if isinstance(it, str):
            out.append({"text": it[:400], "severity": "medium"})
        elif isinstance(it, dict):
            text = ""
            for key in ("what", "text", "message", "description", "issue",
                        "problem", "detail", "summary"):
                v = str(it.get(key) or "").strip()
                if v:
                    text = v
                    break
            where = ""
            for key in ("where", "location", "chapter", "position", "at"):
                v = str(it.get(key) or "").strip()
                if v:
                    where = v
                    break
            fix = ""
            for key in ("fix", "suggestion", "advice", "how_to_fix"):
                v = str(it.get(key) or "").strip()
                if v:
                    fix = v
                    break
            out.append({
                "text": text[:400],
                "severity": str(it.get("severity") or it.get("level") or "medium"),
                "where": where[:120],
                "fix": fix[:400],
                # ★ 额外字段（小说书写台的复查引擎会给，对排查很有用）
                "layer": str(it.get("layer") or "")[:40],
                "quote": str(it.get("quote") or "")[:200],
                "conflict_with": str(it.get("conflict_with") or "")[:200],
                "basis": str(it.get("basis") or "")[:300],
                "auto_fixable": bool(it.get("auto_fixable")),
            })
    return out


def _max_severity(issues: list[dict[str, Any]]) -> str:
    order = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    best = ""
    best_v = -1
    for it in issues:
        s = str(it.get("severity") or "").lower()
        v = order.get(s, 1)
        if v > best_v:
            best_v, best = v, (s or "medium")
    return best


def _clean(s: Any, n: int = 400) -> str:
    import re
    return re.sub(r"\s+", " ", str(s or "")).strip()[:n]


async def _run_summary_plan(task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
    """摘要漫画分镜方案（LLM，秒级）。"""
    book, chapters = _load_book(str(task.get("book_slug") or ""))
    if not book:
        raise StepError("找不到这本小说")
    n = int(opts.get("panel_count") or task.get("options", {}).get("panel_count")
            or comic.DEFAULT_PANELS)
    try:
        res = await comic.generate_plan(book=book, chapters=chapters,
                                        panel_count=n)
    except Exception as exc:  # noqa: BLE001
        raise StepError(f"分镜方案生成失败：{exc}") from exc

    panels = res["panels"]
    digest = comic.digest(book, chapters)
    saved = store.save_comic_plan(int(task["id"]), panels=panels,
                                 source_digest=digest)
    return {
        "ok": True,
        "panel_count": len(panels),
        "panels": panels,
        "plan_saved": True,
        "source_digest": digest,
        "note": (f"已生成 {len(panels)} 张漫画分镜方案 —— "
                 "先看方案，确认了再跑「生成摘要漫画图」。"),
    }


async def _run_cover(task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
    """生成封面（1-2 张竖版）→ 提交生图任务（异步）。"""
    book, _ = _load_book(str(task.get("book_slug") or ""))
    if not book:
        raise StepError("找不到这本小说")
    count = max(1, min(int(opts.get("cover_count") or 2), 2))
    engine = str(opts.get("engine") or assets_gen.DEFAULT_ENGINE)
    task_dir = paths.ensure_task_dirs(int(task["id"]))
    prompt = assets_gen.build_cover_prompt(book, str(opts.get("style_hint") or ""))

    jobs: list[dict[str, Any]] = []
    for i in range(count):
        try:
            j = assets_gen.submit_image(
                prompt=prompt,
                out_dir=task_dir / "covers",
                engine=engine,
                width=assets_gen.COVER_W,
                height=assets_gen.COVER_H,
                filename_prefix=f"novelpub-cover-{i + 1}")
        except Exception as exc:  # noqa: BLE001
            raise StepError(f"封面出图任务提交失败：{exc}") from exc
        jobs.append({"index": i, "name": f"cover{i + 1}.png", **j})

    total = sum(j["expected_seconds"] for j in jobs)
    return {
        "ok": True,
        "async": True,
        "jobs": jobs,
        "job_ids": [j["job_id"] for j in jobs],
        "expected_seconds": total,
        "engine": engine,
        "prompt": prompt,
        "note": (f"已提交 {count} 张封面的出图任务，"
                 f"预计 {total // 60} 分 {total % 60} 秒 —— "
                 "出图很慢，界面会显示进度。"),
    }


async def _run_summary_images(task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
    """按分镜方案出摘要漫画图（异步）。"""
    task_id = int(task["id"])
    plan = store.get_comic_plan(task_id)
    panels = plan.get("panels") or []
    if not panels:
        raise StepError(
            "还没有分镜方案 —— 请先跑「摘要分镜方案」这一步"
            "（秒级，看完方案再决定要不要出图）。")

    only = opts.get("only_panels")
    if only:
        want = {int(x) for x in only if str(x).isdigit()}
        panels = [p for p in panels if int(p.get("index") or 0) in want]
    if not panels:
        raise StepError("没有要出图的分镜")

    engine = str(opts.get("engine") or assets_gen.DEFAULT_ENGINE)
    task_dir = paths.ensure_task_dirs(task_id)
    jobs: list[dict[str, Any]] = []
    for p in panels:
        idx = int(p.get("index") or (len(jobs) + 1))
        try:
            j = assets_gen.submit_image(
                prompt=assets_gen.build_summary_prompt(p),
                out_dir=task_dir / "summary",
                engine=engine,
                width=assets_gen.SUMMARY_W,
                height=assets_gen.SUMMARY_H,
                filename_prefix=f"novelpub-summary-{idx}")
        except Exception as exc:  # noqa: BLE001
            raise StepError(f"摘要图出图任务提交失败：{exc}") from exc
        jobs.append({"index": idx, "name": f"summary{idx}.png",
                     "caption": p.get("caption", ""), **j})

    total = sum(j["expected_seconds"] for j in jobs)
    return {
        "ok": True,
        "async": True,
        "jobs": jobs,
        "job_ids": [j["job_id"] for j in jobs],
        "expected_seconds": total,
        "engine": engine,
        "note": (f"已提交 {len(jobs)} 张摘要漫画图的出图任务，"
                 f"预计 {total // 60} 分 {total % 60} 秒。"),
    }


async def _run_video(task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
    """漫画图 → 视频。"""
    task_id = int(task["id"])
    images = list(task.get("images") or [])
    if not images:
        # 从摘要图步骤的产物里取
        step = store.get_step_run(task_id, "summary_images")
        res = step.get("result") or {}
        for j in res.get("jobs") or []:
            p = j.get("path")
            if p and Path(p).exists():
                images.append(p)
    images = [p for p in images if p and Path(p).exists()]
    if not images:
        raise StepError(
            "没有可用于合成视频的图片 —— 请先跑「生成摘要漫画图」。")

    task_dir = paths.ensure_task_dirs(task_id)
    music = str(opts.get("music_path") or "")
    try:
        res = assets_gen.build_video(
            images=images,
            out_dir=task_dir / "video",
            title=str(task.get("title") or ""),
            body=str(task.get("body") or ""),
            seconds_per_image=float(opts.get("seconds_per_image") or 3.0),
            music_path=music,
        )
    except Exception as exc:  # noqa: BLE001
        raise StepError(f"视频合成失败：{exc}") from exc
    return {"ok": True, "video_path": res.get("path"), "via": res.get("via"),
            "image_count": len(images), "note": "视频已生成"}


async def _run_music(task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
    """配乐。"""
    task_dir = paths.ensure_task_dirs(int(task["id"]))
    try:
        res = assets_gen.pick_music(task_dir / "music")
    except Exception as exc:  # noqa: BLE001
        raise StepError(str(exc)) from exc
    return {"ok": True, "music_path": res.get("path"),
            "source": res.get("source"), "note": "配乐已就位"}


def _manju_note(book: dict[str, Any], chapters: list[dict[str, Any]]) -> str:
    """把小说的章节梗概写成漫剧项目的备注（★ 那边只有 note 能装长文本）。

    → 漫剧那边「剧本」阶段就有素材可用了，不用再回小说书写台翻。
    """
    lines = [
        "【来源】小说书写台 · " + str(book.get("title") or ""),
        "书名：" + str(book.get("title") or ""),
        "类型：" + str(book.get("genre") or ""),
        "主题：" + str(book.get("theme") or ""),
        "梗概：" + str(book.get("logline") or ""),
        "主人公：" + str(book.get("protagonist") or ""),
        "",
        f"【章节梗概】共 {len(chapters)} 章",
    ]
    for c in chapters[:30]:
        idx = c.get("chapter_index")
        ct = str(c.get("title") or "").strip() or f"第{idx}章"
        cs = str(c.get("summary") or "").strip()
        if not cs:
            cs = str(c.get("content") or "").strip()[:180]
        lines.append(f"第{idx}章 {ct}：{cs}")
    return "\n".join(lines)


async def _run_manju(task: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
    """打标进本地漫剧流程（建项目）。"""
    book, chapters = _load_book(str(task.get("book_slug") or ""))
    if not book:
        raise StepError("找不到这本小说")
    title = str(book.get("title") or "未命名")

    # ★ 漫剧模块的建项目接口：POST /api/projects/create
    #   至少要有 title 或 theme；可选 characters（主角设定）、aspect。
    #   → 把小说的梗概/主题/主人公灌进去，让漫剧那边接着加工。
    characters = "；".join(x for x in [
        str(book.get("protagonist") or "").strip(),
        f"类型：{book.get('genre')}" if book.get("genre") else "",
        f"主题：{book.get('theme')}" if book.get("theme") else "",
    ] if x)

    theme = "。".join(x for x in [
        str(book.get("logline") or "").strip(),
        str(book.get("theme") or "").strip(),
    ] if x)
    if not theme:
        theme = f"把小说《{title}》改编成漫剧"

    payload = {
        "title": title,
        "theme": theme,
        "characters": characters,
        "aspect": "vertical",
        # ★ 漫剧模块真正会写库的字段（别塞它不认的 key —— 会被静默丢掉）
        "genre": str(book.get("genre") or ""),
        "tone": str(book.get("theme") or ""),
        "conflict": str(book.get("logline") or ""),
        "note": _manju_note(book, chapters),
    }
    url = f"{assets_gen.manju_base()}/api/projects/create"
    try:
        res = assets_gen._http_json(url, payload, timeout=60)
    except Exception as exc:  # noqa: BLE001
        raise StepError(f"创建漫剧项目失败：{exc}") from exc
    if not res.get("ok"):
        raise StepError(f"漫剧模块拒绝了创建请求：{res}")

    proj = res.get("project") or {}
    slug = str(proj.get("slug") or proj.get("id") or title)
    return {
        "ok": True,
        "project": proj,
        "project_slug": slug,
        "manju_url": f"{assets_gen.manju_base()}/?project={slug}",
        "tagged": True,
        "note": (f"已打标并创建漫剧项目「{title}」"
                 f"（slug: {slug}）—— 去漫剧模块继续加工。"),
    }


#: 步骤 → 执行函数
STEP_FUNCS = {
    "consistency":    _run_consistency,
    "summary_plan":   _run_summary_plan,
    "cover":          _run_cover,
    "summary_images": _run_summary_images,
    "video":          _run_video,
    "music":          _run_music,
    "manju":          _run_manju,
}

#: 步骤 → 依赖
STEP_DEPS = store.STEP_DEPS


# ── 小说数据读取 ────────────────────────────────────────

def _load_book(slug: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """读一本小说（优先 import 同一进程空间的 store，失败则走 HTTP）。"""
    if not slug:
        return {}, []
    try:
        from hub.modules.novel import store as nstore
        row = nstore.db.query_one(
            "SELECT * FROM novel_books WHERE slug=?", (slug,))
        if row:
            book = dict(row)
            books = [dict(r) for r in nstore.db.query(
                "SELECT * FROM novel_chapters WHERE book_id=? ORDER BY chapter_index",
                (book["id"],))]
            return book, books
    except Exception as exc:  # noqa: BLE001
        print(f"[novel-pub] 直接读 novel store 失败，改走 HTTP：{exc}")

    # HTTP 兜底（★ 中文 slug 要 URL 编码）
    from urllib.parse import quote
    try:
        res = assets_gen._http_json(
            f"{assets_gen.novel_base()}/api/books/{quote(slug, safe='')}", timeout=20)
    except Exception:  # noqa: BLE001
        return {}, []
    book = res.get("book") or res.get("data") or {}
    chapters: list[dict[str, Any]] = []
    try:
        cres = assets_gen._http_json(
            f"{assets_gen.novel_base()}/api/books/{quote(slug, safe='')}/chapters", timeout=20)
        chapters = cres.get("chapters") or cres.get("data") or []
    except Exception:  # noqa: BLE001
        pass
    return book or {}, chapters


def list_books() -> list[dict[str, Any]]:
    """列出小说书写台里的书（给「新建任务」选书用）。"""
    try:
        from hub.modules.novel import store as nstore
        rows = nstore.db.query(
            "SELECT id, slug, title, genre, logline, theme, protagonist,"
            " status, stage, word_count, chapter_count, cover_path,"
            " updated_at FROM novel_books ORDER BY updated_at DESC")
        return [dict(r) for r in rows]
    except Exception as exc:  # noqa: BLE001
        print(f"[novel-pub] 读小说列表失败（直接读库）：{exc}")
    try:
        res = assets_gen._http_json(f"{assets_gen.novel_base()}/api/books",
                                    timeout=20)
        books = res.get("books") or res.get("data") or []
        return books if isinstance(books, list) else []
    except Exception as exc:  # noqa: BLE001
        print(f"[novel-pub] 读小说列表失败（HTTP）：{exc}")
        return []


# ── 执行入口 ────────────────────────────────────────────

async def run_step(task_id: int, step: str, *, force: bool = False,
                   opts: dict[str, Any] | None = None) -> dict[str, Any]:
    """跑一个步骤。

    ★ 保证：
      - 不在 ``task["steps"]`` 里的步骤 → 拒绝（除非 force=True 明确要求）。
      - 已经 ``done`` 的步骤 → 跳过（除非 force=True）。
      - 依赖不满足 → 报错并说明先跑哪步（**不自动补跑**）。
    """
    task = store.get_task(task_id)
    opts = {**(task.get("options") or {}), **(opts or {})}
    steps = task.get("steps") or {}

    if step not in STEP_FUNCS:
        raise StepError(f"没有这个步骤：{step}")

    selected = bool(steps.get(step))
    if not selected and not force:
        raise StepError(
            f"「{store.STEP_LABELS.get(step, step)}」没有勾选 —— "
            "这个任务不会跑它。（要跑的话，勾上它或用 force 单步执行）")

    # ── 依赖检查（★ 不自动补跑）──
    deps = STEP_DEPS.get(step) or []
    missing: list[str] = []
    for dep in deps:
        run = store.get_step_run(task_id, dep)
        if run.get("status") != "done":
            missing.append(store.STEP_LABELS.get(dep, dep))
    if missing:
        raise StepError(
            "缺前置步骤：" + "、".join(missing)
            + " —— 请先跑那一步（本工具不会自动替你补跑，"
              "因为你要自己决定跑什么）。")

    # ── 已完成 → 跳过 ──
    prev = store.get_step_run(task_id, step)
    if prev.get("status") == "done" and not force:
        return {
            "ok": True, "skipped": True, "step": step,
            "reason": "这一步已经跑过了（没重跑）",
            "result": prev.get("result") or {},
            "duration_ms": prev.get("duration_ms") or 0,
        }

    # ── 执行 ──
    store.start_step(task_id, step)
    store.update_task(task_id, status="running")
    t0 = time.perf_counter()
    try:
        result = await STEP_FUNCS[step](task, opts)
    except StepError as exc:
        store.finish_step(task_id, step, ok=False, error=str(exc),
                          message=str(exc))
        store.update_task(task_id, status="failed")
        raise
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}"
        store.finish_step(task_id, step, ok=False, error=msg, message=msg)
        store.update_task(task_id, status="failed")
        raise StepError(msg) from exc

    elapsed = int((time.perf_counter() - t0) * 1000)
    note = str(result.get("note") or "")
    store.finish_step(task_id, step, ok=True, result=result, message=note)

    # ── 步骤完成后的副作用 ──
    await _after_step(task_id, step, result)

    # ── 连贯性有问题 → 打标并停在这里 ──
    if step == "consistency" and result.get("has_issue"):
        reason = _flag_reason(result)
        store.update_task(task_id, flagged=1, flag_reason=reason,
                          status="failed")
        return {
            "ok": True, "step": step, "flagged": True,
            "reason": reason, "result": result, "duration_ms": elapsed,
            "note": ("连贯性复查发现有问题，已打标并停在这里 —— "
                     "请回小说书写台修正后再继续。"),
        }

    store.update_task(task_id, status="preview")
    return {"ok": True, "step": step, "result": result,
            "duration_ms": elapsed, "note": note}


def _flag_reason(result: dict[str, Any]) -> str:
    """把问题清单写成给人看的打标说明（★ 要含「怎么改」）。"""
    issues = result.get("issues") or []
    sev = result.get("severity") or "medium"
    lines = [f"连贯性复查发现 {len(issues)} 个问题（最高级别：{sev}）"]
    for it in issues[:8]:
        where = f"[{it.get('where')}] " if it.get("where") else ""
        text = it.get("text") or "（没有描述）"
        lines.append(f"· {where}{text}")
        quote = it.get("quote")
        if quote:
            lines.append(f"    原文：「{quote}」")
        fix = it.get("fix")
        if fix:
            lines.append(f"    建议：{fix}")
    if len(issues) > 8:
        lines.append(f"… 还有 {len(issues) - 8} 个")
    return "\n".join(lines)


async def _after_step(task_id: int, step: str, result: dict[str, Any]) -> None:
    """步骤完成后的落库（把产物写进任务）。"""
    task = store.get_task(task_id)

    if step == "summary_plan":
        # 把分镜的台词拼成正文草稿（用户可改）
        panels = result.get("panels") or []
        if panels and not str(task.get("body") or "").strip():
            body = "\n\n".join(
                f"{p.get('caption', '')}\n{p.get('point', '')}".strip()
                for p in panels if p.get("caption") or p.get("point"))
            store.update_task(task_id, body=body)

    if step == "video":
        vp = result.get("video_path")
        if vp:
            store.update_task(task_id, video_path=str(vp))

    if step == "manju":
        pass


async def run_selected(task_id: int, *, force: bool = False,
                       opts: dict[str, Any] | None = None) -> dict[str, Any]:
    """★ 「只跑勾选的步骤」—— 按固定顺序跑，每步独立落库。

    ★ 中断/失败**不阻断**后续步骤的处理由调用方决定（这里：失败即停，
      因为后续步骤多半依赖前面的产物）。
    """
    task = store.get_task(task_id)
    selected = store.selected_steps(task.get("steps") or {})
    if not selected:
        return {"ok": True, "ran": [], "note": "一个步骤都没勾选 —— 什么都没跑"}

    ran: list[dict[str, Any]] = []
    for step in selected:
        try:
            r = await run_step(task_id, step, force=force, opts=opts)
            ran.append({"step": step, "ok": True,
                        "skipped": r.get("skipped", False),
                        "note": r.get("note") or "",
                        "result": r.get("result") or {}})
        except StepError as exc:
            ran.append({"step": step, "ok": False, "error": str(exc)})
            break   # ★ 出错就停（后面的步骤多半依赖它）
    return {"ok": all(r.get("ok") for r in ran), "ran": ran,
            "selected": selected}


async def poll_step(task_id: int, step: str) -> dict[str, Any]:
    """轮询一个**异步**步骤（出图）的进度，把完成的结果收回来。"""
    run = store.get_step_run(task_id, step)
    result = run.get("result") or {}
    jobs = result.get("jobs") or []
    if not jobs:
        return {"ok": True, "step": step, "status": run.get("status"),
                "jobs": [], "done": 0, "total": 0}

    task_dir = paths.ensure_task_dirs(task_id)
    done = 0
    out_jobs: list[dict[str, Any]] = []
    for j in jobs:
        jid = j.get("job_id")
        try:
            info = assets_gen.poll_image(str(jid))
        except Exception as exc:  # noqa: BLE001
            out_jobs.append({**j, "status": "error",
                             "error": f"查询出图任务失败：{exc}"})
            continue
        status = info.get("status")
        item = {**j, "status": status, "stage": info.get("stage", ""),
                "progress": info.get("progress", 0),
                "error": info.get("error", "")}
        if status == "ok":
            try:
                collected = assets_gen.collect_image(
                    info, task_dir / ("covers" if step == "cover" else "summary"),
                    str(j.get("name") or "out.png"))
                item.update(collected)
                item["path"] = collected["path"]
                done += 1
            except Exception as exc:  # noqa: BLE001
                item["status"] = "error"
                item["error"] = f"取回出图结果失败：{exc}"
        elif status == "error":
            item["error"] = info.get("error") or "出图失败"
        elif status == "cancelled":
            # ★ 取消也是**终态**（不算成功，但别让步骤永远卡在「进行中」）
            item["error"] = info.get("error") or "已取消"
        out_jobs.append(item)

    total = len(jobs)
    # ★ 终态 = ok / error / cancelled
    finished = all(j.get("status") in ("ok", "error", "cancelled")
                   for j in out_jobs)
    # ★ 把结果合并回任务产物
    _merge_products(task_id, step, out_jobs)

    if finished:
        errs = [j for j in out_jobs
                if j.get("status") in ("error", "cancelled")]
        if errs:
            msg = "；".join(f"{j.get('name')}: {j.get('error')}" for j in errs)
            store.finish_step(task_id, step, ok=False, error=msg,
                              message=msg)
            store.update_task(task_id, status="failed")
            return {"ok": False, "step": step, "status": "failed",
                    "jobs": out_jobs, "done": done, "total": total,
                    "error": msg}
        store.finish_step(task_id, step, ok=True,
                          result={**result, "jobs": out_jobs},
                          message=f"{done} 张图已出好")
        store.update_task(task_id, status="preview")
        return {"ok": True, "step": step, "status": "done",
                "jobs": out_jobs, "done": done, "total": total,
                "note": f"{done} 张图已出好"}

    return {"ok": True, "step": step, "status": "running",
            "jobs": out_jobs, "done": done, "total": total}


def _merge_products(task_id: int, step: str, jobs: list[dict[str, Any]]) -> None:
    """把出好的图并进任务的 images 列表（不重复）。"""
    task = store.get_task(task_id)
    images = list(task.get("images") or [])
    for j in jobs:
        p = j.get("path")
        if p and Path(p).exists() and p not in images:
            images.append(p)
    if images != list(task.get("images") or []):
        store.update_task(task_id, images=images)
