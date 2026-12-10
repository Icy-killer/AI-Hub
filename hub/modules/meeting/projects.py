#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""会议纪要 · **项目页**（★ 关键事项 → 框选 → 一键同步到日历 ★）

这个模块解决什么
----------------
用户原话：「增加一个新的项目页，就是提取关键事项，允许框选后一键同步到
个人行程日历和电脑日历 APP」。

拆成三件事：

1. **提取关键事项**（★ 不另写一套提取逻辑 ★）
   —— 纪要生成时，LLM 的结构化结果**已经落在** ``meeting_highlights`` 表里：
      kind='todo' / 'decision' / 'timeline' / 'point' …
      字段自带 content（事项）/ owner（负责人）/ deadline（时间）/ priority。
   —— ★ ★ ★ 所以这里**只读不写**，★ ★ ★
      直接把已经结构化好的东西读出来，★ **绝不重新让 LLM 再抽一遍** ★ ★ ★
   —— 动态内容块的类型定义（blocks.py 的 DEFAULT_TITLES）★ 用它来做兜底分类 ★

2. **框选**（前端做，★ 后端只提供「选中的文本 → 结构化事项」★）
   —— 用户在纪要页面框选一段文字 / 勾几条事项，★ ★ ★
      前端把选中的原文 + 上下文 POST 过来，★ ★ ★
      后端**复用同一套 owner / deadline 解析规则**把它变成结构化事项。★★ ★ ★
   —— owner / deadline 的解析规则来自 schedule 模块的 meeting_bridge，
      ★ ★ ★ 本模块**不重复实现**，★ ★ ★
      改为**调用 schedule 服务的现成接口**（★ 跨进程 HTTP ★）★★ ★ ★

3. **一键同步**（★ 两条路 ★）
   ① **个人行程日历** = schedule 模块的 ``schedule_events`` 表
      → ``POST http://127.0.0.1:8919/api/events``
   ② **电脑日历 APP** = macOS Calendar.app
      → ``POST http://127.0.0.1:8919/api/calendar/events``
      → ★ ★ ★ 复用 schedule 的 calendar_bridge.create_event（AppleScript）★★ ★ ★

为什么走 HTTP 而不是直接 import
--------------------------------
★ meeting 与 schedule 是**两个独立进程**（8911 / 8919），★ ★ ★
★ 硬 import 会把 schedule 的模块路径塞进 meeting 的 sys.path，★ ★ ★
★ 在打包版（PyInstaller）里会出「同目录 import 失效」那类问题。★★ ★ ★
★ 所以：**跨模块只走 HTTP**，★ ★ ★ 与项目里其它模块的做法一致。★★ ★ ★
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from typing import Any

import mpaths

HUB_ROOT = mpaths.HUB_ROOT
if str(HUB_ROOT) not in sys.path:
    sys.path.insert(0, str(HUB_ROOT))

from hub import db   # noqa: E402

import blocks as blocks_mod   # noqa: E402


# ---------------------------------------------------------------------------
# ★ 跨模块地址（★ 从工作台 registry 读，★ 读不到再退回默认端口 ★）★★ ★ ★
# ---------------------------------------------------------------------------
def _registry_port(module_id: str, default: int) -> int:
    """从 registry.yaml 找模块端口；找不到就用默认。"""
    try:
        reg = mpaths.HUB_ROOT.parent / "registry.yaml"
        if not reg.exists():
            return default
        cur = None
        for line in reg.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^-\s+id:\s*(\S+)\s*$", line)
            if m:
                cur = m.group(1)
                continue
            if cur == module_id:
                m2 = re.match(r"^\s+port:\s*(\d+)\s*$", line)
                if m2:
                    return int(m2.group(1))
    except Exception:      # noqa: BLE001 —— 读不到就用默认，★ 不让模块起不来 ★
        pass
    return default


SCHEDULE_PORT = _registry_port("schedule", 8919)
SCHEDULE_BASE = "http://127.0.0.1:%d" % SCHEDULE_PORT

#: 跨模块调用超时（秒）。
#: ★ AppleScript 写系统日历可能要十几秒，★ 给够。★★ ★ ★
HTTP_TIMEOUT = 30


# ---------------------------------------------------------------------------
# HTTP 小工具
# ---------------------------------------------------------------------------
def http_json(url: str, payload: Any = None, method: str = "",
              timeout: int = HTTP_TIMEOUT) -> tuple[int, Any]:
    """调一个 JSON 接口，返回 (status, 解析后的 JSON 或原始文本)。"""
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, method=method or
                                ("POST" if data is not None else "GET"))
    for k, v in headers.items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            status = resp.status
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:      # noqa: BLE001
            body = ""
        return e.code, body or ("HTTP %d" % e.code)
    except Exception as e:      # noqa: BLE001
        return 0, "NETWORK_ERROR: %s" % str(e)[:200]
    try:
        return status, json.loads(body)
    except Exception:          # noqa: BLE001
        return status, body


def schedule_available() -> bool:
    """schedule 服务在不在。"""
    st, _ = http_json(SCHEDULE_BASE + "/health", timeout=4)
    return st == 200


def schedule_hint() -> str:
    """给界面看的提示（★ 服务没连上时说明白 ★）。"""
    if schedule_available():
        return ""
    return ("个人行程日历模块（个人行程日历）没连上"
            "（127.0.0.1:%d）。★ 在工作台里启动它，或检查端口 ★" % SCHEDULE_PORT)


# ---------------------------------------------------------------------------
# ① 提取关键事项（★ 只读 meeting_highlights，★ 不重跑 LLM ★）
# ---------------------------------------------------------------------------
#: ★ 事项类型 → 中文标签（★ 用 blocks.py 的类型表做兜底 ★）★★ ★ ★
_KIND_LABEL = {
    "todo": "待办",
    "decision": "拍板",
    "timeline": "时间节点",
    "point": "要点",
    "metric": "指标",
    "part": "议题",
    "text": "说明",
}


def _base_date(session: dict[str, Any]) -> str:
    """会议日期（基准日）。★ 没有就取今天 ★。"""
    d = str(session.get("meta_date") or "").strip()[:10]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
        return d
    return ""


def extract_items(base: str, kinds: list[str] | None = None,
                  limit: int = 200) -> dict[str, Any]:
    """从 ``meeting_highlights`` 读出关键事项。

    返回 ``{"ok", "session", "items": [...]}``。
    每条 item::

        {"id", "kind", "kind_label", "title", "content", "owner",
         "deadline", "priority", "group", "text"}
    """
    sess = db.query_one("SELECT * FROM meeting_sessions WHERE base=?", (base,))
    if not sess:
        return {"ok": False, "message": "找不到这场会议", "items": []}
    # ★ db.query_one 返回 sqlite3.Row，★ ★ ★ 得转 dict 才能用 .get ★ ★ ★
    sess = dict(sess)
    sid = int(sess.get("id") or 0)

    want = set(kinds or ["todo", "decision", "timeline"])
    ph = ",".join("?" for _ in want) or "''"
    rows = db.query(
        "SELECT id, kind, group_name, ord, title, content, owner, "
        "deadline, priority, label, value, unit, note "
        "FROM meeting_highlights WHERE session_id=? AND kind IN (%s) "
        "ORDER BY kind, ord LIMIT ?" % ph,
        tuple([sid] + sorted(want) + [int(limit or 200)]),
    )

    items = []
    for r in rows:
        d = dict(r)
        content = str(d.get("content") or "").strip()
        title = str(d.get("title") or "").strip()
        if not content and not title:
            continue
        kind = str(d.get("kind") or "")
        items.append({
            "id": int(d.get("id") or 0),
            "kind": kind,
            # ★ 标签优先用 blocks.py 的默认标题（★ 同一套词表 ★）★★ ★ ★
            "kind_label": blocks_mod.DEFAULT_TITLES.get(kind)
                          or _KIND_LABEL.get(kind, kind),
            "title": title,
            "content": content,
            "owner": str(d.get("owner") or "").strip(),
            "deadline": str(d.get("deadline") or "").strip(),
            "priority": str(d.get("priority") or "").strip(),
            "group": str(d.get("group_name") or "").strip(),
            "text": content or title,
        })
    return {"ok": True, "session": {
        "id": sid, "base": base,
        "title": sess.get("title") or "",
        "meta_date": sess.get("meta_date") or "",
        "meeting_type": sess.get("meeting_type") or "",
        "topic": sess.get("topic") or "",
        "summary": sess.get("summary") or "",
    }, "items": items}


# ---------------------------------------------------------------------------
# ② 框选内容 → 结构化事项
# ---------------------------------------------------------------------------
def analyze_selection(base: str, texts: list[str]) -> dict[str, Any]:
    """把用户框选的文字变成结构化事项（事项 / 负责人 / 时间）。

    ★ ★ ★ **不另写一套解析**：★ ★ ★
    负责人 / 时间的识别规则在 schedule 模块的 ``meeting_bridge`` 里
    （★ ★ ★ 它已经在「会议纪要 → 待办」这条链路上跑了很久，★ ★ ★
    ★ ★ ★ 规则成熟、有相对时间解析、★ ★ ★ **不猜** —— 识别不出就标「未明确」★★ ★ ★）。

    ★ 所以这里**调 schedule 的现成接口**：★ ★ ★
    ★ ★ ★ ``POST /api/parse/selection``（★ ★ ★ 2026-12-10 新增，★★ ★ ★
    ★ ★ ★ ★ **纯规则、不调 AI** ★ ★ ★ —— 因为框选是高频操作，★ ★ ★
    ★ ★ ★ ★ 每次都调大模型太慢太贵，★ 而且结果不稳定 ★）★★ ★ ★
    """
    texts = [str(t or "").strip() for t in (texts or []) if str(t or "").strip()]
    if not texts:
        return {"ok": False, "message": "没有选中任何内容", "items": []}
    if not schedule_available():
        return {"ok": False, "message": schedule_hint(),
                "items": [], "raw": texts}

    # ★ 基准日：★ 用会议日期，★ 这样「下周二」才能算对 ★ ★ ★
    base_date = ""
    sess = db.query_one("SELECT meta_date FROM meeting_sessions WHERE base=?",
                        (base,))
    # ★ db.query_one 返回 sqlite3.Row，★ ★ ★ 得转成 dict 才能用 .get ★ ★ ★
    if sess is not None:
        sess = dict(sess)
        if sess.get("meta_date"):
            base_date = str(sess["meta_date"])[:10]

    payload = {"texts": texts, "base_date": base_date}
    st, body = http_json(SCHEDULE_BASE + "/api/parse/selection", payload)
    if st != 200:
        return {"ok": False, "message": "解析失败：%s" % str(body)[:160],
                "items": [], "raw": texts}

    out = []
    items = (body or {}).get("items") if isinstance(body, dict) else None
    if items:
        for it in items:
            out.append({
                "kind": "todo",
                "kind_label": "待办",
                "title": str(it.get("title") or "").strip()[:200],
                "content": str(it.get("content") or it.get("title") or "").strip()[:400],
                "owner": str(it.get("owner") or ""),
                "deadline": str(it.get("deadline") or ""),
                "priority": str(it.get("priority") or "中"),
                "group": "",
                "note": str(it.get("deadline_raw") or it.get("note") or ""),
                "text": str(it.get("content") or it.get("title") or ""),
            })
    if not out:
        # ★ 解析器没吐出结构化结果 ⇒ ★ 原样保留，★ ★ ★
        #   ★ 但**不要瞎编**负责人和时间（★ 宁可空着 ★）★★ ★ ★
        for t in texts:
            out.append({"kind": "todo", "kind_label": "待办",
                        "title": t[:200], "content": t[:400],
                        "owner": "", "deadline": "", "priority": "中",
                        "group": "", "note": "", "text": t})
    return {"ok": True, "items": out}


# ---------------------------------------------------------------------------
# ③ 一键同步
# ---------------------------------------------------------------------------
def _item_to_import(it: dict[str, Any], base: str,
                    session: dict[str, Any]) -> dict[str, Any]:
    """一条事项 → schedule 的「纪要待办导入」payload。

    ★ ★ ★ 字段名对齐 ``store.import_meeting_todos`` ★ ★ ★
    （★ 那是 schedule 里**专门为纪要待办写的幂等导入函数** ★）★★ ★ ★
    """
    content = str(it.get("content") or it.get("text")
                  or it.get("title") or "").strip()
    title = str(it.get("title") or content).strip()

    # ★ uid：★ 幂等的关键 ★ ★ ★
    # ★ 同一场会 + 同一条事项 ⇒ 同一个 uid ⇒ 重复同步不会建重复行 ★ ★ ★
    import hashlib
    h = hashlib.md5((base + "|" + (title or content)).encode("utf-8")).hexdigest()[:10]
    uid = "mtg:%s:%s" % (base, h)

    return {
        "uid": uid,
        "title": title[:200],
        "content": content[:400],
        "owner": str(it.get("owner") or "").strip(),
        "deadline": str(it.get("deadline") or "").strip()[:10],
        "deadline_raw": str(it.get("deadline_raw") or "").strip(),
        "deadline_note": str(it.get("note") or "").strip(),
        "priority": str(it.get("priority") or "中"),
        # ★ session_id 必须是 int（★ schedule.service.decorate 拿去查上下文 ★）★★ ★ ★
        "session_id": int(session.get("id") or 0),
        "session_title": str(session.get("title") or ""),
        "session_date": str(session.get("meta_date") or "")[:10],
        "ai_confidence": float(it.get("ai_confidence") or 0.8),
    }


def sync_to_schedule(base: str, items: list[dict[str, Any]],
                     day: str = "") -> dict[str, Any]:
    """① 同步到**个人行程日历**（schedule 模块的 schedule_events 表）。

    ★ ★ ★ 走 schedule 的 ``POST /api/meeting/import-todos`` ★ ★ ★
    —— 那是**专门为「纪要待办」写的幂等导入**（★ 按 uid 去重 ★），★★ ★ ★
    —— ★ ★ ★ 而不是 POST /api/events（★ 那个不按 uid 去重，★ 会建重复行 ★）★★ ★ ★
    """
    if not schedule_available():
        return {"ok": False, "message": schedule_hint(),
                "count": 0, "created": 0, "failed": 0, "items": []}

    sess = db.query_one("SELECT * FROM meeting_sessions WHERE base=?", (base,))
    # ★ db.query_one 返回 sqlite3.Row，★ ★ ★ 得转 dict 才能用 .get ★ ★ ★
    sess = dict(sess) if sess else {}

    payload_items = []
    for it in items or []:
        row = _item_to_import(it, base, sess)
        if not row["content"]:
            continue
        if not row["deadline"] and day:
            row["deadline"] = str(day)[:10]
        payload_items.append(row)
    if not payload_items:
        return {"ok": False, "message": "没有可同步的事项", "count": 0,
                "created": 0, "failed": 0, "items": []}

    st, body = http_json(SCHEDULE_BASE + "/api/meeting/import-todos",
                         {"items": payload_items}, timeout=60)
    if st != 200:
        return {"ok": False, "message": "同步失败：%s" % str(body)[:160],
                "count": len(payload_items), "created": 0,
                "failed": len(payload_items), "items": []}
    body = body if isinstance(body, dict) else {}
    added = int(body.get("added") or 0)
    skipped = int(body.get("skipped") or 0)
    return {"ok": added > 0 or skipped > 0, "count": len(payload_items),
            "created": added, "skipped": skipped, "failed": 0,
            "ids": body.get("ids") or [],
            "items": [{"ok": True, "title": r["title"]} for r in payload_items]}


def sync_to_system_calendar(base: str, items: list[dict[str, Any]],
                             day: str = "",
                             calendar: str = "工作") -> dict[str, Any]:
    """② 同步到**电脑日历 APP**（macOS Calendar.app）。

    ★ 走 schedule 新增的 ``POST /api/calendar/events`` ★ ★ ★
    ★ ★ ★ → schedule.calendar_bridge.create_event（AppleScript）★★ ★ ★
    ★ ★ ★ 写失败不致命（★ 已存到工作台，★ 只是没进系统日历 ★）★★ ★ ★
    """
    if not schedule_available():
        return {"ok": False, "message": schedule_hint(),
                "count": 0, "created": 0, "failed": 0, "items": []}

    sess = db.query_one("SELECT * FROM meeting_sessions WHERE base=?", (base,))
    # ★ db.query_one 返回 sqlite3.Row，★ ★ ★ 得转 dict 才能用 .get ★ ★ ★
    sess = dict(sess) if sess else {}

    payload_items = []
    for it in items or []:
        title = str(it.get("title") or it.get("content") or it.get("text") or "").strip()
        if not title:
            continue
        d = str(it.get("deadline") or "").strip()[:10] or day
        if not d:
            # ★ 没有时间 ⇒ 系统日历需要 start_at ⇒ ★ 给今天 18:00 ★ ★ ★
            # ★ （★ 日历事件必须有起始时间，★ 不然 AppleScript 会报错 ★）★★ ★ ★
            from datetime import date
            d = date.today().isoformat()
        note = "来自会议纪要：%s" % (sess.get("title") or "")
        if it.get("content") and it["content"] != title:
            note += "\n" + str(it.get("content"))
        payload_items.append({
            "title": title[:200],
            "start_at": d + "T18:00",
            "end_at": "",
            "location": "",
            "notes": note[:600],
            "calendar": calendar,
        })
    if not payload_items:
        return {"ok": False, "message": "没有可写入的事项", "count": 0,
                "created": 0, "failed": 0, "items": []}

    st, body = http_json(SCHEDULE_BASE + "/api/calendar/sync",
                         {"items": payload_items}, timeout=90)
    if st != 200:
        return {"ok": False, "message": "写系统日历失败：%s" % str(body)[:160],
                "count": len(payload_items), "created": 0,
                "failed": len(payload_items), "items": []}
    body = body if isinstance(body, dict) else {}
    return {"ok": bool(body.get("ok")), "count": body.get("count", 0),
            "created": body.get("succeeded", 0),
            "failed": body.get("failed", 0),
            "message": body.get("message", ""),
            "items": body.get("items") or []}
