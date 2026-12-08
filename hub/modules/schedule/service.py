"""个人行程日历 · 聚合服务（把四个来源汇成一张图）。

**数据流**
--------
    ① 本地日历 App   ─┐
    ② 会议纪要待办   ─┤
    ③ 口述/截图指令  ─┼→  schedule_events  →  准备项/提醒/关联  →  前端
    ④ 手动指令+联系人 ─┘

**同步策略**
----------
- 本地日历：**按 uid 去重**，只更新不重复插入（用户改了下系统日历，要能跟过来）
- 会议纪要：**每次重新推导**（纪要随时会更新），但已存在的不重复建
- 口述/指令：落库后由用户确认再进 events

**幂等**
------
重复点「同步」不会产生重复条目 —— 这是最容易出问题的地方，所以 uid
统一用 ``cal:<uid>`` / ``mtg:<session>:<hash>`` / ``inb:<id>`` 前缀区分来源。
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta
from typing import Any

from hub.modules.schedule import (ai_helper, calendar_bridge, dedupe,
                                  meeting_bridge, smart, store)


def _dedupe_write(payload: dict[str, Any], day_hint: str = "") -> dict[str, Any]:
    """★ 2026-12-06 去重管道：写入前比对，撞上了就合并而不是插新行。

    返回 ``{"inserted": eid|0, "merged": bool, "dup_skipped": bool,
    "kept_id": int, "reason": str}``。
    uid 命中（老逻辑）由调用方先处理；这里只管**跨来源的同一件事**。

    ★ 2026-12-07 修：``merge_into`` 对「此前已合并过」的重复返回 merged=False
      （幂等跳过），原来被 ``**r`` 展开覆盖 → 调用方把这种**既没插行也没新合并**
      的情况计成 added（实测 run3「日历 +1」但 sqlite_sequence 纹丝不动）。
      现在用 dup_skipped 单独标出来。
    """
    day = day_hint or str(payload.get("start_at") or "")[:10] \
        or str(payload.get("due_at") or "")[:10]
    pool = dedupe.candidate_pool(store, day) if day else []
    kept, score, why = (None, 0.0, "")
    if pool:
        kept, score, why = dedupe.find_duplicate(payload, pool)
    if kept is None:
        return {"inserted": store.upsert_event(payload), "merged": False,
                "dup_skipped": False, "kept_id": 0, "reason": ""}
    r = dedupe.merge_into(store, kept, payload, score, why)
    # ★ merged=False = 这条重复此前已合并过（merges 表有记录）→ 只计数不重写
    return {"inserted": 0, "merged": True,
            "dup_skipped": not bool(r.get("merged")),
            "kept_id": int(kept["id"]), "reason": why}


#: 系统日历里常见的「占位/无意义」标题 —— 直接丢掉，不进日程
#: （用户在日历里点「新建事件」但没改标题，就会留下这些）
_PLACEHOLDER_TITLES = {
    "新建日程", "新建事件", "新事件", "新建", "未命名事件", "新日程",
    "new event", "untitled", "event",
}


def _is_placeholder(title: str) -> bool:
    t = (title or "").strip().lower()
    return t in _PLACEHOLDER_TITLES or t in {x.lower() for x in _PLACEHOLDER_TITLES}


def _today() -> date:
    return date.today()


def _now() -> datetime:
    return datetime.now()


def _hash(s: str) -> str:
    return hashlib.sha1((s or "").encode("utf-8")).hexdigest()[:12]


# ================================================================
# 1. 同步本地日历
# ================================================================

def sync_calendar(days: int = 30) -> dict[str, Any]:
    """把系统日历的事件同步进工作台。

    只读系统日历，**不改系统日历**。
    """
    res = calendar_bridge.fetch_events(days)
    if not res.ok:
        return {"ok": False, "message": res.message, "added": 0, "updated": 0}

    added = updated = skipped = merged = dup_skipped = 0
    merge_notes: list[str] = []
    for ev in res.events:
        uid = f"cal:{ev.uid or _hash(ev.title + ev.start_at)}"
        # 系统日历里的「[待办] xxx」是待办不是行程
        title = ev.title
        kind = "event"
        if title.startswith("[待办]"):
            title = title[len("[待办]"):].strip()
            kind = "todo"
        # 「新建日程」这类没改过的占位标题 → 丢��
        if _is_placeholder(title):
            skipped += 1
            continue
        # 系统日历里 9:00-9:15 的短时段其实是「全天待办」被挪到 9 点
        # → 按「有明确时间」判断，日历待办保留原时间但标记为 todo
        old = store.find_by_uid(uid)
        payload = {
            "uid": uid,
            "title": title[:200],
            "note": ev.note[:800],
            "location": ev.location[:120],
            "start_at": ev.start_at,
            "end_at": ev.end_at,
            "all_day": 1 if ev.all_day else 0,
            "kind": kind,
            "priority": "中",
            "status": "active",
            "source": "calendar",
            "source_ref": ev.calendar,
            "tags": ev.calendar,
            # ★ 待办没有真正的「开始」，只有「截止日」——
            #   系统日历给它塞的 09:00 只是占位，所以 due_at 取日期本身。
            "due_at": (ev.start_at[:10] if kind == "todo" and ev.start_at else ""),
        }
        if old:
            # 标题或时间变了才更新
            if (str(old.get("title") or "") != payload["title"]
                    or str(old.get("start_at") or "") != payload["start_at"]):
                store.upsert_event(payload, old["id"])
                updated += 1
        else:
            # ★ 去重管道：uid 没撞 → 再看是不是**别的来源**的同一件事
            r = _dedupe_write(payload)
            if r["dup_skipped"]:
                dup_skipped += 1     # 此前已合并过（幂等），既没插行也没新记录
            elif r["merged"]:
                merged += 1
                if len(merge_notes) < 5:
                    merge_notes.append(f"「{payload['title'][:24]}」→ #{r['kept_id']}")
            else:
                added += 1

    store.log_sync("calendar", added, updated,
                   len(res.events) - added - updated,
                   (res.message or f"{len(res.events)} 条")
                   + (f"；去重合并 {merged} 条：" + "、".join(merge_notes) if merged else "")
                   + (f"；此前已合并跳过 {dup_skipped}" if dup_skipped else ""))
    return {
        "ok": True,
        "added": added,
        "updated": updated,
        "merged": merged,
        "dup_skipped": dup_skipped,
        "total": len(res.events),
        "calendars": res.calendars,
        "message": res.message,
    }


# ================================================================
# 2. 同步会议纪要待办
# ================================================================

def sync_meeting(days_back: int = 45) -> dict[str, Any]:
    """把会议纪要里的待办同步成可执行待办。

    已有同 source_ref 的不重复建。
    """
    todos = meeting_bridge.extract_meeting_todos(days_back=days_back)
    added = updated = merged = dup_skipped = 0
    for t in todos:
        uid = f"mtg:{t.session_id}:{_hash(t.content[:60])}"
        old = store.find_by_uid(uid)
        due = t.deadline or ""
        payload = {
            "uid": uid,
            "title": t.content[:200],
            "note": (f"来自会议纪要：{t.session_title}"
                     + (f"（{t.session_date}）" if t.session_date else "")
                     + (f"\n{t.deadline_note}" if t.deadline_note else "")),
            "start_at": due + "T18:00" if due else "",
            "end_at": "",
            "kind": "todo",
            "priority": t.priority,
            "status": "active",
            "owner": t.owner,
            "source": "meeting",
            "source_ref": str(t.session_id),
            "tags": "会议纪要",
            "due_at": due,
        }
        if old:
            if str(old.get("title") or "") != payload["title"]:
                store.upsert_event(payload, old["id"])
                updated += 1
        else:
            # ★ 去重管道：纪要待办和日历里的同一件事 → 合并进日历那条
            r = _dedupe_write(payload)
            if r["dup_skipped"]:
                dup_skipped += 1
            elif r["merged"]:
                merged += 1
            else:
                added += 1

    store.log_sync("meeting", added, updated, 0,
                   f"{len(todos)} 条纪要待办"
                   + (f"；去重合并 {merged} 条" if merged else "")
                   + (f"；此前已合并跳过 {dup_skipped}" if dup_skipped else ""))
    return {"ok": True, "added": added, "updated": updated, "merged": merged,
            "dup_skipped": dup_skipped, "total": len(todos)}


# ================================================================
# 3. 应用 AI 解析结果（口述/截图）
# ================================================================

def apply_parsed(items: list[dict[str, Any]], inbox_id: int = 0) -> dict[str, Any]:
    """把 AI 解析出的事件落库。"""
    added = merged = dup_skipped = 0
    for it in items:
        if not it.get("title"):
            continue
        uid = f"inb:{inbox_id}:{_hash(it['title'])}" if inbox_id \
            else f"inb:{_hash(it['title'] + str(it.get('start_at')))}"
        payload = {
            "uid": uid,
            "title": it["title"][:200],
            "note": (it.get("note") or "")[:800],
            "location": (it.get("location") or "")[:120],
            "start_at": it.get("start_at") or "",
            "end_at": it.get("end_at") or "",
            "kind": it.get("kind") or "todo",
            "priority": it.get("priority") or "中",
            "status": "active",
            "owner": it.get("owner") or "",
            "source": "inbox",
            "source_ref": str(inbox_id),
            "tags": "AI解析",
            "due_at": it.get("due_at") or "",
            "ai_confidence": it.get("confidence", 0.6),
            "people": ",".join(it.get("people") or []),
        }
        if not store.find_by_uid(uid):
            # ★ 去重管道：口述的一条和日历/纪要里已有的同一件事 → 合并
            r = _dedupe_write(payload)
            if r["dup_skipped"]:
                dup_skipped += 1
            elif r["merged"]:
                merged += 1
            else:
                added += 1
    if inbox_id:
        store.set_inbox_parsed(inbox_id, {"applied": added}, "applied")
    return {"ok": True, "added": added, "merged": merged,
            "dup_skipped": dup_skipped}


# ================================================================
# 4. 生成准备项 / 提醒 / 关联（智能核心）
# ================================================================

async def decorate(event_id: int, use_ai: bool = False) -> dict[str, Any]:
    """给单个事件算准备项 + 提醒，并存回。"""
    ev = store.get_event(event_id)
    if not ev:
        return {"ok": False, "message": "找不到这个事件"}

    # ---- 准备项 ----
    prep: list[dict[str, str]] = []
    ctx = ""
    if ev.get("source") == "meeting" and ev.get("source_ref"):
        sid = int(ev["source_ref"] or 0)
        m = meeting_bridge.meeting_context(sid)
        if m:
            ctx = " ".join(str(m.get(k) or "") for k in
                            ("topic", "summary", "meeting_type"))[:800]
            pts = "；".join(str(p.get("content") or "")[:80]
                            for p in (m.get("points") or [])[:6])
            if pts:
                ctx += " 纪要要点：" + pts
    prep = smart.infer_prep(str(ev.get("title") or ""),
                            topic=ctx[:400], summary=ctx[400:800])

    if use_ai and prep:
        try:
            prep = await ai_helper.enrich_prep(str(ev.get("title") or ""), ctx, prep)
        except Exception:          # noqa: BLE001 — AI 挂了不影响规则版准备项
            pass

    # ---- 提醒 ----
    store.clear_reminders(event_id)
    rems = smart.infer_reminders(ev, prep_count=len(prep))
    for r in rems:
        store.add_reminder(event_id, r["fire_at"], r["offset_min"],
                           r["reason"], r["kind"])

    # ---- 存回 ----
    store.upsert_event({"prep_items": prep}, event_id)
    return {"ok": True, "prep": prep, "reminders": rems}


async def decorate_all(limit: int = 300, use_ai: bool = False) -> dict[str, Any]:
    """批量给所有「像会」的条目算准备项与提醒。

    ★ 2026-11-30：不能只处理 kind='event' ——
      系统日历里大部分会议是以**待办**形式记的（「[待办] M30 发布会」），
      只处理 event 会漏掉一大半会议的准备项。
    """
    evs = store.list_events(limit=limit)
    n = 0
    for e in evs:
        title = str(e.get("title") or "")
        # 「【会后】xxx」是我们自己生成的会后待办 —— 它不需要「会前准备」
        if title.startswith("【会后】"):
            continue
        if e.get("kind") != "event" and not any(
                w in title for w in ("会", "发布会", "评审", "复盘", "汇报", "会议")):
            continue
        await decorate(int(e["id"]), use_ai=use_ai)
        n += 1
    return {"ok": True, "count": n}


def rebuild_links() -> dict[str, Any]:
    """重建智能关联（待办→会议 的准备关系 + 会后事项）。"""
    evs = store.list_events(limit=800)
    todos = [e for e in evs if e.get("kind") == "todo"]
    # ★ 会议候选要包含 **event 和 todo 两种** ——
    #   系统日历里大部分会议是以「[待办] M30 发布会」这种形式记的，
    #   只传 kind='event' 会漏掉一大半。
    meetings = [e for e in evs if smart._looks_like_meeting(e)]

    # 清掉旧的自动关联（保留手动 dismiss 的不动：只删 active 的 prep）
    for l in store.list_links():
        if l.get("kind") == "prep" and l.get("status") == "active":
            store.dismiss_link(int(l["id"]))

    links = smart.infer_links(meetings, todos)
    made = 0
    follow_made = 0
    for l in links:
        # ---- 会后事项：真的建出来 ----
        if l.get("kind") == "follow" and not l.get("to_id"):
            title = l.get("title") or ""
            if not title:
                continue
            uid = f"flw:{l['from_id']}:{_hash(title)}"
            if not store.find_by_uid(uid):
                # 会后事项：默认排在会议结束后 1 天
                base_ev = store.get_event(int(l["from_id"])) or {}
                due = ""
                sa = str(base_ev.get("start_at") or "")
                if len(sa) >= 10:
                    y, m, dd = (int(x) for x in sa[:10].split("-"))
                    d = date(y, m, dd) + timedelta(days=1)
                    due = d.isoformat()
                store.upsert_event({
                    "uid": uid,
                    "title": title[:200],
                    "note": l.get("reason", ""),
                    "start_at": (due + "T18:00") if due else "",
                    "kind": "todo",
                    "priority": "中",
                    "status": "active",
                    "source": "manual",
                    "source_ref": str(l["from_id"]),
                    "tags": "会后",
                    "due_at": due,
                })
                follow_made += 1
            continue
        if not l.get("from_id") or not l.get("to_id"):
            continue
        store.add_link(int(l["from_id"]), int(l["to_id"]),
                       l.get("kind", "prep"), l.get("reason", ""),
                       l.get("confidence", 0.5))
        made += 1
    return {"ok": True, "count": made, "followups": follow_made}


# ================================================================
# 5. 汇总视图
# ================================================================

def build_view(days: int = 14, today: date | None = None) -> dict[str, Any]:
    """给前端的完整视图。"""
    today = today or _today()
    now = _now()
    start = today.isoformat()
    end = (today + timedelta(days=days)).isoformat()

    evs = store.list_events(start=start, end=end, limit=800)
    # 无时间但未完成的待办也要带上（它们才是「要做的事」）
    open_todos = [e for e in store.list_events(kinds=["todo"], limit=800)
                  if e.get("status") == "active"]

    all_events = evs + [t for t in open_todos
                        if t["id"] not in {e["id"] for e in evs}]

    # 今天的
    today_events = [e for e in evs if str(e.get("start_at") or "")[:10] == start]
    week_todos = []
    for t in open_todos:
        due = str(t.get("due_at") or "")
        if due and due[:10] <= end:
            week_todos.append(t)

    conflicts = smart.detect_conflicts(evs)
    focus = smart.focus_for_today(today_events, week_todos, now=now)

    # 每个事件的准备项数量（前端角标）
    for e in all_events:
        prep = e.get("prep_items") or []
        e["prep_count"] = len(prep) if isinstance(prep, list) else 0

    reminders = store.list_reminders("pending", limit=100)

    # 按日期分组
    by_day: dict[str, list[dict[str, Any]]] = {}
    for e in evs:
        if not e.get("start_at"):
            continue
        d = str(e["start_at"])[:10]
        by_day.setdefault(d, []).append(e)

    return {
        "today": start,
        "days": days,
        "events": all_events,
        "by_day": by_day,
        "today_events": today_events,
        "week_todos": week_todos,
        "focus": focus,
        "conflicts": conflicts,
        "reminders": reminders,
        "counts": store.counts_by_source(),
        "contacts": store.list_contacts(),
        "sync_log": store.list_sync_log(10),
    }


def stats() -> dict[str, Any]:
    evs = store.list_events(limit=2000)
    today = _today().isoformat()
    # ★ 2026-12-03：加 last_sync —— 前端靠它判断「数据是不是旧的」，
    #   超过 30 分钟就自动同步一次（用户反馈「取不到日历数据」）。
    last_sync = ""
    try:
        logs = store.list_sync_log(20)
        for lg in logs:
            if lg.get("source") == "calendar":
                last_sync = str(lg.get("started_at") or "")
                break
    except Exception:
        pass
    return {
        "total": len(evs),
        "events": sum(1 for e in evs if e.get("kind") == "event"),
        "todos": sum(1 for e in evs if e.get("kind") == "todo"),
        "today": sum(1 for e in evs if str(e.get("start_at") or "")[:10] == today),
        "sources": store.counts_by_source(),
        "contacts": len(store.list_contacts()),
        "pending_reminders": len(store.list_reminders("pending", 500)),
        "last_sync": last_sync,
    }
