"""个人行程日历 · 服务入口。

端口 8919。

**设计原则**
----------
- **系统日历默认只读**：本模块读 macOS Calendar.app；
  ★ ★ ★ 2026-12-10 起**开放「写入」**（`POST /api/calendar/events`）★★ ★ ★
  —— ★ 写回要走系统授权，★ 收益不大风险不小，★ 所以**只在用户显式点**
  ——   「同步到电脑日历」时才写，★ **失败不致命** ★ ★ ★
  ——   —— 能力来自 calendar_bridge.create_event（★ 早就写好了，★ 一直没暴露 ★）★★ ★ ★
- **会议纪要是活的**：每次同步都重新推导，纪要更新了待办就跟着变
- **AI 只做规则做不了的事**：解析口述/截图、生成简报
- **建议都要能解释**：每条准备项/提醒都带 ``why``
"""
from __future__ import annotations

import asyncio

import json
import mimetypes
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from fastapi import Body, FastAPI, HTTPException, Query, UploadFile, File  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles  # noqa: E402

from hub import ai_service
from hub.modules.schedule import ai_helper, calendar_bridge, meeting_bridge  # noqa: E402
from hub.modules.schedule import paths as sched_paths  # noqa: E402,F401
from hub.modules.schedule import service, smart, store  # noqa: E402
from hub.modules.schedule import dedupe, trips, weather  # noqa: E402
from hub.modules.schedule import autosync  # noqa: E402

APP_NAME = "个人行程日历"
VERSION = "v1.0"

HERE = Path(__file__).resolve().parent
WEB_DIR = HERE / "web"
DATA_DIR = sched_paths.DATA_DIR
UPLOAD_DIR = sched_paths.UPLOAD_DIR
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title=APP_NAME, version=VERSION)


@app.get("/health")
def health() -> dict[str, Any]:
    try:
        s = store.stats() if hasattr(store, "stats") else service.stats()
    except Exception:       # noqa: BLE001
        s = {}
    return {"status": "healthy", "app": APP_NAME, "version": VERSION,
            "stats": s}


# ================================================================
# 视图
# ================================================================

@app.get("/api/view")
def api_view(days: int = Query(14, ge=1, le=90)) -> dict[str, Any]:
    """前端主视图：事件 / 待办 / 焦点 / 冲突 / 提醒 / 联系人。"""
    return service.build_view(days=days)


@app.get("/api/stats")
def api_stats() -> dict[str, Any]:
    return service.stats()


@app.get("/api/events")
def api_events(start: str = "", end: str = "", kind: str = "",
               limit: int = Query(300, ge=1, le=1000)) -> dict[str, Any]:
    kinds = [kind] if kind else None
    return {"items": store.list_events(start=start, end=end, kinds=kinds,
                                       limit=limit)}


@app.get("/api/search")
def api_search(q: str = Query("", max_length=200),
               limit: int = Query(60, ge=1, le=200)) -> dict[str, Any]:
    """★ 真实搜索：在事件全字段（标题 / 说明 / 地点 / 负责人 / 标签 / 准备项）
    上做关键词匹配。

    不是从固定选项里挑，而是真的去翻本地日历 + 会议纪要 + 待办的全量数据。
    支持空格分隔的多关键词（AND 关系），大小写不敏感。
    """
    query = (q or "").strip()
    if not query:
        return {"items": [], "query": query, "total": 0}

    keywords = [k for k in query.lower().split() if k]
    if not keywords:
        return {"items": [], "query": query, "total": 0}

    # 全量事件（不按时间过滤 —— 搜索要能翻到历史）
    rows = store.list_events(limit=1000)

    def haystack(ev: dict[str, Any]) -> str:
        prep = ev.get("prep_items") or []
        if not isinstance(prep, list):
            prep = []
        prep_txt = " ".join(
            f"{p.get('item', '')} {p.get('why', '')}" for p in prep
            if isinstance(p, dict))
        return " ".join([
            str(ev.get("title") or ""),
            str(ev.get("note") or ""),
            str(ev.get("location") or ""),
            str(ev.get("owner") or ""),
            str(ev.get("tags") or ""),
            str(ev.get("source_ref") or ""),
            str(ev.get("people") or ""),
            prep_txt,
        ]).lower()

    hits: list[dict[str, Any]] = []
    for ev in rows:
        hay = haystack(ev)
        if not hay:
            continue
        # 多关键词 AND：每个词都要命中
        if all(k in hay for k in keywords):
            title = str(ev.get("title") or "")
            # 命中位置摘要：标题优先，其次说明
            snippet = ""
            low = title.lower()
            pos = min([low.find(k) for k in keywords if k in low] or [-1])
            if pos >= 0:
                s = max(0, pos - 18)
                snippet = ("…" if s else "") + title[s:s + 64]
            else:
                note = str(ev.get("note") or "")
                nlow = note.lower()
                npos = min([nlow.find(k) for k in keywords if k in nlow] or [-1])
                if npos >= 0:
                    s = max(0, npos - 18)
                    snippet = ("…" if s else "") + note[s:s + 64]
            item = dict(ev)
            item["snippet"] = snippet
            hits.append(item)

    # 相关度排序：标题命中优先，然后时间新的优先
    def score(ev: dict[str, Any]) -> tuple:
        t = str(ev.get("title") or "").lower()
        in_title = sum(1 for k in keywords if k in t)
        when = str(ev.get("start_at") or ev.get("due_at") or "")
        return (-in_title, -(1 if when else 0), _neg_date(when))

    def _neg_date(s: str) -> float:
        # 越新越靠前 → 用负的序数近似（字符串日期可比较）
        try:
            return -float(int(s.replace("-", "").replace(" ", "").replace(":", "")[:8] or 0))
        except (ValueError, TypeError):
            return 0.0

    hits.sort(key=score)
    return {"items": hits[:limit], "query": query, "total": len(hits)}


@app.post("/api/events")
async def api_create_event(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not str(data.get("title") or "").strip():
        raise HTTPException(status_code=400, detail="标题不能为空")
    eid = store.upsert_event(data)
    if data.get("auto_prep", True):
        await service.decorate(eid, use_ai=bool(data.get("use_ai")))
    return {"ok": True, "id": eid, "item": store.get_event(eid)}


@app.patch("/api/events/{eid}")
async def api_update_event(eid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not store.get_event(eid):
        raise HTTPException(status_code=404, detail="找不到这个事件")
    store.upsert_event(data, eid)
    if data.get("auto_prep"):
        await service.decorate(eid, use_ai=bool(data.get("use_ai")))
    return {"ok": True, "item": store.get_event(eid)}


@app.delete("/api/events/{eid}")
def api_delete_event(eid: int) -> dict[str, Any]:
    store.delete_event(eid)
    return {"ok": True}


@app.post("/api/events/{eid}/status")
def api_set_status(eid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    st = str(data.get("status") or "done")
    store.set_status(eid, st)
    return {"ok": True, "item": store.get_event(eid)}


@app.post("/api/events/{eid}/prep")
async def api_reprep(eid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """重新算准备项（可选择用 AI 具体化）。"""
    r = await service.decorate(eid, use_ai=bool(data.get("use_ai")))
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("message", "失败"))
    return r


# ================================================================
# 同步
# ================================================================

@app.post("/api/sync/calendar")
async def api_sync_calendar(days: int = Query(30, ge=1, le=180)) -> dict[str, Any]:
    # ★ 2026-12-03：AppleScript 读系统日历要 10~40 秒（慢日历），
    #   同步调用会**阻塞事件循环** → 整个服务无响应。
    #   → 丢到线程池里跑。
    return await asyncio.to_thread(service.sync_calendar, days)


@app.post("/api/sync/meeting")
async def api_sync_meeting(days_back: int = Query(45, ge=1, le=365)) -> dict[str, Any]:
    return await asyncio.to_thread(service.sync_meeting, days_back)


@app.post("/api/sync/all")
async def api_sync_all(days: int = Query(30, ge=1, le=180)) -> dict[str, Any]:
    """一键同步：本地日历 + 会议纪要 + 重算准备项/提醒/关联。

    ★ 2026-12-03：日历同步是**长耗时阻塞操作**（AppleScript 10~40 秒），
      必须走线程池，否则整个服务在这段时间无响应。
    """
    cal = await asyncio.to_thread(service.sync_calendar, days)
    mtg = await asyncio.to_thread(service.sync_meeting)
    dec = await service.decorate_all()
    lnk = service.rebuild_links()
    return {
        "ok": True,
        "calendar": cal,
        "meeting": mtg,
        "decorated": dec.get("count", 0),
        "links": lnk.get("count", 0),
        "message": (f"日历 +{cal.get('added', 0)}，纪要 +{mtg.get('added', 0)}，"
                    f"关联 {lnk.get('count', 0)} 条"),
    }


@app.get("/api/sync/log")
def api_sync_log() -> dict[str, Any]:
    return {"items": store.list_sync_log(20)}


@app.get("/api/calendars")
def api_calendars() -> dict[str, Any]:
    """系统里有哪些日历（前端让用户勾选）。"""
    cals = calendar_bridge.list_calendars()
    return {"items": cals, "count": len(cals)}


# ================================================================
# ★ ★ ★ 2026-12-10 新增：★ 写系统日历（★ 「电脑日历 APP」落地 ★）★★ ★ ★
# —— 背景：★ calendar_bridge.create_event 早就写好了（AppleScript
# ——        `make new event at end of targetCal`），★★ ★ ★
# ——        但**从来没有任何 API 暴露它** ★ ★ ★ ⇒ 能力是死的。
# —— 现在：★ 会议录音模块的「项目页」框选事项后，★ ★ ★
# ——        要能「一键同步到电脑日历 APP」，★ ★ ★
# ——        走的就是这个接口（★ meeting → schedule → macOS Calendar ★）★★ ★ ★
# —— 安全：★ 只在**用户显式点「同步到电脑日历」**时才写，★ ★ ★
# ——        写失败**不致命**（★ 界面提示「已存到工作台，但没写进系统日历」★）★★ ★ ★
# ========================================================================

@app.post("/api/calendar/events")
async def api_calendar_create_event(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """在系统日历（macOS Calendar.app）里建一个事件。

    body: ``{title, start_at, end_at, location, notes, calendar}``

    ★ ``start_at`` 用本地 ISO 时间（``2026-12-10T09:00``）★ ★ ★
    ★ 走线程池：★ AppleScript 会阻塞，★ 不能占着事件循环 ★ ★ ★
    """
    title = str(data.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="标题不能为空")
    start_at = str(data.get("start_at") or "").strip()
    if not start_at:
        raise HTTPException(status_code=400, detail="开始时间不能为空")
    cal = str(data.get("calendar") or "").strip() or "工作"

    def _write():
        return calendar_bridge.create_event(
            title=title,
            start_at=start_at,
            end_at=str(data.get("end_at") or "").strip(),
            location=str(data.get("location") or "").strip(),
            notes=str(data.get("notes") or "").strip(),
            calendar=cal,
        )

    ok, msg = await asyncio.to_thread(_write)
    return {"ok": bool(ok), "message": msg, "calendar": cal,
            "title": title, "start_at": start_at}


@app.post("/api/calendar/sync")
async def api_calendar_sync_events(
        payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """批量写系统日历（★ 一次框选多件事时用 ★）。

    body: ``{"items": [{title, start_at, end_at, location, notes, calendar}, ...]}``

    ★ ★ ★ **逐条独立**：★ 一条失败不影响其它条 ★ ★ ★
    ★ ★ ★ 全部走线程池，★ 不阻塞事件循环 ★ ★ ★
    """
    items = payload.get("items") if isinstance(payload, dict) else payload
    if not isinstance(items, list) or not items:
        raise HTTPException(status_code=400, detail="没有要写入的事项")

    def _write_all():
        out = []
        for it in items:
            if not isinstance(it, dict):
                continue
            title = str(it.get("title") or "").strip()
            start_at = str(it.get("start_at") or "").strip()
            if not title or not start_at:
                out.append({"ok": False, "title": title,
                            "message": "标题或开始时间缺失"})
                continue
            ok, msg = calendar_bridge.create_event(
                title=title,
                start_at=start_at,
                end_at=str(it.get("end_at") or "").strip(),
                location=str(it.get("location") or "").strip(),
                notes=str(it.get("notes") or "").strip(),
                calendar=str(it.get("calendar") or "").strip() or "工作",
            )
            out.append({"ok": bool(ok), "title": title, "message": msg})
        return out

    res = await asyncio.to_thread(_write_all)
    ok_n = sum(1 for r in res if r.get("ok"))
    return {"ok": ok_n > 0, "count": len(res), "succeeded": ok_n,
            "failed": len(res) - ok_n, "items": res}


# ================================================================
# 提醒 / 关联
# ================================================================

@app.get("/api/reminders")
def api_reminders(status: str = "pending") -> dict[str, Any]:
    return {"items": store.list_reminders(status, 200)}


@app.post("/api/reminders/{rid}/dismiss")
def api_dismiss_reminder(rid: int) -> dict[str, Any]:
    store.dismiss_reminder(rid)
    return {"ok": True}


@app.get("/api/links")
def api_links(event_id: int = 0) -> dict[str, Any]:
    return {"items": store.list_links(event_id or None)}


@app.post("/api/links/{lid}/dismiss")
def api_dismiss_link(lid: int) -> dict[str, Any]:
    store.dismiss_link(lid)
    return {"ok": True}


@app.post("/api/events/{eid}/link")
def api_make_link(eid: int, data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """手动关联两个事件（智能推的不准时，人来定）。"""
    to_id = int(data.get("to_id") or 0)
    if not to_id or not store.get_event(to_id):
        raise HTTPException(status_code=400, detail="目标事件不存在")
    lid = store.add_link(eid, to_id, str(data.get("kind") or "related"),
                         str(data.get("reason") or "手动关联"), 1.0)
    return {"ok": True, "id": lid}


# ================================================================
# 联系人 / 亲戚
# ================================================================

@app.get("/api/contacts")
def api_contacts() -> dict[str, Any]:
    return {"items": store.list_contacts()}


@app.post("/api/contacts")
def api_upsert_contact(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not str(data.get("name") or "").strip():
        raise HTTPException(status_code=400, detail="姓名不能为空")
    cid = store.upsert_contact(data)
    return {"ok": True, "id": cid, "items": store.list_contacts()}


@app.delete("/api/contacts/{cid}")
def api_delete_contact(cid: int) -> dict[str, Any]:
    store.delete_contact(cid)
    return {"ok": True}


# ================================================================
# 指令箱：口述 / 截图 → AI 解析
# ================================================================

# ★ ★ ★ 2026-12-10 新增：★ **纯规则**解析（★ 不调 AI ★）★★ ★ ★
# —— 为什么：★ 会议录音模块的「项目页」要**框选**一段文字变成结构化事项，
# ——   ★ ★ ★ 如果走 /api/inbox/parse，★ 每次框选都要调一次大模型 ★ ★ ★
# ——   —— 慢、费额度、★ ★ ★ 而且结果不稳定（★ 同��句话两次解析不一样 ★）★★ ★ ★
# ——   —— ★ ★ ★ meeting_bridge 里已经有**成熟的规则**（★ 负责人 / 相对时间 ★）★★ ★ ★
# ——   —— ★ ★ ★ 复用它，★ ★ ★ 零 AI、★ ★ ★ 瞬时、★ ★ ★ 结果可复现 ★ ★ ★
@app.post("/api/parse/selection")
def api_parse_selection(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """把若干段自由文本解析成结构化事项（★ 纯规则，★ 不调 AI ★）。

    body: ``{"texts": ["…", "…"], "base_date": "2026-12-10"}``

    返回 ``{"ok": True, "items": [{title, content, owner, deadline,
    deadline_raw, priority, note}]}``。

    ★ ★ ★ 识别不出来的字段**留空**，★★ ★ ★
    ★ ★ ★ 绝不瞎猜（★ 负责人 = 「未明确」，★ 时间 = 空 ★）★★ ★ ★
    """
    texts = data.get("texts")
    if isinstance(texts, str):
        texts = [texts]
    texts = [str(t or "").strip() for t in (texts or []) if str(t or "").strip()]
    if not texts:
        raise HTTPException(status_code=400, detail="没有要解析的内容")

    base_str = str(data.get("base_date") or "").strip()[:10]
    base = None
    if re.match(r"^\d{4}-\d{2}-\d{2}$", base_str):
        try:
            base = date.fromisoformat(base_str)
        except ValueError:
            base = None

    items = []
    for t in texts:
        owner = meeting_bridge.extract_owner(t)
        dl, dl_note = meeting_bridge.parse_deadline(t, base)
        # ★ 「未明确」= 没解析出来 ⇒ ★ 留空（★ 不显示假信息 ★）★★ ★ ★
        if meeting_bridge.UNKNOWN in (owner or ""):
            owner = ""
        items.append({
            "title": t[:200],
            "content": t[:400],
            "owner": owner,
            "deadline": dl,
            "deadline_raw": dl_note or "",
            "priority": "中",
            "note": "",
        })
    return {"ok": True, "items": items, "count": len(items)}


@app.post("/api/inbox/parse")
async def api_inbox_parse(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """把一段话或一张图解析成事件（先给用户看，确认后才落库）。"""
    text = str(data.get("text") or "")
    image = data.get("image") or None
    if not text.strip() and not image:
        raise HTTPException(status_code=400, detail="请写内容或传图")
    try:
        r = await ai_helper.parse_input(text, image)
    except ai_helper.ScheduleAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return r


@app.post("/api/inbox/apply")
async def api_inbox_apply(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """确认 AI 解析结果 → 落库。"""
    items = data.get("items") or []
    inbox_id = int(data.get("inbox_id") or 0)
    if not items:
        raise HTTPException(status_code=400, detail="没有要保存的内容")
    r = service.apply_parsed(items, inbox_id)
    await service.decorate_all()
    service.rebuild_links()
    return r


# ★ ★ ★ 2026-12-10 新增：★ 会议纪要待办 → 日程（★ 幂等 ★）★★ ★ ★
# —— 为什么单独一个接口：★ POST /api/events 走的是 store.upsert_event，
# ——   ★ ★ ★ 它**不按 uid 去重**（★ 无 eid 就是纯 INSERT ★）★★ ★ ★
# ——   —— 而 store.import_meeting_todos **就是为「纪要待办」写的幂等导入** ★ ★ ★
# ——   —— ★ 重复同步不会建重复行，★ ★ ★ 这正是会议录音模块「项目页」需要的 ★ ★ ★
@app.post("/api/meeting/import-todos")
async def api_meeting_import_todos(
        data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """把一批「纪要事项」幂等地写进日程。

    body: ``{"items": [{title/content, owner, deadline, priority, uid,
    session_id, session_title, session_date, deadline_note, deadline_raw}]}``

    ★ 走 ``store.import_meeting_todos``（★ 幂等：★ 同 uid 已存在就跳过 ★）★★ ★ ★
    """
    items = data.get("items") or []
    if not isinstance(items, list) or not items:
        raise HTTPException(status_code=400, detail="没有要导入的事项")
    r = store.import_meeting_todos(items)
    # ★ 导入完顺便算准备项 + 提醒（★ 不阻塞用户 ★）★★ ★ ★
    try:
        await service.decorate_all()
        service.rebuild_links()
    except Exception:      # noqa: BLE001 —— ★ 准备项算失败不影响导入 ★ ★ ★
        pass
    return {"ok": True, **r}


@app.post("/api/inbox")
async def api_inbox_upload(file: UploadFile = File(...),
                           text: str = "") -> dict[str, Any]:
    """上传截图（聊天记录/白板/便签）+ 可选说明 → 存进指令箱。"""
    content_type = file.content_type or ""
    ext = mimetypes.guess_extension(content_type) or ".png"
    name = f"inbox_{datetime.now().strftime('%Y%m%d_%H%M%S')}{ext}"
    dest = UPLOAD_DIR / name
    data = await file.read()
    dest.write_bytes(data)
    iid = store.add_inbox("image", text, str(dest))
    return {"ok": True, "id": iid, "photo": str(dest)}


@app.get("/api/inbox")
def api_inbox_list() -> dict[str, Any]:
    return {"items": store.list_inbox(30)}


# ================================================================
# 会议（调取会议录音模块）
# ================================================================

@app.get("/api/meetings")
def api_meetings(days_back: int = Query(60, ge=1, le=365)) -> dict[str, Any]:
    return {"items": meeting_bridge.list_sessions(days_back)}


@app.get("/api/meetings/{sid}")
def api_meeting(sid: int) -> dict[str, Any]:
    m = meeting_bridge.meeting_context(sid)
    if not m:
        raise HTTPException(status_code=404, detail="找不到这场会议")
    return m


@app.get("/api/meeting-todos")
def api_meeting_todos(days_back: int = Query(45, ge=1, le=365),
                      limit: int = Query(80, ge=1, le=500),
                      source: str = Query("", description="meeting-db / meeting-file，""留空=全部")) -> dict[str, Any]:
    """从会议纪要里读出来的待办。

    ★ 双来源：数据库 ``meeting_*`` 表 + 纪要文件（外部导入 / 本地生成）。
    """
    items = meeting_bridge.extract_meeting_todos(days_back=days_back, limit=limit)
    if source:
        items = [t for t in items if t.source == source]
    return {
        "todos": [t.to_dict() for t in items],
        "items": [t.to_dict() for t in items],      # 兼容旧字段
        "count": len(items),
        "stats": meeting_bridge.recognition_stats(days_back=days_back),
    }


@app.get("/api/meeting-decisions")
def api_meeting_decisions(days_back: int = Query(45, ge=1, le=365),
                          limit: int = Query(60, ge=1, le=500)) -> dict[str, Any]:
    """从会议纪要里读出来的**决策事项**（kind='decision'）。"""
    items = meeting_bridge.extract_meeting_decisions(days_back=days_back, limit=limit)
    return {
        "decisions": [t.to_dict() for t in items],
        "items": [t.to_dict() for t in items],      # 兼容旧字段
        "count": len(items),
    }


@app.get("/api/meeting-files")
def api_meeting_files(days_back: int = Query(120, ge=1, le=365)) -> dict[str, Any]:
    """纪要文件清单（外部导入的纪要也在这里）。"""
    items = meeting_bridge.list_minutes_files(days_back=days_back)
    return {"items": items, "count": len(items)}


@app.post("/api/schedule/import-meeting-todos")
def api_import_meeting_todos(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """把纪要待办写进日程（幂等 —— 导两次不会重复）。

    body: ``{"session_id": 1, "todos": [{"task": "...", "owner": "...",
    "deadline": "2026-12-08"}]}``
    """
    todos = data.get("todos") or []
    if not isinstance(todos, list):
        raise HTTPException(status_code=400, detail="todos 必须是数组")
    sid = data.get("session_id")
    items: list[dict[str, Any]] = []
    for t in todos:
        if not isinstance(t, dict):
            continue
        task = str(t.get("task") or t.get("content") or "").strip()
        if not task:
            continue
        deadline = str(t.get("deadline") or "").strip()
        owner = str(t.get("owner") or "").strip()
        # ★ 幂等键：会议 + 内容哈希
        #   格式与 service.sync_meeting 完全一致 → 两条导入路径**不会重复建**。
        uid = f"mtg:{sid or 'file'}:{store._stable_hash(task[:60])}"
        items.append({
            "uid": uid,
            "content": task,
            "owner": owner,
            "deadline": deadline,
            "priority": str(t.get("priority") or "中"),
            "session_id": sid or 0,
            "session_title": str(t.get("session_title") or ""),
            "session_date": str(t.get("session_date") or ""),
            "deadline_raw": str(t.get("deadline_raw") or ""),
            "deadline_note": str(t.get("deadline_note") or ""),
        })
    r = store.import_meeting_todos(items)
    store.log_sync("meeting-import", r["added"], 0, r["skipped"],
                   f"导入纪要待办 {r['added']} 条")
    return {"ok": True, **r, "count": len(items)}


# ================================================================
# AI：每日简报 / 问答
# ================================================================

@app.post("/api/ai/briefing")
async def api_briefing(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """把今天的事讲成一段人话。"""
    days = int(data.get("days") or 1)
    view = service.build_view(days=days)
    try:
        r = await ai_helper.daily_briefing(
            view.get("today_events") or [],
            view.get("week_todos") or [],
            view.get("focus") or [],
            view.get("conflicts") or [],
            weather=str(data.get("weather") or ""),
        )
    except ai_helper.ScheduleAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return r


@app.post("/api/ai/briefing/stream")
async def api_briefing_stream(data: dict[str, Any] = Body(...)):
    """★ 流式每日简报（SSE）—— 2026-12-04。

    ★ 为什么加这个：
      原来的 /api/ai/briefing 一次性返回，前端要等 5~10 秒白屏
      （只显示「AI 正在梳理…」）→ 用户以为是骗人的功能。
      → 逐段吐字，第一秒就有内容。
    """
    days = int(data.get("days") or 1)
    view = service.build_view(days=days)

    async def gen():
        try:
            async for piece in ai_helper.daily_briefing_stream(
                    view.get("today_events") or [],
                    view.get("week_todos") or [],
                    view.get("focus") or [],
                    view.get("conflicts") or [],
                    weather=str(data.get("weather") or "")):
                if piece:
                    yield ai_service.sse_line({"type": "delta", "text": piece})
            yield ai_service.sse_line({"type": "done"})
        except ai_helper.ScheduleAIError as e:
            yield ai_service.sse_line({"type": "error", "message": str(e)})
        except Exception as e:      # noqa: BLE001
            yield ai_service.sse_line(
                {"type": "error", "message": f"{type(e).__name__}: {e}"})

    return StreamingResponse(gen(), media_type="text/event-stream",
                              headers=ai_service.sse_headers())


@app.post("/api/ai/ask/stream")
async def api_ask_stream(data: dict[str, Any] = Body(...)):
    """★ 流式问答（SSE）。"""
    q = str(data.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="问题不能为空")
    days = int(data.get("days") or 14)
    view = service.build_view(days=days)
    ctx = {
        "今天": view.get("today"),
        "今日日程": [{"时间": e.get("start_at"), "标题": e.get("title"),
                      "地点": e.get("location"),
                      "会前准备": e.get("prep_items")}
                     for e in (view.get("today_events") or [])],
        "待办": [{"内容": t.get("title"), "负责": t.get("owner"),
                  "截止": t.get("due_at"), "来源": t.get("source")}
                 for t in (view.get("week_todos") or [])[:20]],
        "冲突": view.get("conflicts"),
    }

    async def gen():
        try:
            async for piece in ai_helper.ask_stream(q, ctx):
                if piece:
                    yield ai_service.sse_line({"type": "delta", "text": piece})
            yield ai_service.sse_line({"type": "done"})
        except ai_helper.ScheduleAIError as e:
            yield ai_service.sse_line({"type": "error", "message": str(e)})
        except Exception as e:      # noqa: BLE001
            yield ai_service.sse_line(
                {"type": "error", "message": f"{type(e).__name__}: {e}"})

    return StreamingResponse(gen(), media_type="text/event-stream",
                              headers=ai_service.sse_headers())


@app.post("/api/ai/ask")
async def api_ask(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """问 AI：结合我的日程回答。"""
    q = str(data.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="问题不能为空")
    days = int(data.get("days") or 14)
    view = service.build_view(days=days)
    ctx = json.dumps({
        "今天": view.get("today"),
        "今日日程": [{"时间": e.get("start_at"), "标题": e.get("title"),
                      "地点": e.get("location"),
                      "会前准备": e.get("prep_items")}
                     for e in (view.get("today_events") or [])],
        "待办": [{"内容": t.get("title"), "负责": t.get("owner"),
                  "截止": t.get("due_at"), "来源": t.get("source")}
                 for t in (view.get("week_todos") or [])[:20]],
        "冲突": view.get("conflicts"),
    }, ensure_ascii=False, indent=1)

    system = ("你是我的日程助理，回答要**结合我真实的日程和待办**，"
              "不要泛泛而谈。回答简短、具体、可执行。")
    try:
        res = await ai_helper._chat(
            [{"role": "system", "content": system},
             {"role": "user", "content": f"我的日程：\n{ctx}\n\n问题：{q}"}],
            temperature=0.4, max_tokens=800)
    except ai_helper.ScheduleAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"answer": res.get("text", ""), "provider": res.get("provider", ""),
            "model": res.get("model", "")}


# ================================================================
# 静态
# ================================================================

# ★ 静态挂载移到文件末尾 —— 见文件底部的说明


# ============================================================
# ★ AI 行程管家（2026-12-01）
# ============================================================
#
# 用户诉求：
# > 「和 AI 沟通的要放大，主要是我给 AI 信息，它分析记录整改我的行程，
# >   并且有跟我主动交流和提醒」
#
# 三件事：
#   1. **给信息** —— 自由文本/图片 → AI 解析成事件、待办、提醒（入库）
#   2. **整改行程** —— AI 看懂现状后给出**可执行的调整建议**（改期/拆任务/补准备）
#   3. **主动交流** —— AI 不等用户问，自己生成「今天该注意什么」

@app.post("/api/ai/advise")
async def api_advise(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ AI 看日程现状 → 给整改建议（不写库，用户确认后才执行）。"""
    days = int(data.get("days") or 14)
    view = service.build_view(days=days)
    focus = str(data.get("focus") or "").strip()
    try:
        r = await ai_helper.advise(
            today_events=view.get("today_events") or [],
            week_todos=(view.get("week_todos") or [])[:30],
            conflicts=view.get("conflicts") or [],
            focus=focus,
        )
    except ai_helper.ScheduleAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return r


@app.post("/api/ai/proactive")
async def api_proactive(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ AI 主动开口 —— 不等用户问，先说「今天该注意什么」。"""
    days = int(data.get("days") or 1)
    view = service.build_view(days=days)
    try:
        r = await ai_helper.proactive(
            today_events=view.get("today_events") or [],
            week_todos=(view.get("week_todos") or [])[:20],
            conflicts=view.get("conflicts") or [],
            focus=view.get("focus") or [],
            weather=str(data.get("weather") or ""),
        )
    except ai_helper.ScheduleAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return r


@app.post("/api/ai/revise")
async def api_revise(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 执行 AI 的整改建议（用户点了「采纳」才调）。"""
    action = str(data.get("action") or "").strip()
    payload = data.get("payload") or {}
    if not action:
        raise HTTPException(status_code=400, detail="缺少 action")
    try:
        if action in ("reschedule", "split"):
            eid = int(data.get("event_id") or 0)
            if not eid:
                raise HTTPException(status_code=400, detail="缺少 event_id")
            ev = store.get_event(eid)
            if not ev:
                raise HTTPException(status_code=404, detail="事件不存在")
            upd = dict(ev)
            if action == "reschedule":
                upd["start_at"] = str(payload.get("new_start") or "")
                if payload.get("new_end"):
                    upd["end_at"] = str(payload["new_end"])
                if payload.get("reason"):
                    note = (upd.get("note") or "").rstrip()
                    upd["note"] = (note + "\n[AI 调整] " + str(payload["reason"])).strip()
            else:
                upd["end_at"] = str(payload.get("first_end") or "")
                store.upsert_event(upd, eid)
                second = {k: v for k, v in ev.items()
                          if k in ("title", "note", "location", "kind",
                                   "priority", "owner", "source")}
                second["start_at"] = str(payload.get("second_start") or "")
                second["end_at"] = str(payload.get("second_end") or "")
                second["title"] = str(payload.get("second_title")
                                      or (ev.get("title") or "") + "（续）")
                second["source"] = "ai"
                new_id = store.upsert_event(second)
                return {"ok": True, "action": action, "event_id": eid,
                        "new_event_id": new_id}
            store.upsert_event(upd, eid)
            return {"ok": True, "action": action, "event_id": eid}

        if action == "add_prep":
            eid = int(data.get("event_id") or 0)
            ev = store.get_event(eid) if eid else None
            if not ev:
                raise HTTPException(status_code=404, detail="事件不存在")
            items = list(ev.get("prep_items") or [])
            txt = str(payload.get("text") or "").strip()
            if txt and txt not in items:
                items.append(txt)
            upd = dict(ev)
            upd["prep_items"] = items
            store.upsert_event(upd, eid)
            return {"ok": True, "action": action, "event_id": eid}

        if action in ("add_todo", "add_reminder"):
            ev = {
                "title": str(payload.get("title") or payload.get("text") or "").strip(),
                "kind": "todo" if action == "add_todo" else "reminder",
                "start_at": str(payload.get("start_at") or ""),
                "due_at": str(payload.get("due_at") or ""),
                "priority": str(payload.get("priority") or "中"),
                "note": str(payload.get("note") or ""),
                "source": "ai",
            }
            if not ev["title"]:
                raise HTTPException(status_code=400, detail="缺少标题")
            new_id = store.upsert_event(ev)
            return {"ok": True, "action": action, "event_id": new_id}
    except HTTPException:
        raise
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(e))
    raise HTTPException(status_code=400, detail=f"未知 action: {action}")


@app.post("/api/ai/capture")
async def api_capture(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 我给 AI 信息 —— 自由文本/图片 → AI 解析成日程条目并入库。"""
    text = str(data.get("text") or "").strip()
    image = data.get("image")
    if not text and not image:
        raise HTTPException(status_code=400, detail="内容不能为空")
    try:
        r = await ai_helper.parse_input(text=text, image=image)
    except ai_helper.ScheduleAIError as e:
        raise HTTPException(status_code=502, detail=str(e))
    saved = []
    if bool(data.get("save", True)):
        for item in (r.get("items") or []):
            try:
                eid = store.upsert_event({
                    "title": item.get("title") or "未命名",
                    "note": item.get("note") or "",
                    "start_at": item.get("start_at") or "",
                    "end_at": item.get("end_at") or "",
                    "kind": item.get("kind") or "todo",
                    "priority": item.get("priority") or "中",
                    "owner": item.get("owner") or "",
                    "location": item.get("location") or "",
                    "source": "ai",
                })
                saved.append({"id": eid, "title": item.get("title")})
            except Exception:       # noqa: BLE001
                continue
    r["saved"] = saved
    return r


def _resolve_port(default: int) -> int:
    """★ ★ 决定本模块用哪个端口（★ ★ 2026-12-08）★★ ★

    ★ ★ ★ 优先级：★ ★ ★
    ★ ★ ★ · argv 里的 ``--port N``（★ ★ ★ supervisor 传进来的）★★★ ★ ★
    ★ ★ ★ · ``AIHUB_PORT_OFFSET``（★ ★ ★ 桌面版整体偏移，★ ★ ★ 避免和开发版撞）★★★ ★ ★
    ★ ★ ★ · 模块默认端口 ★ ★ ★
    """
    import os
    import sys as _sys
    argv = list(_sys.argv)
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv):
            try:
                return int(argv[i + 1])
            except ValueError:
                break
        if a.startswith("--port="):
            try:
                return int(a.split("=", 1)[1])
            except ValueError:
                break
    try:
        off = int(os.environ.get("AIHUB_PORT_OFFSET", "0") or 0)
    except ValueError:
        off = 0
    if off:
        return default + off
    return default


def main() -> None:
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=_resolve_port(8919),
                   log_level="warning")


# ================================================================
# ★★ 2026-12-06 · 去重 / 出差 / 票务 / 天气（★ 用户第 6 条）
# ================================================================

@app.post("/api/dedupe/check")
def api_dedupe_check(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 拿一条候选事件去比对现有事件（★ 写入前先问一次）。"""
    cand = dict(data.get("candidate") or data)
    if not str(cand.get("title") or "").strip():
        raise HTTPException(status_code=400, detail="候选事件缺少标题")
    pool = store.list_events(start=str(cand.get("start_at") or "")[:10],
                             end=str(cand.get("start_at") or "")[:10]) or []
    hit, score, why = dedupe.find_duplicate(cand, pool)
    return {"duplicate": bool(hit), "score": round(score, 3), "reason": why,
            "kept_id": int(hit["id"]) if hit else 0,
            "kept_title": str(hit.get("title") or "") if hit else ""}


@app.post("/api/dedupe/merge")
def api_dedupe_merge(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 把候选事件合并进已有事件（★ 不产生新行）。"""
    cand = dict(data.get("candidate") or {})
    kept_id = int(data.get("kept_id") or 0)
    if not str(cand.get("title") or "").strip():
        raise HTTPException(status_code=400, detail="候选事件缺少标题")
    if not kept_id:
        pool = store.list_events(start=str(cand.get("start_at") or "")[:10],
                                 end=str(cand.get("start_at") or "")[:10]) or []
        hit, score, why = dedupe.find_duplicate(cand, pool)
        if not hit:
            raise HTTPException(status_code=404, detail="没找到可合并的重复事件")
        kept_id = int(hit["id"])
        kept = hit
        score = score
        why = why
    else:
        kept = next((e for e in store.list_events() if int(e.get("id") or 0) == kept_id), None)
        if not kept:
            raise HTTPException(status_code=404, detail="找不到保留方事件")
        _hit, score, why = dedupe.find_duplicate(
            cand, [e for e in store.list_events() if int(e.get("id") or 0) != kept_id])
    r = dedupe.merge_into(store, kept, cand, score, why)
    return {"ok": True, **r}


@app.get("/api/dedupe/merges")
def api_dedupe_merges(limit: int = 50, status: str = "") -> dict[str, Any]:
    """★ 合并记录（★ 可撤销）。"""
    return {"items": dedupe.list_merges(limit=limit, status=status)}


@app.post("/api/dedupe/merges/{mid}/undo")
def api_dedupe_undo(mid: int) -> dict[str, Any]:
    """★ 撤销一次合并（★ 被合并方插回一条）。"""
    r = dedupe.undo_merge(store, mid)
    if not r.get("ok"):
        raise HTTPException(status_code=404,
                            detail=str(r.get("message") or r.get("error") or "撤销失败"))
    return r


@app.post("/api/dedupe/scan")
def api_dedupe_scan(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 全库扫重复（★ 只报告，不动数据）。"""
    limit = int(data.get("limit") or 800)
    pairs = dedupe.scan_duplicates(store, limit=limit)
    return {"items": pairs, "count": len(pairs)}


@app.post("/api/dedupe/apply")
def api_dedupe_apply(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 存量去重：把扫描出的疑似重复**真的合并掉**（每条都写 merges 记录 → 可撤销）。

    ★ 2026-12-07：库里有历史遗留的重复（同一场会同步了三次、会后事项
      因 from_id 变化建了三份……）—— 写入时去重只管新数据，存量靠这里。
    """
    limit = int(data.get("limit") or 800)
    pairs = dedupe.scan_duplicates(store, limit=limit)
    merged = skipped = 0
    notes: list[str] = []
    for p in pairs:
        a, b = p["a"], p["b"]
        # ★ 保留信息更全的一条（有地点/备注/人的优先），字段互补
        def _richness(e: dict[str, Any]) -> int:
            return sum(1 for k in ("location", "note", "people", "owner", "end_at")
                       if str(e.get(k) or "").strip())
        kept, cand = (a, b) if _richness(a) >= _richness(b) else (b, a)
        r = dedupe.merge_into(store, kept, cand, p["score"], p["why"])
        # ★ 存量路径和写入路径的区别：两边的行**都在库里**。
        #   merge_into 只负责「信息并进保留方 + 留记录」，重复行要在这里删掉 ——
        #   schedule_merges.payload_json 存了完整字段 → **撤销 = 原样插回**。
        if int(cand.get("id") or 0) and int(cand["id"]) != int(kept.get("id") or 0):
            store.delete_event(int(cand["id"]))
        if r.get("merged"):
            merged += 1
            if len(notes) < 6:
                notes.append(f"「{str(cand.get('title'))[:20]}」→ #{kept['id']}")
        else:
            skipped += 1     # 之前合并过（幂等）—— 重复行照样清掉
    store.log_sync("dedupe-apply", merged, 0, skipped,
                   ("；".join(notes))[:400] or "扫描后无新合并")
    return {"ok": True, "scanned": len(pairs), "merged": merged,
            "skipped": skipped, "notes": notes}


# ================================================================
# ★ 设置（自动同步开关 / 常驻城市） + 出差打标
# ================================================================

@app.get("/api/settings/schedule")
def api_sched_settings() -> dict[str, Any]:
    return {"autosync": autosync.enabled(), "home_city": trips.home_city(),
            "running": autosync.is_running()}


@app.post("/api/settings/schedule")
def api_sched_settings_set(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    from hub import db
    if "autosync" in data:
        autosync.set_enabled(bool(data.get("autosync")))
    if str(data.get("home_city") or "").strip():
        db.set_setting(trips.HOME_CITY_KEY, str(data["home_city"]).strip())
    return {"ok": True, "autosync": autosync.enabled(),
            "home_city": trips.home_city()}


@app.post("/api/trips/mark")
def api_trips_mark() -> dict[str, Any]:
    """★ 把识别出的出差段写回事件（is_trip / dest_city）。"""
    n = trips.mark_trip_events()
    return {"ok": True, "marked": n}


@app.get("/api/trips")
def api_trips(days_ahead: int = 45, with_weather: int = 1) -> dict[str, Any]:
    """★ 出差视图（★ 识别 + 目的地天气 + 着装/行程建议 + 票务）。"""
    try:
        return trips.build_trip_view(with_weather=bool(with_weather),
                                     days_ahead=days_ahead)
    except Exception as e:       # noqa: BLE001
        return {"trips": [], "error": str(e)}


@app.get("/api/trips/{dest}/weather")
def api_trip_weather(dest: str, start: str = "", end: str = "") -> dict[str, Any]:
    """★ 某目的地一段日期的天气（★ open-meteo，★ 免费无需 key）。"""
    if not start or not end:
        raise HTTPException(status_code=400, detail="缺少日期范围")
    return weather.forecast(dest, start, end)


@app.get("/api/weather")
def api_weather(city: str, start: str = "", end: str = "") -> dict[str, Any]:
    """★ 通用天气查询。"""
    if not start or not end:
        raise HTTPException(status_code=400, detail="缺少日期范围")
    return weather.forecast(city, start, end)


@app.get("/api/tickets")
def api_tickets(dest: str = "", date_from: str = "", event_id: int = 0) -> dict[str, Any]:
    """★ 票务列表（★ 机票 / 高铁）。"""
    items = trips.list_tickets(dest=dest, date_from=date_from, event_id=event_id)
    return {"items": items, "count": len(items)}


@app.post("/api/tickets")
def api_ticket_upsert(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 录入 / 更新票务。"""
    tid = int(data.get("id") or 0) or None
    try:
        row_id = trips.upsert_ticket(data, tid)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "id": row_id}


@app.delete("/api/tickets/{tid}")
def api_ticket_delete(tid: int) -> dict[str, Any]:
    trips.delete_ticket(tid)
    return {"ok": True}


@app.post("/api/trips/advice")
def api_trip_advice(data: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """★ 生成出差建议（★ 着装 + 行程 + 票务攻略）。

    ★ 用 AI 生成（★ 标 ai=1），★ 天气来自真实 API。
    """
    dest = str(data.get("dest") or "").strip()
    start = str(data.get("start") or "")[:10]
    end = str(data.get("end") or "")[:10]
    kind = str(data.get("kind") or "dress")
    if not dest:
        raise HTTPException(status_code=400, detail="缺少目的地")
    # ★ guide：前端只传 ticket_id → 这里把票面读出来喂给提示词
    if kind == "guide" and not data.get("ticket"):
        tid = int(data.get("ticket_id") or 0)
        if tid:
            data["ticket"] = trips.get_ticket(tid) or {}
    wx = weather.forecast(dest, start, end) if start and end else {"days": []}
    existing = trips.get_advice(trips._advice_key(dest, start, end), kind=kind,
                                ticket_id=int(data.get("ticket_id") or 0))
    if existing and existing.get("content") and not data.get("force"):
        return {"ok": True, "cached": True, **existing}
    prompt = _trip_advice_prompt(dest, start, end, kind, wx, data)
    try:
        r = await_ai(prompt)
    except Exception as e:       # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"AI 生成失败：{e}")
    content = str((r or {}).get("text") or "")
    if not content.strip():
        raise HTTPException(status_code=502, detail="AI 没返回内容")
    key = trips._advice_key(dest, start, end)
    aid = trips.save_advice(key, kind, content,
                            model=str((r or {}).get("model") or ""))
    return {"ok": True, "id": aid, "content": content, "model": (r or {}).get("model", ""),
            "weather": wx}


def _trip_advice_prompt(dest: str, start: str, end: str, kind: str,
                        wx: dict[str, Any], data: dict[str, Any]) -> str:
    """★ 出差建议提示词（★ 天气用真实数据）。"""
    lines = []
    for d in (wx.get("days") or [])[:7]:
        lines.append(f"- {d.get('date')}：{d.get('tmin')}~{d.get('tmax')}℃"
                     f"，降水概率 {d.get('pop')}%，{d.get('desc')}")
    wx_txt = "\n".join(lines) or "（没取到天气预报）"
    if kind == "guide":
        tk = data.get("ticket") or {}
        tk_txt = "、".join(f"{k}={v}" for k, v in tk.items() if v) or "（未填票务）"
        return (f"你是行程攻略助手。目的地：{dest}，日期 {start}~{end}。\n"
                f"票务信息：{tk_txt}\n"
                f"目的地天气预报：\n{wx_txt}\n\n"
                f"请给出：从出发地到目的地的交通衔接建议（机场/车站到市区）、"
                f"当地天气对应的着装与携带物品提示、当地注意事项。"
                f"要点式，控制在 8 条以内，不要空话。")
    return (f"你是差旅生活助理。目的地：{dest}，日期 {start}~{end}。\n"
            f"目的地天气预报：\n{wx_txt}\n\n"
            f"请给出：每天的穿衣建议（含早晚温差）、饮食建议、"
            f"以及一条实用行程提醒。要点式，控制在 8 条以内，不要空话。")


def await_ai(prompt: str) -> dict[str, Any]:
    """★ 调统一 AI 层（★ async → dict）。"""
    import asyncio as _a

    async def _run():
        r = await ai_service.chat(
            [{"role": "user", "content": prompt}], temperature=0.6)
        return r if isinstance(r, dict) else {"text": str(r)}

    try:
        loop = _a.get_running_loop()
    except RuntimeError:
        loop = None
    if loop and loop.is_running():
        return {"text": "", "error": "同步上下文不可用"}
    return _a.run(_run())


@app.post("/api/sync/auto")
async def api_sync_auto(data: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """★ 手动触发「自动同步 + 去重 + AI 判定」流水线。

    ★ 2026-12-07：委托给 ``autosync.run_once``（批量 AI 分诊 + 防抖 + 开关），
      日历/纪要走 service.sync_calendar / sync_meeting —— 那两条路径里
      **已经接了去重管道**（uid 幂等 + 跨来源合并）。force=1 无视防抖。
    """
    force = bool(data.get("force"))
    return await asyncio.to_thread(autosync.run_once, force, "manual")


def run_auto_sync(enabled: bool = True, days: int = 30) -> dict[str, Any]:
    """★ 兼容旧调用：委托 autosync.run_once。"""
    return autosync.run_once(force=bool(enabled), reason="manual")


# ================================================================
# ★ 启动钩子：★ 建表 + 后台自动同步
# ================================================================
def _startup_bootstrap() -> None:
    """★ 服务启动时：建表 + 后台线程跑一次自动同步。

    ★ 2026-12-07：建表统一走 ``store.ensure_schema()``（幂等 DDL：
      schedule_events 加 sources/dest_city/is_trip + merges/tickets/advice 三张表）。
    ★ 后台跑（★ 不阻塞端口监听）；autosync.run_once 自带防抖
      （20 分钟内跑过就跳过）+ 设置开关 ``schedule.autosync``。
    """
    try:
        store.ensure_schema()
    except Exception as e:       # noqa: BLE001
        print(f"[schedule] 建表失败：{e}")

    def _worker() -> None:
        import time as _t
        _t.sleep(3.0)          # ★ 等端口起来再同步
        try:
            r = autosync.run_once(reason="startup")
            print(f"[schedule] 自动同步：{r.get('message') or r}")
        except Exception as e:   # noqa: BLE001
            print(f"[schedule] 自动同步失败：{e}")

    try:
        import threading
        threading.Thread(target=_worker, daemon=True, name="sched-autosync").start()
    except Exception as e:       # noqa: BLE001
        print(f"[schedule] 自动同步线程启动失败：{e}")


try:
    from fastapi import FastAPI as _F

    @app.on_event("startup")
    async def _on_startup() -> None:       # noqa: D401
        _startup_bootstrap()
except Exception:       # noqa: BLE001
    pass


# ============================================================
# 静态（★★★ 必须放在**所有 API 路由之后** ★★★）
# ============================================================
# ★ 踩过的坑：`app.mount("/", StaticFiles(...))` 会接管**所有**路径。
#   如果它注册在 API 路由之前，后注册的 `/api/...` 就**永远匹配不到** ——
#   StaticFiles 只处理 GET，对 POST 直接返回 405 Method Not Allowed。
#   症状：openapi.json 里能看到路由，但一调就 405。
#   ⇒ 静态挂载必须放在**所有 API 路由之后**。
# ★ 2026-12-06：★ 本次就踩了这个坑（★ 新加的 /api/sync/auto 一直 405）
if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")


if __name__ == "__main__":
    main()
