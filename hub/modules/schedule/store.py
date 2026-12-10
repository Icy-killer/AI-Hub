"""个人行程日历 · 存储层（工作台统一库 schedule_* 表）。"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from hub import db

EVENT_FIELDS = (
    "uid", "title", "note", "location", "start_at", "end_at", "all_day",
    "kind", "priority", "status", "owner", "source", "source_ref", "tags",
    "remind_before", "prep_items", "link_refs",
    # ↓ 044 补的三个字段
    "due_at",        # 待办的截止日（系统日历的 09:00 只是占位，没有真截止日）
    "people",        # 涉及的人
    "ai_confidence", # AI 解析可信度 0~1
    # ↓ 2026-12-06 去重/出差大修补的三个字段（ensure_schema 里 ALTER 出来）
    "sources",       # JSON：这条事件聚合自哪些信息源（去重合并时累加）
    "dest_city",     # 出差目的地城市（trips.detect_trips 打标）
    "is_trip",       # 1 = 被识别为可能出差
)


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


#: ================================================================
#: ★ 2026-12-06 schema 迁移（幂等 —— 服务每次启动都跑，已存在就跳过）
#: ================================================================
#: schedule_events 加三列 + 三张新表（合并记录 / 票务 / AI 建议）。
#: 没有 git、没有 alembic —— PRAGMA table_info 先看再 ALTER。

def ensure_schema() -> None:
    from hub import db

    cols = {str(r["name"]) for r in db.query("PRAGMA table_info(schedule_events)")}
    adds = [("sources", "TEXT DEFAULT ''"), ("dest_city", "TEXT DEFAULT ''"),
            ("is_trip", "INTEGER DEFAULT 0")]
    for name, ddl in adds:
        if name not in cols:
            db.execute(f"ALTER TABLE schedule_events ADD COLUMN {name} {ddl}")

    db.execute("""
        CREATE TABLE IF NOT EXISTS schedule_merges (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            kept_id      INTEGER NOT NULL,       -- 保留下来的事件 id
            dup_hash     TEXT DEFAULT '',        -- 被合并方指纹（幂等用）
            kept_title   TEXT DEFAULT '',
            dup_title    TEXT DEFAULT '',
            reason       TEXT DEFAULT '',        -- 判定理由（可解释）
            score        REAL DEFAULT 0,
            payload_json TEXT DEFAULT '',        -- 被合并方完整字段 → 可撤销
            status       TEXT DEFAULT 'merged',  -- merged / undone
            created_at   TEXT NOT NULL
        )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_sched_merges_kept "
               "ON schedule_merges(kept_id, status)")

    db.execute("""
        CREATE TABLE IF NOT EXISTS schedule_tickets (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            kind         TEXT DEFAULT 'flight',  -- flight / train
            number       TEXT DEFAULT '',        -- MU5103 / G1234
            carrier      TEXT DEFAULT '',        -- 航空公司 / 铁路
            date         TEXT DEFAULT '',        -- YYYY-MM-DD
            dep_time     TEXT DEFAULT '',
            arr_time     TEXT DEFAULT '',
            from_station TEXT DEFAULT '',
            to_station   TEXT DEFAULT '',
            seat         TEXT DEFAULT '',
            event_id     INTEGER DEFAULT 0,      -- 挂到哪个出差事件
            dest_city    TEXT DEFAULT '',
            note         TEXT DEFAULT '',
            created_at   TEXT NOT NULL,
            updated_at   TEXT NOT NULL
        )""")
    # ★ 2026-12-07：老库里的 schedule_tickets 是旧版 DDL 建的（没有 updated_at，
    #   列名也不同）—— CREATE IF NOT EXISTS 不会补列 → PRAGMA 看了再 ALTER。
    tk_cols = {str(r["name"]) for r in db.query("PRAGMA table_info(schedule_tickets)")}
    if "updated_at" not in tk_cols:
        db.execute("ALTER TABLE schedule_tickets ADD COLUMN updated_at TEXT DEFAULT ''")

    db.execute("""
        CREATE TABLE IF NOT EXISTS schedule_trip_advice (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            trip_key   TEXT NOT NULL,
            kind       TEXT DEFAULT 'dress',     -- dress / guide
            ticket_id  INTEGER DEFAULT 0,
            content    TEXT DEFAULT '',
            model      TEXT DEFAULT '',
            ai         INTEGER DEFAULT 1,        -- 1 = AI 生成（前端打徽标）
            created_at TEXT NOT NULL
        )""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_sched_advice_key "
               "ON schedule_trip_advice(trip_key, kind)")


def _row(r: Any) -> dict[str, Any]:
    d = dict(r)
    # JSON 列展开成对象，前端直接用
    for k in ("prep_items", "link_refs", "sources"):
        v = d.get(k)
        if isinstance(v, str) and v:
            try:
                d[k] = json.loads(v)
            except (ValueError, TypeError):
                d[k] = []
        elif v is None:
            d[k] = []
    d["all_day"] = bool(d.get("all_day"))
    return d


# ================================================================
# 事件
# ================================================================

def list_events(start: str = "", end: str = "", kinds: list[str] | None = None,
                statuses: list[str] | None = None,
                limit: int = 500) -> list[dict[str, Any]]:
    sql = "SELECT * FROM schedule_events WHERE 1=1"
    params: list[Any] = []
    if start:
        sql += " AND (start_at >= ? OR start_at = '' OR start_at IS NULL)"
        params.append(start)
    if end:
        sql += " AND (start_at <= ? OR start_at = '' OR start_at IS NULL)"
        params.append(end)
    if kinds:
        sql += f" AND kind IN ({','.join('?' * len(kinds))})"
        params.extend(kinds)
    if statuses:
        sql += f" AND status IN ({','.join('?' * len(statuses))})"
        params.extend(statuses)
    sql += " ORDER BY (start_at = '') DESC, start_at ASC, id ASC LIMIT ?"
    params.append(limit)
    return [_row(r) for r in db.query(sql, tuple(params))]


def get_event(eid: int) -> dict[str, Any] | None:
    r = db.query_one("SELECT * FROM schedule_events WHERE id=?", (eid,))
    return _row(r) if r else None


def upsert_event(data: dict[str, Any], eid: int | None = None) -> int:
    """新建或更新一个事件。返回 id。"""
    payload = {k: data.get(k, "") for k in EVENT_FIELDS}
    for k in ("prep_items", "link_refs"):
        v = payload.get(k)
        if isinstance(v, (list, dict)):
            payload[k] = json.dumps(v, ensure_ascii=False)
    payload["all_day"] = 1 if data.get("all_day") else 0
    payload["remind_before"] = int(data.get("remind_before") or 0)

    if eid:
        before = get_event(eid) or {}
        sets, params = [], []
        for k in EVENT_FIELDS:
            if k in data:
                sets.append(f"{k}=?")
                params.append(payload[k])
        if not sets:
            return eid
        sets.append("updated_at=?")
        params.append(now())
        params.append(eid)
        db.execute(f"UPDATE schedule_events SET {', '.join(sets)} WHERE id=?",
                   tuple(params))
        after = get_event(eid) or {}
        changed = [k for k in EVENT_FIELDS
                   if str(before.get(k, "")) != str(after.get(k, ""))]
        return eid

    cols = ", ".join(EVENT_FIELDS)
    ph = ", ".join(["?"] * len(EVENT_FIELDS))
    return db.execute(
        f"INSERT INTO schedule_events ({cols}, created_at, updated_at) "
        f"VALUES ({ph}, ?, ?)",
        tuple(payload[k] for k in EVENT_FIELDS) + (now(), now()),
    )


def delete_event(eid: int) -> None:
    db.execute("DELETE FROM schedule_events WHERE id=?", (eid,))


def import_meeting_todos(items: list[dict[str, Any]]) -> dict[str, Any]:
    """把会议纪要里的待办写进日程（幂等）。

    ★ **幂等**：同一 ``uid`` 已存在就跳过，不重复建。
    ``uid`` 由调用方给（``mtg:<session>:<hash>`` 形式）；
    没给就用「内容 + 责任人 + 截止日」的稳定哈希兜底。

    返回 ``{"added": n, "skipped": n, "ids": [...]}``。
    """
    added = skipped = 0
    ids: list[int] = []
    for it in items:
        content = str(it.get("content") or it.get("task") or "").strip()
        if not content:
            continue
        uid = str(it.get("uid") or "").strip()
        if not uid:
            uid = "mtg:file:" + _stable_hash(content[:60])
        if find_by_uid(uid):
            skipped += 1
            continue
        due = str(it.get("deadline") or "").strip()
        note_parts = []
        src_title = str(it.get("session_title") or "").strip()
        if src_title:
            note_parts.append(f"来自会议纪要：{src_title}")
        if it.get("session_date"):
            note_parts.append(f"（{it['session_date']}）")
        if it.get("deadline_note"):
            note_parts.append(str(it["deadline_note"]))
        if it.get("deadline_raw") and it.get("deadline_raw") != due:
            note_parts.append(f"原文截止：{it['deadline_raw']}")
        eid = upsert_event({
            "uid": uid,
            "title": (str(it.get("title") or "").strip() or content)[:200],
            "note": "\n".join(note_parts),
            # 待办没有具体时刻 → 系统日历 09:00 当占位，真正截止日放 due_at
            "start_at": (due + "T09:00") if due else "",
            "end_at": "",
            "kind": "todo",
            "priority": str(it.get("priority") or "中"),
            "status": "active",
            "owner": str(it.get("owner") or ""),
            "source": "meeting",
            "source_ref": str(it.get("session_id") or it.get("session_title") or ""),
            "tags": "会议纪要",
            "due_at": due,
            "ai_confidence": float(it.get("ai_confidence") or 0.6),
        })
        added += 1
        ids.append(eid)
    return {"added": added, "skipped": skipped, "ids": ids}


def _stable_hash(text: str) -> str:
    """稳定哈希（跨进程一致，不受 PYTHONHASHSEED 影响）。

    ★ 与 ``service._hash`` 同算法同长度 → 手动导入和「同步」
      两条路径对同一条待办算出**同一个 uid**，不会重复建。
    """
    import hashlib
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:12]


def set_status(eid: int, status: str) -> None:
    db.execute("UPDATE schedule_events SET status=?, updated_at=? WHERE id=?",
               (status, now(), eid))


def find_by_uid(uid: str) -> dict[str, Any] | None:
    if not uid:
        return None
    r = db.query_one("SELECT * FROM schedule_events WHERE uid=? LIMIT 1", (uid,))
    return _row(r) if r else None


def counts_by_source() -> dict[str, int]:
    rows = db.query("SELECT source, COUNT(*) n FROM schedule_events "
                    "GROUP BY source")
    return {str(r["source"]): int(r["n"]) for r in rows}


# ================================================================
# 联系人
# ================================================================

def list_contacts() -> list[dict[str, Any]]:
    return [dict(r) for r in db.query(
        "SELECT * FROM schedule_contacts ORDER BY relation, name")]


def upsert_contact(data: dict[str, Any]) -> int:
    name = str(data.get("name") or "").strip()
    if not name:
        return 0
    fields = ("name", "relation", "phone", "org", "note", "birthdays", "likes")
    vals = {k: (data.get(k) or "") for k in fields}
    vals["name"] = name
    old = db.query_one("SELECT id FROM schedule_contacts WHERE name=?", (name,))
    if old:
        sets = ", ".join(f"{k}=?" for k in fields if k != "name")
        db.execute(f"UPDATE schedule_contacts SET {sets}, updated_at=? WHERE id=?",
                   tuple(vals[k] for k in fields if k != "name") + (now(), old["id"]))
        return int(old["id"])
    cols = ", ".join(fields)
    ph = ", ".join(["?"] * len(fields))
    return db.execute(
        f"INSERT INTO schedule_contacts ({cols}, created_at, updated_at) "
        f"VALUES ({ph}, ?, ?)",
        tuple(vals[k] for k in fields) + (now(), now()),
    )


def delete_contact(cid: int) -> None:
    db.execute("DELETE FROM schedule_contacts WHERE id=?", (cid,))


# ================================================================
# 提醒
# ================================================================

def add_reminder(event_id: int, fire_at: str, offset_min: int,
                 reason: str, kind: str = "pre") -> int:
    return db.execute(
        "INSERT INTO schedule_reminders (event_id, fire_at, offset_min, reason, "
        "kind, status, created_at) VALUES (?,?,?,?,?,?,?)",
        (event_id, fire_at, int(offset_min), reason, kind, "pending", now()),
    )


def list_reminders(status: str = "pending", limit: int = 200
                   ) -> list[dict[str, Any]]:
    sql = "SELECT r.*, e.title, e.start_at, e.location FROM schedule_reminders r " \
          "LEFT JOIN schedule_events e ON e.id = r.event_id"
    params: list[Any] = []
    if status:
        sql += " WHERE r.status=?"
        params.append(status)
    sql += " ORDER BY r.fire_at ASC LIMIT ?"
    params.append(limit)
    return [dict(x) for x in db.query(sql, tuple(params))]


def dismiss_reminder(rid: int) -> None:
    db.execute("UPDATE schedule_reminders SET status='dismissed' WHERE id=?", (rid,))


def clear_reminders(event_id: int) -> None:
    db.execute("DELETE FROM schedule_reminders WHERE event_id=? "
               "AND status='pending'", (event_id,))


# ================================================================
# 关联
# ================================================================

def add_link(from_id: int, to_id: int, kind: str, reason: str,
             confidence: float = 0.5) -> int:
    return db.execute(
        "INSERT INTO schedule_links (from_id, to_id, kind, reason, confidence, "
        "status, created_at) VALUES (?,?,?,?,?,?,?)",
        (from_id, to_id, kind, reason, float(confidence), "active", now()),
    )


def list_links(event_id: int | None = None) -> list[dict[str, Any]]:
    sql = ("SELECT l.*, ef.title AS from_title, et.title AS to_title "
           "FROM schedule_links l "
           "LEFT JOIN schedule_events ef ON ef.id = l.from_id "
           "LEFT JOIN schedule_events et ON et.id = l.to_id "
           "WHERE l.status='active'")
    params: list[Any] = []
    if event_id:
        sql += " AND (l.from_id=? OR l.to_id=?)"
        params.extend([event_id, event_id])
    return [dict(r) for r in db.query(sql, tuple(params))]


def dismiss_link(lid: int) -> None:
    db.execute("UPDATE schedule_links SET status='dismissed' WHERE id=?", (lid,))


def clear_links(event_id: int) -> None:
    db.execute("DELETE FROM schedule_links WHERE from_id=? OR to_id=?",
               (event_id, event_id))


# ================================================================
# 同步日志 / 指令箱
# ================================================================

def log_sync(source: str, added: int, updated: int, skipped: int,
             message: str = "") -> int:
    return db.execute(
        "INSERT INTO schedule_sync_log (source, started_at, finished_at, added, "
        "updated, skipped, message, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (source, now(), now(), int(added), int(updated), int(skipped),
         message[:400], now()),
    )


def list_sync_log(limit: int = 20) -> list[dict[str, Any]]:
    return [dict(r) for r in db.query(
        "SELECT * FROM schedule_sync_log ORDER BY id DESC LIMIT ?", (limit,))]


def add_inbox(kind: str, content: str, photo: str = "") -> int:
    return db.execute(
        "INSERT INTO schedule_inbox (kind, content, photo, status, created_at) "
        "VALUES (?,?,?,?,?)", (kind, content[:4000], photo, "new", now()))


def list_inbox(limit: int = 50) -> list[dict[str, Any]]:
    return [dict(r) for r in db.query(
        "SELECT * FROM schedule_inbox ORDER BY id DESC LIMIT ?", (limit,))]


def set_inbox_parsed(iid: int, parsed: Any, status: str = "applied") -> None:
    db.execute("UPDATE schedule_inbox SET parsed=?, status=? WHERE id=?",
               (json.dumps(parsed, ensure_ascii=False) if not isinstance(parsed, str)
                else parsed, status, iid))
