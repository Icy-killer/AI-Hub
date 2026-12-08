"""个人行程 · 服务启动自动同步（2026-12-06）。

**用户原话**
> 「服务启动要自动获取日历、会议纪要等相关信息，分析要不要写入日程和提醒」

**流程**（后台线程跑，不阻塞端口）
--------------------------------
1. ``service.sync_calendar(30)``  —— 系统日历 → schedule_events（uid 幂等 + 去重管道）
2. ``service.sync_meeting(45)``   —— 会议纪要待办 → schedule_events（同上）
3. **AI 逐条分析**本轮新增/未分析的条目：「值不值得写入日程？是日程还是提醒？」
   - 值得 → 定 kind（event/todo/reminder）+ 优先级，写 ai_confidence
   - AI 说不用记 → status='cancelled' + note 里写明理由（UI 可见、可改回）
4. ``store.log_sync("autosync", ...)`` —— sync_log 留痕

**开关与防抖**
------------
- 设置键 ``schedule.autosync``（bool，默认 True）—— 前端「数据来源」视图可关
- 启动后 **20 分钟内已跑过**就跳过（防止开发期反复重启把 CalDAV 打爆；
  日历同步一次要 43~150 秒）。手动 ``POST /api/sync/autosync?force=1`` 可无视。

**诚实性**
--------
- AI 分析只动**本轮新增**的条目（按 created_at >= 本次开始时间圈定），不翻旧账
- AI 挂了就跳过第 3 步，同步结果照常 —— 日志里写明「AI 分析不可用」
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from typing import Any

from hub.modules.schedule import service, store

#: 设置键
AUTOSYNC_KEY = "schedule.autosync"

#: 防抖窗口（分钟）：20 分钟内跑过就跳过
_DEBOUNCE_MIN = 20

_lock = threading.Lock()
_running = False


def enabled() -> bool:
    from hub import db
    v = db.get_setting(AUTOSYNC_KEY, True)
    if isinstance(v, str):
        return v.lower() not in ("0", "false", "no", "off")
    return bool(v)


def set_enabled(on: bool) -> None:
    from hub import db
    db.set_setting(AUTOSYNC_KEY, bool(on))


def _recent_run_minutes() -> float | None:
    """最近一次 autosync 是几分钟前跑的（没跑过返回 None）。"""
    logs = store.list_sync_log(30)
    for lg in logs:
        if str(lg.get("source") or "") == "autosync":
            try:
                t = datetime.strptime(str(lg["started_at"])[:19], "%Y-%m-%d %H:%M:%S")
                return (datetime.now() - t).total_seconds() / 60.0
            except ValueError:
                continue
    return None


def is_running() -> bool:
    return _running


# ================================================================
# AI 逐条分析：值不值得写入？是日程还是提醒？
# ================================================================

async def ai_triage(new_events: list[dict[str, Any]]) -> dict[str, Any]:
    """对本轮新增条目做 AI 分诊。返回 {"analyzed": n, "kept": n, "skipped": n, ...}。

    ★ 只分析**有内容的**条目（标题 ≥4 字），一批最多 20 条（超出的下轮再说）。
    """
    from hub.modules.schedule import ai_helper

    todo = [e for e in new_events
            if len(str(e.get("title") or "").strip()) >= 4][:20]
    if not todo:
        return {"analyzed": 0, "kept": 0, "skipped": 0, "message": "没有需要分析的条目"}

    lines = []
    for e in todo:
        bits = [f"id={e['id']}", str(e.get("title") or "")[:80]]
        if e.get("location"):
            bits.append(f"地点:{str(e['location'])[:30]}")
        if e.get("start_at"):
            bits.append(str(e["start_at"])[:16])
        if e.get("note"):
            bits.append("备注:" + str(e["note"])[:60].replace("\n", " "))
        lines.append("- " + " | ".join(bits))

    prompt = (
        "下面是刚从系统日历/会议纪要同步进来的条目。逐条判断：\n"
        "1. **值不值得写进个人行程**？（纯节假日、纯占位、重复无信息量的 → 不值得）\n"
        "2. 值得的话是**日程**（有固定时间要参加）还是**提醒/待办**（要做的事）？\n\n"
        f"{chr(10).join(lines)}\n\n"
        '只输出 JSON 数组，每条一个对象：'
        '{"id": 数字, "worth": true/false, "kind": "event|todo|reminder", '
        '"priority": "高|中|低", "reason": "一句话理由"}')
    try:
        res = await ai_helper._chat(
            [{"role": "system",
              "content": "你是日程分诊助理。只输出 JSON 数组，不要解释。"},
             {"role": "user", "content": prompt}],
            temperature=0.2, max_tokens=1600, structured=True)
    except ai_helper.ScheduleAIError as e:
        return {"analyzed": 0, "kept": 0, "skipped": 0,
                "message": f"AI 分析不可用：{str(e)[:120]}"}

    text = str(res.get("text") or "")
    # 模型爱包 ```json 围栏 —— 抠出数组
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return {"analyzed": 0, "kept": 0, "skipped": 0,
                "message": "AI 返回里没有 JSON 数组"}
    try:
        verdicts = json.loads(text[start:end + 1])
    except ValueError:
        return {"analyzed": 0, "kept": 0, "skipped": 0,
                "message": "AI 返回的 JSON 解析失败"}

    by_id = {int(e["id"]): e for e in todo}
    kept = skipped = 0
    for v in verdicts:
        if not isinstance(v, dict):
            continue
        try:
            eid = int(v.get("id") or 0)
        except (TypeError, ValueError):
            continue
        ev = by_id.get(eid)
        if not ev:
            continue
        worth = bool(v.get("worth", True))
        kind = str(v.get("kind") or "")
        prio = str(v.get("priority") or "")
        reason = str(v.get("reason") or "")[:120]
        upd: dict[str, Any] = {"ai_confidence": 0.9 if worth else 0.5}
        if worth and kind in ("event", "todo", "reminder"):
            upd["kind"] = kind
        if prio in ("高", "中", "低"):
            upd["priority"] = prio
        if reason:
            note = str(ev.get("note") or "").rstrip()
            tag = f"[AI 分诊] {'写入' if worth else '暂不写入'}：{reason}"
            if tag not in note:
                upd["note"] = (note + "\n" + tag).strip()[:800]
        if not worth:
            # ★ 不删行 —— status=cancelled，UI 可见可改回（诚实性）
            upd["status"] = "cancelled"
            skipped += 1
        else:
            kept += 1
        store.upsert_event(upd, eid)

    return {"analyzed": len(verdicts), "kept": kept, "skipped": skipped,
            "message": f"AI 分诊 {len(verdicts)} 条：写入 {kept}，暂不写 {skipped}"}


# ================================================================
# 主流程（同步线程里跑；AI 部分用 asyncio.run）
# ================================================================

def run_once(force: bool = False, reason: str = "startup") -> dict[str, Any]:
    """一次完整自动同步。返回结果 dict（也写 sync_log）。"""
    global _running
    if not force and not enabled():
        return {"ok": True, "skipped": True, "message": "设置里关了自动同步"}
    mins = _recent_run_minutes()
    if not force and mins is not None and mins < _DEBOUNCE_MIN:
        return {"ok": True, "skipped": True,
                "message": f"{mins:.0f} 分钟前刚跑过（防抖 {_DEBOUNCE_MIN} 分钟）"}
    with _lock:
        if _running:
            return {"ok": True, "skipped": True, "message": "已有一轮在跑"}
        _running = True

    # ★ 2026-12-07：本轮新增用 **uid 快照差集** 圈定，不用 created_at ——
    #   sync_calendar/sync_meeting 各自写日志、各自插行，created_at 精确到秒，
    #   「started 之后创建的」和「本轮插入的」会有竞态（实测小寒 10:44:33
    #   插入、started 记成 10:44:34 → 分诊圈了个空）。
    before_uids = {str(e.get("uid") or "") for e in store.list_events(limit=2000)}

    try:
        cal = service.sync_calendar(30)
        mtg = service.sync_meeting(45)

        # ---- 本轮新增 = uid 差集 ----
        after_evs = store.list_events(limit=2000)
        new_evs = [e for e in after_evs
                   if str(e.get("uid") or "") not in before_uids]

        # ---- AI 分诊（async → 线程里开事件循环）----
        import asyncio
        try:
            triage = asyncio.run(ai_triage(new_evs))
        except Exception as e:      # noqa: BLE001
            triage = {"analyzed": 0, "kept": 0, "skipped": 0,
                      "message": f"AI 分诊异常：{type(e).__name__}: {e}"}

        added = int(cal.get("added") or 0) + int(mtg.get("added") or 0)
        msg = (f"[{reason}] 日历 +{cal.get('added', 0)}（共 {cal.get('total', 0)}），"
               f"纪要 +{mtg.get('added', 0)}；{triage.get('message', '')}")
        store.log_sync("autosync", added,
                       int(cal.get("updated") or 0) + int(mtg.get("updated") or 0),
                       0, msg[:400])
        return {"ok": True, "calendar": cal, "meeting": mtg, "triage": triage,
                "message": msg}
    finally:
        with _lock:
            _running = False


def start_background(reason: str = "startup") -> threading.Thread:
    """起一个后台线程跑 run_once（不阻塞端口）。"""
    def _worker():
        try:
            r = run_once(reason=reason)
            print(f"[autosync] {r.get('message') or r}", flush=True)
        except Exception as e:      # noqa: BLE001
            import traceback
            print(f"[autosync] 失败：{e}\n{traceback.format_exc()}", flush=True)

    t = threading.Thread(target=_worker, name="sched-autosync", daemon=True)
    t.start()
    return t